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
import tempfile
import unittest
from pathlib import Path

from test_afl_dict import afl_read

from grammar_mutator.grammar import token_dict

NAME = r"[A-Za-z_$][A-Za-z0-9_$]*"


class TokenDictTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        # "if" is a terminal of the grammar: a keyword, not a name
        self.grammar = self.dir / "grammar.json"
        self.grammar.write_text(json.dumps({"<start>": [["if", "<Identifier>"]], "<Identifier>": [["x"]]}))

    def binary(self, *chunks: bytes) -> Path:
        path = self.dir / "target"
        path.write_bytes(b"\x7f\x00\x01" + b"\x00".join(chunks) + b"\x00\xff")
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
