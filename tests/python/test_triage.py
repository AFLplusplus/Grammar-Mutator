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
"""Unit tests for grammar_mutator.campaign.triage.

The report texts are short copies of the form of each report. No test holds
a crash input.
"""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from grammar_mutator.campaign import triage

ASAN = """\
=================================================================
==4242==ERROR: AddressSanitizer: heap-buffer-overflow on address 0x602000000015 at pc 0x55 bp 0x7ff sp 0x7f0
READ of size 1 at 0x602000000015 thread T0
    #0 0x5555 in __interceptor_memcpy /build/llvm-toolchain-18/compiler-rt/lib/asan/asan_interceptors.cpp:63:3
    #1 0x5556 in ecma_string_copy /t/js/jerry-core/ecma/base/ecma-helpers-string.c:812:3
    #2 0x5557 in ecma_op_concat /t/js/jerry-core/ecma/operations/ecma-string.c:40:10
    #3 0x5558 in vm_loop /t/js/jerry-core/vm/vm.c:2001:7
    #4 0x5559 in main /opt/campaign/harness/jerry-status.c:300:5
    #5 0x7f00 in __libc_start_main (/lib/x86_64-linux-gnu/libc.so.6+0x29d8f)

0x602000000015 is located 0 bytes after 5-byte region
SUMMARY: AddressSanitizer: heap-buffer-overflow ecma-helpers-string.c:812:3 in ecma_string_copy
==4242==ABORTING
"""

UBSAN = """\
/t/qjs/quickjs.c:1234:17: runtime error: signed integer overflow: 2147483647 + 1 cannot be represented in type 'int'
    #0 0x6000 in js_add_slow /t/qjs/quickjs.c:1234:17
    #1 0x6001 in JS_CallInternal /t/qjs/quickjs.c:17000:9
    #2 0x6002 in JS_EvalFunctionInternal /t/qjs/quickjs.c:34000:5
    #3 0x6003 in main /opt/campaign/harness/qjs-status.c:200:3

SUMMARY: UndefinedBehaviorSanitizer: undefined-behavior /t/qjs/quickjs.c:1234:17
"""

UBSAN_MISALIGNED = """\
/src/x.c:9:5: runtime error: load of misaligned address 0x000001234567 for type 'int', which requires 4 byte alignment
    #0 0x6000 in read_word /src/x.c:9:5
"""

JERRY_ASSERT = """\
ICE: Assertion 'ecma_is_value_object (value)' failed at /t/js/ecma-helpers.c(ecma_get_object_from_value):412.
Error: JERRY_FATAL_FAILED_ASSERTION
AddressSanitizer:DEADLYSIGNAL
==7==ERROR: AddressSanitizer: ABRT on unknown address 0x000000000007 (pc 0x7f0 bp 0x1 sp 0x2 T0)
    #0 0x7f00 in pthread_kill (/lib/x86_64-linux-gnu/libc.so.6+0x969fc)
    #1 0x7f01 in raise (/lib/x86_64-linux-gnu/libc.so.6+0x42476)
    #2 0x7f02 in abort (/lib/x86_64-linux-gnu/libc.so.6+0x287f2)
    #3 0x5000 in jerry_port_fatal /t/js/jerry-port/common/jerry-port-process.c:29:5
    #4 0x5001 in jerry_fatal /t/js/jerry-core/jrt/jrt-fatals.c:63:3
    #5 0x5002 in jerry_assert_fail /t/js/jerry-core/jrt/jrt-fatals.c:82:3
    #6 0x5003 in ecma_get_object_from_value /t/js/jerry-core/ecma/base/ecma-helpers.c:412:3
    #7 0x5004 in ecma_op_object_get /t/js/jerry-core/ecma/operations/ecma-objects.c:700:3
    #8 0x5005 in vm_loop /t/js/jerry-core/vm/vm.c:2001:7
"""

LIBC_ASSERT = """\
mruby-status: /t/rb/src/vm.c:1543: mrb_vm_exec: Assertion `irep->nregs >= 1' failed.
AddressSanitizer:DEADLYSIGNAL
==9==ERROR: AddressSanitizer: ABRT on unknown address 0x000000000009 (pc 0x7f0 bp 0x1 sp 0x2 T0)
    #0 0x7f00 in pthread_kill (/lib/x86_64-linux-gnu/libc.so.6+0x969fc)
    #1 0x7f01 in raise (/lib/x86_64-linux-gnu/libc.so.6+0x42476)
    #2 0x7f02 in abort (/lib/x86_64-linux-gnu/libc.so.6+0x287f2)
    #3 0x7f03 in __assert_fail (/lib/x86_64-linux-gnu/libc.so.6+0x2871a)
    #4 0x5003 in mrb_vm_exec /t/rb/src/vm.c:1543:3
    #5 0x5004 in mrb_vm_run /t/rb/src/vm.c:1300:10
    #6 0x5005 in mrb_load_exec /t/rb/mrbgems/mruby-compiler/core/parse.y:7000:7
"""

STACK_OVERFLOW = """\
==11==ERROR: AddressSanitizer: stack-overflow on address 0x7ffc0000 (pc 0x5 bp 0x6 sp 0x7 T0)
    #0 0x5000 in parser_parse_unary_expression /src/js-parser-expr.c:1900:1
    #1 0x5001 in parser_parse_expression /src/js-parser-expr.c:3000:5
    #2 0x5002 in parser_parse_unary_expression /src/js-parser-expr.c:1950:7
    #3 0x5003 in parser_parse_expression /src/js-parser-expr.c:3000:5

SUMMARY: AddressSanitizer: stack-overflow /src/js-parser-expr.c:1900:1 in parser_parse_unary_expression
"""


class ClassifyTest(unittest.TestCase):
    def test_asan_report_gives_its_kind_and_the_first_frames_of_the_program(self) -> None:
        found = triage.classify(-6, False, ASAN)
        self.assertEqual(found.outcome, "report")
        self.assertEqual(found.kind, "heap-buffer-overflow")
        # The interceptor of the sanitizer runtime is not a frame of the program
        self.assertEqual(found.frames, ("ecma_string_copy", "ecma_op_concat", "vm_loop"))

    def test_ubsan_report_gives_the_check_without_numbers(self) -> None:
        found = triage.classify(1, False, UBSAN)
        self.assertEqual(found.outcome, "report")
        self.assertEqual(found.kind, "runtime error: signed integer overflow")
        self.assertEqual(found.frames, ("js_add_slow", "JS_CallInternal", "JS_EvalFunctionInternal"))
        found = triage.classify(1, False, UBSAN_MISALIGNED)
        self.assertEqual(
            found.kind,
            "runtime error: load of misaligned address ADDR for type 'int', which requires N byte alignment",
        )

    def test_jerryscript_assertion_gives_the_assertion_text(self) -> None:
        found = triage.classify(-6, False, JERRY_ASSERT)
        self.assertEqual(found.outcome, "report")
        self.assertEqual(found.kind, "assertion")
        self.assertEqual(found.detail, "ecma_is_value_object (value) in ecma_get_object_from_value")
        # The frames of the abort and of the assertion functions are not
        # frames of the program
        self.assertEqual(found.frames, ("ecma_get_object_from_value", "ecma_op_object_get", "vm_loop"))

    def test_libc_assertion_gives_the_assertion_text(self) -> None:
        found = triage.classify(-6, False, LIBC_ASSERT)
        self.assertEqual(found.outcome, "report")
        self.assertEqual(found.kind, "assertion")
        self.assertEqual(found.detail, "irep->nregs >= 1 in mrb_vm_exec")
        self.assertEqual(found.frames, ("mrb_vm_exec", "mrb_vm_run", "mrb_load_exec"))

    def test_stack_overflow_has_its_own_kind(self) -> None:
        found = triage.classify(-6, False, STACK_OVERFLOW)
        self.assertEqual(found.outcome, "report")
        self.assertEqual(found.kind, "stack-overflow")

    def test_signal_without_a_report_is_a_report(self) -> None:
        found = triage.classify(-11, False, "Segmentation fault\n")
        self.assertEqual(found.outcome, "report")
        self.assertEqual(found.kind, "signal 11")
        self.assertEqual(found.frames, ())

    def test_timeout_and_exit_code_are_not_reports(self) -> None:
        self.assertEqual(triage.classify(None, True, "").outcome, "timeout")
        # A timeout is a timeout also if the output has a report
        self.assertEqual(triage.classify(None, True, ASAN).outcome, "timeout")
        self.assertEqual(triage.classify(1, False, "SyntaxError: unexpected token\n").outcome, "exit")
        self.assertEqual(triage.classify(0, False, "").outcome, "clean")

    def test_key_holds_the_kind_the_detail_and_the_frames(self) -> None:
        found = triage.classify(-6, False, LIBC_ASSERT)
        self.assertEqual(
            found.key,
            "assertion: irep->nregs >= 1 in mrb_vm_exec | mrb_vm_exec < mrb_vm_run < mrb_load_exec",
        )


# A fake target: it prints the report of the file named in the input, as a
# sanitizer build prints it to stderr, and stops with the given exit code.
# An input "sleep" runs past the time limit.
FAKE_TARGET = """\
import sys, time
from pathlib import Path
name = Path(sys.argv[1]).read_text().strip()
if name == "sleep":
    time.sleep(10)
if name == "clean":
    sys.exit(0)
print("program output " * 10)
sys.stderr.write(Path(sys.argv[2], name).read_text())
sys.exit(int(sys.argv[3]) if len(sys.argv) > 3 else 1)
"""


class RunAndReportTest(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="gm-triage-test-"))
        self.addCleanup(shutil.rmtree, self.dir)
        self.reports = self.dir / "reports"
        self.reports.mkdir()
        (self.reports / "asan").write_text(ASAN)
        (self.reports / "assert").write_text(LIBC_ASSERT)
        self.target = self.dir / "target.py"
        self.target.write_text(FAKE_TARGET)
        self.inputs = self.dir / "inputs"
        self.inputs.mkdir()
        self.out = self.dir / "out"

    def write_input(self, name: str, content: str) -> None:
        (self.inputs / name).write_text(content)

    def run_build(self, build: str, *extra: str) -> int:
        cmd = [sys.executable, str(self.target), "@@", str(self.reports)]
        argv = ["run", str(self.inputs), str(self.out), "--build", build, "--timeout-ms", "2000", *extra, "--", *cmd]
        with contextlib.redirect_stdout(io.StringIO()):
            return triage.main(argv)

    def test_run_writes_one_result_for_each_input(self) -> None:
        self.write_input("a", "asan")
        self.write_input("b", "clean")
        self.assertEqual(self.run_build("jerryscript-campaign"), 0)
        data = json.loads((self.out / "jerryscript-campaign.json").read_text())
        self.assertEqual(data["build"], "jerryscript-campaign")
        self.assertEqual(data["counts"], {"report": 1, "timeout": 0, "exit": 0, "clean": 1})
        by_input = {result["input"]: result for result in data["results"]}
        self.assertEqual(by_input["a"]["kind"], "heap-buffer-overflow")
        self.assertEqual(by_input["a"]["frames"], ["ecma_string_copy", "ecma_op_concat", "vm_loop"])
        self.assertEqual(by_input["b"]["outcome"], "clean")

    def test_run_stops_a_slow_input_at_the_time_limit(self) -> None:
        self.write_input("slow", "sleep")
        argv = [
            "run",
            str(self.inputs),
            str(self.out),
            "--build",
            "mruby-campaign",
            "--timeout-ms",
            "300",
            "--",
            sys.executable,
            str(self.target),
            "@@",
            str(self.reports),
        ]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(triage.main(argv), 0)
        data = json.loads((self.out / "mruby-campaign.json").read_text())
        self.assertEqual(data["counts"]["timeout"], 1)

    def test_report_groups_the_inputs_of_a_key_and_names_the_builds(self) -> None:
        # Two inputs with the same report; the smaller one is the example
        self.write_input("big", "assert" + " " * 100)
        self.write_input("small", "assert")
        self.write_input("other", "asan")
        self.run_build("mruby-campaign")
        # The upstream build has only the assertion
        (self.inputs / "other").unlink()
        self.run_build("mruby-upstream")
        sources = self.dir / "sources.json"
        sources.write_text(json.dumps({"big": ["ruby-status-1"], "small": ["ruby-status-2", "ruby-afl-dict-1"]}))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(triage.main(["report", str(self.out), "--sources", str(sources)]), 0)
        data = json.loads((self.out / "report.json").read_text())
        keys = {entry["key"]: entry for entry in data["keys"]}
        entry = keys["assertion: irep->nregs >= 1 in mrb_vm_exec | mrb_vm_exec < mrb_vm_run < mrb_load_exec"]
        self.assertEqual(entry["engine"], "mruby")
        self.assertEqual(entry["builds"], {"mruby-campaign": 2, "mruby-upstream": 2})
        self.assertEqual(entry["inputs"], ["big", "small"])
        self.assertEqual(entry["smallest"], "small")
        self.assertTrue(entry["upstream"])
        self.assertEqual(entry["runs"], ["ruby-afl-dict-1", "ruby-status-1", "ruby-status-2"])
        other = keys["heap-buffer-overflow | ecma_string_copy < ecma_op_concat < vm_loop"]
        self.assertEqual(other["builds"], {"mruby-campaign": 1})
        self.assertFalse(other["upstream"])
        text = (self.out / "report.md").read_text()
        self.assertIn("heap-buffer-overflow", text)
        self.assertIn("mrb_vm_exec < mrb_vm_run < mrb_load_exec", text)

    def test_report_counts_stack_overflows_apart(self) -> None:
        (self.reports / "deep").write_text(STACK_OVERFLOW)
        self.write_input("a", "deep")
        self.write_input("b", "asan")
        self.run_build("jerryscript-campaign")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(triage.main(["report", str(self.out)]), 0)
        data = json.loads((self.out / "report.json").read_text())
        self.assertEqual(data["summary"]["jerryscript-campaign"]["stack_overflow_keys"], 1)
        self.assertEqual(data["summary"]["jerryscript-campaign"]["keys"], 1)
        # Without --sources, the runs column has no count
        row = next(line for line in (self.out / "report.md").read_text().splitlines() if "heap-buffer-overflow" in line)
        self.assertTrue(row.endswith("| - |"), row)

    def test_report_without_build_files_fails(self) -> None:
        self.out.mkdir()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(triage.main(["report", str(self.out)]), 1)
        self.assertIn("no build file", err.getvalue())


if __name__ == "__main__":
    unittest.main()
