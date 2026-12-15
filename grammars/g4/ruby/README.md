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
fb2a27406fcd513dda17fd249736923fbdcdabbdf3fe736a23f6a8dd6469830a  RubyLexer.g4
0a1cb69afa9642118e98f67d22af9921eac0c49ae9a34a4224760a867f6d0c18  RubyParser.g4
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
part of one line, that is in its file exactly one time (or a given number of
times: the change then replaces each). So the repository holds almost no
text of the upstream files.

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

A label is one token for the same reason: the generator wrote `a : 1`, and
Ruby rejects it. A label with a lowercase name (`a:`) needs no space after
it, for example `{a:1}`. A label with a constant name needs a space or a tab
after the colon (`Foo: 1`), so that `Foo::Bar` stays a scope. A lowercase
name before `::` is one token too (`self::X`, `m::C`), so that the lexer
does not read `self:` as a label. A label has no `?` or `!`, because a
parameter cannot have one.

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
  `{}`, or `<>`. The body has no open delimiter, because Ruby counts nested
  pairs, and a backslash escapes the next character;
- rational and imaginary numbers, for example `5r`, `1.5r`, `3i`, and `2ri`,
  with no `_` before the suffix and no two `_` in a row;
- a range with no start as an argument, in brackets, or in parentheses, for
  example `(..2)` or `a[...3]`. In other places the generator could write
  it after `not`, and mruby rejects that;
- a class or module name with `::`, for example `class A::B` or
  `class ::C`;
- a splat on the right side of `=` and in a `when` clause, for example
  `a = *b`, `x, y = *a, *b`, or `when *list`;
- the power of a negative number, for example `2 ** -1`;
- pattern matching: `case`/`in` with a guard (`in x if x > 0`), and
  `expr => pattern` and `expr in pattern` as statements, also in
  parentheses. Ruby rejects them as arguments (`p(1 in Integer)`). The
  patterns are values, ranges (also with no start or no end), pins (`^x`,
  `^@a`, `^(expr)`), names, arrays (also with a rest and a find pattern
  `[*, x, *]`), hashes (`{a:, **rest}`, `**nil`), alternatives of values,
  a binding (`=> name`), a constant with an optional `::` before it, and a
  lambda. A list or pairs with no brackets are a pattern too (`in a, *b`,
  `in a:`);
- block parameters `||` (which the lexer reads as one token) and a trailing
  comma, for example `|a,|`;
- `rescue` and `ensure` in a `do` block and in a `do` lambda. `else` comes
  only after `rescue`, because the mruby head rejects it with no `rescue`;
- `def (expr).name`;
- `alias a b`, `alias :a :b`, and `alias eql? ==`. mruby rejects an alias
  of a global variable, so the grammar does not have it;
- comment blocks (`=begin` ... `=end`);
- a `#` at the end of a string, for example `"a#"`.

A regular expression literal does not start with a space, so the lexer
reads `a / b / c` as two divisions, as Ruby does. A literal of spaces only,
for example `/ /`, cannot be two divisions, so the lexer reads it as a
regular expression.

With all changes, 1,165 of the 1,191 mruby seeds parse (1,154 before the
pattern matching and the labels, 1,037 before the last list, 853 with no
change), and 94 of the 100 generated seeds (71). No seed that parsed before
fails now. Of the test files of the mruby head (2026-12-13), 152 of 179
parse (146 before the pattern matching, 86 before the last list). Of 300
generated programs, 173 pass `mruby -c` of the mruby head (156 before the
pattern matching and the labels). See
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
- the flip-flop operator;
- in a pattern: an alternative of arrays or hashes (`[1] | [2]`), a
  constant with arguments (`Point(x:)`, `Point[1, 2]`), `A::B`, and a
  negative number. The generator writes `Point ( x: )`, `A :: B`, and
  `- 1`, which Ruby rejects in a pattern, and a name in an alternative is
  an error;
- a pattern match in a condition or in an expression (`if x in [a]`), and
  a modifier after a pattern match;
- a label with `?` or `!` (`{a?: 1}`), a label with a constant name and no
  space after it (`{Foo:1}`), and a label in a ternary operator
  (`x ? y: z`);
- character literals (`?a`), `BEGIN`/`END`, `__END__`, `_1`, and `it`;
- a splat in a `rescue` clause (`rescue *list => e`), on the left side of
  an assignment with one name (`*a = b`, `* = b`), and in `for` variables;
- a class or module path that starts with an expression, for example
  `class a::B` or `module 0::M`;
- a method call after `.` with no parentheses and a complex first
  argument, for example `foo.bar x + 1, y` (see
  [Local Changes](#local-changes));
- a method chain that starts a line with `.`;
- a newline after a comma of parameters (`def f(a,` and then `b)`), of
  block parameters, of a `rescue` list, or of a left side (`a,` and then
  `b = 1, 2`), and a newline after `if` of a modifier;
- percent literals with a nested or escaped close delimiter (`%w(a (b) c)`,
  `%q[a\]b]`), or with `#{}` that holds the close delimiter;
- `undef`, argument forwarding with `...`, `def m(&nil)`, a superclass that
  is an expression (`class X < false`), and `break` with more values
  (`break 1, 2`);
- a line with `/=` and a later `/`, or with a division that has no space
  before its operand and a later `/` (`(1/s) ** 2, (1/t)`): the lexer reads
  the text between them as a regular expression literal. The generator can
  write such a line. So some generated test cases do not parse again. The
  CI round trip of the generated test cases allows these skips.

The lexer has no state, so a token can take text that Ruby reads in
another way. These forms are valid Ruby, but they do not parse:

- a number before a keyword with no space, for example `5if x` or
  `1rescue nil`: the lexer reads `5i` and `1r` as numbers;
- `:` before a string, a symbol, or a variable with no space, for example
  `x ? 1 :"a"` or `x ? 1 :@a`: the lexer reads `:"a"` and `:@a` as
  symbols;
- `%q`, `%w`, and the other percent letters after an operand, for example
  `10 %q(3)`: the lexer reads a percent literal.

The lexer also does not check that `=begin` and `=end` start a line. So it
reads `x =begin` and the text to a later `=end` line as one comment, but
Ruby reads `x = begin`.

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
