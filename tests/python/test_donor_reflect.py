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
"""Unit tests for grammar_mutator.donors.reflect.

Run them with `make test-python`. The tests of the reflection scripts run
them in node and in ruby, and skip if the program is not on the PATH.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path
from typing import ClassVar

from grammar_mutator.donors import reflect

# A fake engine. It reads the prelude lines of the driver from the script
# file, and answers with the output lines of a reflection script. The JSON
# file of FAKE_SPEC gives the probes and the candidates, each with what the
# engine does: "ok", "keep", "throw", "noise" (prints text with no newline
# and keeps the candidate), "crash" (SIGSEGV), "abort" (SIGABRT), "hang", or
# "exit" (exit code 3), or "late" (keeps the candidate, and exits with code 3
# after the end line), or "break" (crashes when the engine makes the
# candidate, before its @@TRY line, also before REFLECT_FROM). With
# "buffered", the engine writes its output at the end, and a stop loses the
# last 3 lines, as a full stdio buffer does. A probe label "{start}" gets
# the number of the start, so the label changes at each start. With
# "stray", the engine also prints a @@TRY line of a candidate outside the
# range of the start. A probe with a third value, a list of start numbers,
# stops the engine only in these starts. A candidate with a fourth value, a
# probe label, is gone when that probe is in the skip list. With "fewer"
# [N, M], the engine has only the first M candidates from start N on. With
# "slow_counts" (or
# "slow_alone"), the first so many starts that count the candidates (or that
# run one candidate) hang after the pool line.
#
# The fake engine also has the modes of the script (REFLECT_MODE). Mode
# "ops" tests the candidates of "ops". Mode "texts" makes one candidate for
# each entry of "text_calls" and each text of REFLECT_TEXTS: the code with
# {text} as the JSON text, and the kind of the text (a dict text -> kind,
# "same" for a text that is not in it). The kind "same" prints @@SAME. Mode
# "check" tests only the candidates of REFLECT_PICK, with new numbers. In
# modes "calls" and "check", a kept candidate whose code is a key of
# "results" prints its text (@@TEXT), with {start} as the number of the
# start. The log of the starts gives the mode after the range (not for mode
# "calls"), and the file FAKE_STARTS.times gives the mode and the time of
# each start.
FAKE_ENGINE = r"""
import json
import os
import re
import resource
import signal
import sys
import time

spec = json.load(open(os.environ["FAKE_SPEC"]))
text = open(sys.argv[1]).read()
values = dict(re.findall(r"^var (REFLECT_\w+) = (.*);$", text, re.M))
start = json.loads(values["REFLECT_FROM"])
end = json.loads(values["REFLECT_TO"])
skip = json.loads(values["REFLECT_SKIP"])
mode = json.loads(values.get("REFLECT_MODE", '"calls"'))
texts = json.loads(values.get("REFLECT_TEXTS", "[]"))
picks = json.loads(values.get("REFLECT_PICK", "[]"))
buffered = spec.get("buffered", False)
lines = []
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
with open(os.environ["FAKE_STARTS"], "a") as log:
    log.write(f"{start} {end}" + ("" if mode == "calls" else f" {mode}") + "\n")
with open(os.environ["FAKE_STARTS"] + ".times", "a") as log:
    log.write(f"{mode} {time.time()}\n")


def out(line, end="\n"):
    if buffered:
        lines.append(line + end)
    else:
        sys.stdout.write(line + end)
        sys.stdout.flush()


def stop(kind):
    if buffered:
        sys.stdout.write("".join(lines[:-3]))
        sys.stdout.flush()
    if kind == "crash":
        os.kill(os.getpid(), signal.SIGSEGV)
    if kind == "abort":
        os.abort()
    if kind == "hang":
        time.sleep(60)
    sys.exit(3)


log = [line.split()[:2] for line in open(os.environ["FAKE_STARTS"]).read().splitlines()]
starts = len(log)
for label, kind, *only in spec.get("probes", []):
    label = label.replace("{start}", str(starts))
    if label in skip:
        continue
    out("@@PROBE " + json.dumps(label))
    if kind != "ok" and (not only or starts in only[0]):
        stop(kind)
out("@@POOL []")
counts = sum(1 for a, b in log if a == b)
alone = sum(1 for a, b in log if int(b) == int(a) + 1)
if start == end and counts <= spec.get("slow_counts", 0):
    stop("hang")
if end == start + 1 and alone <= spec.get("slow_alone", 0):
    stop("hang")
if mode == "ops":
    source = spec.get("ops", [])
elif mode == "texts":
    source = []
    for template, key, kinds in spec.get("text_calls", []):
        for t in texts:
            kind = kinds.get(t, "same") if isinstance(kinds, dict) else kinds
            source.append([template.replace("{text}", json.dumps(t)), key, kind])
else:
    source = spec["candidates"]
candidates = [c for c in source if len(c) < 4 or c[3] not in skip]
if "fewer" in spec and starts >= spec["fewer"][0]:
    candidates = candidates[: spec["fewer"][1]]
if mode == "check":
    candidates = [candidates[p] for p in picks if p < len(candidates)]
results = spec.get("results", {})
late = False
for i, (code, key, kind, *_) in enumerate(candidates):
    if i >= end:
        break
    if kind == "break":
        stop("crash")
    if i < start:
        continue
    out(f"@@TRY {i} {json.dumps(code)} {json.dumps(key)}")
    if spec.get("stray"):
        out(f'@@TRY {end + 5} "x" "k"')
    if kind == "noise":
        out("abc", end="")
    late = late or kind == "late"
    if kind in ("keep", "noise", "late"):
        out(f"@@KEEP {i}")
        if mode in ("calls", "check") and code in results:
            out(f"@@TEXT {i} {json.dumps(results[code].replace('{start}', str(starts)))}")
    elif kind == "same":
        out(f"@@SAME {i}")
    elif kind == "throw":
        out(f"@@THROW {i}")
    else:
        stop(kind)
else:
    out(f"@@CANDIDATES {len(candidates)}")
out("@@DONE")
sys.stdout.write("".join(lines))
sys.exit(3 if late else 0)
"""


# The start that only counts the candidates: REFLECT_FROM and REFLECT_TO
COUNT = f"{reflect.COUNT_START} {reflect.COUNT_START}"


def run_cli(argv: list) -> tuple:
    """Run main() and return the status, stdout, and stderr."""
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        status = reflect.main(argv)
    return status, out.getvalue(), err.getvalue()


def kill_quietly(pid: int) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.kill(pid, signal.SIGKILL)


def process_alive(pid: int) -> bool:
    """True if the process runs (a zombie does not count)."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return False
    return stat.rsplit(")", 1)[1].split()[0] != "Z"


def snippet_files(folder: Path) -> dict:
    """The snippet files of an output folder: name to text."""
    return {p.name: p.read_text() for p in sorted(folder.iterdir()) if p.name != reflect.SUMMARY}


class FakeEngineTest(unittest.TestCase):
    # A test that checks the exact list of starts and has a hang that is not
    # its subject uses timeout=2, so a slow healthy start on a busy machine
    # does not reach the time limit. A test of a hang uses a short limit.

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        (self.dir / "engine.py").write_text(FAKE_ENGINE)
        self.starts = self.dir / "starts.txt"

    def make(self, spec: dict, out: str = "out", **options) -> dict:
        """Run the driver with the fake engine and SPEC, and return the summary."""
        (self.dir / "spec.json").write_text(json.dumps(spec))
        self.starts.write_text("")
        template = ["env", f"FAKE_SPEC={self.dir / 'spec.json'}", f"FAKE_STARTS={self.starts}"]
        template += [sys.executable, str(self.dir / "engine.py"), "{script}"]
        options.setdefault("step", 3)
        # The tests of the call snippets turn the other two sets off
        options.setdefault("operator_limit", 0)
        options.setdefault("text_limit", 0)
        return reflect.make_snippets("javascript", self.dir / out, template, **options)

    def test_collects_the_snippets_in_steps(self) -> None:
        candidates = [[f"a.f({i});", "a | f", "keep"] for i in range(7)]
        candidates[2][2] = "throw"
        candidates[4][2] = "noise"
        summary = self.make({"candidates": candidates})
        self.assertEqual(
            snippet_files(self.dir / "out"),
            {f"{n:05d}.js": f"a.f({i});\n" for n, i in enumerate([0, 1, 3, 4, 5, 6])},
        )
        self.assertEqual(summary["candidates"], 7)
        self.assertEqual(summary["snippets"], 6)
        # Steps of 3: the last step finds the end of the candidates
        self.assertEqual(self.starts.read_text().splitlines(), [COUNT, "0 3", "3 6", "6 9"])
        self.assertFalse((self.dir / "out" / reflect.WORK_FOLDER).exists())

    def test_a_candidate_that_stops_the_engine_is_left_out(self) -> None:
        for kind in ("crash", "abort", "exit"):
            with self.subTest(kind=kind):
                candidates = [[f"a.f({i});", "a | f", "keep"] for i in range(6)]
                candidates[1][2] = kind
                summary = self.make({"candidates": candidates}, out=kind)
                self.assertEqual(
                    list(snippet_files(self.dir / kind).values()), [f"a.f({i});\n" for i in (0, 2, 3, 4, 5)]
                )
                self.assertEqual(summary["left_out"][kind], 1)
                # The step stops at candidate 1, which runs again alone and
                # stops again. The run goes on after it.
                self.assertEqual(self.starts.read_text().splitlines(), [COUNT, "0 3", "1 2", "2 5", "5 8"])

    def test_a_stop_after_the_last_result_blames_the_last_candidate(self) -> None:
        # Each candidate of the step has a result, but the engine fails at
        # its end. The last candidate runs alone, fails again, and is left
        # out.
        candidates = [[f"a.f({i});", "a | f", "keep"] for i in range(5)]
        candidates[2][2] = "late"
        summary = self.make({"candidates": candidates})
        self.assertEqual(list(snippet_files(self.dir / "out").values()), [f"a.f({i});\n" for i in (0, 1, 3, 4)])
        self.assertEqual(summary["left_out"]["exit"], 1)
        self.assertEqual(self.starts.read_text().splitlines(), [COUNT, "0 3", "2 3", "3 6"])

    def test_a_candidate_that_hangs_ends_at_the_time_limit(self) -> None:
        candidates = [["a.f(0);", "a | f", "keep"], ["a.g();", "a | g", "hang"], ["a.f(1);", "a | f", "keep"]]
        summary = self.make({"candidates": candidates}, timeout=1)
        self.assertEqual(list(snippet_files(self.dir / "out").values()), ["a.f(0);\n", "a.f(1);\n"])
        self.assertEqual(summary["left_out"]["timeout"], 1)

    def test_lost_output_lines_do_not_change_the_result(self) -> None:
        # The engine loses the last lines before a stop, so the step does not
        # show the candidate that stopped it. The candidates run alone until
        # the one that stops the engine.
        candidates = [[f"a.f({i});", "a | f", "keep"] for i in range(8)]
        candidates[5][2] = "crash"
        candidates[6][2] = "throw"
        summary = self.make({"candidates": candidates, "buffered": True}, step=8)
        self.assertEqual(list(snippet_files(self.dir / "out").values()), [f"a.f({i});\n" for i in (0, 1, 2, 3, 4, 7)])
        self.assertEqual(summary["left_out"]["crash"], 1)
        self.assertEqual(summary["left_out"]["error"], 1)

    def test_a_probe_that_stops_the_engine_is_skipped(self) -> None:
        spec = {"probes": [["new A(8)", "ok"], ["new B(8)", "crash"]], "candidates": [["a.f();", "a | f", "keep"]]}
        summary = self.make(spec)
        self.assertEqual(list(snippet_files(self.dir / "out").values()), ["a.f();\n"])
        self.assertEqual(summary["probes_left_out"], {"crash": 1, "abort": 0, "timeout": 0, "exit": 0})
        # The driver gives the probe to the next start in REFLECT_SKIP
        self.assertEqual(self.starts.read_text().splitlines(), [COUNT, COUNT, "0 3"])

    def test_a_probe_that_hangs_is_skipped_at_its_second_time_out(self) -> None:
        # A slow step can end just after a probe line, so the first time-out
        # at a probe only starts the step again
        spec = {"probes": [["new A(8)", "hang"]], "candidates": [["a.f();", "a | f", "keep"]]}
        summary = self.make(spec, timeout=1)
        self.assertEqual(list(snippet_files(self.dir / "out").values()), ["a.f();\n"])
        self.assertEqual(summary["probes_left_out"]["timeout"], 1)
        self.assertEqual(self.starts.read_text().splitlines(), [COUNT, COUNT, COUNT, "0 3"])

    def test_an_engine_that_never_answers_is_an_error(self) -> None:
        (self.dir / "silent.py").write_text("import sys\nprint('hello')\nsys.exit(1)\n")
        with self.assertRaises(reflect.ReflectError) as caught:
            reflect.make_snippets(
                "javascript", self.dir / "out", [sys.executable, str(self.dir / "silent.py"), "{script}"]
            )
        self.assertIn("gave no result", str(caught.exception))
        self.assertIn("hello", str(caught.exception))

    def make_in_time(self, spec: dict, seconds: float = 60, **options) -> dict | Exception:
        """Run make() with a time limit that fails the test. Return the
        summary or the exception of the driver."""
        result: list = []

        def call() -> None:
            try:
                result.append(self.make(spec, **options))
            except Exception as exc:  # noqa: BLE001
                result.append(exc)

        thread = threading.Thread(target=call, daemon=True)
        thread.start()
        thread.join(seconds)
        if thread.is_alive():
            self.fail(f"the driver did not end in {seconds} s")
        return result[0]

    def test_a_stop_while_the_engine_makes_the_candidates_is_an_error(self) -> None:
        # The engine prints the pool, and then stops each time before it
        # makes candidate 2. The first start, which only counts the
        # candidates, shows it.
        candidates = [[f"a.f({i});", "a | f", "keep"] for i in range(5)]
        candidates[2][2] = "break"
        for buffered, message in ((False, "while it made the candidates"), (True, "gave no result")):
            with self.subTest(buffered=buffered):
                caught = self.make_in_time({"candidates": candidates, "buffered": buffered})
                self.assertIsInstance(caught, reflect.ReflectError)
                self.assertIn(message, str(caught))
                self.assertEqual(self.starts.read_text().splitlines(), [COUNT])

    def test_crashes_in_a_row_are_no_error(self) -> None:
        # A kept candidate, many crashing candidates, and a kept candidate,
        # for an engine that writes each line at once and for one that loses
        # its last lines at each crash
        for crashes in (10, 12, 30):
            candidates = [["a.f(0);", "k0", "keep"]]
            candidates += [[f"a.g({i});", f"g{i}", "crash"] for i in range(crashes)]
            candidates += [["a.f(1);", "k1", "keep"]]
            for buffered in (False, True):
                with self.subTest(crashes=crashes, buffered=buffered):
                    out = f"c{crashes}{buffered}"
                    summary = self.make_in_time({"candidates": candidates, "buffered": buffered}, out=out, step=8)
                    assert isinstance(summary, dict), summary
                    self.assertEqual(list(snippet_files(self.dir / out).values()), ["a.f(0);\n", "a.f(1);\n"])
                    self.assertEqual(summary["left_out"]["crash"], crashes)

    def test_a_slow_count_start_is_tried_again(self) -> None:
        # The first start that counts the candidates reaches the time limit
        # after the pool line, as a healthy target can on a busy machine
        candidates = [[f"a.f({i});", "a | f", "keep"] for i in range(4)]
        summary = self.make_in_time({"candidates": candidates, "slow_counts": 1}, timeout=2)
        assert isinstance(summary, dict), summary
        self.assertEqual(summary["snippets"], 4)
        self.assertEqual(self.starts.read_text().splitlines(), [COUNT, COUNT, "0 3", "3 6"])

    def test_a_count_start_that_always_hangs_is_an_error(self) -> None:
        candidates = [[f"a.f({i});", "a | f", "keep"] for i in range(4)]
        caught = self.make_in_time({"candidates": candidates, "slow_counts": 1000}, timeout=0.2)
        self.assertIsInstance(caught, reflect.ReflectError)
        self.assertIn("no progress", str(caught))
        self.assertIn("timeout", str(caught))
        # The driver can stop a start before the fake engine writes its log
        # line. So the test uses the count of the driver, not the log lines.
        self.assertIn(f"no progress in {reflect.MAX_FRUITLESS_STARTS + 1} starts in a row", str(caught))
        logged = len(self.starts.read_text().splitlines())
        self.assertTrue(1 <= logged <= reflect.MAX_FRUITLESS_STARTS + 1, logged)

    def test_a_slow_single_run_is_tried_again(self) -> None:
        # Candidate 1 stops the step. Its first start alone reaches the time
        # limit after the pool line, before the candidate.
        candidates = [[f"a.f({i});", "a | f", "keep"] for i in range(4)]
        candidates[1][2] = "crash"
        spec = {"candidates": candidates, "slow_alone": 1}
        summary = self.make_in_time(spec, timeout=2)
        assert isinstance(summary, dict), summary
        self.assertEqual(summary["snippets"], 3)
        self.assertEqual(summary["left_out"]["crash"], 1)
        self.assertEqual(summary["left_out"]["timeout"], 0)
        self.assertEqual(self.starts.read_text().splitlines(), [COUNT, "0 3", "1 2", "1 2", "2 5"])

    def test_a_single_run_that_always_hangs_is_an_error(self) -> None:
        candidates = [[f"a.f({i});", "a | f", "keep"] for i in range(4)]
        candidates[1][2] = "crash"
        caught = self.make_in_time({"candidates": candidates, "slow_alone": 1000}, timeout=0.2)
        self.assertIsInstance(caught, reflect.ReflectError)
        self.assertIn("no progress", str(caught))

    def test_a_probe_skipped_in_the_middle_starts_the_collection_again(self) -> None:
        # The probe p reaches the time limit in starts 3 and 4, the second
        # step, so it goes to the skip list in the middle of the run.
        # Candidate 1 needs p, so the numbering changes. The driver drops its
        # results and starts again from candidate 0.
        candidates = [[f"a.f({i});", f"k{i}", "keep"] for i in range(7)]
        candidates[1].append("p")
        candidates[4][2] = "throw"
        candidates[5][2] = "crash"
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            spec = {"probes": [["p", "hang", [3, 4]]], "candidates": candidates}
            summary = self.make_in_time(spec, out="middle", timeout=2)
        assert isinstance(summary, dict), summary
        self.assertIn("'p'", err.getvalue())
        self.assertIn("candidate 0", err.getvalue())
        # After the restart, each candidate of the new numbering (6) runs
        # once in a step; candidate 4 (the crash) runs once more alone
        self.assertEqual(
            self.starts.read_text().splitlines(),
            [COUNT, "0 3", "3 6", "3 6", COUNT, "0 3", "3 6", "4 5", "5 8"],
        )
        self.assertEqual(summary["candidates"], 6)
        self.assertEqual(summary["snippets"] + sum(summary["left_out"].values()), summary["candidates"])
        self.assertEqual(summary["left_out"]["crash"], 1)
        self.assertEqual(summary["left_out"]["error"], 1)
        self.assertEqual(summary["probes_left_out"]["timeout"], 1)
        # A run that skips p from the start gives the same files
        reference = {"probes": [["p", "crash"]], "candidates": candidates}
        self.make_in_time(reference, out="first")
        self.assertEqual(snippet_files(self.dir / "middle"), snippet_files(self.dir / "first"))

    def test_a_restart_keeps_nothing_of_the_dropped_numbering(self) -> None:
        # Before the skip, the driver leaves out candidate 1 (a crash) and
        # keeps candidates 0, 2, 3, and 4. The probe p reaches the time limit
        # in starts 5 and 6. Without p, the candidates 1, 4, 5, 6, and 7 are
        # gone: the final numbering has 4 candidates, no crash, and other
        # code at the numbers 1 to 3.
        candidates = [[f"a.f({i});", f"k{i}", "keep"] for i in range(9)]
        candidates[1][2] = "crash"
        for i in (1, 4, 5, 6, 7):
            candidates[i].append("p")
        with contextlib.redirect_stderr(io.StringIO()):
            spec = {"probes": [["p", "hang", [5, 6]]], "candidates": candidates}
            summary = self.make_in_time(spec, out="middle", timeout=2)
        assert isinstance(summary, dict), summary
        self.assertEqual(self.starts.read_text().splitlines()[:6], [COUNT, "0 3", "1 2", "2 5", "5 8", "5 8"])
        reference = self.make_in_time({"probes": [["p", "crash"]], "candidates": candidates}, out="first")
        assert isinstance(reference, dict), reference
        self.assertEqual(snippet_files(self.dir / "middle"), snippet_files(self.dir / "first"))
        self.assertEqual(list(snippet_files(self.dir / "middle").values()), [f"a.f({i});\n" for i in (0, 2, 3, 8)])
        for name in ("candidates", "snippets", "left_out"):
            self.assertEqual(summary[name], reference[name], name)
        self.assertEqual(summary["snippets"] + sum(summary["left_out"].values()), summary["candidates"])

    def test_a_count_that_goes_down_is_an_error(self) -> None:
        # From start 3 on, the engine has 2 candidates, with no skipped
        # probe, after the driver kept the results of 3
        candidates = [[f"a.f({i});", "a | f", "keep"] for i in range(6)]
        caught = self.make_in_time({"candidates": candidates, "fewer": [3, 2]})
        self.assertIsInstance(caught, reflect.ReflectError)
        self.assertIn("counted 2 candidates, but an earlier start showed candidate 2", str(caught))
        self.assertIn("not deterministic", str(caught))
        self.assertIn("--timeout", str(caught))

    def test_a_candidate_outside_the_range_of_the_start_is_an_error(self) -> None:
        candidates = [[f"a.f({i});", "a | f", "keep"] for i in range(5)]
        caught = self.make_in_time({"candidates": candidates, "stray": True})
        self.assertIsInstance(caught, reflect.ReflectError)
        self.assertIn("candidate 8 outside the range 0 to 2 of the start", str(caught))

    def test_many_stops_of_a_buffered_target_are_no_error(self) -> None:
        # One candidate in three crashes the engine, and the engine loses its
        # last lines at each crash. The run still ends, with the snippets of
        # the engine that writes its lines at once.
        candidates = [[f"a.f({i});", f"k{i}", "crash" if i % 3 == 2 else "keep"] for i in range(90)]
        files = {}
        for buffered in (False, True):
            summary = self.make_in_time({"candidates": candidates, "buffered": buffered}, out=f"b{buffered}", step=8)
            assert isinstance(summary, dict), summary
            self.assertEqual(summary["snippets"], 60)
            self.assertEqual(summary["left_out"]["crash"], 30)
            files[buffered] = snippet_files(self.dir / f"b{buffered}")
        self.assertEqual(files[True], files[False])

    def test_probes_with_new_labels_at_each_time_out_have_a_limit(self) -> None:
        # The label of the probe that hangs changes at each start, so the
        # second time-out of a label never comes
        spec = {"probes": [["p{start}", "hang"]], "candidates": [["a.f();", "a | f", "keep"]]}
        caught = self.make_in_time(spec, timeout=0.2)
        self.assertIsInstance(caught, reflect.ReflectError)
        self.assertIn("no progress", str(caught))

    def test_a_child_of_the_target_does_not_block_the_driver(self) -> None:
        # The target leaves a child that holds its output open: once in its
        # session, and once in a new session
        child = self.dir / "child.txt"
        (self.dir / "parent.py").write_text(
            "import os, sys, time\n"
            "pid = os.fork()\n"
            "if pid == 0:\n"
            "    if os.environ['NEW_SESSION'] == '1':\n"
            "        os.setsid()\n"
            "    time.sleep(60)\n"
            "    os._exit(0)\n"
            f"open({str(child)!r}, 'w').write(str(pid))\n"
            "print('@@POOL []')\n"
            "if 'REFLECT_FROM = 0;' in open(sys.argv[1]).read():\n"
            '    print(\'@@TRY 0 "a.f();" "a | f"\')\n'
            "    print('@@KEEP 0')\n"
            "print('@@CANDIDATES 1')\n"
            "print('@@DONE')\n"
        )
        for new_session in ("0", "1"):
            with self.subTest(new_session=new_session):
                template = [
                    "env",
                    f"NEW_SESSION={new_session}",
                    sys.executable,
                    str(self.dir / "parent.py"),
                    "{script}",
                ]
                began = time.monotonic()
                summary = reflect.make_snippets(
                    "javascript", self.dir / f"out{new_session}", template, timeout=2, operator_limit=0, text_limit=0
                )
                pid = int(child.read_text())
                self.addCleanup(kill_quietly, pid)
                self.assertLess(time.monotonic() - began, 10)
                self.assertEqual(summary["snippets"], 1)
                if new_session == "0":
                    # The driver kills the processes of the session of the
                    # target after each start
                    time.sleep(0.2)
                    self.assertFalse(process_alive(pid))

    def test_two_runs_give_the_same_files(self) -> None:
        candidates = [[f"a.f({i % 4});", f"k{i % 3}", "keep"] for i in range(12)]
        candidates[3][2] = "crash"
        candidates[7][2] = "throw"
        first = self.make({"candidates": candidates}, out="one", limit=5)
        second = self.make({"candidates": candidates}, out="two", limit=5)
        self.assertEqual(snippet_files(self.dir / "one"), snippet_files(self.dir / "two"))
        self.assertEqual(len(snippet_files(self.dir / "one")), 4)
        first.pop("seconds")
        second.pop("seconds")
        self.assertEqual(first, second)

    def test_summary_counts(self) -> None:
        spec = {
            "probes": [["p1", "abort"]],
            "candidates": [
                ["a.f(1);", "a | f", "keep"],
                ["a.f(1);", "a | f", "keep"],  # the same text again
                ["a.f(2);", "a | f", "keep"],
                ["a.f(3);", "a | f", "keep"],
                ["a.f(4);", "a | f", "throw"],
                ["a.g();", "a | g", "crash"],
                ["a.h();", "a | h", "abort"],
                ["a.i();", "a | i", "exit"],
                ["a.j();", "a | j", "hang"],
                ["b.f();", "b | f", "keep"],
            ],
        }
        summary = self.make(spec, limit=3, timeout=1)
        self.assertEqual(summary["language"], "javascript")
        self.assertEqual(summary["candidates"], 10)
        self.assertEqual(summary["snippets"], 3)
        self.assertEqual(
            summary["left_out"],
            {"error": 1, "crash": 1, "abort": 1, "timeout": 1, "exit": 1, "duplicate": 1, "cut": 1},
        )
        self.assertEqual(summary["probes_left_out"], {"crash": 0, "abort": 1, "timeout": 0, "exit": 0})
        self.assertEqual(summary["cut"], {"limit": 3, "per_group": 2, "groups": 2})
        self.assertEqual(summary["pool"], [])
        self.assertGreater(summary["target_starts"], 1)
        self.assertIsInstance(summary["seconds"], float)
        written = json.loads((self.dir / "out" / reflect.SUMMARY).read_text())
        self.assertEqual(written, summary)
        self.assertEqual(list(snippet_files(self.dir / "out").values()), ["a.f(1);\n", "a.f(2);\n", "b.f();\n"])

    # The calls, operators, and calls with texts of the tests of the three
    # sets. The calls a.s() and b.s(1) give the texts t1 and t2.
    SETS: ClassVar[dict] = {
        "candidates": [
            ["a.f(0);", "a | f", "keep"],
            ["a.s();", "a | s", "keep"],
            ["a.g();", "a | g", "throw"],
            ["b.s(1);", "b | s", "keep"],
        ],
        "results": {"a.s();": "t1", "b.s(1);": "t2"},
        "ops": [["(1) + (1);", "binary +", "keep"], ["(1) - (1);", "binary -", "throw"], ["-(1);", "unary -", "keep"]],
        "text_calls": [
            ["p({text});", "p | ()", {"t1": "keep", "t2": "throw"}],
            ["q({text});", "q | ()", {"t1": "same", "t2": "keep"}],
        ],
    }

    def check_counts(self, summary: dict) -> None:
        """Each candidate of each set is a snippet or has one cause."""
        files = snippet_files(self.dir / "out")
        self.assertEqual(summary["snippets"], len(files))
        total = 0
        for name, prefix in (("operators", "operator-"), ("texts", "text-")):
            part = summary[name]
            if part is None:
                continue
            self.assertEqual(part["snippets"] + sum(part["left_out"].values()), part["candidates"], name)
            self.assertEqual(part["snippets"], sum(1 for n in files if n.startswith(prefix)), name)
            total += part["snippets"]
        self.assertEqual(sum(1 for n in files if n[0].isdigit()), summary["snippets"] - total)

    def test_the_operator_and_text_sets_give_files(self) -> None:
        for buffered in (False, True):
            with self.subTest(buffered=buffered):
                spec = dict(self.SETS, buffered=buffered)
                summary = self.make(spec, operator_limit=2000, text_limit=3000)
                self.assertEqual(
                    snippet_files(self.dir / "out"),
                    {
                        "00000.js": "a.f(0);\n",
                        "00001.js": "a.s();\n",
                        "00002.js": "b.s(1);\n",
                        "operator-00000.js": "(1) + (1);\n",
                        "operator-00001.js": "-(1);\n",
                        "text-00000.js": 'p("t1");\n',
                        "text-00001.js": 'q("t2");\n',
                    },
                )
                self.assertEqual(summary["snippets"], 7)
                ops = summary["operators"]
                self.assertEqual((ops["candidates"], ops["kept"], ops["snippets"]), (3, 2, 2))
                self.assertEqual(ops["left_out"]["error"], 1)
                texts = summary["texts"]
                self.assertEqual((texts["collected"], texts["selected"], texts["unstable"]), (2, 2, 0))
                self.assertEqual((texts["candidates"], texts["kept"], texts["snippets"]), (4, 2, 2))
                self.assertEqual((texts["left_out"]["error"], texts["left_out"]["no_change"]), (1, 1))
                self.check_counts(summary)
                # The calls, the operators, the second evaluation of the two
                # texts, and the calls with the texts
                self.assertEqual(
                    self.starts.read_text().splitlines(),
                    [COUNT, "0 3", "3 6", f"{COUNT} ops", "0 3 ops", f"{COUNT} check", "0 3 check",
                     f"{COUNT} texts", "0 3 texts", "3 6 texts"],
                )  # fmt: skip
                shutil.rmtree(self.dir / "out")

    def test_a_stop_in_an_operator_or_a_text_candidate_is_left_out(self) -> None:
        spec = dict(self.SETS)
        spec["ops"] = [
            ["(1) + (1);", "binary +", "keep"],
            ["(1) / (0);", "binary /", "crash"],
            ["-(1);", "unary -", "keep"],
        ]
        spec["text_calls"] = [["p({text});", "p | ()", {"t1": "exit", "t2": "keep"}]]
        summary = self.make(spec, operator_limit=2000, text_limit=3000)
        files = snippet_files(self.dir / "out")
        self.assertEqual([files[n] for n in files if n.startswith("operator-")], ["(1) + (1);\n", "-(1);\n"])
        self.assertEqual([files[n] for n in files if n.startswith("text-")], ['p("t2");\n'])
        self.assertEqual(summary["operators"]["left_out"]["crash"], 1)
        self.assertEqual(summary["texts"]["left_out"]["exit"], 1)
        self.check_counts(summary)

    def test_each_set_has_its_own_limit(self) -> None:
        spec = {
            "candidates": [["a.f(0);", "a | f", "keep"], ["a.f(1);", "a | f", "keep"], ["b.s();", "b | s", "keep"]],
            "results": {"b.s();": "t1", "a.f(1);": "t2"},
            "ops": [
                ["(1) + (1);", "binary +", "keep"],
                ["(1) + (8);", "binary +", "keep"],
                ["-(1);", "unary -", "keep"],
            ],
            "text_calls": [["p({text});", "p | ()", "keep"], ["q({text});", "q | ()", "keep"]],
        }
        summary = self.make(spec, limit=2, operator_limit=2, text_limit=2)
        self.assertEqual(
            snippet_files(self.dir / "out"),
            {
                "00000.js": "a.f(0);\n",
                "00001.js": "b.s();\n",
                "operator-00000.js": "(1) + (1);\n",
                "operator-00001.js": "-(1);\n",
                "text-00000.js": 'p("t2");\n',
                "text-00001.js": 'q("t2");\n',
            },
        )
        self.assertEqual(summary["cut"], {"limit": 2, "per_group": 1, "groups": 2})
        self.assertEqual(summary["operators"]["cut"], {"limit": 2, "per_group": 1, "groups": 2})
        self.assertEqual(summary["texts"]["cut"], {"limit": 2, "per_group": 1, "groups": 2})
        self.check_counts(summary)

    def test_the_limit_0_turns_a_set_off(self) -> None:
        on = self.make(self.SETS, out="on", operator_limit=2000, text_limit=3000)
        self.assertEqual(on["snippets"], 7)
        self.assertEqual(len(self.starts.read_text().splitlines()), 10)
        cases = {"no-ops": (0, 3000, "operator-"), "no-texts": (2000, 0, "text-"), "out": (0, 0, "-")}
        for out, (operator_limit, text_limit, gone) in cases.items():
            with self.subTest(out=out):
                summary = self.make(self.SETS, out=out, operator_limit=operator_limit, text_limit=text_limit)
                files = snippet_files(self.dir / out)
                # The files of the other sets stay the same (names and bytes)
                self.assertEqual(files, {n: t for n, t in snippet_files(self.dir / "on").items() if gone not in n})
                modes = {line.split()[2] for line in self.starts.read_text().splitlines() if len(line.split()) > 2}
                if operator_limit == 0:
                    self.assertIsNone(summary["operators"])
                    self.assertNotIn("ops", modes)
                if text_limit == 0:
                    self.assertIsNone(summary["texts"])
                    self.assertEqual(modes & {"check", "texts"}, set())
        # Both sets off: the files and the starts of the call snippets only
        self.assertEqual(self.starts.read_text().splitlines(), [COUNT, "0 3", "3 6"])
        self.assertEqual(snippet_files(self.dir / "out"), {f"{n:05d}.js": t for n, t in enumerate(
            ["a.f(0);\n", "a.s();\n", "b.s(1);\n"])})  # fmt: skip

    def test_a_text_that_changes_in_the_second_evaluation_is_left_out(self) -> None:
        spec = dict(self.SETS)
        spec["results"] = {"a.s();": "c{start}", "b.s(1);": "t2"}
        spec["text_calls"] = [["p({text});", "p | ()", "keep"]]
        summary = self.make(spec, text_limit=3000)
        self.assertEqual(
            [t for n, t in snippet_files(self.dir / "out").items() if n.startswith("text-")], ['p("t2");\n']
        )
        texts = summary["texts"]
        self.assertEqual((texts["collected"], texts["selected"], texts["unstable"]), (2, 2, 1))
        self.assertEqual(texts["candidates"], 1)
        self.check_counts(summary)
        # The second evaluation starts at least 1 s after the last start of
        # the calls
        times = [line.split() for line in Path(f"{self.starts}.times").read_text().splitlines()]
        last_call = max(float(t) for mode, t in times if mode == "calls")
        first_check = min(float(t) for mode, t in times if mode == "check")
        self.assertGreaterEqual(first_check - last_call, 1.0)

    def test_no_other_text_takes_the_place_of_a_changed_text(self) -> None:
        spec = dict(self.SETS)
        spec["results"] = {"a.s();": "c{start}", "b.s(1);": "t2"}
        with unittest.mock.patch.object(reflect, "TEXT_COUNT", 1):
            summary = self.make(spec, text_limit=3000)
        self.assertFalse(any(n.startswith("text-") for n in snippet_files(self.dir / "out")))
        texts = summary["texts"]
        self.assertEqual((texts["selected"], texts["unstable"], texts["candidates"]), (1, 1, 0))
        self.assertNotIn("texts", {line.split()[-1] for line in self.starts.read_text().splitlines()})

    def test_a_text_with_no_second_evaluation_is_left_out(self) -> None:
        # From the start 4 on (the first start of the check), the engine has
        # only the first 2 calls. So the call b.s(1) of the text t2 is gone.
        spec = dict(self.SETS, fewer=[4, 2])
        spec["text_calls"] = [["p({text});", "p | ()", "keep"]]
        summary = self.make(spec, text_limit=3000)
        self.assertEqual(self.starts.read_text().splitlines()[3:5], [f"{COUNT} check", "0 3 check"])
        self.assertEqual(
            [t for n, t in snippet_files(self.dir / "out").items() if n.startswith("text-")], ['p("t1");\n']
        )
        self.assertEqual((summary["texts"]["selected"], summary["texts"]["unstable"]), (2, 1))


class SelectTextsTest(unittest.TestCase):
    """The selection rule of the result texts."""

    def test_at_most_3_texts_of_each_group(self) -> None:
        found = [(i, f"a{i}", "a") for i in range(5)]
        self.assertEqual(reflect.select_texts(found), [(0, "a0"), (1, "a1"), (2, "a2")])

    def test_rounds_over_the_groups_in_the_order_of_their_first_candidate(self) -> None:
        found = [(0, "b0", "b"), (1, "a0", "a"), (2, "b1", "b"), (3, "a1", "a"), (4, "c0", "c")]
        self.assertEqual(reflect.select_texts(found), [(0, "b0"), (1, "a0"), (4, "c0"), (2, "b1"), (3, "a1")])

    def test_at_most_300_texts(self) -> None:
        found = [(i, f"t{i}", f"g{i % 400}") for i in range(800)]
        chosen = reflect.select_texts(found)
        self.assertEqual(len(chosen), 300)
        self.assertEqual(chosen, [(i, f"t{i}") for i in range(300)])

    def test_only_printable_ascii_of_1_to_100_characters_and_not_abc(self) -> None:
        bad = ["", "abc", "x" * 101, "a\tb", "a\nb", "caf\u00e9", "\x7f", "\x1f"]
        good = [" ", "~", "x" * 100, "abcd", "ABC"]
        found = [(i, t, f"g{i}") for i, t in enumerate(bad + good)]
        self.assertEqual([t for _, t in reflect.select_texts(found)], good)

    def test_a_text_counts_once(self) -> None:
        # In a group (the same text twice is one text) and over the groups
        found = [(0, "x", "a"), (1, "x", "a"), (2, "y", "a"), (3, "x", "b"), (4, "z", "b"), (5, "w", "a")]
        # Group b keeps x and z. Round 1: x of a (x of b counts no more). Round
        # 2: y of a, z of b. Round 3: w of a.
        self.assertEqual(reflect.select_texts(found), [(0, "x"), (2, "y"), (4, "z"), (5, "w")])


class CutTest(unittest.TestCase):
    def test_groups_of_unequal_size(self) -> None:
        snippets = [(f"a{i}", "a") for i in range(5)] + [(f"b{i}", "b") for i in range(3)] + [("c0", "c")]
        kept, per_group = reflect.cut(snippets, 6)
        # 2 for each group gives 5; 3 for each group would give 7
        self.assertEqual(per_group, 2)
        self.assertEqual(kept, ["a0", "a2", "b0", "b1", "c0"])

    def test_no_cut_under_the_limit(self) -> None:
        snippets = [("a0", "a"), ("b0", "b")]
        self.assertEqual(reflect.cut(snippets, 2), (["a0", "b0"], None))

    def test_more_groups_than_the_limit(self) -> None:
        snippets = [(f"x{i}", f"g{i}") for i in range(5)]
        self.assertEqual(reflect.cut(snippets, 3), (["x0", "x1", "x2"], 1))

    def test_the_order_is_the_candidate_order(self) -> None:
        snippets = [("a0", "a"), ("b0", "b"), ("a1", "a"), ("b1", "b"), ("a2", "a")]
        self.assertEqual(reflect.cut(snippets, 4), (["a0", "b0", "a1", "b1"], 2))


class CliTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_errors(self) -> None:
        full = self.dir / "full"
        full.mkdir()
        (full / "x").write_text("x")
        cases = [
            (["javascript", str(self.dir / "o"), "--cmd", f"{sys.executable} x.py"], "--cmd has no {script}"),
            (["javascript", str(full), "--cmd", f"{sys.executable} {{script}}"], "is not an empty folder"),
            (["javascript", str(self.dir / "o"), "--cmd", f"{sys.executable} {{script}}", "--limit", "0"], "--limit"),
            (
                ["javascript", str(self.dir / "o"), "--cmd", f"{sys.executable} {{script}}", "--timeout", "0"],
                "--timeout",
            ),
            (
                ["javascript", str(self.dir / "o"), "--cmd", f"{sys.executable} {{script}}", "--operator-limit", "-1"],
                "--operator-limit",
            ),
            (
                ["javascript", str(self.dir / "o"), "--cmd", f"{sys.executable} {{script}}", "--text-limit", "-1"],
                "--text-limit",
            ),
            (["c", str(self.dir / "o"), "--cmd", f"{sys.executable} {{script}}"], "invalid choice"),
        ]
        for argv, message in cases:
            with self.subTest(argv=argv):
                status, _out, err = run_cli(argv)
                self.assertEqual(status, 2)
                self.assertIn(message, err)
        self.assertFalse((self.dir / "o").exists())


# The wrapper of node: it runs the script in a new context that has only the
# builtins of the language and `print`. So the script cannot reach the
# process or the file system of node.
NODE_WRAPPER = r"""
const fs = require("fs");
const vm = require("vm");
process.on("unhandledRejection", () => {});
const context = vm.createContext({ print: (s) => { fs.writeSync(1, String(s) + "\n"); } });
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), context);
"""

# A wrapper of node for the tests of the text snippets: the node wrapper,
# with only the globals that the script needs, and the test functions
# ignore (it ignores its argument), fail (it fails for each text), flip (its
# result for "abc" changes at each call), and Codec.write and Codec.read (a
# writer and a parser of one format).
SMALL_NODE_WRAPPER = r"""
const fs = require("fs");
const vm = require("vm");
process.on("unhandledRejection", () => {});
const context = vm.createContext({ print: (s) => { fs.writeSync(1, String(s) + "\n"); } });
vm.runInContext(`(function (g) {
  var keep = ["Object", "Function", "Array", "String", "JSON", "isFinite", "Infinity", "NaN", "undefined",
    "eval", "print"];
  var names = Object.getOwnPropertyNames(g);
  for (var i = 0; i < names.length; i++) if (keep.indexOf(names[i]) < 0) delete g[names[i]];
})(this);
var flips = 0;
function ignore(x) { return "same"; }
function fail(x) { if (x !== "abc") throw 1; return 1; }
function flip(x) { flips++; return x === "abc" ? flips : 0; }
var Codec = {
  write: function () { return "<8>"; },
  read: function (s) { if (typeof s !== "string" || s.charAt(0) !== "<") throw 1; return s.length; }
};`, context);
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), context);
"""

# The prelude of ruby: it removes the classes of threads and processes. In
# CRuby, a call of these classes can block a step until the time limit, or
# reach the processes of the machine.
RUBY_PRELUDE = """
%i[Thread Queue SizedQueue ConditionVariable Mutex Ractor Process Signal].each do |name|
  Object.send(:remove_const, name) if Object.const_defined?(name)
end
"""

# A declaration of a variable, or an assignment to a name
JS_VARIABLE = re.compile(r"(?:^|[;{]\s*)(?:var|let|const)\s|^[A-Za-z_$][\w$]*\s*=[^=]")
RUBY_VARIABLE = re.compile(r"^[a-z_]\w*\s*=[^=~]")


def reflect_test_block() -> str:
    """The test block of reflect.rb, as the script holds it."""
    text = reflect.LANGUAGES["ruby"].script_text()
    match = re.search(r'^TEST_BLOCK = "(.*)"$', text, re.M)
    assert match is not None
    return match.group(1).replace('\\"', '"')


class EngineTest(unittest.TestCase):
    """The reflection scripts in a real engine of the machine."""

    SAMPLE = 20

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def run_alone(self, template: list, path: Path) -> subprocess.CompletedProcess:
        command = [arg.replace("{script}", str(path)) for arg in template]
        return subprocess.run(
            command, cwd=self.dir, stdin=subprocess.DEVNULL, capture_output=True, timeout=30, check=False
        )

    def check(self, language: str, template: list, array: str, string: str, variable: re.Pattern) -> dict:
        # The texts of a full engine give too many candidates for a unit test
        summary = reflect.make_snippets(language, self.dir / "out", template, limit=3000, text_limit=0)
        files = snippet_files(self.dir / "out")
        self.assertEqual(summary["snippets"], len(files))
        self.assertGreater(len(files), 500, summary)
        texts = [text.rstrip("\n") for text in files.values()]
        self.assertTrue(any(t.startswith(array) for t in texts), "no call of an array method")
        self.assertTrue(any(t.startswith(string) for t in texts), "no call of a string method")
        for text in texts:
            self.assertEqual(text.count("\n"), 0, text)
            self.assertIsNone(variable.search(text), text)
        # Each sampled snippet runs alone with no error
        names = list(files)
        picks = {names[(i * len(names)) // self.SAMPLE] for i in range(self.SAMPLE)}
        picks.add(next(n for n in names if files[n].startswith(array)))
        picks.add(next(n for n in names if files[n].startswith(string)))
        for name in sorted(picks):
            result = self.run_alone(template, self.dir / "out" / name)
            self.assertEqual(result.returncode, 0, f"{files[name]}{result.stderr.decode(errors='replace')}")
        return summary

    @unittest.skipIf(shutil.which("node") is None, "node is not on the PATH")
    def test_javascript_in_node(self) -> None:
        (self.dir / "wrapper.js").write_text(NODE_WRAPPER)
        template = ["node", str(self.dir / "wrapper.js"), "{script}"]
        summary = self.check("javascript", template, "[1, 2, 3].", '"abc".', JS_VARIABLE)
        texts = [p.read_text() for p in (self.dir / "out").glob("*.js")]
        self.assertTrue(all(t.endswith(";\n") for t in texts))
        # The script does not call its own output function
        self.assertFalse(any(t.startswith("print") for t in texts))
        # The operator snippets: well-known operators with values of the
        # pool, also a BigInt operator (node has BigInt)
        files = {p.name: p.read_text() for p in (self.dir / "out").glob("operator-*.js")}
        self.assertEqual(summary["operators"]["snippets"], len(files))
        ops = set(files.values())
        self.assertIn("8n", summary["pool"])
        for code in ("(1) + (1);", "(1) + (-1);", "(8n) * (8n);", "(8) ** (3.5);", "-(1);", "typeof (null);"):
            self.assertIn(code + "\n", ops)
        # 1n + 1 is a TypeError
        self.assertNotIn("(8n) + (3.5);\n", ops)
        names = sorted(files)
        for name in {names[(i * len(names)) // self.SAMPLE] for i in range(self.SAMPLE)}:
            result = self.run_alone(template, self.dir / "out" / name)
            self.assertEqual(result.returncode, 0, f"{files[name]}{result.stderr.decode(errors='replace')}")

    @unittest.skipIf(shutil.which("node") is None, "node is not on the PATH")
    def test_text_snippets_in_node(self) -> None:
        # A small set of globals, so that the texts give few candidates
        (self.dir / "wrapper.js").write_text(SMALL_NODE_WRAPPER)
        template = ["node", str(self.dir / "wrapper.js"), "{script}"]
        summary = reflect.make_snippets("javascript", self.dir / "out", template, operator_limit=0)
        texts = [p.read_text() for p in sorted((self.dir / "out").glob("text-*.js"))]
        self.assertEqual(summary["texts"]["snippets"], len(texts))
        self.assertGreater(summary["texts"]["selected"], 10, summary["texts"])
        # A parse function gets the text of the function that writes its
        # format
        self.assertIn('Codec.read("<8>");\n', texts)
        # No snippet for a function that ignores its argument, that fails
        # for each text, or whose result for "abc" changes
        for name in ("ignore(", "fail(", "flip("):
            self.assertFalse(any(t.startswith(name) for t in texts), name)
        left_out = summary["texts"]["left_out"]
        self.assertGreater(left_out["error"], 0)
        self.assertGreater(left_out["no_change"], 0)

    @unittest.skipIf(shutil.which("ruby") is None, "ruby is not on the PATH")
    def test_the_test_block_replaces_the_block_of_the_call(self) -> None:
        # The receiver proc { |x| x } has the same text as the block of the
        # call. The test replaces only the block of the call.
        script = reflect.ruby_prelude(0, 0, []) + reflect.LANGUAGES["ruby"].script_text()
        script += 'puts test_code("proc { |x| x }.then { |x| x }", true)\n'
        script += 'puts test_code("proc { |x| x }.call(1)", false)\n'
        (self.dir / "s.rb").write_text(script)
        result = subprocess.run(
            ["ruby", "--disable-gems", str(self.dir / "s.rb")],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60, check=True,
        )  # fmt: skip
        lines = result.stdout.splitlines()
        self.assertEqual(lines[-2], "proc { |x| x }.then " + reflect_test_block())
        self.assertEqual(lines[-1], "proc { |x| x }.call(1)")

    def run_ruby(self, script: str) -> list:
        (self.dir / "s.rb").write_text(script)
        result = subprocess.run(
            ["ruby", "--disable-gems", str(self.dir / "s.rb")],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60, check=True,
        )  # fmt: skip
        return result.stdout.splitlines()

    @unittest.skipIf(shutil.which("ruby") is None, "ruby is not on the PATH")
    def test_the_keep_rule_of_a_text_candidate_in_ruby(self) -> None:
        mode = reflect.Mode("texts", texts=("8", "x1"))
        script = reflect.ruby_prelude(0, 0, [], mode) + reflect.LANGUAGES["ruby"].script_text()
        script += 'add_text(0, "Integer(#{PH}0#{PH})", "k")\n'
        script += 'add_text(1, "Integer(#{PH}1#{PH})", "k")\n'
        script += 'add_text(2, "proc { |x| 1 }.call(#{PH}0#{PH})", "k")\n'
        script += 'add_text(3, "[#{PH}0#{PH}].object_id", "k")\n'
        lines = self.run_ruby(script)
        tries = [line for line in lines if line.startswith("@@TRY")]
        self.assertEqual(tries[0], '@@TRY 0 "Integer(\'8\')" "k"')
        # A parse function keeps the text; an error for the text, a call
        # that ignores the text, and a result for "abc" that changes do not
        results = [line for line in lines if re.match(r"@@(KEEP|THROW|SAME) ", line)]
        self.assertEqual(results, ["@@KEEP 0", "@@THROW 1", "@@SAME 2", "@@SAME 3"])

    @unittest.skipIf(shutil.which("ruby") is None, "ruby is not on the PATH")
    def test_the_second_evaluation_gets_the_code_of_the_picked_candidates_in_ruby(self) -> None:
        body = reflect.LANGUAGES["ruby"].script_text()
        first = self.run_ruby(reflect.ruby_prelude(40, 41, []) + body)
        second = self.run_ruby(reflect.ruby_prelude(25, 26, []) + body)
        picked = self.run_ruby(reflect.ruby_prelude(0, 2, [], reflect.Mode("check", picks=(25, 40))) + body)
        count = self.run_ruby(
            reflect.ruby_prelude(reflect.COUNT_START, reflect.COUNT_START, [], reflect.Mode("check", picks=(25, 40)))
            + body
        )

        def tries(lines: list) -> list:
            return [line.split(" ", 2)[2] for line in lines if line.startswith("@@TRY ")]

        self.assertEqual(tries(picked), tries(second) + tries(first))
        self.assertIn("@@CANDIDATES 2", count)

    @unittest.skipIf(shutil.which("ruby") is None, "ruby is not on the PATH")
    def test_ruby_in_ruby(self) -> None:
        (self.dir / "prelude.rb").write_text(RUBY_PRELUDE)
        template = ["ruby", "--disable-gems", f"-r{self.dir / 'prelude.rb'}", "{script}"]
        self.check("ruby", template, "[1, 2, 3].", '"abc".', RUBY_VARIABLE)
        texts = [p.read_text() for p in (self.dir / "out").glob("*.rb")]
        # No call through send with an operator symbol: the grammar of the
        # mutator cannot parse it
        self.assertFalse(any(re.search(r"send\(:[^A-Za-z_]", t) for t in texts))


if __name__ == "__main__":
    unittest.main()
