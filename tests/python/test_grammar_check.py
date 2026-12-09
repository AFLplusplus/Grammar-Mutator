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
"""Unit tests for grammar_mutator.grammar.check (the JSON grammar check).

Run them with `make test-python`.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from grammar_mutator.grammar import check
from grammar_mutator.grammar.check import Finding, GrammarError, check_grammar, load_grammar

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "main.yml"


def kinds(findings: list[Finding]) -> list[tuple[str, str]]:
    return [(f.kind, f.symbol) for f in findings]


class CheckGrammarTest(unittest.TestCase):
    def test_good_grammar_has_no_findings(self) -> None:
        grammar = {
            "<A>": [["I ", "<B>"]],
            "<B>": [["like ", "<C>"], ["like ", "<C>", " and ", "<B>"]],
            "<C>": [["C"], ["C++"], []],
        }
        self.assertEqual(check_grammar(grammar), [])

    def test_undefined_nonterminal(self) -> None:
        # "<=>" and "<" are terminals: they do not look like a rule name
        grammar = {"<A>": [["<B>", "<=>", "<"], ["<C-1>"]], "<B>": [["b"]]}
        findings = check_grammar(grammar)
        self.assertEqual(kinds(findings), [("undefined", "<C-1>")])
        self.assertEqual(findings[0].level, "warning")
        self.assertIn("<A>", findings[0].message)

    def test_unreachable_nonterminal(self) -> None:
        # <C> is reachable only from <B>, and nothing reaches <B>
        grammar = {"<A>": [["a"]], "<B>": [["<C>"]], "<C>": [["c"]]}
        findings = check_grammar(grammar)
        self.assertEqual(kinds(findings), [("unreachable", "<B>"), ("unreachable", "<C>")])
        # Only a rule that no rule refers to becomes another start rule of
        # the parser (the entry rule of the translated grammar)
        self.assertIn("another start rule", findings[0].message)
        self.assertNotIn("another start rule", findings[1].message)

    def test_rule_that_never_ends(self) -> None:
        # <B> and <C> need each other; <A> has a way out
        grammar = {
            "<A>": [["<B>"], ["a"]],
            "<B>": [["b", "<C>"]],
            "<C>": [["<B>", "c"]],
        }
        findings = check_grammar(grammar)
        self.assertEqual(kinds(findings), [("no-end", "<B>"), ("no-end", "<C>")])
        self.assertTrue(all(f.level == "error" for f in findings))
        self.assertIn("<C>", findings[0].message)

    def test_empty_rule(self) -> None:
        grammar = {"<A>": [["<B>"], ["a"]], "<B>": []}
        findings = check_grammar(grammar)
        # An empty rule is also a rule that never ends. The check names it once.
        self.assertEqual(kinds(findings), [("empty", "<B>")])
        self.assertEqual(findings[0].level, "error")

    def test_left_recursion_cases(self) -> None:
        # Each row: name, grammar, findings, text in the first message,
        # text that the first message must not hold
        cases = [
            (
                "direct",
                {"<A>": [["a"], ["<A>", "x"]]},
                [("left-recursion", "<A>")],
                ["direct", "alternative 2"],
                [],
            ),
            (
                # <B> can be empty, so <A> can start with <A>. ANTLR does not
                # rewrite this form, and stops the build.
                "after an empty prefix",
                {"<A>": [["<B>", "<A>", "x"], ["y"]], "<B>": [[], ["b"]]},
                [("left-recursion", "<A>")],
                [],
                ["direct"],
            ),
            (
                "empty terminal as the prefix",
                {"<A>": [["", "<A>", "x"], ["y"]]},
                [("empty-terminal", "<A>"), ("left-recursion", "<A>")],
                [],
                [],
            ),
            (
                # <M> can be empty only through <N>, which comes after it.
                # ANTLR stops with error 119.
                "empty prefix that needs more than one pass",
                {"<A>": [["<M>", "<A>", "x"], ["a"]], "<M>": [["<N>"]], "<N>": [[]]},
                [("left-recursion", "<A>")],
                [],
                [],
            ),
            (
                "indirect after an empty prefix",
                {"<A>": [["<N>", "<B>", "x"], ["a"]], "<N>": [[]], "<B>": [["<A>", "z"]]},
                [("left-recursion", "<A>")],
                ["<A> -> <B> -> <A>"],
                [],
            ),
            (
                "indirect",
                {
                    "<S>": [["<A>"]],
                    "<A>": [["<B>", "x"], ["y"]],
                    "<B>": [["<C>", "z"]],
                    "<C>": [["<A>", "w"], ["v"]],
                },
                [("left-recursion", "<A>")],
                ["<A> -> <B> -> <C> -> <A>"],
                [],
            ),
            (
                "right recursion is not left recursion",
                {"<A>": [["x", "<A>"], ["<B>", "<A>"], []], "<B>": [["b"]]},
                [],
                [],
                [],
            ),
        ]
        for name, grammar, expected, present, absent in cases:
            with self.subTest(case=name):
                findings = check_grammar(grammar)
                self.assertEqual(kinds(findings), expected)
                for text in present:
                    self.assertIn(text, findings[0].message)
                for text in absent:
                    self.assertNotIn(text, findings[0].message)

    def test_empty_terminal(self) -> None:
        # The translated grammar has '', and ANTLR stops with error 174
        findings = check_grammar({"<A>": [["a"], ["", "a"]]})
        self.assertEqual(kinds(findings), [("empty-terminal", "<A>")])
        self.assertEqual(findings[0].level, "error")
        self.assertIn("alternative 2", findings[0].message)

    def test_g4_build(self) -> None:
        # The JSON grammar of a .g4 build: the parse uses the .g4 files, so
        # direct left recursion, empty terminals, and extra start rules do
        # not matter. Indirect left recursion still counts.
        grammar = {
            "<S>": [["", "<A>"], ["<B>"]],
            "<A>": [["<A>", "x"], ["y"]],
            "<B>": [["<C>", "z"]],
            "<C>": [["<B>", "w"], ["v"]],
            "<D>": [["d"]],
        }
        self.assertEqual(
            kinds(check_grammar(grammar)),
            [("empty-terminal", "<S>"), ("left-recursion", "<A>"), ("left-recursion", "<B>"), ("unreachable", "<D>")],
        )
        findings = check_grammar(grammar, g4_build=True)
        self.assertEqual(kinds(findings), [("left-recursion", "<B>"), ("unreachable", "<D>")])
        self.assertNotIn("another start rule", findings[1].message)

    def test_duplicate_alternative(self) -> None:
        grammar = {"<A>": [["a", "<B>"], ["b"], ["a", "<B>"], ["b"]], "<B>": [["c"]]}
        findings = check_grammar(grammar)
        self.assertEqual(kinds(findings), [("duplicate", "<A>"), ("duplicate", "<A>")])
        self.assertIn("alternative 3 is the same as alternative 1", findings[0].message)
        self.assertIn("alternative 4 is the same as alternative 2", findings[1].message)
        self.assertEqual(findings[0].level, "warning")


class LoadGrammarTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write(self, data: object) -> Path:
        path = Path(self.tmp.name) / "g.json"
        path.write_text(json.dumps(data) if not isinstance(data, str) else data)
        return path

    def test_bad_format(self) -> None:
        cases = [
            ("[1]", "an object"),
            ({}, "no rules"),
            ({"<A>": "a"}, "<A>: the alternatives must be a list"),
            ({"<A>": ["a"]}, "<A>: alternative 1 must be a list"),
            ({"<A>": [["a", 1]]}, "<A>: alternative 1 must hold only strings"),
            ("{", "not JSON"),
        ]
        for data, message in cases:
            with self.subTest(data=data), self.assertRaises(GrammarError) as ctx:
                load_grammar(self.write(data))
            self.assertIn(message, str(ctx.exception))

    def test_keeps_the_key_order(self) -> None:
        grammar = load_grammar(self.write('{"<B>": [["<A>"]], "<A>": [["a"]]}'))
        self.assertEqual(list(grammar), ["<B>", "<A>"])


class MainTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def run_main(self, argv: list[str]) -> tuple[int, str, str]:
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = check.main(argv)
        return status, out.getvalue(), err.getvalue()

    def write(self, grammar: object, name: str = "g.json") -> str:
        path = Path(self.tmp.name) / name
        path.write_text(json.dumps(grammar))
        return str(path)

    def test_errors_give_exit_code_1(self) -> None:
        path = self.write({"<A>": [["<A>", "x"], ["y"]], "<B>": [["b"]]})
        status, out, _ = self.run_main([path])
        self.assertEqual(status, 1)
        self.assertEqual(
            out.splitlines(),
            [
                (
                    "error: left-recursion: <A>: alternative 1 starts with <A> (direct left recursion: "
                    "ANTLR rewrites it, so the parse of a JSON grammar build gives wrong rule ids)"
                ),
                (
                    "warning: unreachable: <B>: no path from the start rule <A>; no rule refers to it, "
                    "so the parser also accepts it as another start rule"
                ),
                "1 error, 1 warning",
            ],
        )

    def test_warnings_give_exit_code_0_and_strict_gives_1(self) -> None:
        warning = self.write({"<A>": [["a"], ["a"]]})
        clean = self.write({"<A>": [["a"]]}, "clean.json")
        cases = [
            ("warning", [warning], 0, "0 errors, 1 warning\n"),
            ("warning with --strict", ["--strict", warning], 1, "0 errors, 1 warning\n"),
            ("clean", [clean], 0, "0 errors, 0 warnings\n"),
            ("clean with --strict", ["--strict", clean], 0, "0 errors, 0 warnings\n"),
        ]
        for name, argv, code, summary in cases:
            with self.subTest(case=name):
                status, out, _ = self.run_main(argv)
                self.assertEqual(status, code)
                self.assertTrue(out.endswith(summary), out)

    def test_g4_option(self) -> None:
        path = self.write({"<S>": [["", "<A>"]], "<A>": [["<A>", "x"], ["y"]]})
        self.assertEqual(self.run_main([path])[0], 1)
        self.assertEqual(self.run_main(["--g4", path])[:2], (0, "0 errors, 0 warnings\n"))

    def test_start_option(self) -> None:
        path = self.write({"<A>": [["a"]], "<B>": [["<A>"]]})
        self.assertEqual(self.run_main(["--start", "<B>", path])[:2], (0, "0 errors, 0 warnings\n"))
        status, _, err = self.run_main(["--start", "<X>", path])
        self.assertEqual(status, 2)
        self.assertIn("the start rule <X> is not in the grammar", err)

    def test_bad_file(self) -> None:
        status, _, err = self.run_main([str(Path(self.tmp.name) / "missing.json")])
        self.assertEqual(status, 2)
        self.assertIn("missing.json", err)

    def test_sample_grammars_have_no_finding(self) -> None:
        # The CI checks the same files with --strict. A .g4 build writes
        # g4_grammar.json and g4_parse_map.json, which git ignores.
        generated = {"g4_grammar.json", "g4_parse_map.json"}
        paths = [p for p in sorted((ROOT / "grammars").glob("*.json")) if p.name not in generated]
        self.assertGreaterEqual(len(paths), 9)
        for path in paths:
            with self.subTest(path=path.name):
                result = self.run_main(["--strict", str(path)])
                self.assertEqual(result[:2], (0, "0 errors, 0 warnings\n"))

    def test_no_test_grammar_has_an_error(self) -> None:
        # The CI checks the same files without --strict
        paths = sorted((ROOT / "tests" / "json").glob("*.json"))
        self.assertGreater(len(paths), 0)
        for path in paths:
            with self.subTest(path=path.name):
                status, out, _ = self.run_main([str(path)])
                self.assertEqual(status, 0, out)


class WorkflowStepTest(unittest.TestCase):
    """The CI step "Check the JSON grammars" of .github/workflows/main.yml."""

    @staticmethod
    def step_files() -> list[str]:
        """Run the file list command of the step (the $(...) of its loop) in
        the repository, and return the files that it lists."""
        text = WORKFLOW.read_text(encoding="utf-8")
        step = text.split("- name: Check the JSON grammars", 1)[1]
        match = re.search(r"for grammar in \$\((git ls-files .*?)\); do$", step, re.M)
        assert match, "the step has no git ls-files loop"
        result = subprocess.run(
            ["sh", "-c", match.group(1)], cwd=ROOT, capture_output=True, text=True, timeout=30, check=True
        )
        return result.stdout.split()

    def test_step_lists_only_the_grammar_files(self) -> None:
        # In a plain git pathspec, "*" also matches "/". So grammars/*.json
        # would also list the weight file of the JavaScript grammar, which
        # is not a grammar, and the step would fail.
        if not (ROOT / ".git").exists():
            self.skipTest("not a git checkout")
        files = self.step_files()
        tracked = subprocess.run(
            ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, timeout=30, check=True
        ).stdout.split()
        expected = sorted(p for p in tracked if re.fullmatch(r"(grammars|tests/json)/[^/]+\.json", p))
        self.assertEqual(sorted(files), expected)
        self.assertGreaterEqual(len([f for f in files if f.startswith("grammars/")]), 9)
        self.assertIn("tests/json/ambiguous_list.json", files)
        self.assertNotIn("grammars/g4/javascript/alternative-weights.json", files)
        # The JSON outputs of a .g4 build are not files of git
        self.assertNotIn("grammars/g4_grammar.json", files)
        self.assertNotIn("grammars/g4_parse_map.json", files)
        for path in files:
            with self.subTest(path=path):
                load_grammar(ROOT / path)

    def test_step_fails_on_a_warning_only_for_the_sample_grammars(self) -> None:
        # The grammars in tests/json are test inputs. They can have a warning.
        step = WORKFLOW.read_text(encoding="utf-8").split("- name: Check the JSON grammars", 1)[1]
        self.assertRegex(step, r'case "\$grammar" in grammars/\*\) strict=--strict ;; esac')
        self.assertRegex(step, r'grammar\.check \$strict "\$grammar"')


class UnitTestJobTest(unittest.TestCase):
    """The CI job grammar-tests of .github/workflows/main.yml."""

    def test_job_runs_the_unit_tests_with_each_sample_grammar(self) -> None:
        # The make and CMake jobs run the unit tests with the Ruby grammar.
        # The groups of grammar-tests have each other sample grammar once, so
        # that the tests keep passing with each of them. A job builds the
        # grammars of its group one after the other in one tree.
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("GRAMMAR_FILE=grammars/ruby.json", text.split("\n  make-build:\n", 1)[1])
        # The job ends at the next job (a line with two spaces and a name or a
        # comment after an empty line)
        job = re.split(r"\n\n  (?=[#a-z])", text.split("\n  grammar-tests:\n", 1)[1], maxsplit=1)[0]
        groups = re.findall(r"^ +grammars: ([a-z0-9_ ]+)$", job, re.M)
        self.assertGreater(len(groups), 1, "the job has no groups of grammars")
        names = [name for group in groups for name in group.split()]
        self.assertEqual(len(names), len(set(names)), "a grammar is in two groups")
        generated = {"g4_grammar.json", "g4_parse_map.json"}
        samples = [p.stem for p in sorted((ROOT / "grammars").glob("*.json")) if p.name not in generated]
        self.assertEqual(sorted(names), [name for name in samples if name != "ruby"])
        self.assertIn("GRAMMAR_FILE=grammars/$grammar.json", job)
        self.assertIn("make -f GNUmakefile test", job)
        # After a grammar change, the objects with defines from the grammar
        # must be newer than the grammar stamp (tests/Makefile)
        self.assertIn("test tests/test_grammar_generator.o -nt .grammar", job)


class RequiredJobTest(unittest.TestCase):
    """The job ci-passed of .github/workflows/main.yml."""

    def test_ci_passed_needs_each_other_job(self) -> None:
        # The stable rules require only ci-passed (and the PR title check). A
        # job that ci-passed does not need can fail and not block a merge.
        text = WORKFLOW.read_text(encoding="utf-8")
        jobs = re.findall(r"^  ([a-z0-9-]+):$", text.split("\njobs:\n", 1)[1], re.M)
        self.assertIn("ci-passed", jobs)
        job = re.split(r"\n\n  (?=[#a-z])", text.split("\n  ci-passed:\n", 1)[1], maxsplit=1)[0]
        match = re.search(r"^    needs: \[([^\]]*)\]$", job, re.M)
        assert match, "ci-passed has no needs list"
        needs = sorted(name.strip() for name in match.group(1).split(","))
        self.assertEqual(needs, sorted(name for name in jobs if name != "ci-passed"))
        # It must run also after a failed or cancelled job, and fail then
        self.assertIn("    if: always()\n", job)
        self.assertIn("success|skipped) ;;", job)
