The Chunk Store
===

The splicing mutation takes its donor subtrees from the chunk store.
With `POOL_FIRST_PERCENT`, the random and rules mutations also take child subtrees from it.
The store holds the subtrees of the queue entries that have a tree.
With `DONOR_DIR`, it also holds the subtrees of the donor files (see [Donor Files](#donor-files)).
This document explains how the store keeps the subtrees, how it adds a queue entry, and how a splice picks a donor.
[chunk-store-performance.md](chunk-store-performance.md) gives the speed and the memory of the store.

## Chunks

The store keeps each unique subtree once, as a chunk.
A chunk is one record of 24 bytes.
It holds the type, the rule, the size, the text length, and the place of its children or of its value.
A leaf chunk keeps its value in a byte buffer.
Any other chunk keeps the ids of the chunks of its children in an array of ids.
So equal subtrees share one chunk, also when they are parts of larger subtrees.

![The chunk store after the queue entries [1,22] and [22]](chunk-store/chunk-store.svg)

The figure uses the example grammar of [flat-tree.md](flat-tree.md#node-records).
The entry `[1,22]` adds ten chunks, one for each node.
The entry `[22]` adds only its root, `c10`.
The children of `c10` are the chunks `c1`, `c6`, and `c9`, which the first entry added.

The store also has these parts:

- **A hash table.** It finds the chunk of a subtree from the hash of the subtree. The hash covers the type, the rule, and the value of the node, and the hashes of its children. Two subtrees with the same 64-bit hash count as equal.
- **A pick list for each node type.** It holds the ids of the chunks of that type, in the order that the store took them. Leaves (type 0) have no pick list.
- **A seen count for each chunk.** It counts how many times the store met the chunk in new queue entries.

## Adding a Queue Entry

The mutator adds the tree of each new queue entry to the store (`chunk_store_add_tree`):

1. One pass from the last record to the first gives the hash of each subtree. A child comes after its parent in the [flat tree](flat-tree.md), so it gets its hash first.
2. If the store has the root, the add stops. The entry adds nothing, and the seen count of the root increases.
3. Else one pass in pre-order looks up each node. A known subtree gives its chunk id, and the pass skips its records. A new node gets the next chunk id and goes into the pick list of its type.
4. Each new chunk then gets the ids of its children.

Each pass visits each record at most once, so the time of an add is in proportion to the size of the tree.
The add reserves all memory before it changes the store, so it cannot stop halfway.

The seen count of a chunk is 1 when the store takes it.
It increases by 1 for each later place where a new entry has the subtree, but not for a place inside a larger known subtree.
In the figure, `c1`, `c6`, and `c9` have the count 2.
A picked entry, a trimmed entry, or a [donor file](#donor-files) also adds its new subtrees, but it does not change the seen counts (`chunk_store_keep_tree`).

## Donor Files

With `DONOR_DIR=<folder>`, the mutator adds the subtrees of the files of the folder to the store when it starts.
A donor file is not a queue entry.
It gets no tree file and no run, and AFL++ does not know it.
The splicing mutation and [the children of generated subtrees](#children-of-generated-subtrees) can then pick its subtrees.
For example, a donor folder can hold one small program for each builtin function of the target.
[donor-snippets.md](donor-snippets.md) describes a tool that makes such a folder by reflection.

The mutator reads the files in the byte order of their names, not in the order of the folder.
So two runs with the same folder give the same store.
It reads only regular files.
It leaves out sub-folders, links, and other kinds of files, and it does not count them.
It opens each file one time, with no block and with no link, and it checks the type and the size on the open file.
So a file that changes during the start cannot block the start, and it cannot pass the size limit.
A file that becomes a folder, a FIFO, or a link after the folder read counts as failed.
Limit: if a file gets shorter after the size check, the read past its new end stops AFL++ (SIGBUS), as for a queue entry.
It parses each file with the parser of the build, with the [time limit](parsing.md#parse-time-limit) and the [parse cache](parsing.md#parse-cache) of the queue entries.
Each donor file that gives a tree also goes into the parse speeds of the time limit.
So with a large donor folder, the time limit of the first seeds comes from the parse speed of the donor files.
A donor file adds its subtrees as a picked entry does (`chunk_store_keep_tree`).
So the seen count of a new chunk is 1, and a donor file does not increase the seen count of a known chunk.
Many donor files can have the same small subtrees, but these subtrees do not look like subtrees that many queue entries share.

These files count as failed, and the store does not get their subtrees:

- an empty file;
- a file of more than 1 MiB (the largest test case of AFL++);
- a file that the mutator cannot read;
- a file that gives no tree;
- a file that does not fit in the store.

When a file does not fit in the store (see [Limits](#limits)), or when memory runs out, the mutator prints one warning with the cause.
It leaves out the rest of the files, and they also count as failed.
When donor parses pass the time limit, the mutator prints one warning with their number.
This warning is not the warning of the queue entries.

At the end, the mutator prints one line.
The line gives the folder, the two counts, the time, the number of chunks, and the memory of the store.
In this line, `parse failures` is the part of the failed files that the parser rejected or stopped.
`donor_files` and `donor_failed` in the [statistics file](statistics-file.md) show the two counts.
The parses of the donor files do not count in `parses` and the other parse values.
If the folder does not exist, or if the mutator cannot read it, the mutator prints an error and stops AFL++.
An empty folder is not an error.

## Picking a Donor

The splicing mutation picks a random nonterminal node of the entry.
It then picks a chunk from the pick list of the type of the node, with equal chances for all chunks.
For example, in the figure a `<number>` node gets `c3` or `c7`.
If the chunk has the same text as the node, or the type has no chunk, the mutation picks a new node.
It makes at most 8 tries.

With `SPLICE_RARE_DONORS=1`, the store keeps a uniform pick only with the chance 1 / (seen count).
Else it picks again, with at most 8 picks in all, and it keeps the last pick.
So the weight of a chunk is about 1 / (seen count), and a subtree that many entries share comes less often.

The splice does not copy the chunk into a tree.
A walk over the ids of the children writes the text of the chunk directly into the output (see [Edits](mutations.md#edits)).
The mutator copies the records of the chunk into a tree only if AFL++ keeps the output.

## Children of Generated Subtrees

With `POOL_FIRST_PERCENT`, the generator of the random and rules mutations also reads the store.
For a nonterminal child, it picks a chunk of the type of the child from the same pick list, as a splice does.
`SPLICE_RARE_DONORS` and `SPLICE_MAX_NODES` apply to this pick too.
The generator keeps the chunk only if its text fits in the limit of the child.
It then copies the records of the chunk under the parent of the child (`chunk_store_append`).
See [Children from the Chunk Store](mutations.md#children-from-the-chunk-store).

## Limits

`CHUNK_STORE_MAX_MB` (default 1024 MiB) limits the memory of the store.
Before an add, the store calculates how much its arrays grow if all nodes of the entry are new.
If the store would go above the limit, it does not add the entry, and it keeps the chunks that it has.
The donor files go into the store first, so they share the same limit with the queue entries.
An add also stops if the store could get more than 2<sup>30</sup> chunks.
`full_adds` in the [statistics file](statistics-file.md) counts the new queue entries that the store did not add.
`chunks` and `chunk_kb` show the size of the store.

With `SPLICE_MAX_NODES=N`, the store takes no chunk of more than N nodes (Nautilus uses 30).
It still takes the smaller subtrees of a large tree.
The store is then smaller, and a splice or a [child of a generated subtree](#children-of-generated-subtrees) gets only small subtrees.

`SPLICE_RARE_DONORS` and `SPLICE_MAX_NODES` are off by default.
For each setting, two pairs of 1-hour smoke campaigns ran the default and the setting at the same time.
In the first pair, the setting gave more edges in both targets.
In the second pair, it gave the same number of edges or fewer.
See [Optional Donor Settings](chunk-store-performance.md#optional-donor-settings).
