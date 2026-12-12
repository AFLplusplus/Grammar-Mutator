Statistics File
===

The statistics file shows what the mutator does during a run.
Set `GRAMMAR_MUTATOR_STATS_SECONDS` to turn it on (see [settings.md](settings.md)).
Each AFL++ instance writes its own file, `grammar_mutator_stats`, in its output folder (for example `out/default/`), next to the AFL++ `plot_data` file.

## Values

The file starts with this header line:

```
# unix_time, parses, failed_parses, limit_parses, parser_states, lexer_states, heap_kb, pick_parses, new_parses, fuzz_trees, trim_trees, cache_clears, fuzz_outputs, dup_outputs, big_outputs, status_ok, status_syntax, status_error, status_other, status_none, chunks, chunk_kb, full_adds, rules_outputs, rules_ok, rules_syntax, rules_error, rules_other, rules_none, random_outputs, random_ok, random_syntax, random_error, random_other, random_none, recursive_outputs, recursive_ok, recursive_syntax, recursive_error, recursive_other, recursive_none, splice_outputs, splice_ok, splice_syntax, splice_error, splice_other, splice_none, random_weight, recursive_weight, splice_weight, pick_time_limits, donor_files, donor_failed, token_outputs, token_ok, token_syntax, token_error, token_other, token_none
```

Each line after it holds these values:

| Value | Meaning |
|---|---|
| `unix_time` | The time of the line, in seconds since 1970 |
| `parses` | The number of queue entries that the mutator parsed: `pick_parses` plus `new_parses`. The mutator parses only a test case that has no usable tree file. The parses of the donor files do not count. See [parsing.md](parsing.md). |
| `failed_parses` | The parses of queue entries that gave no tree |
| `limit_parses` | The parses of queue entries that passed the time limit (see `PARSE_TIME_BUDGET_MS`) |
| `parser_states` | The number of states in the prediction cache of the ANTLR parser |
| `lexer_states` | The number of states in the prediction cache of the ANTLR lexer |
| `heap_kb` | The heap in use of the whole `afl-fuzz` process, in KB |
| `pick_parses` | The parses of a picked queue entry that had no usable tree file, for example because its tree file was removed during the run. It stays near 0, because AFL++ gives each entry to the mutator as a new entry first. |
| `new_parses` | The parses of a new queue entry that got no tree from the mutator. Examples are a seed with no tree file, a find of an AFL++ stage, and a synced entry. |
| `fuzz_trees` | The new queue entries that got the tree of a fuzz output, with no parse. See [Where a Tree Comes From](parsing.md#where-a-tree-comes-from). |
| `trim_trees` | The new queue entries that got the tree of a trim output, with no parse |
| `cache_clears` | The number of clears of the parse cache. The states drop at each clear. See [Parse Cache](parsing.md#parse-cache). |
| `fuzz_outputs` | The outputs of the fuzz stage, also the dropped ones |
| `dup_outputs` | The outputs that the mutator dropped, because they were equal to the entry or to an earlier output. See [Dropped Outputs](mutations.md#dropped-outputs). |
| `big_outputs` | The outputs that the mutator dropped, because they were above the size limit of AFL++ |
| `status_ok` | The runs of fuzz outputs that the harness reported as OK. See [harness-status.md](harness-status.md). |
| `status_syntax` | The runs of fuzz outputs that the parser of the target rejected |
| `status_error` | The runs of fuzz outputs that stopped at an error |
| `status_other` | The runs of fuzz outputs with another failure that the harness reported |
| `status_none` | The runs of fuzz outputs with no report: no harness, a crash, or a timeout |
| `chunks` | The number of unique subtrees in the chunk store. See [chunk-store.md](chunk-store.md). |
| `chunk_kb` | The memory of the chunk store, in KB |
| `full_adds` | The new queue entries that the chunk store did not add, because of `CHUNK_STORE_MAX_MB`, or because the store could get more than 2<sup>30</sup> subtrees. A picked entry or a trimmed entry does not count again. See [Limits](chunk-store.md#limits). |
| `<stage>_outputs` | The outputs of the stage, also the dropped ones. See [Results for Each Stage](#results-for-each-stage). |
| `<stage>_ok`, `<stage>_syntax`, `<stage>_error`, `<stage>_other`, `<stage>_none` | The runs of the fuzz outputs of the stage, by the result that the harness reported, as for the `status_` values |
| `random_weight`, `recursive_weight`, `splice_weight` | The weights of the random, random recursive, and splicing mutations. See [Stage Weights](#stage-weights). |
| `pick_time_limits` | The picks that `FUZZ_PICK_MS` ended. A pick counts once. The value stays 0 with no limit. See [Fuzz Steps](mutations.md#fuzz-steps). |
| `donor_files` | The donor files of `DONOR_DIR` that gave their subtrees to the chunk store. See [Donor Files](chunk-store.md#donor-files). |
| `donor_failed` | The donor files that the chunk store did not get: empty files, files above 1 MiB, unreadable files, and files that give no tree. The files after the store became full also count. |

`-1` means that the value is not known. For example, `heap_kb` is `-1` on a platform without malloc statistics.

## Results for Each Stage

The `<stage>_` values give the outputs and the harness results of each stage of the fuzz stage, six values for each stage.
The stages come in the order of this table.
The token values are newer than the other columns, so they come last, after the donor values:

| Stage | Prefix | Label in the queue file names |
|---|---|---|
| Rules mutation | `rules_` | `op:gm-rules` |
| Random mutation | `random_` | `op:gm-random` |
| Random recursive mutation | `recursive_` | `op:gm-recursive` |
| Splicing mutation | `splice_` | `op:gm-splice` |
| Token mutation | `token_` | `op:gm-token` |

The stage of an output is the stage that `afl_custom_describe` gives for it.
So a test of a change to one stage can read the validity of the outputs of that stage.
The sum of `<stage>_outputs` over the five stages is `fuzz_outputs`.
The sum of `<stage>_ok` is `status_ok`, and the same for the other results.
A dropped output counts in `<stage>_outputs`, but it has no run, so it has no result.
The [campaign report](campaigns/README.md) shows a table of these values.

## Stage Weights

`random_weight`, `recursive_weight`, and `splice_weight` are the weights of the random, random recursive, and splicing mutations.
With `STAGE_WEIGHTS=fixed` (the default), they are the step variables, and they do not change.
With `STAGE_WEIGHTS=adaptive`, they are the current weights, which change after each 1,000 fuzz outputs (see [Adaptive Weights](mutations.md#adaptive-weights)).
The file shows them rounded to whole numbers, and at least 1 for a mutation that is not off.
In a tree with no recursion, the random recursive mutation has the weight 0, but its column does not show this.

## When the Mutator Writes a Line

The mutator writes the first line when it gets the first queue entry.
Then it writes a line at the first mutator call after each interval, and a last line when AFL++ stops.
A long stage outside the mutator can make a line late, so use `unix_time`, not the number of lines, as the time.

## Resumed Runs

A resumed run adds its lines to the same file.
A new run in an old output folder also adds its lines, because AFL++ does not remove this file.
Each run is a new process, so its counts and states start again from 0.
A file of an older mutator can have a header with fewer columns. Then use a new output folder, or remove the old file.
The campaign report finds a new session where a count drops, and sums the values of the last line of each session.
