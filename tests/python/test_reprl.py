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
"""Unit tests for grammar_mutator.campaign.reprl.

A fake target speaks the REPRL protocol of Fuzzilli. The image of the other
fuzzers runs the check on the real Fuzzilli builds.

Run them with `make test-python`.
"""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

from grammar_mutator.campaign import reprl

# A fake REPRL target. It runs a script as Python. With "persist", the
# globals of a script stay for the next script, as in one QuickJS context.
# Else each script gets new globals, as a new JerryScript engine does. The
# exit status is 1 for an exception. "bad-helo" sends a wrong greeting, and
# "die" exits after the first script.
FAKE_TARGET = """\
import os
import struct
import sys

mode = sys.argv[1]
os.write(101, b"HEL?" if mode == "bad-helo" else b"HELO")
if os.read(100, 4) != b"HELO":
    sys.exit(1)
state = {}
while True:
    action = os.read(100, 4)
    if not action:
        sys.exit(0)
    assert action == b"exec", action
    size = struct.unpack("<Q", os.read(100, 8))[0]
    source = b""
    while len(source) < size:
        source += os.read(102, size - len(source))
    if mode != "persist":
        state = {}
    try:
        exec(source.decode(), state)
        status = 0
    except Exception:
        status = 1
    os.write(101, struct.pack("<I", status << 8))
    if mode == "die":
        sys.exit(3)
"""

# Python stand-ins for the two scripts of the check: the second script
# declares the same names and fails if it sees the state of the first
DECLARE = "assert 'v0' not in globals()\nv0 = 1\n"
SEE_STATE = "assert 'v3' not in globals()\nv3 = 2\n"


class TempDirTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.fake = self.dir / "fake_target.py"
        self.fake.write_text(FAKE_TARGET, encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def command(self, mode: str) -> list:
        return [sys.executable, str(self.fake), mode]


class RunScriptsTest(TempDirTest):
    def test_status_of_each_script(self) -> None:
        statuses = reprl.run_scripts(self.command("fresh"), ["x = 1", "raise ValueError()", "y = 2"])
        self.assertEqual(statuses, [0, 1, 0])

    def test_state_of_the_last_script(self) -> None:
        self.assertEqual(reprl.run_scripts(self.command("fresh"), [DECLARE, DECLARE]), [0, 0])
        self.assertEqual(reprl.run_scripts(self.command("persist"), [DECLARE, DECLARE]), [0, 1])

    def test_large_script(self) -> None:
        script = "x = '" + "a" * 200000 + "'\nassert len(x) == 200000\n"
        self.assertEqual(reprl.run_scripts(self.command("fresh"), [script, script]), [0, 0])

    def test_bad_greeting(self) -> None:
        with self.assertRaises(reprl.ReprlError) as caught:
            reprl.run_scripts(self.command("bad-helo"), ["x = 1"], timeout_s=5)
        self.assertIn("HELO", str(caught.exception))

    def test_target_that_stops_gives_an_error_and_no_hang(self) -> None:
        with self.assertRaises(reprl.ReprlError) as caught:
            reprl.run_scripts(self.command("die"), ["x = 1", "y = 2"], timeout_s=5)
        self.assertIn("script 2", str(caught.exception))


class CheckTest(TempDirTest):
    def run_cli(self, argv: list) -> tuple:
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = reprl.main(argv)
        return status, out.getvalue(), err.getvalue()

    def test_check_passes_for_a_new_state_for_each_script(self) -> None:
        problems = reprl.check(self.command("fresh"), scripts=(DECLARE, DECLARE + SEE_STATE))
        self.assertEqual(problems, [])

    def test_check_fails_for_a_state_that_stays(self) -> None:
        problems = reprl.check(self.command("persist"), scripts=(DECLARE + SEE_STATE, DECLARE + SEE_STATE))
        self.assertEqual(len(problems), 1)
        self.assertIn("script 2", problems[0])

    def test_check_scripts_are_javascript(self) -> None:
        # The scripts of the check declare the same names with const, let,
        # and class, and the second looks for a global of the first
        first, second = reprl.CHECK_SCRIPTS
        for name in ("const v0", "let v1", "class C2"):
            self.assertIn(name, first)
            self.assertIn(name, second)
        self.assertIn("globalThis.v3", first)
        self.assertIn("typeof v3", second)

    def test_cli(self) -> None:
        status, out, _ = self.run_cli(["check", "--", *self.command("fresh")])
        # The Python fake cannot run the JavaScript scripts: each fails
        self.assertEqual(status, 1)
        self.assertEqual(out, "")
        status, _, err = self.run_cli(["check", "--", *self.command("bad-helo")])
        self.assertEqual(status, 1)
        self.assertIn("HELO", err)
        status, _, _ = self.run_cli(["check"])
        self.assertEqual(status, 2)


if __name__ == "__main__":
    unittest.main()
