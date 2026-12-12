Customizing Grammars
===

The grammar file is specified in JSON and is shown as a collection of key/value pairs.
Each key represents a grammar token that is surrounded by angle brackets, and the corresponding value of a key is a list of grammar rules.
In the following case, `<START>` has two rules.

```json
{
    "<START>": [["RULE1"], ["RULE2"]]
}
```

For each grammar rule, it consist of a list of strings, which can either stand for a concrete string or a grammar token.

```json
["<A>", " likes ", "<B>"]
```

Given an input grammar, the grammar mutator constructs a tree representation for each input test case.
The tree is then turned into a concrete input for the target application.

Besides, we provide a module [nautilus_py_grammar_to_json.py](../tools/grammar_mutator/grammar/nautilus_py_grammar_to_json.py) that can convert a nautilus grammar file to the JSON grammar format used in this project.
We plan to incorporate more features, such as using regex to specify grammar rule, in the future.

## Sample Grammar

Here is a very simple grammar file:

```json
{
    "<A>": [["I ", "<B>"]],
    "<B>": [["like ", "<C>"]],
    "<C>": [["C"], ["C++"]]
}
```

This simple grammar can generate two strings: "I like C" and "I like C++".

## Check a JSON Grammar

The module `grammar_mutator.grammar.check` finds problems in a JSON grammar
before a build:

```bash
uv run python -m grammar_mutator.grammar.check grammars/ruby.json
# Without uv: PYTHONPATH=tools python3 -m grammar_mutator.grammar.check ...
```

It prints one line for each finding, and then the counts. An error breaks
the build or gives wrong trees. A warning is a probable mistake.

| Finding | Level | What it means |
|---|---|---|
| `empty` | error | The rule has no alternatives. The build fails. |
| `empty-terminal` | error | An alternative has the terminal `""`. The build writes it as `''` into the ANTLR grammar, and ANTLR stops (error 174). |
| `no-end` | error | Each alternative needs a rule that never ends, so the rule has no finite expansion. The build fails. |
| `left-recursion` | error | The rule can start with itself. ANTLR rewrites direct left recursion, so the parse gives wrong rule ids (issue #28). For indirect left recursion, or left recursion after symbols that can be empty, the ANTLR step of the build fails. |
| `undefined` | warning | A symbol looks like a rule name (`<name>`), but the grammar has no such rule. The generator writes the symbol as text. |
| `unreachable` | warning | The start rule cannot reach the rule. The generator never makes it. If no rule refers to it, the parser also accepts it as another start rule. With two or more start rules, a test case whose first tokens do not select a start rule gets no tree. |
| `duplicate` | warning | An alternative is the same as an earlier alternative of its rule. The parser never selects the second one. |

- The start rule is the first rule of the file, as for the generator. Use
  `--start <KEY>` to check from another rule.
- The alternative numbers in the messages count from 1, in the order of the
  file. The build sorts the alternatives by cost, so a rule id can be
  different.
- The exit code is 1 if the check finds an error, 2 if it cannot read the
  grammar, and 0 in all other cases. With `--strict`, a warning also gives
  the exit code 1.
- The CI checks each JSON grammar in `grammars/` and `tests/json/`. An error
  fails the CI. A warning in a sample grammar of `grammars/` also fails the
  CI (`--strict`). A test grammar of `tests/json/` can have warnings.
- To check the JSON grammar of a `.g4` build (`grammars/g4_grammar.json`),
  add `--g4`. The parse of a `.g4` build uses the `.g4` files and not the
  JSON grammar. So the check then does not report direct left recursion,
  empty terminals, or other start rules of the parser.

The check does not find an ambiguous grammar (see
[Parse Time Limit and Ambiguous Grammars](#parse-time-limit-and-ambiguous-grammars)).
It also does not tell if the grammar can parse real inputs. For example,
`grammars/ruby.json` has no finding, but no mruby test seed parses with it
without errors (see [The Ruby .g4 Grammar](#the-ruby-g4-grammar)).

## ANTLR 4 Grammars (.g4)

You can give ANTLR 4 grammar files (`.g4`) instead of a JSON grammar, for
example from [grammars-v4](https://github.com/antlr/grammars-v4). The build
converts them with [g4_to_json.py](../tools/grammar_mutator/grammar/g4_to_json.py).
The build needs [uv](https://docs.astral.sh/uv/) for the Python tools (see the
[Prerequisites](../README.md#prerequisites)).

```bash
make GRAMMAR_FILE=grammars/g4/JSON.g4
make GRAMMAR_FILE="grammars/g4/javascript/JavaScriptLexer.g4 grammars/g4/javascript/JavaScriptParser.g4"

# CMake: a list of full paths
cmake -DGRAMMAR_FILE="/path/JavaScriptLexer.g4;/path/JavaScriptParser.g4" ...
```

- Give all `.g4` files of the grammar, also the imported files.
- `GRAMMAR_START` sets the start rule. The default is the first parser rule.
- The grammar name comes from the last file without `Lexer` or `Parser`, so
  the example above gives `javascript`.

The generator ignores actions and predicates, so some generated test cases
can be invalid. There is one exception. An alternative that has only
predicates or `EOF` becomes a line break. This applies only to an alternative
of a rule, not of a subrule. It does not apply if another alternative of the
rule can match empty input. An example is the end of a statement
that needs a line break. Generation writes `"\n"` there. The tree of a parsed
test case keeps the line break at the end of the statement. The generator
writes ASCII characters only, and it puts a space after each token.

Tree files from an older build still work. They keep the line break in the
token separator. To get the new statement ends, delete the `trees/` folder or
run `grammar_parser-<name>` again.

### Parse Existing Test Cases

The mutator parses each queue entry that has no tree, for example a seed or an
entry from `-M`/`-S` sync. This parse step can be slow for many large seeds.
To skip it, a `.g4` build also makes `grammar_parser-<name>`. This C program
parses your test cases and writes their trees. Copy the trees into the AFL++
output folder, as for `grammar_generator` (see
[Copying the Trees](../README.md#copying-the-trees)).

```bash
./grammar_parser-javascript SEEDS_DIR TREES_DIR
mkdir -p out/default
cp -r TREES_DIR out/default/trees
```

- A tree gives the exact bytes of its test case again.
- The tree name is the file name, with each space changed to `_` (as AFL++
  does). `TREES_DIR` must not be in `SEEDS_DIR`.
- `-j N` sets the number of parser threads. The default is one per CPU. Put
  `-j N` before the folders.

The tool skips a file that it cannot parse, prints the reason, and goes on:

- `not UTF-8`: the file is not UTF-8.
- `syntax error`: ANTLR rejects the file.
- `parser limit`: the nesting is too deep (more than 200000 parser rule
  levels), or the grammar code throws an error.
- `duplicate name`: another file already has this tree name.
- `no match`: a bug. Please report it with the file.

If the mutator cannot parse a queue entry, the entry stays in the queue. The
custom mutator does not change it. The other AFL++ stages change it, unless
`AFL_CUSTOM_MUTATOR_ONLY` is set. With `AFL_CUSTOM_MUTATOR_ONLY=1`, AFL++ does
not fuzz the entry at all. The mutator does not parse it again in the same run.

The mutator also stops a parse that takes too long. See
[Parse Time Limit and Ambiguous Grammars](#parse-time-limit-and-ambiguous-grammars).
`grammar_parser-<name>` has no time limit.

A grammar with action code or a `superClass` needs its C++ base classes. Set
`G4_SUPPORT_DIR` to the `Cpp/` folder of the grammar in grammars-v4 (CMake: a
full path). The `Python3/` folder does not work. Without the base classes, the
C++ compile step fails with a hint.

```bash
make GRAMMAR_FILE="grammars/g4/javascript/JavaScriptLexer.g4 grammars/g4/javascript/JavaScriptParser.g4" \
     G4_SUPPORT_DIR=grammars/g4/javascript/Cpp
```

### Symbols with No Space Between Them

The generator puts a space after each token. So if the language writes two
symbols with no space between them, the grammar must make them one lexer
token. For example, a JavaScript private name `#x` is one token:

```antlr
PrivateIdentifier: '#' IdentifierStart IdentifierPart*;
```

With the two tokens `'#'` and a name, the generator writes `# x`, which is a
syntax error. The token `?.` of an optional member access is another example.
With one token, the parser also rejects the space, as the language does. If
the grammar has action code that reads token types, add the new token there
too. For example, `IsRegexPossible` in the JavaScript lexer base class lists
the tokens after which a `/` is a division. It must also list the private
name token.

### Limits

- A grammar must have no action code, or it must have C++ base classes.
- Each token is one leaf, so the mutator changes a parsed token only as a
  whole.
- A token that only grammar code makes (such as `INDENT` in a Python grammar)
  is not supported.

### The Ruby .g4 Grammar

The Ruby grammar of grammars-v4 has no action code. Upstream gives no
license for its files, so the repository does not hold them. Fetch them at
the pinned commit. The fetch also applies a short list of local changes (see
[grammars/g4/ruby/README.md](../grammars/g4/ruby/README.md#local-changes)):

```bash
uv run python -m grammar_mutator.grammar.fetch_g4 ruby
make GRAMMAR_FILE="grammars/g4/ruby/RubyLexer.g4 grammars/g4/ruby/RubyParser.g4"
```

With the 1,191 mruby test seeds of the smoke campaign (see
[ruby-seeds.md](ruby-seeds.md)), the two Ruby grammars give these parse
results:

| Grammar | Seeds that parse with no error | Seed text in the trees | Rule nodes per tree |
|---|---|---|---:|
| `grammars/ruby.json` | 0 (0%) | 3.3% in tokens, 37.8% in error leaves, 58.8% lost | 13 |
| Ruby `.g4`, with the local changes | 1,037 (87.1%) | 83.4%, all in exact trees; the other seeds get no tree | 1,329 |
| Ruby `.g4`, with no change (`--no-changes`) | 853 (71.6%) | 69.3%, all in exact trees; the other seeds get no tree | 1,335 |

`ruby.json` has a fixed preamble at the start of `<START>`, so no real seed
can match it. Its lexer has only the literal tokens of the grammar, with
their spaces, so it drops most of the text. The parser keeps the rest as
error leaves, which the mutations cannot change one by one.

Without the local changes, most of the `.g4` failures come from a few forms.
For 115 of the 338 failures, the first error is a method with a keyword
name, such as `x.class`. Other frequent forms are a call after `.` with
arguments and no parentheses, and `yield 1`. The local changes add these
three forms. The changed grammar parses 183 more seeds, and each seed that
parsed before still parses. For the 853 seeds that both grammars accept,
the parse time is almost the same. All 1,191 seeds take about 1.2 times as
long, and 183 more of them get a full parse. With 4 parser threads,
`grammar_parser-ruby` gives these times:

| Seeds | Without the changes | With the changes |
|---|---:|---:|
| The 853 seeds that both grammars accept | 3.9 s | 4.0 s |
| All 1,191 seeds | 4.9 s | 5.9 s |

A later local change makes a variable with a sigil, such as `@x` or `$!`,
one lexer token. It adds one seed (with `$!`), and each seed that parsed
before still parses. The parse time of the seeds does not change.

The 154 seeds that still fail have many small causes. These are the
frequent forms at the first error:

- a symbol of an operator or a variable, for example `:<` or `:@a`;
- a call of a method with a constant name, for example `Complex(1, 2)`;
- an argument list or a literal that continues on the next line;
- a percent literal or a heredoc;
- `class A::B`;
- a beginless range, for example `(..10)`.

The trees explain the campaign results. In the validity check, 21.8% of
the `.g4` outputs ran with no error, and 1.6% of the `ruby.json` outputs.
In three 1-hour `ruby-custom` runs for each grammar, the `.g4` grammar
reached 18,640 edges (mean) and `ruby.json` 14,474. So the smoke campaign
uses the `.g4` grammar for its Ruby runs (see
[campaigns/README.md](campaigns/README.md#the-ruby-grammar)).

The 1-hour runs used an older seed prelude. Its `assert_raise` helper had
`rescue *exc => e`, which the grammar cannot parse, so only 702 seeds
(58.9%) had a tree. The prelude now has a form that the grammar parses
(see [ruby-seeds.md](ruby-seeds.md#the-prelude)).

The `.g4` outputs also show limits of the grammar and of the generator:

- The grammar accepts some text that Ruby rejects, for example `a == b == c`
  and `not` in an argument, as in `return not x`.
- The upstream grammar splits `@x` and `$x` into two tokens, and the
  generator puts a space after each token. So a new subtree held `@ x`,
  which is not valid Ruby. A local change now makes each variable with a
  sigil one token (see
  [grammars/g4/ruby/README.md](../grammars/g4/ruby/README.md#local-changes)
  and [Symbols with No Space Between Them](#symbols-with-no-space-between-them)).

## Alternative Weights

The generator gives the same chance to each alternative that fits the length limit.
A weight file can make some alternatives rare, without a change of the grammar.
[alternative-weights.md](alternative-weights.md) gives the format of the file and the command that lists its keys.

## Parse Time Limit and Ambiguous Grammars

The mutator parses each queue entry that has no tree file. It stops a parse
that takes too long. This applies to JSON grammars and to `.g4` grammars.

The time limit is 50 × the token count × the median time per token of the
earlier parses. The limit is at least `PARSE_TIME_BUDGET_MS` milliseconds
(default 50). Set `PARSE_TIME_BUDGET_MS=0` to remove the limit. The limit
starts after 32 successful parses, so the first 32 parses have no limit.

When the limit stops a parse, the entry has no tree. The custom mutator does
not change the entry. The other AFL++ stages still fuzz it, unless
`AFL_CUSTOM_MUTATOR_ONLY` is set. The mutator prints this warning once per
run:

```
[grammar mutator] warning: a parse passed the time limit, so the entry has no tree. Set PARSE_TIME_BUDGET_MS to a larger number of ms, or to 0 for no limit.
```

An ambiguous grammar is a frequent cause of a slow parse. A grammar is
ambiguous if one input has more than one parse tree. Then the parse time can
grow exponentially with the length of the input. The limit stops such a
parse, but the entry then has no tree.

For example, this list rule repeats a rule that holds the full list again:

```json
"<elements>": [["<element>", "<symbol-1-1>"]],
"<symbol-1>": [[",", "<elements>"]],
"<symbol-1-1>": [[], ["<symbol-1>", "<symbol-1-1>"]]
```

So the list `0,0,0` has many parse trees. With this rule, a list of 22 items
took 6 s to parse, and a list of 40 items did not finish. Make the repeated
part hold one item:

```json
"<symbol-1>": [[",", "<element>"]]
```

Other frequent causes:

- A character set that also holds the end mark of its token, for example a
  plain `"` in the characters of a string.
- Two rules that match the same text, for example `"-" <digits>` and
  `"-" <onenine> <digits>`.
- Two alternatives that start with the same rule that can be empty, for
  example whitespace in `"[" <ws> "]"` and `"[" <elements> "]"` when each
  element starts with `<ws>`. Then the parse time grows with the square of
  the whitespace length. Give each piece of whitespace one rule that owns it.

No tool checks a grammar for ambiguity yet. To find a slow rule, parse large
inputs, for example lists with many items, and compare the times. The
`benchmark-<name> parse <file>...` program prints the parse time of each file.
It is in `src/benchmark/` after a make build, and in `<build>/src/benchmark/`
after a CMake build.
The first file includes the one-time setup time of the parser. Compare later
files, or parse the first file twice.
