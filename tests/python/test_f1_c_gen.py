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


if __name__ == "__main__":
    unittest.main()
