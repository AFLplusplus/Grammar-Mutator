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
"""Check the proof inputs of a coverage build (doc/coverage.md).

Usage: python -m grammar_mutator.coverage.proofs check PROOFS --export EXPORT_JSON
           --binary BINARY --source DIR --original DIR [--nm PATH]
       python -m grammar_mutator.coverage.proofs traps PROOFS

A proof file is ASCII text with LF line ends. A carriage return, another
control character (also a tab), or a byte outside ASCII is an error. A
proof file has one proof on each line, with a comment line (the reason)
above it:

option TEXT PATH         A build option that turns a feature off. PATH is
                         a file or a folder (ends with /) of the feature,
                         relative to the source folder. The original
                         source must hold PATH, and the coverage build must
                         hold no region of it.
macro NAME FILE A-B      The lines A to B of FILE (relative to the source
                         folder) are the "if (false)" statement of the
                         "do { ... } while (0)" body of the macro NAME. The
                         build changes each of these lines to a lone
                         backslash, so that no other line moves.
trap NAME                The link replaces the function NAME with the
                         function __wrap_NAME, which stops the program.
                         The line is exactly "trap NAME": no space before
                         it, one space, a C identifier, nothing after it.

check   Check each proof against the build: the original and the changed
        source and the "llvm-cov export" output of the coverage build
        (option and macro), and the symbols of the binary (trap).
        Print one line for each proof that holds. Exit with 1 if a proof
        does not hold.
traps   Check the form of each line, and print the name of each trap, one
        on each line. Exit with 1 if a line has a wrong form. cov-traps
        uses this command, so this module is the only reader of a proof
        file.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from grammar_mutator.coverage.profile import CoverageError

# The number of words after the kind of each proof
WORDS = {"option": 2, "macro": 3, "trap": 1}
# The region kinds of "llvm-cov export" that hold code: a code region and an expansion region
CODE_KINDS = (0, 1)
# A trap line: no space before it, one space, a C identifier, nothing after it
TRAP_LINE = re.compile(r"trap [A-Za-z_][A-Za-z0-9_]*")
DEAD_STATEMENT = re.compile(r"^if \((?:false|0)\) \{.*\}$")


@dataclass(frozen=True)
class Proof:
    """One line of a proof file: its kind, its words, its reason, and its place (FILE:LINE)."""

    kind: str
    words: tuple
    reason: str
    line: int
    where: str

    def __str__(self) -> str:
        return " ".join((self.kind, *self.words))


def read_proofs(path: Path) -> list:
    """Return the proofs of the proof file PATH. A line with a wrong form is an error."""
    try:
        text = path.read_bytes().decode("ascii")
    except UnicodeDecodeError as error:
        raise CoverageError(f"{path} is not ASCII text: {error}") from error
    proofs = []
    reason: list = []
    # Split only at LF: splitlines() also splits at other characters, such as CR and 0x0c
    for number, raw in enumerate(text.split("\n"), start=1):
        other = next((char for char in raw if not " " <= char <= "~"), None)
        if other is not None:
            raise CoverageError(
                f"{path}:{number}: the control character {other!r} is not allowed (ASCII text, LF ends)"
            )
        line = raw.strip()
        if not line:
            reason = []
            continue
        if line.startswith("#"):
            reason.append(line.lstrip("#").strip())
            continue
        kind, *words = line.split()
        where = f"{path}:{number}"
        if kind == "trap" and not TRAP_LINE.fullmatch(raw):
            raise CoverageError(f"{where}: a trap line is exactly 'trap NAME', with one space and a C identifier")
        if kind not in WORDS:
            raise CoverageError(f"{where}: unknown proof kind {kind}")
        if len(words) != WORDS[kind]:
            raise CoverageError(f"{where}: a {kind} proof has {WORDS[kind]} words after the kind")
        if not reason:
            raise CoverageError(f"{where}: the proof has no reason (a comment line above it)")
        if kind == "macro":
            line_range(words[2], where)
        if kind in ("option", "macro"):
            file = PurePosixPath(words[1])
            if file.is_absolute() or ".." in file.parts:
                raise CoverageError(f"{where}: the path {words[1]} is not in the source folder")
        proofs.append(Proof(kind, tuple(words), " ".join(reason), number, where))
        reason = []
    return proofs


def line_range(text: str, where: str = "") -> tuple:
    """Return the first and the last line of a range "A-B"."""
    match = re.fullmatch(r"([1-9][0-9]*)-([1-9][0-9]*)", text)
    if not match or int(match.group(1)) > int(match.group(2)):
        raise CoverageError(f"{where}: {text} is not a line range A-B with A <= B")
    return int(match.group(1)), int(match.group(2))


def check_option(proof: Proof, source: Path, original: Path, regions: dict) -> str | None:
    """Return an error if the coverage build holds a region of the path of the option.

    The original source must hold the path, so that the check shows the
    effect of the option. A path that ends with / is a folder.
    """
    path = proof.words[1]
    if not (original / path).exists():
        return f"the original source has no {path}"
    prefix = str(source / path)
    if path.endswith("/") and not prefix.endswith("/"):
        prefix += "/"
    if any(name == prefix or (prefix.endswith("/") and name.startswith(prefix)) for name in regions):
        return f"the coverage build holds regions of {path}: the option did not reach the build"
    return None


def definitions(lines: list, name: str) -> list:
    """Return (first, last, body) of each definition of the macro NAME in LINES (line numbers from 1).

    The body is the text after the name and the parameters, with the line
    continuations removed and the white space made single spaces.
    """
    head = re.compile(r"^\s*#\s*define\s+" + re.escape(name) + r"(?:\([^)]*\))?(?=\s|$)")
    found = []
    index = 0
    while index < len(lines):
        match = head.match(lines[index])
        if not match:
            index += 1
            continue
        last = index
        while lines[last].endswith("\\") and last + 1 < len(lines):
            last += 1
        text = " ".join(line.removesuffix("\\") for line in lines[index : last + 1])
        found.append((index + 1, last + 1, " ".join(text[match.end() :].split())))
        index = last + 1
    return found


def balanced(text: str) -> bool:
    """Return True if the braces of TEXT are balanced and the first block closes at the end."""
    depth = 0
    for position, char in enumerate(text):
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth < 0 or (depth == 0 and position != len(text) - 1):
                return False
    return depth == 0


def check_macro_source(proof: Proof, original: Path, source: Path) -> str | None:
    """Return an error if the change of the source is not the blanked dead statement of the macro.

    In the original file, the lines A to B must be the "if (false)" (or
    "if (0)") statement of a definition of NAME whose body is
    "do { STATEMENT } while (0)". In the changed file, these lines must each
    be a lone backslash, and all other lines must be the same.
    """
    name, file, lines = proof.words
    first, last = line_range(lines)
    try:
        before = (original / file).read_text(encoding="utf-8").split("\n")
        after = (source / file).read_text(encoding="utf-8").split("\n")
    except (OSError, UnicodeDecodeError) as error:
        return f"cannot read {file}: {error}"
    holding = [d for d in definitions(before, name) if d[0] < first and last <= d[1]]
    if not holding:
        return f"no definition of {name} in {file} holds the lines {lines}"
    statement = " ".join(" ".join(line.removesuffix("\\") for line in before[first - 1 : last]).split())
    if not (DEAD_STATEMENT.match(statement) and balanced(statement)):
        return f"the lines {lines} of {file} are not one if (false) statement"
    if holding[0][2] != f"do {{ {statement} }} while (0)":
        return f"the body of {name} is not do {{ if (false) ... }} while (0)"
    if len(after) != len(before):
        return f"the changed {file} has {len(after)} lines, not {len(before)}: the change moves a line"
    for number, (old, new) in enumerate(zip(before, after, strict=True), start=1):
        if first <= number <= last:
            if new.strip() != "\\":
                return f"line {number} of the changed {file} is not blank (a lone backslash)"
        elif old != new:
            return f"line {number} of the changed {file} is changed, but it is not in {lines}"
    return None


def region_lines(export: dict) -> dict:
    """Return the start and the end line of each code region of an "llvm-cov export" output, by file."""
    lines: dict = defaultdict(set)
    try:
        for data in export["data"]:
            for function in data["functions"]:
                names = function["filenames"]
                for region in function["regions"]:
                    if region[7] in CODE_KINDS:
                        lines[names[region[5]]].update((region[0], region[2]))
    except (KeyError, IndexError, TypeError) as error:
        raise CoverageError(f"the coverage export has no regions: {error}") from error
    return lines


def check_macro_regions(proof: Proof, source: Path, regions: dict) -> str | None:
    """Return an error if the coverage build keeps a region in the lines, or does not use the definition.

    A code region must not start or end in the lines A to B. A region must
    start or end in another line of the definition (the "do" and the
    "while (0)" of the body), so that the build uses this definition.
    """
    name, file, lines = proof.words
    first, last = line_range(lines)
    path = str(source / file)
    held = regions.get(path, set())
    inside = sorted(line for line in held if first <= line <= last)
    if inside:
        return f"the coverage build holds regions in the lines {lines} of {path} (line {inside[0]})"
    try:
        text = (source / file).read_text(encoding="utf-8").split("\n")
    except (OSError, UnicodeDecodeError) as error:
        return f"cannot read {path}: {error}"
    holding = [d for d in definitions(text, name) if d[0] < first and last <= d[1]]
    if not holding or not any(holding[0][0] <= line <= holding[0][1] for line in held):
        return f"the coverage build does not use the definition of {name} in {path}"
    return None


def check_trap(proof: Proof, symbols: set) -> str | None:
    """Return an error if the binary holds the real function, or holds no trap."""
    name = proof.words[0]
    if name in symbols:
        return f"the binary holds the function {name}"
    if f"__wrap_{name}" not in symbols:
        return f"the binary has no trap __wrap_{name}"
    return None


def defined_symbols(binary: Path, nm: str) -> set:
    """Return the names of the symbols that BINARY defines."""
    try:
        result = subprocess.run([nm, "--defined-only", str(binary)], capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError) as error:
        raise CoverageError(f"{nm} cannot read {binary}: {error}") from error
    # A defined symbol has three fields: the address, the type, and the name
    return {parts[2] for parts in map(str.split, result.stdout.splitlines()) if len(parts) == 3}


def failure(proof: Proof, *, source: Path, original: Path, regions: dict, symbols: set) -> str | None:
    """Return an error if PROOF does not hold, else None."""
    if proof.kind == "option":
        return check_option(proof, source, original, regions)
    if proof.kind == "macro":
        return check_macro_source(proof, original, source) or check_macro_regions(proof, source, regions)
    return check_trap(proof, symbols)


def check(proofs: list, *, source: Path, original: Path, regions: dict, symbols: set) -> list:
    """Return one error for each proof that does not hold, as "FILE:LINE: PROOF: MESSAGE"."""
    errors = []
    for proof in proofs:
        error = failure(proof, source=source, original=original, regions=regions, symbols=symbols)
        if error:
            errors.append(f"{proof.where}: {proof}: {error}")
    return errors


def parser_for() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m grammar_mutator.coverage.proofs", description="Check the proof inputs of a coverage build."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("check")
    run.add_argument("proofs", type=Path, help="the proof file of the target")
    run.add_argument("--export", type=Path, required=True, help="the llvm-cov export output of the coverage build")
    run.add_argument("--binary", type=Path, required=True, help="the coverage build")
    run.add_argument("--source", type=Path, required=True, help="the source folder of the build (changed)")
    run.add_argument("--original", type=Path, required=True, help="the source folder before the change")
    run.add_argument("--nm", default="nm", help="the nm program (default: nm)")
    traps = commands.add_parser("traps")
    traps.add_argument("proofs", type=Path, help="the proof file of the target")
    return parser


def main(argv: list) -> int:
    args = parser_for().parse_args(argv)
    try:
        proofs = read_proofs(args.proofs)
        if args.command == "traps":
            for proof in proofs:
                if proof.kind == "trap":
                    print(proof.words[0])
            return 0
        try:
            export = json.loads(args.export.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise CoverageError(f"{args.export} is not JSON: {error}") from error
        symbols = defined_symbols(args.binary, args.nm) if any(p.kind == "trap" for p in proofs) else set()
        regions = region_lines(export)
    except (CoverageError, OSError) as error:
        print(f"coverage.proofs: {error}", file=sys.stderr)
        return 1
    errors = check(proofs, source=args.source.absolute(), original=args.original, regions=regions, symbols=symbols)
    failed = {error.split(": ", 1)[0] for error in errors}
    for proof in proofs:
        if proof.where not in failed:
            print(f"proof ok: {proof}")
    for error in errors:
        print(error, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
