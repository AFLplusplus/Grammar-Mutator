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
"""Helper steps of the smoke campaign.

Usage: python -m grammar_mutator.campaign.collect seed-sha DIR
       python -m grammar_mutator.campaign.collect hashes JS_DIR RUBY_DIR GENERATED_DIR SHIMS [QJS_DIR]
       python -m grammar_mutator.campaign.collect check-hashes EXPECTED JS_DIR RUBY_DIR GENERATED_DIR SHIMS [QJS_DIR]
       python -m grammar_mutator.campaign.collect select LIST FETCHED DEST
       python -m grammar_mutator.campaign.collect subset SRC DEST COUNT [--max-bytes N] [--left-out FILE]
       python -m grammar_mutator.campaign.collect run INSTANCE DEST --exit-code N --log LOG
       python -m grammar_mutator.campaign.collect resume RUN_DIR DEST PLANNED [--dry-run]
       python -m grammar_mutator.campaign.collect -h | --help

seed-sha  Print the SHA-256 of a seed set: the sorted relative paths of all
          files in DIR and the SHA-256 of each file.
hashes    Print the "key: value" lines of the SHA-256 of the JavaScript seed
          set, the Ruby seed set from the mruby sources, the generated Ruby
          seed set, shims.js, and the QuickJS seed set (only with QJS_DIR).
check-hashes
          Compare these hashes with the lines in EXPECTED. Exit with 1 and
          name the hashes that differ.
select    Copy the seeds named in LIST (one name per line) from anywhere
          under FETCHED into DEST, flat. DEST is made again. Print the count.
subset    Copy the first COUNT files of the folder SRC into DEST, in the
          ascending order of the SHA-256 of their content as hex text. A
          tie goes by the file name. A COUNT larger than the set copies the
          whole set; COUNT can be "all". DEST is made again. Print the
          number of copied files. With --max-bytes N, only the files of at
          most N bytes count: the limit applies before COUNT. A limit that
          leaves no file is an error with the exit status 3 (any other
          error: 1). With --left-out FILE, write the names of the files
          that the limit leaves out to FILE, one name for each line, in the
          same order.
run       Copy the stats files of the AFL++ instance folder INSTANCE into
          DEST, keep the queue files in DEST/queue.tar.gz, and add the exit
          code, the seeds that timed out (from the afl-fuzz output LOG), and
          the queue, crash, and hang counts to DEST/run.txt. The crash and
          hang counts include the backup folders of a resumed run
          (crashes.<time> and hangs.<time>). If the run has crash files,
          keep them in DEST/crashes.tar.gz.
resume    Tell how to continue the run in RUN_DIR (the folder with the AFL++
          instance folder default/, or the folder of a Nautilus or Fuzzilli
          run) after a stop. PLANNED is the planned time in seconds. Print
          "finished" if the run has its finished mark (in RUN_DIR, or the
          line "finished: yes" in DEST/run.txt), "fresh" if the run wrote
          no fuzz time (AFL++: no fuzzer_stats; Nautilus and Fuzzilli: no
          times file), or "resume SECONDS COUNT": the time left (at least
          1 s) and the number of this resume. For a resume, remove the counts of the stopped session
          from DEST/run.txt and set its resumes and resumed_utc lines.
          With --dry-run, change no file.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tarfile
import time
from pathlib import Path

USAGE = (
    "usage: python -m grammar_mutator.campaign.collect seed-sha DIR\n"
    "       python -m grammar_mutator.campaign.collect hashes JS_DIR RUBY_DIR GENERATED_DIR SHIMS [QJS_DIR]\n"
    "       python -m grammar_mutator.campaign.collect check-hashes EXPECTED JS_DIR RUBY_DIR GENERATED_DIR SHIMS"
    " [QJS_DIR]\n"
    "       python -m grammar_mutator.campaign.collect select LIST FETCHED DEST\n"
    "       python -m grammar_mutator.campaign.collect subset SRC DEST COUNT [--max-bytes N] [--left-out FILE]\n"
    "       python -m grammar_mutator.campaign.collect run INSTANCE DEST --exit-code N --log LOG\n"
    "       python -m grammar_mutator.campaign.collect resume RUN_DIR DEST PLANNED [--dry-run]\n"
    "       python -m grammar_mutator.campaign.collect -h | --help"
)

# The files of an AFL++ instance folder that a result keeps
STATS_FILES = ("fuzzer_stats", "plot_data", "grammar_mutator_stats")

# The archive of the queue files in the result folder of a run. The coverage
# replay reads it (doc/coverage.md).
QUEUE_ARCHIVE = "queue.tar.gz"

# The archive of the crash files in the result folder of an AFL++ run. The
# crash files stay private (see .gitignore).
CRASH_ARCHIVE = "crashes.tar.gz"

# The largest number of names in an error message
NAMES_IN_ERROR = 5

# The file that in-container.sh writes into the work folder of a run when the
# run ends by itself (not by a stop), and the key of the line "finished: yes"
# that it adds to run.txt. A resume does not run such a run again.
FINISHED_MARK = "finished"

# The lines of run.txt that a resume sets again
RESUME_KEYS = ("resumes", "resumed_utc")

# The first line that collect_run adds to run.txt
FIRST_COUNT_KEY = "exit_code"

# The text of the afl-fuzz warning for a seed that times out in the dry run.
# With -t, AFL++ skips such a seed and does not stop.
SEED_TIMEOUT_TEXT = "results in a timeout"


class CollectError(Exception):
    """A problem with the input of a step. The message tells the person."""


class NoSeedError(CollectError):
    """A size limit that leaves no seed. The command exits with NO_SEED_STATUS."""


# The exit status of "collect subset" for a limit that leaves no seed
NO_SEED_STATUS = 3


def file_sha(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def seed_sha(folder: Path) -> str:
    """Return the SHA-256 of the seed set in FOLDER.

    For each regular file, in byte order of the relative POSIX paths, the
    hash takes "<relative path>\\0<SHA-256 of the content>\\n".
    """
    folder = Path(folder)
    paths = sorted(
        (p for p in folder.rglob("*") if p.is_file()),
        key=lambda p: p.relative_to(folder).as_posix().encode("utf-8"),
    )
    digest = hashlib.sha256()
    for path in paths:
        name = path.relative_to(folder).as_posix()
        digest.update(f"{name}\0{file_sha(path)}\n".encode())
    return digest.hexdigest()


def seed_hashes(js_dir: Path, ruby_dir: Path, generated_dir: Path, shims: Path, qjs_dir: Path | None = None) -> dict:
    """Return the hashes that identify the seeds of a campaign.

    RUBY_DIR holds the Ruby seeds from the mruby sources, and GENERATED_DIR
    the Ruby seeds of the grammar generator. QJS_DIR is the QuickJS seed set:
    the JavaScript seeds that QuickJS runs.
    """
    hashes = {
        "seeds_javascript_sha256": seed_sha(js_dir),
        "seeds_ruby_sha256": seed_sha(ruby_dir),
        "seeds_ruby_generated_sha256": seed_sha(generated_dir),
        "shims_sha256": file_sha(shims),
    }
    if qjs_dir is not None:
        hashes["seeds_quickjs_sha256"] = seed_sha(qjs_dir)
    return hashes


def check_seed_hashes(
    expected_file: Path, js_dir: Path, ruby_dir: Path, generated_dir: Path, shims: Path, qjs_dir: Path | None = None
) -> list:
    """Return the names of the hashes that differ from EXPECTED_FILE.

    A hash that EXPECTED_FILE does not hold also differs.
    """
    expected = {}
    with open(expected_file, encoding="utf-8") as handle:
        for line in handle:
            key, sep, value = line.partition(":")
            if sep:
                expected[key.strip()] = value.strip()
    actual = seed_hashes(js_dir, ruby_dir, generated_dir, shims, qjs_dir)
    return [key for key, value in actual.items() if expected.get(key) != value]


def some(names: list) -> str:
    """Return the first names of a list for an error message."""
    shown = ", ".join(names[:NAMES_IN_ERROR])
    if len(names) > NAMES_IN_ERROR:
        shown += f", and {len(names) - NAMES_IN_ERROR} more"
    return shown


def select_seeds(names_file: Path, fetched: Path, dest: Path) -> int:
    """Copy the seeds named in NAMES_FILE from under FETCHED into DEST.

    DEST is removed and made again, so it holds only the named seeds.
    Return the number of seeds.
    """
    with open(names_file, encoding="utf-8") as handle:
        names = [line.strip() for line in handle if line.strip()]
    found = {}
    duplicates = set()
    for path in Path(fetched).rglob("*"):
        if not path.is_file():
            continue
        if path.name in found:
            duplicates.add(path.name)
        found[path.name] = path
    wanted_duplicates = sorted(duplicates.intersection(names))
    if wanted_duplicates:
        raise CollectError(f"{fetched}: more than one file has the name {some(wanted_duplicates)}")
    missing = [name for name in names if name not in found]
    if missing:
        raise CollectError(f"{fetched}: no seed with the name {some(missing)}")
    dest = Path(dest)
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    for name in names:
        shutil.copyfile(found[name], dest / name)
    return len(names)


def subset_seeds(
    src: Path,
    dest: Path,
    count: int | None,
    max_bytes: int | None = None,
    left_out: Path | None = None,
) -> int:
    """Copy the first COUNT files of SRC into DEST, in the order of the
    SHA-256 of their content (see the usage text). COUNT None means all
    files. With MAX_BYTES, only the files of at most MAX_BYTES bytes count,
    before COUNT is applied; no such file is an error. With LEFT_OUT, write
    the names of the files over the limit to that file, in the same order.

    The order uses no file name (except for a tie), no coverage, and no
    result. So a larger COUNT gives a set that holds the smaller sets.
    Return the number of copied files.
    """
    files = sorted((p for p in Path(src).iterdir() if p.is_file()), key=lambda p: (file_sha(p), p.name))
    if max_bytes is not None:
        small = [p for p in files if p.stat().st_size <= max_bytes]
        if not small:
            raise NoSeedError(f"{src}: no seed has at most {max_bytes} bytes")
        if left_out is not None:
            kept = {p.name for p in small}
            Path(left_out).write_text("".join(f"{p.name}\n" for p in files if p.name not in kept))
        files = small
    chosen = files if count is None else files[:count]
    dest = Path(dest)
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    for path in chosen:
        shutil.copyfile(path, dest / path.name)
    return len(chosen)


MAX_BYTES_LIMIT = 1073741824


def whole_number(text: str, what: str, upper: int | None = None) -> int:
    """Return TEXT as a whole number greater than 0 (no sign, no leading 0),
    and at most UPPER if given."""
    if not (text.isascii() and text.isdigit()) or text.startswith("0"):
        raise CollectError(f"{what} {text!r} is not a whole number greater than 0")
    if upper is not None and int(text) > upper:
        raise CollectError(f"{what} {text!r} is not a whole number from 1 to {upper}")
    return int(text)


def label_of(name: str) -> str:
    """Return the "op:" label of a queue file name: the stage that found it.

    A name with "orig:" before the first "op:" is a seed: the original name
    of a seed can hold an "op:" part, for example if the seeds are the queue
    of an earlier run. Any other name without "op:" is "other".
    """
    for part in name.split(","):
        if part.startswith("orig:"):
            return "seed"
        if part.startswith("op:"):
            return part[len("op:") :]
    return "other"


def count_labels(names: list) -> dict:
    """Count queue file names by their "op:" label (see label_of)."""
    counts = {}
    for name in names:
        label = label_of(name)
        counts[label] = counts.get(label, 0) + 1
    return counts


def entries(folder: Path) -> list:
    """Return the names of the files in FOLDER, without dot files and README.txt."""
    if not folder.is_dir():
        return []
    return [p.name for p in folder.iterdir() if p.is_file() and not p.name.startswith(".") and p.name != "README.txt"]


def archive_queue(queue: Path, archive: Path) -> None:
    """Write the test cases of the AFL++ queue folder QUEUE to ARCHIVE.

    ARCHIVE is a gzip tar file with the members queue/<name>. It holds no dot
    files (for example .state) and no tree files, because the coverage replay
    needs only the test cases. The file appears only when it is complete.
    """
    archive_queues([(queue, "")], archive)


def archive_queues(sources: list, archive: Path, top: str = "queue") -> None:
    """Write the test cases of several queue folders to ARCHIVE, as
    archive_queue does. SOURCES holds (folder, prefix) pairs: the member of
    a file is <TOP>/<prefix><name>."""
    partial = archive.with_name(f".{archive.name}.partial")
    with tarfile.open(partial, "w:gz") as tar:
        for queue, prefix in sources:
            for name in sorted(entries(queue)):
                tar.add(queue / name, arcname=f"{top}/{prefix}{name}", recursive=False)
    os.replace(partial, archive)


def archive_crashes(instance: Path, archive: Path) -> None:
    """Write the crash files of an AFL++ instance to ARCHIVE, if it has any.

    The members are crashes/<name>, and crashes/<backup>/<name> for the
    backup folders of a resumed run (see found_files). The archive holds no
    README.txt and no dot files. If the archive cannot be written (for
    example, the disk is full), print a warning and write no archive.
    """
    sources = [(instance / "crashes", "")]
    sources += [(folder, f"{folder.name}/") for folder in sorted(instance.glob("crashes.*"))]
    if not any(entries(folder) for folder, _ in sources):
        return
    try:
        archive_queues(sources, archive, top="crashes")
    except OSError as exc:
        # The counts of run.txt matter more than the archive: warn and go on
        print(f"collect.py: warning: cannot write {archive.name}: {exc}", file=sys.stderr)
        archive.with_name(f".{archive.name}.partial").unlink(missing_ok=True)


def found_files(instance: Path, kind: str) -> list:
    """Return the names of the crash or hang files of an AFL++ instance.

    KIND is "crashes" or "hangs". A resumed run moves the old files of the
    folder to a backup folder <KIND>.<time>, so the backups also count.
    """
    names = entries(instance / kind)
    for folder in sorted(instance.glob(f"{kind}.*")):
        names += entries(folder)
    return names


def seed_timeouts(log: Path) -> int | None:
    """Count the seeds that timed out in the dry run, or None without LOG."""
    try:
        with open(log, encoding="utf-8", errors="replace") as handle:
            return sum(SEED_TIMEOUT_TEXT in line for line in handle)
    except FileNotFoundError:
        return None


def collect_run(instance: Path, dest: Path, exit_code: int, log: Path) -> None:
    """Copy the stats files and the queue of INSTANCE to DEST, and add counts to run.txt.

    LOG is the output of afl-fuzz. Without it, run.txt gets no seed_timeouts
    line.
    """
    instance = Path(instance)
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    lines = [f"exit_code: {exit_code}"]
    timeouts = seed_timeouts(Path(log))
    if timeouts is not None:
        lines.append(f"seed_timeouts: {timeouts}")
    if instance.is_dir():
        for name in STATS_FILES:
            if (instance / name).is_file():
                shutil.copyfile(instance / name, dest / name)
        queue = entries(instance / "queue")
        if (instance / "queue").is_dir():
            archive_queue(instance / "queue", dest / QUEUE_ARCHIVE)
        lines.append(f"queue: {len(queue)}")
        lines.append(f"crashes: {len(found_files(instance, 'crashes'))}")
        archive_crashes(instance, dest / CRASH_ARCHIVE)
        lines.append(f"hangs: {len(found_files(instance, 'hangs'))}")
        for label, value in sorted(count_labels(queue).items()):
            lines.append(f"op.{label}: {value}")
    with open(dest / "run.txt", "a", encoding="utf-8") as handle:
        handle.write("".join(f"{line}\n" for line in lines))


def run_time(stats: Path) -> int | None:
    """Return the run_time of an AFL++ fuzzer_stats file, or None."""
    try:
        with open(stats, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                key, sep, value = line.partition(":")
                if sep and key.strip() == "run_time":
                    return int(value.strip())
    except (FileNotFoundError, ValueError):
        return None
    return None


def tool_seconds(run_dir: Path) -> int | None:
    """Return the fuzz time of a Nautilus or Fuzzilli run in RUN_DIR, or None.

    The run step of grammar_mutator.campaign.baselines writes times.txt, also
    while the tool runs. A resume keeps the file of each earlier session as
    times-<i>.txt. The fuzz time is the sum over these files.
    """
    files = [run_dir / "times.txt", *sorted(run_dir.glob("times-*.txt"))]
    total = None
    for path in files:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except FileNotFoundError:
            continue
        for line in lines:
            key, sep, value = line.partition(":")
            if sep and key.strip() == "fuzz_seconds" and value.strip().isdigit():
                total = (total or 0) + int(value.strip())
    return total


def result_finished(run_txt: Path) -> bool:
    """True if run.txt has the line "finished: yes" (see in-container.sh)."""
    try:
        lines = run_txt.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return False
    return any(
        key.strip() == FINISHED_MARK and value.strip() == "yes"
        for key, _, value in (line.partition(":") for line in lines)
    )


def resume_run(run_dir: Path, dest: Path, planned: int, write: bool = True) -> str:
    """Tell how to continue the run in RUN_DIR after a stop.

    Return "finished", "fresh", or "resume SECONDS COUNT" (see the usage
    text). For a resume, write DEST/run.txt again (unless not WRITE): the
    lines before the counts of the stopped session, and the resumes and
    resumed_utc lines.
    """
    run_dir = Path(run_dir)
    dest = Path(dest)
    if (run_dir / FINISHED_MARK).exists() or result_finished(dest / "run.txt"):
        return "finished"
    seconds = run_time(run_dir / "default" / "fuzzer_stats")
    if seconds is None:
        # A Nautilus or Fuzzilli run has no fuzzer_stats
        seconds = tool_seconds(run_dir)
    if seconds is None:
        return "fresh"
    header = []
    resumes = 0
    run_txt = dest / "run.txt"
    if run_txt.is_file():
        for line in run_txt.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition(":")
            key = key.strip()
            if key == FIRST_COUNT_KEY:
                break
            if key == "resumes" and value.strip().isdigit():
                resumes = int(value.strip())
            if key not in RESUME_KEYS:
                header.append(line)
    resumes += 1
    answer = f"resume {max(planned - seconds, 1)} {resumes}"
    if not write:
        return answer
    header.append(f"resumes: {resumes}")
    header.append(f"resumed_utc: {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}")
    dest.mkdir(parents=True, exist_ok=True)
    run_txt.write_text("".join(f"{line}\n" for line in header), encoding="utf-8")
    return answer


def main(argv: list) -> int:
    if any(a in ("-h", "--help") for a in argv):
        print(USAGE)
        return 0
    try:
        if len(argv) == 2 and argv[0] == "seed-sha":
            print(seed_sha(Path(argv[1])))
            return 0
        if len(argv) in (5, 6) and argv[0] == "hashes":
            hashes = seed_hashes(*(Path(a) for a in argv[1:]))
            for key, value in hashes.items():
                print(f"{key}: {value}")
            return 0
        if len(argv) in (6, 7) and argv[0] == "check-hashes":
            paths = [Path(a) for a in argv[1:]]
            different = check_seed_hashes(*paths)
            if different:
                raise CollectError(f"the seeds differ from {argv[1]}: {', '.join(different)}")
            return 0
        if len(argv) == 4 and argv[0] == "select":
            print(select_seeds(Path(argv[1]), Path(argv[2]), Path(argv[3])))
            return 0
        if len(argv) >= 4 and argv[0] == "subset":
            count = None if argv[3] == "all" else whole_number(argv[3], "count")
            options = argv[4:]
            if len(options) % 2 or any(o not in ("--max-bytes", "--left-out") for o in options[::2]):
                raise CollectError(f"unknown subset option in {' '.join(options)}")
            given = dict(zip(options[::2], options[1::2], strict=True))
            if len(given) != len(options) // 2:
                raise CollectError("an option of subset is given twice")
            max_bytes = (
                whole_number(given["--max-bytes"], "max bytes", MAX_BYTES_LIMIT) if "--max-bytes" in given else None
            )
            left_out = Path(given["--left-out"]) if "--left-out" in given else None
            print(subset_seeds(Path(argv[1]), Path(argv[2]), count, max_bytes, left_out))
            return 0
        if len(argv) == 7 and argv[0] == "run" and argv[3] == "--exit-code" and argv[5] == "--log":
            try:
                code = int(argv[4])
            except ValueError:
                raise CollectError(f"exit code {argv[4]!r} is not a number") from None
            collect_run(Path(argv[1]), Path(argv[2]), code, Path(argv[6]))
            return 0
        if argv[:1] == ["resume"] and (len(argv) == 4 or (len(argv) == 5 and argv[4] == "--dry-run")):
            if not argv[3].isdigit() or int(argv[3]) == 0:
                raise CollectError(f"planned time {argv[3]!r} is not a whole number greater than 0")
            print(resume_run(Path(argv[1]), Path(argv[2]), int(argv[3]), write=len(argv) == 4))
            return 0
    except CollectError as exc:
        print(f"collect.py: {exc}", file=sys.stderr)
        return NO_SEED_STATUS if isinstance(exc, NoSeedError) else 1
    except OSError as exc:
        print(f"collect.py: {exc.filename}: {exc.strerror or exc}", file=sys.stderr)
        return 1
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
