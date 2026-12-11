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
    lexer: type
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
