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
"""Compare the tools of a campaign by the coverage reports of their runs.

Usage: python -m grammar_mutator.campaign.compare DIR [--subject RUN,...]
           [--margin POINTS] [--json OUT]

DIR is the result of a campaign. The module reads the replay reports
DIR/coverage/<run>/coverage.json. If DIR has more than one replay folder
(coverage, coverage-2, ...), it reads the newest. If DIR has none, it reads
DIR/<run>/coverage.json. The first line of the output names the folder.
A run with repeats has the folder name <run>-<i>, for
example js-mixed-1. The target of a run is the part of its name before the
first "-". The tool is the rest of the name, for example mixed or afl-dict.

For each target, the module prints Markdown:

- a table with the regions of each run in the included scope, the median,
  the lowest, and the highest run, the median regions above the seeds, and
  the A12 and p of the subject against the tool;
- the verdict: "met" if every run of the subject covers more regions than
  every run of each other tool, and the median of the subject leads the
  best other median by at least the margin;
- for each other tool, the files where the tool covers more than the subject.

--subject names the subject runs (default: the "mixed" run of each target).
--margin is the lead of the median in points of the reachable regions
(default: 1.0). --json also writes the data to a file. See
doc/campaigns/README.md.
"""

from __future__ import annotations

import argparse
import itertools
import json
import re
import statistics
import sys
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from grammar_mutator.campaign.report import NA, table
from grammar_mutator.coverage.profile import CoverageError
from grammar_mutator.coverage.report import FORMAT, read_reports

# The runs of a tool that a verdict needs
MIN_RUNS = 3

# The most values of one side of the exact test (all splits are counted)
EXACT_LIMIT = 10

# The name of the subject tool, and the size of the lists of the report
SUBJECT_TOOL = "mixed"
FILES = 20
FUNCTIONS = 3

# The folder of the seed set of a target in a replay result (the replay step
# of campaign/in-container.sh names it seeds-<target>)
SEEDS_PREFIX = "seeds-"

# A function: (name, file, line)
Key = tuple


def a12(xs: Sequence[float], ys: Sequence[float]) -> float:
    """Return the chance that a value of XS is above a value of YS (a tie counts half)."""
    score = sum(1.0 if x > y else 0.5 if x == y else 0.0 for x in xs for y in ys)
    return score / (len(xs) * len(ys))


def mid_ranks(values: Sequence[float]) -> list:
    """Return the ranks of VALUES, doubled so that they are integers. A tie gets the mean rank."""
    order = sorted(values)
    ranks = {}
    for value in set(order):
        first = order.index(value)
        last = first + order.count(value) - 1
        ranks[value] = first + last + 2  # twice the mean of first + 1 and last + 1
    return [ranks[value] for value in values]


def mann_whitney_p(xs: Sequence[float], ys: Sequence[float]) -> float:
    """Return the exact two-sided p-value of the Mann-Whitney U test.

    The function counts all splits of the values into two samples of the
    sizes of XS and YS. A split counts if its rank sum is at least as far
    from the mean as the rank sum of XS. Ties use mid-ranks. Each sample
    has at most EXACT_LIMIT values.
    """
    if len(xs) > EXACT_LIMIT or len(ys) > EXACT_LIMIT:
        raise ValueError(f"the exact test takes at most {EXACT_LIMIT} values on each side")
    ranks = mid_ranks([*xs, *ys])
    middle = len(xs) * sum(ranks) / len(ranks)
    seen = abs(sum(ranks[: len(xs)]) - middle)
    total = hits = 0
    for split in itertools.combinations(ranks, len(xs)):
        total += 1
        hits += abs(sum(split) - middle) >= seen
    return hits / total


@dataclass
class Verdict:
    all_above: bool
    lead_points: float
    met: bool


def verdict(subject: Sequence[int], others: Mapping[str, Sequence[int]], reachable: int, margin: float) -> Verdict:
    """Return the verdict for one target.

    Every run of the subject must be above every run of each other tool.
    The median of the subject must lead the highest other median by MARGIN
    points of REACHABLE.
    """
    all_above = all(min(subject) > max(runs) for runs in others.values())
    best = max(statistics.median(runs) for runs in others.values())
    lead = 100 * (statistics.median(subject) - best) / reachable
    return Verdict(all_above, lead, all_above and lead >= margin)


@dataclass
class FileGap:
    file: str
    regions: int
    functions: list  # (function name, regions) with the largest values


def tool_only_files(
    subject: Sequence[Mapping[Key, int]],
    tool: Sequence[Mapping[Key, int]],
    files: int = FILES,
    functions: int = FUNCTIONS,
) -> list:
    """Return the files where the runs TOOL cover more than the runs SUBJECT.

    A run maps a function key (name, file, line) to its covered regions. For
    each function, the value is the highest covered regions in a run of the
    tool minus the highest in a run of the subject. Only positive values
    count. The result has the FILES files with the largest sum, and for each
    file its FUNCTIONS functions with the largest value.
    """
    best_tool = highest(tool)
    best_subject = highest(subject)
    by_file: dict = defaultdict(list)
    for key, covered in best_tool.items():
        gap = covered - best_subject.get(key, 0)
        if gap > 0:
            by_file[key[1]].append((key[0], gap))
    gaps = []
    for file, items in by_file.items():
        items.sort(key=lambda item: (-item[1], item[0]))
        gaps.append(FileGap(file, sum(gap for _, gap in items), items[:functions]))
    gaps.sort(key=lambda gap: (-gap.regions, gap.file))
    return gaps[:files]


def highest(runs: Sequence[Mapping[Key, int]]) -> dict:
    """Return the highest value of each function over RUNS."""
    best: dict = {}
    for run in runs:
        for key, covered in run.items():
            best[key] = max(best.get(key, 0), covered)
    return best


@dataclass
class RunData:
    regions: int
    above_seeds: int | None
    reachable: int
    functions: dict


def read_run(path: Path, report: Mapping) -> RunData:
    """Return the included scope of REPORT, the content of the coverage.json at PATH."""
    if report.get("format") != FORMAT:
        raise CoverageError(f"{path} is not a coverage report")
    included = report["scopes"]["included"]
    regions = included["totals"]["corpus"]["regions"]
    above = included["above_seeds"]
    return RunData(
        regions["covered"],
        above["regions"] if above else None,
        regions["count"],
        {
            (function["name"], function["file"], function["line"]): function["regions"]["covered"]
            for function in report["functions"]
            if not function["excluded"]
        },
    )


def split_name(folder: str) -> tuple:
    """Return the run name, the repeat, the target, and the tool of a run folder name."""
    match = re.fullmatch(r"(.*?)(?:-(\d+))?", folder)
    run = match.group(1) if match else folder
    repeat = int(match.group(2)) if match and match.group(2) else 0
    target, _, tool = run.partition("-")
    return run, repeat, target, tool


def replay_folder(result: Path) -> Path:
    """Return the newest replay folder of RESULT (coverage, coverage-2, ...), or RESULT itself."""

    def number(path: Path) -> int:
        suffix = path.name.removeprefix("coverage").removeprefix("-")
        return int(suffix) if suffix.isdigit() else 1

    found = [path for path in result.glob("coverage*") if path.is_dir() and re.fullmatch(r"coverage(-\d+)?", path.name)]
    return max(found, key=number) if found else result


def read_runs(folder: Path) -> tuple:
    """Return ({target: {tool: [RunData, ...]}}, {target: RunData}) for FOLDER/<run>/.

    The second value holds the seed sets (the folders seeds-<target>) of the
    targets that have runs. The runs of a tool are in the order of their
    repeat numbers. The reachable regions of the reports of a target must
    be the same.
    """
    found: dict = {}
    seeds: dict = {}
    for path, report in read_reports(folder):
        name = path.parent.name
        if name.startswith(SEEDS_PREFIX):
            seeds[name.removeprefix(SEEDS_PREFIX)] = read_run(path, report)
            continue
        _, repeat, target, tool = split_name(name)
        if tool:
            found.setdefault(target, {}).setdefault(tool, []).append((repeat, read_run(path, report), name))
    if not found:
        raise CoverageError(f"no coverage.json in {folder}/*/")
    for target, tools in found.items():
        reachable = next(iter(tools.values()))[0][1].reachable
        for _, data, name in [run for runs in tools.values() for run in runs]:
            if data.reachable != reachable:
                raise CoverageError(
                    f"the reports of {target} do not agree on the reachable regions "
                    f"({reachable:,} and {data.reachable:,} in {name})"
                )
    targets = {
        target: {tool: [data for _, data, _ in sorted(runs, key=lambda run: run[0])] for tool, runs in tools.items()}
        for target, tools in found.items()
    }
    return targets, {target: data for target, data in seeds.items() if target in targets}


def count(value: float) -> str:
    """Return a number with a thousands separator, with one decimal for a half."""
    return f"{value:,.0f}" if value == int(value) else f"{value:,.1f}"


def compare_target(
    tools: Mapping[str, Sequence[RunData]],
    subject: str,
    margin: float,
    seeds: RunData | None = None,
    *,
    files: int = FILES,
) -> dict:
    """Return the comparison of one target as a JSON-ready object."""
    reachable = next(iter(tools.values()))[0].reachable
    mine = tools.get(subject, [])
    rows: dict = {}
    for tool in [subject, *sorted(set(tools) - {subject})]:
        runs = tools.get(tool, [])
        if not runs:
            continue
        regions = [run.regions for run in runs]
        above = [run.above_seeds for run in runs]
        row: dict = {
            "regions": regions,
            "median": statistics.median(regions),
            "lowest": min(regions),
            "highest": max(regions),
            "above_seeds": None if None in above else statistics.median(above),
            "a12": None,
            "p": None,
        }
        if tool != subject and mine:
            row["a12"] = a12([run.regions for run in mine], regions)
            if max(len(mine), len(runs)) <= EXACT_LIMIT:
                row["p"] = mann_whitney_p([run.regions for run in mine], regions)
        rows[tool] = row
    result: dict = {
        "subject": subject,
        "reachable": reachable,
        "runs": rows,
        "seeds": seeds.regions if seeds else None,
        "verdict": None,
        "no_verdict": [],
    }
    others = {tool: [run.regions for run in runs] for tool, runs in tools.items() if tool != subject}
    for tool in [subject, *sorted(others)]:
        if len(tools.get(tool, [])) < MIN_RUNS:
            result["no_verdict"].append(tool)
    if not result["no_verdict"] and others:
        got = verdict([run.regions for run in mine], others, reachable, margin)
        result["verdict"] = {"all_above": got.all_above, "lead_points": got.lead_points, "met": got.met}
    result["tool_only"] = {}
    if mine:
        for tool in sorted(others):
            gaps = tool_only_files([run.functions for run in mine], [run.functions for run in tools[tool]], files)
            result["tool_only"][tool] = [{"file": g.file, "regions": g.regions, "functions": g.functions} for g in gaps]
    return result


def format_target(target: str, data: Mapping, margin: float) -> str:
    """Return the Markdown of one target."""
    header = [
        "Tool",
        "Regions of each run",
        "Median",
        "Lowest",
        "Highest",
        "Regions above the seeds (median)",
        "A12",
        "p",
    ]
    rows = []
    for tool, row in data["runs"].items():
        label = f"{tool} (subject)" if tool == data["subject"] else tool
        above = NA if row["above_seeds"] is None else count(row["above_seeds"])
        rows.append(
            [
                label,
                ", ".join(f"{regions:,}" for regions in row["regions"]),
                count(row["median"]),
                f"{row['lowest']:,}",
                f"{row['highest']:,}",
                above,
                NA if row["a12"] is None else f"{row['a12']:.2f}",
                NA if row["p"] is None else f"{row['p']:.3f}",
            ]
        )
    if data["seeds"] is not None:
        rows.append(["seeds", f"{data['seeds']:,}", *[NA] * 6])
    lines = [f"## {target}", "", table(header, rows), "", f"Reachable regions: {data['reachable']:,}.", ""]
    if data["no_verdict"]:
        lines += [f"no verdict: fewer than {MIN_RUNS} runs of {tool}" for tool in data["no_verdict"]]
    elif data["verdict"] is None:
        lines.append("no verdict: no other tool")
    else:
        got = data["verdict"]
        state = "met" if got["met"] else "not met"
        lines.append(
            f"Verdict: {state} (every run above: {'yes' if got['all_above'] else 'no'}, "
            f"lead {got['lead_points']:.2f} points, margin {margin:.2f} points)."
        )
    for tool, gaps in data["tool_only"].items():
        lines += ["", f"### Files where {tool} covers more than {data['subject']}", ""]
        if not gaps:
            lines.append("None.")
            continue
        body = [
            [
                f"`{gap['file']}`",
                f"{gap['regions']:,}",
                ", ".join(f"`{name}` {regions:,}" for name, regions in gap["functions"]),
            ]
            for gap in gaps
        ]
        lines.append(table(["File", "Regions only the tool covers", "Largest functions"], body))
    return "\n".join(lines) + "\n"


def parser_for() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m grammar_mutator.campaign.compare",
        description="Compare the tools of a campaign by the coverage reports of their runs.",
    )
    parser.add_argument("result", type=Path, metavar="DIR", help="the result folder of a campaign")
    parser.add_argument("--subject", help="the subject runs, for example js-mixed,ruby-mixed (default: the mixed run)")
    parser.add_argument("--margin", type=float, default=1.0, help="the lead of the median in points (default: 1.0)")
    parser.add_argument("--json", type=Path, help="also write the data to this JSON file")
    return parser


def main(argv: list) -> int:
    args = parser_for().parse_args(argv)
    try:
        folder = replay_folder(args.result)
        targets, seeds = read_runs(folder)
        subjects = {}
        for run in args.subject.split(",") if args.subject else []:
            _, _, target, tool = split_name(run)
            if target not in targets:
                raise CoverageError(
                    f"--subject {run}: no runs of the target {target!r} (targets: {', '.join(targets)})"
                )
            if tool not in targets[target]:
                raise CoverageError(
                    f"--subject {run}: no runs of the tool {tool!r} (tools: {', '.join(targets[target])})"
                )
            subjects[target] = tool
        results = {
            target: compare_target(tools, subjects.get(target, SUBJECT_TOOL), args.margin, seeds.get(target))
            for target, tools in sorted(targets.items())
        }
    except (CoverageError, OSError, json.JSONDecodeError) as error:
        print(f"campaign.compare: {error}", file=sys.stderr)
        return 1
    if args.json:
        args.json.write_text(json.dumps(results, indent=1) + "\n", encoding="utf-8")
    sys.stdout.write(f"Reports: {folder}\n\n")
    sys.stdout.write("\n".join(format_target(target, data, args.margin) for target, data in results.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
