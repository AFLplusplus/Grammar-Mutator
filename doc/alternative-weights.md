Alternative Weights
===

The generator of the mutator picks the rule of each new node at random.
Without weights, each rule that fits the length limit has the same chance.
A weight file changes these chances.
It can make an alternative rare, or stop the generator from making it.
This document gives the format of the file, the command that lists the keys, and the effect of the weights.

## Using a Weight File

Set `ALTERNATIVE_WEIGHTS` to the path of the weight file:

```bash
export ALTERNATIVE_WEIGHTS=grammars/g4/javascript/alternative-weights.json
```

The mutator reads the file once, when AFL++ starts it (`afl_custom_init`).
Without the setting, the mutator uses no weights, and its outputs do not change.
`grammar_generator-<name>` does not read the setting.

## File Format

The file is a JSON object.
Each key is a nonterminal of the grammar, with its angle brackets.
Each value is an object that gives weights to alternatives of that nonterminal:

```json
{
  "<singleExpression>": {
    "<Super> \" \"": 0.1,
    "<yieldStatement>": 0.1
  }
}
```

The key of an alternative is its text: the symbols of the alternative, joined by one space.
A nonterminal is its name, for example `<singleExpression>`.
A terminal is a JSON string with its quotes, for example `" "` or `"("`.
In a terminal, a letter outside ASCII stays a letter (`"é"`), and a control character gets an escape (`"\n"`).
For example, the alternative `["<Super>", " "]` has the text `<Super> " "`.
In the weight file, which is JSON, the quotes of this text get a backslash: `"<Super> \" \""`.
The file can also write a letter as a JSON escape: the keys `"\"é\""` and `"\"\u00e9\""` are the same.
The key does not use the position of the alternative, so a new order of the alternatives does not move the weights.
If two alternatives of a nonterminal have the same text, the weight applies to both.

A weight is a number from 0 to 1e9.
An alternative that the file does not list has the weight 1.

## Listing the Keys

The keys must match the grammar exactly, also in their spaces.
This command prints a weight file with the weight 1 for each alternative of each nonterminal that has two or more alternatives:

```bash
uv run python -m grammar_mutator.grammar.alternatives grammars/ruby.json > weights.json
```

Add `--contains TEXT` to list only the alternatives whose text has `TEXT`.
Then remove the alternatives that you do not change, and set the weights.

A `.g4` build writes its JSON grammar to `grammars/g4_grammar.json`.
A CMake build writes it to `f1/grammar.json` in the build folder.
Use this file for a `.g4` grammar.

To check a weight file against the grammar, add `--check`:

```bash
uv run python -m grammar_mutator.grammar.alternatives grammars/g4_grammar.json \
    --check grammars/g4/javascript/alternative-weights.json
```

The check lists the bad weights and each key that gives a [warning](#warnings) in the mutator.
It stops with the exit status 1 if it finds one.

The command needs only the standard library of Python.
Without uv, run it with `PYTHONPATH=tools python3 -m grammar_mutator.grammar.alternatives`.

## Effect on the Mutations

A rule fits if its shortest text is not longer than the length limit of the new node.
The generator picks each rule by weight from the rules that fit.
The chance of a rule is its weight, divided by the sum of the weights of the rules that fit.
A rule of weight 0 is never picked if another rule fits.
If all rules that fit have the weight 0, the generator picks one of them as it does without weights.
So the generation never fails.

- **Random mutation.** The new subtree follows the weights, except the children from the chunk store (see below).
- **Rules mutation.** The rules stage skips each node and rule pair whose rule has the weight 0. The pair count of the stage does not count these pairs. The other pairs keep their order. Below the root of each pair, the generator picks the rules by weight.
- **Minimal trees.** If the length limit is below the shortest text of a node type, the generator copies a minimal tree that the build made. A minimal tree can hold an alternative of weight 0. Subtree trimming also uses the minimal trees.
- **Splicing and random recursive mutation.** These mutations copy subtrees of the queue. They do not use the weights.
- **Children from the chunk store.** With `POOL_FIRST_PERCENT`, the random and rules mutations take some children of a new subtree from the chunk store (see [mutations.md](mutations.md#children-from-the-chunk-store)). Such a chunk is a subtree of the queue, so it does not follow the weights.

The parser still accepts every alternative.
So a test case with an alternative of weight 0 still gets a tree, and the mutations can keep that alternative.

## Warnings

A key that matches no nonterminal or no alternative gives a warning, and the mutator ignores that weight.
A repeated key also gives a warning:

- If the file lists a nonterminal more than once, the mutator reads each of its objects.
- If one object lists an alternative more than once, the last weight counts.

The mutator prints at most 10 warnings about keys, and then the number of the other warnings.

A bad file also gives a warning, and the mutator then uses no weights.
A file is bad if the mutator cannot read it, or if it is not a JSON object of objects of weights.
A weight must be a JSON number from 0 to 1e9.

## The JavaScript Weight File

[grammars/g4/javascript/alternative-weights.json](../grammars/g4/javascript/alternative-weights.json) is a weight file for the JavaScript `.g4` grammar.
It gives the weight 0.1 to the four alternatives of `<singleExpression>` that make `super`, `yield`, `await`, and `import` expressions.
`super`, `yield`, and `await` are valid only in some contexts, for example `await` only in an async function.
`import(...)` loads a module, which a test case usually does not have.
The file does not use the weight 0, because these expressions are valid in their contexts.

The smoke campaign image holds the mutator commit in `/opt/gm-js`.
So a campaign gives the file to its JavaScript runs with this option (see [campaigns/README.md](campaigns/README.md#how-to-run-a-campaign)):

```bash
campaign/run-campaign.sh --runs js-custom \
  --env ALTERNATIVE_WEIGHTS=/opt/gm-js/grammars/g4/javascript/alternative-weights.json
```
