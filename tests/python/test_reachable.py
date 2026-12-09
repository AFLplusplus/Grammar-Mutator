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
"""Tests for the exclude lists that come from the linker output (tools/grammar_mutator/coverage/reachable.py)."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from grammar_mutator.coverage import reachable as rc
from grammar_mutator.coverage.report import read_exclude


def gnu(section: str, path: str) -> str:
    return f"removing unused section '{section}' in file '{path}'"


def lld(section: str, path: str) -> str:
    return f"removing unused section {path}:({section})"


def run_cli(argv: list) -> tuple:
    """Run main() and return the status, stdout, and stderr."""
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        status = rc.main(argv)
    return status, out.getvalue(), err.getvalue()


class ReachableTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / "tree"
        for name in ("a.c", "mrbgems/g/src/b.c"):
            self.source(name)

    def source(self, name: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")

    def not_linked(self, *lines: str, functions: list | None = None) -> list:
        """Return the lines of the exclude list that the log gives."""
        log = self.tmp / "link.log"
        log.write_text("\n".join(lines) + "\n", encoding="utf-8")
        out = self.tmp / "exclude.txt"
        argv = ["not-linked", str(log), str(self.root), str(out)]
        if functions is not None:
            names = self.tmp / "functions.json"
            names.write_text(json.dumps({"functions": functions}), encoding="utf-8")
            argv += ["--functions", str(names)]
        self.status, self.stdout, self.stderr = run_cli(argv)
        return out.read_text(encoding="utf-8").splitlines() if self.status == 0 else []

    def entry(self, name: str, function: str) -> str:
        return f"{self.root / name} {function}"

    def test_not_linked_reads_both_linker_forms(self) -> None:
        lines = self.not_linked(
            gnu(".text.on_a", "build/a.o"),
            lld(".text.on_b", "build/libmruby.a(b.o)"),
            gnu(".text.on_c", "build/libmruby.a(b.o)"),
            lld(".text.on_d", "build/a.o"),
        )
        self.assertEqual(
            [line for line in lines if not line.startswith("#")],
            [
                self.entry("a.c", "on_a"),
                self.entry("a.c", "on_d"),
                self.entry("mrbgems/g/src/b.c", "on_b"),
                self.entry("mrbgems/g/src/b.c", "on_c"),
            ],
        )

    def test_not_linked_groups_by_file_with_the_reason(self) -> None:
        reason = "# not linked: the linker removed this function"
        lines = self.not_linked(gnu(".text.f", "a.o"), gnu(".text.g", "a.o"), gnu(".text.h", "libmruby.a(b.o)"))
        self.assertEqual(
            lines,
            [
                reason,
                self.entry("a.c", "f"),
                self.entry("a.c", "g"),
                reason,
                self.entry("mrbgems/g/src/b.c", "h"),
            ],
        )
        # The reader of the report module takes the list
        exclusion = read_exclude(self.tmp / "exclude.txt")
        self.assertEqual(len(exclusion.functions), 3)

    def test_the_four_function_sections_count(self) -> None:
        lines = self.not_linked(
            *(gnu(f".text{kind}.f{i}", "a.o") for i, kind in enumerate(("", ".unlikely", ".hot", ".startup")))
        )
        self.assertEqual([line.split()[1] for line in lines if not line.startswith("#")], ["f0", "f1", "f2", "f3"])

    def test_not_linked_skips_data_sections(self) -> None:
        lines = self.not_linked(
            gnu(".rodata.x", "a.o"),
            gnu(".data.y", "a.o"),
            gnu(".bss.z", "a.o"),
            lld(".rodata.str1.1", "a.o"),
            "ld: some other output",
            "a.o: in function `f': warning: something",
        )
        self.assertEqual(lines, [])

    def test_a_removing_line_of_a_new_form_is_an_error(self) -> None:
        self.not_linked("removing unused section somewhere else .text.f of a.o")
        self.assertEqual(self.status, 1)
        self.assertIn("removing unused section somewhere else", self.stderr)

    def test_not_linked_maps_the_object_to_its_source(self) -> None:
        lines = self.not_linked(
            gnu(".text.f", "build/CMakeFiles/x.dir/src/a.c.obj"),
            lld(".text.g", "build/lib/libmruby.a(b.o)"),
        )
        self.assertEqual(
            [line for line in lines if not line.startswith("#")],
            [
                self.entry("a.c", "f"),
                self.entry("mrbgems/g/src/b.c", "g"),
            ],
        )

    def test_two_static_functions_with_one_name(self) -> None:
        # The function init is static in a.c and in b.c. The linker removes only the one of a.c.
        lines = self.not_linked(gnu(".text.init", "a.o"))
        self.assertEqual([line for line in lines if not line.startswith("#")], [self.entry("a.c", "init")])
        self.assertNotIn("b.c", "\n".join(lines))

    def test_an_object_with_no_source_is_an_error(self) -> None:
        self.not_linked(gnu(".text.f", "c.o"))
        self.assertEqual(self.status, 1)
        self.assertIn("c.o", self.stderr)

    def test_an_object_with_two_sources_is_an_error(self) -> None:
        self.source("other/a.c")
        self.not_linked(gnu(".text.f", "build/a.o"))
        self.assertEqual(self.status, 1)
        self.assertIn("more than one source", self.stderr)

    def test_the_folders_of_the_object_choose_between_two_sources(self) -> None:
        self.source("other/a.c")
        lines = self.not_linked(gnu(".text.f", "build/CMakeFiles/x.dir/other/a.c.obj"))
        self.assertEqual([line for line in lines if not line.startswith("#")], [self.entry("other/a.c", "f")])

    def test_functions_filter_leaves_out_unknown_functions(self) -> None:
        known = [
            {"name": "a.c:f", "file": str(self.root / "a.c")},
            {"name": "h", "file": str(self.root / "mrbgems/g/src/b.c")},
        ]
        lines = self.not_linked(
            gnu(".text.f", "a.o"), gnu(".text.g", "a.o"), gnu(".text.h", "libmruby.a(b.o)"), functions=known
        )
        self.assertEqual(
            [line for line in lines if not line.startswith("#")],
            [self.entry("a.c", "f"), self.entry("mrbgems/g/src/b.c", "h")],
        )
        self.assertIn("left out 1", self.stdout)

    def report(self, coverage: dict, entries: str) -> str:
        (self.tmp / "coverage.json").write_text(json.dumps(coverage), encoding="utf-8")
        (self.tmp / "list.txt").write_text(entries, encoding="utf-8")
        status, text, _err = run_cli(["report", str(self.tmp / "list.txt"), str(self.tmp / "coverage.json")])
        self.assertEqual(status, 0)
        return text

    @staticmethod
    def coverage(total: int, functions: list, files: list | None = None) -> dict:
        def function(name: str, file: str, regions: int) -> dict:
            return {"name": name, "file": file, "regions": {"covered": 0, "count": regions}}

        return {
            "scopes": {"all": {"totals": {"corpus": {"regions": {"covered": 3, "count": total}}}}},
            "files": [{"file": name, "regions": {"covered": 0, "count": count}} for name, count in files or []],
            "functions": [function(*row) for row in functions],
        }

    def test_report_gives_the_totals(self) -> None:
        coverage = self.coverage(
            10, [("p", "/s/p.c", 2), ("p.c:q", "/s/p.c", 2), ("kept", "/s/p.c", 4), ("r", "/s/q.c", 2)]
        )
        text = self.report(coverage, "# not linked: the linker removed this function\n/s/p.c p\n/s/p.c q\n")
        self.assertIn("| `/s/p.c` | 2 | 4 | not linked: the linker removed this function |", text)
        self.assertIn("All regions: 10", text)
        self.assertIn("Excluded regions: 4", text)
        self.assertIn("Reachable regions: 6", text)

    def test_report_counts_the_files_of_a_path_entry(self) -> None:
        coverage = self.coverage(
            10,
            [("x1", "/s/lib/x.c", 2), ("x2", "/s/lib/x.c", 1), ("p", "/s/p.c", 7)],
            [("/s/lib/x.c", 3), ("/s/p.c", 7)],
        )
        text = self.report(coverage, "# the library\n/s/lib/\n")
        self.assertIn("| `/s/lib/` | 2 | 3 | the library |", text)
        self.assertIn("Reachable regions: 7", text)


if __name__ == "__main__":
    unittest.main()
