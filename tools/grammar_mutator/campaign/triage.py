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

Usage: python -m grammar_mutator.campaign.triage collect ROOT (DEST | --dry-run)
       python -m grammar_mutator.campaign.triage run INPUTS OUT --build NAME
           [--timeout-ms N] [--jobs N] -- COMMAND...
       python -m grammar_mutator.campaign.triage report OUT [--sources FILE]
           [--inputs DIR]
       python -m grammar_mutator.campaign.triage minimize INPUT OUT [--key KEY]
           [--timeout-ms N] [--max-runs N] -- COMMAND...

collect Find the crash archives (crashes.tar.gz) below ROOT and keep one copy
        of each AFL++ crash file content: DEST/<group>/<group>-<hash>. The
        engine comes from the run folder name (js-, qjs-, ruby-). The group
        is the engine for the runs of the status harness, and <engine>-shell
        for the runs of the shell. The runs of Fuzzilli and Nautilus and a
        corrupt archive are skipped. DEST/sources.json gives the run folders
        (paths below ROOT) of each input. --dry-run prints the plan of each
        archive and writes nothing.
run     Run each file of the folder INPUTS with COMMAND ("@@" stands for the
        path of the file). Write the result of each input to OUT/NAME.json.
        NAME is the build, <engine>-<version>, for example
        mruby-campaign or mruby-upstream.
report  Merge the build files OUT/*.json into OUT/report.json and
        OUT/report.md. A key is the kind of the report and the first 3
        frames of the program. Each key gives its inputs, its smallest input,
        and its builds. --sources names a JSON file {input: [run, ...]}, the
        runs that found each input. --inputs copies the smallest input of
        each key from DIR/<engine>/ to OUT/inputs/.
minimize
        Make the file INPUT smaller and keep its report key (or KEY): first
        remove lines, then bytes, and keep each removal that still gives the
        key on COMMAND. Write the result to OUT. --max-runs stops the
        removals after that many runs (default: 2000); OUT then holds the
        smallest input so far, which still gives the key.

A result is a report (a sanitizer report, an engine failure, or a signal
with no report), a timeout, killed (SIGKILL: out of memory), an exit code
other than 0, or clean. Only a report is a bug, and each report ends with a
signal. A stack overflow is a report of its own kind, and the summary counts
it apart. See doc/triage.md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import sys
import tarfile
import tempfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from grammar_mutator.campaign.validity import run_output
from grammar_mutator.coverage.profile import command_for, corpus_files, default_jobs

# The options of the sanitizers for each run. abort_on_error stops the run
# with SIGABRT after a report. handle_abort prints the stack of an abort, so
# an assertion failure has frames. soft_rss_limit_mb makes an allocation fail
# (allocator_may_return_null) above 4 GB, so that the runs at the same time do
# not use all the memory of the machine.
ASAN_OPTIONS = (
    "detect_leaks=0:abort_on_error=1:symbolize=1:allocator_may_return_null=1:handle_abort=1:soft_rss_limit_mb=4096"
)
UBSAN_OPTIONS = "print_stacktrace=1:halt_on_error=1:abort_on_error=1"
# The outcomes of a run. "killed" is SIGKILL, which only the kernel sends (out
# of memory): the time limit has its own outcome.
OUTCOMES = ("report", "timeout", "killed", "exit", "clean")
# The number of frames in a key
KEY_FRAMES = 3
STACK_OVERFLOW = "stack-overflow"
# The version of a build of the upstream code starts with this word: upstream,
# or upstream32 (the 32-bit JerryScript build with the system allocator)
UPSTREAM_VERSION = "upstream"
# The default limit of the runs of minimize
MAX_MINIMIZE_RUNS = 2000
REPORT_FILES = ("report.json",)
# The engine of a run folder: the target at the start of the run name
ENGINES = {"js": "jerryscript", "qjs": "quickjs", "ruby": "mruby", "v8": "v8"}
# The runs of Fuzzilli and Nautilus keep their crash files in other layouts
OTHER_FUZZER = re.compile(r".*-(fuzzilli|fuzzilli-seeded|nautilus)(-\d+)?")
CRASH_ARCHIVE = "crashes.tar.gz"
# The AFL++ crash files in a crash archive. After a resume, the files of the
# first start are in crashes/crashes.<time>/. The README of AFL++ is no input.
CRASH_MEMBER = re.compile(r"crashes/(?:crashes\.[^/]+/)?id:[^/]+")
AFL_README = re.compile(r"crashes/(?:crashes\.[^/]+/)?README\.txt")
# The outcomes of the inputs of a key on a build that does not show the key
OTHER_OUTCOMES = ("other report", "timeout", "killed", "exit", "clean")
SOURCES_FILE = "sources.json"
# The length of the hash part of an input name
HASH_CHARS = 16

ASAN_ERROR = re.compile(r"^==\d+==ERROR: AddressSanitizer: ([A-Za-z][\w-]*)", re.M)
# The summary line has the kind as one word (double-free, not "attempting")
ASAN_SUMMARY = re.compile(r"^SUMMARY: AddressSanitizer: ([A-Za-z][\w-]*)", re.M)
UBSAN_ERROR = re.compile(r"^\S+:\d+:\d+: runtime error: (.*)$", re.M)
# JerryScript: ICE: Assertion 'EXPR' failed at FILE(FUNCTION):LINE.
JERRY_ASSERT = re.compile(r"^ICE: Assertion '(.*)' failed at .*?\((\w+)\):\d+", re.M)
# JerryScript: ICE: Unreachable control path at FILE(FUNCTION):LINE was executed.
JERRY_UNREACHABLE = re.compile(r"^ICE: Unreachable control path at .*?\((\w+)\):\d+", re.M)
# JerryScript: Error: JERRY_FATAL_<CODE>, for example the reference count limit
JERRY_FATAL = re.compile(r"^Error: (JERRY_FATAL_\w+)$", re.M)
# V8 (--no-hard-abort): "# Fatal error in FILE, line N", then "# Check failed:
# EXPR." or "# Debug check failed: EXPR." (or another text)
V8_FATAL = re.compile(r"^# Fatal error in (?:\.\./)*([^,\n]+), line \d+\n# (.+?)\.?$", re.M)
V8_CHECKS = (("Debug check failed: ", "dcheck"), ("Check failed: ", "check"))
# V8 out of memory: "# Fatal JavaScript out of memory: TEXT" or "# Fatal process
# out of memory: TEXT". It is a limit of the engine, not a bug.
V8_OOM = re.compile(r"^# Fatal ((?:JavaScript|process) out of memory: .*?)$", re.M)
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
        # The report of a failed CHECK or DCHECK, and of out of memory in V8
        "v8::base::OS::Abort",
        "V8_Fatal",
        "V8_Dcheck",
        "v8::base::FatalOOM",
        "v8::internal::V8::FatalProcessOutOfMemory",
        "v8::Utils::ReportOOMFailure",
        "jerry_assert_fail",
        "jerry_unreachable",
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
    for name, location in FRAME.findall(text):
        if location.startswith("(") or "/compiler-rt/" in location:
            continue
        # A C++ frame has its arguments after the name: keep the name only
        function = name.split("(", 1)[0]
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


def function_name(text: str) -> str:
    """Return the function name of a function or of a prototype (clang: int f(int))."""
    found = re.search(r"([A-Za-z_]\w*)\s*\(", text)
    return found.group(1) if found else text


def classify(returncode: int | None, timed_out: bool, text: str) -> Found:
    """Return the result of one run from its exit code and its stderr TEXT.

    A timeout is never a report, and SIGKILL (out of memory) is "killed". A
    report needs a signal: each sanitizer report and each assertion ends
    with SIGABRT, and a program can print any text before an exit code. An
    engine text comes before a sanitizer report, because the sanitizer
    reports the abort of the engine.
    """
    if timed_out or returncode is None:
        return Found("timeout")
    if returncode == -signal.SIGKILL:
        return Found("killed")
    if returncode == 0:
        return Found("clean")
    if returncode > 0:
        return Found("exit")
    frames = program_frames(text)
    found = JERRY_ASSERT.search(text)
    if found:
        return Found("report", "assertion", f"{found.group(1)} in {found.group(2)}", frames)
    found = JERRY_UNREACHABLE.search(text)
    if found:
        return Found("report", "unreachable", f"in {found.group(1)}", frames)
    found = LIBC_ASSERT.search(text)
    if found:
        return Found("report", "assertion", f"{found.group(2)} in {function_name(found.group(1))}", frames)
    found = JERRY_FATAL.search(text)
    if found:
        return Found("report", "fatal", found.group(1), frames)
    found = V8_OOM.search(text)
    if found:
        return Found("report", "out of memory", found.group(1), frames)
    found = V8_FATAL.search(text)
    if found:
        where, message = found.group(1), found.group(2)
        for prefix, kind in V8_CHECKS:
            if message.startswith(prefix):
                return Found("report", kind, f"{message[len(prefix) :]} in {where}", frames)
        return Found("report", "fatal", f"{message} in {where}", frames)
    asan = ASAN_ERROR.search(text)
    ubsan = UBSAN_ERROR.search(text)
    if asan and (not ubsan or asan.start() < ubsan.start()):
        summary = ASAN_SUMMARY.search(text)
        return Found("report", summary.group(1) if summary else asan.group(1), "", frames)
    if ubsan:
        return Found("report", ubsan_kind(ubsan.group(1)), "", frames)
    return Found("report", f"signal {-returncode}", "", frames)


def engine_of_run(run: str) -> str | None:
    """Return the engine of the run folder name RUN, or None for a run that the triage skips."""
    if OTHER_FUZZER.fullmatch(run):
        return None
    return ENGINES.get(run.split("-", 1)[0]) if "-" in run else None


def campaign_harness(result: Path) -> str:
    """Return the harness option of the campaign result RESULT (shell, the default, or status)."""
    try:
        text = (result / "versions.txt").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "shell"
    found = re.search(r"^harness: (\S+)$", text, re.M)
    return found.group(1) if found else "shell"


def target_of_run(folder: Path) -> str:
    """Return the target of the AFL++ run of FOLDER: harness or shell.

    The rule is the rule of the campaign runs: a status run used the status
    harness, a custom run used the shell, and a mixed or afl-dict run used
    the harness only if its campaign had --harness status.
    """
    kind = re.sub(r"-\d+$", "", folder.name).split("-", 1)[-1]
    if kind == "status":
        return "harness"
    if kind in ("mixed", "afl-dict") and campaign_harness(folder.parent) == "status":
        return "harness"
    return "shell"


def read_crash_archive(archive: Path, *, read: bool) -> tuple:
    """Return the AFL++ crash files of a crash archive and the number of its other files.

    Each crash file is its content, or b"" if READ is false. No member name
    becomes a path.
    """
    crash_files = []
    others = 0
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar.getmembers():
            if not member.isfile():
                continue
            if CRASH_MEMBER.fullmatch(member.name):
                stream = tar.extractfile(member) if read else None
                crash_files.append(stream.read() if stream is not None else b"")
            elif not AFL_README.fullmatch(member.name):
                others += 1
    return crash_files, others


def collect(root: Path, dest: Path | None) -> dict:
    """Keep one copy of each AFL++ crash file content below ROOT in DEST.

    The input of a content is DEST/<group>/<group>-<first HASH_CHARS hex
    digits of its SHA-256>. The group is the engine for the inputs of the
    status harness, and <engine>-shell for the inputs of the shell (see
    target_of_run). DEST/sources.json maps each input to its run folders, as
    paths below ROOT. With DEST None, print the plan of each archive and
    write nothing. Return the counts.
    """
    sources: dict = {}
    counts = {"archives": 0, "skipped": 0, "crash_files": 0, "inputs": 0}
    for archive in sorted(root.rglob(CRASH_ARCHIVE)):
        folder = archive.parent
        source = folder.relative_to(root).as_posix()
        engine = engine_of_run(folder.name)
        if engine is None:
            counts["skipped"] += 1
            if OTHER_FUZZER.fullmatch(folder.name):
                print(f"[*] {source}: a Fuzzilli or Nautilus run (other crash files); skip it")
            else:
                print(f"[*] {source}: no target engine for the run name {folder.name}; skip it")
            continue
        try:
            crash_files, others = read_crash_archive(archive, read=dest is not None)
        except (tarfile.TarError, OSError, EOFError, zlib.error) as error:
            counts["skipped"] += 1
            print(f"[*] {source}: the archive cannot be read ({error}); skip it")
            continue
        counts["archives"] += 1
        counts["crash_files"] += len(crash_files)
        if others == 1:
            print(f"[*] {source}: 1 other file in the archive (not an AFL++ crash file); skip it")
        elif others:
            print(f"[*] {source}: {others} other files in the archive (not AFL++ crash files); skip them")
        target = target_of_run(folder)
        if dest is None:
            print(
                f"== {source}\nrun: {folder.name}\nengine: {engine}\ntarget: {target}\ncrash_files: {len(crash_files)}"
            )
            continue
        group = engine if target == "harness" else f"{engine}-shell"
        for data in crash_files:
            name = f"{group}-{hashlib.sha256(data).hexdigest()[:HASH_CHARS]}"
            path = dest / group / name
            if name not in sources:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                sources[name] = []
            if source not in sources[name]:
                sources[name].append(source)
    counts["inputs"] = len(sources)
    if dest is not None:
        dest.mkdir(parents=True, exist_ok=True)
        (dest / SOURCES_FILE).write_text(json.dumps(sources, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return counts


def sanitizer_env() -> dict:
    """The environment of a run: this environment with the sanitizer options."""
    return {**os.environ, "ASAN_OPTIONS": ASAN_OPTIONS, "UBSAN_OPTIONS": UBSAN_OPTIONS}


def run_one_input(cmd: list, path: Path, timeout_ms: int, env: dict) -> tuple:
    """Run PATH with CMD in an empty folder (a program can write files).
    Return (the exit code, the Found of the run)."""
    with tempfile.TemporaryDirectory(prefix="gm-triage-") as work:
        returncode, timed_out, text = run_output(
            command_for(cmd, path), timeout_ms, cwd=Path(work), env=env, keep_stdout=False, keep_tail=True
        )
    return returncode, classify(returncode, timed_out, text)


def minimize(cmd: list, path: Path, key: str, *, timeout_ms: int, max_runs: int) -> tuple:
    """Return (the smallest content of PATH found that still gives KEY on CMD,
    the number of runs, True if the run limit stopped the search).

    Each pass removes parts of the content: first whole lines, then single
    bytes. A pass tries to remove one of N equal parts; a removal that still
    gives KEY stays, and a pass with no removal makes the parts smaller. The
    candidates go to a file with the name of PATH in a new folder.
    """
    env = sanitizer_env()
    data = path.read_bytes()
    runs = 0
    with tempfile.TemporaryDirectory(prefix="gm-triage-min-") as work:
        candidate = Path(work) / path.name

        def keeps(content: bytes) -> bool:
            nonlocal runs
            runs += 1
            candidate.write_bytes(content)
            found = run_one_input(cmd, candidate, timeout_ms, env)[1]
            return found.outcome == "report" and found.key == key

        for by_line in (True, False):
            units = data.splitlines(keepends=True) if by_line else [bytes([b]) for b in data]
            parts = 2
            while len(units) >= 2 and runs < max_runs:
                size = -(-len(units) // parts)
                removed = False
                for start in range(0, len(units), size):
                    if runs >= max_runs:
                        break
                    rest = units[:start] + units[start + size :]
                    if rest and keeps(b"".join(rest)):
                        units, parts, removed = rest, max(parts - 1, 2), True
                        break
                if removed:
                    continue
                if parts >= len(units):
                    break
                parts = min(len(units), parts * 2)
            data = b"".join(units)
    return data, runs, runs >= max_runs


def run_inputs(cmd: list, files: list, *, timeout_ms: int, jobs: int) -> list:
    """Run each file of FILES with CMD; return one result dict for each file."""
    env = sanitizer_env()

    def run_one(path: Path) -> dict:
        returncode, found = run_one_input(cmd, path, timeout_ms, env)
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


def is_upstream(build: str) -> bool:
    """Return True if the build name <engine>-<version> is a build of the upstream code."""
    return "-" in build and build.rsplit("-", 1)[1].startswith(UPSTREAM_VERSION)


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


def other_outcomes(entry: dict, inputs: list, engine_builds: list, results: dict) -> dict:
    """Return {build: {outcome: count}} for the inputs of ENTRY that do not show its key on a build.

    A build of the engine is in the result if it ran some inputs of the key
    and did not give the key for all of them. An input that gives another
    key there counts as "other report": the functions of the frames can have
    other names in another version.
    """
    found = {}
    for build in engine_builds:
        counts = dict.fromkeys(OTHER_OUTCOMES, 0)
        for name in inputs:
            result = results[build].get(name)
            if result is None or result.get("key") == entry["key"]:
                continue
            outcome = result["outcome"]
            counts["other report" if outcome == "report" else outcome] += 1
        if any(counts.values()):
            found[build] = counts
    return found


def merge(builds: list, sources: dict) -> dict:
    """Return the report data: the keys of all builds and a summary of each build."""
    entries: dict = {}
    summary = {}
    results = {data["build"]: {result["input"]: result for result in data["results"]} for data in builds}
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
            "killed": data["counts"].get("killed", 0),
            "exits": data["counts"]["exit"],
            "keys": len(keys - overflows),
            "stack_overflow_keys": len(overflows),
        }
    keys = []
    for entry in entries.values():
        sizes = entry.pop("sizes")
        inputs = sorted(sizes)
        engine_builds = sorted(build for build in results if engine_of(build) == entry["engine"])
        smallest = min(inputs, key=lambda name: (sizes[name], name))
        runs = sorted({run for name in inputs for run in sources.get(name, [])})
        entry.update(
            inputs=inputs,
            count=len(inputs),
            smallest=smallest,
            smallest_size=sizes[smallest],
            upstream=any(is_upstream(build) for build in entry["builds"]),
            other_builds=other_outcomes(entry, inputs, engine_builds, results),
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
        upstream = "yes" if entry["upstream"] else "no"
        others = "; ".join(
            f"{build}: " + ", ".join(f"{outcome} {count}" for outcome, count in counts.items() if count)
            for build, counts in entry["other_builds"].items()
        )
        if others:
            upstream += f" ({others})"
        lines.append(
            f"| {entry['engine']} | {cell(kind)} | {cell(' < '.join(entry['frames']) or '-')} | {builds} "
            f"| {upstream} | {entry['count']} "
            f"| `{entry['smallest']}` ({entry['smallest_size']} bytes) | {shown} |"
        )
    return lines


def format_report(report: dict) -> str:
    lines = [
        "# Triage report",
        "",
        "## Builds",
        "",
        "| Build | Inputs | Reports | Timeouts | Killed | Other exit codes | Keys | Stack overflow keys |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for build, row in report["summary"].items():
        lines.append(
            f"| {build} | {row['inputs']} | {row['reports']} | {row['timeouts']} | {row['killed']} | {row['exits']} "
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


def write_report(out: Path, sources_path: Path | None, inputs: Path | None = None) -> dict:
    """Write OUT/report.json and OUT/report.md; with INPUTS, copy the smallest input of each key."""
    builds = read_builds(out)
    sources = json.loads(sources_path.read_text(encoding="utf-8")) if sources_path else {}
    report = merge(builds, sources)
    (out / "report.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    (out / "report.md").write_text(format_report(report), encoding="utf-8")
    if inputs is not None:
        (out / "inputs").mkdir(exist_ok=True)
        for entry in report["keys"]:
            shutil.copyfile(inputs / entry["engine"] / entry["smallest"], out / "inputs" / entry["smallest"])
    return report


def parser_for() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m grammar_mutator.campaign.triage",
        description="Run inputs on a sanitizer build and group the reports.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    gather = commands.add_parser("collect", help="keep one copy of each crash file below a folder")
    gather.add_argument("root", type=Path, metavar="ROOT", help="the folder of the campaign results")
    gather.add_argument("dest", type=Path, nargs="?", metavar="DEST", help="the folder of the inputs")
    gather.add_argument("--dry-run", action="store_true", help="print the plan of each archive only")
    run = commands.add_parser("run", help="run the inputs of a folder on one build")
    run.add_argument("inputs", type=Path, metavar="INPUTS", help="the folder of the inputs")
    run.add_argument("out", type=Path, metavar="OUT", help="the folder of the results")
    run.add_argument("--build", required=True, help="the build name, <engine>-<version>")
    run.add_argument("--timeout-ms", type=int, default=5000, help="the time limit of one run (default: 5000)")
    run.add_argument("--jobs", type=int, default=0, help="the runs at the same time (default: the CPUs)")
    report = commands.add_parser("report", help="merge the build files into the report")
    report.add_argument("out", type=Path, metavar="OUT", help="the folder of the build files")
    report.add_argument("--sources", type=Path, help="a JSON file {input: [run, ...]}")
    report.add_argument("--inputs", type=Path, help="the folder of the inputs of collect")
    small = commands.add_parser("minimize", help="make an input smaller and keep its report key")
    small.add_argument("input", type=Path, metavar="INPUT", help="the input file")
    small.add_argument("out", type=Path, metavar="OUT", help="the file of the result")
    small.add_argument("--key", help="the key to keep (default: the key of INPUT)")
    small.add_argument("--timeout-ms", type=int, default=5000, help="the time limit of one run (default: 5000)")
    small.add_argument(
        "--max-runs", type=int, default=MAX_MINIMIZE_RUNS, help=f"the most runs (default: {MAX_MINIMIZE_RUNS})"
    )
    return parser


def main(argv: list) -> int:
    parser = parser_for()
    split = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:split])
    try:
        if args.command == "collect":
            if (args.dest is None) == (not args.dry_run):
                parser.error("collect needs DEST or --dry-run (not both)")
            if not args.root.is_dir():
                raise TriageError(f"{args.root} is not a folder")
            counts = collect(args.root, None if args.dry_run else args.dest)
            inputs = "" if args.dry_run else f", {counts['inputs']} inputs"
            print(
                f"[*] triage: {counts['crash_files']} crash files in {counts['archives']} archives{inputs}; "
                f"{counts['skipped']} archives skipped"
            )
        elif args.command == "run":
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
        elif args.command == "minimize":
            cmd = argv[split + 1 :]
            if not cmd:
                parser.error("minimize needs a command after --")
            if args.timeout_ms < 1 or args.max_runs < 1:
                parser.error("--timeout-ms and --max-runs must be 1 or more")
            found = run_one_input(cmd, args.input, args.timeout_ms, sanitizer_env())[1]
            if found.outcome != "report":
                raise TriageError(f"the input gives no report ({found.outcome})")
            key = args.key or found.key
            if found.key != key:
                raise TriageError(f"the input does not give the key (it gives: {found.key})")
            data, runs, limited = minimize(cmd, args.input, key, timeout_ms=args.timeout_ms, max_runs=args.max_runs)
            args.out.write_bytes(data)
            print(f"key: {key}")
            print(f"size: {args.input.stat().st_size} -> {len(data)} in {runs + 1} runs")
            if limited:
                print(f"the run limit ({args.max_runs}) stopped the minimization")
        else:
            report = write_report(args.out, args.sources, args.inputs)
            print(f"triage: {len(report['keys'])} keys in {args.out / 'report.md'}")
    except (TriageError, OSError, json.JSONDecodeError) as error:
        print(f"triage: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
