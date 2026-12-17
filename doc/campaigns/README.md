# Smoke campaign

A smoke campaign runs real `afl-fuzz` runs with the mutator in Docker. Its
result is a comparison point for a later change. This folder holds the
results.

A campaign is a quick engineering check. By default, it does one run for
each setup, so it gives no statistics over many trials. A small difference
between two results can be noise.

## How it works

![The campaign flow](../images/campaign-flow.svg)

`campaign/run-campaign.sh` does steps 1 to 4:

1. It builds the image of `campaign/Dockerfile`: AFL++ at a fixed commit,
   the three targets, their source coverage builds, and the sample
   harnesses. The image also holds three mutator builds: JavaScript `.g4`,
   Ruby `.g4`, and `ruby.json`.
2. A first container downloads the JavaScript test suites into the Docker
   volume, once for each volume. This step needs the network. Then the
   container of the campaign makes the seed sets (see [Seeds](#seeds)).
3. The container of the campaign runs the runs. By default, it has no
   network, so a seed or an output cannot send packets.
4. The result folder gets `versions.txt` first, the folder of each run when
   the run ends, and the report in `README.md` last.

Steps 5 and 6 are later commands: see
[Replay the queues](#replay-the-queues) and
[Compare the tools](#compare-the-tools).

The mutator comes from one git commit (`--ref`), not from the working tree.
The campaign tools come from the working tree: the scripts, the Python
package, the harnesses, the seed sets, and the proof files. The script warns
if the working tree has changes.

The work data stays in a Docker volume, because a bind mount on macOS is
slow. On a Linux host, the container writes the result files as root, and
the script gives them to the user at the end. Each run starts the target in
its own folder,
`runs/<UTC time>/<run>/work` in the volume, because some seeds write files
(see [ruby-seeds.md](../ruby-seeds.md#files-that-seeds-write)).

## What a campaign runs

| Run | Target | Mode |
|---|---|---|
| `js-custom` | JerryScript v3.0.0 | the custom mutator only (`AFL_CUSTOM_MUTATOR_ONLY=1`) |
| `js-mixed` | JerryScript v3.0.0 | the custom mutator and the AFL++ stages |
| `ruby-custom` | mruby 4.0.0 | the custom mutator only |
| `ruby-mixed` | mruby 4.0.0 | the custom mutator and the AFL++ stages |
| `js-status`, `ruby-status`, `qjs-status` | the sample harness of the target | the custom mutator only, with the harness results |
| `qjs-custom`, `qjs-mixed` | QuickJS 2021-03-27 (commit `2788d71e`) | as `js-custom` and `js-mixed` |

The first four runs are the default runs. Select the other runs with
`--runs`. The JavaScript and QuickJS runs use the JavaScript `.g4` grammar.

The targets are `jerry shims.js @@` (see
[javascript-seeds.md](../javascript-seeds.md)), `mruby @@` (see
[ruby-seeds.md](../ruby-seeds.md)), and `qjs --script -I shims.js @@`. A
status run uses the sample harness of its target. The harness reports the
result of each run to the mutator (see
[harness-status.md](../harness-status.md)), so the report shows the
validity of each stage. With `--harness status`, the mixed runs and the
AFL++ runs with a dictionary also use the status harness. QuickJS is a
held-out target: use it to check a change, not to tune one.

The campaign can also run the other fuzzers (see
[baselines.md](../baselines.md)):

- AFL++ with a dictionary of the grammar: `js-afl-dict`, `ruby-afl-dict`,
  and `qjs-afl-dict`.
- Nautilus: `js-nautilus`, `ruby-nautilus`, and `qjs-nautilus`.
- Fuzzilli: `js-fuzzilli` and `qjs-fuzzilli`, and with the seeds,
  `js-fuzzilli-seeded` and `qjs-fuzzilli-seeded`. `v8-fuzzilli` runs on d8
  of `--v8-image` (see [Other fuzzers](../baselines.md)).

Each run fuzzes for 4 hours by default. Each AFL++ run uses
`afl-fuzz -t 1000`. Each mutator run writes a statistics line every 60 s
(`GRAMMAR_MUTATOR_STATS_SECONDS=60`, see
[statistics-file.md](../statistics-file.md)). AFL++ and the mutator use
their defaults for all other settings (see [settings.md](../settings.md)).
At the pinned commit, the AFL++ defaults include the deterministic stage.
So the mixed runs also have the `flip`, `arith`, and `int` stages.

## Requirements

- Docker. On macOS, Docker Desktop with 16 GB of memory.
- About 1.2 GB of disk space in the Docker volume for the test suites, and
  more for the AFL++ output folders.
- 16 hours for the four default runs, or 4 hours with `--parallel`. On
  macOS, the script runs `caffeinate -i`. A closed lid can still put a
  laptop to sleep.
- On a Linux host, set `core_pattern` to `core` before a campaign:

  ```bash
  echo core | sudo tee /proc/sys/kernel/core_pattern
  ```

  With a `|` value, the kernel starts a program at each crash, and AFL++
  waits for it. On Ubuntu, apport sets this value again at each boot.
- Do not do other heavy work during a campaign. It can move a run to a slow
  core.

## How to run a campaign

```bash
campaign/run-campaign.sh
```

Run `campaign/run-campaign.sh --help` for the full text of each option. The
help text also tells which options cannot go together. An option name links
to its section.

| Option | Default | Effect |
|---|---|---|
| `--seconds N` | 14400 | The time of each run in seconds. |
| `--runs LIST` | `js-custom,js-mixed,ruby-custom,ruby-mixed` | The runs, separated by commas. |
| [`--repeat N`](#repeat-the-runs) | 1 | Run each run N times. |
| `--only LIST` | all | Run only these runs of the selection, by result folder name. |
| `--ref REF` | `HEAD` | The git commit of the mutator. |
| [`--parallel CPUS`](#run-the-runs-at-the-same-time) | off | Run the runs at the same time, one CPU for each run. |
| `--cpuset-cpus LIST` | all CPUs | The CPUs of the container (`docker run --cpuset-cpus`). |
| [`--new-seed-sets`](#make-new-seed-sets) | off | Make new seed sets. |
| `--allow-network` | off | Give the container of the runs the default Docker network. |
| [`--ruby-seeds SET`](#seeds) | `mruby` | The Ruby seed set: `mruby` or `generated`. |
| [`--ruby-grammar G`](#the-ruby-grammar) | `g4` | The grammar of the Ruby mutator: `g4` or `json`. |
| `--build-only` | off | Build the images that the runs need, and stop. |
| `--no-build` | off | Do not build the images. Use the images of the mutator commit as they are, for example images from a registry. Stop if an image is missing. Not with `--build-only`. |
| `--jobs N` | the CPU count | The make jobs of the builds in the images. |
| `--volume NAME` | `grammar-mutator-campaign` | The Docker volume of the work data. |
| `--out DIR` | `doc/campaigns/<UTC date>` | The result folder. A default name that exists gets `-2`, `-3`, and so on. |
| `--aflpp-commit SHA` | the `AFLPP_COMMIT` of `campaign/Dockerfile` | The AFL++ commit of the image, as 40 hex characters. |
| `--harness H` | `shell` | The target of the mixed runs and the AFL++ runs with a dictionary: `shell` or `status`. |
| `--engine-build B` | `campaign` | The engines of the status runs: `campaign` (the versions of the comparison), `upstream`, or `upstream-san` (the bug lane: today's upstream engines, plain or with the sanitizers; see [Bug Lane](../triage.md#bug-lane)). |
| `--upstream-seed-sets` | off | The bug lane only: the qjs and v8 runs take the seed sets of their upstream builds (see [Seed Sets of the Upstream Builds](../triage.md#seed-sets-of-the-upstream-builds)). |
| `--v8-flags LIST` | none | The bug lane only: more V8 flags for the `v8-status` runs, as `--name` or `--name=value` items separated by commas (the variable `GM_V8_FLAGS` of the V8 harness; see [V8](../v8.md)). The triage of the campaign replays the v8 inputs with the same flags. |
| `--afl-timeout MS` | 1000 | The `afl-fuzz -t` of each AFL++ run, and the time limit of the validity check. |
| `--mixed-dict` | off | Give each mixed run the grammar dictionary (`afl-fuzz -x`). |
| `--mixed-no-det` | off | Give each mixed run `afl-fuzz -z` (no deterministic stage). |
| `--afl-dict-no-det` | off | Give each AFL++ run with a dictionary `afl-fuzz -z`. |
| [`--seed-count N`](#seed-subsets) | all seeds | Use only the first `N` seeds of each set. |
| [`--seed-max-bytes N`](#size-limit-of-a-seed) | no limit | Leave out the seeds of more than `N` bytes. |
| [`--token-dict`](#target-dictionary) | off | Give the runs a dictionary of each target. |
| [`--donor-snippets`](#donor-snippets) | off | Give each mutator run the donor snippets of its target. |
| [`--validity`](../validity/README.md) | off | Run the validity check in place of the runs. |
| `--validity-targets LIST` | all targets | The targets of the validity check, for example `js,ruby`. |
| [`--replay DIR`](#replay-the-queues) | off | Replay the queues of the result `DIR` on the coverage builds. |
| [`--triage DIR`](../triage.md) | off | Replay the AFL++ crash files of the results below `DIR` on the sanitizer builds, and group the reports. |
| [`--resume`](#resume-a-stopped-campaign) | off | Continue the stopped campaign in the folder of `--out`. |
| [`--fuzzilli-seed-sample N`](../baselines.md#seeded-runs) | all seeds | Import only a fixed sample of `N` seeds into the seeded Fuzzilli runs. |
| [`--fuzzilli-max-instructions N`](../baselines.md#seeded-runs) | 10000 | Leave out the seed programs of more than `N` FuzzIL instructions (`0`: no limit). |
| [`--fuzzilli-import-mode MODE`](../baselines.md#seeded-runs) | `default` | The corpus import mode of Fuzzilli: `default`, `unminimized`, or `full`. |
| [`--env NAME=VALUE`](../settings.md) | none | Set a mutator setting for each run, once for each name. |

`--help` lists the names that `--env` takes. A path is a path in the
container, for example a file of the mutator commit under `/opt/gm-js/`.

A failed run does not stop the next run. A run that does not stop in time,
for example with a mutator that hangs, gets SIGINT at its planned time plus
1 hour. This time counts from the start of `afl-fuzz`. SIGKILL comes 60 s
later.

Ctrl-C, `docker stop grammar-mutator-campaign`, or a closed terminal stops
the current step. The campaign then collects the current run and writes the
report. A campaign that stops before its first run leaves no result folder.
Only one campaign can use a volume at a time.

### Run the runs at the same time

With `--parallel`, the runs go at the same time, each on its own CPU
(`afl-fuzz -b`, or `taskset` for Nautilus and Fuzzilli). The n-th CPU of
the list goes to the n-th selected run, in the run order of `--help`. With
`--repeat`, each repeat counts.

Choose the CPUs with care:

- Use one CPU on each physical core. Two CPUs of one core share the core,
  so both runs get slower.
- Put the same number of runs on each L3 cache.
- Do not use CPU 0. It gets the most interrupts.

`lscpu -e` shows the core (`CORE`) and the L3 cache (the last number of
`L1d:L1i:L2:L3`) of each CPU.

The time of a run starts after its dry run, so the JavaScript runs start
and stop later. The runs at the same time share the L3 cache and the
memory. So compare a run only with a run of the same run mode. Do not use
`--parallel` on macOS: a CPU of the Docker VM can move between the
performance cores and the efficiency cores.

### Repeat the runs

A test of a mutator change needs more than one run of each setup.
`--repeat N` runs each selected run N times. Repeat i of a run has its own
result folder, `<run>-<i>`. For example, this command runs two repeats of
each status run for 1 hour, each on its own CPU:

```bash
campaign/run-campaign.sh --runs js-status,ruby-status --repeat 2 \
  --seconds 3600 --cpuset-cpus 1,2,4,5 --parallel 1,2,4,5
```

### Run one run again

To run one run again, for example after a failure, give the old result
folder and the run. The run replaces its folder:

```bash
campaign/run-campaign.sh --out doc/campaigns/<date> --runs js-mixed
```

In a parallel campaign, also give the CPU of the run, for example
`--parallel 4`. The report notes a run of another run mode or mutator commit
than `versions.txt`.

### Resume a stopped campaign

`--resume` continues a campaign after a stop of the machine or of the
container. Give the options of the stopped campaign again, with its `--out`.
Give `--ref` with the `mutator_commit` of `versions.txt`, because `HEAD` can
be a newer commit:

```bash
campaign/run-campaign.sh --runs ruby-custom --seconds 3600 \
  --ref <mutator_commit> --out doc/campaigns/<date> --resume
```

The script stops if an option of the runs is not the option of the stopped
campaign. `--only`, `--parallel`, and `--cpuset-cpus` can change. The script
compares `--v8-image` only if the `command` line of `versions.txt` has it (an
older campaign did not record it). If the
default AFL++ commit of `campaign/Dockerfile` changed, give
`--aflpp-commit` with the old commit. For each run, the container does one
of these steps:

- A run that ended by itself stays as it is.
- A stopped AFL++ run continues from its output folder with
  `afl-fuzz -i -`, for the time that is left. AFL++ writes `fuzzer_stats`
  every 60 s, so the run can fuzz up to 60 s more for each stop. A stop of
  the machine can cut the file `fastresume.bin` short, and AFL++ then
  stops at the resume. So the script removes a cut file first (`gzip -t`),
  and AFL++ calibrates the queue again.
- A stopped Nautilus or Fuzzilli run continues as
  [baselines.md](../baselines.md#resumed-runs) tells.
- A run with no fuzz time starts again.

The mutator starts its statistics again (see
[statistics-file.md](../statistics-file.md#resumed-runs)).

### Disk space

The volume keeps the AFL++ output folders of each campaign in
`runs/<UTC time>/`, and each mutator commit adds an image. To see the
space, run `docker system df -v`. To free it, remove the volume
`grammar-mutator-campaign` and the old images of `grammar-mutator-campaign`
and `grammar-mutator-baselines`.

## Seeds

The seed sets are in `campaign/seeds/`. Two campaigns with the same seed
sets can be compared.

| File | Seed set |
|---|---|
| `javascript.txt` | The JavaScript seeds of the test suites (see [javascript-seeds.md](../javascript-seeds.md)). |
| `quickjs.txt` | The seeds of `javascript.txt` that QuickJS runs with no error. |
| `ruby.txt` | The default Ruby seeds: the tests and benchmarks of mruby 4.0.0 (see [ruby-seeds.md](../ruby-seeds.md)). |
| `ruby-generated/` | The Ruby seeds of the grammar generator (`--ruby-seeds generated`). |
| `hashes.txt` | The SHA-256 of each seed set and of `shims.js`. |

The campaign makes the seeds with the seed recipes, and keeps the named
seeds. The JavaScript and QuickJS runs also get the tree files of their
seeds from `grammar_parser-javascript` of the mutator build. The Ruby runs
get no tree files, so the mutator parses each seed.

A change of a seed recipe or of `shims.js` can change the content behind
the same names. So the campaign compares the hashes with `hashes.txt`. If a
hash is different, the campaign stops before the first run. Then make new
seed sets.

### Seed subsets

`--seed-count N` starts the runs from a small seed set, so that the
coverage comes from the fuzzer and not from the seeds:

```bash
campaign/run-campaign.sh --runs js-status,js-afl-dict,js-fuzzilli-seeded --seed-count 100
```

The rule is fixed, and it uses only the content of the seeds:

1. Sort the seeds of a set by the SHA-256 of their content, as hex text, in
   ascending order. A tie goes by the file name.
2. Keep the first `N` seeds. An `N` larger than the set keeps the whole set.

So a larger `N` gives a set that holds each smaller set. The campaign checks
the hashes of the full sets first. Then it replaces the seed folder of each
target with its subset. Each step that reads the seeds gets the subset: the
seeded runs of all tools, the tree files, the validity check, and the
replay. `--resume` and `--replay` take the value from the result folder.

#### Size limit of a seed

`--seed-max-bytes N` leaves out the seeds of more than `N` bytes, for all
tools. A very large seed takes a long time in each run, because AFL++
fuzzes each seed in turn. The limit applies before `--seed-count`, and the
same steps get these seeds. The hashes in `versions.txt` stay the hashes of
the full sets. `seeds-left-out.txt` in the result folder names the seeds
that the limit leaves out. The campaign stops if the limit leaves no seed in
a set. `versions.txt` holds the lines `seed_count` (`N` or `all`) and
`seed_max_bytes` (`N` or `none`). With a limit, the line
`seed_left_out: js=A qjs=B ruby=C` gives the number of seeds that it leaves
out of each target. With `--upstream-seed-sets`, the line also has `v8=D`.

The subset tool also runs alone. It prints the number of copied files:

```bash
python -m grammar_mutator.campaign.collect subset SRC DEST COUNT [--max-bytes N] [--left-out FILE]
```

`COUNT` can be `all`. `--left-out FILE` writes the names of the files over
the limit to `FILE`. A limit that leaves no file gives the exit status 3.

### Make new seed sets

```bash
campaign/run-campaign.sh --new-seed-sets
```

The option makes new sets, uses them for the campaign, and writes them to
`seed-sets/` in the result folder:

- JavaScript: the `filter` step of the seed recipe keeps the seeds that
  JerryScript runs. Then `afl-cmin` makes the smallest set with the same
  coverage.
- QuickJS: the `filter` step keeps the seeds of the new JavaScript set that
  QuickJS runs.
- Ruby (`ruby.txt`): the `filter` step of the Ruby seed recipe keeps the
  seeds that mruby runs with no error in 1 s.
- Ruby (`ruby-generated/`): `grammar_generator-ruby 100 1000` with the
  random seed 1.

To keep the new sets, copy `javascript.txt`, `quickjs.txt`, `ruby.txt`,
`ruby-generated/`, and `hashes.txt` to `campaign/seeds/`. Then commit them.
New seed sets start a new baseline: do not compare a result with a result
of other seed sets. The filter and `afl-cmin` use time limits, so a second
pass gives a different JavaScript set.

`quickjs.txt` comes from the `filter` step of the JavaScript seed recipe
(see [javascript-seeds.md](../javascript-seeds.md#filter)), with
`--cmd '/opt/quickjs-2788d71e/qjs --script -I {shims} {seed}'` and
`-j $(nproc)`. To make only this list again, run this step in the image on
the full JavaScript seeds of a campaign volume. Then run
`grammar_mutator.campaign.collect hashes` to write `hashes.txt` again. The
filter has a time limit of 1 s for each seed. So a second pass on a loaded
machine can give a different list.

## Target dictionary

With a small seed set, the test cases hold few names of the builtin
functions of a target, for example `clz32` or `each_with_index`.
`--token-dict` makes a dictionary of these names for each target, from the
strings of the target program. It also adds the standard literal texts of
the language:

```bash
campaign/run-campaign.sh --runs js-status,js-mixed,js-afl-dict --seed-count 100 --token-dict
```

Before the first run, the tool `grammar_mutator.grammar.token_dict` makes
the dictionary of each target, if a run uses it. It reads the strings of
the status harness of the target, which holds the engine. It runs no
program, and it uses no seed, no coverage, and no result of a run. The
names, without the terminals of the grammar, go to these token keys:

| Target | Names | Standard texts (see [grammars/standard-texts](../../grammars/standard-texts/README.md)) |
|---|---|---|
| JavaScript, QuickJS | `<Identifier>` | `<RegularExpressionLiteral>`, `<StringLiteral>` |
| Ruby | `<IDENTIFIER__type>`, `<CONSTANT__type>` | none for now |

Each run gets the dictionary like this:

- Each mutator run gets `token-dict.json` of its target as the setting
  `TOKEN_DICT` (see [mutations.md](../mutations.md#token-stage)). A Ruby run
  with `--ruby-grammar json` gets none, because the JSON grammar has no
  token key.
- Each mixed run and each AFL++ run with a dictionary also gets
  `names.dict`, the same texts as an AFL++ dictionary. It comes as an
  `afl-fuzz -x`, after the grammar dictionary if the run has one.
  `names.dict` leaves out each text of more than 128 bytes, because AFL++
  drops it.
- The Nautilus and Fuzzilli runs get nothing.

The result folder of each run keeps `token-dict.json` and `names.dict`.

## Donor snippets

With a small seed set, the test cases also hold few calls of the builtin
functions. `--donor-snippets` runs the tool `grammar_mutator.donors.reflect`
in the status harness of each target of a mutator run, before the first
run. The tool writes one small call for each builtin function that it finds
by reflection, and some other snippets (see
[donor-snippets.md](../donor-snippets.md)). Each mutator run gets the
snippets of its target as the setting `DONOR_DIR`. The other fuzzers get
nothing, so report this input gain apart when you compare the tools.

## Replay the queues

Each run keeps its corpus in `queue.tar.gz` in its run folder. `--replay`
replays the queues of a finished campaign on the source coverage builds of
the image:

```bash
campaign/run-campaign.sh --replay /path/to/campaign-result --ref <mutator commit> \
  --cpuset-cpus 2,4,5,8
```

Give the mutator commit of the campaign with `--ref`, so that the image
comes from the cache. The replay makes the seed sets again, so the campaign
must have used the seed sets of `campaign/seeds`. Also give the
`--ruby-seeds` of the campaign. The script stops if a seed hash or the Ruby
seed set is not the one of the campaign. The reports go to `DIR/coverage`,
or to `--out`. [coverage.md](../coverage.md) tells the coverage builds, the
steps of the replay, and the reports.

A committed result has no queue archive, because Git ignores it. Keep the
result folders with the archives on a local disk, for example with `--out`
outside the repository.

## Compare the tools

After the replay, one command compares the tools of a campaign:

```bash
uv run python -m grammar_mutator.campaign.compare /path/to/campaign-result \
  [--subject js-mixed,ruby-mixed] [--margin 1.0] [--json out.json]
```

It reads `coverage.json` of each run in the newest replay folder
(`coverage`, `coverage-2`, and so on), or in `DIR/<run>/` without one. It
prints Markdown, and `--json` also writes the data. The target of a run is
the part of its name before the first `-`, and the tool is the rest. The
subject is the `mixed` run of each target, unless `--subject` names other
runs. The command exits with 1 if a `--subject` run has no reports, or if
the reports of one target give different reachable regions.

For each target, the report has:

- A table of the included regions of each run: the median, the lowest, the
  highest, and the median above the seeds. The row `seeds` gives the seed
  set, and a line gives the reachable regions.
- The columns A12 and p. A12 (Vargha-Delaney) is the chance that a subject
  run covers more than a run of the tool, and a tie counts half. p is the
  exact two-sided Mann-Whitney U p-value, or `n/a` for more than 10 runs.
- The verdict: `met` if every subject run covers more regions than every
  run of each other tool. Also, the subject median must lead the best other
  median by at least `--margin` points of the reachable regions. Fewer than
  3 runs of a tool give no verdict.
- For each other tool, the 20 files where it covers more than the subject,
  each with its 3 largest functions. The value of a function is its highest
  covered regions in a tool run minus the highest in a subject run. Only a
  value above 0 counts.

## The Ruby grammar

The image builds the Ruby mutator from two grammars: the Ruby `.g4`
grammar of `grammars/g4/ruby/` (in `/opt/gm-ruby-g4`) and
`grammars/ruby.json` (in `/opt/gm-ruby`). `--ruby-grammar` selects the
build of the Ruby runs and of the validity check. `versions.txt` names the
grammar. The default is `g4`, because its runs found about five times as
many new edges as the `ruby.json` runs (see
[customizing-grammars.md](../customizing-grammars.md#the-ruby-g4-grammar)).

The repository does not hold the Ruby `.g4` files, because upstream gives
no license. The image build fetches them with the fetch module of the
mutator commit (`grammar_mutator.grammar.fetch_g4`), which checks the
SHA-256 of each file. The generated Ruby seed set always comes from the
`ruby.json` build.

## What a result folder holds

- `README.md`: a hand-written part, and a generated part between two marker
  lines.
- `platform.txt`: the host system and CPU, the CPUs and memory of Docker,
  `core_pattern`, and the CPU frequency settings.
- `versions.txt`: the versions and the settings of the campaign, for
  example the commits, the image ID, the command, and the seed hashes.
- One folder for each run, or for each repeat:
  - `run.txt`: the start, the seed and tree counts, the run mode, the CPU,
    the mutator commit, and the counts at the end.
  - `fuzzer_stats`, `plot_data`, and `grammar_mutator_stats`.
  - `queue.tar.gz`: the files of the queue (`queue/<name>`), with no tree
    files, for the replay.
  - `crashes.tar.gz`: the crash files, if the run has some. Git ignores the
    file, so the crash files stay private.
  - `afl-fuzz-end.txt`: the end of the AFL++ output, if the run failed.
  - `grammar.dict`, `token-dict.json`, and `names.dict`, if the run has
    them.
  - For a Nautilus or Fuzzilli run, other files (see
    [baselines.md](../baselines.md#result-files)).
- `seed-sets/`, `seeds-left-out.txt`, and the `donor-snippets-<target>`
  files, with the options that make them.
- `coverage/`: the reports of `--replay`.

The module `grammar_mutator.campaign.report` writes the generated part at
the end of a campaign. To write it again, for example after you edit the
hand-written part:

```bash
uv run python -m grammar_mutator.campaign.report doc/campaigns/<date>
```

Add `--check` to see if the file is up to date. `make test-python` checks
each committed result. Do not edit the generated part by hand.

## How to compare two results

Compare two results only if most lines of their `versions.txt` files have
the same values. These lines can be different: `mutator_ref`,
`mutator_commit`, `working_tree`, `tools_commit`, `image_id`, `command`,
`work_folder`, `resume`, and the `env_` lines. The `env_` lines are the
mutator settings, so a difference shows the effect of the settings. The
`run_mode`, `seed_count`, and `seed_max_bytes` lines must be the same.
`platform.txt` must show the same machine with the same settings.

With `-t`, AFL++ skips a seed that times out. So a slower CPU can change
the seeds of a run, while the seed hashes stay the same. Look at the seeds
that timed out (`seed_timeouts` in `run.txt`) before you compare two runs.

The generated part has tables of the runs, the repeats, and the other
fuzzers. It also has tables of the coverage over time, the finds by stage,
the validity by stage, the stage weights, and the parse cache. The
[statistics file](../statistics-file.md) gives the values of the last three.

## Results

These results used the generated Ruby seed set and `ruby.json`. Do not
compare their Ruby runs with newer Ruby runs.

- [2026-11-29](2026-11-29/README.md): the first baseline (release 1.3.0).
- [2026-11-29-2](2026-11-29-2/README.md): at most 100 mutations of each kind.
- [2026-11-29-3](2026-11-29-3/README.md): also at most 100 trimming steps.
- [2026-12-01](2026-12-01/README.md): the first baseline on a Linux host.
- [2026-12-01-2](2026-12-01-2/README.md): 2026-11-29-3 on the Linux host.
- [2026-12-02](2026-12-02/README.md): the `TRIMMING_STEPS` choice, 100 steps.
- [2026-12-02-2](2026-12-02-2/README.md): 200 trimming steps.
- [2026-12-02-3](2026-12-02-3/README.md): 100 trimming steps and 100 mutations.
- [2026-12-02-4](2026-12-02-4/README.md): 200 trimming steps and 100 mutations.
