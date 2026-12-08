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
"""Unit tests for grammar_mutator.grammar.f1_c_gen.

Run them with `make test-python`.
"""

from __future__ import annotations

import re
import unittest

from grammar_mutator.grammar.f1_c_gen import CFuzzer
from grammar_mutator.grammar.f1_common import LimitFuzzer


class ChildHookTest(unittest.TestCase):
    def test_each_child_call_goes_through_the_hook(self) -> None:
        # "<start>" has two "<a>" children, and the second rule of "<a>" has
        # one. Each call goes through gen_child, so that the hook of the
        # mutator (gen_child_hook) can give the child.
        grammar = {"<start>": [["<a>", "<a>"]], "<a>": [["x"], ["y", "<a>"]]}
        src = CFuzzer(grammar).gen_fuzz_src()
        calls = re.findall(
            r"gen_child\(gen_node_(\w+), NODE_(\w+), t, node, subnode_max_len,\s*&subnode_consumed\);",
            src,
        )
        self.assertEqual(calls, [("a", "A")] * 3)
        # No generator gets the parent `node` directly
        self.assertNotRegex(src, r"\bgen_node_\w+\(t, node\b")


class TerminalBytesTest(unittest.TestCase):
    def test_a_terminal_gets_its_utf8_bytes_and_their_count(self) -> None:
        # "\u00e9" has two UTF-8 bytes. The leaf must get both, and the length must
        # count bytes, not letters. A NUL before a hex digit must stay one
        # byte ("\x00a" in C is one escape with the value 10).
        grammar = {"<start>": [['\u00e9\u0000a"\\']]}
        src = CFuzzer(grammar).gen_fuzz_src()
        leaves = re.findall(r'ftree_leaf\(t, node, NODE_TERM__, 0, "((?:[^"\\]|\\.)*)", (\d+)\);', src)
        self.assertEqual(leaves, [('\\303\\251\\000a\\"\\\\', "6")])
        # The length budget also counts bytes
        self.assertIn("*consumed += 6;", src)

    def test_the_cost_of_a_terminal_is_its_utf8_byte_count(self) -> None:
        # The size limits count the bytes of a tree. So the cost of "é" is
        # 2, and "ab" (also 2) comes first in the F1 order.
        fuzzer = LimitFuzzer({"<s>": [["é"], ["ab"]]})
        self.assertEqual(fuzzer.cost["<s>"], [(2, ["ab"]), (2, ["é"])])
        self.assertEqual(fuzzer.key_cost["<s>"], 2)


if __name__ == "__main__":
    unittest.main()
