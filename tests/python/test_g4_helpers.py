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
"""Unit tests for the ANTLR jar lookup of the .g4 tests (g4_helpers.py)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from g4_helpers import ANTLR_JAR_NAME, find_antlr_jar


class FindAntlrJarTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.root = self.dir / "root"
        self.system = self.dir / "system"
        self.root.mkdir()
        self.system.mkdir()

    def jar(self, path: Path) -> Path:
        path.write_bytes(b"jar")
        return path

    def find(self, environ: dict[str, str]) -> Path | None:
        return find_antlr_jar(environ, self.root, self.system)

    def test_order_is_the_order_of_the_build(self) -> None:
        # ANTLR_JAR_LOCATION, then the repository root, then the system folder
        system = self.jar(self.system / ANTLR_JAR_NAME)
        self.assertEqual(self.find({}), system)
        root = self.jar(self.root / ANTLR_JAR_NAME)
        self.assertEqual(self.find({}), root)
        location = self.jar(self.dir / "other.jar")
        self.assertEqual(self.find({"ANTLR_JAR_LOCATION": str(location)}), location)

    def test_antlr_jar_of_make_test_python_comes_first(self) -> None:
        self.jar(self.root / ANTLR_JAR_NAME)
        make_jar = self.jar(self.dir / "make.jar")
        location = self.jar(self.dir / "location.jar")
        environ = {"ANTLR_JAR": str(make_jar), "ANTLR_JAR_LOCATION": str(location)}
        self.assertEqual(self.find(environ), make_jar)

    def test_no_jar_gives_none(self) -> None:
        self.assertIsNone(self.find({}))
        # An empty variable is not set, as in make
        self.assertIsNone(self.find({"ANTLR_JAR_LOCATION": ""}))

    def test_variable_with_a_missing_file_gives_none(self) -> None:
        # As in the build, a set variable wins, also if its file is missing
        self.jar(self.root / ANTLR_JAR_NAME)
        self.assertIsNone(self.find({"ANTLR_JAR_LOCATION": str(self.dir / "missing.jar")}))


if __name__ == "__main__":
    unittest.main()
