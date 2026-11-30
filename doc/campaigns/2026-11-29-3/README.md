# Smoke campaign 2026-11-29-3

## What it measured

This campaign is the same as [2026-11-29-2](../2026-11-29-2/README.md), and
it also limits the custom trim stage. It checks if the trim stage uses most
of the time of a JavaScript queue entry. The settings:

| Setting | Baseline | 2026-11-29-2 | This campaign |
|---|---|---|---|
| `RULES_MUTATION_STEPS` | no limit | 100 | 100 |
| `RANDOM_MUTATION_STEPS` | 1,000 | 100 | 100 |
| `RANDOM_RECURSIVE_MUTATION_STEPS` | 1,000 | 100 | 100 |
| `SPLICING_MUTATION_STEPS` | 1,000 | 100 | 100 |
| `TRIMMING_STEPS` | no limit | no limit | 100 |

The campaign has only `js-custom`, for 1 hour. The comparison is with the
first hour of the baseline [2026-11-29](../2026-11-29/README.md) and with
2026-11-29-2.

## Commands

```bash
campaign/run-campaign.sh --ref b7fd745 --seconds 3600 --runs js-custom \
  --env RULES_MUTATION_STEPS=100 --env RANDOM_MUTATION_STEPS=100 \
  --env RANDOM_RECURSIVE_MUTATION_STEPS=100 --env SPLICING_MUTATION_STEPS=100 \
  --env TRIMMING_STEPS=100
```

The campaign started at 23:14 UTC and stopped at 00:24 UTC.

## Notes

- The run ran for the full time and stopped with exit code 0.
- `versions.txt` gives `working_tree: changed`. The only change was the
  result folder of 2026-11-29-2, which was not committed yet. The mutator
  comes from commit `b7fd745` in all three campaigns.
- The values at 15 minutes and 1 hour, from `plot_data`. "Fuzzed" and
  "New" are as in the notes of 2026-11-29-2.

  | Campaign | Edges at 15 min | Edges at 1 h | Fuzzed | New | Executions/s | Crashes | Hangs |
  |---|---|---|---|---|---|---|---|
  | baseline | 14,784 | 14,796 | 20 | 1,564 | 123.1 | 1 | 124 |
  | 2026-11-29-2 | 14,707 | 14,711 | 22 | 909 | 50.3 | 0 | 45 |
  | this | 14,765 | 14,921 | 662 | 4,834 | 100.9 | 12 | 254 |

- Each setup has one run. A small difference can be noise.
- With both limits, AFL++ fuzzed 662 entries in 1 hour, 33 times as many
  as in the baseline. So the custom trim stage used most of the time of an
  entry in 2026-11-29-2.
- At 1 hour, this run is ahead of the baseline at 4 hours: 14,921 edges
  against 14,823, 4,834 new entries against 1,730, and 12 crash files
  against 2. The seeds give most of the edges. From the first `plot_data`
  line to the end, this run found 236 new edges (14,685 to 14,921), and
  the baseline found 119 in 4 hours (14,704 to 14,823).
- 1,388 runs timed out (`total_tmout`). At 1 s each, this is about 39% of
  the run time. The baseline had 658 in 4 hours.
- The 12 crash files come from 4 queue entries. 8 files give SIGSEGV and
  4 files give SIGABRT again when JerryScript runs them outside AFL++. The
  baseline had no SIGABRT. The campaign does not remove duplicates or find
  the cause of a crash. The files stay in the Docker volume, in
  `runs/20261129T231422Z/js-custom/default/crashes/`.
- The heap grows faster than in the baseline. It is 2.57 GB 15 minutes
  after the start of `afl-fuzz`, and 3.04 GB at the end. The ANTLR parser
  states grew to 40,933.
  - In the three JavaScript runs, the heap growth after the second line of
    `grammar_mutator_stats` divided by the growth of the parser states is
    67 KB (baseline), 59 KB (2026-11-29-2), and 51 KB (this run). The
    `cache` mode result in the generated part gives about 53 KB (70,588 KB
    for 1,340 states). So the new parser states are a probable cause of
    the growth. The heap also holds the chunk store, so the campaign does
    not measure the size of one state.
  - Check the heap before a 4-hour run with these settings. Docker has
    16 GB of memory.
- The campaign has no `ruby-custom` run with both limits.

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
working_tree: changed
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
command: campaign/run-campaign.sh --seconds 3600 --runs js-custom --ref b7fd745 --env RULES_MUTATION_STEPS=100 --env RANDOM_MUTATION_STEPS=100 --env RANDOM_RECURSIVE_MUTATION_STEPS=100 --env SPLICING_MUTATION_STEPS=100 --env TRIMMING_STEPS=100
env_RULES_MUTATION_STEPS: 100
env_RANDOM_MUTATION_STEPS: 100
env_RANDOM_RECURSIVE_MUTATION_STEPS: 100
env_SPLICING_MUTATION_STEPS: 100
env_TRIMMING_STEPS: 100
seeds_javascript_sha256: 3a270b2d5c66efa8706364e5cf4c013507eba195ee0ea1cbc4764c6353871702
seeds_ruby_sha256: 8a13118a9a8c7724fb58e855ad6505dc3415a7496cb3fcffc37eff4458c91ea3
shims_sha256: 49f0fa49f5f299c2b39d265ba3e9b53b58e50095071ffbd0e1cb113e58fabd00
seed_sets: committed
```

## Runs

| Run | Start (UTC) | Planned | Run time | Seeds | Seed trees | Executions | Executions/s | Edges | Map coverage | Corpus | Crashes | Hangs | Stability | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| js-custom | 2026-11-29T23:19:08Z | 1:00:00 | 1:00:00 | 5,574 | 5,472 | 363,120 | 100.9 | 14,921 | 80.79% | 10,408 | 12 | 254 | 92.97% |  |

## Coverage over time

The edges that AFL++ found at each time of the run.

| Run | 15 min | 1 h |
|---|---|---|
| js-custom | 14,765 | 14,921 |

## Finds by stage

The queue entries of each run by the stage that found them (the `op:` part of
the file name). `seed` is an initial seed.

| Label | js-custom |
|---|---|
| seed | 5,574 |
| gm-random | 552 |
| gm-recursive | 1,951 |
| gm-rules | 943 |
| gm-splice | 985 |
| ptrim | 403 |

## Parse cache

The first and the last line of `grammar_mutator_stats`:

| Run | Line | Time (UTC) | Parses | Failed | Limit | Parser states | Lexer states | Heap |
|---|---|---|---|---|---|---|---|---|
| js-custom | first | 2026-11-29 23:19:08 | 0 | 0 | 0 | 0 | 0 | 151,535 KB |
| js-custom | last | 2026-11-30 00:24:12 | 505 | 108 | 0 | 40,933 | 334 | 3,036,085 KB |

The growth over the second half of the run time, next to the `cache` mode
result in `doc/benchmarks/2026-11-27-2/`:

| Run | Parses in window | Parser states per 10,000 parses | Heap growth per 10,000 parses | Cache mode: parser states | Cache mode: heap |
|---|---|---|---|---|---|
| js-custom | 281 | n/a | n/a | 1,340 | 70,588 KB |

## Note

n/a means that the value is not known: the file or the line is missing, the run did not reach the time, the mutator gave -1, or the window has fewer than 1,000 parses. The heap is the heap of the whole `afl-fuzz` process. It includes the chunk store and the AFL++ test case cache, and it comes from glibc on Linux. The window of the growth values is the second half of the run time. "bad <file>" means that the file has a line that the script cannot read, so the report shows the file as missing. "mutator commit" names a run of another commit than versions.txt. Compare results only at the same versions, seeds, and platform.

<!-- report.py: end of the generated part -->
