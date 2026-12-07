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
"""Replay a corpus through a source coverage build and write the coverage reports.

Usage: python -m grammar_mutator.coverage.replay run CORPUS OUT
           [--seeds DIR | --seeds-profile PROFDATA] [--exclude FILE]
           [--timeout-ms N] [--jobs N] [--llvm-profdata PATH]
           [--llvm-cov PATH] -- COMMAND...
       python -m grammar_mutator.coverage.replay diff BINARY A B
           [--names NAME_A NAME_B] [--exclude FILE] [--llvm-cov PATH]
           [--json FILE]
       python -m grammar_mutator.coverage.replay summary FOLDER

run      Run each test case of CORPUS (a seed folder or an AFL++ queue) with
         COMMAND, as profile.py does, one stage of the queue after the
         other. Write the merged profile OUT/corpus.profdata and the reports
         OUT/coverage.json and OUT/coverage.md. --seeds also replays a seed
         folder (OUT/seeds.profdata); --seeds-profile reads the profile of
         an earlier seed replay. The reports then give the coverage above
         the seeds. --exclude names the exclude list of the target.
         Each run reads a copy of the test case with a name of one length
         in a temporary folder, because the target can use the name.
diff     Compare the profiles A and B of BINARY: the covered regions and
         functions of both, only of A, and only of B.
summary  Print a Markdown table of FOLDER/*/coverage.json.

See doc/coverage.md.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Callable

from grammar_mutator.coverage.profile import (
    KINDS,
    MARKER,
    RESULTS,
    CoverageError,
    corpus_files,
    default_jobs,
    make_profile,
    merge_profiles,
)
from grammar_mutator.coverage.report import (
    Runs,
    Stage,
    build_report,
    diff_report,
    export,
    format_diff,
    format_report,
    group_by_stage,
    read_exclude,
    share,
    summary,
    unused_paths,
)

# The width of the names of the test case copies. A target can use the path
# of the test case: mruby makes a symbol of the script name, and a short
# symbol takes another path than a long one. So each run reads a copy with a
# path of one length, <temporary folder>/<8 digits>.
NAME_WIDTH = 8


def stage(files: list, folder: Path) -> tuple:
    """Copy FILES to FOLDER with names of one length.

    Return the paths of the copies, and the name of each original by the
    name of its copy.
    """
    copies = []
    names = {}
    for index, path in enumerate(files):
        copy = folder / f"{index:0{NAME_WIDTH}d}"
        shutil.copyfile(path, copy)
        copies.append(copy)
        names[copy.name] = path.name
    return copies, names


def replay_group(run: Callable, files: list, out: Path) -> tuple:
    """Replay FILES into the profile OUT. Return the runs, and True if OUT exists.

    RUN(FILES, OUT, LOST) runs the test cases as make_profile does. A group in
    which every run stops at the time limit or at a signal has no profile.
    That is not an error.
    """
    lost: list = []
    try:
        counts = run(files, out, lost)
    except CoverageError:
        if len(lost) < len(files):
            raise
        return Runs(len(files), Counter(result for _name, result in lost), lost), False
    return Runs(len(files), counts, lost), True


def replay(
    corpus: Path,
    out: Path,
    cmd: list,
    *,
    binary: str,
    seeds: Path | None = None,
    seeds_profile: Path | None = None,
    exclude: list | None = None,
    timeout_ms: int,
    jobs: int,
    llvm_profdata: str,
    llvm_cov: str,
) -> dict:
    """Replay CORPUS by stage, write the profiles and the reports to OUT, and return the report."""
    files = corpus_files(corpus)
    if not files:
        raise CoverageError(f"no test case in {corpus}")
    out.mkdir(parents=True, exist_ok=True)

    def run(group: list, profile: Path, lost: list) -> Counter:
        # The temporary folders of tempfile have names of one length
        with tempfile.TemporaryDirectory(prefix="gm-replay-") as tmp:
            copies, names = stage(group, Path(tmp))
            lost_copies: list = []
            try:
                return make_profile(
                    cmd,
                    copies,
                    profile,
                    timeout_ms=timeout_ms,
                    jobs=jobs,
                    llvm_profdata=llvm_profdata,
                    lost=lost_copies,
                )
            finally:
                lost.extend((names[name], result) for name, result in lost_copies)

    stages = []
    corpus_profile = out / "corpus.profdata"
    with tempfile.TemporaryDirectory(dir=out, prefix=".stages-") as tmp:
        profiles = []
        for index, (label, group) in enumerate(group_by_stage(files).items()):
            profile = Path(tmp) / f"{index}.profdata"
            runs, written = replay_group(run, group, profile)
            if written:
                profiles.append(profile)
            stages.append(Stage(label, runs, export(binary, profile, llvm_cov) if written else None))
        if not profiles:
            raise CoverageError("no run wrote a profile")
        corpus_profile.unlink(missing_ok=True)
        merge_profiles(profiles, corpus_profile, llvm_profdata)
    seed_runs = None
    seed_coverage = None
    if seeds is not None:
        seed_files = corpus_files(seeds)
        if not seed_files:
            raise CoverageError(f"no test case in {seeds}")
        lost: list = []
        counts = run(seed_files, out / "seeds.profdata", lost)
        seed_runs = Runs(len(seed_files), counts, lost)
        seed_coverage = export(binary, out / "seeds.profdata", llvm_cov)
    elif seeds_profile is not None:
        seed_coverage = export(binary, seeds_profile, llvm_cov)
    coverage = export(binary, corpus_profile, llvm_cov)
    for path in unused_paths(exclude or [], coverage):
        print(f"coverage.replay: warning: the excluded path {path} matches no file", file=sys.stderr)
    report = build_report(cmd, timeout_ms, coverage, stages, seed_coverage, seed_runs, exclude or [])
    (out / "coverage.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    (out / "coverage.md").write_text(format_report(report), encoding="utf-8")
    return report


def format_short(report: dict) -> str:
    """Return the runs and the totals of a report in a few lines."""
    runs = report["corpus"]
    parts = ", ".join(f"{result} {runs['runs'][result]}" for result in RESULTS)
    lines = [f"corpus: {runs['files']} test cases ({parts})"]
    for scope, scoped in report["scopes"].items():
        totals = scoped["totals"]["corpus"]
        lines.append(f"{scope} files: " + ", ".join(f"{kind} {share(totals[kind])}" for kind in KINDS))
        above = scoped["above_seeds"]
        if above is not None:
            lines.append(f"{scope} files above the seeds: regions {above['regions']}, functions {above['functions']}")
    return "\n".join(lines) + "\n"


def parser_for() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m grammar_mutator.coverage.replay",
        description="Replay a corpus through a source coverage build and write the coverage reports.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", usage="%(prog)s CORPUS OUT [options] -- COMMAND...")
    run.add_argument("corpus", type=Path, help="a seed folder or an AFL++ queue folder")
    run.add_argument("out", type=Path, help="the folder of the profiles and the reports")
    seeds = run.add_mutually_exclusive_group()
    seeds.add_argument("--seeds", type=Path, help="also replay this seed folder")
    seeds.add_argument("--seeds-profile", type=Path, help="the profile of an earlier seed replay")
    run.add_argument("--exclude", type=Path, help="the exclude list of the target")
    run.add_argument("--timeout-ms", type=int, default=5000, help="the time limit of one run (default: 5000)")
    run.add_argument("--jobs", type=int, default=default_jobs(), help="the runs at the same time")
    run.add_argument("--llvm-profdata", default="llvm-profdata")
    run.add_argument("--llvm-cov", default="llvm-cov")

    compare = commands.add_parser("diff")
    compare.add_argument("binary", help="the coverage build")
    compare.add_argument("a", type=Path, help="the profile of corpus A")
    compare.add_argument("b", type=Path, help="the profile of corpus B")
    compare.add_argument("--names", nargs=2, metavar=("NAME_A", "NAME_B"), help="the names of A and B")
    compare.add_argument("--exclude", type=Path, help="the exclude list of the target")
    compare.add_argument("--llvm-cov", default="llvm-cov")
    compare.add_argument("--json", type=Path, help="also write the difference to this JSON file")

    table = commands.add_parser("summary")
    table.add_argument("folder", type=Path, help="the folder with one subfolder for each report")
    return parser


def main(argv: list) -> int:
    parser = parser_for()
    split = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:split])
    try:
        if args.command == "summary":
            sys.stdout.write(summary(args.folder))
            return 0
        exclude = read_exclude(args.exclude) if args.exclude else []
        if args.command == "diff":
            names = tuple(args.names) if args.names else (args.a.name, args.b.name)
            report = diff_report(
                export(args.binary, args.a, args.llvm_cov), export(args.binary, args.b, args.llvm_cov), names, exclude
            )
            if args.json:
                args.json.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
            sys.stdout.write(format_diff(report))
            return 0
        cmd = argv[split + 1 :]
        if not any(MARKER in arg for arg in cmd):
            parser.error(f'give the command after "--", with "{MARKER}" for the test case')
        binary = shutil.which(cmd[0])
        if binary is None:
            parser.error(f"cannot run {cmd[0]}")
        report = replay(
            args.corpus,
            args.out,
            cmd,
            binary=binary,
            seeds=args.seeds,
            seeds_profile=args.seeds_profile,
            exclude=exclude,
            timeout_ms=args.timeout_ms,
            jobs=args.jobs,
            llvm_profdata=args.llvm_profdata,
            llvm_cov=args.llvm_cov,
        )
    except (CoverageError, OSError) as error:
        print(f"coverage.replay: {error}", file=sys.stderr)
        return 1
    sys.stdout.write(format_short(report))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
