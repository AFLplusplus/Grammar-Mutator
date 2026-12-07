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
"""Unit tests for grammar_mutator.grammar.afl_dict.

The tests read each written dictionary back with a copy of the parser of
AFL++ (load_extras_file in src/afl-fuzz-extras.c), so a token that AFL++
would change or drop fails a test.

Run them with `make test-python`.
"""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from grammar_mutator.grammar import afl_dict

HEX_DIGITS = "0123456789abcdefABCDEF"


def afl_read_line(line: str) -> bytes | None:
    """Return the token of one dictionary line as AFL++ reads it.

    Return None for a line that AFL++ skips: an empty line, a comment, or a
    line that it cannot read. A character that AFL++ drops gives an
    AssertionError, because a written dictionary must not have one.
    """
    text = line.strip()
    if not text or text.startswith("#"):
        return None
    if not text.endswith('"'):
        return None
    text = text[:-1]
    pos = 0
    while pos < len(text) and (text[pos].isalnum() or text[pos] == "_"):
        pos += 1
    while pos < len(text) and (text[pos].isspace() or text[pos] == "="):
        pos += 1
    if pos >= len(text) or text[pos] != '"':
        return None
    pos += 1
    token = bytearray()
    while pos < len(text):
        char = text[pos]
        code = ord(char)
        assert 32 <= code < 128, f"AFL++ drops the character {code:#x}"
        if char != "\\":
            token.append(code)
            pos += 1
            continue
        pos += 1
        if text[pos] in '\\"':
            token.append(ord(text[pos]))
            pos += 1
            continue
        assert text[pos] == "x", "AFL++ drops an escape that is not \\xNN"
        assert text[pos + 1] in HEX_DIGITS and text[pos + 2] in HEX_DIGITS
        token.append(int(text[pos + 1 : pos + 3], 16))
        pos += 3
    return bytes(token)


def afl_read(text: str) -> list:
    """Return the tokens of a dictionary that AFL++ keeps."""
    tokens = []
    for line in text.splitlines():
        token = afl_read_line(line)
        # AFL++ drops an empty token and a token above MAX_DICT_FILE
        if token is not None and 0 < len(token) <= afl_dict.MAX_TOKEN_BYTES:
            tokens.append(token)
    return tokens


class LiteralsTest(unittest.TestCase):
    def test_terminals_only_once_each_and_sorted(self) -> None:
        grammar = {
            "<start>": [["<expr>", ";"], ["while", "<expr>"]],
            "<expr>": [["<expr>", "+", "<expr>"], ["1"], [";"], [""]],
        }
        self.assertEqual(afl_dict.grammar_literals(grammar), [b"+", b"1", b";", b"while"])

    def test_text_is_utf8(self) -> None:
        grammar = {"<start>": [["é", "ab"]]}
        self.assertEqual(afl_dict.grammar_literals(grammar), [b"ab", "é".encode()])


class EscapeTest(unittest.TestCase):
    def test_escapes(self) -> None:
        cases = [
            (b"abc", "abc"),
            (b" }", " }"),
            (b'say "hi"', 'say \\"hi\\"'),
            (b"a\\b", "a\\\\b"),
            (b"\n\t\r", "\\x0a\\x09\\x0d"),
            (b"\x00\x7f", "\\x00\\x7f"),
            ("é".encode(), "\\xc3\\xa9"),
        ]
        for token, text in cases:
            with self.subTest(token=token):
                self.assertEqual(afl_dict.escape(token), text)

    def test_round_trip_through_the_afl_parser(self) -> None:
        tokens = [bytes([b]) for b in range(1, 256)] + [b" a ", b'"', b"\\x41", b"#x", b"a=b"]
        lines, too_long = afl_dict.dictionary_lines(tokens)
        self.assertEqual(too_long, 0)
        self.assertEqual(afl_read("\n".join(lines)), tokens)


class LimitTest(unittest.TestCase):
    def test_token_above_the_limit_is_left_out(self) -> None:
        tokens = [b"a" * 128, b"b" * 129, b'"' * 128]
        lines, too_long = afl_dict.dictionary_lines(tokens)
        self.assertEqual(too_long, 1)
        self.assertEqual(afl_read("\n".join(lines)), [b"a" * 128, b'"' * 128])

    def test_lines_fit_the_line_buffer(self) -> None:
        # The longest escaped line (128 bytes of \xNN) is far below MAX_LINE
        lines, _ = afl_dict.dictionary_lines([b"\x01" * 128])
        self.assertLess(len(lines[0]) + 1, afl_dict.AFL_MAX_LINE)


class CliTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_cli(self, argv: list) -> tuple:
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = afl_dict.main(argv)
        return status, out.getvalue(), err.getvalue()

    def test_writes_the_dictionary(self) -> None:
        grammar = self.dir / "g.json"
        grammar.write_text(json.dumps({"<start>": [["<a>", "if"], ["x" * 200]], "<a>": [["("], ["if"]]}))
        out = self.dir / "g.dict"
        status, stdout, _ = self.run_cli([str(grammar), str(out)])
        self.assertEqual(status, 0)
        text = out.read_text(encoding="ascii")
        self.assertTrue(text.startswith("# "))
        self.assertEqual(afl_read(text), [b"(", b"if"])
        self.assertEqual(stdout.strip(), "2 tokens, 1 too long")

    def test_union_of_several_grammars(self) -> None:
        # The Ruby dictionary is the union of ruby.json and the Ruby .g4
        # grammar: each literal once, in byte order
        first = self.dir / "ruby.json"
        first.write_text(json.dumps({"<start>": [["def", "<a>"]], "<a>": [["end"], ["("]]}))
        second = self.dir / "g4_grammar.json"
        second.write_text(json.dumps({"<program>": [["def", "<b>"]], "<b>": [["yield"], [""]]}))
        out = self.dir / "ruby.dict"
        status, stdout, _ = self.run_cli([str(first), str(second), str(out)])
        self.assertEqual(status, 0)
        text = out.read_text(encoding="ascii")
        self.assertEqual(afl_read(text), [b"(", b"def", b"end", b"yield"])
        self.assertIn("ruby.json", text.splitlines()[0])
        self.assertIn("g4_grammar.json", text.splitlines()[0])
        self.assertEqual(stdout.strip(), "4 tokens, 0 too long")
        # A nonterminal of one grammar is not a literal of the other
        self.assertNotIn(b"<a>", afl_read(text))

    def test_errors(self) -> None:
        bad = self.dir / "bad.json"
        bad.write_text("[1, 2]")
        (self.dir / "ok.json").write_text(json.dumps({"<s>": [["a"]]}))
        (self.dir / "broken.json").write_text("{")
        for argv, message in [
            ([str(self.dir / "none.json"), str(self.dir / "o.dict")], "none.json"),
            ([str(bad), str(self.dir / "o.dict")], "not a JSON grammar"),
            # The message names the grammar that has the error
            ([str(bad.with_name("ok.json")), str(self.dir / "broken.json"), str(self.dir / "o.dict")], "broken.json"),
        ]:
            with self.subTest(argv=argv):
                status, _, stderr = self.run_cli(argv)
                self.assertEqual(status, 1)
                self.assertIn(message, stderr)
        status, _, _ = self.run_cli([])
        self.assertEqual(status, 2)
        status, _, _ = self.run_cli([str(bad)])
        self.assertEqual(status, 2)


if __name__ == "__main__":
    unittest.main()
