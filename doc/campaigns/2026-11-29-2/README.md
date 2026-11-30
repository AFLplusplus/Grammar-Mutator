# Smoke campaign 2026-11-29-2

## What it measured

This campaign checks if fewer custom mutations for each queue entry help
the custom runs. It is the same as the baseline
[2026-11-29](../2026-11-29/README.md), with the same mutator commit, seed
sets, image, and machine. Only these settings are different:

| Setting | Baseline | This campaign |
|---|---|---|
| `RULES_MUTATION_STEPS` | no limit | 100 |
| `RANDOM_MUTATION_STEPS` | 1,000 | 100 |
| `RANDOM_RECURSIVE_MUTATION_STEPS` | 1,000 | 100 |
| `SPLICING_MUTATION_STEPS` | 1,000 | 100 |

AFL++ does the number of custom mutations that the mutator gives for each
queue entry (see the notes of the baseline). So each entry gets at most 400
custom mutations here. `TRIMMING_STEPS` has no limit, as in the baseline.

The campaign has only `js-custom` and `ruby-custom`, for 1 hour each. The
comparison is with the first hour of the same runs of the baseline.

## Commands

```bash
campaign/run-campaign.sh --ref b7fd745 --seconds 3600 --runs js-custom,ruby-custom \
  --env RULES_MUTATION_STEPS=100 --env RANDOM_MUTATION_STEPS=100 \
  --env RANDOM_RECURSIVE_MUTATION_STEPS=100 --env SPLICING_MUTATION_STEPS=100
```

The campaign started at 21:04 UTC and stopped at 23:14 UTC.

## Notes

- Both runs ran for the full time and stopped with exit code 0.
- The values at 15 minutes and 1 hour, from `plot_data`. "Fuzzed" is the
  queue entries that AFL++ fuzzed to the end (`corpus_count` minus
  `pending_total`). "New" is the queue entries that are not seeds.

  | Run | Campaign | Edges at 15 min | Edges at 1 h | Fuzzed | New | Executions/s | Crashes | Hangs |
  |---|---|---|---|---|---|---|---|---|
  | `js-custom` | baseline | 14,784 | 14,796 | 20 | 1,564 | 123.1 | 1 | 124 |
  | `js-custom` | this | 14,707 | 14,711 | 22 | 909 | 50.3 | 0 | 45 |
  | `ruby-custom` | baseline | 5,795 | 7,019 | 632 | 5,286 | 1,002.2 | 1 | 162 |
  | `ruby-custom` | this | 5,874 | 6,819 | 1,274 | 6,795 | 204.3 | 0 | 134 |

- Each setup has one run. A small difference can be noise.
- `js-custom`: the lower counts did not help. AFL++ fuzzed 22 entries,
  nearly the same as the 20 of the baseline. But it ran the target only
  181,161 times, against 442,990. This is about 8,200 runs for each fuzzed
  entry, and at most 400 of them are custom mutations. So most of the time
  of an entry goes to other work. The custom trim stage has no limit, and
  a JavaScript seed tree has thousands of nodes. Campaign
  [2026-11-29-3](../2026-11-29-3/README.md) also limits the trim stage.
- `ruby-custom`: AFL++ fuzzed twice as many entries and kept more new
  entries. But it found fewer edges at 1 hour. The edges were higher at
  15 minutes and lower from 30 minutes (6,276 against 6,399).
  - The executions per second were lower in each 15-minute window: 361,
    182, 86, and 190, against 1,386, 968, 618, and 1,038.
  - 1,013 runs timed out (`total_tmout` in `fuzzer_stats`). At 1 s each,
    this is about 28% of the run time. The baseline value at 1 hour is not
    known: `fuzzer_stats` gives only the value at the end.
  - With at most 400 custom mutations, the fixed work of each entry, for
    example the trim stage, is a larger part of the time. This is a
    probable cause. The campaign does not measure each part.
  - The queue went deeper: `max_depth` is 27, against 7 after 4 hours in
    the baseline.
- The heap of `js-custom` is 2.21 GB at the end, against 1.36 GB after
  4 hours in the baseline. The ANTLR parser states grew to 22,021, against
  7,219. See the notes of 2026-11-29-3.
- No run saved a crash file.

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
mutator_ref: b7fd745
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
image_id: sha256:7330a329a4d0ba034ae31923d3a35f2af4989cbe0043d83a8a166baed608e756
command: campaign/run-campaign.sh --seconds 3600 --runs js-custom,ruby-custom --ref b7fd745 --env RULES_MUTATION_STEPS=100 --env RANDOM_MUTATION_STEPS=100 --env RANDOM_RECURSIVE_MUTATION_STEPS=100 --env SPLICING_MUTATION_STEPS=100
env_RULES_MUTATION_STEPS: 100
env_RANDOM_MUTATION_STEPS: 100
env_RANDOM_RECURSIVE_MUTATION_STEPS: 100
env_SPLICING_MUTATION_STEPS: 100
seeds_javascript_sha256: 3a270b2d5c66efa8706364e5cf4c013507eba195ee0ea1cbc4764c6353871702
seeds_ruby_sha256: 8a13118a9a8c7724fb58e855ad6505dc3415a7496cb3fcffc37eff4458c91ea3
shims_sha256: 49f0fa49f5f299c2b39d265ba3e9b53b58e50095071ffbd0e1cb113e58fabd00
seed_sets: committed
```

## Runs

| Run | Start (UTC) | Planned | Run time | Seeds | Seed trees | Executions | Executions/s | Edges | Map coverage | Corpus | Crashes | Hangs | Stability | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| js-custom | 2026-11-29T21:09:03Z | 1:00:00 | 1:00:00 | 5,574 | 5,472 | 181,161 | 50.3 | 14,711 | 79.65% | 6,483 | 0 | 45 | 93.03% |  |
| ruby-custom | 2026-11-29T22:14:10Z | 1:00:00 | 1:00:00 | 100 | 0 | 735,382 | 204.3 | 6,819 | 20.31% | 6,895 | 0 | 134 | 98.31% |  |

## Coverage over time

The edges that AFL++ found at each time of the run.

| Run | 15 min | 1 h |
|---|---|---|
| js-custom | 14,707 | 14,711 |
| ruby-custom | 5,874 | 6,819 |

## Finds by stage

The queue entries of each run by the stage that found them (the `op:` part of
the file name). `seed` is an initial seed.

| Label | js-custom | ruby-custom |
|---|---|---|
| seed | 5,574 | 100 |
| gm-random | 60 | 465 |
| gm-recursive | 95 | 2,927 |
| gm-rules | 110 | 648 |
| gm-splice | 81 | 1,614 |
| ptrim | 563 | 1,141 |

## Parse cache

The first and the last line of `grammar_mutator_stats`:

| Run | Line | Time (UTC) | Parses | Failed | Limit | Parser states | Lexer states | Heap |
|---|---|---|---|---|---|---|---|---|
| js-custom | first | 2026-11-29 21:09:03 | 0 | 0 | 0 | 0 | 0 | 151,535 KB |
| js-custom | last | 2026-11-29 22:14:07 | 665 | 166 | 0 | 22,021 | 325 | 2,212,580 KB |
| ruby-custom | first | 2026-11-29 22:14:10 | 0 | 0 | 0 | 0 | 0 | 151,695 KB |
| ruby-custom | last | 2026-11-29 23:14:11 | 1,241 | 0 | 0 | 25 | 1,582 | 187,331 KB |

The growth over the second half of the run time, next to the `cache` mode
result in `doc/benchmarks/2026-11-27-2/`:

| Run | Parses in window | Parser states per 10,000 parses | Heap growth per 10,000 parses | Cache mode: parser states | Cache mode: heap |
|---|---|---|---|---|---|
| js-custom | 81 | n/a | n/a | 1,340 | 70,588 KB |
| ruby-custom | 513 | n/a | n/a | 0 | 50 KB |

## Note

n/a means that the value is not known: the file or the line is missing, the run did not reach the time, the mutator gave -1, or the window has fewer than 1,000 parses. The heap is the heap of the whole `afl-fuzz` process. It includes the chunk store and the AFL++ test case cache, and it comes from glibc on Linux. The window of the growth values is the second half of the run time. "bad <file>" means that the file has a line that the script cannot read, so the report shows the file as missing. "mutator commit" names a run of another commit than versions.txt. Compare results only at the same versions, seeds, and platform.

<!-- report.py: end of the generated part -->
