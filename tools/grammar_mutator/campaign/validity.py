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
"""The validity check of the mutator outputs.

Usage: python -m grammar_mutator.campaign.validity sample SEED_DIR COUNT RNG_SEED DEST
       python -m grammar_mutator.campaign.validity classify TARGET OUT_DIR RESULTS_TSV
           [--timeout-ms N] [--jobs N] [--jerry PATH] [--shims PATH]
           [--mruby PATH] [--qjs PATH]
       python -m grammar_mutator.campaign.validity report RESULT_DIR [--check]
       python -m grammar_mutator.campaign.validity targets [--only LIST]
       python -m grammar_mutator.campaign.validity -h | --help

sample    Copy COUNT seeds of SEED_DIR to DEST. The choice depends only on
          the names and RNG_SEED, so it is the same on each run.
classify  Run each file of OUT_DIR/outputs.tsv (the list of the outputs mode
          of the benchmark program) in the target TARGET (js, ruby, or
          qjs). Write one line for each file to RESULTS_TSV: the stage, the
          path, the result class, and the message. --jobs runs that many
          files at the same time (default: the CPUs that the process may
          use).
report    Write the generated part of RESULT_DIR/README.md from the
          results-<target>.tsv files and settings.txt of the folder. With
          --check, write nothing, and exit with 1 if the README is missing
          or not up to date.
targets   Print the name, the grammar, and the mutator build of each
          target, one line each. --only keeps the targets of LIST (names
          separated by commas), in the order of the table.

The result classes: ok, the name of the error (for example SyntaxError),
error-other (an error without a name), exit<E> (another exit code),
timeout, and signal<N>.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, NamedTuple

# Keep at most this much of the text that a target prints
OUTPUT_LIMIT = 64 * 1024
# After the end of a target, wait at most this long for the end of its
# output. A process that left the process group can keep the pipe open.
READER_WAIT_S = 2
# The prefix of the lines of the mutator settings (--env) in settings.txt
ENV_PREFIX = "env_"
# The largest length of a message in the results file
MESSAGE_LIMIT = 200

DEFAULT_PATHS = {
    "jerry": "/opt/jerryscript-3.0.0/build/bin/jerry",
    "shims": "/work/seeds/shims.js",
    "mruby": "/opt/mruby-4.0.0/bin/mruby",
    "qjs": "/opt/quickjs-2788d71e/qjs",
}


class Target(NamedTuple):
    """How to run one output in a target and how to read its error.

    A new target needs one entry in TARGETS, and the campaign image must
    have the target and the mutator of its grammar.
    """

    command: Callable[[str, dict], list]
    # The class and the line of an error (exit code 1), or None
    error: Callable[[list], tuple | None]
    # The message without the file path and the position
    normalize: Callable[[str], str]
    # The heading of the target in the report
    title: str
    # The grammar name of the mutator build in the image:
    # /opt/gm-<build>/src/benchmark/benchmark-<grammar>. For Ruby,
    # in-container.sh selects /opt/gm-ruby or /opt/gm-ruby-g4 (--ruby-grammar).
    grammar: str
    # The folder name of the mutator build in the image, if it is not the
    # target name: two targets of one language share a build
    build: str = ""


# An error object prints its name, then ":", a position, or the line end.
# A thrown value of another kind (for example 42 or a string) has no name.
JS_EXCEPTION = re.compile(r"Unhandled exception: ([A-Z]\w*)(?=:|\s*\[|\s*$)")
JS_PREFIX = "Unhandled exception: "
JS_POSITION = re.compile(r"\s*\[[^\]]*:\d+(?::\d+)?\]$")
# JerryScript cuts a message at 63 characters, so the position can end in
# the middle: "... [recursive/s0"
JS_CUT_POSITION = re.compile(r"\s+\[[\w./-]*(?::\d*)*$")
# A parse error of the file: "file:2:0: syntax error, ..."
RUBY_SYNTAX = re.compile(r"^[^:\s]+:\d+:\d+: syntax error")
RUBY_CLASS = re.compile(r"\((\w+)\)$")
# An exception with no message: "file:3: RuntimeError"
RUBY_BARE = re.compile(r"^[^:\s]+:\d+: ([A-Z]\w*)$")
# An mruby parse error without the words "syntax error", for example
# "file:6:20: duplicated argument name". Ruby raises it as a SyntaxError.
RUBY_PARSE = re.compile(r"^[^:\s]+:\d+:\d+: ")
RUBY_POSITION = re.compile(r"^\S+?:\d+(?::\d+)?: ")
# qjs prints an uncaught exception as a string. For an error object, the
# lines of its stack trace follow. A message can have more than one line.
QJS_EXCEPTION = re.compile(r"^([A-Z]\w*)(?=:|\s*$)")
QJS_STACK = "    at "
# The error classes of QuickJS. The parser throws some syntax errors with an
# empty stack trace.
QJS_CLASS = re.compile(
    r"^(Error|EvalError|RangeError|ReferenceError|SyntaxError|TypeError|URIError|AggregateError|InternalError)"
    r"(?=:|\s*$)"
)


def js_error(lines: list) -> tuple | None:
    for line in lines:
        match = JS_EXCEPTION.search(line)
        if match:
            return match.group(1), line
    return None


def js_normalize(message: str) -> str:
    if message.startswith(JS_PREFIX):
        message = message[len(JS_PREFIX) :]
    return JS_CUT_POSITION.sub("", JS_POSITION.sub("", message))


def ruby_error(lines: list) -> tuple | None:
    # mruby prints a syntax error without the class name
    for line in lines:
        if RUBY_SYNTAX.match(line):
            return "SyntaxError", line
    for line in reversed(lines):
        match = RUBY_CLASS.search(line.rstrip())
        if match:
            return match.group(1), line
    for line in reversed(lines):
        match = RUBY_BARE.match(line.rstrip())
        if match:
            return match.group(1), line
    for line in lines:
        if RUBY_PARSE.match(line):
            return "SyntaxError", line
    return None


def ruby_normalize(message: str) -> str:
    return RUBY_POSITION.sub("", message)


def qjs_error(lines: list) -> tuple | None:
    # The name is on the last line with a name before the first stack line.
    # With no stack line, the error is the first line that is not empty, and
    # its empty stack trace follows it. Only an error class of QuickJS counts
    # there. A thrown value of another kind has no stack trace.
    for end, line in enumerate(lines):
        if line.startswith(QJS_STACK):
            for name_line in reversed(lines[:end]):
                match = QJS_EXCEPTION.match(name_line)
                if match:
                    return match.group(1), name_line
            return None
    first = next((i for i, line in enumerate(lines) if line.strip()), None)
    if first is None or first + 1 >= len(lines) or lines[first + 1].strip():
        return None
    match = QJS_CLASS.match(lines[first])
    return (match.group(1), lines[first]) if match else None


def qjs_normalize(message: str) -> str:
    # The message has no position: it is on the stack lines
    return message


TARGETS = {
    "js": Target(
        command=lambda file, paths: [paths["jerry"], paths["shims"], file],
        error=js_error,
        normalize=js_normalize,
        title="JavaScript (JerryScript)",
        grammar="javascript",
    ),
    "ruby": Target(
        command=lambda file, paths: [paths["mruby"], file],
        error=ruby_error,
        normalize=ruby_normalize,
        title="Ruby (mruby)",
        grammar="ruby",
    ),
    "qjs": Target(
        command=lambda file, paths: [paths["qjs"], "--script", "-I", paths["shims"], file],
        error=qjs_error,
        normalize=qjs_normalize,
        title="JavaScript (QuickJS)",
        grammar="javascript",
        build="js",
    ),
}


def clean(line: str) -> str:
    """Make a line one TSV field: no control characters, at most 200 long."""
    text = "".join(" " if ord(c) < 32 or ord(c) == 127 else c for c in line)
    return text.strip()[:MESSAGE_LIMIT]


def first_line(lines: list) -> str:
    for line in lines:
        if line.strip():
            return line
    return ""


def classify(target: str, returncode: int | None, timed_out: bool, text: str) -> tuple:
    """Return the class and the message of one run."""
    if timed_out:
        return "timeout", ""
    if returncode == 0:
        return "ok", ""
    lines = text.splitlines()
    if returncode is not None and returncode < 0:
        return f"signal{-returncode}", clean(first_line(lines))
    if returncode == 1:
        found = TARGETS[target].error(lines)
        if found:
            return found[0], clean(found[1])
        return "error-other", clean(first_line(lines))
    return f"exit{returncode}", clean(first_line(lines))


def normalize(target: str, message: str) -> str:
    """Return the message without the file path and the position."""
    return TARGETS[target].normalize(message)


def run_output(
    cmd: list,
    timeout_ms: int,
    cwd: Path | None = None,
    env: dict | None = None,
    *,
    keep_stdout: bool = True,
    keep_tail: bool = False,
) -> tuple:
    """Run one command in its own process group, in the folder CWD.

    ENV is the environment of the command (default: the environment of
    this process). Return the exit code (negative for a signal, None after
    the time limit), whether the time limit stopped it, and the start of its
    output. The output is stdout and stderr, or only stderr if KEEP_STDOUT
    is false (stdout then goes to /dev/null). With KEEP_TAIL, the end of the
    output stays in place of its start (a sanitizer report comes last).
    """
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE if keep_stdout else subprocess.DEVNULL,
        stderr=subprocess.STDOUT if keep_stdout else subprocess.PIPE,
        start_new_session=True,
        cwd=cwd,
        env=env,
    )
    kept = bytearray()
    stdout = proc.stdout if keep_stdout else proc.stderr
    assert stdout is not None  # a PIPE

    # Read all output, so that the target never waits for the pipe, but
    # keep only the first OUTPUT_LIMIT bytes. Nothing goes to a file.
    def drain() -> None:
        fd = stdout.fileno()
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                return
            if keep_tail:
                kept.extend(chunk)
                del kept[: max(0, len(kept) - OUTPUT_LIMIT)]
                continue
            room = OUTPUT_LIMIT - len(kept)
            if room > 0:
                kept.extend(chunk[:room])

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    timed_out = False
    try:
        returncode = proc.wait(timeout=timeout_ms / 1000)
    except subprocess.TimeoutExpired:
        timed_out = True
        returncode = None
    # Stop the process and the children that it started
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()
    reader.join(timeout=READER_WAIT_S)
    if not reader.is_alive():
        stdout.close()
    return returncode, timed_out, bytes(kept).decode("utf-8", errors="replace")


def sample_names(names: list, count: int, rng_seed: int) -> list:
    """Return COUNT of the sorted NAMES. The choice depends only on the names
    and RNG_SEED."""
    return names if count >= len(names) else random.Random(rng_seed).sample(names, count)


def sample_seeds(seed_dir: Path, count: int, rng_seed: int, dest: Path) -> list:
    """Copy COUNT seeds to DEST. Return the chosen names, sorted."""
    names = sorted(p.name for p in seed_dir.iterdir() if p.is_file() and not p.name.startswith("."))
    chosen = sample_names(names, count, rng_seed)
    dest.mkdir(parents=True, exist_ok=True)
    for name in chosen:
        shutil.copyfile(seed_dir / name, dest / name)
    return sorted(chosen)


def default_jobs() -> int:
    """The number of CPUs that this process may use.

    In a container with fewer CPUs, os.cpu_count() counts all CPUs of the
    host. More runs at the same time then give more timeouts.
    """
    try:
        return len(os.sched_getaffinity(0)) or 1
    except (AttributeError, OSError):
        # macOS has no sched_getaffinity
        return os.cpu_count() or 1


def classify_dir(target: str, out_dir: Path, results: Path, timeout_ms: int, jobs: int, paths: dict) -> None:
    """Run each output of OUT_DIR/outputs.tsv and write the results file."""
    entries = [line.split("\t") for line in (out_dir / "outputs.tsv").read_text(encoding="utf-8").splitlines() if line]
    # The target runs in OUT_DIR with the relative path of the output, so
    # that a message does not hold the folder. The tool paths must be
    # absolute for that.
    merged = {name: os.path.abspath(path) for name, path in {**DEFAULT_PATHS, **paths}.items()}

    def run_one(entry: list) -> str:
        stage, rel = entry[0], entry[1]
        cmd = TARGETS[target].command(rel, merged)
        returncode, timed_out, text = run_output(cmd, timeout_ms, cwd=out_dir)
        cls, message = classify(target, returncode, timed_out, text)
        return f"{stage}\t{rel}\t{cls}\t{message}\n"

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        lines = list(pool.map(run_one, entries))
    results.write_text("".join(lines), encoding="utf-8")


# The report

START_MARKER = "<!-- validity.py: start of the generated part -->"
END_MARKER = "<!-- validity.py: end of the generated part -->"
PLACEHOLDER = "Write this section by hand."
SKELETON = """\
# Validity check {title}

## What it measured

{placeholder}

## Commands

{placeholder}

## Notes

{placeholder}

{block}
"""

# The token row shows only for a check with token outputs (TOKEN_MUTATION_STEPS)
STAGES = ("seed", "rules", "random", "recursive", "splice", "token", "trim")
# A named error class with at least this share of the outputs (not the
# seeds) of a target gets its own column
MIN_SHARE = 0.01
MESSAGE_CLASSES = 3
MESSAGES_PER_CLASS = 10
NO_VALUE = "—"


class ReportError(Exception):
    pass


def read_settings(folder: Path) -> dict:
    settings = {}
    path = folder / "settings.txt"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition(":")
            if sep:
                settings[key.strip()] = value.strip()
    return settings


def read_results(path: Path) -> list:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line:
            fields = line.split("\t")
            if len(fields) != 4:
                raise ReportError(f"{path}: a line does not have 4 fields")
            rows.append(fields)
    return rows


def outputs_counts(line: str) -> dict:
    """The key=value pairs of the outputs line of the benchmark program."""
    return dict(word.split("=", 1) for word in line.split() if "=" in word)


def is_error(cls: str) -> bool:
    return cls not in ("ok", "timeout") and not cls.startswith("signal")


def is_named(cls: str) -> bool:
    return is_error(cls) and cls != "error-other" and not cls.startswith("exit")


def cell(part: int, total: int) -> str:
    return f"{100 * part / total:.1f}%" if total else NO_VALUE


def md_escape(text: str) -> str:
    """Make a message show as it is in a Markdown table cell."""
    out = []
    for char in text:
        if char in "\\|`*_[]":
            out.append("\\" + char)
        elif char == "<":
            out.append("&lt;")
        elif char == ">":
            out.append("&gt;")
        else:
            out.append(char)
    return "".join(out)


def table(header: list, rows: list) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def render_target(target: str, title: str, rows: list, settings: dict) -> str:
    outputs = [r for r in rows if r[0] != "seed"]
    total = len(outputs)
    counts = {}
    for row in outputs:
        counts[row[2]] = counts.get(row[2], 0) + 1
    named = sorted(
        (c for c in counts if is_named(c) and counts[c] >= MIN_SHARE * total),
        key=lambda c: (-counts[c], c),
    )
    header = ["Stage", "Outputs", "OK", *named, "Other error", "Timeout", "Signal"]

    def row_cells(name: str, group: list) -> list:
        n = len(group)
        classes = [r[2] for r in group]
        other = sum(1 for c in classes if is_error(c) and c not in named)
        cells = [name, f"{n:,}", cell(classes.count("ok"), n)]
        cells += [cell(classes.count(c), n) for c in named]
        cells += [
            cell(other, n),
            cell(classes.count("timeout"), n),
            cell(sum(1 for c in classes if c.startswith("signal")), n),
        ]
        return cells

    made = outputs_counts(settings.get(f"outputs_{target}", ""))
    shown = [s for s in STAGES if s != "token" or "token" in made or any(r[0] == s for r in rows)]
    table_rows = [row_cells(stage, [r for r in rows if r[0] == stage]) for stage in shown]
    table_rows.append(row_cells("all", outputs))

    not_written = f"empty outputs not written: {made.get('empty', NO_VALUE)}"
    # A newer outputs record also counts the outputs that the mutator dropped
    if "dropped" in made:
        not_written += f"; outputs that the mutator dropped: {made['dropped']}"
    parts = [
        f"## {title}",
        (
            f"Seeds: {made.get('seeds', NO_VALUE)}, with a tree: {made.get('trees', NO_VALUE)}. "
            f"Outputs: {total:,} ({not_written})."
        ),
        table(header, table_rows),
    ]

    signals = [r for r in rows if r[2].startswith("signal")]
    if signals:
        parts.append(
            "Outputs that gave a signal (a crash of the target):\n\n"
            + "\n".join(f"- `{r[0]}` `{r[1]}` ({r[2]})" for r in signals)
        )
    else:
        parts.append("No output gave a signal.")

    errors = sorted((c for c in counts if is_error(c)), key=lambda c: (-counts[c], c))[:MESSAGE_CLASSES]
    for cls in errors:
        messages = {}
        for row in outputs:
            if row[2] == cls:
                text = normalize(target, row[3]) or NO_VALUE
                messages[text] = messages.get(text, 0) + 1
        top = sorted(messages.items(), key=lambda item: (-item[1], item[0]))
        top = top[:MESSAGES_PER_CLASS]
        parts.append(
            f"### Common messages: {cls}\n\n" + table(["Count", "Message"], [[f"{n:,}", md_escape(m)] for m, n in top])
        )
    return "\n\n".join(parts)


def render(folder: Path) -> str:
    """Return the generated part of the README of a result folder."""
    folder = Path(folder)
    settings = read_settings(folder)
    setting_rows = [
        ["Seeds for each target", settings.get("sample", NO_VALUE)],
        ["Random seed", settings.get("rng_seed", NO_VALUE)],
        ["Outputs for each stage and seed", settings.get("steps", NO_VALUE)],
        ["Trim steps for each seed", settings.get("trims", NO_VALUE)],
        ["Time limit (ms)", settings.get("timeout_ms", NO_VALUE)],
    ]
    # The mutator settings of --env (env_<NAME> lines), only if the check had
    # some
    setting_rows += [
        [f"Mutator setting {md_escape(key.removeprefix(ENV_PREFIX))}", md_escape(value)]
        for key, value in settings.items()
        if key.startswith(ENV_PREFIX)
    ]
    parts = ["## Settings", table(["Setting", "Value"], setting_rows)]
    found = False
    for target, spec in TARGETS.items():
        path = folder / f"results-{target}.tsv"
        if path.exists():
            found = True
            parts.append(render_target(target, spec.title, read_results(path), settings))
    if not found:
        raise ReportError(f"{folder}: no results-<target>.tsv file")
    return "\n\n".join(parts) + "\n"


def expected_readme(folder: Path) -> str:
    folder = Path(folder)
    block = f"{START_MARKER}\n\n{render(folder)}\n{END_MARKER}"
    path = folder / "README.md"
    if not path.exists():
        return SKELETON.format(title=folder.resolve().name, placeholder=PLACEHOLDER, block=block)
    with open(path, encoding="utf-8", newline="") as handle:
        text = handle.read()
    if text.count(START_MARKER) != 1 or text.count(END_MARKER) != 1:
        raise ReportError(f"{path}: need exactly one start marker and one end marker")
    begin = text.index(START_MARKER)
    end = text.index(END_MARKER)
    if end < begin:
        raise ReportError(f"{path}: the end marker is before the start marker")
    return text[:begin] + block + text[end + len(END_MARKER) :]


def update_readme(folder: Path, check: bool) -> int:
    """Write README.md, or with CHECK, return 1 if it is not up to date."""
    path = Path(folder) / "README.md"
    try:
        wanted = expected_readme(folder)
    except (ReportError, OSError) as exc:
        print(f"validity.py: {exc}", file=sys.stderr)
        return 1
    if check:
        current = None
        if path.exists():
            with open(path, encoding="utf-8", newline="") as handle:
                current = handle.read()
        if current != wanted:
            print(f"validity.py: {path} is not up to date", file=sys.stderr)
            return 1
        return 0
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(wanted)
    return 0


def target_list(text: str) -> set:
    """Return the target names of TEXT (separated by commas). Each name must
    be a target of TARGETS, once."""
    names = text.split(",")
    for name in names:
        if name not in TARGETS:
            raise argparse.ArgumentTypeError(f"unknown target {name!r} (targets: {', '.join(TARGETS)})")
    if len(set(names)) != len(names):
        raise argparse.ArgumentTypeError(f"a target is in {text!r} more than once")
    return set(names)


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m grammar_mutator.campaign.validity", description="The validity check of the mutator outputs."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    sample = commands.add_parser("sample", help="choose and copy the seeds")
    sample.add_argument("seed_dir", type=Path)
    sample.add_argument("count", type=int)
    sample.add_argument("rng_seed", type=int)
    sample.add_argument("dest", type=Path)

    run = commands.add_parser("classify", help="run and classify the outputs")
    run.add_argument("target", choices=sorted(TARGETS))
    run.add_argument("out_dir", type=Path)
    run.add_argument("results", type=Path)
    run.add_argument("--timeout-ms", type=int, default=1000)
    run.add_argument("--jobs", type=int, default=default_jobs())
    for name, path in DEFAULT_PATHS.items():
        run.add_argument(f"--{name}", default=path)

    targets = commands.add_parser("targets", help="print the name, grammar, and build of each target")
    targets.add_argument("--only", type=target_list, help="the targets, separated by commas (default: all)")

    report = commands.add_parser("report", help="write the README of a result")
    report.add_argument("result_dir", type=Path)
    report.add_argument("--check", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "targets":
        for name, spec in TARGETS.items():
            if args.only is None or name in args.only:
                print(f"{name} {spec.grammar} {spec.build or name}")
        return 0
    if args.command == "report":
        return update_readme(args.result_dir, args.check)
    if args.command == "sample":
        sample_seeds(args.seed_dir, args.count, args.rng_seed, args.dest)
        return 0
    paths = {name: getattr(args, name) for name in DEFAULT_PATHS}
    classify_dir(args.target, args.out_dir, args.results, args.timeout_ms, args.jobs, paths)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
