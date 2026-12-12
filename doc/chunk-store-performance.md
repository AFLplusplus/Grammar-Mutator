Performance of the Flat Chunk Store
===

This page compares the speed, the memory, and the outputs of the flat chunk store with the chunk store of release 1.5.0.
The flat chunk store is the store layout of the mutator since release 1.6.0 (see [chunk-store.md](chunk-store.md)).
The splicing mutation takes its subtrees from this store.
The figures also show release 1.4.0.

The flat chunk store gives the same outputs as release 1.5.0.
Each fuzz call takes 3% to 37% less time, and the store needs half the memory or less.
In the mean of two 1-hour campaign pairs, the heap of the fuzzer at the end is 10% to 35% less.

## What Changed

Release 1.5.0 already keeps each unique subtree once: equal subtrees share one copy, also inside larger subtrees.
But it keeps each node as three memory blocks: the node (72 bytes), its value, and its list of children.
A map finds a known subtree by its 64-bit hash, written as text of 16 characters.
The flat chunk store keeps the same subtrees in a smaller layout (see [Chunks](chunk-store.md#chunks)):

- **Flat records.** Each unique subtree is one chunk of 24 bytes, with the ids of the chunks of its children (4 bytes each).
- **A table of chunk ids.** Each slot of the hash table holds only a chunk id of 4 bytes.
- **A splice with no copy.** Release 1.5.0 copies the picked subtree into a tree for each splice try. The flat chunk store compares and writes the bytes of the chunk directly from the store.
- **A memory bound.** `CHUNK_STORE_MAX_MB` limits the memory of the store (see [Limits](chunk-store.md#limits)).

## Setup

The machine, the benchmark method, and the three sets of test cases are those of [flat-tree-performance.md](flat-tree-performance.md#setup).
Each benchmark command ran three times, in the order 1.5.0, flat chunk store; flat chunk store, 1.5.0; 1.5.0, flat chunk store.
The times and the peak memory of release 1.4.0 come from that page.
The flat tree of that page has the code of release 1.5.0.
Its fuzz call times and peak memory values are each within 1.5% of release 1.5.0 here.

## The Outputs Stay the Same

The `digest` mode gives the same two hashes as in [flat-tree-performance.md](flat-tree-performance.md#the-outputs-stay-the-same), for release 1.5.0 and for the flat chunk store.
So the flat chunk store makes the same test cases as release 1.5.0, in the same order.
While the store stays below `CHUNK_STORE_MAX_MB`, a campaign changes only through speed.

## Time for Each Fuzz Call

![Time for each fuzz call and for each splice](images/chunk-store-performance-time.svg)

The time is the mean over all stages.
Only the splicing stage reads the store, so it gains most:

| Stage | JavaScript seeds, 1.5.0 | JavaScript seeds, flat chunk store | Ruby campaign queue, 1.5.0 | Ruby campaign queue, flat chunk store |
|---|---:|---:|---:|---:|
| Rules | 12.4 µs | 12.6 µs | 0.46 µs | 0.43 µs |
| Random | 9.50 µs | 9.54 µs | 5.62 µs | 5.58 µs |
| Random recursive | 25.1 µs | 23.8 µs | 18.8 µs | 19.3 µs |
| Splicing | 12.1 µs | 6.14 µs | 43.1 µs | 17.9 µs |

The Ruby campaign queue has many large stored subtrees, so a splice with no copy gains most there.
The Ruby seeds have a small store, so their gain is small.
Against release 1.4.0, most of the gain in the figure comes from the flat tree of release 1.5.0.

## Memory

![Store memory and peak memory](images/chunk-store-performance-memory.svg)

The store memory is the growth of the heap in use while the store adds all trees of a set.
The trees are loaded before.
The adds are also faster.
For the JavaScript seed trees, they take 91 ms in place of 400 ms.
For the Ruby campaign queue, they take 196 ms in place of 989 ms.

For the JavaScript seeds, most of the peak memory is the ANTLR parse cache, so the store changes the peak less there.
For the Ruby seeds, the peak is 19.5 MiB with release 1.5.0 and 19.1 MiB with the flat chunk store.

## Fuzzing Campaigns

![Heap of the fuzzer at the end of the 1-hour campaigns](images/chunk-store-performance-campaigns.svg)

The heap is `heap_kb` of the [statistics file](statistics-file.md), the heap in use of `afl-fuzz`.
It includes the chunk store, the ANTLR parse cache, and the AFL++ test case cache.
It comes from the last line before `afl-fuzz` stops, not from the line at the stop, when part of the memory is free.

Each cell gives the result of release 1.5.0, then the result of the flat chunk store:

| Target | Pair | Executions per second | Change | Edges | Queue entries | Crashes | Heap |
|---|---:|---:|---:|---:|---:|---:|---:|
| JavaScript | 1 | 108.7 → 169.0 | 55% more | 14,943 → 14,981 | 10,440 → 11,806 | 25 → 36 | 1,297 → 847 MiB |
| Ruby | 1 | 188.0 → 216.0 | 15% more | 7,050 → 8,480 | 6,753 → 8,216 | 0 → 1 | 201 → 184 MiB |
| JavaScript | 2 | 123.6 → 102.6 | 17% less | 14,919 → 14,902 | 10,608 → 10,322 | 16 → 23 | 1,304 → 850 MiB |
| Ruby | 2 | 190.8 → 193.3 | 1% more | 6,785 → 6,650 | 6,367 → 6,719 | 0 → 0 | 209 → 186 MiB |

- The heap is the clear change. At the end of the JavaScript runs, it is 35% less in both pairs. At the end of the Ruby runs, it is 9% and 11% less.
- The executions per second change much from run to run. The run on CPU 2 was faster than the run on CPU 1 in 5 of 6 JavaScript pairs. These are the two pairs above and the four pairs of [Optional Donor Settings](#optional-donor-settings).
- The benchmark saves 0.002 to 0.006 ms of each fuzz call. One execution takes about 5 to 10 ms, so the saving is less than 0.2%, too small for a 1-hour campaign to show.
- Two pairs of 1 hour are too few to show a difference in edges or crashes.
- After 1 hour, the store held 444 MiB in each JavaScript run and 13 to 15 MiB in each Ruby run. The default bound is 1024 MiB, and the store added all queue entries in each run.
- The release 1.4.0 bars come from the release 1.4.0 runs of [flat-tree-performance.md](flat-tree-performance.md#fuzzing-campaigns), one day earlier, with the same seeds, AFL++, and CPUs. The flat tree runs there have the code of release 1.5.0. On the two days, the same code differs by up to 12% in the Ruby heap and 1.1% in the JavaScript heap. So only the JavaScript bars show a clear change: release 1.4.0 had 7% and 6% more heap than release 1.5.0.

## Optional Donor Settings

Two settings change the choice of a splice (see [Picking a Donor](chunk-store.md#picking-a-donor) and [Limits](chunk-store.md#limits)):

- `SPLICE_RARE_DONORS=1` prefers the subtrees that the queue entries share less.
- `SPLICE_MAX_NODES=30` keeps only subtrees of at most 30 nodes in the store (Nautilus uses 30).

For each setting, two pairs of 1-hour campaigns ran the default and the setting at the same time, and the second pair swapped the CPUs.
Each cell gives the result of the default, then the result of the setting:

| Setting | Pair | JavaScript edges | Ruby edges | JavaScript queue entries | Ruby queue entries |
|---|---:|---:|---:|---:|---:|
| `SPLICE_RARE_DONORS=1` | 1 | 14,909 → 14,940 | 6,494 → 6,892 | 10,282 → 11,046 | 5,891 → 6,034 |
| `SPLICE_RARE_DONORS=1` | 2 | 14,982 → 14,932 | 7,106 → 6,914 | 11,507 → 10,784 | 6,980 → 5,500 |
| `SPLICE_MAX_NODES=30` | 1 | 14,916 → 14,936 | 8,597 → 8,695 | 10,575 → 10,481 | 7,886 → 8,143 |
| `SPLICE_MAX_NODES=30` | 2 | 14,914 → 14,914 | 7,306 → 6,586 | 10,189 → 10,187 | 6,758 → 5,711 |

Each setting gave more edges in both targets in the first pair, and the same number or fewer in the second pair.
The spread between runs is large: the default alone reached 6,494 to 8,597 Ruby edges in the four pairs.
The executions per second of the two runs of one pair also differ by up to 1.8 times.
So 1-hour campaigns show no clear gain, and both settings are off by default.
These campaigns ran on earlier commits of the flat chunk store.
The later commits change only the memory of the hash table, not the outputs.

## How to Measure

Build release 1.5.0 and the flat chunk store.
Make the seeds.
Run the benchmark program as in [flat-tree-performance.md](flat-tree-performance.md#how-to-measure).

[store-heap.c](chunk-store-performance/store-heap.c) loads all trees of a set, and then adds them to an empty store five times.
It prints the heap growth and the median time of the adds.
It ran two times for release 1.5.0 and the flat chunk store, once in each order.
The add times above are the mean of the two medians.
Build it in each checkout, with the `include` folder and the libraries of that checkout:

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

In the checkouts of releases 1.4.0 and 1.5.0, add `-DNO_STORE_COUNTS` to both `cc` commands, because they have no store counts.
Keep `SRC` as the path of `store-heap.c` in the checkout of the flat chunk store.
Release 1.4.0 cannot read the compact tree files of release 1.5.0 (see [Format 1](flat-tree.md#format-1)).
So make its JavaScript seed trees with the `grammar_parser-javascript` of release 1.4.0.

For the campaigns, run one campaign of each build at the same time, on the CPUs of [flat-tree-performance.md](flat-tree-performance.md#how-to-measure).
In pair 1, the flat chunk store also ran `js-status` on CPU 0 (see [harness-status.md](harness-status.md)).
Run both commands in the checkout of the flat chunk store.
The `run-campaign.sh` of release 1.5.0 has no `js-status` run.
Set `NEW` to a commit with the flat chunk store, for example `v1.6.0`:

```bash
campaign/run-campaign.sh --seconds 3600 --runs js-custom,ruby-custom \
  --ref v1.5.0 --parallel 1,4 --out old-1 &
campaign/run-campaign.sh --seconds 3600 \
  --runs js-custom,js-status,ruby-custom --ref "$NEW" --parallel 2,0,5 \
  --volume grammar-mutator-campaign-2 --out new-1 &
wait
```

For the second pair, use `--parallel 2,5` for release 1.5.0, and `--runs js-custom,ruby-custom --parallel 1,4` for the flat chunk store.
For the donor settings, add `--env SPLICE_RARE_DONORS=1` or `--env SPLICE_MAX_NODES=30` to one of two campaigns of the same commit.
