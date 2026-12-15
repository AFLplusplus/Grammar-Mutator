Customizing Grammars
===

One grammar controls the tree shape of the mutator: a JSON file, or the ANTLR 4 files (`.g4`) of one grammar.

## JSON Grammars

A JSON grammar is an object of rules.
Each key is a rule name in angle brackets, and its value is a list of alternatives.
An alternative is a list of strings, and each string is a rule name or a text:

```json
{
    "<A>": [["I ", "<B>"]],
    "<B>": [["like ", "<C>"]],
    "<C>": [["C"], ["C++"]]
}
```

This grammar gives two strings: "I like C" and "I like C++".
The first rule is the start rule.
[grammars/README.md](../grammars/README.md) gives two more rules: use no left recursion, and write `\u00NN` in place of `\xNN`.
The module [nautilus_py_grammar_to_json.py](../tools/grammar_mutator/grammar/nautilus_py_grammar_to_json.py) converts a Nautilus grammar into this format.

## Check a JSON Grammar

The module `grammar_mutator.grammar.check` finds problems in a JSON grammar before a build:

```bash
uv run python -m grammar_mutator.grammar.check grammars/ruby.json
# Without uv: PYTHONPATH=tools python3 -m grammar_mutator.grammar.check ...
```

It prints one line for each finding, and then the counts.
An error breaks the build or gives wrong trees.
A warning is a probable mistake.

| Finding | Level | What it means |
|---|---|---|
| `empty` | error | The rule has no alternatives. The build fails. |
| `empty-terminal` | error | An alternative has the terminal `""`. ANTLR stops at the empty literal (error 174). |
| `no-end` | error | Each alternative needs a rule that never ends, so the rule has no finite expansion. The build fails. |
| `left-recursion` | error | The rule can start with itself. ANTLR rewrites direct left recursion, so the parse gives wrong rule ids (issue #28). Other left recursion stops the ANTLR step of the build. |
| `undefined` | warning | A symbol looks like a rule name (`<name>`), but the grammar has no such rule. The generator writes the symbol as text. |
| `unreachable` | warning | The start rule cannot reach the rule, so the generator never makes it. If no rule refers to it, the parser also accepts it as another start rule. Several start rules can leave a test case with no tree. |
| `duplicate` | warning | An alternative is the same as an earlier alternative of its rule. The parser never selects the second one. |

- Use `--start <KEY>` to check from another rule than the first rule.
- The alternative numbers in the messages count from 1, in the order of the file. The build sorts the alternatives by cost, so a rule id can be different.
- The exit code is 1 for an error, 2 if the check cannot read the grammar, and 0 in all other cases. With `--strict`, a warning also gives 1.
- The CI checks each JSON grammar in `grammars/` with `--strict`, and each test grammar in `tests/json/` without it.
- `--g4` checks the JSON grammar of a `.g4` build (`grammars/g4_grammar.json`). Its parse uses the `.g4` files, so the check skips direct left recursion, empty terminals, and other start rules.

The check does not find an [ambiguous grammar](#ambiguous-grammars).
It also does not tell if the grammar can parse real inputs.
For example, `grammars/ruby.json` has no finding, but no [mruby test seed](#the-ruby-g4-grammar) parses with it without errors.

## ANTLR 4 Grammars (.g4)

You can give the `.g4` files of one grammar in place of a JSON grammar, for example from [grammars-v4](https://github.com/antlr/grammars-v4).
The build converts them with [g4_to_json.py](../tools/grammar_mutator/grammar/g4_to_json.py), so it needs [uv](https://docs.astral.sh/uv/) (see the [Prerequisites](../README.md#prerequisites)).

```bash
make GRAMMAR_FILE=grammars/g4/JSON.g4
make GRAMMAR_FILE="grammars/g4/javascript/JavaScriptLexer.g4 grammars/g4/javascript/JavaScriptParser.g4" \
     G4_SUPPORT_DIR=grammars/g4/javascript/Cpp

# CMake: a list of full paths
cmake -DGRAMMAR_FILE="/path/JavaScriptLexer.g4;/path/JavaScriptParser.g4" ...
```

- Give all `.g4` files of the grammar, also the imported files.
- `GRAMMAR_START` sets the start rule. The default is the first parser rule.
- A grammar with action code or a `superClass` needs its C++ base classes. Set `G4_SUPPORT_DIR` to the `Cpp/` folder of the grammar in grammars-v4 (CMake: a full path). The `Python3/` folder does not work. Without the base classes, the C++ compile step fails with a hint.
- The grammar name comes from the last file without `Lexer` or `Parser`, so the JavaScript example gives `javascript`.

The generator ignores actions and predicates, so some generated test cases can be invalid.
It writes ASCII characters only, and it puts a space after each token (see [Symbols with No Space Between Them](#symbols-with-no-space-between-them)).
An alternative of a rule with only predicates or `EOF` becomes a line break, for example at the end of a statement.
This applies only if no other alternative of the rule can match empty input, and not to a subrule.

### Parse Existing Test Cases

The mutator parses each queue entry that has no tree, and this step can be slow for many large seeds.
To skip it, a `.g4` build also makes `grammar_parser-<name>`, which parses your test cases and writes their trees.
Copy the trees into the AFL++ output folder (see [Copying the Trees](../README.md#copying-the-trees)):

```bash
./grammar_parser-javascript SEEDS_DIR TREES_DIR
mkdir -p out/default
cp -r TREES_DIR out/default/trees
```

- A tree gives the exact bytes of its test case again.
- The tree name is the file name, with each space changed to `_` (as AFL++ does). `TREES_DIR` must not be in `SEEDS_DIR`.
- `-j N` sets the number of parser threads (default: one per CPU). Put `-j N` before the folders.
- The tool comes from the `.g4` build, so a grammar with action code also needs `G4_SUPPORT_DIR` for it.
- The tool has no time limit, but the mutator has a [parse time limit](parsing.md#parse-time-limit).

The tool skips a file that it cannot parse, prints the reason, and goes on:

- `not UTF-8`: the file is not UTF-8.
- `syntax error`: ANTLR rejects the file.
- `parser limit`: the nesting is too deep (more than 200000 parser rule levels), or the grammar code throws an error.
- `duplicate name`: another file already has this tree name.
- `no match`: a bug. Report it with the file.

A queue entry with no tree stays in the queue, but the custom mutator does not change it (see [Failed Parses](parsing.md#failed-parses)).

### Symbols with No Space Between Them

The generator puts a space after each token.
So two symbols that the language writes with no space between them must be one lexer token.
For example, a JavaScript private name `#x` is one token:

```antlr
PrivateIdentifier: '#' IdentifierStart IdentifierPart*;
```

With the two tokens `'#'` and a name, the generator writes `# x`, which is a syntax error.
The token `?.` of an optional member access is another example.
With one token, the parser also rejects the space, as the language does.
If action code of the grammar reads token types, add the new token there too.
For example, `IsRegexPossible` in the JavaScript lexer base class lists the private name token: a `/` after it is a division.

### Limits

- A grammar must have no action code, or it must have C++ base classes.
- Each token is one leaf, so the mutator changes a parsed token only as a whole.
- A token that only grammar code makes (such as `INDENT` in a Python grammar) is not supported.

### The Ruby .g4 Grammar

The Ruby grammar of grammars-v4 has no action code.
Upstream gives no license for its files, so the repository does not hold them.
Fetch them at the pinned commit.
The fetch also applies a short list of [local changes](../grammars/g4/ruby/README.md#local-changes):

```bash
uv run python -m grammar_mutator.grammar.fetch_g4 ruby
make GRAMMAR_FILE="grammars/g4/ruby/RubyLexer.g4 grammars/g4/ruby/RubyParser.g4"
```

With the 1,191 mruby test seeds of the smoke campaign (see [ruby-seeds.md](ruby-seeds.md)), the two Ruby grammars give these parse results:

| Grammar | Seeds that parse with no error | Seed text in the trees | Rule nodes per tree |
|---|---|---|---:|
| `grammars/ruby.json` | 0 (0%) | 3.3% in tokens, 37.8% in error leaves, 58.8% lost | 13 |
| Ruby `.g4`, with all local changes | 1,165 (97.8%) | 97.3%, all in exact trees; the other seeds get no tree | 1,394 |
| Ruby `.g4`, with the local changes before the mruby forms | 1,037 (87.1%) | 83.4%, all in exact trees; the other seeds get no tree | 1,329 |
| Ruby `.g4`, with no change (`--no-changes`) | 853 (71.6%) | 69.3%, all in exact trees; the other seeds get no tree | 1,335 |

`ruby.json` has a fixed preamble at the start of `<START>`, and its lexer drops most of the text (see [ruby-seeds.md](ruby-seeds.md#validity-of-the-outputs)).
The local changes add three frequent forms: a keyword as a method name (`x.class`), a call after `.` with arguments and no parentheses, and `yield 1`.
The later sigil change makes `@x` or `$!` one token.
The mruby forms add the forms that the failing seeds used at the first error, for example a method call with a constant name (`Complex(1, 2)`), a symbol such as `:@a`, a newline after a comma, a percent literal, and a beginless range (`(..10)`).
Pattern matching (`case`/`in`, `expr => pattern`) and the label token (`a:`) came after them.
The full list is in the [local changes](../grammars/g4/ruby/README.md#local-changes).
The 26 seeds that still fail use a form out of the [scope of the grammar](../grammars/g4/ruby/README.md#scope) at the first error, most often a percent literal of another form (6), a splat on the left side or in `for` variables (5), or a heredoc (3).

Three 1-hour `ruby-custom` runs for each grammar used these seeds with an older prelude.
The `.g4` runs reached 18,640 edges (mean) and the `ruby.json` runs 14,474, and the same seeds alone reach 13,426.
So the `.g4` runs found about five times as many new edges.
The smoke campaign uses the `.g4` grammar for its Ruby runs (see [campaigns/README.md](campaigns/README.md#the-ruby-grammar)).

## Alternative Weights

The generator gives the same chance to each alternative that fits the length limit.
A weight file can make some alternatives rare, without a change of the grammar.
[alternative-weights.md](alternative-weights.md) gives the format of the file and the command that lists its keys.

## Ambiguous Grammars

A grammar is ambiguous if one input has more than one parse tree.
Then the parse time can grow exponentially with the length of the input.
The mutator stops such a parse at its time limit, and the entry then has no tree (see [Parse Time Limit](parsing.md#parse-time-limit)).

For example, this list rule repeats a rule that holds the full list again, so the list `0,0,0` has many parse trees:

```json
"<elements>": [["<element>", "<symbol-1-1>"]],
"<symbol-1>": [[",", "<elements>"]],
"<symbol-1-1>": [[], ["<symbol-1>", "<symbol-1-1>"]]
```

Make the repeated part hold one item:

```json
"<symbol-1>": [[",", "<element>"]]
```

Other frequent causes:

- A character set that also holds the end mark of its token, for example a plain `"` in the characters of a string.
- Two rules that match the same text, for example `"-" <digits>` and `"-" <onenine> <digits>`.
- Two alternatives that start with the same rule that can be empty, for example `<ws>` in `"[" <ws> "]"` and `"[" <elements> "]"` when each element starts with `<ws>`. The parse time then grows with the square of the whitespace length. Give each piece of whitespace one rule that owns it.

No tool checks a grammar for ambiguity yet.
To find a slow rule, parse large inputs, for example lists with many items, and compare the times.
The `benchmark-<name> parse <file>...` program (in `src/benchmark/` of a make build, or `<build>/src/benchmark/`) prints the parse time of each file.
The first file includes the one-time setup time of the parser, so compare the later files.
