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
           [--seeds DIR | --seeds-profile PROFDATA]
           [--exclude FILE [--exclude-strict]]
           [--timeout-ms N] [--jobs N] [--llvm-profdata PATH]
           [--llvm-cov PATH] -- COMMAND...
       python -m grammar_mutator.coverage.replay diff BINARY A B
           [--names NAME_A NAME_B] [--exclude FILE] [--llvm-cov PATH]
           [--json FILE] [--by-folder DEPTH]
       python -m grammar_mutator.coverage.replay summary FOLDER

run      Run each test case of CORPUS (a seed folder or an AFL++ queue)
         with COMMAND, as profile.py does. Run one stage of the queue after
         the other. Write the merged profile OUT/corpus.profdata and the
         reports OUT/coverage.json and OUT/coverage.md. --seeds also
         replays a seed folder (OUT/seeds.profdata). --seeds-profile reads
         the profile of an earlier seed replay. The reports then give the
         coverage above the seeds. --exclude names the exclude list of the
         target. --exclude-strict makes the run fail (exit code 3) after the
         reports, if the corpus or the seeds cover excluded code, or if an
         entry matches no file or function.
diff     Compare the profiles A and B of BINARY: the covered regions and
         functions of both, only of A, and only of B. --by-folder adds a
         table of the regions of each folder, cut to DEPTH parts (for V8,
         3 gives src/compiler/turboshaft).
summary  Print a Markdown table of FOLDER/*/coverage.json.

See doc/coverage.md.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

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
    ALL,
    Exclusion,
    Runs,
    Stage,
    build_report,
    covered_excluded,
    diff_report,
    export,
    format_diff,
    format_report,
    group_by_stage,
    read_exclude,
    share,
    summary,
    unused_entries,
)


class StrictError(CoverageError):
    """A strict replay found a problem of the exclude list. The exit code is 3."""


def replay(
    corpus: Path,
    out: Path,
    cmd: list,
    *,
    binary: str,
    seeds: Path | None = None,
    seeds_profile: Path | None = None,
    exclusion: Exclusion = ALL,
    strict: bool = False,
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

    def run(group: list, profile: Path, *, required: bool) -> Runs:
        """Replay GROUP into PROFILE with make_profile.

        A group in which no run writes a profile that llvm-profdata can read
        has no profile. That is an error only if REQUIRED is true.
        """
        lost: list = []
        counts = make_profile(
            cmd,
            group,
            profile,
            timeout_ms=timeout_ms,
            jobs=jobs,
            llvm_profdata=llvm_profdata,
            lost=lost,
            required=required,
        )
        return Runs(len(group), counts, lost)

    stages = []
    corpus_profile = out / "corpus.profdata"
    with tempfile.TemporaryDirectory(dir=out, prefix=".stages-") as tmp:
        profiles = []
        for index, (label, group) in enumerate(group_by_stage(files).items()):
            profile = Path(tmp) / f"{index}.profdata"
            runs = run(group, profile, required=False)
            written = profile.exists()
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
        seed_runs = run(seed_files, out / "seeds.profdata", required=True)
        seed_coverage = export(binary, out / "seeds.profdata", llvm_cov, exclusion)
    elif seeds_profile is not None:
        seed_coverage = export(binary, seeds_profile, llvm_cov, exclusion)
    coverage = export(binary, corpus_profile, llvm_cov, exclusion)
    problems = []
    for entry in unused_entries(exclusion, coverage):
        message = f"the exclude entry {entry} matches no file or function"
        if strict:
            problems.append(message)
        else:
            print(f"coverage.replay: warning: {message}", file=sys.stderr)
    report = build_report(cmd, timeout_ms, coverage, stages, seed_coverage, seed_runs, exclusion)
    (out / "coverage.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    (out / "coverage.md").write_text(format_report(report), encoding="utf-8")
    if strict:
        for file, name, regions in covered_excluded(exclusion, *(c for c in (coverage, seed_coverage) if c)):
            problems.append(f"excluded code is covered: {file}{f' {name}' if name else ''} ({regions} regions)")
        if problems:
            raise StrictError("\n".join(f"coverage.replay: {problem}" for problem in problems))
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
    run.add_argument(
        "--exclude-strict",
        action="store_true",
        help="exit with code 3 if the list names covered code or an entry matches nothing",
    )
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
    compare.add_argument("--by-folder", type=int, metavar="DEPTH", help="add the regions of each folder of DEPTH parts")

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
        exclusion = read_exclude(args.exclude) if args.exclude else ALL
        if args.command == "diff":
            if args.by_folder is not None and args.by_folder < 1:
                parser.error("--by-folder must be 1 or more")
            names = tuple(args.names) if args.names else (args.a.name, args.b.name)
            report = diff_report(
                export(args.binary, args.a, args.llvm_cov, exclusion),
                export(args.binary, args.b, args.llvm_cov, exclusion),
                names,
                exclusion,
                depth=args.by_folder,
            )
            if args.json:
                args.json.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
            sys.stdout.write(format_diff(report))
            return 0
        cmd = argv[split + 1 :]
        if args.exclude_strict and not args.exclude:
            parser.error("--exclude-strict needs --exclude")
        if args.jobs < 1:
            parser.error("--jobs must be 1 or more")
        if args.timeout_ms < 1:
            parser.error("--timeout-ms must be 1 or more")
        for folder in (args.corpus, args.seeds):
            if folder is not None and not folder.is_dir():
                parser.error(f"{folder} is not a folder")
        if args.seeds_profile is not None and not args.seeds_profile.is_file():
            parser.error(f"{args.seeds_profile} is not a file")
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
            exclusion=exclusion,
            strict=args.exclude_strict,
            timeout_ms=args.timeout_ms,
            jobs=args.jobs,
            llvm_profdata=args.llvm_profdata,
            llvm_cov=args.llvm_cov,
        )
    except StrictError as error:
        print(error, file=sys.stderr)
        return 3
    except (CoverageError, OSError) as error:
        print(f"coverage.replay: {error}", file=sys.stderr)
        return 1
    sys.stdout.write(format_short(report))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
