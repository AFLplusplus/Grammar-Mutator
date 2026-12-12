Settings
===

The mutator reads these environment variables.
All of them are optional.
Set them in the environment of `afl-fuzz`.
The [README](../README.md#configuration) gives an example.

Each table gives the default and the effect of a setting, and the section that explains it.

## Mutations

These settings control the mutations and the trimming (see [mutations.md](mutations.md)).

| Variable | Default | Effect | Details |
|---|---|---|---|
| `RANDOM_MUTATION_STEPS` | 1000 | The weight of the random mutation. `0` turns it off. | [Fuzz Steps](mutations.md#fuzz-steps) |
| `RANDOM_RECURSIVE_MUTATION_STEPS` | 1000 | The weight of the random recursive mutation. `0` turns it off. | [Fuzz Steps](mutations.md#fuzz-steps) |
| `SPLICING_MUTATION_STEPS` | 1000 | The weight of the splicing mutation. `0` turns it off. | [Fuzz Steps](mutations.md#fuzz-steps) |
| `STAGE_WEIGHTS` | `fixed` | `adaptive` changes the three weights above during the run, by the finds for each output and the valid outputs for each run of each mutation. | [Adaptive Weights](mutations.md#adaptive-weights) |
| `RULES_MUTATION_STEPS` | 1000 | The largest number of rules mutations in one pick of an entry. `0` turns the rules mutation off. | [Rules Mutation](mutations.md#rules-mutation) |
| `RULES_MUTATION_ONCE` | 1 | `1`: the rules mutation of an entry goes on in its next pick. `0`: it starts again at each pick. | [Rules Mutation](mutations.md#rules-mutation) |
| `ALTERNATIVE_WEIGHTS` | no file | The path of a JSON file that gives weights to alternatives of the grammar. The generator picks rules by weight, and the rules mutation skips rules of weight 0. | [alternative-weights.md](alternative-weights.md) |
| `REGEN_SIZE_FACTOR` | 0 (off) | With a value F above 0, the limit of a new subtree is F × the bytes of the replaced node, from 32 to 1000. A forced rule can go above it. | [Sized Regeneration](mutations.md#sized-regeneration) |
| `TRIMMING_STEPS` | 30 | The largest number of trimming steps for each queue entry. `0` turns trimming off. | [Trimming](mutations.md#trimming) |

## Chunk Store and Donors

These settings control the chunk store, the store of subtrees for the splicing mutation (see [chunk-store.md](chunk-store.md)).

| Variable | Default | Effect | Details |
|---|---|---|---|
| `SPLICE_RARE_DONORS` | 0 | `1` makes the splicing mutation and the children from the store (`POOL_FIRST_PERCENT`) prefer subtrees that the queue repeats less. | [Picking a Donor](chunk-store.md#picking-a-donor) |
| `SPLICE_MAX_NODES` | 0 (no limit) | The largest subtree, in nodes, that the splicing mutation or `POOL_FIRST_PERCENT` inserts. | [Limits](chunk-store.md#limits) |
| `POOL_FIRST_PERCENT` | 0 (off) | In this percent (0 to 100) of the nonterminal children that the generator adds below the root, it first tries a chunk of the store. Only the random and rules mutations use it. A try fails if no chunk of the type fits in the limit of the child. | [Children from the Chunk Store](mutations.md#children-from-the-chunk-store) |
| `DONOR_DIR` | no folder | The path of a folder of donor files. At the start, the mutator adds the subtrees of each file to the chunk store. The files are not queue entries. A folder that does not exist stops AFL++. | [Donor Files](chunk-store.md#donor-files) |
| `CHUNK_STORE_MAX_MB` | 1024 | The largest memory of the chunk store in MiB. `0` removes the limit. | [Limits](chunk-store.md#limits) |

## Token Stage

These settings control the token mutation and the texts of the token dictionary (see [Token Stage](mutations.md#token-stage)).

| Variable | Default | Effect | Details |
|---|---|---|---|
| `TOKEN_MUTATION_STEPS` | 0 (off) | The weight of the token mutation, which replaces the text of one token. Only a `.g4` grammar has tokens. It is a share of the steps that are not rules steps: 1000 with the defaults gives one quarter of them. | [Token Stage](mutations.md#token-stage) |
| `TOKEN_DICT` | no file | The path of a JSON file with texts for the token types of a `.g4` grammar. The token mutation and the generator use them. A bad file stops the mutator at the start. `grammars/standard-texts` has a file of standard literal texts for JavaScript. | [Token Stage](mutations.md#token-stage) |
| `TOKEN_DICT_PERCENT` | 50 | The share in percent (0 to 100) of the generated nodes of a token type that get a dictionary text. Only a type with dictionary texts counts. | [Token Stage](mutations.md#token-stage) |

## Parsing

These settings limit the parse of a test case (see [parsing.md](parsing.md)).

| Variable | Default | Effect | Details |
|---|---|---|---|
| `PARSE_TIME_BUDGET_MS` | 50 | The smallest time limit in ms for the parse of a test case. `0` removes the limit. | [Parse Time Limit](parsing.md#parse-time-limit) |
| `PARSE_CACHE_STATES` | 25000 | The largest number of states in the parse cache. `0` removes the limit. | [Parse Cache](parsing.md#parse-cache) |

## Run Limits

These settings limit one pick of an entry and the duplicate check of the outputs.

| Variable | Default | Effect | Details |
|---|---|---|---|
| `FUZZ_STEPS_MAX` | 700 | The largest number of fuzz steps in one pick of an entry. `0` removes the limit. | [Fuzz Steps](mutations.md#fuzz-steps) |
| `FUZZ_PICK_MS` | 0 (off) | The longest wall time of one pick of an entry, in ms (0 to 3600000). After this time, the rest of the pick gives no output. | [Fuzz Steps](mutations.md#fuzz-steps) |
| `OUTPUT_HASHES` | 1048576 (8 MiB) | The number of output hashes that the duplicate check keeps. `0` turns the check off. | [Dropped Outputs](mutations.md#dropped-outputs) |

## Statistics

This setting turns on the statistics file.

| Variable | Default | Effect | Details |
|---|---|---|---|
| `GRAMMAR_MUTATOR_STATS_SECONDS` | no file | Write a line of statistics every this many seconds (1 to 86400) to `grammar_mutator_stats` in the AFL++ output folder of the instance. | [statistics-file.md](statistics-file.md) |
