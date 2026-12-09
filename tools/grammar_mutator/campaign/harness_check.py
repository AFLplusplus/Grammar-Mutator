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
"""Check a sample harness of campaign/harness/.

Usage: python -m grammar_mutator.campaign.harness_check jerry JERRY_STATUS JERRY
       python -m grammar_mutator.campaign.harness_check mruby MRUBY_STATUS MRUBY

The module makes a status segment as the mutator does, runs the harness
(jerry-status.c or mruby-status.c) on small files, and checks the record and
the exit code. It also checks that the harness and the target command (the
jerry shell or mruby) give the same exit code. The campaign image runs it
after the build of each harness. The exit code is 0 if all checks pass.
"""

import ctypes
import os
import struct
import subprocess
import sys
import tempfile

GM_STATUS_ENV = "GRAMMAR_MUTATOR_STATUS_SHM_ID"
GM_STATUS_MAGIC = 0x31534D47
NONE, OK, SYNTAX, ERROR, OTHER = range(5)
STOP_NONE = 0xFFFFFFFF
# jerry_error_t
ERROR_NONE, ERROR_REFERENCE, ERROR_SYNTAX, ERROR_TYPE = 0, 4, 5, 6
# The error classes of mruby-status.c (the index in error_classes plus 1)
MRB_NONE, MRB_SYNTAX, MRB_SCRIPT, MRB_NO_METHOD, MRB_RUNTIME, MRB_EXCEPTION = 0, 1, 3, 4, 7, 22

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
        """The result, error, and stop of the record; then clear the result."""
        _, _, _, result, error, stop = struct.unpack("<6I", ctypes.string_at(self.addr, 24))
        ctypes.memmove(self.addr + 12, struct.pack("<I", NONE), 4)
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


def jerry_cases(case, other) -> None:
    """The cases of jerry-status. CASE(name, files, result, error, stop,
    code) runs one case; OTHER(name, data) runs a file that only must not
    crash the harness."""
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

    case("error in an earlier file", [b"zz;\n", b"print(1)\n"], OTHER, ERROR_REFERENCE, STOP_NONE, 1)

    case("thrown value that is not an error", [b"throw 5;\n"], ERROR, ERROR_NONE, 0, 1)

    case("rejected promise", [b"Promise.reject(1);\n"], OK, ERROR_NONE, len(b"Promise.reject(1);\n"), 0)

    # Bytes that are not valid JavaScript text: a result, no crash
    other("NUL byte", b"var a = 1;\x00\n")
    other("invalid UTF-8", b"var a = '\xff\xfe';\n")


def mruby_cases(case, other) -> None:
    """The cases of mruby-status, as jerry_cases gives them."""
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

    case("error in an earlier file", [b"zz\n", b"puts 1\n"], OTHER, MRB_NO_METHOD, STOP_NONE, 1)
    case("parse error in an earlier file", [b"b = )\n", b"puts 1\n"], OTHER, MRB_SYNTAX, STOP_NONE, 1)

    # Bytes that are not valid Ruby text: a result, no crash
    other("NUL byte", b"a = 1\x00\n")
    other("invalid UTF-8", b"a = '\xff\xfe'\n")


# The cases of each target, the file name suffix, and whether the target
# command runs more than one file (mruby runs one program file)
TARGETS = {"jerry": (jerry_cases, ".js", True), "mruby": (mruby_cases, ".rb", False)}


def main(argv: list) -> int:
    if len(argv) != 4 or argv[1] not in TARGETS:
        print(__doc__, file=sys.stderr)
        return 2
    cases, suffix, many_files = TARGETS[argv[1]]
    harness, target = argv[2], argv[3]
    checker = Checker()
    check = checker.check
    seg = Segment()
    env = dict(os.environ, **{GM_STATUS_ENV: str(seg.id)})
    try:
        with tempfile.TemporaryDirectory() as tmp:

            def case(name: str, files: list, result: int, error: int, stop, code: int) -> None:
                paths = [write(tmp, f"{name.replace(' ', '-')}-{i}{suffix}", data) for i, data in enumerate(files)]
                got_code = run([harness, *paths], env)
                got = seg.read()
                check(f"{name}: record", got, (result, error, stop))
                check(f"{name}: exit code", got_code, code)
                if len(paths) == 1 or many_files:
                    check(f"{name}: same exit code as the target", run([target, *paths], env), code)

            def other(name: str, data: bytes) -> None:
                path = write(tmp, name.replace(" ", "-") + suffix, data)
                code = run([harness, path], env)
                result, _, stop = seg.read()
                check(f"{name}: a result", result in (OK, SYNTAX, ERROR), True)
                check(f"{name}: stop in the input", stop <= len(data), True)
                check(f"{name}: no signal", code in (0, 1), True)
                check(f"{name}: same exit code as the target", run([target, path], env), code)

            cases(case, other)

            # Without the variable, the harness runs as the target
            path = write(tmp, "no-channel" + suffix, b"print(1)\n")
            plain = {k: v for k, v in os.environ.items() if k != GM_STATUS_ENV}
            check("no channel: exit code", run([harness, path], plain), 0)
            check("no channel: no record", seg.read()[0], NONE)
    finally:
        seg.close()
    print(f"{checker.failures} failures")
    return 1 if checker.failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
