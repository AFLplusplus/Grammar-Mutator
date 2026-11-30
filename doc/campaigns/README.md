# Smoke campaign results

This folder holds the results of the smoke campaign. A smoke campaign runs
real `afl-fuzz` runs with the mutator. A result is a comparison point for a
later change.

A campaign is a quick engineering check. It does one run for each setup, so
it gives no statistics over many trials. A small difference between two
results can be noise.

## What a campaign runs

The campaign runs four runs, one after another:

| Run | Target | Grammar | Mode |
|---|---|---|---|
| `js-custom` | JerryScript v3.0.0 | JavaScript `.g4` | `AFL_CUSTOM_MUTATOR_ONLY=1` |
| `js-mixed` | JerryScript v3.0.0 | JavaScript `.g4` | the custom mutator and the AFL++ stages |
| `ruby-custom` | mruby 4.0.0 | `ruby.json` | `AFL_CUSTOM_MUTATOR_ONLY=1` |
| `ruby-mixed` | mruby 4.0.0 | `ruby.json` | the custom mutator and the AFL++ stages |

Each run fuzzes for 4 hours by default, so a full campaign takes 16 hours.
Before the time starts, AFL++ runs each seed a few times (about 5 minutes
for the JavaScript seeds), and the campaign parses the JavaScript seeds into
trees once (about 5 minutes). Each run uses `-t 1000` and
`GRAMMAR_MUTATOR_STATS_SECONDS=60` (see the Statistics File section of the
main `README.md`). AFL++ and the mutator use their defaults for all other
settings. At the pinned AFL++ commit, the defaults include the deterministic
stage of AFL++, so the mixed runs also have the `flip`, `arith`, and `int`
stages. `AFL_CUSTOM_MUTATOR_ONLY` turns this stage off in the custom runs.

The targets are `jerry shims.js @@` (see
[javascript-seeds.md](../javascript-seeds.md)) and `mruby @@` (see
[sample-fuzzing-targets.md](../sample-fuzzing-targets.md)).

## How it works

`campaign/run-campaign.sh` does these steps:

1. It builds the Docker image of `campaign/Dockerfile`. The image holds
   AFL++ at a fixed commit, the two targets with AFL++ instrumentation, and
   two builds of the mutator. The mutator comes from one git commit
   (`--ref`, default `HEAD`), not from the working tree. The script warns if
   the working tree has changes. The campaign scripts come from the working
   tree.
2. It writes `versions.txt` to the result folder.
3. It starts the container. The container makes the seeds, runs the runs,
   and writes the report.

The work data (the JavaScript test suites, the seeds, and the AFL++ output
folders) stays in a Docker volume, because a bind mount on macOS is slow for
the many small file writes of AFL++. The current test case of each run stays
in a tmpfs. Only the result folder goes to the host.

## Seeds

The seed sets are in `campaign/seeds/`. Two campaigns with the same seed sets
can be compared.

- `javascript.txt`: the names of the JavaScript seeds. The campaign downloads
  the test suites at fixed commits with
  `grammars/g4/javascript/seeds/get_seeds.py fetch`, and keeps the named
  seeds. The JavaScript runs also get the tree files of the seeds from the
  `grammar_parser-javascript` of the build under test.
- `ruby/`: the Ruby seed files. The Ruby runs get no tree files. The mutator
  parses each seed.

- `hashes.txt`: the SHA-256 of the JavaScript seed set, the Ruby seed set,
  and `shims.js`.

A change of `get_seeds.py` or `shims.js` can change the seed content behind
the same names. So the campaign compares the hashes with `hashes.txt`. If a
hash is different, the campaign stops before the first run and tells you to
make new seed sets. `versions.txt` of each result also holds the hashes.

### Make new seed sets

```bash
campaign/run-campaign.sh --new-seed-sets
```

The option makes new sets, uses them for the campaign, and writes them to
`seed-sets/` in the result folder:

- JavaScript: the `filter` step of `get_seeds.py` keeps the seeds that
  JerryScript runs, and `afl-cmin` makes the smallest set with the same
  coverage.
- Ruby: `grammar_generator-ruby 100 1000` with the random seed 1.

To keep the new sets, copy `javascript.txt`, `ruby/`, and `hashes.txt` to
`campaign/seeds/` and commit them. New
seed sets start a new baseline: do not compare a result with a result of
other seed sets. The filter and `afl-cmin` depend on time limits, so a second
pass gives a different JavaScript set.

## Requirements

- Docker with 16 GB of memory. On macOS, Docker Desktop.
- Disk space in Docker for the volume: about 1.2 GB for the JavaScript test
  suites, and more for the AFL++ output folders.
- 16 hours for a full campaign. On macOS, the script runs `caffeinate -i`
  while it runs, so the Mac does not go to sleep. A laptop with a closed lid
  can still go to sleep.
- Do not do other heavy work on the computer during a campaign. It can move a
  run to a slow core.

## How to run a campaign

```bash
campaign/run-campaign.sh
```

Options:

| Option | Default | Description |
|---|---|---|
| `--seconds N` | 14400 | The time of each run in seconds. |
| `--runs LIST` | all four | The runs to do, separated by commas, for example `ruby-custom,ruby-mixed`. |
| `--ref REF` | `HEAD` | The git commit of the mutator. |
| `--new-seed-sets` | off | Make new seed sets (see above). |
| `--build-only` | off | Build the image and stop. |
| `--volume NAME` | `grammar-mutator-campaign` | The Docker volume of the work data. |
| `--out DIR` | `doc/campaigns/<UTC date>` | The result folder. A second result on the same day adds `-2`, a third adds `-3`, and so on. |
| `--env NAME=VALUE` | none | Set a mutator setting for each run, for example `--env RANDOM_MUTATION_STEPS=100`. `NAME` is one of `RULES_MUTATION_STEPS`, `RANDOM_MUTATION_STEPS`, `RANDOM_RECURSIVE_MUTATION_STEPS`, `SPLICING_MUTATION_STEPS`, `TRIMMING_STEPS`, and `PARSE_TIME_BUDGET_MS` (see the main `README.md`). The value is a whole number. Give the option once for each setting. |

A failed run does not stop the next run. Each run writes its files to the
result folder when it ends. A run that does not stop at its time (for
example, a mutator that hangs) gets SIGINT 900 s after its planned end, and
SIGKILL 60 s later.

If you press Ctrl-C, run `docker stop grammar-mutator-campaign`, or close the
terminal, the campaign stops the current step. It collects the current run
and writes the report. The runs that finished stay in the result folder. A
campaign that stops before its first run leaves no result folder.

Only one campaign can use a volume at a time. The container has the name of
the volume, so a second campaign with the same volume stops at once.

### Run one run again

To run one run again, for example after a failure, give the old result folder
and the run:

```bash
campaign/run-campaign.sh --out doc/campaigns/<date> --runs js-mixed
```

The run replaces its folder. `versions.txt` and `platform.txt` are written
again. Each `run.txt` holds the mutator commit and the image ID of its run,
and the report notes a run of another mutator commit.

### Disk space

The volume keeps the AFL++ output folders of each campaign in
`runs/<UTC time>/`, and each mutator commit adds an image. To see the space:

```bash
docker system df -v
```

To remove the output folders of the old campaigns, the work data, or the old
images:

```bash
docker run --rm -v grammar-mutator-campaign:/work ubuntu:24.04 \
  sh -c 'rm -rf /work/runs/*'
docker volume rm grammar-mutator-campaign
docker images --format '{{.Repository}}:{{.Tag}}' grammar-mutator-campaign \
  | xargs docker rmi
```

On a Linux host, the files of the result folder belong to root.

## What a result folder holds

- `README.md`: a hand-written part and a generated part between two marker
  lines.
- `platform.txt`: the output of `src/benchmark/platform.sh` in the
  container, the system and CPU of the host, and the CPU count and memory of
  Docker.
- `versions.txt`: the mutator commit, the state of the working tree, the
  base image, the AFL++ commit, the target versions, the compiler and
  package versions, the image ID, the command (without `--out`), the
  mutator settings of `--env` (`env_<NAME>` lines), and the SHA-256 of each
  seed set.
- One folder for each run:
  - `run.txt`: the start time, the planned time, the seed and tree counts,
    the mutator commit and image ID, the exit code, and the queue entries by
    stage;
  - `fuzzer_stats` and `plot_data` of AFL++;
  - `grammar_mutator_stats` of the mutator;
  - `afl-fuzz-end.txt`: the end of the AFL++ output, only if the run failed.
- `seed-sets/`: only with `--new-seed-sets`.

`campaign/report.py` writes the generated part. The container runs it at the
end of a campaign. If `README.md` does not exist, the script writes one with
the headings and the markers. To write it again, for example after you edit
the hand-written part:

```bash
campaign/report.py doc/campaigns/<date>
```

Add `--check` to see if the file is up to date. `make test-python` checks
every committed result with the markers. Do not edit the generated part by
hand.

## How to compare two results

Compare two results only if their `versions.txt` files have the same values
for all lines except `mutator_ref`, `mutator_commit`, `working_tree`,
`image_id`, `command`, and the `env_` lines, and if `platform.txt` shows the
same machine (`host_system`, `host_cpu`, and the Docker CPUs and memory).
The `env_` lines are the mutator settings. If they are different, the
comparison shows the effect of the settings. The generated part has these
tables:

- Runs: the executions per second, the edges, the corpus size, the crashes,
  and the hangs of each run.
- Coverage over time: the edges at 15 minutes, 1 hour, 2 hours, and 4 hours.
- Finds by stage: the queue entries of each run by the stage that found
  them.
- Parse cache: the parse counts, the ANTLR prediction states, and the heap,
  next to the `cache` mode result in
  [../benchmarks/2026-11-27-2/](../benchmarks/2026-11-27-2/README.md).

## Results

- [2026-11-29](2026-11-29/README.md): release 1.3.0, the committed seed
  sets, and the AFL++ defaults. This is the first baseline.
- [2026-11-29-2](2026-11-29-2/README.md): as 2026-11-29, but at most 100
  mutations of each kind for each queue entry. `js-custom` and
  `ruby-custom`, 1 hour each. Neither run found more edges than the
  baseline in its first hour.
- [2026-11-29-3](2026-11-29-3/README.md): as 2026-11-29-2, and also at most
  100 trimming steps. `js-custom`, 1 hour. In 1 hour, it found more edges,
  queue entries, and crash files than the baseline `js-custom` in 4 hours.
