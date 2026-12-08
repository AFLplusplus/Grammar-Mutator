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
"""Unit tests for grammar_mutator.campaign.baselines.

The tests use small fake tools in place of FuzzILTool, Fuzzilli, and
Nautilus. The baselines image runs the real tools.

Run them with `make test-python`.
"""

from __future__ import annotations

import contextlib
import io
import os
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from grammar_mutator.campaign import baselines, validity
from grammar_mutator.campaign.report import parse_key_values

# A fake FuzzILTool: "--compile FILE" writes FILE without its suffix plus
# .fzil, with the content of FILE, unless FILE has the word "bad" or "slow"
FAKE_FUZZILTOOL = """\
import sys
import time
from pathlib import Path

source = Path(sys.argv[2])
text = source.read_text()
if "slow" in text:
    time.sleep(30)
if "bad" in text:
    # The output of a parse error of the Babel parser in Node.js
    print("Failed to parse " + str(source) + ":")
    print()
    print("/opt/fuzzilli/Fuzzilli_Fuzzilli.resources/Parser/parser.js:24")
    print("            throw msg;")
    print("            ^")
    print("SyntaxError: Unexpected token (1:3)")
    print("Node.js v18.19.1")
    sys.exit(255)
if "unsupported" in text:
    print('Failed to compile: unsupportedFeatureError("Labels are not supported")')
    sys.exit(255)
source.with_suffix(".fzil").write_text(text)
print("FuzzIL program written")
"""

# A fake tool for the run step. It prints a line, the marker after
# MARKER_DELAY seconds (if set), and LINES lines (if set). Then it exits
# with EXIT_CODE after EXIT_AFTER seconds (if set), or waits. On SIGINT it
# writes the file STOPPED and exits with 0, unless IGNORE_INT is set.
FAKE_TOOL = """\
import os
import signal
import sys
import time
from pathlib import Path

def on_int(signum, frame):
    Path(os.environ["STOPPED"]).write_text("int")
    sys.exit(0)

if os.environ.get("IGNORE_INT"):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
else:
    signal.signal(signal.SIGINT, on_int)
print("starting", flush=True)
if os.environ.get("MARKER_DELAY"):
    time.sleep(float(os.environ["MARKER_DELAY"]))
    print("[Fuzzer] Existing corpus import took 1s (00:00:01).", flush=True)
count = int(os.environ.get("LINES", "0"))
for i in range(count):
    print(f"line {i:06d} " + "x" * 50)
sys.stdout.flush()
if os.environ.get("EXIT_AFTER"):
    time.sleep(float(os.environ["EXIT_AFTER"]))
    sys.exit(int(os.environ.get("EXIT_CODE", "0")))
while True:
    time.sleep(0.1)
"""

MARKER = "Existing corpus import took"

# The end of a Fuzzilli log: the log line of the import at the start of a
# seeded run (as a run of 2026-12-07 printed it, in color), a statistics
# block of TerminalUI, and the last block after the shutdown
FUZZILLI_LOG = """\
\x1b[0;37m[Cli] Corpus import after resume took 179s (0:02:59).\x1b[0;0m
Fuzzer Statistics
-----------------
Fuzzer state:                 Fuzzing (with MutationEngine)
Uptime:                       0d 0h 1m 0s
Total Samples:                100
Corpus Size:                  10
Correctness Rate:             50.00% (overall: 40.00%)
Crashes Found:                0
Total Execs:                  1000

++++++++++ Fuzzer Finished ++++++++++

Fuzzer Statistics
-----------------
Fuzzer state:                 Fuzzing (with MutationEngine)
Uptime:                       0d 0h 10m 1s
Total Samples:                900
Interesting Samples Found:    77
Corpus Size:                  55 (global average: 50)
Correctness Rate:             62.50% (overall: 61.00%)
Timeout Rate:                 1.25% (overall: 1.00%)
Crashes Found:                3
Timeouts Hit:                 12
Coverage:                     12.34%
Execs / Second:               150.00
Total Execs:                  90000

"""

# Two status screens of Nautilus, with the escape codes of the screen
NAUTILUS_SCREEN = """\
\x1b[H------------------------------------------------------
Run Time: 0 days, 0 hours, 0 minutes, {seconds} seconds
Execution Count:          {execs}
Executions per Sec:       {rate}
Left in queue:            {queue}
Trees in Chunkstore:      {chunks}
------------------------------------------------------
Total ASAN crashes:       0
Total SIG crashes:        {crashes}
------------------------------------------------------
"""


def write(path: Path, data: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data, encoding="utf-8")
    return path


def run_cli(argv: list) -> tuple:
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        status = baselines.main(argv)
    return status, out.getvalue(), err.getvalue()


class TempDirTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def script(self, name: str, text: str) -> list:
        path = write(self.dir / name, text)
        return [sys.executable, str(path)]


class CompileTest(TempDirTest):
    def setUp(self) -> None:
        super().setUp()
        self.seeds = self.dir / "seeds"
        write(self.seeds / "a.js", "good();\n")
        write(self.seeds / "b.js", "bad();\n")
        write(self.seeds / "c.js", "also_good();\n")
        write(self.seeds / "e.js", "unsupported();\n")
        write(self.seeds / ".hidden", "bad\n")
        self.shims = write(self.dir / "shims.js", "var shim = 1;")
        tool = self.script("fake_fuzziltool.py", FAKE_FUZZILTOOL)
        # The step runs the tool as one program
        self.tool = write(self.dir / "fuzziltool", f'#!/bin/sh\nexec {tool[0]} {tool[1]} "$@"\n')
        self.tool.chmod(0o755)

    def test_programs_hold_the_shims_and_the_seed(self) -> None:
        dest = self.dir / "out"
        counts = baselines.compile_seeds(self.seeds, self.shims, dest, str(self.tool), 2, 20)
        self.assertEqual(sorted(p.name for p in (dest / "fzil").iterdir()), ["a.fzil", "c.fzil"])
        self.assertEqual((dest / "fzil" / "a.fzil").read_text(), "var shim = 1;\ngood();\n")
        self.assertEqual(counts["seeds"], 4)
        self.assertEqual(counts["seeds_compiled"], 2)
        self.assertEqual(counts["seeds_failed"], 2)
        self.assertFalse((dest / "js").exists())
        lines = (dest / "compile.tsv").read_text().splitlines()
        self.assertEqual(lines[0], "a.js\tok\t")
        self.assertEqual(lines[1], "b.js\tfailed\tSyntaxError: Unexpected token (1:3)")
        self.assertEqual(
            lines[3], 'e.js\tfailed\tFailed to compile: unsupportedFeatureError("Labels are not supported")'
        )
        info = parse_key_values(dest / "compile.txt")
        self.assertEqual(info["seeds_compiled"], "2")
        self.assertIn("compile_seconds", info)

    def test_timeout(self) -> None:
        write(self.seeds / "d.js", "slow();\n")
        dest = self.dir / "out"
        counts = baselines.compile_seeds(self.seeds, self.shims, dest, str(self.tool), 4, 1)
        self.assertEqual(counts["seeds_timeout"], 1)
        self.assertIn("d.js\ttimeout\t", (dest / "compile.tsv").read_text())
        self.assertFalse((dest / "fzil" / "d.fzil").exists())

    def test_cli(self) -> None:
        dest = self.dir / "out"
        status, out, _ = run_cli(
            ["compile", str(self.seeds), str(self.shims), str(dest), "--tool", str(self.tool), "--jobs", "1"]
        )
        self.assertEqual(status, 0)
        self.assertIn("compiled 2 of 4 seeds", out)


def varint(value: int) -> bytes:
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def field(number: int, wire: int, payload: bytes) -> bytes:
    """One protobuf field: the tag, then the payload (with its length for wire type 2)."""
    tag = varint(number << 3 | wire)
    if wire == 2:
        return tag + varint(len(payload)) + payload
    return tag + payload


def fuzzil_program(instructions: int) -> bytes:
    """A FuzzIL program in the protobuf format of Fuzzilli (program.proto):
    uuid = 1, repeated Instruction code = 2, comments = 3, parent = 4,
    version = 6. An instruction holds its own fields 2 (inouts)."""
    instruction = field(1, 0, varint(300)) + field(2, 2, b"\x01\x02")
    data = field(1, 2, b"u" * 16)
    data += b"".join(field(2, 2, instruction) for _ in range(instructions))
    data += field(3, 2, field(1, 0, varint(1)) + field(2, 2, b"note"))
    data += field(4, 2, field(2, 2, instruction) * 7)
    data += field(6, 0, varint(1))
    data += field(9, 1, b"12345678") + field(10, 5, b"1234")
    return data


class SizeTest(unittest.TestCase):
    def test_counts_the_top_level_instructions(self) -> None:
        for count in (0, 1, 200, 70000):
            with self.subTest(count=count):
                self.assertEqual(baselines.fuzzil_instructions(fuzzil_program(count)), count)

    def test_bad_data(self) -> None:
        for data in (b"\x12\x05ab", b"\x80", b"\x13"):
            with self.subTest(data=data), self.assertRaises(baselines.BaselineError):
                baselines.fuzzil_instructions(data)


class SelectTest(TempDirTest):
    def setUp(self) -> None:
        super().setUp()
        self.seeds = self.dir / "seeds"
        self.fzil = self.dir / "fzil"
        for index in range(20):
            write(self.seeds / f"s{index:02d}.js", "x")
            # s03.js did not compile
            if index != 3:
                self.fzil.mkdir(exist_ok=True)
                (self.fzil / f"s{index:02d}.fzil").write_bytes(fuzzil_program(index * 10))
        # A program of another seed set
        (self.fzil / "other.fzil").write_bytes(fuzzil_program(1))

    def test_programs_of_the_seeds(self) -> None:
        dest = self.dir / "out"
        info = baselines.select_programs(self.fzil, self.seeds, dest)
        self.assertEqual(len(list(dest.iterdir())), 19)
        self.assertFalse((dest / "other.fzil").exists())
        self.assertEqual(info["seeds"], 20)
        self.assertEqual(info["seeds_compiled"], 19)
        self.assertEqual(info["largest_program"], 190)
        self.assertNotIn("seeds_too_large", info)

    def test_size_limit(self) -> None:
        dest = self.dir / "out"
        info = baselines.select_programs(self.fzil, self.seeds, dest, max_instructions=100)
        # s00 to s10 (s03 has no program)
        self.assertEqual(sorted(p.name for p in dest.iterdir())[-1], "s10.fzil")
        self.assertEqual(info["seeds_compiled"], 19)
        self.assertEqual(info["seeds_too_large"], 9)
        self.assertEqual(info["max_instructions"], 100)
        self.assertEqual(info["largest_program"], 100)

    def test_fixed_sample(self) -> None:
        first = baselines.select_programs(self.fzil, self.seeds, self.dir / "a", sample=5, rng_seed=1)
        second = baselines.select_programs(self.fzil, self.seeds, self.dir / "b", sample=5, rng_seed=1)
        names = sorted(p.name for p in (self.dir / "a").iterdir())
        self.assertEqual(names, sorted(p.name for p in (self.dir / "b").iterdir()))
        self.assertEqual(first, second)
        self.assertEqual(first["seeds_sampled"], 5)
        # The sample is the one of the validity check, so a seed with no program can be in it
        chosen = validity.sample_names(sorted(p.name for p in self.seeds.iterdir()), 5, 1)
        self.assertEqual(names, sorted(f"{name[:-3]}.fzil" for name in chosen if name != "s03.js"))
        other = baselines.select_programs(self.fzil, self.seeds, self.dir / "c", sample=5, rng_seed=2)
        self.assertNotEqual(sorted(p.name for p in (self.dir / "c").iterdir()), names)
        self.assertGreaterEqual(other["seeds_compiled"], 4)

    def test_cli_prints_the_counts(self) -> None:
        status, out, _ = run_cli(
            ["select", str(self.fzil), str(self.seeds), str(self.dir / "out"), "--max-instructions", "50"]
        )
        self.assertEqual(status, 0)
        self.assertIn("seeds_too_large: 14\n", out)


class CpuMinimumTest(unittest.TestCase):
    def test_minimum(self) -> None:
        self.assertEqual(baselines.cpu_minimum("default", 0), 4)
        self.assertEqual(baselines.cpu_minimum("default", 300), 2)
        self.assertEqual(baselines.cpu_minimum("unminimized", 0), 2)
        self.assertEqual(baselines.cpu_minimum("full", 0), 2)

    def check(self, cpus: int, *args: str) -> tuple:
        with mock.patch.object(baselines, "usable_cpus", return_value=cpus):
            return run_cli(["check-cpus", *args])

    def test_check_refuses_too_few_cpus(self) -> None:
        status, _, err = self.check(3, "--import-mode", "default", "--sample", "0")
        self.assertEqual(status, 1)
        self.assertIn("at least 4 CPUs", err)
        self.assertIn("this container has 3", err)
        status, _, err = self.check(1, "--import-mode", "unminimized", "--sample", "0")
        self.assertEqual(status, 1)
        self.assertIn("at least 2 CPUs", err)

    def test_check_accepts_enough_cpus(self) -> None:
        self.assertEqual(self.check(4, "--import-mode", "default", "--sample", "0")[0], 0)
        self.assertEqual(self.check(2, "--import-mode", "default", "--sample", "300")[0], 0)

    def test_usable_cpus_follow_the_affinity(self) -> None:
        if not hasattr(os, "sched_getaffinity"):
            self.skipTest("no CPU affinity on this system")
        self.assertEqual(baselines.usable_cpus(), len(os.sched_getaffinity(0)))


class RunTest(TempDirTest):
    def setUp(self) -> None:
        super().setUp()
        self.tool = self.script("fake_tool.py", FAKE_TOOL)
        self.log = self.dir / "tool.log"
        self.times = self.dir / "times.txt"
        self.stopped = self.dir / "stopped"
        self.env_backup = dict(os.environ)
        os.environ["STOPPED"] = str(self.stopped)

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self.env_backup)
        super().tearDown()

    def run_tool(self, seconds: int, **kwargs) -> tuple:
        start = time.monotonic()
        code = baselines.run_tool(self.tool, seconds, self.log, self.times, **kwargs)
        return code, time.monotonic() - start, parse_key_values(self.times)

    def test_deadline_stops_the_tool_with_sigint(self) -> None:
        code, took, times = self.run_tool(1)
        self.assertEqual(code, 0)
        self.assertEqual(times["stop"], "deadline")
        self.assertEqual(times["fuzz_seconds"], "1")
        self.assertNotIn("import_seconds", times)
        self.assertEqual(self.stopped.read_text(), "int")
        self.assertLess(took, 5)
        self.assertIn("starting", self.log.read_text())

    def test_time_starts_at_the_marker(self) -> None:
        os.environ["MARKER_DELAY"] = "1.5"
        code, took, times = self.run_tool(1, start_after=MARKER)
        self.assertEqual(code, 0)
        self.assertEqual(times["stop"], "deadline")
        self.assertEqual(times["import_seconds"], "2")
        self.assertEqual(times["fuzz_seconds"], "1")
        self.assertGreaterEqual(took, 2.4)

    def test_no_marker_within_the_limit(self) -> None:
        code, _, times = self.run_tool(1, start_after=MARKER, start_limit=1)
        self.assertEqual(code, 1)
        self.assertEqual(times["stop"], "start-limit")
        self.assertEqual(times["fuzz_seconds"], "0")
        self.assertEqual(times["fuzz_start_unix"], "none")

    def test_tool_that_ignores_sigint_gets_sigkill(self) -> None:
        os.environ["IGNORE_INT"] = "1"
        code, took, times = self.run_tool(1, grace=1)
        self.assertEqual(code, 0)
        self.assertEqual(times["stop"], "deadline")
        self.assertEqual(times["tool_exit_code"], str(-signal.SIGKILL))
        self.assertFalse(self.stopped.exists())
        self.assertLess(took, 5)

    def test_early_exit_gives_the_exit_code(self) -> None:
        os.environ["EXIT_AFTER"] = "0.2"
        os.environ["EXIT_CODE"] = "3"
        code, _, times = self.run_tool(30)
        self.assertEqual(code, 3)
        self.assertEqual(times["stop"], "exit")

    def test_marker_and_exit_in_one_poll(self) -> None:
        # An import with --shutdownAfterImport prints the marker and exits at
        # once. A slow reader must not turn this into "no-start".
        os.environ["MARKER_DELAY"] = "0"
        os.environ["EXIT_AFTER"] = "0"
        original = baselines.Run.read

        def slow_read(run: baselines.Run) -> None:
            time.sleep(1)
            original(run)

        with mock.patch.object(baselines.Run, "read", slow_read):
            code, _, times = self.run_tool(30, start_after=MARKER)
        self.assertEqual(code, 0)
        self.assertEqual(times["stop"], "exit")
        self.assertNotEqual(times["fuzz_start_unix"], "none")

    def test_exit_before_the_marker_fails(self) -> None:
        os.environ["EXIT_AFTER"] = "0.2"
        code, _, times = self.run_tool(30, start_after=MARKER)
        self.assertEqual(code, 1)
        self.assertEqual(times["stop"], "no-start")

    def test_signal_stops_the_tool(self) -> None:
        # The step runs as its own process, as in the campaign
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "grammar_mutator.campaign.baselines",
                "run",
                "--seconds",
                "60",
                "--log",
                str(self.log),
                "--times",
                str(self.times),
                "--",
                *self.tool,
            ],
        )
        self.addCleanup(proc.kill)
        deadline = time.monotonic() + 10
        while "starting" not in (self.log.read_text() if self.log.exists() else ""):
            self.assertLess(time.monotonic(), deadline, "the tool did not start")
            time.sleep(0.1)
        proc.send_signal(signal.SIGINT)
        self.assertEqual(proc.wait(timeout=20), 0)
        times = parse_key_values(self.times)
        self.assertEqual(times["stop"], "signal")
        self.assertEqual(self.stopped.read_text(), "int")

    def test_long_output_keeps_the_head_and_the_tail(self) -> None:
        os.environ["LINES"] = "2000"
        os.environ["EXIT_AFTER"] = "0"
        # A small log, so that the test writes less
        with mock.patch.object(baselines, "LOG_HEAD_BYTES", 4096), mock.patch.object(baselines, "LOG_TAIL_BYTES", 4096):
            self.run_tool(30)
        text = self.log.read_text()
        self.assertTrue(text.startswith("starting\n"))
        self.assertIn("bytes of output left out", text)
        self.assertLess(len(text), 9000)
        self.assertTrue(text.endswith("line 001999 " + "x" * 50 + "\n"))

    def test_times_while_the_tool_runs(self) -> None:
        # A VM stop kills the step with no time to write. The times file of
        # the running tool tells a resume how long the tool fuzzed.
        tool = ["sh", "-c", f"sleep 0.8; cat {self.times}; sleep 0.2"]
        code = baselines.run_tool(tool, 30, self.log, self.times, times_every=0.2)
        self.assertEqual(code, 0)
        text = self.log.read_text()
        self.assertIn("stop: running", text)
        self.assertRegex(text, r"fuzz_seconds: [01]\n")
        self.assertEqual(parse_key_values(self.times)["stop"], "exit")

    def test_cli_needs_a_command(self) -> None:
        status, _, err = run_cli(["run", "--seconds", "1", "--log", str(self.log), "--times", str(self.times)])
        self.assertEqual(status, 1)
        self.assertIn("needs a command", err)


class ParseTest(unittest.TestCase):
    def test_last_fuzzilli_block(self) -> None:
        block = baselines.last_block(FUZZILLI_LOG, "Fuzzer Statistics")
        self.assertEqual(block["Total Execs"], "90000")
        self.assertEqual(block["Corpus Size"], "55 (global average: 50)")
        self.assertEqual(block["Coverage"], "12.34%")
        self.assertNotIn("-----------------", block)

    def test_last_nautilus_values(self) -> None:
        text = NAUTILUS_SCREEN.format(seconds=1, execs=10, rate=10, queue=3, chunks=4, crashes=0)
        text += "\x1b[2J" + NAUTILUS_SCREEN.format(seconds=2, execs=25, rate=12, queue=2, chunks=9, crashes=1)
        values = baselines.last_values(text, ("Execution Count", "Total SIG crashes", "Run Time"))
        self.assertEqual(values["Execution Count"], "25")
        self.assertEqual(values["Total SIG crashes"], "1")
        self.assertEqual(values["Run Time"], "0 days, 0 hours, 0 minutes, 2 seconds")


def archive_names(dest: Path) -> list:
    """The member names of the queue archive in DEST."""
    with tarfile.open(dest / "queue.tar.gz") as tar:
        return sorted(tar.getnames())


class CollectTest(TempDirTest):
    def test_fuzzilli(self) -> None:
        run_dir = self.dir / "run"
        write(run_dir / "tool.log", FUZZILLI_LOG)
        write(run_dir / "times.txt", "stop: deadline\nimport_seconds: 50\nfuzz_seconds: 600\nstart_unix: 1\n")
        write(
            run_dir / "compile.txt",
            "seeds_compiled: 7\ncompile_seconds: 30\nseed_import_seconds: 900\nseeds_imported: 6\n"
            "fuzzilli_import_mode: default\nseeds: 9\n",
        )
        for name in ("program_1_a.js", "program_1_a.fzil", "program_2_b.js"):
            write(run_dir / "storage" / "corpus" / name, "x")
        write(run_dir / "storage" / "crashes" / "program_3_c.js", "x")
        write(run_dir / "storage" / "crashes" / "duplicates" / "program_4_d.js", "x")
        dest = self.dir / "dest"
        write(dest / "run.txt", "run: js-fuzzilli-seeded\nseeds: 9\n")
        baselines.collect_run("fuzzilli", run_dir, dest, 0)
        info = parse_key_values(dest / "run.txt")
        self.assertEqual(info["tool"], "fuzzilli")
        self.assertEqual(info["exit_code"], "0")
        self.assertEqual(info["stop"], "deadline")
        self.assertEqual(info["import_seconds"], "50")
        self.assertEqual(info["fuzz_seconds"], "600")
        self.assertEqual(info["seeds_compiled"], "7")
        self.assertEqual(info["compile_seconds"], "30")
        self.assertEqual(info["seed_import_seconds"], "900")
        self.assertEqual(info["seeds_imported"], "6")
        self.assertEqual(info["fuzzilli_import_mode"], "default")
        self.assertEqual(info["seeds"], "9")
        self.assertEqual(info["execs"], "90000")
        self.assertEqual(info["corpus"], "2")
        self.assertEqual(info["crashes"], "1")
        self.assertEqual(info["crashes_total"], "3")
        self.assertEqual(info["timeouts"], "12")
        self.assertEqual(info["tool_coverage"], "12.34%")
        self.assertEqual(info["correctness_rate"], "62.50%")
        self.assertEqual(info["tool_corpus"], "55")
        self.assertEqual(info["tool_import_seconds"], "179")
        self.assertEqual(sorted(p.name for p in (run_dir / "corpus").iterdir()), ["program_1_a.js", "program_2_b.js"])
        # The coverage replay reads the corpus from the queue archive
        self.assertEqual(archive_names(dest), ["queue/program_1_a.js", "queue/program_2_b.js"])
        self.assertIn("Total Execs: 90000", (dest / "stats.txt").read_text())

    def test_nautilus(self) -> None:
        run_dir = self.dir / "run"
        text = NAUTILUS_SCREEN.format(seconds=1, execs=10, rate=10, queue=3, chunks=4, crashes=0)
        text += NAUTILUS_SCREEN.format(seconds=59, execs=1234, rate=21, queue=2, chunks=9, crashes=5)
        write(run_dir / "tool.log", text)
        write(run_dir / "times.txt", "stop: deadline\nfuzz_seconds: 60\n")
        outputs = run_dir / "workdir" / "outputs"
        for name in ("id:000000000,er:Normal", "id:000000001,er:Normal", "id:000000002,er:Signaled(11)"):
            write(outputs / "queue" / name, "x")
        write(outputs / "signaled" / "SIGSEGV_1", "x")
        write(outputs / "timeout" / "t_1", "x")
        dest = self.dir / "dest"
        baselines.collect_run("nautilus", run_dir, dest, 0)
        info = parse_key_values(dest / "run.txt")
        self.assertEqual(info["tool"], "nautilus")
        self.assertEqual(info["execs"], "1234")
        self.assertEqual(info["corpus"], "3")
        self.assertEqual(info["crashes"], "1")
        self.assertEqual(info["crashes_total"], "5")
        self.assertEqual(info["timeouts"], "1")
        self.assertEqual(info["tool_queue"], "2")
        self.assertNotIn("import_seconds", info)
        self.assertEqual(
            archive_names(dest),
            ["queue/id:000000000,er:Normal", "queue/id:000000001,er:Normal", "queue/id:000000002,er:Signaled(11)"],
        )
        self.assertIn("Run Time: 0 days, 0 hours, 0 minutes, 59 seconds", (dest / "stats.txt").read_text())

    def test_nautilus_sessions_of_a_resume(self) -> None:
        # A resume moves the files of the stopped session aside: workdir-1,
        # tool-1.log, and times-1.txt. No crash and no corpus file is lost.
        run_dir = self.dir / "run"
        old = run_dir / "workdir-1" / "outputs"
        write(old / "queue" / "id:000000000,er:Normal", "a")
        write(old / "signaled" / "SIGSEGV_1", "x")
        write(
            run_dir / "tool-1.log", NAUTILUS_SCREEN.format(seconds=9, execs=100, rate=11, queue=1, chunks=2, crashes=1)
        )
        write(run_dir / "times-1.txt", "stop: running\nfuzz_seconds: 9\n")
        new = run_dir / "workdir" / "outputs"
        write(new / "queue" / "id:000000000,er:Normal", "b")
        write(new / "queue" / "id:000000001,er:Normal", "c")
        write(new / "signaled" / "SIGSEGV_1", "y")
        write(
            run_dir / "tool.log", NAUTILUS_SCREEN.format(seconds=51, execs=500, rate=10, queue=2, chunks=3, crashes=1)
        )
        write(run_dir / "times.txt", "stop: deadline\nfuzz_seconds: 51\n")
        dest = self.dir / "dest"
        baselines.collect_run("nautilus", run_dir, dest, 0)
        info = parse_key_values(dest / "run.txt")
        self.assertEqual(info["fuzz_seconds"], "60")
        self.assertEqual(info["execs"], "600")
        self.assertEqual(info["crashes"], "2")
        self.assertEqual(info["crashes_total"], "2")
        self.assertEqual(info["corpus"], "3")
        self.assertEqual(
            archive_names(dest),
            ["queue/id:000000000,er:Normal", "queue/id:000000001,er:Normal", "queue/s1-id:000000000,er:Normal"],
        )

    def test_fuzzilli_sessions_of_a_resume(self) -> None:
        # Fuzzilli goes on in its storage folder, so the corpus and the
        # crashes stay there. The counts of each session add up.
        run_dir = self.dir / "run"
        write(run_dir / "tool-1.log", FUZZILLI_LOG)
        write(run_dir / "times-1.txt", "stop: running\nimport_seconds: 5\nfuzz_seconds: 40\n")
        write(run_dir / "tool.log", FUZZILLI_LOG)
        write(run_dir / "times.txt", "stop: deadline\nimport_seconds: 2\nfuzz_seconds: 20\n")
        for name in ("program_1_a.js", "program_2_b.js"):
            write(run_dir / "storage" / "corpus" / name, "x")
        write(run_dir / "storage" / "crashes" / "program_3_c.js", "x")
        dest = self.dir / "dest"
        baselines.collect_run("fuzzilli", run_dir, dest, 0)
        info = parse_key_values(dest / "run.txt")
        self.assertEqual(info["fuzz_seconds"], "60")
        self.assertEqual(info["import_seconds"], "7")
        self.assertEqual(info["execs"], "180000")
        self.assertEqual(info["crashes_total"], "6")
        self.assertEqual(info["corpus"], "2")
        self.assertEqual(info["crashes"], "1")

    def test_empty_corpus_gives_no_queue_archive(self) -> None:
        # A Fuzzilli run that stopped before its first program has an empty
        # corpus. The replay must not get an archive with no queue.
        run_dir = self.dir / "run"
        (run_dir / "storage" / "corpus").mkdir(parents=True)
        write(run_dir / "times.txt", "stop: no-start\n")
        dest = self.dir / "dest"
        baselines.collect_run("fuzzilli", run_dir, dest, 0)
        self.assertEqual(parse_key_values(dest / "run.txt")["corpus"], "0")
        self.assertFalse((dest / "queue.tar.gz").exists())

    def test_missing_log_gives_counts_only(self) -> None:
        run_dir = self.dir / "run"
        write(run_dir / "workdir" / "outputs" / "queue" / "id:0", "x")
        dest = self.dir / "dest"
        baselines.collect_run("nautilus", run_dir, dest, 137)
        info = parse_key_values(dest / "run.txt")
        self.assertEqual(info["exit_code"], "137")
        self.assertEqual(info["corpus"], "1")
        self.assertNotIn("execs", info)

    def test_cli_errors(self) -> None:
        status, _, err = run_cli(["collect", "afl", str(self.dir), str(self.dir / "d"), "--exit-code", "0"])
        self.assertEqual(status, 1)
        self.assertIn("unknown tool afl", err)
        status, _, _ = run_cli(["collect", "fuzzilli", str(self.dir)])
        self.assertEqual(status, 2)
        status, _, _ = run_cli(["nothing"])
        self.assertEqual(status, 2)


if __name__ == "__main__":
    unittest.main()
