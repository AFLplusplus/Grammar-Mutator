Ruby Seeds from the mruby Tests
===

This document gives a recipe that makes Ruby seeds from the tests and the
benchmarks of mruby 4.0.0. It also gives the result of one run. The smoke
campaign uses this result as its default Ruby seed set
(`campaign/seeds/ruby.txt`, see [campaigns/README.md](campaigns/README.md)).

The grammar generator makes seeds that follow the grammar, but most of them
do not run. In the validity check of
[2026-12-02](validity/2026-12-02/README.md), only 3 of 50 generated seeds ran
with no error. A real test calls real methods, so the target runs much more
of its code.

In the recorded run, the recipe gives 1,536 seeds, and mruby 4.0.0 runs
1,208 of them (78.6%) with no error. Together, these 1,208 seeds reach
13,503 edges of the instrumented mruby. The 100 generated seeds reach 2,684
edges.

## Quick Start

You need:

- uv (see the [Prerequisites](../README.md#prerequisites)). The recipe needs
  only the standard library, so `PYTHONPATH=tools python3` also works.
- `git` 2.27 or later and a network connection, or an mruby 4.0.0 source
  folder.
- For the filter, an mruby 4.0.0 build (see
  [sample-fuzzing-targets.md](sample-fuzzing-targets.md#mruby)).

`DEST` is a work folder outside the repository.

```bash
TOOL="uv run python -m grammar_mutator.seeds.ruby"

# 1. Get mruby 4.0.0, and write the seeds to DEST/seeds/<suite>/.
#    With a source folder, add --source /path/to/mruby-4.0.0.
$TOOL fetch DEST

# 2. Keep the seeds that mruby runs with no error. Some tests write files
#    to the current folder, so run the filter in an empty folder.
mkdir DEST/run && cd DEST/run
$TOOL filter --cmd '/path/to/mruby {seed}' ../seeds ../kept
cd -

# 3. Fuzz.
export AFL_CUSTOM_MUTATOR_LIBRARY=./libgrammarmutator-ruby.so
afl-fuzz -i DEST/kept -o out -- /path/to/mruby @@
```

To get the seed set of the smoke campaign without mruby, select the names of
`campaign/seeds/ruby.txt` after step 1:

```bash
uv run python -m grammar_mutator.campaign.collect select \
  campaign/seeds/ruby.txt DEST/seeds DEST/campaign
```

With `grammars/ruby.json`, the grammar stages cannot use the text of these
seeds. See [Validity of the Outputs](#validity-of-the-outputs).

## How It Works

### Sources

| Suite | Files | Seeds |
|---|---|---|
| `test` | `test/t/*.rb` | One seed for each `assert` block |
| `mrbgems` | `mrbgems/*/test/*.rb` | One seed for each `assert` block |
| `benchmark` | `benchmark/*.rb` | One seed for each file |

The recipe (`tools/grammar_mutator/seeds/ruby.py`) pins mruby to the tag
4.0.0 (commit `831da26b9021de0369d17b71b5667e2941a1a32d`). The campaign
image has the same version. `fetch` checks out only the needed folders, in
`DEST/src/mruby`. With `--source DIR`, it reads `DIR` and downloads nothing.
The campaign gives the source folder of the image. `fetch` stops if
`include/mruby/version.h` does not give 4.0.0.

### Assert Blocks

A test file holds blocks such as this one:

```ruby
assert('Array#each', '15.2.12.5.10') do
  a = [1, 2, 3]
  assert_equal 6, a.sum
end
```

The head of a block is a line that starts with `assert` and a space or `(`.
The line ends with `do` or `{`, and block parameters can follow. The block
ends at the first line with the indent of the head that starts with `end`
(or `}`). The lines between the two become the seed, with no change. A block
in another block or in an `if` also becomes a seed.

The code outside the blocks does not go into the seeds. This code holds
helper methods, classes, and constants of the test file. A body that needs
it fails the filter.

### The Prelude

The mruby test runner defines the assert helpers in `test/assert.rb` and in
C. A seed must run alone, as `mruby FILE`. So each seed starts with the
definitions of the helpers that its body calls, and of no other helper. Each
definition has the check of `test/assert.rb` in a few lines:

`assert`, `assert_true`, `assert_false`, `assert_equal`, `assert_not_equal`,
`assert_same`, `assert_not_same`, `assert_nil`, `assert_not_nil`,
`assert_include`, `assert_not_include`, `assert_predicate`,
`assert_not_predicate`, `assert_operator`, `assert_not_operator`,
`assert_match`, `assert_not_match`, `assert_kind_of`, `assert_float`,
`assert_raise`, `assert_nothing_raised`, `assert_raise_with_message`,
`assert_raise_with_message_pattern`, `pass`, `flunk`, and `skip`.

The definitions are different from mruby in these points:

- A failed check raises a `RuntimeError` (for example "assert_equal
  failed"), so the run stops with exit code 1. The mruby runner counts the
  failure and runs on.
- `skip` raises a `NotImplementedError`, so a skipped test fails the filter.
- `assert_match` and `assert_raise_with_message_pattern` know the patterns
  `*` and `?`. They do not know `[...]`, `{a,b}`, and `\`.
- `assert_float` uses the tolerance of a build with double floats (1e-10).

### Names

A seed name is `<suite>_<path>_<line>.rb`. The line is the line of the head
in the source file:

| Source | Seed name |
|---|---|
| `test/t/array.rb`, block at line 12 | `test_array_0012.rb` |
| `mrbgems/mruby-io/test/file.rb`, block at line 144 | `mrbgems_mruby-io_file_0144.rb` |
| `benchmark/bm_fib.rb` | `benchmark_bm_fib.rb` |

`fetch` writes these files:

```
DEST/src/mruby/                         the download (not with --source)
DEST/seeds/<suite>/<name>.rb            the seeds, one folder per suite
DEST/summary.txt                        the pin, the counts, the drop reasons
```

### Dropped Seeds

`fetch` drops a seed for these reasons. `summary.txt` counts each reason for
each suite.

| Reason | Dropped seed |
|---|---|
| `no-end` | The block has no end line with the indent of its head. |
| `empty` | The body has only white space. |
| `process` | The body starts a shell command: `IO.popen`, a backtick command, or `%x(...)`. Under AFL++, each run then starts a shell, and a mutated command runs in it. |
| `too-large` | The seed is larger than 16,384 bytes (16 KiB). A large seed parses slowly, and one mutation changes only a small part of it. |
| `duplicate` | An earlier seed has the same bytes. |

### filter

`filter` works as the filter of the JavaScript recipe (see
[javascript-seeds.md](javascript-seeds.md#filter)), but with no shims file.
It runs the `--cmd` command once for each seed, and changes `{seed}` to the
path of the seed. It keeps a seed if the command ends with status 0 within
the time limit (`--timeout`, default 1 s). `-j N` sets the number of runs at
the same time.

## Recorded Result

The run is on 2026-12-07, in the campaign image. mruby 4.0.0 has the AFL++
instrumentation and the default build configuration. The filter ran with 4
jobs on 4 CPUs. A second filter run kept the same seeds.

| Suite | Files | Dropped (reason: count) | Seeds | Kept by mruby |
|---|---:|---|---:|---:|
| test | 43 | process: 3; duplicate: 1 | 610 | 552 (90.5%) |
| mrbgems | 63 | process: 8; duplicate: 4 | 919 | 655 (71.3%) |
| benchmark | 7 | | 7 | 1 |
| total | 113 | 16 | 1,536 | 1,208 (78.6%) |

The kept seeds have 113 to 5,551 bytes, and half of them have less than
340 bytes.

### Why Seeds Fail the Filter

| Cause | Seeds |
|---|---:|
| `NoMethodError` for a method of the test file or of a C test library, such as `ar_entries`, `assert_complex`, and `assert_pack` | 129 |
| `NameError` for a constant of the test file or of a C test library, such as `Benchmark`, `Task`, and `InlineStructTest` | 104 |
| A failed check (the `RuntimeError` of a helper) | 47 |
| `TypeError` in the `mruby-io` tests: a global of their C test library is `nil` | 36 |
| Time-out: 6 benchmarks take from 1.8 s to 25 s | 6 |
| Other errors | 6 |
| total | 328 |

### Validity of the Outputs

The validity check (see [validity/README.md](validity/README.md)) ran once
with each Ruby seed set (`run-campaign.sh --validity --ruby-seeds mruby`
and `--ruby-seeds generated`), with the mutator of `grammars/ruby.json`:

| Seed set | Seeds | Edges of the set (`afl-showmap -C`) | Outputs with no error |
|---|---:|---:|---:|
| mruby tests (`ruby.txt`) | 1,208 | 13,503 (40.2%) | 1.7% of 4,030 |
| generated (`ruby-generated/`) | 100 | 2,684 (8.0%) | 9.4% of 4,026 |

The mruby seeds reach five times the edges, but their outputs have fewer
runs with no error. `grammars/ruby.json` is a small grammar: four variable
names (`a` to `d`), ten statement forms, and a fixed list of method names.
Its lexer has no token for most of the text of a real test, and it drops
this text. So the tree of an mruby seed holds little of the seed, and the
outputs are not valid Ruby. 96.2% of these outputs give a `SyntaxError`. In
the rules, recursive, and splice stages, all outputs give a `SyntaxError`.
The generated seeds follow the grammar, so their trees hold all of their
text.

The mruby seeds give the AFL++ stages (the `ruby-mixed` run) real code, and
the runs start with more coverage. To use the seeds in the grammar stages,
the mutator needs a grammar of the full language.

### Time

| Step | Time |
|---|---:|
| `fetch`, with the download | 3 s |
| `fetch --source` | 1 s |
| `filter`, 4 jobs | 4 s |
| Parse of the kept seeds with `grammars/ruby.json` (`benchmark-ruby parse`) | 1 s |
