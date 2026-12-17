#
# american fuzzy lop++ - grammar mutator
# --------------------------------------
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at:
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
"""Tests with the Ruby .g4 grammar of grammars-v4.

The repository does not hold the grammar files. The tests use the files in
grammars/g4/ruby/ if they have the pinned SHA-256. Else they fetch them with
grammar_mutator.grammar.fetch_g4, which needs git and the network. The tests
skip with the reason if the files are not available, or if java or the ANTLR
jar is missing (see g4_helpers.find_antlr_jar).
"""

from __future__ import annotations

import contextlib
import io
import random
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

from g4_helpers import ROOT, require_antlr_jar, require_meta_parser

from grammar_mutator.grammar import fetch_g4
from grammar_mutator.grammar.g4_to_json import convert_with_map, load_module
from grammar_mutator.seeds import ruby as rb_seeds


def syntax_errors(lexer_class: type, parser_class: type, text: str) -> list[str]:
    """Parse `text` with the generated Python lexer and parser. Return the
    errors."""
    from antlr4 import CommonTokenStream, InputStream  # noqa: PLC0415
    from antlr4.error.ErrorListener import ErrorListener  # noqa: PLC0415

    class Collect(ErrorListener):
        def __init__(self) -> None:
            self.errors: list[str] = []

        def syntaxError(self, recognizer, offendingSymbol, line, column, msg, e) -> None:  # noqa: N802, N803, ARG002
            self.errors.append(f"{line}:{column}: {msg}")

    errors = Collect()
    lexer = lexer_class(InputStream(text))
    lexer.removeErrorListeners()
    lexer.addErrorListener(errors)
    parser = parser_class(CommonTokenStream(lexer))
    parser.removeErrorListeners()
    parser.addErrorListener(errors)
    # The parser recurses deeply; run it in a thread with a large stack
    result: list = []
    threading.stack_size(256 << 20)
    try:
        worker = threading.Thread(target=lambda: result.append(parser.program()))
        worker.start()
        worker.join()
    finally:
        threading.stack_size(0)
    return errors.errors


def generate(rules: dict[str, list[list[str]]], symbol: str, rng: random.Random, depth: int = 0) -> str:
    """Expand `symbol` of the JSON grammar `rules` with random alternatives,
    as the generator does. From a depth of 20, take the last alternative. In
    a repeat helper, it is the empty alternative."""
    if symbol not in rules:
        return symbol
    alternatives = rules[symbol]
    alternative = rng.choice(alternatives) if depth < 20 else alternatives[-1]
    return "".join(generate(rules, item, rng, depth + 1) for item in alternative)


class RubyGrammarTest(unittest.TestCase):
    tmp: tempfile.TemporaryDirectory
    files: list[Path]
    # ANTLR writes the lexer at test time, so ty cannot see its token types
    lexer: Any
    parser: type
    recursion_limit: int

    @classmethod
    def setUpClass(cls) -> None:
        jar = require_antlr_jar()
        cls.tmp = tempfile.TemporaryDirectory()
        work = Path(cls.tmp.name)
        grammar = fetch_g4.GRAMMARS["ruby"]
        local = ROOT / grammar.dest
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                files = fetch_g4.fetch("ruby", local if fetch_g4.has_pinned_files("ruby", local) else work / "g4")
        except SystemExit as err:
            cls.tmp.cleanup()
            raise unittest.SkipTest(f"cannot fetch the Ruby grammar (no network?): {err}") from err
        gen = work / "gen"
        subprocess.run(
            ["java", "-jar", str(jar), "-Dlanguage=Python3", "-Xexact-output-dir", "-o", str(gen), *map(str, files)],
            check=True,
            capture_output=True,
        )
        # The generated modules have the names of the grammars
        cls.files = files
        cls.lexer = load_module("RubyLexer", gen / "RubyLexer.py").RubyLexer
        cls.parser = load_module("RubyParser", gen / "RubyParser.py").RubyParser
        cls.recursion_limit = sys.getrecursionlimit()
        sys.setrecursionlimit(100000)

    @classmethod
    def tearDownClass(cls) -> None:
        sys.setrecursionlimit(cls.recursion_limit)
        for name in ["RubyLexer", "RubyParser"]:
            sys.modules.pop(name, None)
        cls.tmp.cleanup()

    def test_seed_helpers_parse(self) -> None:
        # The prelude of a seed must not stop the parse of the whole seed
        for helper in rb_seeds.HELPERS:
            with self.subTest(helper=helper.name):
                self.assertEqual(syntax_errors(self.lexer, self.parser, helper.source), [])

    def test_accepts_keyword_method_names_and_calls_with_no_parentheses(self) -> None:
        # The changes of grammar_mutator.grammar.fetch_g4 add these forms
        for text in [
            "x.class\n",
            "x.end\n",
            "x&.class\n",
            "Foo::end\n",
            "obj.then { |v| v }\n",
            "puts x\n",
            "assert_equal 1, y\n",
            "foo.bar 1, 2\n",
            "foo.bar :a, b: 1\n",
            "def m\n  yield 1, 2\nend\n",
        ]:
            with self.subTest(text=text):
                self.assertEqual(syntax_errors(self.lexer, self.parser, text), [])

    def test_accepts_more_forms_of_the_mruby_tests(self) -> None:
        # The changes of grammar_mutator.grammar.fetch_g4 add these forms. The
        # tests and benchmarks of mruby (the campaign seeds) use each of them.
        groups = {
            "call of a method with a constant name": [
                'assert_operator(26, :eql?, Integer("0x1a"))\n',
                "assert_true Complex(2, 3) == Complex(2, 3)\n",
                "x = Array(1)\n",
            ],
            "symbol": [
                'x = :"a b"\n',
                'x = :"a#{1}b"\n',
                "x = :'a b'\n",
                "o.instance_variable_set(:@a, 1)\n",
                "x = [:@@a, :$a, :=~, :!~, :===, :+@, :-@, :[]=]\n",
                "h = {:a=>1, :b? => 2}\n",
                "foo :a=>1\n",
                "x.foo :a=>1\n",
                "yield :a=>1\n",
                "x.respond_to?(:a=)\n",
                "x = { a: 1 }\n",
            ],
            "newline after an open token": [
                "foo(1,\n  2)\n",
                "foo(\n  1\n)\n",
                "x = [\n  1,\n  2,\n]\n",
                "x = {\n  1 => 2,\n  3 => 4\n}\n",
                "a[1,\n  2]\n",
                "assert_equal 1,\n  2\n",
                "x = 1 +\n  2 *\n  3\n",
                "x = a ||\n  b &&\n  c\n",
                "x = a ==\n  b\n",
                "x =\n  1\n",
                "x = a ?\n  1 :\n  2\n",
                "x = a and\n  b\n",
                "foo(1, 2,)\n",
            ],
            "percent literal": [
                "x = %w[a b c]\n",
                "x = %w{a b}.sort_by { |e| e }\n",
                "x = %W(a b)\n",
                "x = %i<a b>\n",
                "x = %I[a]\n",
                "x = %q{abc}\n",
                "x = %Q(a b)\n",
                "x = 7 % 2\n",
            ],
            "range with no start": ["x = (..2)\n", "a[...3]\n", "assert_true (..'z').cover?('a')\n", "x = (1..)\n"],
            "class or module name with ::": [
                "class A::B; end\n",
                "class ::C; end\n",
                "class A::B < C; end\n",
                "module X::Y; end\n",
            ],
            "splat": [
                "a = *b\n",
                "c, d, *e = *a, *b\n",
                "case x\nwhen *odds then 1\nend\n",
                "case x\nwhen 1, *list\n  2\nend\n",
            ],
            "rational and imaginary number": ["x = 5r\n", "x = 1.5r\n", "x = 3i\n", "x = 2ri\n", "x = 6/5r\n"],
            "power of a negative number": ["x = 2 ** -1\n", "x = 2 ** -1 ** 2\n", "x = 2 ** -@a ** 2\n"],
            "division": [
                "x = a / b / c\n",
                "x = 1.0 / Math.sqrt(2) / 4\n",
                "x /= 2\n",
                "x = y =~ /a b+/\n",
                'assert_equal 0, "" =~ //\n',
                '"a=b".index(/=/)\n',
                'x = "a b".split(/ /)\n',
            ],
            "block parameters": ["x = f {||}\n", "f { || 1 }\n", "f { |a,| a }\n", "f do |a, b,| end\n"],
            "rescue and ensure in a do block": [
                "f do\n  1\nrescue => e\n  2\nensure\n  3\nend\n",
                "l = lambda do\n  1\nensure\n  2\nend\n",
                "l = -> do\n  1\nrescue\n  2\nend\n",
                "f do\n  1\nrescue\n  2\nelse\n  3\nend\n",
            ],
            "method of an expression": ["def (o = Object.new).each; end\n", "def (x).y(a) a end\n"],
            "alias": ["alias a b\n", "alias :a :b\n", "alias eql? ==\n", "alias [] fetch\n"],
            "comment block": ["=begin\nanything ( [\n=end\nx = 1\n", "x = 1\n=begin\n=end\n"],
            "string with a #": ['x = "#"\n', 'x = "a#"\n', 'x = "#b"\n'],
        }
        for group, texts in groups.items():
            for text in texts:
                with self.subTest(group=group, text=text):
                    self.assertEqual(syntax_errors(self.lexer, self.parser, text), [])

    def test_accepts_pattern_matching_labels_and_names_before_a_scope(self) -> None:
        # Pattern matching is new code of the mruby head compiler. A label is
        # one token, so the generator writes "a: 1" and not "a : 1", which Ruby
        # rejects. A lowercase name before "::" is then one token too.
        groups = {
            "case and in": [
                "case [1, 2]\nin [a, b]\n  p a\nend\n",
                "case x\nin Integer | Float => n if n > 0 then n\nin String unless x.empty?; 1\nelse 2\nend\n",
                "r = case 5\n    in 1..5 then :low\n    in 6.. then :high\n    in ..0 then :neg\n    end\n",
                "case [1, [2, 3]]\nin [x, [y, *]]\n  y\nend\n",
                "case a\nin [*, 2, *post] then post\nin [*pre, 1]\n  pre\nend\n",
                "case a\nin first, *rest then rest\nin x, then x\nin *, 3, * then 3\nend\n",
            ],
            "hash pattern": [
                "case h\nin {a: Integer => n, b: [*, 2, *]} then n\nin {a:, **rest} then rest\nend\n",
                "case h\nin {a: 1, **nil}\n  1\nin {}\n  2\nin {a: 1,} then 3\nend\n",
                "case h\nin a:, b: String\n  a\nend\n",
                "case h\nin {\n  a: 1,\n  b: 2\n}\n  1\nend\n",
            ],
            "value pattern": [
                "case 1\nin ^x then 1\nin ^@a | ^@@b | ^$c then 2\nin ^(x + 1) then 3\nend\n",
                'case s\nin "a" | :b | /c/ | %w[d] | nil | true | false | self then 1\nend\n',
                "case v\nin ::Integer | Comparable then 1\nin -> (x) { x > 0 } then 2\nin (1 | 2) then 3\nend\n",
                "case v\nin [] then 1\nin 1.5 | 2r | 'a'..'z' then 2\nend\n",
            ],
            "one-line pattern": [
                "v => a\np a\n",
                "{name: 'x'} => {name:}\np name\n",
                "[1, 2] => [a, *]\np a\n",
                "x in Integer\n",
                "assert_true ([*a] in [1, 2])\n",
                "r = (1 in String)\n",
                "[1, 2] => a, b\np a\n",
            ],
            "label": [
                "h = {a: 1, b:2}\n",
                'h = {a:"b"}\n',
                "f(a: 1, b:)\n",
                "f a: 1\n",
                "def f(a:, b: 2) end\n",
                "x.each { |a: 1| a }\n",
                "h = {Foo: 1}\n",
                "h = {if: 1, nil: 2}\n",
            ],
            "name before ::": ["p self::X\n", "m::C\n", "x = obj.class::X\n", "Foo::bar::Baz\n", "a::b::C\n"],
        }
        for group, texts in groups.items():
            for text in texts:
                with self.subTest(group=group, text=text):
                    self.assertEqual(syntax_errors(self.lexer, self.parser, text), [])

    def test_rejects_patterns_that_ruby_rejects(self) -> None:
        for text in [
            # A pattern is not an element or an argument, and a pattern needs a
            # subject. The parser does not see spaces, so it reads
            # "p(1 in Integer)" as "p (1 in Integer)", which Ruby accepts
            "x = [1 in Integer]\n",
            "case\nin 1 then 2\nend\n",
            # A binding in an alternative
            "case x\nin a | b then 1\nend\n",
            # The generator writes "Foo ( a )" and "- 1", which Ruby rejects
            # in a pattern, so the grammar does not have these forms
            "case x\nin Foo(a) then 1\nend\n",
            "case x\nin -1 then 1\nend\n",
            # Two splats that are not a find pattern
            "case x\nin [*a, *b] then 1\nend\n",
        ]:
            with self.subTest(text=text):
                self.assertNotEqual(syntax_errors(self.lexer, self.parser, text), [])

    def test_generated_labels_have_no_space_before_the_colon(self) -> None:
        from antlr4 import InputStream  # noqa: PLC0415

        require_meta_parser()
        rules, parse_map = convert_with_map(self.files)
        rng = random.Random(3)
        name_types = {self.lexer.IDENTIFIER, self.lexer.CONSTANT}
        for rule in ["hashEntry", "argItem", "param", "patternKw"]:
            texts = {generate(rules, parse_map["parser_rules"][rule], rng) for _ in range(300)}
            labels = 0
            for text in sorted(texts):
                with self.subTest(rule=rule, text=text):
                    tokens = self.lexer(InputStream(text)).getAllTokens()
                    labels += tokens[0].type in {self.lexer.LABEL, self.lexer.CONST_LABEL}
                    self.assertFalse(
                        len(tokens) > 1 and tokens[0].type in name_types and tokens[1].type == self.lexer.COLON
                    )
            self.assertGreater(labels, 0, rule)

    def test_generated_patterns_parse(self) -> None:
        require_meta_parser()
        rules, parse_map = convert_with_map(self.files)
        rng = random.Random(4)
        texts = [generate(rules, parse_map["parser_rules"]["inClause"], rng) for _ in range(400)]
        # The generator writes each kind of pattern
        for part in ["=>", "^", "**", "[", "{", " | ", "..", "*"]:
            self.assertTrue(any(part in text for text in texts), part)
        for text in sorted(set(texts)):
            with self.subTest(text=text):
                self.assertEqual(syntax_errors(self.lexer, self.parser, f"case x\n{text}\nend\n"), [])

    def test_still_rejects_these_forms(self) -> None:
        # A new form must not make the grammar accept a common error
        for text in [
            "x = [1,, 2]\n",
            "foo(,)\n",
            "x = 1 +\n",
            "x = %w\n",
            "class A::; end\n",
            # mruby rejects these forms
            "f { |,| 1 }\n",
            "a += *b\n",
            "f do\n  1\nelse\n  2\nend\n",
            "alias a\n",
            "x = :\n",
            # mruby rejects an alias of a global variable, and a range with no
            # start after "not"
            "alias $a $b\n",
            "x = not ..2\n",
        ]:
            with self.subTest(text=text):
                self.assertNotEqual(syntax_errors(self.lexer, self.parser, text), [])

    def test_still_accepts_the_forms_of_the_old_grammar(self) -> None:
        # A new token must not take a form that the grammar took before
        for text in [
            "x.foo :a, :b\n",
            "x.foo :a=>1\n",
            "yield :a=>1, :b=>2\n",
            "p :a=\n",
            "x = a ? b : c\n",
            "x = y / 2\n",
            "x = 10 % 3\n",
            "foo 1, 2 do |a| a end\n",
            "begin\n  1\nrescue A => e\n  2\nelse\n  3\nensure\n  4\nend\n",
            "def m(a, *b, k: 1, **o, &blk)\n  yield a\nend\n",
            "class A < B\n  def x; end\nend\n",
            # Forms near the new tokens and the new rules
            "x = Foo::Bar.new(Foo::BAR)\n",
            "x = a ? 1: 2\n",
            "foo a => 1\n",
            "for a in b do end\n",
            "case x\nwhen 1 then 2\nend\n",
            "begin\n  1\nrescue => e\n  2\nend\n",
            "x = {a => 1, :b => 2}\n",
        ]:
            with self.subTest(text=text):
                self.assertEqual(syntax_errors(self.lexer, self.parser, text), [])

    def test_generated_percent_literals_and_numbers_are_valid(self) -> None:
        require_meta_parser()
        rules, parse_map = convert_with_map(self.files)
        symbol = parse_map["parser_rules"]["literal"]
        rng = random.Random(2)
        texts = [generate(rules, symbol, rng).rstrip() for _ in range(2000)]
        closers = {"[": "]", "(": ")", "{": "}", "<": ">"}
        percent = [t for t in texts if t[:1] == "%"]
        numbers = [t for t in texts if t[:1].isdigit() and t[-1:] in "ri"]
        self.assertGreater(len(percent), 20)
        self.assertGreater(len(numbers), 20)
        for text in percent:
            with self.subTest(text=text):
                # Ruby counts a nested open delimiter, and a backslash escapes
                # the next character
                body = text[3:-1]
                self.assertEqual(text[-1], closers[text[2]])
                self.assertNotIn(text[2], body.replace("\\" + text[2], ""))
                self.assertFalse((len(body) - len(body.rstrip("\\"))) % 2)
        for text in numbers:
            with self.subTest(text=text):
                # Ruby rejects "_" before the suffix and two "_" in a row
                digits = text.rstrip("ri")
                self.assertFalse(digits.endswith("_"), text)
                self.assertNotIn("__", digits)

    def test_generated_literals_parse(self) -> None:
        require_meta_parser()
        rules, parse_map = convert_with_map(self.files)
        symbol = parse_map["parser_rules"]["literal"]
        rng = random.Random(1)
        texts = {generate(rules, symbol, rng) for _ in range(400)}
        # The generator writes each form of the new tokens (and a space after
        # each token)
        for start in ["%w", ":@", ':"']:
            self.assertTrue(any(text.startswith(start) for text in texts), start)
        self.assertTrue(any(text.rstrip().endswith("r") and text[0].isdigit() for text in texts))
        for text in sorted(texts):
            with self.subTest(text=text):
                self.assertEqual(syntax_errors(self.lexer, self.parser, f"p {text}\n"), [])

    def test_a_variable_with_a_sigil_is_one_token(self) -> None:
        from antlr4 import InputStream  # noqa: PLC0415

        names = ["@x", "@@x", "$g", "@Foo_1", "@@_y", "$DEBUG", "$0", "$1", "$10", "$12", "$_", "$!", "$~", "$\\"]
        for name in names:
            with self.subTest(name=name):
                tokens = self.lexer(InputStream(f"{name} = 1\n")).getAllTokens()
                self.assertEqual(tokens[0].text, name)
                self.assertEqual(syntax_errors(self.lexer, self.parser, f"p {name}\n"), [])
        # A numbered reference has no leading zero: Ruby rejects "$01"
        for name in ["$01", "$00", "$012"]:
            with self.subTest(name=name):
                tokens = self.lexer(InputStream(f"{name} = 1\n")).getAllTokens()
                self.assertEqual(tokens[0].text, "$0")
                self.assertNotEqual(syntax_errors(self.lexer, self.parser, f"p {name}\n"), [])
        # The sigil and the name are one token also in a block, and in an
        # interpolation, which the lexer reads in its code mode
        self.assertEqual(syntax_errors(self.lexer, self.parser, 'x { @a + @@b }\n"#{$c}"\n'), [])

    def test_rejects_a_space_after_a_sigil(self) -> None:
        # Ruby reads "@ x" as an error, not as a variable
        for text in ["@ x = 1\n", "@@ x = 1\n", "$ g = 1\n", "x { @ a }\n"]:
            with self.subTest(text=text):
                self.assertNotEqual(syntax_errors(self.lexer, self.parser, text), [])

    def test_generated_variables_have_no_space_after_the_sigil(self) -> None:
        require_meta_parser()
        rules, parse_map = convert_with_map(self.files)
        symbol = parse_map["parser_rules"]["variableRef"]
        rng = random.Random(0)
        texts = {generate(rules, symbol, rng) for _ in range(200)}
        for sigil in ["@", "@@", "$"]:
            self.assertTrue(any(text.startswith(sigil) for text in texts), sigil)
        for text in sorted(texts):
            with self.subTest(text=text):
                # Only the separator after the token is a space ("$$" is a name)
                self.assertNotRegex(text.rstrip(), r"\s")
                self.assertEqual(syntax_errors(self.lexer, self.parser, f"p {text}\n"), [])

    def test_accepts_the_corpus(self) -> None:
        for path in sorted((ROOT / "tests/g4/corpus/ruby").iterdir()):
            with self.subTest(file=path.name):
                text = path.read_bytes().decode()
                self.assertEqual(syntax_errors(self.lexer, self.parser, text), [])

    def test_parser_reports_errors(self) -> None:
        # The check of the helpers is not empty: the grammar has no splat in
        # a rescue clause
        self.assertNotEqual(syntax_errors(self.lexer, self.parser, "begin\n  x\nrescue *list => e\n  e\nend\n"), [])


if __name__ == "__main__":
    unittest.main()
