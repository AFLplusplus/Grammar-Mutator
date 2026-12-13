#
# american fuzzy lop++ - grammar mutator
# --------------------------------------
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at:
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
"""Run inputs on a sanitizer build and group the reports.

Usage: python -m grammar_mutator.campaign.triage run INPUTS OUT --build NAME
           [--timeout-ms N] [--jobs N] -- COMMAND...
       python -m grammar_mutator.campaign.triage report OUT [--sources FILE]

run     Run each file of the folder INPUTS with COMMAND ("@@" stands for the
        path of the file). Write the result of each input to OUT/NAME.json.
        NAME is the build, <engine>-<version>, for example
        mruby-campaign or mruby-upstream.
report  Merge the build files OUT/*.json into OUT/report.json and
        OUT/report.md. A key is the kind of the report and the first 3
        frames of the program. Each key gives its inputs, its smallest input,
        and its builds. --sources names a JSON file {input: [run, ...]}, the
        runs that found each input.

A result is a report (a sanitizer report, an assertion failure, or a
signal), a timeout, an exit code other than 0, or clean. Only a report is a
bug. A stack overflow is a report of its own kind, and the summary counts it
apart. See doc/triage.md.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from grammar_mutator.campaign.validity import run_output
from grammar_mutator.coverage.profile import command_for, corpus_files, default_jobs

# The options of the sanitizers for each run. abort_on_error stops the run
# with SIGABRT after a report. handle_abort prints the stack of an abort, so
# an assertion failure has frames.
ASAN_OPTIONS = "detect_leaks=0:abort_on_error=1:symbolize=1:allocator_may_return_null=1:handle_abort=1"
UBSAN_OPTIONS = "print_stacktrace=1:halt_on_error=1"
OUTCOMES = ("report", "timeout", "exit", "clean")
# The number of frames in a key
KEY_FRAMES = 3
STACK_OVERFLOW = "stack-overflow"
UPSTREAM_SUFFIX = "-upstream"
REPORT_FILES = ("report.json",)

ASAN_ERROR = re.compile(r"^==\d+==ERROR: AddressSanitizer: ([A-Za-z][\w-]*)", re.M)
UBSAN_ERROR = re.compile(r"^\S+:\d+:\d+: runtime error: (.*)$", re.M)
# JerryScript: ICE: Assertion 'EXPR' failed at FILE(FUNCTION):LINE.
JERRY_ASSERT = re.compile(r"^ICE: Assertion '(.*)' failed at .*?\((\w+)\):\d+", re.M)
# The C library: PROGRAM: FILE:LINE: FUNCTION: Assertion `EXPR' failed.
LIBC_ASSERT = re.compile(r"^(?:[^\s:]+: )?[^\s:]+:\d+: (.+?): Assertion `(.*)' failed\.", re.M)
# A stack frame of a sanitizer report: #N 0xADDR in FUNCTION LOCATION
FRAME = re.compile(r"^\s*#\d+ 0x[0-9a-f]+ in (\S+) (\S+)", re.M)
# The frames of the sanitizer runtime, the C library, and the functions that
# report an assertion (the C library and JerryScript) are not frames of the
# program
RUNTIME_PREFIXES = ("__asan", "__ubsan", "__sanitizer", "__interceptor", "___interceptor", "__libc", "__GI_")
REPORT_FUNCTIONS = frozenset(
    {
        "abort",
        "raise",
        "gsignal",
        "pthread_kill",
        "__pthread_kill_implementation",
        "__assert_fail",
        "__assert_fail_base",
        "jerry_port_fatal",
        "jerry_fatal",
        "jerry_assert_fail",
    }
)


class TriageError(Exception):
    pass


@dataclass(frozen=True)
class Found:
    """The result of one run: the outcome, and for a report its kind, detail, and frames."""

    outcome: str
    kind: str = ""
    detail: str = ""
    frames: tuple = ()

    @property
    def key(self) -> str:
        head = f"{self.kind}: {self.detail}" if self.detail else self.kind
        return f"{head} | {' < '.join(self.frames)}" if self.frames else head


def program_frames(text: str) -> tuple:
    """Return the first KEY_FRAMES function names of the program in a stack trace."""
    frames = []
    for function, location in FRAME.findall(text):
        if location.startswith("(") or "/compiler-rt/" in location:
            continue
        if function.startswith(RUNTIME_PREFIXES) or function in REPORT_FUNCTIONS:
            continue
        frames.append(function)
        if len(frames) == KEY_FRAMES:
            break
    return tuple(frames)


def ubsan_kind(message: str) -> str:
    """Return the check of a UBSan message, without its values."""
    check = message.split(": ", 1)[0]
    check = re.sub(r"0x[0-9a-fA-F]+", "ADDR", check)
    return "runtime error: " + re.sub(r"\b\d+\b", "N", check)


def classify(returncode: int | None, timed_out: bool, text: str) -> Found:
    """Return the result of one run from its exit code and its stderr TEXT.

    A timeout is never a report. An exit code of 0 is clean, also with a
    report text: a program can print any text. An assertion text comes
    before a sanitizer report, because the sanitizer reports the abort of
    the assertion.
    """
    if timed_out or returncode is None:
        return Found("timeout")
    if returncode == 0:
        return Found("clean")
    frames = program_frames(text)
    found = JERRY_ASSERT.search(text)
    if found:
        return Found("report", "assertion", f"{found.group(1)} in {found.group(2)}", frames)
    found = LIBC_ASSERT.search(text)
    if found:
        return Found("report", "assertion", f"{found.group(2)} in {found.group(1)}", frames)
    asan = ASAN_ERROR.search(text)
    ubsan = UBSAN_ERROR.search(text)
    if asan and (not ubsan or asan.start() < ubsan.start()):
        return Found("report", asan.group(1), "", frames)
    if ubsan:
        return Found("report", ubsan_kind(ubsan.group(1)), "", frames)
    if returncode < 0:
        return Found("report", f"signal {-returncode}", "", frames)
    return Found("exit")


def run_inputs(cmd: list, files: list, *, timeout_ms: int, jobs: int) -> list:
    """Run each file of FILES with CMD; return one result dict for each file."""
    env = {**os.environ, "ASAN_OPTIONS": ASAN_OPTIONS, "UBSAN_OPTIONS": UBSAN_OPTIONS}

    def run_one(path: Path) -> dict:
        # Each run gets an empty folder, because a program can write files
        with tempfile.TemporaryDirectory(prefix="gm-triage-") as work:
            returncode, timed_out, text = run_output(
                command_for(cmd, path), timeout_ms, cwd=Path(work), env=env, keep_stdout=False
            )
        found = classify(returncode, timed_out, text)
        result = {"input": path.name, "size": path.stat().st_size, "outcome": found.outcome, "exit": returncode}
        if found.outcome == "report":
            result.update(kind=found.kind, detail=found.detail, frames=list(found.frames), key=found.key)
        return result

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        return list(pool.map(run_one, files))


def run_build(inputs: Path, out: Path, build: str, cmd: list, *, timeout_ms: int, jobs: int) -> dict:
    """Run the inputs of one build and write OUT/BUILD.json; return its data."""
    files = corpus_files(inputs)
    results = run_inputs(cmd, files, timeout_ms=timeout_ms, jobs=jobs)
    counts = dict.fromkeys(OUTCOMES, 0)
    for result in results:
        counts[result["outcome"]] += 1
    data = {
        "build": build,
        "command": cmd,
        "timeout_ms": timeout_ms,
        "inputs": len(files),
        "counts": counts,
        "results": results,
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{build}.json").write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    return data


def engine_of(build: str) -> str:
    """Return the engine of a build name <engine>-<version>."""
    return build.rsplit("-", 1)[0] if "-" in build else build


def read_builds(out: Path) -> list:
    """Return the data of the build files in OUT, sorted by build name."""
    builds = []
    for path in sorted(out.glob("*.json")):
        if path.name in REPORT_FILES:
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "build" in data and "results" in data:
            builds.append(data)
    if not builds:
        raise TriageError(f"no build file in {out} (run 'triage run' first)")
    return builds


def merge(builds: list, sources: dict) -> dict:
    """Return the report data: the keys of all builds and a summary of each build."""
    entries: dict = {}
    summary = {}
    for data in builds:
        build = data["build"]
        keys = set()
        for result in data["results"]:
            if result["outcome"] != "report":
                continue
            keys.add(result["key"])
            entry = entries.setdefault(
                (engine_of(build), result["key"]),
                {
                    "engine": engine_of(build),
                    "key": result["key"],
                    "kind": result["kind"],
                    "detail": result["detail"],
                    "frames": result["frames"],
                    "builds": {},
                    "sizes": {},
                },
            )
            entry["builds"][build] = entry["builds"].get(build, 0) + 1
            entry["sizes"][result["input"]] = result["size"]
        overflows = {key for key in keys if key.split(" | ", 1)[0] == STACK_OVERFLOW}
        summary[build] = {
            "inputs": data["inputs"],
            "reports": data["counts"]["report"],
            "timeouts": data["counts"]["timeout"],
            "exits": data["counts"]["exit"],
            "keys": len(keys - overflows),
            "stack_overflow_keys": len(overflows),
        }
    keys = []
    for entry in entries.values():
        sizes = entry.pop("sizes")
        inputs = sorted(sizes)
        smallest = min(inputs, key=lambda name: (sizes[name], name))
        runs = sorted({run for name in inputs for run in sources.get(name, [])})
        entry.update(
            inputs=inputs,
            count=len(inputs),
            smallest=smallest,
            smallest_size=sizes[smallest],
            upstream=any(build.endswith(UPSTREAM_SUFFIX) for build in entry["builds"]),
            runs=runs,
        )
        keys.append(entry)
    keys.sort(key=lambda e: (e["kind"] == STACK_OVERFLOW, e["engine"], not e["upstream"], -e["count"], e["key"]))
    return {"summary": summary, "keys": keys}


def cell(text: str) -> str:
    """Return TEXT for a Markdown table cell."""
    return text.replace("|", "\\|")


def key_table(keys: list) -> list:
    lines = [
        "| Engine | Kind | Frames | Builds (inputs) | On upstream | Inputs | Smallest input | Runs |",
        "|---|---|---|---|---|---:|---|---|",
    ]
    for entry in keys:
        kind = f"{entry['kind']}: {entry['detail']}" if entry["detail"] else entry["kind"]
        builds = ", ".join(f"{build} {count}" for build, count in sorted(entry["builds"].items()))
        runs = entry["runs"]
        shown = f"{len(runs)} ({', '.join(runs[:3])}{', ...' if len(runs) > 3 else ''})" if runs else "-"
        lines.append(
            f"| {entry['engine']} | {cell(kind)} | {cell(' < '.join(entry['frames']) or '-')} | {builds} "
            f"| {'yes' if entry['upstream'] else 'no'} | {entry['count']} "
            f"| `{entry['smallest']}` ({entry['smallest_size']} bytes) | {shown} |"
        )
    return lines


def format_report(report: dict) -> str:
    lines = [
        "# Triage report",
        "",
        "## Builds",
        "",
        "| Build | Inputs | Reports | Timeouts | Other exit codes | Keys | Stack overflow keys |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for build, row in report["summary"].items():
        lines.append(
            f"| {build} | {row['inputs']} | {row['reports']} | {row['timeouts']} | {row['exits']} "
            f"| {row['keys']} | {row['stack_overflow_keys']} |"
        )
    bugs = [entry for entry in report["keys"] if entry["kind"] != STACK_OVERFLOW]
    overflows = [entry for entry in report["keys"] if entry["kind"] == STACK_OVERFLOW]
    lines += ["", "## Reports", ""]
    lines += key_table(bugs) if bugs else ["No report."]
    lines += ["", "## Stack overflows", ""]
    lines += key_table(overflows) if overflows else ["No stack overflow."]
    lines += [
        "",
        (
            "How to read: one row for each key (the kind and the first frames of the program). "
            "Builds gives the inputs of the key on each build. On upstream is yes if an upstream build shows the key. "
            "A stack overflow can come from the larger stack frames of a sanitizer build, so it is apart."
        ),
        "",
    ]
    return "\n".join(lines)


def write_report(out: Path, sources_path: Path | None) -> dict:
    builds = read_builds(out)
    sources = json.loads(sources_path.read_text(encoding="utf-8")) if sources_path else {}
    report = merge(builds, sources)
    (out / "report.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    (out / "report.md").write_text(format_report(report), encoding="utf-8")
    return report


def parser_for() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m grammar_mutator.campaign.triage",
        description="Run inputs on a sanitizer build and group the reports.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="run the inputs of a folder on one build")
    run.add_argument("inputs", type=Path, metavar="INPUTS", help="the folder of the inputs")
    run.add_argument("out", type=Path, metavar="OUT", help="the folder of the results")
    run.add_argument("--build", required=True, help="the build name, <engine>-<version>")
    run.add_argument("--timeout-ms", type=int, default=5000, help="the time limit of one run (default: 5000)")
    run.add_argument("--jobs", type=int, default=0, help="the runs at the same time (default: the CPUs)")
    report = commands.add_parser("report", help="merge the build files into the report")
    report.add_argument("out", type=Path, metavar="OUT", help="the folder of the build files")
    report.add_argument("--sources", type=Path, help="a JSON file {input: [run, ...]}")
    return parser


def main(argv: list) -> int:
    parser = parser_for()
    split = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:split])
    try:
        if args.command == "run":
            cmd = argv[split + 1 :]
            if not cmd:
                parser.error("run needs a command after --")
            if args.timeout_ms < 1:
                parser.error("--timeout-ms must be 1 or more")
            if not re.fullmatch(r"[\w.+-]+", args.build):
                parser.error("--build must be a name of letters, digits, and _ . + -")
            if not args.inputs.is_dir():
                raise TriageError(f"{args.inputs} is not a folder")
            data = run_build(
                args.inputs, args.out, args.build, cmd, timeout_ms=args.timeout_ms, jobs=args.jobs or default_jobs()
            )
            counts = data["counts"]
            print(
                f"triage: {args.build}: {data['inputs']} inputs, {counts['report']} reports, "
                f"{counts['timeout']} timeouts, {counts['exit']} other exit codes"
            )
        else:
            report = write_report(args.out, args.sources)
            print(f"triage: {len(report['keys'])} keys in {args.out / 'report.md'}")
    except (TriageError, OSError, json.JSONDecodeError) as error:
        print(f"triage: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
