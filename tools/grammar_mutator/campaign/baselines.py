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
"""Run the other fuzzers of the smoke campaign and collect their results.

Usage: python -m grammar_mutator.campaign.baselines compile SEED_DIR SHIMS DEST --tool PATH
           [--jobs N] [--timeout-s N]
       python -m grammar_mutator.campaign.baselines check-cpus --import-mode MODE [--sample N]
       python -m grammar_mutator.campaign.baselines select FZIL_DIR SEED_DIR DEST [--sample N]
           [--rng-seed N] [--max-instructions N]
       python -m grammar_mutator.campaign.baselines run --seconds N --log LOG --times TIMES
           [--start-after TEXT] [--start-limit N] [--grace N] -- COMMAND...
       python -m grammar_mutator.campaign.baselines collect TOOL RUN_DIR DEST --exit-code N
       python -m grammar_mutator.campaign.baselines -h | --help

compile   Compile each seed of SEED_DIR to a FuzzIL program with the tool
          FuzzILTool of Fuzzilli (PATH). A seed runs after SHIMS in the
          campaign, so the program is SHIMS and then the seed. Write the
          programs to DEST/fzil/<seed name without .js>.fzil. Write one
          line for each seed to DEST/compile.tsv. Write the counts and the
          time to DEST/compile.txt.
check-cpus
          Exit with 1 and a message if this process has too few CPUs for
          the seed compile and the seed import in their time limits. The
          default import mode with all seeds needs 4 CPUs, else 2.
select    Copy the FuzzIL programs (FZIL_DIR, from compile) of the seeds
          of SEED_DIR to DEST. With --sample, copy only the programs of a
          fixed sample of N seeds (the sample of the validity check, with
          the random seed --rng-seed). With --max-instructions, leave out
          the larger programs. Print the counts as "key: value" lines.
run       Run COMMAND in its own process group for N seconds and stop it with
          SIGINT (SIGKILL after the grace time, default 60 s). Write its
          output to LOG: the first and the last MiB, if it is longer. With
          --start-after, the N seconds start at the first output line that
          holds TEXT (the end of an import). The time before is the import
          time. Without the line after --start-limit seconds (default 3600),
          stop. SIGINT or SIGTERM stops COMMAND in the same way. Write the
          times to TIMES. Exit with 0 if the time ran out or a signal
          stopped the run.
collect   Add the result of a run of TOOL (fuzzilli or nautilus) to
          DEST/run.txt. The result has the times, the executions, the
          corpus files, the crashes, and the values of the tool. Copy the last statistics of
          the tool to DEST/stats.txt. RUN_DIR holds tool.log, times.txt,
          and the folder of the tool: storage/ (Fuzzilli) or workdir/
          (Nautilus). A seeded Fuzzilli run also has compile.txt, the
          counts and times of the seed compile and of the seed import.
          For Fuzzilli, link the JavaScript files of the corpus into
          RUN_DIR/corpus. Write the corpus files to DEST/queue.tar.gz
          (members queue/<name>), as an AFL++ run keeps its queue, so that
          the coverage replay (--replay) runs them. An empty corpus gives no
          archive.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from grammar_mutator.campaign.collect import QUEUE_ARCHIVE, archive_queues, entries
from grammar_mutator.campaign.report import parse_key_values
from grammar_mutator.campaign.validity import sample_names

USAGE = (
    "usage: python -m grammar_mutator.campaign.baselines compile SEED_DIR SHIMS DEST --tool PATH\n"
    "           [--jobs N] [--timeout-s N]\n"
    "       python -m grammar_mutator.campaign.baselines check-cpus --import-mode MODE [--sample N]\n"
    "       python -m grammar_mutator.campaign.baselines select FZIL_DIR SEED_DIR DEST [--sample N]\n"
    "           [--rng-seed N] [--max-instructions N]\n"
    "       python -m grammar_mutator.campaign.baselines run --seconds N --log LOG --times TIMES\n"
    "           [--start-after TEXT] [--start-limit N] [--grace N] -- COMMAND...\n"
    "       python -m grammar_mutator.campaign.baselines collect TOOL RUN_DIR DEST --exit-code N\n"
    "       python -m grammar_mutator.campaign.baselines -h | --help"
)

# The output of a run that the log keeps: the first and the last part
LOG_HEAD_BYTES = 1 << 20
LOG_TAIL_BYTES = 1 << 20
# The time between two checks of a run
POLL_S = 0.2
# The interval in seconds of the times file of a running tool (stop:
# running). A VM stop kills the step, so a resume reads the last of these.
TIMES_EVERY_S = 30
# The longest message of a seed in compile.tsv
MESSAGE_LIMIT = 200

ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# The field of the instructions in a Program message of Fuzzilli
PROGRAM_CODE_FIELD = 2
# A line of the output of FuzzILTool that gives the reason of a failure
COMPILE_REASON = re.compile(r"(Failed to compile|\w*Error\b|Assertion failed)")


class BaselineError(Exception):
    """A problem with the input. The message tells the person."""


def write_key_values(path: Path, values: dict, mode: str = "w") -> None:
    """Write VALUES as "key: value" lines to PATH. A new file (mode "w")
    replaces PATH only when it is complete, so a kill leaves the old file."""
    text = "".join(f"{key}: {value}\n" for key, value in values.items())
    if mode == "a":
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(text)
        return
    partial = Path(path).with_name(f".{Path(path).name}.partial")
    partial.write_text(text, encoding="utf-8")
    os.replace(partial, path)


# compile


def fzil_name(seed_name: str) -> str:
    """The name of the program of a seed. FuzzILTool drops the last suffix."""
    return f"{Path(seed_name).stem}.fzil"


def first_line(text: str) -> str:
    for line in text.splitlines():
        if line.strip():
            return line.strip()[:MESSAGE_LIMIT].replace("\t", " ")
    return ""


def compile_reason(text: str) -> str:
    """The reason of a failed compile in the output of FuzzILTool.

    A compile error is one line ("Failed to compile: ..."). A parse error
    starts with "Failed to parse FILE:", and the error of the parser follows
    after its place in parser.js.
    """
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for line in lines:
        if COMPILE_REASON.match(line):
            return first_line(line)
    return first_line("\n".join(lines[1:2] or lines))


def compile_seeds(seed_dir: Path, shims: Path, dest: Path, tool: str, jobs: int, timeout_s: int) -> dict:
    """Compile each seed to a FuzzIL program. Return the counts."""
    seeds = sorted(p for p in Path(seed_dir).iterdir() if p.is_file() and not p.name.startswith("."))
    prefix = Path(shims).read_bytes()
    if not prefix.endswith(b"\n"):
        prefix += b"\n"
    work = dest / "js"
    out = dest / "fzil"
    for folder in (work, out):
        if folder.exists():
            shutil.rmtree(folder)
        folder.mkdir(parents=True)

    def compile_one(seed: Path) -> tuple:
        source = work / seed.name
        source.write_bytes(prefix + seed.read_bytes())
        program = work / fzil_name(seed.name)
        try:
            result = subprocess.run(
                [tool, "--compile", str(source)],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return seed.name, "timeout", ""
        finally:
            source.unlink()
        text = (result.stdout + result.stderr).decode("utf-8", errors="replace")
        if result.returncode != 0 or not program.is_file():
            with contextlib.suppress(FileNotFoundError):
                program.unlink()
            return seed.name, "failed", compile_reason(text)
        program.rename(out / program.name)
        return seed.name, "ok", ""

    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        results = list(pool.map(compile_one, seeds))
    seconds = round(time.monotonic() - start)
    shutil.rmtree(work)
    with open(dest / "compile.tsv", "w", encoding="utf-8") as handle:
        handle.write("".join(f"{name}\t{status}\t{message}\n" for name, status, message in results))
    counts = {
        "seeds": len(results),
        "seeds_compiled": sum(status == "ok" for _, status, _ in results),
        "seeds_failed": sum(status == "failed" for _, status, _ in results),
        "seeds_timeout": sum(status == "timeout" for _, status, _ in results),
        "compile_seconds": seconds,
    }
    write_key_values(dest / "compile.txt", counts)
    return counts


# check-cpus

# The fewest CPUs for the steps of the seeded Fuzzilli runs in the time limits
# of in-container.sh. The seed compile takes about 4,000 CPU seconds, and its
# limit is 3,600 s. A seed sample or an import with no minimization takes
# minutes. The default import of all seeds is the longest step: about 30 CPU
# hours for QuickJS (doc/baselines.md). On DEFAULT_IMPORT_CPUS CPUs, the
# upper estimate of its time is DEFAULT_IMPORT_UPPER_HOURS, and the import
# limit of in-container.sh must hold it.
COMPILE_CPUS = 2
DEFAULT_IMPORT_CPUS = 4
DEFAULT_IMPORT_UPPER_HOURS = 18


def cpu_minimum(import_mode: str, sample: int) -> int:
    """The fewest CPUs for the seed compile and the seed import."""
    if import_mode == "default" and not sample:
        return DEFAULT_IMPORT_CPUS
    return COMPILE_CPUS


def usable_cpus() -> int:
    """The number of CPUs that this process can use."""
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0))
    return os.cpu_count() or 1


def check_cpus(import_mode: str, sample: int) -> None:
    """Stop with a message if the container has too few CPUs."""
    minimum = cpu_minimum(import_mode, sample)
    cpus = usable_cpus()
    if cpus < minimum:
        raise BaselineError(
            f"the seeded Fuzzilli runs need at least {minimum} CPUs, and this container has {cpus}. "
            f"The seed compile and the {import_mode} seed import must end in their time limits. "
            "Give the container more CPUs, or use --fuzzilli-seed-sample or another --fuzzilli-import-mode."
        )


# select


def read_varint(data: bytes, pos: int) -> tuple:
    """Read a protobuf varint at POS. Return the value and the next position."""
    value = 0
    shift = 0
    while True:
        if pos >= len(data):
            raise BaselineError("a varint goes past the end of the data")
        byte = data[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            return value, pos


def fuzzil_instructions(data: bytes) -> int:
    """Return the number of instructions of a FuzzIL program (a .fzil file).

    The file is a Program message of Fuzzilli (program.proto): each
    instruction is one "code" field (number 2) at the top level.
    """
    count = 0
    pos = 0
    while pos < len(data):
        tag, pos = read_varint(data, pos)
        number, wire = tag >> 3, tag & 7
        if wire == 0:
            _, pos = read_varint(data, pos)
        elif wire == 1:
            pos += 8
        elif wire == 2:
            length, pos = read_varint(data, pos)
            pos += length
            count += number == PROGRAM_CODE_FIELD
        elif wire == 5:
            pos += 4
        else:
            raise BaselineError(f"protobuf wire type {wire} is not known")
        if pos > len(data):
            raise BaselineError("a field goes past the end of the data")
    return count


def select_programs(
    fzil_dir: Path,
    seed_dir: Path,
    dest: Path,
    sample: int = 0,
    rng_seed: int = 1,
    max_instructions: int = 0,
) -> dict:
    """Copy the FuzzIL programs of the seeds of SEED_DIR to DEST.

    With SAMPLE, only the programs of a fixed sample of the seeds (the sample
    of the validity check). With MAX_INSTRUCTIONS, leave out the programs
    with more instructions. Return the counts.
    """
    names = sorted(p.name for p in Path(seed_dir).iterdir() if p.is_file() and not p.name.startswith("."))
    chosen = sorted(sample_names(names, sample, rng_seed)) if sample else names
    dest = Path(dest)
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    compiled = 0
    too_large = 0
    largest = 0
    for name in chosen:
        program = Path(fzil_dir) / fzil_name(name)
        if not program.is_file():
            continue
        compiled += 1
        data = program.read_bytes()
        size = fuzzil_instructions(data)
        if max_instructions and size > max_instructions:
            too_large += 1
            continue
        largest = max(largest, size)
        (dest / program.name).write_bytes(data)
    info = {"seeds": len(names)}
    if sample:
        info["seeds_sampled"] = len(chosen)
    info["seeds_compiled"] = compiled
    if max_instructions:
        info["seeds_too_large"] = too_large
        info["max_instructions"] = max_instructions
    info["largest_program"] = largest
    return info


# run


class OutputLog:
    """Write the output of a run to a file: the head, and the tail at the end."""

    def __init__(self, path: Path) -> None:
        self.handle = open(path, "wb")  # noqa: SIM115 - closed in close()
        self.head_left = LOG_HEAD_BYTES
        self.tail_limit = LOG_TAIL_BYTES
        self.tail = bytearray()
        self.cut = 0

    def write(self, data: bytes) -> None:
        if self.head_left > 0:
            part = data[: self.head_left]
            self.handle.write(part)
            # A person can read the start of a run while it runs
            self.handle.flush()
            self.head_left -= len(part)
            data = data[len(part) :]
        if data:
            self.tail.extend(data)
            extra = len(self.tail) - self.tail_limit
            if extra > 0:
                del self.tail[:extra]
                self.cut += extra

    def close(self) -> None:
        if self.cut:
            self.handle.write(f"\n[... {self.cut} bytes of output left out ...]\n".encode())
        self.handle.write(self.tail)
        self.handle.close()


class Run:
    """One run of a tool with a time limit."""

    def __init__(self, command: list, log: Path, start_after: str | None) -> None:
        self.command = command
        self.log = OutputLog(log)
        self.marker = start_after.encode() if start_after else None
        self.marker_time: float | None = None
        self.proc: subprocess.Popen | None = None
        self.reader: threading.Thread | None = None

    def start(self) -> None:
        self.proc = subprocess.Popen(
            self.command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self) -> None:
        assert self.proc is not None and self.proc.stdout is not None
        fd = self.proc.stdout.fileno()
        partial = b""
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                return
            self.log.write(chunk)
            if self.marker is not None and self.marker_time is None:
                lines = (partial + chunk).split(b"\n")
                partial = lines.pop()[-len(self.marker) * 4 :]
                if any(self.marker in line for line in lines):
                    self.marker_time = time.time()

    def signal(self, sig: int) -> None:
        assert self.proc is not None
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(self.proc.pid, sig)

    def finish(self) -> int:
        assert self.proc is not None and self.reader is not None
        code = self.proc.wait()
        # A process that left the group can keep the pipe open
        self.reader.join(timeout=5)
        if not self.reader.is_alive() and self.proc.stdout is not None:
            self.proc.stdout.close()
        self.log.close()
        return code


def run_tool(
    command: list,
    seconds: int,
    log: Path,
    times: Path,
    start_after: str | None = None,
    start_limit: int = 3600,
    grace: int = 60,
    times_every: float = TIMES_EVERY_S,
) -> int:
    """Run COMMAND with a time limit. Return the exit code of this step.

    While the tool runs, the step writes TIMES each TIMES_EVERY seconds with
    "stop: running", so that a resume after a kill knows the fuzz time.
    """
    stop_signal: list = []

    def on_signal(signum: int, _frame: object) -> None:
        if not stop_signal:
            stop_signal.append(signum)

    previous = {sig: signal.signal(sig, on_signal) for sig in (signal.SIGINT, signal.SIGTERM)}
    run = Run(command, log, start_after)
    start = time.time()
    run.start()
    assert run.proc is not None
    stop = ""
    stopped_at: float | None = None
    written: float | None = None

    def times_values(end: float, stop: str) -> dict:
        fuzz_start = start if start_after is None else run.marker_time
        values = {
            "start_unix": int(start),
            "fuzz_start_unix": int(fuzz_start) if fuzz_start is not None else "none",
            "end_unix": int(end),
            "fuzz_seconds": round(min(end, stopped_at or end) - fuzz_start) if fuzz_start is not None else 0,
            "stop": stop,
        }
        if start_after is not None:
            values["import_seconds"] = round((fuzz_start or end) - start)
        return values

    try:
        while True:
            now = time.time()
            if run.proc.poll() is not None:
                break
            if written is None or now - written >= times_every:
                write_key_values(times, times_values(now, "running"))
                written = now
            if stopped_at is None:
                if stop_signal:
                    stop = "signal"
                elif start_after is not None and run.marker_time is None and now - start >= start_limit:
                    stop = "start-limit"
                else:
                    fuzz_start = start if start_after is None else run.marker_time
                    if fuzz_start is not None and now - fuzz_start >= seconds:
                        stop = "deadline"
                if stop:
                    stopped_at = now
                    run.signal(signal.SIGINT)
            elif now - stopped_at >= grace:
                run.signal(signal.SIGKILL)
            time.sleep(POLL_S)
    finally:
        code = run.finish()
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    # The tool stopped by itself. The reader has handled all output now, so
    # a marker in the last output counts.
    if not stop:
        stop = "exit" if start_after is None or run.marker_time else "no-start"
    values = times_values(time.time(), stop)
    values["tool_exit_code"] = code
    write_key_values(times, values)
    if stop in ("deadline", "signal"):
        return 0
    if stop == "exit":
        return code if code > 0 else (128 - code if code < 0 else 0)
    return code if code > 0 else 1


# collect


def strip_ansi(text: str) -> str:
    return ANSI_ESCAPE.sub("", text)


def last_block(text: str, title: str) -> dict:
    """Return the "Key: value" lines of the last block under TITLE.

    The block ends at the first line that is not a "Key: value" line, after
    the first one.
    """
    lines = strip_ansi(text).splitlines()
    starts = [i for i, line in enumerate(lines) if line.strip().startswith(title)]
    if not starts:
        return {}
    values = {}
    for line in lines[starts[-1] + 1 :]:
        if set(line.strip()) == {"-"}:
            continue
        key, sep, value = line.partition(":")
        if not sep or not key.strip():
            if values:
                break
            continue
        values[key.strip()] = value.strip()
    return values


def last_values(text: str, keys: tuple) -> dict:
    """Return the last value of each "Key: value" line with a key of KEYS."""
    values = {}
    for line in strip_ansi(text).splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip() in keys:
            values[key.strip()] = value.strip()
    return values


def leading_number(text: str | None) -> str | None:
    """The number at the start of a value, for example 12.5 of "12.50% (...)"."""
    if text is None:
        return None
    match = re.match(r"\s*(\d+(?:\.\d+)?)", text)
    return match.group(1) if match else None


def files(folder: Path, suffix: str = "") -> list:
    """The files of FOLDER with the suffix, without dot files."""
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".") and p.name.endswith(suffix))


FUZZILLI_KEYS = {
    "Total Execs": "execs",
    "Crashes Found": "crashes_total",
    "Timeouts Hit": "timeouts",
    "Coverage": "tool_coverage",
    "Correctness Rate": "correctness_rate",
    "Timeout Rate": "timeout_rate",
    "Corpus Size": "tool_corpus",
    "Interesting Samples Found": "interesting_samples",
}

NAUTILUS_KEYS = {
    "Execution Count": "execs",
    "Left in queue": "tool_queue",
    "Trees in Chunkstore": "tool_chunks",
    "Total SIG crashes": "crashes_total",
    "Total ASAN crashes": "asan_crashes",
}

# The log line of Fuzzilli at the end of the import at the start of a seeded
# run (--resume)
IMPORT_TOOK = re.compile(r"Corpus import after resume took (\d+)s")


def link_or_copy(source: Path, dest: Path) -> None:
    try:
        os.link(source, dest)
    except OSError:
        shutil.copyfile(source, dest)


def tool_values(tool: str, text: str) -> tuple:
    """Return the values and the statistics text of the output TEXT of one
    session of TOOL (the last statistics of the session)."""
    values = {}
    if tool == "fuzzilli":
        found = last_block(text, "Fuzzer Statistics")
        for key, name in FUZZILLI_KEYS.items():
            if key in found:
                value = found[key]
                # A rate keeps its unit; a count or a percentage of edges keeps the number
                if name in ("correctness_rate", "timeout_rate"):
                    value = value.split(" ")[0]
                elif name != "tool_coverage":
                    value = leading_number(value) or value
                values[name] = value
        took = IMPORT_TOOK.findall(strip_ansi(text))
        if took:
            values["tool_import_seconds"] = took[-1]
    else:
        found = last_values(text, (*NAUTILUS_KEYS, "Run Time", "Executions per Sec"))
        for key, name in NAUTILUS_KEYS.items():
            number = leading_number(found.get(key))
            if number is not None:
                values[name] = number
    stats = "\n".join(f"{key}: {value}" for key, value in found.items())
    return values, stats


def session_numbers(run_dir: Path) -> list:
    """Return the numbers of the earlier sessions of a resumed run.

    A resume keeps the files of the stopped session i as tool-<i>.log,
    times-<i>.txt, run-<i>.log, and (Nautilus) workdir-<i>. See keep_session
    in in-container.sh.
    """
    numbers = set()
    if run_dir.is_dir():
        for path in run_dir.iterdir():
            match = SESSION_NAME.fullmatch(path.name)
            if match:
                numbers.add(int(match.group(1)))
    return sorted(numbers)


def corpus_sources(tool: str, run_dir: Path) -> list:
    """Return the (folder, prefix) pairs of the corpus of a run.

    Fuzzilli goes on in its storage folder, so its corpus is the corpus/
    folder of collect_run. Each Nautilus session has its own outputs. A file
    of an earlier session i gets the prefix s<i>- in the queue archive.
    """
    if tool == "fuzzilli":
        return [(run_dir / "corpus", "")]
    sessions = [(run_dir / f"workdir-{i}" / "outputs" / "queue", f"s{i}-") for i in session_numbers(run_dir)]
    return [*sessions, (run_dir / "workdir" / "outputs" / "queue", "")]


def collect_files(tool: str, run_dir: Path) -> dict:
    """Return the file counts of a run: its corpus, crashes, and (Nautilus)
    timeouts, over all sessions. Make the corpus/ folder of a Fuzzilli run."""
    if tool == "fuzzilli":
        storage = run_dir / "storage"
        corpus = run_dir / "corpus"
        if corpus.exists():
            shutil.rmtree(corpus)
        corpus.mkdir()
        programs = files(storage / "corpus", ".js")
        for program in programs:
            link_or_copy(program, corpus / program.name)
        return {"corpus": len(programs), "crashes": len(files(storage / "crashes", ".js"))}
    outputs = [run_dir / f"workdir-{i}" / "outputs" for i in session_numbers(run_dir)]
    outputs.append(run_dir / "workdir" / "outputs")
    return {
        "corpus": sum(len(files(folder / "queue")) for folder in outputs),
        "crashes": sum(len(files(folder / "signaled")) for folder in outputs),
        "timeouts": sum(len(files(folder / "timeout")) for folder in outputs),
    }


TOOLS = ("fuzzilli", "nautilus")

# The names of the files of an earlier session of a resumed run
SESSION_NAME = re.compile(r"(?:tool|run|times|workdir)-([1-9][0-9]*)(?:\.log|\.txt)?")

# The counts of the tool output that start at zero in each session (a new
# process). They add up over the sessions. The rates, the coverage, and the
# corpus size of the tool are of the last session.
SESSION_COUNTS = ("execs", "crashes_total", "asan_crashes", "timeouts", "interesting_samples")

# The times of a session that add up over the sessions
SESSION_TIMES = ("import_seconds", "fuzz_seconds")


def collect_run(tool: str, run_dir: Path, dest: Path, exit_code: int) -> None:
    """Add the result of one run of TOOL to DEST/run.txt.

    A resumed run has several sessions (see session_numbers). The counts and
    the times add up over the sessions, and the crash files and the corpus
    of all sessions count.
    """
    if tool not in TOOLS:
        raise BaselineError(f"unknown tool {tool} (fuzzilli or nautilus)")
    run_dir = Path(run_dir)
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    lines = {"exit_code": exit_code, "tool": tool}
    numbers = session_numbers(run_dir)
    if numbers:
        lines["sessions"] = len(numbers) + 1
    times = run_dir / "times.txt"
    if times.is_file():
        found = parse_key_values(times)
        for key in ("stop", "import_seconds", "fuzz_seconds"):
            if key in found:
                lines[key] = found[key]
    for number in numbers:
        earlier = run_dir / f"times-{number}.txt"
        found = parse_key_values(earlier) if earlier.is_file() else {}
        for key in SESSION_TIMES:
            if found.get(key, "").isdigit():
                lines[key] = int(lines.get(key) or 0) + int(found[key])
    compiled = run_dir / "compile.txt"
    if compiled.is_file():
        found = parse_key_values(compiled)
        for key in (
            "seeds_sampled",
            "seeds_compiled",
            "seeds_too_large",
            "max_instructions",
            "compile_seconds",
            "seed_import_seconds",
            "seeds_imported",
            "fuzzilli_import_mode",
        ):
            if key in found:
                lines[key] = found[key]
    values, stats = tool_values(tool, read_log(run_dir / "tool.log"))
    for number in numbers:
        earlier, _ = tool_values(tool, read_log(run_dir / f"tool-{number}.log"))
        for name in SESSION_COUNTS:
            if str(earlier.get(name, "")).isdigit():
                total = str(values.get(name, "0"))
                if total.isdigit():
                    values[name] = str(int(total) + int(earlier[name]))
    lines.update(values)
    lines.update(collect_files(tool, run_dir))
    # An empty corpus (for example a run that stopped before its first
    # program) gives no archive, so the replay does not get an empty queue
    sources = [(folder, prefix) for folder, prefix in corpus_sources(tool, run_dir) if entries(folder)]
    if sources:
        archive_queues(sources, dest / QUEUE_ARCHIVE)
    write_key_values(dest / "run.txt", lines, mode="a")
    (dest / "stats.txt").write_text(stats + "\n" if stats else "", encoding="utf-8")


def read_log(path: Path) -> str:
    """Return the text of a tool log, or "" if there is none."""
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")


# CLI


def parse_args(argv: list) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m grammar_mutator.campaign.baselines", add_help=False)
    sub = parser.add_subparsers(dest="step")
    comp = sub.add_parser("compile", add_help=False)
    comp.add_argument("seed_dir", type=Path)
    comp.add_argument("shims", type=Path)
    comp.add_argument("dest", type=Path)
    comp.add_argument("--tool", required=True)
    comp.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    comp.add_argument("--timeout-s", type=int, default=60)
    cpus = sub.add_parser("check-cpus", add_help=False)
    cpus.add_argument("--import-mode", required=True)
    cpus.add_argument("--sample", type=int, default=0)
    sel = sub.add_parser("select", add_help=False)
    sel.add_argument("fzil_dir", type=Path)
    sel.add_argument("seed_dir", type=Path)
    sel.add_argument("dest", type=Path)
    sel.add_argument("--sample", type=int, default=0)
    sel.add_argument("--rng-seed", type=int, default=1)
    sel.add_argument("--max-instructions", type=int, default=0)
    run = sub.add_parser("run", add_help=False)
    run.add_argument("--seconds", type=int, required=True)
    run.add_argument("--log", type=Path, required=True)
    run.add_argument("--times", type=Path, required=True)
    run.add_argument("--start-after")
    run.add_argument("--start-limit", type=int, default=3600)
    run.add_argument("--grace", type=int, default=60)
    run.add_argument("command", nargs=argparse.REMAINDER)
    col = sub.add_parser("collect", add_help=False)
    col.add_argument("tool")
    col.add_argument("run_dir", type=Path)
    col.add_argument("dest", type=Path)
    col.add_argument("--exit-code", type=int, required=True)
    return parser.parse_args(argv)


def main(argv: list) -> int:
    if argv[:1] in (["-h"], ["--help"]):
        print(USAGE)
        return 0
    try:
        args = parse_args(argv)
    except SystemExit:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        if args.step == "compile":
            counts = compile_seeds(args.seed_dir, args.shims, args.dest, args.tool, args.jobs, args.timeout_s)
            print(
                f"compiled {counts['seeds_compiled']} of {counts['seeds']} seeds "
                f"in {counts['compile_seconds']} s ({counts['seeds_failed']} failed, "
                f"{counts['seeds_timeout']} timed out)"
            )
            return 0
        if args.step == "check-cpus":
            check_cpus(args.import_mode, args.sample)
            return 0
        if args.step == "select":
            info = select_programs(
                args.fzil_dir, args.seed_dir, args.dest, args.sample, args.rng_seed, args.max_instructions
            )
            print("".join(f"{key}: {value}\n" for key, value in info.items()), end="")
            return 0
        if args.step == "run":
            command = args.command[1:] if args.command[:1] == ["--"] else args.command
            if not command:
                raise BaselineError("run needs a command after --")
            return run_tool(command, args.seconds, args.log, args.times, args.start_after, args.start_limit, args.grace)
        if args.step == "collect":
            collect_run(args.tool, args.run_dir, args.dest, args.exit_code)
            return 0
    except BaselineError as exc:
        print(f"baselines: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"baselines: {exc.filename}: {exc.strerror or exc}", file=sys.stderr)
        return 1
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
