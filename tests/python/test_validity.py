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
"""Unit tests for campaign/validity.py.

Run them with `make test-python`.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
import tempfile
import time
import unittest
from pathlib import Path

CAMPAIGN_DIR = Path(__file__).resolve().parents[2] / "campaign"


def load(name: str, file_name: str):
    """Load a campaign script under its own module name."""
    spec = importlib.util.spec_from_file_location(name, CAMPAIGN_DIR / file_name)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


v = load("campaign_validity", "validity.py")


def write(path: Path, data: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        path.write_bytes(data)
    else:
        path.write_text(data, encoding="utf-8")


def run_cli(argv: list) -> tuple:
    """Run main() and return the status, stdout, and stderr."""
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            status = v.main(argv)
        except SystemExit as stop:
            status = stop.code
    return status, out.getvalue(), err.getvalue()


# A fake JerryScript. Its second argument is the output file. The first line
# of the file says what to do.
FAKE_JERRY = r"""#!/bin/sh
f=$2
case "$(head -n 1 "$f")" in
  ok) exit 0 ;;
  err) echo "Unhandled exception: ReferenceError: x is not defined [f:1:1]"; exit 1 ;;
  sleep) sleep 10 ;;
  child) sleep 10 & sleep 10 ;;
  segv) kill -SEGV $$ ;;
  bytes) printf '\377\000Unhandled exception: SyntaxError: y\n'; exit 1 ;;
  big) head -c 1048576 /dev/zero | tr '\0' 'a'; echo
       echo "Unhandled exception: ReferenceError: z is not defined [f:2:2]"; exit 1 ;;
esac
exit 3
"""


class TempDirTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()


class ClassifyTest(unittest.TestCase):
    def test_classify_common_rules(self) -> None:
        for target in ("js", "ruby"):
            with self.subTest(target=target):
                self.assertEqual(v.classify(target, 0, False, "x\n"), ("ok", ""))
                self.assertEqual(v.classify(target, None, True, "x\n"), ("timeout", ""))
                self.assertEqual(v.classify(target, -11, False, ""), ("signal11", ""))
                self.assertEqual(
                    v.classify(target, 10, False, "\nout of memory\n"),
                    ("exit10", "out of memory"),
                )
                self.assertEqual(
                    v.classify(target, 1, False, "junk\n"), ("error-other", "junk")
                )

    def test_classify_js(self) -> None:
        text = (
            "Unhandled exception: TypeError: Expected a function "
            "[out/rules/s0001-00002:3:5]\n"
        )
        self.assertEqual(v.classify("js", 1, False, text), ("TypeError", text.strip()))
        self.assertEqual(v.normalize("js", text.strip()), "TypeError: Expected a function")

    def test_classify_ruby(self) -> None:
        syn = "a:2:0: syntax error, unexpected end of file, expecting ')'\n"
        self.assertEqual(v.classify("ruby", 1, False, syn), ("SyntaxError", syn.strip()))
        run = (
            "trace (most recent call last):\n"
            "b:1: undefined method 'foo' for Object (NoMethodError)\n"
        )
        self.assertEqual(
            v.classify("ruby", 1, False, run),
            ("NoMethodError", "b:1: undefined method 'foo' for Object (NoMethodError)"),
        )
        self.assertEqual(
            v.normalize("ruby", "b:1: undefined method 'foo' for Object (NoMethodError)"),
            "undefined method 'foo' for Object (NoMethodError)",
        )
        self.assertEqual(
            v.normalize("ruby", "a:2:0: syntax error, unexpected end of file"),
            "syntax error, unexpected end of file",
        )

    def test_message_is_one_field(self) -> None:
        text = "Unhandled exception: SyntaxError: a\tb\x00c" + "x" * 300 + "\n"
        cls, msg = v.classify("js", 1, False, text)
        self.assertEqual(cls, "SyntaxError")
        self.assertNotIn("\t", msg)
        self.assertNotIn("\x00", msg)
        self.assertLessEqual(len(msg), 200)


class SampleTest(TempDirTest):
    def make_seeds(self, count: int) -> Path:
        seeds = self.dir / "seeds"
        for i in range(count):
            write(seeds / f"seed{i:03d}.js", f"// {i}\n")
        return seeds

    def test_sample_is_repeatable(self) -> None:
        seeds = self.make_seeds(30)
        first = v.sample_seeds(seeds, 10, 1, self.dir / "d1")
        second = v.sample_seeds(seeds, 10, 1, self.dir / "d2")
        self.assertEqual(first, second)
        self.assertEqual(first, sorted(first))
        self.assertEqual(sorted(p.name for p in (self.dir / "d1").iterdir()), first)
        other = v.sample_seeds(seeds, 10, 2, self.dir / "d3")
        self.assertNotEqual(first, other)

    def test_sample_all_when_count_is_large(self) -> None:
        seeds = self.make_seeds(5)
        chosen = v.sample_seeds(seeds, 50, 1, self.dir / "d")
        self.assertEqual(chosen, [f"seed{i:03d}.js" for i in range(5)])

    def test_sample_cli(self) -> None:
        seeds = self.make_seeds(8)
        status, _, err = run_cli(["sample", str(seeds), "3", "1", str(self.dir / "d")])
        self.assertEqual(status, 0, err)
        self.assertEqual(len(list((self.dir / "d").iterdir())), 3)


class ClassifyDirTest(TempDirTest):
    def test_classify_dir_with_a_fake_target(self) -> None:
        fake = self.dir / "jerry"
        write(fake, FAKE_JERRY)
        fake.chmod(0o755)
        out = self.dir / "out"
        cases = [
            ("rules", "ok", "ok"),
            ("rules", "err", "ReferenceError"),
            ("rules", "sleep", "timeout"),
            ("trim", "child", "timeout"),
            ("trim", "segv", "signal11"),
            ("trim", "bytes", "SyntaxError"),
            ("trim", "big", "error-other"),
        ]
        lines = []
        for i, (stage, action, _) in enumerate(cases):
            rel = f"{stage}/s0000-{i:05d}"
            write(out / rel, action + "\n")
            lines.append(f"{stage}\t{rel}\tseed.js\t{len(action) + 1}\n")
        write(out / "outputs.tsv", "".join(lines))
        results = self.dir / "results-js.tsv"
        begin = time.monotonic()
        v.classify_dir(
            "js", out, results, 300, 4, {"jerry": str(fake), "shims": "/dev/null"}
        )
        self.assertLess(time.monotonic() - begin, 5)
        rows = [line.split("\t") for line in results.read_text().splitlines()]
        self.assertEqual(len(rows), len(cases))
        for row, (stage, _, cls) in zip(rows, cases):
            self.assertEqual(len(row), 4, row)
            self.assertEqual(row[0], stage)
            self.assertEqual(row[2], cls, row)
            self.assertLessEqual(len(row[3]), 200)
        self.assertEqual([r[1] for r in rows], [line.split("\t")[1] for line in lines])
        self.assertNotIn("\x00", rows[5][3])

    def test_classify_cli(self) -> None:
        fake = self.dir / "jerry"
        write(fake, FAKE_JERRY)
        fake.chmod(0o755)
        out = self.dir / "out"
        write(out / "seed/s0000-00000", "ok\n")
        write(out / "outputs.tsv", "seed\tseed/s0000-00000\tseed.js\t3\n")
        results = self.dir / "r.tsv"
        status, _, err = run_cli(
            ["classify", "js", str(out), str(results), "--timeout-ms", "500",
             "--jobs", "2", "--jerry", str(fake), "--shims", "/dev/null"]
        )
        self.assertEqual(status, 0, err)
        self.assertEqual(results.read_text(), "seed\tseed/s0000-00000\tok\t\n")


class CliTest(unittest.TestCase):
    def test_cli_usage(self) -> None:
        status, _, _ = run_cli([])
        self.assertEqual(status, 2)
        status, _, _ = run_cli(["bogus"])
        self.assertEqual(status, 2)


if __name__ == "__main__":
    unittest.main()
