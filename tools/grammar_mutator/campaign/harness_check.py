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
"""Check the sample harnesses of the campaign (campaign/harness/).

Usage: python -m grammar_mutator.campaign.harness_check TARGET HARNESS ENGINE

TARGET is jerry (HARNESS: jerry-status, ENGINE: the jerry shell), mruby
(HARNESS: mruby-status, ENGINE: mruby), qjs (HARNESS: qjs-status, ENGINE:
qjs), or v8 (HARNESS: v8-status; ENGINE is not used, because the image has
no V8 shell: give -). The module makes a status segment as the mutator does, runs the harness
on small files, and checks the record and the exit code. It also checks that
the harness and the engine give the same exit code. The campaign image runs
it after the build of each harness. The exit code is 0 if all checks pass.
"""

from __future__ import annotations

import ctypes
import os
import struct
import subprocess
import sys
import tempfile
from typing import Callable, NamedTuple

GM_STATUS_ENV = "GRAMMAR_MUTATOR_STATUS_SHM_ID"
GM_STATUS_MAGIC = 0x31534D47
NONE, OK, SYNTAX, ERROR, OTHER = range(5)
STOP_NONE = 0xFFFFFFFF
# The error classes: jerry_error_t of JerryScript. qjs-status uses the same
# numbers, and 9 for InternalError.
ERROR_NONE, ERROR_COMMON, ERROR_RANGE, ERROR_REFERENCE, ERROR_SYNTAX, ERROR_TYPE = 0, 1, 3, 4, 5, 6
ERROR_INTERNAL = 9
# The error classes of mruby-status.c (the index in error_classes plus 1)
MRB_NONE, MRB_SYNTAX, MRB_SCRIPT, MRB_NO_METHOD, MRB_RUNTIME, MRB_EXCEPTION = 0, 1, 3, 4, 7, 22
MRB_STANDARD = 19

IPC_PRIVATE, IPC_CREAT, IPC_RMID = 0, 0o1000, 0

libc = ctypes.CDLL(None, use_errno=True)
libc.shmat.restype = ctypes.c_void_p
libc.shmat.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
libc.shmdt.argtypes = [ctypes.c_void_p]


class Segment:
    def __init__(self) -> None:
        self.id = libc.shmget(IPC_PRIVATE, 4096, IPC_CREAT | 0o600)
        if self.id < 0:
            raise OSError(ctypes.get_errno(), "shmget")
        self.addr = libc.shmat(self.id, None, 0)
        if self.addr in (None, ctypes.c_void_p(-1).value):
            raise OSError(ctypes.get_errno(), "shmat")
        ctypes.memmove(self.addr, struct.pack("<6I", GM_STATUS_MAGIC, 1, 0, 0, 0, 0), 24)

    def read(self) -> tuple:
        """The result, error, and stop of the record; then clear them as the
        mutator does, so that a run with no report reads (NONE, 0, STOP_NONE)."""
        _, _, _, result, error, stop = struct.unpack("<6I", ctypes.string_at(self.addr, 24))
        ctypes.memmove(self.addr + 12, struct.pack("<3I", NONE, 0, STOP_NONE), 12)
        return result, error, stop

    def close(self) -> None:
        libc.shmdt(ctypes.c_void_p(self.addr))
        libc.shmctl(self.id, IPC_RMID, None)


class Checker:
    """Print the result of each check and count the failures."""

    def __init__(self) -> None:
        self.failures = 0

    def check(self, name: str, got: object, want: object) -> None:
        if got != want:
            self.failures += 1
            print(f"FAIL {name}: got {got!r}, want {want!r}")
        else:
            print(f"ok   {name}")


def write(folder: str, name: str, data: bytes) -> str:
    path = os.path.join(folder, name)
    with open(path, "wb") as handle:
        handle.write(data)
    return path


def run(cmd: list, env: dict) -> int:
    proc = subprocess.run(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30, check=False)
    return proc.returncode


# A case: its name, its files (None is a path that does not exist), and the
# record and the exit code that it must give
Case = Callable[[str, list, int, int, int, int], None]
# Another case: its name and the data of a file that only must not crash the
# harness
Other = Callable[[str, bytes], None]


def jerry_cases(case: Case, other: Other) -> None:
    text = b"print(1)\n"
    case("ok", [text], OK, ERROR_NONE, len(text), 0)

    text = b"var a = 1;\nvar b = (;\n"
    # JerryScript gives line 2, column 10: the ";"
    case("parse error", [text], SYNTAX, ERROR_SYNTAX, len(b"var a = 1;\nvar b = ("), 1)

    text = b"function f() {\n  null.p;\n}\nf();\n"
    case("error in a function", [text], ERROR, ERROR_TYPE, text.index(b"null"), 1)

    # A parse error has an exact column, so it checks the count of
    # columns over characters of two and three bytes
    text = "var s = '\u00e9\u20ac'; var b = (;\n".encode()
    case("multi-byte characters before the error", [text], SYNTAX, ERROR_SYNTAX, text.rindex(b";"), 1)

    # A run error gets the first location that JerryScript keeps on
    # the line of the throw: here the "s" of the earlier statement
    # "var s = 1", not "null"
    text = b"function f() { var s = 1; null.p; }\nf();\n"
    case("run error after a statement on the same line", [text], ERROR, ERROR_TYPE, text.index(b"s = 1"), 1)

    # Two tabs go to columns 9 and 17 in JerryScript. A parse error has
    # an exact column, so this checks the tab model.
    text = b"\t\tvar b = (;\n"
    case("tabs before the error", [text], SYNTAX, ERROR_SYNTAX, text.index(b";"), 1)

    text = b"function f() {\r\n  null.p;\r\n}\r\nf();\r\n"
    case("CR LF line ends", [text], ERROR, ERROR_TYPE, text.index(b"null"), 1)

    case(
        "report on the last file",
        [b"var shim = 1;\n", b"function g() { zz; }\ng();\n"],
        ERROR,
        ERROR_REFERENCE,
        len(b"function g() { "),
        1,
    )

    # The common work gives no report (the fork server has not started)
    case("error in an earlier file", [b"zz;\n", b"print(1)\n"], NONE, ERROR_NONE, STOP_NONE, 1)

    case("thrown value that is not an error", [b"throw 5;\n"], ERROR, ERROR_NONE, 0, 1)

    case("rejected promise", [b"Promise.reject(1);\n"], OK, ERROR_NONE, len(b"Promise.reject(1);\n"), 0)

    # The engine takes only valid UTF-8 (the shell checks each file first:
    # jerry-ext/util/sources.c), so text that is not valid UTF-8 is a
    # syntax error with no location, as in the shell
    case("invalid UTF-8", [b"var a = '\xff\xfe';\n"], SYNTAX, ERROR_SYNTAX, STOP_NONE, 1)

    # Bytes that are not valid JavaScript text: a result, no crash
    other("NUL byte", b"var a = 1;\x00\n")


def mruby_cases(case: Case, other: Other) -> None:
    text = b"puts 1\n"
    case("ok", [text], OK, MRB_NONE, len(text), 0)

    # mruby gives line 2, column 5: the lexer read the ")"
    text = b"a = 1\nb = )\n"
    case("parse error", [text], SYNTAX, MRB_SYNTAX, text.index(b")"), 1)

    # The column counts bytes: here characters of two and three bytes
    text = "s = '\u00e9\u20ac'; b = )\n".encode()
    case("multi-byte characters before the error", [text], SYNTAX, MRB_SYNTAX, text.index(b")"), 1)

    # A tab is one byte of the column
    text = b"\t\tb = )\n"
    case("tabs before the error", [text], SYNTAX, MRB_SYNTAX, text.index(b")"), 1)

    # At the end of the file, the error is after the last byte
    text = b"x = 1 +\n"
    case("parse error at the end of the file", [text], SYNTAX, MRB_SYNTAX, len(text), 1)

    # The parser accepts 32 parameters, but the code generator does not
    # ("too many formal arguments"): a ScriptError with no location
    text = ("def f(" + ",".join(f"a{i}" for i in range(32)) + "); end\n").encode()
    case("code generation error", [text], SYNTAX, MRB_SCRIPT, STOP_NONE, 1)

    # A run error gets the start of the line of the innermost frame
    text = b"def f\n  nil.p\nend\nf\n"
    case("error in a method", [text], ERROR, MRB_NO_METHOD, text.index(b"  nil"), 1)

    text = b"def f\r\n  nil.p\r\nend\r\nf\r\n"
    case("CR LF line ends", [text], ERROR, MRB_NO_METHOD, text.index(b"  nil"), 1)

    text = b"x = 1\nraise 'x'\n"
    case("raise of a message", [text], ERROR, MRB_RUNTIME, text.index(b"raise"), 1)

    text = b"raise Exception, 'x'\n"
    case("exception that is not a StandardError", [text], ERROR, MRB_EXCEPTION, 0, 1)

    # A SyntaxError of eval is an error of the run, not of the parse
    text = b'eval("1 +")\n'
    case("syntax error at run time", [text], ERROR, MRB_SYNTAX, 0, 1)

    # The mruby of the image has no mruby-exit gem: exit is an undefined
    # method there. A build with the gem fails this case.
    text = b"puts 1\nexit 3\n"
    case("exit without the mruby-exit gem", [text], ERROR, MRB_NO_METHOD, text.index(b"exit"), 1)

    text = b"begin\n  raise 'x'\nrescue\nend\n"
    case("rescued exception", [text], OK, MRB_NONE, len(text), 0)

    text = b"def g; zz; end\ng\n"
    case("report on the last file", [b"x = 1\n", text], ERROR, MRB_NO_METHOD, 0, 1)

    # As with "mruby -r", each file has its own top-level local variables
    case("own local variables of each file", [b"x = 1\n", b"p x\n"], ERROR, MRB_NO_METHOD, 0, 1)

    # The common work gives no report (the fork server has not started)
    case("error in an earlier file", [b"zz\n", b"puts 1\n"], NONE, MRB_NONE, STOP_NONE, 1)
    case("parse error in an earlier file", [b"b = )\n", b"puts 1\n"], NONE, MRB_NONE, STOP_NONE, 1)

    # The program removes the constant of an error class, and the garbage
    # collection then runs: the harness keeps its own reference to each error
    # class, so it does not read a freed class
    other("removed constant of an error class", b"NoMethodError = 2\nGC.start\nnil.zz\n")

    # The harness removes the methods that make a child process or send a
    # signal: afl-fuzz cannot stop a child of a run, and IO.popen("-") gives a
    # child that runs the rest of the input. Each case has an earlier file, so
    # that the check does not compare the exit code with mruby, which has the
    # methods.
    text = b"IO.popen('-')\n"
    case("IO.popen gives no child process", [b"x = 1\n", text], ERROR, MRB_NO_METHOD, 0, 1)
    text = b"`true`\n"
    case("backquotes give no child process", [b"x = 1\n", text], ERROR, MRB_NO_METHOD, 0, 1)
    # mruby-process (in the default build of the mruby head, not of 4.0.0)
    # has the Process methods. Each is a module function: also a private
    # instance method of Process, which a program can reach with "include
    # Process". The campaign image has mruby 4.0.0, so only a check with a
    # build of the head tests this part.
    text = (
        b"%i[fork __fork exec spawn __spawn kill].each do |m|\n"
        b"  next unless Object.const_defined?(:Process)\n"
        b"  raise m.to_s if Process.respond_to?(m, true)\n"
        b"  raise m.to_s if Process.method_defined?(m) || Process.private_method_defined?(m)\n"
        b"end\n"
        b"%i[` fork exec spawn system].each do |m|\n"
        b"  raise m.to_s if Kernel.respond_to?(m, true) || Object.new.respond_to?(m, true)\n"
        b"end\n"
    )
    case("no method that makes a process", [b"x = 1\n", text], OK, MRB_NONE, len(text), 0)

    # A write to a pipe with no reader raises Errno::EPIPE (a StandardError),
    # not the end of the process by SIGPIPE: the harness ignores the signal,
    # as CRuby does. mruby does not, so the case has an earlier file.
    text = b"r, w = IO.pipe\nr.close\nw.write('x' * 100000)\n"
    case("write to a closed pipe", [b"x = 1\n", text], ERROR, MRB_STANDARD, text.index(b"w.write"), 1)

    # Bytes that are not valid Ruby text: a result, no crash
    other("NUL byte", b"a = 1\x00\n")
    other("invalid UTF-8", b"a = '\xff\xfe'\n")


def qjs_cases(case: Case, other: Other) -> None:
    # QuickJS gives no column, so the stop of an error is STOP_NONE
    text = b"print(1)\n"
    case("ok", [text], OK, ERROR_NONE, len(text), 0)

    case("parse error", [b"var a = 1;\nvar b = (;\n"], SYNTAX, ERROR_SYNTAX, STOP_NONE, 1)

    # Each file is a script, also if it starts with "import"
    case("import in a script", [b'import x from "y";\n'], SYNTAX, ERROR_SYNTAX, STOP_NONE, 1)

    case("error in a function", [b"function f() {\n  null.p;\n}\nf();\n"], ERROR, ERROR_TYPE, STOP_NONE, 1)

    # Only the compile step gives a syntax result. The run can also throw
    # a SyntaxError.
    case("SyntaxError of the run", [b'JSON.parse("{");\n'], ERROR, ERROR_SYNTAX, STOP_NONE, 1)

    case("full stack", [b"function f() { f(); }\nf();\n"], ERROR, ERROR_INTERNAL, STOP_NONE, 1)

    # The class comes from the prototype chain, not from the name
    case("subclass", [b'class E extends RangeError {}\nthrow new E("x");\n'], ERROR, ERROR_RANGE, STOP_NONE, 1)
    text = b'var e = new TypeError("x");\ne.name = "SyntaxError";\nthrow e;\n'
    case("changed name", [text], ERROR, ERROR_TYPE, STOP_NONE, 1)
    text = b'var e = new Error("x");\nObject.setPrototypeOf(e, null);\nthrow e;\n'
    case("error without a prototype", [text], ERROR, ERROR_COMMON, STOP_NONE, 1)
    # The trap of a proxy in the chain throws while the harness reads the
    # chain
    text = (
        b'var e = new Error("x");\n'
        b"Object.setPrototypeOf(e, new Proxy({}, { getPrototypeOf() { throw 1; } }));\n"
        b"throw e;\n"
    )
    case("proxy in the prototype chain", [text], ERROR, ERROR_COMMON, STOP_NONE, 1)

    case(
        "report on the last file",
        [b"var shim = 1;\n", b"function g() { zz; }\ng();\n"],
        ERROR,
        ERROR_REFERENCE,
        STOP_NONE,
        1,
    )

    case("error in an earlier file", [b"zz;\n", b"print(1)\n"], OTHER, ERROR_REFERENCE, STOP_NONE, 1)
    case("parse error in an earlier file", [b"var b = (;\n", b"print(1)\n"], OTHER, ERROR_SYNTAX, STOP_NONE, 1)
    case("file that cannot be read", [None], OTHER, ERROR_NONE, STOP_NONE, 1)

    case("thrown value that is not an error", [b"throw 5;\n"], ERROR, ERROR_NONE, STOP_NONE, 1)

    case("rejected promise", [b"Promise.reject(1);\n"], OK, ERROR_NONE, len(b"Promise.reject(1);\n"), 0)

    # The jobs run after the last file, as in qjs. std.exit() in a job ends
    # the process with its code, before the harness can report.
    text = b'import("std").then(function (s) { s.exit(3); });\n'
    case("exit in a job", [text], NONE, ERROR_NONE, STOP_NONE, 3)

    # Bytes that are not valid JavaScript text: a result, no crash
    other("NUL byte", b"var a = 1;\x00\n")
    other("invalid UTF-8", b"var a = '\xff\xfe';\n")


def v8_cases(case: Case, other: Other) -> None:
    # V8 gives no column either, so the stop of an error is STOP_NONE. The
    # error classes have the numbers of qjs-status.
    text = b"print(1)\n"
    case("ok", [text], OK, ERROR_NONE, len(text), 0)
    case("parse error", [b"var a = 1;\nvar b = (;\n"], SYNTAX, ERROR_SYNTAX, STOP_NONE, 1)
    case("error in a function", [b"function f() {\n  null.p;\n}\nf();\n"], ERROR, ERROR_TYPE, STOP_NONE, 1)
    case("thrown value that is not an error", [b"throw 5;\n"], ERROR, ERROR_NONE, STOP_NONE, 1)
    case(
        "report on the last file",
        [b"var shim = 1;\n", b"function g() { zz; }\ng();\n"],
        ERROR,
        ERROR_REFERENCE,
        STOP_NONE,
        1,
    )
    case("error in an earlier file", [b"zz;\n", b"print(1)\n"], OTHER, ERROR_REFERENCE, STOP_NONE, 1)

    # The intrinsics of the seed tool run (v8-natives.h). The shim makes
    # __v8native a no-op, as shims.js does: only the rewrite of the harness
    # gives the object of %GetUndetectable(), which is not undefined.
    shim = b"var __v8native = function () { return function () {}; };\n"
    text = b'var u = __v8native("GetUndetectable")();\nif (u === undefined) throw new Error("no intrinsic");\n'
    case("intrinsic of the seed tool", [shim, text], OK, ERROR_NONE, len(text), 0)
    # The intrinsics of the test suites that force an optimization run with
    # no error (the case above shows that the harness gives the intrinsics)
    text = (
        b"function f(a) { return a + 1; }\n"
        b'__v8native("PrepareFunctionForOptimization")(f);\nf(1);\n'
        b'__v8native("OptimizeFunctionOnNextCall")(f);\nif (f(2) !== 3) throw new Error("x");\n'
    )
    case("optimization intrinsics run", [shim, text], OK, ERROR_NONE, len(text), 0)
    # With --fuzzing, an intrinsic that is not on the fuzzing list gives
    # undefined, not a syntax error
    text = b'if (__v8native("NoSuchIntrinsic")(1) !== undefined) throw new Error("x");\n'
    case("unknown intrinsic gives undefined", [shim, text], OK, ERROR_NONE, len(text), 0)

    # Bytes that are not valid JavaScript text: a result, no crash
    other("NUL byte", b"var a = 1;\x00\n")


def v8_command(_engine: str, _paths: list) -> None:
    """The image has no V8 shell, so no case compares an exit code."""


def jerry_command(engine: str, paths: list) -> list:
    """The jerry shell runs its files in order."""
    return [engine, *paths]


def mruby_command(engine: str, paths: list) -> list | None:
    """mruby runs one program file, so there is no command for more files."""
    return [engine, *paths] if len(paths) == 1 else None


def qjs_command(engine: str, paths: list) -> list:
    """qjs runs only its first file argument; the earlier files come with -I.

    --script turns off the module detection of qjs, as in the harness.
    """
    includes = [arg for path in paths[:-1] for arg in ("-I", path)]
    return [engine, "--script", *includes, paths[-1]]


class Target(NamedTuple):
    """A harness and the engine that it copies."""

    # The command of the engine for a list of files, or None if the engine
    # cannot run these files as the harness does
    command: Callable[[str, list], list | None]
    cases: Callable[[Case, Other], None]
    # True if the stop of an error can be STOP_NONE
    stop_none: bool
    # The file name suffix of the test files
    suffix: str


TARGETS = {
    "jerry": Target(command=jerry_command, cases=jerry_cases, stop_none=False, suffix=".js"),
    "mruby": Target(command=mruby_command, cases=mruby_cases, stop_none=False, suffix=".rb"),
    "qjs": Target(command=qjs_command, cases=qjs_cases, stop_none=True, suffix=".js"),
    "v8": Target(command=v8_command, cases=v8_cases, stop_none=True, suffix=".js"),
}


def main(argv: list) -> int:
    if len(argv) != 4 or argv[1] not in TARGETS:
        print(__doc__, file=sys.stderr)
        return 2
    name, harness, engine = argv[1], argv[2], argv[3]
    target = TARGETS[name]
    checker = Checker()
    check = checker.check
    seg = Segment()
    env = dict(os.environ, **{GM_STATUS_ENV: str(seg.id)})
    try:
        with tempfile.TemporaryDirectory() as tmp:

            def file_name(case_name: str, index: int) -> str:
                return f"{case_name.replace(' ', '-')}-{index}{target.suffix}"

            def same_code(case_name: str, paths: list, code: int) -> None:
                command = target.command(engine, paths)
                if command is not None:
                    check(f"{case_name}: same exit code as {name}", run(command, env), code)

            def case(case_name: str, files: list, result: int, error: int, stop: int, code: int) -> None:
                paths = [
                    os.path.join(tmp, "missing" + target.suffix)
                    if data is None
                    else write(tmp, file_name(case_name, i), data)
                    for i, data in enumerate(files)
                ]
                got_code = run([harness, *paths], env)
                got = seg.read()
                check(f"{case_name}: record", got, (result, error, stop))
                check(f"{case_name}: exit code", got_code, code)
                same_code(case_name, paths, code)

            def other(case_name: str, data: bytes) -> None:
                path = write(tmp, file_name(case_name, 0), data)
                code = run([harness, path], env)
                result, _, stop = seg.read()
                check(f"{case_name}: a result", result in (OK, SYNTAX, ERROR), True)
                in_input = stop <= len(data) or (target.stop_none and stop == STOP_NONE)
                check(f"{case_name}: stop in the input", in_input, True)
                check(f"{case_name}: no signal", code in (0, 1), True)
                same_code(case_name, [path], code)

            target.cases(case, other)

            # Without the variable, the harness runs as the engine
            path = write(tmp, "no-channel" + target.suffix, b"print(1)\n")
            plain = {k: v for k, v in os.environ.items() if k != GM_STATUS_ENV}
            check("no channel: exit code", run([harness, path], plain), 0)
            check("no channel: no record", seg.read()[0], NONE)
    finally:
        seg.close()
    print(f"{checker.failures} failures")
    return 1 if checker.failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
