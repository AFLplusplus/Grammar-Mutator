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
two scopes: all code, and the code that the exclude list of the target
does not name (files and functions). replay.py writes the reports as JSON
and as Markdown.
"""

from __future__ import annotations

import json
import posixpath
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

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

# The notes of the stage labels in the Markdown report. AFL++ gives the label
# ptrim to the outputs of the trim of a custom mutator, also in a run with
# only the custom mutator.
STAGE_NOTES = {"ptrim": "trim of the custom mutator"}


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
    # (file, name without the file prefix) -> (covered, count) of the lines
    # of a function, from "llvm-cov report -show-functions". export() reads
    # them only for the files with a function entry in the exclude list.
    function_lines: dict = field(default_factory=dict)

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


def plain_name(name: str) -> str:
    """Return a function name without the file prefix of llvm-cov.

    llvm-cov names a static function "<file>:<name>", for example
    "main-desktop.c:main_init_debugger".
    """
    prefix, colon, rest = name.partition(":")
    return rest if colon and "." in prefix and rest else name


def run_llvm_cov(args: list) -> str:
    proc = subprocess.run(args, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise CoverageError(f"llvm-cov {args[1]} failed: {proc.stderr.strip()}")
    return proc.stdout


def parse_function_lines(text: str) -> dict:
    """Return (covered, count) of the lines of each function of "llvm-cov report -show-functions".

    The key is (file, name without the file prefix). For the instantiations
    of one function, the best one counts, as in the llvm-cov totals.
    """
    lines: dict = {}
    source = None
    header: list = []
    for row in text.splitlines():
        if row.startswith("File '") and row.endswith("':"):
            source = row[len("File '") : -len("':")]
            header = []
            continue
        words = row.split()
        if not words or set(row.strip()) == {"-"}:
            continue
        if words[0] == "Name":
            header = words
            continue
        values = len(header) - 1
        if source is None or not header or words[0] == "TOTAL" or len(words) <= values:
            continue
        name = plain_name(" ".join(words[:-values]))
        column = header.index("Lines") - 1
        count = int(words[-values:][column])
        covered = count - int(words[-values:][column + 1])
        old = lines.get((source, name), (0, 0))
        lines[(source, name)] = (max(old[0], covered), max(old[1], count))
    return lines


@dataclass(frozen=True)
class Exclusion:
    """An exclude list (doc/coverage.md).

    An entry is a path prefix (a folder ends with "/"), or a file and a
    function name, separated by spaces. A path entry leaves out all code of
    its files. A function entry leaves out one function of a file that holds
    other code.
    """

    # The entries in the order of the list
    entries: tuple = ()
    paths: tuple = ()
    # (file, function name without the file prefix)
    functions: frozenset = frozenset()

    @staticmethod
    def of(entries: list) -> Exclusion:
        paths = []
        functions = set()
        for entry in entries:
            words = entry.split()
            if len(words) == 2:
                functions.add((words[0], words[1]))
            elif len(words) == 1:
                paths.append(words[0])
            else:
                raise CoverageError(f"bad exclude entry: {entry}")
        return Exclusion(tuple(" ".join(entry.split()) for entry in entries), tuple(paths), frozenset(functions))

    def keeps_file(self, name: str) -> bool:
        """Return True if no path entry names the file."""
        return not self.paths or not name.startswith(self.paths)

    def kept_functions(self, coverage: Coverage) -> set:
        """Return the functions of COVERAGE that the list keeps."""
        return {
            key
            for key, function in coverage.functions.items()
            if self.keeps_file(key[0]) and (key[0], plain_name(function.name)) not in self.functions
        }


# The exclusion of the scope "all"
ALL = Exclusion()


def export(binary: str, profdata: Path, llvm_cov: str, exclusion: Exclusion = ALL) -> Coverage:
    """Return the coverage of BINARY with the indexed profile PROFDATA.

    For the function entries of EXCLUSION, also read the lines of each
    function of their files.
    """
    # The expansions of the file part repeat the regions of the functions
    coverage = parse_export(
        run_llvm_cov([llvm_cov, "export", "-skip-expansions", f"-instr-profile={profdata}", binary])
    )
    files = sorted({source for source, _name in exclusion.functions})
    if files:
        text = run_llvm_cov([llvm_cov, "report", "-show-functions", f"-instr-profile={profdata}", binary, *files])
        coverage.function_lines = parse_function_lines(text)
    return coverage


def read_exclude(path: Path) -> Exclusion:
    """Return the exclude list in PATH: one entry for each line.

    A line that starts with "#" is a comment. Blank lines do not count.
    """
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return Exclusion.of([line for line in lines if line and not line.startswith("#")])


def unused_entries(exclusion: Exclusion, coverage: Coverage) -> list:
    """Return the entries of an exclude list that match no file or function of COVERAGE."""
    names = {(key[0], plain_name(function.name)) for key, function in coverage.functions.items()}
    unused = []
    for entry in exclusion.entries:
        words = entry.split()
        if len(words) == 2:
            if (words[0], words[1]) not in names:
                unused.append(entry)
        elif not any(name.startswith(words[0]) for name in coverage.files):
            unused.append(entry)
    return unused


def covered_excluded(exclusion: Exclusion, *coverages: Coverage) -> list:
    """Return (file, function name, covered regions) of each excluded code that a coverage covers.

    A function gives one row, with the largest count of the coverages. A
    file of a path entry that has no function record gives one row with the
    name None.
    """
    found: dict = {}
    for coverage in coverages:
        kept = exclusion.kept_functions(coverage)
        covered = Counter(region[:3] for region in coverage.regions)
        for key, function in coverage.functions.items():
            if key not in kept and covered[key]:
                name = (key[0], plain_name(function.name))
                found[name] = max(found.get(name, 0), covered[key])
        with_functions = {key[0] for key in coverage.functions}
        for file, summary in coverage.files.items():
            if not exclusion.keeps_file(file) and file not in with_functions and summary["regions"][0]:
                found[(file, None)] = max(found.get((file, None), 0), summary["regions"][0])
    return [
        (file, name, count)
        for (file, name), count in sorted(found.items(), key=lambda row: (row[0][0], row[0][1] or ""))
    ]


def regions_of(coverage: Coverage, exclusion: Exclusion) -> set:
    """Return the covered regions of the kept functions."""
    if exclusion is ALL:
        return set(coverage.regions)
    kept = exclusion.kept_functions(coverage)
    return {region for region in coverage.regions if region[:3] in kept}


def functions_of(coverage: Coverage, exclusion: Exclusion) -> set:
    """Return the covered functions that the list keeps."""
    return coverage.covered_functions() & exclusion.kept_functions(coverage)


def function_rows(coverage: Coverage, keys: set) -> list:
    return [{"name": coverage.functions[key].name, "file": key[0], "line": key[1]} for key in sorted(keys)]


def diff(a: Coverage, b: Coverage, keep: Exclusion = ALL) -> dict:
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


def scope_totals(coverage: Coverage, keep: Exclusion) -> dict:
    """Return the llvm-cov totals of the kept code.

    The totals of llvm-cov are the sums of its file totals, and a file total
    is the sum of its function totals. So the totals of the kept files lose
    the totals of each function that a function entry names.
    """
    if keep is ALL:
        return kinds_json(coverage.totals)
    sums = {kind: [0, 0] for kind in KINDS}
    for name, summary in coverage.files.items():
        if keep.keeps_file(name):
            for kind in KINDS:
                sums[kind][0] += summary[kind][0]
                sums[kind][1] += summary[kind][1]
    kept = keep.kept_functions(coverage)
    for key, function in coverage.functions.items():
        if key in kept or not keep.keeps_file(key[0]):
            continue
        lines = coverage.function_lines.get((key[0], plain_name(function.name)))
        if lines is None:
            raise CoverageError(f"no line totals for the excluded function {function.name} in {key[0]}")
        for kind, (covered, count) in (
            ("lines", lines),
            ("regions", function.regions),
            ("functions", (int(function.count > 0), 1)),
        ):
            sums[kind][0] -= covered
            sums[kind][1] -= count
    return kinds_json(sums)


def stage_rows(stages: list, seeds: Coverage | None, keep: Exclusion) -> list:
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


def scope_report(corpus: Coverage, stages: list, seeds: Coverage | None, keep: Exclusion) -> dict:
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
    exclusion: Exclusion,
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
    kept = exclusion.kept_functions(corpus)
    return {
        "format": FORMAT,
        "version": VERSION,
        "command": list(command),
        "timeout_ms": timeout_ms,
        "exclude": list(exclusion.entries),
        "corpus": runs_json(Runs(sum(stage.runs.files for stage in stages), counts, lost)),
        "seeds": runs_json(seed_runs) if seed_runs else None,
        "scopes": {
            "all": scope_report(corpus, stages, seeds, ALL),
            "included": scope_report(corpus, stages, seeds, exclusion),
        },
        "files": [
            {"file": name, "excluded": not exclusion.keeps_file(name), **kinds_json(summary)}
            for name, summary in sorted(corpus.files.items())
        ],
        "functions": [
            {
                "name": function.name,
                "file": key[0],
                "line": key[1],
                "count": function.count,
                "excluded": key not in kept,
                "regions": {"covered": function.regions[0], "count": function.regions[1]},
            }
            for key, function in sorted(corpus.functions.items())
        ],
    }


def folder_of(path: str, depth: int) -> str:
    """Return the folder of the source file PATH, cut to DEPTH parts.

    A ".." in the path goes up one folder. Then the leading parts "/" and
    ".." go away: a V8 file name is relative to the build folder, for
    example ../../src/compiler/a.cc. A file with no folder gives ".".
    """
    parts = list(PurePosixPath(posixpath.normpath(path)).parent.parts)
    while parts and parts[0] in ("/", "..", "."):
        parts.pop(0)
    return "/".join(parts[:depth]) or "."


def folder_rows(a: Coverage, b: Coverage, depth: int) -> list:
    """Return the covered regions and functions of A and B in each folder.

    A folder is the folder of a file, cut to DEPTH parts (folder_of). The
    file of a region is the file of its function, as in diff. "regions" is
    the count of all regions of the folder (the file totals of A: both
    profiles are of one build). The rows are in the order of the folders.
    """

    def by_folder(keys) -> Counter:
        return Counter(folder_of(key[0], depth) for key in keys)

    regions = Counter()
    for name, kinds in a.files.items():
        regions[folder_of(name, depth)] += kinds["regions"][1]
    covered_a, covered_b = by_folder(a.regions), by_folder(b.regions)
    only_a, only_b = by_folder(a.regions - b.regions), by_folder(b.regions - a.regions)
    functions_a, functions_b = by_folder(a.covered_functions()), by_folder(b.covered_functions())
    folders = set(regions) | set(covered_a) | set(covered_b)
    return [
        {
            "folder": folder,
            "regions": regions[folder],
            "covered_a": covered_a[folder],
            "covered_b": covered_b[folder],
            "only_a": only_a[folder],
            "only_b": only_b[folder],
            "functions_a": functions_a[folder],
            "functions_b": functions_b[folder],
        }
        for folder in sorted(folders)
    ]


def diff_report(a: Coverage, b: Coverage, names: tuple, exclusion: Exclusion, depth: int | None = None) -> dict:
    """Return the difference between two profiles in both scopes as a JSON object.

    With DEPTH, the report also has the rows of folder_rows (scope all).
    """
    report = {
        "format": FORMAT,
        "version": VERSION,
        "a": names[0],
        "b": names[1],
        "exclude": list(exclusion.entries),
        "scopes": {"all": diff(a, b), "included": diff(a, b, exclusion)},
    }
    if depth is not None:
        report["folders"] = folder_rows(a, b, depth)
    return report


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
            code(row["stage"]) + (f" ({STAGE_NOTES[row['stage']]})" if row["stage"] in STAGE_NOTES else ""),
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
        "`included` leaves out the code of the exclude list (paths, and functions of a file):",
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
    parts = [f"A: {code(a)}. B: {code(b)}. The exclude list of the scope `included`:", ""]
    parts += [f"- {code(entry)}" for entry in report["exclude"]] or ["- none"]
    parts += ["", table(["Files", "Kind", "Both", "Only A", "Only B"], rows)]
    if "folders" in report:
        # The folders where B covers the most regions that A does not, first
        ordered = sorted(report["folders"], key=lambda row: (-row["only_b"], row["folder"]))
        folder_table = [
            [
                code(row["folder"]),
                number(row["regions"]),
                number(row["covered_a"]),
                number(row["covered_b"]),
                number(row["only_a"]),
                number(row["only_b"]),
                number(row["functions_a"]),
                number(row["functions_b"]),
            ]
            for row in ordered
        ]
        header = ["Folder", "Regions", "Covered A", "Covered B", "Only A", "Only B", "Functions A", "Functions B"]
        parts += ["", "## Regions by folder (all files)", "", table(header, folder_table)]
    for scope in SCOPES:
        difference = report["scopes"][scope]
        parts += ["", f"## Functions only in A ({scope} files)", "", format_functions(difference["functions_only_a"])]
        parts += ["", f"## Functions only in B ({scope} files)", "", format_functions(difference["functions_only_b"])]
    return "\n".join(parts) + "\n"


def read_reports(folder: Path) -> list:
    """Return (path, report) for each FOLDER/*/coverage.json, sorted by path."""
    return [(path, json.loads(path.read_text(encoding="utf-8"))) for path in sorted(folder.glob("*/coverage.json"))]


def summary(folder: Path) -> str:
    """Return a Markdown table of the reports in the subfolders of FOLDER.

    Each subfolder with a coverage.json file gives one row. The columns
    above the seeds count the included files.
    """
    rows = []
    for path, report in read_reports(folder):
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
