# Validity check results

This folder holds the results of the validity check. The check shows which
results the outputs of each mutation stage give in the target: the output
runs with no error, the target rejects it with an error, it runs too long,
or the target crashes. A later change to the mutator or to a grammar can
then show its effect on each class.

A check is a quick engineering measurement on a fixed sample of seeds. It
does not run `afl-fuzz`, so it does not show what a fuzzing run keeps.

## What the check does

For each target, the check:

1. chooses 50 seeds from the committed seed set of the smoke campaign. The
   choice depends only on the seed names and the random seed 1, so it is
   the same each time. For Ruby, `--ruby-seeds` selects the set: the mruby
   tests (`mruby`, the default) or the generated seeds (`generated`).
   `--ruby-grammar` selects the grammar of the Ruby mutator (see
   [../campaigns/README.md](../campaigns/README.md#the-ruby-grammar));
2. writes the outputs of the mutator with the `outputs` mode of the benchmark
   program (see [../benchmarks/README.md](../benchmarks/README.md)): up to
   25 outputs of each mutation stage (`rules`, `random`, `recursive`,
   `splice`) for each seed, and up to 25 trim steps. With
   `--env TOKEN_MUTATION_STEPS=N` and a grammar with token keys (a `.g4`
   build), the check also writes up to N token outputs for each seed, and
   the report has a `token` row. Each trim step fails, so each trim output is the seed
   with one change. The seeds themselves are the `seed` row, as a reference;
3. runs each output in the target with a time limit of 1 s (the `-t 1000`
   of the campaign runs; `--afl-timeout` changes both) and names its result
   class. It runs one output for each CPU of the container at the same
   time.

The targets are the targets of the smoke campaign:

| Target | Command |
|---|---|
| JavaScript | `jerry shims.js FILE` (JerryScript v3.0.0) |
| Ruby | `mruby FILE` (mruby 4.0.0) |
| JavaScript (QuickJS) | `qjs --script -I shims.js FILE` (QuickJS 2021-03-27, commit `2788d71e`) |

The QuickJS target uses the JavaScript mutator build and the QuickJS seed set
of the campaign. QuickJS is a held-out target. The check reports its
results, but do not tune a mutator setting or a grammar on them.

## How to run the check

The check uses the image, the Docker volume, and the seed sets of the smoke
campaign (see [../campaigns/README.md](../campaigns/README.md) for the
requirements):

```bash
campaign/run-campaign.sh --validity
```

The check takes a few minutes. Most of the time goes to the image build and
to the JavaScript seeds. The options `--ref`, `--volume`, `--out`,
`--build-only`, `--ruby-seeds`, `--ruby-grammar`, `--allow-network`, and
`--aflpp-commit` work as for a campaign. These options change the check:

- `--env NAME=VALUE` gives a mutator setting to the benchmark program that
  writes the outputs, for example `--env STAGE_WEIGHTS=adaptive`.
  `versions.txt` and `settings.txt` hold the settings (`env_<NAME>` lines),
  and the settings table of the README shows them.
  The benchmark program always turns `FUZZ_STEPS_MAX` and `FUZZ_PICK_MS`
  off, also when `--env` sets them. So the outputs do not depend on a step
  limit or on the speed of the computer.
- `--afl-timeout MS` sets the time limit of one output in ms (default:
  1000). The line `timeout_ms` of `settings.txt` holds it.
- `--validity-targets LIST` checks only these targets, separated by commas,
  for example `js,ruby`. By default, the check checks all targets of the
  table below. An unknown name stops the check before any work.
- `--seed-count N` takes the sample from the seed subset of
  [../campaigns/README.md](../campaigns/README.md#seed-subsets). The sample
  size stays 50. A subset smaller than 50 gives the whole subset. The
  `Seeds` count of each target in the README gives the number of seeds,
  and `versions.txt` holds `seed_count`.
- `--seed-max-bytes N` leaves out the seeds of more than `N` bytes before the
  sample (and before `--seed-count`), by the same rule (see
  [../campaigns/README.md](../campaigns/README.md#size-limit-of-a-seed)).
  `versions.txt` holds `seed_max_bytes` and `seed_left_out`, and the result
  folder holds `seeds-left-out.txt`.

```bash
campaign/run-campaign.sh --validity --validity-targets js,ruby \
  --env STAGE_WEIGHTS=adaptive
```

As the runs of a campaign, the check runs with no network. Do not do other
heavy work on the computer during the check, because the timeouts depend on
the speed.

## The result classes

| Class | Meaning |
|---|---|
| `ok` | The target ran the output with no error (exit code 0). |
| an error name | The target stopped with an error (exit code 1). JerryScript names it in "Unhandled exception: <Name>", where the name starts with a capital letter (a thrown value of another kind, such as `42`, is `error-other`). mruby names it in "(<Name>)" at the end of a line, or alone after the position (`file:line: RuntimeError`) for an error with no message. For mruby, a parse error of the file (`file:line:column: message`, for example "syntax error" or "duplicated argument name") is `SyntaxError`, as in Ruby. QuickJS prints an error object as "<Name>: <message>", followed by its stack trace (lines that start with `at`). The name is on the last line with a name before the first stack line. The parser of QuickJS throws some syntax errors with an empty stack trace. Then the error is the first line that is not empty, with an empty line after it. Only the name of an error class of QuickJS (for example `SyntaxError:`) counts there. A thrown value of another kind is `error-other`. |
| `error-other` | Exit code 1, but no error name in the output. |
| `exit<E>` | Another exit code, for example `exit10` (JerryScript out of memory). |
| `timeout` | The output ran for longer than the time limit (1 s by default). The check stops the target and the processes that it started. |
| `signal<N>` | The target stopped with signal N. This is a crash of the target. |

The check runs each target in the folder of the outputs, with the relative
path of the output, so a message holds the same path on each run. It keeps
the first 64 KiB of what the target prints, and one line of it as the
message: the line that holds the error, or else the first line that is not
empty.

## What a result folder holds

- `README.md`: the hand-written part (What it measured, Commands, Notes)
  and the part that the validity module (`grammar_mutator.campaign.validity
  report`) writes between the two markers. For each target, the generated
  part has a table of the classes by stage, the seed and tree counts, the
  outputs that gave a signal, and the most common messages of the three
  largest error classes.
- `results-js.tsv`, `results-ruby.tsv`, `results-qjs.tsv`: one line for each output, with tab
  characters between the fields: the stage, the path of the output, the
  class, and the message.
- `settings.txt`: the settings of the check, the counts of the `outputs`
  mode for each target, and the folder of the outputs in the volume.
- `platform.txt`, `versions.txt`: as for a campaign.

The check writes the results files, `settings.txt`, and the README only at
its end. A check that stops early leaves no result, and the campaign script
removes the default folder that it made.

The outputs stay in the Docker volume, in `validity/<stamp>/<target>/out/`
(`work_folder` in `settings.txt`). Use them to look at a signal or at an
error message.

## How to add a target

Add one entry to the target table (`TARGETS`) of the validity module
(`tools/grammar_mutator/campaign/validity.py`). The entry has these fields:

- the command of the target;
- the rule that reads an error name;
- the rule that removes the path from a message;
- the heading;
- the grammar name;
- the name of the mutator build, if it is not the name of the target.

The campaign image must also have these parts:

- the target program;
- a seed set in `/work/seeds/<target>`;
- the mutator of the grammar in `/opt/gm-<build>`.

## How to compare two results

- Compare only results with the same settings and seed sets.
- Check the tree counts. A seed that starts or stops to parse adds or
  removes about 125 outputs, so the shares of all classes move.
- With the same commit and settings, the outputs are the same. A change to
  the mutator can make other random choices and so other outputs. Each class
  share of a stage comes from up to 1,250 outputs, so a difference between
  two results of less than about 4 percentage points can come from chance.
  For the "all" row (up to 6,250 outputs), the limit is about 2 points.
- The timeouts depend on the speed of the computer.

`make test-python` checks that the generated part of each committed result
is what the validity module writes. To write the part again:

```bash
uv run python -m grammar_mutator.campaign.validity report doc/validity/<date>
```

## Results

- [2026-12-02](2026-12-02/README.md): the first result, on the Linux host
  with an AMD Ryzen 5 3600X. JavaScript: 46.8% OK, 26.5% SyntaxError (76.5%
  in the rules stage). Ruby: 10.4% OK, because most generated Ruby seeds
  fail already. No signal in either target.
