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
"""Unit tests for campaign/collect.py and campaign/report.py.

Run them with `make test-python`.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path

CAMPAIGN_DIR = Path(__file__).resolve().parents[2] / "campaign"


def load(name: str, file_name: str):
    """Load a campaign script under its own module name.

    test_benchmark_report.py imports a module named "report". The tests run
    in one process, so the campaign scripts must use other names.
    """
    spec = importlib.util.spec_from_file_location(name, CAMPAIGN_DIR / file_name)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


collect = load("campaign_collect", "collect.py")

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

    def test_collect_run_copies_and_counts(self) -> None:
        instance = self.make_instance()
        dest = self.dir / "result" / "ruby-custom"
        write(dest / "run.txt", "run: ruby-custom\n")
        collect.collect_run(instance, dest, 0)
        for name in ("fuzzer_stats", "plot_data", "grammar_mutator_stats"):
            self.assertEqual(
                (dest / name).read_bytes(), (instance / name).read_bytes()
            )
        self.assertEqual(
            (dest / "run.txt").read_text(encoding="utf-8").splitlines(),
            [
                "run: ruby-custom",
                "exit_code: 0",
                "queue: 5",
                "crashes: 1",
                "hangs: 0",
                "op.gm-rules: 2",
                "op.havoc: 1",
                "op.other: 1",
                "op.seed: 1",
            ],
        )

    def test_collect_run_missing_instance(self) -> None:
        dest = self.dir / "result" / "js-custom"
        write(dest / "run.txt", "run: js-custom\n")
        collect.collect_run(self.dir / "missing" / "default", dest, 1)
        self.assertEqual(
            (dest / "run.txt").read_text(encoding="utf-8").splitlines(),
            ["run: js-custom", "exit_code: 1"],
        )
        self.assertEqual(sorted(p.name for p in dest.iterdir()), ["run.txt"])

    def test_cli(self) -> None:
        fetched = self.dir / "fetched"
        write(fetched / "a" / "x.js", "x")
        names = self.dir / "list.txt"
        write(names, "x.js\n")
        status, out, _ = run_cli(
            collect, ["select", str(names), str(fetched), str(self.dir / "dest")]
        )
        self.assertEqual((status, out), (0, "1\n"))
        status, out, _ = run_cli(collect, ["seed-sha", str(self.dir / "dest")])
        self.assertEqual(status, 0)
        self.assertEqual(out, collect.seed_sha(self.dir / "dest") + "\n")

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


if __name__ == "__main__":
    unittest.main()
