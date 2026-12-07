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

from g4_helpers import ROOT

from grammar_mutator.grammar import alternatives
from grammar_mutator.grammar.alternatives import alternative_text, check_weights, weights_template
from grammar_mutator.grammar.f1_c_gen import CFuzzer
from grammar_mutator.grammar.g4_to_json import convert

JS_DIR = ROOT / "grammars" / "g4" / "javascript"

# "y" costs 1 and "<x> q" costs 2, so the F1 order puts "y" first
GRAMMAR = {
    "<start>": [["<x>", "q"], ["y"]],
    "<x>": [["a"], ["b", " ", "<x>"]],
    "<one>": [["z"]],
}


class AlternativeTextTest(unittest.TestCase):
    def test_symbols_are_joined_by_one_space(self) -> None:
        self.assertEqual(alternative_text(["<Super>", " "]), "<Super>  ")
        self.assertEqual(alternative_text(["b", " ", "<x>"]), "b   <x>")
        self.assertEqual(alternative_text([]), "")


class WeightsTemplateTest(unittest.TestCase):
    def test_template_has_each_choice_with_weight_1(self) -> None:
        self.assertEqual(
            weights_template(GRAMMAR),
            {"<start>": {"y": 1, "<x> q": 1}, "<x>": {"a": 1, "b   <x>": 1}},
        )

    def test_template_keeps_the_alternatives_with_the_text(self) -> None:
        self.assertEqual(weights_template(GRAMMAR, contains="<x>"), {"<start>": {"<x> q": 1}, "<x>": {"b   <x>": 1}})


class CheckWeightsTest(unittest.TestCase):
    def test_good_weights_have_no_problem(self) -> None:
        self.assertEqual(check_weights(GRAMMAR, {"<start>": {"y": 0, "<x> q": 2.5}, "<one>": {"z": 1}}), [])

    def test_keys_that_match_nothing_are_problems(self) -> None:
        problems = check_weights(GRAMMAR, {"<nope>": {"y": 1}, "<start>": {"<x>  q": 1, "y": 1}})
        self.assertEqual(len(problems), 2)
        self.assertIn('"<nope>"', problems[0])
        self.assertIn('"<x>  q"', problems[1])

    def test_bad_values_are_problems(self) -> None:
        for weights in (
            [],
            {"<start>": 1},
            {"<start>": {"y": -1}},
            {"<start>": {"y": "1"}},
            {"<start>": {"y": True}},
            {"<start>": {"y": float("nan")}},
            {"<start>": {"y": float("inf")}},
            {"<start>": {"y": 1e10}},
        ):
            with self.subTest(weights=weights):
                self.assertEqual(len(check_weights(GRAMMAR, weights)), 1)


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
        self.assertEqual(json.loads(out), {"<start>": {"y": 1}})

    def test_check_fails_for_a_key_that_matches_nothing(self) -> None:
        weights = Path(self.tmp.name) / "weights.json"
        weights.write_text(json.dumps({"<start>": {"y": 0.5}}))
        self.assertEqual(self.run_main("--check", str(weights))[0], 0)
        weights.write_text(json.dumps({"<start>": {"x": 0.5}}))
        status, _out, err = self.run_main("--check", str(weights))
        self.assertEqual(status, 1)
        self.assertIn('"x"', err)

    def test_check_fails_for_a_file_that_is_not_json(self) -> None:
        weights = Path(self.tmp.name) / "weights.json"
        weights.write_text("{")
        self.assertEqual(self.run_main("--check", str(weights))[0], 1)


class KeyTableTest(unittest.TestCase):
    def test_table_follows_the_rule_ids(self) -> None:
        _hdr, src = CFuzzer(json.loads(json.dumps(GRAMMAR))).fuzz_src()
        texts = re.search(r"node_rule_texts_k1\[\] = \{(.*)\};", src)
        assert texts is not None
        # The rule ids follow the F1 cost order, not the JSON order
        self.assertEqual(texts.group(1), '{"y", 1}, {"<x> q", 5}')
        self.assertIn('{"<start>", 7}', src)
        self.assertIn("val = alt_weights_pick(1, rules_that_fit);", src)


class JavaScriptWeightsTest(unittest.TestCase):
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
