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
"""Make a dictionary of names from the strings of a target program.

Usage: python -m grammar_mutator.grammar.token_dict strings BINARY
           --token KEY=REGEX [--token KEY=REGEX ...]
           --grammar GRAMMAR_JSON [--grammar GRAMMAR_JSON ...]
           --out FILE [--afl-dict FILE]

The command reads the bytes of BINARY. It runs no program. A string is a run
of printable ASCII characters (0x20 to 0x7E) with 2 to 64 characters. A run
that is longer is not a string, and the command does not cut it. For each
--token, the command keeps each string that REGEX matches from its start to
its end. It removes each string that is a terminal of a grammar (a keyword
must not become a name), sorts the rest, and writes the list for KEY. FILE is
a JSON object from each KEY to its list: the format of the setting
TOKEN_DICT of the mutator. With --afl-dict, the command also writes an AFL++
dictionary with each text one time, for all keys.

The command prints one line KEY=N for each key (the number of texts), and
the line names=N (the number of different texts). It stops with a message,
and writes no file, if a key gets no text.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from grammar_mutator.grammar import afl_dict

# The length of a string in characters. The longest text is far below the
# longest token of AFL++ (afl_dict.MAX_TOKEN_BYTES).
MIN_TEXT = 2
MAX_TEXT = 64

# The characters of a string, as bytes
STRING_RUN = re.compile(rb"[\x20-\x7e]+")


class TokenDictError(Exception):
    """A problem with the input. The message tells the person."""


def printable_strings(data: bytes) -> set:
    """Return the different runs of printable ASCII characters in DATA that
    have MIN_TEXT to MAX_TEXT characters."""
    return {run.decode("ascii") for run in STRING_RUN.findall(data) if MIN_TEXT <= len(run) <= MAX_TEXT}


def token_lists(strings: set, tokens: dict, terminals: set) -> dict:
    """Return the sorted list of each key of TOKENS (key -> compiled
    pattern): the strings that its pattern matches and that are no terminal."""
    names = strings - terminals
    lists = {key: sorted(name for name in names if pattern.fullmatch(name)) for key, pattern in tokens.items()}
    for key, texts in lists.items():
        if not texts:
            raise TokenDictError(f"no text of the binary matches the pattern of {key}")
    return lists


def parse_token(value: str, tokens: dict) -> None:
    """Add the option value KEY=REGEX to TOKENS."""
    key, sep, regex = value.partition("=")
    if not sep or not key or not regex:
        raise TokenDictError(f"--token needs KEY=REGEX (got {value})")
    if key in tokens:
        raise TokenDictError(f"--token: {key} is given twice")
    try:
        tokens[key] = re.compile(regex)
    except re.error as exc:
        raise TokenDictError(f"--token: the pattern of {key} is not valid ({exc})") from exc


def make_dictionary(args: argparse.Namespace) -> list:
    """Write the files of the arguments ARGS. Return the lines to print."""
    tokens: dict = {}
    for value in args.token:
        parse_token(value, tokens)
    terminals = set()
    for path in args.grammar:
        terminals.update(literal.decode("utf-8") for literal in afl_dict.grammar_literals(afl_dict.load_grammar(path)))
    lists = token_lists(printable_strings(args.binary.read_bytes()), tokens, terminals)
    names = sorted({text for texts in lists.values() for text in texts})
    # The texts have at most MAX_TEXT bytes, so AFL++ keeps each line
    lines, _too_long = afl_dict.dictionary_lines([name.encode("ascii") for name in names])
    with open(args.out, "w", encoding="ascii", newline="\n") as handle:
        json.dump(lists, handle, indent=1)
        handle.write("\n")
    if args.afl_dict is not None:
        header = f"# AFL++ dictionary of names from the strings of {args.binary.name}: {len(lines)} texts"
        with open(args.afl_dict, "w", encoding="ascii", newline="\n") as handle:
            handle.write("".join(f"{line}\n" for line in [header, *lines]))
    return [*(f"{key}={len(texts)}" for key, texts in lists.items()), f"names={len(names)}"]


def parse_args(argv: list) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m grammar_mutator.grammar.token_dict", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    strings = commands.add_parser("strings", help="make the dictionary from the strings of a program")
    strings.add_argument("binary", type=Path)
    strings.add_argument("--token", action="append", default=[], required=True, metavar="KEY=REGEX")
    strings.add_argument("--grammar", action="append", default=[], required=True, type=Path, metavar="GRAMMAR_JSON")
    strings.add_argument("--out", required=True, type=Path)
    strings.add_argument("--afl-dict", type=Path)
    return parser.parse_args(argv)


def main(argv: list) -> int:
    try:
        args = parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    try:
        lines = make_dictionary(args)
    except (TokenDictError, afl_dict.DictError) as exc:
        print(f"token_dict: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"token_dict: {exc.filename}: {exc.strerror or exc}", file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
