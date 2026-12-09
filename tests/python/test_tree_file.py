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
"""Unit tests for grammar_mutator.grammar.tree_file.

Run them with `make test-python`.
"""

from __future__ import annotations

import re
import struct
import unittest

from grammar_mutator.grammar.f1_c_gen import CFuzzer
from grammar_mutator.grammar.tree_file import (
    FT_NONE,
    RULE_ID_UNKNOWN,
    TERM_ID,
    Node,
    deserialize,
    flat_records,
    serialize,
    text,
)


class TreeFileTest(unittest.TestCase):
    def test_serialize_writes_the_c_format(self) -> None:
        # Format 2 of src/tree.c: the mark, the version, the node count, then
        # each node in pre-order as varints: the type; for a leaf, the value
        # length and bytes; for another node, the rule id + 1 and the child
        # count (and the value only if it has no children).
        tree = Node(3, 1, "", [Node(0, 0, "a"), Node(5, 0, "", [Node(0, 0, "é")])])
        expected = b"\x89GMT\x02\x04" + bytes([3, 2, 2, 0, 1]) + b"a" + bytes([5, 1, 1, 0, 2]) + "é".encode()
        self.assertEqual(serialize(tree), expected)
        self.assertEqual(text(deserialize(serialize(tree))), "aé")

    def test_serialize_can_write_format_one(self) -> None:
        # Format 1: id, rule_id, subnode_count, val_len (u32 little-endian),
        # then the value bytes
        tree = Node(3, 1, "", [Node(0, 0, "a"), Node(5, 0, "", [Node(0, 0, "é")])])
        expected = (
            struct.pack("<4I", 3, 1, 2, 0)
            + struct.pack("<4I", 0, 0, 0, 1)
            + b"a"
            + struct.pack("<4I", 5, 0, 1, 0)
            + struct.pack("<4I", 0, 0, 0, 2)
            + "é".encode()
        )
        self.assertEqual(serialize(tree, version=1), expected)
        self.assertEqual(deserialize(expected), tree)

    def test_large_fields_use_more_varint_bytes(self) -> None:
        tree = Node(300, 70000, "", [Node(0, 0, "v" * 200)] + [Node(0, 0, "x") for _ in range(129)])
        data = serialize(tree)
        self.assertEqual(deserialize(data), tree)
        # after the node count of 131 (2 bytes), type 300 and rule id + 1 =
        # 70001 take 2 and 3 bytes
        self.assertEqual(data[5:12], bytes([0x83, 0x01, 0xAC, 0x02, 0xF1, 0xA2, 0x04]))

    def test_f1_generator_trees_use_this_format(self) -> None:
        grammar = {"<start>": [["<a>", "<a>"]], "<a>": [["x"], ["y", "<a>"]]}
        fuzzer = CFuzzer(grammar)
        trees = fuzzer.completion_trees()["<start>"]
        self.assertTrue(trees)
        for tree in trees:
            self.assertIsInstance(tree, Node)
            self.assertEqual(deserialize(serialize(tree)), tree)
            self.assertEqual([n.id for n in tree.children], [fuzzer.k_to_id("<a>")] * 2)
            self.assertLessEqual(set(text(tree)), {"x", "y"})
            self.assertTrue(all(leaf.id == TERM_ID for child in tree.children for leaf in child.children[:1]))

    def test_unknown_rule_id_round_trips(self) -> None:
        tree = Node(2, RULE_ID_UNKNOWN, "", [Node(0, 0, "x")])
        self.assertEqual(deserialize(serialize(tree)).rule_id, RULE_ID_UNKNOWN)

    def test_deep_tree(self) -> None:
        root = node = Node(1, 0)
        for _ in range(100000):
            child = Node(1, 0)
            node.children.append(child)
            node = child
        node.children.append(Node(0, 0, "end"))
        self.assertEqual(text(deserialize(serialize(root))), "end")

    def test_round_trip_keeps_the_tree_shape(self) -> None:
        tree = Node(1, 2, "", [Node(0, 0, "a"), Node(3, RULE_ID_UNKNOWN, "", [Node(0, 0, "b")]), Node(4, 1)])
        self.assertEqual(deserialize(serialize(tree)), tree)
        self.assertNotEqual(deserialize(serialize(tree)), Node(1, 2, "", [Node(0, 0, "a")]))

    def test_deep_tree_compares_and_prints(self) -> None:
        def chain(leaf: str) -> Node:
            root = node = Node(1, 0)
            for _ in range(100000):
                child = Node(1, 0)
                node.children.append(child)
                node = child
            node.children.append(Node(0, 0, leaf))
            return root

        self.assertEqual(chain("x"), chain("x"))
        self.assertNotEqual(chain("x"), chain("y"))
        self.assertIn("children=1", repr(chain("x")))

    def test_non_utf8_leaf_bytes_round_trip(self) -> None:
        # A mutation in the C code can write any bytes into a leaf.
        data = serialize(Node(1, 0, "", [Node(0, 0, "a")])).replace(b"a", b"\xff")
        tree = deserialize(data)
        self.assertEqual(serialize(tree), data)

    def test_bad_tree_files_raise_value_error(self) -> None:
        data = serialize(Node(1, 0, "", [Node(0, 0, "ab")]))
        old = serialize(Node(1, 0, "", [Node(0, 0, "ab")]), version=1)
        leaf_with_child = struct.pack("<8I", 0, 0, 1, 0, 0, 0, 0, 0)
        bad_files = [data[:n] for n in range(len(data))] + [
            data + b"x",
            old[:10],
            old[:-1],
            old + b"x",
            leaf_with_child,
        ]
        # another version, a node count one too high, a 6-byte varint, and a
        # 5th varint byte above 32 bits
        bad_files += [data[:4] + b"\x03" + data[5:], data[:5] + b"\x04" + data[6:]]
        bad_files += [data[:5] + b"\x83\x80\x80\x80\x80\x00" + data[6:], data[:5] + b"\x83\x80\x80\x80\x10" + data[6:]]
        for bad in bad_files:
            with self.assertRaises(ValueError, msg=bad):
                deserialize(bad)

    def test_flat_records_follow_the_c_layout(self) -> None:
        # Pre-order records of src/flat_tree.h: type, rule, size, parent
        # (relative to the first record), value offset and length. Only a
        # node with no children has a value.
        tree = Node(3, 1, "", [Node(0, 0, "a"), Node(5, RULE_ID_UNKNOWN, "", [Node(0, 0, "é")]), Node(4, 2, "")])
        records, vals = flat_records(tree)
        self.assertEqual(
            records,
            [
                (3, 1, 5, FT_NONE, 0, 0),
                (0, 0, 1, 0, 0, 1),
                (5, RULE_ID_UNKNOWN, 2, 0, 0, 0),
                (0, 0, 1, 2, 1, 2),
                (4, 2, 1, 0, 3, 0),
            ],
        )
        self.assertEqual(vals, "aé".encode())

    def test_flat_records_reject_a_shared_node(self) -> None:
        # One node object twice in a tree would give wrong parent records.
        shared = Node(0, 0, "a")
        tree = Node(3, 1, "", [shared, Node(4, 0, "", [shared])])
        with self.assertRaises(ValueError):
            flat_records(tree)

    def test_f1_generator_emits_flat_minimal_trees(self) -> None:
        grammar = {"<start>": [["<a>", "<a>"]], "<a>": [["x"], ["y", "<a>"]]}
        fuzzer = CFuzzer(grammar)
        src = fuzzer.gen_fuzz_src()
        self.assertIn("ftree_append_records", src)
        self.assertNotIn("pool_ser_", src)
        for tree in fuzzer.completion_trees()["<start>"]:
            records, vals = flat_records(tree)
            self.assertEqual(len(records), records[0][2])
            self.assertEqual(vals.decode("utf-8", "surrogateescape"), text(tree))

    def test_f1_generator_names_do_not_clash(self) -> None:
        # The key "<a>" has two minimal trees, and the key "<a-1>" has a name
        # that ends like the second tree of "<a>". Each top-level name of the
        # generated source must be defined once.
        grammar = {"<start>": [["<a>", "<a-1>"]], "<a>": [["x"], ["z"]], "<a-1>": [["y"]]}
        src = CFuzzer(grammar).gen_fuzz_src()
        names = re.findall(r"^static const [^=]*?\b(\w+)\[\] =", src, re.M)
        self.assertTrue(names)
        self.assertEqual(len(names), len(set(names)), names)

    def test_leaf_with_children_cannot_be_written(self) -> None:
        with self.assertRaises(ValueError):
            serialize(Node(TERM_ID, 0, "", [Node(0, 0, "x")]))

    def test_field_above_32_bits_cannot_be_written(self) -> None:
        # The C reader takes uint32 fields.
        for tree in (Node(0x100000000), Node(1, 0xFFFFFFFF + 1), Node(1, -2), Node(-1)):
            with self.assertRaises(ValueError, msg=tree):
                serialize(tree)
        # The largest values still work.
        tree = Node(0xFFFFFFFF, 0xFFFFFFFE, "", [Node(0, 0, "x")])
        self.assertEqual(deserialize(serialize(tree)), tree)


if __name__ == "__main__":
    unittest.main()
