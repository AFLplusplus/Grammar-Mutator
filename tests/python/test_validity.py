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
"""Unit tests for grammar_mutator.campaign.validity.

Run them with `make test-python`.
"""

from __future__ import annotations

import contextlib
import io
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from grammar_mutator.campaign import validity as v

ROOT = Path(__file__).resolve().parents[2]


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
  child) (sleep 1; touch "$f.alive") & sleep 10 ;;
  orphan) (sleep 1; touch "$f.alive") & exit 0 ;;
  segv) kill -SEGV $$ ;;
  bytes) printf '\377\000Unhandled exception: SyntaxError: y\n'; exit 1 ;;
  big) head -c 1048576 /dev/zero | tr '\0' 'a'; echo
       echo "Unhandled exception: ReferenceError: z is not defined [f:2:2]"; exit 1 ;;
  where) echo "Unhandled exception: Error: at [$f:1:1]"; exit 1 ;;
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
        for target in ("js", "ruby", "qjs"):
            with self.subTest(target=target):
                self.assertEqual(v.classify(target, 0, False, "x\n"), ("ok", ""))
                self.assertEqual(v.classify(target, None, True, "x\n"), ("timeout", ""))
                self.assertEqual(v.classify(target, -11, False, ""), ("signal11", ""))
                self.assertEqual(
                    v.classify(target, 10, False, "\nout of memory\n"),
                    ("exit10", "out of memory"),
                )
                self.assertEqual(v.classify(target, 1, False, "junk\n"), ("error-other", "junk"))

    def test_classify_js(self) -> None:
        text = "Unhandled exception: TypeError: Expected a function [out/rules/s0001-00002:3:5]\n"
        self.assertEqual(v.classify("js", 1, False, text), ("TypeError", text.strip()))
        self.assertEqual(v.normalize("js", text.strip()), "TypeError: Expected a function")
        # JerryScript cuts a message at 63 characters, also inside the position
        cut = "Unhandled exception: SyntaxError: Invalid left-hand side in assignment [recursive/s0"
        self.assertEqual(v.normalize("js", cut), "SyntaxError: Invalid left-hand side in assignment")
        self.assertEqual(v.normalize("js", "Unhandled exception: Error: a [b"), "Error: a")
        self.assertEqual(v.normalize("js", "Unhandled exception: Error: a [1, 2"), "Error: a [1, 2")

    def test_classify_js_thrown_values(self) -> None:
        # A thrown value that is not an error object has no error name
        for text in (
            "Unhandled exception: 42\n",
            "Unhandled exception: bad thing\n",
            "Unhandled exception: [object Object]\n",
        ):
            self.assertEqual(v.classify("js", 1, False, text)[0], "error-other", text)
        self.assertEqual(v.classify("js", 1, False, "Unhandled exception: Error\n")[0], "Error")
        self.assertEqual(
            v.classify("js", 1, False, "Unhandled exception: RangeError [f:1:1]\n")[0],
            "RangeError",
        )

    def test_classify_ruby(self) -> None:
        syn = "a:2:0: syntax error, unexpected end of file, expecting ')'\n"
        self.assertEqual(v.classify("ruby", 1, False, syn), ("SyntaxError", syn.strip()))
        run = "trace (most recent call last):\nb:1: undefined method 'foo' for Object (NoMethodError)\n"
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
        parse = "rules/s0000-00006:6:20: duplicated argument name\n"
        self.assertEqual(v.classify("ruby", 1, False, parse), ("SyntaxError", parse.strip()))
        self.assertEqual(v.normalize("ruby", parse.strip()), "duplicated argument name")
        # An exception with no message: mruby prints the class with no
        # parentheses
        bare = "trace (most recent call last):\nrandom/s0024-00032:3: RuntimeError\n"
        self.assertEqual(
            v.classify("ruby", 1, False, bare),
            ("RuntimeError", "random/s0024-00032:3: RuntimeError"),
        )
        # Only a parse error of the file counts as a syntax error, not a
        # program that prints the words
        printed = "syntax error here\nb:1: bad (ArgumentError)\n"
        self.assertEqual(v.classify("ruby", 1, False, printed)[0], "ArgumentError")
        # A trace line of a runtime error is not a parse error
        trace = "trace (most recent call last):\n\t[1] b:3:in foo\nb:1: x (NameError)\n"
        self.assertEqual(v.classify("ruby", 1, False, trace)[0], "NameError")

    def test_classify_qjs(self) -> None:
        # qjs prints the error as a string, then the stack trace for an
        # error object
        text = "SyntaxError: unexpected token in expression: ';'\n    at rules/s0000-00001:2\n\n"
        self.assertEqual(
            v.classify("qjs", 1, False, text),
            ("SyntaxError", "SyntaxError: unexpected token in expression: ';'"),
        )
        self.assertEqual(
            v.normalize("qjs", "TypeError: cannot read property 'p' of null"),
            "TypeError: cannot read property 'p' of null",
        )
        # A message of two lines: the name is on the first line
        text = "Error: a\nb\n    at f (rules/s0000-00002:3)\n    at <eval> (rules/s0000-00002:5)\n"
        self.assertEqual(v.classify("qjs", 1, False, text), ("Error", "Error: a"))
        # The output of the program can come before the error. The error is
        # the last line with a name before the first stack line.
        text = "Note: one\nInternalError: stack overflow\n    at f (r:1)\n"
        self.assertEqual(v.classify("qjs", 1, False, text)[0], "InternalError")
        text = "RangeError\n    at <eval> (r:1)\n\nNote: one\n"
        self.assertEqual(v.classify("qjs", 1, False, text)[0], "RangeError")

    def test_classify_qjs_thrown_values(self) -> None:
        # A thrown value that is not an error object has no stack trace, so
        # it has no error name, also if its text looks like one
        for text in (
            "5\n",
            "[object Object]\n",
            "Test262Error: bad value\n",
            "ERROR: bad result\n",
            "    at f (r:1)\n",
        ):
            self.assertEqual(v.classify("qjs", 1, False, text)[0], "error-other", text)

    def test_classify_qjs_error_without_a_stack(self) -> None:
        # The parser of QuickJS throws some syntax errors with an empty stack
        # trace: the error line, then an empty line. The error class of
        # QuickJS on that line names the error.
        text = "SyntaxError: unparenthesized unary expression can't appear on the left-hand side of '**'\n\n"
        self.assertEqual(v.classify("qjs", 1, False, text), ("SyntaxError", text.strip()))
        # qjs writes the output of the program after the error, because
        # stderr has no buffer. A name in the output of the program, or in a
        # thrown string, does not count.
        # print(new TypeError("x")); throw 5;
        self.assertEqual(v.classify("qjs", 1, False, "5\nTypeError: x\n")[0], "error-other")
        # throw "SyntaxError: fake"
        self.assertEqual(v.classify("qjs", 1, False, "SyntaxError: fake\n")[0], "error-other")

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
            ("trim", "where", "Error"),
            ("trim", "orphan", "ok"),
        ]
        lines = []
        for i, (stage, action, _) in enumerate(cases):
            rel = f"{stage}/s0000-{i:05d}"
            write(out / rel, action + "\n")
            lines.append(f"{stage}\t{rel}\tseed.js\t{len(action) + 1}\n")
        write(out / "outputs.tsv", "".join(lines))
        results = self.dir / "results-js.tsv"
        begin = time.monotonic()
        v.classify_dir("js", out, results, 300, 4, {"jerry": str(fake), "shims": "/dev/null"})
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
        # The target runs in OUT_DIR with the relative path, so a message
        # does not hold the folder of the outputs
        self.assertEqual(rows[7][3], "Unhandled exception: Error: at [trim/s0000-00007:1:1]")
        # The children of the target die with it: after a timeout ("child")
        # and after a normal end ("orphan")
        time.sleep(1.5)
        self.assertEqual(sorted(p.name for p in out.rglob("*.alive")), [])

    def test_output_stays_in_memory(self) -> None:
        # A target that prints until the limit stops it: the output must not
        # go to a file on disk, and only the first part stays
        flood = self.dir / "flood"
        write(flood, "#!/bin/sh\nyes 'a long line of output'\n")
        flood.chmod(0o755)
        no_file = AssertionError("run_output must not write the output to a file")
        with mock.patch("tempfile.TemporaryFile", side_effect=no_file), mock.patch(
            "tempfile.NamedTemporaryFile", side_effect=no_file
        ):
            returncode, timed_out, text = v.run_output([str(flood)], 300)
        self.assertTrue(timed_out)
        self.assertIsNone(returncode)
        self.assertEqual(len(text.encode("utf-8")), v.OUTPUT_LIMIT)
        self.assertTrue(text.startswith("a long line of output\n"))

    def test_output_can_hold_only_stderr(self) -> None:
        # A sanitizer report goes to stderr after the program output. With
        # keep_stdout=False, a long program output does not push it out.
        target = self.dir / "noisy"
        write(target, "#!/bin/sh\nyes 'program output' | head -c 200000\necho 'the report' >&2\nexit 3\n")
        target.chmod(0o755)
        returncode, timed_out, text = v.run_output([str(target)], 5000, keep_stdout=False)
        self.assertFalse(timed_out)
        self.assertEqual(returncode, 3)
        self.assertEqual(text, "the report\n")

    def test_output_can_keep_the_end(self) -> None:
        # A sanitizer report comes last. With keep_tail, a long stderr output
        # before it does not push it out of the kept part.
        target = self.dir / "warns"
        write(target, "#!/bin/sh\nyes 'a warning' | head -c 200000 >&2\necho 'the report' >&2\nexit 3\n")
        target.chmod(0o755)
        returncode, timed_out, text = v.run_output([str(target)], 5000, keep_stdout=False, keep_tail=True)
        self.assertEqual((returncode, timed_out), (3, False))
        self.assertTrue(text.endswith("a warning\nthe report\n"), text[-40:])
        self.assertEqual(len(text.encode("utf-8")), v.OUTPUT_LIMIT)

    def test_classify_cli(self) -> None:
        fake = self.dir / "jerry"
        write(fake, FAKE_JERRY)
        fake.chmod(0o755)
        out = self.dir / "out"
        write(out / "seed/s0000-00000", "ok\n")
        write(out / "outputs.tsv", "seed\tseed/s0000-00000\tseed.js\t3\n")
        results = self.dir / "r.tsv"
        status, _, err = run_cli(
            [
                "classify",
                "js",
                str(out),
                str(results),
                "--timeout-ms",
                "500",
                "--jobs",
                "2",
                "--jerry",
                str(fake),
                "--shims",
                "/dev/null",
            ]
        )
        self.assertEqual(status, 0, err)
        self.assertEqual(results.read_text(), "seed\tseed/s0000-00000\tok\t\n")

    def test_classify_cli_qjs(self) -> None:
        # A fake qjs: it checks its options, and the first line of the output
        # file says what to do
        fake = self.dir / "qjs"
        write(
            fake,
            "#!/bin/sh\n"
            '[ "$1" = --script ] && [ "$2" = -I ] && [ "$3" = /dev/null ] || exit 7\n'
            'case "$(head -n 1 "$4")" in\n'
            "  ok) exit 0 ;;\n"
            '  syntax) echo "SyntaxError: expecting \';\'" >&2; echo "    at $4:1" >&2; exit 1 ;;\n'
            "esac\n"
            "exit 3\n",
        )
        fake.chmod(0o755)
        out = self.dir / "out"
        write(out / "seed/s0000-00000", "ok\n")
        write(out / "rules/s0000-00001", "syntax\n")
        write(out / "outputs.tsv", "seed\tseed/s0000-00000\tseed.js\t3\nrules\trules/s0000-00001\tseed.js\t7\n")
        results = self.dir / "r.tsv"
        argv = ["classify", "qjs", str(out), str(results), "--qjs", str(fake), "--shims", "/dev/null"]
        status, _, err = run_cli(argv)
        self.assertEqual(status, 0, err)
        self.assertEqual(
            results.read_text(),
            "seed\tseed/s0000-00000\tok\t\nrules\trules/s0000-00001\tSyntaxError\tSyntaxError: expecting ';'\n",
        )


SETTINGS = """\
sample: 50
rng_seed: 1
steps: 25
trims: 25
timeout_ms: 1000
outputs_js: outputs seeds=50 trees=49 rules=100 random=0 recursive=0 splice=0 trim=100 empty=3
"""


def results_lines() -> str:
    """10 seed lines, 100 rules lines, and 100 trim lines."""
    lines = [f"seed\tseed/s{i:04d}-00000\tok\t" for i in range(10)]
    classes = ["ok"] * 50 + ["SyntaxError"] * 40 + ["ReferenceError"] * 9 + ["URIError"]
    for k, cls in enumerate(classes):
        if cls == "SyntaxError":
            msg = (
                "Unhandled exception: SyntaxError: Expected ')' [f:1:1]"
                if k % 2
                else "Unhandled exception: SyntaxError: Unexpected token | x [f:2:3]"
            )
        elif cls == "ok":
            msg = ""
        else:
            msg = f"Unhandled exception: {cls}: z [f:1:1]"
        lines.append(f"rules\trules/s0000-{k:05d}\t{cls}\t{msg}")
    classes = ["ok"] * 90 + ["timeout"] * 5 + ["signal11"] * 5
    for k, cls in enumerate(classes):
        lines.append(f"trim\ttrim/s0001-{k:05d}\t{cls}\t")
    return "\n".join(lines) + "\n"


class ReportTest(TempDirTest):
    def setUp(self) -> None:
        super().setUp()
        self.result = self.dir / "2026-12-02"
        write(self.result / "settings.txt", SETTINGS)
        write(self.result / "results-js.tsv", results_lines())

    def js_table(self) -> list:
        text = v.render(self.result)
        part = text[text.index("## JavaScript (JerryScript)") :]
        return [line for line in part.splitlines() if line.startswith("| ")][:8]

    def test_table_rows_and_columns(self) -> None:
        rows = [[c.strip() for c in line.strip("|").split("|")] for line in self.js_table()]
        self.assertEqual(
            rows[0],
            ["Stage", "Outputs", "OK", "SyntaxError", "ReferenceError", "Other error", "Timeout", "Signal"],
        )
        self.assertEqual(
            [r[0] for r in rows[1:]],
            ["seed", "rules", "random", "recursive", "splice", "trim", "all"],
        )
        by_stage = {r[0]: r for r in rows[1:]}
        self.assertEqual(by_stage["all"][1], "200")
        self.assertEqual(by_stage["all"][2], "70.0%")
        self.assertEqual(by_stage["all"][5], "0.5%")  # URIError
        self.assertEqual(by_stage["rules"][3], "40.0%")
        self.assertEqual(by_stage["trim"][6], "5.0%")
        self.assertEqual(by_stage["trim"][7], "5.0%")
        self.assertEqual(by_stage["seed"][1], "10")
        self.assertEqual(by_stage["seed"][2], "100.0%")
        self.assertEqual(by_stage["random"][1], "0")
        self.assertEqual(by_stage["random"][2:], ["—"] * 6)

    def test_token_row(self) -> None:
        # The outputs of the token stage get their own row, between splice
        # and trim. A check without them has no token row.
        token = "".join(f"token\ttoken/s0002-{k:05d}\t{cls}\t\n" for k, cls in enumerate(["ok"] * 3 + ["SyntaxError"]))
        write(self.result / "results-js.tsv", results_lines() + token)
        settings = (self.result / "settings.txt").read_text(encoding="utf-8")
        write(self.result / "settings.txt", settings.replace("splice=0 trim", "splice=0 token=4 trim"))
        text = v.render(self.result)
        part = text[text.index("## JavaScript (JerryScript)") :]
        rows = [[c.strip() for c in line.strip("|").split("|")] for line in part.splitlines() if line.startswith("| ")]
        self.assertEqual(
            [r[0] for r in rows[1:9]],
            ["seed", "rules", "random", "recursive", "splice", "token", "trim", "all"],
        )
        by_stage = {r[0]: r for r in rows[1:9]}
        self.assertEqual(by_stage["token"][1:4], ["4", "75.0%", "25.0%"])
        self.assertEqual(by_stage["all"][1], "204")

    def test_settings_table_shows_the_mutator_settings(self) -> None:
        def rows() -> list:
            text = v.render(self.result)
            part = text[text.index("## Settings") : text.index("## JavaScript")]
            return [line for line in part.splitlines() if line.startswith("| Mutator setting")]

        # A check with no --env setting has no row, so older results stay
        self.assertEqual(rows(), [])
        write(self.result / "settings.txt", SETTINGS + "env_STAGE_WEIGHTS: adaptive\nenv_TRIMMING_STEPS: 3\n")
        self.assertEqual(
            rows(),
            ["| Mutator setting STAGE\\_WEIGHTS | adaptive |", "| Mutator setting TRIMMING\\_STEPS | 3 |"],
        )

    def test_signals_are_listed(self) -> None:
        text = v.render(self.result)
        for k in range(95, 100):
            self.assertIn(f"trim/s0001-{k:05d}", text)

    def test_messages(self) -> None:
        text = v.render(self.result)
        part = text[text.index("SyntaxError", text.index("Common messages")) :]
        self.assertIn("| 20 | SyntaxError: Expected ')' |", part)
        self.assertIn("| 20 | SyntaxError: Unexpected token \\| x |", part)

    def test_markdown_characters_in_messages(self) -> None:
        # A message shows as it is: no table cell break, code span, emphasis,
        # link, or HTML tag
        self.assertEqual(
            v.md_escape("a|b`c*d_e<f>[g]\\h"),
            "a\\|b\\`c\\*d\\_e&lt;f&gt;\\[g\\]\\\\h",
        )

    def test_seed_and_tree_counts(self) -> None:
        text = v.render(self.result)
        self.assertIn("Seeds: 50, with a tree: 49.", text)
        self.assertIn("(empty outputs not written: 3)", text)

    def test_dropped_count(self) -> None:
        # A newer outputs record also counts the outputs that the mutator dropped
        settings = (self.result / "settings.txt").read_text(encoding="utf-8")
        write(self.result / "settings.txt", settings.replace("empty=3", "empty=3 dropped=7"))
        text = v.render(self.result)
        self.assertIn(
            "(empty outputs not written: 3; outputs that the mutator dropped: 7)",
            text,
        )

    def test_check(self) -> None:
        with self.subTest(case="update_readme"):
            self.assertEqual(v.update_readme(self.result, check=True), 1)
            self.assertEqual(v.update_readme(self.result, check=False), 0)
            self.assertEqual(v.update_readme(self.result, check=True), 0)
            readme = self.result / "README.md"
            text = readme.read_text(encoding="utf-8")
            self.assertTrue(text.startswith("# Validity check 2026-12-02\n"))
            text = text.replace("Write this section by hand.", "My notes.", 1)
            readme.write_text(text, encoding="utf-8")
            self.assertEqual(v.update_readme(self.result, check=True), 0)
            self.assertEqual(v.update_readme(self.result, check=False), 0)
            self.assertIn("My notes.", readme.read_text(encoding="utf-8"))
            text = readme.read_text(encoding="utf-8").replace("70.0%", "71.0%")
            readme.write_text(text, encoding="utf-8")
            self.assertEqual(v.update_readme(self.result, check=True), 1)
        # The command line starts again with no README
        (self.result / "README.md").unlink(missing_ok=True)
        with self.subTest(case="report cli"):
            status, _, err = run_cli(["report", str(self.result), "--check"])
            self.assertEqual(status, 1)
            status, _, err = run_cli(["report", str(self.result)])
            self.assertEqual(status, 0, err)
            status, _, err = run_cli(["report", str(self.result), "--check"])
            self.assertEqual(status, 0, err)


class TargetTableTest(TempDirTest):
    def test_targets_cli(self) -> None:
        # The container script reads the target names and grammars from here
        status, out, err = run_cli(["targets"])
        self.assertEqual(status, 0, err)
        # The third word is the mutator build: /opt/gm-<build>
        self.assertEqual(out, "js javascript js\nruby ruby ruby\nqjs javascript js\n")

    def test_targets_filter(self) -> None:
        # --only keeps the named targets, in the order of the table
        for names in ("js,ruby", "ruby,js"):
            with self.subTest(names=names):
                status, out, err = run_cli(["targets", "--only", names])
                self.assertEqual(status, 0, err)
                self.assertEqual(out, "js javascript js\nruby ruby ruby\n")
        status, out, err = run_cli(["targets", "--only", "ruby"])
        self.assertEqual((status, out), (0, "ruby ruby ruby\n"), err)
        for names in ("js,lua", "", "js,,ruby", "js,js"):
            with self.subTest(names=names):
                status, out, err = run_cli(["targets", "--only", names])
                self.assertEqual(status, 2)
                self.assertEqual(out, "")
                self.assertIn("--only", err)

    def test_a_new_target_needs_only_a_table_entry(self) -> None:
        extra = v.Target(
            command=lambda file, _paths: ["lua", file],
            error=lambda _lines: None,
            normalize=lambda message: message,
            title="Lua (Lua 5.4)",
            grammar="lua",
        )
        result = self.dir / "r"
        write(result / "settings.txt", "outputs_lua: outputs seeds=2 trees=2 empty=0\n")
        write(result / "results-lua.tsv", "rules\trules/s0000-00000\tok\t\n")
        with mock.patch.dict(v.TARGETS, {"lua": extra}):
            text = v.render(result)
            _status, out, _ = run_cli(["targets"])
        self.assertIn("## Lua (Lua 5.4)", text)
        self.assertIn("Seeds: 2, with a tree: 2.", text)
        self.assertEqual(out.splitlines()[-1], "lua lua lua")


class CommittedResultsTest(unittest.TestCase):
    def test_committed_results_are_up_to_date(self) -> None:
        root = ROOT / "doc" / "validity"
        folders = sorted(p for p in root.glob("*") if (p / "README.md").is_file())
        for folder in folders:
            with self.subTest(folder=folder.name):
                self.assertEqual(v.update_readme(folder, check=True), 0)


class CliTest(unittest.TestCase):
    def test_classify_jobs_default_to_the_usable_cpus(self) -> None:
        # In a container with fewer CPUs, os.cpu_count() still counts all
        # CPUs of the host. More runs at the same time give more timeouts.
        with mock.patch.object(v.os, "sched_getaffinity", create=True, return_value={2, 5, 7}):
            self.assertEqual(v.default_jobs(), 3)
            with mock.patch.object(v, "classify_dir") as classify_dir:
                status, _, err = run_cli(["classify", "qjs", "out", "r.tsv"])
        self.assertEqual(status, 0, err)
        self.assertEqual(classify_dir.call_args[0][4], 3)
        with mock.patch.object(v.os, "sched_getaffinity", create=True, side_effect=AttributeError):
            self.assertEqual(v.default_jobs(), v.os.cpu_count() or 1)

    def test_cli_usage(self) -> None:
        status, _, _ = run_cli([])
        self.assertEqual(status, 2)
        status, _, _ = run_cli(["bogus"])
        self.assertEqual(status, 2)


if __name__ == "__main__":
    unittest.main()
