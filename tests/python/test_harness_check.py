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
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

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
            # V8 has no shell in the image, so the check compares no exit code
            ("v8 has no engine command", "v8", ["a.js", "b.js"], None),
        ]
        for name, engine, files, expected in cases:
            with self.subTest(case=name):
                self.assertEqual(targets[engine].command(engine, files), expected)


HARNESS_DIR = Path(__file__).resolve().parents[2] / "campaign" / "harness"


class DeferredStartTest(unittest.TestCase):
    """The harnesses start the AFL++ fork server after the common work."""

    def read(self, name: str) -> str:
        return (HARNESS_DIR / name).read_text()

    def test_the_helper_calls_the_deferred_start_only_with_afl_compilers(self) -> None:
        text = self.read("harness-common.h")
        guard = text.index("#ifdef __AFL_HAVE_MANUAL_CONTROL")
        self.assertLess(guard, text.index("__AFL_INIT()"))
        self.assertLess(text.index("__AFL_INIT()"), text.index("#else", guard))

    def test_the_start_comes_after_the_engine_start_and_before_the_test_file(self) -> None:
        for name, engine_start in (("jerry-status.c", "jerry_init("), ("mruby-status.c", "mrb_open(")):
            with self.subTest(harness=name):
                text = self.read(name)
                self.assertEqual(text.count("harness_start()"), 1)
                self.assertLess(text.index(engine_start), text.index("harness_start()"))
                self.assertLess(text.index("harness_start()"), text.index("read_file(argv[i]"))
                # Only the run of the last file starts the fork server, so the
                # common work (shims.js) runs before it
                self.assertRegex(text, r"if \(last\) \{\s*harness_start\(\);")

    def test_the_quickjs_harness_has_no_deferred_start(self) -> None:
        text = self.read("qjs-status.c")
        self.assertNotRegex(text, r"harness_start|__AFL_")


# The driver of V8NativesTest: the rewrite of v8-natives.h from stdin to stdout
NATIVES_DRIVER = r"""
#include <stdio.h>
#include <stdlib.h>
#include "v8-natives.h"
int main(void) {
  static char buf[1 << 16];
  size_t len = fread(buf, 1, sizeof(buf), stdin);
  len = gm_rewrite_natives(buf, len);
  fwrite(buf, 1, len, stdout);
  return 0;
}
"""


@unittest.skipUnless(shutil.which("cc"), "needs a C compiler")
class V8NativesTest(unittest.TestCase):
    """The V8 harness gives each exact `__v8native("Name")(` of the seed tool
    its intrinsic form `%Name(` back."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        driver = Path(cls.tmp.name) / "driver.c"
        driver.write_text(NATIVES_DRIVER)
        cls.program = Path(cls.tmp.name) / "rewrite"
        subprocess.run(["cc", "-I", str(HARNESS_DIR), "-o", str(cls.program), str(driver)], check=True)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def rewrite(self, text: bytes) -> bytes:
        return subprocess.run([str(self.program)], input=text, capture_output=True, check=True).stdout

    def test_exact_calls_get_their_intrinsic_form(self) -> None:
        cases = [
            (b'__v8native("OptimizeFunctionOnNextCall")(f);\n', b"%OptimizeFunctionOnNextCall(f);\n"),
            (
                b'__v8native("PrepareFunctionForOptimization")(f); __v8native("_A$1")();',
                b"%PrepareFunctionForOptimization(f); %_A$1();",
            ),
            (b'x = (__v8native("GetUndetectable")());', b"x = (%GetUndetectable());"),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(self.rewrite(text), expected)

    def test_other_uses_stay_as_they_are(self) -> None:
        for text in (
            b'o.__v8native("A")(1);',  # a property, not the shim
            b'my__v8native("A")(1);',  # another name
            b"__v8native(name)(f);",  # no string literal
            b'__v8native("A");',  # no call of the result
            b'__v8native("A") (f);',  # a space before the call
            b'__v8native("1A")(f);',  # not a name
            b'__v8native("A-B")(f);',  # not a name
            b'__v8native("")(f);',  # no name
            b'__v8native("A',  # the end of the text
            b'#__v8native("A")(f);',  # a private name
            '\u00e9__v8native("A")(f);'.encode(),  # a name with a letter that is not ASCII
        ):
            with self.subTest(text=text):
                self.assertEqual(self.rewrite(text), text)


class CliTest(unittest.TestCase):
    def test_usage(self) -> None:
        for argv in (["x"], ["x", "jerry-status", "jerry"], ["x", "lua", "lua-status", "lua"]):
            with self.subTest(argv=argv):
                self.assertEqual(run_cli(argv)[0], 2)

    @unittest.skipUnless(sys.platform.startswith("linux"), "the check makes a System V segment")
    def test_a_harness_without_reports_fails(self) -> None:
        # /bin/true writes no record, so every record check fails
        for target in ("jerry", "mruby", "qjs", "v8"):
            with self.subTest(target=target):
                status, out = run_cli(["x", target, "/bin/true", "/bin/true"])
                self.assertEqual(status, 1)
                self.assertIn("FAIL ok: record", out)


if __name__ == "__main__":
    unittest.main()
