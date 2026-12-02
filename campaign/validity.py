#!/usr/bin/env python3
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

Usage: validity.py sample SEED_DIR COUNT RNG_SEED DEST
       validity.py classify TARGET OUT_DIR RESULTS_TSV [--timeout-ms N]
                   [--jobs N] [--jerry PATH] [--shims PATH] [--mruby PATH]
       validity.py -h | --help

sample    Copy COUNT seeds of SEED_DIR to DEST. The choice depends only on
          the names and RNG_SEED, so it is the same on each run.
classify  Run each file of OUT_DIR/outputs.tsv (the list of the outputs mode
          of the benchmark program) in the target TARGET (js or ruby). Write
          one line for each file to RESULTS_TSV: the stage, the path, the
          result class, and the message.

The result classes: ok, the name of the error (for example SyntaxError),
error-other (an error without a name), exit<E> (another exit code),
timeout, and signal<N>.
"""

from __future__ import annotations

import argparse
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, NamedTuple

# Keep at most this much of the text that a target prints
OUTPUT_LIMIT = 64 * 1024
# The largest length of a message in the results file
MESSAGE_LIMIT = 200

DEFAULT_PATHS = {
    "jerry": "/opt/jerryscript-3.0.0/build/bin/jerry",
    "shims": "/work/seeds/shims.js",
    "mruby": "/opt/mruby-4.0.0/bin/mruby",
}


class Target(NamedTuple):
    """How to run one output in a target and how to read its error."""

    command: Callable[[str, dict], list]
    # The class and the line of an error (exit code 1), or None
    error: Callable[[list], tuple | None]
    # The message without the file path and the position
    normalize: Callable[[str], str]


JS_EXCEPTION = re.compile(r"Unhandled exception: (\w+)")
JS_PREFIX = "Unhandled exception: "
JS_POSITION = re.compile(r"\s*\[[^\]]*:\d+(?::\d+)?\]$")
RUBY_CLASS = re.compile(r"\((\w+)\)$")
RUBY_POSITION = re.compile(r"^\S+?:\d+(?::\d+)?: ")


def js_error(lines: list) -> tuple | None:
    for line in lines:
        match = JS_EXCEPTION.search(line)
        if match:
            return match.group(1), line
    return None


def js_normalize(message: str) -> str:
    if message.startswith(JS_PREFIX):
        message = message[len(JS_PREFIX) :]
    return JS_POSITION.sub("", message)


def ruby_error(lines: list) -> tuple | None:
    # mruby prints a syntax error without the class name
    for line in lines:
        if "syntax error" in line:
            return "SyntaxError", line
    for line in reversed(lines):
        match = RUBY_CLASS.search(line.rstrip())
        if match:
            return match.group(1), line
    return None


def ruby_normalize(message: str) -> str:
    return RUBY_POSITION.sub("", message)


TARGETS = {
    "js": Target(
        command=lambda file, paths: [paths["jerry"], paths["shims"], file],
        error=js_error,
        normalize=js_normalize,
    ),
    "ruby": Target(
        command=lambda file, paths: [paths["mruby"], file],
        error=ruby_error,
        normalize=ruby_normalize,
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


def run_output(cmd: list, timeout_ms: int) -> tuple:
    """Run one command in its own process group.

    Return the exit code (negative for a signal, None after the time limit),
    whether the time limit stopped it, and the start of its output.
    """
    with tempfile.TemporaryFile() as out:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        timed_out = False
        try:
            returncode = proc.wait(timeout=timeout_ms / 1000)
        except subprocess.TimeoutExpired:
            timed_out = True
            returncode = None
        # Stop the process and the children that it started
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()
        out.seek(0)
        data = out.read(OUTPUT_LIMIT)
    return returncode, timed_out, data.decode("utf-8", errors="replace")


def sample_seeds(seed_dir: Path, count: int, rng_seed: int, dest: Path) -> list:
    """Copy COUNT seeds to DEST. Return the chosen names, sorted."""
    names = sorted(
        p.name for p in seed_dir.iterdir() if p.is_file() and not p.name.startswith(".")
    )
    if count >= len(names):
        chosen = names
    else:
        chosen = random.Random(rng_seed).sample(names, count)
    dest.mkdir(parents=True, exist_ok=True)
    for name in chosen:
        shutil.copyfile(seed_dir / name, dest / name)
    return sorted(chosen)


def classify_dir(
    target: str, out_dir: Path, results: Path, timeout_ms: int, jobs: int, paths: dict
) -> None:
    """Run each output of OUT_DIR/outputs.tsv and write the results file."""
    entries = [
        line.split("\t")
        for line in (out_dir / "outputs.tsv").read_text(encoding="utf-8").splitlines()
        if line
    ]
    merged = {**DEFAULT_PATHS, **paths}

    def run_one(entry: list) -> str:
        stage, rel = entry[0], entry[1]
        cmd = TARGETS[target].command(str(out_dir / rel), merged)
        returncode, timed_out, text = run_output(cmd, timeout_ms)
        cls, message = classify(target, returncode, timed_out, text)
        return f"{stage}\t{rel}\t{cls}\t{message}\n"

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        lines = list(pool.map(run_one, entries))
    results.write_text("".join(lines), encoding="utf-8")


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(
        prog="validity.py", description="The validity check of the mutator outputs."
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
    run.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    for name, path in DEFAULT_PATHS.items():
        run.add_argument(f"--{name}", default=path)

    args = parser.parse_args(argv)
    if args.command == "sample":
        sample_seeds(args.seed_dir, args.count, args.rng_seed, args.dest)
        return 0
    paths = {name: getattr(args, name) for name in DEFAULT_PATHS}
    classify_dir(args.target, args.out_dir, args.results, args.timeout_ms, args.jobs, paths)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
