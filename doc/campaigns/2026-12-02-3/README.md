# Smoke campaign 2026-12-02-3

## What it measured

As [2026-12-02](../2026-12-02/README.md), and also with at most 100
mutations of each kind for each queue entry, as in
[2026-12-01-2](../2026-12-01-2/README.md). The README of 2026-12-02
compares the four results of the trim limit.

## Commands

```bash
campaign/run-campaign.sh --ref 439db42 --runs js-custom,ruby-custom \
  --seconds 3600 --parallel 1,2 --env RULES_MUTATION_STEPS=100 \
  --env RANDOM_MUTATION_STEPS=100 \
  --env RANDOM_RECURSIVE_MUTATION_STEPS=100 \
  --env SPLICING_MUTATION_STEPS=100 --env TRIMMING_STEPS=100 \
  --out ../campaign-out/2026-12-02-3
```

The campaign of 2026-12-02-4 ran at the same time. The campaign started at
03:40 UTC and stopped at 04:59 UTC. The result folder moved into
`doc/campaigns/` after the campaigns.

## Notes

- Both runs ran for the full time and stopped with exit code 0.
- 16 seeds timed out in the dry run of `js-custom`.
- `js-custom` found 1 crash file (signal 6, from `gm-random`). The file
  gives SIGABRT again when JerryScript runs it with `shims.js` outside
  AFL++. The campaign does not remove duplicates or find the cause of a
  crash. The file stays in the first Docker volume, in
  `runs/20261202T034020Z/js-custom/default/crashes/`.
- At the end, the heap of `js-custom` is 2.69 GB, with 33,428 ANTLR parser
  states. 2026-12-01-2 had 2.39 GB and 28,159 states.
- The only failed parses are the 102 seeds without a tree file.

<!-- report.py: start of the generated part -->

## Platform

```
date: 2026-12-02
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
command: campaign/run-campaign.sh --seconds 3600 --runs js-custom,ruby-custom --ref 439db42 --parallel 1,2 --env RULES_MUTATION_STEPS=100 --env RANDOM_MUTATION_STEPS=100 --env RANDOM_RECURSIVE_MUTATION_STEPS=100 --env SPLICING_MUTATION_STEPS=100 --env TRIMMING_STEPS=100
run_mode: parallel js-custom@1,ruby-custom@2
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
| js-custom | 2026-12-02T03:48:27Z | 1:00:00 | 1:00:00 | 5,574 | 5,472 | 167,013 | 46.4 | 14,808 | 80.17% | 8,071 | 1 | 188 | 92.83% | 16 seeds timed out |
| ruby-custom | 2026-12-02T03:48:27Z | 1:00:00 | 1:00:00 | 100 | 0 | 906,093 | 251.7 | 7,277 | 21.69% | 7,461 | 0 | 157 | 97.06% |  |

## Coverage over time

The edges that AFL++ found at each time of the run.

| Run | 15 min | 1 h |
|---|---|---|
| js-custom | 14,700 | 14,808 |
| ruby-custom | 6,226 | 7,277 |

## Finds by stage

The queue entries of each run by the stage that found them (the `op:` part of
the file name). `seed` is an initial seed.

| Label | js-custom | ruby-custom |
|---|---|---|
| seed | 5,574 | 100 |
| gm-random | 323 | 629 |
| gm-recursive | 855 | 3,240 |
| gm-rules | 597 | 865 |
| gm-splice | 560 | 1,901 |
| ptrim | 162 | 726 |

## Parse cache

The first and the last line of `grammar_mutator_stats`:

| Run | Line | Time (UTC) | Parses | Failed | Limit | Parser states | Lexer states | Heap |
|---|---|---|---|---|---|---|---|---|
| js-custom | first | 2026-12-02 03:48:27 | 0 | 0 | 0 | 0 | 0 | 151,535 KB |
| js-custom | last | 2026-12-02 04:59:25 | 264 | 102 | 0 | 33,428 | 327 | 2,691,609 KB |
| ruby-custom | first | 2026-12-02 03:48:27 | 0 | 0 | 0 | 0 | 0 | 151,695 KB |
| ruby-custom | last | 2026-12-02 04:48:28 | 826 | 0 | 0 | 25 | 1,715 | 200,666 KB |

The growth over the second half of the run time, next to the `cache` mode
result in `doc/benchmarks/2026-11-27-2/`:

| Run | Parses in window | Parser states per 10,000 parses | Heap growth per 10,000 parses | Cache mode: parser states | Cache mode: heap |
|---|---|---|---|---|---|
| js-custom | 101 | n/a | n/a | 1,340 | 70,588 KB |
| ruby-custom | 302 | n/a | n/a | 0 | 50 KB |

## Note

n/a means that the value is not known: the file or the line is missing, the run did not reach the time, the mutator gave -1, or the window has fewer than 1,000 parses. The heap is the heap of the whole `afl-fuzz` process. It includes the chunk store and the AFL++ test case cache, and it comes from glibc on Linux. The window of the growth values is the second half of the run time. "bad <file>" means that the file has a line that the script cannot read, so the report shows the file as missing. "mutator commit" names a run of another commit than versions.txt. Compare results only at the same versions, seeds, and platform.

<!-- report.py: end of the generated part -->
