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
slow. Each run starts the target in its own folder,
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
  `js-fuzzilli-seeded` and `qjs-fuzzilli-seeded`.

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
| `--jobs N` | the CPU count | The make jobs of the builds in the images. |
| `--volume NAME` | `grammar-mutator-campaign` | The Docker volume of the work data. |
| `--out DIR` | `doc/campaigns/<UTC date>` | The result folder. A default name that exists gets `-2`, `-3`, and so on. |
| `--aflpp-commit SHA` | the `AFLPP_COMMIT` of `campaign/Dockerfile` | The AFL++ commit of the image, as 40 hex characters. |
| `--harness H` | `shell` | The target of the mixed runs and the AFL++ runs with a dictionary: `shell` or `status`. |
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
`L1d:L1i:L2:L3`) of each CPU. On a Ryzen 5 3600X, CPU n and CPU n+6 are one
core. CPUs 0 to 2 share one L3 cache, and CPUs 3 to 5 share the other. This
command puts one JavaScript run and one Ruby run on each L3 cache, and
keeps CPUs 0 and 3 free:

```bash
campaign/run-campaign.sh --parallel 1,4,2,5
```

The time of a run starts after its dry run, so the JavaScript runs start
and stop later. The runs at the same time share the L3 cache and the
memory. So compare a run only with a run of the same run mode. Do not use
`--parallel` on macOS: a CPU of the Docker VM can move between the
performance cores and the efficiency cores.

### Repeat the runs

A test of a mutator change needs more than one run of each setup.
`--repeat N` runs each selected run N times. Repeat i of a run has its own
result folder, `<run>-<i>`. For example, this command runs two repeats of
each status run for 1 hour, each on its own core:

```bash
campaign/run-campaign.sh --runs js-status,ruby-status --repeat 2 \
  --seconds 3600 --cpuset-cpus 1,2,4,5 --parallel 1,2,4,5
```

### Run one run again

To run one run again, for example after a failure, give the old result
folder and the run:

```bash
campaign/run-campaign.sh --out doc/campaigns/<date> --runs js-mixed
```

The run replaces its folder. The report notes a run of another mutator
commit or run mode than `versions.txt`. In a parallel campaign, give the
CPU of the run again, for example `--parallel 4`. The run then runs alone,
so the report notes another run mode.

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
campaign. `--only`, `--parallel`, and `--cpuset-cpus` can change. If the
default AFL++ commit of `campaign/Dockerfile` changed, give
`--aflpp-commit` with the old commit. For each run, the container does one
of these steps:

- A run that ended by itself stays as it is.
- A stopped AFL++ run continues from its output folder with
  `afl-fuzz -i -`, for the time that is left. AFL++ writes `fuzzer_stats`
  every 60 s, so the run can fuzz up to 60 s more for each stop.
- A stopped Nautilus or Fuzzilli run continues as
  [baselines.md](../baselines.md#resumed-runs) tells.
- A run with no fuzz time starts again.

The mutator starts its statistics again (see
[statistics-file.md](../statistics-file.md#resumed-runs)).

### Disk space

The volume keeps the AFL++ output folders of each campaign in
`runs/<UTC time>/`, and each mutator commit adds an image. To see the
space, run `docker system df -v`. To remove the output folders of the old
campaigns, the work data, or the old images:

```bash
docker run --rm -v grammar-mutator-campaign:/work ubuntu:24.04 \
  sh -c 'rm -rf /work/runs/*'
docker volume rm grammar-mutator-campaign
docker images --format '{{.Repository}}:{{.Tag}}' grammar-mutator-campaign \
  | xargs docker rmi
docker images --format '{{.Repository}}:{{.Tag}}' grammar-mutator-baselines \
  | xargs docker rmi
```

On a Linux host, the container writes its files as root. At the end, the
script gives the files of the campaign to the user who runs it.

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

The results before 2026-12-07 used the generated Ruby set and `ruby.json`.
Do not compare their Ruby runs with newer Ruby runs.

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
a set.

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

### Make the QuickJS list again

To make only the QuickJS list and `hashes.txt` again from the committed
sets, run the `filter` step and the `hashes` step in the image. `IMAGE` is
the image of a campaign. `VOLUME` is the volume of a campaign with the
committed sets and with all seeds (no `--seed-count` and no
`--seed-max-bytes`):

```bash
PY="uv run --project /opt/campaign/python --frozen --no-default-groups --quiet python"
docker run --rm -v VOLUME:/work IMAGE sh -c "
  rm -rf /work/qjs-kept
  $PY -m grammar_mutator.seeds.javascript filter -j \$(nproc) \
    --cmd '/opt/quickjs-2788d71e/qjs --script -I {shims} {seed}' \
    --shims /work/seeds/shims.js /work/seeds/js /work/qjs-kept >&2
  ls /work/qjs-kept | LC_ALL=C sort" > campaign/seeds/quickjs.txt
docker run --rm -v VOLUME:/work IMAGE sh -c "
  $PY -m grammar_mutator.campaign.collect hashes /work/seeds/js \
    /work/seeds/ruby-mruby /work/seeds/ruby-generated /work/seeds/shims.js \
    /work/qjs-kept" > campaign/seeds/hashes.txt
```

`-j $(nproc)` gives one run for each CPU of the container. The default of
`-j` counts all CPUs of the host, and more runs give more timeouts.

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
the dictionary of each target, if a run uses it. The tool reads the status
harness of the target, because the harness holds the engine. It runs no
program, and it uses no seed, no coverage, and no result of a run:

1. It reads the strings of the `.rodata` sections of the ELF file. A string
   has 2 to 64 printable ASCII characters, with NUL bytes around it.
2. For each token key of the target, it keeps each string that the pattern
   of the key matches from its start to its end.
3. It removes each string that is a terminal of the grammar of the mutator
   build, because a keyword is not a name.
4. It adds the standard literal texts of the language (see
   [grammars/standard-texts](../../grammars/standard-texts/README.md)). Only
   JavaScript has a file for now.

| Target | Token key | Pattern |
|---|---|---|
| JavaScript, QuickJS | `<Identifier>` | `[A-Za-z_$][A-Za-z0-9_$]*` |
| Ruby | `<IDENTIFIER__type>` | `[a-z_][A-Za-z0-9_]*[?!]?` |
| Ruby | `<CONSTANT__type>` | `[A-Z][A-Za-z0-9_]*` |

The tool does not find a name that the linker keeps only as the end of a
longer string. For example, `prototype` is not in the JerryScript
dictionary.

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
`--ruby-seeds` of the campaign. The reports go to `DIR/coverage`, or to
`--out`. [coverage.md](../coverage.md) tells the coverage builds, the steps
of the replay, and the reports.

A committed result has no queue archive, because Git ignores it. Keep the
result folders with the archives on a local disk, for example with `--out`
outside the repository.

## Compare the tools

A campaign can run several tools on a target, with repeats. After the
replay, one command compares the tools:

```bash
uv run python -m grammar_mutator.campaign.compare /path/to/campaign-result \
  [--subject js-mixed,ruby-mixed] [--margin 1.0] [--json out.json]
```

The command reads `coverage.json` of each run in the newest replay folder
(`coverage`, `coverage-2`, and so on), and prints Markdown. Without a replay
folder, it reads `DIR/<run>/`. The first line of the output names the
folder. `--json` also writes the data to a file.

The target of a run is the part of its name before the first `-`. The tool
is the rest, for example `mixed` or `afl-dict`. The subject is the `mixed`
run of each target, unless `--subject` names other runs. The command exits
with 1 if a `--subject` run has no reports. It also exits with 1 if two
reports of one target give different reachable regions.

For each target, the report has:

- A table of the included regions of each run, with the median, the lowest,
  and the highest run. It also gives the median regions above the seeds,
  and the row `seeds` for the seed set.
- The columns A12 and p, which compare the subject with each tool. A12 is
  the Vargha-Delaney measure: the chance that a subject run covers more than
  a run of the tool. A tie counts half. p is the exact two-sided
  Mann-Whitney U test p-value, or `n/a` for more than 10 runs.
- The reachable regions: the included total of the coverage build.
- The verdict. It is `met` if every run of the subject covers more regions
  than every run of each other tool. Also, the median of the subject must
  lead the best other median by at least `--margin` points of the reachable
  regions. A target with fewer than 3 runs of a tool gets no verdict.
- For each other tool, the 20 files where it covers more than the subject.
  For each function, the value is the highest covered regions in a run of
  the tool minus the highest in a run of the subject. Only positive values
  count. The table gives the sum for each file and its 3 largest functions.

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
SHA-256 of each file. A mutator commit with neither the files nor the
module gets no `.g4` build. Its Ruby runs use `ruby.json`, also with
`--ruby-grammar g4`. To compare such a commit with a newer commit, give
`--ruby-grammar json` to both campaigns. The generated Ruby seed set always
comes from the `ruby.json` build.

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

- [2026-11-29](2026-11-29/README.md): release 1.3.0, the committed seed
  sets, and the AFL++ defaults. This is the first baseline.
- [2026-11-29-2](2026-11-29-2/README.md): as 2026-11-29, but at most 100
  mutations of each kind for each queue entry.
- [2026-11-29-3](2026-11-29-3/README.md): as 2026-11-29-2, and also at most
  100 trimming steps.
- [2026-12-01](2026-12-01/README.md): the first baseline on a Linux host
  with an AMD Ryzen 5 3600X, with the four runs at the same time. Do not
  compare it with the results above.
- [2026-12-01-2](2026-12-01-2/README.md): as 2026-11-29-3, on the machine
  of 2026-12-01.
- [2026-12-02](2026-12-02/README.md): the first of four campaigns that
  choose the default of `TRIMMING_STEPS`, with at most 100 trimming steps.
  Its README compares the four results.
- [2026-12-02-2](2026-12-02-2/README.md): as 2026-12-02, but at most 200
  trimming steps.
- [2026-12-02-3](2026-12-02-3/README.md): as 2026-12-02, and also at most
  100 mutations of each kind for each queue entry.
- [2026-12-02-4](2026-12-02-4/README.md): as 2026-12-02-3, but at most 200
  trimming steps.
