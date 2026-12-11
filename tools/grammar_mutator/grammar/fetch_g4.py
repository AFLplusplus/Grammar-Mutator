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
"""Fetch a sample .g4 grammar that the repository does not hold.

Usage: python -m grammar_mutator.grammar.fetch_g4 [--dest DIR] [--no-changes] NAME

Some grammars of grammars-v4 have no license statement, so the repository
does not hold their files. This module checks out the files of a grammar at
a pinned grammars-v4 commit (with git) and checks the SHA-256 of each file.
A grammar can have a short list of changes. The module applies them after
the check, and then checks a second SHA-256 of each changed file. It writes
the files only if all checks pass. If the files are already there with the
pinned SHA-256, it downloads nothing. --no-changes writes the fetched files
with no change, for a comparison.

The default folder is the folder of the grammar in the repository (for
example grammars/g4/ruby), relative to the current folder. Run the module
in the repository root, or give --dest.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from grammar_mutator.seeds.javascript import fetch_repo

GRAMMARS_V4 = "https://github.com/antlr/grammars-v4"


@dataclass(frozen=True)
class Change:
    """A change of a fetched file: replace `old` with `new`. `old` is one
    line or a part of one line, and the fetched file has it exactly one time."""

    file: str
    old: str
    new: str


@dataclass(frozen=True)
class Grammar:
    commit: str  # the pinned grammars-v4 commit
    folder: str  # the folder of the grammar in grammars-v4
    files: dict[str, str]  # file name -> SHA-256 of the fetched file
    dest: str  # the folder of the grammar in this repository
    changes: tuple[Change, ...] = ()  # applied after the SHA-256 check
    changed: dict[str, str] = field(default_factory=dict)  # file name -> SHA-256 after the changes


# Each old text is one line or a part of one line of the fetched file. So
# this list holds as little upstream text as possible.
RUBY_CHANGES = (
    # A keyword as a method name after ".", "&.", or "::" (x.class, x.end),
    # and arguments with no parentheses after such a method (foo.bar 1, 2)
    Change(
        "RubyParser.g4",
        "(DOT | AMPDOT | COLON2) methodNamePart parenArgs? block?",
        "(DOT | AMPDOT | COLON2) (methodNamePart | keywordName) (parenArgs | commandArgs)? block?",
    ),
    # yield with arguments and no parentheses (yield 1)
    Change("RubyParser.g4", "KW_YIELD parenArgs?", "KW_YIELD (parenArgs | commandArgs)?"),
    # The new rules. The first argument with no parentheses is only a simple
    # operand. The parser does not see spaces, so it cannot tell an argument
    # "-1" from a subtraction "- 1". Ruby reads "if", "unless", "while", and
    # "until" after a method name as modifiers. With a full expression as the
    # first argument, the parser looks ahead to the end of the file at each
    # modifier.
    Change(
        "RubyParser.g4",
        "// ---------- Literals ----------",
        """keywordName
    : KW_DEF | KW_END | KW_CLASS | KW_MODULE | KW_IF | KW_ELSIF | KW_ELSE | KW_UNLESS | KW_THEN
    | KW_WHILE | KW_UNTIL | KW_FOR | KW_IN | KW_DO | KW_CASE | KW_WHEN | KW_BEGIN | KW_RESCUE
    | KW_ENSURE | KW_RETRY | KW_RAISE | KW_RETURN | KW_BREAK | KW_NEXT | KW_REDO | KW_YIELD
    | KW_SELF | KW_NIL | KW_TRUE | KW_FALSE | KW_AND | KW_OR | KW_NOT | KW_SUPER
    ;

commandArgs
    : commandArg (COMMA argItem)*
    ;

commandArg
    : (IDENTIFIER | CONSTANT) COLON expr?
    | literal
    | variableRef
    | IDENTIFIER
    | KW_SELF
    | KW_NIL
    | KW_TRUE
    | KW_FALSE
    | lambdaLiteral
    ;

// ---------- Literals ----------""",
    ),
    # A variable with a sigil (@x, @@x, $g, $0, $!) is one token, as in Ruby.
    # The generator writes a space after each token, and Ruby rejects "@ x".
    Change("RubyParser.g4", "| IVAR_SIGIL IDENTIFIER", "| IVAR"),
    Change("RubyParser.g4", "| AT_AT IDENTIFIER", "| CVAR"),
    Change("RubyParser.g4", "| GVAR_SIGIL IDENTIFIER", "| GVAR"),
    Change(
        "RubyLexer.g4",
        "AT_AT: '@@';",
        r"""CVAR: '@@' VAR_NAME;
fragment VAR_NAME: [A-Za-z_] [A-Za-z0-9_]*;
fragment GVAR_NAME: VAR_NAME | '0' | [1-9] [0-9]* | [~*$?!@/\\;,.=:<>"&`'+];""",
    ),
    Change("RubyLexer.g4", "IVAR_SIGIL: '@';", "IVAR: '@' VAR_NAME;"),
    Change("RubyLexer.g4", "GVAR_SIGIL: '$';", "GVAR: '$' GVAR_NAME;"),
    Change("RubyLexer.g4", "DM_AT_AT: '@@' -> type(AT_AT);", "DM_CVAR: '@@' VAR_NAME -> type(CVAR);"),
    Change("RubyLexer.g4", "DM_IVAR_SIGIL: '@' -> type(IVAR_SIGIL);", "DM_IVAR: '@' VAR_NAME -> type(IVAR);"),
    Change("RubyLexer.g4", "DM_GVAR_SIGIL: '$' -> type(GVAR_SIGIL);", "DM_GVAR: '$' GVAR_NAME -> type(GVAR);"),
)

GRAMMARS: dict[str, Grammar] = {
    # No license header and no license statement (grammars-v4 has no
    # repository license). See grammars/g4/ruby/README.md.
    "ruby": Grammar(
        commit="ed7602ed3793c0d64db51c3eec804d0803a0d87a",
        folder="ruby",
        files={
            "RubyLexer.g4": "a7acf738ce75cadd069e13bf38cb7e54cccf09f6009fb51ba49bc6210b3f83b4",
            "RubyParser.g4": "dd6683bcb0d09729fea5b7d47eb4c234200b7ac988c3b53a3223b2b6a09e3033",
        },
        dest="grammars/g4/ruby",
        changes=RUBY_CHANGES,
        changed={
            "RubyLexer.g4": "69ec8d50118fe8e60f3ed372afcfe4004fbfe117c9714eb74114ba1c828d0a6c",
            "RubyParser.g4": "a5ebb037472acd31839457b9ed06911e4963f4abddf5fa3dfeb9668680bc58e3",
        },
    ),
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _pins(grammar: Grammar, changes: bool) -> dict[str, str]:
    """Return the SHA-256 of each written file: of the changed file if
    `changes` is True and the file has changes, else of the fetched file."""
    if not changes:
        return grammar.files
    return {file: grammar.changed.get(file, digest) for file, digest in grammar.files.items()}


def has_pinned_files(name: str, folder: Path, changes: bool = True) -> bool:
    """Return True if `folder` has each file of the grammar `name` with its
    pinned SHA-256 (with or without the changes)."""
    pins = _pins(GRAMMARS[name], changes)
    return all((folder / file).is_file() and _sha256(folder / file) == digest for file, digest in pins.items())


def apply_changes(grammar: Grammar, data: dict[str, bytes]) -> None:
    """Apply the changes of `grammar` to the file contents in `data`, then
    check the SHA-256 of each changed file.

    The module finds each old text in the fetched file, not in a changed
    file, so the order of the changes has no effect. Stop with a message if
    an old text has one of these problems:

    - it is not in one line;
    - it is not in the fetched file exactly one time;
    - it overlaps another old text.
    """
    places: dict[str, list[tuple[int, int, Change]]] = {}
    for change in grammar.changes:
        where = f"{grammar.folder}/{change.file}"
        if "\n" in change.old:
            raise SystemExit(f"[-] {where}: the old text {change.old!r} is not in one line")
        text = data[change.file].decode()
        count = text.count(change.old)
        if count != 1:
            raise SystemExit(f"[-] {where}: the old text {change.old!r} is there {count} times, not 1 time")
        start = text.index(change.old)
        places.setdefault(change.file, []).append((start, start + len(change.old), change))
    for file, found in sorted(places.items()):
        text = data[file].decode()
        found.sort(key=lambda place: place[0])
        parts: list[str] = []
        end = 0
        before: Change | None = None
        for start, stop, change in found:
            if before is not None and start < end:
                raise SystemExit(
                    f"[-] {grammar.folder}/{file}: the old texts {before.old!r} and {change.old!r} overlap"
                )
            parts += [text[end:start], change.new]
            end, before = stop, change
        parts.append(text[end:])
        data[file] = "".join(parts).encode()
        actual = hashlib.sha256(data[file]).hexdigest()
        digest = grammar.changed.get(file)
        if actual != digest:
            raise SystemExit(
                f"[-] {grammar.folder}/{file}: after the changes, the SHA-256 is {actual}, not the pinned {digest}"
            )


def fetch(name: str, dest: Path, changes: bool = True) -> list[Path]:
    """Write the files of the grammar `name` to `dest`. Return their paths.

    Stop with a message if a file is missing upstream or has another
    SHA-256 than the pin. Then no file changes. If `changes` is True, apply
    the changes of the grammar after the check (see apply_changes).
    """
    grammar = GRAMMARS[name]
    paths = [dest / file for file in grammar.files]
    if has_pinned_files(name, dest, changes):
        return paths
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "grammars-v4"
        fetch_repo(GRAMMARS_V4, grammar.commit, [grammar.folder], work)
        data = {}
        for file, digest in grammar.files.items():
            source = work / grammar.folder / file
            if not source.is_file():
                raise SystemExit(f"[-] {GRAMMARS_V4} at {grammar.commit}: missing file {grammar.folder}/{file}")
            actual = _sha256(source)
            if actual != digest:
                raise SystemExit(f"[-] {grammar.folder}/{file}: the SHA-256 is {actual}, not the pinned {digest}")
            data[file] = source.read_bytes()
    if changes:
        apply_changes(grammar, data)
    dest.mkdir(parents=True, exist_ok=True)
    for path in paths:
        part = path.with_name(path.name + ".part")
        part.write_bytes(data[path.name])
        part.replace(path)
    return paths


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("name", choices=sorted(GRAMMARS), help="the grammar")
    parser.add_argument("--dest", type=Path, help="the folder of the files (default: the folder of the grammar)")
    parser.add_argument("--no-changes", action="store_true", help="write the fetched files with no change")
    args = parser.parse_args(argv)
    dest = args.dest if args.dest is not None else Path(GRAMMARS[args.name].dest)
    for path in fetch(args.name, dest, changes=not args.no_changes):
        print(f"[+] {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
