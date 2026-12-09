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

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from grammar_mutator.grammar import f1_c_gen
from grammar_mutator.grammar.f1_c_gen import CFuzzer
from grammar_mutator.grammar.f1_common import LimitFuzzer
from grammar_mutator.grammar.g4_c_gen import PARSE_MAP_VERSION, GrammarError, token_keys_of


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


def c_array(src: str, name: str) -> list[int]:
    """Return the values of the C array `name` in the generated source."""
    match = re.search(rf"\b{name}\[\d*\] = \{{([^}}]*)\}};", src)
    assert match is not None, name
    return [int(value.rstrip("u")) for value in match.group(1).split(",")]


# A grammar with two token keys (<NUM> and <ID>) and two other keys
TOKEN_GRAMMAR = {"<start>": [["<value>"]], "<value>": [["<NUM>"], ["<ID>"]], "<NUM>": [["1"]], "<ID>": [["a"]]}


def token_hook_functions(src: str) -> list[str]:
    """Return the names of the generated functions that call the token hook."""
    names = []
    for name, body in re.findall(r"^uint32_t gen_node_(\w+)\(.*?\{(.*?)^\}", src, re.DOTALL | re.MULTILINE):
        if "gen_token_hook(" in body:
            names.append(name)
    return names


class TokenTableTest(unittest.TestCase):
    def test_the_table_marks_the_token_keys(self) -> None:
        src = CFuzzer(TOKEN_GRAMMAR, token_keys={"<NUM>", "<ID>"}).gen_fuzz_src()
        self.assertEqual(c_array(src, "node_type_is_token"), [0, 0, 0, 1, 1])
        # Only the generator of a token key calls the hook, and only for a
        # node with no fixed rule (a rules step keeps its rule)
        self.assertEqual(token_hook_functions(src), ["NUM", "ID"])
        self.assertIn(
            "if (gen_token_hook && rule_index < 0) {\n"
            "    node = gen_token_hook(t, parent, NODE_NUM, consumed);\n"
            "    if (node != FT_NONE) return node;\n"
            "  }",
            src,
        )

    def test_a_json_grammar_has_no_token_key(self) -> None:
        src = CFuzzer(TOKEN_GRAMMAR).gen_fuzz_src()
        self.assertEqual(c_array(src, "node_type_is_token"), [0, 0, 0, 0, 0])
        self.assertEqual(token_hook_functions(src), [])

    def test_the_command_reads_the_token_keys_of_the_parse_map(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "include").mkdir()
            (root / "g.json").write_text(json.dumps(TOKEN_GRAMMAR))
            parse_map = {"version": PARSE_MAP_VERSION, "token_keys": {"<ID>": "ID"}}
            (root / "map.json").write_text(json.dumps(parse_map))
            self.assertEqual(f1_c_gen.cli([str(root / "g.json"), str(root), str(root / "map.json")]), 0)
            src = (root / "src" / "f1_c_fuzz.c").read_text()
            self.assertEqual(c_array(src, "node_type_is_token"), [0, 0, 0, 0, 1])
            self.assertIn("extern const uint8_t node_type_is_token[5];", (root / "include" / "f1_c_fuzz.h").read_text())

    def test_token_keys_of_checks_the_parse_map(self) -> None:
        self.assertEqual(token_keys_of({"version": PARSE_MAP_VERSION, "token_keys": {"<A>": "A"}}), ["<A>"])
        for parse_map in ({"version": 1, "token_keys": {}}, {"version": PARSE_MAP_VERSION}, []):
            with self.subTest(parse_map=parse_map), self.assertRaises(GrammarError):
                token_keys_of(parse_map)

    def test_a_token_key_that_is_not_a_key_is_an_error(self) -> None:
        with self.assertRaises(GrammarError):
            CFuzzer(TOKEN_GRAMMAR, token_keys={"<NONE>"})


RANDOM_LEN_MAIN = r"""
#include <stdint.h>
#include <stdio.h>
static uint32_t calls = 0, largest = 0;
uint32_t random_below(uint32_t limit) {
  ++calls;
  if (limit > largest) largest = limit;
  return 0;
}
%s
int main(void) {
  int len = get_random_len(3, -5);
  printf("%%d %%u %%u\n", len, calls, largest);
  return 0;
}
"""


class RandomLenTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("cc"), "needs a C compiler")
    def test_a_remaining_length_below_0_makes_no_draw(self) -> None:
        # A token text can be longer than its budget, so the remaining length
        # of the parent can go below 0. The children then get their smallest
        # trees, and random_below must not get a negative limit.
        src = CFuzzer(TOKEN_GRAMMAR).gen_fuzz_src()
        start = src.index("static inline int map_rand(")
        end = src.index("gen_child_hook_t gen_child_hook")
        with tempfile.TemporaryDirectory() as tmp:
            c = Path(tmp) / "t.c"
            c.write_text(RANDOM_LEN_MAIN % src[start:end])
            subprocess.run(["cc", "-o", str(Path(tmp) / "t"), str(c)], check=True)
            out = subprocess.run([str(Path(tmp) / "t")], capture_output=True, text=True, check=True).stdout
        length, calls, largest = (int(v) for v in out.split())
        self.assertEqual((calls, largest), (0, 0))
        self.assertEqual(length, -5)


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
