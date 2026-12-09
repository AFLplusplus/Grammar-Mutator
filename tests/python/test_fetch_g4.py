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
import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from grammar_mutator.grammar import fetch_g4
from grammar_mutator.grammar.fetch_g4 import Grammar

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
        grammars = mock.patch.dict(fetch_g4.GRAMMARS, {"t": TEST_GRAMMAR})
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
        self.assertEqual(ruby.dest, "grammars/g4/ruby")


if __name__ == "__main__":
    unittest.main()
