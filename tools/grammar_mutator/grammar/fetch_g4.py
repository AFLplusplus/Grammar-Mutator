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

Usage: python -m grammar_mutator.grammar.fetch_g4 [--dest DIR] NAME

Some grammars of grammars-v4 have no license statement, so the repository
does not hold their files. This module checks out the files of a grammar at
a pinned grammars-v4 commit (with git) and checks the SHA-256 of each file.
It writes the files only if all checks pass. If the files are already there
with the pinned SHA-256, it downloads nothing.

The default folder is the folder of the grammar in the repository (for
example grammars/g4/ruby), relative to the current folder. Run the module
in the repository root, or give --dest.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from grammar_mutator.seeds.javascript import fetch_repo

GRAMMARS_V4 = "https://github.com/antlr/grammars-v4"


@dataclass(frozen=True)
class Grammar:
    commit: str  # the pinned grammars-v4 commit
    folder: str  # the folder of the grammar in grammars-v4
    files: dict[str, str]  # file name -> SHA-256
    dest: str  # the folder of the grammar in this repository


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
    ),
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def has_pinned_files(name: str, folder: Path) -> bool:
    """Return True if `folder` has each file of the grammar `name` with its
    pinned SHA-256."""
    grammar = GRAMMARS[name]
    return all((folder / file).is_file() and _sha256(folder / file) == digest for file, digest in grammar.files.items())


def fetch(name: str, dest: Path) -> list[Path]:
    """Write the files of the grammar `name` to `dest`. Return their paths.

    Stop with a message if a file is missing upstream or has another
    SHA-256 than the pin. Then no file changes.
    """
    grammar = GRAMMARS[name]
    paths = [dest / file for file in grammar.files]
    if has_pinned_files(name, dest):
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
    args = parser.parse_args(argv)
    dest = args.dest if args.dest is not None else Path(GRAMMARS[args.name].dest)
    for path in fetch(args.name, dest):
        print(f"[+] {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
