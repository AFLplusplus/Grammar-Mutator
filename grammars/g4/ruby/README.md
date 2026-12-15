# Ruby grammar (.g4)

The Ruby grammar of grammars-v4 has two files, `RubyLexer.g4` and
`RubyParser.g4`. This repository does not hold them: upstream gives no
license for them (see [License](#license)). Fetch them into this folder
before a build. Git ignores them here.

- Source: <https://github.com/antlr/grammars-v4/tree/master/ruby>
- Pinned commit: `ed7602ed3793c0d64db51c3eec804d0803a0d87a` (grammars-v4
  added the grammar in commit `cea559fe397f1cad27b837874d0792811765b26d`)
- SHA-256 of the files at the pinned commit (with `--no-changes`,
  `sha256sum -c` reads these lines):

```
a7acf738ce75cadd069e13bf38cb7e54cccf09f6009fb51ba49bc6210b3f83b4  RubyLexer.g4
dd6683bcb0d09729fea5b7d47eb4c234200b7ac988c3b53a3223b2b6a09e3033  RubyParser.g4
```

- SHA-256 of the files after the [local changes](#local-changes) (the
  default fetch):

```
50b1587e87e46d6c4349d32c689120dfb8e98c6d28619065c01cb49a3d479cba  RubyLexer.g4
4cb75b4e581308a8500375795f4ec71c926b8c0a53b1ba3e7380b2730f1d7a35  RubyParser.g4
```

## Fetch and Build

In the repository root:

```bash
uv run python -m grammar_mutator.grammar.fetch_g4 ruby
make GRAMMAR_FILE="grammars/g4/ruby/RubyLexer.g4 grammars/g4/ruby/RubyParser.g4"
```

The fetch step checks out the `ruby` folder of the pinned commit with git
(2.27 or later) and checks the SHA-256 of each file. Then it applies the
local changes and checks the SHA-256 of each changed file. It writes the
files only if all checks pass. To get the files with no change, add
`--no-changes`.

The grammar has no action code, so it needs no `G4_SUPPORT_DIR`. The start
rule is `program`, the first parser rule. The build makes
`libgrammarmutator-ruby.so`, `grammar_generator-ruby`, and
`grammar_parser-ruby`. The image of the smoke campaign fetches the files in
the same way (see [campaigns/README.md](../../../doc/campaigns/README.md#the-ruby-grammar)).

## Local Changes

The fetch module (`RUBY_CHANGES` in
`tools/grammar_mutator/grammar/fetch_g4.py`) holds a short list of changes
to `RubyLexer.g4` and `RubyParser.g4`. Each change replaces one line, or a
part of one line, that is in its file exactly one time. So the repository
holds almost no text of the upstream files.

The lexer changes make a variable with a sigil one token, as in Ruby.
Examples are `@x`, `@@x`, `$g`, and the special global variables, such as
`$0`, `$1`, `$_`, and `$!`. Upstream has the sigil and the name as two
tokens. The generator writes a space after each token, so it wrote `@ x`,
which Ruby rejects. Now the parser also rejects `@ x`. A name after a sigil
can start with an upper-case letter, for example `@Foo` or `$DEBUG`. A
numbered reference has no leading zero, so `$01` is not a name.

The token does not have the option variables, such as `$-w`. These names
are rare in programs, and no seed of the smoke campaign uses one. So the
token stays small.

The parser changes let the parser accept these forms:

- a keyword as a method name after `.`, `&.`, or `::`, for example
  `x.class`, `x.end`, or `obj.then`;
- a method call after `.` with arguments and no parentheses, for example
  `foo.bar 1, 2`;
- `yield` with arguments and no parentheses, for example `yield 1`.

In the last two forms, the first argument must be a simple operand. A simple
operand is a literal, a variable, a name, `self`, `nil`, `true`, `false`, a
lambda, or a `key:` pair. Ruby reads `if`, `unless`, `while`, and `until` after a
method name as a modifier, not as an argument. A full expression as the
first argument makes the parser look ahead to the end of the file at each
modifier. Then the parse of the seeds takes more than two times as long.

The parser does not see spaces, so it cannot tell `foo.bar -1` from
`foo.bar - 1`. Some calls get a tree that is not the Ruby tree:

- `foo.bar -1` parses as `(foo.bar) - 1`;
- `foo.bar x + 1` parses as `(foo.bar x) + 1`;
- `foo.bar x.y` parses as `(foo.bar x).y`.

The tree keeps all of the text, so the mutator can use it. But
`foo.bar x + 1, y` does not parse.

More changes add the forms that the tests and benchmarks of mruby use and
that upstream does not have:

- a call of a method with a constant name, for example `Integer("1")` or
  `Complex(1, 2)`;
- a call of a proc with `.()`, for example `f.(1)`;
- a newline after an open token: in the parentheses, brackets, and braces
  of arguments, arrays, and hashes, after a comma of a call with no
  parentheses, after a binary operator, after `=` and the assignment
  operators, and after `?` and `:` of the ternary operator. A trailing comma
  in arguments and arrays;
- symbols: `:"a #{b}"`, `:'a'`, `:@a`, `:@@a`, `:$a`, `:=~`, `:!~`, `:===`,
  `:+@`, and `:-@`. A hash key `:a=>` is one token, so that the lexer does
  not read the setter symbol `:a=` and then `>`;
- percent literals `%w`, `%W`, `%i`, `%I`, `%q`, and `%Q` with `[]`, `()`,
  `{}`, or `<>`;
- rational and imaginary numbers, for example `5r`, `1.5r`, `3i`, and `2ri`;
- a range with no start as an argument or in parentheses, for example
  `(..2)` or `a[...3]`. mruby rejects it in other places, for example after
  `not`;
- a class or module name with `::`, for example `class A::B` or
  `class ::C`;
- a splat on the right side of an assignment and in a `when` clause, for
  example `a = *b`, `x, y = *a, *b`, or `when *list`;
- the power of a negative number, for example `2 ** -1`;
- block parameters `||` (which the lexer reads as one token) and a trailing
  comma, for example `|a,|`;
- `rescue` and `ensure` in a `do` block and in a `do` lambda;
- `def (expr).name`;
- `alias a b`, `alias :a :b`, and `alias eql? ==`. mruby rejects an alias
  of a global variable, so the grammar does not have it;
- comment blocks (`=begin` ... `=end`);
- a `#` at the end of a string, for example `"a#"`.

A regular expression literal does not start with a space, so the lexer
reads `a / b / c` as two divisions, as Ruby does.

With all changes, 1,154 of the 1,191 mruby seeds parse (1,037 before the
last list, 853 with no change), and 94 of the 100 generated seeds (71). No
seed that parsed before fails now. Of the test files of the mruby head
(2026-12-13), 146 of 179 parse (86 before). See
[customizing-grammars.md](../../../doc/customizing-grammars.md#the-ruby-g4-grammar).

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

- heredocs (`<<~ID`), and the other percent literals (`%r`, `%s`, `%()`,
  and other delimiters);
- `case`/`in` pattern matching, rightward assignment (`1 => x`), and the
  flip-flop operator;
- character literals (`?a`), `BEGIN`/`END`, `__END__`, `_1`, and `it`;
- a splat in a `rescue` clause (`rescue *list => e`) and on the left side
  of an assignment with one name (`*a = b`);
- a method call after `.` with no parentheses and a complex first
  argument, for example `foo.bar x + 1, y` (see
  [Local Changes](#local-changes));
- a method chain that starts a line with `.`;
- a line with `/=` and a later `/`: the lexer reads the text between them as
  a regular expression literal. The generator can write such a line. So
  some generated test cases do not parse again. The CI round trip of the
  generated test cases allows these skips.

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
