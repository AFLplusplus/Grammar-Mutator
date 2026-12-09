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
"""Unit tests for grammar_mutator.coverage.profile and campaign/coverage/.

Run them with `make test-python`. The profile tests need clang with the
profile runtime, and llvm-profdata and llvm-cov in one folder: the folder in
COV_LLVM_BINDIR, or else the folder of the clang on PATH. They skip if one of
these is missing. With REQUIRE_COVERAGE_TEST=1 (the CI), they fail.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import NoReturn
from unittest import mock

from grammar_mutator.coverage import profile as p

ROOT = Path(__file__).resolve().parents[2]
COV_CLANG = ROOT / "campaign" / "coverage" / "cov-clang"
COV_CHECK = ROOT / "campaign" / "coverage" / "cov-check"


def run_cli(argv: list) -> tuple:
    """Run main() and return the status, stdout, and stderr."""
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            status = p.main(argv)
        except SystemExit as stop:
            status = stop.code
    return status, out.getvalue(), err.getvalue()


def llvm_bindir() -> Path | None:
    """Return the LLVM folder if it holds clang, llvm-profdata, and llvm-cov.

    The folder is COV_LLVM_BINDIR, or else the folder of the clang on PATH.
    """
    named = os.environ.get("COV_LLVM_BINDIR")
    if named:
        bindir = Path(named)
    else:
        clang = shutil.which("clang")
        if clang is None:
            return None
        bindir = Path(clang).resolve().parent
    tools = [bindir / "clang", bindir / "llvm-profdata", bindir / "llvm-cov"]
    if all(os.access(tool, os.X_OK) for tool in tools):
        return bindir
    return None


# A target with one function for each of the inputs a, b, and c. The input e
# exits with 1, the input k stops with SIGABRT, and the input h never stops.
# The input t writes the start of a raw profile into its profile file and
# exits without the profile runtime, as a run that stops while it writes.
TARGET = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static int on_a(void) { return 1; }
static int on_b(void) { return 2; }
static int on_c(void) { return 3; }
int main(int argc, char **argv) {
  FILE *f = fopen(argv[1], "rb");
  if (!f) return 2;
  int c = fgetc(f);
  fclose(f);
  if (c == 'a') return on_a() - 1;
  if (c == 'b') return on_b() - 2;
  if (c == 'c') return on_c() - 3;
  if (c == 'e') exit(1);
  if (c == 'k') abort();
  if (c == 'h') for (;;) sleep(1);
  if (c == 't') {
    const char *pattern = getenv("LLVM_PROFILE_FILE");
    const char *pid = strstr(pattern, "%p");
    char name[4096];
    snprintf(name, sizeof name, "%.*s%d%s", (int)(pid - pattern), pattern, (int)getpid(), pid + 2);
    static const unsigned char magic[16] = {0x81, 'r', 'f', 'o', 'r', 'p', 'l', 0xff};
    FILE *g = fopen(name, "wb");
    fwrite(magic, 1, sizeof magic, g);
    fclose(g);
    _exit(0);
  }
  return 0;
}
"""


class TotalsTest(unittest.TestCase):
    def test_parse_totals_reads_covered_and_count(self) -> None:
        # The shape of "llvm-cov export -summary-only"
        text = json.dumps(
            {
                "data": [
                    {
                        "files": [],
                        "totals": {
                            "branches": {"count": 8, "covered": 1, "notcovered": 7, "percent": 12.5},
                            "functions": {"count": 40, "covered": 10, "percent": 25.0},
                            "instantiations": {"count": 40, "covered": 10, "percent": 25.0},
                            "lines": {"count": 300, "covered": 30, "percent": 10.0},
                            "regions": {"count": 200, "covered": 50, "notcovered": 150, "percent": 25.0},
                        },
                    }
                ],
                "type": "llvm.coverage.json.export",
                "version": "2.0.1",
            }
        )
        self.assertEqual(
            p.parse_totals(text),
            {"lines": (30, 300), "regions": (50, 200), "functions": (10, 40)},
        )


class CorpusTest(unittest.TestCase):
    def test_corpus_files_skips_hidden_files_and_folders(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            queue = Path(tmp)
            (queue / ".state" / "auto_extras").mkdir(parents=True)
            (queue / ".cur_input").write_text("x")
            (queue / "sub").mkdir()
            (queue / "id:000001,orig:b").write_text("b")
            (queue / "id:000000,orig:a").write_text("a")
            self.assertEqual(
                [f.name for f in p.corpus_files(queue)],
                ["id:000000,orig:a", "id:000001,orig:b"],
            )

    def test_command_for_puts_the_file_in_place_of_the_marker(self) -> None:
        self.assertEqual(
            p.command_for(["/bin/jerry", "shims.js", "@@"], Path("/q/id:1")),
            ["/bin/jerry", "shims.js", "/q/id:1"],
        )
        self.assertEqual(p.command_for(["t", "--file=@@"], Path("x")), ["t", "--file=x"])

    def test_command_without_marker_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            status, _out, err = run_cli([tmp, str(Path(tmp) / "out.profdata"), "--", "/bin/true"])
        self.assertEqual(status, 2)
        self.assertIn("@@", err)

    def test_bad_inputs_are_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = str(Path(tmp) / "out.profdata")
            cmd = ["--", sys.executable, "@@"]
            cases = {
                "--jobs": [tmp, out, "--jobs", "0", *cmd],
                "--timeout-ms": [tmp, out, "--timeout-ms", "0", *cmd],
                "missing": [str(Path(tmp) / "missing"), out, *cmd],
            }
            for word, argv in cases.items():
                status, _out, err = run_cli(argv)
                self.assertEqual(status, 2, word)
                self.assertIn(word, err)


class ProfileTest(unittest.TestCase):
    def skip_or_fail(self, reason: str) -> NoReturn:
        """Skip the test. With REQUIRE_COVERAGE_TEST=1 (the CI), fail it."""
        if os.environ.get("REQUIRE_COVERAGE_TEST") == "1":
            self.fail(f"{reason}, and REQUIRE_COVERAGE_TEST=1")
        self.skipTest(reason)

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        bindir = llvm_bindir()
        if bindir is None:
            self.skip_or_fail("clang, llvm-profdata, or llvm-cov is missing")
        self.bindir = bindir
        self.profdata_tool = str(bindir / "llvm-profdata")
        self.cov_tool = str(bindir / "llvm-cov")
        source = self.tmp / "target.c"
        source.write_text(TARGET, encoding="utf-8")
        # Without the profile runtime, clang cannot link a coverage build. The
        # probe has the profile counters, but no coverage mapping.
        self.probe = self.tmp / "probe"
        probe = subprocess.run(
            [str(bindir / "clang"), "-fprofile-instr-generate", "-o", str(self.probe), str(source)],
            capture_output=True,
            check=False,
        )
        if probe.returncode != 0:
            self.skip_or_fail("clang has no profile runtime")
        self.target = self.tmp / "target"
        env = {**os.environ, "COV_LLVM_BINDIR": str(bindir)}
        subprocess.run([str(COV_CLANG), "-o", str(self.target), str(source)], env=env, check=True)

    def corpus(self, *inputs: str) -> Path:
        folder = self.tmp / "corpus"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        for i, data in enumerate(inputs):
            (folder / f"id:{i:06d}").write_text(data, encoding="utf-8")
        return folder

    def make_profile(self, corpus: Path, batch: int, timeout_ms: int = 10000, out: Path | None = None) -> tuple:
        out = out or self.tmp / "out.profdata"
        counts = p.make_profile(
            [str(self.target), "@@"],
            p.corpus_files(corpus),
            out,
            timeout_ms=timeout_ms,
            jobs=2,
            llvm_profdata=self.profdata_tool,
            batch=batch,
        )
        return counts, p.totals(str(self.target), out, self.cov_tool)

    def test_each_run_adds_its_coverage(self) -> None:
        # Batches of 2: the second batch merges into the profile of the first
        counts, totals = self.make_profile(self.corpus("a", "b", "c"), batch=2)
        self.assertEqual(counts["ok"], 3)
        self.assertEqual(totals["functions"], (4, 4))

    def test_coverage_follows_the_corpus(self) -> None:
        _counts, totals = self.make_profile(self.corpus("a"), batch=2)
        self.assertEqual(totals["functions"], (2, 4))

    def test_counts_exit_codes_and_signals(self) -> None:
        counts, totals = self.make_profile(self.corpus("a", "e", "k"), batch=10)
        self.assertEqual((counts["ok"], counts["exit"], counts["signal"], counts["timeout"]), (1, 1, 1, 0))
        # A run that exits with an error code still writes its profile
        self.assertEqual(totals["functions"], (2, 4))

    def test_time_limit_counts_as_timeout(self) -> None:
        counts, _totals = self.make_profile(self.corpus("a", "h"), batch=10, timeout_ms=500)
        self.assertEqual((counts["ok"], counts["timeout"], counts["signal"]), (1, 1, 0))

    def test_new_profile_replaces_the_old_one(self) -> None:
        self.make_profile(self.corpus("a", "b", "c"), batch=10)
        _counts, totals = self.make_profile(self.corpus("a"), batch=10)
        self.assertEqual(totals["functions"], (2, 4))

    def test_unreadable_profile_does_not_stop_the_run(self) -> None:
        # Batches of 1: the first batch has only the unreadable profile
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            counts, totals = self.make_profile(self.corpus("t", "a"), batch=1)
        self.assertEqual(totals["functions"], (2, 4))
        self.assertEqual(counts["unreadable"], 1)
        # The warning of llvm-profdata names the raw profile
        self.assertRegex(err.getvalue(), r"warning: .*0-\d+\.profraw")

    def test_profile_folder_can_hold_a_comma(self) -> None:
        folder = self.tmp / "a,b"
        folder.mkdir()
        _counts, totals = self.make_profile(self.corpus("a", "b"), batch=10, out=folder / "out.profdata")
        self.assertEqual(totals["functions"], (3, 4))

    def test_no_profile_is_an_error(self) -> None:
        # A signal and the time limit stop the runs before they write their
        # profiles. Each run leaves an empty file.
        with self.assertRaises(p.CoverageError):
            self.make_profile(self.corpus("k", "h"), batch=10, timeout_ms=300)

    def cov_check(self, *args: str) -> subprocess.CompletedProcess:
        """Run cov-check with llvm-profdata and llvm-cov of the folder of clang."""
        env = {**os.environ, "PATH": f"{self.bindir}{os.pathsep}{os.environ.get('PATH', '')}"}
        return subprocess.run([str(COV_CHECK), *args], env=env, capture_output=True, text=True, check=False)

    def test_cov_check_prints_the_totals_line(self) -> None:
        result = self.cov_check(str(self.target), str(self.corpus("a") / "id:000000"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"^TOTAL\s+\d+")

    def test_cov_check_fails_without_coverage_mapping(self) -> None:
        result = self.cov_check(str(self.probe), str(self.corpus("a") / "id:000000"))
        self.assertNotEqual(result.returncode, 0, result.stdout)

    def test_cli_finds_the_binary_on_the_path(self) -> None:
        # llvm-cov gets the path of the binary, not its name
        path = f"{self.tmp}{os.pathsep}{os.environ.get('PATH', '')}"
        argv = [str(self.corpus("a")), str(self.tmp / "path.profdata")]
        argv += ["--llvm-profdata", self.profdata_tool, "--llvm-cov", self.cov_tool, "--", "target", "@@"]
        with mock.patch.dict(os.environ, {"PATH": path}):
            status, stdout, err = run_cli(argv)
        self.assertEqual(status, 0, err)
        self.assertIn("functions: 2 of 4 (50.00%)", stdout.splitlines())

    def test_cli_prints_the_runs_and_the_totals(self) -> None:
        corpus = self.corpus("a", "b", "e")
        # The folder of the profile does not exist yet
        out = self.tmp / "new" / "cli.profdata"
        status, stdout, err = run_cli(
            [
                str(corpus),
                str(out),
                "--llvm-profdata",
                self.profdata_tool,
                "--llvm-cov",
                self.cov_tool,
                "--",
                str(self.target),
                "@@",
            ]
        )
        self.assertEqual(status, 0, err)
        self.assertTrue(out.is_file())
        lines = stdout.splitlines()
        self.assertEqual(lines[0], "runs: 3 (ok 2, exit 1, timeout 0, signal 0)")
        self.assertEqual(lines[1], "unreadable profiles: 0")
        self.assertIn("functions: 3 of 4 (75.00%)", lines)


if __name__ == "__main__":
    unittest.main()
