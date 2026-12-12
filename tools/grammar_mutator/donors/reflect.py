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
"""Make donor snippets: small calls of the builtins of a target, by reflection.

Usage: python -m grammar_mutator.donors.reflect LANGUAGE OUT --cmd CMD
           [--limit N] [--operator-limit N] [--text-limit N] [--timeout SECONDS]

LANGUAGE is javascript or ruby. CMD is the command line of the target, with
{script} in the place of the script file, for example
"stdbuf -oL /opt/harness/jerry-status shims.js {script}". The tool runs the
reflection script of the language (reflect.js or reflect.rb, next to this
file) in the target. The script lists the global objects, their constructors,
and the methods of each prototype or class, makes receivers, and tests each
call. A snippet is one expression statement that holds its receiver, and that
ran with no error in the target.

For JavaScript, the tool also makes operator snippets: one expression for
each operator form of the language, with the values of the argument pool.

The tool also makes calls with result texts as arguments. It collects the
text results of the kept calls, selects at most TEXT_COUNT of them, and
evaluates their calls again in a later start: a text that changes is left
out. Then each function, method, and setter gets one candidate for each
text. A candidate is kept if the same call with "abc" fails or gives another
result.

The tool writes one file for each snippet to OUT (00000.js, 00001.js, ...
for the calls, operator-00000.js, ... for the operators, text-00000.js, ...
for the calls with texts) and the file summary.json. OUT must be empty or
must not exist. The tool writes only below OUT, and it removes its work
folder at the end.

The target runs the candidates in steps of STEP candidates, each with the
time limit SECONDS. If the target stops (a signal, an exit with no end line,
or the time limit), the tool finds the probe or the candidate that stopped
it, leaves it out, counts it, and starts the target again. The target must
write each output line at once (for example with stdbuf -oL), so that its
last line names a probe that stopped it. See doc/donor-snippets.md.

The script calls each function that it finds, so the target must be an
engine build in a sandbox (for example a fuzzing harness in a container), not
a full runtime on a host such as plain node.

The tool prints one line NAME=VALUE for each count of summary.json.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from grammar_mutator.seeds.javascript import CliError, _check_empty, engine_template

SUMMARY = "summary.json"
# The work folder below OUT: the script file of each start, and the current
# folder of the target
WORK_FOLDER = ".reflect-work"
DEFAULT_LIMIT = 6000
DEFAULT_OPERATOR_LIMIT = 2000
DEFAULT_TEXT_LIMIT = 3000
# The selection of the result texts: a text of 1 to TEXT_MAX_LENGTH
# printable ASCII characters, at most TEXT_PER_GROUP texts of each group, and
# at most TEXT_COUNT texts in all
TEXT_MAX_LENGTH = 100
TEXT_PER_GROUP = 3
TEXT_COUNT = 300
# The second evaluation of the calls of the selected texts starts at least
# CHECK_GAP seconds after the first evaluation, so that a text of the clock
# changes
CHECK_GAP = 1.0
DEFAULT_TIMEOUT = 5.0
# The candidates of one start of the target. One stop loses the work of at
# most one step, and the probes of each start take a small part of the time.
STEP = 2000
# REFLECT_FROM and REFLECT_TO of a start that only counts the candidates: the
# script makes each candidate, tests none, and prints @@CANDIDATES
COUNT_START = 2**31 - 1
# The largest number of starts in a row with no progress, and the largest
# number of skipped probes. A start makes progress if it shows a candidate
# past all earlier ones, gives the number of candidates when it is not
# known, adds a probe to the skip list, or tests a candidate alone (or leaves
# it out). A start that is tried again after a time-out gives no progress. A
# broken target reaches one of the limits, and the run stops with an error.
# A probe that goes to the skip list after the first result starts the
# collection again from candidate 0, at most MAX_SKIPPED_PROBES times.
MAX_FRUITLESS_STARTS = 20
MAX_SKIPPED_PROBES = 1000
# The causes of a stop of the target
STOP_CAUSES = ("crash", "abort", "timeout", "exit")

# An output line of a reflection script. A candidate can print text with no
# newline, so the line can start with that text.
MARKER = re.compile(r"@@(PROBE|POOL|TRY|KEEP|TEXT|THROW|SAME|CANDIDATES|DONE)(?: (.*))?$")


class ReflectError(Exception):
    """The target gives no result that the tool can use."""


@dataclass(frozen=True)
class Mode:
    """The candidates of the script: "calls" (the calls of the builtins),
    "ops" (the operators of the language), "check" (only the calls of the
    numbers PICKS, with the new numbers 0, 1, ...), or "texts" (the calls
    with each of TEXTS as the argument)."""

    name: str = "calls"
    texts: tuple[str, ...] = ()
    picks: tuple[int, ...] = ()


CALLS = Mode()


def javascript_prelude(start: int, end: int, skip: list[str], mode: Mode = CALLS) -> str:
    return (
        f"var REFLECT_FROM = {start};\nvar REFLECT_TO = {end};\nvar REFLECT_SKIP = {json.dumps(skip)};\n"
        f"var REFLECT_MODE = {json.dumps(mode.name)};\nvar REFLECT_TEXTS = {json.dumps(list(mode.texts))};\n"
        f"var REFLECT_PICK = {json.dumps(list(mode.picks))};\n"
    )


def ruby_string(text: str) -> str:
    """A Ruby string literal in single quotes: no interpolation."""
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def ruby_prelude(start: int, end: int, skip: list[str], mode: Mode = CALLS) -> str:
    items = ", ".join(ruby_string(label) for label in skip)
    return (
        f"REFLECT_FROM = {start}\nREFLECT_TO = {end}\nREFLECT_SKIP = [{items}]\n"
        f"REFLECT_MODE = {ruby_string(mode.name)}\n"
        f"REFLECT_TEXTS = [{', '.join(ruby_string(text) for text in mode.texts)}]\n"
        f"REFLECT_PICK = {json.dumps(list(mode.picks))}\n"
    )


@dataclass(frozen=True)
class Language:
    extension: str
    script: str
    # The lines before the script: the first candidate to test, the first
    # candidate not to test, the probes not to do, and the mode
    prelude: Callable[[int, int, list[str], Mode], str]
    # True if the script has the mode "ops"
    operators: bool

    def script_text(self) -> str:
        """The reflection script, a data file next to this module."""
        return (Path(__file__).resolve().parent / self.script).read_text(encoding="utf-8")


LANGUAGES = {
    "javascript": Language("js", "reflect.js", javascript_prelude, operators=True),
    # The operators of Ruby are methods, so the calls have them
    "ruby": Language("rb", "reflect.rb", ruby_prelude, operators=False),
}


@dataclass
class Output:
    """The output of one start of the target."""

    tries: dict[int, tuple[str, str]] = field(default_factory=dict)
    results: dict[int, bool] = field(default_factory=dict)
    # The kept candidates whose result is a text, and the candidates whose
    # text does not change the result (@@SAME, not kept)
    texts: dict[int, str] = field(default_factory=dict)
    same: set[int] = field(default_factory=set)
    # The tag and the text of the last output line of the script
    last: tuple[str, str] | None = None
    pool: list | None = None
    count: int | None = None
    done: bool = False
    # None, or the cause of a stop (STOP_CAUSES)
    cause: str | None = None
    tail: str = ""


def parse_output(data: bytes) -> Output:
    """Read the output lines of a reflection script. A last line with no
    newline is not complete, so it does not count."""
    output = Output()
    text = data.decode("utf-8", "replace")
    lines = text.split("\n")[:-1]
    decoder = json.JSONDecoder()
    for line in lines:
        match = MARKER.search(line)
        if match is None:
            continue
        tag, rest = match.group(1), match.group(2) or ""
        try:
            if tag == "TRY":
                index, codes = rest.split(" ", 1)
                code, end = decoder.raw_decode(codes)
                key, _ = decoder.raw_decode(codes[end:].lstrip())
                output.tries[int(index)] = (code, key)
            elif tag in ("KEEP", "THROW"):
                index = int(rest)
                if index not in output.tries:
                    continue
                output.results[index] = tag == "KEEP"
            elif tag == "SAME":
                index = int(rest)
                if index not in output.tries:
                    continue
                output.results[index] = False
                output.same.add(index)
            elif tag == "TEXT":
                number, value = rest.split(" ", 1)
                index, text = int(number), json.loads(value)
                if not output.results.get(index) or not isinstance(text, str):
                    continue
                output.texts[index] = text
            elif tag == "POOL":
                output.pool = json.loads(rest)
            elif tag == "PROBE":
                rest = json.loads(rest)
            elif tag == "CANDIDATES":
                output.count = int(rest)
            else:
                output.done = True
        except ValueError:
            continue
        output.last = (tag, rest)
    return output


def stop_cause(returncode: int) -> str | None:
    if returncode == 0:
        return None
    if returncode == -signal.SIGABRT:
        return "abort"
    if returncode < 0:
        return "crash"
    return "exit"


def kill_session(sid: int) -> None:
    """Kill each process of the session sid. A child of the target can leave
    the process group of the target, but not its session. Without /proc,
    kill the process group."""
    pids = []
    with contextlib.suppress(OSError):
        for entry in os.listdir("/proc"):
            if not entry.isdigit():
                continue
            with contextlib.suppress(OSError, ValueError, IndexError):
                stat = Path("/proc", entry, "stat").read_text()
                # The fields after the name: state, ppid, pgrp, session
                if int(stat.rsplit(")", 1)[1].split()[3]) == sid:
                    pids.append(int(entry))
    for pid in pids or [-sid]:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, signal.SIGKILL)


class Target:
    """Start the target with the script of one step."""

    def __init__(self, language: Language, template: list[str], work: Path, timeout: float, mode: Mode = CALLS) -> None:
        self.language = language
        self.mode = mode
        self.body = language.script_text()
        self.template = template
        self.work = work
        self.cwd = work / "cwd"
        self.cwd.mkdir(parents=True, exist_ok=True)
        self.script = work / f"step.{language.extension}"
        self.timeout = timeout
        self.starts = 0

    def run(self, start: int, end: int, skip: list[str]) -> Output:
        self.script.write_text(self.language.prelude(start, end, skip, self.mode) + self.body, encoding="utf-8")
        command = [arg.replace("{script}", str(self.script)) for arg in self.template]
        self.starts += 1
        # The target gets an empty standard input, so a function that reads
        # it does not block. Its output goes to files, so a child that keeps
        # the output open cannot block the driver. After each start, the
        # driver kills the processes of the session of the target.
        out_path, err_path = self.work / "stdout", self.work / "stderr"
        with out_path.open("wb") as out_file, err_path.open("wb") as err_file:
            proc = subprocess.Popen(
                command,
                cwd=self.cwd,
                stdin=subprocess.DEVNULL,
                stdout=out_file,
                stderr=err_file,
                start_new_session=True,
            )
            try:
                proc.wait(timeout=self.timeout)
                cause = stop_cause(proc.returncode)
            except subprocess.TimeoutExpired:
                cause = "timeout"
            finally:
                kill_session(proc.pid)
                proc.wait()
        stdout, stderr = out_path.read_bytes(), err_path.read_bytes()
        output = parse_output(stdout)
        output.cause = cause
        output.tail = (stdout[-300:] + stderr[-300:]).decode("utf-8", "replace")
        return output


@dataclass
class Run:
    """The results of all starts of the target."""

    target: Target
    step: int
    skip: list[str] = field(default_factory=list)
    tries: dict[int, tuple[str, str]] = field(default_factory=dict)
    results: dict[int, bool] = field(default_factory=dict)
    texts: dict[int, str] = field(default_factory=dict)
    same: set[int] = field(default_factory=set)
    stops: dict[str, int] = field(default_factory=lambda: dict.fromkeys(STOP_CAUSES, 0))
    probe_stops: dict[str, int] = field(default_factory=lambda: dict.fromkeys(STOP_CAUSES, 0))
    pool: list | None = None
    count: int | None = None
    # The probes that were the last line at a time-out once
    slow_probes: set[str] = field(default_factory=set)
    # The highest candidate that a start showed or that the tool left out,
    # and the starts in a row with no progress
    highest: int = -1
    fruitless: int = 0

    def start(self, first: int, end: int) -> Output:
        """Start the target for the candidates first to end - 1, and keep
        the results of the candidates of this range."""
        output = self.target.run(first, end, self.skip)
        # A real script prints only the candidates of the range of the start
        last = end if self.count is None else min(end, self.count)
        for index in output.tries:
            if first == COUNT_START:
                raise ReflectError(f"the target printed candidate {index} in a start that tests no candidate")
            if not first <= index < last:
                raise ReflectError(
                    f"the target printed candidate {index} outside the range {first} to {last - 1} of the start"
                )
        for index, value in output.results.items():
            if first <= index < end:
                self.forget(index)
                self.tries[index] = output.tries[index]
                self.results[index] = value
                if index in output.texts:
                    self.texts[index] = output.texts[index]
                if index in output.same:
                    self.same.add(index)
        if output.pool is not None:
            self.pool = output.pool
        new_count = output.count is not None and self.count is None
        new_candidate = bool(output.tries) and max(output.tries) > self.highest
        if new_count or new_candidate:
            self.fruitless = 0
        else:
            self.fruitless += 1
            if self.fruitless > MAX_FRUITLESS_STARTS:
                raise ReflectError(
                    f"the target made no progress in {self.fruitless} starts in a row "
                    f"(the last stop: {output.cause or 'no end line'}); give it output with no buffer "
                    f"(for example stdbuf -oL), or a longer time limit: {output.tail.strip()}"
                )
        if output.tries:
            self.highest = max(self.highest, *output.tries)
        if output.count is not None:
            if output.count <= self.highest:
                # The skip list is the same (a skip starts the collection
                # again), so the target made other candidates
                raise ReflectError(
                    f"the target counted {output.count} candidates, but an earlier start showed candidate "
                    f"{self.highest}; the target is not deterministic. Run the tool again, or give a longer "
                    "--timeout if a probe is slow"
                )
            self.count = output.count
        return output

    def forget(self, index: int) -> None:
        """Drop the result of the candidate index."""
        self.results.pop(index, None)
        self.texts.pop(index, None)
        self.same.discard(index)

    def complete(self, output: Output, first: int, end: int) -> bool:
        """True if the start ended with no stop and gave each result."""
        if output.cause is not None or not output.done:
            return False
        if output.count is not None:
            end = min(end, output.count)
        return all(index in self.results for index in range(first, end))

    def probe_stop(self, output: Output) -> bool:
        """If the last line names a probe, put the probe in the skip list,
        count it, and return True: the caller starts the target again. Stop
        with an error if the target gives no line."""
        if output.last is None:
            if self.pool is None:
                raise ReflectError(
                    f"the target gave no result ({output.cause or 'no end line'}): {output.tail.strip()}"
                )
            return False
        tag, label = output.last
        if tag != "PROBE":
            return False
        if label in self.skip:
            raise ReflectError(f"the target stopped again at the probe {label!r} of the skip list")
        # A slow step can reach the time limit just after a probe line. So a
        # probe is left out only at its second time-out.
        if output.cause == "timeout" and label not in self.slow_probes:
            self.slow_probes.add(label)
            return True
        if len(self.skip) >= MAX_SKIPPED_PROBES:
            raise ReflectError(f"the target stopped in more than {MAX_SKIPPED_PROBES} probes")
        self.skip.append(label)
        self.probe_stops[output.cause or "exit"] += 1
        self.fruitless = 0
        # A skipped probe can change the candidates and their numbers. So
        # drop the results, count the candidates again, and start again from
        # candidate 0 (the callers see the longer skip list).
        if self.results or any(self.stops.values()):
            print(
                f"[!] the probe {label!r} stopped the target in the middle of the run; "
                "the tool starts again from candidate 0",
                file=sys.stderr,
            )
        self.tries.clear()
        self.results.clear()
        self.texts.clear()
        self.same.clear()
        self.stops = dict.fromkeys(STOP_CAUSES, 0)
        self.highest = -1
        self.count = None
        return True

    def count_candidates(self) -> None:
        """Start the target to count the candidates, if the count is not
        known. A stop outside a probe is an error: the script cannot make
        all candidates."""
        while self.count is None:
            output = self.start(COUNT_START, COUNT_START)
            if self.count is not None:
                return
            if output.cause == "timeout" and (output.last is None or output.last[0] != "PROBE"):
                # A slow start: try again. The limit of the starts with no
                # progress stops a target that always hangs.
                continue
            if not self.probe_stop(output):
                raise ReflectError(
                    f"the target stopped while it made the candidates ({output.cause or 'no end line'}): "
                    f"{output.tail.strip()}"
                )

    def alone(self, index: int) -> int:
        """Run the candidate index alone. Leave it out if it stops the
        target. Return the next candidate. A result of an earlier start
        does not count. After a skipped probe, return 0: the collection
        starts again."""
        self.forget(index)
        skipped = len(self.skip)
        while True:
            output = self.start(index, index + 1)
            if output.count is not None and index >= output.count:
                return index
            if self.complete(output, index, index + 1):
                self.fruitless = 0
                return index + 1
            if self.probe_stop(output):
                if len(self.skip) > skipped:
                    return 0
                continue
            if index in output.tries or output.pool is None:
                break
            # The script came past its probes, but it stopped before it made
            # the candidate. A slow start is tried again (the limit of the
            # starts with no progress applies). After another stop, no start
            # can reach the candidates after it.
            if output.cause != "timeout":
                raise ReflectError(
                    f"the target stopped before candidate {index} ({output.cause or 'no end line'}): "
                    f"{output.tail.strip()}"
                )
        self.forget(index)
        self.stops[output.cause or "exit"] += 1
        self.highest = max(self.highest, index)
        self.fruitless = 0
        return index + 1

    def collect(self) -> None:
        first = 0
        while True:
            self.count_candidates()
            if self.count is None or first >= self.count:
                break
            end = first + self.step
            output = self.start(first, end)
            if self.complete(output, first, end):
                first = end
                continue
            skipped = len(self.skip)
            if self.probe_stop(output):
                if len(self.skip) > skipped:
                    first = 0
                continue
            # The first candidate with no result stopped the target, or the
            # target lost the last lines. If each candidate has a result,
            # the stop came after the last one.
            last = end if self.count is None else min(end, self.count)
            missing = [i for i in range(first, last) if i not in self.results]
            if missing:
                first = self.alone(missing[0])
            elif last > first:
                first = self.alone(last - 1)
            else:
                first = last


def cut(snippets: list[tuple[str, str]], limit: int) -> tuple[list[str], int | None]:
    """Keep at most limit snippets. SNIPPETS holds (text, group key) pairs in
    the candidate order. Each group keeps at most K snippets, at the indices
    floor(i * size / K) of the group, with the largest K that gives limit or
    fewer. With more groups than limit, K is 1 and the first limit snippets
    stay. Return the texts in the candidate order, and K (None: no cut)."""
    if len(snippets) <= limit:
        return [text for text, _ in snippets], None
    groups: dict[str, list[int]] = {}
    for i, (_, key) in enumerate(snippets):
        groups.setdefault(key, []).append(i)
    per = max(len(g) for g in groups.values())
    while per > 1 and sum(min(len(g), per) for g in groups.values()) > limit:
        per -= 1
    chosen = set()
    for g in groups.values():
        if len(g) <= per:
            chosen.update(g)
        else:
            chosen.update(g[(i * len(g)) // per] for i in range(per))
    return [text for i, (text, _) in enumerate(snippets) if i in chosen][:limit], per


def run_mode(
    lang: Language, template: list[str], work: Path, timeout: float, step: int, mode: Mode, skip: list[str]
) -> Run:
    """Collect the results of the candidates of MODE. SKIP is the skip list
    of an earlier run: the probes are the same in each mode."""
    run = Run(Target(lang, template, work, timeout, mode), step, skip=list(skip))
    run.collect()
    return run


def kept_snippets(run: Run) -> tuple[list[tuple[str, str]], int]:
    """The (text, group key) pairs of the kept candidates in candidate order,
    each text once, and the number of the repeated texts."""
    kept: list[tuple[str, str]] = []
    seen: set[str] = set()
    duplicates = 0
    for index in sorted(run.results):
        if not run.results[index]:
            continue
        code, key = run.tries[index]
        if code in seen:
            duplicates += 1
            continue
        seen.add(code)
        kept.append((code, key))
    return kept, duplicates


def write_set(run: Run | None, out: Path, prefix: str, extension: str, limit: int, no_change: bool = False) -> dict:
    """Cut the kept snippets of RUN (None: no candidate) to LIMIT, write them
    to OUT with the file names PREFIX00000.EXTENSION, ..., and return the
    counts of the set. With NO_CHANGE, the left-out candidates have the
    cause no_change (the text does not change the result)."""
    none = dict.fromkeys(STOP_CAUSES, 0)
    results = {} if run is None else run.results
    same = set() if run is None else run.same
    kept, duplicates = ([], 0) if run is None else kept_snippets(run)
    texts, per_group = cut(kept, limit)
    width = max(5, len(str(len(texts) - 1)))
    for n, text in enumerate(texts):
        (out / f"{prefix}{n:0{width}d}.{extension}").write_text(text + "\n", encoding="utf-8")
    left_out = {"error": sum(1 for index, value in results.items() if not value and index not in same)}
    if no_change:
        left_out["no_change"] = len(same)
    return {
        "candidates": 0 if run is None else run.count,
        "kept": sum(1 for value in results.values() if value),
        "snippets": len(texts),
        "left_out": {
            **left_out,
            **(none if run is None else run.stops),
            "duplicate": duplicates,
            "cut": len(kept) - len(texts),
        },
        "probes_left_out": none if run is None else run.probe_stops,
        "cut": {"limit": limit, "per_group": per_group, "groups": len({key for _, key in kept})},
        "target_starts": 0 if run is None else run.target.starts,
    }


def usable_text(text: str) -> bool:
    """True for a text of 1 to TEXT_MAX_LENGTH printable ASCII characters
    that is not the text "abc" of the argument pool."""
    return 1 <= len(text) <= TEXT_MAX_LENGTH and text != "abc" and all(" " <= c <= "~" for c in text)


def select_texts(found: list[tuple[int, str, str]]) -> list[tuple[int, str]]:
    """Select the result texts. FOUND holds (candidate index, text, group
    key) in candidate order. Each group keeps its first TEXT_PER_GROUP usable
    texts. Rounds over the groups, in the order of their first usable text,
    take the first text of each group, then the second, and so on. A text
    counts once in all, and at most TEXT_COUNT texts stay. Return (index of
    the candidate of the text, text) pairs in the selected order."""
    groups: dict[str, list[tuple[int, str]]] = {}
    for index, text, key in found:
        if not usable_text(text):
            continue
        group = groups.setdefault(key, [])
        if len(group) < TEXT_PER_GROUP and all(text != other for _, other in group):
            group.append((index, text))
    chosen: list[tuple[int, str]] = []
    seen: set[str] = set()
    for place in range(TEXT_PER_GROUP):
        for group in groups.values():
            if len(chosen) >= TEXT_COUNT:
                break
            if place < len(group) and group[place][1] not in seen:
                seen.add(group[place][1])
                chosen.append(group[place])
    return chosen


def check_texts(
    lang: Language,
    template: list[str],
    work: Path,
    timeout: float,
    step: int,
    calls: Run,
    chosen: list[tuple[int, str]],
) -> tuple[list[str], Run]:
    """Evaluate the calls of the CHOSEN texts again in a new start of the
    target (mode check). Return the texts whose call has the same code and
    gives the same text again, in the order of CHOSEN, and the run."""
    picks = sorted({index for index, _ in chosen})
    check = run_mode(lang, template, work, timeout, step, Mode("check", picks=tuple(picks)), calls.skip)
    again = {}
    for number, index in enumerate(picks):
        if check.results.get(number) and check.tries[number][0] == calls.tries[index][0]:
            again[index] = check.texts.get(number)
    return [text for index, text in chosen if again.get(index) == text], check


def make_snippets(
    language: str,
    out: Path,
    template: list[str],
    limit: int = DEFAULT_LIMIT,
    timeout: float = DEFAULT_TIMEOUT,
    step: int = STEP,
    operator_limit: int = DEFAULT_OPERATOR_LIMIT,
    text_limit: int = DEFAULT_TEXT_LIMIT,
    *,
    given_texts: list[str] | None = None,
) -> dict:
    """Run the reflection script of LANGUAGE in the target of TEMPLATE, write
    the snippet files and summary.json to OUT, and return the summary. Each
    set has its own limit, and the limit 0 turns the set off. GIVEN_TEXTS is
    a test hook: the calls with texts use these texts, with no selection and
    no second evaluation."""
    lang = LANGUAGES[language]
    began = time.monotonic()
    out.mkdir(parents=True, exist_ok=True)
    # The target runs in its own folder, so the script path is absolute
    work = out.resolve() / WORK_FOLDER
    ops = check = with_texts = None
    found: list[tuple[int, str, str]] = []
    chosen: list[tuple[int, str]] = []
    stable: list[str] = []
    try:
        run = run_mode(lang, template, work, timeout, step, CALLS, [])
        calls_end = time.monotonic()
        if lang.operators and operator_limit > 0:
            ops = run_mode(lang, template, work, timeout, step, Mode("ops"), run.skip)
        if text_limit > 0:
            found = [(index, text, run.tries[index][1]) for index, text in sorted(run.texts.items())]
            if given_texts is not None:
                stable = list(given_texts)
                chosen = [(-1, text) for text in stable]
            else:
                chosen = select_texts(found)
                if chosen:
                    time.sleep(max(0.0, CHECK_GAP - (time.monotonic() - calls_end)))
                    stable, check = check_texts(lang, template, work, timeout, step, run, chosen)
            if stable:
                with_texts = run_mode(lang, template, work, timeout, step, Mode("texts", texts=tuple(stable)), run.skip)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    calls = write_set(run, out, "", lang.extension, limit)
    operators = None if ops is None else write_set(ops, out, "operator-", lang.extension, operator_limit)
    texts: dict | None = None
    if text_limit > 0:
        texts = {
            "collected": len(found),
            "selected": len(chosen),
            "unstable": len(chosen) - len(stable),
            "used_texts": stable,
            "unstable_texts": [text for _, text in chosen if text not in stable],
            **write_set(with_texts, out, "text-", lang.extension, text_limit, no_change=True),
        }
        if check is not None:
            texts["target_starts"] += check.target.starts
    parts: list[dict] = [part for part in (operators, texts) if part is not None]
    summary = {
        "language": language,
        "candidates": calls["candidates"],
        "snippets": calls["snippets"] + sum(part["snippets"] for part in parts),
        "left_out": calls["left_out"],
        "probes_left_out": calls["probes_left_out"],
        "cut": calls["cut"],
        "pool": run.pool,
        "target_starts": calls["target_starts"] + sum(part["target_starts"] for part in parts),
        "seconds": round(time.monotonic() - began, 1),
        "operators": operators,
        "texts": texts,
    }
    (out / SUMMARY).write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    return summary


def summary_lines(summary: dict) -> list[str]:
    lines = [f"candidates={summary['candidates']}", f"snippets={summary['snippets']}"]
    lines += [f"{name}={value}" for name, value in summary["left_out"].items()]
    lines += [f"probe_{name}={value}" for name, value in summary["probes_left_out"].items()]
    lines += [f"per_group={summary['cut']['per_group']}", f"target_starts={summary['target_starts']}"]
    if summary["operators"] is not None:
        lines += [f"operator_{name}={summary['operators'][name]}" for name in ("candidates", "kept", "snippets")]
    if summary["texts"] is not None:
        names = ("collected", "selected", "unstable", "candidates", "kept", "snippets")
        lines += [f"text_{name}={summary['texts'][name]}" for name in names]
    lines.append(f"seconds={summary['seconds']}")
    return lines


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m grammar_mutator.donors.reflect",
        description="Make donor snippets from the builtins of a target, by reflection.",
        epilog=(
            "The script calls each function that it finds, so the target must be an engine build in a sandbox "
            "(for example a fuzzing harness in a container), not a full runtime on a host such as plain node."
        ),
    )
    parser.add_argument("language", choices=sorted(LANGUAGES), help="the language of the target")
    parser.add_argument("out", type=Path, help="an empty folder for the snippets and summary.json")
    parser.add_argument("--cmd", required=True, help="the target command; {script} is the script file")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT, metavar="N", help="the most call snippets")
    parser.add_argument(
        "--operator-limit",
        type=int,
        default=DEFAULT_OPERATOR_LIMIT,
        metavar="N",
        help="the most operator snippets (JavaScript only; 0: none)",
    )
    parser.add_argument(
        "--text-limit",
        type=int,
        default=DEFAULT_TEXT_LIMIT,
        metavar="N",
        help="the most snippets of calls with result texts (0: none)",
    )
    parser.add_argument(
        "--timeout", type=float, default=DEFAULT_TIMEOUT, metavar="SECONDS", help="the time limit of one step"
    )
    try:
        args = parser.parse_args(argv)
        if args.limit < 1:
            parser.error("--limit must be at least 1")
        if args.operator_limit < 0:
            parser.error("--operator-limit must be at least 0")
        if args.text_limit < 0:
            parser.error("--text-limit must be at least 0")
        if not args.timeout > 0:
            parser.error("--timeout must be greater than 0")
    except SystemExit as exc:
        return int(exc.code or 0)
    try:
        template = engine_template(args.cmd, "{script}")
        _check_empty(args.out)
        summary = make_snippets(
            args.language,
            args.out,
            template,
            args.limit,
            args.timeout,
            operator_limit=args.operator_limit,
            text_limit=args.text_limit,
        )
    except CliError as err:
        print(err.message, file=sys.stderr)
        return 2
    except ReflectError as err:
        print(f"[-] {err}", file=sys.stderr)
        return 1
    print("\n".join(summary_lines(summary)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
