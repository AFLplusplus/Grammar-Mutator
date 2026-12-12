Efficacy of the Mutator
===

This page shows how much reachable code Grammar-Mutator covers with release 1.7.0.
It compares the mutator with Fuzzilli, AFL++ with a dictionary, and Nautilus, and with the setup before this release.
The measure is the number of reachable code regions of the target that the corpus of a run covers (see [coverage.md](coverage.md)).

In the final comparison of this release, Grammar-Mutator covers more reachable code than each other tool on JerryScript, mruby, and QuickJS.
Each Grammar-Mutator run covers more than each run of Fuzzilli (with and without seeds), AFL++ with a dictionary, and Nautilus.
The median leads the next tool by 6.2 points of the reachable code on JerryScript, 19.0 on mruby, and 3.4 on QuickJS.
The comparison ran before three later changes of this release: the operator snippets, the grammar fixes, and the standard literal texts.
QuickJS is the held-out target, so no setting comes from its results.
The largest gains come from custom-only mode, from donor calls of the builtin functions, and from about 10 times as many JerryScript executions per second.

## What Changed

Each item gives the effect of a change and its cause:

- **[Custom-only mode](campaigns/README.md#what-a-campaign-runs)** (`AFL_CUSTOM_MUTATOR_ONLY=1`): more coverage on JerryScript and mruby, because the mutator makes all executions, not about 5% of them.
- **[No huge seeds](campaigns/README.md#size-limit-of-a-seed)** (`--seed-max-bytes`): more JerryScript coverage, because one seed of 424 KB held the AFL++-based JerryScript runs for 15 minutes or more.
- **[A time limit of 200 ms for each execution](campaigns/README.md#how-to-run-a-campaign)** (`--afl-timeout 200`): about three times the JerryScript speed, because slow queue entries no longer hold the runs.
- **[A time limit for each pick](settings.md#run-limits)** (`FUZZ_PICK_MS`): more JerryScript coverage, because a slow queue entry gets at most 5 s of each pick.
- **[Donor files with call snippets](donor-snippets.md)** ([`DONOR_DIR`](chunk-store.md#donor-files)): the largest gain on JerryScript and mruby, because splicing gets a valid call for each builtin function.
- **[Operator and result-text snippets](donor-snippets.md#operator-snippets)**: more coverage on JerryScript and mruby, because splicing also gets operator expressions and calls with result texts as arguments.
  Ruby gets only the calls with result texts, so the mruby gain comes from these calls.
- **[A name dictionary of the target, and a token stage](mutations.md#token-stage)** (`TOKEN_DICT`, `TOKEN_MUTATION_STEPS`): more mruby coverage, because these names replace the text of single tokens.
- **[Children from the chunk store](mutations.md#children-from-the-chunk-store)** (`POOL_FIRST_PERCENT`): more JerryScript coverage, because generated code takes donor calls from the store, so fewer generated parts are syntax errors.
- **[Harness start after the common work](harness-status.md#deferred-start)**: about twice the JerryScript executions per second, because the engine start and the prelude run before the fork server.
- **[Grammar fixes](customizing-grammars.md#symbols-with-no-space-between-them)**: more JerryScript coverage, because the generator now writes a private name and `?.` as one token each, not `# x` and `? .`.
  The Ruby grammar also accepts three more forms, and a Ruby variable with a sigil is one token.
  These Ruby fixes are correctness fixes, with no clear change in coverage.
- **[Standard literal texts](../grammars/standard-texts/README.md)**: more QuickJS coverage of Unicode properties and named groups, because the dictionary gets 811 literal texts from the JavaScript and Unicode standards.

## Setup

All results come from the machine of [flat-tree-performance.md](flat-tree-performance.md#setup): an AMD Ryzen 5 3600X (6 cores, 12 threads) with 78.5 GiB of memory and Ubuntu 24.04.5.
The smoke campaign runs each run in Docker, on its own logical CPU (see [campaigns/README.md](campaigns/README.md)).

| Target | Reachable regions | The 100 seeds alone |
|---|---:|---:|
| JerryScript v3.0.0 | 42,192 | 25,650 (60.8%) |
| mruby 4.0.0 | 62,021 | 18,894 (30.5%) |
| QuickJS 2021-03-27 (commit `2788d71e`) | 38,520 | 18,464 (47.9%) |

- Each target has a fixed set of 100 seeds, and each seeded tool gets the same seeds. A seed of more than 51,200 bytes stays out.
- Each tool runs 3 times for 1 hour on each target. All runs of one round run at the same time.
- Fuzzilli has no Ruby support, so mruby has no Fuzzilli runs.
- A replay runs the corpus of each run on one source coverage build of the target (see [Replay a Corpus](coverage.md#replay-a-corpus)).
- The count holds only reachable regions. A region leaves the count only with a proof that the build checks (see [Proofs](coverage.md#proofs)).
- A point is 1% of the reachable regions of a target.
- All Grammar-Mutator runs use the adaptive weights (`STAGE_WEIGHTS=adaptive`, see [Adaptive Weights](mutations.md#adaptive-weights)).
- The final comparison ran before the operator snippets, the grammar fixes, and the standard literal texts. Each of these changes had its own test after the comparison.
- QuickJS is the held-out target. No setting comes from its numbers, and its harness has no deferred start.

## The Comparison

![Covered reachable code in the final comparison](images/efficacy-results-comparison.svg)

| Target | Grammar-Mutator median | Next tool | Its median | Lead of the median | Lowest Grammar-Mutator run | Highest run of the other tools |
|---|---:|---|---:|---:|---:|---:|
| JerryScript | 37,054 (87.8%) | Fuzzilli, seeded | 34,455 (81.7%) | 2,599 regions, 6.2 points | 37,046 | 34,736 |
| mruby | 43,001 (69.3%) | AFL++ with a dictionary | 31,196 (50.3%) | 11,805 regions, 19.0 points | 42,867 | 32,047 |
| QuickJS | 26,953 (70.0%) | Fuzzilli, seeded | 25,648 (66.6%) | 1,305 regions, 3.4 points | 26,946 | 25,982 |

- The comparison command gives an A12 of 1.00 against each tool on each target. With 3 runs against 3, its p cannot go below 0.10.
- Nautilus and the unseeded Fuzzilli runs get no seeds, so the line of the seeds alone is no lower limit for them.
- One seeded Fuzzilli run on JerryScript covers 25,318 regions, less than the 25,650 of the seeds alone. It spends its hour on the minimization of large seed programs.

## Start Setup against Final Setup

![Coverage with all seeds, and JerryScript executions per second](images/efficacy-results-speed.svg)

The start setup uses the run options from before this release: mixed mode, the default time limit of 1000 ms, and no seed size limit.
The final setup uses the options of [How to Measure](#how-to-measure).
The runs with all seeds use the same code for both setups.

- With all seeds, the final setup covers more in every run: +258 regions on JerryScript and +4,961 regions on mruby (medians).
- On JerryScript, the seeds alone already cover 93.7% of the reachable code, so little is left to find.
- Each step of the speed chart adds changes to the step above it. The median speed goes from 66 to 658 executions per second, about 10 times as many.
- The time limit of 200 ms and the harness start after the common work give most of the speed gain.

## What Each Change Gave

A test compares 3 runs with the change and 3 base runs, each with 100 seeds and 1 hour.
A change passes when its lowest run is above the highest base run on one target, with no loss on the other target.
After the comparison, the operator snippets had this test as a retest on the setup of the comparison.
The other tests after the comparison have 6 runs for each side.
There, a proven gain needs a higher median and an exact one-sided Mann-Whitney p below 0.05.

![The gain of each change in its own test](images/efficacy-results-gains.svg)

**Each change had its own base, so the gains do not add up to the final numbers.**
The first seven tests used older coverage builds, so their counts do not compare with the counts of the later tests.

- The donor files give the largest gains: +2,095 regions on JerryScript and +5,820 on mruby.
- The operator and result-text snippets pass their retest on mruby (+626 regions).
  A 6-run confirmation test gives +210 regions on JerryScript (p 0.021), a proven gain, and +355 on mruby (p 0.294).
- The private-name fix gives +162 regions on JerryScript (p 0.021), a proven gain.
- The standard literal texts give +660.5 regions on QuickJS (p 0.001), a proven gain. JerryScript shows no loss (+43.5 regions, p for a gain 0.242, p for a loss 0.803).
- JerryScript 3.0 has no Unicode property escapes, so its literal-text test can only show a loss or no loss.
- The Ruby sigil fix shows no clear change (−37 regions, p 0.880). It stays as a correctness fix, because `@ x` is not Ruby.

Other candidates gave no clear gain in their tests.

## How Much Reachable Code Is Covered

| Target | The seeds alone (100 seeds) | Median run, 100 seeds | Median run, more seeds |
|---|---:|---:|---:|
| JerryScript | 60.8% | 87.8% | 90.0% (250 seeds) |
| mruby | 30.5% | 69.3% | 77.9% (1,000 seeds) |
| QuickJS | 47.9% | 70.0% | 72.3% (250 seeds) |

The largest parts still missing:

- QuickJS: almost no run covers the std and os modules (1,954 regions), the bytecode reader and writer (1,213), or the module syntax (903).
  These parts stay in the count, because no proof removes them.
- mruby: about 26% of the generated outputs are syntax errors, such as `foo ( 1 , 2 )`, because the generator writes a space after each token.

## How to Measure

Run each tool as its own campaign (see [campaigns/README.md](campaigns/README.md)).
These commands run the setup of the comparison and AFL++ with a dictionary on JerryScript:

```bash
campaign/run-campaign.sh --seconds 3600 --runs js-status --harness status \
  --afl-timeout 200 --seed-count 100 --seed-max-bytes 51200 \
  --token-dict --donor-snippets --env STAGE_WEIGHTS=adaptive \
  --env FUZZ_PICK_MS=5000 --env TOKEN_MUTATION_STEPS=1000 \
  --env POOL_FIRST_PERCENT=50 --out gm-js-1
campaign/run-campaign.sh --seconds 3600 --runs js-afl-dict --harness status \
  --afl-timeout 200 --seed-count 100 --seed-max-bytes 51200 \
  --token-dict --out afl-js-1
```

The comparison ran these commands on the code before the three later changes.
With release 1.7.0, the same commands also give these changes.
`--donor-snippets` then also writes the operator and result-text snippets, and `--token-dict` adds the standard literal texts.
The grammars of release 1.7.0 have the fixes.

- Use `ruby-status` and `qjs-status` for the other targets, and `ruby-afl-dict` and `qjs-afl-dict` for AFL++.
- Add `--afl-dict-no-det` for AFL++ with no deterministic stage.
- The Fuzzilli and Nautilus runs (for example `js-fuzzilli-seeded` and `js-nautilus`) take only `--seed-count 100` and `--seed-max-bytes 51200`.
  The real runs also passed `--harness status`, which has no effect on them.
- In each round, give each campaign its own CPU and Docker volume, for example `--parallel 2 --volume afl-js-1`.

Replay the corpus of each run on the coverage build:

```bash
campaign/run-campaign.sh --replay gm-js-1
```

The replay writes `gm-js-1/coverage/js-status/coverage.json`.
Copy each report to one folder as `all/coverage/<target>-<tool>-<i>/coverage.json`, for example `all/coverage/js-gm-1/coverage.json`.
Also copy the `seeds-<target>` folder of each target, which gives the row of the seeds alone.
The QuickJS runs can go in the same folder, because the target name `qjs` keeps them apart.
Then compare the tools (see [Compare the tools](campaigns/README.md#compare-the-tools)):

```bash
uv run python -m grammar_mutator.campaign.compare all --subject js-gm-1,ruby-gm-1,qjs-gm-1
```

The executions per second are `execs_per_sec` in the `fuzzer_stats` file of each run.
