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
import hashlib
import io
import json
import shutil
import sys
import tarfile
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
mruby-status: /t/rb/vm.c:1543: int mrb_vm_exec(mrb_state *, int): Assertion `irep->nregs >= 1' failed.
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


DOUBLE_FREE = """\
==5==ERROR: AddressSanitizer: attempting double-free on 0x602000000010 in thread T0:
    #0 0x5555 in free /build/llvm-toolchain-18/compiler-rt/lib/asan/asan_malloc_linux.cpp:52:3
    #1 0x5556 in str_free /t/rb/src/string.c:100:3
    #2 0x5557 in mrb_gc_free /t/rb/src/gc.c:200:5

SUMMARY: AddressSanitizer: double-free /build/llvm-toolchain-18/compiler-rt/lib/asan/asan_malloc_linux.cpp:52:3 in free
"""

JERRY_UNREACHABLE = """\
ICE: Unreachable control path at /t/js/js-parser.c(parser_post_processing):1200 was executed.
Error: JERRY_FATAL_FAILED_ASSERTION
==8==ERROR: AddressSanitizer: ABRT on unknown address 0x000000000008 (pc 0x7f0 bp 0x1 sp 0x2 T0)
    #3 0x5001 in jerry_fatal /t/js/jrt-fatals.c:63:3
    #4 0x5002 in jerry_unreachable /t/js/jrt-fatals.c:96:3
    #5 0x5003 in parser_post_processing /t/js/js-parser.c:1200:7
"""

JERRY_FATAL = """\
Error: JERRY_FATAL_REF_COUNT_LIMIT
==8==ERROR: AddressSanitizer: ABRT on unknown address 0x000000000008 (pc 0x7f0 bp 0x1 sp 0x2 T0)
    #3 0x5001 in jerry_fatal /t/js/jrt-fatals.c:63:3
    #4 0x5002 in ecma_ref_object_inline /t/js/ecma-gc.c:96:3
    #5 0x5003 in ecma_copy_value /t/js/ecma-helpers-value.c:900:7
"""


# V8 with --no-hard-abort: a failed DCHECK prints its text, then abort(), and
# ASan (handle_abort) prints the stack with C++ names and their arguments
V8_DCHECK = """\

#
# Fatal error in ../../src/objects/js-array.cc, line 212
# Debug check failed: length->IsSmi().
#
#
#
#FailureMessage Object: 0x7ffd1234
==== C stack trace ===============================

    /opt/triage/v8-upstream/v8-status(+0x1234) [0x55d0]
Received signal 6
==7==ERROR: AddressSanitizer: ABRT on unknown address 0x000000000007 (pc 0x7f bp 0x7f sp 0x7f T0)
    #0 0x7f00 in __pthread_kill_implementation nptl/pthread_kill.c:44:76
    #1 0x7f01 in raise signal/../sysdeps/posix/raise.c:26:13
    #2 0x7f02 in abort stdlib/abort.c:79:7
    #3 0x5501 in v8::base::OS::Abort() src/base/platform/platform-posix.cc:741:5
    #4 0x5502 in V8_Fatal(char const*, int, char const*, ...) src/base/logging.cc:215:3
    #5 0x5503 in V8_Dcheck(char const*, int, char const*) src/base/logging.cc:229:3
    #6 0x5504 in v8::internal::JSArray::SetLength(Handle<JSArray>, unsigned int) src/objects/js-array.cc:212:3
    #7 0x5505 in v8::internal::Builtin_ArrayPush(int, Isolate*) src/builtins/builtins-array.cc:100:3
    #8 0x5506 in v8::internal::Runtime_Foo(int) src/runtime/runtime.cc:1:1
SUMMARY: AddressSanitizer: ABRT (/lib/x86_64-linux-gnu/libc.so.6+0x1) in __pthread_kill_implementation
"""

V8_OOM = """\

#
# Fatal JavaScript out of memory: Reached heap limit
#
==7==ERROR: AddressSanitizer: ABRT on unknown address 0x000000000007 (pc 0x7f bp 0x7f sp 0x7f T0)
    #0 0x7f02 in abort stdlib/abort.c:79:7
    #1 0x5501 in v8::base::OS::Abort() src/base/platform/platform-posix.cc:741:5
    #2 0x5507 in v8::internal::V8::FatalProcessOutOfMemory(Isolate*, char const*) src/utils/oom.cc:1:1
    #3 0x5508 in v8::internal::Heap::CollectGarbage(v8::internal::AllocationSpace) src/heap/heap.cc:1:1
SUMMARY: AddressSanitizer: ABRT in abort
"""


class ClassifyTest(unittest.TestCase):
    def test_asan_report_gives_its_kind_and_the_first_frames_of_the_program(self) -> None:
        found = triage.classify(-6, False, ASAN)
        self.assertEqual(found.outcome, "report")
        self.assertEqual(found.kind, "heap-buffer-overflow")
        # The interceptor of the sanitizer runtime is not a frame of the program
        self.assertEqual(found.frames, ("ecma_string_copy", "ecma_op_concat", "vm_loop"))

    def test_ubsan_report_gives_the_check_without_numbers(self) -> None:
        found = triage.classify(-6, False, UBSAN)
        self.assertEqual(found.outcome, "report")
        self.assertEqual(found.kind, "runtime error: signed integer overflow")
        self.assertEqual(found.frames, ("js_add_slow", "JS_CallInternal", "JS_EvalFunctionInternal"))
        found = triage.classify(-6, False, UBSAN_MISALIGNED)
        self.assertEqual(
            found.kind,
            "runtime error: load of misaligned address ADDR for type 'int', which requires N byte alignment",
        )

    def test_v8_dcheck_gives_the_check_and_the_frames_of_v8(self) -> None:
        found = triage.classify(-6, False, V8_DCHECK)
        self.assertEqual(found.outcome, "report")
        self.assertEqual(found.kind, "dcheck")
        self.assertEqual(found.detail, "length->IsSmi() in src/objects/js-array.cc")
        # The frames lose their arguments, and the frames of the report go
        self.assertEqual(
            found.frames,
            ("v8::internal::JSArray::SetLength", "v8::internal::Builtin_ArrayPush", "v8::internal::Runtime_Foo"),
        )
        check = triage.classify(-6, False, V8_DCHECK.replace("# Debug check failed:", "# Check failed:"))
        self.assertEqual(check.kind, "check")
        self.assertEqual(check.detail, "length->IsSmi() in src/objects/js-array.cc")

    def test_v8_out_of_memory_is_a_kind_of_its_own(self) -> None:
        found = triage.classify(-6, False, V8_OOM)
        self.assertEqual(found.kind, "out of memory")
        self.assertEqual(found.detail, "JavaScript out of memory: Reached heap limit")
        self.assertEqual(found.frames, ("v8::internal::Heap::CollectGarbage",))

    def test_v8_runs_have_the_engine_v8(self) -> None:
        self.assertEqual(triage.engine_of_run("v8-status-3"), "v8")
        self.assertEqual(triage.engine_of_run("v8-status"), "v8")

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

    def test_asan_kind_comes_from_the_summary_line(self) -> None:
        # The error line says "attempting double-free"; the summary line has the kind
        found = triage.classify(-6, False, DOUBLE_FREE)
        self.assertEqual(found.kind, "double-free")
        self.assertEqual(found.frames, ("str_free", "mrb_gc_free"))

    def test_jerryscript_unreachable_and_fatal_texts(self) -> None:
        found = triage.classify(-6, False, JERRY_UNREACHABLE)
        self.assertEqual(
            (found.outcome, found.kind, found.detail), ("report", "unreachable", "in parser_post_processing")
        )
        self.assertEqual(found.frames, ("parser_post_processing",))
        found = triage.classify(-6, False, JERRY_FATAL)
        self.assertEqual((found.kind, found.detail), ("fatal", "JERRY_FATAL_REF_COUNT_LIMIT"))
        self.assertEqual(found.frames, ("ecma_ref_object_inline", "ecma_copy_value"))

    def test_report_text_without_a_signal_is_an_exit(self) -> None:
        # Each sanitizer report and each assertion ends with SIGABRT. A thrown
        # error can print any text, so an exit code with a report text is an exit.
        for text in (ASAN, UBSAN, JERRY_ASSERT, LIBC_ASSERT):
            with self.subTest(text=text[:30]):
                self.assertEqual(triage.classify(1, False, text).outcome, "exit")

    def test_sigkill_is_not_a_report(self) -> None:
        # Only the kernel (out of memory) sends SIGKILL; a timeout has its own outcome
        self.assertEqual(triage.classify(-9, False, "").outcome, "killed")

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


# A fake target: it prints the report of the file named in the input to
# stderr, and stops with SIGABRT, as a sanitizer build does
# (abort_on_error). An input "sleep" runs past the time limit, and an input
# "exit" stops with exit code 1 and no report.
FAKE_TARGET = """\
import os, signal, sys, time
from pathlib import Path
name = Path(sys.argv[1]).read_text().strip()
if name == "sleep":
    time.sleep(10)
if name == "clean":
    sys.exit(0)
if name == "exit":
    sys.exit(1)
print("program output " * 10)
sys.stderr.write(Path(sys.argv[2], name).read_text())
sys.stderr.flush()
os.kill(os.getpid(), signal.SIGABRT)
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
        self.assertEqual(data["counts"], {"report": 1, "timeout": 0, "killed": 0, "exit": 0, "clean": 1})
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

    def test_report_counts_a_key_of_the_32_bit_upstream_build_as_upstream(self) -> None:
        # jerryscript-upstream32 is the upstream code in a 32-bit build with
        # the system allocator: its keys are keys of the upstream code
        self.write_input("a", "asan")
        self.run_build("jerryscript-upstream32")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(triage.main(["report", str(self.out)]), 0)
        data = json.loads((self.out / "report.json").read_text())
        (entry,) = data["keys"]
        self.assertEqual(entry["engine"], "jerryscript")
        self.assertTrue(entry["upstream"])

    def test_report_gives_the_other_build_outcome_of_a_key(self) -> None:
        # Each input gives the heap overflow on the campaign build. On the
        # upstream build, one input gives a report with other frames (renamed
        # functions), one runs past the time limit, and one exits with an error.
        (self.reports / "renamed").write_text(ASAN.replace("ecma_string_copy", "ecma_string_copy_new"))
        for name in ("a", "b", "c"):
            self.write_input(name, "asan")
        self.run_build("jerryscript-campaign")
        self.write_input("a", "renamed")
        self.write_input("b", "sleep")
        self.write_input("c", "exit")
        self.run_build("jerryscript-upstream", "--timeout-ms", "300")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(triage.main(["report", str(self.out)]), 0)
        data = json.loads((self.out / "report.json").read_text())
        keys = {entry["key"]: entry for entry in data["keys"]}
        entry = keys["heap-buffer-overflow | ecma_string_copy < ecma_op_concat < vm_loop"]
        self.assertFalse(entry["upstream"])
        self.assertEqual(
            entry["other_builds"],
            {"jerryscript-upstream": {"other report": 1, "timeout": 1, "killed": 0, "exit": 1, "clean": 0}},
        )
        row = next(line for line in (self.out / "report.md").read_text().splitlines() if "ecma_string_copy <" in line)
        self.assertIn("| no (jerryscript-upstream: other report 1, timeout 1, exit 1) |", row)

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


# A fake target for the minimizer: an input with "BUG" and "KEEP" gives the
# ASan report, an input with only "BUG" gives the assertion, and any other
# input ends with no report
MIN_TARGET = """\
import os, signal, sys
from pathlib import Path
data = Path(sys.argv[1]).read_bytes()
name = "asan" if b"BUG" in data and b"KEEP" in data else ("assert" if b"BUG" in data else "")
if not name:
    sys.exit(0)
sys.stderr.write(Path(sys.argv[2], name).read_text())
sys.stderr.flush()
os.kill(os.getpid(), signal.SIGABRT)
"""

ASAN_KEY = "heap-buffer-overflow | ecma_string_copy < ecma_op_concat < vm_loop"


class MinimizeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="gm-triage-min-"))
        self.addCleanup(shutil.rmtree, self.dir)
        self.reports = self.dir / "reports"
        self.reports.mkdir()
        (self.reports / "asan").write_text(ASAN)
        (self.reports / "assert").write_text(LIBC_ASSERT)
        self.target = self.dir / "target.py"
        self.target.write_text(MIN_TARGET)
        self.input = self.dir / "crash"
        self.out = self.dir / "small"

    def minimize(self, content: bytes, *extra: str) -> tuple:
        self.input.write_bytes(content)
        cmd = [sys.executable, str(self.target), "@@", str(self.reports)]
        argv = ["minimize", str(self.input), str(self.out), "--timeout-ms", "2000", *extra, "--", *cmd]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = triage.main(argv)
        return status, out.getvalue(), err.getvalue()

    def test_minimize_keeps_the_key(self) -> None:
        noise = b"".join(b"let x%d = %d;\\n" % (i, i) for i in range(30))
        status, out, err = self.minimize(noise + b"call(BUG);\\n" + noise + b"KEEP\\n" + noise)
        self.assertEqual(status, 0, err)
        small = self.out.read_bytes()
        # Only the bytes that the key needs stay
        self.assertIn(b"BUG", small)
        self.assertIn(b"KEEP", small)
        self.assertLessEqual(len(small), 8)
        self.assertIn(f"key: {ASAN_KEY}", out)
        self.assertIn(f"size: {len(self.input.read_bytes())} -> {len(small)}", out)

    def test_minimize_takes_a_given_key(self) -> None:
        status, _, err = self.minimize(b"a BUG b KEEP c", "--key", ASAN_KEY)
        self.assertEqual(status, 0, err)
        self.assertIn(b"KEEP", self.out.read_bytes())

    def test_an_input_without_the_key_stops(self) -> None:
        status, _, err = self.minimize(b"a BUG b", "--key", ASAN_KEY)
        self.assertEqual(status, 1)
        self.assertIn("the input does not give the key", err)
        self.assertFalse(self.out.exists())
        status, _, err = self.minimize(b"nothing here")
        self.assertEqual(status, 1)
        self.assertIn("the input gives no report", err)

    def test_the_run_limit_keeps_a_good_result(self) -> None:
        noise = b"".join(b"line %d\\n" % i for i in range(40))
        status, out, err = self.minimize(noise + b"BUG KEEP\\n" + noise, "--max-runs", "3")
        self.assertEqual(status, 0, err)
        small = self.out.read_bytes()
        self.assertIn(b"BUG", small)
        self.assertIn(b"KEEP", small)
        self.assertIn("the run limit (3) stopped the minimization", out)


def write_archive(path: Path, members: dict) -> None:
    """Write a gzip tar archive with the files of MEMBERS ({name: bytes})."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(path, "w:gz") as archive:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))


def input_name(engine: str, data: bytes) -> str:
    return f"{engine}-{hashlib.sha256(data).hexdigest()[:16]}"


class CollectTest(unittest.TestCase):
    """The crash files of the campaign results below a folder (triage collect)."""

    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="gm-triage-collect-"))
        self.addCleanup(shutil.rmtree, self.dir)
        self.root = self.dir / "results"
        # Two JerryScript runs at two depths find the same file; one also has
        # a file of its own and the README of AFL++. A Ruby run finds the same
        # content. A Fuzzilli run and a folder with no target are skipped.
        write_archive(
            self.root / "a" / "js-status-1" / "crashes.tar.gz",
            {"crashes/id:000000,sig:11": b"same", "crashes/id:000001,sig:06": b"other", "crashes/README.txt": b"r"},
        )
        write_archive(self.root / "b" / "c" / "js-afl-dict-2" / "crashes.tar.gz", {"crashes/id:000000,sig:11": b"same"})
        (self.root / "b" / "c" / "versions.txt").write_text("harness: status\n")
        write_archive(self.root / "ruby-status-1" / "crashes.tar.gz", {"crashes/id:000000,sig:11": b"same"})
        write_archive(self.root / "js-fuzzilli-1" / "crashes.tar.gz", {"crashes/id:000000": b"f"})
        write_archive(self.root / "notes" / "crashes.tar.gz", {"crashes/id:000000": b"n"})

    def collect(self, *args: str) -> tuple:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = triage.main(["collect", str(self.root), *args])
        return status, out.getvalue()

    def test_collect_keeps_one_copy_of_each_content_with_its_runs(self) -> None:
        dest = self.dir / "inputs"
        status, out = self.collect(str(dest))
        self.assertEqual(status, 0)
        same_js, other_js = input_name("jerryscript", b"same"), input_name("jerryscript", b"other")
        same_rb = input_name("mruby", b"same")
        self.assertEqual(sorted(p.name for p in (dest / "jerryscript").iterdir()), sorted([same_js, other_js]))
        self.assertEqual([p.name for p in (dest / "mruby").iterdir()], [same_rb])
        self.assertEqual((dest / "jerryscript" / same_js).read_bytes(), b"same")
        sources = json.loads((dest / "sources.json").read_text())
        self.assertEqual(
            sources,
            {same_js: ["a/js-status-1", "b/c/js-afl-dict-2"], other_js: ["a/js-status-1"], same_rb: ["ruby-status-1"]},
        )
        self.assertIn("js-fuzzilli-1: a Fuzzilli or Nautilus run", out)
        self.assertIn("notes: no target engine for the run name notes; skip it", out)
        self.assertIn("4 crash files in 3 archives, 3 inputs; 2 archives skipped", out)

    def test_collect_takes_the_crash_files_of_a_resumed_run(self) -> None:
        # After a resume, the result keeps the crash files of the first start
        # in crashes/crashes.<time>/. A file of another kind gets a line.
        write_archive(
            self.root / "qjs-status-1" / "crashes.tar.gz",
            {
                "crashes/crashes.2026-12-13-09:48:29/id:000000,sig:06": b"first start",
                "crashes/id:000000,sig:06": b"second start",
                "crashes/README.txt": b"r",
                "crashes/notes.bin": b"n",
            },
        )
        dest = self.dir / "inputs"
        status, out = self.collect(str(dest))
        self.assertEqual(status, 0)
        names = sorted(p.name for p in (dest / "quickjs").iterdir())
        self.assertEqual(names, sorted([input_name("quickjs", b"first start"), input_name("quickjs", b"second start")]))
        self.assertIn("qjs-status-1: 1 other file in the archive (not an AFL++ crash file); skip it", out)
        self.assertNotIn("a/js-status-1: 1 other file", out)

    def test_collect_plan_lists_each_archive_and_writes_nothing(self) -> None:
        status, out = self.collect("--dry-run")
        self.assertEqual(status, 0)
        self.assertIn("== a/js-status-1\nrun: js-status-1\nengine: jerryscript\ntarget: harness\ncrash_files: 2\n", out)
        self.assertIn("== ruby-status-1\nrun: ruby-status-1\nengine: mruby\ntarget: harness\ncrash_files: 1\n", out)
        self.assertNotIn("== js-fuzzilli-1", out)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["results"])

    def test_collect_puts_the_crash_files_of_a_shell_run_apart(self) -> None:
        # A custom run used the shell of the engine. A mixed or afl-dict run
        # used the shell unless its campaign used the status harness
        # (versions.txt: harness: status). Their inputs run on the shell builds.
        write_archive(self.root / "old" / "js-custom-1" / "crashes.tar.gz", {"crashes/id:000000,sig:11": b"c"})
        write_archive(self.root / "old" / "qjs-mixed-1" / "crashes.tar.gz", {"crashes/id:000000,sig:11": b"m"})
        write_archive(self.root / "old" / "ruby-afl-dict-1" / "crashes.tar.gz", {"crashes/id:000000,sig:11": b"d"})
        write_archive(self.root / "new" / "qjs-mixed-1" / "crashes.tar.gz", {"crashes/id:000000,sig:11": b"h"})
        (self.root / "new" / "versions.txt").write_text("mutator_commit: x\nharness: status\n")
        dest = self.dir / "inputs"
        status, _ = self.collect(str(dest))
        self.assertEqual(status, 0)
        groups = {p.name: sorted(q.name for q in p.iterdir()) for p in dest.iterdir() if p.is_dir()}
        self.assertEqual(groups["jerryscript-shell"], [input_name("jerryscript-shell", b"c")])
        self.assertEqual(groups["quickjs-shell"], [input_name("quickjs-shell", b"m")])
        self.assertEqual(groups["mruby-shell"], [input_name("mruby-shell", b"d")])
        self.assertEqual(groups["quickjs"], [input_name("quickjs", b"h")])
        _, plan = self.collect("--dry-run")
        self.assertIn("== old/js-custom-1\nrun: js-custom-1\nengine: jerryscript\ntarget: shell\n", plan)
        self.assertIn("== new/qjs-mixed-1\nrun: qjs-mixed-1\nengine: quickjs\ntarget: harness\n", plan)

    def test_collect_skips_a_corrupt_archive(self) -> None:
        (self.root / "ruby-status-2").mkdir()
        (self.root / "ruby-status-2" / "crashes.tar.gz").write_bytes(b"not a gzip file")
        dest = self.dir / "inputs"
        status, out = self.collect(str(dest))
        self.assertEqual(status, 0)
        self.assertIn("ruby-status-2: the archive cannot be read", out)
        self.assertIn("4 crash files in 3 archives, 3 inputs; 3 archives skipped", out)

    def test_collect_plan_counts_no_inputs(self) -> None:
        # A plan reads no file content, so it gives no count of the inputs
        status, out = self.collect("--dry-run")
        self.assertEqual(status, 0)
        self.assertIn("[*] triage: 4 crash files in 3 archives; 2 archives skipped", out)

    def test_collect_needs_a_destination_or_the_plan(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            triage.main(["collect", str(self.root)])
        self.assertIn("DEST", err.getvalue())

    def test_report_copies_the_smallest_input_of_each_key(self) -> None:
        inputs = self.dir / "inputs"
        (inputs / "mruby").mkdir(parents=True)
        (inputs / "mruby" / "mruby-aaa").write_text("assert" + " " * 50)
        (inputs / "mruby" / "mruby-bbb").write_text("assert")
        reports = self.dir / "reports"
        reports.mkdir()
        (reports / "assert").write_text(LIBC_ASSERT)
        target = self.dir / "target.py"
        target.write_text(FAKE_TARGET)
        out = self.dir / "out"
        cmd = ["--", sys.executable, str(target), "@@", str(reports)]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(
                triage.main(["run", str(inputs / "mruby"), str(out), "--build", "mruby-campaign", *cmd]), 0
            )
            self.assertEqual(triage.main(["report", str(out), "--inputs", str(inputs)]), 0)
        self.assertEqual([p.name for p in (out / "inputs").iterdir()], ["mruby-bbb"])
        self.assertEqual((out / "inputs" / "mruby-bbb").read_text(), "assert")


if __name__ == "__main__":
    unittest.main()
