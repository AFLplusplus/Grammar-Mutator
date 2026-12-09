# Ruby grammar (.g4)

The Ruby grammar of grammars-v4 has two files, `RubyLexer.g4` and
`RubyParser.g4`. This repository does not hold them: upstream gives no
license for them (see [License](#license)). Fetch them into this folder
before a build. Git ignores them here.

- Source: <https://github.com/antlr/grammars-v4/tree/master/ruby>
- Pinned commit: `ed7602ed3793c0d64db51c3eec804d0803a0d87a` (grammars-v4
  added the grammar in commit `cea559fe397f1cad27b837874d0792811765b26d`)
- SHA-256 of the files (`sha256sum -c` reads these lines):

```
a7acf738ce75cadd069e13bf38cb7e54cccf09f6009fb51ba49bc6210b3f83b4  RubyLexer.g4
dd6683bcb0d09729fea5b7d47eb4c234200b7ac988c3b53a3223b2b6a09e3033  RubyParser.g4
```

## Fetch and Build

In the repository root:

```bash
uv run python -m grammar_mutator.grammar.fetch_g4 ruby
make GRAMMAR_FILE="grammars/g4/ruby/RubyLexer.g4 grammars/g4/ruby/RubyParser.g4"
```

The fetch step checks out the `ruby` folder of the pinned commit with git
(2.27 or later) and checks the SHA-256 of each file. It writes the files
only if both checks pass. The files have no local changes.

The grammar has no action code, so it needs no `G4_SUPPORT_DIR`. The start
rule is `program`, the first parser rule. The build makes
`libgrammarmutator-ruby.so`, `grammar_generator-ruby`, and
`grammar_parser-ruby`. The image of the smoke campaign fetches the files in
the same way (see [campaigns/README.md](../../../doc/campaigns/README.md#the-ruby-grammar)).

## License

The two files have no license header. The `ruby` folder of grammars-v4 has
no license statement, and grammars-v4 has no license file for the full
repository. Its `README.md` says: "There is no single license for the
Antlr4 grammars". With no license, this repository does not distribute the
files.

## Scope

The grammar has the core syntax of Ruby 3.3. It has literals, strings with
`#{...}` interpolation (in lexer modes), and the four kinds of variables. It
also has `def`, `class`, `module`, the control expressions and their
modifiers, `begin`/`rescue`, blocks, and lambdas. It has the operators with
their precedence, and multiple assignment.

The grammar does not have these forms (from its upstream notes and from a
parse of the mruby test seeds):

- heredocs (`<<~ID`) and percent literals (`%w[]`, `%i[]`, `%q()`);
- `case`/`in` pattern matching and the flip-flop operator;
- character literals (`?a`), rational and complex literals (`3r`, `2i`),
  `BEGIN`/`END`, `__END__`, `_1`, and `it`;
- a keyword as a method name after a dot (for example `x.class` or
  `e.next`);
- a splat in a `rescue` clause (`rescue *list => e`) and in a `when`
  clause;
- `yield` with arguments but no parentheses (`yield 1`);
- `class A::B`;
- an expression that continues on the next line after a comma, for example
  a long argument list or array;
- two divisions on one line: the lexer reads `a / b / c` as a regular
  expression literal `/ b /`. The generator can write such a line, for
  example with two `/=`. So some generated test cases do not parse again.
  The CI round trip of the generated test cases allows these skips.

Deep nesting is slow to parse. Each nested array has about 27 rule levels,
and the parse time grows faster than the depth. In `grammar_parser-ruby`,
4,000 nested `[` (about 108,000 rule levels) take 4 s and 0.3 GB. 9,000
nested `[` (about 243,000 rule levels) take 14 s and 0.6 GB, and pass the
limit of 200,000 rule levels. 110,000 nested `[` did not finish in
3 minutes, and used 7 GB of memory. So the deep-input test of
`tests/g4/test_grammar_parser.sh` uses 9,000 levels for this grammar.
`grammar_parser-ruby` has no time limit. The mutator stops a slow parse at
its time limit.

The real mruby seeds of the smoke campaign use some of these forms. Those
seeds do not parse, so they get no tree. See
[customizing-grammars.md](../../../doc/customizing-grammars.md#the-ruby-g4-grammar).
