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
"""Unit tests for grammar_mutator.campaign.collect and .report.

Run them with `make test-python`.
"""

from __future__ import annotations

import contextlib
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from elf_helpers import make_elf
from test_afl_dict import afl_read

from grammar_mutator.campaign import baselines, collect, report
from grammar_mutator.grammar.g4_c_gen import PARSE_MAP_VERSION

CAMPAIGN_DIR = Path(__file__).resolve().parents[2] / "campaign"

QUEUE_NAMES = [
    "id:000000,time:0,execs:0,orig:a.rb",
    "id:000001,src:000000,time:5,execs:9,op:gm-rules,pos:0,+cov",
    "id:000002,src:000000,time:6,execs:12,op:havoc,rep:2",
    "id:000003,src:000001,time:7,execs:20,op:gm-rules",
    "id:000004,sync:other,src:000001",
]


def write(path: Path, data: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        path.write_bytes(data)
    else:
        path.write_text(data, encoding="utf-8")


def write_queue_archive(path: Path) -> None:
    """Write a queue archive with one test case, queue/id:000000."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = b"1;\n"
    with tarfile.open(path, "w:gz") as archive:
        info = tarfile.TarInfo("queue/id:000000")
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))


def write_crash_archive(path: Path, files: dict) -> None:
    """Write a crash archive with the files crashes/<name> of FILES ({name: bytes})."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(path, "w:gz") as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(f"crashes/{name}")
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))


def run_cli(module, argv: list) -> tuple:
    """Run main() and return the status, stdout, and stderr."""
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        status = module.main(argv)
    return status, out.getvalue(), err.getvalue()


class TempDirTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()


class CollectTest(TempDirTest):
    def test_seed_sha_is_stable_and_sensitive(self) -> None:
        one = self.dir / "one"
        two = self.dir / "two"
        write(one / "a.js", "1")
        write(one / "sub" / "b.js", "2")
        write(two / "sub" / "b.js", "2")
        write(two / "a.js", "1")
        base = collect.seed_sha(one)
        self.assertEqual(base, collect.seed_sha(two))
        self.assertRegex(base, r"^[0-9a-f]{64}$")

        write(two / "a.js", "x")
        self.assertNotEqual(base, collect.seed_sha(two))
        write(two / "a.js", "1")
        (two / "a.js").rename(two / "c.js")
        self.assertNotEqual(base, collect.seed_sha(two))
        (two / "c.js").rename(two / "a.js")
        self.assertEqual(base, collect.seed_sha(two))
        write(two / "empty.js", "")
        self.assertNotEqual(base, collect.seed_sha(two))

    def test_select_copies_flat(self) -> None:
        fetched = self.dir / "fetched"
        write(fetched / "a" / "x.js", "x")
        write(fetched / "b" / "y.js", b"y\x00")
        write(fetched / "b" / "unused.js", "u")
        names = self.dir / "list.txt"
        write(names, "y.js\n\nx.js\n")
        dest = self.dir / "dest"
        self.assertEqual(collect.select_seeds(names, fetched, dest), 2)
        self.assertEqual(sorted(p.name for p in dest.iterdir()), ["x.js", "y.js"])
        self.assertEqual((dest / "x.js").read_bytes(), b"x")
        self.assertEqual((dest / "y.js").read_bytes(), b"y\x00")

    def test_select_replaces_old_content(self) -> None:
        fetched = self.dir / "fetched"
        write(fetched / "a" / "x.js", "x")
        names = self.dir / "list.txt"
        write(names, "x.js\n")
        dest = self.dir / "dest"
        write(dest / "old.js", "old")
        collect.select_seeds(names, fetched, dest)
        self.assertEqual(sorted(p.name for p in dest.iterdir()), ["x.js"])

    def test_select_missing_name(self) -> None:
        fetched = self.dir / "fetched"
        write(fetched / "a" / "x.js", "x")
        names = self.dir / "list.txt"
        write(names, "x.js\nz.js\n")
        dest = self.dir / "dest"
        with self.assertRaises(collect.CollectError) as caught:
            collect.select_seeds(names, fetched, dest)
        self.assertIn("z.js", str(caught.exception))
        self.assertFalse(dest.exists())

    def test_select_duplicate_name(self) -> None:
        fetched = self.dir / "fetched"
        write(fetched / "a" / "x.js", "x")
        write(fetched / "b" / "x.js", "x2")
        names = self.dir / "list.txt"
        write(names, "x.js\n")
        with self.assertRaises(collect.CollectError) as caught:
            collect.select_seeds(names, fetched, self.dir / "dest")
        self.assertIn("x.js", str(caught.exception))

    def test_subset_takes_the_first_files_in_hash_order(self) -> None:
        # The SHA-256 of b"c" starts with 2e7d, of b"b" with 3e23, and of
        # b"a" with ca97. The file with the highest hash has the middle name
        # and is written first, so an order by name (either way) or by
        # write time gives another subset.
        src = self.dir / "src"
        write(src / "m.js", "a")
        write(src / "a.js", "c")
        write(src / "z.js", "b")
        dest = self.dir / "dest"
        write(dest / "old.js", "old")
        status, out, err = run_cli(collect, ["subset", str(src), str(dest), "2"])
        self.assertEqual((status, out), (0, "2\n"), err)
        self.assertEqual(sorted(p.name for p in dest.iterdir()), ["a.js", "z.js"])
        self.assertEqual((dest / "a.js").read_text(), "c")
        # A larger count holds the smaller subset
        collect.subset_seeds(src, dest, 1)
        self.assertEqual(sorted(p.name for p in dest.iterdir()), ["a.js"])

    def test_subset_of_a_larger_count_is_the_whole_set(self) -> None:
        src = self.dir / "src"
        for name in ("x.rb", "y.rb", "z.rb"):
            write(src / name, name)
        dest = self.dir / "dest"
        self.assertEqual(collect.subset_seeds(src, dest, 50), 3)
        self.assertEqual(sorted(p.name for p in dest.iterdir()), ["x.rb", "y.rb", "z.rb"])
        self.assertEqual(collect.subset_seeds(src, dest, 3), 3)

    def test_subset_breaks_a_tie_by_name(self) -> None:
        src = self.dir / "src"
        write(src / "b.js", "same")
        write(src / "a.js", "same")
        write(src / "c.js", "other")
        dest = self.dir / "dest"
        # b"same" has a lower hash (0967...) than b"other" (d9298a...)
        self.assertEqual(collect.subset_seeds(src, dest, 1), 1)
        self.assertEqual([p.name for p in dest.iterdir()], ["a.js"])
        collect.subset_seeds(src, dest, 2)
        self.assertEqual(sorted(p.name for p in dest.iterdir()), ["a.js", "b.js"])

    def sized_seeds(self) -> Path:
        """A folder with files of 10, 50, and 51 bytes. The file of 51 bytes
        is first in the hash order, and the file of 10 bytes is last."""
        src = self.dir / "sized"
        by_hash = sorted(
            (hashlib.sha256(bytes([i]) * size).hexdigest(), i, size) for i in range(40) for size in (10, 50, 51)
        )
        first = next(item for item in by_hash if item[2] == 51)
        middle = next(item for item in by_hash if item[2] == 50 and item[0] > first[0])
        last = next(item for item in reversed(by_hash) if item[2] == 10 and item[0] > middle[0])
        for name, (_, i, size) in (("big.js", first), ("mid.js", middle), ("tiny.js", last)):
            write(src / name, bytes([i]) * size)
        return src

    def test_subset_max_bytes_leaves_out_the_large_files(self) -> None:
        src = self.sized_seeds()
        dest = self.dir / "dest"
        left = self.dir / "left.txt"
        status, out, err = run_cli(
            collect, ["subset", str(src), str(dest), "all", "--max-bytes", "50", "--left-out", str(left)]
        )
        self.assertEqual((status, out), (0, "2\n"), err)
        self.assertEqual(sorted(p.name for p in dest.iterdir()), ["mid.js", "tiny.js"])
        self.assertEqual(left.read_text(), "big.js\n")
        # The limit is "at most": the file of 50 bytes stays, at 49 it goes,
        # in the hash order
        collect.subset_seeds(src, dest, None, 49, left)
        self.assertEqual(sorted(p.name for p in dest.iterdir()), ["tiny.js"])
        self.assertEqual(left.read_text(), "big.js\nmid.js\n")

    def test_subset_max_bytes_applies_before_the_count(self) -> None:
        # big.js is first in the hash order. With the limit, it does not use
        # the place of the count.
        src = self.sized_seeds()
        dest = self.dir / "dest"
        self.assertEqual(collect.subset_seeds(src, dest, 1), 1)
        self.assertEqual([p.name for p in dest.iterdir()], ["big.js"])
        self.assertEqual(collect.subset_seeds(src, dest, 1, 50), 1)
        self.assertEqual([p.name for p in dest.iterdir()], ["mid.js"])
        self.assertEqual(collect.subset_seeds(src, dest, 5, 50), 2)

    def test_subset_without_the_limit_is_as_before(self) -> None:
        src = self.sized_seeds()
        dest = self.dir / "dest"
        left = self.dir / "left.txt"
        self.assertEqual(collect.subset_seeds(src, dest, 2), 2)
        self.assertEqual(sorted(p.name for p in dest.iterdir()), ["big.js", "mid.js"])
        # All means no count. --left-out writes no file without a limit.
        status, out, err = run_cli(collect, ["subset", str(src), str(dest), "all", "--left-out", str(left)])
        self.assertEqual((status, out), (0, "3\n"), err)
        self.assertEqual(len(list(dest.iterdir())), 3)
        self.assertFalse(left.exists())

    def test_subset_max_bytes_errors(self) -> None:
        src = self.sized_seeds()
        dest = self.dir / "dest"
        # A limit that leaves no seed has its own exit status
        status, _, err = run_cli(collect, ["subset", str(src), str(dest), "all", "--max-bytes", "9"])
        self.assertEqual(status, 3)
        self.assertIn("no seed has at most 9 bytes", err)
        self.assertFalse(dest.exists())
        # No record of the left-out names when the check fails
        left = self.dir / "left.txt"
        status, _, err = run_cli(
            collect, ["subset", str(src), str(dest), "all", "--max-bytes", "9", "--left-out", str(left)]
        )
        self.assertEqual(status, 3)
        self.assertFalse(left.exists())
        status, _, err = run_cli(collect, ["subset", str(src), str(dest), "all", "--max-bytes", "1073741825"])
        self.assertEqual(status, 1)
        self.assertIn("is not a whole number from 1 to 1073741824", err)
        for args in (
            ["--max-bytes", "0"],
            ["--max-bytes", "x"],
            ["--max-bytes", "-5"],
            ["--max-bytes"],
            ["--other", "1"],
        ):
            with self.subTest(args=args):
                status, _, err = run_cli(collect, ["subset", str(src), str(dest), "all", *args])
                self.assertEqual(status, 1, err)
                self.assertFalse(dest.exists())

    def test_label_of_a_seed_from_an_earlier_queue(self) -> None:
        # An AFL++ queue used as seeds: the name of the seed holds the "op:"
        # of the earlier run after "orig:"
        self.assertEqual(collect.label_of("id:000005,time:0,execs:0,orig:id:000123,src:000045,op:havoc,rep:4"), "seed")
        self.assertEqual(collect.label_of("id:000006,src:000005,time:9,execs:99,op:gm-splice,+cov"), "gm-splice")
        self.assertEqual(collect.label_of("seed.js"), "other")

    def test_count_labels(self) -> None:
        self.assertEqual(
            collect.count_labels(QUEUE_NAMES),
            {"seed": 1, "gm-rules": 2, "havoc": 1, "other": 1},
        )

    def make_instance(self) -> Path:
        instance = self.dir / "out" / "default"
        write(instance / "fuzzer_stats", "run_time          : 300\n")
        write(instance / "plot_data", "# relative_time, edges_found\n")
        write(instance / "grammar_mutator_stats", "# unix_time\n")
        for name in QUEUE_NAMES:
            write(instance / "queue" / name, "q")
        (instance / "queue" / ".state").mkdir()
        write(instance / "crashes" / "README.txt", "readme")
        write(instance / "crashes" / "id:000000,sig:11,src:000001", "c")
        (instance / "hangs").mkdir()
        return instance

    def make_log(self) -> Path:
        """Write an afl-fuzz.log with two seed timeouts beside the instance."""
        log = self.dir / "out" / "afl-fuzz.log"
        write(
            log,
            b"[!] WARNING: Test case results in a timeout (skipping)\n"
            b"[!] WARNING: Test case 'x' results in a timeout, skipping\n"
            b"other line \xff\n",
        )
        return log

    def test_collect_run_copies_and_counts(self) -> None:
        instance = self.make_instance()
        dest = self.dir / "result" / "ruby-custom"
        write(dest / "run.txt", "run: ruby-custom\n")
        collect.collect_run(instance, dest, 0, self.make_log())
        for name in ("fuzzer_stats", "plot_data", "grammar_mutator_stats"):
            self.assertEqual((dest / name).read_bytes(), (instance / name).read_bytes())
        self.assertEqual(
            (dest / "run.txt").read_text(encoding="utf-8").splitlines(),
            [
                "run: ruby-custom",
                "exit_code: 0",
                "seed_timeouts: 2",
                "queue: 5",
                "crashes: 1",
                "hangs: 0",
                "op.gm-rules: 2",
                "op.havoc: 1",
                "op.other: 1",
                "op.seed: 1",
            ],
        )

    def test_collect_run_keeps_the_queue_files(self) -> None:
        # The coverage replay needs the queue files: not the dot files of
        # AFL++, and not the tree files of the mutator
        instance = self.make_instance()
        write(instance / "queue" / QUEUE_NAMES[1], "rules output")
        write(instance / "queue" / ".state" / "auto_extras" / "x", "e")
        write(instance / "trees" / QUEUE_NAMES[0], "tree")
        dest = self.dir / "result" / "ruby-custom"
        write(dest / "run.txt", "run: ruby-custom\n")
        collect.collect_run(instance, dest, 0, self.make_log())
        with tarfile.open(dest / "queue.tar.gz", "r:gz") as archive:
            self.assertEqual(sorted(archive.getnames()), sorted(f"queue/{name}" for name in QUEUE_NAMES))
            member = archive.extractfile(f"queue/{QUEUE_NAMES[1]}")
            assert member is not None
            self.assertEqual(member.read(), b"rules output")
        self.assertEqual([p.name for p in dest.iterdir() if p.name.startswith(".")], [])

    def test_queue_archives_stay_out_of_the_repository(self) -> None:
        # The default result folder is in doc/campaigns
        for path in ("doc/campaigns/2026-12-01/js-custom/queue.tar.gz", "doc/campaigns/x-2/ruby-mixed-3/queue.tar.gz"):
            with self.subTest(path=path):
                result = subprocess.run(
                    ["git", "check-ignore", "-q", "--no-index", path], cwd=CAMPAIGN_DIR.parent, check=False
                )
                self.assertEqual(result.returncode, 0, f"{path} is not ignored")

    def test_collect_run_counts_the_backups_of_a_resume(self) -> None:
        # A resumed AFL++ run moves the old crashes and hangs to
        # crashes.<time> and hangs.<time>
        instance = self.make_instance()
        write(instance / "crashes.2026-12-07-01:02:03" / "id:000000,sig:06,src:000002", "c")
        write(instance / "crashes.2026-12-07-01:02:03" / "id:000001,sig:11,src:000003", "c")
        write(instance / "crashes.2026-12-07-01:02:03" / "README.txt", "readme")
        write(instance / "hangs.2026-12-07-01:02:03" / "id:000000,src:000001", "h")
        write(instance / "crashesx" / "id:000000", "not a backup")
        dest = self.dir / "result" / "ruby-custom"
        collect.collect_run(instance, dest, 0, self.make_log())
        lines = (dest / "run.txt").read_text(encoding="utf-8").splitlines()
        self.assertIn("crashes: 3", lines)
        self.assertIn("hangs: 1", lines)

    def test_result_keeps_the_crash_files(self) -> None:
        # The crash files stay private in the result folder: an archive with
        # the crash files of the run and of the backups of a resume, without
        # the README.txt of AFL++
        instance = self.make_instance()
        write(instance / "crashes" / "id:000001,sig:06,src:000002", "c2")
        write(instance / "crashes.2026-12-07-01:02:03" / "id:000000,sig:11,src:000003", "c3")
        write(instance / "crashes.2026-12-07-01:02:03" / "README.txt", "readme")
        dest = self.dir / "result" / "js-mixed"
        collect.collect_run(instance, dest, 0, self.make_log())
        with tarfile.open(dest / "crashes.tar.gz", "r:gz") as archive:
            self.assertEqual(
                sorted(archive.getnames()),
                [
                    "crashes/crashes.2026-12-07-01:02:03/id:000000,sig:11,src:000003",
                    "crashes/id:000000,sig:11,src:000001",
                    "crashes/id:000001,sig:06,src:000002",
                ],
            )
            member = archive.extractfile("crashes/id:000001,sig:06,src:000002")
            assert member is not None
            self.assertEqual(member.read(), b"c2")
        # A run with no crash file has no archive
        for path in (instance / "crashes").iterdir():
            path.unlink()
        shutil.rmtree(instance / "crashes.2026-12-07-01:02:03")
        dest = self.dir / "result" / "js-custom"
        collect.collect_run(instance, dest, 0, self.make_log())
        self.assertFalse((dest / "crashes.tar.gz").exists())
        # The archives stay out of the repository
        result = subprocess.run(
            ["git", "check-ignore", "-q", "--no-index", "doc/campaigns/2026-12-09/js-mixed-2/crashes.tar.gz"],
            cwd=CAMPAIGN_DIR.parent,
            check=False,
        )
        self.assertEqual(result.returncode, 0, "crashes.tar.gz is not ignored")

    def test_failed_crash_archive_keeps_the_counts(self) -> None:
        # A full disk or a crash file that is gone must not cost run.txt its
        # exit code and counts
        instance = self.make_instance()
        dest = self.dir / "result" / "js-mixed"
        write(dest / "run.txt", "run: js-mixed\n")
        add = tarfile.TarFile.add

        def add_or_fail(tar: tarfile.TarFile, name: Path, arcname: str, recursive: bool = True) -> None:
            if arcname.startswith("crashes/"):
                raise OSError(28, "No space left on device")
            add(tar, name, arcname=arcname, recursive=recursive)

        err = io.StringIO()
        with mock.patch.object(tarfile.TarFile, "add", add_or_fail), contextlib.redirect_stderr(err):
            collect.collect_run(instance, dest, 0, self.make_log())
        lines = (dest / "run.txt").read_text(encoding="utf-8").splitlines()
        self.assertIn("exit_code: 0", lines)
        self.assertIn("crashes: 1", lines)
        self.assertIn("op.seed: 1", lines)
        self.assertIn("warning: cannot write crashes.tar.gz", err.getvalue())
        self.assertIn("No space left on device", err.getvalue())
        self.assertFalse((dest / "crashes.tar.gz").exists())
        self.assertEqual([p.name for p in dest.iterdir() if p.name.startswith(".")], [])
        self.assertTrue((dest / "queue.tar.gz").is_file())

    def test_collect_run_missing_instance(self) -> None:
        dest = self.dir / "result" / "js-custom"
        write(dest / "run.txt", "run: js-custom\n")
        collect.collect_run(self.dir / "missing" / "default", dest, 1, self.dir / "missing" / "log")
        self.assertEqual(
            (dest / "run.txt").read_text(encoding="utf-8").splitlines(),
            ["run: js-custom", "exit_code: 1"],
        )
        self.assertEqual(sorted(p.name for p in dest.iterdir()), ["run.txt"])

    def make_stopped_run(self, run_time: int | None) -> tuple:
        """Return the work folder and the result folder of a stopped run."""
        work = self.dir / "runs" / "ruby-custom"
        dest = self.dir / "result" / "ruby-custom"
        (work / "default" / "queue").mkdir(parents=True)
        if run_time is not None:
            write(work / "default" / "fuzzer_stats", f"start_time        : 1\nrun_time          : {run_time}\n")
        write(
            dest / "run.txt",
            "run: ruby-custom\nplanned_seconds: 120\nexit_code: 130\nqueue: 5\nop.seed: 5\n",
        )
        return work, dest

    def test_resume_gives_the_time_left(self) -> None:
        work, dest = self.make_stopped_run(30)
        self.assertEqual(collect.resume_run(work, dest, 120), "resume 90 1")
        lines = (dest / "run.txt").read_text(encoding="utf-8").splitlines()
        # The counts of the stopped session go, and collect adds new ones
        self.assertEqual(lines[:3], ["run: ruby-custom", "planned_seconds: 120", "resumes: 1"])
        self.assertEqual(len(lines), 4)
        self.assertRegex(lines[3], r"^resumed_utc: \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

    def test_resume_counts_the_resumes(self) -> None:
        work, dest = self.make_stopped_run(100)
        collect.resume_run(work, dest, 120)
        with open(dest / "run.txt", "a", encoding="utf-8") as handle:
            handle.write("exit_code: 0\nqueue: 9\n")
        write(work / "default" / "fuzzer_stats", "run_time          : 110\n")
        self.assertEqual(collect.resume_run(work, dest, 120), "resume 10 2")
        lines = (dest / "run.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[:3], ["run: ruby-custom", "planned_seconds: 120", "resumes: 2"])
        self.assertEqual([line for line in lines if line.startswith("resume")][:1], ["resumes: 2"])
        self.assertEqual(len(lines), 4)

    def test_resume_of_a_run_at_its_time_fuzzes_one_second(self) -> None:
        # The stop came after the end of the time, but before the mark
        work, dest = self.make_stopped_run(125)
        self.assertEqual(collect.resume_run(work, dest, 120), "resume 1 1")

    def test_resume_of_a_finished_run_changes_nothing(self) -> None:
        work, dest = self.make_stopped_run(30)
        write(work / collect.FINISHED_MARK, "")
        before = (dest / "run.txt").read_text(encoding="utf-8")
        self.assertEqual(collect.resume_run(work, dest, 120), "finished")
        self.assertEqual((dest / "run.txt").read_text(encoding="utf-8"), before)

    def test_resume_keeps_a_run_that_its_result_names_finished(self) -> None:
        # The work folder has no state (for example another volume), but
        # run.txt says that the run ended by itself: never start it again
        work, dest = self.make_stopped_run(None)
        with open(dest / "run.txt", "a", encoding="utf-8") as handle:
            handle.write("finished: yes\n")
        before = (dest / "run.txt").read_text(encoding="utf-8")
        self.assertEqual(collect.resume_run(work, dest, 120), "finished")
        self.assertEqual((dest / "run.txt").read_text(encoding="utf-8"), before)

    def test_resume_without_fuzzer_stats_starts_again(self) -> None:
        work, dest = self.make_stopped_run(None)
        before = (dest / "run.txt").read_text(encoding="utf-8")
        self.assertEqual(collect.resume_run(work, dest, 120), "fresh")
        self.assertEqual((dest / "run.txt").read_text(encoding="utf-8"), before)
        self.assertEqual(collect.resume_run(self.dir / "runs" / "other", self.dir / "result" / "other", 120), "fresh")

    def test_resume_dry_run_changes_nothing(self) -> None:
        work, dest = self.make_stopped_run(30)
        before = (dest / "run.txt").read_text(encoding="utf-8")
        self.assertEqual(collect.resume_run(work, dest, 120, write=False), "resume 90 1")
        self.assertEqual((dest / "run.txt").read_text(encoding="utf-8"), before)
        status, out, _ = run_cli(collect, ["resume", str(work), str(dest), "120", "--dry-run"])
        self.assertEqual((status, out), (0, "resume 90 1\n"))
        self.assertEqual((dest / "run.txt").read_text(encoding="utf-8"), before)

    def test_resume_of_a_run_of_the_other_fuzzers(self) -> None:
        # Nautilus and Fuzzilli have no fuzzer_stats. The times files of the
        # run step give the fuzz time of each session: times.txt of the
        # stopped session, and times-<i>.txt of the earlier sessions.
        work = self.dir / "runs" / "js-fuzzilli"
        dest = self.dir / "result" / "js-fuzzilli"
        write(work / "times.txt", "stop: running\nfuzz_seconds: 20\n")
        write(dest / "run.txt", "run: js-fuzzilli\nplanned_seconds: 120\n")
        self.assertEqual(collect.resume_run(work, dest, 120, write=False), "resume 100 1")
        write(work / "times-1.txt", "stop: signal\nfuzz_seconds: 30\n")
        self.assertEqual(collect.resume_run(work, dest, 120), "resume 70 1")
        self.assertIn("resumes: 1\n", (dest / "run.txt").read_text(encoding="utf-8"))
        # A run that never wrote its times starts again
        self.assertEqual(collect.resume_run(self.dir / "runs" / "none", self.dir / "result" / "none", 120), "fresh")

    def test_resume_cli(self) -> None:
        work, dest = self.make_stopped_run(20)
        status, out, _ = run_cli(collect, ["resume", str(work), str(dest), "120"])
        self.assertEqual((status, out), (0, "resume 100 1\n"))
        self.assertEqual(run_cli(collect, ["resume", str(work), str(dest), "x"])[0], 1)
        self.assertEqual(run_cli(collect, ["resume", str(work), str(dest), "0"])[0], 1)

    def make_sets(self) -> tuple:
        js = self.dir / "js"
        ruby = self.dir / "ruby"
        generated = self.dir / "ruby-generated"
        shims = self.dir / "shims.js"
        write(js / "a.js", "1")
        write(ruby / "test_a_0001.rb", "puts 1")
        write(generated / "0", "puts 0")
        write(shims, "var x;")
        return js, ruby, generated, shims

    def test_seed_hashes(self) -> None:
        js, ruby, generated, shims = self.make_sets()
        self.assertEqual(
            collect.seed_hashes(js, ruby, generated, shims),
            {
                "seeds_javascript_sha256": collect.seed_sha(js),
                "seeds_ruby_sha256": collect.seed_sha(ruby),
                "seeds_ruby_generated_sha256": collect.seed_sha(generated),
                "shims_sha256": collect.file_sha(shims),
            },
        )

    def test_check_seed_hashes(self) -> None:
        js, ruby, generated, shims = self.make_sets()
        expected = self.dir / "hashes.txt"
        status, out, _ = run_cli(collect, ["hashes", str(js), str(ruby), str(generated), str(shims)])
        self.assertEqual(status, 0)
        write(expected, out)
        self.assertEqual(collect.check_seed_hashes(expected, js, ruby, generated, shims), [])
        write(shims, "var y;")
        write(js / "a.js", "2")
        self.assertEqual(
            collect.check_seed_hashes(expected, js, ruby, generated, shims),
            ["seeds_javascript_sha256", "shims_sha256"],
        )
        write(
            expected,
            "seeds_ruby_sha256: "
            + collect.seed_sha(ruby)
            + "\nseeds_ruby_generated_sha256: "
            + collect.seed_sha(generated)
            + "\n",
        )
        self.assertEqual(
            collect.check_seed_hashes(expected, js, ruby, generated, shims),
            ["seeds_javascript_sha256", "shims_sha256"],
        )

    def test_seed_hashes_with_the_quickjs_set(self) -> None:
        js, ruby, generated, shims = self.make_sets()
        qjs = self.dir / "qjs"
        write(qjs / "a.js", "1")
        hashes = collect.seed_hashes(js, ruby, generated, shims, qjs)
        self.assertEqual(hashes["seeds_quickjs_sha256"], collect.seed_sha(qjs))
        self.assertEqual(
            list(hashes)[:4],
            ["seeds_javascript_sha256", "seeds_ruby_sha256", "seeds_ruby_generated_sha256", "shims_sha256"],
        )
        expected = self.dir / "hashes.txt"
        status, out, _ = run_cli(collect, ["hashes", str(js), str(ruby), str(generated), str(shims), str(qjs)])
        self.assertEqual(status, 0)
        self.assertIn(f"seeds_quickjs_sha256: {collect.seed_sha(qjs)}\n", out)
        write(expected, out)
        args = ["check-hashes", str(expected), str(js), str(ruby), str(generated), str(shims), str(qjs)]
        self.assertEqual(run_cli(collect, args)[0], 0)
        write(qjs / "a.js", "2")
        status, _, err = run_cli(collect, args)
        self.assertEqual(status, 1)
        self.assertIn("seeds_quickjs_sha256", err)
        # A hashes file without the QuickJS line differs
        write(expected, run_cli(collect, ["hashes", str(js), str(ruby), str(generated), str(shims)])[1])
        self.assertEqual(collect.check_seed_hashes(expected, js, ruby, generated, shims, qjs), ["seeds_quickjs_sha256"])

    def test_check_hashes_cli(self) -> None:
        js, ruby, generated, shims = self.make_sets()
        expected = self.dir / "hashes.txt"
        write(expected, run_cli(collect, ["hashes", str(js), str(ruby), str(generated), str(shims)])[1])
        args = ["check-hashes", str(expected), str(js), str(ruby), str(generated), str(shims)]
        self.assertEqual(run_cli(collect, args)[0], 0)
        # Each Ruby set has its own hash
        write(generated / "0", "puts 2")
        status, _, err = run_cli(collect, args)
        self.assertEqual(status, 1)
        self.assertIn("seeds_ruby_generated_sha256", err)
        self.assertNotIn("seeds_ruby_sha256", err)
        # The old form without the generated set is a usage error
        self.assertEqual(run_cli(collect, ["hashes", str(js), str(ruby), str(shims)])[0], 2)

    def test_cli(self) -> None:
        fetched = self.dir / "fetched"
        write(fetched / "a" / "x.js", "x")
        names = self.dir / "list.txt"
        write(names, "x.js\n")
        status, out, _ = run_cli(collect, ["select", str(names), str(fetched), str(self.dir / "dest")])
        self.assertEqual((status, out), (0, "1\n"))
        status, out, _ = run_cli(collect, ["seed-sha", str(self.dir / "dest")])
        self.assertEqual(status, 0)
        self.assertEqual(out, collect.seed_sha(self.dir / "dest") + "\n")
        dest = self.dir / "result" / "js-custom"
        args = ["run", str(self.make_instance()), str(dest), "--exit-code", "3"]
        status, _, _ = run_cli(collect, [*args, "--log", str(self.make_log())])
        self.assertEqual(status, 0)
        lines = (dest / "run.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[:2], ["exit_code: 3", "seed_timeouts: 2"])

    def test_cli_errors(self) -> None:
        names = self.dir / "list.txt"
        write(names, "z.js\n")
        (self.dir / "fetched").mkdir()
        status, _, err = run_cli(
            collect,
            ["select", str(names), str(self.dir / "fetched"), str(self.dir / "d")],
        )
        self.assertEqual(status, 1)
        self.assertTrue(err.startswith("collect.py: "), err)
        self.assertEqual(run_cli(collect, [])[0], 2)
        self.assertEqual(run_cli(collect, ["run", "a", "b"])[0], 2)
        # The count of a subset is a whole number greater than 0
        for count in ("0", "x", "-1", "05", "\u00b2"):
            with self.subTest(count=count):
                status, _, err = run_cli(collect, ["subset", str(self.dir / "fetched"), str(self.dir / "s"), count])
                self.assertEqual(status, 1, err)
                self.assertIn("is not a whole number greater than 0", err)
                self.assertFalse((self.dir / "s").exists())
        # --log is required. The paths are in the temp folder, so that a
        # wrong accept cannot write to the current folder.
        dest = self.dir / "dest-run"
        args = ["run", str(self.dir / "instance"), str(dest), "--exit-code", "0"]
        self.assertEqual(run_cli(collect, args)[0], 2)
        self.assertFalse(dest.exists())


STATS_HEADER = "# unix_time, parses, failed_parses, limit_parses, parser_states, lexer_states, heap_kb\n"
PLOT_HEADER = (
    "# relative_time, cycles_done, cur_item, corpus_count, pending_total,"
    " pending_favs, map_size, saved_crashes, saved_hangs, max_depth,"
    " execs_per_sec, total_execs, edges_found, total_crashes, servers_count\n"
)


def fuzzer_stats(**values) -> str:
    fields = {
        "start_time": 1764374400,
        "run_time": 14400,
        "execs_done": 1440000,
        "corpus_count": 1234,
        "saved_crashes": 0,
        "saved_hangs": 2,
        "stability": "99.50%",
        "bitmap_cvg": "12.34%",
        "edges_found": 5678,
    }
    fields.update(values)
    return "".join(f"{key:<18}: {value}\n" for key, value in fields.items())


def plot_line(seconds: int, edges: int) -> str:
    return f"{seconds}, 0, 1, 10, 5, 1, 1.00%, 0, 0, 2, 100.00, {seconds * 100}, {edges}, 0, 0\n"


def stats_line(unix: int, parses: int, states: int, heap: int) -> str:
    return f"{unix}, {parses}, 0, 0, {states}, 300, {heap}\n"


OWN_HEADER = STATS_HEADER.rstrip("\n") + ", pick_parses, new_parses, fuzz_trees, trim_trees\n"


def own_stats_line(unix: int, parses: int, pick: int, new: int, fuzz: int, trim: int) -> str:
    return stats_line(unix, parses, 100, 1000).rstrip("\n") + f", {pick}, {new}, {fuzz}, {trim}\n"


CLEARS_HEADER = OWN_HEADER.rstrip("\n") + ", cache_clears\n"


def clears_stats_line(unix: int, parses: int, states: int, heap: int, clears: int) -> str:
    return stats_line(unix, parses, states, heap).rstrip("\n") + f", 0, {parses}, 0, 0, {clears}\n"


OUTPUTS_HEADER = CLEARS_HEADER.rstrip("\n") + ", fuzz_outputs, dup_outputs, big_outputs\n"
STATUS_HEADER = OUTPUTS_HEADER.rstrip("\n") + ", status_ok, status_syntax, status_error, status_other, status_none\n"


def status_stats_line(unix: int, ok: int, syntax: int, error: int, other: int, none: int) -> str:
    return outputs_stats_line(unix, 0, 0, 0, 0).rstrip("\n") + f", {ok}, {syntax}, {error}, {other}, {none}\n"


def outputs_stats_line(unix: int, parses: int, outputs: int, dup: int, big: int) -> str:
    return clears_stats_line(unix, parses, 100, 1000, 0).rstrip("\n") + f", {outputs}, {dup}, {big}\n"


STAGE_NAMES = ("rules", "random", "recursive", "splice")
STAGE_HEADER = (
    STATUS_HEADER.rstrip("\n")
    + ", chunks, chunk_kb, full_adds, "
    + ", ".join(f"{s}_{c}" for s in STAGE_NAMES for c in ("outputs", "ok", "syntax", "error", "other", "none"))
    + "\n"
)


def stage_stats_line(unix: int, stages: list, outputs: int | None = None) -> str:
    """A line with the stage columns.

    STAGES has one (outputs, ok, syntax, error, other, none) tuple for each
    stage. The totals are their sums; OUTPUTS sets another fuzz_outputs.
    """
    sums = [sum(stage[i] for stage in stages) for i in range(6)]
    total = sums[0] if outputs is None else outputs
    line = outputs_stats_line(unix, 0, total, 0, 0).rstrip("\n")
    line += "".join(f", {value}" for value in sums[1:])
    line += ", 10, 20, 0"
    line += "".join(f", {value}" for stage in stages for value in stage)
    return line + "\n"


# The stage columns of a run with a harness: rules, random, recursive, splice
STAGES = [(10, 4, 2, 1, 0, 1), (20, 5, 5, 5, 5, 0), (0, 0, 0, 0, 0, 0), (6, 1, 1, 1, 1, 1)]

WEIGHT_HEADER = STAGE_HEADER.rstrip("\n") + ", random_weight, recursive_weight, splice_weight\n"


def weight_stats_line(unix: int, weights: tuple) -> str:
    """A line with the stage columns of STAGES and the three weights."""
    return stage_stats_line(unix, STAGES).rstrip("\n") + "".join(f", {w}" for w in weights) + "\n"


def run_text(name: str, **values) -> str:
    fields = {
        "run": name,
        "start_utc": "2026-11-29T00:00:00Z",
        "planned_seconds": 14400,
        "seeds": 3000,
        "seed_trees": 2950,
        "exit_code": 0,
        "queue": 10,
        "crashes": 0,
        "hangs": 2,
    }
    fields.update(values)
    return "".join(f"{key}: {value}\n" for key, value in fields.items())


HAND_TEXT = "# Smoke campaign x\n\nhand text\n\n" + "{start}\nold\n{end}\n\nafter\n"


class ReportTest(TempDirTest):
    def setUp(self) -> None:
        super().setUp()
        write(self.dir / "platform.txt", "system: Linux\n")
        write(self.dir / "versions.txt", "mutator_commit: abc\n")
        self.make_run(
            "js-custom",
            run_text("js-custom") + "op.gm-rules: 4\nop.seed: 3\n",
        )
        self.make_run(
            "ruby-mixed",
            run_text("ruby-mixed", seeds=100, seed_trees=0) + "op.havoc: 5\nop.seed: 2\n",
        )

    def make_run(self, name: str, run: str, stats: str | None = None) -> Path:
        folder = self.dir / name
        write(folder / "run.txt", run)
        write(folder / "fuzzer_stats", fuzzer_stats())
        write(
            folder / "plot_data",
            PLOT_HEADER
            + "".join(plot_line(t, e) for t, e in ((60, 5), (890, 10), (905, 12), (3600, 20), (7200, 30), (14400, 40))),
        )
        if stats is None:
            stats = STATS_HEADER + "".join(
                stats_line(u, p, s, h)
                for u, p, s, h in ((0, 0, 100, 1000), (50, 1000, 200, 2000), (100, 3000, 500, 6000))
            )
        write(folder / "grammar_mutator_stats", stats)
        return folder

    def render(self) -> str:
        return report.render(self.dir)

    def section(self, out: str, title: str) -> str:
        start = out.index(f"## {title}\n")
        end = out.find("\n## ", start + 1)
        return out[start : end if end != -1 else len(out)]

    def row(self, out: str, title: str, first: str, nth: int = 0) -> list:
        rows = [line for line in self.section(out, title).splitlines() if line.startswith(f"| {first} |")]
        return [cell.strip() for cell in rows[nth].strip("|").split("|")]

    def test_platform_and_versions(self) -> None:
        out = self.render()
        self.assertIn("system: Linux", self.section(out, "Platform"))
        self.assertIn("mutator_commit: abc", self.section(out, "Versions"))

    def test_runs_table(self) -> None:
        out = self.render()
        self.assertIn(
            "| Run | Start (UTC) | Planned | Run time | Seeds | Seed trees |"
            " Executions | Executions/s | Edges | Map coverage | Corpus |"
            " Crashes | Hangs | Stability | Note |",
            out,
        )
        self.assertEqual(
            self.row(out, "Runs", "js-custom"),
            [
                "js-custom",
                "2026-11-29T00:00:00Z",
                "4:00:00",
                "4:00:00",
                "3,000",
                "2,950",
                "1,440,000",
                "100.0",
                "5,678",
                "12.34%",
                "1,234",
                "0",
                "2",
                "99.50%",
                "",
            ],
        )

    def test_missing_fuzzer_stats_shows_na(self) -> None:
        (self.dir / "js-custom" / "fuzzer_stats").unlink()
        row = self.row(self.render(), "Runs", "js-custom")
        self.assertEqual(row[3], "n/a")
        self.assertEqual(row[6:14], ["n/a"] * 8)
        self.assertEqual(row[-1], "no fuzzer_stats")

    def test_coverage_full_run(self) -> None:
        out = self.render()
        self.assertIn("| Run | 15 min | 1 h | 2 h | 4 h |", out)
        self.assertEqual(
            self.row(out, "Coverage over time", "js-custom"),
            ["js-custom", "10", "20", "30", "40"],
        )

    def test_coverage_stopped_run(self) -> None:
        write(self.dir / "js-custom" / "fuzzer_stats", fuzzer_stats(run_time=3000))
        self.assertEqual(
            self.row(self.render(), "Coverage over time", "js-custom"),
            ["js-custom", "10", "n/a", "n/a", "n/a"],
        )

    def test_coverage_short_run(self) -> None:
        for name in ("js-custom", "ruby-mixed"):
            write(
                self.dir / name / "run.txt",
                run_text(name, planned_seconds=300),
            )
            write(self.dir / name / "fuzzer_stats", fuzzer_stats(run_time=301))
        out = self.render()
        self.assertIn("| Run | 5 min |", out)
        self.assertEqual(self.row(out, "Coverage over time", "js-custom"), ["js-custom", "5"])

    def test_finds_by_stage(self) -> None:
        out = self.render()
        self.assertIn("| Label | js-custom | ruby-mixed |", out)
        labels = [
            line.split("|")[1].strip()
            for line in self.section(out, "Finds by stage").splitlines()
            if line.startswith("| ") and not line.startswith("| Label")
        ]
        self.assertEqual(labels, ["seed", "gm-rules", "havoc"])
        self.assertEqual(self.row(out, "Finds by stage", "havoc"), ["havoc", "0", "5"])

    def test_finds_without_counts(self) -> None:
        write(self.dir / "ruby-mixed" / "run.txt", run_text("ruby-mixed"))
        self.assertEqual(self.row(self.render(), "Finds by stage", "seed"), ["seed", "3", "n/a"])

    def test_cache_lines(self) -> None:
        out = self.render()
        self.assertIn(
            "| Run | Line | Time (UTC) | Parses | Failed | Limit | Parser states | Lexer states | Heap |",
            out,
        )
        # Old stats files: no own columns and no status table
        self.assertNotIn("Pick parses", out)
        self.assertNotIn("No report", out)
        self.assertEqual(
            self.row(out, "Parse cache", "js-custom", 1),
            [
                "js-custom",
                "last",
                "1970-01-01 00:01:40",
                "3,000",
                "0",
                "0",
                "500",
                "300",
                "6,000 KB",
            ],
        )

    def test_cache_growth(self) -> None:
        out = self.render()
        self.assertIn(
            "| Run | Parses in window | Parser states per 10,000 parses |"
            " Heap growth per 10,000 parses | Cache mode: parser states |"
            " Cache mode: heap |",
            out,
        )
        self.assertEqual(
            self.row(out, "Parse cache", "js-custom", 2),
            ["js-custom", "2,000", "1,500", "20,000 KB", "1,340", "70,588 KB"],
        )
        self.assertEqual(self.row(out, "Parse cache", "ruby-mixed", 2)[-2:], ["0", "50 KB"])

    def test_grammar_of_a_run(self) -> None:
        # The qjs runs use the JavaScript mutator build, so they get the
        # cache mode reference of the JavaScript grammar
        for name, want in (("js-status", "javascript"), ("qjs-custom", "javascript"), ("ruby-mixed", "ruby")):
            with self.subTest(name=name):
                self.assertEqual(report.grammar(report.Run(name, {}, {}, None)), want)
        self.assertIsNone(report.grammar(report.Run("zz-extra", {}, {}, None)))
        stats = STATS_HEADER + stats_line(0, 0, 1, 1) + stats_line(100, 5000, 2, 2)
        self.make_run("qjs-status", run_text("qjs-status"), stats)
        self.assertEqual(self.row(self.render(), "Parse cache", "qjs-status", 2)[-2:], ["1,340", "70,588 KB"])

    def test_cache_too_few_parses(self) -> None:
        stats = STATS_HEADER + stats_line(0, 0, 1, 1) + stats_line(100, 999, 2, 2)
        self.make_run("js-custom", run_text("js-custom"), stats)
        row = self.row(self.render(), "Parse cache", "js-custom", 2)
        self.assertEqual(row[1:4], ["999", "n/a", "n/a"])

    def test_cache_unknown_values(self) -> None:
        stats = STATS_HEADER + stats_line(0, 0, 1, 1) + stats_line(100, 5000, -1, 9)
        self.make_run("js-custom", run_text("js-custom"), stats)
        (self.dir / "ruby-mixed" / "grammar_mutator_stats").unlink()
        out = self.render()
        self.assertEqual(self.row(out, "Parse cache", "js-custom", 1)[6], "n/a")
        self.assertEqual(self.row(out, "Parse cache", "js-custom", 2)[2:4], ["n/a", "16 KB"])
        ruby = self.row(out, "Parse cache", "ruby-mixed")
        self.assertEqual(ruby[2:], ["n/a"] * 7)
        self.assertEqual(self.row(out, "Parse cache", "ruby-mixed", 2)[1:4], ["n/a"] * 3)

    def test_cache_columns_by_name(self) -> None:
        stats = (
            "# unix_time, parses, new_column, failed_parses, limit_parses,"
            " parser_states, lexer_states, heap_kb\n"
            "0, 0, 7, 0, 0, 100, 300, 1000\n"
            "100, 3000, 7, 5, 1, 500, 300, 6000\n"
        )
        self.make_run("js-custom", run_text("js-custom"), stats)
        self.assertEqual(
            self.row(self.render(), "Parse cache", "js-custom", 1)[3:9],
            ["3,000", "5", "1", "500", "300", "6,000 KB"],
        )

    def test_cache_table_shows_own_columns(self) -> None:
        zero = own_stats_line(0, 0, 0, 0, 0, 0)
        self.make_run(
            "js-custom",
            run_text("js-custom"),
            OWN_HEADER + zero + own_stats_line(100, 1102, 102, 1000, 2345, 678),
        )
        self.make_run(
            "ruby-mixed",
            run_text("ruby-mixed"),
            OWN_HEADER + zero + own_stats_line(100, 5, 0, 5, 7, 1),
        )
        out = self.render()
        self.assertIn(
            "| Run | Line | Time (UTC) | Parses | Failed | Limit | Pick parses |"
            " New parses | Fuzz trees | Trim trees | Parser states |"
            " Lexer states | Heap |",
            out,
        )
        self.assertEqual(
            self.row(out, "Parse cache", "js-custom", 1)[3:10],
            ["1,102", "0", "0", "102", "1,000", "2,345", "678"],
        )
        self.assertIn("Pick parses:", self.section(out, "Parse cache"))

    def test_cache_table_mixes_old_and_new_files(self) -> None:
        self.make_run(
            "js-custom",
            run_text("js-custom"),
            OWN_HEADER + own_stats_line(0, 0, 0, 0, 0, 0) + own_stats_line(100, 3000, 1, 2999, 5, 6),
        )
        out = self.render()  # ruby-mixed keeps the old file of setUp
        self.assertIn("| Pick parses | New parses | Fuzz trees | Trim trees |", out)
        self.assertEqual(self.row(out, "Parse cache", "js-custom", 1)[6:10], ["1", "2,999", "5", "6"])
        self.assertEqual(self.row(out, "Parse cache", "ruby-mixed", 1)[6:10], ["n/a"] * 4)

    def test_cache_table_shows_clears_column(self) -> None:
        self.make_run(
            "js-custom",
            run_text("js-custom"),
            CLEARS_HEADER + clears_stats_line(0, 0, 100, 1000, 0) + clears_stats_line(100, 3000, 50, 900, 1),
        )
        out = self.render()  # ruby-mixed keeps the old file of setUp
        self.assertIn("| Parser states | Lexer states | Heap | Cache clears |", out)
        self.assertEqual(
            self.row(out, "Parse cache", "js-custom", 1)[-4:],
            ["50", "300", "900 KB", "1"],
        )
        self.assertEqual(self.row(out, "Parse cache", "ruby-mixed", 1)[-1], "n/a")
        self.assertIn(
            "Cache clears: the times that the mutator cleared the parse cache"
            " (`PARSE_CACHE_STATES`). A growth value is n/a if the window has a"
            " clear.",
            self.section(out, "Parse cache"),
        )

    def test_cache_table_shows_output_columns(self) -> None:
        # The files of setUp are older: no columns, no text
        self.assertNotIn("Too big", self.render())
        self.make_run(
            "js-custom",
            run_text("js-custom"),
            OUTPUTS_HEADER + outputs_stats_line(0, 0, 0, 0, 0) + outputs_stats_line(100, 3000, 20000, 4000, 1000),
        )
        out = self.render()  # ruby-mixed keeps the old file of setUp
        self.assertIn("| Cache clears | Outputs | Known | Too big | Dropped |", out)
        self.assertEqual(
            self.row(out, "Parse cache", "js-custom", 1)[-4:],
            ["20,000", "4,000", "1,000", "25.0%"],
        )
        self.assertEqual(self.row(out, "Parse cache", "js-custom", 0)[-1], "n/a")
        self.assertEqual(self.row(out, "Parse cache", "ruby-mixed", 1)[-1], "n/a")
        self.assertIn(
            "Outputs: the outputs of the fuzz stage. Known and too big: the"
            " outputs that the mutator dropped, because AFL++ ran the same bytes"
            " before (`OUTPUT_HASHES`) or because they were above the size limit."
            " AFL++ did not run them. Dropped: the share of the outputs that the"
            " mutator dropped.",
            self.section(out, "Parse cache"),
        )

    def test_cache_table_shows_status_columns(self) -> None:
        self.make_run(
            "js-status",
            run_text("js-status"),
            STATUS_HEADER + status_stats_line(0, 0, 0, 0, 0, 0) + status_stats_line(100, 50, 30, 15, 0, 5),
        )
        out = self.render()
        self.assertIn(
            "| Run | Counted runs | OK | Syntax error | Error | Other | No report |",
            out,
        )
        self.assertEqual(
            self.row(out, "Parse cache", "js-status", 2),
            ["js-status", "100", "50.0%", "30.0%", "15.0%", "0.0%", "5.0%"],
        )
        self.assertIn(
            "Harness results: the runs of the fuzz outputs, by the result that"
            " the harness reported (see doc/harness-status.md of the"
            " mutator), at the last line of the statistics file. For a resumed"
            " run, the counts are summed over the sessions of the file. A run"
            " whose target never reported has no row.",
            self.section(out, "Parse cache"),
        )

    def test_status_of_a_resumed_run_sums_the_sessions(self) -> None:
        # A resumed run adds a session to the file. Its counts start again
        # from 0, so the table sums the last line of each session.
        self.make_run(
            "js-status",
            run_text("js-status"),
            STATUS_HEADER
            + status_stats_line(0, 0, 0, 0, 0, 0)
            + status_stats_line(100, 50, 30, 15, 0, 5)
            + status_stats_line(200, 0, 0, 0, 0, 0)
            + status_stats_line(300, 10, 10, 0, 0, 0),
        )
        out = self.render()
        self.assertEqual(
            self.row(out, "Parse cache", "js-status", 2),
            ["js-status", "120", "50.0%", "33.3%", "12.5%", "0.0%", "4.2%"],
        )
        self.assertIn("summed over the sessions", self.section(out, "Parse cache"))

    def test_status_table_only_for_runs_with_a_report(self) -> None:
        # A run with no harness counts only "no report": no row, and no table
        # if no run has a report
        self.make_run(
            "js-custom",
            run_text("js-custom"),
            STATUS_HEADER + status_stats_line(0, 0, 0, 0, 0, 0) + status_stats_line(100, 0, 0, 0, 0, 500),
        )
        self.assertNotIn("No report", self.render())
        self.make_run(
            "js-status",
            run_text("js-status"),
            STATUS_HEADER + status_stats_line(100, 9, 1, 0, 0, 0),
        )
        out = self.render()
        self.assertIn("No report", out)
        rows = [r for r in self.section(out, "Parse cache").splitlines() if r.startswith("| js-custom |")]
        self.assertEqual(len(rows), 3)  # first, last, growth; no status row
        self.assertEqual(self.row(out, "Parse cache", "js-status", 2)[1:3], ["10", "90.0%"])

    def test_run_order_of_the_known_runs(self) -> None:
        order = list(report.RUN_ORDER)
        with self.subTest(case="status runs follow the mixed runs"):
            self.assertEqual(order.index("js-status"), order.index("js-mixed") + 1)
            self.assertEqual(order.index("ruby-status"), order.index("ruby-mixed") + 1)
        with self.subTest(case="qjs runs follow the ruby runs"):
            # The order of run-campaign.sh: a new run comes after the old ones
            start = order.index("qjs-custom")
            self.assertEqual(order[start : start + 3], ["qjs-custom", "qjs-mixed", "qjs-status"])
            self.assertLess(order.index("ruby-mixed"), order.index("qjs-custom"))
        with self.subTest(case="the other fuzzers come last"):
            self.assertEqual(
                order[order.index("qjs-status") + 1 :],
                [
                    "v8-status",
                    "js-afl-dict",
                    "js-nautilus",
                    "js-fuzzilli",
                    "js-fuzzilli-seeded",
                    "ruby-afl-dict",
                    "ruby-nautilus",
                    "qjs-afl-dict",
                    "qjs-nautilus",
                    "qjs-fuzzilli",
                    "qjs-fuzzilli-seeded",
                    "v8-fuzzilli",
                ],
            )

    def test_stage_table(self) -> None:
        self.make_run(
            "js-status",
            run_text("js-status"),
            STAGE_HEADER + stage_stats_line(0, [(0,) * 6] * 4) + stage_stats_line(100, STAGES),
        )
        out = self.render()
        section = self.section(out, "Validity by stage")
        self.assertIn(
            "| Run | Stage | Outputs | Counted runs | OK | Syntax error | Error | Other | No report |",
            section,
        )
        self.assertEqual(
            self.row(out, "Validity by stage", "js-status", 0),
            ["js-status", "rules", "10", "8", "50.0%", "25.0%", "12.5%", "0.0%", "12.5%"],
        )
        self.assertEqual(
            self.row(out, "Validity by stage", "js-status", 1),
            ["js-status", "random", "20", "20", "25.0%", "25.0%", "25.0%", "25.0%", "0.0%"],
        )
        # A stage with no run has no shares
        self.assertEqual(
            self.row(out, "Validity by stage", "js-status", 2),
            ["js-status", "recursive", "0", "0", "n/a", "n/a", "n/a", "n/a", "n/a"],
        )
        self.assertEqual(self.row(out, "Validity by stage", "js-status", 3)[:4], ["js-status", "splice", "6", "5"])
        self.assertIn("The sums over the stages are equal to the totals in each run.", section)
        # The section comes after the finds and before the parse cache
        self.assertLess(out.index("## Finds by stage"), out.index("## Validity by stage"))
        self.assertLess(out.index("## Validity by stage"), out.index("## Parse cache"))

    def test_stage_table_with_the_token_stage(self) -> None:
        # The token columns come after the weights. The token stage gets a
        # row, and the sums over the five stages are the totals.
        token = (8, 2, 2, 0, 0, 0)
        header = WEIGHT_HEADER.rstrip("\n") + "".join(
            f", token_{c}" for c in ("outputs", "ok", "syntax", "error", "other", "none")
        )

        def line(unix: int, stages: list) -> str:
            weights = ", 1000, 1000, 1000"
            text = stage_stats_line(unix, stages).rstrip("\n")
            # Move the token values of the last stage behind the weights
            cut = text.rsplit(", ", 6)
            return cut[0] + weights + "".join(f", {v}" for v in cut[1:]) + "\n"

        self.make_run(
            "js-status",
            run_text("js-status"),
            header + "\n" + line(0, [(0,) * 6] * 5) + line(100, [*STAGES, token]),
        )
        out = self.render()
        self.assertEqual(
            self.row(out, "Validity by stage", "js-status", 4),
            ["js-status", "token", "8", "4", "50.0%", "50.0%", "0.0%", "0.0%", "0.0%"],
        )
        self.assertEqual(self.row(out, "Validity by stage", "js-status", 3)[:4], ["js-status", "splice", "6", "5"])
        section = self.section(out, "Validity by stage")
        self.assertIn("The sums over the stages are equal to the totals in each run.", section)

    def test_stage_table_of_a_resumed_run_sums_the_sessions(self) -> None:
        zero = stage_stats_line(0, [(0,) * 6] * 4)
        self.make_run(
            "js-status",
            run_text("js-status"),
            STAGE_HEADER + zero + stage_stats_line(100, STAGES) + zero + stage_stats_line(300, STAGES),
        )
        out = self.render()
        self.assertEqual(
            self.row(out, "Validity by stage", "js-status", 0),
            ["js-status", "rules", "20", "16", "50.0%", "25.0%", "12.5%", "0.0%", "12.5%"],
        )
        self.assertEqual(self.row(out, "Validity by stage", "js-status", 3)[:4], ["js-status", "splice", "12", "10"])
        section = self.section(out, "Validity by stage")
        self.assertIn("The sums over the stages are equal to the totals in each run.", section)
        self.assertIn("summed over the sessions", section)

    def test_repeats_ok_share_of_a_resumed_run(self) -> None:
        # Session 1: 5 OK of 10; session 2: 0 OK of 10
        session = [(10, 5, 5, 0, 0, 0), (0,) * 6, (0,) * 6, (0,) * 6]
        zero = stage_stats_line(0, [(0,) * 6] * 4)
        for name in ("js-status-1", "js-status-2"):
            self.make_run(
                name,
                run_text(name),
                STAGE_HEADER
                + stage_stats_line(100, session)
                + zero
                + stage_stats_line(300, [(10, 0, 10, 0, 0, 0), (0,) * 6, (0,) * 6, (0,) * 6]),
            )
        out = self.render()
        self.assertEqual(self.row(out, "Repeats", "js-status")[-1], "25.0%")

    def test_stage_sums_that_differ_are_named(self) -> None:
        self.make_run(
            "ruby-status",
            run_text("ruby-status"),
            STAGE_HEADER + stage_stats_line(100, STAGES, outputs=37),
        )
        section = self.section(self.render(), "Validity by stage")
        self.assertIn("The sums over the stages are not equal to the totals in: ruby-status.", section)
        self.assertNotIn("in each run", section)

    def test_no_stage_section_without_stage_columns(self) -> None:
        self.make_run(
            "js-status",
            run_text("js-status"),
            STATUS_HEADER + status_stats_line(100, 9, 1, 0, 0, 0),
        )
        self.assertNotIn("## Validity by stage", self.render())

    def test_stage_table_only_for_runs_with_a_report(self) -> None:
        # The target of js-custom never reports: all runs count "no report"
        no_report = [(10, 0, 0, 0, 0, 10), (5, 0, 0, 0, 0, 5), (0,) * 6, (0,) * 6]
        self.make_run(
            "js-custom",
            run_text("js-custom"),
            STAGE_HEADER + stage_stats_line(100, no_report),
        )
        self.assertNotIn("## Validity by stage", self.render())
        self.make_run(
            "js-status",
            run_text("js-status"),
            STAGE_HEADER + stage_stats_line(100, STAGES),
        )
        section = self.section(self.render(), "Validity by stage")
        self.assertNotIn("| js-custom |", section)
        self.assertIn("| js-status |", section)

    def test_weight_table(self) -> None:
        lines = [(0, (1000, 1000, 1000)), (50, (400, 2100, 500)), (100, (750, 1500, 750))]
        self.make_run(
            "js-status",
            run_text("js-status"),
            WEIGHT_HEADER + "".join(weight_stats_line(u, w) for u, w in lines),
        )
        out = self.render()
        section = self.section(out, "Stage weights")
        self.assertIn("| Run | Stage | First | Last | Lowest | Highest |", section)
        self.assertEqual(
            self.row(out, "Stage weights", "js-status", 0), ["js-status", "random", "1,000", "750", "400", "1,000"]
        )
        self.assertEqual(
            self.row(out, "Stage weights", "js-status", 1),
            ["js-status", "recursive", "1,000", "1,500", "1,000", "2,100"],
        )
        self.assertEqual(
            self.row(out, "Stage weights", "js-status", 2), ["js-status", "splice", "1,000", "750", "500", "1,000"]
        )
        # The section comes after the validity of the stages and before the
        # parse cache
        self.assertLess(out.index("## Validity by stage"), out.index("## Stage weights"))
        self.assertLess(out.index("## Stage weights"), out.index("## Parse cache"))

    def test_weight_table_only_for_runs_whose_weights_changed(self) -> None:
        fixed = [(0, (1000, 1000, 500)), (100, (1000, 1000, 500))]
        self.make_run(
            "js-status",
            run_text("js-status"),
            WEIGHT_HEADER + "".join(weight_stats_line(u, w) for u, w in fixed),
        )
        self.assertNotIn("## Stage weights", self.render())
        adaptive = [(0, (1000, 1000, 1000)), (100, (1000, 1000, 1001))]
        self.make_run(
            "ruby-status",
            run_text("ruby-status"),
            WEIGHT_HEADER + "".join(weight_stats_line(u, w) for u, w in adaptive),
        )
        section = self.section(self.render(), "Stage weights")
        self.assertNotIn("| js-status |", section)
        self.assertEqual(len([line for line in section.splitlines() if line.startswith("| ruby-status |")]), 3)

    def test_no_weight_section_without_weight_columns(self) -> None:
        self.make_run(
            "js-status",
            run_text("js-status"),
            STAGE_HEADER + stage_stats_line(0, STAGES) + stage_stats_line(100, STAGES),
        )
        out = self.render()
        self.assertNotIn("## Stage weights", out)
        self.assertIn("## Validity by stage", out)

    def test_run_order_with_repeats(self) -> None:
        for name in (
            "ruby-status-2",
            "js-status-10",
            "js-status-2",
            "js-status-1",
            "ruby-status-1",
            "js-x-1",
            "zz-extra",
        ):
            self.make_run(name, run_text(name))
        out = self.render()
        runs = [
            line.split("|")[1].strip()
            for line in self.section(out, "Runs").splitlines()
            if line.startswith("| ") and not line.startswith("| Run")
        ]
        self.assertEqual(
            runs,
            [
                "js-custom",
                "js-status-1",
                "js-status-2",
                "js-status-10",
                "ruby-mixed",
                "ruby-status-1",
                "ruby-status-2",
                "js-x-1",
                "zz-extra",
            ],
        )

    def test_repeats_table(self) -> None:
        for i, edges, execs in ((1, 100, 1000), (2, 300, 3000), (3, 200, 4000)):
            name = f"js-status-{i}"
            folder = self.make_run(
                name,
                run_text(name),
                STAGE_HEADER + stage_stats_line(100, [(10, i, 10 - i, 0, 0, 0), (0,) * 6, (0,) * 6, (0,) * 6]),
            )
            write(folder / "fuzzer_stats", fuzzer_stats(edges_found=edges, execs_done=execs, run_time=10))
        self.make_run("ruby-status-1", run_text("ruby-status-1"))
        out = self.render()
        section = self.section(out, "Repeats")
        self.assertIn(
            "| Run | Repeats | Edges (median) | Edges (lowest) | Edges (highest) |"
            " Executions/s (median) | OK (median) |",
            section,
        )
        self.assertEqual(
            self.row(out, "Repeats", "js-status"),
            ["js-status", "3", "200", "100", "300", "300.0", "20.0%"],
        )
        # A run with one repeat has no row
        self.assertNotIn("| ruby-status |", section)
        self.assertLess(out.index("## Runs"), out.index("## Repeats"))
        self.assertLess(out.index("## Repeats"), out.index("## Coverage over time"))

    def test_repeats_table_median_of_two_and_no_report(self) -> None:
        for i, edges in ((1, 100), (2, 201)):
            name = f"ruby-custom-{i}"
            folder = self.make_run(name, run_text(name))
            write(folder / "fuzzer_stats", fuzzer_stats(edges_found=edges))
        self.assertEqual(
            self.row(self.render(), "Repeats", "ruby-custom"),
            ["ruby-custom", "2", "150.5", "100", "201", "100.0", "n/a"],
        )

    def test_no_repeats_section_without_repeats(self) -> None:
        self.assertNotIn("## Repeats", self.render())

    def make_tool_run(self, name: str, **values) -> Path:
        """A run of Fuzzilli or Nautilus: run.txt and stats.txt, no AFL++ files."""
        fields = {
            "run": name,
            "start_utc": "2026-12-07T00:00:00Z",
            "planned_seconds": 600,
            "seeds": 0,
            "exit_code": 0,
            "tool": "nautilus",
            "stop": "deadline",
            "fuzz_seconds": 600,
            "execs": 60000,
            "corpus": 321,
            "crashes": 2,
            "timeouts": 4,
        }
        fields.update(values)
        folder = self.dir / name
        write(folder / "run.txt", "".join(f"{key}: {value}\n" for key, value in fields.items()))
        write(folder / "stats.txt", "Execution Count: 60000\n")
        return folder

    def test_other_fuzzers_table(self) -> None:
        self.make_tool_run("js-nautilus")
        self.make_tool_run(
            "js-fuzzilli-seeded",
            tool="fuzzilli",
            seeds=5000,
            seeds_compiled=4000,
            seeds_imported=1500,
            compile_seconds=400,
            seed_import_seconds=7200,
            fuzzilli_import_mode="unminimized",
            import_seconds=300,
            execs=90000,
            tool_coverage="12.34%",
        )
        out = self.render()
        table = self.section(out, "Other fuzzers")
        self.assertIn(
            "| Run | Tool | Start (UTC) | Planned | Import | Run time | Seeds | Compiled | Imported |"
            " Executions | Executions/s | Corpus | Crashes | Timeouts | Tool coverage | Note |",
            table,
        )
        self.assertEqual(
            self.row(out, "Other fuzzers", "js-nautilus"),
            [
                "js-nautilus",
                "nautilus",
                "2026-12-07T00:00:00Z",
                "0:10:00",
                "n/a",
                "0:10:00",
                "0",
                "n/a",
                "n/a",
                "60,000",
                "100.0",
                "321",
                "2",
                "4",
                "n/a",
                "",
            ],
        )
        row = self.row(out, "Other fuzzers", "js-fuzzilli-seeded")
        # The rate counts the import time: 90,000 / (300 + 600)
        self.assertEqual(row[4:11], ["0:05:00", "0:10:00", "5,000", "4,000", "1,500", "90,000", "100.0"])
        self.assertEqual(row[14:], ["12.34%", "seed compile 0:06:40; seed import 2:00:00; import mode unminimized"])
        # The tool runs have no AFL++ files, so they are not in the AFL++ tables
        for title in ("Runs", "Coverage over time", "Parse cache"):
            self.assertNotIn("js-nautilus", self.section(out, title))
        self.assertNotIn("js-nautilus", self.section(out, "Finds by stage"))

    def test_other_fuzzers_notes(self) -> None:
        self.make_tool_run("ruby-nautilus", exit_code=1, stop="exit", fuzz_seconds=100)
        self.make_tool_run("qjs-fuzzilli-seeded", tool="fuzzilli", stop="start-limit", fuzz_seconds=0)
        out = self.render()
        self.assertEqual(self.row(out, "Other fuzzers", "ruby-nautilus")[-1], "stopped early; exit code 1; stop exit")
        self.assertEqual(self.row(out, "Other fuzzers", "qjs-fuzzilli-seeded")[-1], "stopped early; stop start-limit")

    def test_other_fuzzers_note_the_seed_sample_and_the_size_limit(self) -> None:
        self.make_tool_run(
            "qjs-fuzzilli-seeded",
            tool="fuzzilli",
            seeds=5423,
            seeds_sampled=300,
            seeds_compiled=290,
            seeds_too_large=3,
            max_instructions=10000,
            seeds_imported=200,
        )
        row = self.row(self.render(), "Other fuzzers", "qjs-fuzzilli-seeded")
        self.assertEqual(row[6:9], ["5,423", "290", "200"])
        self.assertEqual(row[-1], "seed sample 300; 3 programs above 10,000 instructions left out")
        self.make_tool_run("js-fuzzilli-seeded", tool="fuzzilli", seeds_too_large=1, max_instructions=10000)
        row = self.row(self.render(), "Other fuzzers", "js-fuzzilli-seeded")
        self.assertEqual(row[-1], "1 program above 10,000 instructions left out")

    def test_other_fuzzers_note_another_commit_and_run_mode(self) -> None:
        write(self.dir / "versions.txt", "mutator_commit: abc\nrun_mode: parallel js-nautilus@1\n")
        self.make_tool_run("js-nautilus", mutator_commit="abc", run_mode="parallel js-nautilus@1")
        self.make_tool_run("qjs-nautilus", mutator_commit="def", run_mode="sequential")
        out = self.render()
        self.assertEqual(self.row(out, "Other fuzzers", "js-nautilus")[-1], "")
        self.assertEqual(self.row(out, "Other fuzzers", "qjs-nautilus")[-1], "mutator commit def; run mode sequential")

    def test_afl_dict_run_is_an_afl_run(self) -> None:
        self.make_run("js-afl-dict", run_text("js-afl-dict", tool="afl++", seed_trees=0))
        out = self.render()
        self.assertEqual(self.row(out, "Runs", "js-afl-dict")[0], "js-afl-dict")
        self.assertNotIn("## Other fuzzers", out)

    def test_cache_clears_without_own_columns(self) -> None:
        header = STATS_HEADER.rstrip("\n") + ", cache_clears\n"
        stats = (
            header
            + stats_line(0, 0, 100, 1000).rstrip("\n")
            + ", 0\n"
            + stats_line(100, 3000, 500, 6000).rstrip("\n")
            + ", 2\n"
        )
        self.make_run("js-custom", run_text("js-custom"), stats)
        out = self.render()
        self.assertNotIn("Pick parses", out)
        self.assertEqual(
            self.row(out, "Parse cache", "js-custom", 1)[3:],
            ["3,000", "0", "0", "500", "300", "6,000 KB", "2"],
        )

    def test_cache_growth_over_clear_is_na(self) -> None:
        # a clear in the window (from 50 s to 100 s): no growth values
        lines = ((0, 0, 100, 1000, 0), (50, 1000, 200, 2000, 0), (100, 3000, 50, 900, 1))
        self.make_run(
            "js-custom",
            run_text("js-custom"),
            CLEARS_HEADER + "".join(clears_stats_line(*v) for v in lines),
        )
        self.assertEqual(
            self.row(self.render(), "Parse cache", "js-custom", 2)[1:4],
            ["2,000", "n/a", "n/a"],
        )
        # a clear before the window: growth values
        lines = ((0, 0, 100, 1000, 0), (50, 1000, 20, 200, 1), (100, 3000, 50, 600, 1))
        self.make_run(
            "js-custom",
            run_text("js-custom"),
            CLEARS_HEADER + "".join(clears_stats_line(*v) for v in lines),
        )
        self.assertEqual(
            self.row(self.render(), "Parse cache", "js-custom", 2)[1:4],
            ["2,000", "150", "2,000 KB"],
        )

    def test_cache_growth_of_a_resumed_run_uses_the_last_session(self) -> None:
        # Session 2 starts after the middle of the run time. A window that
        # starts in session 1 would subtract the values of two processes.
        for first_end in (10000, 50000):
            with self.subTest(first_end=first_end):
                lines = (
                    (0, 0, 100, 1000),
                    (100, first_end // 2, 1100, 11000),
                    (200, first_end, 2100, 21000),
                    (250, 0, 100, 1000),
                    (300, 15000, 1600, 26000),
                    (400, 30000, 3100, 51000),
                )
                self.make_run("js-custom", run_text("js-custom"), STATS_HEADER + "".join(stats_line(*v) for v in lines))
                self.assertEqual(
                    self.row(self.render(), "Parse cache", "js-custom", 2)[1:4],
                    ["30,000", "1,000", "16,667 KB"],
                )

    def test_old_header_with_new_lines_is_bad(self) -> None:
        stats = STATS_HEADER + own_stats_line(0, 0, 0, 0, 0, 0)
        self.make_run("js-custom", run_text("js-custom"), stats)
        out = self.render()
        runs_row = self.row(out, "Runs", "js-custom")
        self.assertIn("bad grammar_mutator_stats", runs_row[-1])
        self.assertEqual(runs_row[8], "5,678")  # fuzzer_stats still shows

    def test_bad_stats_file_is_noted(self) -> None:
        stats = STATS_HEADER + stats_line(0, 0, 1, 1) + "100, 50"
        self.make_run("js-custom", run_text("js-custom"), stats)
        out = self.render()
        self.assertIn("bad grammar_mutator_stats", self.row(out, "Runs", "js-custom")[-1])
        self.assertEqual(self.row(out, "Parse cache", "js-custom", 1)[2:], ["n/a"] * 7)
        self.assertEqual(self.row(out, "Runs", "ruby-mixed")[-1], "")

    def test_run_notes(self) -> None:
        # Each case writes the runs and the stats of both runs again
        cases = [
            (
                "other commit",
                {"mutator_commit": "def"},
                {"mutator_commit": "abc"},
                None,
                "mutator commit def",
                "",
            ),
            ("seed timeouts", {"seed_timeouts": 1234}, {"seed_timeouts": 0}, None, "1,234 seeds timed out", ""),
            ("resumes", {"resumes": 1}, {"resumes": 3}, None, "resumed once", "resumed 3 times"),
            ("stopped early", {"exit_code": 2}, {}, 7000, "stopped early; exit code 2", None),
        ]
        for case, js_values, ruby_values, run_time, js_note, ruby_note in cases:
            with self.subTest(case=case):
                self.make_run("js-custom", run_text("js-custom", **js_values))
                self.make_run("ruby-mixed", run_text("ruby-mixed", **ruby_values))
                if run_time is not None:
                    write(self.dir / "js-custom" / "fuzzer_stats", fuzzer_stats(run_time=run_time))
                out = self.render()
                self.assertEqual(self.row(out, "Runs", "js-custom")[-1], js_note)
                if ruby_note is not None:
                    self.assertEqual(self.row(out, "Runs", "ruby-mixed")[-1], ruby_note)

    def test_other_run_mode_is_noted(self) -> None:
        # "Run one run again" wrote versions.txt again for js-mixed alone
        write(
            self.dir / "versions.txt",
            "mutator_commit: abc\nrun_mode: parallel js-mixed@4\n",
        )
        write(
            self.dir / "js-custom" / "run.txt",
            run_text("js-custom", run_mode="parallel js-custom@1,ruby-mixed@5"),
        )
        write(
            self.dir / "ruby-mixed" / "run.txt",
            run_text("ruby-mixed", run_mode="parallel js-mixed@4"),
        )
        out = self.render()
        self.assertEqual(
            self.row(out, "Runs", "js-custom")[-1],
            "run mode parallel js-custom@1,ruby-mixed@5",
        )
        self.assertEqual(self.row(out, "Runs", "ruby-mixed")[-1], "")
        # An old versions.txt has no run_mode: no note
        write(self.dir / "versions.txt", "mutator_commit: abc\n")
        out = self.render()
        self.assertEqual(self.row(out, "Runs", "js-custom")[-1], "")
        self.assertEqual(self.row(out, "Runs", "ruby-mixed")[-1], "")

    def test_note(self) -> None:
        out = self.render()
        self.assertIn("n/a", self.section(out, "Note"))
        self.assertIn("whole `afl-fuzz` process", out)

    def test_errors(self) -> None:
        empty = self.dir / "empty"
        empty.mkdir()
        with self.assertRaises(report.ReportError):
            report.render(empty)
        write(self.dir / "js-custom" / "run.txt", "no colon here\n")
        with self.assertRaises(report.ReportError) as caught:
            report.render(self.dir)
        self.assertIn("run.txt", str(caught.exception))

    def hand_text(self) -> str:
        return HAND_TEXT.format(start=report.START_MARKER, end=report.END_MARKER)

    def test_keeps_text_outside_markers(self) -> None:
        text = self.hand_text()
        new = report.update_readme(text, self.render(), "x")
        self.assertTrue(new.startswith(text[: text.index(report.START_MARKER)] + report.START_MARKER))
        self.assertTrue(new.endswith(report.END_MARKER + "\n\nafter\n"))
        self.assertIn("## Runs", new)
        self.assertNotIn("\nold\n", new)
        with self.assertRaises(report.ReportError):
            report.update_readme("no markers\n", self.render(), "x")

    def test_skeleton(self) -> None:
        out = report.update_readme(None, self.render(), "2026-11-29")
        self.assertTrue(out.startswith("# Smoke campaign 2026-11-29\n"))
        self.assertIn(report.PLACEHOLDER, out)
        self.assertLess(out.index(report.PLACEHOLDER), out.index(report.START_MARKER))
        self.assertEqual(report.update_readme(out, self.render(), "2026-11-29"), out)

    def test_check(self) -> None:
        self.assertEqual(run_cli(report, [str(self.dir)])[0], 0)
        self.assertTrue(report.check(self.dir))
        self.assertEqual(run_cli(report, [str(self.dir), "--check"])[0], 0)
        write(self.dir / "js-custom" / "fuzzer_stats", fuzzer_stats(run_time=1))
        self.assertFalse(report.check(self.dir))
        self.assertEqual(run_cli(report, [str(self.dir), "--check"])[0], 1)
        self.assertEqual(run_cli(report, [])[0], 2)

    def test_committed_results_match(self) -> None:
        root = Path(__file__).resolve().parents[2] / "doc" / "campaigns"
        folders = [
            readme.parent
            for readme in sorted(root.glob("*/README.md"))
            if report.START_MARKER in readme.read_text(encoding="utf-8")
        ]
        if not folders:
            self.skipTest("no committed campaign result")
        for folder in folders:
            with self.subTest(folder=folder.name):
                self.assertTrue(
                    report.check(folder),
                    f"{folder}: README.md differs from report.py output",
                )


class RunCampaignOptionsTest(TempDirTest):
    """The checks of run-campaign.sh that run before git and Docker.

    The script runs in a folder outside the repository. If it accepts an
    option by mistake, it stops at the repository check with another
    message, so no test builds an image.
    """

    def run_script(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["sh", str(CAMPAIGN_DIR / "run-campaign.sh"), *args],
            cwd=self.dir,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    def test_option_errors(self) -> None:
        empty = self.dir / "empty"
        empty.mkdir()
        message = "--repeat must be a whole number greater than 0"
        not_a_list = "--parallel needs CPU numbers separated by commas"
        cpuset = "--cpuset-cpus needs CPU numbers or ranges separated by commas, for example 0-3"
        word_or_path = "must be a word or a path"
        validity = [
            (["--runs", "js-custom"], "--runs"),
            (["--seconds", "60"], "--seconds"),
            (["--parallel", "1"], "--parallel"),
            (["--new-seed-sets"], "--new-seed-sets"),
            (["--harness", "status"], "--harness"),
            (["--mixed-dict"], "--mixed-dict"),
            (["--mixed-no-det"], "--mixed-no-det"),
            (["--afl-dict-no-det"], "--afl-dict-no-det"),
            (["--token-dict"], "--token-dict"),
            (["--donor-snippets"], "--donor-snippets"),
            (["--repeat", "2"], "--repeat"),
            (["--fuzzilli-import-mode", "full"], "--fuzzilli-import-mode"),
            (["--fuzzilli-seed-sample", "300"], "--fuzzilli-seed-sample"),
            (["--fuzzilli-max-instructions", "0"], "--fuzzilli-max-instructions"),
        ]
        groups = {
            "env": [
                (["--env", "AFL_NO_UI=1"], "AFL_NO_UI is not a mutator setting"),
                (["--env", "RANDOM_MUTATION_STEPS"], "RANDOM_MUTATION_STEPS needs a value"),
                (["--env", "RANDOM_MUTATION_STEPS=ten"], "must be a whole number"),
                (["--env", "TRIMMING_STEPS="], "must be a whole number"),
                (
                    ["--env", "TRIMMING_STEPS=1", "--env", "TRIMMING_STEPS=2"],
                    "TRIMMING_STEPS is set more than once",
                ),
                # A setting that takes a word or a path: no space, no pattern
                # character, not empty
                (["--env", "STAGE_WEIGHTS="], f"the value of STAGE_WEIGHTS {word_or_path}"),
                (["--env", "STAGE_WEIGHTS=a b"], f"the value of STAGE_WEIGHTS {word_or_path}"),
                (["--env", "ALTERNATIVE_WEIGHTS=/x/*.json"], f"the value of ALTERNATIVE_WEIGHTS {word_or_path}"),
                (["--env", "ALTERNATIVE_WEIGHTS=$HOME"], f"the value of ALTERNATIVE_WEIGHTS {word_or_path}"),
                (
                    ["--env", "STAGE_WEIGHTS=a", "--env", "STAGE_WEIGHTS=adaptive"],
                    "STAGE_WEIGHTS is set more than once",
                ),
                # A numeric setting still needs a whole number
                (["--env", "SPLICE_MAX_NODES=/x"], "the value of SPLICE_MAX_NODES must be a whole number"),
                (["--env", "POOL_FIRST_PERCENT=101x"], "the value of POOL_FIRST_PERCENT must be a whole number"),
                (["--env", "REGEN_SIZE_FACTOR=1.5"], "the value of REGEN_SIZE_FACTOR must be a whole number"),
                (["--env", "FUZZ_PICK_MS=1s"], "the value of FUZZ_PICK_MS must be a whole number"),
                (["--env", "TOKEN_DICT_PERCENT=x"], "the value of TOKEN_DICT_PERCENT must be a whole number"),
                (["--env", "TOKEN_DICT=/x/*.json"], f"the value of TOKEN_DICT {word_or_path}"),
                # The campaign sets DONOR_DIR of each run itself
                (
                    ["--donor-snippets", "--env", "DONOR_DIR=/x"],
                    "--env DONOR_DIR cannot go with --donor-snippets",
                ),
            ],
            "validity": [
                (argv, f"--validity cannot go with {name}")
                for args, name in validity
                for argv in (["--validity", *args], [*args, "--validity"])
            ],
            "harness": [
                (["--harness"], "--harness needs a value"),
                (["--harness", "jerry"], "--harness: unknown harness jerry (shell or status)"),
            ],
            "afl timeout": [
                (["--afl-timeout"], "--afl-timeout needs a value"),
                *[
                    (["--afl-timeout", value], "--afl-timeout must be a whole number from 5 to 10000")
                    for value in ("", "4", "0", "05", "10001", "abc", "1.5", "-100")
                ],
            ],
            "validity targets": [
                (["--validity-targets"], "--validity-targets needs a value"),
                (["--validity-targets", "js"], "--validity-targets needs --validity"),
                *[
                    (["--validity", "--validity-targets", value], "--validity-targets needs target names")
                    for value in ("", ",js", "js,", "js,,ruby", "js ruby", "js;ruby")
                ],
            ],
            "only": [
                (["--only"], "--only needs a value"),
                (["--runs", "js-status", "--only", "ruby-status"], "--only: ruby-status is not a run of the selection"),
                (
                    ["--runs", "js-status", "--repeat", "2", "--only", "js-status-3"],
                    "--only: js-status-3 is not a run of the selection",
                ),
                # With --repeat, a run has no folder without its repeat number
                (["--runs", "js-status", "--repeat", "2", "--only", "js-status"], "--only: js-status is not a run"),
                (
                    ["--runs", "js-status", "--only", "js-status,js-status"],
                    "--only: js-status is in the list more than once",
                ),
                (["--validity", "--only", "js-status"], "--validity cannot go with --only"),
                # --parallel counts only the runs of --only
                (
                    ["--runs", "js-status", "--repeat", "3", "--only", "js-status-1,js-status-3", "--parallel", "1"],
                    "--parallel needs one CPU for each run (runs: 2, CPUs: 1)",
                ),
            ],
            "resume": [
                (["--resume"], "--resume needs --out"),
                (["--resume", "--out", str(empty)], f"--resume: no versions.txt in {empty}"),
                (["--resume", "--validity"], "--validity cannot go with --resume"),
                (["--resume", "--new-seed-sets"], "--resume cannot go with --new-seed-sets"),
            ],
            "parallel": [
                (["--parallel"], "--parallel needs a value"),
                (["--parallel", ""], "--parallel needs a value"),
                (["--parallel", "1,x,2,3"], not_a_list),
                (["--parallel", "01,2,3,4"], not_a_list),
                (["--parallel", "1,,2,3"], not_a_list),
                (
                    ["--parallel", "1,2"],
                    "--parallel needs one CPU for each run (runs: 4, CPUs: 2)",
                ),
                (["--parallel", "1,1,2,3"], "CPU 1 is in --parallel more than once"),
                # A run named twice counts once
                (
                    ["--runs", "js-custom,js-custom", "--parallel", "1,2"],
                    "--parallel needs one CPU for each run (runs: 1, CPUs: 2)",
                ),
                # Each repeat of a run needs its own CPU
                (
                    ["--runs", "js-custom", "--repeat", "3", "--parallel", "1,2"],
                    "--parallel needs one CPU for each run (runs: 3, CPUs: 2)",
                ),
                # The default runs have no qjs run, so four CPUs are wrong here
                (
                    ["--runs", "qjs-custom,qjs-mixed,qjs-status", "--parallel", "1,2,3,4"],
                    "(runs: 3, CPUs: 4)",
                ),
            ],
            # An option for one run kind needs a run of this kind in the runs
            # that start (--only and --repeat count)
            "run kind": [
                (["--runs", "js-custom", "--mixed-no-det"], "--mixed-no-det needs a mixed run (js-mixed, ruby-mixed"),
                (["--runs", "js-afl-dict", "--mixed-no-det"], "--mixed-no-det needs a mixed run"),
                (
                    ["--runs", "js-mixed,js-nautilus", "--only", "js-nautilus", "--mixed-no-det"],
                    "in the runs (runs: js-nautilus)",
                ),
                (
                    ["--runs", "js-custom,js-mixed", "--mixed-dict", "--afl-dict-no-det"],
                    "--afl-dict-no-det needs an AFL++ run",
                ),
                (["--runs", "js-mixed", "--afl-dict-no-det"], "--afl-dict-no-det needs an AFL++ run with a dictionary"),
                (
                    ["--runs", "js-afl-dict,js-custom", "--repeat", "2", "--only", "js-custom-2", "--afl-dict-no-det"],
                    "or qjs-afl-dict) in the runs (runs: js-custom-2)",
                ),
            ],
            "jobs": [
                (["--jobs"], "--jobs needs a value"),
                (["--jobs", ""], "--jobs must be a whole number greater than 0"),
                (["--jobs", "0"], "--jobs must be a whole number greater than 0"),
                (["--jobs", "04"], "--jobs must be a whole number greater than 0"),
                (["--jobs", "x"], "--jobs must be a whole number greater than 0"),
            ],
            "repeat": [
                (["--repeat"], "--repeat needs a value"),
                (["--repeat", ""], message),
                (["--repeat", "0"], message),
                (["--repeat", "02"], message),
                (["--repeat", "x"], message),
            ],
            "cpuset": [
                (["--cpuset-cpus"], "--cpuset-cpus needs a value"),
                (["--cpuset-cpus", ""], cpuset),
                (["--cpuset-cpus", "a"], cpuset),
                (["--cpuset-cpus", "0-"], cpuset),
                (["--cpuset-cpus", "0,,1"], cpuset),
                # A second line or a space must not reach docker run as an option
                (["--cpuset-cpus", "0\n--privileged"], cpuset),
                (["--cpuset-cpus", "0 --privileged"], cpuset),
                (["--cpuset-cpus", "--privileged\n0"], cpuset),
            ],
            "ruby seeds": [
                (["--ruby-seeds"], "--ruby-seeds needs a value"),
                (["--ruby-seeds", "real"], "--ruby-seeds: unknown Ruby seed set real (mruby or generated)"),
                (["--validity", "--ruby-seeds", ""], "--ruby-seeds: unknown Ruby seed set  (mruby or generated)"),
            ],
            "ruby grammar": [
                (["--ruby-grammar"], "--ruby-grammar needs a value"),
                (["--ruby-grammar", "ruby"], "--ruby-grammar: unknown Ruby grammar ruby (g4 or json)"),
                (["--validity", "--ruby-grammar", ""], "--ruby-grammar: unknown Ruby grammar  (g4 or json)"),
            ],
            "runs": [
                (["--runs", "ruby-fuzzilli"], "unknown run ruby-fuzzilli"),
                (["--runs", "v8-fuzzilli"], "the run v8-fuzzilli needs --v8-image (d8 of Fuzzilli)"),
            ],
            "fuzzilli seed sample": [
                (["--fuzzilli-seed-sample", value], "--fuzzilli-seed-sample must be a whole number greater than 0")
                for value in ("", "0", "030", "x")
            ],
            "fuzzilli max instructions": [
                (["--fuzzilli-max-instructions", value], "--fuzzilli-max-instructions must be a whole number")
                for value in ("", "05", "x")
            ],
            "seed count": [
                (["--seed-count"], "--seed-count needs a value"),
                *[
                    (["--seed-count", value], "--seed-count must be a whole number greater than 0")
                    for value in ("", "0", "0100", "x", "-5", "1.5")
                ],
            ],
            "seed max bytes": [
                (["--seed-max-bytes"], "--seed-max-bytes needs a value"),
                *[
                    (["--seed-max-bytes", value], "--seed-max-bytes must be a whole number from 1 to 1073741824")
                    for value in ("", "0", "0100", "x", "-5", "1.5", "1073741825", "99999999999999999999")
                ],
            ],
            "fuzzilli import mode": [
                (["--fuzzilli-import-mode"], "--fuzzilli-import-mode"),
                (["--fuzzilli-import-mode", "minimized"], "--fuzzilli-import-mode"),
            ],
        }
        for group, cases in groups.items():
            for args, expected in cases:
                with self.subTest(case=f"{group} {args}"):
                    result = self.run_script(*args)
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertIn(expected, result.stderr)

    def test_options_accepted(self) -> None:
        # Each case passes the option checks and stops at the repository
        # check, because the test runs outside the repository.
        out = self.dir / "old"
        write(out / "versions.txt", "mutator_commit: abc\n")
        other_fuzzers = [
            "js-afl-dict",
            "js-nautilus",
            "js-fuzzilli",
            "js-fuzzilli-seeded",
            "ruby-afl-dict",
            "ruby-nautilus",
            "qjs-afl-dict",
            "qjs-nautilus",
            "qjs-fuzzilli",
            "qjs-fuzzilli-seeded",
        ]
        cases = {
            "only and resume": [
                [
                    "--runs",
                    "js-status,ruby-status",
                    "--repeat",
                    "2",
                    "--only",
                    "ruby-status-2,js-status-1",
                    "--parallel",
                    "3,4",
                    "--resume",
                    "--out",
                    str(out),
                ],
            ],
            "ruby status run": [["--runs", "ruby-status", "--repeat", "2", "--cpuset-cpus", "0-1,4"]],
            # The validity check can use either Ruby seed set, and the network
            "ruby seeds": [
                ["--ruby-seeds", "generated", "--validity"],
                ["--ruby-seeds", "mruby"],
                ["--validity", "--allow-network"],
            ],
            "replay": [["--replay", str(self.campaign_result()), "--cpuset-cpus", "0-3"]],
            # The validity check can use either Ruby grammar
            "ruby grammar": [["--ruby-grammar", "json", "--validity"], ["--ruby-grammar", "g4"]],
            # The run is known, so the script stops at the repository check
            "js status run": [["--runs", "js-status,js-custom", "--parallel", "1,2"]],
            "qjs runs": [["--runs", "qjs-custom,qjs-mixed,qjs-status", "--parallel", "1,2,3"]],
            "runs of the other fuzzers": [
                [
                    "--runs",
                    ",".join(other_fuzzers),
                    "--parallel",
                    ",".join(str(cpu) for cpu in range(len(other_fuzzers))),
                ]
            ],
            # CPU 0 is valid
            "parallel": [["--runs", "ruby-custom,js-custom", "--parallel", "0,7"]],
            "fuzzilli seed sample": [["--runs", "js-fuzzilli-seeded", "--fuzzilli-seed-sample", "300"]],
            # A seed subset for the runs, for the validity check, and for the
            # replay (which compares it with the campaign later)
            "seed count": [
                ["--seed-count", "100"],
                ["--runs", "js-fuzzilli-seeded", "--seed-count", "1000"],
                ["--validity", "--seed-count", "100"],
                ["--replay", str(self.campaign_result()), "--seed-count", "100"],
            ],
            "seed max bytes": [
                ["--seed-max-bytes", "100000"],
                ["--seed-max-bytes", "1", "--seed-count", "100"],
                ["--seed-max-bytes", "1073741824", "--runs", "js-fuzzilli-seeded"],
                ["--validity", "--seed-max-bytes", "100000"],
                ["--replay", str(self.campaign_result()), "--seed-max-bytes", "100000"],
            ],
            "fuzzilli max instructions": [
                ["--runs", "js-fuzzilli-seeded", "--fuzzilli-max-instructions", value] for value in ("0", "5000")
            ],
            "fuzzilli import mode": [
                ["--runs", "js-fuzzilli-seeded", "--fuzzilli-import-mode", mode]
                for mode in ("default", "unminimized", "full")
            ],
            "comparison": [
                ["--harness", "status", "--afl-timeout", "5", "--mixed-dict", "--mixed-no-det"],
                ["--harness", "shell", "--afl-timeout", "10000"],
                ["--runs", "js-mixed", "--mixed-no-det"],
                ["--runs", "qjs-afl-dict", "--afl-dict-no-det"],
                ["--runs", "js-custom,js-mixed", "--repeat", "2", "--only", "js-mixed-2", "--mixed-no-det"],
                ["--runs", "js-afl-dict,js-custom", "--only", "js-afl-dict", "--afl-dict-no-det"],
                ["--token-dict", "--runs", "js-mixed,ruby-afl-dict"],
                ["--donor-snippets", "--runs", "js-status,js-afl-dict"],
                ["--aflpp-commit", "3385f711ee104ac58c416397901e81b6898860c8"],
            ],
            # The validity check takes the mutator settings, the time limit,
            # and a list of targets
            "validity": [
                ["--validity", "--env", "STAGE_WEIGHTS=adaptive", "--afl-timeout", "200"],
                ["--validity-targets", "js,ruby", "--validity"],
                ["--validity", "--validity-targets", "ruby"],
            ],
        }
        for group, group_cases in cases.items():
            for args in group_cases:
                with self.subTest(case=f"{group} {args}"):
                    result = self.run_script(*args)
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertIn("run the script in the Grammar-Mutator repository", result.stderr)

    def test_seed_count_and_fuzzilli_seed_sample_stop(self) -> None:
        # The seeded Fuzzilli runs import the whole subset, so that every
        # seeded tool gets the same seeds
        message = "--seed-count cannot go with --fuzzilli-seed-sample"
        for args in (
            ["--seed-count", "100", "--fuzzilli-seed-sample", "50"],
            ["--fuzzilli-seed-sample", "50", "--seed-count", "100"],
        ):
            with self.subTest(args=args):
                result = self.run_script("--runs", "js-fuzzilli-seeded", *args)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(message, result.stderr)

    def test_seed_max_bytes_and_fuzzilli_seed_sample_stop(self) -> None:
        # The sample is for the seeded Fuzzilli runs only, so the other
        # seeded tools would get other seeds
        message = "--seed-max-bytes cannot go with --fuzzilli-seed-sample"
        for args in (
            ["--seed-max-bytes", "1000", "--fuzzilli-seed-sample", "50"],
            ["--fuzzilli-seed-sample", "50", "--seed-max-bytes", "1000"],
        ):
            with self.subTest(args=args):
                result = self.run_script("--runs", "js-fuzzilli-seeded", *args)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(message, result.stderr)

    def campaign_result(self) -> Path:
        """Write a campaign result with the queue of one run."""
        folder = self.dir / "campaign"
        write(folder / "versions.txt", "mutator_commit: x\n")
        write(folder / "js-custom" / "queue.tar.gz", b"")
        return folder

    def test_replay_option_errors(self) -> None:
        folder = str(self.campaign_result())
        cases = [
            (["--replay"], "--replay needs a value"),
            (["--replay", folder, "--runs", "js-custom"], "--replay cannot go with --runs"),
            (["--seconds", "60", "--replay", folder], "--replay cannot go with --seconds"),
            (["--replay", folder, "--parallel", "1"], "--replay cannot go with --parallel"),
            (["--replay", folder, "--env", "TRIMMING_STEPS=1"], "--replay cannot go with --env"),
            (["--replay", folder, "--new-seed-sets"], "--replay cannot go with --new-seed-sets"),
            # The replay replays the folders of the repeats of a campaign;
            # it has no repeats of its own
            (["--replay", folder, "--repeat", "2"], "--replay cannot go with --repeat"),
            (["--replay", folder, "--validity"], "--replay cannot go with --validity"),
            (["--replay", folder, "--harness", "status"], "--replay cannot go with --harness"),
            (["--replay", folder, "--afl-timeout", "200"], "--replay cannot go with --afl-timeout"),
            (["--replay", folder, "--mixed-dict"], "--replay cannot go with --mixed-dict"),
            (["--replay", folder, "--mixed-no-det"], "--replay cannot go with --mixed-no-det"),
            (["--replay", folder, "--afl-dict-no-det"], "--replay cannot go with --afl-dict-no-det"),
            (["--replay", str(self.dir / "missing")], "no campaign result"),
            (["--replay", str(self.dir)], "no campaign result"),
        ]
        for args, message in cases:
            with self.subTest(args=args):
                result = self.run_script(*args)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(message, result.stderr)
        (self.dir / "campaign" / "js-custom" / "queue.tar.gz").unlink()
        result = self.run_script("--replay", folder)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("no run folder", result.stderr)

    def test_engine_build_option_errors(self) -> None:
        cases = [
            (["--engine-build"], "--engine-build needs a value"),
            (
                ["--engine-build", "old"],
                "--engine-build: unknown engine build old (campaign, upstream, or upstream-san)",
            ),
            # The bug lane runs the status harness
            (["--engine-build", "upstream"], "--engine-build upstream needs --harness status"),
            (
                ["--engine-build", "upstream-san", "--harness", "shell"],
                "--engine-build upstream-san needs --harness status",
            ),
            # V8 has only the builds of the bug lane
            (
                ["--runs", "v8-status", "--harness", "status"],
                "the run v8-status needs --engine-build upstream or upstream-san",
            ),
            (["--v8-image"], "--v8-image needs a value"),
            # The seed sets of the upstream builds are for the bug lane
            (["--upstream-seed-sets"], "--upstream-seed-sets needs --engine-build upstream or upstream-san"),
            (
                ["--upstream-seed-sets", "--engine-build", "upstream", "--harness", "status", "--new-seed-sets"],
                "--upstream-seed-sets cannot go with --new-seed-sets",
            ),
            (
                ["--runs", "js-status", "--harness", "status", "--engine-build", "upstream", "--upstream-seed-sets"],
                "--upstream-seed-sets needs a qjs or v8 run",
            ),
            # V8 flags: a comma-separated list of --name or --name=value
            (["--v8-flags"], "--v8-flags needs a value"),
            (
                [
                    "--runs",
                    "v8-status",
                    "--harness",
                    "status",
                    "--engine-build",
                    "upstream",
                    "--v8-image",
                    "grammar-mutator-v8:abc",
                    "--v8-flags",
                    "turbolev",
                ],
                "--v8-flags: turbolev is not a V8 flag (--name or --name=value, separated by commas)",
            ),
            (
                [
                    "--runs",
                    "v8-status",
                    "--harness",
                    "status",
                    "--engine-build",
                    "upstream",
                    "--v8-image",
                    "grammar-mutator-v8:abc",
                    "--v8-flags",
                    "--a,--b c",
                ],
                "--v8-flags: --b c is not a V8 flag",
            ),
            (
                [
                    "--runs",
                    "v8-status",
                    "--harness",
                    "status",
                    "--engine-build",
                    "upstream",
                    "--v8-image",
                    "grammar-mutator-v8:abc",
                    "--v8-flags",
                    "--a,",
                ],
                "--v8-flags: --a, is not a list of V8 flags",
            ),
            (
                ["--runs", "qjs-status", "--harness", "status", "--engine-build", "upstream", "--v8-flags", "--a"],
                "--v8-flags needs a v8-status run",
            ),
            (
                ["--runs", "v8-fuzzilli", "--v8-image", "grammar-mutator-v8:abc", "--v8-flags", "--a"],
                "--v8-flags needs a v8-status run",
            ),
        ]
        for args, message in cases:
            with self.subTest(args=args):
                result = self.run_script(*args)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(message, result.stderr)

    def test_triage_option_errors(self) -> None:
        folder = str(self.campaign_result())
        cases = [
            (["--triage"], "--triage needs a value"),
            (["--triage", str(self.dir / "missing")], "--triage: " + str(self.dir / "missing") + " is not a folder"),
            (["--triage", folder, "--runs", "js-custom"], "--triage cannot go with --runs"),
            (["--triage", folder, "--seconds", "60"], "--triage cannot go with --seconds"),
            (["--triage", folder, "--repeat", "2"], "--triage cannot go with --repeat"),
            (["--triage", folder, "--resume"], "--triage cannot go with --resume"),
            (["--triage", folder, "--env", "TRIMMING_STEPS=1"], "--triage cannot go with --env"),
            (["--triage", folder, "--afl-timeout", "200"], "--triage cannot go with --afl-timeout"),
            (["--triage", folder, "--replay", folder], "--triage cannot go with --replay"),
            (["--triage", folder, "--validity"], "--triage cannot go with --validity"),
            # The triage uses no seeds and no mutator
            (["--triage", folder, "--token-dict"], "--triage cannot go with --token-dict"),
            (["--triage", folder, "--donor-snippets"], "--triage cannot go with --donor-snippets"),
            (["--triage", folder, "--seed-count", "100"], "--triage cannot go with --seed-count"),
            (["--triage", folder, "--seed-max-bytes", "100"], "--triage cannot go with --seed-max-bytes"),
            # The triage container has no network, no Ruby seeds or grammar, and no volume
            (["--triage", folder, "--allow-network"], "--triage cannot go with --allow-network"),
            (["--triage", folder, "--ruby-seeds", "generated"], "--triage cannot go with --ruby-seeds"),
            (["--triage", folder, "--ruby-grammar", "json"], "--triage cannot go with --ruby-grammar"),
            (["--triage", folder, "--volume", "other"], "--triage cannot go with --volume"),
            (["--triage", folder, "--engine-build", "upstream"], "--triage cannot go with --engine-build"),
            (["--triage", folder, "--upstream-seed-sets"], "--triage cannot go with --upstream-seed-sets"),
            (["--triage", folder, "--v8-flags", "--turbolev"], "--triage cannot go with --v8-flags"),
        ]
        for args, message in cases:
            with self.subTest(args=args):
                result = self.run_script(*args)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(message, result.stderr)


class InContainerOptionsTest(TempDirTest):
    """The option checks of in-container.sh, which run before any other step."""

    def test_unknown_engine_build(self) -> None:
        result = subprocess.run(
            ["bash", str(CAMPAIGN_DIR / "in-container.sh"), "--result", str(self.dir), "--engine-build", "xyz"],
            cwd=self.dir,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("in-container.sh: unknown engine build xyz", result.stderr)
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_unknown_ruby_grammar(self) -> None:
        result = subprocess.run(
            ["bash", str(CAMPAIGN_DIR / "in-container.sh"), "--result", str(self.dir), "--ruby-grammar", "xml"],
            cwd=self.dir,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("in-container.sh: unknown Ruby grammar xml", result.stderr)
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_unknown_validity_target_stops_before_any_work(self) -> None:
        script = str(CAMPAIGN_DIR / "in-container.sh")
        result = subprocess.run(
            ["bash", script, "--validity", "--result", str(self.dir / "result"), "--validity-targets", "js,lua"],
            cwd=self.dir,
            env=dict(os.environ, GM_PYTHON=sys.executable, GM_WORK_DIR=str(self.dir / "work")),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("in-container.sh: --validity-targets: js,lua names a target", result.stderr)
        self.assertEqual(list(self.dir.iterdir()), [])

    def run_functions(self, script: str) -> list[str]:
        """Source the functions of in-container.sh with the mutator builds in
        self.dir/opt, run `script`, and return the lines of its output."""
        result = subprocess.run(
            ["bash", "-c", f'. "$1"; {script}', "bash", str(CAMPAIGN_DIR / "in-container.sh")],
            env=dict(os.environ, GM_FUNCTIONS_ONLY="1", GM_OPT=str(self.dir / "opt")),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.splitlines()

    def test_fuzzilli_import_again_after_a_stop(self) -> None:
        # A stop during the seed import leaves its storage folder, and
        # Fuzzilli refuses a storage folder that is not empty. The import
        # of a resume starts in an empty folder.
        work = self.dir / "work"
        write(work / "seeds" / "js" / "a.js", "1;\n")
        write(work / "fuzzilli-seeds" / "fzil" / "a.fzil", "")
        write(work / "fuzzilli-seeds" / "compile.txt", "compile_seconds: 3\n")
        write(work / "fuzzilli-import" / "js" / "storage" / "corpus" / "old.fzil", "")
        write(work / "fuzzilli-import" / "js" / "programs" / "old.fzil", "")
        fake = self.dir / "FuzzilliCli"
        write(
            fake,
            "#!/bin/sh\n"
            'for arg in "$@"; do\n'
            '  case "$arg" in --storagePath=*) storage=${arg#--storagePath=} ;; esac\n'
            "done\n"
            'if [ -d "$storage" ] && [ -n "$(ls -A "$storage")" ]; then\n'
            '  echo "Storage path $storage exists and is not empty"; exit 255\n'
            "fi\n"
            'mkdir -p "$storage/corpus"\n'
            ': > "$storage/corpus/new.fzil"\n'
            'echo "Existing corpus import took 1s"\n',
        )
        fake.chmod(0o755)
        script = (
            'step() { "$@"; }; die() { echo "$*" >&2; exit 1; }; '
            f'SEEDS="{work}/seeds"; fuzzilli_seeds="{work}/fuzzilli-seeds"; '
            f'fuzzilli_imported="{work}/fuzzilli-import"; FUZZILLI="{fake}"; FUZZILLI_JERRY=/bin/true; '
            f'PY=("{sys.executable}"); IMPORT_LIMIT=30; KILL_AFTER=5; '
            'FUZZILLI_IMPORTED="Existing corpus import took"; FUZZILLI_SAMPLE_RNG_SEED=1; '
            "fuzzilli_import_mode=default; fuzzilli_seed_sample=0; fuzzilli_max_instructions=0; "
            "fuzzilli_import js"
        )
        self.run_functions(script)
        imported = work / "fuzzilli-import" / "js"
        self.assertEqual(sorted(p.name for p in (imported / "storage" / "corpus").iterdir()), ["new.fzil"])
        self.assertEqual(sorted(p.name for p in (imported / "programs").iterdir()), ["a.fzil"])
        self.assertIn("seeds_imported: 1\n", (imported / "import.txt").read_text(encoding="utf-8"))

    def test_keep_session_keeps_each_crash_file(self) -> None:
        # Nautilus: the stopped session moves aside, with its crash files and
        # its corpus, under the first free session number
        out = self.dir / "js-nautilus"
        for name in ("tool.log", "times.txt", "run.log", "times-1.txt"):
            write(out / name, name)
        write(out / "workdir" / "outputs" / "signaled" / "SIGSEGV_1", "crash")
        write(out / "workdir" / "outputs" / "queue" / "id:000000000,er:Normal", "q")
        self.run_functions(f'keep_session "{out}" nautilus')
        self.assertFalse((out / "workdir").exists())
        self.assertEqual((out / "workdir-2" / "outputs" / "signaled" / "SIGSEGV_1").read_text(), "crash")
        self.assertEqual((out / "workdir-2" / "outputs" / "queue" / "id:000000000,er:Normal").read_text(), "q")
        self.assertEqual(
            [(out / f"{n}-2.{e}").read_text() for n, e in (("tool", "log"), ("times", "txt"), ("run", "log"))],
            ["tool.log", "times.txt", "run.log"],
        )
        self.assertEqual((out / "times-1.txt").read_text(), "times-1.txt")
        # Fuzzilli: the storage stays. The programs of an import that a stop
        # cut (old_corpus, which Fuzzilli refuses) go back to the corpus.
        out = self.dir / "js-fuzzilli"
        write(out / "tool.log", "log")
        write(out / "storage" / "crashes" / "program_1.js", "crash")
        write(out / "storage" / "corpus" / "program_2.fzil", "p2")
        write(out / "storage" / "old_corpus" / "program_3.fzil", "p3")
        self.run_functions(f'keep_session "{out}" fuzzilli')
        self.assertEqual((out / "storage" / "crashes" / "program_1.js").read_text(), "crash")
        self.assertEqual(
            sorted(p.name for p in (out / "storage" / "corpus").iterdir()), ["program_2.fzil", "program_3.fzil"]
        )
        self.assertFalse((out / "storage" / "old_corpus").exists())
        self.assertEqual((out / "tool-1.log").read_text(), "log")

    def test_validity_check_runs_with_the_mutator_settings(self) -> None:
        lines = self.run_functions(
            "envs=(STAGE_WEIGHTS=adaptive TRIMMING_STEPS=3); "
            'with_settings sh -c \'echo "$STAGE_WEIGHTS $TRIMMING_STEPS" "$@"\' sh -n 1; '
            "envs=(); with_settings echo none"
        )
        self.assertEqual(lines, ["adaptive 3 -n 1", "none"])
        # settings.txt of the check names the settings for its README
        lines = self.run_functions(
            "envs=(STAGE_WEIGHTS=adaptive TRIMMING_STEPS=3); settings_lines; envs=(); settings_lines"
        )
        self.assertEqual(lines, ["env_STAGE_WEIGHTS: adaptive", "env_TRIMMING_STEPS: 3"])

    def test_ruby_g4_build(self) -> None:
        opt = self.dir / "opt"
        write(opt / "gm-ruby-g4" / "libgrammarmutator-ruby.so", "")
        lines = self.run_functions(
            'select_ruby_mutator g4; echo "$RUBY_GM $ruby_grammar"; validity_bench ruby ruby ruby; '
            "validity_bench js javascript js; validity_bench qjs javascript js"
        )
        self.assertEqual(
            lines,
            [
                f"{opt}/gm-ruby-g4 g4",
                f"{opt}/gm-ruby-g4/src/benchmark/benchmark-ruby",
                f"{opt}/gm-js/src/benchmark/benchmark-javascript",
                # The qjs target uses the JavaScript build
                f"{opt}/gm-js/src/benchmark/benchmark-javascript",
            ],
        )
        # The json grammar picks the json build, also if a g4 build exists
        lines = self.run_functions('select_ruby_mutator json; echo "$RUBY_GM $ruby_grammar"')
        self.assertEqual(lines, [f"{opt}/gm-ruby json"])
        # The image of a mutator commit without the Ruby .g4 grammar has no
        # g4 build
        (opt / "gm-ruby-g4" / "libgrammarmutator-ruby.so").unlink()
        lines = self.run_functions('select_ruby_mutator g4; echo "$RUBY_GM $ruby_grammar"; validity_bench ruby ruby')
        self.assertEqual(len(lines), 3, lines)
        self.assertIn("the mutator commit has no Ruby .g4 grammar", lines[0])
        self.assertEqual(lines[1:], [f"{opt}/gm-ruby json", f"{opt}/gm-ruby/src/benchmark/benchmark-ruby"])


# The AFL++ commit of the image of the fake docker (the default of
# campaign/Dockerfile)
AFL_COMMIT = "3385f711ee104ac58c416397901e81b6898860c8"
OLD_AFL_COMMIT = "2b0c164f7a3dc7d3c9d140ebad9051918bec06ef"


# A fake docker: it logs each call and gives the output that run-campaign.sh
# reads. "docker info" gives FAKE_DOCKER_INFO for each format.
FAKE_DOCKER = """#!/bin/sh
echo "$*" >> "$FAKE_DOCKER_LOG"
case "$1" in
  info) echo "$FAKE_DOCKER_INFO" ;;
  image) echo sha256:fake ;;
esac
# The AFL++ commit of the image: FAKE_AFL_COMMIT, or AFL_COMMIT
case "$*" in
  *" git -C /opt/aflplusplus rev-parse HEAD") echo "${FAKE_AFL_COMMIT:-@AFL_COMMIT@}" ;;
esac
exit 0
""".replace("@AFL_COMMIT@", AFL_COMMIT)


# A fake docker that also lists the files of the build context (the last
# argument of "docker build") in FAKE_CONTEXT_LIST
FAKE_DOCKER_BUILD = """#!/bin/sh
echo "$*" >> "$FAKE_DOCKER_LOG"
if [ "$1" = build ]; then
  for context; do :; done
  (cd "$context" && find . -print) > "$FAKE_CONTEXT_LIST"
  if [ -n "${FAKE_CONTEXT_COPY:-}" ]; then cp -R "$context/tools" "$FAKE_CONTEXT_COPY"; fi
fi
exit 0
"""


@unittest.skipUnless(sys.platform.startswith("linux"), "the fake docker runs on Linux")
class RunCampaignBuildTest(TempDirTest):
    """The image build of run-campaign.sh --build-only with a fake docker."""

    def build(self, *args: str) -> tuple:
        """Return the "docker build" call and the files of the context."""
        calls, files = self.builds(*args)
        self.assertEqual(len(calls), 1, calls)
        return calls[0], files

    def builds(self, *args: str) -> tuple:
        """Return all "docker build" calls and the files of the last context."""
        bin_dir = self.dir / "bin"
        write(bin_dir / "docker", FAKE_DOCKER_BUILD)
        (bin_dir / "docker").chmod(0o755)
        log = self.dir / "docker.log"
        log.write_text("")
        files = self.dir / "context.txt"
        env = dict(
            os.environ,
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            TMPDIR=str(self.dir),
            FAKE_DOCKER_LOG=str(log),
            FAKE_CONTEXT_LIST=str(files),
            FAKE_CONTEXT_COPY=str(self.dir / "context-tools"),
        )
        shutil.rmtree(self.dir / "context-tools", ignore_errors=True)
        result = subprocess.run(
            ["sh", str(CAMPAIGN_DIR / "run-campaign.sh"), "--build-only", *args],
            cwd=CAMPAIGN_DIR.parent,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = [line for line in log.read_text().splitlines() if line.startswith("build ")]
        return calls, {line[2:] for line in files.read_text().splitlines() if line != "."}

    def test_context_has_the_tools_of_the_working_tree(self) -> None:
        _, files = self.build()
        for path in [
            "mutator.tar",
            "tools/in-container.sh",
            "tools/platform.sh",
            "tools/seeds/hashes.txt",
            "tools/seeds/javascript.txt",
            "tools/seeds/ruby.txt",
            "tools/seeds/ruby-generated/0",
            "tools/python/tools/grammar_mutator/seeds/ruby.py",
            "tools/python/pyproject.toml",
            "tools/python/uv.lock",
            "tools/python/.python-version",
            "tools/python/tools/grammar_mutator/__init__.py",
            "tools/python/tools/grammar_mutator/campaign/collect.py",
            "tools/python/tools/grammar_mutator/campaign/harness_check.py",
            "tools/python/tools/grammar_mutator/seeds/shims.js",
            "tools/harness/jerry-status.c",
            "tools/harness/mruby-status.c",
            "tools/harness/harness-common.h",
            "tools/harness/qjs-status.c",
            "tools/harness/grammar_mutator_status.h",
            "tools/seeds/quickjs.txt",
            "tools/standard-texts/javascript.json",
            "tools/coverage-build/cov-clang",
            "tools/coverage-build/mruby.rb",
            "tools/coverage-build/proofs/jerryscript.txt",
            "tools/coverage-build/proofs/mruby.txt",
            "tools/coverage-build/proofs/quickjs.txt",
            "tools/coverage/cov-check",
            "tools/coverage/cov-traps",
            "tools/coverage/cov-trap.h",
            "tools/coverage/proofs/jerryscript.txt",
            "tools/coverage/proofs/mruby.txt",
            "tools/coverage/proofs/quickjs.txt",
        ]:
            with self.subTest(path=path):
                self.assertTrue(path in files, f"{path} is not in the build context")
        # No target has a hand-written exclude list
        self.assertEqual([f for f in files if f.startswith("tools/coverage-exclude")], [])
        self.assertEqual([f for f in files if "__pycache__" in f], [])

    def test_engine_layer_gets_only_the_lines_that_change_the_engine(self) -> None:
        # The engine builds of layer 8 copy tools/coverage-build/: the
        # compiler, the mruby config, and only the option and macro lines.
        # A change of a trap, of a reason, or of cov-check does not build the
        # engines again. The late layer reads the full proof files.
        self.build()
        tools = self.dir / "context-tools"
        # The QuickJS proof file has no option or macro line, so its engine
        # file is empty
        for target, changes in (("jerryscript", True), ("mruby", True), ("quickjs", False)):
            with self.subTest(target=target):
                full = (CAMPAIGN_DIR / "coverage" / "proofs" / f"{target}.txt").read_text(encoding="utf-8")
                engine = (tools / "coverage-build" / "proofs" / f"{target}.txt").read_text(encoding="utf-8")
                wanted = [line for line in full.splitlines() if line.startswith(("option ", "macro "))]
                self.assertEqual(bool(wanted), changes)
                self.assertEqual(engine.splitlines(), wanted)
                self.assertEqual((tools / "coverage" / "proofs" / f"{target}.txt").read_text(encoding="utf-8"), full)
        self.assertEqual(
            sorted(path.name for path in (tools / "coverage-build").iterdir()), ["cov-clang", "mruby.rb", "proofs"]
        )
        dockerfile = (CAMPAIGN_DIR / "Dockerfile").read_text(encoding="utf-8")
        copies = re.findall(r"^COPY (tools/\S*) ", dockerfile, re.M)
        self.assertEqual(copies, ["tools/coverage-build/", "tools/"])

    def test_jobs_reaches_the_build(self) -> None:
        call, _ = self.build("--jobs", "4")
        self.assertIn(" --build-arg MAKE_JOBS=4 ", call)
        call, _ = self.build()
        self.assertNotIn("--build-arg", call)

    def test_aflpp_commit_goes_to_the_image_build(self) -> None:
        sha = "0123456789abcdef0123456789abcdef01234567"
        call, _ = self.build("--aflpp-commit", sha)
        self.assertIn(f" --build-arg AFLPP_COMMIT={sha} ", call)
        # Without the option, the build uses the default of the Dockerfile
        call, _ = self.build()
        self.assertNotIn("AFLPP_COMMIT", call)
        for value in ("", "abc", sha[:-1], sha + "0", sha.upper(), f"{sha[:-1]}g", "HEAD"):
            with self.subTest(value=value):
                result = subprocess.run(
                    ["sh", str(CAMPAIGN_DIR / "run-campaign.sh"), "--aflpp-commit", value],
                    cwd=self.dir,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("--aflpp-commit", result.stderr)
                self.assertIn("40", result.stderr)

    def test_nautilus_and_fuzzilli_runs_build_the_image_of_the_other_fuzzers(self) -> None:
        short = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=CAMPAIGN_DIR.parent,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        for run in ("js-nautilus", "qjs-fuzzilli-seeded"):
            with self.subTest(run=run):
                calls, files = self.builds("--runs", run, "--jobs", "4")
                self.assertEqual(len(calls), 2, calls)
                words = calls[1].split()
                self.assertEqual(words[-1], "campaign/baselines")
                self.assertIn("--build-arg MAKE_JOBS=4", calls[1])
                self.assertIn(f"--build-arg BASE_IMAGE=grammar-mutator-campaign:{short}", calls[1])
                self.assertIn("-f campaign/baselines/Dockerfile", calls[1])
                self.assertIn(f"-t grammar-mutator-baselines:{short}", calls[1])
                for path in (
                    "fuzzilli/Package.resolved",
                    "fuzzilli-parser/package.json",
                    "fuzzilli-parser/package-lock.json",
                    "old-forkserver.sh",
                    "patches/qjs-reprl-new-context.patch",
                ):
                    self.assertIn(path, files)
        # AFL++ with a dictionary needs only the campaign image
        calls, _ = self.builds("--runs", "js-afl-dict,ruby-afl-dict")
        self.assertEqual(len(calls), 1, calls)

    def test_v8_fuzzilli_run_gives_the_image_of_the_other_fuzzers_the_v8_image(self) -> None:
        calls, files = self.builds("--runs", "v8-fuzzilli", "--v8-image", "grammar-mutator-v8:abc")
        self.assertEqual(len(calls), 2, calls)
        self.assertNotIn("V8_IMAGE", calls[0])
        self.assertIn("-f campaign/baselines/Dockerfile", calls[1])
        self.assertIn("--build-arg V8_IMAGE=grammar-mutator-v8:abc", calls[1])
        self.assertIn("no-v8/README.md", files)

    def test_baselines_image_takes_d8_of_fuzzilli_from_the_v8_image(self) -> None:
        dockerfile = (CAMPAIGN_DIR / "baselines" / "Dockerfile").read_text()
        self.assertIn("ARG V8_IMAGE=gm-no-v8", dockerfile)
        self.assertIn("COPY --from=v8bin /opt/v8/ /v8/", dockerfile)
        self.assertIn("/opt/fuzzilli-targets/v8/d8", dockerfile)
        # The checks of the other targets: the REPRL check and a short run
        self.assertIn("reprl check -- /opt/fuzzilli-targets/v8/d8 || exit 1;", dockerfile)
        self.assertIn("--profile=v8", dockerfile)
        self.assertTrue((CAMPAIGN_DIR / "baselines" / "no-v8" / "README.md").is_file())

    def test_triage_builds_the_triage_image_after_the_campaign_image(self) -> None:
        short = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=CAMPAIGN_DIR.parent,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        result = self.dir / "result"
        write_crash_archive(result / "js-status-1" / "crashes.tar.gz", {"id:000000,sig:11": b"x"})
        calls, files = self.builds("--triage", str(result), "--jobs", "4")
        self.assertEqual(len(calls), 2, calls)
        self.assertIn("-f campaign/Dockerfile", calls[0])
        words = calls[1].split()
        self.assertEqual(words[-1], "campaign/triage")
        self.assertIn("--build-arg MAKE_JOBS=4", calls[1])
        self.assertIn(f"--build-arg BASE_IMAGE=grammar-mutator-campaign:{short}", calls[1])
        self.assertIn("-f campaign/triage/Dockerfile", calls[1])
        self.assertIn(f"-t grammar-mutator-triage:{short}", calls[1])
        self.assertEqual(
            files,
            {
                "Dockerfile",
                "san-clang",
                "quickjs-asan-probe.c",
                "jerryscript-asan-probe.c",
                "jerryscript-pools-free.patch",
                "no-v8",
                "no-v8/README.md",
            },
        )

    def test_engine_build_builds_the_triage_image(self) -> None:
        short = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=CAMPAIGN_DIR.parent,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        for engine_build in ("upstream", "upstream-san"):
            with self.subTest(engine_build=engine_build):
                calls, _ = self.builds("--engine-build", engine_build, "--harness", "status", "--build-only")
                self.assertEqual(len(calls), 2, calls)
                self.assertIn("-f campaign/Dockerfile", calls[0])
                self.assertIn(f"--build-arg BASE_IMAGE=grammar-mutator-campaign:{short}", calls[1])
                self.assertIn(f"-t grammar-mutator-triage:{short}", calls[1])
        # The scoreboard runs build only the campaign image
        calls, _ = self.builds("--harness", "status", "--build-only")
        self.assertEqual(len(calls), 1, calls)
        # --v8-image gives the triage image the V8 builds
        calls, _ = self.builds(
            "--engine-build", "upstream", "--harness", "status", "--v8-image", "grammar-mutator-v8:abc", "--build-only"
        )
        self.assertIn("--build-arg V8_IMAGE=grammar-mutator-v8:abc", calls[1])
        self.assertNotIn("V8_IMAGE", calls[0])

    def test_triage_image_takes_the_v8_builds(self) -> None:
        dockerfile = (CAMPAIGN_DIR / "triage" / "Dockerfile").read_text()
        self.assertIn("ARG V8_IMAGE=gm-no-v8", dockerfile)
        self.assertIn("COPY --from=v8bin /opt/v8/ /opt/triage/v8bin/", dockerfile)
        for path in ("/opt/triage/bug/v8-upstream", "/opt/triage/bug/v8-upstream-san", "/opt/triage/v8-upstream"):
            self.assertIn(path, dockerfile)
        self.assertTrue((CAMPAIGN_DIR / "triage" / "no-v8" / "README.md").is_file())

    def test_bug_lane_layer_builds_the_harnesses_of_the_run_script(self) -> None:
        dockerfile = (CAMPAIGN_DIR / "triage" / "Dockerfile").read_text()
        script = (CAMPAIGN_DIR / "in-container.sh").read_text()
        for engine, harness in (("jerryscript", "jerry-status"), ("mruby", "mruby-status"), ("quickjs", "qjs-status")):
            with self.subTest(engine=engine):
                self.assertIn(f"$TRIAGE/bug/{engine}-$engine_build/{harness}", script)
                self.assertIn(f"out=/opt/triage/bug/{engine}-$kind", dockerfile)
                self.assertIn(f'-o "$out/{harness}"', dockerfile)
        # The build with the sanitizers is an AFL++ build with the flags of san-clang
        self.assertIn("SAN_CC=afl-clang-fast", dockerfile)
        self.assertIn("${SAN_CC:-clang-18}", (CAMPAIGN_DIR / "triage" / "san-clang").read_text())

    def test_each_triage_build_checks_its_engine_library(self) -> None:
        # The harness always holds the sanitizer runtime, so the check of a
        # build must also look at the engine library: an engine built with
        # another compiler has no references to the sanitizers.
        text = (CAMPAIGN_DIR / "triage" / "Dockerfile").read_text(encoding="utf-8")
        calls = re.findall(r"/opt/triage/bin/triage-check (\S+) (\S+)", text)
        # Three harnesses and three shells, and the harness of the 32-bit
        # JerryScript build (jerryscript-upstream32)
        self.assertEqual(len(calls), 7, calls)
        self.assertEqual(
            sorted(harness.strip('"').rsplit("/", 1)[-1] for _, harness in calls),
            ["jerry", "jerry-status", "jerry-status", "mruby", "mruby-status", "qjs", "qjs-status"],
        )
        for library, harness in calls:
            with self.subTest(harness=harness):
                self.assertTrue(library.strip('"').endswith('.a"') or library.strip('"').endswith(".a"), library)
        script = text[text.index("triage-check: check one triage build") :]
        self.assertIn("U __asan_report_load", script)
        self.assertIn("U __ubsan_handle_", script)

    def test_image_of_the_other_fuzzers_follows_only(self) -> None:
        # A start (or a resume) with --only builds the image of the other
        # fuzzers only if one of its runs is a Nautilus or Fuzzilli run
        for args, builds in (
            (["--runs", "js-status,js-nautilus", "--only", "js-status"], 1),
            (["--runs", "js-status,js-nautilus", "--only", "js-nautilus"], 2),
            (["--runs", "js-status,qjs-fuzzilli-seeded", "--repeat", "2", "--only", "js-status-1,js-status-2"], 1),
            (["--runs", "js-status,qjs-fuzzilli-seeded", "--repeat", "2", "--only", "qjs-fuzzilli-seeded-2"], 2),
        ):
            with self.subTest(args=args):
                calls, _ = self.builds(*args)
                self.assertEqual(len(calls), builds, calls)


# A fake docker that has each image except the images in FAKE_MISSING_IMAGES
FAKE_DOCKER_IMAGES = """#!/bin/sh
echo "$*" >> "$FAKE_DOCKER_LOG"
case "$1" in
  info) echo "$FAKE_DOCKER_INFO" ;;
  image)
    for name; do :; done
    case " ${FAKE_MISSING_IMAGES:-} " in
      *" $name "*) echo "Error: No such image: $name" >&2; exit 1 ;;
    esac
    echo sha256:fake ;;
esac
case "$*" in
  *" git -C /opt/aflplusplus rev-parse HEAD") echo "@AFL_COMMIT@" ;;
esac
exit 0
""".replace("@AFL_COMMIT@", AFL_COMMIT)


@unittest.skipUnless(shutil.which("git"), "needs git")
class V8BuildScriptTest(TempDirTest):
    """campaign/v8/build.sh in the work folder of an earlier build."""

    def git(self, *args: str, cwd: Path) -> str:
        command = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "init.defaultBranch=main"]
        return subprocess.run([*command, *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()

    def test_a_new_revision_checks_out_over_the_harness_target(self) -> None:
        # The V8 repository with two commits of BUILD.gn
        origin = self.dir / "origin"
        origin.mkdir()
        self.git("init", "-q", cwd=origin)
        (origin / "BUILD.gn").write_text("one\n")
        self.git("add", "BUILD.gn", cwd=origin)
        self.git("commit", "-q", "-m", "one", cwd=origin)
        old = self.git("rev-parse", "HEAD", cwd=origin)
        (origin / "BUILD.gn").write_text("two\n")
        self.git("commit", "-q", "-am", "two", cwd=origin)
        new = self.git("rev-parse", "HEAD", cwd=origin)
        # The work folder of a build of the old commit: the checkout has the
        # harness target at the end of BUILD.gn, and depot_tools is ready
        work = self.dir / "work"
        work.mkdir()
        self.git("clone", "-q", str(origin), "v8", cwd=work)
        self.git("checkout", "-q", "--detach", old, cwd=work / "v8")
        with open(work / "v8" / "BUILD.gn", "a") as handle:
            handle.write('v8_executable("gm_v8_status") {}\n')
        tools = work / "depot_tools"
        tools.mkdir()
        (tools / "python3_bin_reldir.txt").write_text("bin\n")
        gclient = tools / "gclient"
        gclient.write_text("#!/bin/sh\nexit 0\n")
        gclient.chmod(0o755)
        # The script stops later, at the compiler of V8, which the folder does
        # not have
        subprocess.run(
            ["bash", str(CAMPAIGN_DIR / "v8" / "build.sh"), str(work), str(self.dir), new],
            capture_output=True,
            check=False,
        )
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=work / "v8"), new)
        self.assertEqual((work / "v8" / "BUILD.gn").read_text(), "two\n")


@unittest.skipUnless(sys.platform.startswith("linux"), "the fake docker runs on Linux")
class RunCampaignNoBuildTest(TempDirTest):
    """run-campaign.sh --no-build with a fake docker."""

    def run_script(self, *args: str, missing: str = "") -> tuple:
        """Run run-campaign.sh with ARGS; the images in MISSING do not
        exist. Return the result and the docker calls."""
        bin_dir = self.dir / "bin"
        write(bin_dir / "docker", FAKE_DOCKER_IMAGES)
        (bin_dir / "docker").chmod(0o755)
        log = self.dir / "docker.log"
        log.write_text("")
        env = dict(
            os.environ,
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            TMPDIR=str(self.dir),
            FAKE_DOCKER_LOG=str(log),
            FAKE_DOCKER_INFO="[name=seccomp,profile=builtin]",
            FAKE_MISSING_IMAGES=missing,
        )
        result = subprocess.run(
            ["sh", str(CAMPAIGN_DIR / "run-campaign.sh"), *args],
            cwd=CAMPAIGN_DIR.parent,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        return result, log.read_text().splitlines()

    def short(self) -> str:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=CAMPAIGN_DIR.parent, capture_output=True, text=True, check=True
        ).stdout.strip()

    def test_no_build_uses_the_image_as_it_is(self) -> None:
        out = self.dir / "result"
        result, calls = self.run_script("--runs", "ruby-custom", "--seconds", "60", "--no-build", "--out", str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([c for c in calls if c.startswith("build ")], [])
        self.assertIn(f"image inspect grammar-mutator-campaign:{self.short()}", calls)
        self.assertIn(f"Use the image grammar-mutator-campaign:{self.short()} as it is (--no-build)", result.stdout)
        runs = [c for c in calls if "in-container.sh --result" in c]
        self.assertEqual(len(runs), 1, calls)
        self.assertIn(f" grammar-mutator-campaign:{self.short()} ", runs[0])
        # versions.txt names the image that the runs used
        self.assertIn("\nimage_id: sha256:fake\n", (out / "versions.txt").read_text())

    def test_no_build_stops_without_the_image(self) -> None:
        image = f"grammar-mutator-campaign:{self.short()}"
        result, calls = self.run_script(
            "--runs", "ruby-custom", "--no-build", "--out", str(self.dir / "result"), missing=image
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"--no-build: there is no image {image}; build it first (--build-only)", result.stderr)
        self.assertEqual([c for c in calls if c.startswith(("build ", "run "))], [])

    def test_no_build_needs_the_image_of_the_other_fuzzers(self) -> None:
        image = f"grammar-mutator-baselines:{self.short()}"
        result, calls = self.run_script(
            "--runs", "ruby-nautilus", "--no-build", "--out", str(self.dir / "result"), missing=image
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"--no-build: there is no image {image}", result.stderr)
        self.assertIn(f"image inspect grammar-mutator-campaign:{self.short()}", calls)
        self.assertEqual([c for c in calls if c.startswith(("build ", "run "))], [])

    def test_no_build_v8_fuzzilli_run_uses_the_d8_of_the_image(self) -> None:
        # The image of the other fuzzers already holds d8: no --v8-image
        image = f"grammar-mutator-baselines:{self.short()}"
        result, _ = self.run_script(
            "--runs", "v8-fuzzilli", "--no-build", "--out", str(self.dir / "result"), missing=image
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("needs --v8-image", result.stderr)
        self.assertIn(f"--no-build: there is no image {image}", result.stderr)

    def test_no_build_cannot_go_with_build_only(self) -> None:
        result, calls = self.run_script("--build-only", "--no-build")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--no-build cannot go with --build-only", result.stderr)
        self.assertEqual([c for c in calls if c.startswith("build ")], [])


class CampaignFilesTest(unittest.TestCase):
    """Checks that tie the files of the campaign together."""

    @staticmethod
    def tarball_pins(path: Path) -> dict:
        """Return the SHA-256 of each tarball URL of a Dockerfile."""
        text = path.read_text(encoding="utf-8")
        pins = {}
        for match in re.finditer(r"(https://\S+\.tar\.gz)\s.*?\b([0-9a-f]{64})\b", text, re.S):
            pins[match.group(1)] = match.group(2)
        return pins

    def test_coverage_build_of_jerryscript_uses_the_options_of_the_status_build(self) -> None:
        # The coverage build links the status harness, so it must build the
        # engine as the build of the status harness does. It can only add
        # compile flags (the proof options and the warnings of the blanked
        # macros), and the folder and job options.
        text = (CAMPAIGN_DIR / "Dockerfile").read_text(encoding="utf-8").replace("\\\n", " ")
        calls = [call.split("&&")[0].split() for call in text.split("tools/build.py")[1:]]
        status = [call for call in calls if "--builddir=build-status" in call]
        coverage = [call for call in calls if any(word.startswith("--builddir=/opt/coverage/") for word in call)]
        self.assertEqual((len(status), len(coverage)), (1, 1), calls)

        def options(call: list) -> set:
            return {word for word in call if word.startswith("--") and not word.startswith("--builddir=")}

        added = options(coverage[0]) - options(status[0])
        self.assertTrue(options(status[0]) <= options(coverage[0]), options(status[0]) - options(coverage[0]))
        self.assertEqual({word for word in added if not word.startswith("--compile-flag=")}, set(), added)

    def test_coverage_build_of_mruby_uses_the_default_config_of_the_status_build(self) -> None:
        # The status harness links the mruby of build_config/default.rb. The
        # coverage config loads that file, and then changes only the archive
        # form and the gems of the proof file, so the two cannot differ in
        # another setting.
        text = (CAMPAIGN_DIR / "coverage" / "mruby.rb").read_text(encoding="utf-8")
        code = [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]
        self.assertEqual(code[0], "load File.join(MRUBY_ROOT, 'build_config', 'default.rb')")
        self.assertEqual(set(re.findall(r"\bconf\.(\w+)", text)), {"archiver", "gems"})
        self.assertIn("conf.archiver.archive_options = 'rcsT %{outfile} %{objs}'", code)
        self.assertIn("ENV.fetch('COV_GEMS_OFF', '')", text)

    def test_baselines_image_fetches_the_targets_of_the_campaign_image(self) -> None:
        main = self.tarball_pins(CAMPAIGN_DIR / "Dockerfile")
        baselines = self.tarball_pins(CAMPAIGN_DIR / "baselines" / "Dockerfile")
        self.assertEqual(len(main), 3, main)
        self.assertEqual(baselines, main)

    def test_quickjs_fuzzilli_build_runs_each_script_in_a_new_context(self) -> None:
        # Our patch comes after the QuickJS patch of Fuzzilli and before the
        # build, and the REPRL check runs on both Fuzzilli builds
        text = (CAMPAIGN_DIR / "baselines" / "Dockerfile").read_text(encoding="utf-8")
        fuzzilli_patch = text.index("/opt/fuzzilli/Targets/QJS/Patches/*.patch")
        our_patch = text.index("patch -p1 < /opt/baselines/patches/qjs-reprl-new-context.patch")
        build = text.index("CC=clang-18 qjs")
        check = text.index("grammar_mutator.campaign.reprl check")
        self.assertLess(fuzzilli_patch, our_patch)
        self.assertLess(our_patch, build)
        self.assertLess(build, check)
        self.assertIn('"/opt/fuzzilli-targets/quickjs-2788d71e/qjs --reprl"', text)
        self.assertIn('"/opt/fuzzilli-targets/jerryscript-3.0.0/build/bin/jerry --reprl-fuzzilli"', text)
        patch = (CAMPAIGN_DIR / "baselines" / "patches" / "qjs-reprl-new-context.patch").read_text(encoding="utf-8")
        for line in ("+                ctx = JS_NewCustomContext(rt);", "+                JS_FreeContext(ctx);"):
            self.assertIn(line, patch)

    @unittest.skipUnless(sys.platform.startswith("linux"), "the fake uv runs on Linux")
    def test_failed_reprl_check_of_any_build_stops_the_image_build(self) -> None:
        # The check loop of the Dockerfile runs under sh. A failed check of
        # the first build must stop it, also when the last check passes.
        text = (CAMPAIGN_DIR / "baselines" / "Dockerfile").read_text(encoding="utf-8")
        start = text.index("for command in")
        end = text.index("done", text.index("grammar_mutator.campaign.reprl check")) + len("done")
        loop = text[start:end].replace("\\\n", " ")
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "uv"
            fake.write_text('#!/bin/sh\ncase "$*" in *jerry*) exit 1 ;; esac\nexit 0\n', encoding="utf-8")
            fake.chmod(0o755)
            env = dict(os.environ, PATH=f"{tmp}{os.pathsep}{os.environ['PATH']}")
            result = subprocess.run(["sh", "-c", loop], env=env, capture_output=True, text=True, check=False)
            self.assertNotEqual(result.returncode, 0, loop)
            fake.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            result = subprocess.run(["sh", "-c", loop], env=env, capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_nautilus_builds_on_the_ubuntu_image_of_the_campaign_image(self) -> None:
        # Nautilus links the Python library of the image of the runs
        main = re.findall(r"^FROM (ubuntu:\S+)", (CAMPAIGN_DIR / "Dockerfile").read_text(), re.M)
        baselines = re.findall(
            r"^FROM (\S+) AS nautilus$", (CAMPAIGN_DIR / "baselines" / "Dockerfile").read_text(), re.M
        )
        self.assertEqual(len(main), 1)
        self.assertEqual(baselines, main)

    def test_import_limit_covers_the_full_default_import(self) -> None:
        # A stopped parallel import keeps no program. So at the fewest CPUs
        # that check-cpus allows, the import limit must hold the upper
        # estimate of the full default import, with a margin of 25%.
        text = (CAMPAIGN_DIR / "in-container.sh").read_text(encoding="utf-8")
        limit = re.search(r"^IMPORT_LIMIT=(\d+)$", text, re.M)
        assert limit is not None
        self.assertGreaterEqual(int(limit.group(1)), 1.25 * baselines.DEFAULT_IMPORT_UPPER_HOURS * 3600)
        self.assertEqual(baselines.cpu_minimum("default", 0), baselines.DEFAULT_IMPORT_CPUS)

    def test_cpu_check_comes_before_the_first_work(self) -> None:
        # A campaign with too few CPUs for the seeded Fuzzilli runs stops
        # before it downloads, compiles, or imports anything
        text = (CAMPAIGN_DIR / "in-container.sh").read_text(encoding="utf-8")
        check = text.index("baselines check-cpus")
        for step in ("platform.sh", "make the JavaScript seeds", "baselines compile", 'fuzzilli_import "'):
            with self.subTest(step=step):
                self.assertLess(check, text.index(step))

    def test_run_orders_agree(self) -> None:
        text = (CAMPAIGN_DIR / "in-container.sh").read_text(encoding="utf-8")
        in_container = re.search(r'^RUN_ORDER="([^"]*)"', text, re.M)
        assert in_container is not None
        self.assertEqual(in_container.group(1).split(), list(report.RUN_ORDER))
        text = (CAMPAIGN_DIR / "run-campaign.sh").read_text(encoding="utf-8")
        loop = re.search(r"^for run in (js-custom .*?); do$", text, re.M | re.S)
        assert loop is not None
        self.assertEqual(loop.group(1).replace("\\", " ").split(), list(report.RUN_ORDER))


@unittest.skipUnless(
    sys.platform.startswith("linux") and os.getuid() != 0,
    "run-campaign.sh gives the files back only to a user other than root on Linux",
)
class RunCampaignOwnerTest(TempDirTest):
    """The step that gives the result files back to the user on a Linux host.

    The whole script runs with a fake docker. The result folder holds the
    files of a campaign and one other folder.
    """

    def chown_calls(self, security_options: str) -> list:
        bin_dir = self.dir / "bin"
        write(bin_dir / "docker", FAKE_DOCKER)
        (bin_dir / "docker").chmod(0o755)
        out = self.dir / "result"
        for name in ["README.md", "platform.txt", "ruby-custom/run.txt", "other/file.txt"]:
            write(out / name, "x\n")
        log = self.dir / "docker.log"
        env = dict(
            os.environ,
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            TMPDIR=str(self.dir),
            FAKE_DOCKER_LOG=str(log),
            FAKE_DOCKER_INFO=security_options,
        )
        result = subprocess.run(
            [
                "sh",
                str(CAMPAIGN_DIR / "run-campaign.sh"),
                "--runs",
                "ruby-custom",
                "--seconds",
                "60",
                "--out",
                str(out),
            ],
            cwd=CAMPAIGN_DIR.parent,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return [line.split() for line in log.read_text().splitlines() if " chown " in line]

    def test_only_the_campaign_files_change_owner(self) -> None:
        calls = self.chown_calls("[name=apparmor,profile=default name=seccomp,profile=builtin]")
        self.assertEqual(len(calls), 1, calls)
        words = calls[0]
        self.assertEqual(
            words[words.index("chown") :],
            [
                "chown",
                "-R",
                f"{os.getuid()}:{os.getgid()}",
                "/result/README.md",
                "/result/platform.txt",
                "/result/versions.txt",
                "/result/ruby-custom",
            ],
        )

    def test_rootless_docker_changes_no_owner(self) -> None:
        # Rootless Docker writes the files as the user. A chown in the
        # container would give them to a subordinate user ID.
        self.assertEqual(self.chown_calls("[name=seccomp,profile=builtin name=rootless]"), [])


@unittest.skipUnless(sys.platform.startswith("linux"), "the fake docker runs on Linux")
class RunCampaignEnvTest(TempDirTest):
    """run-campaign.sh --env with a fake docker."""

    def test_env_settings_reach_the_container(self) -> None:
        # The image holds the mutator commit in /opt/gm-js, so the weight file
        # of the JavaScript grammar has this path in the container
        path = "grammars/g4/javascript/alternative-weights.json"
        self.assertTrue((CAMPAIGN_DIR.parent / path).is_file())
        settings = [
            "PARSE_CACHE_STATES=5000",
            "OUTPUT_HASHES=0",
            "RULES_MUTATION_ONCE=0",
            "FUZZ_STEPS_MAX=700",
            "FUZZ_PICK_MS=100",
            "POOL_FIRST_PERCENT=50",
            "REGEN_SIZE_FACTOR=4",
            f"ALTERNATIVE_WEIGHTS=/opt/gm-js/{path}",
            # A path value and a word value
            "ALTERNATIVE_WEIGHTS=/opt/gm-js/grammars/g4/javascript/w-1.json",
            "STAGE_WEIGHTS=adaptive",
            "DONOR_DIR=/opt/gm-js/snippets/js",
            "TOKEN_MUTATION_STEPS=100",
            "TOKEN_DICT_PERCENT=50",
            "TOKEN_DICT=/result/names.json",
        ]
        for setting in settings:
            with self.subTest(case=setting):
                self.check_env_reaches_the_container(setting)

    def test_ruby_options_and_network_reach_the_container(self) -> None:
        # Each case runs the script again in a new folder
        with self.subTest(case="ruby seeds"):
            call, versions = self.run_campaign("--ruby-seeds", "generated")
            self.assertIn(" --ruby-seeds generated", call)
            self.assertIn("--runs ruby-custom --ref HEAD --ruby-seeds generated\n", versions)
        with self.subTest(case="ruby grammar"):
            call, versions = self.run_campaign("--ruby-grammar", "json")
            self.assertIn(" --ruby-grammar json", call)
            self.assertIn("--runs ruby-custom --ref HEAD --ruby-grammar json\n", versions)
        with self.subTest(case="allow network"):
            call, versions = self.run_campaign("--allow-network")
            self.assertIn(" --network default ", call)
            self.assertNotIn("--network none", call)
            self.assertIn("--runs ruby-custom --ref HEAD --allow-network\n", versions)

    def test_comparison_options_reach_the_container(self) -> None:
        sha = "3385f711ee104ac58c416397901e81b6898860c8"
        call, versions = self.run_campaign(
            "--harness", "status", "--afl-timeout", "200", "--mixed-dict", "--mixed-no-det", "--aflpp-commit", sha,
            runs="ruby-mixed",
        )  # fmt: skip
        self.assertIn(" --harness status --afl-timeout 200 --mixed-dict --mixed-no-det", call)
        self.assertNotIn("--afl-dict-no-det", call)
        self.assertIn(
            f"--runs ruby-mixed --ref HEAD --aflpp-commit {sha} --harness status --afl-timeout 200"
            " --mixed-dict --mixed-no-det\n",
            versions,
        )
        call, versions = self.run_campaign("--afl-dict-no-det", runs="ruby-afl-dict")
        self.assertIn(" --afl-dict-no-det", call)
        self.assertNotIn("--mixed-no-det", call)
        self.assertIn("--runs ruby-afl-dict --ref HEAD --afl-dict-no-det\n", versions)
        # The defaults reach the container, and the command has no option
        call, versions = self.run_campaign()
        self.assertIn(" --harness shell --afl-timeout 1000 ", call)
        self.assertNotIn("--mixed", call)
        for option in ("--aflpp-commit", "--harness", "--afl-timeout", "--mixed"):
            self.assertNotIn(option, versions)

    def test_seed_count_reaches_the_container(self) -> None:
        call, versions = self.run_campaign("--seed-count", "100")
        self.assertIn(" --seed-count 100 ", call)
        self.assertIn("--runs ruby-custom --ref HEAD --seed-count 100\n", versions)
        self.assertIn("seed_count: 100\n", versions)
        # Without the option, the runs get the full seed sets
        call, versions = self.run_campaign()
        self.assertNotIn("--seed-count", call)
        self.assertNotIn("--seed-count", versions)
        self.assertIn("seed_count: all\n", versions)

    def test_seed_max_bytes_reaches_the_container(self) -> None:
        call, versions = self.run_campaign("--seed-max-bytes", "100000")
        self.assertIn(" --seed-max-bytes 100000 ", call)
        self.assertIn("--runs ruby-custom --ref HEAD --seed-max-bytes 100000\n", versions)
        self.assertIn("seed_max_bytes: 100000\n", versions)
        # With the count too: both reach the container, and both are recorded
        call, versions = self.run_campaign("--seed-count", "100", "--seed-max-bytes", "5")
        self.assertIn(" --seed-count 100 --seed-max-bytes 5 ", call)
        self.assertIn("seed_count: 100\nseed_max_bytes: 5\n", versions)
        # Without the option, the runs get all seeds
        call, versions = self.run_campaign()
        self.assertNotIn("--seed-max-bytes", call)
        self.assertNotIn("--seed-max-bytes", versions)
        self.assertIn("seed_max_bytes: none\n", versions)

    def test_token_dict_option_gives_the_runs_their_files(self) -> None:
        call, versions = self.run_campaign("--token-dict")
        self.assertIn(" --token-dict ", call)
        self.assertIn("--runs ruby-custom --ref HEAD --token-dict\n", versions)
        self.assertIn("token_dict: yes\n", versions)
        # Without the option, the container gets nothing and the campaign
        # records that it used no dictionary
        call, versions = self.run_campaign()
        self.assertNotIn("--token-dict", call)
        self.assertNotIn("--token-dict", versions)
        self.assertIn("token_dict: no\n", versions)

    def test_engine_build_option_reaches_the_container(self) -> None:
        call, versions = self.run_campaign("--harness", "status", "--engine-build", "upstream-san", runs="qjs-status")
        self.assertIn(" --engine-build upstream-san", call)
        self.assertIn("grammar-mutator-triage:", call)
        self.assertIn("--runs qjs-status --ref HEAD --harness status --engine-build upstream-san\n", versions)
        # The default (campaign) is not in the call or the command
        call, versions = self.run_campaign("--harness", "status", runs="qjs-status")
        self.assertNotIn("--engine-build", call)
        self.assertIn("grammar-mutator-campaign:", call)
        self.assertNotIn("--engine-build", versions)

    def test_v8_flags_option_reaches_the_container(self) -> None:
        flags = "--turbolev,--max-inlined-bytecode-size=100"
        base = ["--harness", "status", "--engine-build", "upstream", "--v8-image", "grammar-mutator-v8:abc"]
        call, versions = self.run_campaign(*base, "--v8-flags", flags, runs="v8-status")
        self.assertIn(f" --v8-flags {flags}", call)
        self.assertIn(f"--engine-build upstream --v8-flags {flags} --v8-image grammar-mutator-v8:abc\n", versions)
        self.assertIn(f"v8_flags: {flags}\n", versions)
        call, versions = self.run_campaign(*base, runs="v8-status")
        self.assertNotIn("--v8-flags", call)
        self.assertIn("v8_flags: none\n", versions)

    def test_upstream_seed_sets_option_reaches_the_container(self) -> None:
        call, versions = self.run_campaign(
            "--harness", "status", "--engine-build", "upstream", "--upstream-seed-sets", runs="qjs-status"
        )
        self.assertIn(" --upstream-seed-sets", call)
        self.assertIn("--harness status --engine-build upstream --upstream-seed-sets\n", versions)
        call, versions = self.run_campaign("--harness", "status", "--engine-build", "upstream", runs="qjs-status")
        self.assertNotIn("--upstream-seed-sets", call)
        self.assertNotIn("--upstream-seed-sets", versions)

    def test_donor_snippets_option_reaches_the_container(self) -> None:
        call, versions = self.run_campaign("--donor-snippets")
        self.assertIn(" --donor-snippets ", call)
        self.assertIn("--runs ruby-custom --ref HEAD --donor-snippets\n", versions)
        self.assertIn("donor_snippets: yes\n", versions)
        # Without the option, the container gets nothing and the campaign
        # records that it used no donor snippets
        call, versions = self.run_campaign()
        self.assertNotIn("--donor-snippets", call)
        self.assertNotIn("--donor-snippets", versions)
        self.assertIn("donor_snippets: no\n", versions)

    def test_defaults_and_no_network(self) -> None:
        # The container gets the default seeds and grammar; the command stays
        # as before
        call, versions = self.run_campaign()
        self.assertIn(" --ruby-seeds mruby", call)
        self.assertNotIn("--ruby-seeds", versions)
        self.assertIn(" --ruby-grammar g4", call)
        self.assertNotIn("--ruby-grammar", versions)
        # A step before the runs downloads the test suites into the volume.
        # The container of the runs then gets no network.
        self.assertIn(" --network none ", call)
        downloads = [c for c in self.calls if "in-container.sh --fetch-only" in c]
        self.assertEqual(len(downloads), 1, self.calls)
        self.assertNotIn("--network", downloads[0])
        self.assertIn(" -v grammar-mutator-campaign:/work ", downloads[0])
        self.assertLess(self.calls.index(downloads[0]), self.calls.index(call))
        self.assertNotIn("--allow-network", versions)

    def run_campaign(self, *args: str, runs: str = "ruby-custom") -> tuple:
        """Run a campaign of the runs RUNS with a fake docker, in a new
        folder. Return the call of in-container.sh and versions.txt."""
        base = Path(tempfile.mkdtemp(dir=self.dir))
        bin_dir = base / "bin"
        write(bin_dir / "docker", FAKE_DOCKER)
        (bin_dir / "docker").chmod(0o755)
        out = base / "result"
        log = base / "docker.log"
        log.write_text("")
        env = dict(
            os.environ,
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            TMPDIR=str(base),
            FAKE_DOCKER_LOG=str(log),
            FAKE_DOCKER_INFO="[name=seccomp,profile=builtin]",
        )
        result = subprocess.run(
            ["sh", str(CAMPAIGN_DIR / "run-campaign.sh"), "--runs", runs, *args, "--out", str(out)],
            cwd=CAMPAIGN_DIR.parent,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.calls = log.read_text().splitlines()
        calls = [c for c in self.calls if "in-container.sh --result" in c]
        self.assertEqual(len(calls), 1, self.calls)
        return calls[0], (out / "versions.txt").read_text()

    def check_env_reaches_the_container(self, setting: str) -> None:
        name, value = setting.split("=", 1)
        base = Path(tempfile.mkdtemp(dir=self.dir))
        bin_dir = base / "bin"
        write(bin_dir / "docker", FAKE_DOCKER)
        (bin_dir / "docker").chmod(0o755)
        out = base / "result"
        log = base / "docker.log"
        env = dict(
            os.environ,
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            TMPDIR=str(base),
            FAKE_DOCKER_LOG=str(log),
            FAKE_DOCKER_INFO="[name=seccomp,profile=builtin]",
        )
        result = subprocess.run(
            [
                "sh",
                str(CAMPAIGN_DIR / "run-campaign.sh"),
                "--runs",
                "ruby-custom",
                "--seconds",
                "60",
                "--env",
                setting,
                "--out",
                str(out),
            ],
            cwd=CAMPAIGN_DIR.parent,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = [c for c in log.read_text().splitlines() if "in-container.sh --result" in c]
        self.assertEqual(len(calls), 1, calls)
        self.assertIn(f" --env {setting}", calls[0])
        self.assertIn(f"env_{name}: {value}\n", (out / "versions.txt").read_text())


@unittest.skipUnless(
    sys.platform.startswith("linux") and os.getuid() != 0,
    "run-campaign.sh gives the files back only to a user other than root on Linux",
)
class RunCampaignValidityTest(TempDirTest):
    """run-campaign.sh --validity with a fake docker."""

    def test_validity_run(self) -> None:
        bin_dir = self.dir / "bin"
        write(bin_dir / "docker", FAKE_DOCKER)
        (bin_dir / "docker").chmod(0o755)
        out = self.dir / "check"
        for name in [
            "README.md",
            "platform.txt",
            "settings.txt",
            "results-extra.tsv",
            "results-js.tsv",
            "results-ruby.tsv",
        ]:
            write(out / name, "x\n")
        log = self.dir / "docker.log"
        env = dict(
            os.environ,
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            TMPDIR=str(self.dir),
            FAKE_DOCKER_LOG=str(log),
            FAKE_DOCKER_INFO="[name=seccomp,profile=builtin]",
        )
        result = subprocess.run(
            ["sh", str(CAMPAIGN_DIR / "run-campaign.sh"), "--validity", "--out", str(out)],
            cwd=CAMPAIGN_DIR.parent,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = log.read_text().splitlines()
        self.assertTrue(
            any("in-container.sh --result /results/check --validity" in c for c in calls),
            calls,
        )
        chowns = [c.split() for c in calls if " chown " in c]
        self.assertEqual(len(chowns), 1, chowns)
        words = chowns[0]
        self.assertEqual(
            words[words.index("chown") :],
            [
                "chown",
                "-R",
                f"{os.getuid()}:{os.getgid()}",
                "/result/README.md",
                "/result/platform.txt",
                "/result/versions.txt",
                "/result/settings.txt",
                "/result/results-extra.tsv",
                "/result/results-js.tsv",
                "/result/results-ruby.tsv",
            ],
        )
        versions = (out / "versions.txt").read_text()
        self.assertIn("run_mode: validity\n", versions)
        command = [line for line in versions.splitlines() if line.startswith("command: ")]
        self.assertEqual(len(command), 1)
        self.assertTrue(command[0].endswith("--validity --ref HEAD"), command)
        self.assertTrue(out.is_dir())

    def validity_run(self, *args: str) -> tuple:
        """Run --validity with ARGS in a new folder. Return the call of
        in-container.sh and versions.txt."""
        base = Path(tempfile.mkdtemp(dir=self.dir))
        bin_dir = base / "bin"
        write(bin_dir / "docker", FAKE_DOCKER)
        (bin_dir / "docker").chmod(0o755)
        out = base / "check"
        log = base / "docker.log"
        env = dict(
            os.environ,
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            TMPDIR=str(base),
            FAKE_DOCKER_LOG=str(log),
            FAKE_DOCKER_INFO="[name=seccomp,profile=builtin]",
        )
        result = subprocess.run(
            ["sh", str(CAMPAIGN_DIR / "run-campaign.sh"), "--validity", *args, "--out", str(out)],
            cwd=CAMPAIGN_DIR.parent,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = [c for c in log.read_text().splitlines() if "in-container.sh --result" in c]
        self.assertEqual(len(calls), 1, calls)
        self.assertIn(" --network none ", calls[0])
        return calls[0], (out / "versions.txt").read_text()

    def test_validity_with_generated_ruby_seeds(self) -> None:
        call, versions = self.validity_run("--ruby-seeds", "generated")
        self.assertTrue(
            call.endswith(
                "in-container.sh --result /results/check --validity --afl-timeout 1000"
                " --ruby-seeds generated --ruby-grammar g4"
            ),
            call,
        )
        self.assertIn("command: campaign/run-campaign.sh --validity --ref HEAD --ruby-seeds generated\n", versions)

    def test_validity_takes_settings_targets_and_time_limit(self) -> None:
        call, versions = self.validity_run(
            "--env", "STAGE_WEIGHTS=adaptive", "--afl-timeout", "200", "--validity-targets", "js,ruby"
        )
        self.assertTrue(
            call.endswith(
                "in-container.sh --result /results/check --validity --afl-timeout 200"
                " --env STAGE_WEIGHTS=adaptive --validity-targets js,ruby --ruby-seeds mruby --ruby-grammar g4"
            ),
            call,
        )
        self.assertIn(
            "command: campaign/run-campaign.sh --validity --ref HEAD --env STAGE_WEIGHTS=adaptive"
            " --afl-timeout 200 --validity-targets js,ruby\n",
            versions,
        )
        self.assertIn("env_STAGE_WEIGHTS: adaptive\n", versions)

    def default_folder_run(self, result_file: str) -> tuple:
        """Run --validity with the default folder. The fake docker writes
        RESULT_FILE (if not empty) into the result folder. Return the exit
        code and whether the folder is still there."""
        bin_dir = self.dir / "bin"
        write(bin_dir / "docker", FAKE_DOCKER_RESULT)
        (bin_dir / "docker").chmod(0o755)
        env = dict(
            os.environ,
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            TMPDIR=str(self.dir),
            FAKE_DOCKER_LOG=str(self.dir / "docker.log"),
            FAKE_DOCKER_INFO="[name=seccomp,profile=builtin]",
            FAKE_RESULT_FILE=result_file,
        )
        result = subprocess.run(
            ["sh", str(CAMPAIGN_DIR / "run-campaign.sh"), "--validity"],
            cwd=CAMPAIGN_DIR.parent,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        prefix = "[*] Run the validity check; the result goes to "
        lines = [line for line in result.stdout.splitlines() if line.startswith(prefix)]
        self.assertEqual(len(lines), 1, result.stdout + result.stderr)
        folder = Path(lines[0][len(prefix) :])
        kept = folder.exists()
        if kept and folder.parent.name == "validity" and folder.name.startswith("20"):
            shutil.rmtree(folder)
        return result.returncode, kept

    def test_default_folder_needs_settings(self) -> None:
        # A check that stopped before its end leaves no folder, also if it
        # wrote one results file
        self.assertEqual(self.default_folder_run(""), (0, False))
        self.assertEqual(self.default_folder_run("results-js.tsv"), (0, False))
        self.assertEqual(self.default_folder_run("settings.txt"), (0, True))


@unittest.skipUnless(
    sys.platform.startswith("linux") and os.getuid() != 0,
    "run-campaign.sh gives the files back only to a user other than root on Linux",
)
class RunCampaignRepeatTest(TempDirTest):
    """run-campaign.sh --repeat and --cpuset-cpus with a fake docker."""

    def run_campaign(self, *args: str) -> tuple:
        """Run the script; return the docker calls and versions.txt."""
        bin_dir = self.dir / "bin"
        write(bin_dir / "docker", FAKE_DOCKER)
        (bin_dir / "docker").chmod(0o755)
        out = self.dir / "result"
        for name in ["README.md", "js-status-1/run.txt", "ruby-status-2/run.txt", "js-status/run.txt"]:
            write(out / name, "x\n")
        log = self.dir / "docker.log"
        env = dict(
            os.environ,
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            TMPDIR=str(self.dir),
            FAKE_DOCKER_LOG=str(log),
            FAKE_DOCKER_INFO="[name=seccomp,profile=builtin]",
        )
        result = subprocess.run(
            ["sh", str(CAMPAIGN_DIR / "run-campaign.sh"), "--seconds", "60", "--out", str(out), *args],
            cwd=CAMPAIGN_DIR.parent,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return log.read_text().splitlines(), (out / "versions.txt").read_text()

    def test_repeats_reach_the_container(self) -> None:
        calls, versions = self.run_campaign(
            "--runs", "ruby-status,js-status", "--repeat", "2", "--parallel", "0,1,2,3", "--cpuset-cpus", "0-3"
        )
        runs = [c for c in calls if "in-container.sh --result" in c]
        self.assertEqual(len(runs), 1, runs)
        self.assertIn(" --runs ruby-status,js-status ", runs[0])
        self.assertIn(" --repeat 2 ", runs[0])
        # The CPUs go to the repeats in the run order
        self.assertIn(" --parallel js-status-1@0,js-status-2@1,ruby-status-1@2,ruby-status-2@3", runs[0])
        self.assertTrue(runs[0].startswith("run --rm --init --network none --cpuset-cpus 0-3 "), runs[0])
        # The container of the download gets the same CPUs
        downloads = [c for c in calls if "in-container.sh --fetch-only" in c]
        self.assertEqual(len(downloads), 1, calls)
        self.assertTrue(downloads[0].startswith("run --rm --init --cpuset-cpus 0-3 "), downloads[0])
        command = [line for line in versions.splitlines() if line.startswith("command: ")]
        self.assertEqual(len(command), 1)
        self.assertIn(" --repeat 2", command[0])
        self.assertIn(" --cpuset-cpus 0-3", command[0])
        # The result folders of the repeats change owner; js-status is not
        # a folder of this campaign
        chowns = [c.split() for c in calls if " chown " in c]
        self.assertEqual(len(chowns), 1, chowns)
        self.assertEqual(
            chowns[0][chowns[0].index("chown") + 3 :],
            ["/result/README.md", "/result/versions.txt", "/result/js-status-1", "/result/ruby-status-2"],
        )

    def test_allow_network_with_repeats_and_a_cpu_list(self) -> None:
        calls, versions = self.run_campaign(
            "--runs", "js-status", "--repeat", "2", "--parallel", "0,1", "--cpuset-cpus", "0-1", "--allow-network"
        )
        runs = [c for c in calls if "in-container.sh --result" in c]
        self.assertEqual(len(runs), 1, runs)
        self.assertTrue(runs[0].startswith("run --rm --init --network default --cpuset-cpus 0-1 "), runs[0])
        self.assertIn(" --parallel js-status-1@0,js-status-2@1", runs[0])
        # The download always has the network
        downloads = [c for c in calls if "in-container.sh --fetch-only" in c]
        self.assertEqual(len(downloads), 1, calls)
        self.assertNotIn("--network", downloads[0])
        command = [line for line in versions.splitlines() if line.startswith("command: ")]
        self.assertEqual(len(command), 1)
        self.assertIn(" --repeat 2", command[0])
        self.assertIn(" --allow-network", command[0])

    def test_v8_image_is_in_the_recorded_command(self) -> None:
        # A resume compares it with the --v8-image of the stopped campaign
        _, versions = self.run_campaign(
            "--runs", "v8-status", "--harness", "status", "--engine-build", "upstream",
            "--v8-image", "grammar-mutator-v8:abc",
        )  # fmt: skip
        command = [line for line in versions.splitlines() if line.startswith("command: ")]
        self.assertEqual(len(command), 1)
        self.assertIn(" --v8-image grammar-mutator-v8:abc", command[0])

    def test_only_reaches_the_container(self) -> None:
        calls, versions = self.run_campaign(
            "--runs", "ruby-status,js-status", "--repeat", "2", "--only", "ruby-status-1,js-status-1",
            "--parallel", "6,7",
        )  # fmt: skip
        runs = [c for c in calls if "in-container.sh --result" in c]
        self.assertEqual(len(runs), 1, runs)
        self.assertIn(" --only ruby-status-1,js-status-1 ", runs[0])
        # The CPUs go to the runs of --only in the run order
        self.assertIn(" --parallel js-status-1@6,ruby-status-1@7", runs[0])
        command = [line for line in versions.splitlines() if line.startswith("command: ")]
        self.assertIn(" --only ruby-status-1,js-status-1", command[0])
        # Only the folders of these runs change owner: the folder
        # ruby-status-2 is not a run of --only
        chowns = [c.split() for c in calls if " chown " in c]
        self.assertEqual(
            chowns[0][chowns[0].index("chown") + 3 :],
            ["/result/README.md", "/result/versions.txt", "/result/js-status-1"],
        )

    def stopped_versions(self, **changes: str) -> str:
        """The versions.txt of a stopped campaign of HEAD with js-status."""
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=CAMPAIGN_DIR.parent, capture_output=True, text=True, check=True
        ).stdout.strip()
        values = {
            "mutator_commit": head,
            "afl_commit": AFL_COMMIT,
            "command": "campaign/run-campaign.sh --seconds 60 --runs js-status --ref HEAD",
            "work_folder": "runs/20261207T000000Z",
        }
        values.update(changes)
        return "".join(f"{key}: {value}\n" for key, value in values.items())

    def resume_result(self, versions: str, *args: str, afl_commit: str = AFL_COMMIT) -> subprocess.CompletedProcess:
        bin_dir = self.dir / "bin"
        write(bin_dir / "docker", FAKE_DOCKER)
        (bin_dir / "docker").chmod(0o755)
        out = self.dir / "stopped"
        write(out / "versions.txt", versions)
        env = dict(
            os.environ,
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            TMPDIR=str(self.dir),
            FAKE_DOCKER_LOG=str(self.dir / "docker.log"),
            FAKE_DOCKER_INFO="[name=seccomp,profile=builtin]",
            FAKE_AFL_COMMIT=afl_commit,
        )
        return subprocess.run(
            ["sh", str(CAMPAIGN_DIR / "run-campaign.sh"), "--out", str(out), "--resume", *args],
            cwd=CAMPAIGN_DIR.parent,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )

    def test_resume_refuses_other_options_than_the_stopped_campaign(self) -> None:
        same = ["--seconds", "60", "--runs", "js-status"]
        cases = [
            (self.stopped_versions(mutator_commit="0" * 40), same, f"give --ref {'0' * 40}"),
            (self.stopped_versions(), ["--seconds", "120", "--runs", "js-status"], "--seconds 120 is not the time"),
            (self.stopped_versions(), ["--seconds", "60", "--runs", "ruby-status"], "--runs ruby-status is not"),
            (self.stopped_versions(), [*same, "--repeat", "2"], "--repeat 2 is not"),
            (self.stopped_versions(), [*same, "--env", "TRIMMING_STEPS=10"], "the mutator settings (--env)"),
            (self.stopped_versions(env_TRIMMING_STEPS="10"), same, "the mutator settings (--env)"),
            (self.stopped_versions(env_TRIMMING_STEPS="10"), [*same, "--env", "TRIMMING_STEPS=20"], "(--env)"),
            # The work folder of the stopped campaign is in its volume
            (
                self.stopped_versions(command="campaign/run-campaign.sh --seconds 60 --runs js-status --volume gm-a"),
                same,
                "--resume: --volume grammar-mutator-campaign is not the volume of the stopped campaign (gm-a)",
            ),
            (self.stopped_versions(), [*same, "--volume", "gm-b"], "--volume gm-b is not the volume"),
        ]
        # The seeds, the Ruby grammar, and the seed import of the stopped
        # campaign, from its command (the defaults when it has no option)
        command = "campaign/run-campaign.sh --seconds 60 --runs js-status --ref HEAD"
        for option, default, other in (
            ("--ruby-grammar", "g4", "json"),
            ("--ruby-seeds", "mruby", "generated"),
            ("--fuzzilli-import-mode", "default", "full"),
            ("--fuzzilli-seed-sample", "0", "50"),
            ("--fuzzilli-max-instructions", "10000", "0"),
        ):
            message = f"--resume: {option} {other} is not the value of the stopped campaign ({default})"
            cases.append((self.stopped_versions(), [*same, option, other], message))
            message = f"--resume: {option} {default} is not the value of the stopped campaign ({other})"
            cases.append((self.stopped_versions(command=f"{command} {option} {other}"), same, message))
        for versions, args, message in cases:
            with self.subTest(args=args, message=message):
                result = self.resume_result(versions, *args)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(message, result.stderr)
                self.assertNotIn(
                    " in-container.sh ",
                    (self.dir / "docker.log").read_text() if (self.dir / "docker.log").exists() else "",
                )
        # The same options go on
        versions = self.stopped_versions(env_TRIMMING_STEPS="10", env_STAGE_WEIGHTS="adaptive")
        args = [*same, "--env", "STAGE_WEIGHTS=adaptive", "--env", "TRIMMING_STEPS=10"]
        result = self.resume_result(versions, *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        versions = self.stopped_versions(command="campaign/run-campaign.sh --seconds 60 --runs js-status --volume gm-a")
        result = self.resume_result(versions, *same, "--volume", "gm-a")
        self.assertEqual(result.returncode, 0, result.stderr)
        options = ["--ruby-grammar", "json", "--ruby-seeds", "generated", "--fuzzilli-import-mode", "full"]
        options += ["--fuzzilli-seed-sample", "50", "--fuzzilli-max-instructions", "0"]
        versions = self.stopped_versions(
            command=" ".join(["campaign/run-campaign.sh", *same, "--ref", "HEAD", *options])
        )
        result = self.resume_result(versions, *same, *options)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_resume_with_another_harness_stops(self) -> None:
        same = ["--seconds", "60", "--runs", "js-status,js-mixed,js-afl-dict"]
        command = "campaign/run-campaign.sh --seconds 60 --runs js-status,js-mixed,js-afl-dict --ref HEAD"
        other = "is not the value of the stopped campaign"
        # The seed sets of the upstream builds need a qjs or v8 run
        qjs_same = ["--seconds", "60", "--runs", "qjs-status", "--harness", "status", "--engine-build", "upstream"]
        qjs_command = "campaign/run-campaign.sh --seconds 60 --runs qjs-status --ref HEAD"
        qjs_command += " --harness status --engine-build upstream"
        cases = [
            (command, [*same, "--harness", "status"], f"--resume: --harness status {other} (shell)"),
            (f"{command} --harness status", same, f"--resume: --harness shell {other} (status)"),
            (command, [*same, "--afl-timeout", "200"], f"--resume: --afl-timeout 200 {other} (1000)"),
            (f"{command} --afl-timeout 200", same, f"--resume: --afl-timeout 1000 {other} (200)"),
            (command, [*same, "--mixed-dict"], "--resume: --mixed-dict is not an option of the stopped campaign"),
            (f"{command} --mixed-no-det", same, "--resume: the stopped campaign has --mixed-no-det"),
            (command, [*same, "--afl-dict-no-det"], "--resume: --afl-dict-no-det is not an option of the stopped"),
            (f"{command} --afl-dict-no-det", same, "--resume: the stopped campaign has --afl-dict-no-det"),
            (
                qjs_command,
                [*qjs_same, "--upstream-seed-sets"],
                "--resume: --upstream-seed-sets is not an option of the stopped campaign",
            ),
            (
                f"{qjs_command} --upstream-seed-sets",
                qjs_same,
                "--resume: the stopped campaign has --upstream-seed-sets",
            ),
        ]
        for old, args, message in cases:
            with self.subTest(old=old, args=args):
                result = self.resume_result(self.stopped_versions(command=old), *args)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(message, result.stderr)
        options = ["--harness", "status", "--afl-timeout", "200", "--mixed-dict", "--mixed-no-det", "--afl-dict-no-det"]
        result = self.resume_result(self.stopped_versions(command=" ".join([command, *options])), *same, *options)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_resume_with_other_v8_flags_stops(self) -> None:
        same = ["--seconds", "60", "--runs", "v8-status", "--harness", "status", "--engine-build", "upstream"]
        same += ["--v8-image", "grammar-mutator-v8:abc"]
        command = " ".join(["campaign/run-campaign.sh", "--seconds", "60", "--runs", "v8-status", "--ref", "HEAD"])
        command += " --harness status --engine-build upstream --v8-image grammar-mutator-v8:abc"
        other = "is not the value of the stopped campaign"
        new_image = [*same[: same.index("--v8-image") + 1], "grammar-mutator-v8:new"]
        cases = [
            (command, [*same, "--v8-flags", "--turbolev"], f"--resume: --v8-flags --turbolev {other} (none)"),
            (f"{command} --v8-flags --turbolev", same, f"--resume: --v8-flags none {other} (--turbolev)"),
            # Another V8 image is another V8 (the builds of the bug lane, d8 of Fuzzilli)
            (command, new_image, f"--resume: --v8-image grammar-mutator-v8:new {other} (grammar-mutator-v8:abc)"),
        ]
        for old, args, message in cases:
            with self.subTest(old=old, args=args):
                result = self.resume_result(self.stopped_versions(command=old), *args)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(message, result.stderr)
        old = f"{command} --v8-flags --turbolev"
        result = self.resume_result(self.stopped_versions(command=old), *same, "--v8-flags", "--turbolev")
        self.assertEqual(result.returncode, 0, result.stderr)
        # An older campaign did not record --v8-image: its resume goes on
        unrecorded = command.replace(" --v8-image grammar-mutator-v8:abc", "")
        result = self.resume_result(self.stopped_versions(command=unrecorded), *same)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_resume_follows_the_run_kind_rule_of_the_first_start(self) -> None:
        # The same options and runs as the stopped campaign, but no run of
        # the kind that the option needs: the resume stops
        for option, message in (
            ("--mixed-no-det", "--mixed-no-det needs a mixed run"),
            ("--afl-dict-no-det", "--afl-dict-no-det needs an AFL++ run with a dictionary"),
        ):
            with self.subTest(option=option):
                command = f"campaign/run-campaign.sh --seconds 60 --runs js-status --ref HEAD {option}"
                result = self.resume_result(
                    self.stopped_versions(command=command), "--seconds", "60", "--runs", "js-status", option
                )
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(message, result.stderr)

    def test_resume_compares_the_afl_commit_of_the_image(self) -> None:
        same = ["--seconds", "60", "--runs", "js-status"]
        # The stopped campaign used an older default commit, and the new
        # image has the new default: one campaign must not run two AFL++
        # commits
        result = self.resume_result(self.stopped_versions(afl_commit=OLD_AFL_COMMIT), *same)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(
            f"--resume: the image has the AFL++ commit {AFL_COMMIT}, not the commit of the stopped campaign"
            f" ({OLD_AFL_COMMIT}); give --aflpp-commit {OLD_AFL_COMMIT}",
            result.stderr,
        )
        self.assertNotIn(" in-container.sh ", (self.dir / "docker.log").read_text())
        # The option names the commit of the stopped campaign, which is the
        # default: the resume goes on
        result = self.resume_result(self.stopped_versions(), *same, "--aflpp-commit", AFL_COMMIT)
        self.assertEqual(result.returncode, 0, result.stderr)
        # The image of --aflpp-commit has the old commit: the resume goes on
        result = self.resume_result(
            self.stopped_versions(afl_commit=OLD_AFL_COMMIT),
            *same,
            "--aflpp-commit",
            OLD_AFL_COMMIT,
            afl_commit=OLD_AFL_COMMIT,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        # A versions.txt without the line cannot show the commit
        versions = "".join(line + "\n" for line in self.stopped_versions().splitlines() if "afl_commit" not in line)
        result = self.resume_result(versions, *same)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("--resume: versions.txt has no afl_commit line", result.stderr)

    def test_resume_takes_the_seed_count_of_the_stopped_campaign(self) -> None:
        same = ["--seconds", "60", "--runs", "js-status"]

        def container_call() -> str:
            calls = [c for c in (self.dir / "docker.log").read_text().splitlines() if "in-container.sh --result" in c]
            return calls[-1]

        # The value comes from versions.txt, also without the option
        for args in (same, [*same, "--seed-count", "100"]):
            with self.subTest(args=args):
                result = self.resume_result(self.stopped_versions(seed_count="100"), *args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(" --seed-count 100 ", container_call())
        result = self.resume_result(self.stopped_versions(seed_count="all"), *same)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("--seed-count", container_call())
        # A campaign older than the option used the full seed sets
        cases = [
            (self.stopped_versions(seed_count="100"), "250", "(100)"),
            (self.stopped_versions(seed_count="all"), "100", "(all)"),
            (self.stopped_versions(), "100", "(all)"),
        ]
        for versions, count, old in cases:
            with self.subTest(versions=versions, count=count):
                (self.dir / "docker.log").unlink(missing_ok=True)
                result = self.resume_result(versions, *same, "--seed-count", count)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(
                    f"--resume: --seed-count {count} is not the seed count of the stopped campaign {old}", result.stderr
                )
                log = self.dir / "docker.log"
                self.assertNotIn(" in-container.sh ", log.read_text() if log.exists() else "")

    def test_resume_takes_the_seed_max_bytes_of_the_stopped_campaign(self) -> None:
        same = ["--seconds", "60", "--runs", "js-status"]

        def container_call() -> str:
            calls = [c for c in (self.dir / "docker.log").read_text().splitlines() if "in-container.sh --result" in c]
            return calls[-1]

        # The value comes from versions.txt, also without the option
        for args in (same, [*same, "--seed-max-bytes", "5000"]):
            with self.subTest(args=args):
                result = self.resume_result(self.stopped_versions(seed_max_bytes="5000"), *args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(" --seed-max-bytes 5000 ", container_call())
        result = self.resume_result(self.stopped_versions(seed_max_bytes="none"), *same)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("--seed-max-bytes", container_call())
        # A campaign older than the option used no limit
        cases = [
            (self.stopped_versions(seed_max_bytes="5000"), "250", "(5000)"),
            (self.stopped_versions(seed_max_bytes="none"), "100", "(none)"),
            (self.stopped_versions(), "100", "(none)"),
        ]
        for versions, limit, old in cases:
            with self.subTest(versions=versions, limit=limit):
                (self.dir / "docker.log").unlink(missing_ok=True)
                result = self.resume_result(versions, *same, "--seed-max-bytes", limit)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(
                    f"--resume: --seed-max-bytes {limit} is not the seed size limit of the stopped campaign {old}",
                    result.stderr,
                )
                log = self.dir / "docker.log"
                self.assertNotIn(" in-container.sh ", log.read_text() if log.exists() else "")
        result = self.resume_result(self.stopped_versions(seed_max_bytes="5x"), *same)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("is not a whole number or none (5x)", result.stderr)

    def test_resume_keeps_the_token_dict_choice(self) -> None:
        same = ["--seconds", "60", "--runs", "js-status"]

        def container_call() -> str:
            calls = [c for c in (self.dir / "docker.log").read_text().splitlines() if "in-container.sh --result" in c]
            return calls[-1]

        # The value comes from versions.txt, also without the option
        for args in (same, [*same, "--token-dict"]):
            with self.subTest(args=args):
                result = self.resume_result(self.stopped_versions(token_dict="yes"), *args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(" --token-dict ", container_call())
        # A campaign without the dictionary, or older than the option, gets
        # none, and the option cannot add one
        for versions in (self.stopped_versions(token_dict="no"), self.stopped_versions()):
            result = self.resume_result(versions, *same)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("--token-dict", container_call())
            (self.dir / "docker.log").unlink()
            result = self.resume_result(versions, *same, "--token-dict")
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("--resume: --token-dict is not an option of the stopped campaign", result.stderr)
            self.assertFalse((self.dir / "docker.log").exists())
        result = self.resume_result(self.stopped_versions(token_dict="maybe"), *same)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("the token_dict line of", result.stderr)

    def test_resume_keeps_the_donor_snippets_choice(self) -> None:
        same = ["--seconds", "60", "--runs", "js-status"]

        def container_call() -> str:
            calls = [c for c in (self.dir / "docker.log").read_text().splitlines() if "in-container.sh --result" in c]
            return calls[-1]

        # The value comes from versions.txt, also without the option
        for args in (same, [*same, "--donor-snippets"]):
            with self.subTest(args=args):
                result = self.resume_result(self.stopped_versions(donor_snippets="yes"), *args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(" --donor-snippets ", container_call())
        # A campaign without the snippets, or older than the option, gets
        # none, and the option cannot add them
        for versions in (self.stopped_versions(donor_snippets="no"), self.stopped_versions()):
            result = self.resume_result(versions, *same)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("--donor-snippets", container_call())
            (self.dir / "docker.log").unlink()
            result = self.resume_result(versions, *same, "--donor-snippets")
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("--resume: --donor-snippets is not an option of the stopped campaign", result.stderr)
            self.assertFalse((self.dir / "docker.log").exists())
        result = self.resume_result(self.stopped_versions(donor_snippets="maybe"), *same)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("the donor_snippets line of", result.stderr)

    def test_resume_keeps_versions_and_reaches_the_container(self) -> None:
        out = self.dir / "result"
        versions = self.stopped_versions()
        write(out / "versions.txt", versions)
        calls, versions_after = self.run_campaign("--runs", "js-status", "--resume")
        runs = [c for c in calls if "in-container.sh --result" in c]
        self.assertEqual(len(runs), 1, runs)
        self.assertIn(" --resume", runs[0])
        versions = versions_after
        lines = versions.splitlines()
        stopped = self.stopped_versions().splitlines()
        self.assertEqual(lines[: len(stopped)], stopped)
        self.assertEqual(len(lines), len(stopped) + 1, lines)
        self.assertRegex(lines[-1], r"^resume: \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ image_id sha256:fake$")

    def test_one_repeat_keeps_the_run_names(self) -> None:
        calls, versions = self.run_campaign("--runs", "js-status", "--parallel", "5")
        runs = [c for c in calls if "in-container.sh --result" in c]
        self.assertEqual(len(runs), 1, runs)
        self.assertNotIn("--repeat", runs[0])
        self.assertNotIn("--cpuset-cpus", "\n".join(calls))
        self.assertIn(" --parallel js-status@5", runs[0])
        self.assertNotIn("--repeat", versions)


def bash_has_maps() -> bool:
    """True if bash has associative arrays (bash 4 and later)."""
    try:
        return subprocess.run(["bash", "-c", "declare -A x=()"], capture_output=True, check=False).returncode == 0
    except OSError:
        return False


@unittest.skipUnless(bash_has_maps(), "in-container.sh needs bash 4 or later")
class InContainerPlanTest(TempDirTest):
    """The plan of the runs of in-container.sh (--dry-run): the names of the
    repeats, the first lines of run.txt, the target, and the mode."""

    def plan(self, *args: str, opt: Path | None = None, env: dict | None = None) -> subprocess.CompletedProcess:
        """Run the dry run. OPT is the folder of the mutator builds (GM_OPT),
        and ENV holds more variables."""
        run_env = {k: v for k, v in os.environ.items() if not k.startswith("GM_")}
        if opt is not None:
            run_env["GM_OPT"] = str(opt)
        run_env.update(env or {})
        return subprocess.run(
            ["bash", str(CAMPAIGN_DIR / "in-container.sh"), "--dry-run", "--seconds", "60", *args],
            cwd=self.dir,
            env=run_env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    def runs(self, out: str) -> dict:
        """The "key: value" lines of each run of the plan, by run name. A
        log line ("[*] ...") and a check line ("check: ...") are not a part
        of a run."""
        runs = {}
        for line in out.splitlines():
            if line.startswith(("[*] ", "check: ")):
                continue
            if line.startswith("== "):
                current = runs.setdefault(line[3:], {})
            else:
                key, _, value = line.partition(": ")
                current[key] = value
        return runs

    def test_checks_follow_only(self) -> None:
        # The checks before any work (the harness of a status run, the image
        # of the other fuzzers, and the CPUs of the seed import) follow the
        # runs of this start, not all runs of the selection
        def checks(out: str) -> list:
            return [line.removeprefix("check: ") for line in out.splitlines() if line.startswith("check: ")]

        harness = "harness /opt/harness/jerry-status"
        image = "the image of the other fuzzers"
        cpus = "the CPUs of the seed import"
        for args, expected in (
            (["--runs", "js-status,js-nautilus,js-fuzzilli-seeded"], [harness, image, cpus]),
            (["--runs", "js-status,js-nautilus,js-fuzzilli-seeded", "--only", "js-status"], [harness]),
            (["--runs", "js-status,js-nautilus,js-fuzzilli-seeded", "--only", "js-nautilus"], [image]),
            (
                ["--runs", "js-status,js-fuzzilli-seeded", "--repeat", "2", "--only", "js-fuzzilli-seeded-2"],
                [image, cpus],
            ),
            (["--runs", "js-custom,js-afl-dict"], []),
        ):
            with self.subTest(args=args):
                result = self.plan(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(checks(result.stdout), expected)

    def test_repeats_targets_and_modes(self) -> None:
        cpus = "js-status-1@1,js-status-2@2,ruby-mixed-1@3,ruby-mixed-2@4,ruby-status-1@5,ruby-status-2@6"
        result = self.plan("--runs", "ruby-status,js-status,ruby-mixed", "--repeat", "2", "--parallel", cpus)
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = self.runs(result.stdout)
        self.assertEqual(
            list(runs),
            ["js-status-1", "js-status-2", "ruby-mixed-1", "ruby-mixed-2", "ruby-status-1", "ruby-status-2"],
        )
        status = runs["ruby-status-2"]
        self.assertEqual(status["run"], "ruby-status-2")
        self.assertEqual((status["repeat"], status["repeats"]), ("2", "2"))
        self.assertEqual(status["cpu"], "6")
        self.assertEqual(status["planned_seconds"], "60")
        self.assertEqual(status["run_mode"], f"parallel {cpus}")
        self.assertEqual(status["target"], "/opt/harness/mruby-status @@")
        self.assertEqual(status["library"], "/opt/gm-ruby/libgrammarmutator-ruby.so")
        self.assertEqual(status["seeds_dir"], "/work/seeds/ruby")
        self.assertEqual(status["mode"], "AFL_CUSTOM_MUTATOR_ONLY=1")
        self.assertEqual(runs["ruby-status-1"]["repeat"], "1")
        mixed = runs["ruby-mixed-1"]
        self.assertEqual(mixed["target"], "/opt/mruby-4.0.0/bin/mruby @@")
        self.assertEqual(mixed["mode"], "mixed")
        js = runs["js-status-1"]
        self.assertEqual(js["target"], "/opt/harness/jerry-status /work/seeds/shims.js @@")
        self.assertEqual(js["library"], "/opt/gm-js/libgrammarmutator-javascript.so")
        self.assertEqual(js["mode"], "AFL_CUSTOM_MUTATOR_ONLY=1")

    def test_one_repeat_keeps_the_run_names(self) -> None:
        result = self.plan("--runs", "js-custom,ruby-custom")
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = self.runs(result.stdout)
        self.assertEqual(list(runs), ["js-custom", "ruby-custom"])
        self.assertNotIn("repeat", runs["js-custom"])
        self.assertEqual(runs["js-custom"]["cpu"], "any")
        self.assertEqual(runs["js-custom"]["run_mode"], "sequential")
        self.assertEqual(runs["js-custom"]["target"], "/opt/jerryscript-3.0.0/build/bin/jerry /work/seeds/shims.js @@")
        self.assertEqual(runs["ruby-custom"]["mode"], "AFL_CUSTOM_MUTATOR_ONLY=1")

    def test_each_run_has_its_own_working_folder(self) -> None:
        # Some seeds and outputs write files to the current folder. So the
        # target of each repeat runs in the folder work/ of its own run.
        result = self.plan("--runs", "ruby-custom,js-status", "--repeat", "2")
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = self.runs(result.stdout)
        self.assertEqual(len(runs), 4)
        folders = [run["work_dir"] for run in runs.values()]
        stamp = folders[0].split("/")[3]
        self.assertRegex(stamp, r"^[0-9]{8}T[0-9]{6}Z$")
        for name, run in runs.items():
            with self.subTest(run=name):
                self.assertEqual(run["work_dir"], f"/work/runs/{stamp}/{name}/work")

    def replay_plan(self) -> dict:
        """Return the dry run replay plan of a campaign with a JerryScript, a QuickJS, and an mruby run."""
        campaign = self.dir / "campaign"
        write(campaign / "versions.txt", "ruby_seeds: mruby\n")
        for run in ("js-status-2", "other-run", "qjs-custom", "ruby-mixed"):
            write_queue_archive(campaign / run / "queue.tar.gz")
        # A folder with no queue archive and no run.txt is not a run
        write(campaign / "coverage" / "README.md", "x\n")
        result = self.plan("--replay", str(campaign))
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = self.runs(result.stdout)
        self.assertEqual(list(runs), ["js-status-2", "other-run", "qjs-custom", "ruby-mixed"])
        return runs

    def test_replay_plan_uses_the_harness_and_the_generated_list(self) -> None:
        runs = self.replay_plan()
        # JerryScript and mruby: the coverage build of the status harness, with
        # the command line of the status run and the list that the image build makes
        self.assertEqual(
            runs["js-status-2"],
            {
                "target": "js",
                "exclude": "/opt/coverage/jerryscript/exclude.txt",
                "options": "--exclude /opt/coverage/jerryscript/exclude.txt --exclude-strict",
                "command": "/opt/coverage/jerryscript/jerry-status /work/seeds/shims.js @@",
                "timeout_ms": "5000",
            },
        )
        self.assertEqual(
            runs["ruby-mixed"],
            {
                "target": "ruby",
                "exclude": "/opt/coverage/mruby/exclude.txt",
                "options": "--exclude /opt/coverage/mruby/exclude.txt --exclude-strict",
                "command": "/opt/coverage/mruby/mruby-status @@",
                "timeout_ms": "5000",
            },
        )
        # QuickJS: the same, with the command line of the qjs-status run
        self.assertEqual(
            runs["qjs-custom"],
            {
                "target": "qjs",
                "exclude": "/opt/coverage/quickjs/exclude.txt",
                "options": "--exclude /opt/coverage/quickjs/exclude.txt --exclude-strict",
                "command": "/opt/coverage/quickjs/qjs-status /work/seeds/shims.js @@",
                "timeout_ms": "5000",
            },
        )
        self.assertEqual(runs["other-run"], {"target": "none"})
        # The hand-written lists are gone
        self.assertFalse((CAMPAIGN_DIR / "coverage" / "exclude").exists())

    def test_replay_is_strict(self) -> None:
        # The replay of the proved lists fails if a corpus covers excluded
        # code
        runs = self.replay_plan()
        for name in ("js-status-2", "ruby-mixed", "qjs-custom"):
            with self.subTest(run=name):
                self.assertEqual(runs[name]["options"], f"--exclude {runs[name]['exclude']} --exclude-strict")

    def test_replay_calls_pass_the_exclude_options(self) -> None:
        # The real replay step (replay_queues of in-container.sh) with a fake
        # Python: each replay call of the seeds and of the queues gets the
        # exclude options of the plan
        text = (CAMPAIGN_DIR / "in-container.sh").read_text(encoding="utf-8")

        def function(name: str) -> str:
            start = text.index(f"\n{name}() {{\n") + 1
            return text[start : text.index("\n}\n", start) + 3]

        log = self.dir / "python.log"
        fake = self.dir / "python"
        fake.write_text(f'#!/bin/sh\necho "$*" >> {log}\n', encoding="utf-8")
        fake.chmod(0o755)
        for target in ("js", "ruby", "qjs"):
            write(self.dir / "seeds" / target / "seed", "1\n")
        for run in ("js-custom", "ruby-custom", "qjs-custom"):
            write_queue_archive(self.dir / "campaign" / run / "queue.tar.gz")
        script = "\n".join(
            [
                "set -eu",
                f"COVERAGE=/opt/coverage SEEDS={self.dir}/seeds",
                f"WORK={self.dir}/work RESULT={self.dir}/result replay={self.dir}/campaign REPLAY_TIMEOUT_MS=5000",
                f"PY=({fake})",
                "log() { :; }",
                'die() { echo "$*" >&2; exit 1; }',
                'step() { "$@"; }',
                "collect() { :; }",
                "replay_runs() { REPLAY_RUNS=(js-custom ruby-custom qjs-custom); }",
                *(function(name) for name in ("replay_plan", "replay_corpus", "replay_queues")),
                "replay_queues",
            ]
        )
        result = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = [line for line in log.read_text().splitlines() if "coverage.replay run" in line]
        self.assertEqual(len(calls), 6, calls)
        strict = {
            "js": "--exclude /opt/coverage/jerryscript/exclude.txt --exclude-strict -- "
            "/opt/coverage/jerryscript/jerry-status",
            "ruby": "--exclude /opt/coverage/mruby/exclude.txt --exclude-strict -- /opt/coverage/mruby/mruby-status",
            "qjs": "--exclude /opt/coverage/quickjs/exclude.txt --exclude-strict -- /opt/coverage/quickjs/qjs-status",
        }
        for target, options in strict.items():
            with self.subTest(target=target):
                mine = [call for call in calls if f"/seeds-{target} " in call or f"/{target}-custom " in call]
                self.assertEqual(len(mine), 2, calls)
                for call in mine:
                    self.assertIn(" --timeout-ms 5000 ", call)
                    self.assertIn(f" {options} ", f"{call} ")

    def test_replay_time_limit_follows_the_afl_timeout_of_the_campaign(self) -> None:
        # The replay gives each queue entry 5 times the afl-fuzz -t of the
        # campaign, and at least 5000 ms. An older campaign has no
        # afl_timeout_ms line; its runs used -t 1000.
        campaign = self.dir / "campaign"
        write_queue_archive(campaign / "js-mixed" / "queue.tar.gz")
        for line, expected in (
            ("", "5000"),
            ("afl_timeout_ms: 200\n", "5000"),
            ("afl_timeout_ms: 1000\n", "5000"),
            ("afl_timeout_ms: 1001\n", "5005"),
            ("afl_timeout_ms: 8000\n", "40000"),
        ):
            with self.subTest(line=line):
                write(campaign / "versions.txt", f"ruby_seeds: mruby\n{line}")
                result = self.plan("--replay", str(campaign))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.runs(result.stdout)["js-mixed"]["timeout_ms"], expected)
        write(campaign / "versions.txt", "afl_timeout_ms: 1e3\n")
        result = self.plan("--replay", str(campaign))
        self.assertEqual(result.returncode, 1)
        self.assertIn("afl_timeout_ms", result.stderr)

    def test_ruby_runs_use_the_mutator_of_the_ruby_grammar(self) -> None:
        opt = self.dir / "opt"
        write(opt / "gm-ruby-g4" / "libgrammarmutator-ruby.so", "")
        cases = [
            ([], f"{opt}/gm-ruby-g4/libgrammarmutator-ruby.so"),
            (["--ruby-grammar", "json"], f"{opt}/gm-ruby/libgrammarmutator-ruby.so"),
        ]
        for args, library in cases:
            with self.subTest(args=args):
                result = self.plan("--runs", "ruby-custom,ruby-status", *args, opt=opt)
                self.assertEqual(result.returncode, 0, result.stderr)
                runs = self.runs(result.stdout)
                self.assertEqual(runs["ruby-custom"]["library"], library)
                self.assertEqual(runs["ruby-status"]["library"], library)
        # An image with no g4 build: the Ruby runs use ruby.json
        (opt / "gm-ruby-g4" / "libgrammarmutator-ruby.so").unlink()
        result = self.plan("--runs", "ruby-custom", opt=opt)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("the mutator commit has no Ruby .g4 grammar", result.stdout)
        self.assertEqual(self.runs(result.stdout)["ruby-custom"]["library"], f"{opt}/gm-ruby/libgrammarmutator-ruby.so")

    def test_repeats_of_the_other_fuzzers_keep_their_kind(self) -> None:
        # A repeat <run>-<i> has the kind of its run, so that the collect step
        # of a Nautilus or Fuzzilli repeat reads the files of its tool
        runs_arg = "js-custom,js-afl-dict,js-fuzzilli,js-fuzzilli-seeded,ruby-nautilus"
        result = self.plan("--runs", runs_arg, "--repeat", "2")
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = self.runs(result.stdout)
        kinds = {
            "js-custom": "mutator",
            "js-afl-dict": "afl-dict",
            "js-fuzzilli": "fuzzilli",
            "js-fuzzilli-seeded": "fuzzilli",
            "ruby-nautilus": "nautilus",
        }
        for run, kind in kinds.items():
            for i in (1, 2):
                with self.subTest(run=f"{run}-{i}"):
                    self.assertEqual(runs[f"{run}-{i}"]["kind"], kind)
        self.assertEqual(runs["js-fuzzilli-2"]["seeds_dir"], "none")
        self.assertEqual(runs["js-fuzzilli-seeded-2"]["seeds_dir"], "/work/seeds/js")
        self.assertTrue(runs["ruby-nautilus-2"]["corpus_path"].endswith("/ruby-nautilus-2/workdir/outputs/queue"))
        self.assertTrue(runs["js-fuzzilli-2"]["corpus_path"].endswith("/js-fuzzilli-2/corpus"))

    def test_triage_plan_lists_the_crash_archives(self) -> None:
        results = self.dir / "results"
        write_crash_archive(
            results / "round-1" / "host-01" / "js-status-1" / "crashes.tar.gz",
            {"id:000000,sig:11": b"a", "id:000001,sig:06": b"b"},
        )
        write_crash_archive(results / "ruby-afl-dict-2" / "crashes.tar.gz", {"id:000000,sig:11": b"c"})
        write_crash_archive(results / "qjs-nautilus-1" / "crashes.tar.gz", {"id:000000": b"d"})
        result = self.plan("--triage", str(results), env={"GM_PYTHON": sys.executable})
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = self.runs(result.stdout)
        self.assertEqual(
            runs["round-1/host-01/js-status-1"],
            {"run": "js-status-1", "engine": "jerryscript", "target": "harness", "crash_files": "2"},
        )
        self.assertEqual(
            runs["ruby-afl-dict-2"],
            {"run": "ruby-afl-dict-2", "engine": "mruby", "target": "shell", "crash_files": "1"},
        )
        self.assertNotIn("qjs-nautilus-1", runs)
        self.assertIn("qjs-nautilus-1: a Fuzzilli or Nautilus run", result.stdout)
        # The plan changes no file
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["results"])

    def test_replay_plan_skips_a_queue_archive_with_no_queue(self) -> None:
        # An empty Fuzzilli corpus of an older campaign gives an archive with
        # no member. The replay skips that run and goes on with the others.
        campaign = self.dir / "campaign"
        write(campaign / "versions.txt", "ruby_seeds: mruby\n")
        write(campaign / "js-fuzzilli" / "run.txt", "run: js-fuzzilli\n")
        with tarfile.open(campaign / "js-fuzzilli" / "queue.tar.gz", "w:gz"):
            pass
        write(campaign / "js-custom" / "run.txt", "run: js-custom\n")
        write_queue_archive(campaign / "js-custom" / "queue.tar.gz")
        result = self.plan("--replay", str(campaign))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(list(self.runs(result.stdout)), ["js-custom"])
        self.assertIn("js-fuzzilli: the queue archive holds no queue; skip it", result.stdout)

    def test_dictionary_of_a_target_is_fixed(self) -> None:
        # The Ruby dictionary is the union of ruby.json and the Ruby .g4
        # grammar, also with --ruby-grammar json. An image with no .g4 build
        # (an old commit) gives ruby.json alone.
        opt = self.dir / "opt"
        write(opt / "gm-ruby-g4" / "libgrammarmutator-ruby.so", "")
        write(opt / "gm-ruby-g4" / "grammars" / "g4_grammar.json", "{}")
        union = f"{opt}/gm-ruby/grammars/ruby.json {opt}/gm-ruby-g4/grammars/g4_grammar.json"
        for args in ([], ["--ruby-grammar", "json"]):
            with self.subTest(args=args):
                result = self.plan("--runs", "ruby-afl-dict,js-afl-dict,qjs-afl-dict", *args, opt=opt)
                self.assertEqual(result.returncode, 0, result.stderr)
                runs = self.runs(result.stdout)
                self.assertEqual(runs["ruby-afl-dict"]["dictionary"], union)
                self.assertEqual(runs["js-afl-dict"]["dictionary"], f"{opt}/gm-js/grammars/g4_grammar.json")
                self.assertEqual(runs["qjs-afl-dict"]["dictionary"], f"{opt}/gm-js/grammars/g4_grammar.json")
        shutil.rmtree(opt / "gm-ruby-g4")
        result = self.plan("--runs", "ruby-afl-dict", opt=opt)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.runs(result.stdout)["ruby-afl-dict"]["dictionary"], f"{opt}/gm-ruby/grammars/ruby.json")

    def test_v8_runs_use_the_v8_harness_and_the_javascript_seeds(self) -> None:
        triage = self.dir / "triage"
        env = {"GM_TRIAGE": str(triage)}
        result = self.plan("--runs", "v8-status", "--harness", "status", "--engine-build", "upstream-san", env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = self.runs(result.stdout)
        self.assertEqual(runs["v8-status"]["target"], f"{triage}/bug/v8-upstream-san/v8-status /work/seeds/shims.js @@")
        self.assertIn("/work/seeds/js", runs["v8-status"]["afl_command"])
        self.assertEqual(runs["v8-status"]["library"], "/opt/gm-js/libgrammarmutator-javascript.so")
        checks = [line for line in result.stdout.splitlines() if line.startswith("check: harness")]
        self.assertEqual(checks, [f"check: harness {triage}/bug/v8-upstream-san/v8-status"])
        # V8 has no build of the comparison
        result = self.plan("--runs", "v8-status", "--harness", "status", env=env)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("the run v8-status needs --engine-build upstream or upstream-san", result.stderr)

    def test_v8_fuzzilli_run_runs_fuzzilli_on_d8_with_the_v8_profile(self) -> None:
        # The run needs no engine build of the bug lane and no seeds
        result = self.plan("--runs", "v8-fuzzilli")
        self.assertEqual(result.returncode, 0, result.stderr)
        run = self.runs(result.stdout)["v8-fuzzilli"]
        self.assertEqual(run["kind"], "fuzzilli")
        self.assertEqual(run["seeds_dir"], "none")
        self.assertEqual(run["fuzzilli_target"], "v8 /opt/fuzzilli-targets/v8/d8")
        # The target is the program that Fuzzilli runs
        self.assertEqual(run["target"], "/opt/fuzzilli-targets/v8/d8")
        self.assertIn("check: d8 of Fuzzilli /opt/fuzzilli-targets/v8/d8\n", result.stdout)
        # The other Fuzzilli runs keep their targets
        result = self.plan("--runs", "qjs-fuzzilli")
        self.assertEqual(result.returncode, 0, result.stderr)
        qjs = self.runs(result.stdout)["qjs-fuzzilli"]
        self.assertEqual(qjs["fuzzilli_target"], "qjs /opt/fuzzilli-targets/quickjs-2788d71e/qjs")
        self.assertEqual(qjs["target"], "/opt/fuzzilli-targets/quickjs-2788d71e/qjs")
        self.assertNotIn("check: d8 of Fuzzilli", result.stdout)

    def test_v8_flags_reach_only_the_v8_runs(self) -> None:
        env = {"GM_TRIAGE": str(self.dir / "triage")}
        base = ["--runs", "v8-status,qjs-status", "--harness", "status", "--engine-build", "upstream"]
        result = self.plan(*base, "--v8-flags", "--turbolev,--max-inlined-bytecode-size=100", env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = self.runs(result.stdout)
        self.assertEqual(runs["v8-status"]["v8_flags"], "--turbolev --max-inlined-bytecode-size=100")
        self.assertNotIn("v8_flags", runs["qjs-status"])
        # V8 checks the flags before the runs
        self.assertIn("check: v8 flags --turbolev --max-inlined-bytecode-size=100\n", result.stdout)
        result = self.plan("--runs", "qjs-status", "--harness", "status", "--engine-build", "upstream",
                           "--v8-flags", "--turbolev", env=env)  # fmt: skip
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("--v8-flags needs a v8-status run", result.stderr)
        # Fuzzilli gives d8 its own flags
        result = self.plan("--runs", "v8-fuzzilli", "--v8-flags", "--turbolev")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("--v8-flags needs a v8-status run", result.stderr)

    def test_upstream_seed_sets_give_the_v8_runs_their_own_set(self) -> None:
        env = {"GM_TRIAGE": str(self.dir / "triage")}
        base = ["--runs", "v8-status,qjs-status", "--harness", "status", "--engine-build", "upstream"]
        result = self.plan(*base, "--upstream-seed-sets", env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = self.runs(result.stdout)
        self.assertIn(" -i /work/seeds/v8 ", runs["v8-status"]["afl_command"])
        self.assertIn(" -i /work/seeds/qjs ", runs["qjs-status"]["afl_command"])
        # Without the option, V8 takes the JavaScript seeds
        result = self.plan(*base, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(" -i /work/seeds/js ", self.runs(result.stdout)["v8-status"]["afl_command"])
        # The sets come from the upstream builds: the bug lane only
        result = self.plan("--runs", "qjs-status", "--harness", "status", "--upstream-seed-sets", env=env)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("--upstream-seed-sets needs --engine-build upstream or upstream-san", result.stderr)
        # The sets are for the qjs and v8 runs only
        result = self.plan(
            "--runs", "js-status", "--harness", "status", "--engine-build", "upstream", "--upstream-seed-sets", env=env
        )
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("--upstream-seed-sets needs a qjs or v8 run", result.stderr)

    def test_engine_build_uses_the_bug_lane_harnesses(self) -> None:
        triage = self.dir / "triage"
        env = {"GM_TRIAGE": str(triage)}
        result = self.plan(
            "--runs", "js-status,ruby-afl-dict,qjs-mixed", "--harness", "status", "--engine-build", "upstream-san",
            env=env,
        )  # fmt: skip
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = self.runs(result.stdout)
        bug = f"{triage}/bug"
        self.assertEqual(
            runs["js-status"]["target"], f"{bug}/jerryscript-upstream-san/jerry-status /work/seeds/shims.js @@"
        )
        self.assertEqual(runs["ruby-afl-dict"]["target"], f"{bug}/mruby-upstream-san/mruby-status @@")
        self.assertEqual(runs["qjs-mixed"]["target"], f"{bug}/quickjs-upstream-san/qjs-status /work/seeds/shims.js @@")
        checks = sorted(line for line in result.stdout.splitlines() if line.startswith("check: harness"))
        self.assertEqual(
            checks,
            [
                f"check: harness {bug}/jerryscript-upstream-san/jerry-status",
                f"check: harness {bug}/mruby-upstream-san/mruby-status",
                f"check: harness {bug}/quickjs-upstream-san/qjs-status",
            ],
        )
        # Only the runs of the status harness can use the upstream engines
        for runs_arg in ("js-custom", "js-nautilus", "qjs-fuzzilli"):
            with self.subTest(runs=runs_arg):
                result = self.plan("--runs", runs_arg, "--harness", "status", "--engine-build", "upstream", env=env)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(
                    f"--engine-build upstream: the run {runs_arg} does not run the status harness", result.stderr
                )
        result = self.plan("--runs", "js-status", "--engine-build", "upstream", env=env)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("--engine-build upstream needs --harness status", result.stderr)

    def test_harness_status_changes_the_mixed_and_dictionary_targets(self) -> None:
        jerry = "/opt/jerryscript-3.0.0/build/bin/jerry /work/seeds/shims.js @@"
        status = "/opt/harness/jerry-status /work/seeds/shims.js @@"
        runs_arg = "js-custom,js-mixed,js-status,js-afl-dict,js-nautilus,ruby-mixed"
        result = self.plan("--runs", runs_arg, "--harness", "status")
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = self.runs(result.stdout)
        for name in ("js-mixed", "js-afl-dict", "js-status"):
            with self.subTest(run=name):
                self.assertEqual(runs[name]["target"], status)
                self.assertTrue(runs[name]["afl_command"].endswith(f" -- {status}"), runs[name]["afl_command"])
        self.assertEqual(runs["ruby-mixed"]["target"], "/opt/harness/mruby-status @@")
        # The custom runs and the Nautilus runs keep their targets
        self.assertTrue(runs["js-custom"]["afl_command"].endswith(f" -- {jerry}"), runs["js-custom"])
        self.assertEqual(
            runs["js-nautilus"]["target"],
            "/opt/nautilus-targets/jerryscript-3.0.0/build/bin/jerry /work/seeds/shims.js @@",
        )
        self.assertNotIn("afl_command", runs["js-nautilus"])
        # The runs of the status harness need the harness
        checks = [line for line in result.stdout.splitlines() if line.startswith("check: harness")]
        self.assertEqual(
            checks, ["check: harness /opt/harness/jerry-status", "check: harness /opt/harness/mruby-status"]
        )
        # The default is the shell of the target
        for args in ([], ["--harness", "shell"]):
            with self.subTest(args=args):
                result = self.plan("--runs", "js-mixed,js-afl-dict", *args)
                self.assertEqual(result.returncode, 0, result.stderr)
                runs = self.runs(result.stdout)
                for name in ("js-mixed", "js-afl-dict"):
                    self.assertTrue(runs[name]["afl_command"].endswith(f" -- {jerry}"), runs[name])
                self.assertNotIn("check: harness", result.stdout)
        result = self.plan("--runs", "js-mixed", "--harness", "bash")
        self.assertEqual(result.returncode, 1)
        self.assertIn("unknown harness bash", result.stderr)

    def test_afl_timeout_sets_t(self) -> None:
        runs_arg = "js-custom,js-mixed,js-status,js-afl-dict,ruby-mixed"
        for args, value in (([], "1000"), (["--afl-timeout", "200"], "200")):
            with self.subTest(args=args):
                result = self.plan("--runs", runs_arg, *args)
                self.assertEqual(result.returncode, 0, result.stderr)
                runs = self.runs(result.stdout)
                self.assertEqual(len(runs), 5)
                for name, run in runs.items():
                    words = run["afl_command"].split()
                    self.assertEqual(words[words.index("-t") + 1], value, name)
                    self.assertEqual(words.count("-t"), 1, name)
        # run-campaign.sh stops a value out of the range
        for value in ("4", "abc", "10001"):
            with self.subTest(value=value):
                result = subprocess.run(
                    ["sh", str(CAMPAIGN_DIR / "run-campaign.sh"), "--afl-timeout", value],
                    cwd=self.dir,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("--afl-timeout must be a whole number from 5 to 10000", result.stderr)

    def test_mixed_dict_and_no_det_change_only_the_mixed_runs(self) -> None:
        result = self.plan("--runs", "js-custom,js-mixed,js-afl-dict", "--mixed-dict", "--mixed-no-det")
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = self.runs(result.stdout)
        mixed = runs["js-mixed"]
        words = mixed["afl_command"].split()
        self.assertEqual(words[words.index("-x") + 1], f"{mixed['work_dir'].removesuffix('/work')}/grammar.dict")
        self.assertIn("-z", words)
        self.assertEqual(mixed["dictionary"], "/opt/gm-js/grammars/g4_grammar.json")
        custom = runs["js-custom"]["afl_command"].split()
        self.assertNotIn("-x", custom)
        self.assertNotIn("-z", custom)
        self.assertNotIn("dictionary", runs["js-custom"])
        # The dictionary run keeps its own -x, and only one
        afl_dict = runs["js-afl-dict"]["afl_command"].split()
        self.assertEqual(afl_dict.count("-x"), 1)
        self.assertNotIn("-z", afl_dict)
        # Each option alone
        result = self.plan("--runs", "js-mixed", "--mixed-no-det")
        words = self.runs(result.stdout)["js-mixed"]["afl_command"].split()
        self.assertIn("-z", words)
        self.assertNotIn("-x", words)
        result = self.plan("--runs", "js-mixed", "--mixed-dict")
        words = self.runs(result.stdout)["js-mixed"]["afl_command"].split()
        self.assertIn("-x", words)
        self.assertNotIn("-z", words)
        # Without the options, the mixed run has neither
        result = self.plan("--runs", "js-mixed")
        words = self.runs(result.stdout)["js-mixed"]["afl_command"].split()
        self.assertNotIn("-x", words)
        self.assertNotIn("-z", words)

    def test_afl_dict_no_det_changes_only_the_dictionary_runs(self) -> None:
        runs_list = "js-custom,js-mixed,js-afl-dict,ruby-afl-dict,qjs-afl-dict,js-nautilus,js-fuzzilli"
        result = self.plan("--runs", runs_list, "--afl-dict-no-det")
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = self.runs(result.stdout)
        for name in ("js-afl-dict", "ruby-afl-dict", "qjs-afl-dict"):
            self.assertIn("-z", runs[name]["afl_command"].split(), name)
        for name in ("js-custom", "js-mixed"):
            self.assertNotIn("-z", runs[name]["afl_command"].split(), name)
        for name in ("js-nautilus", "js-fuzzilli"):
            self.assertNotIn("afl_command", runs[name], name)
        # Without the option, the dictionary runs have no -z
        result = self.plan("--runs", "js-afl-dict")
        self.assertNotIn("-z", self.runs(result.stdout)["js-afl-dict"]["afl_command"].split())
        # Both options: both run kinds get -z, and the other runs stay as they are
        result = self.plan("--runs", runs_list, "--mixed-no-det", "--afl-dict-no-det")
        runs = self.runs(result.stdout)
        for name in ("js-mixed", "js-afl-dict", "ruby-afl-dict", "qjs-afl-dict"):
            self.assertEqual(runs[name]["afl_command"].split().count("-z"), 1, name)
        self.assertNotIn("-z", runs["js-custom"]["afl_command"].split())

    def test_afl_dict_no_det_keeps_the_other_options_of_the_dictionary_runs(self) -> None:
        # -z comes after both -x and the other options, and before --
        result = self.plan(
            "--runs", "js-afl-dict", "--token-dict", "--afl-timeout", "200", "--afl-dict-no-det", "--harness", "status"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        run = self.runs(result.stdout)["js-afl-dict"]
        words = run["afl_command"].split()
        folder = run["work_dir"].removesuffix("/work")
        self.assertEqual(
            [words[i + 1] for i, word in enumerate(words) if word == "-x"],
            [f"{folder}/grammar.dict", run["names_dictionary"]],
        )
        self.assertEqual(words[words.index("-t") + 1], "200")
        self.assertEqual(words.count("-z"), 1)
        separator = words.index("--")
        self.assertEqual(words[separator - 1], "-z")
        self.assertGreater(words.index("-z"), max(i for i, word in enumerate(words) if word == "-x"))
        self.assertTrue(words[separator + 1].endswith("jerry-status"), words[separator + 1 :])

    def test_token_dict_plan_follows_the_run_kind(self) -> None:
        # The mutator runs get TOKEN_DICT, the mixed runs and the AFL++ runs
        # with a dictionary also get the names as a second -x (after the
        # grammar dictionary), and the other fuzzers get nothing
        opt = self.dir / "opt"
        write(opt / "gm-ruby-g4" / "libgrammarmutator-ruby.so", "")
        result = self.plan(
            "--runs", "js-custom,js-mixed,js-afl-dict,js-nautilus,ruby-status,ruby-mixed,qjs-status",
            "--token-dict", "--mixed-dict", opt=opt,
        )  # fmt: skip
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = self.runs(result.stdout)
        js = "/work/runs/"
        for name in ("js-custom", "ruby-status", "qjs-status", "js-mixed"):
            self.assertRegex(
                runs[name]["token_dict"], rf"^{js}[0-9TZ]+/token-dict/{name.split('-')[0]}/token-dict.json$"
            )
        for name in ("js-afl-dict", "js-nautilus"):
            self.assertNotIn("token_dict", runs[name])
        self.assertNotIn("names_dictionary", runs["js-custom"])
        self.assertNotIn("-x", runs["js-custom"]["afl_command"].split())
        for name in ("js-mixed", "js-afl-dict", "ruby-mixed"):
            words = runs[name]["afl_command"].split()
            folder = runs[name]["work_dir"].removesuffix("/work")
            target = name.split("-")[0]
            self.assertEqual(runs[name]["names_dictionary"].rsplit("/", 1)[1], "names.dict")
            self.assertEqual(
                [words[i + 1] for i, word in enumerate(words) if word == "-x"],
                [f"{folder}/grammar.dict", runs[name]["names_dictionary"]],
            )
            self.assertIn(f"/token-dict/{target}/names.dict", runs[name]["names_dictionary"])
        self.assertNotIn("names_dictionary", runs["js-nautilus"])
        # The mixed run without --mixed-dict has the names only
        result = self.plan("--runs", "js-mixed", "--token-dict")
        words = self.runs(result.stdout)["js-mixed"]["afl_command"].split()
        self.assertEqual(words.count("-x"), 1)
        self.assertTrue(words[words.index("-x") + 1].endswith("/token-dict/js/names.dict"))
        # Without the option, no run has a dictionary of its target
        result = self.plan("--runs", "js-custom,js-mixed,js-afl-dict")
        self.assertNotIn("token_dict", result.stdout)
        self.assertNotIn("names", result.stdout)

    def test_token_dict_with_the_ruby_json_grammar(self) -> None:
        # The json grammar has no token key: the Ruby mutator gets no
        # TOKEN_DICT, and the AFL++ runs still get the names
        opt = self.dir / "opt"
        write(opt / "gm-ruby-g4" / "libgrammarmutator-ruby.so", "")
        for grammar, token in (("g4", True), ("json", False)):
            with self.subTest(grammar=grammar):
                result = self.plan(
                    "--runs", "ruby-custom,ruby-mixed,ruby-afl-dict", "--token-dict", "--ruby-grammar", grammar,
                    opt=opt,
                )  # fmt: skip
                self.assertEqual(result.returncode, 0, result.stderr)
                runs = self.runs(result.stdout)
                self.assertEqual("token_dict" in runs["ruby-custom"], token)
                self.assertEqual("token_dict" in runs["ruby-mixed"], token)
                self.assertNotIn("token_dict", runs["ruby-afl-dict"])
                self.assertIn("names_dictionary", runs["ruby-mixed"])
                self.assertIn("names_dictionary", runs["ruby-afl-dict"])
                self.assertNotIn("names_dictionary", runs["ruby-custom"])

    def test_token_dict_needs_the_status_harness_of_each_target(self) -> None:
        # The strings come from the status harness, also with --harness
        # shell. A Nautilus run and a Fuzzilli run need no harness.
        def checks(*args: str, opt: Path | None = None) -> list:
            result = self.plan(*args, opt=opt)
            self.assertEqual(result.returncode, 0, result.stderr)
            return [line for line in result.stdout.splitlines() if line.startswith("check: harness")]

        self.assertEqual(
            checks("--runs", "js-custom,ruby-afl-dict,js-nautilus", "--token-dict"),
            ["check: harness /opt/harness/jerry-status", "check: harness /opt/harness/mruby-status"],
        )
        self.assertEqual(checks("--runs", "js-nautilus,js-fuzzilli", "--token-dict"), [])
        # No run uses the dictionary of a Ruby mutator run with the json
        # grammar, so it needs no harness
        opt = self.dir / "opt"
        write(opt / "gm-ruby-g4" / "libgrammarmutator-ruby.so", "")
        self.assertEqual(checks("--runs", "ruby-custom", "--token-dict", "--ruby-grammar", "json", opt=opt), [])
        self.assertEqual(
            checks("--runs", "ruby-custom,ruby-mixed", "--token-dict", "--ruby-grammar", "json", opt=opt),
            [f"check: harness {opt}/harness/mruby-status"],
        )
        self.assertEqual(checks("--runs", "js-custom,js-afl-dict"), [])

    def test_token_dict_and_env_token_dict_stop(self) -> None:
        result = self.plan("--runs", "js-custom", "--token-dict", "--env", "TOKEN_DICT=/x.json")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("--env TOKEN_DICT cannot go with --token-dict", result.stderr)
        result = self.plan("--runs", "js-custom", "--env", "TOKEN_DICT=/x.json")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_donor_snippets_plan_follows_the_run_kind(self) -> None:
        # Each mutator run (custom, mixed, status) gets the snippets of its
        # target as DONOR_DIR. The other fuzzers get nothing.
        result = self.plan(
            "--runs", "js-custom,js-mixed,js-afl-dict,js-nautilus,js-fuzzilli,ruby-status,qjs-custom",
            "--donor-snippets",
        )  # fmt: skip
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = self.runs(result.stdout)
        for name in ("js-custom", "js-mixed", "ruby-status", "qjs-custom"):
            self.assertRegex(
                runs[name]["donor_dir"], rf"^/work/runs/[0-9TZ]+/donor-snippets/{name.split('-')[0]}/snippets$"
            )
        for name in ("js-afl-dict", "js-nautilus", "js-fuzzilli"):
            self.assertNotIn("donor_dir", runs[name])
        # Without the option, no run has donor snippets
        result = self.plan("--runs", "js-custom,js-mixed")
        self.assertNotIn("donor_dir", result.stdout)

    def test_donor_snippets_need_the_status_harness_of_each_target(self) -> None:
        def checks(*args: str) -> list:
            result = self.plan(*args)
            self.assertEqual(result.returncode, 0, result.stderr)
            return [line for line in result.stdout.splitlines() if line.startswith("check: harness")]

        self.assertEqual(
            checks("--runs", "js-mixed,ruby-custom,qjs-afl-dict", "--donor-snippets"),
            ["check: harness /opt/harness/jerry-status", "check: harness /opt/harness/mruby-status"],
        )
        self.assertEqual(checks("--runs", "js-afl-dict,js-nautilus", "--donor-snippets"), [])
        self.assertEqual(checks("--runs", "js-mixed"), [])

    def test_donor_snippets_and_env_donor_dir_stop(self) -> None:
        result = self.plan("--runs", "js-custom", "--donor-snippets", "--env", "DONOR_DIR=/x")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("--env DONOR_DIR cannot go with --donor-snippets", result.stderr)
        result = self.plan("--runs", "js-custom", "--env", "DONOR_DIR=/x")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_qjs_runs(self) -> None:
        result = self.plan("--runs", "qjs-status,qjs-mixed,qjs-custom")
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = self.runs(result.stdout)
        self.assertEqual(list(runs), ["qjs-custom", "qjs-mixed", "qjs-status"])
        for name, run in runs.items():
            with self.subTest(run=name):
                self.assertEqual(run["library"], "/opt/gm-js/libgrammarmutator-javascript.so")
                self.assertEqual(run["seeds_dir"], "/work/seeds/qjs")
        # qjs runs only its first file argument, so shims.js comes with -I
        self.assertEqual(runs["qjs-custom"]["target"], "/opt/quickjs-2788d71e/qjs --script -I /work/seeds/shims.js @@")
        self.assertEqual(runs["qjs-custom"]["mode"], "AFL_CUSTOM_MUTATOR_ONLY=1")
        self.assertEqual(runs["qjs-mixed"]["mode"], "mixed")
        self.assertEqual(runs["qjs-status"]["target"], "/opt/harness/qjs-status /work/seeds/shims.js @@")
        self.assertEqual(runs["qjs-status"]["mode"], "AFL_CUSTOM_MUTATOR_ONLY=1")

    def test_resume_plan_of_several_runs_on_one_vm(self) -> None:
        # One VM with three runs of a stopped campaign: one finished, one
        # stopped after 20 s, and one that did not start
        work = self.dir / "work"
        result = self.dir / "result"
        write(result / "versions.txt", "mutator_commit: x\nwork_folder: runs/S\n")
        write(work / "runs" / "S" / "js-status-1" / "finished", "")
        write(work / "runs" / "S" / "js-status-1" / "default" / "fuzzer_stats", "run_time          : 60\n")
        write(work / "runs" / "S" / "js-status-2" / "default" / "fuzzer_stats", "run_time          : 20\n")
        stopped = "run: js-status-2\nplanned_seconds: 60\nexit_code: 0\nqueue: 9\n"
        write(result / "js-status-2" / "run.txt", stopped)
        cpus = "js-status-1@1,js-status-2@2,ruby-status-1@3"
        args = ["--runs", "ruby-status,js-status", "--repeat", "2", "--only", "js-status-1,js-status-2,ruby-status-1"]
        env = {"GM_WORK_DIR": str(work), "GM_PYTHON": sys.executable}
        out = self.plan(*args, "--parallel", cpus, "--resume", "--result", str(result), env=env)
        self.assertEqual(out.returncode, 0, out.stderr)
        runs = self.runs(out.stdout)
        self.assertEqual(list(runs), ["js-status-1", "js-status-2", "ruby-status-1"])
        self.assertEqual(runs["js-status-1"]["resume"], "finished")
        self.assertEqual(runs["js-status-2"]["resume"], "resume 40 1")
        self.assertEqual(runs["js-status-2"]["afl_input"], "-")
        self.assertEqual(runs["js-status-2"]["afl_seconds"], "40")
        self.assertEqual(runs["ruby-status-1"]["resume"], "fresh")
        self.assertEqual(runs["ruby-status-1"]["afl_input"], f"{work}/seeds/ruby")
        self.assertEqual(runs["ruby-status-1"]["afl_seconds"], "60")
        self.assertEqual(runs["ruby-status-1"]["cpu"], "3")
        # A dry run changes no file
        self.assertEqual((result / "js-status-2" / "run.txt").read_text(encoding="utf-8"), stopped)

    def test_resume_plan_of_the_other_fuzzers(self) -> None:
        # A stopped Fuzzilli run goes on with --resume from its storage. A
        # stopped Nautilus run starts a new session for the time left and
        # keeps the stopped session. The times files give the fuzz time.
        work = self.dir / "work"
        result = self.dir / "result"
        runs_dir = work / "runs" / "S"
        write(result / "versions.txt", "mutator_commit: x\nwork_folder: runs/S\n")
        write(runs_dir / "js-fuzzilli" / "times.txt", "stop: running\nfuzz_seconds: 20\n")
        write(runs_dir / "js-nautilus" / "times.txt", "stop: signal\nfuzz_seconds: 35\n")
        write(runs_dir / "js-nautilus" / "times-1.txt", "stop: running\nfuzz_seconds: 5\n")
        write(runs_dir / "js-nautilus" / "workdir-1" / "outputs" / "signaled" / "SIGSEGV_1", "x")
        write(result / "js-fuzzilli" / "run.txt", "run: js-fuzzilli\nplanned_seconds: 60\nexit_code: 130\n")
        write(result / "js-nautilus" / "run.txt", "run: js-nautilus\nresumes: 1\nexit_code: 130\n")
        env = {"GM_WORK_DIR": str(work), "GM_PYTHON": sys.executable}
        out = self.plan("--runs", "js-fuzzilli,js-nautilus,ruby-nautilus", "--resume", "--result", str(result), env=env)
        self.assertEqual(out.returncode, 0, out.stderr)
        runs = self.runs(out.stdout)
        self.assertEqual(runs["js-fuzzilli"]["resume"], "resume 40 1")
        self.assertEqual(runs["js-fuzzilli"]["tool_seconds"], "40")
        self.assertEqual(runs["js-fuzzilli"]["tool_continue"], "fuzzilli --resume from its storage")
        self.assertEqual(runs["js-nautilus"]["resume"], "resume 20 2")
        self.assertEqual(runs["js-nautilus"]["tool_seconds"], "20")
        self.assertEqual(runs["js-nautilus"]["tool_continue"], "a new session; the stopped session stays as session 2")
        self.assertNotIn("afl_input", runs["js-nautilus"])
        self.assertEqual(runs["ruby-nautilus"]["resume"], "fresh")
        self.assertEqual(runs["ruby-nautilus"]["tool_seconds"], "60")
        # A dry run moves no file
        self.assertTrue((runs_dir / "js-nautilus" / "times.txt").is_file())
        self.assertFalse((runs_dir / "js-nautilus" / "times-2.txt").exists())

    def test_resume_plan_needs_the_work_folder(self) -> None:
        result = self.dir / "result"
        write(result / "versions.txt", "mutator_commit: x\n")
        env = {"GM_WORK_DIR": str(self.dir), "GM_PYTHON": sys.executable}
        out = self.plan("--runs", "ruby-status", "--resume", "--result", str(result), env=env)
        self.assertEqual(out.returncode, 1)
        self.assertIn("--resume: versions.txt has no work_folder line", out.stderr)
        # A volume without the work folder (for example another volume)
        # would start each run again and remove its result
        write(result / "versions.txt", "mutator_commit: x\nwork_folder: runs/S\n")
        write(result / "ruby-status" / "run.txt", "run: ruby-status\nexit_code: 0\nfinished: yes\n")
        out = self.plan("--runs", "ruby-status", "--resume", "--result", str(result), env=env)
        self.assertEqual(out.returncode, 1)
        self.assertIn("--resume: the volume has no work folder runs/S", out.stderr)

    def test_errors(self) -> None:
        cases = [
            (["--runs", "ruby-status", "--repeat", "0"], "--repeat must be a whole number greater than 0"),
            (
                ["--runs", "js-status", "--repeat", "2", "--parallel", "js-status@1"],
                "--parallel has no CPU for js-status-1",
            ),
        ]
        for args, message in cases:
            with self.subTest(args=args):
                result = self.plan(*args)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(message, result.stderr)


# A fake Python for in-container.sh (GM_PYTHON). It logs each call. It makes
# the seed downloads from FAKE_FIXTURES, and it replaces the steps that run a
# target, and the campaign report. Each other call goes to the real Python
# (FAKE_REAL_PYTHON). A replay of a corpus writes the names of its files to
# corpus.txt.
FAKE_PYTHON = """#!/bin/sh
echo "$*" >> "$FAKE_PY_LOG"
case "$2 $3" in
  "grammar_mutator.seeds.javascript fetch")
    mkdir -p "$4/seeds"
    cp -R "$FAKE_FIXTURES/js-fetch/." "$4/seeds/"
    cp "$FAKE_FIXTURES/shims.js" "$4/shims.js"
    exit 0 ;;
  "grammar_mutator.seeds.ruby fetch")
    mkdir -p "$6/seeds"
    cp -R "$FAKE_FIXTURES/ruby-fetch/." "$6/seeds/"
    exit 0 ;;
  "grammar_mutator.campaign.validity classify") : > "$6"; exit 0 ;;
  "grammar_mutator.campaign.validity report") exit 0 ;;
  "grammar_mutator.coverage.replay run") ls "$4" > "$5/corpus.txt"; exit 0 ;;
  "grammar_mutator.coverage.replay summary") exit 0 ;;
  "grammar_mutator.campaign.report "*) exit 0 ;;
esac
exec "$FAKE_REAL_PYTHON" "$@"
"""


# The file of standard texts of JavaScript of InContainerSeedsTest
STANDARD_TEXTS = {"<StringLiteral>": ['"NFC"', '"\u00e9"'], "<RegularExpressionLiteral>": ["/\\p{Lu}/u"]}
STANDARD_COUNTS = ["<StringLiteral>=2", "<RegularExpressionLiteral>=1"]

# The small seed sets of InContainerSeedsTest. Each set has a seed whose name
# comes first but whose content hash is the highest, so that a subset by name
# differs from the subset by hash.
SUBSET_JS = {"a.js": "a", "b.js": "c", "c.js": "b", "d.js": "same"}
SUBSET_QJS = ("a.js", "b.js", "c.js")
SUBSET_RUBY = {"a.rb": "a", "b.rb": "c", "c.rb": "b"}
SUBSET_GENERATED = {"0": "x = 1\n", "1": "y = 2\n", "2": "z = 3\n"}


@unittest.skipUnless(
    sys.platform.startswith("linux") and bash_has_maps(), "in-container.sh needs Linux and bash 4 or later"
)
class InContainerSeedsTest(TempDirTest):
    """The seed steps and the target dictionary of in-container.sh, with a
    fake Python and small seed sets in place of the downloads and of the
    committed sets."""

    def setUp(self) -> None:
        super().setUp()
        fixtures = self.dir / "fixtures"
        for name, text in SUBSET_JS.items():
            write(fixtures / "js-fetch" / "suite" / name, text)
        write(fixtures / "shims.js", "var print;\n")
        for name, text in SUBSET_RUBY.items():
            write(fixtures / "ruby-fetch" / "test" / name, text)
        tools = self.dir / "tools"
        write(tools / "platform.sh", "#!/bin/sh\necho 'os: test'\n")
        (tools / "platform.sh").chmod(0o755)
        write(tools / "seeds" / "javascript.txt", "".join(f"{name}\n" for name in SUBSET_JS))
        write(tools / "seeds" / "quickjs.txt", "".join(f"{name}\n" for name in SUBSET_QJS))
        write(tools / "seeds" / "ruby.txt", "".join(f"{name}\n" for name in SUBSET_RUBY))
        for name, text in SUBSET_GENERATED.items():
            write(tools / "seeds" / "ruby-generated" / name, text)
        # The hashes of the full sets, as the campaign makes them
        sets = self.dir / "sets"
        collect.select_seeds(tools / "seeds" / "javascript.txt", fixtures / "js-fetch", sets / "js")
        collect.select_seeds(tools / "seeds" / "quickjs.txt", fixtures / "js-fetch", sets / "qjs")
        collect.select_seeds(tools / "seeds" / "ruby.txt", fixtures / "ruby-fetch", sets / "ruby")
        self.hashes = collect.seed_hashes(
            sets / "js", sets / "ruby", tools / "seeds" / "ruby-generated", fixtures / "shims.js", sets / "qjs"
        )
        write(tools / "seeds" / "hashes.txt", "".join(f"{k}: {v}\n" for k, v in self.hashes.items()))
        # The benchmark program of each validity target writes no output
        for build, grammar in (("gm-js", "javascript"), ("gm-ruby", "ruby")):
            bench = self.dir / "opt" / build / "src" / "benchmark" / f"benchmark-{grammar}"
            write(bench, "#!/bin/sh\necho 'outputs seeds=0'\n")
            bench.chmod(0o755)
        write(self.dir / "bin" / "python", FAKE_PYTHON)
        (self.dir / "bin" / "python").chmod(0o755)
        # The tree parse writes one tree for each seed, and afl-fuzz ends at
        # once
        parser = self.dir / "opt" / "gm-js" / "grammar_parser-javascript"
        write(parser, '#!/bin/sh\nmkdir -p "$2"\nfor f in "$1"/*; do echo tree > "$2/${f##*/}"; done\n')
        parser.chmod(0o755)
        write(self.dir / "tool-bin" / "afl-fuzz", "#!/bin/sh\nexit 0\n")
        (self.dir / "tool-bin" / "afl-fuzz").chmod(0o755)
        self.work = self.dir / "work"
        self.result = self.dir / "result"
        self.result.mkdir()

    def container(self, *args: str) -> list:
        """Run in-container.sh with ARGS. Return the calls of the fake Python."""
        result = self.run_container(*args)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return (self.dir / "python.log").read_text().splitlines()

    def test_v8_fuzzilli_run_without_d8_names_the_v8_build_it_needs(self) -> None:
        result = self.run_container("--runs", "v8-fuzzilli", "--seconds", "1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            "v8-fuzzilli needs d8 of Fuzzilli /opt/fuzzilli-targets/v8/d8: give run-campaign.sh a --v8-image"
            " with the build d8-fuzzilli (campaign/v8/build.sh)",
            result.stderr,
        )

    def run_container(self, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
        """Run in-container.sh with ARGS (and the variables ENV), and return the result."""
        extra = env or {}
        log = self.dir / "python.log"
        env = {k: v for k, v in os.environ.items() if not k.startswith("GM_")}
        env.update(
            GM_PYTHON=str(self.dir / "bin" / "python"),
            GM_WORK_DIR=str(self.work),
            GM_OPT=str(self.dir / "opt"),
            GM_TOOLS=str(self.dir / "tools"),
            FAKE_PY_LOG=str(log),
            FAKE_FIXTURES=str(self.dir / "fixtures"),
            FAKE_REAL_PYTHON=sys.executable,
            GM_AFL_TMP=str(self.dir / "afl-tmp"),
            PATH=f"{self.dir / 'tool-bin'}{os.pathsep}{os.environ['PATH']}",
        )
        env.update(extra)
        return subprocess.run(
            ["bash", str(CAMPAIGN_DIR / "in-container.sh"), "--result", str(self.result), *args],
            cwd=self.dir,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )

    def names(self, folder: Path) -> list:
        return sorted(p.name for p in folder.iterdir())

    def harness(self, name: str, data: bytes) -> None:
        """Write the status harness NAME, an executable ELF file with the
        bytes DATA in its .rodata section."""
        path = self.dir / "opt" / "harness" / name
        write(path, make_elf({".text": b"\x90", ".rodata": data}))
        path.chmod(0o755)

    def token_dict_files(self) -> None:
        """Add the status harnesses (strings of the engine), the grammar
        files that the dictionary reads, the file of standard texts of
        JavaScript, and a fake afl-fuzz that writes its command and its
        TOKEN_DICT to afl-fuzz.log."""
        opt = self.dir / "opt"
        # The ruby json is a keyword: "def" is no name. The harness holds one
        # name that is a keyword, and some that are not.
        self.harness("jerry-status", b"\x00Math\x00clz32\x00def\x00a b\x00Array\x00")
        self.harness("qjs-status", b"\x00Reflect\x00padStart\x00")
        self.harness("mruby-status", b"\x00each_with_index\x00empty?\x00Array\x00def\x00")
        grammar = {"<start>": [["def", "<x>"]], "<x>": [["x"]]}
        write(opt / "gm-ruby-g4" / "grammars" / "g4_grammar.json", json.dumps(grammar))
        # The JavaScript grammar has the keys of the standard texts
        grammar.update({"<StringLiteral>": [['"s"']], "<RegularExpressionLiteral>": [["/r/"]]})
        write(opt / "gm-js" / "grammars" / "g4_grammar.json", json.dumps(grammar))
        # The token keys of the JavaScript build: <start> is a rule, not a token
        token_keys = {"<x>": "X", "<StringLiteral>": "StringLiteral", "<RegularExpressionLiteral>": "Regex"}
        parse_map = {"version": PARSE_MAP_VERSION, "token_keys": token_keys, "kinds": {}}
        write(opt / "gm-js" / "grammars" / "g4_parse_map.json", json.dumps(parse_map))
        write(self.dir / "tools" / "standard-texts" / "javascript.json", json.dumps(STANDARD_TEXTS))
        # The json grammar has the name of a method as a terminal, the .g4
        # grammar has not
        write(opt / "gm-ruby" / "grammars" / "ruby.json", json.dumps({"<start>": [["def", "each_with_index"]]}))
        write(opt / "gm-ruby-g4" / "libgrammarmutator-ruby.so", "")
        afl = self.dir / "tool-bin" / "afl-fuzz"
        write(afl, '#!/bin/sh\necho "TOKEN_DICT=${TOKEN_DICT:-} $*" >> "$FAKE_AFL_LOG"\nexit 0\n')
        afl.chmod(0o755)
        os.environ["FAKE_AFL_LOG"] = str(self.dir / "afl-fuzz.log")
        self.addCleanup(os.environ.pop, "FAKE_AFL_LOG", None)

    def afl_calls(self) -> dict:
        """The calls of the fake afl-fuzz: the words of each call, by the
        name of its output folder (the run)."""
        calls = {}
        for line in (self.dir / "afl-fuzz.log").read_text().splitlines():
            words = line.split()
            calls[words[words.index("-o") + 1].rsplit("/", 1)[1]] = words
        return calls

    def test_token_dict_is_made_from_the_strings_of_the_harness(self) -> None:
        self.token_dict_files()
        self.container(
            "--runs", "js-custom,js-mixed,js-afl-dict", "--seconds", "1", "--ruby-grammar", "json",
            "--token-dict", "--mixed-dict",
        )  # fmt: skip
        (runs,) = (self.work / "runs").iterdir()
        folder = runs / "token-dict" / "js"
        # The names of the harness, without the keyword and the text with a
        # space, and the standard texts. The harness of QuickJS is not read:
        # no QuickJS run.
        self.assertEqual(
            json.loads((folder / "token-dict.json").read_text()),
            {"<Identifier>": ["Array", "Math", "clz32"], **STANDARD_TEXTS},
        )
        self.assertEqual(
            (folder / "make.txt").read_text().splitlines(), ["<Identifier>=3", *STANDARD_COUNTS, "names=6"]
        )
        # The AFL++ dictionary has the same texts
        self.assertEqual(
            afl_read((folder / "names.dict").read_text()),
            sorted([b"Array", b"Math", b"clz32", b'"NFC"', '"\u00e9"'.encode(), b"/\\p{Lu}/u"]),
        )
        self.assertEqual(self.names(runs / "token-dict"), ["js"])
        # One call of the tool for the target, for all its runs
        steps = [c for c in (self.dir / "python.log").read_text().splitlines() if "grammar.token_dict" in c]
        self.assertEqual(len(steps), 1, steps)
        self.assertIn(f"strings {self.dir}/opt/harness/jerry-status ", steps[0])
        self.assertIn(f" --parse-map {self.dir}/opt/gm-js/grammars/g4_parse_map.json ", steps[0])
        self.assertIn(f" --texts {self.dir}/tools/standard-texts/javascript.json ", steps[0])
        calls = self.afl_calls()
        self.assertEqual(calls["js-custom"][0], f"TOKEN_DICT={folder}/token-dict.json")
        self.assertEqual(calls["js-mixed"][0], f"TOKEN_DICT={folder}/token-dict.json")
        self.assertEqual(calls["js-afl-dict"][0], "TOKEN_DICT=")
        for name in ("js-mixed", "js-afl-dict"):
            words = calls[name]
            self.assertEqual(
                [words[i + 1] for i, word in enumerate(words) if word == "-x"],
                [f"{runs / name}/grammar.dict", f"{folder}/names.dict"],
            )
        self.assertNotIn("-x", calls["js-custom"])
        # The result of a run keeps the files and the counts
        run_txt = (self.result / "js-mixed" / "run.txt").read_text()
        self.assertIn(f"token_dict_texts: <Identifier>=3 {' '.join(STANDARD_COUNTS)}\n", run_txt)
        self.assertIn("names_dictionary_texts: 6\n", run_txt)
        self.assertEqual((self.result / "js-mixed" / "names.dict").read_text(), (folder / "names.dict").read_text())
        run_txt = (self.result / "js-afl-dict" / "run.txt").read_text()
        self.assertNotIn("token_dict_texts", run_txt)
        self.assertIn("names_dictionary_texts: 6\n", run_txt)

    def test_token_dict_of_a_ruby_run_has_both_keys(self) -> None:
        self.token_dict_files()
        self.container("--runs", "ruby-custom,ruby-mixed", "--seconds", "1", "--token-dict")
        (runs,) = (self.work / "runs").iterdir()
        folder = runs / "token-dict" / "ruby"
        self.assertEqual(
            json.loads((folder / "token-dict.json").read_text()),
            {"<IDENTIFIER__type>": ["each_with_index", "empty?"], "<CONSTANT__type>": ["Array"]},
        )
        self.assertEqual(
            (self.result / "ruby-custom" / "run.txt")
            .read_text()
            .count("token_dict_texts: <IDENTIFIER__type>=2 <CONSTANT__type>=1\n"),
            1,
        )
        self.assertEqual(self.afl_calls()["ruby-custom"][0], f"TOKEN_DICT={folder}/token-dict.json")
        # With the json grammar the mutator has no token key. Its terminals
        # are no names.
        shutil.rmtree(self.work / "runs")
        self.container("--runs", "ruby-custom,ruby-mixed", "--seconds", "1", "--token-dict", "--ruby-grammar", "json")
        (runs,) = (self.work / "runs").iterdir()
        written = json.loads((runs / "token-dict" / "ruby" / "token-dict.json").read_text())
        self.assertEqual(written["<IDENTIFIER__type>"], ["empty?"])
        calls = self.afl_calls()
        self.assertEqual(calls["ruby-custom"][0], "TOKEN_DICT=")
        self.assertEqual(calls["ruby-mixed"][0], "TOKEN_DICT=")
        self.assertIn("-x", calls["ruby-mixed"])
        self.assertNotIn("token_dict_texts", (self.result / "ruby-custom" / "run.txt").read_text())

    def test_token_dict_for_a_quickjs_run_reads_its_harness(self) -> None:
        self.token_dict_files()
        self.container(
            "--runs", "qjs-custom", "--seconds", "1", "--ruby-grammar", "json", "--token-dict"
        )  # fmt: skip
        (runs,) = (self.work / "runs").iterdir()
        folder = runs / "token-dict" / "qjs"
        self.assertEqual(
            json.loads((folder / "token-dict.json").read_text()),
            {"<Identifier>": ["Reflect", "padStart"], **STANDARD_TEXTS},
        )
        self.assertEqual(self.names(runs / "token-dict"), ["qjs"])

    def test_token_dict_that_no_run_uses_is_not_made(self) -> None:
        # The Ruby json grammar has no token key, so a Ruby mutator run
        # without a mixed run uses no dictionary: no harness, no files
        self.token_dict_files()
        (self.dir / "opt" / "harness" / "mruby-status").unlink()
        self.container("--runs", "ruby-custom", "--seconds", "1", "--token-dict", "--ruby-grammar", "json")
        (runs,) = (self.work / "runs").iterdir()
        self.assertFalse((runs / "token-dict").exists())
        self.assertEqual(self.afl_calls()["ruby-custom"][0], "TOKEN_DICT=")
        self.assertNotIn("token_dict_texts", (self.result / "ruby-custom" / "run.txt").read_text())

    def donor_files(self, answer: str = "snippet") -> None:
        """Add fake status harnesses that answer as the reflection script
        does, and a fake afl-fuzz that writes its DONOR_DIR and its command
        to afl-fuzz.log. Each harness writes its arguments to harness.log.
        ANSWER is "snippet" (one snippet that runs, one that throws), "none"
        (no candidate), or "silent" (no line, exit code 1). The candidate
        lines come only in the start that tests the candidates from 0, not
        in the start that counts them, and only in the mode of the calls
        (the other modes of the tool get no candidate)."""
        for name, code in (("jerry-status", "Math.abs(1);"), ("mruby-status", "[1].max")):
            tries = [
                f'@@TRY 0 {json.dumps(code)} "k"',
                "@@KEEP 0",
                f'@@TRY 1 {json.dumps(code + "x")} "k"',
                "@@THROW 1",
            ]
            body = {
                "snippet": "echo '@@POOL []'\n"
                "if ! grep -Eq 'REFLECT_MODE = .calls' \"$script\"; then\n"
                "  echo '@@CANDIDATES 0'\n"
                "else\n"
                "  if grep -Eq 'REFLECT_FROM = 0;?$' \"$script\"; then\n"
                + "".join(f"    echo '{line}'\n" for line in tries)
                + "  fi\n  echo '@@CANDIDATES 2'\nfi\necho '@@DONE'\n",
                "none": "echo '@@POOL []'\necho '@@CANDIDATES 0'\necho '@@DONE'\n",
                "silent": "exit 1\n",
            }[answer]
            body = "for script; do :; done\n" + body
            path = self.dir / "opt" / "harness" / name
            write(path, f'#!/bin/sh\necho "{name} $*" >> "$FAKE_HARNESS_LOG"\n{body}')
            path.chmod(0o755)
        # The grammars of the dictionaries of the AFL++ runs
        grammar = json.dumps({"<start>": [["def", "<x>"]], "<x>": [["x"]]})
        write(self.dir / "opt" / "gm-js" / "grammars" / "g4_grammar.json", grammar)
        write(self.dir / "opt" / "gm-ruby" / "grammars" / "ruby.json", grammar)
        afl = self.dir / "tool-bin" / "afl-fuzz"
        write(afl, '#!/bin/sh\necho "DONOR_DIR=${DONOR_DIR:-} $*" >> "$FAKE_AFL_LOG"\nexit 0\n')
        afl.chmod(0o755)
        for name, file in (("FAKE_AFL_LOG", "afl-fuzz.log"), ("FAKE_HARNESS_LOG", "harness.log")):
            os.environ[name] = str(self.dir / file)
            self.addCleanup(os.environ.pop, name, None)

    def test_donor_snippets_are_made_for_the_mutator_runs(self) -> None:
        self.donor_files()
        self.container(
            "--runs", "js-custom,js-mixed,js-afl-dict", "--seconds", "1", "--ruby-grammar", "json",
            "--donor-snippets",
        )  # fmt: skip
        (runs,) = (self.work / "runs").iterdir()
        folder = runs / "donor-snippets" / "js"
        # One target, made once by the reflection tool in the status harness,
        # with the prelude file of a fuzzing run
        self.assertEqual(self.names(runs / "donor-snippets"), ["js"])
        self.assertEqual((folder / "snippets" / "00000.js").read_text(), "Math.abs(1);\n")
        self.assertEqual(self.names(folder / "snippets"), ["00000.js"])
        # Three starts: one counts the candidates, one tests them, and one
        # counts the operator candidates (none)
        harness = (self.dir / "harness.log").read_text().splitlines()
        self.assertEqual(len(harness), 3, harness)
        words = harness[0].split()
        self.assertEqual(words[:2], ["jerry-status", f"{self.work}/seeds/shims.js"])
        self.assertTrue(words[2].endswith("/step.js"), words)
        steps = [c for c in (self.dir / "python.log").read_text().splitlines() if "donors.reflect" in c]
        self.assertEqual(len(steps), 1, steps)
        summary = json.loads((folder / "summary.json").read_text())
        self.assertEqual((summary["candidates"], summary["snippets"]), (2, 1))
        # Each mutator run gets the folder, the AFL++ run does not
        calls = self.afl_calls()
        self.assertEqual(calls["js-custom"][0], f"DONOR_DIR={folder}/snippets")
        self.assertEqual(calls["js-mixed"][0], f"DONOR_DIR={folder}/snippets")
        self.assertEqual(calls["js-afl-dict"][0], "DONOR_DIR=")
        # The result folder keeps the snippets, the summary, and the counts
        with tarfile.open(self.result / "donor-snippets-js.tar.gz") as archive:
            self.assertEqual(sorted(archive.getnames()), ["snippets", "snippets/00000.js"])
        self.assertEqual(json.loads((self.result / "donor-snippets-js.json").read_text()), summary)
        self.assertIn("donor_snippets_js: 1\n", (self.result / "versions.txt").read_text())
        self.assertIn("donor_snippets: 1\n", (self.result / "js-custom" / "run.txt").read_text())
        self.assertNotIn("donor_snippets", (self.result / "js-afl-dict" / "run.txt").read_text())

    def test_donor_snippets_only_for_the_targets_of_mutator_runs(self) -> None:
        # A Ruby AFL++ run uses no snippets, so only the JavaScript target
        # gets them
        self.donor_files()
        self.container("--runs", "js-status,ruby-afl-dict", "--seconds", "1", "--donor-snippets")
        (runs,) = (self.work / "runs").iterdir()
        self.assertEqual(self.names(runs / "donor-snippets"), ["js"])
        self.assertEqual(self.afl_calls()["ruby-afl-dict"][0], "DONOR_DIR=")
        self.assertFalse((self.result / "donor-snippets-ruby.tar.gz").exists())

    def test_failed_donor_snippets_stop_the_campaign(self) -> None:
        # A harness that gives no line, and a harness that gives no snippet,
        # stop the campaign before any run
        for answer, message in (
            ("silent", "js: the donor snippets failed"),
            ("none", "js: the donor snippets tool made no snippet"),
        ):
            with self.subTest(answer=answer):
                self.donor_files(answer)
                shutil.rmtree(self.work, ignore_errors=True)
                result = self.run_container("--runs", "js-status", "--seconds", "1", "--donor-snippets")
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(message, result.stderr)
                self.assertFalse((self.dir / "afl-fuzz.log").exists())
                self.assertFalse((self.result / "js-status").exists())
                self.assertNotIn("donor_snippets_js", (self.result / "versions.txt").read_text())

    def test_resume_writes_a_missing_donor_snippets_line(self) -> None:
        # A stop after make.txt and before the line of versions.txt: the
        # resume writes the line once
        self.donor_files()
        args = ("--runs", "ruby-custom", "--seconds", "1", "--donor-snippets")
        self.container(*args)
        versions = self.result / "versions.txt"
        versions.write_text(versions.read_text().replace("donor_snippets_ruby: 1\n", ""))
        self.container(*args, "--resume")
        self.assertEqual(versions.read_text().count("donor_snippets_ruby: 1\n"), 1)
        self.assertEqual(len((self.dir / "harness.log").read_text().splitlines()), 2)

    def test_resume_uses_the_donor_snippets_of_the_stopped_campaign(self) -> None:
        self.donor_files()
        args = ("--runs", "ruby-custom", "--seconds", "1", "--donor-snippets")
        self.container(*args)
        (runs,) = (self.work / "runs").iterdir()
        folder = runs / "donor-snippets" / "ruby"
        self.assertEqual((folder / "snippets" / "00000.rb").read_text(), "[1].max\n")
        # The run did not end: it starts again in the resume
        (runs / "ruby-custom" / "finished").unlink()
        run_txt = self.result / "ruby-custom" / "run.txt"
        run_txt.write_text(run_txt.read_text().replace("finished: yes\n", ""))
        (self.dir / "afl-fuzz.log").unlink()
        self.container(*args, "--resume")
        self.assertEqual(len((self.dir / "harness.log").read_text().splitlines()), 2)
        self.assertEqual(self.afl_calls()["ruby-custom"][0], f"DONOR_DIR={folder}/snippets")
        self.assertEqual((self.result / "versions.txt").read_text().count("donor_snippets_ruby: 1\n"), 1)

    def test_token_dict_without_a_status_harness_stops(self) -> None:
        self.token_dict_files()
        (self.dir / "opt" / "harness" / "jerry-status").unlink()
        result = self.run_container("--runs", "js-custom", "--seconds", "1", "--ruby-grammar", "json", "--token-dict")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(f"js-custom needs the harness {self.dir}/opt/harness/jerry-status", result.stderr)
        self.assertFalse((self.dir / "afl-fuzz.log").exists())

    def test_token_dict_without_a_name_stops_the_campaign(self) -> None:
        # A harness without a name makes an empty dictionary: no run starts
        self.token_dict_files()
        self.harness("jerry-status", b"\x00def\x00a b\x00")
        result = self.run_container("--runs", "js-custom", "--seconds", "1", "--ruby-grammar", "json", "--token-dict")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("no text of the binary matches the pattern of <Identifier>", result.stdout + result.stderr)
        self.assertIn("in-container.sh: js: the dictionary of the target failed", result.stderr)
        self.assertFalse((self.dir / "afl-fuzz.log").exists())

    def test_a_bad_file_of_standard_texts_stops_the_campaign(self) -> None:
        # A key that the grammar does not have, and a rule of the grammar
        # that is not a token key of the build
        for key in ("<Number>", "<start>"):
            with self.subTest(key=key):
                self.token_dict_files()
                shutil.rmtree(self.work, ignore_errors=True)
                write(self.dir / "tools" / "standard-texts" / "javascript.json", json.dumps({key: ["1"]}))
                result = self.run_container(
                    "--runs", "js-custom", "--seconds", "1", "--ruby-grammar", "json", "--token-dict"
                )  # fmt: skip
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(f'javascript.json: the grammar has no token type "{key}"', result.stdout + result.stderr)
                self.assertIn("in-container.sh: js: the dictionary of the target failed", result.stderr)
                self.assertFalse((self.dir / "afl-fuzz.log").exists())

    def test_versions_record_the_no_det_options(self) -> None:
        self.token_dict_files()
        for options, mixed, afl_dict in (
            ([], "no", "no"),
            (["--mixed-no-det"], "yes", "no"),
            (["--afl-dict-no-det"], "no", "yes"),
            (["--mixed-no-det", "--afl-dict-no-det"], "yes", "yes"),
        ):
            with self.subTest(options=options):
                (self.result / "versions.txt").unlink(missing_ok=True)
                self.container("--runs", "js-mixed,js-afl-dict", "--seconds", "1", "--ruby-grammar", "json", *options)
                lines = (self.result / "versions.txt").read_text().splitlines()
                self.assertIn(f"mixed_no_det: {mixed}", lines)
                self.assertIn(f"afl_dict_no_det: {afl_dict}", lines)

    def test_versions_record_the_engine_build(self) -> None:
        self.token_dict_files()
        triage = self.dir / "triage"
        harness = triage / "bug" / "jerryscript-upstream" / "jerry-status"
        write(harness, "#!/bin/sh\nexit 0\n")
        harness.chmod(0o755)
        write(
            triage / "versions.txt",
            "jerryscript-campaign: v3.0.0\njerryscript-upstream: abc123\nmruby-upstream: def456\n",
        )
        result = self.run_container(
            "--runs", "js-mixed", "--seconds", "1", "--ruby-grammar", "json", "--harness", "status",
            "--engine-build", "upstream", env={"GM_TRIAGE": str(triage)},
        )  # fmt: skip
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lines = (self.result / "versions.txt").read_text().splitlines()
        self.assertIn("engine_build: upstream", lines)
        self.assertIn("jerryscript-upstream: abc123", lines)
        self.assertIn("mruby-upstream: def456", lines)
        self.assertNotIn("jerryscript-campaign: v3.0.0", lines)

    def test_without_token_dict_the_runs_have_no_dictionary_of_names(self) -> None:
        self.token_dict_files()
        self.container("--runs", "js-custom,js-mixed", "--seconds", "1", "--ruby-grammar", "json")
        (runs,) = (self.work / "runs").iterdir()
        self.assertFalse((runs / "token-dict").exists())
        calls = self.afl_calls()
        self.assertEqual({words[0] for words in calls.values()}, {"TOKEN_DICT="})
        self.assertNotIn("-x", calls["js-mixed"])
        self.assertNotIn("token_dict", (self.result / "js-custom" / "run.txt").read_text())

    def test_seed_count_cuts_the_seed_folders(self) -> None:
        calls = self.container("--validity", "--ruby-grammar", "json", "--seed-count", "2")
        # The check of the committed sets sees the full sets. The cut of each
        # seed folder of a target comes after it.
        steps = [c.split()[2:4] for c in calls if c.startswith("-m grammar_mutator.campaign.collect ")]
        check = steps.index(["check-hashes", str(self.dir / "tools" / "seeds" / "hashes.txt")])
        seeds = self.work / "seeds"
        cuts = [(i, step[1]) for i, step in enumerate(steps) if step[0] == "subset"]
        self.assertEqual(sorted(path for _, path in cuts), [str(seeds / t) for t in ("js", "qjs", "ruby")])
        self.assertTrue(all(i > check for i, _ in cuts), steps)
        # The two seeds with the lowest content hashes
        self.assertEqual(self.names(seeds / "js"), ["b.js", "d.js"])
        self.assertEqual(self.names(seeds / "qjs"), ["b.js", "c.js"])
        self.assertEqual(self.names(seeds / "ruby"), ["b.rb", "c.rb"])
        # The tree parse and the FuzzIL compile read both subsets
        self.assertEqual(self.names(seeds / "js-qjs"), ["b.js", "c.js", "d.js"])
        # The sets of the hash check stay whole
        self.assertEqual(len(self.names(seeds / "ruby-mruby")), 3)
        # The sample of 50 seeds of the validity check is the whole subset
        (stamp,) = (self.work / "validity").iterdir()
        for target in ("js", "qjs", "ruby"):
            self.assertEqual(self.names(stamp / target / "seeds"), self.names(seeds / target))
        # The versions of the result keep the hashes of the full sets
        versions = (self.result / "versions.txt").read_text()
        self.assertIn(f"seeds_javascript_sha256: {self.hashes['seeds_javascript_sha256']}\n", versions)

    def test_seed_max_bytes_cuts_the_seed_folders_and_records_the_left_out_seeds(self) -> None:
        # d.js (4 bytes) is the only seed over 1 byte; the QuickJS set and
        # the Ruby set have none
        calls = self.container("--validity", "--ruby-grammar", "json", "--seed-max-bytes", "1")
        steps = [c.split()[2:4] for c in calls if c.startswith("-m grammar_mutator.campaign.collect ")]
        check = steps.index(["check-hashes", str(self.dir / "tools" / "seeds" / "hashes.txt")])
        seeds = self.work / "seeds"
        cuts = [(i, step[1]) for i, step in enumerate(steps) if step[0] == "subset"]
        self.assertEqual(sorted(path for _, path in cuts), [str(seeds / t) for t in ("js", "qjs", "ruby")])
        self.assertTrue(all(i > check for i, _ in cuts), steps)
        self.assertEqual(self.names(seeds / "js"), ["a.js", "b.js", "c.js"])
        self.assertEqual(self.names(seeds / "qjs"), ["a.js", "b.js", "c.js"])
        self.assertEqual(self.names(seeds / "ruby"), ["a.rb", "b.rb", "c.rb"])
        # The tree parse and the FuzzIL compile read the folder of both
        # subsets, as with --seed-count
        self.assertEqual(self.names(seeds / "js-qjs"), ["a.js", "b.js", "c.js"])
        # The record: the names of the left-out seeds of each target
        self.assertEqual((self.result / "seeds-left-out.txt").read_text(), "js/d.js\n")
        versions = (self.result / "versions.txt").read_text()
        self.assertIn("seed_left_out: js=1 qjs=0 ruby=0\n", versions)
        # The sample of the validity check is the whole limited set
        (stamp,) = (self.work / "validity").iterdir()
        self.assertEqual(self.names(stamp / "js" / "seeds"), ["a.js", "b.js", "c.js"])
        # The hashes of the full sets stay
        self.assertIn(f"seeds_javascript_sha256: {self.hashes['seeds_javascript_sha256']}\n", versions)

    def test_seed_max_bytes_applies_before_seed_count(self) -> None:
        # Without the limit, the two seeds with the lowest hashes are b.js
        # and d.js. With it, d.js is out, and the place goes to the next.
        self.container("--validity", "--ruby-grammar", "json", "--seed-count", "2", "--seed-max-bytes", "1")
        seeds = self.work / "seeds"
        self.assertEqual(self.names(seeds / "js"), ["b.js", "c.js"])
        self.assertEqual((self.result / "seeds-left-out.txt").read_text(), "js/d.js\n")
        self.assertIn("seed_left_out: js=1 qjs=0 ruby=0\n", (self.result / "versions.txt").read_text())

    def test_without_seed_max_bytes_nothing_is_recorded(self) -> None:
        self.container("--validity", "--ruby-grammar", "json", "--seed-count", "2")
        self.assertFalse((self.result / "seeds-left-out.txt").exists())
        self.assertNotIn("seed_left_out", (self.result / "versions.txt").read_text())

    def test_seed_max_bytes_that_leaves_no_seed_stops_with_no_record(self) -> None:
        # Make every JavaScript seed 3 bytes or more, with new hashes
        fixtures = self.dir / "fixtures"
        tools = self.dir / "tools"
        for name, text in SUBSET_JS.items():
            write(fixtures / "js-fetch" / "suite" / name, text + "xx")
        sets = self.dir / "sets2"
        collect.select_seeds(tools / "seeds" / "javascript.txt", fixtures / "js-fetch", sets / "js")
        collect.select_seeds(tools / "seeds" / "quickjs.txt", fixtures / "js-fetch", sets / "qjs")
        collect.select_seeds(tools / "seeds" / "ruby.txt", fixtures / "ruby-fetch", sets / "ruby")
        hashes = collect.seed_hashes(
            sets / "js", sets / "ruby", tools / "seeds" / "ruby-generated", fixtures / "shims.js", sets / "qjs"
        )
        write(tools / "seeds" / "hashes.txt", "".join(f"{k}: {v}\n" for k, v in hashes.items()))
        result = self.run_container("--validity", "--ruby-grammar", "json", "--seed-max-bytes", "2")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("js: the size limit of 2 bytes leaves no seed", result.stdout + result.stderr)
        self.assertFalse((self.result / "seeds-left-out.txt").exists())

    def test_another_failure_of_the_cut_gives_only_the_message_of_collect(self) -> None:
        # A file where the subset folder goes makes collect subset fail, not
        # for a limit. With --seed-count only, the output has no size limit.
        write(self.work / "seeds" / "js.subset", "in the way")
        result = self.run_container("--validity", "--ruby-grammar", "json", "--seed-count", "2")
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        self.assertIn("collect.py: ", output)
        self.assertNotIn("size limit", output)
        self.assertNotIn("leaves no seed", output)

    def test_replay_profiles_the_limited_seeds(self) -> None:
        campaign = self.dir / "campaign"
        write(campaign / "versions.txt", "".join(f"{k}: {v}\n" for k, v in self.hashes.items()))
        write_queue_archive(campaign / "js-custom" / "queue.tar.gz")
        self.container("--replay", str(campaign), "--ruby-grammar", "json", "--seed-max-bytes", "1")
        self.assertEqual((self.result / "seeds-js" / "corpus.txt").read_text().split(), ["a.js", "b.js", "c.js"])

    def upstream_sets(self, qjs: tuple, v8: tuple, wrong_hash: bool = False) -> None:
        """Write the seed sets of the upstream builds (the lists QJS and V8)
        and their hashes, as the campaign makes them. WRONG_HASH gives a
        wrong hash of the V8 set."""
        tools = self.dir / "tools" / "seeds"
        write(tools / "quickjs-upstream.txt", "".join(f"{name}\n" for name in qjs))
        write(tools / "v8-upstream.txt", "".join(f"{name}\n" for name in v8))
        sets = self.dir / "upstream-sets"
        collect.select_seeds(tools / "quickjs-upstream.txt", self.dir / "fixtures" / "js-fetch", sets / "qjs")
        collect.select_seeds(tools / "v8-upstream.txt", self.dir / "fixtures" / "js-fetch", sets / "v8")
        v8_sha = "0" * 64 if wrong_hash else collect.seed_sha(sets / "v8")
        write(
            tools / "hashes-upstream.txt",
            f"seeds_quickjs_upstream_sha256: {collect.seed_sha(sets / 'qjs')}\nseeds_v8_upstream_sha256: {v8_sha}\n",
        )

    def bug_lane(self, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
        """Run a qjs-status run and a v8-status run of the bug lane with ARGS (and the variables ENV)."""
        triage = self.dir / "triage"
        for harness in ("quickjs-upstream/qjs-status", "v8-upstream/v8-status"):
            write(triage / "bug" / harness, "#!/bin/sh\nexit 0\n")
            (triage / "bug" / harness).chmod(0o755)
        return self.run_container(
            "--runs", "qjs-status,v8-status", "--seconds", "1", "--ruby-grammar", "json", "--harness", "status",
            "--engine-build", "upstream", *args, env={"GM_TRIAGE": str(triage), **(env or {})},
        )  # fmt: skip

    def test_v8_flags_that_v8_does_not_take_stop_the_campaign(self) -> None:
        # V8 prints an error for an unknown flag and ignores it: the check
        # before the runs stops the campaign
        triage = self.dir / "triage"
        v8 = triage / "bug" / "v8-upstream" / "v8-status"
        write(
            v8,
            '#!/bin/sh\ncase " $GM_V8_FLAGS " in *" --bogus "*) echo "Error: unrecognized flag --bogus" >&2 ;; esac\n'
            "exit 0\n",
        )
        v8.chmod(0o755)
        log = self.dir / "afl-env.log"
        afl = self.dir / "tool-bin" / "afl-fuzz"
        write(afl, '#!/bin/sh\necho "$*" >> "$FAKE_ENV_LOG"\nexit 0\n')
        afl.chmod(0o755)
        result = self.run_container(
            "--runs", "v8-status", "--seconds", "1", "--ruby-grammar", "json", "--harness", "status",
            "--engine-build", "upstream", "--v8-flags", "--turbolev,--bogus",
            env={"GM_TRIAGE": str(triage), "FAKE_ENV_LOG": str(log)},
        )  # fmt: skip
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn(
            "--v8-flags: V8 does not take --turbolev --bogus (Error: unrecognized flag --bogus)", result.stderr
        )
        self.assertFalse(log.exists())

    def test_v8_flags_reach_the_donor_reflection(self) -> None:
        self.donor_files()
        triage = self.dir / "triage"
        jerry = (self.dir / "opt" / "harness" / "jerry-status").read_text()
        v8 = triage / "bug" / "v8-upstream" / "v8-status"
        write(v8, jerry.replace('echo "jerry-status $*"', 'echo "v8-status [${GM_V8_FLAGS:-}] $*"'))
        v8.chmod(0o755)
        result = self.run_container(
            "--runs", "v8-status", "--seconds", "1", "--ruby-grammar", "json", "--harness", "status",
            "--engine-build", "upstream", "--donor-snippets", "--v8-flags", "--turbolev",
            env={"GM_TRIAGE": str(triage)},
        )  # fmt: skip
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lines = [line for line in (self.dir / "harness.log").read_text().splitlines() if line.startswith("v8-status")]
        self.assertGreater(len(lines), 1, lines)
        self.assertTrue(all(line.startswith("v8-status [--turbolev] ") for line in lines), lines)

    def test_v8_flags_are_the_variable_of_the_v8_runs(self) -> None:
        log = self.dir / "afl-env.log"
        afl = self.dir / "tool-bin" / "afl-fuzz"
        write(afl, '#!/bin/sh\necho "[${GM_V8_FLAGS:-}] $*" >> "$FAKE_ENV_LOG"\nexit 0\n')
        afl.chmod(0o755)
        result = self.bug_lane("--v8-flags", "--turbolev,--no-lazy-feedback-allocation", env={"FAKE_ENV_LOG": str(log)})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        flags = {
            line.split(" -o ")[1].split()[0].rsplit("/", 1)[1]: line.split("]")[0][1:]
            for line in log.read_text().splitlines()
        }
        self.assertEqual(flags, {"v8-status": "--turbolev --no-lazy-feedback-allocation", "qjs-status": ""})
        self.assertIn(
            "v8_flags: --turbolev --no-lazy-feedback-allocation\n", (self.result / "v8-status" / "run.txt").read_text()
        )
        self.assertNotIn("v8_flags", (self.result / "qjs-status" / "run.txt").read_text())

    def test_upstream_seed_sets_replace_the_quickjs_set_and_give_v8_its_set(self) -> None:
        # e.js is in the V8 set only: no other set holds it
        write(self.dir / "fixtures" / "js-fetch" / "suite" / "e.js", "e")
        self.upstream_sets(qjs=("c.js", "d.js"), v8=("a.js", "d.js", "e.js"))
        result = self.bug_lane("--upstream-seed-sets")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        seeds = self.work / "seeds"
        self.assertEqual(self.names(seeds / "qjs"), ["c.js", "d.js"])
        self.assertEqual(self.names(seeds / "v8"), ["a.js", "d.js", "e.js"])
        # The JavaScript set stays the committed set
        self.assertEqual(self.names(seeds / "js"), sorted(SUBSET_JS))
        # The tree parse reads all three sets, and each run gets the trees of its set
        self.assertEqual(self.names(seeds / "js-qjs"), [*sorted(SUBSET_JS), "e.js"])
        (runs,) = (self.work / "runs").iterdir()
        self.assertEqual(self.names(runs / "qjs-status" / "default" / "trees"), ["c.js", "d.js"])
        self.assertEqual(self.names(runs / "v8-status" / "default" / "trees"), ["a.js", "d.js", "e.js"])
        versions = (self.result / "versions.txt").read_text()
        self.assertIn("upstream_seed_sets: yes\n", versions)
        self.assertIn(f"seeds_v8_upstream_sha256: {collect.seed_sha(seeds / 'v8')}\n", versions)
        # The committed JavaScript and Ruby sets keep their check
        self.assertIn(f"seeds_javascript_sha256: {self.hashes['seeds_javascript_sha256']}\n", versions)

    def test_seed_count_and_size_limit_cut_the_v8_set(self) -> None:
        write(self.dir / "fixtures" / "js-fetch" / "suite" / "e.js", "a long seed")
        self.upstream_sets(qjs=("c.js", "d.js"), v8=("a.js", "d.js", "e.js"))
        result = self.bug_lane("--upstream-seed-sets", "--seed-count", "1", "--seed-max-bytes", "5")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # e.js is over the size limit, and the count keeps one of the others
        self.assertEqual(len(self.names(self.work / "seeds" / "v8")), 1)
        self.assertNotIn("e.js", self.names(self.work / "seeds" / "v8"))
        self.assertIn("v8/e.js", (self.result / "seeds-left-out.txt").read_text().split())
        self.assertRegex((self.result / "versions.txt").read_text(), r"seed_left_out: .* v8=1\n")

    def test_upstream_seed_sets_with_other_content_stop_the_campaign(self) -> None:
        self.upstream_sets(qjs=("c.js",), v8=("a.js",), wrong_hash=True)
        result = self.bug_lane("--upstream-seed-sets")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("the seeds are not the upstream seed sets (seeds_v8_upstream_sha256)", result.stderr)
        self.assertFalse((self.work / "runs").exists() and any((self.work / "runs").iterdir()))

    def test_without_upstream_seed_sets_the_bug_lane_has_the_committed_sets(self) -> None:
        self.upstream_sets(qjs=("c.js",), v8=("a.js",))
        result = self.bug_lane()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.names(self.work / "seeds" / "qjs"), sorted(SUBSET_QJS))
        self.assertFalse((self.work / "seeds" / "v8").exists())
        self.assertIn("upstream_seed_sets: no\n", (self.result / "versions.txt").read_text())

    def test_without_seed_count_the_seed_folders_stay_whole(self) -> None:
        calls = self.container("--validity", "--ruby-grammar", "json")
        self.assertFalse([c for c in calls if " collect subset " in f" {c} "])
        self.assertEqual(self.names(self.work / "seeds" / "js"), sorted(SUBSET_JS))
        # The tree parse and the FuzzIL compile read the JavaScript set, as
        # before the option
        self.assertFalse((self.work / "seeds" / "js-qjs").exists())

    def replay_seed_subset(self, versions: str = "") -> list:
        """Replay a campaign with one js-custom queue and --seed-count 2. Return the calls of the fake Python.

        VERSIONS is more lines of the versions.txt of the campaign.
        """
        campaign = self.dir / "campaign"
        write(campaign / "versions.txt", "".join(f"{k}: {v}\n" for k, v in self.hashes.items()) + versions)
        write_queue_archive(campaign / "js-custom" / "queue.tar.gz")
        return self.container("--replay", str(campaign), "--ruby-grammar", "json", "--seed-count", "2")

    def test_replay_profiles_the_seed_subset(self) -> None:
        self.replay_seed_subset()
        # The check of the seeds of the campaign sees the full sets, and the
        # seed profile comes from the subset
        self.assertEqual((self.result / "seeds-js" / "corpus.txt").read_text().split(), ["b.js", "d.js"])
        self.assertEqual((self.result / "js-custom" / "corpus.txt").read_text().split(), ["id:000000"])

    def test_container_replay_of_a_seed_subset_is_strict_with_the_campaign_time_limit(self) -> None:
        # The path from in-container.sh on. run-campaign.sh reads seed_count
        # of the result folder and gives --seed-count to the container (see
        # RunCampaignReplayTest). The container reads afl_timeout_ms itself.
        # Both replay calls (the seed subset and the queue) get the strict
        # options and 5 times the afl-fuzz -t of the campaign.
        calls = self.replay_seed_subset("afl_timeout_ms: 2000\n")
        replays = [call.split() for call in calls if call.startswith("-m grammar_mutator.coverage.replay run ")]
        self.assertEqual(len(replays), 2, replays)
        self.assertEqual(replays[0][3], str(self.work / "seeds" / "js"))
        options = (
            "--exclude /opt/coverage/jerryscript/exclude.txt --exclude-strict -- /opt/coverage/jerryscript/jerry-status"
        )
        for words in replays:
            with self.subTest(corpus=words[3]):
                call = f" {' '.join(words)} "
                self.assertIn(" --timeout-ms 10000 ", call)
                self.assertIn(f" {options} ", call)

    def test_tree_parse_and_compile_get_the_quickjs_seeds_of_a_subset(self) -> None:
        # The subset of the QuickJS set can hold a seed that the JavaScript
        # subset does not hold
        seeds = self.dir / "seeds"
        write(seeds / "js" / "a.js", "a")
        write(seeds / "js" / "b.js", "b")
        write(seeds / "qjs" / "b.js", "b")
        write(seeds / "qjs" / "c.js", "c")
        dest = self.dir / "both"
        write(dest / "old.js", "old")
        result = subprocess.run(
            [
                "bash",
                "-c",
                f'. "$1"; SEEDS="{seeds}"; js_qjs_seeds "{dest}"',
                "bash",
                str(CAMPAIGN_DIR / "in-container.sh"),
            ],
            env=dict(os.environ, GM_FUNCTIONS_ONLY="1"),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        # No warning in the campaign log (cp -n warns with coreutils 9.4)
        self.assertEqual(result.stderr, "")
        self.assertEqual(self.names(dest), ["a.js", "b.js", "c.js"])

    def test_resume_removes_a_broken_fast_resume_file(self) -> None:
        # A stop of the VM (a spot VM) can end afl-fuzz in the middle of
        # fastresume.bin. Then the resume stops with "Short read from
        # trace_mini". A whole file stays; a cut file goes, and AFL++
        # calibrates the queue again.
        whole = self.dir / "whole" / "default" / "fastresume.bin"
        cut = self.dir / "cut" / "default" / "fastresume.bin"
        data = gzip.compress(b"x" * 100000)
        write(whole, "")
        whole.write_bytes(data)
        write(cut, "")
        cut.write_bytes(data[: len(data) // 2])
        calls = "; ".join(
            f'drop_broken_fastresume "{folder}"'
            for folder in (whole.parent.parent, cut.parent.parent, self.dir / "none")
        )
        result = subprocess.run(
            [
                "bash",
                "-c",
                f'. "$1"; {calls}',
                "bash",
                str(CAMPAIGN_DIR / "in-container.sh"),
            ],
            env=dict(os.environ, GM_FUNCTIONS_ONLY="1"),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(whole.is_file())
        self.assertFalse(cut.exists())
        self.assertIn(f"{cut} is cut short: AFL++ calibrates the queue again", result.stdout)

    def test_v8_run_gets_the_trees_of_its_seeds(self) -> None:
        triage = self.dir / "triage"
        harness = triage / "bug" / "v8-upstream" / "v8-status"
        write(harness, "#!/bin/sh\nexit 0\n")
        harness.chmod(0o755)
        result = self.run_container(
            "--runs", "v8-status", "--seconds", "1", "--ruby-grammar", "json", "--harness", "status",
            "--engine-build", "upstream", env={"GM_TRIAGE": str(triage)},
        )  # fmt: skip
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (runs,) = (self.work / "runs").iterdir()
        self.assertEqual(self.names(runs / "v8-status" / "default" / "trees"), sorted(SUBSET_JS))
        self.assertIn(f"seed_trees: {len(SUBSET_JS)}\n", (self.result / "v8-status" / "run.txt").read_text())

    def test_js_run_gets_only_the_trees_of_the_js_subset(self) -> None:
        self.container("--runs", "js-custom", "--seconds", "1", "--ruby-grammar", "json", "--seed-count", "2")
        (runs,) = (self.work / "runs").iterdir()
        # The parse reads both subsets, and the run gets only its own trees
        self.assertEqual(self.names(runs / "js-trees"), ["b.js", "c.js", "d.js"])
        self.assertEqual(self.names(runs / "js-custom" / "default" / "trees"), ["b.js", "d.js"])
        run_txt = (self.result / "js-custom" / "run.txt").read_text()
        self.assertIn("seeds: 2\nseed_trees: 2\n", run_txt)

    @unittest.skipIf(os.getuid() == 0, "root can read a file with no read permission")
    def test_failed_tree_copy_stops_the_campaign(self) -> None:
        # The parse writes a tree that cannot be read, so the copy of the
        # trees into the run folder fails
        parser = self.dir / "opt" / "gm-js" / "grammar_parser-javascript"
        write(
            parser,
            '#!/bin/sh\nmkdir -p "$2"\nfor f in "$1"/*; do echo tree > "$2/${f##*/}"; done\nchmod 000 "$2/b.js"\n',
        )
        try:
            result = self.run_container(
                "--runs", "js-custom", "--seconds", "1", "--ruby-grammar", "json", "--seed-count", "2"
            )
        finally:
            for tree in self.work.glob("runs/*/js-trees/b.js"):
                tree.chmod(0o644)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("in-container.sh: js-custom: the copy of the tree files failed", result.stderr)
        self.assertFalse((self.result / "js-custom" / "run.txt").exists())

    @unittest.skipIf(os.getuid() == 0, "root can write to a read-only folder")
    def test_failed_tree_copy_stops(self) -> None:
        write(self.dir / "seeds" / "a.js", "a")
        write(self.dir / "trees" / "a.js", "tree")
        dest = self.dir / "run" / "trees"
        dest.mkdir(parents=True)
        dest.chmod(0o555)
        try:
            result = subprocess.run(
                [
                    "bash",
                    "-c",
                    f'. "$1"; seed_trees "{self.dir / "seeds"}" "{self.dir / "trees"}" "{dest}" || echo stopped',
                    "bash",
                    str(CAMPAIGN_DIR / "in-container.sh"),
                ],
                env=dict(os.environ, GM_FUNCTIONS_ONLY="1"),
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        finally:
            dest.chmod(0o755)
        self.assertEqual(result.stdout, "stopped\n", result.stderr)
        self.assertIn("Permission denied", result.stderr)

    def test_run_gets_only_the_trees_of_its_seeds(self) -> None:
        # The trees come from both subsets, so they can hold the trees of
        # seeds that the run does not have
        write(self.dir / "seeds" / "a.js", "a")
        write(self.dir / "seeds" / "b.js", "b")
        for name in ("a.js", "b.js", "c.js"):
            write(self.dir / "trees" / name, "tree")
        dest = self.dir / "run" / "trees"
        result = subprocess.run(
            [
                "bash",
                "-c",
                f'. "$1"; seed_trees "{self.dir / "seeds"}" "{self.dir / "trees"}" "{dest}"',
                "bash",
                str(CAMPAIGN_DIR / "in-container.sh"),
            ],
            env=dict(os.environ, GM_FUNCTIONS_ONLY="1"),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "2\n")
        self.assertEqual(self.names(dest), ["a.js", "b.js"])


@unittest.skipUnless(
    sys.platform.startswith("linux") and os.getuid() != 0,
    "run-campaign.sh gives the files back only to a user other than root on Linux",
)
class RunCampaignTriageTest(TempDirTest):
    """run-campaign.sh --triage with a fake docker."""

    def triage(self, *args: str, result_file: str = "README.md", env: dict | None = None) -> tuple:
        """Run --triage on a results folder; return the result, the docker calls, and the folder."""
        bin_dir = self.dir / "bin"
        write(bin_dir / "docker", FAKE_DOCKER_RESULT)
        (bin_dir / "docker").chmod(0o755)
        results = self.dir / "my results"
        write_crash_archive(results / "js-status-1" / "crashes.tar.gz", {"id:000000,sig:11": b"x"})
        log = self.dir / "docker.log"
        log.write_text("")
        env = dict(
            os.environ,
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            TMPDIR=str(self.dir),
            FAKE_DOCKER_LOG=str(log),
            FAKE_DOCKER_INFO="[name=seccomp,profile=builtin]",
            FAKE_RESULT_FILE=result_file,
            **(env or {}),
        )
        result = subprocess.run(
            ["sh", str(CAMPAIGN_DIR / "run-campaign.sh"), "--triage", str(results), *args],
            cwd=CAMPAIGN_DIR.parent,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        return result, log.read_text().splitlines(), results

    def test_triage_mounts_the_results_and_writes_to_their_triage_folder(self) -> None:
        short = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=CAMPAIGN_DIR, capture_output=True, text=True, check=True
        ).stdout.strip()
        result, calls, results = self.triage()
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = [c for c in calls if "in-container.sh" in c and c.startswith("run ")]
        self.assertEqual(len(runs), 1, calls)
        self.assertIn(f" -v {results}:/campaign:ro ", runs[0])
        self.assertIn(f" -v {results}/triage:/results/triage ", runs[0])
        self.assertIn(" --network none ", runs[0])
        self.assertIn(
            f" grammar-mutator-triage:{short} /opt/campaign/in-container.sh"
            " --result /results/triage --triage /campaign",
            runs[0],
        )
        # No download of the test suites, and no work volume
        self.assertEqual([c for c in calls if "--fetch-only" in c], [])
        self.assertNotIn(":/work", runs[0])
        # A second triage gets its own folder
        result, _, results = self.triage()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((results / "triage-2" / "README.md").is_file())

    def test_triage_needs_an_empty_out_folder(self) -> None:
        # A build file or a README.md of an earlier triage would go into the new report
        out = self.dir / "old"
        write(out / "jerryscript-campaign.json", "{}")
        result, calls, _ = self.triage("--out", str(out))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(f"--triage: --out {out} is not empty", result.stderr)
        self.assertEqual([c for c in calls if c.startswith("run ")], [])

    def test_triage_gives_only_its_files_to_the_user(self) -> None:
        result, calls, _ = self.triage()
        self.assertEqual(result.returncode, 0, result.stderr)
        chown = [c for c in calls if " chown " in c]
        self.assertEqual(len(chown), 1, calls)
        self.assertIn(" /result/README.md", chown[0])
        self.assertFalse(chown[0].endswith(" /result"), chown[0])

    def test_triage_runs_while_a_campaign_uses_the_volume(self) -> None:
        # The triage uses no volume, so a running campaign does not stop it
        result, calls, _ = self.triage(env={"FAKE_PS_ID": "abc123"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len([c for c in calls if "in-container.sh" in c and c.startswith("run ")]), 1)

    def test_triage_gives_the_tools_commit_to_the_container(self) -> None:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=CAMPAIGN_DIR, capture_output=True, text=True, check=True
        ).stdout.strip()
        result, calls, _ = self.triage()
        self.assertEqual(result.returncode, 0, result.stderr)
        run = next(c for c in calls if "in-container.sh" in c and c.startswith("run "))
        self.assertIn(f" -e GM_TOOLS_COMMIT={head} ", run)
        self.assertRegex(run, r" -e GM_WORKING_TREE=(clean|changed) ")

    def test_triage_with_no_result_removes_its_folder(self) -> None:
        result, _, results = self.triage(result_file="")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((results / "triage").exists())


# A fake sanitizer build: it logs its arguments. The campaign build reports
# a heap overflow for an input that starts with "bad", and stops with SIGABRT
# as a sanitizer build does. The upstream build reports nothing.
FAKE_SANITIZER_BUILD = """#!/bin/sh
echo "$0 $*" >> "$FAKE_HARNESS_LOG"
for last; do :; done
case "$0" in
  *-campaign/*)
    case "$(cat "$last")" in
      bad*)
        echo "==7==ERROR: AddressSanitizer: heap-buffer-overflow on address 0x1" >&2
        echo "    #0 0x1 in fake_copy /src/fake.c:1:1" >&2
        echo "    #1 0x2 in fake_run /src/fake.c:2:1" >&2
        kill -ABRT $$ ;;
    esac ;;
esac
exit 0
"""


@unittest.skipUnless(bash_has_maps(), "in-container.sh needs bash 4 or later")
class InContainerTriageTest(TempDirTest):
    """in-container.sh --triage with fake sanitizer builds."""

    def v8_triage(self, versions: dict) -> tuple:
        """Triage one v8-status crash archive for each campaign folder of
        VERSIONS ({folder: versions.txt text}) with a fake V8 build that logs
        its GM_V8_FLAGS. Return the result and the logged flags."""
        for old in (self.dir / "results", self.dir / "out", self.dir / "harness.log"):
            if old.is_dir():
                shutil.rmtree(old)
            elif old.exists():
                old.unlink()
        builds = self.dir / "triage"
        write(builds / "versions.txt", "v8-upstream: abc\n")
        harness = builds / "v8-upstream" / "v8-status"
        write(harness, '#!/bin/sh\necho "[${GM_V8_FLAGS:-}]" >> "$FAKE_HARNESS_LOG"\nexit 0\n')
        harness.chmod(0o755)
        tools = self.dir / "tools"
        write(tools / "python" / "tools" / "grammar_mutator" / "seeds" / "shims.js", "// shims\n")
        results = self.dir / "results"
        for i, (folder, text) in enumerate(versions.items()):
            write(results / folder / "versions.txt", text)
            write_crash_archive(results / folder / "v8-status-1" / "crashes.tar.gz", {"id:000000,sig:06": b"x%d" % i})
        log = self.dir / "harness.log"
        env = {k: v for k, v in os.environ.items() if not k.startswith("GM_")}
        env.update(
            GM_PYTHON=sys.executable, GM_TRIAGE=str(builds), GM_TOOLS=str(tools), GM_MUTATOR_COMMIT="abc123",
            GM_IMAGE_ID="sha256:fake", GM_TOOLS_COMMIT="def456", GM_WORKING_TREE="clean",
            FAKE_HARNESS_LOG=str(log), TMPDIR=str(self.dir),
        )  # fmt: skip
        command = ["bash", str(CAMPAIGN_DIR / "in-container.sh"), "--result", str(self.dir / "out")]
        result = subprocess.run(
            [*command, "--triage", str(results)],
            cwd=self.dir, env=env, capture_output=True, text=True, timeout=120, check=False,
        )  # fmt: skip
        return result, sorted(set(log.read_text().splitlines())) if log.exists() else []

    def test_triage_replays_the_v8_inputs_with_the_v8_flags_of_their_campaign(self) -> None:
        command = "command: campaign/run-campaign.sh --runs v8-status --harness status --engine-build upstream"
        result, flags = self.v8_triage({"host-01": f"{command} --v8-flags --a,--b=1\nv8_flags: --a,--b=1\n"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(flags, ["[--a --b=1]"])
        # The triage records the flags, so a report can be run again
        self.assertIn("v8_flags: --a,--b=1\n", (self.dir / "out" / "versions.txt").read_text())
        self.assertIn("GM_V8_FLAGS='--a --b=1'", (self.dir / "out" / "README.md").read_text())
        # A campaign without the option: no flags
        result, flags = self.v8_triage({"host-01": f"{command}\nv8_flags: none\n"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(flags, ["[]"])
        self.assertIn("v8_flags: none\n", (self.dir / "out" / "versions.txt").read_text())
        self.assertNotIn("GM_V8_FLAGS", (self.dir / "out" / "README.md").read_text())
        # V8 campaigns with other flags cannot share one triage
        result, _ = self.v8_triage(
            {"host-01": f"{command}\nv8_flags: --a\n", "host-02": f"{command}\nv8_flags: none\n"}
        )
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("the v8 runs below", result.stderr)
        self.assertIn("have other --v8-flags (--a, none); triage each campaign apart", result.stderr)

    def test_triage_replays_each_engine_on_its_builds(self) -> None:
        builds = self.dir / "triage"
        write(builds / "versions.txt", "jerryscript-campaign: v3.0.0\nmruby-campaign: 4.0.0\n")
        for build, harness in (
            ("jerryscript-campaign", "jerry-status"),
            ("jerryscript-upstream", "jerry-status"),
            ("jerryscript-upstream32", "jerry-status"),
            ("jerryscript-campaign", "jerry"),
            ("jerryscript-upstream", "jerry"),
            ("mruby-campaign", "mruby-status"),
            ("mruby-upstream", "mruby-status"),
        ):
            write(builds / build / harness, FAKE_SANITIZER_BUILD)
            (builds / build / harness).chmod(0o755)
        tools = self.dir / "tools"
        write(tools / "python" / "tools" / "grammar_mutator" / "seeds" / "shims.js", "// shims\n")
        results = self.dir / "results"
        write_crash_archive(
            results / "host-01" / "js-status-1" / "crashes.tar.gz",
            {"id:000000,sig:11": b"bad long input", "id:000001,sig:11": b"ok"},
        )
        write_crash_archive(results / "host-02" / "js-afl-dict-1" / "crashes.tar.gz", {"id:000000,sig:11": b"bad"})
        write(results / "host-02" / "versions.txt", "harness: status\n")
        write_crash_archive(results / "ruby-status-1" / "crashes.tar.gz", {"id:000000,sig:06": b"fine"})
        # A custom run used the shell of the engine
        write_crash_archive(results / "host-03" / "js-custom-1" / "crashes.tar.gz", {"id:000000,sig:11": b"bad shell"})
        out = self.dir / "out"
        harness_log = self.dir / "harness.log"
        env = {k: v for k, v in os.environ.items() if not k.startswith("GM_")}
        env.update(
            GM_PYTHON=sys.executable,
            GM_TRIAGE=str(builds),
            GM_TOOLS=str(tools),
            GM_MUTATOR_COMMIT="abc123",
            GM_IMAGE_ID="sha256:fake",
            GM_TOOLS_COMMIT="def456",
            GM_WORKING_TREE="clean",
            FAKE_HARNESS_LOG=str(harness_log),
            TMPDIR=str(self.dir),
        )
        result = subprocess.run(
            ["bash", str(CAMPAIGN_DIR / "in-container.sh"), "--result", str(out), "--triage", str(results)],
            cwd=self.dir,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for build in (
            "jerryscript-campaign",
            "jerryscript-upstream",
            "jerryscript-upstream32",
            "jerryscript-shell-campaign",
            "jerryscript-shell-upstream",
            "mruby-campaign",
            "mruby-upstream",
        ):
            with self.subTest(build=build):
                self.assertTrue((out / f"{build}.json").is_file())
        # The 32-bit build has the status harness only, and mruby has none
        self.assertFalse((out / "jerryscript-shell-upstream32.json").exists())
        self.assertFalse((out / "mruby-upstream32.json").exists())
        report = json.loads((out / "report.json").read_text())
        self.assertEqual(sorted(k["engine"] for k in report["keys"]), ["jerryscript", "jerryscript-shell"])
        shell = next(k for k in report["keys"] if k["engine"] == "jerryscript-shell")
        self.assertEqual(shell["builds"], {"jerryscript-shell-campaign": 1})
        self.assertEqual(shell["runs"], ["host-03/js-custom-1"])
        key = next(k for k in report["keys"] if k["engine"] == "jerryscript")
        self.assertEqual(key["engine"], "jerryscript")
        self.assertEqual(key["kind"], "heap-buffer-overflow")
        self.assertEqual(key["builds"], {"jerryscript-campaign": 2})
        self.assertFalse(key["upstream"])
        self.assertEqual(key["runs"], ["host-01/js-status-1", "host-02/js-afl-dict-1"])
        # The smallest input of the key is in inputs/
        self.assertEqual((out / "inputs" / key["smallest"]).read_bytes(), b"bad")
        self.assertTrue((out / "report.md").is_file())
        versions = (out / "versions.txt").read_text()
        self.assertIn("jerryscript-campaign: v3.0.0\n", versions)
        self.assertIn("mutator_commit: abc123\n", versions)
        self.assertIn("image_id: sha256:fake\n", versions)
        self.assertIn("tools_commit: def456\n", versions)
        self.assertIn("working_tree: clean\n", versions)
        self.assertTrue((out / "README.md").is_file())
        # The JavaScript builds get shims.js before the input, as in the runs
        calls = harness_log.read_text().splitlines()
        shims = str(tools / "python" / "tools" / "grammar_mutator" / "seeds" / "shims.js")
        js_calls = [c for c in calls if "/jerry-status " in c]
        shell_calls = [c for c in calls if "/jerry " in c]
        self.assertEqual(len(shell_calls), 2, calls)
        self.assertTrue(all(c.split()[1] == shims for c in shell_calls), shell_calls)
        rb_calls = [c for c in calls if "/mruby-status " in c]
        self.assertEqual(len(js_calls), 9, calls)
        self.assertTrue(all(c.split()[1] == shims for c in js_calls), js_calls)
        self.assertEqual(len(rb_calls), 2, calls)
        self.assertTrue(all(len(c.split()) == 2 for c in rb_calls), rb_calls)

    def test_triage_stops_at_once_and_leaves_no_result(self) -> None:
        # A stop ends the current step: it does not wait for the runs, and it
        # writes no README.md (the mark of a finished triage)
        builds = self.dir / "triage"
        write(builds / "versions.txt", "jerryscript-campaign: v3.0.0\n")
        slow = '#!/bin/sh\necho "$0" >> "$FAKE_HARNESS_LOG"\nsleep 8\n'
        for build in ("jerryscript-campaign", "jerryscript-upstream"):
            write(builds / build / "jerry-status", slow)
            (builds / build / "jerry-status").chmod(0o755)
        tools = self.dir / "tools"
        write(tools / "python" / "tools" / "grammar_mutator" / "seeds" / "shims.js", "// shims\n")
        results = self.dir / "results"
        write_crash_archive(results / "js-status-1" / "crashes.tar.gz", {"id:000000,sig:11": b"x"})
        harness_log = self.dir / "harness.log"
        harness_log.write_text("")
        out = self.dir / "out"
        env = {k: v for k, v in os.environ.items() if not k.startswith("GM_")}
        env.update(
            GM_PYTHON=sys.executable,
            GM_TRIAGE=str(builds),
            GM_TOOLS=str(tools),
            FAKE_HARNESS_LOG=str(harness_log),
            TMPDIR=str(self.dir),
        )
        proc = subprocess.Popen(
            ["bash", str(CAMPAIGN_DIR / "in-container.sh"), "--result", str(out), "--triage", str(results)],
            cwd=self.dir,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + 30
        while not harness_log.read_text() and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertTrue(harness_log.read_text(), "the harness did not start")
        proc.send_signal(signal.SIGTERM)
        try:
            _, err = proc.communicate(timeout=4)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            self.fail("in-container.sh did not stop within 4 s")
        self.assertEqual(proc.returncode, 130, err)
        self.assertIn("in-container.sh: stopped", err)
        self.assertFalse((out / "README.md").exists())

    def test_triage_without_crash_files_stops(self) -> None:
        results = self.dir / "results"
        write_crash_archive(results / "js-fuzzilli-1" / "crashes.tar.gz", {"id:000000": b"x"})
        env = {k: v for k, v in os.environ.items() if not k.startswith("GM_")}
        env.update(GM_PYTHON=sys.executable, GM_TRIAGE=str(self.dir / "none"), TMPDIR=str(self.dir))
        result = subprocess.run(
            [
                "bash",
                str(CAMPAIGN_DIR / "in-container.sh"),
                "--result",
                str(self.dir / "out"),
                "--triage",
                str(results),
            ],
            cwd=self.dir,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("no AFL++ crash file below", result.stderr)
        self.assertFalse((self.dir / "out" / "README.md").exists())


class RunCampaignReplayTest(TempDirTest):
    """run-campaign.sh --replay with a fake docker."""

    def replay(
        self,
        *args: str,
        result_file: str = "",
        hashes: str | None = None,
        ruby_seeds: str = "mruby",
        seed_count: str | None = None,
        seed_max_bytes: str | None = None,
        token_dict: str | None = None,
        donor_snippets: str | None = None,
        afl_timeout_ms: str | None = None,
    ) -> tuple:
        """Run --replay on a campaign result. Return the result, the docker calls, and the campaign folder.

        The campaign has the seed hashes HASHES, by default those of
        campaign/seeds/hashes.txt, and its Ruby runs used the Ruby seed set
        RUBY_SEEDS. SEED_COUNT is the seed_count line of the campaign (None:
        no line, as in a campaign older than --seed-count).
        """
        bin_dir = self.dir / "bin"
        write(bin_dir / "docker", FAKE_DOCKER_RESULT)
        (bin_dir / "docker").chmod(0o755)
        campaign = self.dir / "my campaign"
        if hashes is None:
            hashes = (CAMPAIGN_DIR / "seeds" / "hashes.txt").read_text(encoding="utf-8")
        write(
            campaign / "versions.txt",
            "mutator_commit: x\n"
            + hashes
            + f"seed_sets: committed\nruby_seeds: {ruby_seeds}\n"
            + (f"seed_count: {seed_count}\n" if seed_count is not None else "")
            + (f"seed_max_bytes: {seed_max_bytes}\n" if seed_max_bytes is not None else "")
            + (f"token_dict: {token_dict}\n" if token_dict is not None else "")
            + (f"donor_snippets: {donor_snippets}\n" if donor_snippets is not None else "")
            + (f"afl_timeout_ms: {afl_timeout_ms}\n" if afl_timeout_ms is not None else ""),
        )
        write(campaign / "ruby-custom" / "queue.tar.gz", b"")
        log = self.dir / "docker.log"
        log.write_text("")
        env = dict(
            os.environ,
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            TMPDIR=str(self.dir),
            FAKE_DOCKER_LOG=str(log),
            FAKE_DOCKER_INFO="[name=seccomp,profile=builtin]",
            FAKE_RESULT_FILE=result_file,
        )
        result = subprocess.run(
            ["sh", str(CAMPAIGN_DIR / "run-campaign.sh"), "--replay", str(campaign), *args],
            cwd=CAMPAIGN_DIR.parent,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        return result, log.read_text().splitlines(), campaign

    def test_replay_mounts_the_campaign_and_writes_to_its_coverage_folder(self) -> None:
        result, calls, campaign = self.replay(result_file="README.md")
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = [c for c in calls if "in-container.sh --result" in c]
        self.assertEqual(len(runs), 1, runs)
        self.assertIn(f" -v {campaign}:/campaign:ro ", runs[0])
        self.assertIn(f" -v {campaign}/coverage:/results/coverage ", runs[0])
        self.assertIn(" --network none ", runs[0])
        # The replay arguments replace the arguments of the runs
        self.assertIn("in-container.sh --result /results/coverage --replay /campaign --ruby-seeds mruby", runs[0])
        self.assertNotIn(" --runs ", runs[0])
        versions = (campaign / "coverage" / "versions.txt").read_text()
        self.assertIn("run_mode: replay\n", versions)
        command = [line for line in versions.splitlines() if line.startswith("command: ")]
        self.assertEqual(command, ["command: campaign/run-campaign.sh --replay my campaign --ref HEAD"])
        # The coverage tools and the exclude lists come from the working tree
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=CAMPAIGN_DIR, capture_output=True, text=True, check=True
        ).stdout.strip()
        self.assertIn(f"tools_commit: {head}\n", versions)
        # A second replay gets its own folder
        result, calls, campaign = self.replay(result_file="README.md")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((campaign / "coverage-2" / "versions.txt").is_file())

    def test_replay_needs_the_seeds_of_the_campaign(self) -> None:
        # A campaign with other seed sets (for example --new-seed-sets), or
        # one that stopped before its seeds: the replay stops at once
        for hashes in ("seeds_javascript_sha256: 0\nseeds_ruby_sha256: 0\nshims_sha256: 0\n", ""):
            with self.subTest(hashes=hashes):
                result, calls, _campaign = self.replay(hashes=hashes)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("other seeds than campaign/seeds", result.stderr)
                self.assertEqual([c for c in calls if c.startswith("build ")], [])

    def test_replay_uses_the_ruby_seed_set_of_the_campaign(self) -> None:
        # The default set is mruby: a campaign with the generated set needs
        # --ruby-seeds generated, so that the seed replay uses its seeds
        result, calls, _campaign = self.replay(ruby_seeds="generated")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("used the Ruby seed set generated, not mruby; give --ruby-seeds generated", result.stderr)
        self.assertEqual([c for c in calls if c.startswith("run ")], [])
        result, calls, _campaign = self.replay("--ruby-seeds", "generated", ruby_seeds="generated")
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = [c for c in calls if "in-container.sh --result" in c]
        self.assertEqual(len(runs), 1, calls)
        self.assertIn(" --replay /campaign --ruby-seeds generated", runs[0])

    def test_replay_uses_the_seed_count_of_the_campaign(self) -> None:
        # The seed profile of the replay ("above the seeds") comes from the
        # subset of the campaign, also without the option
        for args in ((), ("--seed-count", "100")):
            with self.subTest(args=args):
                result, calls, campaign = self.replay(*args, result_file="README.md", seed_count="100")
                self.assertEqual(result.returncode, 0, result.stderr)
                runs = [c for c in calls if "in-container.sh --result" in c]
                self.assertEqual(len(runs), 1, calls)
                self.assertIn(" --replay /campaign --seed-count 100 ", runs[0])
                self.assertIn("seed_count: 100\n", (campaign / "coverage" / "versions.txt").read_text())
                shutil.rmtree(campaign / "coverage")
        # A campaign older than the option used the full seed sets
        result, calls, campaign = self.replay(result_file="README.md")
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = [c for c in calls if "in-container.sh --result" in c]
        self.assertEqual(len(runs), 1, calls)
        self.assertNotIn("--seed-count", runs[0])
        self.assertIn("seed_count: all\n", (campaign / "coverage" / "versions.txt").read_text())

    def test_replay_with_another_seed_count_stops(self) -> None:
        for seed_count, count, old in ((None, "100", "all"), ("all", "100", "all"), ("100", "250", "100")):
            with self.subTest(seed_count=seed_count, count=count):
                result, calls, _campaign = self.replay("--seed-count", count, seed_count=seed_count)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(
                    f"--replay: the campaign in {self.dir / 'my campaign'} used the seed count {old}, not {count}",
                    result.stderr,
                )
                self.assertEqual([c for c in calls if c.startswith("build ")], [])
        # A bad line must not reach the container
        result, calls, campaign = self.replay(seed_count="1x")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(
            f"the seed_count line of {campaign}/versions.txt is not a whole number or all (1x)", result.stderr
        )
        self.assertEqual([c for c in calls if c.startswith("build ")], [])

    def test_replay_uses_the_seed_max_bytes_of_the_campaign(self) -> None:
        for args in ((), ("--seed-max-bytes", "5000")):
            with self.subTest(args=args):
                result, calls, campaign = self.replay(*args, result_file="README.md", seed_max_bytes="5000")
                self.assertEqual(result.returncode, 0, result.stderr)
                runs = [c for c in calls if "in-container.sh --result" in c]
                self.assertEqual(len(runs), 1, calls)
                self.assertIn(" --replay /campaign --seed-max-bytes 5000 ", runs[0])
                self.assertIn("seed_max_bytes: 5000\n", (campaign / "coverage" / "versions.txt").read_text())
                shutil.rmtree(campaign / "coverage")
        # A campaign older than the option used no limit
        result, calls, campaign = self.replay(result_file="README.md")
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = [c for c in calls if "in-container.sh --result" in c]
        self.assertNotIn("--seed-max-bytes", runs[0])
        self.assertIn("seed_max_bytes: none\n", (campaign / "coverage" / "versions.txt").read_text())

    def test_replay_gives_the_container_the_seed_values_and_the_campaign_folder(self) -> None:
        # The path up to in-container.sh of the strict replay of a seed
        # subset: run-campaign.sh gives both seed values of the result
        # folder to the container, with no option. The container reads the
        # time limit from versions.txt in the read-only /campaign, so
        # run-campaign.sh gives no --afl-timeout.
        result, calls, campaign = self.replay(
            result_file="README.md", seed_count="2", seed_max_bytes="1", afl_timeout_ms="2000"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = [c for c in calls if "in-container.sh --result" in c]
        self.assertEqual(len(runs), 1, calls)
        self.assertIn(f" -v {campaign}:/campaign:ro ", runs[0])
        self.assertIn(" --replay /campaign ", runs[0])
        self.assertIn(" --seed-count 2 ", f"{runs[0]} ")
        self.assertIn(" --seed-max-bytes 1 ", f"{runs[0]} ")
        self.assertNotIn("--afl-timeout", runs[0])

    def test_replay_with_another_seed_max_bytes_stops(self) -> None:
        for seed_max_bytes, limit, old in ((None, "100", "none"), ("none", "100", "none"), ("5000", "250", "5000")):
            with self.subTest(seed_max_bytes=seed_max_bytes, limit=limit):
                result, calls, _campaign = self.replay("--seed-max-bytes", limit, seed_max_bytes=seed_max_bytes)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(
                    f"--replay: the campaign in {self.dir / 'my campaign'} used the seed size limit {old}, not {limit}",
                    result.stderr,
                )
                self.assertEqual([c for c in calls if c.startswith("build ")], [])
        result, calls, campaign = self.replay(seed_max_bytes="1x")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(
            f"the seed_max_bytes line of {campaign}/versions.txt is not a whole number or none (1x)", result.stderr
        )
        self.assertEqual([c for c in calls if c.startswith("build ")], [])

    def test_replay_follows_the_token_dict_choice_of_the_campaign(self) -> None:
        # The replay runs no mutator, so the container gets no option. The
        # option cannot name a dictionary that the campaign did not use.
        for token_dict in ("yes", "no", None):
            with self.subTest(token_dict=token_dict):
                result, calls, campaign = self.replay(result_file="README.md", token_dict=token_dict)
                self.assertEqual(result.returncode, 0, result.stderr)
                runs = [c for c in calls if "in-container.sh --result" in c]
                self.assertNotIn("--token-dict", runs[0])
                versions = (campaign / "coverage" / "versions.txt").read_text()
                self.assertIn(f"token_dict: {token_dict or 'no'}\n", versions)
                shutil.rmtree(campaign / "coverage")
        result, calls, _campaign = self.replay("--token-dict", token_dict="yes", result_file="README.md")
        self.assertEqual(result.returncode, 0, result.stderr)
        for token_dict in ("no", None):
            result, calls, campaign = self.replay("--token-dict", token_dict=token_dict)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn(f"--replay: the campaign in {campaign} used no dictionary of the targets", result.stderr)
            self.assertEqual([c for c in calls if c.startswith("build ")], [])

    def test_replay_follows_the_donor_snippets_choice_of_the_campaign(self) -> None:
        # The replay runs no mutator, so the container gets no option. The
        # option cannot name snippets that the campaign did not use.
        for donor_snippets in ("yes", "no", None):
            with self.subTest(donor_snippets=donor_snippets):
                result, calls, campaign = self.replay(result_file="README.md", donor_snippets=donor_snippets)
                self.assertEqual(result.returncode, 0, result.stderr)
                runs = [c for c in calls if "in-container.sh --result" in c]
                self.assertNotIn("--donor-snippets", runs[0])
                versions = (campaign / "coverage" / "versions.txt").read_text()
                self.assertIn(f"donor_snippets: {donor_snippets or 'no'}\n", versions)
                shutil.rmtree(campaign / "coverage")
        result, calls, _campaign = self.replay("--donor-snippets", donor_snippets="yes", result_file="README.md")
        self.assertEqual(result.returncode, 0, result.stderr)
        for donor_snippets in ("no", None):
            result, calls, campaign = self.replay("--donor-snippets", donor_snippets=donor_snippets)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn(f"--replay: the campaign in {campaign} used no donor snippets", result.stderr)
            self.assertEqual([c for c in calls if c.startswith("build ")], [])

    def test_replay_without_result_leaves_no_folder(self) -> None:
        result, _calls, campaign = self.replay()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((campaign / "coverage").exists())
        self.assertIn("no result", result.stderr)

    def test_only_the_replay_files_change_owner(self) -> None:
        out = self.dir / "out"
        for name in ["README.md", "platform.txt", "js-custom/replay.log", "seeds-js/replay.log", "other/file.txt"]:
            write(out / name, "x\n")
        result, calls, _campaign = self.replay("--out", str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        chowns = [c.split() for c in calls if " chown " in c]
        self.assertEqual(len(chowns), 1, chowns)
        words = chowns[0]
        self.assertEqual(
            words[words.index("chown") :],
            [
                "chown",
                "-R",
                f"{os.getuid()}:{os.getgid()}",
                "/result/README.md",
                "/result/platform.txt",
                "/result/versions.txt",
                "/result/js-custom",
                "/result/seeds-js",
            ],
        )


# A fake docker that also writes the file FAKE_RESULT_FILE into the host
# folder of the result mount (-v HOST:/results/NAME) of "docker run"
FAKE_DOCKER_RESULT = """#!/bin/sh
echo "$*" >> "$FAKE_DOCKER_LOG"
case "$1" in
  info) echo "$FAKE_DOCKER_INFO" ;;
  ps) echo "${FAKE_PS_ID:-}" ;;
  image) echo sha256:fake ;;
  run)
    prev=
    for arg in "$@"; do
      if [ "$prev" = -v ] && [ -n "$FAKE_RESULT_FILE" ]; then
        case "$arg" in
          *:/results/*) touch "${arg%%:*}/$FAKE_RESULT_FILE" ;;
        esac
      fi
      prev=$arg
    done
    ;;
esac
exit 0
"""


if __name__ == "__main__":
    unittest.main()
