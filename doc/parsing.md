Parsing Test Cases
===

The mutations need the tree of each queue entry.
This document explains where a queue entry gets its tree and what a failed parse does.
It also explains the two limits of the parser: the time limit and the parse cache.

## Where a Tree Comes From

AFL++ gives each new queue entry to the mutator.
The mutator tries the sources of a tree in this order:

![Where a queue entry gets its tree](images/parsing-tree-source.svg)

1. **The tree of an output.** A fuzz output or a trim step of the mutator can give the new entry. The entry then gets the tree of that output, with no parse (see [Edits](mutations.md#edits)). `fuzz_trees` and `trim_trees` in the [statistics file](statistics-file.md) count these entries.
2. **A tree file.** An entry with a usable tree file gets the tree from the file (see [Tree Files](flat-tree.md#tree-files)). The tree files of the seeds come from `grammar_generator-<name>` or `grammar_parser-<name>`.
3. **A parse.** The mutator parses all other entries: a seed with no tree file, a find of another AFL++ stage, or a synced entry from another instance. `new_parses` counts these parses. An entry that failed a parse before gets no new parse (see [Failed Parses](#failed-parses)).

The mutator writes the tree file of an entry with a tree of an output or of a parse.
It adds the subtrees of the tree to the [chunk store](chunk-store.md).
When AFL++ picks the entry later, the mutator reads the tree file again.
If the tree file is not there, the mutator parses the entry again, and `pick_parses` counts it.
The [donor files](chunk-store.md#donor-files) of `DONOR_DIR` are not queue entries.
The mutator parses them at the start, with the same time limit and parse cache.
The parse values of the statistics file do not count them.

## Rule Ids of a Parse

A JSON grammar build translates the grammar into an ANTLR grammar.
The rule id of a parsed node is the ANTLR alternative number of the node minus 1.
ANTLR makes a rule with one terminal in each alternative into one set of tokens, and then gives the first alternative for each token.
So the build puts each alternative of such a rule in parentheses, and the parse gives the correct rule id.

## Failed Parses

With a JSON grammar, the parser keeps a part that the grammar does not cover as a terminal node.
So most test cases get a tree.
A test case that is not UTF-8 text gets no tree.

With a `.g4` grammar, a test case with a syntax error gets no tree.

With both kinds of grammar, a parse that passes the time limit gives no tree.
The custom mutator does not change an entry with no tree.
The other AFL++ stages still fuzz it, unless `AFL_CUSTOM_MUTATOR_ONLY` is set.
The mutator keeps the name of the entry in a set, and it does not parse the entry again in this run.
`failed_parses` counts the parses that gave no tree.

## Parse Time Limit

The mutator stops a parse that takes too long, for JSON grammars and for `.g4` grammars.
The limit is 50 × the token count × the median time per token of the earlier parses, and at least `PARSE_TIME_BUDGET_MS` (default 50 ms).
The median uses the last 255 successful parses.
The first 32 successful parses have no limit.
The successful parses of the [donor files](chunk-store.md#donor-files) also count, and they come before the parses of the seeds.
With 32 donor files that give a tree, the first seed already has a limit.
With 255 or more, the limit of the first seed comes only from the parse speed of the donor files.
A stopped parse gives no tree, and `limit_parses` counts it.
At the first stopped parse of a queue entry, the mutator prints this warning once for the run:

```
[grammar mutator] warning: a parse passed the time limit, so the entry has no tree. Set PARSE_TIME_BUDGET_MS to a larger number of ms, or to 0 for no limit.
```

An ambiguous grammar is a frequent cause of a slow parse.
[Ambiguous Grammars](customizing-grammars.md#ambiguous-grammars) explains the causes and how to find a slow rule.

## Parse Cache

The ANTLR parser keeps a cache of its earlier decisions.
The cache makes parses faster, but it never becomes smaller.
After a parse, the mutator clears the cache if it holds more than `PARSE_CACHE_STATES` states (default 25000).
The default limit keeps the JavaScript cache at about 1 GB.
The parses after a clear are slower until the cache fills again.
A clear does not change the trees, but a slower parse can pass the time limit and give no tree.
`cache_clears` in the statistics file counts the clears.
If it increases often, set a higher limit.
`grammar_parser-<name>` never clears the cache.

[benchmarks/2026-11-27-2](benchmarks/2026-11-27-2/README.md) measures the growth of the cache with the `cache` mode of the benchmark program.
