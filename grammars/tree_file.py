#!/usr/bin/env python3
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
"""The tree and the tree file formats of the mutator.

A tree file holds one tree in pre-order. The code writes format 2 and reads
formats 1 and 2.

Format 2 starts with the bytes 0x89 "GMT" and the version byte 2, then the
node count. Then each node has these unsigned LEB128 varints (at most 5
bytes, 32 bits):

- id: the node type. A leaf has the id TERM_ID.
- for a leaf: the value length, then the value bytes;
- for another node: the rule id + 1 (0 is RULE_ID_UNKNOWN), the number of
  child nodes, and, only for a node with no children, the value length and
  the value bytes. A node with children has no value in the file.

Format 1 has no mark. Each node stores these fields, all as little-endian
u32 values, and then its value bytes:

- id: the node type. A leaf has the id TERM_ID.
- rule_id: the alternative number. RULE_ID_UNKNOWN means the alternative is
  not known.
- subnode_count: the number of child nodes.
- val_len: the number of bytes in val.

The value is UTF-8 text. A mutation can write other bytes. The functions keep
them as surrogate escapes, so they round trip.

The functions in this file use a loop, not recursion, so a deep tree works.
The formats are the formats of src/tree.c. f1_c_gen.py writes the trees of
the F1 generator with format 2. The C code of grammar_parser writes the same
format.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

TERM_ID = 0
RULE_ID_UNKNOWN = 0xFFFFFFFF

_HEADER = struct.Struct("<4I")
MARK = b"\x89GMT"
VERSION = 2
# The parent of the root in the flat records of src/flat_tree.h
FT_NONE = 0xFFFFFFFF


@dataclass(eq=False, repr=False)
class Node:
    """A node of a parse tree.

    The comparison uses a loop, not recursion, so a deep tree works.
    """

    id: int
    rule_id: int = 0
    val: str = ""
    children: list[Node] = field(default_factory=list)

    __hash__ = None  # type: ignore[assignment]  # a Node can change

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Node):
            return NotImplemented
        stack: list[tuple[Node, Node]] = [(self, other)]
        while stack:
            a, b = stack.pop()
            if (a.id, a.rule_id, a.val, len(a.children)) != (b.id, b.rule_id, b.val, len(b.children)):
                return False
            stack.extend(zip(a.children, b.children))
        return True

    def __repr__(self) -> str:
        return f"Node(id={self.id}, rule_id={self.rule_id}, val={self.val!r}, children={len(self.children)})"


def _put_varint(out: bytearray, value: int) -> None:
    if not 0 <= value <= 0xFFFFFFFF:
        raise ValueError("a tree file field must fit in 32 bits")
    while value >= 0x80:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)


def _get_varint(data: bytes, pos: int) -> tuple[int, int]:
    """Read an unsigned LEB128 varint of at most 5 bytes at pos. Return the value and the end position."""
    value = 0
    for i in range(5):
        if pos >= len(data):
            raise ValueError("tree file ends inside a varint")
        byte = data[pos]
        pos += 1
        if i == 4 and byte > 0x0F:
            raise ValueError("tree file has a varint above 32 bits")
        value |= (byte & 0x7F) << (7 * i)
        if not byte & 0x80:
            return value, pos
    raise ValueError("tree file has a varint above 32 bits")


def _pre_order(root: Node) -> list[Node]:
    nodes = []
    stack = [root]
    while stack:
        node = stack.pop()
        nodes.append(node)
        # Push the children in reverse, so the first child comes next.
        stack.extend(reversed(node.children))
    return nodes


def serialize(root: Node, version: int = VERSION) -> bytes:
    """Return the tree file bytes of a tree, in format 2 (or 1)."""
    nodes = _pre_order(root)
    out = bytearray()
    if version == 1:
        for node in nodes:
            val = node.val.encode("utf-8", "surrogateescape")
            out += _HEADER.pack(node.id, node.rule_id, len(node.children), len(val))
            out += val
        return bytes(out)
    if version != VERSION:
        raise ValueError(f"no tree file version {version}")

    out += MARK + bytes([VERSION])
    _put_varint(out, len(nodes))
    for node in nodes:
        val = node.val.encode("utf-8", "surrogateescape")
        _put_varint(out, node.id)
        if node.id == TERM_ID:
            if node.children:
                raise ValueError("a leaf cannot have child nodes")
        else:
            _put_varint(out, 0 if node.rule_id == RULE_ID_UNKNOWN else node.rule_id + 1)
            _put_varint(out, len(node.children))
        if not node.children:
            _put_varint(out, len(val))
            out += val
    return bytes(out)


def _read_node_one(data: bytes, pos: int) -> tuple[Node, int, int]:
    """Read one format 1 node header and value at pos. Return the node, the end position, and the child count."""
    start = pos + _HEADER.size
    if start > len(data):
        raise ValueError("tree file ends inside a node header")
    node_id, rule_id, count, val_len = _HEADER.unpack_from(data, pos)
    end = start + val_len
    if end > len(data):
        raise ValueError("tree file ends inside a node value")
    if node_id == TERM_ID and count:
        raise ValueError("tree file has a leaf with child nodes")
    return Node(node_id, rule_id, data[start:end].decode("utf-8", "surrogateescape")), end, count


def _read_node_two(data: bytes, pos: int) -> tuple[Node, int, int]:
    """Read one format 2 node at pos. Return the node, the end position, and the child count."""
    node_id, pos = _get_varint(data, pos)
    rule_id, count = 0, 0
    if node_id != TERM_ID:
        rule, pos = _get_varint(data, pos)
        rule_id = rule - 1 if rule else RULE_ID_UNKNOWN
        count, pos = _get_varint(data, pos)
    val = ""
    if not count:
        val_len, pos = _get_varint(data, pos)
        if pos + val_len > len(data):
            raise ValueError("tree file ends inside a node value")
        val = data[pos : pos + val_len].decode("utf-8", "surrogateescape")
        pos += val_len
    return Node(node_id, rule_id, val), pos, count


def deserialize(data: bytes) -> Node:
    """Return the tree of tree file bytes of format 1 or 2."""
    read_node = _read_node_one
    pos = 0
    total = None
    if data[: len(MARK)] == MARK:
        if len(data) <= len(MARK) or data[len(MARK)] != VERSION:
            raise ValueError("tree file has another version")
        total, pos = _get_varint(data, len(MARK) + 1)
        read_node = _read_node_two

    root, pos, count = read_node(data, pos)
    read = 1
    # Each open node has the number of child nodes that are still to read.
    open_nodes: list[Node] = []
    open_counts: list[int] = []
    if count:
        open_nodes.append(root)
        open_counts.append(count)
    while open_nodes:
        if total is not None and read >= total:
            raise ValueError("tree file has more nodes than its count")
        node, pos, count = read_node(data, pos)
        read += 1
        open_nodes[-1].children.append(node)
        open_counts[-1] -= 1
        if count:
            open_nodes.append(node)
            open_counts.append(count)
        while open_nodes and open_counts[-1] == 0:
            open_nodes.pop()
            open_counts.pop()

    if total is not None and read != total:
        raise ValueError("tree file has fewer nodes than its count")
    if pos != len(data):
        raise ValueError("tree file has bytes after the tree")
    return root


def flat_records(root: Node) -> tuple[list[tuple[int, int, int, int, int, int]], bytes]:
    """Return the flat records of a tree and its value bytes.

    The records are in pre-order, as the records of src/flat_tree.h: type,
    rule, size (the nodes of the subtree, itself included), parent (an index
    relative to the first record; FT_NONE for the root), value offset, and
    value length. Only a node with no children has a value; the value of a
    node with children is dropped, as in format 2. A node object that appears
    twice in the tree raises ValueError.
    """
    nodes = _pre_order(root)
    index = {id(node): i for i, node in enumerate(nodes)}
    if len(index) != len(nodes):
        raise ValueError("a node object appears twice in the tree")
    parent = [FT_NONE] * len(nodes)
    for node in nodes:
        for child in node.children:
            parent[index[id(child)]] = index[id(node)]
    size = [1] * len(nodes)
    for i in range(len(nodes) - 1, 0, -1):
        size[parent[i]] += size[i]
    records = []
    vals = bytearray()
    for i, node in enumerate(nodes):
        if node.children:
            records.append((node.id, node.rule_id, size[i], parent[i], 0, 0))
        else:
            val = node.val.encode("utf-8", "surrogateescape")
            records.append((node.id, node.rule_id, size[i], parent[i], len(vals), len(val)))
            vals += val
    return records, bytes(vals)


def text(root: Node) -> str:
    """Return the values of the leaves of a tree, in order."""
    parts: list[str] = []
    stack = [root]
    while stack:
        node = stack.pop()
        if node.children:
            stack.extend(reversed(node.children))
        else:
            parts.append(node.val)
    return "".join(parts)
