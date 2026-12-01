# Smoke campaign 2026-12-01

## What it measured

This is the first smoke campaign on a Linux host with an AMD Ryzen 5 3600X.
It is also the first campaign that runs the four runs at the same time
(`--parallel`). It is the baseline for later changes on this machine.

The mutator is commit `439db42` (`v1.3.0-2-g439db42`). After release 1.3.0,
the library has one change: #91 keeps the statement ends in generated and
trimmed `.g4` test cases. This change is in the `.g4` code only, so it
changes the JavaScript runs and not the Ruby runs.

Do not compare this result with [2026-11-29](../2026-11-29/README.md). That
campaign ran on another machine (an Apple M4, in the aarch64 Docker VM of
macOS), ran the runs one after another, and used release 1.3.0.

## Commands

```bash
campaign/run-campaign.sh --ref 439db42 --parallel 1,4,2,5
```

Each run fuzzed for 14,400 s on its own core: `js-custom` on CPU 1,
`js-mixed` on CPU 4, `ruby-custom` on CPU 2, and `ruby-mixed` on CPU 5.
CPUs 1 and 2 share one L3 cache, and CPUs 4 and 5 share the other. The
campaign started at 10:46 UTC and stopped at 15:05 UTC.

## Notes

- All four runs ran for the full time and stopped with exit code 0.
  `core_pattern` was `core`, so AFL++ did not wait for a crash handler.
- The Ruby runs fuzzed from 10:54 to 14:54 UTC. The dry run of the
  JavaScript runs took 656 s, so these runs fuzzed from 11:05 to 15:05 UTC.
  In their last 11 minutes, the cores of the Ruby runs had no work.
- A run in the set of four is slower than a run alone. Short checks on this
  machine (not in the repository) compare the speed over the same fuzz
  time, from 60 s to 600 s after the start of the time (from `plot_data`):

  | Run | Alone | In the set of four | Clock alone | Clock in the set |
  |---|---|---|---|---|
  | `js-custom` | 219 per second | 198 per second (10% slower) | 4,185 MHz | 4,117 MHz |
  | `ruby-custom` | 760 per second | 724 per second (5% slower) | 4,306 MHz | 4,111 MHz |

  - For `ruby-custom`, the lower boost clock gives almost all of the loss.
    For `js-custom`, the clock is only 2% lower, so most of the loss comes
    from the shared L3 cache and memory.
  - In this campaign, the mean clock with the four runs busy was about
    4,140 MHz on CPUs 1, 4, and 5, and 4,080 MHz on CPU 2. The governor
    was `powersave` with the EPP `balance_performance` (see Platform).
- In the dry run, AFL++ skips a seed that takes more than 1,000 ms
  (`-t 1000`). 14 seeds timed out in `js-custom` and 16 in `js-mixed`.
  12 of them time out in each run, also in a run alone. The other seeds are
  near the limit, and they time out only when other runs use the machine.
  So the JavaScript queue of a parallel campaign can be different from a
  run alone by a few seeds.
- For each queue entry, AFL++ does all the custom mutations that the
  mutator gives (see the notes of 2026-11-29). The JavaScript runs fuzzed
  only 35 (`js-custom`) and 38 (`js-mixed`) queue entries to the end in
  4 hours. Both runs stayed on queue entry 92 for about 100 minutes, from
  about 2 hours after the start. The seeds give most of the coverage:
  `js-custom` had 14,764 edges at 15 minutes and 14,828 at 4 hours.
- The Ruby runs had no long stall. The longest time on one queue entry was
  16 minutes (`ruby-custom`).
- Failed parses:
  - JavaScript: the 102 seeds without a tree file failed in both runs.
    `grammar_parser-javascript` also cannot parse them. `js-mixed` has 25
    more failed parses of entries of the AFL++ stages.
  - `ruby-mixed`: 1,686 of 3,916 parses failed. As in 2026-11-29, many
    entries of the AFL++ stages are not valid UTF-8.
- The heap of the JavaScript runs is about 1.26 GB at the end of the dry
  run (the second line of `grammar_mutator_stats`). In the 4 hours after
  that, it grows by about 87 MB in each run. The heap of the Ruby runs
  stays below 215 MB.
- The runs saved 3 crash files: 2 in `js-custom` and 1 in `ruby-mixed`.
  Each file gives SIGSEGV again when the target runs it outside AFL++. The
  campaign does not remove duplicates or find the cause of a crash. The
  crash files stay in the Docker volume, in
  `runs/20261201T104635Z/<run>/default/crashes/`.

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
command: campaign/run-campaign.sh --seconds 14400 --runs js-custom,js-mixed,ruby-custom,ruby-mixed --ref 439db42 --parallel 1,4,2,5
run_mode: parallel js-custom@1,js-mixed@4,ruby-custom@2,ruby-mixed@5
seeds_javascript_sha256: 3a270b2d5c66efa8706364e5cf4c013507eba195ee0ea1cbc4764c6353871702
seeds_ruby_sha256: 8a13118a9a8c7724fb58e855ad6505dc3415a7496cb3fcffc37eff4458c91ea3
shims_sha256: 49f0fa49f5f299c2b39d265ba3e9b53b58e50095071ffbd0e1cb113e58fabd00
seed_sets: committed
```

## Runs

| Run | Start (UTC) | Planned | Run time | Seeds | Seed trees | Executions | Executions/s | Edges | Map coverage | Corpus | Crashes | Hangs | Stability | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| js-custom | 2026-12-01T10:54:09Z | 4:00:00 | 4:00:00 | 5,574 | 5,472 | 644,336 | 44.7 | 14,828 | 80.28% | 7,236 | 2 | 168 | 91.94% | 14 seeds timed out |
| js-mixed | 2026-12-01T10:54:10Z | 4:00:00 | 4:00:00 | 5,574 | 5,472 | 687,205 | 47.7 | 14,859 | 80.45% | 7,276 | 0 | 158 | 92.93% | 16 seeds timed out |
| ruby-custom | 2026-12-01T10:54:10Z | 4:00:00 | 4:00:00 | 100 | 0 | 7,592,633 | 527.3 | 7,537 | 22.46% | 7,482 | 0 | 261 | 100.00% |  |
| ruby-mixed | 2026-12-01T10:54:10Z | 4:00:00 | 4:00:00 | 100 | 0 | 10,016,269 | 695.6 | 11,864 | 35.36% | 9,956 | 1 | 195 | 100.00% |  |

## Coverage over time

The edges that AFL++ found at each time of the run.

| Run | 15 min | 1 h | 2 h | 4 h |
|---|---|---|---|---|
| js-custom | 14,764 | 14,780 | 14,790 | 14,828 |
| js-mixed | 14,816 | 14,845 | 14,851 | 14,859 |
| ruby-custom | 5,265 | 6,225 | 6,949 | 7,537 |
| ruby-mixed | 6,894 | 9,070 | 10,262 | 11,864 |

## Finds by stage

The queue entries of each run by the stage that found them (the `op:` part of
the file name). `seed` is an initial seed.

| Label | js-custom | js-mixed | ruby-custom | ruby-mixed |
|---|---|---|---|---|
| seed | 5,574 | 5,574 | 100 | 100 |
| arith8 | 0 | 11 | 0 | 100 |
| flip1 | 0 | 1 | 0 | 86 |
| flip16 | 0 | 1 | 0 | 0 |
| flip2 | 0 | 1 | 0 | 43 |
| flip32 | 0 | 0 | 0 | 3 |
| flip4 | 0 | 0 | 0 | 19 |
| frameshift | 0 | 14 | 0 | 273 |
| gm-random | 23 | 22 | 338 | 345 |
| gm-recursive | 265 | 276 | 2,166 | 2,321 |
| gm-rules | 607 | 636 | 1,615 | 1,344 |
| gm-splice | 375 | 373 | 3,092 | 2,080 |
| havoc | 0 | 3 | 0 | 2,985 |
| inf | 0 | 1 | 0 | 0 |
| int16 | 0 | 0 | 0 | 3 |
| int32 | 0 | 0 | 0 | 5 |
| int8 | 0 | 0 | 0 | 8 |
| ptrim | 392 | 357 | 171 | 177 |
| quick | 0 | 6 | 0 | 64 |

## Parse cache

The first and the last line of `grammar_mutator_stats`:

| Run | Line | Time (UTC) | Parses | Failed | Limit | Parser states | Lexer states | Heap |
|---|---|---|---|---|---|---|---|---|
| js-custom | first | 2026-12-01 10:54:10 | 0 | 0 | 0 | 0 | 0 | 151,535 KB |
| js-custom | last | 2026-12-01 15:05:07 | 494 | 102 | 0 | 7,174 | 319 | 1,346,439 KB |
| js-mixed | first | 2026-12-01 10:54:10 | 0 | 0 | 0 | 0 | 0 | 151,535 KB |
| js-mixed | last | 2026-12-01 15:05:04 | 500 | 127 | 0 | 7,215 | 319 | 1,346,111 KB |
| ruby-custom | first | 2026-12-01 10:54:10 | 0 | 0 | 0 | 0 | 0 | 151,695 KB |
| ruby-custom | last | 2026-12-01 14:54:10 | 271 | 0 | 0 | 25 | 1,323 | 170,634 KB |
| ruby-mixed | first | 2026-12-01 10:54:10 | 0 | 0 | 0 | 0 | 0 | 151,695 KB |
| ruby-mixed | last | 2026-12-01 14:54:11 | 3,916 | 1,686 | 0 | 25 | 1,712 | 179,174 KB |

The growth over the second half of the run time, next to the `cache` mode
result in `doc/benchmarks/2026-11-27-2/`:

| Run | Parses in window | Parser states per 10,000 parses | Heap growth per 10,000 parses | Cache mode: parser states | Cache mode: heap |
|---|---|---|---|---|---|
| js-custom | 210 | n/a | n/a | 1,340 | 70,588 KB |
| js-mixed | 190 | n/a | n/a | 1,340 | 70,588 KB |
| ruby-custom | 81 | n/a | n/a | 0 | 50 KB |
| ruby-mixed | 995 | n/a | n/a | 0 | 50 KB |

## Note

n/a means that the value is not known: the file or the line is missing, the run did not reach the time, the mutator gave -1, or the window has fewer than 1,000 parses. The heap is the heap of the whole `afl-fuzz` process. It includes the chunk store and the AFL++ test case cache, and it comes from glibc on Linux. The window of the growth values is the second half of the run time. "bad <file>" means that the file has a line that the script cannot read, so the report shows the file as missing. "mutator commit" names a run of another commit than versions.txt. Compare results only at the same versions, seeds, and platform.

<!-- report.py: end of the generated part -->
