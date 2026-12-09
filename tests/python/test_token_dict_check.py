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
"""Unit tests for grammar_mutator.grammar.token_dict_check.

Run them with `make test-python`.
"""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from grammar_mutator.grammar import token_dict_check
from grammar_mutator.grammar.alternatives import parse_weights
from grammar_mutator.grammar.g4_c_gen import PARSE_MAP_VERSION

PARSE_MAP = {"version": PARSE_MAP_VERSION, "token_keys": {"<ID>": "ID", "<NUM>": "NUM"}, "kinds": {}}


class CheckTokenDictTest(unittest.TestCase):
    def test_a_good_dictionary_has_no_problem(self) -> None:
        # A repeated key and a repeated text are good: the mutator merges them
        text = '{"<ID>": ["a", "a", "' + "x" * 256 + '"], "<NUM>": [], "<ID>": ["b"]}'
        self.assertEqual(token_dict_check.check_token_dict(["<ID>", "<NUM>"], parse_weights(text)), [])

    def test_the_problems_that_stop_the_mutator(self) -> None:
        keys = ["<ID>", "<NUM>"]
        cases = [
            ("[]", "the dictionary is not a JSON object"),
            ('{"<ID>": "a"}', 'the value of "<ID>" is not a JSON list'),
            ('{"<ID>": [1]}', 'a text of "<ID>" is not a string'),
            ('{"<ID>": [""]}', 'a text of "<ID>" has 0 bytes'),
            ('{"<ID>": ["' + "é" * 129 + '"]}', 'a text of "<ID>" has more than 256 bytes'),
            ('{"<expr>": ["a"]}', 'the grammar has no token type "<expr>"'),
        ]
        for text, problem in cases:
            with self.subTest(text=text[:20]):
                self.assertEqual(token_dict_check.check_token_dict(keys, parse_weights(text)), [problem])


class CommandTest(unittest.TestCase):
    """The command reads the dictionary as UTF-8. The mutator also reads
    other bytes, so the command is stricter in this point only."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.parse_map = self.tmp / "map.json"
        self.parse_map.write_text(json.dumps(PARSE_MAP))
        self.dict = self.tmp / "dict.json"

    def tearDown(self) -> None:
        for path in self.tmp.iterdir():
            path.unlink()
        self.tmp.rmdir()

    def run_main(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = token_dict_check.main([str(self.parse_map), *argv])
        return status, out.getvalue(), err.getvalue()

    def test_check_passes_and_counts_the_texts(self) -> None:
        self.dict.write_text(json.dumps({"<ID>": ["a", "b"], "<NUM>": ["1"]}))
        status, out, _err = self.run_main(str(self.dict))
        self.assertEqual(status, 0)
        self.assertIn("The 3 texts", out)

    def test_check_fails_for_a_bad_dictionary(self) -> None:
        for text in ("{", '{"<x>": ["a"]}'):
            with self.subTest(text=text):
                self.dict.write_text(text)
                status, _out, err = self.run_main(str(self.dict))
                self.assertEqual(status, 1)
                self.assertIn("[-]", err)

    def test_a_file_that_is_not_utf8_gives_an_error(self) -> None:
        # The mutator reads these bytes as a text. The check is stricter.
        self.dict.write_bytes(b'{"<ID>": ["\xff"]}')
        status, _out, err = self.run_main(str(self.dict))
        self.assertEqual(status, 1)
        self.assertIn("[-]", err)

    def test_a_bad_parse_map_gives_an_error(self) -> None:
        self.parse_map.write_text('{"version": 1}')
        self.dict.write_text("{}")
        status, _out, err = self.run_main(str(self.dict))
        self.assertEqual(status, 1)
        self.assertIn("parse map", err)


if __name__ == "__main__":
    unittest.main()
