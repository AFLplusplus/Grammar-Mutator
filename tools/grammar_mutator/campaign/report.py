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
"""Write the generated part of the README.md of a smoke campaign result.

Usage: python -m grammar_mutator.campaign.report RESULT_DIR [--check]
       python -m grammar_mutator.campaign.report -h | --help

RESULT_DIR holds platform.txt, versions.txt, and one folder for each run.
A run folder holds run.txt and the copied AFL++ files fuzzer_stats,
plot_data, and grammar_mutator_stats. A run of another fuzzer (Fuzzilli or
Nautilus) has a "tool" line in run.txt and no AFL++ files; it gets its own
table. The script writes the tables between
two marker lines of RESULT_DIR/README.md. It does not change the text
outside the markers. With --check, it writes nothing. It exits with 1 if the
file differs.
"""

from __future__ import annotations

import re
import statistics
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

START_MARKER = "<!-- report.py: start of the generated part -->"
END_MARKER = "<!-- report.py: end of the generated part -->"

USAGE = (
    "usage: python -m grammar_mutator.campaign.report RESULT_DIR [--check]\n"
    "       python -m grammar_mutator.campaign.report -h | --help"
)

# The runs of a campaign, in their run order. With --repeat N, the folder of
# repeat i of a run has the name <run>-<i>. Other run folders follow in name
# order.
RUN_ORDER = (
    "js-custom",
    "js-mixed",
    "js-status",
    "ruby-custom",
    "ruby-mixed",
    "ruby-status",
    "qjs-custom",
    "qjs-mixed",
    "qjs-status",
    "v8-status",
    "js-afl-dict",
    "js-nautilus",
    "js-fuzzilli",
    "js-fuzzilli-seeded",
    "ruby-afl-dict",
    "ruby-nautilus",
    "qjs-afl-dict",
    "qjs-nautilus",
    "qjs-fuzzilli",
    "qjs-fuzzilli-seeded",
    "v8-fuzzilli",
)

# The tool of an AFL++ run. A run without a tool line is a run of AFL++ too.
AFL_TOOL = "afl++"

OTHER_HEADINGS = [
    "Run",
    "Tool",
    "Start (UTC)",
    "Planned",
    "Import",
    "Run time",
    "Seeds",
    "Compiled",
    "Imported",
    "Executions",
    "Executions/s",
    "Corpus",
    "Crashes",
    "Timeouts",
    "Tool coverage",
    "Note",
]
OTHER_TEXT = (
    "The runs of the other fuzzers (doc/baselines.md of the mutator). "
    "Compiled: the seeds that Fuzzilli's compiler turned into FuzzIL "
    "programs (of the seed sample, if the note names one). Imported: the programs that the seed import of the campaign "
    "kept. The note gives the times of the seed compile and of the seed "
    "import; they do not count as run time. Import: the time in which a "
    "seeded run imports the imported corpus again; the run time starts after "
    "it. Executions: all executions of the tool in the run, also those of "
    "its import; executions/s divides them by the import time plus the run "
    "time. Corpus: the files that a "
    "replay can run (Fuzzilli: the JavaScript files of its corpus; Nautilus: "
    "its queue). Crashes: the crash files that the tool kept. Tool coverage: "
    "the share of the edges of its own build that Fuzzilli found; it does not "
    "compare with other tools."
)

# The name of the folder of one repeat of a run
REPEAT_NAME = re.compile(r"(?P<run>.+)-(?P<repeat>[1-9][0-9]*)")

# The times of the coverage table in seconds
COVERAGE_TIMES = (900, 3600, 7200, 14400)

# A plot_data line can come up to this many seconds after a time of the
# coverage table, so a run that stopped this close to the time still counts
COVERAGE_SLACK = 60

# The smallest number of parses in the window of the growth values
MIN_WINDOW_PARSES = 1000

NA = "n/a"

# The cache mode result in doc/benchmarks/2026-11-27-2/, over the last
# quarter of the mutants: parser states and heap KB per 10,000 parses
CACHE_REFERENCE = {"javascript": (1340, 70588), "ruby": (0, 50)}

# The StatsLine fields and the grammar_mutator_stats columns that give them.
# The script finds the columns by the names in the header line.
CACHE_COLUMNS = {
    "unix_time": "unix_time",
    "parses": "parses",
    "failed": "failed_parses",
    "limit": "limit_parses",
    "parser_states": "parser_states",
    "lexer_states": "lexer_states",
    "heap_kb": "heap_kb",
}

# The columns of grammar_mutator_stats that a newer mutator also writes: the
# parses by source and the new entries with an own tree. The report shows them
# only if a file has them, so that older results stay the same.
OWN_COLUMNS = ("pick_parses", "new_parses", "fuzz_trees", "trim_trees")
OWN_HEADINGS = ["Pick parses", "New parses", "Fuzz trees", "Trim trees"]
OWN_TEXT = (
    "Pick parses: the parses of a picked entry that had no usable tree file. "
    "New parses: the parses of a new entry that got no tree from the mutator, "
    "for example a seed with no tree file. "
    "Fuzz trees and trim trees: the new entries that got the tree of a fuzz "
    "output or of a trim output, with no parse."
)

# A newer column of grammar_mutator_stats. The report shows it only if a file
# has it.
CLEARS_COLUMN = "cache_clears"
CLEARS_HEADING = "Cache clears"
CLEARS_TEXT = (
    "Cache clears: the times that the mutator cleared the parse cache "
    "(`PARSE_CACHE_STATES`). A growth value is n/a if the window has a clear."
)

# The newer columns of the fuzz outputs. The report shows them only if a file
# has them.
OUTPUT_COLUMNS = ("fuzz_outputs", "dup_outputs", "big_outputs")
OUTPUT_HEADINGS = ["Outputs", "Known", "Too big", "Dropped"]
# The columns of the harness results (newer still). The report shows a table
# of them only if a file has them.
STATUS_COLUMNS = ("status_ok", "status_syntax", "status_error", "status_other", "status_none")
STATUS_HEADINGS = ["Run", "Counted runs", "OK", "Syntax error", "Error", "Other", "No report"]
STATUS_TEXT = (
    "Harness results: the runs of the fuzz outputs, by the result that the "
    "harness reported (see doc/harness-status.md of the mutator), at "
    "the last line of the statistics file. For a resumed run, the counts are "
    "summed over the sessions of the file. A run whose target never reported "
    "has no row."
)
OUTPUT_TEXT = (
    "Outputs: the outputs of the fuzz stage. Known and too big: the outputs "
    "that the mutator dropped, because AFL++ ran the same bytes before "
    "(`OUTPUT_HASHES`) or because they were above the size limit. AFL++ did "
    "not run them. Dropped: the share of the outputs that the mutator dropped."
)

# The stages of the fuzz stage, in the order of their columns, and the
# columns of each stage (newer than the status columns). The report shows a
# table of them only if a file has them.
STAGES = ("rules", "random", "recursive", "splice")
STAGE_PARTS = ("outputs", "ok", "syntax", "error", "other", "none")
STAGE_COLUMNS = tuple(f"{stage}_{part}" for stage in STAGES for part in STAGE_PARTS)
# The token stage is newer than the stage weights. A file with its columns
# gives one more stage.
TOKEN_STAGE = "token"
TOKEN_COLUMNS = tuple(f"{TOKEN_STAGE}_{part}" for part in STAGE_PARTS)
STAGE_HEADINGS = ["Run", "Stage", "Outputs", "Counted runs", "OK", "Syntax error", "Error", "Other", "No report"]
STAGE_TEXT = (
    "The outputs of each stage of the mutator, and the runs of these outputs "
    "by the result that the harness reported. The values come from the last "
    "line of the statistics file. For a resumed run, they are summed over the "
    "sessions of the file. Outputs also counts the outputs that the "
    "mutator dropped. The shares are of the counted runs of the stage. A run "
    "whose target never reported has no rows."
)
STAGE_SUMS_EQUAL = "The sums over the stages are equal to the totals in each run."
STAGE_SUMS_DIFFER = "The sums over the stages are not equal to the totals in: {runs}."

STAGE_SECTION = """
## Validity by stage

{text}

{table}

{sums}
"""

# The weights of the random, random recursive, and splicing mutations (newer
# than the stage columns). The report shows them only for the runs whose
# weights changed.
WEIGHT_STAGES = ("random", "recursive", "splice")
WEIGHT_COLUMNS = tuple(f"{stage}_weight" for stage in WEIGHT_STAGES)
WEIGHT_HEADINGS = ["Run", "Stage", "First", "Last", "Lowest", "Highest"]
WEIGHT_TEXT = (
    "The weights of the random, random recursive, and splicing mutations "
    "(`STAGE_WEIGHTS=adaptive`). The columns give the weight at the first and "
    "the last line of the statistics file, and the lowest and the highest "
    "weight. A run whose weights never changed has no rows."
)

WEIGHT_SECTION = """
## Stage weights

{text}

{table}
"""

REPEAT_HEADINGS = [
    "Run",
    "Repeats",
    "Edges (median)",
    "Edges (lowest)",
    "Edges (highest)",
    "Executions/s (median)",
    "OK (median)",
]
REPEAT_TEXT = (
    "The runs with more than one repeat (`--repeat`). The values come from "
    "the runs table; OK is the share of the counted runs that the harness "
    "reported as OK. A median is n/a if a repeat has no value."
)

REPEAT_SECTION = """
## Repeats

{text}

{table}
"""

# The grammar of a run, from the prefix of its name. The qjs runs use the
# JavaScript grammar.
GRAMMAR_PREFIXES = (("js-", "javascript"), ("qjs-", "javascript"), ("ruby-", "ruby"))

PLACEHOLDER = "Write this section by hand."

SKELETON = """\
# Smoke campaign {title}

## What it measured

{placeholder}

## Commands

{placeholder}

## Notes

{placeholder}

{block}
"""

NOTE = (
    "n/a means that the value is not known: the file or the line is missing, "
    "the run did not reach the time, the mutator gave -1, or the window has "
    f"fewer than {MIN_WINDOW_PARSES:,} parses. "
    "The heap is the heap of the whole `afl-fuzz` process. It includes the "
    "chunk store and the AFL++ test case cache, and it comes from glibc on "
    "Linux. The window of the growth values is the second half of the run "
    'time. "bad <file>" means that the file has a line that the script '
    'cannot read, so the report shows the file as missing. "mutator commit" '
    "names a run of another commit than versions.txt. Compare results only "
    "at the same versions, seeds, and platform."
)

REPORT = """\
## Platform

```
{platform}
```

## Versions

```
{versions}
```

## Runs

{runs}
{repeats}
{other}## Coverage over time

The edges that AFL++ found at each time of the run.

{coverage}

## Finds by stage

The queue entries of each run by the stage that found them (the `op:` part of
the file name). `seed` is an initial seed.

{finds}
{stages}{weights}
## Parse cache

The first and the last line of `grammar_mutator_stats`:

{cache_lines}

The growth over the second half of the run time, next to the `cache` mode
result in `doc/benchmarks/2026-11-27-2/`:

{cache_growth}

## Note

{note}
"""


class ReportError(Exception):
    """An error in the input. The message names the file."""


@dataclass
class StatsLine:
    unix_time: int
    parses: int
    failed: int
    limit: int
    parser_states: int
    lexer_states: int
    heap_kb: int
    pick_parses: int | None = None
    new_parses: int | None = None
    fuzz_trees: int | None = None
    trim_trees: int | None = None
    cache_clears: int | None = None
    fuzz_outputs: int | None = None
    dup_outputs: int | None = None
    big_outputs: int | None = None
    status_ok: int | None = None
    status_syntax: int | None = None
    status_error: int | None = None
    status_other: int | None = None
    status_none: int | None = None
    # The values of STAGE_COLUMNS (and of TOKEN_COLUMNS if the file has them),
    # in their order. parse_cache sets them.
    stages: tuple | None = field(default=None, init=False)
    # The values of WEIGHT_COLUMNS, in their order. parse_cache sets them.
    weights: tuple | None = field(default=None, init=False)


@dataclass
class Run:
    name: str
    info: dict
    labels: dict
    stats: dict | None
    plot: list = field(default_factory=list)
    cache: list | None = None
    # The files of the run that the script could not read
    bad_files: list = field(default_factory=list)


def read_text(path: Path) -> str:
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def parse_key_values(path: Path) -> dict:
    """Read "key: value" lines. The first ':' ends the key."""
    values = {}
    for number, line in enumerate(read_text(path).splitlines(), 1):
        if not line.strip():
            continue
        key, sep, value = line.partition(":")
        if not sep or not key.strip():
            raise ReportError(f"{path}:{number}: not a 'key: value' line")
        values[key.strip()] = value.strip()
    return values


def parse_plot(path: Path) -> list:
    """Return (relative_time, edges_found) pairs of plot_data."""
    lines = read_text(path).splitlines()
    if not lines or not lines[0].startswith("#"):
        raise ReportError(f"{path}: no header line")
    names = [n.strip() for n in lines[0].lstrip("#").split(",")]
    try:
        time_column = names.index("relative_time")
        edges_column = names.index("edges_found")
    except ValueError:
        raise ReportError(f"{path}: no relative_time or edges_found column") from None
    points = []
    for number, line in enumerate(lines[1:], 2):
        if not line.strip():
            continue
        cells = [c.strip() for c in line.split(",")]
        try:
            points.append((int(cells[time_column]), int(cells[edges_column])))
        except (IndexError, ValueError):
            raise ReportError(f"{path}:{number}: bad line") from None
    return points


def parse_cache(path: Path) -> list:
    text = read_text(path).splitlines()
    if not text or not text[0].startswith("#"):
        raise ReportError(f"{path}: no header line")
    names = [n.strip() for n in text[0].lstrip("#").split(",")]
    # The StatsLine fields and the indexes of their columns
    try:
        pairs = [(field, names.index(name)) for field, name in CACHE_COLUMNS.items()]
    except ValueError:
        raise ReportError(f"{path}: a column is missing") from None
    own = [(name, names.index(name)) for name in OWN_COLUMNS if name in names]
    if len(own) == len(OWN_COLUMNS):
        pairs += own
    if CLEARS_COLUMN in names:
        pairs.append(("cache_clears", names.index(CLEARS_COLUMN)))
    outputs = [(name, names.index(name)) for name in OUTPUT_COLUMNS if name in names]
    if len(outputs) == len(OUTPUT_COLUMNS):
        pairs += outputs
    status = [(name, names.index(name)) for name in STATUS_COLUMNS if name in names]
    if len(status) == len(STATUS_COLUMNS):
        pairs += status
    stages = [names.index(name) for name in STAGE_COLUMNS if name in names]
    if len(stages) != len(STAGE_COLUMNS):
        stages = []
    elif all(name in names for name in TOKEN_COLUMNS):
        stages += [names.index(name) for name in TOKEN_COLUMNS]
    weights = [names.index(name) for name in WEIGHT_COLUMNS if name in names]
    if len(weights) != len(WEIGHT_COLUMNS):
        weights = []
    lines = []
    for number, line in enumerate(text[1:], 2):
        if not line.strip():
            continue
        cells = [c.strip() for c in line.split(",")]
        if len(cells) != len(names):
            raise ReportError(f"{path}:{number}: bad line")
        try:
            stats_line = StatsLine(**{name: int(cells[c]) for name, c in pairs})
            if stages:
                stats_line.stages = tuple(int(cells[c]) for c in stages)
            if weights:
                stats_line.weights = tuple(int(cells[c]) for c in weights)
            lines.append(stats_line)
        except ValueError:
            raise ReportError(f"{path}:{number}: bad line") from None
    return lines


def load_run(folder: Path) -> Run:
    entries = parse_key_values(folder / "run.txt")
    labels = {key[len("op.") :]: int(value) for key, value in entries.items() if key.startswith("op.")}
    info = {k: v for k, v in entries.items() if not k.startswith("op.")}
    run = Run(folder.name, info, labels, None)
    # A file of AFL++ or of the mutator can end in a partial line, for
    # example when the disk is full. The report then treats the file as
    # missing and names it, so that the other files and runs still show.
    try:
        if (folder / "fuzzer_stats").is_file():
            run.stats = parse_key_values(folder / "fuzzer_stats")
    except ReportError:
        run.bad_files.append("fuzzer_stats")
    try:
        if (folder / "plot_data").is_file():
            run.plot = parse_plot(folder / "plot_data")
    except ReportError:
        run.bad_files.append("plot_data")
    try:
        if (folder / "grammar_mutator_stats").is_file():
            run.cache = parse_cache(folder / "grammar_mutator_stats")
    except ReportError:
        run.bad_files.append("grammar_mutator_stats")
    return run


def load_runs(folder: Path) -> list:
    folders = [p for p in Path(folder).iterdir() if (p / "run.txt").is_file()]
    if not folders:
        raise ReportError(f"{folder}: no run folder (a folder with run.txt)")

    def order(path: Path) -> tuple:
        base, repeat = run_and_repeat(path.name)
        if base in RUN_ORDER:
            return (0, RUN_ORDER.index(base), repeat, "")
        return (1, 0, 0, path.name)

    return [load_run(p) for p in sorted(folders, key=order)]


def run_and_repeat(name: str) -> tuple:
    """Return the run and the repeat number of a run folder name.

    A folder of one repeat of a known run has the name <run>-<i>. Any other
    name is a run with repeat 0.
    """
    match = REPEAT_NAME.fullmatch(name)
    if match and match["run"] in RUN_ORDER:
        return match["run"], int(match["repeat"])
    return name, 0


def number(value: object) -> int | None:
    """Return an int from a text value, or None."""
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def count(value: int | None) -> str:
    return NA if value is None else f"{value:,}"


def kb(value: int | None) -> str:
    return NA if value is None else f"{value:,} KB"


def duration(seconds: int | None) -> str:
    if seconds is None:
        return NA
    return f"{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"


def time_label(seconds: int) -> str:
    if seconds % 3600 == 0:
        return f"{seconds // 3600} h"
    if seconds % 60 == 0:
        return f"{seconds // 60} min"
    return f"{seconds} s"


def table(header: list, rows: list) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def stat(run: Run, key: str) -> str | None:
    if run.stats is None:
        return None
    return run.stats.get(key)


def run_time(run: Run) -> int | None:
    return number(stat(run, "run_time"))


def rate(run: Run) -> float | None:
    """The executions per second of a run."""
    execs, seconds = number(stat(run, "execs_done")), run_time(run)
    return execs / seconds if execs is not None and seconds else None


def version_notes(run: Run, versions: dict) -> list:
    """The notes of a run of another mutator commit or of another run mode
    than versions.txt."""
    notes = []
    commit = versions.get("mutator_commit")
    run_commit = run.info.get("mutator_commit")
    if run_commit and commit and run_commit != commit:
        notes.append(f"mutator commit {run_commit}")
    mode = versions.get("run_mode")
    run_mode = run.info.get("run_mode")
    if run_mode and mode and run_mode != mode:
        notes.append(f"run mode {run_mode}")
    return notes


def run_rows(runs: list, versions: dict) -> list:
    """Return the rows of the runs table.

    VERSIONS holds the lines of versions.txt. A run of another mutator
    commit or of another run mode gets a note. "Run one run again" writes
    versions.txt again, so the other runs can differ from it.
    """
    rows = []
    for run in runs:
        seconds = run_time(run)
        planned = number(run.info.get("planned_seconds"))
        execs = number(stat(run, "execs_done"))
        per_second = rate(run)
        notes = []
        if run.stats is None:
            if "fuzzer_stats" in run.bad_files:
                notes.append("bad fuzzer_stats")
            else:
                notes.append("no fuzzer_stats")
        elif seconds is not None and planned is not None and seconds + COVERAGE_SLACK < planned:
            notes.append("stopped early")
        exit_code = number(run.info.get("exit_code"))
        if exit_code is None:
            notes.append("no exit code")
        elif exit_code != 0:
            notes.append(f"exit code {exit_code}")
        notes += [f"bad {name}" for name in run.bad_files if name != "fuzzer_stats"]
        notes += version_notes(run, versions)
        timeouts = number(run.info.get("seed_timeouts"))
        if timeouts:
            notes.append(f"{count(timeouts)} seeds timed out")
        # A run that continued after a stop (in-container.sh --resume)
        resumes = number(run.info.get("resumes"))
        if resumes == 1:
            notes.append("resumed once")
        elif resumes:
            notes.append(f"resumed {count(resumes)} times")
        rows.append(
            [
                run.name,
                run.info.get("start_utc", NA),
                duration(planned),
                duration(seconds),
                count(number(run.info.get("seeds"))),
                count(number(run.info.get("seed_trees"))),
                count(execs),
                NA if per_second is None else f"{per_second:,.1f}",
                count(number(stat(run, "edges_found"))),
                stat(run, "bitmap_cvg") or NA,
                count(number(stat(run, "corpus_count"))),
                count(number(stat(run, "saved_crashes"))),
                count(number(stat(run, "saved_hangs"))),
                stat(run, "stability") or NA,
                "; ".join(notes),
            ]
        )
    return rows


def is_afl_run(run: Run) -> bool:
    return run.info.get("tool", AFL_TOOL) == AFL_TOOL


def other_rows(runs: list, versions: dict) -> list:
    """Return the rows of the table of the other fuzzers."""
    rows = []
    for run in runs:
        info = run.info
        planned = number(info.get("planned_seconds"))
        seconds = number(info.get("fuzz_seconds"))
        imported = number(info.get("import_seconds"))
        execs = number(info.get("execs"))
        rate = NA
        total = (seconds or 0) + (imported or 0)
        if execs is not None and total:
            rate = f"{execs / total:,.1f}"
        notes = []
        if seconds is None or (planned is not None and seconds + COVERAGE_SLACK < planned):
            notes.append("stopped early")
        exit_code = number(info.get("exit_code"))
        if exit_code is None:
            notes.append("no exit code")
        elif exit_code != 0:
            notes.append(f"exit code {exit_code}")
        stop = info.get("stop")
        if stop and stop != "deadline":
            notes.append(f"stop {stop}")
        sampled = number(info.get("seeds_sampled"))
        if sampled is not None:
            notes.append(f"seed sample {count(sampled)}")
        too_large = number(info.get("seeds_too_large"))
        if too_large is not None:
            programs = "program" if too_large == 1 else "programs"
            limit = count(number(info.get("max_instructions")))
            notes.append(f"{count(too_large)} {programs} above {limit} instructions left out")
        compiled = number(info.get("compile_seconds"))
        if compiled is not None:
            notes.append(f"seed compile {duration(compiled)}")
        imported_seeds = number(info.get("seed_import_seconds"))
        if imported_seeds is not None:
            notes.append(f"seed import {duration(imported_seeds)}")
        mode = info.get("fuzzilli_import_mode")
        if mode and mode != "default":
            notes.append(f"import mode {mode}")
        notes += version_notes(run, versions)
        rows.append(
            [
                run.name,
                info.get("tool", NA),
                info.get("start_utc", NA),
                duration(planned),
                duration(imported),
                duration(seconds),
                count(number(info.get("seeds"))),
                count(number(info.get("seeds_compiled"))),
                count(number(info.get("seeds_imported"))),
                count(execs),
                rate,
                count(number(info.get("corpus"))),
                count(number(info.get("crashes"))),
                count(number(info.get("timeouts"))),
                info.get("tool_coverage", NA),
                "; ".join(notes),
            ]
        )
    return rows


def render_other(runs: list, versions: dict) -> str:
    """Return the section of the other fuzzers, or nothing without such a run."""
    if not runs:
        return ""
    return f"## Other fuzzers\n\n{table(OTHER_HEADINGS, other_rows(runs, versions))}\n\n{OTHER_TEXT}\n\n"


def coverage_times(runs: list) -> list:
    planned = [number(r.info.get("planned_seconds")) for r in runs]
    largest = max((p for p in planned if p is not None), default=COVERAGE_TIMES[-1])
    times = [t for t in COVERAGE_TIMES if t <= largest]
    if largest not in times:
        times.append(largest)
    return times


def edges_at(run: Run, seconds: int) -> str:
    reached = run_time(run)
    if reached is None or reached < seconds - COVERAGE_SLACK:
        return NA
    before = [edges for t, edges in run.plot if t <= seconds]
    return count(before[-1]) if before else NA


def render_coverage(runs: list) -> str:
    times = coverage_times(runs)
    rows = [[run.name] + [edges_at(run, t) for t in times] for run in runs]
    return table(["Run"] + [time_label(t) for t in times], rows)


def render_finds(runs: list) -> str:
    labels = sorted({label for run in runs for label in run.labels})
    if "seed" in labels:
        labels.remove("seed")
        labels.insert(0, "seed")
    rows = []
    for label in labels:
        row = [label]
        row.extend(count(run.labels.get(label, 0)) if run.labels else NA for run in runs)
        rows.append(row)
    return table(["Label"] + [run.name for run in runs], rows)


def known(value: int) -> int | None:
    """The mutator writes -1 for a value that it does not know."""
    return None if value < 0 else value


def utc(unix_time: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(unix_time))


def cache_line_row(
    run: Run,
    which: str,
    line: StatsLine | None,
    show_own: bool = False,
    show_clears: bool = False,
    show_outputs: bool = False,
) -> list:
    if line is None:
        return [run.name, which] + [NA] * (7 + 4 * show_own + show_clears + 4 * show_outputs)
    clears = [count(line.cache_clears)] if show_clears else []
    outputs = []
    if show_outputs:
        dropped = NA
        # The file has the three output columns or none of them
        if line.fuzz_outputs and line.dup_outputs is not None and line.big_outputs is not None:
            share = (line.dup_outputs + line.big_outputs) * 100 / line.fuzz_outputs
            dropped = f"{share:.1f}%"
        outputs = [
            count(line.fuzz_outputs),
            count(line.dup_outputs),
            count(line.big_outputs),
            dropped,
        ]
    own = []
    if show_own:
        own = [
            count(line.pick_parses),
            count(line.new_parses),
            count(line.fuzz_trees),
            count(line.trim_trees),
        ]
    return [
        run.name,
        which,
        utc(line.unix_time),
        count(line.parses),
        count(line.failed),
        count(line.limit),
        *own,
        count(known(line.parser_states)),
        count(known(line.lexer_states)),
        kb(known(line.heap_kb)),
        *clears,
        *outputs,
    ]


def per_10000(start: int | None, end: int | None, parses: int) -> int | None:
    if start is None or end is None:
        return None
    return round((end - start) * 10000 / parses)


def grammar(run: Run) -> str | None:
    for prefix, name in GRAMMAR_PREFIXES:
        if run.name.startswith(prefix):
            return name
    return None


def cache_growth_row(run: Run) -> list:
    reference = CACHE_REFERENCE.get(grammar(run))
    ref_states = count(reference[0]) if reference else NA
    ref_heap = kb(reference[1]) if reference else NA
    if not run.cache:
        return [run.name, NA, NA, NA, ref_states, ref_heap]
    first, last = run.cache[0], run.cache[-1]
    # The window starts at the last line at or before the middle of the run
    # time, so it covers at least the second half. It starts no earlier than
    # the last session of a resumed run: the values of two processes do not
    # subtract.
    middle = (first.unix_time + last.unix_time) / 2
    at_middle = max(i for i, line in enumerate(run.cache) if line.unix_time <= middle)
    last_session = max(
        (i for i in range(1, len(run.cache)) if new_session(run.cache[i - 1], run.cache[i])),
        default=0,
    )
    start = run.cache[max(at_middle, last_session)]
    parses = last.parses - start.parses
    states = heap = NA
    # A clear makes the states and the heap drop
    cleared = (start.cache_clears or 0) != (last.cache_clears or 0)
    if parses >= MIN_WINDOW_PARSES and not cleared:
        states = count(per_10000(known(start.parser_states), known(last.parser_states), parses))
        heap = kb(per_10000(known(start.heap_kb), known(last.heap_kb), parses))
    return [run.name, count(parses), states, heap, ref_states, ref_heap]


def share(part: int, total: int) -> str:
    return f"{part * 100 / total:.1f}%" if total else NA


def reported(counts: list | tuple) -> bool:
    """True if a harness reported a result. COUNTS are in the order ok,
    syntax, error, other, none; a target with no harness counts only none."""
    return sum(counts) != counts[-1]


# The values of a statistics line that only grow during one session of the
# mutator. The states, the heap, and the chunk store values can drop.
GROWING = ("parses", "failed", "limit", "fuzz_outputs", "dup_outputs", "big_outputs", *STATUS_COLUMNS)


def new_session(before: StatsLine, line: StatsLine) -> bool:
    """True if LINE starts a new session: a value that only grows dropped.

    Each start of AFL++ (also a resume) is a new process, so its counts
    start again from 0 in its first line.
    """
    for name in GROWING:
        old, new = getattr(before, name), getattr(line, name)
        if old is not None and new is not None and new < old:
            return True
    if before.stages and line.stages:
        return any(new < old for old, new in zip(before.stages, line.stages))
    return False


def session_ends(lines: list) -> list:
    """The last line of each session of a statistics file, in their order."""
    ends = []
    for before, line in zip(lines, lines[1:]):
        if new_session(before, line):
            ends.append(before)
    return [*ends, lines[-1]] if lines else []


def harness_counts(run: Run) -> list | None:
    """The harness results of a run, in the order of STATUS_COLUMNS: the
    counts of the last line, summed over the sessions of a resumed run. None
    if its file has none or if no harness reported."""
    ends = session_ends(run.cache or [])
    if not ends or ends[-1].status_ok is None:
        return None
    counts = [sum(getattr(line, name) or 0 for line in ends) for name in STATUS_COLUMNS]
    return counts if reported(counts) else None


def status_row(run: Run) -> list | None:
    """The row of the harness results of a run, or None (see harness_counts)."""
    counts = harness_counts(run)
    if counts is None:
        return None
    total = sum(counts)
    return [run.name, count(total), *(share(c, total) for c in counts)]


def stage_names(values: tuple | list) -> tuple:
    """The names of the stages of the stage values of a line."""
    return (*STAGES, TOKEN_STAGE) if len(values) > len(STAGE_COLUMNS) else STAGES


def stage_rows(run: Run) -> list:
    """The rows of the validity table of a run: one row for each stage. An
    empty list if its file has no stage columns or if no harness reported.
    The values of a resumed run are summed over the sessions of its file."""
    ends = [line for line in session_ends(run.cache or []) if line.stages is not None]
    if not ends:
        return []
    values = [sum(column) for column in zip(*(line.stages for line in ends))]
    width = len(STAGE_PARTS)
    names = stage_names(values)
    # Each stage: outputs, ok, syntax, error, other, none
    stages = [values[i * width : (i + 1) * width] for i in range(len(names))]
    if not any(reported(values[1:]) for values in stages):
        return []
    rows = []
    for name, values in zip(names, stages):
        runs = sum(values[1:])
        rows.append([run.name, name, count(values[0]), count(runs), *(share(v, runs) for v in values[1:])])
    return rows


def stage_sums_equal(line: StatsLine) -> bool:
    """True if the sums over the stages of a line are its totals."""
    stages = line.stages or ()
    width = len(STAGE_PARTS)
    sums = [sum(stages[i * width + part] for i in range(len(stage_names(stages)))) for part in range(width)]
    totals = [getattr(line, name) for name in ("fuzz_outputs", *STATUS_COLUMNS)]
    return sums == totals


def render_stages(runs: list) -> str:
    """The section of the validity of each stage, or "" if no run has it."""
    rows = []
    differ = []
    for run in runs:
        run_rows = stage_rows(run)
        if not run_rows:
            continue
        rows += run_rows
        if not all(stage_sums_equal(line) for line in session_ends(run.cache or [])):
            differ.append(run.name)
    if not rows:
        return ""
    sums = STAGE_SUMS_DIFFER.format(runs=", ".join(differ)) if differ else STAGE_SUMS_EQUAL
    return STAGE_SECTION.format(text=STAGE_TEXT, table=table(STAGE_HEADINGS, rows), sums=sums)


def weight_rows(run: Run) -> list:
    """The rows of the weight table of a run: one row for each mutation. No
    rows if its file has no weight columns or if the weights never changed."""
    lines = [line.weights for line in run.cache or () if line.weights is not None]
    if len(set(lines)) < 2:
        return []
    rows = []
    for i, name in enumerate(WEIGHT_STAGES):
        values = [weights[i] for weights in lines]
        rows.append([run.name, name, *(count(v) for v in (values[0], values[-1], min(values), max(values)))])
    return rows


def render_weights(runs: list) -> str:
    """The section of the stage weights, or "" if no run has one."""
    rows = [row for run in runs for row in weight_rows(run)]
    if not rows:
        return ""
    return WEIGHT_SECTION.format(text=WEIGHT_TEXT, table=table(WEIGHT_HEADINGS, rows))


def median(values: list) -> float | None:
    """The median of the values, or None if a value is None."""
    if not values or any(v is None for v in values):
        return None
    return statistics.median(values)


def median_text(value: float | None) -> str:
    """A median of whole numbers: a whole number, or one decimal for a half."""
    if value is None:
        return NA
    return count(int(value)) if value == int(value) else f"{value:,.1f}"


def ok_share(run: Run) -> float | None:
    """The share of the counted runs that the harness reported as OK."""
    counts = harness_counts(run)
    return None if counts is None else counts[0] * 100 / sum(counts)


def render_repeats(runs: list) -> str:
    """The section of the runs with repeats, or "" if no run has two."""
    groups = {}
    for run in runs:
        base, repeat = run_and_repeat(run.name)
        if repeat:
            groups.setdefault(base, []).append(run)
    rows = []
    for base, group in groups.items():
        if len(group) < 2:
            continue
        edges = [number(stat(run, "edges_found")) for run in group]
        known = [e for e in edges if e is not None]
        middle = median(edges)
        rates = median([rate(run) for run in group])
        ok = median([ok_share(run) for run in group])
        rows.append(
            [
                base,
                str(len(group)),
                median_text(middle),
                count(min(known)) if known else NA,
                count(max(known)) if known else NA,
                NA if rates is None else f"{rates:,.1f}",
                NA if ok is None else f"{ok:.1f}%",
            ]
        )
    if not rows:
        return ""
    return REPEAT_SECTION.format(text=REPEAT_TEXT, table=table(REPEAT_HEADINGS, rows))


def render_cache(runs: list) -> tuple:
    show_own = any(line.pick_parses is not None for run in runs for line in run.cache or [])
    show_clears = any(line.cache_clears is not None for run in runs for line in run.cache or [])
    show_outputs = any(line.fuzz_outputs is not None for run in runs for line in run.cache or [])
    flags = (show_own, show_clears, show_outputs)
    lines = []
    for run in runs:
        first = run.cache[0] if run.cache else None
        last = run.cache[-1] if run.cache else None
        lines.append(cache_line_row(run, "first", first, *flags))
        lines.append(cache_line_row(run, "last", last, *flags))
    line_table = table(
        ["Run", "Line", "Time (UTC)", "Parses", "Failed", "Limit"]
        + (OWN_HEADINGS if show_own else [])
        + ["Parser states", "Lexer states", "Heap"]
        + ([CLEARS_HEADING] if show_clears else [])
        + (OUTPUT_HEADINGS if show_outputs else []),
        lines,
    )
    if show_own:
        line_table += "\n\n" + OWN_TEXT
    if show_clears:
        line_table += "\n\n" + CLEARS_TEXT
    if show_outputs:
        line_table += "\n\n" + OUTPUT_TEXT
    status_rows = [row for row in (status_row(run) for run in runs) if row]
    if status_rows:
        line_table += "\n\n" + table(STATUS_HEADINGS, status_rows) + "\n\n" + STATUS_TEXT
    growth_table = table(
        [
            "Run",
            "Parses in window",
            "Parser states per 10,000 parses",
            "Heap growth per 10,000 parses",
            "Cache mode: parser states",
            "Cache mode: heap",
        ],
        [cache_growth_row(run) for run in runs],
    )
    return line_table, growth_table


def text_block(path: Path) -> str:
    if not path.is_file():
        return NA
    return read_text(path).rstrip("\n")


def render(folder: Path) -> str:
    folder = Path(folder)
    if not folder.is_dir():
        raise ReportError(f"{folder}: not a folder")
    loaded = load_runs(folder)
    runs = [run for run in loaded if is_afl_run(run)]
    others = [run for run in loaded if not is_afl_run(run)]
    versions = {}
    if (folder / "versions.txt").is_file():
        versions = parse_key_values(folder / "versions.txt")
    cache_lines, cache_growth = render_cache(runs)
    return REPORT.format(
        platform=text_block(folder / "platform.txt"),
        versions=text_block(folder / "versions.txt"),
        runs=table(
            [
                "Run",
                "Start (UTC)",
                "Planned",
                "Run time",
                "Seeds",
                "Seed trees",
                "Executions",
                "Executions/s",
                "Edges",
                "Map coverage",
                "Corpus",
                "Crashes",
                "Hangs",
                "Stability",
                "Note",
            ],
            run_rows(runs, versions),
        ),
        repeats=render_repeats(runs),
        other=render_other(others, versions),
        coverage=render_coverage(runs),
        finds=render_finds(runs),
        stages=render_stages(runs),
        weights=render_weights(runs),
        cache_lines=cache_lines,
        cache_growth=cache_growth,
        note=NOTE,
    )


def update_readme(text: str | None, generated: str, title: str, where: str = "README.md") -> str:
    """Put the generated part between the markers of the README text.

    TITLE is the name of the result folder. It names a new README.
    WHERE is the path of the README. It starts the text of an error.
    """
    block = f"{START_MARKER}\n\n{generated}\n{END_MARKER}"
    if text is None:
        return SKELETON.format(title=title, placeholder=PLACEHOLDER, block=block)
    starts = text.count(START_MARKER)
    ends = text.count(END_MARKER)
    if starts != 1 or ends != 1:
        raise ReportError(f"{where}: need exactly one start marker and one end marker (found {starts} and {ends})")
    begin = text.index(START_MARKER)
    end = text.index(END_MARKER)
    if end < begin:
        raise ReportError(f"{where}: the end marker is before the start marker")
    return text[:begin] + block + text[end + len(END_MARKER) :]


def read_readme(folder: Path) -> str | None:
    path = Path(folder) / "README.md"
    if not path.exists():
        return None
    # newline="" keeps the line endings as they are
    with open(path, encoding="utf-8", newline="") as handle:
        return handle.read()


def expected_readme(folder: Path) -> str:
    folder = Path(folder)
    return update_readme(
        read_readme(folder),
        render(folder),
        folder.resolve().name,
        str(folder / "README.md"),
    )


def check(folder: Path) -> bool:
    """Return True if README.md is what the script writes."""
    current = read_readme(folder)
    return current is not None and current == expected_readme(folder)


def main(argv: list) -> int:
    if any(a in ("-h", "--help") for a in argv):
        print(USAGE)
        return 0
    args = [a for a in argv if a != "--check"]
    checking = len(args) != len(argv)
    if len(argv) - len(args) > 1 or len(args) != 1 or args[0].startswith("-"):
        print(USAGE, file=sys.stderr)
        return 2
    folder = Path(args[0])
    try:
        wanted = expected_readme(folder)
        if checking:
            if read_readme(folder) != wanted:
                print(
                    f"report.py: {folder / 'README.md'} is not up to date",
                    file=sys.stderr,
                )
                return 1
            return 0
        with open(folder / "README.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(wanted)
    except ReportError as exc:
        print(f"report.py: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(
            f"report.py: {exc.filename or folder}: {exc.strerror or exc}",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
