Statistics File
===

The statistics file shows what the mutator does during a run.
Set `GRAMMAR_MUTATOR_STATS_SECONDS` to turn it on (see the [Configuration](../README.md#configuration) section of the README).
Each AFL++ instance writes its own file, `grammar_mutator_stats`, in its output folder (for example `out/default/`), next to the AFL++ `plot_data` file.

## Values

The values come in these groups:

| Group | Values | Details |
|---|---|---|
| Parses | `parses`, `failed_parses`, `limit_parses`, `pick_parses`, `new_parses` | [parsing.md](parsing.md) |
| Parse cache | `parser_states`, `lexer_states`, `cache_clears` | [Parse Cache](parsing.md#parse-cache) |
| Heap | `heap_kb` | |
| Trees of outputs | `fuzz_trees`, `trim_trees` | [Where a Tree Comes From](parsing.md#where-a-tree-comes-from) |
| Fuzz outputs | `fuzz_outputs`, `dup_outputs`, `big_outputs` | [Dropped Outputs](mutations.md#dropped-outputs) |
| Harness results | `status_ok`, `status_syntax`, `status_error`, `status_other`, `status_none` | [harness-status.md](harness-status.md) |
| Chunk store | `chunks`, `chunk_kb`, `full_adds` | [Limits](chunk-store.md#limits) |
| Stages | `<stage>_outputs`, `<stage>_ok`, `<stage>_syntax`, `<stage>_error`, `<stage>_other`, `<stage>_none` for each stage | [Results for Each Stage](#results-for-each-stage) |
| Stage weights | `random_weight`, `recursive_weight`, `splice_weight` | [Stage Weights](#stage-weights) |
| Pick time limits | `pick_time_limits` | [Fuzz Steps](mutations.md#fuzz-steps) |
| Donor files | `donor_files`, `donor_failed` | [Donor Files](chunk-store.md#donor-files) |
| Token stage | `token_outputs`, `token_ok`, `token_syntax`, `token_error`, `token_other`, `token_none` | [Results for Each Stage](#results-for-each-stage) |

The file starts with this header line:

```
# unix_time, parses, failed_parses, limit_parses, parser_states, lexer_states, heap_kb, pick_parses, new_parses, fuzz_trees, trim_trees, cache_clears, fuzz_outputs, dup_outputs, big_outputs, status_ok, status_syntax, status_error, status_other, status_none, chunks, chunk_kb, full_adds, rules_outputs, rules_ok, rules_syntax, rules_error, rules_other, rules_none, random_outputs, random_ok, random_syntax, random_error, random_other, random_none, recursive_outputs, recursive_ok, recursive_syntax, recursive_error, recursive_other, recursive_none, splice_outputs, splice_ok, splice_syntax, splice_error, splice_other, splice_none, random_weight, recursive_weight, splice_weight, pick_time_limits, donor_files, donor_failed, token_outputs, token_ok, token_syntax, token_error, token_other, token_none
```

Each line after it holds these values:

| Value | Meaning |
|---|---|
| `unix_time` | The time of the line, in seconds since 1970 |
| `parses` | The number of queue entries that the mutator parsed. The mutator parses only a test case that has no usable tree file. The parses of the donor files do not count. |
| `failed_parses` | The number of parses of queue entries that gave no tree |
| `limit_parses` | The number of parses of queue entries that passed the time limit (see `PARSE_TIME_BUDGET_MS`) |
| `parser_states` | The number of states in the prediction cache of the ANTLR parser |
| `lexer_states` | The number of states in the prediction cache of the ANTLR lexer |
| `heap_kb` | The heap in use of the whole `afl-fuzz` process, in KB |
| `pick_parses` | The parses of a queue entry that AFL++ picked, and that had no usable tree file. This value stays near 0, because AFL++ gives each entry to the mutator as a new entry first. For example, it counts an entry whose tree file was removed during the run |
| `new_parses` | The parses of a new queue entry that got no tree from the mutator. Examples are a seed with no tree file, a find of an AFL++ stage, and a synced entry. |
| `fuzz_trees` | The new queue entries that got the tree of a fuzz output, with no parse |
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
| `full_adds` | The new queue entries that the chunk store did not add, because of `CHUNK_STORE_MAX_MB`, or because the store could get more than 2<sup>30</sup> subtrees. A picked entry or a trimmed entry does not count again. |
| `<stage>_outputs` | The outputs of the stage, also the dropped ones. See [Results for Each Stage](#results-for-each-stage). |
| `<stage>_ok`, `<stage>_syntax`, `<stage>_error`, `<stage>_other`, `<stage>_none` | The runs of the fuzz outputs of the stage, by the result that the harness reported, as for the `status_` values |
| `random_weight`, `recursive_weight`, `splice_weight` | The weights of the random, random recursive, and splicing mutations. See [Stage Weights](#stage-weights). |
| `pick_time_limits` | The picks that `FUZZ_PICK_MS` ended. A pick counts once. The value stays 0 with no limit. |
| `donor_files` | The donor files of `DONOR_DIR` that gave their subtrees to the chunk store. See [Donor Files](chunk-store.md#donor-files). |
| `donor_failed` | The donor files that the chunk store did not get. These are empty files, files above 1 MiB, files that the mutator cannot read, and files that give no tree. Also the files after the store became full count. |

`parses` is the sum of `pick_parses` and `new_parses`.

## Results for Each Stage

The 24 values after `full_adds` and the last 6 values give the outputs and the harness results for each stage of the fuzz stage.
The stages come in this order, with six values each.
The token stage is newer than the other columns, so its values come last, after the donor values:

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
The sum of `<stage>_ok` over the five stages is `status_ok`, and the same for the other results.
A dropped output counts in `<stage>_outputs`, but it has no run, so it has no result.
The [campaign report](campaigns/README.md) shows a table of these values when the file has them.

## Stage Weights

The 3 values `random_weight`, `recursive_weight`, and `splice_weight` are the weights of the random, random recursive, and splicing mutations.
With `STAGE_WEIGHTS=fixed` (the default), they are the weights of the draw, and they do not change.
These are the step variables, but a value above 1,073,741,823 shows as 1,073,741,823.
With `STAGE_WEIGHTS=adaptive`, they are the current weights, which change after each 1,000 fuzz outputs (see [Adaptive Weights](mutations.md#adaptive-weights)).
The file shows them rounded to the nearest whole number, and at least 1 for a mutation that is not off.
The mutator keeps 16 more bits for the draw.
In a tree with no recursion, the random recursive mutation has the weight 0, but its column does not show this.
The campaign report shows the weights of the runs whose weights changed.

## When the Mutator Writes a Line

The mutator writes the first line when it gets the first queue entry.
Then it writes a line at the first mutator call after the interval, and a last line when AFL++ stops.
A long stage outside the mutator can make a line late, so use `unix_time`, not the number of lines, as the time.
`-1` means that the value is not known. For example, `heap_kb` is `-1` on a platform without malloc statistics.

## Resumed Runs

A resumed run adds its lines to the same file.
A new run in an old output folder also adds its lines to the file. AFL++ does not remove this file.
A file from an older version of the mutator has a header with fewer columns. A resumed run then writes lines that do not match it. Use a new output folder, or remove the old file.
Each run is a new process, so the counts and the states start again from 0 in its first line.
The campaign report finds a new session at a count that drops. It sums the harness results and the stage values of the last line of each session.
The window of its growth values starts no earlier than the first line of the last session.
