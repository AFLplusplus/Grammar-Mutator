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

The file starts with this header line:

```
# unix_time, parses, failed_parses, limit_parses, parser_states, lexer_states, heap_kb, pick_parses, new_parses, fuzz_trees, trim_trees, cache_clears, fuzz_outputs, dup_outputs, big_outputs, status_ok, status_syntax, status_error, status_other, status_none, chunks, chunk_kb, full_adds
```

Each line after it holds these values:

| Value | Meaning |
|---|---|
| `unix_time` | The time of the line, in seconds since 1970 |
| `parses` | The number of test cases that the mutator parsed. The mutator parses only a test case that has no usable tree file. |
| `failed_parses` | The number of parses that gave no tree |
| `limit_parses` | The number of parses that passed the time limit (see `PARSE_TIME_BUDGET_MS`) |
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

`parses` is the sum of `pick_parses` and `new_parses`.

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
