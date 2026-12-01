# Smoke campaign 2026-12-01-2

## What it measured

This campaign repeats [2026-11-29-3](../2026-11-29-3/README.md) on a Linux
host with an AMD Ryzen 5 3600X. It limits all custom mutation stages and
the custom trim stage. The settings:

| Setting | Baseline | This campaign |
|---|---|---|
| `RULES_MUTATION_STEPS` | no limit | 100 |
| `RANDOM_MUTATION_STEPS` | 1,000 | 100 |
| `RANDOM_RECURSIVE_MUTATION_STEPS` | 1,000 | 100 |
| `SPLICING_MUTATION_STEPS` | 1,000 | 100 |
| `TRIMMING_STEPS` | no limit | 100 |

The campaign has only `js-custom`, for 1 hour. The comparison is with the
first hour of the baseline [2026-12-01](../2026-12-01/README.md) on this
machine. The mutator is commit `439db42`, as in the baseline.

## Commands

```bash
campaign/run-campaign.sh --ref 439db42 --runs js-custom --seconds 3600 \
  --parallel 1 --env RULES_MUTATION_STEPS=100 \
  --env RANDOM_MUTATION_STEPS=100 \
  --env RANDOM_RECURSIVE_MUTATION_STEPS=100 \
  --env SPLICING_MUTATION_STEPS=100 --env TRIMMING_STEPS=100
```

The run fuzzed alone on CPU 1. The campaign started at 15:05 UTC and
stopped at 16:24 UTC.

## Notes

- The run ran for the full time and stopped with exit code 0.
- The result folder of 2026-12-01 was not committed yet. It was outside the
  working tree during this campaign, so `versions.txt` gives
  `working_tree: clean`.
- The baseline `js-custom` ran in the set of four, about 10% slower than a
  run alone (see the notes of 2026-12-01). This run ran alone.
- 12 seeds timed out in the dry run. These are the 12 seeds that time out
  in each run (see the notes of 2026-12-01). The baseline `js-custom` had
  14, so the two queues are different by 2 seeds.
- The values at 15 minutes and 1 hour, from `plot_data`. "Fuzzed" and
  "New" are as in the notes of
  [2026-11-29-2](../2026-11-29-2/README.md).

  | Campaign | Edges at 15 min | Edges at 1 h | Fuzzed | New | Executions/s | Crashes | Hangs |
  |---|---|---|---|---|---|---|---|
  | baseline | 14,764 | 14,780 | 31 | 1,138 | 92.7 | 2 | 132 |
  | this | 14,760 | 14,859 | 405 | 3,324 | 63.0 | 8 | 191 |

- Each setup has one run. A small difference can be noise.
- With the limits, AFL++ fuzzed 405 entries in 1 hour, 13 times as many as
  in the baseline. The result agrees with 2026-11-29-3 on the Apple M4: the
  custom stages with no limit use most of the time of a JavaScript queue
  entry.
- At 1 hour, this run is ahead of the baseline at 4 hours: 14,859 edges
  against 14,828, 3,324 new entries against 1,662, and 8 crash files
  against 2. The seeds give most of the edges. From the first `plot_data`
  line to the end, this run found 173 new edges (14,686 to 14,859), and
  the baseline found 145 in 4 hours (14,683 to 14,828).
- The speed is 32% lower than in the first hour of the baseline. 954 runs
  timed out (`total_tmout`). At 1 s each, this is about 26% of the run
  time. The baseline had 712 in 4 hours. So the timeouts give a large part
  of the lower speed.
- The 8 crash files come from 3 queue entries. Each file gives SIGSEGV
  again when JerryScript runs it with `shims.js` outside AFL++. The
  campaign does not remove duplicates or find the cause of a crash. The
  files stay in the Docker volume, in
  `runs/20261201T150547Z/js-custom/default/crashes/`.
- The heap grows faster than in the baseline. It is 2.06 GB 15 minutes
  after the start of the run time, and 2.39 GB at the end. The baseline
  had 1.30 GB and 1.34 GB at the same times. The ANTLR parser states grew
  to 28,159 (baseline: 7,169 at 1 hour).
  - The heap growth after the second line of `grammar_mutator_stats`
    divided by the growth of the parser states is 51 KB, as in
    2026-11-29-3. So the new parser states are a probable cause of the
    growth, as in that campaign.
- The only failed parses are the 102 seeds without a tree file, as in the
  baseline.

<!-- report.py: start of the generated part -->

## Platform

```
date: 2026-12-01
system: Ubuntu 24.04.5 LTS
kernel: Linux 7.0.0-44-generic
machine: x86_64
cpu: AMD Ryzen 5 3600X 6-Core Processor
cores: 6 physical, 12 logical
memory: 78.5 GiB
cc: cc (Ubuntu 13.3.0-6ubuntu2~24.04.1) 13.3.0
c++: c++ (Ubuntu 13.3.0-6ubuntu2~24.04.1) 13.3.0
cmake: cmake version 3.28.3
host_system: Linux 7.0.0-44-generic
host_cpu: AMD Ryzen 5 3600X 6-Core Processor
docker_cpus: 12
docker_memory: 84236312576
core_pattern: core
cpufreq_driver: amd-pstate-epp
cpufreq_governor: powersave
cpufreq_epp: balance_performance
cpufreq_boost: 1
```

## Versions

```
mutator_ref: 439db42
mutator_commit: 439db420eed34b7b72d690bb965bbfbb0e66dc56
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
image_id: sha256:da9c67f7cf43beb6a9e2de42edef90fe3de0a6e370c1f4ff4ee084c9587c86d6
command: campaign/run-campaign.sh --seconds 3600 --runs js-custom --ref 439db42 --parallel 1 --env RULES_MUTATION_STEPS=100 --env RANDOM_MUTATION_STEPS=100 --env RANDOM_RECURSIVE_MUTATION_STEPS=100 --env SPLICING_MUTATION_STEPS=100 --env TRIMMING_STEPS=100
run_mode: parallel js-custom@1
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
| js-custom | 2026-12-01T15:13:20Z | 1:00:00 | 1:00:00 | 5,574 | 5,472 | 226,774 | 63.0 | 14,859 | 80.45% | 8,898 | 8 | 191 | 92.05% | 12 seeds timed out |

## Coverage over time

The edges that AFL++ found at each time of the run.

| Run | 15 min | 1 h |
|---|---|---|
| js-custom | 14,760 | 14,859 |

## Finds by stage

The queue entries of each run by the stage that found them (the `op:` part of
the file name). `seed` is an initial seed.

| Label | js-custom |
|---|---|
| seed | 5,574 |
| gm-random | 390 |
| gm-recursive | 1,283 |
| gm-rules | 690 |
| gm-splice | 714 |
| ptrim | 247 |

## Parse cache

The first and the last line of `grammar_mutator_stats`:

| Run | Line | Time (UTC) | Parses | Failed | Limit | Parser states | Lexer states | Heap |
|---|---|---|---|---|---|---|---|---|
| js-custom | first | 2026-12-01 15:13:20 | 0 | 0 | 0 | 0 | 0 | 151,535 KB |
| js-custom | last | 2026-12-01 16:24:12 | 349 | 102 | 0 | 28,159 | 327 | 2,392,966 KB |

The growth over the second half of the run time, next to the `cache` mode
result in `doc/benchmarks/2026-11-27-2/`:

| Run | Parses in window | Parser states per 10,000 parses | Heap growth per 10,000 parses | Cache mode: parser states | Cache mode: heap |
|---|---|---|---|---|---|
| js-custom | 177 | n/a | n/a | 1,340 | 70,588 KB |

## Note

n/a means that the value is not known: the file or the line is missing, the run did not reach the time, the mutator gave -1, or the window has fewer than 1,000 parses. The heap is the heap of the whole `afl-fuzz` process. It includes the chunk store and the AFL++ test case cache, and it comes from glibc on Linux. The window of the growth values is the second half of the run time. "bad <file>" means that the file has a line that the script cannot read, so the report shows the file as missing. "mutator commit" names a run of another commit than versions.txt. Compare results only at the same versions, seeds, and platform.

<!-- report.py: end of the generated part -->
