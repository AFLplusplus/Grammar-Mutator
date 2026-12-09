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
           --build-root DIR [--build-root DIR ...] [--link-dir DIR]
           [--functions FUNCTIONS_JSON]
       python -m grammar_mutator.coverage.reachable report EXCLUDE COVERAGE_JSON

not-linked  Read the output of a link with --print-gc-sections (GNU ld or
            lld). Write an exclude list with one entry for each function
            that the linker removed. Read only the objects below a
            --build-root. A relative object or archive path of the log is
            relative to --link-dir (default: the current folder). Skip the
            other objects (for example the C library), and print how many.
            --functions reads coverage.json, and the list then leaves out
            each function that the coverage build does not hold.
report      Print the excluded functions by file, and the counts of all,
            excluded, and reachable regions.
"""

from __future__ import annotations

import argparse
import json
import os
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
# The linker can write a prefix that ends with ": " (for example "/usr/bin/ld: ").
GNU_LINE = re.compile(r"^(?:.*: )?removing unused section(?: from)? '([^']+)' in file '(.+)'\s*$")
# lld: removing unused section a.o:(.text.f), or libx.a(b.o):(.text.f)
LLD_LINE = re.compile(r"^(?:.*: )?removing unused section (.+):\((\S+)\)\s*$")


def removed_sections(log: str) -> list:
    """Return (object, section) of each section that the linker removed."""
    removed = []
    for line in log.splitlines():
        if "removing unused section" not in line:
            continue
        gnu = GNU_LINE.match(line)
        lld = None if gnu else LLD_LINE.match(line)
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


def source_folders(folders: tuple) -> tuple:
    """Return the folders of the source that a CMake object path gives, or ().

    A CMake object path is ".../<target>.dir/<source folders>/<name>.o". Each
    leading "__" folder means one folder up, and is dropped.
    """
    for index in range(len(folders) - 1, -1, -1):
        if folders[index].endswith(".dir"):
            rest = list(folders[index + 1 :])
            # CMake writes "__" for a source outside the folder of the target ("../")
            while rest and rest[0] == "__":
                rest.pop(0)
            return tuple(rest)
    return ()


def source_of(path: str, root: Path, index: dict) -> Path:
    """Return the source file of an object.

    The file is the one file below ROOT with the name of the object. If the
    object path gives the folders of the source (a CMake object path), the
    path of the file must end with them: another package can have a file
    with the same name. If two files still have this name, the folders of the
    object path choose the one whose folders end the object folders.
    """
    folders, name = object_parts(path)
    found = [candidate for source in source_names(name) for candidate in index.get(source, [])]
    wanted = source_folders(folders)
    if wanted:
        found = [candidate for candidate in found if candidate.parts[-len(wanted) - 1 : -1] == wanted]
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


def below(path: str, link_dir: Path, build_roots: list) -> bool:
    """Return True if the object (or the archive of a member) is below a build root.

    A relative path is relative to LINK_DIR. The check does not follow symbolic links.
    """
    archive = re.sub(r"\([^()]+\)$", "", path)
    full = Path(os.path.normpath(link_dir / archive))
    return any(full.is_relative_to(root) for root in build_roots)


def not_linked(log: str, root: Path, known: set | None, build_roots: list, link_dir: Path) -> tuple:
    """Return the entries of the exclude list, and two counts.

    An entry is (file, function, objects). KNOWN is the set of (file, function) pairs
    of the coverage build, or None for no filter. The first count is the
    entries that KNOWN leaves out. The second is (sections, objects) of the
    objects that are not below a build root.
    """
    root = root.absolute()
    link_dir = link_dir.absolute()
    roots = [Path(os.path.normpath(path.absolute())) for path in build_roots]
    index = source_index(root)
    objects: dict = {}
    skipped = []
    for object_path, section in removed_sections(log):
        if not below(object_path, link_dir, roots):
            skipped.append(object_path)
            continue
        function = function_of(section)
        if function is not None:
            objects.setdefault((str(source_of(object_path, root, index)), function), set()).add(object_path)
    left_out = 0
    if known is not None:
        left_out = len(set(objects) - known)
        objects = {key: value for key, value in objects.items() if key in known}
    entries = [(file, function, tuple(sorted(found))) for (file, function), found in sorted(objects.items())]
    return entries, left_out, (len(skipped), len(set(skipped)))


def format_list(entries: list) -> str:
    """Return the text of an exclude list.

    Each file group has one reason line above it, if all its entries come
    from the same objects. Else each entry has a reason line.
    """
    groups: dict = {}
    for entry in entries:
        groups.setdefault(entry[0], []).append(entry)
    lines = []

    def reason(objects: tuple) -> str:
        return f"# {REASON} ({', '.join(objects)})"

    for group in groups.values():
        if len({entry[2] for entry in group}) == 1:
            lines.append(reason(group[0][2]))
            lines += [f"{file} {function}" for file, function, _objects in group]
        else:
            for file, function, objects in group:
                lines += [reason(objects), f"{file} {function}"]
    return "\n".join(lines) + "\n" if lines else ""


def read_coverage_json(path: Path) -> dict:
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise CoverageError(f"{path} is not JSON: {error}") from error
    if not isinstance(report, dict):
        raise CoverageError(f"{path} is not a coverage report")
    return report


def known_functions(coverage_json: Path) -> set:
    """Return (file, function name without the file prefix) of the functions of coverage.json."""
    report = read_coverage_json(coverage_json)
    try:
        return {(row["file"], plain_name(row["name"])) for row in report["functions"]}
    except (KeyError, TypeError) as error:
        raise CoverageError(f"{coverage_json} has no function list: {error}") from error


def read_reasons(path: Path) -> tuple:
    """Return the exclude list in PATH, and the reason (the last comment above) of each entry."""
    reasons = []
    reason = ""
    entries = []
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        raise CoverageError(f"{path} is not text: {error}") from error
    for raw in text.splitlines():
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
    report = read_coverage_json(coverage_json)
    try:
        return counts_of(exclusion, reasons, report)
    except (KeyError, TypeError) as error:
        raise CoverageError(f"{coverage_json} is not a coverage report: {error}") from error


def counts_of(exclusion: Exclusion, reasons: list, report: dict) -> str:
    """Return the Markdown of format_counts for the parsed exclude list and report."""
    total = report["scopes"]["all"]["totals"]["corpus"]["regions"]["count"]
    rows: dict = {}

    def add(key: str, functions: int, regions: int, reason: str) -> None:
        row = rows.setdefault(key, [0, 0, []])
        row[0] += functions
        row[1] += regions
        if reason not in row[2]:
            row[2].append(reason)

    reason_of = dict(zip(exclusion.entries, reasons, strict=True))
    counted: set = set()
    for entry, reason in reason_of.items():
        if len(entry.split()) != 1:
            continue
        files = [row for row in report["files"] if row["file"].startswith(entry) and row["file"] not in counted]
        counted.update(row["file"] for row in files)
        names = sum(1 for row in report["functions"] if row["file"] in {f["file"] for f in files})
        add(entry, names, sum(row["regions"]["count"] for row in files), reason)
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
    linked.add_argument(
        "--build-root", type=Path, action="append", required=True, help="a folder of the build (more than once)"
    )
    linked.add_argument("--link-dir", type=Path, default=Path(), help="the folder of the link (default: here)")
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
        log = args.log.read_text(encoding="utf-8", errors="replace")
        entries, left_out, skipped = not_linked(log, args.root, known, args.build_root, args.link_dir)
        args.out.write_text(format_list(entries), encoding="utf-8")
    except (CoverageError, OSError) as error:
        print(f"coverage.reachable: {error}", file=sys.stderr)
        return 1
    if known is not None:
        print(f"left out {left_out} functions that the coverage build does not hold")
    print(f"skipped {skipped[0]} sections of {skipped[1]} objects outside the build roots")
    print(f"wrote {len(entries)} entries to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
