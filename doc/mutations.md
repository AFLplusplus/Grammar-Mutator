Mutations and Trimming
===

The mutator changes the tree of a test case, not its bytes.
This document explains the fuzz steps, the edits that give the outputs, the four mutations, the token stage, the dropped outputs, and trimming.
The examples use the tree of `[1,22]` in [flat-tree.md](flat-tree.md#node-records).
The [Configuration](../README.md#configuration) section of the README lists the settings.

## Fuzz Steps

AFL++ picks a queue entry and calls the mutator once for each fuzz step of the pick.
AFL++ sets the number of steps from the energy of the entry, as for its havoc stage (in custom-only mode, twice as many steps).
An entry that is fast, new, or finds new coverage gets more steps.

Each step picks its mutation.
While the entry has rules pairs left for the pick, every second step is a rules mutation.
The other steps pick the random, random recursive, or splicing mutation.
The three step variables are their weights, so equal values give equal shares.
In a tree with no recursion, the random recursive mutation has the weight 0.
With `STAGE_WEIGHTS=adaptive`, the weights change during the run (see [Adaptive Weights](#adaptive-weights)).
With `TOKEN_MUTATION_STEPS`, a share of the steps are token steps (see [Token Stage](#token-stage)).

AFL++ can double the steps of a pick at each new find in the pick, up to a limit.
So a pick can have thousands of steps.
`FUZZ_STEPS_MAX` (default 700) limits the steps of a pick.
After this many steps, the mutator gives no output, and AFL++ does no run for the rest of the pick.
A [dropped output](#dropped-outputs) also counts as a step.
AFL++ still calls the mutator for the rest of the pick, and counts these calls in the custom mutator stage of its statistics.

With the limit, AFL++ picks more entries in the same time.
AFL++ trims each entry at its first pick, so more picked entries also give more trim time.
The default of 30 trim steps keeps the trim time low.
If you set a higher `FUZZ_STEPS_MAX` or `0`, AFL++ picks fewer entries, and you can set a higher `TRIMMING_STEPS`.
The limit helps most when one pick takes a long time, for example with a slow target.
With a fast target, the limit can give fewer edges in a long campaign.
To compare, also run with `FUZZ_STEPS_MAX=0` and `TRIMMING_STEPS=100` on your target.

`FUZZ_PICK_MS` limits the wall time of a pick.
The default is `0`, which means no limit.
The largest value is 3,600,000 (one hour).
The clock of a pick starts at the first `afl_custom_fuzz` call after `afl_custom_queue_get`.
If a call comes `FUZZ_PICK_MS` ms or more after that first call, it gives no output. Each later call of the pick also gives no output, as with `FUZZ_STEPS_MAX`.
In the mixed mode, AFL++ calls the custom stage again for the same entry after each splice round.
These later rounds do not start the clock again, so the limit is for the whole pick.
The limit does not apply to trim calls.
The next `afl_custom_queue_get` starts a new pick with a new clock.
After `FUZZ_STEPS_MAX` steps, the pick has ended, and the calls of the pick read no clock.
Thus the time limit does not end a pick that the step limit ended first.
The statistics file counts the picks that the time limit ended in `pick_time_limits`.
A slow entry then takes about `FUZZ_PICK_MS` ms of fuzz time, plus the run of its last output.

To give each pick the old fixed number of steps, build with `FIXED_FUZZ_COUNT=1` (CMake: `-DFIXED_FUZZ_COUNT=ON`).
The library then exports `afl_custom_fuzz_count`.
A pick then has the rules steps of the pick, plus the step variables of the other mutations, plus `TOKEN_MUTATION_STEPS`.
The random recursive mutation counts only for a tree with a recursion.
The steps still mix the mutations.
`FUZZ_STEPS_MAX` also limits this number.
Run `make clean` before you change this option on a make build.

### Adaptive Weights

With `STAGE_WEIGHTS=adaptive`, the weights of the random, random recursive, and splicing mutations change during the run.
A mutation that finds more new queue entries for each output or gives more valid outputs for each run gets a larger weight.
The default is `fixed`: the three step variables are the weights, and the mutator draws the same random numbers as without the setting.
In both modes, the rules mutation stays at every second step, and the step variables set the step count of a `FIXED_FUZZ_COUNT` build.

The mutator counts these values for each of the three mutations:

- The outputs: all outputs of the mutation, also the [dropped outputs](#dropped-outputs).
- The finds: the new queue entries that have the bytes of an output of the mutation.
- The runs: the outputs that AFL++ ran. A dropped output gives no run.
- The OK runs: the runs that the [harness](harness-status.md) reported as OK.

A find of another AFL++ stage, of a trim step, or of the rules mutation does not count.
After each 1,000 outputs of the fuzz stage, the mutator calculates the new weights:

1. The find rate of a mutation is its finds divided by its outputs. The OK rate is its OK runs divided by its runs. A mutation with outputs but no runs has the OK rate 0.
2. The find share of a mutation is its find rate divided by the sum of the find rates. The OK share is the same for the OK rates.
3. The score of a mutation is the mean of its two shares. With no finds, the score is the OK share. With no OK runs (for example, with no harness), the score is the find share. With neither, the weights do not change.
4. The new weight is the configured weight × n × the score. n is the number of mutations with outputs in the counts and a configured weight above 0. So equal scores keep the configured weights.
5. The new weight is at least a tenth of the configured weight. So each mutation still gets steps, and its rates stay current.

The find rate is for each output, because each output uses a step of the pick, also a dropped output (see `FUZZ_STEPS_MAX`).
So a mutation that gives many dropped outputs does not get a larger weight for its few runs.
The OK rate is for each run, because only a run can be valid.
A mutation with no outputs in the counts has no rates (0 divided by 0), so it keeps its weight.
This occurs, for example, for the random recursive mutation when the picked trees have no recursion.
A mutation with the configured weight 0 keeps the weight 0.
The scores of the other mutations add up to 1.
After each calculation, each count loses 1/32 of its value.
So the counts show approximately the last 32,000 outputs, and the weights follow the rates as they change during the run.
A new weight applies from the next step, also in the middle of a pick.

For example, take the configured weights 1000, 1000, and 1000, the find shares 1/2, 1/4, and 1/4, and the OK shares 1/4, 1/4, and 1/2.
The scores are 3/8, 1/4, and 3/8, so the new weights are 1125, 750, and 1125.

The calculation uses integers in fixed point, so no value can overflow.
The new weights keep 16 bits after the binary point, so small configured weights also adapt.
For example, the configured weights 1, 1, and 1 with the find shares 2/3, 1/6, and 1/6 give 2, 0.5, and 0.5.
For the draw, the mutator shifts the three weights right by the same number of bits until each is at most 1,073,741,823.
The shift keeps the ratios.
As in the fixed mode, a configured weight above 1,073,741,823 counts as 1,073,741,823.
The [statistics file](statistics-file.md#stage-weights) shows the weights.

## Edits

A mutation does not change the tree of the entry.
It gives an edit: a list of replacements.
Each replacement names a node of the tree and a donor subtree for its place.
The donor is a new subtree that the mutator builds, another subtree of the same tree, or a chunk of the [chunk store](chunk-store.md).
The replaced nodes do not overlap, and an edit has at most 8 of them.
Each mutation and each trim step uses one replacement.

The output is the bytes of the tree, with the bytes of each donor in place of the bytes of its node.
The byte offsets of the nodes (`byte_off` in [flat-tree.md](flat-tree.md#node-records)) give the cut points, so the mutator writes the output without a new tree:

![The output of an edit](images/mutations-edit.svg)

The mutator builds the tree of an output only if AFL++ keeps the output as a new queue entry, or if a trim step succeeds.
The new queue entry then gets this tree, and the mutator does not parse it.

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

The rules mutation tries every other rule at every nonterminal node of the tree, in tree order.
For each node and rule pair, it gives the node a new subtree that starts with that rule.
Parts of this subtree below its root can come from the chunk store (see [Children from the Chunk Store](#children-from-the-chunk-store)).
It tries each pair once in a run, at most `RULES_MUTATION_STEPS` pairs in one pick of the entry.
The next pick of the entry goes on from where the last pick stopped, so a large tree takes several picks.
With `FUZZ_STEPS_MAX`, a pick has at most `FUZZ_STEPS_MAX / 2` rules mutations (rounded up), unless the weights of the other mutations are all 0.
A successful trim starts the rules mutation of the entry again, because the trimmed tree has other pairs.
With `RULES_MUTATION_ONCE=0`, each pick starts again at the first pair.
So only the first pairs run: about half of the steps of a pick, and at most `RULES_MUTATION_STEPS`.
To try all pairs at each pick, as older versions did, build with `FIXED_FUZZ_COUNT=1`.
Also set `RULES_MUTATION_ONCE=0`, `FUZZ_STEPS_MAX=0`, and a very large `RULES_MUTATION_STEPS`.
The rules steps still take only every second step of the pick.
So a pick tries all pairs only if the tree has no more pairs than the sum of the step variables of the other mutations.
The new subtree has the generation limit of the node (see [Sized Regeneration](#sized-regeneration)).
A forced rule can need more bytes than that limit, because the generator always builds the rule that it gets.
With `ALTERNATIVE_WEIGHTS`, the rules mutation skips each pair whose rule has the weight 0, and the pair count does not count it.
Below the root of the new subtree, the generator picks the rules by weight (see [alternative-weights.md](alternative-weights.md)).

### Random Mutation

The random mutation picks a random nonterminal node.
It gives the node a new random subtree of the same node type.
Parts of this subtree below its root can come from the chunk store (see [Children from the Chunk Store](#children-from-the-chunk-store)).
The generator code of the grammar makes this subtree, as for `grammar_generator-<name>`.
The new subtree has the generation limit of the node (see [Sized Regeneration](#sized-regeneration)).

Without weights, the generator gives the same chance to each rule that fits the length limit.
`ALTERNATIVE_WEIGHTS` names a file that gives a weight to alternatives of the grammar (see [alternative-weights.md](alternative-weights.md)).
The generator then picks each rule by weight, and does not pick a rule of weight 0 if another rule fits.

### Sized Regeneration

The generator of the grammar stops at a limit in bytes of terminal text.
By default, the random and rules mutations give it the global limit, 1000 bytes.
So a small node can get a subtree much larger than itself.
Set `REGEN_SIZE_FACTOR` to a whole number F above 0 to change this.
The limit for a replaced node is then min(1000, max(`minimal cost`, 32, F × `bytes`)).
`bytes` is the length of the text of the replaced subtree.
`minimal cost` is the length of the shortest text that the grammar allows for the node type.
Below the minimal cost, the generator builds a stored minimal tree and ignores the rule index.
So the floor keeps the forced rule of the rules mutation.
A forced rule can still cost more than the limit, and its children then get minimal trees.
Each subtree reports the length of its text to its parent, also a minimal tree.
The fixed floor of 32 bytes lets an empty node get a subtree.
Without it, a node with no text and a minimal cost of 0 gets the limit 0, and only empty text fits.
The random mutation then fails on such nodes, which are about 17% of the nonterminals of generated trees.
The default 0 turns the setting off, and the global limit stays.
With the setting off, the outputs do not change.
A bad value gives a warning and 0.

### Random Recursive Mutation

A recursion is a parent and a child of the same type, for example an expression in an expression (see [Random Picks](flat-tree.md#random-picks)).
The random recursive mutation picks a random recursion of the tree.
It repeats the parent around the child 2<sup>n</sup> more times, with a random n from 0 to 10.
In the table, n is 0: node 2 (`1,22`) holds a copy of itself in the place of node 6 (`22`).
If the repeats add more than 1,024 bytes, the mutation tries again with a new recursion and a new n.
It makes at most 8 tries.
If all tries add too much, the output has the bytes of the entry.

### Splicing Mutation

The splicing mutation picks a random nonterminal node.
It gives the node a subtree of the same type from another queue entry.
The subtrees come from the [chunk store](chunk-store.md), which keeps each unique subtree of the queue once.
`SPLICE_RARE_DONORS` and `SPLICE_MAX_NODES` change the choice of the subtree (see [Picking a Donor](chunk-store.md#picking-a-donor) and [Limits](chunk-store.md#limits)).

### Children from the Chunk Store

By default, the generator builds all parts of the new subtree of a random or rules mutation.
With `POOL_FIRST_PERCENT=P`, a whole number from 1 to 100, parts of it can come from the [chunk store](chunk-store.md).
The store keeps the subtrees of the queue entries, so these parts have the text of real test cases.

The generator calls one hook for each nonterminal child that a rule makes.
In P% of these calls, the hook picks a chunk of the type of the child.
If the text of the chunk fits in the limit of the child, the chunk becomes the child.
The generator then does not build the child.
Else the hook picks again, with at most 8 picks in all.
If no pick fits, or if the type has no chunk, the generator builds the child as usual.
The limit of a child is the part of the generation limit that the generator gives to that child.
The generator calls the hook at every depth below the root, also for the children of a generated child.
A chunk brings all nodes of its subtree, so more than P% of the nodes of the new subtree can come from the store.

In this example, the store has the chunks of the entry `[1,22]`.
The rules mutation of node 6 with rule 1 can then give `22,1,22`.
This is the `<number>` chunk `22`, a comma, and the `<items>` chunk `1,22`.
The output is `[1,22,1,22]`.

The root of the new subtree always comes from the generator, so the rules mutation keeps its rule.
Below a chunk, no part comes from the generator.
The picks follow `SPLICE_RARE_DONORS`, and `SPLICE_MAX_NODES` limits the chunks, as for the splicing mutation.
`grammar_generator-<name>` and the trim steps do not use the hook.
The default 0 turns the setting off.
With the setting off, the generator does not call the hook, so the random draws and the outputs do not change.
A bad value gives a warning and 0.

### Token Stage

A `.g4` grammar has token types: the keys of its lexer rules, for example `<Identifier>` or `<NUMBER>`.
A parsed token is a node of its token type with one leaf, which holds the text of the token.
The node has an unknown rule (`RULE_ID_UNKNOWN`).
A generated token is a subtree of single characters.
A JSON grammar has no token types, so the settings of this section do nothing with a JSON grammar.
If one of them is set, the mutator prints one warning.

**Token steps.** `TOKEN_MUTATION_STEPS=N` turns on the stage `token` (`op:gm-token`).
A token step replaces the text of one token node of the tree.
The new subtree has the shape of a parsed token: a token node with one leaf.
So the chunk store and the trim use it as they use a parsed token.
The text of the tree of a kept output is the output bytes.
The tree can differ from the tree that the parser gives for these bytes.
For example, the lexer can read a dictionary text such as `-0` as two tokens.

The candidate texts of a token node come from three sources:

- The dictionary texts of its type (`TOKEN_DICT`).
- The texts of the other token nodes of its type in the tree.
- The boundary numbers 0, 1, 127, 128, 255, 256, 32767, 32768, 65535, 65536, 2147483647, 2147483648, 4294967295, 4294967296, 9007199254740991, 9007199254740992, and 18446744073709551615. Only a node whose text has only decimal digits gets them.

A text equal to the text of the node is not a candidate.
A step picks a token node with a candidate, with an even chance for each node.
Then it picks a source with an even chance among the sources that have a candidate.
Then it picks a text of the source.
So a type with many dictionary texts does not hide the other sources.
A tree with no candidate gives no output for the step, and AFL++ does no run.
The first token step of a pick finds the token nodes and their candidates.
The other token steps of the pick use this list.

**Share of the token steps.** N is a weight, as the step variables of the other mutations are.
The rules steps keep their turns: while the entry has rules pairs left for the pick, every second step is a rules step.
Each other step is a slot.
The token steps are the share N / (N + W) of the slots.
W is the sum of the step variables of the random, random recursive, and splicing mutations of the pick.
The random recursive mutation counts only for a tree with a recursion.
For example, `TOKEN_MUTATION_STEPS=1000` with the default step variables gives one quarter of the slots.
If W is 0, each slot is a token step.

A counter gives the places of the token steps, with no random draw.
Each slot adds N to the counter.
When the counter reaches N + W, the slot is a token step, and the counter loses N + W.
The counter runs over the whole run, not over one pick.
So the share does not depend on the length of a pick, on `FUZZ_STEPS_MAX`, or on the [adaptive weights](#adaptive-weights).
A slot that is not a token step uses the old draw among the other three mutations.
With N = 0, the counter does not change, and the steps are the same as without the token stage.
With `FIXED_FUZZ_COUNT`, a pick has N more steps, and the token steps are the same share of its slots.
The token outputs do not count for the adaptive weights.
So the update after each 1,000 outputs counts only the outputs of the other mutations.

**Dictionary.** `TOKEN_DICT=<file>` gives texts for the token types.
The file is a JSON object from a token type to a list of texts:

```json
{
  "<Identifier>": ["Math", "clz32", "Symbol"],
  "<DecimalLiteral>": ["-0", "1e308"]
}
```

The key of a token type is its key in the JSON grammar of the build.
This is `grammars/g4_grammar.json`, or `f1/grammar.json` in a CMake build folder.
A text is a JSON string of 1 to 256 bytes.
A text can hold any byte, also a NUL byte (`\u0000`).
The mutator removes repeated texts, and it reads each object of a repeated key.
The mutator stops at the start with a message in these cases:

- It cannot read the file.
- The file is not a JSON object of lists of strings.
- A text has 0 bytes or more than 256 bytes.
- A key is not a token type of the grammar.

To find these problems before a run, check the file against the parse map of the build:

```bash
uv run python -m grammar_mutator.grammar.token_dict_check grammars/g4_parse_map.json names.json
```

A CMake build writes the parse map to `f1/parse_map.json` in the build folder.
A file that the check accepts is a file that the mutator accepts.
The check is stricter in one point: the file must be UTF-8.

The folder `grammars/standard-texts` has files in this format with literal texts from the language standard.
For example, `javascript.json` gives `<RegularExpressionLiteral>` texts such as `/\p{Script=Greek}/u`.
A campaign with `--token-dict` adds them to the names of each target (see [Target dictionary](campaigns/README.md#target-dictionary)).

**Generator.** The random and the rules mutations can write dictionary texts.
The generator then makes some nodes of a token type with dictionary texts as one token node with one dictionary text.
`TOKEN_DICT_PERCENT` (default 50) sets the share of these nodes in percent.
The node has the shape of a parsed token.
The text can be longer than the length limit of the node.
The later children of the parent then get their smallest trees.
If the limit of a node is below its shortest text, the generator copies a minimal tree that the build made.
The token nodes in that copy keep their texts.
The root of a rules step keeps its rule, so the generator does not replace it.
`grammar_generator-<name>` and the trim do not use the dictionary.
With `TOKEN_DICT_PERCENT=0`, or with no dictionary, the generator makes the same random draws as without the settings.

## Dropped Outputs

The fuzz stage does not give AFL++ an output that brings nothing new:

- An output that is equal to the entry, or to an earlier output of this run. The mutator keeps the hashes of the earlier outputs in a table of `OUTPUT_HASHES` slots. A new hash replaces the old hash in its slot, so the check can forget an earlier output.
- An output above the size limit of AFL++. The mutator does not cut it.

AFL++ does no run for a dropped output, so each pick ends sooner.
The random and splicing mutations also pick again if the new subtree has the same text as the old one.
They make at most 8 tries.
`dup_outputs` and `big_outputs` in the [statistics file](statistics-file.md) count the dropped outputs.

## Trimming

AFL++ trims each new queue entry at its first pick.
The trim tries to make the test case smaller and keep the same coverage.
It has two stages, in this order, and each trim step is an edit:

- **Subtree trimming.** It visits the nonterminal nodes from the root down. Each step gives a node the smallest subtree of its type that the generator can make.
- **Recursive trimming.** It visits the recursions from the root down. Each step puts the child of a recursion in the place of its parent. In `[1,22]`, node 6 in the place of node 2 gives `[22]`.

AFL++ runs the target once for each step, but not for an empty output.
If the coverage stays the same, the trim keeps the new tree.
AFL++ keeps this tree even if its bytes are more than the old bytes.
The trim stops after `TRIMMING_STEPS` tries (default 30) and keeps what it has trimmed by then.
A large tree can take a long time to trim.
For no limit in practice, set a very large value, for example `1000000000`.
