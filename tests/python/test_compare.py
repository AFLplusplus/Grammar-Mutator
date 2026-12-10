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
"""Unit tests for grammar_mutator.campaign.compare."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from grammar_mutator.campaign import compare as c
from grammar_mutator.coverage.report import FORMAT, VERSION


def write_report(
    folder: Path, name: str, covered: int, functions: list, *, above: int | None = 7, reachable: int = 1000
) -> None:
    """Write a small coverage.json for the run folder NAME.

    FUNCTIONS is a list of (name, file, covered regions) of included functions.
    """
    pair = {"covered": covered, "count": reachable}
    report = {
        "format": FORMAT,
        "version": VERSION,
        "scopes": {
            "all": {"totals": {"corpus": {"regions": pair}}, "above_seeds": None},
            "included": {
                "totals": {"corpus": {"regions": pair}},
                "above_seeds": None if above is None else {"regions": above, "functions": 1},
            },
        },
        "functions": [
            {
                "name": fname,
                "file": ffile,
                "line": 1,
                "count": 1,
                "excluded": False,
                "regions": {"covered": regions, "count": 10},
            }
            for fname, ffile, regions in functions
        ],
    }
    (folder / name).mkdir(parents=True)
    (folder / name / "coverage.json").write_text(json.dumps(report), encoding="utf-8")


def run_main(argv: list) -> tuple:
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        status = c.main(argv)
    return status, out.getvalue(), err.getvalue()


class StatisticsTest(unittest.TestCase):
    def test_a12(self) -> None:
        self.assertEqual(c.a12([1, 2, 3], [1, 2, 3]), 0.5)
        self.assertEqual(c.a12([4, 5, 6], [1, 2, 3]), 1.0)
        self.assertEqual(c.a12([1, 2], [2, 3]), 0.125)

    def test_mann_whitney_exact(self) -> None:
        self.assertAlmostEqual(c.mann_whitney_p([4, 5, 6], [1, 2, 3]), 0.1)
        self.assertEqual(c.mann_whitney_p([1, 2, 3], [1, 2, 3]), 1.0)
        self.assertAlmostEqual(c.mann_whitney_p([1, 2, 3, 4], [5, 6, 7, 8]), 2 / 70)

    def test_mann_whitney_ties_use_mid_ranks(self) -> None:
        # The ranks of all six values are 1, 3, 3, 3, 5, 6. The first sample has
        # the rank sum 7. Of the 20 splits, 3 have a sum of 7 or less and 3 have
        # a sum of 14 or more.
        self.assertAlmostEqual(c.mann_whitney_p([1, 2, 2], [2, 3, 4]), 0.3)

    def test_mann_whitney_limit(self) -> None:
        with self.assertRaises(ValueError):
            c.mann_whitney_p(list(range(11)), [1])

    def test_verdict_needs_every_run_above(self) -> None:
        self.assertFalse(c.verdict([110, 120, 130], {"t": [100, 105, 111]}, 1000, 0.0).all_above)
        self.assertTrue(c.verdict([110, 120, 130], {"t": [100, 105, 109]}, 1000, 0.0).all_above)

    def test_verdict_checks_each_tool(self) -> None:
        got = c.verdict([110, 120, 130], {"a": [100, 101, 102], "b": [100, 105, 111]}, 1000, 0.0)
        self.assertFalse(got.all_above)

    def test_verdict_needs_the_margin(self) -> None:
        subject = [116, 120, 130]
        others = {"t": [100, 115, 115]}
        got = c.verdict(subject, others, 1000, 1.0)
        self.assertTrue(got.all_above)
        self.assertEqual(got.lead_points, 0.5)
        self.assertFalse(got.met)
        self.assertTrue(c.verdict(subject, others, 1000, 0.5).met)

    def test_verdict_met(self) -> None:
        got = c.verdict([120, 121, 122], {"t": [110, 112, 115]}, 1000, 0.5)
        self.assertTrue(got.all_above)
        self.assertAlmostEqual(got.lead_points, 0.9)
        self.assertTrue(got.met)
        self.assertFalse(c.verdict([120, 121, 122], {"t": [110, 112, 115]}, 1000, 1.0).met)


class ReportTest(unittest.TestCase):
    def test_report_from_a_result_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "coverage"
            for i, covered in enumerate([200, 210, 220], 1):
                write_report(folder, f"js-mixed-{i}", covered, [])
            for i, covered in enumerate([100, 110, 120], 1):
                write_report(folder, f"js-afl-dict-{i}", covered, [])
            write_report(folder, "ruby-mixed-1", 50, [])
            status, out, _ = run_main([tmp])
        self.assertEqual(status, 0)
        js, ruby = out.split("## ruby")
        self.assertIn("## js", js)
        self.assertIn("afl-dict", js)
        self.assertIn("100, 110, 120", js)
        self.assertIn("| 210 |", js)
        self.assertIn("1.00", js)
        self.assertIn("Reachable regions: 1,000", js)
        self.assertIn("Verdict: met (", js)
        self.assertIn("lead 10.00 points", js)
        self.assertNotIn("no verdict", js)
        self.assertIn("no verdict: fewer than 3 runs of mixed", ruby)

    def test_a_short_run_count_of_another_tool_blocks_the_verdict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for i in (1, 2, 3):
                write_report(Path(tmp), f"js-mixed-{i}", 200 + i, [])
            for i in (1, 2):
                write_report(Path(tmp), f"js-afl-dict-{i}", 100 + i, [])
            _, out, _ = run_main([tmp])
        self.assertIn("no verdict: fewer than 3 runs of afl-dict", out)
        self.assertNotIn("Verdict:", out)

    def test_the_newest_replay_folder_is_read(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write_report(Path(tmp) / "coverage", "js-mixed-1", 100, [])
            write_report(Path(tmp) / "coverage-2", "js-mixed-1", 150, [])
            write_report(Path(tmp) / "coverage-10", "js-mixed-1", 170, [])
            _, out, _ = run_main([tmp])
        self.assertIn("coverage-10", out.splitlines()[0])
        self.assertIn("| 170 |", out)

    def test_repeats_sort_by_number(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for i in (1, 2, 10):
                write_report(Path(tmp), f"js-mixed-{i}", i * 100, [])
            _, out, _ = run_main([tmp])
        self.assertIn("100, 200, 1,000", out)

    def test_above_seeds_is_n_a_if_a_run_has_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write_report(Path(tmp), "js-mixed-1", 100, [], above=5)
            write_report(Path(tmp), "js-mixed-2", 100, [], above=None)
            _, out, _ = run_main([tmp])
        self.assertIn("| n/a | n/a | n/a |", out)

    def test_a_wrong_subject_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write_report(Path(tmp), "js-mixed-1", 100, [])
            status, out, err = run_main([tmp, "--subject", "js-mixd"])
            self.assertEqual((status, out), (1, ""))
            self.assertIn("mixd", err)
            status, out, err = run_main([tmp, "--subject", "ruby-mixed"])
            self.assertEqual((status, out), (1, ""))
            self.assertIn("ruby", err)

    def test_a_seed_folder_is_a_row_and_not_a_tool(self) -> None:
        def report(with_seeds: bool) -> str:
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp) / "coverage"
                for i in (1, 2, 3):
                    write_report(folder, f"js-mixed-{i}", 200 + i, [])
                    write_report(folder, f"js-afl-dict-{i}", 100 + i, [])
                if with_seeds:
                    write_report(folder, "seeds-js", 80, [])
                    write_report(folder, "seeds-ruby", 70, [], reachable=500)
                status, out, err = run_main([tmp])
            self.assertEqual((status, err), (0, ""))
            return out

        out = report(True)
        self.assertIn("| seeds | 80 | n/a | n/a | n/a | n/a | n/a | n/a |", out)
        self.assertNotIn("## seeds", out)
        self.assertNotIn("## ruby", out)
        verdict = [line for line in out.splitlines() if line.startswith("Verdict:")]
        self.assertEqual(verdict, [line for line in report(False).splitlines() if line.startswith("Verdict:")])
        self.assertNotIn("Files where seeds", out)

    def test_default_subject_and_option(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "coverage"
            for i in (1, 2, 3):
                write_report(folder, f"js-mixed-{i}", 100 + i, [])
                write_report(folder, f"js-afl-dict-{i}", 200 + i, [])
            _, out, _ = run_main([tmp, "--subject", "js-afl-dict"])
        self.assertIn("lead 10.00", out)

    def test_runs_without_repeats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write_report(Path(tmp), "js-mixed", 100, [])
            _, out, _ = run_main([tmp])
        self.assertIn("no verdict: fewer than 3 runs of mixed", out)

    def test_reachable_totals_must_agree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write_report(Path(tmp), "js-mixed-1", 100, [])
            write_report(Path(tmp), "js-mixed-2", 100, [], reachable=999)
            status, _, err = run_main([tmp])
        self.assertEqual(status, 1)
        self.assertIn("js", err)

    def test_json_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for i in (1, 2, 3):
                write_report(Path(tmp), f"js-mixed-{i}", 120 + i, [])
                write_report(Path(tmp), f"js-nautilus-{i}", 100 + i, [])
            target = Path(tmp) / "out.json"
            run_main([tmp, "--json", str(target)])
            data = json.loads(target.read_text(encoding="utf-8"))
        self.assertTrue(data["js"]["verdict"]["met"])
        self.assertEqual(data["js"]["reachable"], 1000)


class ToolOnlyTest(unittest.TestCase):
    def test_tool_only_files(self) -> None:
        key = ("f", "a.c", 1)
        got = c.tool_only_files([{key: 2}], [{key: 5}])
        self.assertEqual(got[0].file, "a.c")
        self.assertEqual(got[0].regions, 3)
        self.assertEqual(got[0].functions, [("f", 3)])

    def test_tool_only_uses_the_highest_run_and_positive_values(self) -> None:
        f = ("f", "a.c", 1)
        g = ("g", "a.c", 5)
        h = ("h", "b.c", 1)
        subject = [{f: 2, g: 9}, {f: 4, h: 1}]
        tool = [{f: 3, g: 4, h: 1}, {f: 6, g: 1, h: 3}]
        got = {item.file: item for item in c.tool_only_files(subject, tool)}
        # f: 6 - 4 = 2; g: 4 - 9 is negative; h: 3 - 1 = 2
        self.assertEqual(got["a.c"].regions, 2)
        self.assertEqual(got["a.c"].functions, [("f", 2)])
        self.assertEqual(got["b.c"].regions, 2)

    def test_tool_only_limits(self) -> None:
        tool = {(f"f{i}", f"file{i}.c", 1): i + 1 for i in range(30)}
        got = c.tool_only_files([{}], [tool], files=20)
        self.assertEqual(len(got), 20)
        self.assertEqual(got[0].file, "file29.c")
        many = {(f"f{i}", "a.c", 1): i + 1 for i in range(5)}
        top = c.tool_only_files([{}], [many])[0]
        self.assertEqual([name for name, _ in top.functions], ["f4", "f3", "f2"])


if __name__ == "__main__":
    unittest.main()
