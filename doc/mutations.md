Mutations and Trimming
===

The mutator changes the tree of a test case, not its bytes.
The examples use the tree of `[1,22]` in [flat-tree.md](flat-tree.md#node-records).
[settings.md](settings.md) gives the default of each setting.

## Fuzz Steps

AFL++ picks a queue entry and calls the mutator once for each fuzz step of the pick.
The energy of the entry sets the number of steps, as for the havoc stage of AFL++.

![One pick of a queue entry](images/mutations-pick.svg)

Each step does these checks in this order:

1. After `FUZZ_STEPS_MAX` steps or `FUZZ_PICK_MS` ms in the pick, the step gives no output and no run.
2. While the entry has rules pairs left for the pick, every second step is a [rules mutation](#rules-mutation).
3. With `TOKEN_MUTATION_STEPS`, a counter turns a share of the other steps into [token steps](#token-stage).
4. Each other step draws the random, random recursive, or splicing mutation. Their weights are `RANDOM_MUTATION_STEPS`, `RANDOM_RECURSIVE_MUTATION_STEPS`, and `SPLICING_MUTATION_STEPS`. In a tree with no recursion, the random recursive weight is 0.

The mutation gives an [edit](#edits), and the edit gives the output.
A [dropped output](#dropped-outputs) gets no run, but it counts as a step.

**Step limit.** AFL++ can double the steps of a pick at each new find, so a pick can have thousands of steps.
`FUZZ_STEPS_MAX` limits them, so AFL++ picks more entries in the same time.
AFL++ trims each entry at its first pick, so more picks also give more trim time.
Thus the default of `TRIMMING_STEPS` is low.
The limit helps most with a slow target, and it can give fewer edges with a fast target.
To compare on your target, also run with `FUZZ_STEPS_MAX=0` and `TRIMMING_STEPS=100`.

**Time limit.** `FUZZ_PICK_MS` limits the wall time of a pick.
The clock starts at the first `afl_custom_fuzz` call after `afl_custom_queue_get`.
After the limit, each call of the pick gives no output.
So a slow entry takes about `FUZZ_PICK_MS` ms of fuzz time, plus the run of its last output.
The later splice rounds of the mixed mode do not start it again, and the trim calls have no limit.
`pick_time_limits` in the [statistics file](statistics-file.md) counts the picks that this limit ended.

**Fixed step count.** To give each pick a fixed number of steps, build with `FIXED_FUZZ_COUNT=1` (CMake: `-DFIXED_FUZZ_COUNT=ON`).
The library then exports `afl_custom_fuzz_count`.
The number is the rules steps of the pick, plus the three weights, plus `TOKEN_MUTATION_STEPS`, at most `FUZZ_STEPS_MAX`.
Run `make clean` before you change this option on a make build.

### Adaptive Weights

With `STAGE_WEIGHTS=adaptive`, the weights of the random, random recursive, and splicing mutations change during the run.
A mutation that finds more new queue entries for each output, or gives more valid outputs for each run, gets a larger weight.
The rules steps keep their turns.
After each 1,000 fuzz outputs (not counting the token outputs), the mutator calculates the new weights:

1. The find rate of a mutation is its finds divided by its outputs. A find is a new queue entry with the bytes of an output of the mutation.
2. The OK rate is the runs that the [harness](harness-status.md) reported as OK, divided by the runs.
3. The find share of a mutation is its part of the sum of the find rates. The OK share is the same for the OK rates. The score is the mean of the two shares. With no finds or no OK runs (for example, with no harness), only the other share counts. With neither, the weights do not change.
4. The new weight is the configured weight × n × the score, and at least a tenth of the configured weight. n is the number of mutations with outputs and a configured weight above 0. The other mutations keep their weights.

The find rate is for each output, because a dropped output also uses a step.
The OK rate is for each run, because only a run can be valid.
Equal scores keep the configured weights, and the floor keeps each mutation in use.
After each calculation, each count loses 1/32 of its value, so the weights follow the rates as they change.
For example, the find shares 1/2, 1/4, 1/4 and the OK shares 1/4, 1/4, 1/2 change the weights 1000, 1000, 1000 to 1125, 750, 1125.
The [statistics file](statistics-file.md#stage-weights) shows the weights.

## Edits

A mutation does not change the tree of the entry.
It gives an edit, which replaces one node of the tree with a donor subtree.
The donor is a new subtree, another subtree of the same tree, or a chunk of the [chunk store](chunk-store.md).
A trim step is an edit too.

The output is the bytes of the tree, with the bytes of the donor in place of the bytes of the node.
The byte offsets of the nodes (`byte_off` in [flat-tree.md](flat-tree.md#node-records)) give the cut points.
So the mutator writes the output without a new tree:

![The output of an edit](images/mutations-edit.svg)

The mutator builds the tree of an output only if AFL++ keeps the output as a new queue entry, or if a trim step succeeds.
The new entry then needs no parse (see [parsing.md](parsing.md#where-a-tree-comes-from)).

## The Four Mutations

Each mutation picks a node and gives it a new subtree.
AFL++ adds the name of the stage to each queue entry that the stage finds, for example `op:gm-rules`.
This table shows one possible output of each mutation for the entry `[1,22]`:

| Mutation | Stage name | Replaced node | New subtree | Output |
|---|---|---|---|---|
| Rules | `op:gm-rules` | node 6, `<items>` with rule 0 | a new `<items>` with rule 1: `3,4` | `[1,3,4]` |
| Random | `op:gm-random` | node 7, `<number>` | a new random `<number>`: `5` | `[1,5]` |
| Random recursive | `op:gm-recursive` | node 2, `<items>` | node 2 repeated around node 6 once: `1,1,22` | `[1,1,22]` |
| Splicing | `op:gm-splice` | node 7, `<number>` | the chunk of another entry: `7` | `[1,7]` |

### Rules Mutation

The rules mutation tries every other rule at every nonterminal node, in tree order.
For each node and rule pair, it gives the node a new subtree that starts with that rule.
It tries each pair once in a run, with at most `RULES_MUTATION_STEPS` pairs in one pick.
The next pick of the entry goes on from there, so a large tree takes several picks.
A successful trim starts the pairs again, because the trimmed tree has other pairs.
With `RULES_MUTATION_ONCE=0`, each pick starts again at the first pair.
With `ALTERNATIVE_WEIGHTS`, the mutation skips each rule of weight 0 (see [alternative-weights.md](alternative-weights.md)).

To try all pairs at each pick, build with `FIXED_FUZZ_COUNT=1`.
Then set `RULES_MUTATION_ONCE=0`, `FUZZ_STEPS_MAX=0`, and a very large `RULES_MUTATION_STEPS`.
The other weights must add up to the pair count or more, because the rules steps take only every second step.

### Random Mutation

The random mutation picks a random nonterminal node.
It gives the node a new random subtree of the same type from the generator of the grammar.
Without weights, the generator gives the same chance to each rule that fits the length limit.
With `ALTERNATIVE_WEIGHTS`, it picks each rule by weight.

### Sized Regeneration

By default, the generator of the random and rules mutations stops at the global limit of 1000 bytes of text.
So a small node can get a subtree much larger than itself.
With `REGEN_SIZE_FACTOR=F` (a whole number above 0), the limit for a replaced node is min(1000, max(`minimal cost`, 32, F × `bytes`)):

- `bytes` is the length of the text of the replaced subtree.
- `minimal cost` is the length of the shortest text of the node type. Below it, the generator copies a stored minimal tree and ignores the rule. So this floor keeps the forced rule of a rules mutation.
- The floor of 32 bytes lets an empty node get a subtree. Without it, a node with no text gets the limit 0, and the random mutation fails on it.

A forced rule can still cost more than the limit, because the generator always builds the rule that it gets.
Its children then get minimal trees.

### Random Recursive Mutation

A recursion is a parent and a child of the same type, for example an expression in an expression (see [Random Picks](flat-tree.md#random-picks)).
The random recursive mutation picks a random recursion of the tree.
It repeats the parent around the child 2<sup>n</sup> more times, with a random n from 0 to 10.
If the repeats add more than 1,024 bytes, the mutation tries again with a new recursion and a new n.
After 8 such tries, the output has the bytes of the entry.

### Splicing Mutation

The splicing mutation picks a random nonterminal node.
It gives the node a chunk of the same type from the [chunk store](chunk-store.md): a subtree of a queue entry or of a donor file.
`SPLICE_RARE_DONORS` and `SPLICE_MAX_NODES` change the choice (see [Picking a Donor](chunk-store.md#picking-a-donor) and [Limits](chunk-store.md#limits)).

### Children from the Chunk Store

With `POOL_FIRST_PERCENT=P`, parts of the new subtree of a random or rules mutation come from the [chunk store](chunk-store.md).
So these parts have the text of real test cases.
The generator calls a hook for each nonterminal child that a rule makes, at each depth below the root:

1. In P% of the calls, the hook picks a chunk of the type of the child.
2. If the text of the chunk fits in the limit of the child, the chunk becomes the child.
3. Else the hook picks again, with at most 8 picks in all.
4. If no pick fits, or if the type has no chunk, the generator builds the child.

A chunk brings all nodes of its subtree, so more than P% of the nodes can come from the store.
The root always comes from the generator, so the rules mutation keeps its rule.
`SPLICE_RARE_DONORS` and `SPLICE_MAX_NODES` apply as for the splicing mutation.
`grammar_generator-<name>` and the trim steps do not use the hook.
For example, the rules mutation of node 6 with rule 1 can give `22,1,22`.
This is the chunk `22`, a comma, and the chunk `1,22`, so the output is `[1,22,1,22]`.

## Token Stage

A `.g4` grammar has token types: the keys of its lexer rules, for example `<Identifier>`.
A parsed token is a node of its token type with one leaf, which holds the text of the token.
A generated token is a subtree of single characters, so the generator seldom writes a name or a literal that the target knows.
The token stage writes such texts.
A JSON grammar has no token types, so the settings of this section do nothing, and the mutator prints one warning.

**Token steps.** `TOKEN_MUTATION_STEPS=N` turns on the stage `token` (`op:gm-token`).
A token step gives one token node of the tree a new text, with the shape of a parsed token.
The tree of a kept output can differ from the parse of its bytes, for example if the lexer reads `-0` as two tokens.
The candidate texts of a token node come from three sources:

- the dictionary texts of its type (`TOKEN_DICT`);
- the texts of the other token nodes of its type in the tree;
- only for a text of decimal digits, the boundary numbers `0 1 127 128 255 256 32767 32768 65535 65536 2147483647 2147483648 4294967295 4294967296 9007199254740991 9007199254740992 18446744073709551615`.

A step picks a token node, then a source, then a text, each with an even chance.
So a type with many dictionary texts does not hide the other sources.
The text of the node is not a candidate, and a tree with no candidate gives no output.

**Share of the token steps.** N is a weight, as the other three weights are.
The token steps take the share N / (N + W) of the steps that are not rules steps.
W is the sum of the three other weights of the pick.
For example, `TOKEN_MUTATION_STEPS=1000` with the default weights gives one quarter of these steps.
A counter over the whole run gives the places of the token steps, with no random draw.
So the share does not depend on the length of a pick or on the [adaptive weights](#adaptive-weights).

**Dictionary.** `TOKEN_DICT=<file>` gives texts for the token types.
The file is a JSON object from a token type to a list of texts:

```json
{
  "<Identifier>": ["Math", "clz32", "Symbol"],
  "<DecimalLiteral>": ["-0", "1e308"]
}
```

The key of a token type is its key in the JSON grammar of the build: `grammars/g4_grammar.json`, or `f1/grammar.json` in a CMake build folder.
A text is a JSON string of 1 to 256 bytes, and it can hold any byte, also `\u0000`.
The mutator removes repeated texts, and it reads each object of a repeated key.
It stops at the start for a bad file:

- a file that it cannot read, or that is not a JSON object of lists of strings;
- a text of 0 bytes or more than 256 bytes;
- a key that is not a token type of the grammar.

To find these problems before a run, check the file against the parse map of the build:

```bash
uv run python -m grammar_mutator.grammar.token_dict_check grammars/g4_parse_map.json names.json
```

A CMake build writes the parse map to `f1/parse_map.json` in the build folder.
A file that the check accepts is a file that the mutator accepts.
The check also requires UTF-8.
The folder `grammars/standard-texts` has files in this format with literal texts from the language standard.
A campaign makes the dictionary of each target (see [Target dictionary](campaigns/README.md#target-dictionary)).

**Generator.** The random and rules mutations also write dictionary texts.
`TOKEN_DICT_PERCENT` sets the share of the generated nodes of a type with dictionary texts that get a dictionary text.
The text can be longer than the length limit of the node, and the later children of the parent then get their smallest trees.
The generator does not replace the root of a rules step, so the root keeps its rule.
`grammar_generator-<name>` and the trim do not use the dictionary.
With `TOKEN_DICT_PERCENT=0`, or with no dictionary, the random draws do not change.

## Dropped Outputs

The fuzz stage drops an output that brings nothing new, and AFL++ does no run for it:

- An output equal to the entry, or to an earlier output of this run. A table of `OUTPUT_HASHES` slots keeps the hashes of the earlier outputs. A new hash replaces the old hash in its slot, so the check can forget an output.
- An output above the size limit of AFL++. The mutator does not cut it.

So each pick ends sooner.
The random and splicing mutations also pick again if the new subtree has the text of the old one, with at most 8 tries.
`dup_outputs` and `big_outputs` in the [statistics file](statistics-file.md) count the dropped outputs.

## Trimming

AFL++ trims each new queue entry at its first pick.
The trim tries to make the test case smaller and keep the same coverage.
It has two stages, in this order, and each trim step is an edit:

- **Subtree trimming** visits the nonterminal nodes from the root down. Each step gives a node the smallest subtree of its type.
- **Recursive trimming** visits the recursions from the root down. Each step puts the child of a recursion in the place of its parent. In `[1,22]`, node 6 in the place of node 2 gives `[22]`.

AFL++ runs the target once for each step, but not for an empty output.
If the coverage stays the same, the trim keeps the new tree, even if it has more bytes.
The trim stops after `TRIMMING_STEPS` tries and keeps what it has trimmed by then.
For no limit in practice, set a very large value, for example `1000000000`.
