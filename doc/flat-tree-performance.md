Performance of the Flat Tree
===

This page compares the speed, the memory, and the outputs of the flat tree with release 1.4.0.
The flat tree is the tree layout of the mutator since release 1.5.0 (see [flat-tree.md](flat-tree.md)).

The flat tree gives the same outputs as release 1.4.0.
Each fuzz call is 8 to 209 times faster, and the tree files are 74% smaller.
A campaign runs 23% to 43% more executions per second.

## What Changed

In release 1.4.0, each tree node is three memory blocks: the node (72 bytes, with pointers), its value, and its list of children.
A copy of a tree copies each node, and each output walks the whole tree.
The flat tree changes this:

- **One array for each tree.** Each node is a record of 28 bytes, in tree order, so a copy of a subtree is one block copy.
- **Outputs from byte ranges.** An output is the bytes before the changed subtree, the new subtree, and the bytes after it. Only a kept output gets a tree (see [Edits](mutations.md#edits)).
- **A splice pick in constant time.** The store keeps an array of subtrees for each node type. In release 1.4.0, a pick walks a list, so its time grows with the store.
- **Compact tree files** (see [Tree Files](flat-tree.md#tree-files)), and **flat minimal trees**: the generated code keeps the smallest tree of each node type as flat records.

## Setup

All results come from one machine: an AMD Ryzen 5 3600X (6 cores, 12 threads) with 78.5 GiB of memory, Ubuntu 24.04.5, and GCC 13.3.
Each benchmark command ran on one CPU (`taskset -c 0`) while the machine had no other load.
Each command ran three times, in the order 1.4.0, flat tree; flat tree, 1.4.0; 1.4.0, flat tree.
The results give the median of the three runs.
GNU `time -v` gave the peak memory (the maximum resident set size).
The benchmark uses three sets of test cases:

| Set | What it holds | Stored subtrees |
|---|---|---:|
| JavaScript seeds | The 1,035 test files of JerryScript v3.0.0. The grammar parses 1,013 of them. | 363,766 |
| Ruby seeds | 300 seeds from the generator | 2,302 |
| Ruby campaign queue | The 6,619 entries of the `ruby-custom` queue of a 1-hour campaign of release 1.4.0 | 134,847 |

## The Outputs Stay the Same

The `digest` mode of the benchmark program runs every mutation stage on every seed and hashes all outputs.
Both builds give the same hash:

| Seeds | Outputs | Release 1.4.0 | Flat tree |
|---|---:|---|---|
| Ruby seeds | 4,404,981 | `91b691ba91505e46` | `91b691ba91505e46` |
| JavaScript seeds | 2,379,180 | `3debab57a4eb00fe` | `3debab57a4eb00fe` |

So, with the same random seed, the flat tree makes the same test cases as release 1.4.0, in the same order.
A campaign changes only through speed.

## Time for Each Fuzz Call

![Time for each fuzz call, release 1.4.0 and the flat tree](images/flat-tree-performance-time-per-call.svg)

The time is the mean over all stages.
The JavaScript gain is the largest, because release 1.4.0 copies and walks its large trees for each output.
The largest picked seed has 122,616 nodes.
The Ruby campaign queue has many stored subtrees, so it also shows the faster splice pick.
The start of a run (read the tree files, fill the store) does not get faster.
For the JavaScript seeds, it takes 57.1 s with release 1.4.0 and 56.7 s with the flat tree.

## Time for Each Mutation Stage

![Time for each output by mutation stage](images/flat-tree-performance-stage-times.svg)

Splicing gains least on the Ruby campaign queue.
Each splice try copies the picked subtree into flat records and compares its text with the old subtree.
The flat chunk store removes this copy (see [chunk-store-performance.md](chunk-store-performance.md)).

The figure has no trim stage.
The flat tree builds the tree of a successful trim step after the step, so the time of a trim step is not comparable.

## Memory and Tree Files

![Peak memory and tree file size](images/flat-tree-performance-memory-and-files.svg)

The peak memory is 19% less for the Ruby campaign queue, but only 5% less for the JavaScript seeds.
There, most of the peak is the ANTLR parse cache and the store of subtrees.
The store still keeps its subtrees as separate nodes, so the flat tree changes the peak less there.
For the Ruby seeds, the peak is 19.6 MiB with release 1.4.0 and 19.4 MiB with the flat tree.

## Fuzzing Campaigns

![Executions per second in two campaign pairs](images/flat-tree-performance-campaigns.svg)

Each cell gives the result of release 1.4.0, then the result of the flat tree:

| Target | Pair | Executions per second | Change | Edges | Queue entries | Crashes |
|---|---:|---:|---:|---:|---:|---:|
| JavaScript | 1 | 77.1 → 109.9 | 43% more | 14,924 → 14,919 | 9,635 → 10,508 | 19 → 17 |
| JavaScript | 2 | 74.8 → 104.0 | 39% more | 14,888 → 14,908 | 9,583 → 10,397 | 16 → 16 |
| Ruby | 1 | 141.4 → 186.1 | 32% more | 7,134 → 7,392 | 6,058 → 6,853 | 0 → 0 |
| Ruby | 2 | 188.4 → 230.9 | 23% more | 6,830 → 6,955 | 6,815 → 7,528 | 0 → 0 |

- The gain in executions per second is smaller than the gain of a fuzz call. Most of the time of an execution is in the target and AFL++.
- The Ruby speed changes from pair to pair, because the CPUs and their load change. In each pair, the flat tree is faster.
- The flat tree finds 8% to 13% more queue entries, and about the same number of edges. The JavaScript runs find almost all their edges in the first 15 minutes. Two pairs of 1 hour are too few to show a difference in edges or crashes.

## How to Measure

Build both versions with CMake and the default `RelWithDebInfo` build type (see [building-grammar-mutator.md](building-grammar-mutator.md)):

```bash
cmake -S . -B build-js \
  "-DGRAMMAR_FILE=$PWD/grammars/g4/javascript/JavaScriptLexer.g4;$PWD/grammars/g4/javascript/JavaScriptParser.g4" \
  -DG4_SUPPORT_DIR=$PWD/grammars/g4/javascript/Cpp
cmake --build build-js --parallel
cmake -S . -B build-rb -DGRAMMAR_FILE=$PWD/grammars/ruby.json
cmake --build build-rb --parallel
```

Make the JavaScript seeds and the Ruby seeds:

```bash
src/benchmark/get-jerryscript-seeds.sh jerry-seeds
build-rb/src/grammar_generator-ruby 300 1000 ruby-seeds ruby-trees 1
```

The Ruby campaign queue is the `queue` folder of a `ruby-custom` run (see [campaigns/README.md](campaigns/README.md)).
Run the benchmark program of each build:

```bash
benchmark-javascript run -e 5 -n 5000 -t 2000 jerry-seeds
benchmark-ruby run -e 5 -n 5000 -t 2000 ruby-seeds
benchmark-ruby run -s 1 -e 20 -n 700 -t 30 ruby-queue
benchmark-javascript digest -s 1 -n 300 -t 100 jerry-seeds
benchmark-ruby digest -s 1 -n 2000 -t 200 ruby-seeds
```

The time for each fuzz call is the mean of `us_per_output` over the stage records of the `run` mode, weighted by `steps` (see [benchmarks/README.md](benchmarks/README.md)).
For the tree files, parse the JavaScript seeds with the `grammar_parser-javascript` of each build:

```bash
grammar_parser-javascript -j 6 jerry-seeds trees
```

For each campaign pair, run one campaign of each build at the same time.
The JavaScript runs use CPUs 1 and 2, and the Ruby runs use CPUs 4 and 5: each pair of CPUs shares one L3 cache.
Set `NEW` to a commit with the flat tree, for example `v1.5.0`:

```bash
campaign/run-campaign.sh --seconds 3600 --runs js-custom,ruby-custom \
  --ref v1.4.0 --parallel 1,4 --out old-1 &
campaign/run-campaign.sh --seconds 3600 --runs js-custom,ruby-custom \
  --ref "$NEW" --parallel 2,5 --volume grammar-mutator-campaign-2 \
  --out new-1 &
wait
```

For the second pair, use `--parallel 2,5` for release 1.4.0 and `--parallel 1,4` for the flat tree.
Each campaign needs its own Docker volume, because only one campaign can use a volume at a time (see [campaigns/README.md](campaigns/README.md)).
