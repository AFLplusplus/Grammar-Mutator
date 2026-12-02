# Smoke campaign 2026-12-02

## What it measured

This campaign and the three after it choose a default for
`TRIMMING_STEPS`, the largest number of trimming steps for each queue
entry. Before them, the default was no limit. They ran on the machine of
the baseline [2026-12-01](../2026-12-01/README.md), with the mutator of
`439db42`, as in the baseline.

Each campaign has `js-custom` and `ruby-custom`, for 1 hour. Two campaigns
ran at the same time, each on two CPUs. So four runs fuzzed at a time, as
in the baseline.

| Result | Mutation limits | `TRIMMING_STEPS` | CPUs |
|---|---|---|---|
| 2026-12-02 (this) | none | 100 | 1, 2 |
| [2026-12-02-2](../2026-12-02-2/README.md) | none | 200 | 4, 5 |
| [2026-12-02-3](../2026-12-02-3/README.md) | 100 | 100 | 1, 2 |
| [2026-12-02-4](../2026-12-02-4/README.md) | 100 | 200 | 4, 5 |

"Mutation limits 100" sets `RULES_MUTATION_STEPS`, `RANDOM_MUTATION_STEPS`,
`RANDOM_RECURSIVE_MUTATION_STEPS`, and `SPLICING_MUTATION_STEPS` to 100, as
in [2026-12-01-2](../2026-12-01-2/README.md). "None" keeps the defaults.

This README holds the comparison of the four results.

## Commands

```bash
campaign/run-campaign.sh --ref 439db42 --runs js-custom,ruby-custom \
  --seconds 3600 --parallel 1,2 --env TRIMMING_STEPS=100 \
  --out ../campaign-out/2026-12-02
```

The campaign of 2026-12-02-2 ran at the same time. The campaign started at
02:20 UTC and stopped at 03:39 UTC. The four result folders were outside
the working tree during the campaigns, so `versions.txt` gives
`working_tree: clean`. They moved into `doc/campaigns/` after the last
campaign.

## Notes

### The comparison

The values at 1 hour, from `plot_data`. "Fuzzed" and "New" are as in the
notes of [2026-11-29-2](../2026-11-29-2/README.md). "Trim" is `trim_time`
from `fuzzer_stats`, and its part of the run time. The baseline values are
for its first hour, but its trim time covers its 4 hours.

No mutation limits:

| Run | `TRIMMING_STEPS` | Edges at 1 h | Fuzzed | New | Executions/s | Trim | Crashes |
|---|---|---|---|---|---|---|---|
| `js-custom` baseline | no limit | 14,780 | 31 | 1,138 | 92.7 | 3,831 s in 4 h (27%) | 2 |
| `js-custom` 2026-12-02 | 100 | 14,779 | 34 | 1,179 | 94.2 | 27 s (1%) | 0 |
| `js-custom` 2026-12-02-2 | 200 | 14,795 | 33 | 1,196 | 94.4 | 52 s (1%) | 0 |
| `ruby-custom` baseline | no limit | 6,225 | 405 | 3,544 | 634.7 | 111 s in 4 h (1%) | 0 |
| `ruby-custom` 2026-12-02 | 100 | 6,206 | 401 | 3,545 | 593.6 | 44 s (1%) | 0 |
| `ruby-custom` 2026-12-02-2 | 200 | 6,397 | 478 | 4,086 | 742.4 | 19 s (1%) | 0 |

Mutation limits 100:

| Run | `TRIMMING_STEPS` | Edges at 1 h | Fuzzed | New | Executions/s | Trim | Crashes |
|---|---|---|---|---|---|---|---|
| `js-custom` 2026-12-01-2 (alone) | 100 | 14,859 | 405 | 3,324 | 63.0 | 546 s (15%) | 8 |
| `js-custom` 2026-12-02-3 | 100 | 14,808 | 290 | 2,497 | 46.4 | 556 s (15%) | 1 |
| `js-custom` 2026-12-02-4 | 200 | 14,816 | 258 | 2,380 | 47.4 | 992 s (28%) | 0 |
| `ruby-custom` 2026-12-02-3 | 100 | 7,277 | 1,689 | 7,361 | 251.7 | 445 s (12%) | 0 |
| `ruby-custom` 2026-12-02-4 | 200 | 6,596 | 1,130 | 5,499 | 157.0 | 817 s (23%) | 0 |

- Each setup has one run. A small difference can be noise.
- With no mutation limits, the trim took less than 1 minute of the hour
  with both values. The baseline used 27% of its 4 hours for the trim of
  `js-custom`, but `fuzzer_stats` does not give its trim time in the first
  hour. AFL++ fuzzed about as many JavaScript entries as the baseline (34
  and 33, against 31). The custom mutation stages use the time. The edges
  are within about 0.1% of the baseline.
- With no mutation limits, the Ruby run with 200 found 3% more edges than
  the run with 100. The trim time of the two runs is different by only
  25 s, so the trim time does not explain the difference. The run with 200
  had fewer timeouts (201 against 746 in `total_tmout`), so it ran faster.
  This difference is probably noise.
- With the mutation limits, the trim limit has an effect. With 200, the
  trim takes about twice the time that it takes with 100: 28% against 15%
  of the run time for JavaScript, and 23% against 12% for Ruby. With 100,
  `ruby-custom` fuzzed 1,689 entries and found 7,277 edges. With 200, it
  fuzzed 1,130 entries and found 6,596 edges. The JavaScript edges are the
  same within 0.1%.
- The planned rule took the value with more edges with no mutation limits
  (200). But it stopped when the other value had more than 1% more edges
  with the mutation limits. 100 had 3.1% more (the two targets together).
  The default became 100. Only the runs with the mutation limits show a
  difference with a clear cause.
- The largest loss against the first hour of the baseline is 0.31%
  (`ruby-custom` with 100: 6,206 against 6,225 edges).
- In both slots, the runs with 100 used CPUs 1 and 2, and the runs with 200
  used CPUs 4 and 5. Each pair shares one L3 cache. So a difference between
  the two values can also come from the CPUs. The Ruby runs were faster on
  CPUs 4 and 5 in the first slot, and on CPUs 1 and 2 in the second. So
  the CPUs do not favor one value in both slots.
- The `js-custom` run of 2026-12-02-3 has the settings of 2026-12-01-2, but
  it ran in a set of four runs, not alone. It was 26% slower (46.4 against
  63.0 executions/s), and it fuzzed 290 entries against 405.

### This result

- Both runs ran for the full time and stopped with exit code 0.
- 16 seeds timed out in the dry run of `js-custom`. The baseline had 14,
  and 2026-12-01-2 (alone) had 12. The other three campaigns had 15 or 16.
- The runs found no crash files.
- At the end, the heap of `js-custom` is 1.30 GB, with 6,767 ANTLR parser
  states. The baseline had 1.34 GB at 4 hours.
- The only failed parses are the 102 seeds without a tree file, as in the
  baseline.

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
command: campaign/run-campaign.sh --seconds 3600 --runs js-custom,ruby-custom --ref 439db42 --parallel 1,2 --env TRIMMING_STEPS=100
run_mode: parallel js-custom@1,ruby-custom@2
env_TRIMMING_STEPS: 100
seeds_javascript_sha256: 3a270b2d5c66efa8706364e5cf4c013507eba195ee0ea1cbc4764c6353871702
seeds_ruby_sha256: 8a13118a9a8c7724fb58e855ad6505dc3415a7496cb3fcffc37eff4458c91ea3
shims_sha256: 49f0fa49f5f299c2b39d265ba3e9b53b58e50095071ffbd0e1cb113e58fabd00
seed_sets: committed
```

## Runs

| Run | Start (UTC) | Planned | Run time | Seeds | Seed trees | Executions | Executions/s | Edges | Map coverage | Corpus | Crashes | Hangs | Stability | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| js-custom | 2026-12-02T02:28:28Z | 1:00:00 | 1:00:00 | 5,574 | 5,472 | 338,985 | 94.2 | 14,779 | 80.01% | 6,753 | 0 | 139 | 93.06% | 16 seeds timed out |
| ruby-custom | 2026-12-02T02:28:28Z | 1:00:00 | 1:00:01 | 100 | 0 | 2,137,527 | 593.6 | 6,206 | 18.50% | 3,645 | 0 | 52 | 100.00% |  |

## Coverage over time

The edges that AFL++ found at each time of the run.

| Run | 15 min | 1 h |
|---|---|---|
| js-custom | 14,758 | 14,779 |
| ruby-custom | 5,179 | 6,206 |

## Finds by stage

The queue entries of each run by the stage that found them (the `op:` part of
the file name). `seed` is an initial seed.

| Label | js-custom | ruby-custom |
|---|---|---|
| seed | 5,574 | 100 |
| gm-random | 23 | 310 |
| gm-recursive | 182 | 1,097 |
| gm-rules | 657 | 779 |
| gm-splice | 303 | 1,325 |
| ptrim | 14 | 34 |

## Parse cache

The first and the last line of `grammar_mutator_stats`:

| Run | Line | Time (UTC) | Parses | Failed | Limit | Parser states | Lexer states | Heap |
|---|---|---|---|---|---|---|---|---|
| js-custom | first | 2026-12-02 02:28:28 | 0 | 0 | 0 | 0 | 0 | 151,535 KB |
| js-custom | last | 2026-12-02 03:39:24 | 116 | 102 | 0 | 6,767 | 318 | 1,302,920 KB |
| ruby-custom | first | 2026-12-02 02:28:28 | 0 | 0 | 0 | 0 | 0 | 151,695 KB |
| ruby-custom | last | 2026-12-02 03:28:31 | 134 | 0 | 0 | 25 | 1,039 | 160,264 KB |

The growth over the second half of the run time, next to the `cache` mode
result in `doc/benchmarks/2026-11-27-2/`:

| Run | Parses in window | Parser states per 10,000 parses | Heap growth per 10,000 parses | Cache mode: parser states | Cache mode: heap |
|---|---|---|---|---|---|
| js-custom | 0 | n/a | n/a | 1,340 | 70,588 KB |
| ruby-custom | 12 | n/a | n/a | 0 | 50 KB |

## Note

n/a means that the value is not known: the file or the line is missing, the run did not reach the time, the mutator gave -1, or the window has fewer than 1,000 parses. The heap is the heap of the whole `afl-fuzz` process. It includes the chunk store and the AFL++ test case cache, and it comes from glibc on Linux. The window of the growth values is the second half of the run time. "bad <file>" means that the file has a line that the script cannot read, so the report shows the file as missing. "mutator commit" names a run of another commit than versions.txt. Compare results only at the same versions, seeds, and platform.

<!-- report.py: end of the generated part -->
