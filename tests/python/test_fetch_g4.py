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
"""Unit tests for grammar_mutator.grammar.fetch_g4.

The tests replace the git checkout with a fake, so they need no network.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from grammar_mutator.grammar import fetch_g4
from grammar_mutator.grammar.fetch_g4 import Change, Grammar

LEXER = b"lexer grammar TLexer;\nA: 'a';\n"
PARSER = b"parser grammar TParser;\noptions { tokenVocab = TLexer; }\ns: A;\n"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


TEST_GRAMMAR = Grammar(
    commit="0123456789abcdef0123456789abcdef01234567",
    folder="t",
    files={"TLexer.g4": sha(LEXER), "TParser.g4": sha(PARSER)},
    dest="grammars/g4/t",
)

CHANGED_PARSER = PARSER.replace(b"s: A;", b"s: A+;")
CHANGED_GRAMMAR = Grammar(
    commit=TEST_GRAMMAR.commit,
    folder="t",
    files=TEST_GRAMMAR.files,
    dest="grammars/g4/t",
    changes=(Change("TParser.g4", "s: A;", "s: A+;"),),
    changed={"TParser.g4": sha(CHANGED_PARSER)},
)


class FetchTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dest = Path(self.tmp.name) / "out"
        self.calls: list[tuple] = []
        self.upstream = {"TLexer.g4": LEXER, "TParser.g4": PARSER}
        patcher = mock.patch.object(fetch_g4, "fetch_repo", side_effect=self.fake_fetch_repo)
        patcher.start()
        self.addCleanup(patcher.stop)
        grammars = mock.patch.dict(fetch_g4.GRAMMARS, {"t": TEST_GRAMMAR, "c": CHANGED_GRAMMAR})
        grammars.start()
        self.addCleanup(grammars.stop)

    def fake_fetch_repo(self, url: str, commit: str, paths: list[str], work: Path) -> Path:
        self.calls.append((url, commit, paths))
        folder = work / paths[0]
        folder.mkdir(parents=True)
        for name, data in self.upstream.items():
            (folder / name).write_bytes(data)
        return work

    def test_writes_the_checked_files(self) -> None:
        written = fetch_g4.fetch("t", self.dest)
        self.assertEqual([p.name for p in written], ["TLexer.g4", "TParser.g4"])
        self.assertEqual((self.dest / "TLexer.g4").read_bytes(), LEXER)
        self.assertEqual((self.dest / "TParser.g4").read_bytes(), PARSER)
        self.assertEqual(self.calls, [(fetch_g4.GRAMMARS_V4, TEST_GRAMMAR.commit, ["t"])])

    def test_wrong_checksum_writes_no_file(self) -> None:
        self.upstream["TParser.g4"] = PARSER + b"// changed\n"
        with self.assertRaises(SystemExit) as ctx:
            fetch_g4.fetch("t", self.dest)
        self.assertIn("TParser.g4", str(ctx.exception))
        self.assertIn(sha(PARSER), str(ctx.exception))
        self.assertFalse((self.dest / "TLexer.g4").exists())

    def test_missing_file_upstream(self) -> None:
        del self.upstream["TLexer.g4"]
        with self.assertRaises(SystemExit) as ctx:
            fetch_g4.fetch("t", self.dest)
        self.assertIn("TLexer.g4", str(ctx.exception))

    def test_correct_files_need_no_download(self) -> None:
        fetch_g4.fetch("t", self.dest)
        fetch_g4.fetch("t", self.dest)
        self.assertEqual(len(self.calls), 1)

    def test_changed_local_file_is_replaced(self) -> None:
        fetch_g4.fetch("t", self.dest)
        (self.dest / "TLexer.g4").write_bytes(b"local change\n")
        fetch_g4.fetch("t", self.dest)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual((self.dest / "TLexer.g4").read_bytes(), LEXER)

    def with_change(self, old: str, new: str = "s: A+;") -> None:
        self.with_changes([(old, new)], PARSER.replace(old.encode(), new.encode()))

    def with_changes(self, changes: list[tuple[str, str]], result: bytes) -> None:
        # The parser file gets `changes`, and `result` gives its pinned hash
        grammar = Grammar(
            commit=TEST_GRAMMAR.commit,
            folder="t",
            files=TEST_GRAMMAR.files,
            dest="grammars/g4/t",
            changes=tuple(Change("TParser.g4", old, new) for old, new in changes),
            changed={"TParser.g4": sha(result)},
        )
        fetch_g4.GRAMMARS["c"] = grammar

    def test_a_change_is_applied_after_the_hash_check(self) -> None:
        # The upstream SHA-256 is for the fetched file, not for the changed file
        fetch_g4.fetch("c", self.dest)
        self.assertEqual((self.dest / "TParser.g4").read_bytes(), CHANGED_PARSER)
        self.assertEqual((self.dest / "TLexer.g4").read_bytes(), LEXER)
        # A wrong upstream file still fails, before the change
        self.upstream["TParser.g4"] = CHANGED_PARSER
        with self.assertRaises(SystemExit) as ctx:
            fetch_g4.fetch("c", Path(self.tmp.name) / "other")
        self.assertIn(sha(PARSER), str(ctx.exception))

    def test_an_old_text_that_is_missing_fails(self) -> None:
        self.with_change("s: B;")
        with self.assertRaises(SystemExit) as ctx:
            fetch_g4.fetch("c", self.dest)
        self.assertIn("TParser.g4", str(ctx.exception))
        self.assertIn("0 times", str(ctx.exception))
        self.assertFalse((self.dest / "TParser.g4").exists())

    def test_an_old_text_that_is_there_two_times_fails(self) -> None:
        # The parser file has "T" in "TParser" and in "TLexer"
        self.with_change("T", "U")
        with self.assertRaises(SystemExit) as ctx:
            fetch_g4.fetch("c", self.dest)
        self.assertIn("2 times", str(ctx.exception))
        self.assertFalse((self.dest / "TParser.g4").exists())

    def with_counted_change(self, old: str, new: str, count: int, result: bytes) -> None:
        self.with_changes([(old, new)], result)
        grammar = fetch_g4.GRAMMARS["c"]
        fetch_g4.GRAMMARS["c"] = dataclasses.replace(grammar, changes=(Change("TParser.g4", old, new, count),))

    def test_a_change_with_a_count_changes_each_place(self) -> None:
        # The parser file has "T" in "TParser" and in "TLexer"
        result = PARSER.replace(b"T", b"U")
        self.with_counted_change("T", "U", 2, result)
        fetch_g4.fetch("c", self.dest)
        self.assertEqual((self.dest / "TParser.g4").read_bytes(), result)

    def test_an_old_text_must_be_there_count_times(self) -> None:
        self.with_counted_change("s: A;", "s: B;", 2, PARSER)
        with self.assertRaises(SystemExit) as ctx:
            fetch_g4.fetch("c", self.dest)
        self.assertIn("'s: A;' is there 1 times, not 2 times", str(ctx.exception))
        self.assertFalse((self.dest / "TParser.g4").exists())

    def test_an_old_text_is_counted_in_the_fetched_file(self) -> None:
        # "s: B;" is only in the new text of the first change
        self.with_changes([("s: A;", "s: B;"), ("s: B;", "s: C;")], PARSER.replace(b"s: A;", b"s: C;"))
        with self.assertRaises(SystemExit) as ctx:
            fetch_g4.fetch("c", self.dest)
        self.assertIn("'s: B;' is there 0 times", str(ctx.exception))
        self.assertFalse((self.dest / "TParser.g4").exists())

    def test_the_order_of_the_changes_has_no_effect(self) -> None:
        # The new text of the first change has the old text of the second
        changes = [("TLexer", "TLexer2"), ("grammar TParser", "grammar TLexer")]
        result = b"parser grammar TLexer;\noptions { tokenVocab = TLexer2; }\ns: A;\n"
        for order in [changes, changes[::-1]]:
            with self.subTest(order=order):
                self.with_changes(order, result)
                dest = Path(self.tmp.name) / str(len(self.calls))
                fetch_g4.fetch("c", dest)
                self.assertEqual((dest / "TParser.g4").read_bytes(), result)

    def test_two_changes_of_one_place_fail(self) -> None:
        self.with_changes([("s: A;", "s: B;"), ("A;", "C;")], PARSER)
        with self.assertRaises(SystemExit) as ctx:
            fetch_g4.fetch("c", self.dest)
        self.assertIn("'A;'", str(ctx.exception))
        self.assertIn("'s: A;'", str(ctx.exception))
        self.assertFalse((self.dest / "TParser.g4").exists())

    def test_an_old_text_with_a_line_break_fails(self) -> None:
        self.with_change("}\ns: A;")
        with self.assertRaises(SystemExit) as ctx:
            fetch_g4.fetch("c", self.dest)
        self.assertIn("line", str(ctx.exception))

    def test_the_changed_file_has_its_own_hash(self) -> None:
        wrong = Grammar(
            commit=CHANGED_GRAMMAR.commit,
            folder="t",
            files=CHANGED_GRAMMAR.files,
            dest="grammars/g4/t",
            changes=CHANGED_GRAMMAR.changes,
            changed={"TParser.g4": sha(PARSER)},
        )
        fetch_g4.GRAMMARS["c"] = wrong
        with self.assertRaises(SystemExit) as ctx:
            fetch_g4.fetch("c", self.dest)
        self.assertIn(sha(CHANGED_PARSER), str(ctx.exception))
        self.assertFalse((self.dest / "TParser.g4").exists())
        # The local check uses the hash of the changed file
        fetch_g4.GRAMMARS["c"] = CHANGED_GRAMMAR
        fetch_g4.fetch("c", self.dest)
        self.assertTrue(fetch_g4.has_pinned_files("c", self.dest))
        self.assertFalse(fetch_g4.has_pinned_files("c", self.dest, changes=False))
        fetch_g4.fetch("c", self.dest)
        self.assertEqual(len(self.calls), 2)  # no download for the last fetch

    def test_changes_of_two_files(self) -> None:
        # Each changed file has its own hash
        lexer = LEXER.replace(b"A: 'a';", b"A: 'a'+;")
        fetch_g4.GRAMMARS["c"] = Grammar(
            commit=TEST_GRAMMAR.commit,
            folder="t",
            files=TEST_GRAMMAR.files,
            dest="grammars/g4/t",
            changes=(*CHANGED_GRAMMAR.changes, Change("TLexer.g4", "A: 'a';", "A: 'a'+;")),
            changed={**CHANGED_GRAMMAR.changed, "TLexer.g4": sha(lexer)},
        )
        fetch_g4.fetch("c", self.dest)
        self.assertEqual((self.dest / "TLexer.g4").read_bytes(), lexer)
        self.assertEqual((self.dest / "TParser.g4").read_bytes(), CHANGED_PARSER)
        self.assertTrue(fetch_g4.has_pinned_files("c", self.dest))
        # A wrong hash of the lexer file stops the fetch
        fetch_g4.GRAMMARS["c"] = Grammar(
            commit=TEST_GRAMMAR.commit,
            folder="t",
            files=TEST_GRAMMAR.files,
            dest="grammars/g4/t",
            changes=fetch_g4.GRAMMARS["c"].changes,
            changed={**CHANGED_GRAMMAR.changed, "TLexer.g4": sha(LEXER)},
        )
        other = Path(self.tmp.name) / "other"
        with self.assertRaises(SystemExit) as ctx:
            fetch_g4.fetch("c", other)
        self.assertIn(f"TLexer.g4: after the changes, the SHA-256 is {sha(lexer)}", str(ctx.exception))
        self.assertFalse(other.exists())

    def test_no_changes_writes_the_fetched_files(self) -> None:
        status, _ = self.run_main(["--dest", str(self.dest), "--no-changes", "c"])
        self.assertEqual(status, 0)
        self.assertEqual((self.dest / "TParser.g4").read_bytes(), PARSER)
        # A fetch with the changes replaces the files that have no change
        fetch_g4.fetch("c", self.dest)
        self.assertEqual((self.dest / "TParser.g4").read_bytes(), CHANGED_PARSER)
        self.assertEqual(len(self.calls), 2)

    def run_main(self, argv: list[str]) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = fetch_g4.main(argv)
        return status, out.getvalue()

    def test_cli(self) -> None:
        status, out = self.run_main(["--dest", str(self.dest), "t"])
        self.assertEqual(status, 0)
        self.assertIn(str(self.dest / "TParser.g4"), out)

    def test_cli_unknown_grammar(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ctx:
            fetch_g4.main(["nothing"])
        self.assertEqual(ctx.exception.code, 2)

    def test_ruby_pins(self) -> None:
        # The pins of the Ruby grammar, as grammars/g4/ruby/README.md gives them
        ruby = fetch_g4.GRAMMARS["ruby"]
        readme = (Path(__file__).resolve().parents[2] / "grammars/g4/ruby/README.md").read_text()
        self.assertIn(ruby.commit, readme)
        for name, digest in ruby.files.items():
            self.assertIn(f"{digest}  {name}\n", readme)
        for name, digest in ruby.changed.items():
            self.assertIn(f"{digest}  {name}\n", readme)
        self.assertEqual(set(ruby.changed), {change.file for change in ruby.changes})
        self.assertEqual(ruby.dest, "grammars/g4/ruby")


if __name__ == "__main__":
    unittest.main()
