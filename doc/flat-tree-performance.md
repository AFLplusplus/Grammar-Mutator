Performance of the Flat Tree
===

This document compares the flat tree with release 1.4.0. The flat tree is
the tree layout of the mutator after release 1.4.0. The document gives the
results and the commands that make them.

The flat tree gives the same outputs as release 1.4.0. Each fuzz call is
8 to 209 times faster, the tree files are 74% smaller, and a campaign
runs 23% to 43% more executions per second:

| Measure | Release 1.4.0 | Flat tree | Change |
|---|---:|---:|---:|
| Time for each fuzz call, JavaScript seeds | 3,037 µs | 14.5 µs | 209× faster |
| Time for each fuzz call, Ruby campaign queue | 339 µs | 17.5 µs | 19× faster |
| Time for each fuzz call, Ruby seeds | 14.8 µs | 1.75 µs | 8.4× faster |
| Peak memory, Ruby campaign queue | 68.7 MiB | 55.6 MiB | 19% less |
| Tree files of the JavaScript seeds | 28.8 MiB | 7.4 MiB | 74% less |
| Executions per second, JavaScript campaign (mean of two pairs) | 76.0 | 107.0 | 41% more |
| Executions per second, Ruby campaign (mean of two pairs) | 164.9 | 208.5 | 26% more |

## What Changed

In release 1.4.0, each tree node is a memory block of 72 bytes, with
pointers to its parent and its children. Its value and its list of children
are two more blocks. A copy of a tree copies each node, and each output
walks the whole tree. The flat tree changes this:

- **One array for each tree.** Each node is a record of 28 bytes, and the
  records of a tree are in one array, in tree order. The values of all
  nodes are in one buffer. A subtree is a run of records, so the copy of a
  tree or of a subtree is one block copy.
- **Outputs from byte ranges.** A mutation changes one subtree. The output
  is the bytes before that subtree, the bytes of the new subtree, and the
  bytes after it. The mutator builds the tree of an output only when AFL++
  keeps the output as a new queue entry.
- **A splice pick in constant time.** The store of subtrees keeps the
  subtrees of each node type in an array. A pick for the splicing mutation
  reads one array item. In release 1.4.0, a pick walked a list to a random
  position, so its time grew with the number of stored subtrees.
- **Compact tree files.** Tree files use variable-length numbers and a
  version mark. The mutator and the tools still read the old tree files.
- **Flat minimal trees.** The generated grammar code keeps the smallest
  tree of each node type as flat records. A mutation that needs a smallest
  tree copies them. Equal record arrays are kept once.

[flat-tree.md](flat-tree.md) explains the flat tree and the tree file
format, and [mutations.md](mutations.md#edits) explains the outputs from
byte ranges.

## The Outputs Stay the Same

The `digest` mode of the benchmark program runs every mutation stage on
every seed and hashes all outputs. Both builds give the same hash:

| Seeds | Outputs | Release 1.4.0 | Flat tree |
|---|---:|---|---|
| Ruby seeds | 4,404,981 | `91b691ba91505e46` | `91b691ba91505e46` |
| JavaScript seeds | 2,379,180 | `3debab57a4eb00fe` | `3debab57a4eb00fe` |

So, with the same random seed, the flat tree makes the same test cases as
release 1.4.0, in the same order. A campaign changes only through speed.

## Time for Each Fuzz Call

![Time for each fuzz call, release 1.4.0 and the flat tree](images/flat-tree-performance-time-per-call.svg)

| Seeds | Stored subtrees | Calls | Release 1.4.0 | Flat tree | Change |
|---|---:|---:|---:|---:|---:|
| JavaScript seeds (1,013 trees) | 363,766 | 84,848 | 3,037 µs | 14.5 µs | 209× faster |
| Ruby campaign queue (6,619 entries) | 134,847 | 54,025 | 339 µs | 17.5 µs | 19× faster |
| Ruby seeds (300 seeds) | 2,302 | 79,725 | 14.8 µs | 1.75 µs | 8.4× faster |

The time is the mean time for each fuzz call over all stages. The
JavaScript gain is the largest, because its trees are large (the largest
picked seed has 122,616 nodes). Release 1.4.0 copies and walks such a tree
for each output. The flat tree copies byte ranges. The Ruby campaign queue has many stored
subtrees, so it also shows the splice pick.

The start of a run reads the tree files and fills the store of subtrees.
For the JavaScript seeds, this step takes 57.1 s with release 1.4.0 and
56.7 s with the flat tree. The whole JavaScript run takes 343.8 s with
release 1.4.0 and 58.8 s with the flat tree.

## Time for Each Mutation Stage

![Time for each output by mutation stage](images/flat-tree-performance-stage-times.svg)

| Stage | JavaScript seeds, 1.4.0 | JavaScript seeds, flat tree | Ruby campaign queue, 1.4.0 | Ruby campaign queue, flat tree |
|---|---:|---:|---:|---:|
| Rules | 4,145 µs | 12.5 µs | 206 µs | 0.46 µs |
| Random | 2,483 µs | 9.54 µs | 201 µs | 5.61 µs |
| Random recursive | 3,148 µs | 25.1 µs | 305 µs | 19.1 µs |
| Splicing | 2,845 µs | 12.2 µs | 630 µs | 43.8 µs |

The trim stage is not in the table. The flat tree builds the tree of a
successful trim step after the step, so the time of a trim step is not
comparable.

Splicing gains least on the Ruby campaign queue. Each splice try copies the
picked subtree into flat records and compares its text with the old
subtree.

## Memory and Tree Files

![Peak memory and tree file size](images/flat-tree-performance-memory-and-files.svg)

| Measure | Release 1.4.0 | Flat tree | Change |
|---|---:|---:|---:|
| Peak memory, JavaScript seeds | 860.6 MiB | 816.2 MiB | 5% less |
| Peak memory, Ruby campaign queue | 68.7 MiB | 55.6 MiB | 19% less |
| Peak memory, Ruby seeds | 19.6 MiB | 19.4 MiB | 1% less |
| Tree files of the JavaScript seeds (1,013 files) | 30,165,388 bytes | 7,745,103 bytes | 74% less |

For the JavaScript seeds, most of the peak memory is the ANTLR parse cache
and the store of 363,766 subtrees. The store still keeps its subtrees as
separate nodes, so the flat tree changes the peak less there.

## Fuzzing Campaigns

![Executions per second in two campaign pairs](images/flat-tree-performance-campaigns.svg)

Each cell gives the result of release 1.4.0, then the result of the flat
tree.

| Target | Pair | Executions per second | Change | Edges | Queue entries | Crashes |
|---|---:|---:|---:|---:|---:|---:|
| JavaScript | 1 | 77.1 → 109.9 | 43% more | 14,924 → 14,919 | 9,635 → 10,508 | 19 → 17 |
| JavaScript | 2 | 74.8 → 104.0 | 39% more | 14,888 → 14,908 | 9,583 → 10,397 | 16 → 16 |
| Ruby | 1 | 141.4 → 186.1 | 32% more | 7,134 → 7,392 | 6,058 → 6,853 | 0 → 0 |
| Ruby | 2 | 188.4 → 230.9 | 23% more | 6,830 → 6,955 | 6,815 → 7,528 | 0 → 0 |

In each pair, the two builds ran at the same time, and the two runs of one
target used CPUs with the same L3 cache.

- The flat tree runs 39% to 43% more executions per second on JavaScript,
  and 23% to 32% more on Ruby. This gain is smaller than the gain of a fuzz
  call, because most of the time of an execution is in the target and in
  AFL++.
- The Ruby speed changes from pair to pair (141 and 188 executions per
  second for release 1.4.0), because the CPUs and their load change. In
  each pair, the flat tree is faster.
- The flat tree finds 8% to 13% more queue entries, and about the same
  number of edges. The JavaScript runs find almost all their edges in the
  first 15 minutes. Two pairs of 1 hour are too few to show a
  difference in edges or crashes.

## How to Measure

The results come from one machine: an AMD Ryzen 5 3600X (6 cores, 12
threads) with 78.5 GiB of memory, Ubuntu 24.04.5, and GCC 13.3. Each
benchmark command ran on one CPU (`taskset -c 0`) while the machine had no
other load. Each command ran three times, in the order 1.4.0, flat tree;
flat tree, 1.4.0; 1.4.0, flat tree. The tables give the median of the three
runs. GNU `time -v` gave the peak memory (the maximum resident set size).

Build both versions with CMake and the default `RelWithDebInfo` build type.
See [building-grammar-mutator.md](building-grammar-mutator.md).

```bash
cmake -S . -B build-js \
  "-DGRAMMAR_FILE=$PWD/grammars/g4/javascript/JavaScriptLexer.g4;$PWD/grammars/g4/javascript/JavaScriptParser.g4" \
  -DG4_SUPPORT_DIR=$PWD/grammars/g4/javascript/Cpp
cmake --build build-js --parallel
cmake -S . -B build-rb -DGRAMMAR_FILE=$PWD/grammars/ruby.json
cmake --build build-rb --parallel
```

Make the seeds:

- JavaScript: the 1,035 test files of JerryScript v3.0.0. The grammar
  parses 1,013 of them.

  ```bash
  src/benchmark/get-jerryscript-seeds.sh jerry-seeds
  ```

- Ruby seeds: 300 seeds from the generator.

  ```bash
  build-rb/src/grammar_generator-ruby 300 1000 ruby-seeds ruby-trees 1
  ```

- Ruby campaign queue: the `queue` folder of the `ruby-custom` run of a
  1-hour campaign of release 1.4.0 (6,619 entries). See
  [campaigns/README.md](campaigns/README.md).

Run the benchmark program of each build:

```bash
benchmark-javascript run -e 5 -n 5000 -t 2000 jerry-seeds
benchmark-ruby run -e 5 -n 5000 -t 2000 ruby-seeds
benchmark-ruby run -s 1 -e 20 -n 700 -t 30 ruby-queue
benchmark-javascript digest -s 1 -n 300 -t 100 jerry-seeds
benchmark-ruby digest -s 1 -n 2000 -t 200 ruby-seeds
```

The `run` mode prints a record for each stage of each picked entry. The time
for each fuzz call is the mean of `us_per_output` over these records,
weighted by `steps`. See [benchmarks/README.md](benchmarks/README.md) for
the modes and the options.

For the tree files, `grammar_parser-javascript` of each build parses the
JavaScript seeds:

```bash
grammar_parser-javascript -j 6 jerry-seeds trees
```

For the campaigns, `campaign/run-campaign.sh` ran two campaigns at the same
time: one of release 1.4.0 and one of the flat tree. Each campaign did the
`js-custom` and `ruby-custom` runs for 1 hour. The two JavaScript runs used
CPUs 1 and 2, which share one L3 cache. The two Ruby runs used CPUs 4 and
5, which share the other L3 cache. So the two builds had the same load. The
second pair swapped the CPUs of the two builds. Set `NEW` to a commit with
the flat tree:

```bash
campaign/run-campaign.sh --seconds 3600 --runs js-custom,ruby-custom \
  --ref v1.4.0 --parallel 1,4 --out old-1 &
campaign/run-campaign.sh --seconds 3600 --runs js-custom,ruby-custom \
  --ref "$NEW" --parallel 2,5 --volume grammar-mutator-campaign-2 \
  --out new-1 &
wait
```

For the second pair, use `--parallel 2,5` for release 1.4.0 and
`--parallel 1,4` for the flat tree. Each campaign needs its own Docker
volume, because only one campaign can use a volume at a time. See
[campaigns/README.md](campaigns/README.md).
