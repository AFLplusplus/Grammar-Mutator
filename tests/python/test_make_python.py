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
"""Unit tests for the Python command of the GNUmakefile.

A JSON grammar build runs the package with uv and no dependency group (so it
downloads nothing), or with python3 if uv is missing. A .g4 build needs uv and
the dependency group g4 (the ANTLR runtime). The tests run "make -n" in a temporary folder
with links to the files of the repository that the rules use, so the build
state of the repository does not change. They need make, java, and the ANTLR
jar (see g4_helpers.py), and skip if one is missing.

Run them with `make test-python`.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from g4_helpers import ROOT, find_antlr_jar

JAR = find_antlr_jar()
MAKE = shutil.which("gmake") or shutil.which("make")


@unittest.skipIf(MAKE is None or shutil.which("java") is None or JAR is None, "make, java, or the jar is missing")
class MakePythonTest(unittest.TestCase):
    def make_n(self, uv: str, grammar: str, target: str) -> subprocess.CompletedProcess:
        """Print the commands of TARGET with "make -n" and UV=uv.

        {tmp} in TARGET becomes the temporary folder (CURDIR of make).
        """
        assert MAKE is not None
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("grammars", "tools", "pyproject.toml"):
                (Path(tmp) / name).symlink_to(ROOT / name)
            return subprocess.run(
                [
                    MAKE,
                    "-n",
                    "-f",
                    str(ROOT / "GNUmakefile"),
                    "-C",
                    tmp,
                    f"UV={uv}",
                    f"GRAMMAR_FILE={ROOT / grammar}",
                    f"ANTLR_JAR_LOCATION={JAR}",
                    target.format(tmp=tmp),
                ],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )

    def test_make_commands_of_each_build(self) -> None:
        uv = "/opt/uv/bin/uv"
        # The JSON grammar of a .g4 build has the full path in its rule
        g4_target = "{tmp}/grammars/g4_grammar.json"
        with self.subTest(case="json build runs the package with uv"):
            result = self.make_n(uv, "grammars/json.json", "src/f1_c_fuzz.c")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertRegex(
                result.stdout,
                r'"/opt/uv/bin/uv" run --project "[^"]+" --frozen --no-default-groups python '
                r"-m grammar_mutator\.grammar\.f1_c_gen ",
            )
            self.assertNotIn("python3", result.stdout)
            self.assertNotIn("--group", result.stdout)
        with self.subTest(case="json build without uv runs the package with python3"):
            result = self.make_n("", "grammars/json.json", "src/f1_c_fuzz.c")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertRegex(
                result.stdout, r'PYTHONPATH="[^"]+/tools[^"]*" python3 -m grammar_mutator\.grammar\.f1_c_gen '
            )
            self.assertNotIn(" run --project", result.stdout)
        with self.subTest(case="g4 build runs g4_to_json with the g4 group"):
            result = self.make_n(uv, "grammars/g4/JSON.g4", g4_target)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertRegex(
                result.stdout,
                r'"/opt/uv/bin/uv" run --project "[^"]+" --frozen --no-default-groups --group g4 python '
                r"-m grammar_mutator\.grammar\.g4_to_json ",
            )
        with self.subTest(case="g4 build without uv stops"):
            result = self.make_n("", "grammars/g4/JSON.g4", g4_target)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("This target needs uv", result.stderr)

    def test_generated_code_follows_each_module_of_the_grammar_subpackage(self) -> None:
        # f1_c_gen imports other modules of the subpackage, so a change in one
        # of them must make the generated code again
        assert MAKE is not None
        grammar = ROOT / "grammars" / "json.json"
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("grammars", "tools", "pyproject.toml"):
                (Path(tmp) / name).symlink_to(ROOT / name)
            # The generated files of an earlier build, newer than all inputs
            (Path(tmp) / ".grammar").write_text(f"{grammar}\n")
            newer = time.time() + 60
            for name in ("src/f1_c_fuzz.c", "include/f1_c_fuzz.h"):
                (Path(tmp) / name).parent.mkdir(exist_ok=True)
                (Path(tmp) / name).write_text("")
                os.utime(Path(tmp) / name, (newer, newer))

            def make_n(*what_if: str) -> str:
                assert MAKE is not None
                options = [f"-W{name}" for name in what_if]
                result = subprocess.run(
                    [
                        MAKE,
                        "-n",
                        *options,
                        "-f",
                        str(ROOT / "GNUmakefile"),
                        "-C",
                        tmp,
                        "UV=",
                        f"GRAMMAR_FILE={grammar}",
                        f"ANTLR_JAR_LOCATION={JAR}",
                        "src/f1_c_fuzz.c",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                return result.stdout

            self.assertNotIn("f1_c_gen", make_n())
            for module in ("f1_c_gen.py", "alternatives.py", "g4_c_gen.py", "tree_file.py"):
                with self.subTest(module=module):
                    self.assertIn("f1_c_gen", make_n(f"tools/grammar_mutator/grammar/{module}"))


if __name__ == "__main__":
    unittest.main()
