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
"""Unit tests for grammar_mutator.seeds.ruby.

Run them with `make test-python`.
"""

from __future__ import annotations

import contextlib
import io
import shutil
import subprocess
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from grammar_mutator.seeds import ruby as rb_seeds

VERSION_H = """\
#define MRUBY_RELEASE_MAJOR 4
#define MRUBY_RELEASE_MINOR 0
#define MRUBY_RELEASE_TEENY 0
"""


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def run_main(argv: list) -> tuple:
    """Run main() and return the status, stdout, and stderr."""
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = rb_seeds.main(argv)
    return code, out.getvalue(), err.getvalue()


class AssertBlocksTest(unittest.TestCase):
    def test_top_level_blocks(self) -> None:
        text = (
            "class Helper; end\n"
            "\n"
            "assert('Array#each', '15.2.12') do\n"
            "  a = [1, 2]\n"
            "  a.each do |x|\n"
            "    assert_true x > 0\n"
            "  end\n"
            "end\n"
            'assert "with iso", iso do\n'
            "  assert_nil nil\n"
            "end # a comment\n"
        )
        self.assertEqual(
            rb_seeds.assert_blocks(text),
            [
                (3, "  a = [1, 2]\n  a.each do |x|\n    assert_true x > 0\n  end\n"),
                (9, "  assert_nil nil\n"),
            ],
        )

    def test_nested_and_guarded_blocks(self) -> None:
        text = (
            "if Object.const_defined?(:Fiber)\n"
            "  assert('Fiber.new') {\n"
            "    f = Fiber.new {}\n"
            "  }\n"
            "end\n"
            "assert('outer') do\n"
            "  assert('inner') do\n"
            "    assert_equal 1, 1\n"
            "  end\n"
            "end\n"
        )
        self.assertEqual(
            rb_seeds.assert_blocks(text),
            [
                (2, "    f = Fiber.new {}\n"),
                (6, "  assert('inner') do\n    assert_equal 1, 1\n  end\n"),
                (7, "    assert_equal 1, 1\n"),
            ],
        )

    def test_not_a_block(self) -> None:
        text = "assert_equal(1, 2) do\nend\nassertion('x') do\nend\nassert('x') { 1 }\n"
        self.assertEqual(rb_seeds.assert_blocks(text), [])

    def test_block_without_end(self) -> None:
        # The end of a block has the indent of its head
        text = "assert('no end') do\n  x = 1\n  end\n"
        self.assertEqual(rb_seeds.assert_blocks(text), [(1, None)])

    def test_do_in_the_name(self) -> None:
        text = "assert('do it', 'x { y') do |t|\n  t\nend\n"
        self.assertEqual(rb_seeds.assert_blocks(text), [(1, "  t\n")])


class PreludeTest(unittest.TestCase):
    def test_only_called_helpers(self) -> None:
        self.assertEqual(rb_seeds.helpers_for("assert_equal 1, 1\n"), ["assert_equal"])
        self.assertEqual(
            rb_seeds.helpers_for("assert_nil x; assert_true(y)\n"),
            ["assert_true", "assert_nil"],
        )

    def test_whole_names_only(self) -> None:
        for body in (
            "assert_equal_rational 1, 2\n",
            "x.skip\n",
            "@pass = 1\n",
            "assert_true?\n",
            "assertion\n",
        ):
            with self.subTest(body=body):
                self.assertEqual(rb_seeds.helpers_for(body), [])

    def test_needed_helpers_come_first(self) -> None:
        self.assertEqual(
            rb_seeds.helpers_for("assert_raise_with_message(E, 'm') { x }\n"),
            ["assert_raise", "assert_raise_with_message"],
        )
        self.assertEqual(rb_seeds.helpers_for("assert_match '*', s\n"), ["_str_match?", "assert_match"])

    def test_seed_text(self) -> None:
        body = "  assert_nil nil\n"
        helper = {h.name: h for h in rb_seeds.HELPERS}["assert_nil"]
        self.assertEqual(rb_seeds.seed_text(body), helper.source + body)
        self.assertEqual(rb_seeds.seed_text("puts 1\n"), "puts 1\n")

    def test_helper_sources(self) -> None:
        names = [h.name for h in rb_seeds.HELPERS]
        self.assertEqual(len(names), len(set(names)))
        for index, helper in enumerate(rb_seeds.HELPERS):
            with self.subTest(helper=helper.name):
                self.assertTrue(helper.source.startswith(f"def {helper.name}"))
                self.assertTrue(helper.source.endswith("end\n"))
                for need in helper.needs:
                    self.assertLess(names.index(need), index)


@unittest.skipUnless(shutil.which("ruby"), "the helper tests need ruby")
class HelperBehaviorTest(unittest.TestCase):
    """Run each helper in Ruby. A failed check must stop the program."""

    def run_body(self, body: str) -> int:
        with tempfile.TemporaryDirectory() as tmp:
            seed = Path(tmp) / "seed.rb"
            seed.write_text(rb_seeds.seed_text(body), encoding="utf-8")
            return subprocess.run(
                ["ruby", str(seed)],
                capture_output=True,
                timeout=30,
                check=False,
            ).returncode

    def check(self, passes: list, fails: list) -> None:
        for body in passes:
            with self.subTest(passes=body):
                self.assertEqual(self.run_body(body + "\n"), 0)
        for body in fails:
            with self.subTest(fails=body):
                self.assertEqual(self.run_body(body + "\n"), 1)

    def test_truth(self) -> None:
        self.check(
            ["assert_true true", "assert_false false", "assert_false nil", "pass"],
            ["assert_true 1", "assert_false 0", "flunk", "flunk 'x', 'y'", "skip 'no Float'"],
        )

    def test_equality(self) -> None:
        self.check(
            [
                "assert_equal 1, 1",
                "assert_equal 1, 1.0",
                "assert_equal(2, 'msg') { 1 + 1 }",
                "assert_not_equal 1, 2",
                "assert_not_equal(1, 'msg') { 2 }",
                "assert_same :a, :a",
                "assert_not_same 'a', 'a'",
                "assert_nil nil",
                "assert_not_nil false",
            ],
            [
                "assert_equal 1, 2",
                "assert_equal(1, 'msg') { 2 }",
                "assert_not_equal 1, 1",
                "assert_same 'a', 'a'",
                "assert_not_same :a, :a",
                "assert_nil false",
                "assert_not_nil nil",
                # As in mruby, a check wants true or false, not another value
                "o = Object.new\ndef o.==(x); 1; end\nassert_equal o, 2",
                "o = Object.new\ndef o.equal?(x); 1; end\nassert_same o, 2",
                "o = Object.new\ndef o.equal?(x); nil; end\nassert_not_same o, 2",
                "o = Object.new\ndef o.nil?; 1; end\nassert_nil o",
            ],
        )

    def test_members_and_kinds(self) -> None:
        self.check(
            [
                "assert_include [1, 2], 2",
                "assert_not_include [1, 2], 3",
                "assert_kind_of Numeric, 1",
                "assert_predicate [], :empty?",
                "assert_not_predicate [1], :empty?",
                "assert_operator 1, :<, 2",
                "assert_operator [], :empty?",
                "assert_not_operator 2, :<, 1",
            ],
            [
                "assert_include [1, 2], 3",
                "assert_not_include [1, 2], 2",
                "assert_kind_of String, 1",
                "assert_predicate [1], :empty?",
                "assert_predicate [1], :first",
                "assert_not_predicate [], :empty?",
                "assert_operator 2, :<, 1",
                "assert_not_operator 1, :<, 2",
                "o = Object.new\ndef o.include?(x); 1; end\nassert_include o, 2",
                "o = Object.new\ndef o.include?(x); nil; end\nassert_not_include o, 2",
                "o = Object.new\ndef o.kind_of?(c); 1; end\nassert_kind_of String, o",
            ],
        )

    def test_float_and_match(self) -> None:
        nan = "0.0 / 0.0"
        inf = "1.0 / 0.0"
        self.check(
            [
                "assert_float 1.0, 1.0 + 1e-12",
                f"assert_float {nan}, {nan}",
                f"assert_float {inf}, {inf}",
                "assert_match '#<Module:0x*>', '#<Module:0x1f>'",
                "assert_match 'a?c', 'abc'",
                "assert_not_match 'a*z', 'abc'",
            ],
            [
                "assert_float 1.0, 1.001",
                f"assert_float 1.0, {nan}",
                f"assert_float {inf}, -{inf}",
                "assert_match 'a*z', 'abc'",
                "assert_match 'abc', 'abcd'",
                "assert_not_match 'a*', 'abc'",
            ],
        )

    def test_raise(self) -> None:
        self.check(
            [
                "assert_raise { raise 'x' }",
                "assert_raise(ArgumentError) { raise ArgumentError }",
                "assert_raise(TypeError, ArgumentError, 'msg') { raise ArgumentError }",
                "e = assert_raise(KeyError) { {}.fetch(:a) }\nraise 'no' unless e.is_a?(KeyError)",
                # A subclass matches, as in a rescue clause
                "assert_raise(StandardError) { raise ArgumentError }",
                "assert_raise(Exception) { raise NotImplementedError }",
                "assert_nothing_raised { 1 }",
                "assert_raise_with_message(ArgumentError, 'bad') { raise ArgumentError, 'bad' }",
                "assert_raise_with_message_pattern(NameError, 'uninit* X') { raise NameError, 'uninit const X' }",
                "assert('outer') { assert_true true }",
            ],
            [
                "assert_raise { 1 }",
                "assert_raise(TypeError) { raise ArgumentError }",
                "assert_raise(ArgumentError) { raise StandardError }",
                "assert_raise { raise NotImplementedError }",
                "assert_nothing_raised { raise 'x' }",
                "assert_raise_with_message(ArgumentError, 'bad') { raise ArgumentError, 'other' }",
                "assert_raise_with_message_pattern(NameError, 'x*') { raise NameError, 'y' }",
                "assert('outer') { assert_true false }",
            ],
        )


class SeedNameTest(unittest.TestCase):
    def test_names(self) -> None:
        self.assertEqual(rb_seeds.seed_name("test", "test/t/array.rb", 12), "test_array_0012.rb")
        self.assertEqual(
            rb_seeds.seed_name("mrbgems", "mrbgems/mruby-io/test/file.rb", 1234),
            "mrbgems_mruby-io_file_1234.rb",
        )
        self.assertEqual(rb_seeds.seed_name("benchmark", "benchmark/bm_fib.rb", None), "benchmark_bm_fib.rb")
        self.assertEqual(rb_seeds.seed_name("test", "test/t/a b+c.rb", 1), "test_a_b_c_0001.rb")

    def test_suite_of_name(self) -> None:
        for suite in rb_seeds.SUITES:
            with self.subTest(suite=suite.name):
                name = rb_seeds.seed_name(suite.name, f"{suite.folders[0]}/x/y/z.rb", 3)
                self.assertEqual(name.split("_", 1)[0], suite.name)


def make_mruby(root: Path) -> None:
    """Write a small mruby source folder."""
    write(root / "include" / "mruby" / "version.h", VERSION_H)
    write(
        root / "test" / "t" / "a.rb",
        "assert('one') do\n  assert_equal 1, 1\nend\nassert('two') do\n  x = 2\nend\n",
    )
    write(root / "test" / "t" / "b.rb", "assert('same as two') do\n  x = 2\nend\n")
    write(root / "test" / "assert.rb", "def assert; end\n")
    write(
        root / "mrbgems" / "mruby-x" / "test" / "x.rb",
        "assert('big') do\n" + "  y = 1\n" * 3000 + "end\nassert('blank') do\n\nend\n",
    )
    write(root / "mrbgems" / "mruby-x" / "mrblib" / "x.rb", "assert('lib') do\n  z = 1\nend\n")
    write(root / "mrbgems" / "mruby-y" / "test" / "y.rb", "assert('broken') do\n  z = 1\n")
    write(root / "benchmark" / "bm_one.rb", "puts 1\n")
    write(root / "benchmark" / "plot.gpl", "plot\n")


class BuildSeedsTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / "mruby"
        make_mruby(self.root)

    def files(self, folder: Path) -> dict:
        return {p.relative_to(folder).as_posix(): p.read_text() for p in sorted(folder.rglob("*")) if p.is_file()}

    def test_build(self) -> None:
        seeds = self.tmp / "seeds"
        summary = rb_seeds.build_seeds(self.root, seeds)
        equal_helper = {h.name: h for h in rb_seeds.HELPERS}["assert_equal"].source
        self.assertEqual(
            self.files(seeds),
            {
                "benchmark/benchmark_bm_one.rb": "puts 1\n",
                "test/test_a_0001.rb": equal_helper + "  assert_equal 1, 1\n",
                "test/test_a_0004.rb": "  x = 2\n",
            },
        )
        self.assertEqual(summary.files, Counter(test=2, mrbgems=2, benchmark=1))
        self.assertEqual(summary.seeds, Counter(test=2, benchmark=1))
        self.assertEqual(
            summary.dropped,
            {
                "test": Counter(duplicate=1),
                "mrbgems": Counter({"too-large": 1, "empty": 1, "no-end": 1}),
                "benchmark": Counter(),
            },
        )

    def test_size_limit(self) -> None:
        seeds = self.tmp / "seeds"
        summary = rb_seeds.build_seeds(self.root, seeds, max_bytes=len("  x = 2\n"))
        self.assertEqual(summary.seeds, Counter(test=1, benchmark=1))
        self.assertEqual(summary.dropped["test"], Counter({"too-large": 1, "duplicate": 1}))

    def test_process_calls(self) -> None:
        # A seed that starts a shell command is dropped. One backtick in a
        # string is not a command.
        write(
            self.root / "test" / "t" / "c.rb",
            "assert('popen') do\n  IO.popen('ls') { |io| io.read }\nend\n"
            "assert('command') do\n  x = `ls`\nend\n"
            "assert('command 2') do\n  x = %x(ls)\nend\n"
            "assert('one backtick') do\n  s = '<\\\\`>'\nend\n",
        )
        summary = rb_seeds.build_seeds(self.root, self.tmp / "seeds")
        self.assertEqual(summary.dropped["test"], Counter(duplicate=1, process=3))
        self.assertTrue((self.tmp / "seeds" / "test" / "test_c_0010.rb").is_file())

    def test_more_process_calls(self) -> None:
        write(
            self.root / "test" / "t" / "c.rb",
            "assert('pipe open') do\n  open('|ls') { |f| f.read }\nend\n"
            "assert('pipe open 2') do\n  x = open \"|ls\"\nend\n"
            "assert('_popen') do\n  IO._popen('ls')\nend\n"
            "assert('file open') do\n  open('x.txt')\nend\n",
        )
        summary = rb_seeds.build_seeds(self.root, self.tmp / "seeds")
        self.assertEqual(summary.dropped["test"], Counter(duplicate=1, process=3))
        self.assertTrue((self.tmp / "seeds" / "test" / "test_c_0010.rb").is_file())

    def test_network_calls(self) -> None:
        # A seed that uses a socket or resolves a host name is dropped.
        # FileTest.socket? only reads the file system.
        classes = ["Socket", "Addrinfo", "UDPSocket", "TCPSocket", "TCPServer"]
        classes += ["IPSocket", "UNIXSocket", "UNIXServer", "BasicSocket"]
        text = "".join(f"assert('{name}') do\n  x = {name}.new\nend\n" for name in classes)
        text += "assert('socket? only') do\n  FileTest.socket?('/tmp')\nend\n"
        text += "assert('SocketError name') do\n  e = SocketError\nend\n"
        write(self.root / "test" / "t" / "c.rb", text)
        summary = rb_seeds.build_seeds(self.root, self.tmp / "seeds")
        self.assertEqual(summary.dropped["test"], Counter(duplicate=1, network=len(classes)))
        kept = sorted(p.name for p in (self.tmp / "seeds" / "test").iterdir())
        self.assertEqual(kept, ["test_a_0001.rb", "test_a_0004.rb", "test_c_0028.rb", "test_c_0031.rb"])

    def test_deterministic(self) -> None:
        rb_seeds.build_seeds(self.root, self.tmp / "s1")
        rb_seeds.build_seeds(self.root, self.tmp / "s2")
        self.assertEqual(self.files(self.tmp / "s1"), self.files(self.tmp / "s2"))

    def test_non_empty_folder(self) -> None:
        write(self.tmp / "seeds" / "x", "x")
        with self.assertRaises(SystemExit):
            rb_seeds.build_seeds(self.root, self.tmp / "seeds")

    def test_source_version(self) -> None:
        self.assertEqual(rb_seeds.source_version(self.root), "4.0.0")
        self.assertEqual(rb_seeds.source_version(self.tmp), "")


class MainTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / "mruby"
        make_mruby(self.root)

    def assert_one_line_error(self, code: int, err: str) -> None:
        self.assertEqual(code, 2)
        lines = err.splitlines()
        self.assertEqual(len(lines), 1, err)
        self.assertTrue(lines[0].startswith("[-]"), err)

    def test_fetch_from_source(self) -> None:
        dest = self.tmp / "dest"
        code, out, _ = run_main(["fetch", "--source", str(self.root), str(dest)])
        self.assertEqual(code, 0)
        self.assertTrue((dest / "seeds" / "test" / "test_a_0001.rb").is_file())
        summary = (dest / "summary.txt").read_text()
        self.assertIn(f"test {rb_seeds.MRUBY_COMMIT}\n  files: 2\n  seeds: 2\n  dropped duplicate: 1\n", summary)
        self.assertEqual(out, summary)

    def test_fetch_other_version(self) -> None:
        write(self.root / "include" / "mruby" / "version.h", VERSION_H.replace("MINOR 0", "MINOR 1"))
        code, _, err = run_main(["fetch", "--source", str(self.root), str(self.tmp / "dest")])
        self.assert_one_line_error(code, err)
        self.assertIn("4.1.0", err)

    def test_fetch_downloads_the_pinned_commit(self) -> None:
        with mock.patch.object(rb_seeds, "fetch_repo", return_value=self.root) as fetch:
            code, _, _ = run_main(["fetch", str(self.tmp / "dest")])
        self.assertEqual(code, 0)
        url, commit, paths, work = fetch.call_args.args
        self.assertEqual((url, commit), (rb_seeds.MRUBY_URL, rb_seeds.MRUBY_COMMIT))
        self.assertEqual(sorted(paths), ["benchmark", "include/mruby", "mrbgems", "test/t"])
        self.assertEqual(work, self.tmp / "dest" / "src" / "mruby")
        self.assertTrue((self.tmp / "dest" / "seeds" / "benchmark" / "benchmark_bm_one.rb").is_file())

    def test_fetch_non_empty_seeds(self) -> None:
        write(self.tmp / "dest" / "seeds" / "x", "x")
        with mock.patch.object(rb_seeds, "fetch_repo") as fetch:
            code, _, err = run_main(["fetch", str(self.tmp / "dest")])
        fetch.assert_not_called()
        self.assert_one_line_error(code, err)

    def test_filter(self) -> None:
        engine = self.tmp / "engine.sh"
        write(engine, '#!/bin/sh\ngrep -q "x = 2" "$1" && exit 1\nexit 0\n')
        engine.chmod(0o755)
        dest = self.tmp / "dest"
        self.assertEqual(run_main(["fetch", "--source", str(self.root), str(dest)])[0], 0)
        code, out, _ = run_main(
            ["filter", "--cmd", f"sh {engine} {{seed}}", str(dest / "seeds"), str(self.tmp / "kept")]
        )
        self.assertEqual(code, 0)
        kept = sorted(p.name for p in (self.tmp / "kept").rglob("*") if p.is_file())
        self.assertEqual(kept, ["benchmark_bm_one.rb", "test_a_0001.rb"])
        rows = [line.split() for line in out.splitlines()]
        self.assertEqual(rows[0], ["Suite", "Seeds", "Kept", "Failed", "Timeout", "Crash"])
        self.assertEqual(rows[-1], ["total", "3", "2", "1", "0", "0"])

    def test_filter_needs_seed_placeholder(self) -> None:
        dest = self.tmp / "dest"
        self.assertEqual(run_main(["fetch", "--source", str(self.root), str(dest)])[0], 0)
        code, _, err = run_main(["filter", "--cmd", "sh -c true", str(dest / "seeds"), str(self.tmp / "kept")])
        self.assert_one_line_error(code, err)

    def test_count(self) -> None:
        dest = self.tmp / "dest"
        self.assertEqual(run_main(["fetch", "--source", str(self.root), str(dest)])[0], 0)
        code, out, _ = run_main(["count", str(dest / "seeds")])
        self.assertEqual(code, 0)
        rows = [line.split() for line in out.splitlines()]
        self.assertEqual(rows, [["Suite", "Seeds"], ["benchmark", "1"], ["test", "2"], ["total", "3"]])


if __name__ == "__main__":
    unittest.main()
