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
"""Paths and the ANTLR jar for the Python tests of the .g4 tools.

The tests run the ANTLR jar with java. `make test-python` sets ANTLR_JAR.
Without it, the tests find the jar as the build does (find_antlr_jar). A test
that needs the jar skips if java or the jar is missing.
"""

from __future__ import annotations

import functools
import os
import shutil
import subprocess
import unittest
from collections.abc import Mapping
from pathlib import Path

# The ANTLR 4 meta-grammar and the folder of its generated Python parser
# (META_PARSER of GNUmakefile)
from grammar_mutator.grammar.g4_to_json import DEFAULT_META_PARSER_DIR, META_DIR

ROOT = Path(__file__).resolve().parents[2]
# The jar version must be ANTLR_VERSION of GNUmakefile
ANTLR_JAR_NAME = "antlr-4.13.2-complete.jar"
DEFAULT_ANTLR_JAR = ROOT / ANTLR_JAR_NAME
SYSTEM_JAR_DIR = Path("/usr/local/lib")

NO_JAR = (
    f"java or the ANTLR jar is missing: set ANTLR_JAR_LOCATION, or put {ANTLR_JAR_NAME} "
    f"into the repository root (make antlr-jar) or into {SYSTEM_JAR_DIR}"
)


def find_antlr_jar(
    environ: Mapping[str, str] = os.environ, root: Path = ROOT, system_dir: Path = SYSTEM_JAR_DIR
) -> Path | None:
    """Return the ANTLR jar, or None if there is none.

    ANTLR_JAR (from `make test-python`) comes first. Then the order is the one
    of the build: ANTLR_JAR_LOCATION, the jar in the repository root, and the
    jar in /usr/local/lib. A set variable wins, as in the build: if its file is
    missing, the result is None.
    """
    for name in ("ANTLR_JAR", "ANTLR_JAR_LOCATION"):
        value = environ.get(name)
        if value:
            path = Path(value)
            return path if path.is_file() else None
    for path in (root / ANTLR_JAR_NAME, system_dir / ANTLR_JAR_NAME):
        if path.is_file():
            return path
    return None


def require_antlr_jar() -> Path:
    """Return the ANTLR jar. Raise unittest.SkipTest if java or the jar is
    missing."""
    jar = find_antlr_jar()
    if jar is None or shutil.which("java") is None:
        raise unittest.SkipTest(NO_JAR)
    return jar


@functools.lru_cache(maxsize=None)
def _make_meta_parser() -> str:
    """Make the meta-grammar parser if it is missing, as `make test-python`
    does. Return the reason of a skip, or "" if the parser exists."""
    if (DEFAULT_META_PARSER_DIR / "ANTLRv4Parser.py").is_file():
        return ""
    try:
        jar = require_antlr_jar()
    except unittest.SkipTest as skip:
        return str(skip)
    subprocess.run(
        [
            "java",
            "-jar",
            str(jar),
            "-Dlanguage=Python3",
            "-Xexact-output-dir",
            "-o",
            str(DEFAULT_META_PARSER_DIR),
            str(META_DIR / "ANTLRv4Lexer.g4"),
            str(META_DIR / "ANTLRv4Parser.g4"),
        ],
        check=True,
        capture_output=True,
        timeout=300,
    )
    return ""


def require_meta_parser() -> None:
    """Make sure that the generated meta-grammar parser exists. Raise
    unittest.SkipTest if it is missing and java or the jar is missing too."""
    reason = _make_meta_parser()
    if reason:
        raise unittest.SkipTest(f"the meta-grammar parser is missing, and {reason}")
