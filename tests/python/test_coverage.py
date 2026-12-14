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
"""Unit tests for grammar_mutator.coverage and campaign/coverage/.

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
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar, NoReturn
from unittest import mock

from grammar_mutator.coverage import profile as p
from grammar_mutator.coverage import proofs as pf
from grammar_mutator.coverage import reachable, replay
from grammar_mutator.coverage import report as r

ROOT = Path(__file__).resolve().parents[2]
COV_CLANG = ROOT / "campaign" / "coverage" / "cov-clang"
COV_CHECK = ROOT / "campaign" / "coverage" / "cov-check"
COV_TRAPS = ROOT / "campaign" / "coverage" / "cov-traps"


def run_cov_traps(proofs: Path, out: Path, *, python: str = sys.executable, cwd=None) -> subprocess.CompletedProcess:
    """Run cov-traps PROOFS OUT with PYTHON as the Python of the proof reader."""
    env = {**os.environ, "COV_CHECK_PYTHON": python}
    args = [str(COV_TRAPS), str(proofs), str(out)]
    return subprocess.run(args, env=env, capture_output=True, text=True, check=False, cwd=cwd)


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


# A target that takes another path for a long path of the test case
NAME_TARGET = r"""
#include <string.h>
static int on_long(void) { return 0; }
static int on_short(void) { return 0; }
int main(int argc, char **argv) { return strlen(argv[1]) > 64 ? on_long() : on_short(); }
"""

# A target that takes another path for each length of the test case path
LENGTH_TARGET = r"""
#include <string.h>
static int on_odd(void) { return 0; }
static int on_even(void) { return 0; }
int main(int argc, char **argv) { return strlen(argv[1]) % 2 ? on_odd() : on_even(); }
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

    def test_copy_folders_of_two_processes_differ_and_have_one_length(self) -> None:
        # A lock is for one open file, so two locks in one process act as
        # two processes
        with p.copy_folder() as first, p.copy_folder() as second:
            self.assertNotEqual(first, second)
            self.assertEqual(len(str(first)), len(str(second)))
            self.assertEqual(first.parent, p.COPY_ROOT)
            (first / "00000000").write_text("x", encoding="utf-8")
        self.assertFalse(first.exists())
        self.assertFalse(second.exists())

    def test_each_run_has_an_empty_working_folder_of_its_own(self) -> None:
        # Some test cases write and delete files in the current folder (for
        # example the mruby file tests). The target fails if its working
        # folder is not empty at the start, or if the file of another run is
        # there. No file goes to the working folder of the replay.
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            target = folder / "target.sh"
            target.write_text(
                '#!/bin/sh\n[ -z "$(ls -A)" ] || exit 2\n: > mark\nsleep 0.05\nrm mark\n',
                encoding="utf-8",
            )
            target.chmod(0o755)
            corpus = folder / "corpus"
            corpus.mkdir()
            files = []
            for i in range(12):
                files.append(corpus / f"id:{i:06d}")
                files[-1].write_text(str(i), encoding="utf-8")
            cwd = folder / "cwd"
            cwd.mkdir()
            old = Path.cwd()
            os.chdir(cwd)
            try:
                counts = p.make_profile(
                    [str(target), "@@"],
                    files,
                    folder / "out.profdata",
                    timeout_ms=5000,
                    jobs=4,
                    llvm_profdata="llvm-profdata",
                    required=False,
                )
            finally:
                os.chdir(old)
            self.assertEqual(counts["ok"], 12, counts)
            self.assertEqual(list(cwd.iterdir()), [])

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


class CompiledTargetTest(unittest.TestCase):
    """A test with the coverage build of TARGET in a temporary folder."""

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

    def compile_name_target(self, text: str = "", name: str = "name") -> Path:
        """Compile NAME_TARGET (or TEXT) with the coverage flags and return its path."""
        source = self.tmp / f"{name}.c"
        source.write_text(text or NAME_TARGET, encoding="utf-8")
        target = self.tmp / name
        env = {**os.environ, "COV_LLVM_BINDIR": str(self.bindir)}
        subprocess.run([str(COV_CLANG), "-o", str(target), str(source)], env=env, check=True)
        return target

    def corpus(self, *inputs: str) -> Path:
        folder = self.tmp / "corpus"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        for i, data in enumerate(inputs):
            (folder / f"id:{i:06d}").write_text(data, encoding="utf-8")
        return folder


class ProfileTest(CompiledTargetTest):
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

    def test_the_file_name_does_not_change_the_profile(self) -> None:
        # Each run reads a copy with a short path of one length, so the long
        # name of this test case does not reach the target
        target = self.compile_name_target()
        corpus = self.tmp / "long"
        corpus.mkdir()
        (corpus / ("id:000000,time:0,execs:0,orig:" + "s" * 40)).write_text("x", encoding="utf-8")
        out = self.tmp / "name.profdata"
        lost: list = []
        p.make_profile(
            [str(target), "@@"],
            p.corpus_files(corpus),
            out,
            timeout_ms=10000,
            jobs=1,
            llvm_profdata=self.profdata_tool,
            lost=lost,
        )
        coverage = r.export(str(target), out, self.cov_tool)
        covered = sorted(short(f.name) for f in coverage.functions.values() if f.count > 0)
        self.assertEqual(covered, ["main", "on_short"])

    def test_no_profile_is_allowed_if_not_required(self) -> None:
        out = self.tmp / "none.profdata"
        lost: list = []
        counts = p.make_profile(
            [str(self.target), "@@"],
            p.corpus_files(self.corpus("k", "h")),
            out,
            timeout_ms=300,
            jobs=2,
            llvm_profdata=self.profdata_tool,
            lost=lost,
            required=False,
        )
        self.assertEqual((counts["signal"], counts["timeout"]), (1, 1))
        self.assertEqual(sorted(result for _name, result in lost), ["signal", "timeout"])
        self.assertFalse(out.exists())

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


def summary_of(lines: tuple, regions: tuple, functions: tuple) -> dict:
    """Return a summary of llvm-cov export from (covered, count) pairs."""
    return {
        "lines": {"count": lines[1], "covered": lines[0], "percent": 0},
        "regions": {"count": regions[1], "covered": regions[0], "notcovered": regions[1] - regions[0], "percent": 0},
        "functions": {"count": functions[1], "covered": functions[0], "percent": 0},
        "instantiations": {"count": functions[1], "covered": functions[0], "percent": 0},
        "branches": {"count": 0, "covered": 0, "notcovered": 0, "percent": 0},
    }


def function_record(name: str, filenames: list, regions: list) -> dict:
    """Return a function of llvm-cov export.

    A region is [line start, column start, line end, column end, execution
    count, file ID, expanded file ID, kind]. The count of the function is the
    count of its first region.
    """
    return {
        "name": name,
        "count": regions[0][4],
        "filenames": filenames,
        "regions": regions,
        "branches": [],
        "mcdc_records": [],
    }


def export_text(functions: list, files: dict | None = None) -> str:
    """Return the text of llvm-cov export with FUNCTIONS and the file summaries FILES."""
    files = files or {}
    total = {kind: [0, 0] for kind in ("lines", "regions", "functions")}
    for summary in files.values():
        for kind, pair in total.items():
            pair[0] += summary[kind]["covered"]
            pair[1] += summary[kind]["count"]
    data = {
        "files": [{"filename": name, "summary": summary, "segments": []} for name, summary in files.items()],
        "functions": functions,
        "totals": summary_of(tuple(total["lines"]), tuple(total["regions"]), tuple(total["functions"])),
    }
    return json.dumps({"data": [data], "type": "llvm.coverage.json.export", "version": "2.0.1"})


def two_files(p_counts: tuple, q_counts: tuple) -> r.Coverage:
    """Return a coverage of the function p in /src/p.c and q in /src/q.c.

    Each function has two code regions. The counts give the execution count
    of each region.
    """
    functions = [
        function_record("p", ["/src/p.c"], [[1, 1, 5, 2, p_counts[0], 0, 0, 0], [2, 3, 2, 9, p_counts[1], 0, 0, 0]]),
        function_record("q", ["/src/q.c"], [[1, 1, 5, 2, q_counts[0], 0, 0, 0], [3, 3, 3, 9, q_counts[1], 0, 0, 0]]),
    ]

    def summary(counts: tuple) -> dict:
        covered = sum(1 for n in counts if n)
        return summary_of((covered * 2, 5), (covered, 2), (int(counts[0] > 0), 1))

    return r.parse_export(export_text(functions, {"/src/p.c": summary(p_counts), "/src/q.c": summary(q_counts)}))


class ExportTest(unittest.TestCase):
    def test_parse_export_reads_totals_and_files(self) -> None:
        coverage = two_files((3, 1), (0, 0))
        self.assertEqual(coverage.totals, {"lines": (4, 10), "regions": (2, 4), "functions": (1, 2)})
        self.assertEqual(coverage.files["/src/p.c"], {"lines": (4, 5), "regions": (2, 2), "functions": (1, 1)})
        self.assertEqual(coverage.files["/src/q.c"]["regions"], (0, 2))

    def test_instantiations_of_one_function_count_once(self) -> None:
        # A static inline function of a header in two translation units: two
        # records with other names, but one function for llvm-cov. Each
        # record covers another region.
        header = ["/src/h.h"]
        coverage = r.parse_export(
            export_text(
                [
                    function_record(
                        "a.c:f",
                        header,
                        [[10, 1, 14, 2, 5, 0, 0, 0], [11, 3, 11, 9, 5, 0, 0, 0], [12, 3, 12, 9, 0, 0, 0, 0]],
                    ),
                    function_record(
                        "b.c:f",
                        header,
                        [[10, 1, 14, 2, 2, 0, 0, 0], [11, 3, 11, 9, 0, 0, 0, 0], [12, 3, 12, 9, 2, 0, 0, 0]],
                    ),
                ]
            )
        )
        self.assertEqual(list(coverage.functions), [("/src/h.h", 10, 1)])
        function = coverage.functions[("/src/h.h", 10, 1)]
        self.assertEqual((function.name, function.count), ("a.c:f", 7))
        # The regions of the function as llvm-cov counts them: the best
        # record. The covered regions of the corpus: all records.
        self.assertEqual(function.regions, (2, 3))
        self.assertEqual(len(coverage.regions), 3)

    def test_each_expansion_of_a_macro_counts(self) -> None:
        # A macro of m.h, expanded two times in g. The code region of the
        # macro has the same place in both expansions.
        files = ["/src/f.c", "/src/m.h", "/src/m.h"]
        regions = [
            [1, 1, 9, 2, 1, 0, 0, 0],
            [3, 5, 3, 20, 1, 0, 1, 1],
            [5, 5, 5, 20, 1, 0, 2, 1],
            [7, 1, 7, 30, 1, 1, 0, 0],
            [7, 1, 7, 30, 1, 2, 0, 0],
        ]
        coverage = r.parse_export(export_text([function_record("f.c:g", files, regions)]))
        self.assertEqual(list(coverage.functions), [("/src/f.c", 1, 1)])
        self.assertEqual(coverage.functions[("/src/f.c", 1, 1)].regions, (3, 3))
        self.assertEqual(len(coverage.regions), 3)


class DiffTest(unittest.TestCase):
    def test_diff_counts_what_each_corpus_adds(self) -> None:
        a = two_files((1, 1), (0, 0))
        b = two_files((1, 0), (1, 1))
        diff = r.diff(a, b)
        self.assertEqual(diff["regions"], {"both": 1, "only_a": 1, "only_b": 2})
        self.assertEqual(diff["functions"], {"both": 1, "only_a": 0, "only_b": 1})
        self.assertEqual(
            diff["files"],
            [{"file": "/src/p.c", "only_a": 1, "only_b": 0}, {"file": "/src/q.c", "only_a": 0, "only_b": 2}],
        )
        self.assertEqual(diff["functions_only_a"], [])
        self.assertEqual(diff["functions_only_b"], [{"name": "q", "file": "/src/q.c", "line": 1}])

    def test_diff_of_the_included_files(self) -> None:
        a = two_files((1, 1), (0, 0))
        b = two_files((1, 0), (1, 1))
        diff = r.diff(a, b, r.Exclusion.of(["/src/q.c"]))
        self.assertEqual(diff["regions"], {"both": 1, "only_a": 1, "only_b": 0})
        self.assertEqual(diff["functions"], {"both": 1, "only_a": 0, "only_b": 0})
        self.assertEqual([row["file"] for row in diff["files"]], ["/src/p.c"])


def folder_coverage(counts: dict) -> r.Coverage:
    """Return a coverage of three V8 files, relative to the build folder: a
    function in src/compiler, in src/compiler/turboshaft, and in src/wasm.
    COUNTS gives the execution counts of the two regions of each function."""
    paths = {
        "compiler": "../../src/compiler/a.cc",
        "turboshaft": "../../src/compiler/turboshaft/b.cc",
        "wasm": "../../src/wasm/c.cc",
    }
    functions = [
        function_record(key, [path], [[1, 1, 5, 2, counts[key][0], 0, 0, 0], [2, 3, 2, 9, counts[key][1], 0, 0, 0]])
        for key, path in paths.items()
    ]
    files = {}
    for key, path in paths.items():
        covered = sum(1 for n in counts[key] if n)
        files[path] = summary_of((covered, 4), (covered, 2), (int(counts[key][0] > 0), 1))
    return r.parse_export(export_text(functions, files))


class FolderTest(unittest.TestCase):
    def test_folder_of_drops_the_build_prefix_and_cuts_the_depth(self) -> None:
        self.assertEqual(r.folder_of("../../src/compiler/turboshaft/a.cc", 3), "src/compiler/turboshaft")
        self.assertEqual(r.folder_of("../../src/compiler/a.cc", 3), "src/compiler")
        self.assertEqual(r.folder_of("../../src/compiler/turboshaft/a.cc", 2), "src/compiler")
        self.assertEqual(r.folder_of("/src/p.c", 2), "src")
        self.assertEqual(r.folder_of("a.cc", 2), ".")
        # Only the leading parts go away: a ".." in the path goes up one folder
        self.assertEqual(r.folder_of("../../src/compiler/../objects/a.h", 3), "src/objects")
        self.assertEqual(r.folder_of("./src/./ic/a.cc", 3), "src/ic")

    def test_folder_rows_give_the_regions_of_each_corpus_in_each_folder(self) -> None:
        a = folder_coverage({"compiler": (1, 1), "turboshaft": (0, 0), "wasm": (1, 0)})
        b = folder_coverage({"compiler": (1, 0), "turboshaft": (1, 1), "wasm": (0, 0)})
        row = dict.fromkeys(("regions", "covered_a", "covered_b", "only_a", "only_b", "functions_a", "functions_b"))
        self.assertEqual(
            r.folder_rows(a, b, 3),
            [
                {**row, "folder": "src/compiler", "regions": 2, "covered_a": 2, "covered_b": 1, "only_a": 1,
                 "only_b": 0, "functions_a": 1, "functions_b": 1},
                {**row, "folder": "src/compiler/turboshaft", "regions": 2, "covered_a": 0, "covered_b": 2,
                 "only_a": 0, "only_b": 2, "functions_a": 0, "functions_b": 1},
                {**row, "folder": "src/wasm", "regions": 2, "covered_a": 1, "covered_b": 0, "only_a": 1,
                 "only_b": 0, "functions_a": 1, "functions_b": 0},
            ],
        )  # fmt: skip
        # At depth 2, src/compiler/turboshaft is a part of src/compiler
        rows = r.folder_rows(a, b, 2)
        self.assertEqual([row["folder"] for row in rows], ["src/compiler", "src/wasm"])
        self.assertEqual((rows[0]["regions"], rows[0]["only_a"], rows[0]["only_b"]), (4, 1, 2))

    def test_folder_table_puts_the_largest_gap_of_b_first(self) -> None:
        a = folder_coverage({"compiler": (1, 1), "turboshaft": (0, 0), "wasm": (1, 0)})
        b = folder_coverage({"compiler": (1, 0), "turboshaft": (1, 1), "wasm": (0, 0)})
        report = r.diff_report(a, b, ("ours", "fuzzilli"), r.ALL, depth=3)
        text = r.format_diff(report)
        self.assertIn("## Regions by folder", text)
        table = text[text.index("## Regions by folder") :]
        self.assertLess(table.index("src/compiler/turboshaft"), table.index("src/wasm"))
        # Without a depth, the report has no folder table
        self.assertNotIn("folders", r.diff_report(a, b, ("ours", "fuzzilli"), r.ALL))


class ExcludeTest(unittest.TestCase):
    def test_read_exclude_keeps_the_paths_and_the_functions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "exclude.txt"
            path.write_text(
                "# The shell\n/src/q.c\n\n  # The library\n  /src/lib/  \n# One function\n/src/p.c   f\n",
                encoding="utf-8",
            )
            exclusion = r.read_exclude(path)
        self.assertEqual(exclusion.entries, ("/src/q.c", "/src/lib/", "/src/p.c f"))
        self.assertEqual(exclusion.paths, ("/src/q.c", "/src/lib/"))
        self.assertEqual(exclusion.functions, frozenset({("/src/p.c", "f")}))

    def test_a_path_is_a_prefix(self) -> None:
        exclusion = r.Exclusion.of(["/src/lib/", "/src/q.c"])
        self.assertFalse(exclusion.keeps_file("/src/lib/x.c"))
        self.assertFalse(exclusion.keeps_file("/src/q.c"))
        self.assertTrue(exclusion.keeps_file("/src/libx.c"))
        self.assertTrue(exclusion.keeps_file("/src/p.c"))

    def test_a_function_entry_matches_the_name_without_the_file_prefix(self) -> None:
        # llvm-cov names a static function "<file>:<name>"
        self.assertEqual(r.plain_name("main-desktop.c:main_init_debugger"), "main_init_debugger")
        self.assertEqual(r.plain_name("jerry_module_link"), "jerry_module_link")

    def test_unused_entries_match_nothing(self) -> None:
        # An entry that matches nothing is a mistake in the list, or the list
        # is for another build
        coverage = two_files((1, 1), (0, 0))
        exclusion = r.Exclusion.of(["/src/q.c", "/src/lib/", "/src/", "/src/p.c p", "/src/p.c nothing"])
        self.assertEqual(r.unused_entries(exclusion, coverage), ["/src/lib/", "/src/p.c nothing"])

    def test_covered_excluded_gives_one_message_for_each_function(self) -> None:
        corpus = two_files((1, 1), (0, 0))
        seeds = two_files((1, 0), (0, 0))
        exclusion = r.Exclusion.of(["/src/p.c p"])
        self.assertEqual(r.covered_excluded(exclusion, corpus, seeds), [("/src/p.c", "p", 2)])

    def test_covered_excluded_names_a_file_without_function_records(self) -> None:
        coverage = r.Coverage({}, {"/src/x.c": {"regions": (2, 3)}, "/src/y.c": {"regions": (0, 3)}}, {}, frozenset())
        exclusion = r.Exclusion.of(["/src/"])
        self.assertEqual(r.covered_excluded(exclusion, coverage), [("/src/x.c", None, 2)])

    def test_a_function_entry_leaves_out_the_function(self) -> None:
        corpus = two_files((1, 1), (1, 0))
        # The lines of each function, from llvm-cov report -show-functions
        corpus.function_lines = {("/src/p.c", "p"): (3, 4), ("/src/q.c", "q"): (2, 5)}
        seeds = two_files((1, 0), (0, 0))
        seeds.function_lines = {("/src/p.c", "p"): (2, 4), ("/src/q.c", "q"): (0, 5)}
        stages = [r.Stage("havoc", r.Runs(1, {"ok": 1}, []), corpus)]
        report = r.build_report(["t", "@@"], 1000, corpus, stages, seeds, None, r.Exclusion.of(["/src/p.c p"]))
        included = report["scopes"]["included"]
        self.assertEqual(
            included["totals"]["corpus"],
            {
                "lines": {"covered": 3, "count": 6},
                "regions": {"covered": 1, "count": 2},
                "functions": {"covered": 1, "count": 1},
            },
        )
        self.assertEqual(included["above_seeds"], {"regions": 1, "functions": 1})
        self.assertEqual(included["stages"][0]["regions"], 1)
        self.assertEqual([f["excluded"] for f in report["files"]], [False, False])
        self.assertEqual([(f["name"], f["excluded"]) for f in report["functions"]], [("p", True), ("q", False)])
        self.assertEqual(report["exclude"], ["/src/p.c p"])

    def test_function_lines_without_the_report_are_an_error(self) -> None:
        corpus = two_files((1, 1), (1, 0))
        with self.assertRaises(r.CoverageError):
            r.build_report(["t", "@@"], 1000, corpus, [], None, None, r.Exclusion.of(["/src/p.c p"]))

    def test_parse_function_lines_reads_llvm_cov_report(self) -> None:
        text = (
            "File '/src/p.c':\n"
            "Name        Regions    Miss   Cover     Lines    Miss   Cover  Branches    Miss   Cover\n"
            "---------------------------------------------------------------------------------------\n"
            "p                 6       1  83.33%         7       3  57.14%         4       2  50.00%\n"
            "p.c:helper        1       0 100.00%         2       0 100.00%         0       0   0.00%\n"
            "p.c:helper        1       1   0.00%         2       2   0.00%         0       0   0.00%\n"
            "---------------------------------------------------------------------------------------\n"
            "TOTAL             8       2  75.00%        11       5  54.55%         4       2  50.00%\n"
            "\n"
            "File '/src/q.c':\n"
            "Name        Regions    Miss   Cover     Lines    Miss   Cover  Branches    Miss   Cover\n"
            "---------------------------------------------------------------------------------------\n"
            "q                 2       2   0.00%         5       5   0.00%         0       0   0.00%\n"
        )
        # Two instantiations of one function: the best one, as llvm-cov counts it
        self.assertEqual(
            r.parse_function_lines(text),
            {("/src/p.c", "p"): (4, 7), ("/src/p.c", "helper"): (2, 2), ("/src/q.c", "q"): (0, 5)},
        )

    def test_scopes_give_the_totals_of_all_and_of_the_included_files(self) -> None:
        corpus = two_files((1, 1), (1, 0))
        seeds = two_files((1, 0), (0, 0))
        stages = [r.Stage("seed", r.Runs(1, {"ok": 1}, []), seeds), r.Stage("havoc", r.Runs(1, {"ok": 1}, []), corpus)]
        report = r.build_report(["t", "@@"], 1000, corpus, stages, seeds, None, r.Exclusion.of(["/src/q.c"]))
        everything = report["scopes"]["all"]
        included = report["scopes"]["included"]
        self.assertEqual(everything["totals"]["corpus"]["regions"], {"covered": 3, "count": 4})
        self.assertEqual(included["totals"]["corpus"]["regions"], {"covered": 2, "count": 2})
        self.assertEqual(everything["above_seeds"], {"regions": 2, "functions": 1})
        self.assertEqual(included["above_seeds"], {"regions": 1, "functions": 0})
        self.assertEqual(report["exclude"], ["/src/q.c"])
        self.assertEqual([f["excluded"] for f in report["files"]], [False, True])


class StageTest(unittest.TestCase):
    def test_group_by_stage_puts_the_seeds_first(self) -> None:
        names = [
            "id:000000,time:0,execs:0,orig:a.rb",
            "id:000001,src:000000,time:5,execs:9,op:havoc,rep:2",
            "id:000002,src:000000,time:6,execs:12,op:gm-rules,+cov",
            "id:000003,src:000001,time:7,execs:20,op:gm-rules",
            "seed.js",
        ]
        groups = r.group_by_stage([Path("/q") / name for name in names])
        self.assertEqual(list(groups), ["seed", "gm-rules", "havoc", "other"])
        self.assertEqual([path.name for path in groups["gm-rules"]], names[2:4])

    def test_unique_regions_and_regions_above_the_seeds(self) -> None:
        seeds = two_files((1, 0), (0, 0))
        rules = two_files((1, 1), (0, 0))
        havoc = two_files((1, 0), (1, 0))
        stages = [
            r.Stage("seed", r.Runs(1, {"ok": 1}, []), seeds),
            r.Stage("gm-rules", r.Runs(2, {"ok": 2}, []), rules),
            r.Stage("havoc", r.Runs(3, {"ok": 2, "timeout": 1}, [("id:9", "timeout")]), havoc),
            r.Stage("gm-splice", r.Runs(1, {"signal": 1}, [("id:8", "signal")]), None),
        ]
        corpus = two_files((1, 1), (1, 0))
        report = r.build_report(["t", "@@"], 1000, corpus, stages, seeds, None, r.ALL)
        rows = {row["stage"]: row for row in report["scopes"]["all"]["stages"]}
        self.assertEqual(rows["seed"]["unique_regions"], 0)
        self.assertEqual((rows["gm-rules"]["unique_regions"], rows["gm-rules"]["above_seeds"]), (1, 1))
        self.assertEqual((rows["havoc"]["unique_regions"], rows["havoc"]["above_seeds"]), (1, 1))
        self.assertEqual((rows["havoc"]["entries"], rows["havoc"]["lost"]), (3, 1))
        self.assertEqual((rows["gm-splice"]["regions"], rows["gm-splice"]["functions"]), (0, 0))
        self.assertEqual(report["corpus"]["files"], 7)
        self.assertEqual(report["corpus"]["runs"], {"ok": 5, "exit": 0, "timeout": 1, "signal": 1})
        self.assertEqual(
            report["corpus"]["lost"], [{"file": "id:8", "result": "signal"}, {"file": "id:9", "result": "timeout"}]
        )


class MarkdownTest(unittest.TestCase):
    def test_ptrim_is_the_trim_of_the_custom_mutator(self) -> None:
        # AFL++ labels the outputs of a custom trim "ptrim", also in a
        # custom-only run
        corpus = two_files((1, 1), (1, 0))
        stages = [r.Stage("ptrim", r.Runs(1, {"ok": 1}, []), corpus)]
        text = r.format_report(r.build_report(["t", "@@"], 1000, corpus, stages, None, None, r.ALL))
        self.assertIn("| `ptrim` (trim of the custom mutator) |", text)


class SummaryTest(unittest.TestCase):
    def test_summary_has_a_row_for_each_report(self) -> None:
        corpus = two_files((1, 1), (1, 0))
        seeds = two_files((1, 0), (0, 0))
        stages = [r.Stage("havoc", r.Runs(4, {"ok": 4}, []), corpus)]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name, report in (
                (
                    "ruby-custom",
                    r.build_report(["t", "@@"], 1000, corpus, stages, seeds, None, r.Exclusion.of(["/src/q.c"])),
                ),
                (
                    "seeds-ruby",
                    r.build_report(["t", "@@"], 1000, seeds, stages, None, None, r.Exclusion.of(["/src/q.c"])),
                ),
            ):
                (folder / name).mkdir()
                (folder / name / "coverage.json").write_text(json.dumps(report), encoding="utf-8")
            (folder / "other").mkdir()
            lines = r.summary(folder).splitlines()
        rows = [line for line in lines if line.startswith(("| ruby-custom", "| seeds-ruby"))]
        self.assertEqual(len(rows), 2, lines)
        cells = [cell.strip() for cell in rows[0].strip("|").split("|")]
        # Run, test cases, lost, regions of all files, regions of the included
        # files, and the regions and functions above the seeds (included files)
        self.assertEqual(cells[:7], ["ruby-custom", "4", "0", "3 of 4 (75.00%)", "2 of 2 (100.00%)", "1", "0"])
        self.assertIn("n/a", rows[1])


class ReplayTest(CompiledTargetTest):
    QUEUE: ClassVar[dict] = {
        "id:000000,time:0,execs:0,orig:s1": "a",
        "id:000001,src:000000,time:1,execs:5,op:gm-rules,+cov": "b",
        "id:000002,src:000000,time:2,execs:9,op:havoc,rep:2": "c",
        "id:000003,src:000001,time:3,execs:12,op:gm-rules": "a",
        "id:000004,src:000001,time:4,execs:20,op:gm-splice": "k",
    }

    def queue(self) -> Path:
        folder = self.tmp / "queue"
        folder.mkdir()
        for name, data in self.QUEUE.items():
            (folder / name).write_text(data, encoding="utf-8")
        (folder / ".state").mkdir()
        return folder

    def seeds(self) -> Path:
        folder = self.tmp / "seeds"
        folder.mkdir()
        (folder / "s1").write_text("a", encoding="utf-8")
        return folder

    def run_replay(self, *args: str) -> tuple:
        out = self.tmp / "out"
        status, stdout, err = run_replay_cli(
            [
                "run",
                str(self.queue()),
                str(out),
                *args,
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
        report = json.loads((out / "coverage.json").read_text(encoding="utf-8"))
        return report, out, stdout

    def test_replay_report(self) -> None:
        # One replay of the queue gives all the checks of the report
        report, out, stdout = self.run_replay("--seeds", str(self.seeds()))
        with self.subTest(case="stages of the queue"):
            scope = report["scopes"]["all"]
            self.assertEqual(scope["totals"]["corpus"]["functions"], {"covered": 4, "count": 4})
            self.assertEqual(scope["totals"]["seeds"]["functions"], {"covered": 2, "count": 4})
            self.assertEqual(scope["above_seeds"]["functions"], 2)
            self.assertEqual(sorted(short(f["name"]) for f in scope["diff"]["functions_only_a"]), ["on_b", "on_c"])
            # The queue holds the seeds, so it covers all that the seeds cover
            self.assertEqual(scope["diff"]["regions"]["only_b"], 0)
            rows = scope["stages"]
            self.assertEqual([row["stage"] for row in rows], ["seed", "gm-rules", "gm-splice", "havoc"])
            self.assertEqual([row["entries"] for row in rows], [1, 2, 1, 1])
            by_stage = {row["stage"]: row for row in rows}
            # gm-rules also runs "a", so no region is only in the seed stage
            self.assertEqual(by_stage["seed"]["unique_regions"], 0)
            self.assertGreater(by_stage["gm-rules"]["unique_regions"], 0)
            self.assertGreater(by_stage["havoc"]["unique_regions"], 0)
            self.assertEqual(by_stage["seed"]["above_seeds"], 0)
            self.assertEqual((by_stage["gm-splice"]["regions"], by_stage["gm-splice"]["lost"]), (0, 1))
            # The profile of the queue is the merge of the stage profiles
            diff = scope["diff"]["regions"]
            self.assertEqual(scope["totals"]["corpus"]["regions"]["covered"], diff["both"] + diff["only_a"])
        with self.subTest(case="lost runs"):
            self.assertEqual(
                report["corpus"]["lost"],
                [{"file": "id:000004,src:000001,time:4,execs:20,op:gm-splice", "result": "signal"}],
            )
            self.assertEqual(report["corpus"]["runs"], {"ok": 4, "exit": 0, "timeout": 0, "signal": 1})
            self.assertEqual(
                report["seeds"],
                {"files": 1, "runs": {"ok": 1, "exit": 0, "timeout": 0, "signal": 0}, "lost": [], "unreadable": 0},
            )
        with self.subTest(case="stable fields"):
            self.assertEqual((report["format"], report["version"]), ("grammar-mutator-coverage", 1))
            self.assertEqual(
                sorted(report),
                [
                    "command",
                    "corpus",
                    "exclude",
                    "files",
                    "format",
                    "functions",
                    "scopes",
                    "seeds",
                    "timeout_ms",
                    "version",
                ],
            )
            self.assertEqual(report["command"], [str(self.target), "@@"])
            self.assertEqual(sorted(report["scopes"]), ["all", "included"])
            self.assertEqual(sorted(report["scopes"]["all"]), ["above_seeds", "diff", "stages", "totals"])
            self.assertEqual(
                sorted(report["scopes"]["all"]["stages"][0]),
                ["above_seeds", "entries", "functions", "lost", "regions", "stage", "unique_regions"],
            )
            self.assertEqual(sorted(report["files"][0]), ["excluded", "file", "functions", "lines", "regions"])
            self.assertEqual(sorted(report["functions"][0]), ["count", "excluded", "file", "line", "name", "regions"])
            # In the order of the source
            self.assertEqual([short(f["name"]) for f in report["functions"]], ["on_a", "on_b", "on_c", "main"])
            for name in ("corpus.profdata", "seeds.profdata", "coverage.md"):
                self.assertTrue((out / name).is_file(), name)
            self.assertEqual([p.name for p in out.iterdir() if p.name.startswith(".")], [])
            self.assertIn("## Stages", (out / "coverage.md").read_text(encoding="utf-8"))
            self.assertIn("regions", stdout)

    def test_replay_counts_the_unreadable_profiles(self) -> None:
        # The input t writes a raw profile that llvm-profdata cannot read
        queue = self.tmp / "unreadable"
        queue.mkdir()
        (queue / "id:000000,time:0,execs:0,orig:a").write_text("a", encoding="utf-8")
        (queue / "id:000001,src:000000,time:1,execs:2,op:havoc,rep:2").write_text("t", encoding="utf-8")
        status, _stdout, err = run_replay_cli(
            [
                "run",
                str(queue),
                str(self.tmp / "out"),
                "--seeds",
                str(self.seeds()),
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
        report = json.loads((self.tmp / "out" / "coverage.json").read_text(encoding="utf-8"))
        self.assertEqual(report["corpus"]["unreadable"], 1)
        self.assertEqual(report["seeds"]["unreadable"], 0)
        self.assertIn("unreadable", (self.tmp / "out" / "coverage.md").read_text(encoding="utf-8"))

    def test_bad_inputs_are_errors(self) -> None:
        out = str(self.tmp / "out")
        cmd = ["--", str(self.target), "@@"]
        queue = str(self.queue())
        cases = {
            "--jobs": ["run", queue, out, "--jobs", "0", *cmd],
            "--timeout-ms": ["run", queue, out, "--timeout-ms", "0", *cmd],
            "missing": ["run", str(self.tmp / "missing"), out, *cmd],
            "no-seeds": ["run", queue, out, "--seeds", str(self.tmp / "no-seeds"), *cmd],
            "no-profile": ["run", queue, out, "--seeds-profile", str(self.tmp / "no-profile"), *cmd],
        }
        for word, argv in cases.items():
            status, _out, err = run_replay_cli(argv)
            self.assertEqual(status, 2, word)
            self.assertIn(word, err)

    def test_seeds_profile_and_exclude_list(self) -> None:
        seeds_out = self.tmp / "seeds-out"
        status, _stdout, err = run_replay_cli(
            [
                "run",
                str(self.seeds()),
                str(seeds_out),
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
        exclude = self.tmp / "exclude.txt"
        exclude.write_text(f"# The whole target\n{self.tmp}/\n", encoding="utf-8")
        report, _out, _stdout = self.run_replay(
            "--seeds-profile", str(seeds_out / "corpus.profdata"), "--exclude", str(exclude)
        )
        self.assertIsNone(report["seeds"])
        self.assertEqual(report["scopes"]["all"]["above_seeds"]["functions"], 2)
        self.assertEqual(report["scopes"]["included"]["totals"]["corpus"]["functions"], {"covered": 0, "count": 0})
        self.assertEqual(report["scopes"]["included"]["above_seeds"], {"regions": 0, "functions": 0})

    def test_exclude_one_function(self) -> None:
        # on_c is one line of target.c. llvm-cov names it target.c:on_c.
        exclude = self.tmp / "exclude.txt"
        exclude.write_text(f"# One function\n{self.tmp / 'target.c'} on_c\n", encoding="utf-8")
        report, _out, _stdout = self.run_replay("--seeds", str(self.seeds()), "--exclude", str(exclude))
        everything = report["scopes"]["all"]["totals"]["corpus"]
        included = report["scopes"]["included"]["totals"]["corpus"]
        self.assertEqual(included["functions"], {"covered": 3, "count": 3})
        self.assertEqual(included["lines"]["count"], everything["lines"]["count"] - 1)
        self.assertEqual(report["scopes"]["included"]["above_seeds"]["functions"], 1)
        self.assertEqual([short(f["name"]) for f in report["functions"] if f["excluded"]], ["on_c"])

    def strict_replay(self, entries: str, *args: str) -> tuple:
        """Replay the queue with an exclude list and return the status and stderr."""
        exclude = self.tmp / "exclude.txt"
        exclude.write_text(entries, encoding="utf-8")
        argv = ["run", str(self.queue()), str(self.tmp / "out"), "--exclude", str(exclude), *args]
        argv += ["--llvm-profdata", self.profdata_tool, "--llvm-cov", self.cov_tool, "--", str(self.target), "@@"]
        status, _stdout, err = run_replay_cli(argv)
        return status, err

    def test_strict_replay_fails_when_excluded_code_is_covered(self) -> None:
        target = self.tmp / "target.c"
        # on_a runs for the seed, and the folder holds target.c
        status, err = self.strict_replay(f"{target} on_a\n{self.tmp}/\n", "--exclude-strict")
        self.assertEqual(status, 3)
        self.assertRegex(err, rf"excluded code is covered: {target} on_a \(\d+ regions\)")
        self.assertRegex(err, rf"excluded code is covered: {target} main \(\d+ regions\)")
        # The reports are still there
        self.assertTrue((self.tmp / "out" / "coverage.json").is_file())

    def test_strict_replay_fails_when_the_seeds_cover_excluded_code(self) -> None:
        # No test case of the queue runs on_a without the seed "a", so use a queue of the input b
        queue = self.tmp / "queue-b"
        queue.mkdir()
        (queue / "id:000000,time:0,execs:0,orig:s1").write_text("b", encoding="utf-8")
        exclude = self.tmp / "exclude.txt"
        exclude.write_text(f"{self.tmp / 'target.c'} on_a\n", encoding="utf-8")
        status, _stdout, err = run_replay_cli(
            [
                *["run", str(queue), str(self.tmp / "out"), "--exclude", str(exclude), "--exclude-strict"],
                *["--seeds", str(self.seeds()), "--llvm-profdata", self.profdata_tool, "--llvm-cov", self.cov_tool],
                *["--", str(self.target), "@@"],
            ]
        )
        self.assertEqual(status, 3)
        self.assertIn("excluded code is covered:", err)
        self.assertIn("on_a", err)

    def test_strict_replay_fails_for_an_unused_entry(self) -> None:
        target = self.tmp / "target.c"
        status, err = self.strict_replay(f"{target} no_such_function\n", "--exclude-strict")
        self.assertEqual(status, 3)
        self.assertIn("matches no file or function", err)
        self.assertIn("no_such_function", err)

    def test_replay_without_strict_does_not_change(self) -> None:
        target = self.tmp / "target.c"
        status, err = self.strict_replay(f"{target} on_a\n{target} no_such_function\n")
        self.assertEqual(status, 0, err)
        self.assertIn("warning: the exclude entry", err)
        self.assertNotIn("excluded code is covered", err)

    def test_exclude_strict_needs_an_exclude_list(self) -> None:
        status, _stdout, err = run_replay_cli(["run", str(self.queue()), str(self.tmp / "out"), "--exclude-strict"])
        self.assertEqual(status, 2)
        self.assertIn("--exclude-strict", err)

    def test_the_temporary_folder_does_not_change_the_coverage(self) -> None:
        # The copies have one path on each machine, so TMPDIR (one character
        # longer here) does not change the path length
        target = self.compile_name_target(LENGTH_TARGET, "length")
        corpus = self.corpus("x", "y")
        regions = []
        for name in ("a", "bb"):
            tmpdir = self.tmp / name
            tmpdir.mkdir()
            out = self.tmp / f"out-{name}"
            with mock.patch.dict(os.environ, {"TMPDIR": str(tmpdir)}), mock.patch.object(tempfile, "tempdir", None):
                status, _stdout, err = run_replay_cli(
                    [
                        "run",
                        str(corpus),
                        str(out),
                        "--llvm-profdata",
                        self.profdata_tool,
                        "--llvm-cov",
                        self.cov_tool,
                        "--",
                        str(target),
                        "@@",
                    ]
                )
            self.assertEqual(status, 0, err)
            regions.append(r.export(str(target), out / "corpus.profdata", self.cov_tool).regions)
        self.assertEqual(regions[0], regions[1])

    def test_diff_cli_compares_two_profiles(self) -> None:
        profiles = []
        for name, inputs in (("one", ("a",)), ("two", ("a", "b"))):
            out = self.tmp / f"{name}.profdata"
            p.make_profile(
                [str(self.target), "@@"],
                p.corpus_files(self.corpus(*inputs)),
                out,
                timeout_ms=10000,
                jobs=2,
                llvm_profdata=self.profdata_tool,
            )
            profiles.append(str(out))
        json_out = self.tmp / "diff.json"
        status, stdout, err = run_replay_cli(
            ["diff", str(self.target), *profiles, "--llvm-cov", self.cov_tool, "--json", str(json_out)]
        )
        self.assertEqual(status, 0, err)
        data = json.loads(json_out.read_text(encoding="utf-8"))
        diff = data["scopes"]["all"]
        self.assertEqual(diff["functions"], {"both": 2, "only_a": 0, "only_b": 1})
        self.assertEqual([short(f["name"]) for f in diff["functions_only_b"]], ["on_b"])
        self.assertIn("on_b", stdout)
        # --by-folder adds the table by folder
        status, stdout, err = run_replay_cli(
            ["diff", str(self.target), *profiles, "--llvm-cov", self.cov_tool, "--json", str(json_out),
             "--by-folder", "1"]
        )  # fmt: skip
        self.assertEqual(status, 0, err)
        self.assertTrue(json.loads(json_out.read_text(encoding="utf-8"))["folders"])
        self.assertIn("## Regions by folder", stdout)
        status, _, err = run_replay_cli(["diff", str(self.target), *profiles, "--by-folder", "0"])
        self.assertNotEqual(status, 0)
        self.assertIn("--by-folder must be 1 or more", err)


# A header with a dead macro (CHECK: the body is "if (false)") and a live
# macro (LIVE). The proof "macro CHECK check.h 5-8" names the lines of the
# "if (false)" statement.
CHECK_HEADER = """#include <stdbool.h>
#define CHECK(x) \\
  do             \\
  {              \\
    if (false)   \\
    {            \\
      (void)(x); \\
    }            \\
  } while (0)
#define LIVE(x) \\
  do            \\
  {             \\
    if (x)      \\
    {           \\
      (void)0;  \\
    }           \\
  } while (0)
"""

# The proof file of the fixtures: one line of each kind
PROOFS = """# The proofs of the fixture target

# The feature is off in the build: feature.c holds no code
option -DNO_FEATURE=1 feature.c

# The asserts are off: the body of CHECK is "if (false)"
macro CHECK check.h 5-8

# Only a run-time switch calls it
trap real_fn
"""


def blank_lines(text: str, first: int, last: int) -> str:
    """Return TEXT with the lines FIRST to LAST (from 1) changed to a lone backslash."""
    lines = text.split("\n")
    for index in range(first - 1, last):
        lines[index] = "\\"
    return "\n".join(lines)


def region(line: int, end: int | None = None, kind: int = 0) -> list:
    """Return a region of a coverage export: start, end, count, file, expanded file, kind."""
    return [line, 1, end or line, 2, 0, 0, 0, kind]


def export_of(path: str, regions: list) -> dict:
    """Return a coverage export with one function whose regions are in PATH."""
    return {"data": [{"functions": [{"name": "f", "filenames": [path], "regions": regions}]}]}


class ProofsTest(unittest.TestCase):
    """The proof file and each check of grammar_mutator.coverage.proofs."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.original = self.tmp / "original"
        self.source = self.tmp / "source"
        for folder in (self.original, self.source):
            folder.mkdir()
        (self.original / "check.h").write_text(CHECK_HEADER, encoding="utf-8")
        (self.source / "check.h").write_text(blank_lines(CHECK_HEADER, 5, 8), encoding="utf-8")
        self.proofs_file = self.tmp / "proofs.txt"
        self.proofs_file.write_text(PROOFS, encoding="utf-8")

    def proof(self, line: str) -> pf.Proof:
        path = self.tmp / "one.txt"
        path.write_text(f"# a reason\n{line}\n", encoding="utf-8")
        return pf.read_proofs(path)[0]

    def test_read_proofs_gives_each_line_and_its_reason(self) -> None:
        proofs = pf.read_proofs(self.proofs_file)
        self.assertEqual(
            [(proof.kind, proof.words) for proof in proofs],
            [
                ("option", ("-DNO_FEATURE=1", "feature.c")),
                ("macro", ("CHECK", "check.h", "5-8")),
                ("trap", ("real_fn",)),
            ],
        )
        self.assertEqual(proofs[1].reason, 'The asserts are off: the body of CHECK is "if (false)"')
        self.assertEqual(proofs[2].line, 10)

    def test_the_proof_file_of_each_target_passes_the_reader(self) -> None:
        # Each target of the campaign has a proof file, and the reader takes
        # it. The QuickJS file has no option line: an option would turn off
        # code that a test case can reach (the std and os modules, workers,
        # jobs, and timers).
        folder = ROOT / "campaign" / "coverage" / "proofs"
        self.assertEqual(
            sorted(path.name for path in folder.iterdir()), ["jerryscript.txt", "mruby.txt", "quickjs.txt"]
        )
        kinds = {path.stem: [proof.kind for proof in pf.read_proofs(path)] for path in folder.iterdir()}
        self.assertTrue(kinds["jerryscript"])
        self.assertTrue(kinds["mruby"])
        self.assertNotIn("option", kinds["quickjs"])

    def test_read_proofs_rejects_a_bad_line(self) -> None:
        cases = {
            "no reason": "option -DX=1\n",
            "unknown kind": "# r\nfeature x\n",
            "two words for a trap": "# r\ntrap a b\n",
            "no path for an option": "# r\noption -DX=1\n",
            "an option path out of the source": "# r\noption -DX=1 /usr/x.c\n",
            "no line range": "# r\nmacro CHECK check.h 5\n",
            "a range from a later line": "# r\nmacro CHECK check.h 8-5\n",
            "a path out of the source": "# r\nmacro CHECK ../check.h 5-8\n",
        }
        for name, text in cases.items():
            with self.subTest(name):
                path = self.tmp / "bad.txt"
                path.write_text(text, encoding="utf-8")
                with self.assertRaises(p.CoverageError):
                    pf.read_proofs(path)

    def test_option_leaves_no_region_in_its_path(self) -> None:
        (self.original / "feature.c").write_text("int feature(void) { return 1; }\n", encoding="utf-8")
        proof = self.proof("option -DNO_FEATURE=1 feature.c")
        none = pf.region_lines(export_of(str(self.source / "check.h"), [region(3, 9)]))
        self.assertIsNone(pf.check_option(proof, self.source, self.original, none))
        # A region of the path: the option did not reach the build
        held = pf.region_lines(export_of(str(self.source / "feature.c"), [region(1)]))
        self.assertIn("holds regions of feature.c", pf.check_option(proof, self.source, self.original, held) or "")
        # A folder path covers each file below it
        folder = self.proof("option -DNO_FEATURE=1 gems/")
        (self.original / "gems").mkdir()
        below = pf.region_lines(export_of(str(self.source / "gems" / "x" / "a.c"), [region(1)]))
        self.assertIn("holds regions of gems/", pf.check_option(folder, self.source, self.original, below) or "")
        # The path must be in the original source, else the check proves nothing
        missing = self.proof("option -DNO_FEATURE=1 nofile.c")
        self.assertIn("no nofile.c", pf.check_option(missing, self.source, self.original, none) or "")

    def test_macro_source_accepts_the_blanked_dead_statement(self) -> None:
        proof = self.proof("macro CHECK check.h 5-8")
        self.assertIsNone(pf.check_macro_source(proof, self.original, self.source))

    def test_macro_source_rejects_a_change_of_another_line(self) -> None:
        proof = self.proof("macro CHECK check.h 5-8")
        moved = blank_lines(CHECK_HEADER, 5, 8).replace("#include <stdbool.h>\n", "#include <stdbool.h>\n\n", 1)
        (self.source / "check.h").write_text(moved, encoding="utf-8")
        self.assertIn("line", pf.check_macro_source(proof, self.original, self.source) or "")
        changed = blank_lines(CHECK_HEADER, 5, 8).replace("(void)0;", "(void)1;")
        (self.source / "check.h").write_text(changed, encoding="utf-8")
        self.assertIn("line 15", pf.check_macro_source(proof, self.original, self.source) or "")

    def test_macro_source_rejects_lines_that_are_not_blank(self) -> None:
        proof = self.proof("macro CHECK check.h 5-8")
        (self.source / "check.h").write_text(CHECK_HEADER, encoding="utf-8")
        self.assertIn("not blank", pf.check_macro_source(proof, self.original, self.source) or "")

    def test_macro_source_rejects_a_live_statement(self) -> None:
        # LIVE runs its "if (x)" statement: it is not dead
        (self.source / "check.h").write_text(blank_lines(CHECK_HEADER, 13, 16), encoding="utf-8")
        proof = self.proof("macro LIVE check.h 13-16")
        self.assertIn("if (false)", pf.check_macro_source(proof, self.original, self.source) or "")

    def test_macro_source_rejects_lines_of_another_macro(self) -> None:
        (self.source / "check.h").write_text(blank_lines(CHECK_HEADER, 5, 8), encoding="utf-8")
        for line, message in [
            ("macro LIVE check.h 5-8", "no definition of LIVE"),
            ("macro CHECK check.h 5-7", "if (false)"),
            ("macro MISSING check.h 5-8", "no definition of MISSING"),
        ]:
            with self.subTest(line):
                self.assertIn(message, pf.check_macro_source(self.proof(line), self.original, self.source) or "")

    def test_macro_regions_need_the_wrapper_and_no_region_in_the_lines(self) -> None:
        proof = self.proof("macro CHECK check.h 5-8")
        path = str(self.source / "check.h")
        # The "do" body and "while (0)" of CHECK: the build uses this definition
        used = export_of(path, [region(3, 9), region(4, 9), region(9)])
        self.assertIsNone(pf.check_macro_regions(proof, self.source, pf.region_lines(used)))
        # A region in the blanked lines: the change did not reach the build
        for kind in (0, 1):
            with self.subTest(kind=kind):
                dead = export_of(path, [region(3, 9), region(6, 8, kind)])
                self.assertIn("lines 5-8", pf.check_macro_regions(proof, self.source, pf.region_lines(dead)) or "")
        # No region in the other lines: the build does not use this definition
        unused = export_of(path, [region(13, 16)])
        self.assertIn("does not use", pf.check_macro_regions(proof, self.source, pf.region_lines(unused)) or "")
        # A region of another file at the same lines does not count
        other = export_of(str(self.tmp / "other.h"), [region(3, 9), region(6)])
        self.assertIn("does not use", pf.check_macro_regions(proof, self.source, pf.region_lines(other)) or "")

    def test_trap_replaces_the_real_function(self) -> None:
        proof = self.proof("trap real_fn")
        self.assertIsNone(pf.check_trap(proof, {"main", "__wrap_real_fn"}))
        self.assertIn("holds the function real_fn", pf.check_trap(proof, {"real_fn", "__wrap_real_fn"}) or "")
        self.assertIn("no trap __wrap_real_fn", pf.check_trap(proof, {"main"}) or "")

    def test_defined_symbols_reads_nm(self) -> None:
        nm = self.tmp / "nm"
        nm.write_text(
            "#!/bin/sh\nprintf '0000000000001000 T main\\n0000000000002000 t helper\\n                 U puts\\n'\n",
            encoding="utf-8",
        )
        nm.chmod(0o755)
        self.assertEqual(pf.defined_symbols(Path("binary"), str(nm)), {"main", "helper"})

    def test_check_gives_one_error_for_each_failed_proof(self) -> None:
        path = str(self.source / "check.h")
        regions = pf.region_lines(export_of(path, [region(3, 9), region(9)]))
        proofs = pf.read_proofs(self.proofs_file)
        (self.original / "feature.c").write_text("int feature(void) { return 1; }\n", encoding="utf-8")
        errors = pf.check(
            proofs,
            source=self.source,
            original=self.original,
            regions=regions,
            symbols={"__wrap_real_fn"},
        )
        self.assertEqual(errors, [])
        regions[str(self.source / "feature.c")] = {1}
        errors = pf.check(
            proofs,
            source=self.source,
            original=self.original,
            regions=regions,
            symbols={"real_fn", "__wrap_real_fn"},
        )
        self.assertEqual(len(errors), 2, errors)
        self.assertTrue(errors[0].startswith(f"{self.proofs_file}:4: "), errors[0])
        self.assertTrue(errors[1].startswith(f"{self.proofs_file}:10: "), errors[1])


# The fixture target of the proofs: CHECK of check.h in main, and a call of
# real_fn (in an archive) that only an option of the command line makes
PROOF_MAIN = r"""
#include <stdio.h>
#include "check.h"
void real_fn(int);
int main(int argc, char **argv) {
  CHECK(argc > 0);
  if (argc > 2) real_fn(argc);
  (void)argv;
  return 0;
}
"""

PROOF_REAL = r"""
#include <stdio.h>
void real_fn(int a) { printf("%d\n", a); }
"""

# The code of the option proof: the flag -DNO_FEATURE=1 leaves no code in it
PROOF_FEATURE = r"""
#if !NO_FEATURE
int feature(void) { return 1; }
#endif
"""


class CovCheckProofsTest(CompiledTargetTest):
    """cov-check --proofs on a coverage build of the fixture target."""

    def setUp(self) -> None:
        super().setUp()
        self.original = self.tmp / "original"
        self.source = self.tmp / "source"
        for folder in (self.original, self.source):
            folder.mkdir()
        (self.original / "check.h").write_text(CHECK_HEADER, encoding="utf-8")
        (self.source / "check.h").write_text(blank_lines(CHECK_HEADER, 5, 8), encoding="utf-8")
        for folder in (self.original, self.source):
            (folder / "feature.c").write_text(PROOF_FEATURE, encoding="utf-8")
        for name, text in (("main.c", PROOF_MAIN), ("real.c", PROOF_REAL)):
            (self.tmp / name).write_text(text, encoding="utf-8")
        self.proofs = self.tmp / "proofs.txt"
        self.proofs.write_text(PROOFS, encoding="utf-8")
        # The traps of the proof file, as the image build makes them
        traps = run_cov_traps(self.proofs, self.tmp / "traps.c")
        self.assertEqual(traps.returncode, 0, traps.stderr)
        self.wraps = traps.stdout.split()
        self.env = {**os.environ, "COV_LLVM_BINDIR": str(self.bindir)}
        subprocess.run(
            [str(COV_CLANG), "-c", "-o", str(self.tmp / "real.o"), str(self.tmp / "real.c")], env=self.env, check=True
        )
        subprocess.run(["ar", "rcs", str(self.tmp / "libreal.a"), str(self.tmp / "real.o")], check=True)

    def build(self, include: Path, *, wrap: bool = True, flag: str = "-DNO_FEATURE=1") -> Path:
        """Link the fixture target with the check.h of INCLUDE, the feature, and the traps if WRAP."""
        target = self.tmp / "proof-target"
        args = [str(COV_CLANG), flag, "-I", str(include), "-o", str(target), str(self.tmp / "main.c")]
        args.append(str(self.source / "feature.c"))
        if wrap:
            args += ["-I", str(COV_TRAPS.parent), str(self.tmp / "traps.c"), *self.wraps]
        subprocess.run([*args, str(self.tmp / "libreal.a")], env=self.env, check=True)
        return target

    def cov_check(self, target: Path) -> subprocess.CompletedProcess:
        env = {
            **self.env,
            "PATH": f"{self.bindir}{os.pathsep}{os.environ.get('PATH', '')}",
            "COV_CHECK_PYTHON": sys.executable,
        }
        args = ["--proofs", str(self.proofs), "--source", str(self.source), "--original", str(self.original)]
        args.append(str(target))
        return subprocess.run([str(COV_CHECK), *args], env=env, capture_output=True, text=True, check=False)

    def test_cov_check_passes_the_proofs_of_a_correct_build(self) -> None:
        result = self.cov_check(self.build(self.source))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"(?m)^TOTAL\s+\d+")
        self.assertIn("proof ok: option -DNO_FEATURE=1 feature.c", result.stdout)
        self.assertIn("proof ok: macro CHECK check.h 5-8", result.stdout)
        self.assertIn("proof ok: trap real_fn", result.stdout)

    def test_cov_check_fails_if_the_build_keeps_the_dead_statement(self) -> None:
        # The build reads the original header: the patch did not reach it
        (self.tmp / "unpatched").mkdir()
        (self.tmp / "unpatched" / "check.h").write_text(CHECK_HEADER, encoding="utf-8")
        shutil.copy(self.tmp / "unpatched" / "check.h", self.source / "check.h")
        result = self.cov_check(self.build(self.source))
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("macro CHECK", result.stderr)

    def test_cov_check_fails_if_the_build_has_no_option(self) -> None:
        result = self.cov_check(self.build(self.source, flag="-DNO_FEATURE=0"))
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("holds regions of feature.c", result.stderr)

    def test_a_trap_writes_the_profile_and_fails_the_strict_replay(self) -> None:
        # A third argument makes main call real_fn, so each run gets to the trap
        target = self.build(self.source)
        corpus = self.corpus("x")
        exclude = self.tmp / "exclude.txt"
        exclude.write_text(f"# trap\n{self.tmp / 'traps.c'}\n{COV_TRAPS.parent / 'cov-trap.h'}\n", encoding="utf-8")
        out = self.tmp / "trap-replay"
        argv = ["run", str(corpus), str(out), "--exclude", str(exclude), "--exclude-strict"]
        argv += ["--llvm-profdata", self.profdata_tool, "--llvm-cov", self.cov_tool, "--", str(target), "x", "@@"]
        status, _stdout, err = run_replay_cli(argv)
        self.assertEqual(status, 3, err)
        self.assertIn("excluded code is covered", err)
        report = json.loads((out / "coverage.json").read_text(encoding="utf-8"))
        counts = {short(row["name"]): row["count"] for row in report["functions"]}
        self.assertEqual((counts["__wrap_real_fn"], counts["cov_trap"]), (1, 1))
        self.assertEqual(report["corpus"]["runs"]["signal"], 1)

    def test_cov_traps_writes_one_wrapper_for_each_trap(self) -> None:
        proofs = self.tmp / "two.txt"
        proofs.write_text("# a\ntrap one\n\n# b\noption -DX=1 x.c\n\n# c\ntrap two\n", encoding="utf-8")
        traps = self.tmp / "two.c"
        result = run_cov_traps(proofs, traps)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split(), ["-Wl,--wrap=one", "-Wl,--wrap=two"])
        lines = traps.read_text(encoding="utf-8").splitlines()
        self.assertIn('#include "cov-trap.h"', lines)
        self.assertIn('void __wrap_one(void) { cov_trap("one"); }', lines)
        self.assertIn('void __wrap_two(void) { cov_trap("two"); }', lines)
        # No trap: no wrapper and no flag
        proofs.write_text("# b\noption -DX=1 x.c\n", encoding="utf-8")
        result = run_cov_traps(proofs, traps)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertNotIn("__wrap_", traps.read_text(encoding="utf-8"))

    def test_cov_traps_rejects_a_name_that_is_not_a_c_identifier(self) -> None:
        # The folder of the run holds files, so a "*" that the shell expands
        # would give their names. An empty name must not be dropped.
        proofs = self.tmp / "bad.txt"
        traps = self.tmp / "bad.c"
        (self.tmp / "o.c").write_text("", encoding="utf-8")
        for name in ("1st", "a-b", "a;system", "f()", "*", ""):
            with self.subTest(name=name):
                proofs.write_text(f"# r\ntrap {name}\n", encoding="utf-8")
                traps.unlink(missing_ok=True)
                result = run_cov_traps(proofs, traps, cwd=self.tmp)
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn("a trap line is exactly 'trap NAME'", result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertFalse(traps.exists())

    def test_proofs_and_cov_traps_read_a_trap_line_in_one_way(self) -> None:
        # The rule: a line whose first word is "trap" is exactly "trap NAME",
        # with one space and a C identifier. cov-traps gets the names from
        # the Python reader, so both give the same names or both stop.
        cases = {
            "trap a": ["a"],
            "  trap a": None,
            "trap\ta": None,
            "trap a ": None,
            "trap a b": None,
            "trap": None,
            "trap *": None,
            "trap 1a": None,
            "# a comment": [],
            "": [],
            # A proof file is ASCII text with LF line ends: no CR (a CRLF
            # file), no other control character, and no byte outside ASCII
            "trap a\r": None,
            **{f"trap a{char}": None for char in "\x0b\x0c\x1c\x1d\x1e\u0085\u2028"},
            **{f"trap{char}a": None for char in "\u00a0\x1c\x1d\x1e\x1f\u0085"},
        }
        proofs = self.tmp / "one.txt"
        traps = self.tmp / "one.c"
        for line, expected in cases.items():
            with self.subTest(line=line):
                proofs.write_text(f"# r\n{line}\n", encoding="utf-8")
                try:
                    python = [proof.words[0] for proof in pf.read_proofs(proofs) if proof.kind == "trap"]
                except p.CoverageError:
                    python = None
                traps.unlink(missing_ok=True)
                result = run_cov_traps(proofs, traps, cwd=self.tmp)
                shell = (
                    None if result.returncode else [word.removeprefix("-Wl,--wrap=") for word in result.stdout.split()]
                )
                self.assertEqual((python, shell), (expected, expected))
                # A failed run writes no part of OUT
                self.assertEqual(traps.exists(), expected is not None)

    def test_cov_traps_takes_the_names_from_the_proof_reader(self) -> None:
        # cov-traps has no reader of its own: it writes the names that the
        # Python reader prints, and it stops when the reader stops.
        proofs = self.tmp / "named.txt"
        proofs.write_text("# r\ntrap a\n", encoding="utf-8")
        traps = self.tmp / "named.c"
        calls = self.tmp / "calls.txt"
        fake = self.tmp / "fake-python"
        fake.write_text(f'#!/bin/sh\necho "$*" > {calls}\nprintf "x\\ny\\n"\n', encoding="utf-8")
        fake.chmod(0o755)
        result = run_cov_traps(proofs, traps, python=str(fake))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split(), ["-Wl,--wrap=x", "-Wl,--wrap=y"])
        self.assertEqual(calls.read_text(encoding="utf-8"), f"-m grammar_mutator.coverage.proofs traps {proofs}\n")
        self.assertNotIn("__wrap_a", traps.read_text(encoding="utf-8"))
        # The reader refuses the file: cov-traps fails and writes nothing
        fake.write_text("#!/bin/sh\necho 'coverage.proofs: bad' >&2\nexit 1\n", encoding="utf-8")
        traps.unlink()
        result = run_cov_traps(proofs, traps, python=str(fake))
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(result.stdout, "")
        self.assertFalse(traps.exists())
        # The real proof files: the wrappers are exactly the names of the reader
        for target in ("jerryscript", "mruby", "quickjs"):
            with self.subTest(target=target):
                real = ROOT / "campaign" / "coverage" / "proofs" / f"{target}.txt"
                names = [proof.words[0] for proof in pf.read_proofs(real) if proof.kind == "trap"]
                result = run_cov_traps(real, traps)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.split(), [f"-Wl,--wrap={name}" for name in names])
                wrappers = re.findall(r"void __wrap_(\w+)\(void\)", traps.read_text(encoding="utf-8"))
                self.assertEqual(wrappers, names)

    def test_cov_check_fails_if_the_real_function_is_linked(self) -> None:
        result = self.cov_check(self.build(self.source, wrap=False))
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("holds the function real_fn", result.stderr)


class GcClangTest(CompiledTargetTest):
    """gc-clang: one section for each function and data object, and no inlining."""

    def gc_link(self, text: str, wrapper: str = "gc-clang", suffix: str = ".c") -> str:
        """Compile and link TEXT with the wrapper WRAPPER and --gc-sections. Return the linker output."""
        source = self.tmp / f"gc{suffix}"
        source.write_text(text, encoding="utf-8")
        gc_clang = self.tmp / wrapper
        gc_clang.symlink_to(COV_CLANG)
        env = {**os.environ, "COV_LLVM_BINDIR": str(self.bindir)}
        result = subprocess.run(
            [
                str(gc_clang),
                "-O2",
                "-o",
                str(self.tmp / "gc"),
                str(source),
                "-Wl,--gc-sections",
                "-Wl,--print-gc-sections",
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stderr

    def test_the_linker_removes_only_the_functions_that_no_code_calls(self) -> None:
        log = self.gc_link(
            "int used(int a) { return a + 1; }\nint unused(int a) { return a * 2; }\n"
            "int main(int argc, char **argv) { (void)argv; return used(argc); }\n"
        )
        self.assertIn(".text.unused", log)
        # With inlining, "used" would be a part of main, and its own copy would go
        self.assertNotIn(".text.used", log)
        self.assertNotIn(
            "__llvm_prf",
            subprocess.run(["nm", str(self.tmp / "gc")], capture_output=True, text=True, check=True).stdout,
        )

    # Two tables of function pointers with the same kind of data section. Main
    # uses one table. The names have C linkage, also in C++.
    TABLES = (
        '#ifdef __cplusplus\nextern "C" {\n#endif\n'
        "int used(int a) { return a + 1; }\nint only_in_table(int a) { return a * 3; }\n"
        "int (*used_table[])(int) = { used };\nint (*unused_table[])(int) = { only_in_table };\n"
        "int main(int argc, char **argv) { (void)argv; return used_table[0](argc); }\n"
        "#ifdef __cplusplus\n}\n#endif\n"
    )

    def assert_the_unused_table_and_its_function_go(self, wrapper: str, suffix: str) -> None:
        """Link TABLES with WRAPPER. In one shared section, the used table would keep the unused table."""
        log = self.gc_link(self.TABLES, wrapper, suffix)
        sections = [section for _path, section in reachable.removed_sections(log)]
        data = [section for section in sections if section.startswith(".data")]
        self.assertTrue(any(section.endswith(".unused_table") for section in data), log)
        self.assertFalse(any(section.endswith(".used_table") for section in data), log)
        self.assertIn(".text.only_in_table", sections, log)
        self.assertNotIn(".text.used", sections, log)

    def test_the_linker_removes_a_function_that_only_an_unused_table_holds(self) -> None:
        self.assert_the_unused_table_and_its_function_go("gc-clang", ".c")

    def test_gc_clang_plus_plus_gives_each_data_object_a_section(self) -> None:
        if not os.access(self.bindir / "clang++", os.X_OK):
            self.skip_or_fail("clang++ is missing")
        self.assert_the_unused_table_and_its_function_go("gc-clang++", ".cc")


def short(name: str) -> str:
    """Return a function name without the file prefix of a static function."""
    return name.rsplit(":", 1)[-1]


def run_replay_cli(argv: list) -> tuple:
    """Run replay.main() and return the status, stdout, and stderr."""
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            status = replay.main(argv)
        except SystemExit as stop:
            status = stop.code
    return status, out.getvalue(), err.getvalue()


if __name__ == "__main__":
    unittest.main()
