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
"""Unit tests for grammar_mutator.grammar.alternatives and the key table of
grammar_mutator.grammar.f1_c_gen.

Run them with `make test-python`. The test of the JavaScript weight file needs
the generated meta-grammar parser and the antlr4 package.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

from g4_helpers import ROOT, require_meta_parser

from grammar_mutator.grammar import alternatives
from grammar_mutator.grammar.alternatives import alternative_text, check_weights, parse_weights, weights_template
from grammar_mutator.grammar.f1_c_gen import CFuzzer
from grammar_mutator.grammar.g4_to_json import convert

JS_DIR = ROOT / "grammars" / "g4" / "javascript"

# "y" costs 1 and "<x> q" costs 2, so the F1 order puts "y" first
GRAMMAR = {
    "<start>": [["<x>", "q"], ["y"]],
    "<x>": [["a"], ["b", " ", "<x>"]],
    "<one>": [["z"]],
}
# The keys of the alternatives of GRAMMAR
Y, XQ, A, BX, Z = '"y"', '<x> "q"', '"a"', '"b" " " <x>', '"z"'


class AlternativeTextTest(unittest.TestCase):
    def test_terminals_are_json_strings_and_symbols_are_joined_by_one_space(self) -> None:
        self.assertEqual(alternative_text(["<Super>", " "], {"<Super>"}), '<Super> " "')
        self.assertEqual(alternative_text(["b", " ", "<x>"], GRAMMAR), BX)
        self.assertEqual(alternative_text([], GRAMMAR), "")

    def test_a_terminal_that_looks_like_a_nonterminal_gets_quotes(self) -> None:
        self.assertEqual(alternative_text(["<y>", "<x>"], GRAMMAR), '"<y>" <x>')

    def test_letters_stay_and_control_characters_are_escaped(self) -> None:
        self.assertEqual(alternative_text(["é", "\n", '"', "\\"], GRAMMAR), '"é" "\\n" "\\"" "\\\\"')


class WeightsTemplateTest(unittest.TestCase):
    def test_template_has_each_choice_with_weight_1(self) -> None:
        self.assertEqual(
            weights_template(GRAMMAR),
            {"<start>": {Y: 1, XQ: 1}, "<x>": {A: 1, BX: 1}},
        )

    def test_template_keeps_the_alternatives_with_the_text(self) -> None:
        self.assertEqual(weights_template(GRAMMAR, contains="<x>"), {"<start>": {XQ: 1}, "<x>": {BX: 1}})


class CheckWeightsTest(unittest.TestCase):
    def test_good_weights_have_no_problem(self) -> None:
        self.assertEqual(check_weights(GRAMMAR, {"<start>": {Y: 0, XQ: 2.5}, "<one>": {Z: 1}}), [])

    def test_keys_that_match_nothing_are_problems(self) -> None:
        # The old key format (raw terminals) matches nothing
        problems = check_weights(GRAMMAR, {"<nope>": {Y: 1}, "<start>": {"<x> q": 1, Y: 1}})
        self.assertEqual(len(problems), 2)
        self.assertIn('"<nope>"', problems[0])
        self.assertIn('"<x> q"', problems[1])

    def test_bad_values_are_problems(self) -> None:
        for weights in (
            [],
            {"<start>": 1},
            {"<start>": {Y: -1}},
            {"<start>": {Y: "1"}},
            {"<start>": {Y: True}},
            {"<start>": {Y: float("nan")}},
            {"<start>": {Y: float("inf")}},
            {"<start>": {Y: 1e10}},
            {"<start>": {Y: 10**400}},
        ):
            with self.subTest(weights=weights):
                self.assertEqual(len(check_weights(GRAMMAR, weights)), 1)

    def test_a_repeated_nonterminal_is_read_twice_as_the_mutator_does(self) -> None:
        weights = parse_weights('{"<start>": {"x": 1}, "<start>": {"\\"y\\"": 1}}')
        problems = check_weights(GRAMMAR, weights)
        # The first object has a key that matches nothing, as in the mutator
        self.assertEqual(len(problems), 2, problems)
        self.assertIn('"x"', problems[0])
        self.assertIn("more than once", problems[1])

    def test_a_repeated_alternative_is_a_problem(self) -> None:
        problems = check_weights(GRAMMAR, parse_weights('{"<start>": {"\\"y\\"": 1, "\\"y\\"": 2}}'))
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("more than once", problems[0])


class CommandTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.grammar = Path(self.tmp.name) / "grammar.json"
        self.grammar.write_text(json.dumps(GRAMMAR))

    def run_main(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = alternatives.main([*argv, str(self.grammar)])
        return status, out.getvalue(), err.getvalue()

    def test_command_prints_the_template(self) -> None:
        status, out, _err = self.run_main("--contains", "y")
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(out), {"<start>": {Y: 1}})

    def test_check_fails_for_a_key_that_matches_nothing(self) -> None:
        weights = Path(self.tmp.name) / "weights.json"
        weights.write_text(json.dumps({"<start>": {Y: 0.5}}))
        self.assertEqual(self.run_main("--check", str(weights))[0], 0)
        weights.write_text(json.dumps({"<start>": {"x": 0.5}}))
        status, _out, err = self.run_main("--check", str(weights))
        self.assertEqual(status, 1)
        self.assertIn('"x"', err)

    def test_check_fails_for_a_file_that_is_not_json(self) -> None:
        weights = Path(self.tmp.name) / "weights.json"
        weights.write_text("{")
        self.assertEqual(self.run_main("--check", str(weights))[0], 1)

    def test_check_fails_for_a_very_large_weight(self) -> None:
        weights = Path(self.tmp.name) / "weights.json"
        weights.write_text('{"<start>": {"\\"y\\"": 1' + "0" * 400 + "}}")
        status, _out, err = self.run_main("--check", str(weights))
        self.assertEqual(status, 1)
        self.assertIn("is not a number from 0 to", err)

    def test_check_fails_for_a_repeated_nonterminal(self) -> None:
        weights = Path(self.tmp.name) / "weights.json"
        weights.write_text('{"<start>": {"\\"y\\"": 1}, "<start>": {"\\"y\\"": 1}}')
        status, _out, err = self.run_main("--check", str(weights))
        self.assertEqual(status, 1)
        self.assertIn("more than once", err)

    def test_a_grammar_that_is_not_a_json_grammar_gives_an_error(self) -> None:
        weights = Path(self.tmp.name) / "weights.json"
        weights.write_text("{}")
        for grammar in ("[]", '{"<a>": "x"}', '{"<a>": [["x", 1]]}', '{"<a>": [1]}'):
            self.grammar.write_text(grammar)
            for argv in ((), ("--check", str(weights))):
                with self.subTest(grammar=grammar, argv=argv):
                    status, _out, err = self.run_main(*argv)
                    self.assertEqual(status, 1)
                    self.assertIn("[-] the grammar is not", err)


class KeyTableTest(unittest.TestCase):
    def test_table_follows_the_rule_ids(self) -> None:
        _hdr, src = CFuzzer(json.loads(json.dumps(GRAMMAR))).fuzz_src()
        texts = re.search(r"node_rule_texts_k1\[\] = \{(.*)\};", src)
        assert texts is not None
        # The rule ids follow the F1 cost order, not the JSON order
        self.assertEqual(texts.group(1), '{"\\"y\\"", 3}, {"<x> \\"q\\"", 7}')
        self.assertIn('{"<start>", 7}', src)
        self.assertIn("val = alt_weights_pick(1, rules_that_fit);", src)

    def test_table_has_the_utf8_bytes_of_the_text(self) -> None:
        # The C loader compares these bytes with the decoded key of the file
        _hdr, src = CFuzzer({"<s>": [["é"], ["a", "<s>"]]}).fuzz_src()
        texts = re.search(r"node_rule_texts_k1\[\] = \{(.*)\};", src)
        assert texts is not None
        self.assertEqual(texts.group(1), '{"\\"\\303\\251\\"", 4}, {"\\"a\\" <s>", 7}')


class JavaScriptWeightsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        require_meta_parser()

    def test_javascript_weights_match_the_grammar(self) -> None:
        rules = convert([JS_DIR / "JavaScriptLexer.g4", JS_DIR / "JavaScriptParser.g4"])
        weights = json.loads((JS_DIR / "alternative-weights.json").read_text())
        self.assertEqual(check_weights(rules, weights), [])
        # The file lowers the four keyword expressions, but does not turn them off
        listed = weights["<singleExpression>"]
        self.assertEqual(len(listed), 4)
        self.assertTrue(all(0 < weight < 1 for weight in listed.values()))


if __name__ == "__main__":
    unittest.main()
