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
import os
import tempfile
import unittest
from pathlib import Path

from grammar_mutator.coverage import reachable as rc
from grammar_mutator.coverage import report as r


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
        # The folder of the link, and the build root: the objects of the log are below it
        self.build = self.tmp / "build"
        self.build.mkdir()
        for name in ("a.c", "mrbgems/g/src/b.c"):
            self.source(name)

    def source(self, name: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")

    def not_linked(self, *lines: str, functions: list | None = None, extra: list | None = None) -> list:
        """Return the lines of the exclude list that the log gives."""
        log = self.tmp / "link.log"
        log.write_text("\n".join(lines) + "\n", encoding="utf-8")
        out = self.tmp / "exclude.txt"
        argv = ["not-linked", str(log), str(self.root), str(out), "--link-dir", str(self.build)]
        argv += extra if extra is not None else ["--build-root", str(self.build)]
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
        def reason(obj: str) -> str:
            return f"# not linked: the linker removed this function ({obj})"

        lines = self.not_linked(gnu(".text.f", "a.o"), gnu(".text.g", "a.o"), gnu(".text.h", "libmruby.a(b.o)"))
        self.assertEqual(
            lines,
            [
                reason("a.o"),
                self.entry("a.c", "f"),
                self.entry("a.c", "g"),
                reason("libmruby.a(b.o)"),
                self.entry("mrbgems/g/src/b.c", "h"),
            ],
        )
        # The reader of the report module takes the list
        exclusion = r.read_exclude(self.tmp / "exclude.txt")
        self.assertEqual(len(exclusion.functions), 3)
        _exclusion, reasons = rc.read_reasons(self.tmp / "exclude.txt")
        self.assertEqual(reasons[0], "not linked: the linker removed this function (a.o)")

    def test_a_file_group_from_two_objects_has_a_comment_for_each_entry(self) -> None:
        lines = self.not_linked(gnu(".text.f", "a.o"), gnu(".text.g", "x/a.o"))
        self.assertEqual(
            lines,
            [
                "# not linked: the linker removed this function (a.o)",
                self.entry("a.c", "f"),
                "# not linked: the linker removed this function (x/a.o)",
                self.entry("a.c", "g"),
            ],
        )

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

    def test_a_data_section_with_the_name_of_a_known_function_gives_no_entry(self) -> None:
        # With -fdata-sections, each data object has a section with its name.
        # A data object can have the name of a function of the coverage build.
        known = [
            {"name": "a.c:f", "file": str(self.root / "a.c")},
            {"name": "h", "file": str(self.root / "mrbgems/g/src/b.c")},
        ]
        lines = self.not_linked(
            gnu(".data.rel.ro.f", "a.o"),
            gnu(".data.rel.ro.local.f", "a.o"),
            lld(".rodata.h", "libmruby.a(b.o)"),
            gnu(".data.h", "libmruby.a(b.o)"),
            lld(".bss.f", "a.o"),
            gnu(".rodata.f", "libmruby.a(b.o)"),
            functions=known,
        )
        self.assertEqual(self.status, 0, self.stderr)
        self.assertEqual(lines, [])
        self.assertIn("left out 0", self.stdout)

    def test_a_removing_line_of_a_new_form_is_an_error(self) -> None:
        self.not_linked("removing unused section somewhere else .text.f of a.o")
        self.assertEqual(self.status, 1)
        self.assertIn("removing unused section somewhere else", self.stderr)

    def test_not_linked_maps_the_object_to_its_source(self) -> None:
        self.source("src/a.c")
        lines = self.not_linked(
            gnu(".text.f", "build/CMakeFiles/x.dir/src/a.c.obj"),
            lld(".text.g", "build/lib/libmruby.a(b.o)"),
        )
        self.assertEqual(
            [line for line in lines if not line.startswith("#")],
            [
                self.entry("mrbgems/g/src/b.c", "g"),
                self.entry("src/a.c", "f"),
            ],
        )

    def test_two_static_functions_with_one_name(self) -> None:
        # The function init is static in a.c and in b.c. The linker removes only the one of a.c.
        self.source("b.c")
        a, b = str(self.root / "a.c"), str(self.root / "b.c")
        known = [{"name": "a.c:init", "file": a}, {"name": "b.c:init", "file": b}]
        lines = self.not_linked(gnu(".text.init", "a.o"), functions=known)
        self.assertEqual([line for line in lines if not line.startswith("#")], [self.entry("a.c", "init")])
        # The matching code of the report keeps the init of b.c
        exclusion = r.read_exclude(self.tmp / "exclude.txt")
        functions = {
            (a, 1, 1): r.Function("a.c:init", 1, (1, 1)),
            (b, 1, 1): r.Function("b.c:init", 1, (1, 1)),
        }
        coverage = r.Coverage({}, {}, functions, frozenset())
        self.assertEqual(exclusion.kept_functions(coverage), {(b, 1, 1)})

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

    def test_one_function_from_two_objects_names_both_sorted(self) -> None:
        lines = self.not_linked(gnu(".text.f", "x/a.o"), gnu(".text.f", "a.o"))
        self.assertEqual(
            lines,
            ["# not linked: the linker removed this function (a.o, x/a.o)", self.entry("a.c", "f")],
        )

    def test_a_leading_dunder_folder_means_one_folder_up(self) -> None:
        self.source("lib/src/a.c")
        obj = "build/CMakeFiles/x.dir/__/src/a.c.o"
        lines = self.not_linked(gnu(".text.f", obj))
        self.assertEqual(self.status, 0, self.stderr)
        self.assertEqual([line for line in lines if not line.startswith("#")], [self.entry("lib/src/a.c", "f")])

    def test_a_path_with_only_dunder_folders_takes_the_one_source_with_the_name(self) -> None:
        obj = "build/CMakeFiles/x.dir/__/a.c.o"
        self.source("lib/a.c")
        (self.root / "a.c").unlink()
        lines = self.not_linked(gnu(".text.f", obj))
        self.assertEqual(self.status, 0, self.stderr)
        self.assertEqual([line for line in lines if not line.startswith("#")], [self.entry("lib/a.c", "f")])
        # With a second a.c, no folder chooses between the two
        self.source("a.c")
        self.not_linked(gnu(".text.f", obj))
        self.assertEqual(self.status, 1)
        self.assertIn("more than one source", self.stderr)

    def test_a_dunder_folder_with_no_matching_source_is_an_error(self) -> None:
        self.source("other/a.c")
        self.not_linked(gnu(".text.f", "build/CMakeFiles/x.dir/__/src/a.c.o"))
        self.assertEqual(self.status, 1)
        self.assertIn("no source file", self.stderr)

    def test_a_dunder_folder_that_is_not_leading_is_a_normal_folder(self) -> None:
        self.source("src/__/a.c")
        lines = self.not_linked(gnu(".text.f", "build/CMakeFiles/x.dir/src/__/a.c.o"))
        self.assertEqual([line for line in lines if not line.startswith("#")], [self.entry("src/__/a.c", "f")])

    def test_an_object_of_another_package_has_no_source(self) -> None:
        # The project holds src/inflate.c, but the object is of zlib
        self.source("src/inflate.c")
        self.not_linked(gnu(".text.f", "_deps/z-build/CMakeFiles/z.dir/zlib/inflate.c.o"))
        self.assertEqual(self.status, 1)
        self.assertIn("no source file", self.stderr)

    def test_a_cmake_object_path_ends_the_source_path(self) -> None:
        self.source("jerry-core/ecma/base/ecma-gc.c")
        obj = "build/lib/CMakeFiles/jerry-core.dir/jerry-core/ecma/base/ecma-gc.c.obj"
        lines = self.not_linked(gnu(".text.f", obj))
        self.assertEqual(self.status, 0, self.stderr)
        self.assertEqual(
            [line for line in lines if not line.startswith("#")], [self.entry("jerry-core/ecma/base/ecma-gc.c", "f")]
        )

    def test_an_archive_member_without_folders_uses_the_one_candidate(self) -> None:
        self.source("deep/dir/c.c")
        lines = self.not_linked(gnu(".text.f", "liba.a(c.o)"))
        self.assertEqual([line for line in lines if not line.startswith("#")], [self.entry("deep/dir/c.c", "f")])

    def test_a_binary_file_is_an_error(self) -> None:
        (self.tmp / "bin.json").write_bytes(b"\xff\xfe")
        (self.tmp / "list.txt").write_bytes(b"\xff\xfe")
        (self.tmp / "log").write_text("", encoding="utf-8")
        (self.tmp / "ok.txt").write_text("", encoding="utf-8")
        (self.tmp / "ok.json").write_text("{}", encoding="utf-8")
        cases = [
            ["report", str(self.tmp / "ok.txt"), str(self.tmp / "bin.json")],
            ["report", str(self.tmp / "list.txt"), str(self.tmp / "ok.json")],
            [
                *["not-linked", str(self.tmp / "log"), str(self.root), str(self.tmp / "o")],
                *["--build-root", "/", "--functions", str(self.tmp / "bin.json")],
            ],
        ]
        for argv in cases:
            status, _out, err = run_cli(argv)
            self.assertEqual(status, 1, argv)
            self.assertIn("coverage.reachable:", err)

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

    def test_real_linker_lines(self) -> None:
        # Lines of GNU ld and of lld, with the prefix of the linker, an archive in the link folder
        (self.build / "liba.a").write_text("", encoding="utf-8")
        lines = self.not_linked(
            "/usr/bin/ld: removing unused section '.text.unused_s' in file 'liba.a(a.o)'",
            "ld.lld: removing unused section liba.a(b.o):(.text.unused_t)",
            f"removing unused section {self.build}/a.o:(.text.unused_g)",
            "/usr/bin/ld: removing unused section '.data.d' in file 'liba.a(a.o)'",
        )
        self.assertEqual(self.status, 0, self.stderr)
        self.assertEqual(
            [line for line in lines if not line.startswith("#")],
            [
                self.entry("a.c", "unused_g"),
                self.entry("a.c", "unused_s"),
                self.entry("mrbgems/g/src/b.c", "unused_t"),
            ],
        )

    def test_an_object_outside_the_build_is_skipped(self) -> None:
        # libc.a holds init.o, and the project holds src/init.c: no entry, and a count
        self.source("src/init.c")
        lines = self.not_linked(
            gnu(".text.init", "/usr/lib/x86_64-linux-gnu/libc.a(init.o)"),
            gnu(".text.f", "/usr/lib/libc.a(a.o)"),
            gnu(".text.g", "a.o"),
        )
        self.assertEqual([line for line in lines if not line.startswith("#")], [self.entry("a.c", "g")])
        self.assertIn("skipped 2 sections of 2 objects", self.stdout)

    def test_a_relative_archive_path_is_read_below_the_link_folder(self) -> None:
        # The log gives lib/libx.a(b.o), and the link folder is the build root
        lines = self.not_linked(gnu(".text.f", "lib/libx.a(b.o)"))
        self.assertEqual([line for line in lines if not line.startswith("#")], [self.entry("mrbgems/g/src/b.c", "f")])
        # Another link folder puts the same path outside the build root
        lines = self.not_linked(gnu(".text.f", "../other/libx.a(b.o)"))
        self.assertEqual([line for line in lines if not line.startswith("#")], [])
        self.assertIn("skipped 1 sections of 1 objects", self.stdout)

    def test_a_relative_source_root_gives_absolute_paths(self) -> None:
        log = self.tmp / "link.log"
        log.write_text(gnu(".text.f", "a.o") + "\n", encoding="utf-8")
        out = self.tmp / "exclude.txt"
        old = Path.cwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, old)
        status, _stdout, err = run_cli(
            ["not-linked", str(log), "tree", str(out), "--link-dir", str(self.build), "--build-root", str(self.build)]
        )
        self.assertEqual(status, 0, err)
        self.assertIn(f"{self.root}/a.c f", out.read_text(encoding="utf-8"))

    def test_a_bad_coverage_json_is_an_error(self) -> None:
        for text in ("{", "{}", '{"functions": [{"name": "f"}]}'):
            (self.tmp / "bad.json").write_text(text, encoding="utf-8")
            (self.tmp / "log").write_text("", encoding="utf-8")
            status, _out, err = run_cli(
                [
                    "not-linked",
                    str(self.tmp / "log"),
                    str(self.root),
                    str(self.tmp / "o"),
                    "--build-root",
                    "/",
                    "--functions",
                    str(self.tmp / "bad.json"),
                ]
            )
            self.assertEqual(status, 1, text)
            self.assertIn("coverage.reachable:", err)
            (self.tmp / "list.txt").write_text("", encoding="utf-8")
            status, _out, err = run_cli(["report", str(self.tmp / "list.txt"), str(self.tmp / "bad.json")])
            self.assertEqual(status, 1, text)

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

    def test_report_counts_overlapping_path_entries_one_time(self) -> None:
        coverage = self.coverage(
            10,
            [("x1", "/s/lib/x.c", 2), ("x2", "/s/lib/x.c", 1), ("p", "/s/p.c", 7)],
            [("/s/lib/x.c", 3), ("/s/p.c", 7)],
        )
        text = self.report(coverage, "# the library\n/s/lib/\n/s/lib/x.c\n/s/p.c nothing\n")
        self.assertIn("Excluded regions: 3", text)
        self.assertIn("Reachable regions: 7", text)


if __name__ == "__main__":
    unittest.main()
