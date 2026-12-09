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
"""Write an AFL++ dictionary from the string literals of JSON grammars.

Usage: python -m grammar_mutator.grammar.afl_dict GRAMMAR_JSON... OUT_DICT
       python -m grammar_mutator.grammar.afl_dict -h | --help

GRAMMAR_JSON is a JSON grammar, or the JSON grammar that a .g4 build writes
(grammars/g4_grammar.json). With more grammars, the dictionary holds the
literals of all of them. A literal is a symbol of a rule that is not a
nonterminal of its grammar. Each different literal that is not empty
becomes one token, in its UTF-8 bytes. The script writes one "value" line for each token, in
byte order, with the escapes that AFL++ reads (\\\\, \\", and \\xNN). A token
above the length limit of AFL++ (128 bytes) is left out, because AFL++
would drop it. The script prints the number of tokens and of the literals
that it left out.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

USAGE = (
    "usage: python -m grammar_mutator.grammar.afl_dict GRAMMAR_JSON... OUT_DICT\n"
    "       python -m grammar_mutator.grammar.afl_dict -h | --help"
)

# The largest token that AFL++ reads from a dictionary file (MAX_DICT_FILE in
# include/config.h). AFL++ drops a longer token with a warning.
MAX_TOKEN_BYTES = 128

# The line buffer of the dictionary reader of AFL++ (MAX_LINE). An escaped
# token takes at most 4 characters for each byte, so a line always fits.
AFL_MAX_LINE = 8192

# The bytes that AFL++ reads as they are. AFL++ drops 1-31 and 128-255 with a
# warning, so these and 0 and 127 get a \xNN escape.
PLAIN = range(0x20, 0x7F)


class DictError(Exception):
    """A problem with the input. The message tells the person."""


def grammar_literals(grammar: dict) -> list:
    """Return the different literals of GRAMMAR that are not empty.

    The literals are UTF-8 bytes, in byte order.
    """
    literals = set()
    for rules in grammar.values():
        for rule in rules:
            for symbol in rule:
                if symbol not in grammar and symbol:
                    literals.add(symbol.encode("utf-8"))
    return sorted(literals)


def escape(token: bytes) -> str:
    """Return TOKEN as the text between the quotes of a dictionary line."""
    parts = []
    for byte in token:
        if byte in (0x22, 0x5C):  # " and \
            parts.append("\\" + chr(byte))
        elif byte in PLAIN:
            parts.append(chr(byte))
        else:
            parts.append(f"\\x{byte:02x}")
    return "".join(parts)


def dictionary_lines(tokens: list) -> tuple:
    """Return the dictionary lines of TOKENS and the number left out."""
    lines = []
    too_long = 0
    for token in tokens:
        if len(token) > MAX_TOKEN_BYTES:
            too_long += 1
            continue
        lines.append(f'"{escape(token)}"')
    return lines, too_long


def load_grammar(path: Path) -> dict:
    with open(path, encoding="utf-8") as handle:
        try:
            grammar = json.load(handle)
        except json.JSONDecodeError as exc:
            raise DictError(f"{path}: {exc}") from exc
    if not isinstance(grammar, dict) or not all(
        isinstance(rules, list) and all(isinstance(rule, list) for rule in rules) for rules in grammar.values()
    ):
        raise DictError(f"{path}: not a JSON grammar")
    return grammar


def write_dictionary(grammar_paths: list, out: Path) -> tuple:
    """Write the dictionary of the grammars GRAMMAR_PATHS: the union of their
    literals. Return the tokens and the left-out literals."""
    literals = set()
    for path in grammar_paths:
        literals.update(grammar_literals(load_grammar(path)))
    lines, too_long = dictionary_lines(sorted(literals))
    # The file is ASCII, so a name with other characters gets escapes
    name = " ".join(path.name for path in grammar_paths).encode("ascii", "backslashreplace").decode("ascii")
    header = (
        f"# AFL++ dictionary from the literals of {name}: "
        f"{len(lines)} tokens, {too_long} longer than {MAX_TOKEN_BYTES} bytes left out"
    )
    with open(out, "w", encoding="ascii", newline="\n") as handle:
        handle.write("".join(f"{line}\n" for line in [header, *lines]))
    return len(lines), too_long


def main(argv: list) -> int:
    if any(a in ("-h", "--help") for a in argv):
        print(USAGE)
        return 0
    if len(argv) < 2:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        tokens, too_long = write_dictionary([Path(a) for a in argv[:-1]], Path(argv[-1]))
    except DictError as exc:
        print(f"afl_dict: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"afl_dict: {exc.filename}: {exc.strerror or exc}", file=sys.stderr)
        return 1
    print(f"{tokens} tokens, {too_long} too long")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
