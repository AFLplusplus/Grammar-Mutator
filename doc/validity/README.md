# Validity check results

This folder holds the results of the validity check. The check shows how
the target ends for the outputs of each mutation stage: with no error, an
error, a timeout, or a crash. So a later change to the mutator or to a
grammar can show its effect on each result class.

The check is a quick measurement on a fixed sample of seeds. It does not run
`afl-fuzz`, so it does not show what a fuzzing run keeps.

## What the check does

For each target, the check:

1. chooses 50 seeds from the seed set of the campaign. The choice depends
   only on the seed names and the random seed 1, so it is the same each
   time;
2. writes the outputs of the mutator with the `outputs` mode of the
   benchmark program (see [../benchmarks/README.md](../benchmarks/README.md)).
   It writes up to 25 outputs of each stage (`rules`, `random`, `recursive`,
   `splice`) for each seed, and up to 25 trim steps. Each trim step fails,
   so each trim output is the seed with one change. The seeds themselves
   are the `seed` row, as a reference;
3. runs each output in the target with a time limit of 1 s, and names its
   result class. It runs one output for each CPU of the container at the
   same time.

With `--env TOKEN_MUTATION_STEPS=N` and a grammar with token keys (a `.g4`
build), the check also writes up to N token outputs for each seed. The
report then has a `token` row.

| Target | Command |
|---|---|
| JavaScript | `jerry shims.js FILE` (JerryScript v3.0.0) |
| Ruby | `mruby FILE` (mruby 4.0.0) |
| JavaScript (QuickJS) | `qjs --script -I shims.js FILE` (QuickJS 2021-03-27, commit `2788d71e`) |

The QuickJS target uses the JavaScript mutator build and the QuickJS seed
set. QuickJS is a held-out target: do not tune a mutator setting or a
grammar on its results.

## How to run the check

The check uses the image, the Docker volume, and the seed sets of the
campaign (see [../campaigns/README.md](../campaigns/README.md) for the
requirements):

```bash
campaign/run-campaign.sh --validity
```

The check takes a few minutes. The options of the image, the volume, the
result folder, and the Ruby seeds and grammar (`--ruby-seeds`,
`--ruby-grammar`) work as for a campaign (see `run-campaign.sh --help`).
These options change the check:

- `--env NAME=VALUE` gives a mutator setting to the benchmark program, for
  example `--env STAGE_WEIGHTS=adaptive`. The program always turns
  `FUZZ_STEPS_MAX` and `FUZZ_PICK_MS` off, so the outputs do not depend on
  a step limit or on the speed of the computer.
- `--afl-timeout MS` sets the time limit of one output (default: 1000).
- `--validity-targets LIST` checks only these targets, for example
  `js,ruby`.
- `--seed-count N` and `--seed-max-bytes N` take the sample from the
  [seed subset](../campaigns/README.md#seed-subsets) of the campaign. The
  sample stays 50 seeds, or the whole subset if it is smaller.

By default, the check runs with no network, as a campaign does. Do not do
other heavy work on the computer during the check, because the timeouts
depend on the speed.

## The result classes

| Class | Meaning |
|---|---|
| `ok` | The target ran the output with no error (exit code 0). |
| an error name | The target stopped with an error (exit code 1), and its output names the error class, for example `SyntaxError`. For mruby, a parse error of the file (`file:line:column: message`) is `SyntaxError`, as in Ruby. |
| `error-other` | Exit code 1, but no error name in the output, for example for a thrown value that is not an error object (`throw 42`). |
| `exit<E>` | Another exit code, for example `exit10` (JerryScript out of memory). |
| `timeout` | The output ran for longer than the time limit. The check stops the target and the processes that it started. |
| `signal<N>` | The target stopped with signal N. This is a crash of the target. |

JerryScript names the error in "Unhandled exception: <Name>". The rules of
each target are in `TARGETS` (see [How to add a target](#how-to-add-a-target)).

The check runs each output by its relative path in the folder of the
outputs, so that a message is the same on each run. It keeps the first
64 KiB of what the target prints. The message is the line that holds the
error, or else the first line that is not empty.

## What a result folder holds

- `README.md`: the hand-written part, and the part that
  `grammar_mutator.campaign.validity report` writes between two markers.
  The generated part gives for each target the classes by stage, the seed
  and tree counts, the outputs that gave a signal, and common messages.
- `results-js.tsv`, `results-ruby.tsv`, `results-qjs.tsv`: one line for
  each output, with the stage, the path, the class, and the message,
  separated by tabs.
- `settings.txt`: the settings of the check (`timeout_ms`, and an
  `env_<NAME>` line for each `--env`) and the counts of the `outputs` mode.
  `work_folder` is the folder of the outputs in the volume.
- `platform.txt`, `versions.txt`: as for a campaign. With a seed subset,
  `versions.txt` holds `seed_count`, `seed_max_bytes`, and `seed_left_out`,
  and `seeds-left-out.txt` names the seeds that the limit leaves out.

The check writes its files only at its end, so a check that stops early
leaves no result. The outputs stay in the Docker volume, in
`validity/<stamp>/<target>/out/`. Use them to look at a signal or at an
error message.

## How to add a target

Add one entry to the target table (`TARGETS`) of
`tools/grammar_mutator/campaign/validity.py`. The entry has these fields:

- the command of the target;
- the rule that reads an error name, and the rule that removes the path
  from a message;
- the heading and the grammar name;
- the name of the mutator build, if it is not the name of the target.

The campaign image must also have the target program, a seed set in
`/work/seeds/<target>`, and the mutator of the grammar in `/opt/gm-<build>`.

## How to compare two results

- Compare only results with the same settings and seed sets.
- Check the tree counts. A seed that starts or stops to parse adds or
  removes about 125 outputs, so the shares of all classes move.
- With the same commit and settings, the outputs are the same. A change to
  the mutator can make other random choices and so other outputs. A class
  share of a stage comes from up to 1,250 outputs. So a difference of less
  than about 4 percentage points can come from chance. For the "all" row
  (up to 6,250 outputs), the limit is about 2 points.
- The timeouts depend on the speed of the computer.

`make test-python` checks that the generated part of each committed result
is what the validity module writes. To write the part again:

```bash
uv run python -m grammar_mutator.campaign.validity report doc/validity/<date>
```

## Results

- [2026-12-02](2026-12-02/README.md): the first result, with the generated
  Ruby seeds.
