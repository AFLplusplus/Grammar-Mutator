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
"""Exclude lists from the linker output, and the count of the reachable code (doc/coverage.md).

Usage: python -m grammar_mutator.coverage.reachable not-linked LINKER_LOG SOURCE_ROOT OUT
           [--functions FUNCTIONS_JSON]
       python -m grammar_mutator.coverage.reachable report EXCLUDE COVERAGE_JSON

not-linked  Read the output of a link with --print-gc-sections (GNU ld or
            lld). Write an exclude list with one entry for each function
            that the linker removed. --functions reads coverage.json, and
            the list then leaves out each function that the coverage build
            does not hold.
report      Print the excluded functions by file, and the counts of all,
            excluded, and reachable regions.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from grammar_mutator.campaign.report import table
from grammar_mutator.coverage.profile import CoverageError
from grammar_mutator.coverage.report import Exclusion, plain_name

REASON = "not linked: the linker removed this function"

# The prefixes of the sections of a function. The longer prefix comes first.
SECTIONS = (".text.unlikely.", ".text.startup.", ".text.hot.", ".text.")
SOURCE_SUFFIXES = (".c", ".cc", ".cpp")
OBJECT_SUFFIXES = (".obj", ".o")

# GNU ld: removing unused section '.text.f' in file 'a.o' (older versions
# also write "section from")
GNU_LINE = re.compile(r"removing unused section(?: from)? '([^']+)' in file '(.+)'\s*$")
# lld: removing unused section a.o:(.text.f), or libx.a(b.o):(.text.f)
LLD_LINE = re.compile(r"removing unused section (.+):\((\S+)\)\s*$")


def removed_sections(log: str) -> list:
    """Return (object, section) of each section that the linker removed."""
    removed = []
    for line in log.splitlines():
        if "removing unused section" not in line:
            continue
        gnu = GNU_LINE.search(line)
        lld = None if gnu else LLD_LINE.search(line)
        if gnu:
            removed.append((gnu.group(2), gnu.group(1)))
        elif lld:
            removed.append((lld.group(1), lld.group(2)))
        else:
            raise CoverageError(f"unknown form of a linker line: {line}")
    return removed


def function_of(section: str) -> str | None:
    """Return the function of a section name, or None if the section holds no function."""
    for prefix in SECTIONS:
        if section.startswith(prefix):
            return section[len(prefix) :] or None
    return None


def object_parts(path: str) -> tuple:
    """Return the folders and the file name of an object, or of the member of an archive."""
    member = re.search(r"\(([^()]+)\)$", path)
    parts = Path(member.group(1) if member else path).parts
    return parts[:-1], parts[-1]


def source_names(name: str) -> list:
    """Return the names of the sources of an object name: "a.c.obj" and "a.o" both give "a.c"."""
    for suffix in OBJECT_SUFFIXES:
        if name.endswith(suffix):
            name = name[: -len(suffix)]
            break
    if name.endswith(SOURCE_SUFFIXES):
        return [name]
    return [name + suffix for suffix in SOURCE_SUFFIXES]


def source_index(root: Path) -> dict:
    """Return the paths of the source files below ROOT, by file name."""
    index: dict = defaultdict(list)
    for path in sorted(root.rglob("*")):
        if path.suffix in SOURCE_SUFFIXES and path.is_file():
            index[path.name].append(path)
    return index


def source_of(path: str, root: Path, index: dict) -> Path:
    """Return the source file of an object.

    The file is the one file below ROOT with the name of the object. If two
    files have this name, the folders of the object path choose the one whose
    folders end the object folders, as in a CMake object path.
    """
    folders, name = object_parts(path)
    found = [candidate for source in source_names(name) for candidate in index.get(source, [])]
    if len(found) > 1:
        scored = []
        for candidate in found:
            parent = candidate.relative_to(root).parts[:-1]
            if parent and folders[len(folders) - len(parent) :] == parent:
                scored.append((len(parent), candidate))
        best = [candidate for size, candidate in scored if size == max(size for size, _ in scored)] if scored else []
        found = best if len(best) == 1 else found
    if not found:
        raise CoverageError(f"no source file for the object {path} below {root}")
    if len(found) > 1:
        raise CoverageError(f"more than one source file for the object {path}: {', '.join(map(str, found))}")
    return found[0]


def not_linked(log: str, root: Path, known: set | None = None) -> tuple:
    """Return the entries of the exclude list, and the number of entries that KNOWN leaves out.

    An entry is (file, function). KNOWN is the set of (file, function) pairs
    of the coverage build, or None for no filter.
    """
    index = source_index(root)
    entries = set()
    for object_path, section in removed_sections(log):
        function = function_of(section)
        if function is not None:
            entries.add((str(source_of(object_path, root, index)), function))
    left_out = 0
    if known is not None:
        left_out = len(entries - known)
        entries &= known
    return sorted(entries), left_out


def format_list(entries: list) -> str:
    """Return the text of an exclude list: a reason line above each file group."""
    lines = []
    previous = None
    for file, function in entries:
        if file != previous:
            lines.append(f"# {REASON}")
            previous = file
        lines.append(f"{file} {function}")
    return "\n".join(lines) + "\n" if lines else ""


def known_functions(coverage_json: Path) -> set:
    """Return (file, function name without the file prefix) of the functions of coverage.json."""
    report = json.loads(coverage_json.read_text(encoding="utf-8"))
    return {(row["file"], plain_name(row["name"])) for row in report["functions"]}


def read_reasons(path: Path) -> tuple:
    """Return the exclude list in PATH, and the reason (the last comment above) of each entry."""
    reasons = []
    reason = ""
    entries = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("#"):
            reason = line.lstrip("#").strip()
        elif line:
            entries.append(line)
            reasons.append(reason)
    return Exclusion.of(entries), reasons


def format_counts(exclude: Path, coverage_json: Path) -> str:
    """Return the excluded functions by file and the counts of the regions as Markdown.

    The excluded regions are counted as the totals of the scope "included"
    are: all regions of a file that a path entry names, and the regions of
    each function that a function entry names.
    """
    exclusion, reasons = read_reasons(exclude)
    report = json.loads(coverage_json.read_text(encoding="utf-8"))
    total = report["scopes"]["all"]["totals"]["corpus"]["regions"]["count"]
    rows: dict = {}

    def add(key: str, functions: int, regions: int, reason: str) -> None:
        row = rows.setdefault(key, [0, 0, []])
        row[0] += functions
        row[1] += regions
        if reason not in row[2]:
            row[2].append(reason)

    reason_of = dict(zip(exclusion.entries, reasons, strict=True))
    for entry, reason in reason_of.items():
        words = entry.split()
        if len(words) == 1:
            files = [row for row in report["files"] if row["file"].startswith(words[0])]
            names = [row for row in report["functions"] if row["file"].startswith(words[0])]
            add(entry, len(names), sum(row["regions"]["count"] for row in files), reason)
    for row in report["functions"]:
        if exclusion.keeps_file(row["file"]) and (row["file"], plain_name(row["name"])) in exclusion.functions:
            reason = reason_of[f"{row['file']} {plain_name(row['name'])}"]
            add(row["file"], 1, row["regions"]["count"], reason)
    excluded = sum(row[1] for row in rows.values())
    body = [[f"`{key}`", str(row[0]), str(row[1]), "; ".join(row[2])] for key, row in sorted(rows.items())]
    parts = [table(["File", "Functions", "Regions", "Reason"], body), ""]
    parts += [f"All regions: {total}", f"Excluded regions: {excluded}", f"Reachable regions: {total - excluded}"]
    return "\n".join(parts) + "\n"


def parser_for() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m grammar_mutator.coverage.reachable",
        description="Make an exclude list from the linker output, and count the reachable code.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    linked = commands.add_parser("not-linked")
    linked.add_argument("log", type=Path, help="the output of a link with --print-gc-sections")
    linked.add_argument("root", type=Path, help="the folder of the source files")
    linked.add_argument("out", type=Path, help="the exclude list to write")
    linked.add_argument("--functions", type=Path, help="the coverage.json of the coverage build")
    count = commands.add_parser("report")
    count.add_argument("exclude", type=Path, help="the exclude list")
    count.add_argument("coverage", type=Path, help="the coverage.json of the coverage build")
    return parser


def main(argv: list) -> int:
    args = parser_for().parse_args(argv)
    try:
        if args.command == "report":
            sys.stdout.write(format_counts(args.exclude, args.coverage))
            return 0
        known = known_functions(args.functions) if args.functions else None
        entries, left_out = not_linked(args.log.read_text(encoding="utf-8", errors="replace"), args.root, known)
        args.out.write_text(format_list(entries), encoding="utf-8")
    except (CoverageError, OSError) as error:
        print(f"coverage.reachable: {error}", file=sys.stderr)
        return 1
    if known is not None:
        print(f"left out {left_out} functions that the coverage build does not hold")
    print(f"wrote {len(entries)} entries to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
