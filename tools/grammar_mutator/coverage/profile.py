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
"""Run a corpus through a source coverage build and print the coverage totals.

Usage: python -m grammar_mutator.coverage.profile CORPUS PROFDATA
           [--timeout-ms N] [--jobs N] [--llvm-profdata PATH]
           [--llvm-cov PATH] -- COMMAND...

CORPUS is a seed folder or an AFL++ queue folder. COMMAND runs one test
case, as the target command of afl-fuzz: "@@" stands for the path of the
test case. The first word of COMMAND is the coverage build. Each run writes
its own raw profile. The module merges the raw profiles into the indexed
profile PROFDATA with llvm-profdata. It then prints the run results and the
totals of llvm-cov (lines, regions, and functions). PROFDATA is replaced.

The run results: ok (exit code 0), exit (another exit code), timeout, and
signal. A run that stops at the time limit or at a signal leaves an empty
raw profile, which the merge skips. The module prints the warning of
llvm-profdata for a raw profile that it cannot read, and counts these
profiles ("unreadable profiles"). See doc/coverage.md.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Generator

from grammar_mutator.campaign.validity import run_output

# The marker of the test case path in a command, as in afl-fuzz
MARKER = "@@"
# Merge the raw profiles after this many runs, so that they do not fill the
# disk. A raw profile of JerryScript or mruby has some hundred KB.
BATCH = 256
RESULTS = ("ok", "exit", "timeout", "signal")
# A target can use the path of the test case: mruby makes a symbol of the
# script name, and a short symbol takes another path than a long one. So each
# run reads a copy with a path of one length on each machine:
# /tmp/gm-coverage/slot-NN/<8 digits>. The path does not use TMPDIR. A slot
# is the copy folder of one process (see copy_folder).
COPY_ROOT = Path("/tmp/gm-coverage")
SLOTS = 100
NAME_WIDTH = 8
# The results of the runs that write no profile
LOST = ("timeout", "signal")
KINDS = ("lines", "regions", "functions")


class CoverageError(Exception):
    pass


def corpus_files(corpus: Path) -> list:
    """Return the test cases of a seed folder or an AFL++ queue, sorted by name.

    Folders and hidden files (for example .state of AFL++) are not test cases.
    """
    return sorted(path for path in corpus.iterdir() if path.is_file() and not path.name.startswith("."))


def command_for(cmd: list, path: Path) -> list:
    """Return the command with the path of the test case in place of "@@"."""
    return [arg.replace(MARKER, str(path)) for arg in cmd]


def result_class(returncode: int | None, timed_out: bool) -> str:
    if timed_out or returncode is None:
        return "timeout"
    if returncode == 0:
        return "ok"
    if returncode < 0:
        return "signal"
    return "exit"


def merge_profiles(inputs: list, out: Path, llvm_profdata: str) -> list:
    """Merge raw and indexed profiles into the indexed profile OUT.

    OUT can be one of the inputs. An input that llvm-profdata cannot read (for
    example the profile of a process that stopped while it wrote the file)
    gives a warning on stderr. If it can read no input, OUT stays as it is.
    Return the inputs that it cannot read.
    """
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".merge-") as tmp:
        listing = Path(tmp) / "inputs.txt"
        # The weight 1 in front of each path lets a path hold a comma
        listing.write_text("".join(f"1,{path}\n" for path in inputs), encoding="utf-8")
        merged = Path(tmp) / "merged.profdata"
        proc = subprocess.run(
            [llvm_profdata, "merge", "-sparse", "--failure-mode=all", f"--input-files={listing}", "-o", str(merged)],
            capture_output=True,
            text=True,
            check=False,
        )
        # llvm-profdata names each input that it cannot read in a warning
        warnings = [line for line in proc.stderr.splitlines() if line.startswith("warning: ")]
        unreadable = [path for path in inputs if any(line.startswith(f"warning: {path}: ") for line in warnings)]
        for line in warnings:
            print(line, file=sys.stderr)
        if proc.returncode != 0:
            if len(unreadable) == len(inputs):
                return unreadable
            raise CoverageError(f"llvm-profdata merge failed: {proc.stderr.strip()}")
        os.replace(merged, out)
    return unreadable


@contextlib.contextmanager
def copy_folder() -> Generator[Path, None, None]:
    """Lock a free slot folder for the test case copies, and give its path.

    The slots are COPY_ROOT/slot-00 to slot-99. A process takes the first
    slot whose lock file it can lock, so a replay on one machine and a
    replay on another machine get the same path. The lock ends with the
    process, and the next process removes the copies that it left.
    """
    COPY_ROOT.mkdir(exist_ok=True)
    with contextlib.suppress(PermissionError):
        # Each user can make a slot. The sticky bit keeps the files of a user.
        COPY_ROOT.chmod(0o1777)
    for slot in range(SLOTS):
        folder = COPY_ROOT / f"slot-{slot:02d}"
        try:
            lock = os.open(f"{folder}.lock", os.O_CREAT | os.O_RDWR, 0o600)
        except PermissionError:
            continue
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(lock)
            continue
        try:
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir()
            yield folder
        finally:
            shutil.rmtree(folder, ignore_errors=True)
            os.close(lock)
        return
    raise CoverageError(f"no free slot for the test case copies in {COPY_ROOT}")


def make_profile(
    cmd: list,
    files: list,
    out: Path,
    *,
    timeout_ms: int,
    jobs: int,
    llvm_profdata: str,
    batch: int = BATCH,
    lost: list | None = None,
    required: bool = True,
) -> Counter:
    """Run each test case of FILES with CMD and merge the profiles into OUT.

    Each process gets its own raw profile: LLVM_PROFILE_FILE holds the index
    of the test case and the process id (%p). The profile runtime makes the
    file at the start and writes it at the exit. So a run that stops at the
    time limit or at a signal leaves an empty file. Return the count of each
    run result, and the count of the raw profiles that llvm-profdata cannot
    read ("unreadable"). If LOST is a list, add (file name, result) of each
    run that stops at the time limit or at a signal to it. If no run writes a
    profile that llvm-profdata can read, OUT does not exist: that is an error
    only if REQUIRED is true.

    Each run reads a copy of its test case with a path of one length (see
    COPY_ROOT), so that the name of a test case does not change the coverage.
    Each run also gets an empty working folder of its own in the slot folder.
    Some test cases write files to the current folder, so parallel runs must
    not share a folder.
    """
    counts: Counter = Counter(dict.fromkeys((*RESULTS, "unreadable"), 0))
    out.unlink(missing_ok=True)
    raws_folder = tempfile.TemporaryDirectory(dir=out.parent, prefix=".profraw-")
    with raws_folder as tmp, copy_folder() as copies:
        raw_dir = Path(tmp)

        def run_one(item: tuple) -> str:
            index, path = item
            copy = copies / f"{index:0{NAME_WIDTH}d}"
            work = copies / f"work-{index:0{NAME_WIDTH}d}"
            shutil.copyfile(path, copy)
            work.mkdir()
            env = {**os.environ, "LLVM_PROFILE_FILE": str(raw_dir / f"{index}-%p.profraw")}
            try:
                returncode, timed_out, _text = run_output(command_for(cmd, copy), timeout_ms, cwd=work, env=env)
            finally:
                copy.unlink()
                shutil.rmtree(work, ignore_errors=True)
            return result_class(returncode, timed_out)

        for start in range(0, len(files), batch):
            chunk = files[start : start + batch]
            with ThreadPoolExecutor(max_workers=jobs) as pool:
                results = list(pool.map(run_one, enumerate(chunk, start)))
            counts.update(results)
            if lost is not None:
                lost.extend((path.name, result) for path, result in zip(chunk, results) if result in LOST)
            raws = sorted(raw_dir.glob("*.profraw"))
            written = [raw for raw in raws if raw.stat().st_size > 0]
            if written:
                inputs = [*written, out] if out.exists() else written
                counts["unreadable"] += len(merge_profiles(inputs, out, llvm_profdata))
            for raw in raws:
                raw.unlink()
    if required and not out.exists():
        raise CoverageError("no run wrote a profile that llvm-profdata can read")
    return counts


def parse_totals(text: str) -> dict:
    """Return (covered, count) of each kind from "llvm-cov export -summary-only"."""
    data = json.loads(text)["data"][0]["totals"]
    return {kind: (data[kind]["covered"], data[kind]["count"]) for kind in KINDS}


def totals(binary: str, profdata: Path, llvm_cov: str) -> dict:
    """Return (covered, count) of the lines, regions, and functions of BINARY."""
    proc = subprocess.run(
        [llvm_cov, "export", "-summary-only", f"-instr-profile={profdata}", binary],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise CoverageError(f"llvm-cov export failed: {proc.stderr.strip()}")
    return parse_totals(proc.stdout)


def format_report(counts: Counter, sums: dict) -> str:
    runs = sum(counts[result] for result in RESULTS)
    parts = ", ".join(f"{result} {counts[result]}" for result in RESULTS)
    lines = [f"runs: {runs} ({parts})", f"unreadable profiles: {counts['unreadable']}"]
    for kind in KINDS:
        covered, count = sums[kind]
        share = f"{100 * covered / count:.2f}%" if count else "–"
        lines.append(f"{kind}: {covered} of {count} ({share})")
    return "\n".join(lines) + "\n"


def default_jobs() -> int:
    """Return the number of CPUs that this process can use."""
    try:
        return len(os.sched_getaffinity(0))
    except AttributeError:
        return os.cpu_count() or 1


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m grammar_mutator.coverage.profile",
        description="Run a corpus through a source coverage build and print the coverage totals.",
        usage="%(prog)s CORPUS PROFDATA [options] -- COMMAND...",
    )
    parser.add_argument("corpus", type=Path, help="a seed folder or an AFL++ queue folder")
    parser.add_argument("profdata", type=Path, help="the merged profile to write")
    parser.add_argument("--timeout-ms", type=int, default=5000, help="the time limit of one run (default: 5000)")
    parser.add_argument("--jobs", type=int, default=default_jobs(), help="the runs at the same time")
    parser.add_argument("--llvm-profdata", default="llvm-profdata")
    parser.add_argument("--llvm-cov", default="llvm-cov")
    split = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:split])
    cmd = argv[split + 1 :]
    if args.jobs < 1:
        parser.error("--jobs must be 1 or more")
    if args.timeout_ms < 1:
        parser.error("--timeout-ms must be 1 or more")
    if not args.corpus.is_dir():
        parser.error(f"{args.corpus} is not a folder")
    if not any(MARKER in arg for arg in cmd):
        parser.error(f'give the command after "--", with "{MARKER}" for the test case')
    # llvm-cov needs the path of the binary, not the name that PATH finds
    binary = shutil.which(cmd[0])
    if binary is None:
        parser.error(f"cannot run {cmd[0]}")
    files = corpus_files(args.corpus)
    if not files:
        parser.error(f"no test case in {args.corpus}")
    args.profdata.parent.mkdir(parents=True, exist_ok=True)
    try:
        counts = make_profile(
            cmd,
            files,
            args.profdata,
            timeout_ms=args.timeout_ms,
            jobs=args.jobs,
            llvm_profdata=args.llvm_profdata,
        )
        sums = totals(binary, args.profdata, args.llvm_cov)
    except CoverageError as error:
        print(f"coverage.profile: {error}", file=sys.stderr)
        return 1
    sys.stdout.write(format_report(counts, sums))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
