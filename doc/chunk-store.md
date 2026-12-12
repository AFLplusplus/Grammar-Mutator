The Chunk Store
===

The chunk store holds the subtrees of the queue entries and of the donor files.
The splicing mutation takes its donor subtrees from it.
With `POOL_FIRST_PERCENT`, the random and rules mutations also take children from it (see [Children from the Chunk Store](mutations.md#children-from-the-chunk-store)).
[chunk-store-performance.md](chunk-store-performance.md) gives the speed and the memory of the store.

![Two sources, one chunk store](images/chunk-store-donors.svg)

## Chunks

The store keeps each unique subtree once, as a chunk.
A chunk is one record of 24 bytes.
It holds the type, the rule, the size, the text length, and the place of its children or its value.
A leaf chunk keeps its value in a byte buffer.
Any other chunk keeps the ids of the chunks of its children.
So equal subtrees share one chunk, also inside larger subtrees.

![The chunk store after the queue entries [1,22] and [22]](images/chunk-store.svg)

The figure uses the example grammar of [flat-tree.md](flat-tree.md#node-records).
The entry `[1,22]` adds ten chunks, one for each node.
The entry `[22]` adds only its root, `c10`.
The children of `c10` are the chunks `c1`, `c6`, and `c9` of the first entry.

The store also has these parts:

- **A hash table.** It finds the chunk of a subtree from its hash. The hash covers the type, the rule, the value, and the hashes of the children. Two subtrees with the same 64-bit hash count as equal.
- **A pick list for each node type.** It holds the ids of the chunks of that type, in the order that the store took them. Leaves have no pick list.
- **A seen count for each chunk.** It counts how many times the new queue entries met the chunk.

## Adding a Queue Entry

The mutator adds the tree of each new queue entry to the store (`chunk_store_add_tree`):

1. One pass from the last record to the first gives the hash of each subtree. A child comes after its parent in the [flat tree](flat-tree.md), so it gets its hash first.
2. If the store has the root, the add stops, and the seen count of the root increases.
3. Else one pass in pre-order looks up each node. A known subtree gives its chunk id, and the pass skips its records. A new node gets the next chunk id and goes into the pick list of its type.
4. Each new chunk then gets the ids of its children.

Each pass visits each record at most once, so the time of an add is in proportion to the size of the tree.
The add reserves all memory before it changes the store, so it cannot stop halfway.

A new chunk has the seen count 1.
Each later place where a new entry has the subtree adds 1, but not a place inside a larger known subtree.
In the figure, `c1`, `c6`, and `c9` have the count 2.
A picked entry, a trimmed entry, or a donor file adds its new subtrees, but it does not change the seen counts (`chunk_store_keep_tree`).

## Donor Files

With `DONOR_DIR=<folder>`, the mutator adds the subtrees of the files of the folder to the store when it starts.
A donor file is not a queue entry: it gets no tree file and no run, and AFL++ does not know it.
For example, a donor folder can hold one small program for each builtin function of the target.
[donor-snippets.md](donor-snippets.md) gives a tool that makes such a folder.

The mutator reads the regular files of the folder in the byte order of their names, so the same folder gives the same store.
It leaves out sub-folders, links, and other kinds of files, and it does not count them.
It parses each file with the [time limit](parsing.md#parse-time-limit) and the [parse cache](parsing.md#parse-cache) of the queue entries.
A donor file does not increase a seen count.
So the small subtrees that many donor files share do not look like subtrees that many queue entries share.

These files count as failed, and the store gets none of their subtrees:

- an empty file, or a file of more than 1 MiB (the largest test case of AFL++);
- a file that the mutator cannot read, or that gives no tree;
- a file that does not fit in the store (see [Limits](#limits)), and all later files.

The mutator prints a warning when the store is full or out of memory, and when donor parses pass the time limit.
At the end, it prints one line with the folder, the two counts, the time, the number of chunks, and the memory of the store.
In this line, `parse failures` is the part of the failed files that the parser rejected or stopped.
`donor_files` and `donor_failed` in the [statistics file](statistics-file.md) show the two counts.
The donor parses do not count in `parses` and the other parse values.
A folder that does not exist, or that the mutator cannot read, stops AFL++ with an error.
An empty folder is not an error.

## Picking a Donor

The splicing mutation picks a random nonterminal node of the entry.
It then picks a chunk from the pick list of the type of the node, with equal chances.
For example, in the figure a `<number>` node gets `c3` or `c7`.
If the chunk has the text of the node, or the type has no chunk, the mutation picks a new node.
It makes at most 8 tries.

With `SPLICE_RARE_DONORS=1`, the store keeps a uniform pick only with the chance 1 / (seen count).
Else it picks again, with at most 8 picks in all, and it keeps the last pick.
So the weight of a chunk is about 1 / (seen count), and a subtree that many entries share comes less often.

The splice does not copy the chunk into a tree.
A walk over the ids of the children writes the text of the chunk directly into the output (see [Edits](mutations.md#edits)).
The mutator copies the records of the chunk into a tree only if AFL++ keeps the output.

## Limits

`CHUNK_STORE_MAX_MB` limits the memory of the store.
Before an add, the store calculates how much it grows if all nodes of the entry are new.
If it would go above the limit, it does not add the entry, and it keeps the chunks that it has.
The donor files go into the store first, so they share the limit with the queue entries.
`full_adds` in the [statistics file](statistics-file.md) counts the new queue entries that the store did not add.
`chunks` and `chunk_kb` show the size of the store.

With `SPLICE_MAX_NODES=N`, the store takes no chunk of more than N nodes (Nautilus uses 30).
It still takes the smaller subtrees of a large tree.
So the store is smaller, and the splices and the generated children get only small subtrees.
[Optional Donor Settings](chunk-store-performance.md#optional-donor-settings) gives the campaigns that keep `SPLICE_RARE_DONORS` and `SPLICE_MAX_NODES` off by default.
