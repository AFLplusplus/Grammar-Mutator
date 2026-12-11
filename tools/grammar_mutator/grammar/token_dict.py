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
"""Make the dictionary of a target: names from its strings, and standard texts.

Usage: python -m grammar_mutator.grammar.token_dict strings BINARY
           --token KEY=REGEX [--token KEY=REGEX ...]
           --grammar GRAMMAR_JSON [--grammar GRAMMAR_JSON ...]
           [--parse-map PARSE_MAP --texts FILE ...] --out FILE [--afl-dict FILE]

BINARY is an ELF file. The command reads its bytes and runs no program. It
reads only the sections whose name starts with .rodata. It does not read the
code, the symbol tables, or the debug sections, so machine code and the names
of C functions give no text. A string is a run of printable ASCII characters
(0x20 to 0x7E) with 2 to 64 characters, with a NUL byte or the section start
before it and a NUL byte after it. A longer run is not a string, and the
command does not cut it. A file that is not ELF, or that has no .rodata
section, is an error. For each
--token, the command keeps each string that REGEX matches from its start to
its end. It removes each string that is a terminal of a grammar (a keyword
must not become a name), sorts the rest, and writes the list for KEY. FILE is
a JSON object from each KEY to its list: the format of the setting
TOKEN_DICT of the mutator. With --afl-dict, the command also writes an AFL++
dictionary with each text one time, for all keys.

With --texts, the command adds the texts of a file of standard texts (see
grammar_mutator.grammar.standard_texts), in the order of the files. The file
has the format of TOKEN_DICT. --texts needs --parse-map: the parse map of
the .g4 build (grammars/g4_parse_map.json). --parse-map without --texts is
an error. Each key must be a token key of the parse map, and each text must
have 1 to 256 bytes. These are the checks of token_dict_check, so the
mutator accepts the dictionary. The texts of a key come after its names, and
the command keeps each text once. It does not remove a terminal from these
texts, because each text is a full literal.

The command prints one line KEY=N for each key (the number of texts), and
the line names=N (the number of different texts of at most 128 bytes: the
lines of the AFL++ dictionary). If a text is longer, the AFL++ dictionary
does not hold it, and the line left_out=N gives the number. The command
stops with a message, and writes no file, if a key gets no name or if a
file of texts is bad.
"""

from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from pathlib import Path

from grammar_mutator.grammar import afl_dict
from grammar_mutator.grammar.alternatives import object_pairs, parse_weights
from grammar_mutator.grammar.g4_c_gen import GrammarError, token_keys_of
from grammar_mutator.grammar.token_dict_check import check_token_dict

# The length of a string in characters. The longest text is far below the
# longest token of AFL++ (afl_dict.MAX_TOKEN_BYTES).
MIN_TEXT = 2
MAX_TEXT = 64

# A string of a section: printable ASCII characters between NUL bytes (or
# the section start before them)
STRING_RUN = re.compile(rb"(?:^|(?<=\x00))([\x20-\x7e]{%d,%d})(?=\x00)" % (MIN_TEXT, MAX_TEXT))

# The section type of a section without bytes in the file (SHT_NOBITS)
SHT_NOBITS = 8


class TokenDictError(Exception):
    """A problem with the input. The message tells the person."""


def rodata_sections(data: bytes) -> list:
    """Return the bytes of each section of the ELF file DATA whose name
    starts with .rodata. The header gives the class and the byte order. A
    value of the section table that is outside the file is an error."""
    if len(data) < 20 or data[:4] != b"\x7fELF" or data[4] not in (1, 2) or data[5] not in (1, 2):
        raise TokenDictError("not an ELF file")
    wide = data[4] == 2
    end = ">" if data[5] == 2 else "<"
    # e_shoff, then e_shentsize, e_shnum, and e_shstrndx
    shoff_at, shentsize_at = (0x28, 0x3A) if wide else (0x20, 0x2E)
    header_size = 0x40 if wide else 0x34
    if len(data) < header_size:
        raise TokenDictError("not an ELF file (the header is cut)")
    (shoff,) = struct.unpack_from(f"{end}{'Q' if wide else 'I'}", data, shoff_at)
    shentsize, shnum, shstrndx = struct.unpack_from(f"{end}HHH", data, shentsize_at)
    # name, type, flags, address, offset, and size of each section
    layout = f"{end}II" + ("QQQQ" if wide else "IIII")
    if shnum == 0:
        raise TokenDictError("not a usable ELF file (no sections)")
    if shentsize < struct.calcsize(layout):
        raise TokenDictError("not a usable ELF file (the section headers are too small)")
    if shoff + shnum * shentsize > len(data):
        raise TokenDictError("not a usable ELF file (the section headers are outside the file)")
    if shstrndx >= shnum:
        raise TokenDictError("not a usable ELF file (the section name table is not a section)")
    fields = [struct.unpack_from(layout, data, shoff + index * shentsize) for index in range(shnum)]
    names = section_bytes(data, fields[shstrndx])
    sections = []
    for field in fields:
        name = field[0]
        if name >= len(names) or names.find(b"\x00", name) < 0:
            raise TokenDictError("not a usable ELF file (a section name is outside the name table)")
        if names[name : names.find(b"\x00", name)].startswith(b".rodata") and field[1] != SHT_NOBITS:
            sections.append(section_bytes(data, field))
    if not sections:
        raise TokenDictError("the file has no .rodata section")
    if sum(len(section) for section in sections) > len(data):
        raise TokenDictError("the .rodata sections are larger than the file (they overlap)")
    return sections


def section_bytes(data: bytes, field: tuple) -> bytes:
    """Return the bytes of the section with the header values FIELD."""
    offset, size = field[4], field[5]
    if offset + size > len(data):
        raise TokenDictError("not a usable ELF file (a section is outside the file)")
    return data[offset : offset + size]


def printable_strings(data: bytes) -> set:
    """Return the different strings of the .rodata sections of the ELF file
    DATA (see STRING_RUN)."""
    return {run.decode("ascii") for section in rodata_sections(data) for run in STRING_RUN.findall(section)}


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


def read_token_keys(path: Path) -> list:
    """Return the token keys of the parse map PATH."""
    try:
        return token_keys_of(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, GrammarError) as exc:
        raise TokenDictError(f"{path}: not a usable parse map ({exc})") from exc


def read_texts(path: Path, token_keys: list) -> list:
    """Return the key and texts pairs of the file of standard texts PATH.
    Each key must be in TOKEN_KEYS."""
    try:
        value = parse_weights(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise TokenDictError(f"{path}: the file is not JSON ({exc})") from exc
    problems = check_token_dict(token_keys, value)
    if problems:
        raise TokenDictError(f"{path}: {'; '.join(problems)}")
    return object_pairs(value) or []


def add_texts(lists: dict, pairs: list) -> None:
    """Add the texts of the key and texts pairs PAIRS to LISTS. A text that
    the list of its key holds already is not added again."""
    for key, texts in pairs:
        keep = lists.setdefault(key, [])
        for text in texts:
            if text not in keep:
                keep.append(text)


def make_dictionary(args: argparse.Namespace) -> list:
    """Write the files of the arguments ARGS. Return the lines to print."""
    tokens: dict = {}
    for value in args.token:
        parse_token(value, tokens)
    terminals = set()
    for path in args.grammar:
        terminals.update(literal.decode("utf-8") for literal in afl_dict.grammar_literals(afl_dict.load_grammar(path)))
    texts = []
    if args.parse_map is not None and not args.texts:
        raise TokenDictError("--parse-map needs --texts (the tool uses the parse map only for the texts)")
    if args.texts:
        if args.parse_map is None:
            raise TokenDictError("--texts needs --parse-map (the token keys of the build)")
        token_keys = read_token_keys(args.parse_map)
        texts = [read_texts(path, token_keys) for path in args.texts]
    lists = token_lists(printable_strings(args.binary.read_bytes()), tokens, terminals)
    for pairs in texts:
        add_texts(lists, pairs)
    names = sorted({text.encode("utf-8", "surrogatepass") for texts in lists.values() for text in texts})
    # A text of a file of standard texts can be longer than an AFL++ token
    lines, too_long = afl_dict.dictionary_lines(names)
    with open(args.out, "w", encoding="ascii", newline="\n") as handle:
        json.dump(lists, handle, indent=1)
        handle.write("\n")
    if args.afl_dict is not None:
        if args.texts:
            # The file is ASCII, so a name with other characters gets escapes
            files = " ".join(path.name for path in args.texts).encode("ascii", "backslashreplace").decode("ascii")
            header = (
                f"# AFL++ dictionary of the names of {args.binary.name} and the texts of {files}: {len(lines)} texts"
            )
            if too_long:
                texts_word = "texts" if too_long > 1 else "text"
                header += f", {too_long} {texts_word} longer than {afl_dict.MAX_TOKEN_BYTES} bytes left out"
        else:
            header = f"# AFL++ dictionary of names from the strings of {args.binary.name}: {len(lines)} texts"
        with open(args.afl_dict, "w", encoding="ascii", newline="\n") as handle:
            handle.write("".join(f"{line}\n" for line in [header, *lines]))
    counts = [*(f"{key}={len(texts)}" for key, texts in lists.items()), f"names={len(lines)}"]
    return counts + ([f"left_out={too_long}"] if too_long else [])


def parse_args(argv: list) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m grammar_mutator.grammar.token_dict", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    strings = commands.add_parser("strings", help="make the dictionary from the strings of a program")
    strings.add_argument("binary", type=Path)
    strings.add_argument("--token", action="append", default=[], required=True, metavar="KEY=REGEX")
    strings.add_argument("--grammar", action="append", default=[], required=True, type=Path, metavar="GRAMMAR_JSON")
    strings.add_argument("--parse-map", type=Path, metavar="PARSE_MAP")
    strings.add_argument("--texts", action="append", default=[], type=Path, metavar="FILE")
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
