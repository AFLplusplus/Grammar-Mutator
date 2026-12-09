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
"""Run scripts in a Fuzzilli build of a target, as Fuzzilli does (REPRL).

Usage: python -m grammar_mutator.campaign.reprl check -- COMMAND...
       python -m grammar_mutator.campaign.reprl -h | --help

check     Start COMMAND (a Fuzzilli build of a JavaScript engine with its
          REPRL option) once, and run two scripts in it, one after the
          other. Both scripts declare the same global names with const,
          let, and class. The second script also fails if it sees a global
          of the first. Exit with 1 and name each problem if a script
          fails. Fuzzilli runs each program again to check its coverage,
          so a state that stays from one script to the next makes this
          check fail.

The protocol is the one of libreprl of Fuzzilli. The target writes "HELO"
on fd 101 and reads the answer on fd 100. For each script, the target reads
"exec" and the script size on fd 100. Then it reads the script from fd 102.
It writes its status (the exit code in the second byte) on fd 101.
"""

from __future__ import annotations

import contextlib
import os
import select
import struct
import subprocess
import sys
import tempfile
import time
from typing import IO

USAGE = (
    "usage: python -m grammar_mutator.campaign.reprl check -- COMMAND...\n"
    "       python -m grammar_mutator.campaign.reprl -h | --help"
)

# The file descriptors of the target (REPRL_CHILD_* of libreprl)
CHILD_CTRL_IN = 100
CHILD_CTRL_OUT = 101
CHILD_DATA_IN = 102
CHILD_DATA_OUT = 103

# The scripts of the check
CHECK_SCRIPTS = (
    "const v0 = 1; let v1 = [v0]; class C2 {} globalThis.v3 = v1;",
    (
        "const v0 = 1; let v1 = [v0]; class C2 {}\n"
        "if (typeof v3 !== 'undefined') throw new Error('the state of the last script stays');"
    ),
)


class ReprlError(Exception):
    """The target does not speak the protocol. The message tells the person."""


def read_exactly(fd: int, size: int, timeout_s: float, what: str) -> bytes:
    """Read SIZE bytes from FD within TIMEOUT_S seconds."""
    data = b""
    deadline = time.monotonic() + timeout_s
    while len(data) < size:
        left = deadline - time.monotonic()
        if left <= 0 or not select.select([fd], [], [], left)[0]:
            raise ReprlError(f"no answer from the target for {what} in {timeout_s} s")
        chunk = os.read(fd, size - len(data))
        if not chunk:
            raise ReprlError(f"the target stopped before {what}")
        data += chunk
    return data


def run_scripts(command: list, scripts: list, timeout_s: float = 10) -> list:
    """Run SCRIPTS one after another in one process of COMMAND.

    Return the exit status of each script.
    """
    with tempfile.TemporaryFile() as data_in, tempfile.TemporaryFile() as data_out:
        return run_with_channels(command, scripts, timeout_s, data_in, data_out)


def run_with_channels(command: list, scripts: list, timeout_s: float, data_in: IO, data_out: IO) -> list:
    """Run SCRIPTS in COMMAND with the data channels DATA_IN and DATA_OUT."""
    to_child_r, to_child_w = os.pipe()
    from_child_r, from_child_w = os.pipe()
    pairs = (
        (to_child_r, CHILD_CTRL_IN),
        (from_child_w, CHILD_CTRL_OUT),
        (data_in.fileno(), CHILD_DATA_IN),
        (data_out.fileno(), CHILD_DATA_OUT),
    )

    def place_fds() -> None:
        # dup2 gives the target the numbers that it expects, as inheritable
        # copies; the originals close at exec
        for fd, target in pairs:
            os.dup2(fd, target)

    proc = subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=False,
        preexec_fn=place_fds,  # noqa: PLW1509 - the child runs no Python threads
    )
    os.close(to_child_r)
    os.close(from_child_w)
    try:
        helo = read_exactly(from_child_r, 4, timeout_s, "the HELO message")
        if helo != b"HELO":
            raise ReprlError(f"the target sent {helo!r}, not HELO")
        os.write(to_child_w, b"HELO")
        statuses = []
        for number, script in enumerate(scripts, 1):
            data = script.encode("utf-8")
            data_in.seek(0)
            data_in.truncate()
            data_in.write(data)
            data_in.flush()
            # The target reads from the shared file position
            data_in.seek(0)
            try:
                os.write(to_child_w, b"exec" + struct.pack("<Q", len(data)))
            except BrokenPipeError:
                raise ReprlError(f"the target stopped before script {number}") from None
            status = read_exactly(from_child_r, 4, timeout_s, f"script {number}")
            statuses.append((struct.unpack("<I", status)[0] >> 8) & 0xFF)
        return statuses
    finally:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        proc.wait()
        os.close(to_child_w)
        os.close(from_child_r)


def check(command: list, scripts: tuple = CHECK_SCRIPTS, timeout_s: float = 10) -> list:
    """Return the problems of the check of COMMAND, or an empty list."""
    statuses = run_scripts(command, list(scripts), timeout_s)
    return [
        f"script {number} of the check failed with status {status}"
        for number, status in enumerate(statuses, 1)
        if status != 0
    ]


def main(argv: list) -> int:
    if argv[:1] in (["-h"], ["--help"]):
        print(USAGE)
        return 0
    if argv[:2] != ["check", "--"] or len(argv) < 3:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        problems = check(argv[2:])
    except (ReprlError, OSError) as exc:
        print(f"reprl: {exc}", file=sys.stderr)
        return 1
    for problem in problems:
        print(f"reprl: {argv[2]}: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
