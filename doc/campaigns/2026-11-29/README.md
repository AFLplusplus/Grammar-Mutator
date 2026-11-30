# Smoke campaign 2026-11-29

## What it measured

This is the first smoke campaign. It measures the mutator of release 1.3.0
with the committed seed sets and the AFL++ defaults. It is the baseline for
later changes.

The mutator is commit `b7fd745` of the branch that added the campaign. The
library code of this commit is the same as tag `v1.3.0`: the commit changes
only `campaign/`, `doc/`, `tests/`, and `.github/`.

## Commands

```bash
campaign/run-campaign.sh
```

The command uses the default options: the four runs, 14,400 s each, and
`--ref HEAD`. The campaign started at 04:13 UTC and stopped at 20:29 UTC.

## Notes

- All four runs ran for the full time and stopped with exit code 0. The Mac
  did not go to sleep: the power log has no sleep event in the campaign
  time.
- The mixed runs also have the deterministic stage of AFL++ (`flip`,
  `arith`, and `int`). The stage is on by default at the pinned AFL++
  commit.
- For each queue entry, AFL++ does the number of custom mutations that the
  mutator gives. The performance score of the entry does not change this
  number. The number is the rules mutations (no limit by default), plus
  1,000 random, 1,000 random recursive, and 1,000 splicing mutations. So a
  slow entry can use a large part of a run:
  - `ruby-custom`: from 10,669 s to the end (about 62 minutes), AFL++ stayed
    on queue entry 6202. It ran the target 9,184 times in this time, about
    2.5 times per second. One run of mruby on this entry takes about 775 ms
    (`permutation` on a large array), and the mutants keep the slow part.
    This gives the low executions per second of the run and no new edge in
    its last hour.
  - `js-custom` and `js-mixed`: AFL++ fuzzed only 21 and 27 queue entries
    to the end in 4 hours (`corpus_count` minus `pending_total` in
    `fuzzer_stats`), at about 71 executions per second. A large JavaScript
    tree gives many rules mutations. The seeds give most of the coverage:
    14,704 edges 1 minute after the start, and 14,823 edges at 4 hours.
  - The campaigns 2026-11-29-2 and 2026-11-29-3 test lower counts.
- Each setup has one run. Do not read the difference between a custom run
  and a mixed run as a result about the two modes. The stall of
  `ruby-custom` changes its last hour.
- The mutator parses only the queue entries that have no tree. These are
  the seeds without a tree file, the entries that the custom trim stage
  (`ptrim`) found, and in the mixed runs, the entries of the AFL++ stages.
  For example, `js-custom` has 102 + 411 = 513 parses, and `ruby-custom`
  has 100 + 205 = 305. No window of the growth table has 1,000 parses, so
  this campaign gives no growth value to compare with the `cache` mode
  result.
- Failed parses:
  - JavaScript: the first 102 parses failed. They are the 102 seeds that
    `grammar_parser-javascript` also could not parse (5,574 seeds, 5,472
    tree files). The custom mutator does not mutate these seeds.
  - `ruby-mixed`: 2,095 of 4,376 parses failed. Many entries of the AFL++
    stages are not valid UTF-8, and the JSON grammar shim gives no tree for
    such input. The custom mutator does not mutate these entries. The
    AFL++ stages still fuzz them.
- The heap of the JavaScript runs is about 1.26 GB at the second line of
  `grammar_mutator_stats`, 5 minutes after the start. At that time, the
  mutator has read the 5,472 seed trees and done only 102 parses. In the
  4 hours after that, the heap grows by about 95 MB (`js-custom`) and
  182 MB (`js-mixed`). The heap of the Ruby runs stays below 220 MB.
- The runs saved 22 crash files: 2 in `js-custom`, 15 in `ruby-custom`, and
  5 in `ruby-mixed`. Each file gives SIGSEGV again when the target runs it
  outside AFL++. The campaign does not remove duplicates or find the cause
  of a crash. The crash files stay in the Docker volume, in
  `runs/20261129T041406Z/<run>/default/crashes/`.

<!-- report.py: start of the generated part -->

## Platform

```
date: 2026-11-29
system: Ubuntu 24.04.5 LTS
kernel: Linux 7.0.14-linuxkit
machine: aarch64
cpu: unknown
cores: unknown physical, 10 logical
memory: 15.6 GiB
cc: cc (Ubuntu 13.3.0-6ubuntu2~24.04.1) 13.3.0
c++: c++ (Ubuntu 13.3.0-6ubuntu2~24.04.1) 13.3.0
cmake: cmake version 3.28.3
host_system: macOS 26.6.2
host_cpu: Apple M4
docker_cpus: 10
docker_memory: 16745824256
```

## Versions

```
mutator_ref: HEAD
mutator_commit: b7fd745d9788cef691fa85a9eed20572a05dc18c
working_tree: clean
base_image: ubuntu:24.04@sha256:562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b
afl_commit: 2b0c164f7a3dc7d3c9d140ebad9051918bec06ef
jerryscript: Version: 3.0.0
mruby: mruby 4.0.0 (2026-04-20)
clang: Ubuntu clang version 18.1.3 (1ubuntu1)
package_clang-18: 1:18.1.3-1ubuntu1
package_gcc-13: 13.3.0-6ubuntu2~24.04.1
package_libc6: 2.39-0ubuntu8.12
package_llvm-18: 1:18.1.3-1ubuntu1
image_id: sha256:77f1f00c004a9397c2b3ec79560a31c8355685fa15b3f16f6fba090ca392e564
command: campaign/run-campaign.sh --seconds 14400 --runs js-custom,js-mixed,ruby-custom,ruby-mixed --ref HEAD
seeds_javascript_sha256: 3a270b2d5c66efa8706364e5cf4c013507eba195ee0ea1cbc4764c6353871702
seeds_ruby_sha256: 8a13118a9a8c7724fb58e855ad6505dc3415a7496cb3fcffc37eff4458c91ea3
shims_sha256: 49f0fa49f5f299c2b39d265ba3e9b53b58e50095071ffbd0e1cb113e58fabd00
seed_sets: committed
```

## Runs

| Run | Start (UTC) | Planned | Run time | Seeds | Seed trees | Executions | Executions/s | Edges | Map coverage | Corpus | Crashes | Hangs | Stability | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| js-custom | 2026-11-29T04:19:10Z | 4:00:00 | 4:00:00 | 5,574 | 5,472 | 1,020,359 | 70.9 | 14,823 | 80.26% | 7,304 | 2 | 147 | 93.04% |  |
| js-mixed | 2026-11-29T08:24:18Z | 4:00:00 | 4:00:00 | 5,574 | 5,472 | 1,016,847 | 70.6 | 14,861 | 80.46% | 7,491 | 0 | 203 | 92.91% |  |
| ruby-custom | 2026-11-29T12:29:27Z | 4:00:00 | 4:00:01 | 100 | 0 | 7,206,173 | 500.4 | 7,958 | 23.70% | 8,232 | 15 | 319 | 96.33% |  |
| ruby-mixed | 2026-11-29T16:29:29Z | 4:00:00 | 4:00:00 | 100 | 0 | 14,132,678 | 981.4 | 13,293 | 39.59% | 12,140 | 5 | 293 | 99.99% |  |

## Coverage over time

The edges that AFL++ found at each time of the run.

| Run | 15 min | 1 h | 2 h | 4 h |
|---|---|---|---|---|
| js-custom | 14,784 | 14,796 | 14,814 | 14,823 |
| js-mixed | 14,813 | 14,838 | 14,848 | 14,861 |
| ruby-custom | 5,795 | 7,019 | 7,510 | 7,958 |
| ruby-mixed | 8,000 | 10,307 | 11,712 | 13,293 |

## Finds by stage

The queue entries of each run by the stage that found them (the `op:` part of
the file name). `seed` is an initial seed.

| Label | js-custom | js-mixed | ruby-custom | ruby-mixed |
|---|---|---|---|---|
| seed | 5,574 | 5,574 | 100 | 100 |
| arith8 | 0 | 0 | 0 | 5 |
| flip1 | 0 | 0 | 0 | 1 |
| flip2 | 0 | 0 | 0 | 3 |
| flip4 | 0 | 0 | 0 | 1 |
| frameshift | 0 | 20 | 0 | 312 |
| gm-random | 21 | 26 | 339 | 328 |
| gm-recursive | 286 | 293 | 2,493 | 3,050 |
| gm-rules | 660 | 666 | 1,675 | 1,678 |
| gm-splice | 352 | 429 | 3,420 | 2,738 |
| havoc | 0 | 22 | 0 | 3,702 |
| int8 | 0 | 0 | 0 | 1 |
| ptrim | 411 | 459 | 205 | 210 |
| quick | 0 | 2 | 0 | 11 |

## Parse cache

The first and the last line of `grammar_mutator_stats`:

| Run | Line | Time (UTC) | Parses | Failed | Limit | Parser states | Lexer states | Heap |
|---|---|---|---|---|---|---|---|---|
| js-custom | first | 2026-11-29 04:19:10 | 0 | 0 | 0 | 0 | 0 | 151,535 KB |
| js-custom | last | 2026-11-29 08:24:14 | 513 | 138 | 0 | 7,219 | 318 | 1,355,944 KB |
| js-mixed | first | 2026-11-29 08:24:18 | 0 | 0 | 0 | 0 | 0 | 151,535 KB |
| js-mixed | last | 2026-11-29 12:29:23 | 608 | 177 | 0 | 8,302 | 323 | 1,442,691 KB |
| ruby-custom | first | 2026-11-29 12:29:27 | 0 | 0 | 0 | 0 | 0 | 151,695 KB |
| ruby-custom | last | 2026-11-29 16:29:28 | 305 | 0 | 0 | 25 | 1,329 | 172,548 KB |
| ruby-mixed | first | 2026-11-29 16:29:29 | 0 | 0 | 0 | 0 | 0 | 151,695 KB |
| ruby-mixed | last | 2026-11-29 20:29:29 | 4,376 | 2,095 | 0 | 25 | 1,790 | 190,533 KB |

The growth over the second half of the run time, next to the `cache` mode
result in `doc/benchmarks/2026-11-27-2/`:

| Run | Parses in window | Parser states per 10,000 parses | Heap growth per 10,000 parses | Cache mode: parser states | Cache mode: heap |
|---|---|---|---|---|---|
| js-custom | 0 | n/a | n/a | 1,340 | 70,588 KB |
| js-mixed | 52 | n/a | n/a | 1,340 | 70,588 KB |
| ruby-custom | 61 | n/a | n/a | 0 | 50 KB |
| ruby-mixed | 863 | n/a | n/a | 0 | 50 KB |

## Note

n/a means that the value is not known: the file or the line is missing, the run did not reach the time, the mutator gave -1, or the window has fewer than 1,000 parses. The heap is the heap of the whole `afl-fuzz` process. It includes the chunk store and the AFL++ test case cache, and it comes from glibc on Linux. The window of the growth values is the second half of the run time. "bad <file>" means that the file has a line that the script cannot read, so the report shows the file as missing. "mutator commit" names a run of another commit than versions.txt. Compare results only at the same versions, seeds, and platform.

<!-- report.py: end of the generated part -->
