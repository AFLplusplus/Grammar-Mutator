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
       python -m grammar_mutator.campaign.collect run INSTANCE DEST --exit-code N --log LOG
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
run       Copy the stats files of the AFL++ instance folder INSTANCE into
          DEST, keep the queue files in DEST/queue.tar.gz, and add the exit
          code, the seeds that timed out (from the afl-fuzz output LOG), and
          the queue, crash, and hang counts to DEST/run.txt.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tarfile
from pathlib import Path

USAGE = (
    "usage: python -m grammar_mutator.campaign.collect seed-sha DIR\n"
    "       python -m grammar_mutator.campaign.collect hashes JS_DIR RUBY_DIR GENERATED_DIR SHIMS [QJS_DIR]\n"
    "       python -m grammar_mutator.campaign.collect check-hashes EXPECTED JS_DIR RUBY_DIR GENERATED_DIR SHIMS"
    " [QJS_DIR]\n"
    "       python -m grammar_mutator.campaign.collect select LIST FETCHED DEST\n"
    "       python -m grammar_mutator.campaign.collect run INSTANCE DEST --exit-code N --log LOG\n"
    "       python -m grammar_mutator.campaign.collect -h | --help"
)

# The files of an AFL++ instance folder that a result keeps
STATS_FILES = ("fuzzer_stats", "plot_data", "grammar_mutator_stats")

# The archive of the queue files in the result folder of a run. The coverage
# replay reads it (doc/coverage.md).
QUEUE_ARCHIVE = "queue.tar.gz"

# The largest number of names in an error message
NAMES_IN_ERROR = 5

# The text of the afl-fuzz warning for a seed that times out in the dry run.
# With -t, AFL++ skips such a seed and does not stop.
SEED_TIMEOUT_TEXT = "results in a timeout"


class CollectError(Exception):
    """A problem with the input of a step. The message tells the person."""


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
    partial = archive.with_name(f".{archive.name}.partial")
    with tarfile.open(partial, "w:gz") as tar:
        for name in sorted(entries(queue)):
            tar.add(queue / name, arcname=f"queue/{name}", recursive=False)
    os.replace(partial, archive)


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
        lines.append(f"crashes: {len(entries(instance / 'crashes'))}")
        lines.append(f"hangs: {len(entries(instance / 'hangs'))}")
        for label, value in sorted(count_labels(queue).items()):
            lines.append(f"op.{label}: {value}")
    with open(dest / "run.txt", "a", encoding="utf-8") as handle:
        handle.write("".join(f"{line}\n" for line in lines))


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
        if len(argv) == 7 and argv[0] == "run" and argv[3] == "--exit-code" and argv[5] == "--log":
            try:
                code = int(argv[4])
            except ValueError:
                raise CollectError(f"exit code {argv[4]!r} is not a number") from None
            collect_run(Path(argv[1]), Path(argv[2]), code, Path(argv[6]))
            return 0
    except CollectError as exc:
        print(f"collect.py: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"collect.py: {exc.filename}: {exc.strerror or exc}", file=sys.stderr)
        return 1
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
