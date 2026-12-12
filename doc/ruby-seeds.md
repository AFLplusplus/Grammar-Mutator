Ruby Seeds from the mruby Tests
===

This document gives a recipe that makes Ruby seeds from the tests and the benchmarks of mruby 4.0.0.
It also gives the result of one run.
The smoke campaign uses this result as its default Ruby seed set (`campaign/seeds/ruby.txt`, see [campaigns/README.md](campaigns/README.md#seeds)).

Most seeds of the grammar generator do not run with no error.
A real test calls real methods, so the target runs much more of its code.
In the recorded run, the 1,191 kept seeds reach 13,426 edges of the instrumented mruby, and 100 generated seeds reach 2,684 edges.

## Quick Start

You need:

- uv (see the [Prerequisites](../README.md#prerequisites)). The recipe needs only the standard library, so `env PYTHONPATH=$REPO/tools python3` also works in place of `uv run --project $REPO python`.
- `git` 2.27 or later and a network connection, or an mruby 4.0.0 source folder.
- For the filter, an mruby 4.0.0 build (see [sample-fuzzing-targets.md](sample-fuzzing-targets.md#mruby)).

Start in the root of a repository with a build of the Ruby `.g4` grammar (see [Validity of the Outputs](#validity-of-the-outputs)).
`DEST` is the absolute path of a work folder outside the repository.

```bash
REPO=$PWD
TOOL="uv run --project $REPO python -m grammar_mutator.seeds.ruby"

# 1. Get mruby 4.0.0, and write the seeds to DEST/seeds/<suite>/.
#    With a source folder, add --source /path/to/mruby-4.0.0.
$TOOL fetch DEST

# 2. Keep the seeds that mruby runs with no error. Some seeds write files
#    to the current folder, so run the filter in an empty folder.
mkdir DEST/filter && cd DEST/filter
$TOOL filter --cmd '/path/to/mruby {seed}' DEST/seeds DEST/kept

# 3. Fuzz, also in an empty folder.
mkdir DEST/fuzz && cd DEST/fuzz
export AFL_CUSTOM_MUTATOR_LIBRARY=$REPO/libgrammarmutator-ruby.so
afl-fuzz -i DEST/kept -o out -- /path/to/mruby @@
cd "$REPO"
```

To get the seed set of the smoke campaign without mruby, select the names of `campaign/seeds/ruby.txt` after step 1, in the repository root:

```bash
uv run python -m grammar_mutator.campaign.collect select \
  campaign/seeds/ruby.txt DEST/seeds DEST/campaign
```

## How It Works

### Sources

| Suite | Files | Seeds |
|---|---|---|
| `test` | `test/t/*.rb` | One seed for each `assert` block |
| `mrbgems` | `mrbgems/*/test/*.rb` | One seed for each `assert` block |
| `benchmark` | `benchmark/*.rb` | One seed for each file |

The recipe (`tools/grammar_mutator/seeds/ruby.py`) pins mruby to the tag 4.0.0 (commit `831da26b9021de0369d17b71b5667e2941a1a32d`), the version of the campaign image.
`fetch` checks out only the needed folders to `DEST/src/mruby`, or with `--source DIR` it reads `DIR` and downloads nothing.
It stops if `include/mruby/version.h` does not give 4.0.0.

### Assert Blocks

A test file holds blocks such as this one:

```ruby
assert('Array#each', '15.2.12.5.10') do
  a = [1, 2, 3]
  assert_equal 6, a.sum
end
```

The head of a block is a line that starts with `assert` and a space or `(`.
It ends with `do` or `{`, and block parameters can follow.
The block ends at the first line with the indent of the head that starts with `end` (or `}`).
The lines between the two become the seed, with no change, also for a block in another block or in an `if`.
The code outside the blocks, such as the helper methods and constants of the test file, is not in the seeds.
So a body that needs this code fails the filter.

### The Prelude

A seed must run alone, as `mruby FILE`, but the mruby test runner defines the assert helpers in `test/assert.rb` and in C.
So each seed starts with the definitions of the helpers that its body calls, and of the helpers that these call (`_str_match?` and `assert_raise`).
Each definition has the check of `test/assert.rb`, with these differences:

- A failed check raises a `RuntimeError`, so the run stops with exit code 1. The mruby runner counts the failure and runs on.
- `skip` raises a `NotImplementedError`, so a skipped test fails the filter.
- A pattern of `assert_match` knows only `*` and `?`. `assert_float` uses the tolerance of a build with double floats (1e-10).
- `assert_raise` rescues `Exception` and compares the error with the classes (`c === e`). mruby writes `rescue *exc => e`, but the Ruby `.g4` grammar cannot parse a splat in `rescue`, and a seed with a parse error gets no tree.

### Names

A seed name is `<suite>_<path>_<line>.rb`, with the line of the head in the source file.
For example, the block at line 12 of `test/t/array.rb` gives `test_array_0012.rb`.
A benchmark gives one seed, such as `benchmark_bm_fib.rb`.

```
DEST/src/mruby/                         the download (not with --source)
DEST/seeds/<suite>/<name>.rb            the seeds, one folder per suite
DEST/summary.txt                        the pin, the counts, the drop reasons
```

### Dropped Seeds

`fetch` drops a seed for these reasons, and `summary.txt` counts each reason for each suite:

| Reason | Dropped seed |
|---|---|
| `no-end` | The block has no end line with the indent of its head. |
| `empty` | The body has only white space. |
| `process` | The body can start a shell command: `IO.popen`, `IO._popen`, `open("\|...`, `%x(`, or a pair of backticks on one line (also in a string or a comment). A mutated command would run in a shell on each run. |
| `network` | The body uses a socket class, such as `Socket`, `Addrinfo`, or `TCPSocket`. A mutated address would make each run send packets. |
| `too-large` | The seed has more than 16,384 bytes. It parses slowly, and one mutation changes only a small part of it. |
| `duplicate` | An earlier seed has the same bytes. |

### Files That Seeds Write

Five kept seeds write files to the current folder: `mrbgems_mruby-io_file_0144.rb`, `_0157`, `_0170`, `_0183`, and `_0378`.
In a seed, the global `$mrbtest_io_wfname` of their C test library is `nil`, so they create files such as `.atime` there.
A mutated output can leave such a file, also with mode 0400.
So run the filter and `afl-fuzz` in an empty folder.

### filter

`filter` works as the [filter of the JavaScript recipe](javascript-seeds.md#filter), but with no shims file.
It changes `{seed}` in the `--cmd` command to the path of the seed.
It keeps a seed if the command ends with status 0 within the time limit (`--timeout`, default 1 s).
`-j N` sets the number of runs at the same time.

## Recorded Result

The run is on 2026-12-07, in the campaign image, with the AFL++ instrumentation of mruby 4.0.0.

| Suite | Files | Dropped (reason: count) | Seeds | Kept by mruby |
|---|---:|---|---:|---:|
| test | 43 | process: 3; duplicate: 1 | 610 | 552 (90.5%) |
| mrbgems | 63 | network: 23; process: 8; duplicate: 4 | 896 | 638 (71.2%) |
| benchmark | 7 | | 7 | 1 |
| total | 113 | 39 | 1,513 | 1,191 (78.7%) |

Most seeds that fail the filter call a method or a constant of their test file or of a C test library.
Six benchmarks take more than 1 s.

### Validity of the Outputs

Use the Ruby `.g4` grammar (`grammars/g4/ruby/`) with these seeds.
The small grammar `grammars/ruby.json` has no token for most of the text of a real test.
So the tree of an mruby seed holds little of the seed, and almost all outputs give a `SyntaxError`.
The `.g4` grammar parses most seeds, and its trees hold all of their text (see [the parse results](customizing-grammars.md#the-ruby-g4-grammar)).
