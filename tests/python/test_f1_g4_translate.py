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
"""Unit tests for grammar_mutator.grammar.f1_g4_translate.

Run them with `make test-python`.
"""

from __future__ import annotations

import unittest

from grammar_mutator.grammar.f1_g4_translate import AntlrG


def alternatives(grammar: dict[str, list[list[str]]], rule: str) -> list[str]:
    """Translate `grammar` and return the alternatives of the ANTLR rule
    `rule` (for example "node_s"), in the order of the output."""
    lines = AntlrG(grammar).translate().split("\n")
    start = lines.index(rule) + 1
    end = lines.index("    ;", start)
    return [line[len("    : ") :] for line in lines[start:end]]


class SetRuleTest(unittest.TestCase):
    """ANTLR makes a rule with one terminal in each alternative one set of
    tokens, and then gives alternative 1 for each token. So each alternative
    of such a rule gets parentheses."""

    def test_one_terminal_in_each_alternative_gets_parentheses(self) -> None:
        self.assertEqual(alternatives({"<s>": [["a"], ["b"]]}, "node_s"), ["('a')", "('b')"])

    def test_other_rules_keep_their_alternatives(self) -> None:
        # An empty alternative, a nonterminal, or one alternative only: ANTLR
        # makes no set
        cases = {
            "empty": ({"<s>": [["a"], ["b"], []]}, ["", "'a'", "'b'"]),
            "nonterminal": ({"<s>": [["a"], ["<t>"]], "<t>": [["c"]]}, ["node_t", "'a'"]),
            "one alternative": ({"<s>": [["a"]]}, ["'a'"]),
        }
        for name, (grammar, want) in cases.items():
            with self.subTest(name):
                self.assertEqual(alternatives(grammar, "node_s"), want)
        # The rule <t> has one alternative
        self.assertEqual(alternatives(cases["nonterminal"][0], "node_t"), ["'c'"])


if __name__ == "__main__":
    unittest.main()
