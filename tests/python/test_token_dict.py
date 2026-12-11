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
"""Unit tests for grammar_mutator.grammar.token_dict.

Run them with `make test-python`.
"""

from __future__ import annotations

import contextlib
import io
import json
import struct
import tempfile
import unittest
from pathlib import Path

from elf_helpers import make_elf
from test_afl_dict import afl_read

from grammar_mutator.grammar import token_dict
from grammar_mutator.grammar.g4_c_gen import PARSE_MAP_VERSION

NAME = r"[A-Za-z_$][A-Za-z0-9_$]*"


class TokenDictTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        # "if" is a terminal of the grammar: a keyword, not a name
        self.grammar = self.dir / "grammar.json"
        self.grammar.write_text(json.dumps({"<start>": [["if", "<Identifier>"]], "<Identifier>": [["x"]]}))

    def binary(self, *chunks: bytes, **sections: bytes) -> Path:
        """Write an ELF file. The texts CHUNKS are strings of .rodata, each
        between NUL bytes. SECTIONS gives other sections (by name, with the
        dot as an underscore: _text for .text)."""
        path = self.dir / "target"
        rodata = b"\x01\x00" + b"\x00".join(chunks) + b"\x00\xff"
        others = {"." + name.removeprefix("_"): data for name, data in sections.items()}
        path.write_bytes(make_elf({".text": b"\x90\x90", ".rodata": rodata, **others}))
        return path

    def run_tool(self, *args: str) -> tuple:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = token_dict.main(list(args))
        return status, out.getvalue(), err.getvalue()

    def strings(self, binary: Path, *extra: str) -> tuple:
        return self.run_tool(
            "strings", str(binary), "--token", f"<Identifier>={NAME}", "--grammar", str(self.grammar),
            "--out", str(self.dir / "tokens.json"), *extra,
        )  # fmt: skip

    def test_strings_keeps_the_names(self) -> None:
        # The 70 characters are a name, but the run is longer than 64
        long_name = b"a" * 70
        binary = self.binary(b"Math", b"clz32", b"if", b"a b", long_name, b"x", b"7up", b"Math")
        status, out, err = self.strings(binary)
        self.assertEqual((status, err), (0, ""))
        written = json.loads((self.dir / "tokens.json").read_text())
        self.assertEqual(written, {"<Identifier>": ["Math", "clz32"]})
        self.assertEqual(out.splitlines(), ["<Identifier>=2", "names=2"])

    def test_only_the_rodata_sections_are_read(self) -> None:
        # The same text in the code, in a symbol table, in a debug section,
        # and in a .rodata.str1.1 section. A name with no NUL byte after it
        # (the end of the section) and a name that is a part of a longer run
        # do not count.
        elf = make_elf(
            {
                ".text": b"\x00InText\x00",
                ".strtab": b"\x00InStrtab\x00",
                ".debug_str": b"\x00InDebug\x00",
                ".rodata": b"\x00InRodata\x00NoNulAfter",
                ".rodata.str1.1": b"InSecond\x00",
                ".data.rel.ro": b"\x00InData\x00",
            }
        )
        path = self.dir / "target"
        path.write_bytes(elf)
        self.assertEqual(self.strings(path)[0], 0)
        written = json.loads((self.dir / "tokens.json").read_text())
        # InSecond has the section start before it
        self.assertEqual(written, {"<Identifier>": ["InRodata", "InSecond"]})

    def test_every_elf_class_and_byte_order_is_read(self) -> None:
        for bits in (64, 32):
            for big in (False, True):
                with self.subTest(bits=bits, big=big):
                    path = self.dir / "target"
                    path.write_bytes(make_elf({".text": b"\x00InText\x00", ".rodata": b"\x00Math\x00"}, bits, big))
                    self.assertEqual(self.strings(path)[0], 0)
                    written = json.loads((self.dir / "tokens.json").read_text())
                    self.assertEqual(written, {"<Identifier>": ["Math"]})

    def test_a_file_that_is_not_elf_is_an_error(self) -> None:
        path = self.dir / "target"
        for data in (b"\x00Math\x00clz32\x00", b"", b"\x7fELF\x02\x01\x01", make_elf({".text": b"\x00Math\x00"})):
            with self.subTest(data=data[:12]):
                path.write_bytes(data)
                status, out, err = self.strings(path)
                self.assertEqual((status, out), (1, ""))
                self.assertIn("token_dict:", err)
                self.assertRegex(err, "not an ELF file|no .rodata section")
                self.assertFalse((self.dir / "tokens.json").exists())

    def test_a_broken_section_table_is_an_error(self) -> None:
        # Each change breaks one value of a good 64-bit file. The tool stops
        # with its own message and no traceback, and it writes no file.
        good = make_elf({".rodata": b"\x00Math\x00", ".text": b"\x90"})
        shoff = struct.unpack_from("<Q", good, 0x28)[0]
        rodata = shoff + 64  # the header of the first section (index 1)
        strtab = shoff + 3 * 64  # the section name table (index 3)

        def patch(fmt: str, offset: int, *values: int) -> bytes:
            data = bytearray(good)
            struct.pack_into(fmt, data, offset, *values)
            return bytes(data)

        cases = {
            "e_shoff outside the file": patch("<Q", 0x28, len(good)),
            "e_shoff above 2^63": patch("<Q", 0x28, 2**63 + 5),
            "e_shoff near 2^64": patch("<Q", 0x28, 2**64 - 8),
            "no sections": patch("<H", 0x3C, 0),
            "too many sections": patch("<H", 0x3C, 100),
            "shentsize too small": patch("<H", 0x3A, 8),
            "name table outside the table": patch("<H", 0x3E, 9),
            "name offset outside the name table": patch("<I", rodata, 4000),
            "section offset outside the file": patch("<Q", rodata + 24, len(good) + 1),
            "section size outside the file": patch("<Q", rodata + 32, len(good)),
            "name table size outside the file": patch("<Q", strtab + 32, len(good)),
        }
        path = self.dir / "target"
        for name, data in cases.items():
            with self.subTest(name):
                path.write_bytes(data)
                status, out, err = self.strings(path)
                self.assertEqual((status, out), (1, ""))
                self.assertTrue(err.startswith("token_dict: "), err)
                self.assertFalse((self.dir / "tokens.json").exists())
        # The unchanged file is good
        path.write_bytes(good)
        self.assertEqual(self.strings(path)[0], 0)

    def test_a_nobits_section_outside_the_file_is_not_read(self) -> None:
        # A section like .bss has a size but no bytes in the file, so its
        # offset and size can be outside the file. The name makes it a
        # .rodata section, so only its type keeps it out of the search.
        good = make_elf({".rodata": b"\x00Math\x00", ".rodata.bss": b"x"})
        shoff = struct.unpack_from("<Q", good, 0x28)[0]
        data = bytearray(good)
        entry = shoff + 2 * 64
        struct.pack_into("<I", data, entry + 4, 8)  # SHT_NOBITS
        struct.pack_into("<QQ", data, entry + 24, len(good) + 100, 10**6)
        path = self.dir / "target"
        path.write_bytes(bytes(data))
        status, _out, err = self.strings(path)
        self.assertEqual((status, err), (0, ""))
        written = json.loads((self.dir / "tokens.json").read_text())
        self.assertEqual(written, {"<Identifier>": ["Math"]})

    def test_an_empty_rodata_section_is_not_an_error(self) -> None:
        path = self.dir / "target"
        path.write_bytes(make_elf({".rodata": b"", ".rodata.str1.1": b"clz32\x00"}))
        status, _out, err = self.strings(path)
        self.assertEqual((status, err), (0, ""))
        written = json.loads((self.dir / "tokens.json").read_text())
        self.assertEqual(written, {"<Identifier>": ["clz32"]})

    def test_sections_that_overlap_are_an_error(self) -> None:
        # Two .rodata sections that both have the size of the file. With
        # many such sections, the search would run many times.
        good = make_elf({".rodata": b"\x00Math\x00", ".rodata.b": b"\x00clz32\x00"})
        shoff = struct.unpack_from("<Q", good, 0x28)[0]
        data = bytearray(good)
        for index in (1, 2):
            struct.pack_into("<QQ", data, shoff + index * 64 + 24, 0, len(good))
        path = self.dir / "target"
        path.write_bytes(bytes(data))
        status, _out, err = self.strings(path)
        self.assertEqual(status, 1)
        self.assertIn("larger than the file", err)

    def test_a_name_in_a_longer_run_does_not_count(self) -> None:
        # The tool keeps whole runs: the text "name" of "a name:" is not a run
        binary = self.binary(b"a name:", b"say(name)", b"abc")
        self.strings(binary)
        written = json.loads((self.dir / "tokens.json").read_text())
        self.assertEqual(written, {"<Identifier>": ["abc"]})

    def test_each_key_gets_its_own_pattern(self) -> None:
        binary = self.binary(b"Array", b"each_with_index", b"empty?")
        status, out, err = self.run_tool(
            "strings", str(binary),
            "--token", "<IDENTIFIER__type>=[a-z_][A-Za-z0-9_]*[?!]?",
            "--token", "<CONSTANT__type>=[A-Z][A-Za-z0-9_]*",
            "--grammar", str(self.grammar), "--out", str(self.dir / "tokens.json"),
        )  # fmt: skip
        self.assertEqual((status, err), (0, ""))
        written = json.loads((self.dir / "tokens.json").read_text())
        self.assertEqual(written, {"<IDENTIFIER__type>": ["each_with_index", "empty?"], "<CONSTANT__type>": ["Array"]})
        self.assertEqual(out.splitlines(), ["<IDENTIFIER__type>=2", "<CONSTANT__type>=1", "names=3"])

    def test_the_terminals_of_all_grammars_are_removed(self) -> None:
        second = self.dir / "second.json"
        second.write_text(json.dumps({"<start>": [["each"]]}))
        binary = self.binary(b"if", b"each", b"Math")
        status, _out, err = self.strings(binary, "--grammar", str(second))
        self.assertEqual((status, err), (0, ""))
        written = json.loads((self.dir / "tokens.json").read_text())
        self.assertEqual(written, {"<Identifier>": ["Math"]})

    def test_afl_dictionary_lines_are_quoted(self) -> None:
        # A name that is in two keys is one line. The AFL++ reader gets the
        # same texts back.
        binary = self.binary(b"Math", b"clz32", b"Zed")
        dictionary = self.dir / "names.dict"
        status, out, err = self.run_tool(
            "strings", str(binary),
            "--token", f"<A>={NAME}", "--token", "<B>=[A-Z][a-z]+",
            "--grammar", str(self.grammar), "--out", str(self.dir / "tokens.json"),
            "--afl-dict", str(dictionary),
        )  # fmt: skip
        self.assertEqual((status, err), (0, ""))
        lines = [line for line in dictionary.read_text().splitlines() if not line.startswith("#")]
        self.assertEqual(lines, ['"Math"', '"Zed"', '"clz32"'])
        self.assertEqual(afl_read(dictionary.read_text()), [b"Math", b"Zed", b"clz32"])
        self.assertEqual(out.splitlines(), ["<A>=3", "<B>=2", "names=3"])

    def test_no_dictionary_file_without_the_option(self) -> None:
        self.strings(self.binary(b"Math"))
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["grammar.json", "target", "tokens.json"])

    def test_no_match_is_an_error(self) -> None:
        # Only keywords and non-names: the key has no text. No file is
        # written, so a campaign does not run with an empty dictionary.
        binary = self.binary(b"if", b"a b", b"12")
        status, out, err = self.strings(binary, "--afl-dict", str(self.dir / "names.dict"))
        self.assertEqual(status, 1)
        self.assertEqual(out, "")
        self.assertIn("token_dict: no text of", err)
        self.assertIn("<Identifier>", err)
        self.assertFalse((self.dir / "tokens.json").exists())
        self.assertFalse((self.dir / "names.dict").exists())

    def test_one_key_without_a_match_is_an_error(self) -> None:
        status, _out, err = self.run_tool(
            "strings", str(self.binary(b"Math")),
            "--token", f"<Identifier>={NAME}", "--token", "<Number>=[0-9]+",
            "--grammar", str(self.grammar), "--out", str(self.dir / "tokens.json"),
        )  # fmt: skip
        self.assertEqual(status, 1)
        self.assertIn("<Number>", err)

    def texts_file(self, content: object, name: str = "texts.json") -> Path:
        """Write a file of standard texts. CONTENT is a JSON value, or the
        text of the file if it is a str."""
        path = self.dir / name
        path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        return path

    def texts_options(self, *files: Path) -> list:
        """Return the options of the files of texts FILES, with a parse map
        whose token keys are <Identifier>, <Str>, and <Regex>."""
        parse_map = self.dir / "parse_map.json"
        token_keys = {"<Identifier>": "Identifier", "<Str>": "Str", "<Regex>": "Regex"}
        parse_map.write_text(json.dumps({"version": PARSE_MAP_VERSION, "token_keys": token_keys, "kinds": {}}))
        options = ["--parse-map", str(parse_map)]
        for path in files:
            options += ["--texts", str(path)]
        return options

    def literal_grammar(self) -> None:
        """Give the grammar the token keys of two literals."""
        self.grammar.write_text(
            json.dumps(
                {
                    "<start>": [["if", "<Identifier>", "<Str>", "<Regex>"]],
                    "<Identifier>": [["x"]],
                    "<Str>": [['"s"']],
                    "<Regex>": [["/r/"]],
                }
            )
        )

    def test_texts_files_go_into_both_dictionaries(self) -> None:
        # Two files: the texts of each key come in the order of the files.
        # A text that is a terminal of the grammar stays: a text of a file
        # is a full literal, not a name.
        self.literal_grammar()
        first = self.texts_file({"<Str>": ['"NFC"', '"é\\"', '"s"'], "<Regex>": ["/\\p{Lu}/u"]}, "a.json")
        second = self.texts_file({"<Str>": ['"NFD"', '"NFC"', '"NFD"']}, "b.json")
        dictionary = self.dir / "names.dict"
        status, out, err = self.strings(
            self.binary(b"Math", b"clz32"),
            *self.texts_options(first, second),
            "--afl-dict",
            str(dictionary),
        )
        self.assertEqual((status, err), (0, ""))
        written = json.loads((self.dir / "tokens.json").read_text(encoding="ascii"))
        self.assertEqual(
            written,
            {
                "<Identifier>": ["Math", "clz32"],
                "<Str>": ['"NFC"', '"é\\"', '"s"', '"NFD"'],
                "<Regex>": ["/\\p{Lu}/u"],
            },
        )
        self.assertEqual(out.splitlines(), ["<Identifier>=2", "<Str>=4", "<Regex>=1", "names=7"])
        # AFL++ reads each text back, with the UTF-8 bytes of a non-ASCII
        # character and the escapes of \ and "
        expected = sorted([b"Math", b"clz32", b'"NFC"', '"é\\"'.encode(), b'"s"', b'"NFD"', b"/\\p{Lu}/u"])
        self.assertEqual(afl_read(dictionary.read_text(encoding="ascii")), expected)
        header = dictionary.read_text(encoding="ascii").splitlines()[0]
        self.assertEqual(header, "# AFL++ dictionary of the names of target and the texts of a.json b.json: 7 texts")

    def test_texts_of_a_names_key_come_after_the_names(self) -> None:
        # The names stay sorted. A text that is also a name is there once.
        texts = self.texts_file({"<Identifier>": ["clz32", "Zed", "Abc"]})
        status, out, err = self.strings(self.binary(b"Math", b"clz32"), *self.texts_options(texts))
        self.assertEqual((status, err), (0, ""))
        written = json.loads((self.dir / "tokens.json").read_text())
        self.assertEqual(written, {"<Identifier>": ["Math", "clz32", "Zed", "Abc"]})
        self.assertEqual(out.splitlines(), ["<Identifier>=4", "names=4"])

    def test_a_long_text_stays_out_of_the_afl_dictionary(self) -> None:
        # The mutator takes a text of 256 bytes, AFL++ a token of 128
        self.literal_grammar()
        long_text = '"' + "a" * 198 + '"'
        texts = self.texts_file({"<Str>": [long_text, '"NFC"']})
        dictionary = self.dir / "names.dict"
        status, out, err = self.strings(
            self.binary(b"Math"), *self.texts_options(texts), "--afl-dict", str(dictionary)
        )  # fmt: skip
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(json.loads((self.dir / "tokens.json").read_text())["<Str>"], [long_text, '"NFC"'])
        self.assertEqual(afl_read(dictionary.read_text()), [b'"NFC"', b"Math"])
        self.assertEqual(out.splitlines(), ["<Identifier>=1", "<Str>=2", "names=2", "left_out=1"])
        self.assertIn("1 text longer than 128 bytes left out", dictionary.read_text().splitlines()[0])

    def test_without_texts_the_files_stay_the_same(self) -> None:
        # The files and the lines of a target with no file of texts (for
        # example the Ruby target)
        dictionary = self.dir / "names.dict"
        status, out, _err = self.strings(self.binary(b"Math", b"clz32"), "--afl-dict", str(dictionary))
        self.assertEqual(status, 0)
        self.assertEqual(out, "<Identifier>=2\nnames=2\n")
        self.assertEqual((self.dir / "tokens.json").read_text(), '{\n "<Identifier>": [\n  "Math",\n  "clz32"\n ]\n}\n')
        self.assertEqual(
            dictionary.read_text(),
            '# AFL++ dictionary of names from the strings of target: 2 texts\n"Math"\n"clz32"\n',
        )

    def test_a_bad_texts_file_is_an_error(self) -> None:
        self.literal_grammar()
        cases = {
            "not JSON": ("{", "not JSON"),
            "not an object": (["/a/"], "not a JSON object"),
            "a key that the grammar does not have": ({"<Number>": ["1"]}, '"<Number>"'),
            "a value that is not a list": ({"<Str>": '"a"'}, "not a JSON list"),
            # A rule of the grammar, but not a token: the mutator refuses it
            "a key that is not a token key": ({"<start>": ["x"]}, '"<start>"'),
            "a text that is not a string": ({"<Str>": [1]}, "not a string"),
            "a text of 0 bytes": ({"<Str>": [""]}, "0 bytes"),
            "a text of 257 bytes": ({"<Str>": ["é" * 128 + "a"]}, "more than 256 bytes"),
            "no file": (None, "none.json"),
        }
        for name, (content, message) in cases.items():
            with self.subTest(name):
                path = self.dir / "none.json" if content is None else self.texts_file(content)
                status, out, err = self.strings(
                    self.binary(b"Math"), *self.texts_options(path), "--afl-dict", str(self.dir / "names.dict")
                )
                self.assertEqual((status, out), (1, ""))
                self.assertTrue(err.startswith("token_dict: "), err)
                self.assertIn(message, err)
                self.assertIn(path.name, err)
                self.assertFalse((self.dir / "tokens.json").exists())
                self.assertFalse((self.dir / "names.dict").exists())
        # A text of 256 bytes is good
        self.assertEqual(
            self.strings(self.binary(b"Math"), *self.texts_options(self.texts_file({"<Str>": ["é" * 128]})))[0], 0
        )

    def test_texts_need_a_parse_map(self) -> None:
        # The token keys are in the parse map of the build, not in the grammar
        texts = self.texts_file({"<Identifier>": ["Zed"]})
        status, out, err = self.strings(self.binary(b"Math"), "--texts", str(texts))
        self.assertEqual((status, out), (1, ""))
        self.assertIn("--texts needs --parse-map", err)
        self.assertFalse((self.dir / "tokens.json").exists())
        bad_map = self.dir / "bad_map.json"
        bad_map.write_text('{"version": 1}')
        status, _out, err = self.strings(self.binary(b"Math"), "--parse-map", str(bad_map), "--texts", str(texts))
        self.assertEqual(status, 1)
        self.assertIn("bad_map.json", err)
        self.assertIn("parse map", err)

    def test_a_missing_or_bad_parse_map_is_an_error(self) -> None:
        texts = self.texts_file({"<Identifier>": ["Zed"]})
        not_json = self.dir / "not_json.json"
        not_json.write_text("{")
        cases = {
            "missing": (self.dir / "none_map.json", "none_map.json: No such file"),
            "not JSON": (not_json, "not_json.json: not a usable parse map"),
        }
        for name, (parse_map, message) in cases.items():
            with self.subTest(name):
                status, out, err = self.strings(
                    self.binary(b"Math"), "--parse-map", str(parse_map), "--texts", str(texts),
                    "--afl-dict", str(self.dir / "names.dict"),
                )  # fmt: skip
                self.assertEqual((status, out), (1, ""))
                self.assertTrue(err.startswith("token_dict: "), err)
                self.assertIn(message, err)
                self.assertFalse((self.dir / "tokens.json").exists())
                self.assertFalse((self.dir / "names.dict").exists())

    def test_a_parse_map_without_texts_is_an_error(self) -> None:
        # The option has no use without a file of texts
        parse_map = self.texts_options()[1]
        status, out, err = self.strings(self.binary(b"Math"), "--parse-map", parse_map)
        self.assertEqual((status, out), (1, ""))
        self.assertIn("--parse-map needs --texts", err)
        self.assertFalse((self.dir / "tokens.json").exists())

    def test_bad_arguments(self) -> None:
        binary = str(self.binary(b"Math"))
        grammar = ["--grammar", str(self.grammar)]
        token = ["--token", f"<I>={NAME}"]
        out = ["--out", "o"]
        cases = [
            (["strings", binary, *grammar, *out], "--token"),
            (["strings", binary, *token, *out], "--grammar"),
            (["strings", binary, "--token", "no-equal-sign", *grammar, *out], "KEY=REGEX"),
            (["strings", binary, "--token", "<I>=[", *grammar, *out], "pattern"),
            (["strings", binary, *token, *token, *grammar, *out], "twice"),
            (["strings", str(self.dir / "none"), *token, *grammar, *out], "none"),
        ]
        for args, message in cases:
            with self.subTest(args=args):
                status, _out, err = self.run_tool(*args)
                self.assertNotEqual(status, 0)
                self.assertIn(message, err)


if __name__ == "__main__":
    unittest.main()
