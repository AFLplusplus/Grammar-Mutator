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
"""The coverage reports of a replayed corpus (doc/coverage.md).

The module reads the JSON of "llvm-cov export" and makes the reports: the
totals, the coverage by file and by function, the difference between two
corpora, and the coverage of each stage of an AFL++ queue. Each report has
two scopes: all files, and the files that the exclude list of the target
does not name. replay.py writes the reports as JSON and as Markdown.
"""

from __future__ import annotations

import json
import subprocess
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from grammar_mutator.campaign.collect import label_of
from grammar_mutator.campaign.report import NA, table
from grammar_mutator.coverage.profile import KINDS, RESULTS, CoverageError

# The name and the version of the JSON report. A change that removes or
# renames a field increments the version.
FORMAT = "grammar-mutator-coverage"
VERSION = 1

# The kinds of the regions in llvm-cov export
CODE_REGION = 0
EXPANSION_REGION = 1

# The stage of a queue file without "op:" and "orig:" (see label_of)
SEED_STAGE = "seed"

SCOPES = ("all", "included")


@dataclass
class Function:
    """One function as llvm-cov counts it: all its instantiations together."""

    name: str
    # The sum of the execution counts of the instantiations
    count: int
    # (covered, count) of the code regions of the best instantiation
    regions: tuple


@dataclass
class Coverage:
    """The coverage of one profile, from llvm-cov export."""

    # Kind -> (covered, count), for all files
    totals: dict
    # File name -> kind -> (covered, count)
    files: dict
    # (file, line, column) of the function start -> Function
    functions: dict
    # The covered code regions. A region is (file, line, column of the
    # function, file of the region, line start, column start, line end,
    # column end, occurrence). The occurrence counts the regions at the same
    # place in one function, for example in two expansions of one macro.
    regions: frozenset

    def covered_functions(self) -> set:
        return {key for key, function in self.functions.items() if function.count > 0}


@dataclass
class Runs:
    """The runs of a group of test cases."""

    files: int
    # Result class -> count (see profile.RESULTS), and "unreadable": the raw
    # profiles that llvm-profdata cannot read
    counts: dict
    # (file name, result class) of each run that wrote no profile
    lost: list


@dataclass
class Stage:
    """The test cases of one stage of an AFL++ queue."""

    stage: str
    runs: Runs
    # None if no run of the stage wrote a profile
    coverage: Coverage | None


def main_file_id(record: dict) -> int | None:
    """Return the ID of the file that holds the function, as llvm-cov finds it.

    It is the first file of the function that is not the target of an
    expansion region (for example a macro).
    """
    expanded = {region[6] for region in record["regions"] if region[7] == EXPANSION_REGION}
    for file_id in range(len(record["filenames"])):
        if file_id not in expanded:
            return file_id
    return None


def parse_functions(records: list) -> tuple:
    """Return the functions and the covered regions of the function records.

    llvm-cov counts the instantiations of a function (for example a static
    inline function of a header in two translation units) as one function:
    the records with the same start in the same file. Its regions are those
    of the best instantiation. A region is covered if one instantiation
    covers it.
    """
    groups: dict = {}
    for record in records:
        main = main_file_id(record)
        if main is None:
            continue
        first = next((region for region in record["regions"] if region[5] == main), None)
        if first is None:
            continue
        groups.setdefault((record["filenames"][main], first[0], first[1]), []).append(record)
    functions = {}
    covered = set()
    for key, group in groups.items():
        best = (0, 0)
        for record in group:
            places: Counter = Counter()
            count = hits = 0
            for region in record["regions"]:
                if region[7] != CODE_REGION:
                    continue
                place = (record["filenames"][region[5]], region[0], region[1], region[2], region[3])
                places[place] += 1
                count += 1
                if region[4] > 0:
                    hits += 1
                    covered.add((*key, *place, places[place]))
            best = (max(best[0], hits), max(best[1], count))
        functions[key] = Function(group[0]["name"], sum(record["count"] for record in group), best)
    return functions, frozenset(covered)


def pairs(summary: dict) -> dict:
    """Return (covered, count) of each kind of an llvm-cov summary."""
    return {kind: (summary[kind]["covered"], summary[kind]["count"]) for kind in KINDS}


def parse_export(text: str) -> Coverage:
    """Return the coverage of the text of "llvm-cov export" (not -summary-only)."""
    data = json.loads(text)["data"][0]
    functions, regions = parse_functions(data["functions"])
    files = {entry["filename"]: pairs(entry["summary"]) for entry in data["files"]}
    return Coverage(pairs(data["totals"]), files, functions, regions)


def export(binary: str, profdata: Path, llvm_cov: str) -> Coverage:
    """Return the coverage of BINARY with the indexed profile PROFDATA."""
    # The expansions of the file part repeat the regions of the functions
    proc = subprocess.run(
        [llvm_cov, "export", "-skip-expansions", f"-instr-profile={profdata}", binary],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise CoverageError(f"llvm-cov export failed: {proc.stderr.strip()}")
    return parse_export(proc.stdout)


def read_exclude(path: Path) -> list:
    """Return the paths of an exclude list: one path for each line.

    A line that starts with "#" is a comment. Blank lines do not count.
    """
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def keeper(exclude: list) -> Callable:
    """Return a function that tells if a file is not excluded.

    An excluded path is a prefix of the file name: a folder ends with "/".
    """
    prefixes = tuple(exclude)
    return lambda name: not name.startswith(prefixes)


def unused_paths(exclude: list, coverage: Coverage) -> list:
    """Return the paths of an exclude list that match no file of COVERAGE."""
    return [path for path in exclude if not any(name.startswith(path) for name in coverage.files)]


def keep_all(_name: str) -> bool:
    return True


def regions_of(coverage: Coverage, keep: Callable) -> set:
    """Return the covered regions of the functions in the kept files."""
    return {region for region in coverage.regions if keep(region[0])}


def functions_of(coverage: Coverage, keep: Callable) -> set:
    """Return the covered functions in the kept files."""
    return {key for key in coverage.covered_functions() if keep(key[0])}


def function_rows(coverage: Coverage, keys: set) -> list:
    return [{"name": coverage.functions[key].name, "file": key[0], "line": key[1]} for key in sorted(keys)]


def diff(a: Coverage, b: Coverage, keep: Callable = keep_all) -> dict:
    """Return the difference between the coverage of two corpora A and B.

    The counts are covered regions and covered functions: in both corpora,
    only in A, and only in B. The file of a region is the file of its
    function, as in the file totals of llvm-cov.
    """
    regions_a = regions_of(a, keep)
    regions_b = regions_of(b, keep)
    functions_a = functions_of(a, keep)
    functions_b = functions_of(b, keep)
    only_a = Counter(region[0] for region in regions_a - regions_b)
    only_b = Counter(region[0] for region in regions_b - regions_a)
    return {
        "regions": {
            "both": len(regions_a & regions_b),
            "only_a": len(regions_a - regions_b),
            "only_b": len(regions_b - regions_a),
        },
        "functions": {
            "both": len(functions_a & functions_b),
            "only_a": len(functions_a - functions_b),
            "only_b": len(functions_b - functions_a),
        },
        "files": [
            {"file": name, "only_a": only_a[name], "only_b": only_b[name]} for name in sorted(set(only_a) | set(only_b))
        ],
        "functions_only_a": function_rows(a, functions_a - functions_b),
        "functions_only_b": function_rows(b, functions_b - functions_a),
    }


def group_by_stage(files: list) -> dict:
    """Group the test cases of a queue by the stage that found them.

    The stage is the "op:" label of the file name (see label_of). The seeds
    come first, then the other stages by name.
    """
    groups: dict = {}
    for path in files:
        groups.setdefault(label_of(path.name), []).append(path)
    order = sorted(groups, key=lambda label: (label != SEED_STAGE, label))
    return {label: groups[label] for label in order}


def counts_of(counts: dict) -> dict:
    return {result: counts.get(result, 0) for result in RESULTS}


def lost_rows(lost: list) -> list:
    return [{"file": name, "result": result} for name, result in sorted(lost)]


def runs_json(runs: Runs) -> dict:
    return {
        "files": runs.files,
        "runs": counts_of(runs.counts),
        "lost": lost_rows(runs.lost),
        "unreadable": runs.counts.get("unreadable", 0),
    }


def kinds_json(sums: dict) -> dict:
    return {kind: {"covered": sums[kind][0], "count": sums[kind][1]} for kind in KINDS}


def scope_totals(coverage: Coverage, keep: Callable) -> dict:
    """Return the llvm-cov totals of the kept files.

    The totals of llvm-cov are the sums of its file totals.
    """
    if keep is keep_all:
        return kinds_json(coverage.totals)
    sums = {kind: [0, 0] for kind in KINDS}
    for name, summary in coverage.files.items():
        if keep(name):
            for kind in KINDS:
                sums[kind][0] += summary[kind][0]
                sums[kind][1] += summary[kind][1]
    return kinds_json(sums)


def stage_rows(stages: list, seeds: Coverage | None, keep: Callable) -> list:
    """Return the coverage of each stage in the kept files.

    unique_regions: the regions that no other stage of the queue covers.
    above_seeds: the regions that the replay of the seed set does not cover.
    """
    covered = [regions_of(stage.coverage, keep) if stage.coverage else set() for stage in stages]
    seed_regions = regions_of(seeds, keep) if seeds else None
    rows = []
    for i, stage in enumerate(stages):
        others = set().union(*(regions for j, regions in enumerate(covered) if j != i))
        rows.append(
            {
                "stage": stage.stage,
                "entries": stage.runs.files,
                "lost": len(stage.runs.lost),
                "regions": len(covered[i]),
                "functions": len(functions_of(stage.coverage, keep)) if stage.coverage else 0,
                "unique_regions": len(covered[i] - others),
                "above_seeds": None if seed_regions is None else len(covered[i] - seed_regions),
            }
        )
    return rows


def scope_report(corpus: Coverage, stages: list, seeds: Coverage | None, keep: Callable) -> dict:
    """Return the totals, the difference to the seeds, and the stages of one scope."""
    difference = diff(corpus, seeds, keep) if seeds else None
    return {
        "totals": {
            "corpus": scope_totals(corpus, keep),
            "seeds": scope_totals(seeds, keep) if seeds else None,
        },
        "above_seeds": (
            {"regions": difference["regions"]["only_a"], "functions": difference["functions"]["only_a"]}
            if difference
            else None
        ),
        "diff": difference,
        "stages": stage_rows(stages, seeds, keep),
    }


def build_report(
    command: list,
    timeout_ms: int,
    corpus: Coverage,
    stages: list,
    seeds: Coverage | None,
    seed_runs: Runs | None,
    exclude: list,
) -> dict:
    """Return the report of a replayed corpus as a JSON object (doc/coverage.md).

    In the difference, "a" is the corpus and "b" is the seed set. Without
    seeds, the fields of the seeds are null.
    """
    counts: Counter = Counter()
    lost = []
    for stage in stages:
        counts.update(stage.runs.counts)
        lost.extend(stage.runs.lost)
    keep = keeper(exclude)
    return {
        "format": FORMAT,
        "version": VERSION,
        "command": list(command),
        "timeout_ms": timeout_ms,
        "exclude": list(exclude),
        "corpus": runs_json(Runs(sum(stage.runs.files for stage in stages), counts, lost)),
        "seeds": runs_json(seed_runs) if seed_runs else None,
        "scopes": {
            "all": scope_report(corpus, stages, seeds, keep_all),
            "included": scope_report(corpus, stages, seeds, keep),
        },
        "files": [
            {"file": name, "excluded": not keep(name), **kinds_json(summary)}
            for name, summary in sorted(corpus.files.items())
        ],
        "functions": [
            {
                "name": function.name,
                "file": key[0],
                "line": key[1],
                "count": function.count,
                "excluded": not keep(key[0]),
                "regions": {"covered": function.regions[0], "count": function.regions[1]},
            }
            for key, function in sorted(corpus.functions.items())
        ],
    }


def diff_report(a: Coverage, b: Coverage, names: tuple, exclude: list) -> dict:
    """Return the difference between two profiles in both scopes as a JSON object."""
    keep = keeper(exclude)
    return {
        "format": FORMAT,
        "version": VERSION,
        "a": names[0],
        "b": names[1],
        "exclude": list(exclude),
        "scopes": {"all": diff(a, b), "included": diff(a, b, keep)},
    }


def share(pair: dict) -> str:
    """Return "covered of count (percent)"."""
    covered, count = pair["covered"], pair["count"]
    percent = f"{100 * covered / count:.2f}%" if count else "–"
    return f"{covered:,} of {count:,} ({percent})"


def number(value: int | None) -> str:
    return NA if value is None else f"{value:,}"


def code(text: str) -> str:
    return f"`{text}`"


def format_runs(report: dict) -> str:
    rows = []
    for name in ("corpus", "seeds"):
        runs = report[name]
        if runs is None:
            continue
        rows.append(
            [
                name,
                number(runs["files"]),
                *(number(runs["runs"][result]) for result in RESULTS),
                number(runs["unreadable"]),
            ]
        )
    return table(["Corpus", "Test cases", *RESULTS, "unreadable profiles"], rows)


def format_totals(report: dict) -> str:
    rows = []
    for scope in SCOPES:
        for name in ("corpus", "seeds"):
            totals = report["scopes"][scope]["totals"][name]
            if totals is not None:
                rows.append([scope, name, *(share(totals[kind]) for kind in KINDS)])
    return table(["Files", "Corpus", "Lines", "Regions", "Functions"], rows)


def format_above_seeds(report: dict) -> str:
    rows = []
    for scope in SCOPES:
        difference = report["scopes"][scope]["diff"]
        if difference is not None:
            rows.append(
                [
                    scope,
                    number(difference["regions"]["only_a"]),
                    number(difference["functions"]["only_a"]),
                    number(difference["regions"]["only_b"]),
                    number(difference["functions"]["only_b"]),
                ]
            )
    header = ["Files", "Regions above the seeds", "Functions above the seeds"]
    return table([*header, "Regions only in the seeds", "Functions only in the seeds"], rows)


def format_stages(rows: list) -> str:
    header = ["Stage", "Entries", "Lost", "Regions", "Functions", "Unique regions", "Regions above the seeds"]
    body = [
        [
            code(row["stage"]),
            number(row["entries"]),
            number(row["lost"]),
            number(row["regions"]),
            number(row["functions"]),
            number(row["unique_regions"]),
            number(row["above_seeds"]),
        ]
        for row in rows
    ]
    return table(header, body)


def format_files(report: dict) -> str:
    difference = report["scopes"]["all"]["diff"]
    by_file = {row["file"]: row for row in difference["files"]} if difference else {}
    rows = []
    for entry in report["files"]:
        changed = by_file.get(entry["file"], {"only_a": 0, "only_b": 0})
        rows.append(
            [
                code(entry["file"]),
                "yes" if entry["excluded"] else "no",
                *(share(entry[kind]) for kind in KINDS),
                number(changed["only_a"]) if difference else NA,
                number(changed["only_b"]) if difference else NA,
            ]
        )
    header = ["File", "Excluded", "Lines", "Regions", "Functions"]
    return table([*header, "Regions above the seeds", "Regions only in the seeds"], rows)


def format_functions(rows: list) -> str:
    if not rows:
        return "None."
    return table(["Function", "File", "Line"], [[code(f["name"]), code(f["file"]), str(f["line"])] for f in rows])


def format_report(report: dict) -> str:
    """Return the report of a replayed corpus as Markdown."""
    parts = [
        f"Command: {code(' '.join(report['command']))}. Time limit of a run: {report['timeout_ms']} ms.",
        "",
        "Scopes: `all` counts all files of the coverage build.",
        "`included` leaves out the files under the excluded paths:",
        "",
    ]
    parts += [f"- {code(path)}" for path in report["exclude"]] or ["- none"]
    parts += ["", "## Runs", "", format_runs(report), "", "## Totals", "", format_totals(report)]
    if report["scopes"]["all"]["diff"] is not None:
        parts += ["", "## Above the seeds", "", format_above_seeds(report)]
    for scope in SCOPES:
        parts += ["", f"## Stages ({scope} files)", "", format_stages(report["scopes"][scope]["stages"])]
    lost = report["corpus"]["lost"] + (report["seeds"]["lost"] if report["seeds"] else [])
    parts += ["", "## Lost runs", "", "The runs that stopped at the time limit or at a signal wrote no profile.", ""]
    parts += [f"- {code(row['file'])}: {row['result']}" for row in lost] or ["None."]
    parts += ["", "## Files", "", format_files(report)]
    difference = report["scopes"]["all"]["diff"]
    if difference is not None:
        parts += ["", "## Functions above the seeds", "", format_functions(difference["functions_only_a"])]
        parts += ["", "## Functions only in the seeds", "", format_functions(difference["functions_only_b"])]
    return "\n".join(parts) + "\n"


def format_diff(report: dict) -> str:
    """Return the difference between two profiles as Markdown."""
    a, b = report["a"], report["b"]
    rows = []
    for scope in SCOPES:
        difference = report["scopes"][scope]
        for kind in ("regions", "functions"):
            counts = difference[kind]
            rows.append([scope, kind, number(counts["both"]), number(counts["only_a"]), number(counts["only_b"])])
    parts = [
        f"A: {code(a)}. B: {code(b)}. Excluded paths: {', '.join(code(p) for p in report['exclude']) or 'none'}.",
        "",
        table(["Files", "Kind", "Both", "Only A", "Only B"], rows),
    ]
    for scope in SCOPES:
        difference = report["scopes"][scope]
        parts += ["", f"## Functions only in A ({scope} files)", "", format_functions(difference["functions_only_a"])]
        parts += ["", f"## Functions only in B ({scope} files)", "", format_functions(difference["functions_only_b"])]
    return "\n".join(parts) + "\n"


def summary(folder: Path) -> str:
    """Return a Markdown table of the reports in the subfolders of FOLDER.

    Each subfolder with a coverage.json file gives one row. The columns
    above the seeds count the included files.
    """
    rows = []
    for path in sorted(folder.glob("*/coverage.json")):
        report = json.loads(path.read_text(encoding="utf-8"))
        everything = report["scopes"]["all"]
        included = report["scopes"]["included"]
        above = included["above_seeds"]
        only_seeds = included["diff"]["regions"]["only_b"] if included["diff"] else None
        rows.append(
            [
                path.parent.name,
                number(report["corpus"]["files"]),
                number(len(report["corpus"]["lost"])),
                share(everything["totals"]["corpus"]["regions"]),
                share(included["totals"]["corpus"]["regions"]),
                number(above["regions"] if above else None),
                number(above["functions"] if above else None),
                number(only_seeds),
                share(included["totals"]["corpus"]["lines"]),
                share(included["totals"]["corpus"]["functions"]),
            ]
        )
    header = [
        "Run",
        "Test cases",
        "Lost",
        "Regions (all files)",
        "Regions (included files)",
        "Regions above the seeds",
        "Functions above the seeds",
        "Regions only in the seeds",
        "Lines (included files)",
        "Functions (included files)",
    ]
    return table(header, rows) + "\n"
