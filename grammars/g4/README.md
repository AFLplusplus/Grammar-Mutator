# ANTLR 4 grammars

Sample ANTLR 4 (`.g4`) grammars. See
[customizing-grammars.md](../../doc/customizing-grammars.md) for how to build
the grammar mutator with a `.g4` grammar.

- `JSON.g4` comes from
  [grammars-v4](https://github.com/antlr/grammars-v4/blob/master/json/JSON.g4),
  commit `30c6ea0dac4a03f0f8bb454a6d15435c424b6f69`. It is taken from "The
  Definitive ANTLR 4 Reference" by Terence Parr.
- `javascript/JavaScriptLexer.g4` and `javascript/JavaScriptParser.g4` come
  from
  [grammars-v4](https://github.com/antlr/grammars-v4/tree/master/javascript/javascript),
  commit `30c6ea0dac4a03f0f8bb454a6d15435c424b6f69`. The MIT license is in
  the file headers. The local changes make a private name (`#x`) one lexer
  token, `PrivateIdentifier`. A class element name and a member access
  (`a.#x`, `a?.#x`) use it, and the grammar accepts `#x in obj`. An optional
  chain uses only the token `?.`, not `?` and `.`, and only the forms of the
  language: `a?.b`, `a?.#x`, `a?.(...)`, and `a?.[...]`. So the generator
  writes `#x` and `a ?. b`, not `# x` and `a ? . b`, which are syntax errors.
  The grammar also accepts `#x in obj` as an operand of a higher operator,
  for example `a + #x in b`, which is a syntax error.
  Build with both files:
  `make GRAMMAR_FILE="grammars/g4/javascript/JavaScriptLexer.g4 grammars/g4/javascript/JavaScriptParser.g4"`.
  The grammar has action code and a base class (`superClass`) for checks such
  as strict mode. Generation ignores them, so not all generated test cases
  are valid JavaScript.
- `javascript/Cpp/` has the base classes and the grammar rewrite script for
  the C++ target: `JavaScriptLexerBase.cpp`, `JavaScriptLexerBase.h`,
  `JavaScriptParserBase.cpp`, `JavaScriptParserBase.h`, `transformGrammar.py`,
  and `README.md`. They come from
  [grammars-v4](https://github.com/antlr/grammars-v4/tree/master/javascript/javascript/Cpp),
  commit `30c6ea0dac4a03f0f8bb454a6d15435c424b6f69`. There is one local
  change: `IsRegexPossible` in `JavaScriptLexerBase.cpp` also lists
  `PrivateIdentifier`, so `this.#x / 2` is a division, not a regular
  expression. These files have no license header, and grammars-v4 has no
  license file for the full repository. The grammar files next to them
  (`JavaScriptLexer.g4` and `JavaScriptParser.g4`) have the MIT license in
  their headers. The build uses the `Cpp/` files through `G4_SUPPORT_DIR`:
  `make GRAMMAR_FILE="<lexer> <parser>" G4_SUPPORT_DIR=grammars/g4/javascript/Cpp`.

- `ruby/` has only a README. The Ruby grammar of
  [grammars-v4](https://github.com/antlr/grammars-v4/tree/master/ruby)
  (`RubyLexer.g4` and `RubyParser.g4`) has no license statement, so this
  repository does not distribute it.
  `uv run python -m grammar_mutator.grammar.fetch_g4 ruby` fetches it at
  commit `ed7602ed3793c0d64db51c3eec804d0803a0d87a`, checks the SHA-256
  of each file, and applies a short list of local changes. See
  [ruby/README.md](ruby/README.md) for the checksums, the changes, the
  build command, and the forms that the grammar does not have.

Many more grammars are in [grammars-v4](https://github.com/antlr/grammars-v4).
