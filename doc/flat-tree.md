The Flat Tree
===

The mutator keeps the parse tree of each test case as a flat tree: one array of node records.
This document explains the records, the random picks of nodes, and the tree files on disk.
[flat-tree-performance.md](flat-tree-performance.md) compares the speed and the memory of the flat tree with release 1.4.0.

## Node Records

The records are in pre-order.
Each node comes before its children, and the records of its subtree come right after it.
So the subtree of node `i` is the record range `[i, i + size)`.
All leaf values are in one byte buffer, `vals`.

![The tree of the input [1,22] and its ten node records](flat-tree/flat-tree.svg)

The figure uses a small example grammar.
`<array>` holds `[`, a list of numbers, and `]`.
`<items>` has two rules: rule 0 is one `<number>`, and rule 1 is a `<number>`, a comma, and more `<items>`.

Each record (`fnode_t` in [include/flat_tree.h](../include/flat_tree.h)) has seven 32-bit fields, 28 bytes in all:

| Field | Meaning |
|---|---|
| `type` | The node type: a nonterminal of the grammar, or 0 for a terminal leaf |
| `rule` | The rule of the nonterminal that made the node |
| `size` | The number of records in the subtree, with the node itself |
| `parent` | The index of the parent node, or none for the root |
| `val_off`, `val_len` | The place of the value in `vals`. Only a node with no children has a value. |
| `byte_off` | The offset of the first byte of the node in the output |

A subtree is one range of records, so the frequent operations are loops with no pointers:

- **Text.** The text of a subtree is the values of the leaves in its range, in order. The text of the full tree is the test case.
- **Copy.** A copy of a subtree is one copy of its records and one copy of the values of its leaves.
- **Replace.** A new tree gets the records before the subtree, the records of the donor, and the records after the subtree. Only the sizes of the ancestors and the moved indices change.
- **Byte offsets.** One pass over the leaves sets `byte_off` of each node. A mutation then finds the bytes of a node with no walk (see [Edits](mutations.md#edits)).

## Random Picks

The mutations pick a random nonterminal node or a random recursion.
A recursion is a parent and a child of the same type, such as nodes 2 and 6 in the figure.
The figure has one recursion.
A node with two children of its own type has two recursions.
For each node, the tree keeps two counts: the nonterminal nodes and the recursions in its subtree (`nt_size` and `re_size` in `tree_t`).
A pick starts at the root.
At each node, a node pick takes the node itself with the chance 1 / count.
A recursion pick takes each recursion from the node to a child with the chance 1 / count.
Else the pick goes to a child, with a chance in proportion to the count of the child.
So each nonterminal node, or each recursion, has the same chance.

The rules mutation and the trimming visit the nonterminal nodes and the recursions in pre-order.
The tree keeps both lists (`nt_list` and `re_list`).

## Tree Files

A tree file holds the tree of one test case.
The mutator writes one for each queue entry, so that it does not parse the test case again (see [parsing.md](parsing.md)).
`grammar_generator-<name>` and `grammar_parser-<name>` write the same format.
[tools/grammar_mutator/grammar/tree_file.py](../tools/grammar_mutator/grammar/tree_file.py) holds the format in Python, for the tests.

### Format 2

The mutator writes format 2 from release 1.5.0.
A file starts with the bytes `0x89 'G' 'M' 'T'` and the version byte 2.
Then come the number of nodes and the nodes in pre-order.
All numbers are unsigned LEB128 varints: 7 bits in each byte, at most 5 bytes.
Each node has these fields:

| Node | Fields |
|---|---|
| Terminal leaf (type 0) | The type, the value length, and the value bytes |
| Nonterminal | The type, the rule + 1 (0: the rule is not known), and the number of children. A nonterminal with no children also has the value length and the value bytes. |

The tree of the figure needs 37 bytes:

```
89 47 4d 54   mark
02            version 2
0a            10 nodes
01 01 03      node 0: type 1 (<array>), rule 0, 3 children
00 01 5b      node 1: leaf, 1 byte, "["
02 02 03      node 2: type 2 (<items>), rule 1, 3 children
03 01 01      node 3: type 3 (<number>), rule 0, 1 child
00 01 31      node 4: leaf, 1 byte, "1"
00 01 2c      node 5: leaf, 1 byte, ","
02 01 01      node 6: type 2 (<items>), rule 0, 1 child
03 01 01      node 7: type 3 (<number>), rule 0, 1 child
00 02 32 32   node 8: leaf, 2 bytes, "22"
00 01 5d      node 9: leaf, 1 byte, "]"
```

The file keeps the number of children of each node, not `size` and `parent`.
The reader sets these fields again when it builds the records.

### Format 1

Older versions wrote format 1.
It has no mark.
Each node has four little-endian 32-bit numbers (the type, the rule, the number of children, and the value length), and then the value bytes.
The tree of the figure needs 166 bytes in format 1.
The mutator and the tools still read format 1, so old tree files stay usable.
An older mutator cannot read format 2. It parses the test case again.

### The trees Folder

The tree file of a queue entry is `trees/<name>` in the output folder of the AFL++ instance.
`<name>` is the file name of the entry.
AFL++ names an initial seed `id:...,orig:<seed name>`, and its tree file then has the seed name only.
So the tree files of `grammar_generator-<name>` and `grammar_parser-<name>` match the seeds.
This applies to the entries in `queue/` and in `_resume/`.
The mutator makes the `trees/` folder if it does not exist.
In `-M`/`-S` sync mode, each instance has its own `trees/` folder (see [Copying the Trees](../README.md#copying-the-trees)).
