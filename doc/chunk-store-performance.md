Performance of the Flat Chunk Store
===

This document compares the chunk store after release 1.5.0 with the chunk
store of release 1.5.0. The splicing mutation takes its subtrees from this
store. The document gives the results and the commands that make them. The
figures also show release 1.4.0.

The flat chunk store gives the same outputs as release 1.5.0. Each fuzz call
takes 3% to 37% less time, and each splice is 1.7 to 2.4 times faster. The
store needs half the memory or less. After a 1-hour campaign, the heap of
the fuzzer is 10% to 35% less:

| Measure | Release 1.5.0 | Flat chunk store | Change |
|---|---:|---:|---:|
| Time for each fuzz call, JavaScript seeds | 14.5 µs | 12.5 µs | 14% less |
| Time for each fuzz call, Ruby campaign queue | 17.3 µs | 10.9 µs | 37% less |
| Time for each splice, JavaScript seeds | 12.1 µs | 6.14 µs | 2.0× faster |
| Time for each splice, Ruby campaign queue | 43.1 µs | 17.9 µs | 2.4× faster |
| Store memory, JavaScript seed trees | 71.6 MiB | 30.1 MiB | 58% less |
| Store memory, Ruby campaign queue | 27.6 MiB | 13.7 MiB | 50% less |
| Peak memory, Ruby campaign queue | 55.6 MiB | 37.0 MiB | 33% less |
| Heap after a 1-hour JavaScript campaign (mean of two pairs) | 1,300 MiB | 849 MiB | 35% less |
| Heap after a 1-hour Ruby campaign (mean of two pairs) | 205 MiB | 185 MiB | 10% less |

## What Changed

In release 1.5.0, the store already keeps each unique subtree once. Equal
subtrees share one copy, also as parts of larger subtrees. But each node is a
memory block of 72 bytes, and its value and its list of children are two more
blocks. A map finds a known subtree by its 64-bit hash, written as text of 16
characters. Each splice try copies the picked subtree into a tree. The flat
chunk store keeps the same subtrees in a smaller layout:

- **Flat records.** Each unique subtree is one record of 24 bytes, a chunk.
  A chunk with children holds the ids of the chunks of its children (4 bytes
  for each child). As in release 1.5.0, equal subtrees share one chunk. All
  leaf values are in one buffer.
- **A table of chunk ids.** A hash table finds a known subtree by its 64-bit
  hash. Each slot holds only a chunk id (4 bytes). The hash of each chunk is
  in an array next to the chunks. The table is at most three quarters full.
- **A splice with no copy.** A splice compares and writes the bytes of the
  picked chunk directly from the store. The mutator builds the tree of an
  output only if AFL++ keeps the output.
- **A memory bound.** `CHUNK_STORE_MAX_MB` (default 1024) limits the memory
  of the store. The store does not add a queue entry that could go above the
  bound. Three columns of the statistics file show the size of the store and
  the entries that it did not add.
- **Edit lists.** An edit is a list of up to 8 replacements that do not
  overlap. All stages make one replacement, as before, so this changes no
  output.
- **Two optional donor settings.** `SPLICE_RARE_DONORS` and
  `SPLICE_MAX_NODES` change the choice of a splice. Both are off by default.
  See [Optional Donor Settings](#optional-donor-settings).

[chunk-store.md](chunk-store.md) explains the flat chunk store and the two
donor settings.

## The Outputs Stay the Same

The `digest` mode of the benchmark program runs every mutation stage on
every seed and hashes all outputs. Both builds give the same hash:

| Seeds | Outputs | Release 1.5.0 | Flat chunk store |
|---|---:|---|---|
| Ruby seeds | 4,404,981 | `91b691ba91505e46` | `91b691ba91505e46` |
| JavaScript seeds | 2,379,180 | `3debab57a4eb00fe` | `3debab57a4eb00fe` |

So, with the same random seed, the flat chunk store makes the same test cases
as release 1.5.0, in the same order. While the store stays below
`CHUNK_STORE_MAX_MB`, a campaign changes only through speed.

## Time for Each Fuzz Call

![Time for each fuzz call and for each splice](images/chunk-store-performance-time.svg)

| Seeds | Stored subtrees | Calls | Release 1.5.0 | Flat chunk store | Change |
|---|---:|---:|---:|---:|---:|
| JavaScript seeds (1,013 trees) | 363,766 | 84,848 | 14.5 µs | 12.5 µs | 14% less |
| Ruby campaign queue (6,619 entries) | 134,847 | 54,025 | 17.3 µs | 10.9 µs | 37% less |
| Ruby seeds (300 seeds) | 2,302 | 79,725 | 1.73 µs | 1.68 µs | 3% less |

The time is the mean time for each fuzz call over all stages. The figure
also shows release 1.4.0, with the times of
[flat-tree-performance.md](flat-tree-performance.md). The flat tree of that
document has the same code as release 1.5.0. For each time and peak memory
in the first two figures, it gives a result within 1.5% of release 1.5.0
here.

Compared with release 1.4.0, the flat chunk store makes each fuzz call 8.8 to
244 times faster. For the JavaScript seeds and the Ruby campaign queue, it
makes each splice 35 to 463 times faster. Most of this gain comes from the
flat tree of release 1.5.0.

Only the splicing stage reads the store, so it gains most:

| Stage | JavaScript seeds, 1.5.0 | JavaScript seeds, flat chunk store | Ruby campaign queue, 1.5.0 | Ruby campaign queue, flat chunk store |
|---|---:|---:|---:|---:|
| Rules | 12.4 µs | 12.6 µs | 0.46 µs | 0.43 µs |
| Random | 9.50 µs | 9.54 µs | 5.62 µs | 5.58 µs |
| Random recursive | 25.1 µs | 23.8 µs | 18.8 µs | 19.3 µs |
| Splicing | 12.1 µs | 6.14 µs | 43.1 µs | 17.9 µs |

The Ruby campaign queue has many large stored subtrees. In release 1.5.0, a
splice try copies the picked subtree into flat records before it compares the
text. The flat chunk store compares the text in the store, with no copy. The
Ruby seeds have a small store, so their gain is small.

The time for each output grows much more slowly than the tree. For the picked
JavaScript seeds:

| Picked seed | Nodes | Bytes | Release 1.5.0 | Flat chunk store |
|---|---:|---:|---:|---:|
| `regression-test-issue-1821.js` | 20 | 635 | 14.5 µs | 7.34 µs |
| `regression-test-issue-3880.js` | 265 | 767 | 7.51 µs | 5.95 µs |
| `regression-test-issue-739.js` | 632 | 985 | 7.67 µs | 6.92 µs |
| `try-pattern.js` | 1,992 | 2,077 | 8.53 µs | 7.60 µs |
| `test_suite_11.js` | 122,616 | 78,546 | 32.4 µs | 30.3 µs |

From 20 to 122,616 nodes, the time of the flat chunk store grows about 4
times. Release 1.5.0 has this property too, because it already uses the flat
tree (see [flat-tree-performance.md](flat-tree-performance.md)).

## Memory

![Store memory and peak memory](images/chunk-store-performance-memory.svg)

| Measure | Release 1.5.0 | Flat chunk store | Change |
|---|---:|---:|---:|
| Store memory, JavaScript seed trees (363,766 unique subtrees) | 71.6 MiB | 30.1 MiB | 58% less |
| Store memory, Ruby campaign queue (134,847 unique subtrees) | 27.6 MiB | 13.7 MiB | 50% less |
| Peak memory, JavaScript seeds | 816 MiB | 763 MiB | 7% less |
| Peak memory, Ruby campaign queue | 55.6 MiB | 37.0 MiB | 33% less |
| Peak memory, Ruby seeds | 19.5 MiB | 19.1 MiB | 2% less |

The store memory is the growth of the heap in use while the store adds all
trees of the set. The trees are loaded before. The adds are also faster. For
the JavaScript seed trees, they take 91 ms in place of 400 ms. For the Ruby
campaign queue, they take 196 ms in place of 989 ms.

For the JavaScript seeds, most of the peak memory is the ANTLR parse cache,
so the store changes the peak less there.

The figure also shows release 1.4.0. Its peak memory comes from
[flat-tree-performance.md](flat-tree-performance.md). Its store memory comes
from the same program as for the other two versions. It is 83.1 MiB for the
JavaScript seed trees and 31.7 MiB for the Ruby campaign queue.

## Fuzzing Campaigns

![Heap of the fuzzer at the end of the 1-hour campaigns](images/chunk-store-performance-campaigns.svg)

Each cell gives the result of release 1.5.0, then the result of the flat
chunk store. The heap is the heap of the `afl-fuzz` process at the end of
the run. It includes the chunk store, the ANTLR parse cache, and the AFL++
test case cache. It comes from the last line of the statistics file before
`afl-fuzz` stops (the mutator writes one line each minute). The report of
`run-campaign.sh` shows the line that the mutator writes when `afl-fuzz`
stops. At that time, part of the memory is free already.

| Target | Pair | Executions per second | Change | Edges | Queue entries | Crashes | Heap |
|---|---:|---:|---:|---:|---:|---:|---:|
| JavaScript | 1 | 108.7 → 169.0 | 55% more | 14,943 → 14,981 | 10,440 → 11,806 | 25 → 36 | 1,297 → 847 MiB |
| Ruby | 1 | 188.0 → 216.0 | 15% more | 7,050 → 8,480 | 6,753 → 8,216 | 0 → 1 | 201 → 184 MiB |
| JavaScript | 2 | 123.6 → 102.6 | 17% less | 14,919 → 14,902 | 10,608 → 10,322 | 16 → 23 | 1,304 → 850 MiB |
| Ruby | 2 | 190.8 → 193.3 | 1% more | 6,785 → 6,650 | 6,367 → 6,719 | 0 → 0 | 209 → 186 MiB |

In each pair, the two builds ran at the same time, and the two runs of one
target used CPUs with the same L3 cache.

The heap is the clear change. At the end of the JavaScript runs, the heap
was 35% less in both pairs. At the end of the Ruby runs, it was 9% and 11%
less.

The executions per second change much from run to run. For JavaScript, the
flat chunk store gave 55% more in pair 1 and 17% less in pair 2. The run on
CPU 2 was faster than the run on CPU 1 in 5 of 6 JavaScript pairs. These are
the two pairs above and the four pairs of
[Optional Donor Settings](#optional-donor-settings). In the benchmark, the
flat chunk store saves 0.002 to 0.006 ms of each fuzz call (see
[Time for Each Fuzz Call](#time-for-each-fuzz-call)). One execution takes
about 5 to 10 ms, so the saving is less than 0.2% of it. A 1-hour campaign
cannot show a change this small. The benchmark program measures the speed of
the mutator better.

The edges, the queue entries, and the crashes also change from run to run.
Two pairs of 1 hour are too few to show a difference in edges or crashes.

The figure also shows release 1.4.0. These are the runs of release 1.4.0 in
[flat-tree-performance.md](flat-tree-performance.md#fuzzing-campaigns). They
ran one day earlier, with the same seeds, the same AFL++, and the same CPUs
as release 1.5.0 in the same pair. At the end of these runs, the heap was
1,392 and 1,388 MiB for JavaScript, and 209 and 205 MiB for Ruby.

The flat tree of that document has the code of release 1.5.0. On the same
CPUs, the heap of its runs and the heap of release 1.5.0 here differ by up
to 12% for Ruby. For JavaScript, they differ by up to 1.1%. So the Ruby bars
of release 1.4.0 show no clear change. For JavaScript, the heap of release
1.4.0 was 7% and 6% more than the heap of release 1.5.0.

After 1 hour, the store of the JavaScript run held 4,427,991 subtrees in
444 MiB in pair 1. In pair 2, it held 4,334,738 subtrees in 444 MiB. The
store of the Ruby run held 132,123 subtrees in 13 MiB in pair 1, and 158,113
subtrees in 15 MiB in pair 2. The bound `CHUNK_STORE_MAX_MB` is 1024 MiB by
default. The store added all queue entries in each run.

In pair 1, the flat chunk store also ran `js-status`, with the sample
harness as the target. It ran on a third CPU of the same L3 cache, at 96.0
executions per second. Of 287,310 runs of fuzz outputs, 27.2% ran with no
error, 47.4% had a syntax error, and 25.0% stopped at an error. The other
0.4% gave no report. See [harness-status.md](harness-status.md).

## Optional Donor Settings

A splice picks a stored subtree of the same node type, with equal chances
for all unique subtrees of that type. Two settings change this choice:

- `SPLICE_RARE_DONORS=1` prefers the subtrees that the queue entries share
  less. The weight of a subtree is about 1/n, where n counts the places in new
  queue entries where the store met the subtree.
- `SPLICE_MAX_NODES=N` keeps only subtrees of at most N nodes in the store
  (Nautilus uses 30).

For each setting, two pairs of 1-hour campaigns ran the default and the
setting at the same time. The second pair swapped the CPUs. Each cell gives
the result of the default, then the result of the setting:

| Setting | Pair | JavaScript edges | Ruby edges | JavaScript queue entries | Ruby queue entries |
|---|---:|---:|---:|---:|---:|
| `SPLICE_RARE_DONORS=1` | 1 | 14,909 → 14,940 | 6,494 → 6,892 | 10,282 → 11,046 | 5,891 → 6,034 |
| `SPLICE_RARE_DONORS=1` | 2 | 14,982 → 14,932 | 7,106 → 6,914 | 11,507 → 10,784 | 6,980 → 5,500 |
| `SPLICE_MAX_NODES=30` | 1 | 14,916 → 14,936 | 8,597 → 8,695 | 10,575 → 10,481 | 7,886 → 8,143 |
| `SPLICE_MAX_NODES=30` | 2 | 14,914 → 14,914 | 7,306 → 6,586 | 10,189 → 10,187 | 6,758 → 5,711 |

In the first pair, each setting gave more edges in both targets. In the
second pair, each setting gave the same number of edges or fewer. The spread
between runs is large: the default alone reached 6,494 to 8,597 Ruby edges
in the four pairs. The executions per second of the two runs of one pair also
differ by up to 1.8 times. So 1-hour campaigns show no clear gain, and both
settings are off by default. The donor campaigns ran on earlier commits of the
flat chunk store. The later commits change only the memory of the hash table,
not the outputs.

## How to Measure

The results come from one machine: an AMD Ryzen 5 3600X (6 cores, 12
threads) with 78.5 GiB of memory, Ubuntu 24.04.5, and GCC 13.3. Each
benchmark command ran on one CPU (`taskset -c 0`) while the machine had no
other load. Each benchmark command ran three times, in the order 1.5.0, flat
chunk store; flat chunk store, 1.5.0; 1.5.0, flat chunk store. The tables
give the median of the three runs. GNU `time -v` gave the peak memory (the
maximum resident set size). The times and the peak memory of release 1.4.0
come from [flat-tree-performance.md](flat-tree-performance.md). That document
used the same machine and the same benchmark commands.

Build release 1.5.0 and the flat chunk store. Make the seeds. Run the
benchmark program as in
[flat-tree-performance.md](flat-tree-performance.md#how-to-measure). The
Ruby campaign queue is the same queue of 6,619 entries. The time for each
output of a picked seed is the mean of `us_per_output` over the stages of
that seed, weighted by `steps`.

For the store memory and the time of the adds,
[store-heap.c](chunk-store-performance/store-heap.c) loads all trees of a set
first. Then it adds them to an empty store five times. It prints the heap
growth and the median time. It ran two times for each version, in the order
1.5.0, flat chunk store, and then in the other order. The heap was the same in
both runs. The times above are the mean of the two medians. For release
1.4.0, the program ran two times on 2026-12-06, after the other runs. Its
heap was also the same in both runs.

Build the program in each checkout, with the `include` folder and the
libraries of that checkout. The JavaScript seed trees come from
`grammar_parser-javascript`:

```bash
build-js/src/grammar_parser-javascript -j 6 jerry-seeds js-trees
SRC=$PWD/doc/chunk-store-performance/store-heap.c
cc -O2 -I include -o store-heap-javascript "$SRC" \
  build-js/src/libgrammarmutator-javascript.so -Wl,-rpath,$PWD/build-js/src
cc -O2 -I include -o store-heap-ruby "$SRC" \
  build-rb/src/libgrammarmutator-ruby.so -Wl,-rpath,$PWD/build-rb/src
./store-heap-javascript tree 5 js-trees/*
./store-heap-ruby text 5 ruby-queue/id*
```

Releases 1.4.0 and 1.5.0 have no store counts. In their checkouts, add
`-DNO_STORE_COUNTS` to both `cc` commands. Keep `SRC` as the path of
`store-heap.c` in the checkout of the flat chunk store. Release 1.4.0 cannot
read the compact tree files of release 1.5.0 (see
[What Changed](flat-tree-performance.md#what-changed) in
flat-tree-performance.md). So make its JavaScript seed trees with the
`grammar_parser-javascript` of release 1.4.0.

For the campaigns, `campaign/run-campaign.sh` ran two campaigns at the same
time: one of release 1.5.0 and one of the flat chunk store. Each campaign
did the `js-custom` and `ruby-custom` runs for 1 hour. The two JavaScript
runs used CPUs 1 and 2, which share one L3 cache. The two Ruby runs used
CPUs 4 and 5, which share the other L3 cache. In pair 1, the flat chunk
store also ran `js-status` on CPU 0. The second pair swapped the CPUs of the
two builds. Run both commands in the checkout of the flat chunk store,
because the `run-campaign.sh` of release 1.5.0 has no `js-status` run. Set
`NEW` to a commit with the flat chunk store:

```bash
campaign/run-campaign.sh --seconds 3600 --runs js-custom,ruby-custom \
  --ref v1.5.0 --parallel 1,4 --out old-1 &
campaign/run-campaign.sh --seconds 3600 \
  --runs js-custom,js-status,ruby-custom --ref "$NEW" --parallel 2,0,5 \
  --volume grammar-mutator-campaign-2 --out new-1 &
wait
```

For the second pair, use `--parallel 2,5` for release 1.5.0, and
`--runs js-custom,ruby-custom --parallel 1,4` for the flat chunk store. For
the donor settings, add `--env SPLICE_RARE_DONORS=1` or
`--env SPLICE_MAX_NODES=30` to one campaign of the same commit. Each
campaign needs its own Docker volume, because only one campaign can use a
volume at a time. See [campaigns/README.md](campaigns/README.md).
