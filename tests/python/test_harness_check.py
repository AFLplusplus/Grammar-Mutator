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
"""Unit tests for grammar_mutator.campaign.harness_check.

The campaign image runs the check on the real harnesses. These tests check
the parts that do not need a harness: the engine commands and the CLI.

Run them with `make test-python`.
"""

from __future__ import annotations

import contextlib
import io
import sys
import unittest

from grammar_mutator.campaign import harness_check as hc


def run_cli(argv: list) -> tuple:
    """Run main() and return the status and stdout."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        status = hc.main(argv)
    return status, out.getvalue()


class CommandTest(unittest.TestCase):
    def test_engine_commands(self) -> None:
        targets = hc.TARGETS
        cases = [
            # jerry runs its files in order
            ("jerry in order", "jerry", ["a.js", "b.js"], ["jerry", "a.js", "b.js"]),
            # qjs runs only its first file argument. The earlier files must
            # come with -I, and --script turns off the module detection of qjs.
            (
                "qjs with -I for the earlier files",
                "qjs",
                ["a.js", "b.js", "c.js"],
                ["qjs", "--script", "-I", "a.js", "-I", "b.js", "c.js"],
            ),
            ("qjs with one file", "qjs", ["c.js"], ["qjs", "--script", "c.js"]),
            # mruby runs one program file, so the check cannot compare the exit
            # code of a case with more files
            ("mruby with one file", "mruby", ["a.rb"], ["mruby", "a.rb"]),
            ("mruby with two files", "mruby", ["a.rb", "b.rb"], None),
        ]
        for name, engine, files, expected in cases:
            with self.subTest(case=name):
                self.assertEqual(targets[engine].command(engine, files), expected)


class CliTest(unittest.TestCase):
    def test_usage(self) -> None:
        for argv in (["x"], ["x", "jerry-status", "jerry"], ["x", "lua", "lua-status", "lua"]):
            with self.subTest(argv=argv):
                self.assertEqual(run_cli(argv)[0], 2)

    @unittest.skipUnless(sys.platform.startswith("linux"), "the check makes a System V segment")
    def test_a_harness_without_reports_fails(self) -> None:
        # /bin/true writes no record, so every record check fails
        for target in ("jerry", "mruby", "qjs"):
            with self.subTest(target=target):
                status, out = run_cli(["x", target, "/bin/true", "/bin/true"])
                self.assertEqual(status, 1)
                self.assertIn("FAIL ok: record", out)


if __name__ == "__main__":
    unittest.main()
