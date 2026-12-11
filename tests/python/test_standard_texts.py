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
"""Unit tests for grammar_mutator.grammar.standard_texts and for the file of
standard texts of JavaScript (grammars/standard-texts/javascript.json).

Run them with `make test-python`.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from grammar_mutator.grammar import standard_texts as st

ROOT = Path(__file__).resolve().parents[2]
JAVASCRIPT = ROOT / "grammars" / "standard-texts" / "javascript.json"

# A full regular expression literal: the body between two slashes, then the
# flags of ECMA-262
REGEX = re.compile(r"/(?:[^/\\\[\n]|\\.|\[(?:[^\]\\\n]|\\.)*\])+/([dgimsuvy]*)")
# A full string literal in double quotes
STRING = re.compile(r'"(?:[^"\\\n]|\\.)*"')
# The \p{...} and \P{...} parts of a text
PROPERTY = re.compile(r"\\[pP]\{([^}]*)\}")


def flags_of(text: str) -> str:
    """Return the flags of a regular expression literal."""
    match = REGEX.fullmatch(text)
    assert match is not None, text
    return match.group(1)


def unescape(literal: str) -> str:
    """Return the value of a string literal with only \\uXXXX escapes."""
    return json.loads(literal).encode("utf-16", "surrogatepass").decode("utf-16")


class JavaScriptTextsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.texts = json.loads(JAVASCRIPT.read_text(encoding="utf-8"))
        self.regex = self.texts[st.REGEX_KEY]
        self.strings = self.texts[st.STRING_KEY]
        self.properties = [(match.group(1), text) for text in self.regex for match in PROPERTY.finditer(text)]

    def with_flags(self, name: str) -> set:
        """Return the flags of each text that holds the property NAME."""
        return {flags_of(text) for prop, text in self.properties if prop == name}

    def test_the_file_is_the_output_of_the_tool(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "javascript.json"
            with contextlib.redirect_stdout(io.StringIO()) as printed:
                self.assertEqual(st.main(["javascript", str(out)]), 0)
            self.assertEqual(out.read_bytes(), JAVASCRIPT.read_bytes())
        lines = printed.getvalue().splitlines()
        self.assertIn(f"{st.REGEX_KEY}={len(self.regex)}", lines)
        self.assertIn(f"{st.STRING_KEY}={len(self.strings)}", lines)

    def test_each_text_is_one_full_literal_of_its_key(self) -> None:
        self.assertEqual(list(self.texts), [st.REGEX_KEY, st.STRING_KEY])
        for key, pattern in ((st.REGEX_KEY, REGEX), (st.STRING_KEY, STRING)):
            texts = self.texts[key]
            self.assertEqual(len(texts), len(set(texts)), key)
            for text in texts:
                with self.subTest(text=text):
                    self.assertTrue(pattern.fullmatch(text), text)
                    self.assertTrue(1 <= len(text.encode("utf-8")) <= st.MAX_TEXT_BYTES)
                    if key == st.REGEX_KEY:
                        flags = flags_of(text)
                        self.assertEqual(len(flags), len(set(flags)), "a repeated flag")
                        self.assertFalse("u" in flags and "v" in flags, "the flags u and v together")

    def test_each_binary_property_name_and_alias(self) -> None:
        for name, alias in st.BINARY_PROPERTIES:
            for each in filter(None, (name, alias)):
                with self.subTest(each):
                    self.assertIn("u", self.with_flags(each))
        for name in st.STRING_PROPERTIES:
            with self.subTest(name):
                self.assertEqual(self.with_flags(name), {"v"})
        self.assertEqual(len(st.BINARY_PROPERTIES), 53)
        self.assertEqual(len(st.STRING_PROPERTIES), 7)

    def test_each_general_category_value_and_alias(self) -> None:
        names = {name for value in st.GENERAL_CATEGORY_VALUES for name in value}
        bare = {prop for prop, _text in self.properties if "=" not in prop}
        self.assertLessEqual(names, bare)
        prefixed = [prop.split("=") for prop, _text in self.properties if prop.split("=")[0] in st.GENERAL_CATEGORY]
        # Each value has a prefix form, and each prefix has long and short names
        for value in st.GENERAL_CATEGORY_VALUES:
            self.assertTrue(any(name in value for _prefix, name in prefixed), value)
        for prefix in st.GENERAL_CATEGORY:
            used = {name for each, name in prefixed if each == prefix}
            self.assertTrue(used & {value[0] for value in st.GENERAL_CATEGORY_VALUES}, prefix)
            self.assertTrue(used & {value[1] for value in st.GENERAL_CATEGORY_VALUES}, prefix)
        self.assertEqual(len(st.GENERAL_CATEGORY_VALUES), 38)

    def test_each_script_value_with_its_aliases(self) -> None:
        prefixed = [prop.split("=") for prop, _text in self.properties if prop.split("=")[0] in st.SCRIPT_PREFIXES]
        for short, long, *aliases in st.SCRIPT_VALUES:
            with self.subTest(long):
                prefixes = {prefix for prefix, name in prefixed if name in (short, long, *aliases)}
                # A Script form and a Script_Extensions form
                self.assertTrue(prefixes & set(st.SCRIPT), prefixes)
                self.assertTrue(prefixes & set(st.SCRIPT_EXTENSIONS), prefixes)
                for name in (short, long, *aliases):
                    self.assertTrue(any(each == name for _prefix, each in prefixed), name)
        for prefix in st.SCRIPT_PREFIXES:
            used = {name for each, name in prefixed if each == prefix}
            self.assertTrue(used & {value[0] for value in st.SCRIPT_VALUES}, prefix)
            self.assertTrue(used & {value[1] for value in st.SCRIPT_VALUES}, prefix)

    def test_each_property_has_a_known_name(self) -> None:
        # A misspelled name in a form text or a syntax text is an error
        binary = {name for pair in st.BINARY_PROPERTIES for name in pair if name}
        categories = {name for value in st.GENERAL_CATEGORY_VALUES for name in value}
        scripts = {name for value in st.SCRIPT_VALUES for name in value}
        for prop, text in self.properties:
            with self.subTest(text=text):
                prefix, _sep, value = prop.rpartition("=")
                if prefix in st.GENERAL_CATEGORY:
                    self.assertIn(value, categories)
                elif prefix in st.SCRIPT_PREFIXES:
                    self.assertIn(value, scripts)
                else:
                    self.assertEqual(prefix, "")
                    self.assertIn(value, binary | categories | set(st.STRING_PROPERTIES))

    def test_the_property_forms(self) -> None:
        # \P, a class, a negated class, and the case-fold forms
        for name in st.FORM_PROPERTIES:
            with self.subTest(name):
                forms = [text for prop, text in self.properties if prop == name]
                self.assertTrue(any("\\P{" in text for text in forms))
                self.assertTrue(any(text.startswith("/[\\p{") for text in forms))
                self.assertTrue(any(text.startswith("/[^") for text in forms))
                self.assertIn("iu", self.with_flags(name))
                self.assertIn("iv", self.with_flags(name))

    def test_the_other_pattern_forms(self) -> None:
        joined = "\n".join(self.regex)
        for part in ("(?<year>", "\\k<a>", "(?<=", "(?<!", "--", "&&", "\\q{", "\\u{", "(?i:", "(?-i:"):
            self.assertIn(part, joined)
        flags = {flags_of(text) for text in self.regex}
        for flag in "dsyv":
            self.assertTrue(any(flag in each for each in flags), flag)

    def test_the_case_fold_characters(self) -> None:
        for code in st.CASE_FOLD_CHARACTERS:
            with self.subTest(hex(code)):
                self.assertIn(f"/{chr(code)}/iu", self.regex)
                self.assertIn(f"/[\\u{{{code:X}}}]/iu", self.regex)

    def test_the_string_texts(self) -> None:
        for form in st.NORMALIZATION_FORMS:
            self.assertIn(f'"{form}"', self.strings)
        for tag in st.LANGUAGE_TAGS:
            self.assertIn(f'"{tag}"', self.strings)
        # Each sample has a raw form and a \u form with the same value
        for sample in st.STRING_SAMPLES:
            with self.subTest(sample=sample):
                raw = '"' + "".join(map(chr, sample)) + '"'
                self.assertIn(raw, self.strings)
                escaped = self.strings[self.strings.index(raw) + 1]
                self.assertRegex(escaped, r'^"(\\u[0-9A-F]{4})+"$')
                self.assertEqual(unescape(escaped), raw[1:-1])
        self.assertTrue(any(max(sample) > 0xFFFF for sample in st.STRING_SAMPLES), "no surrogate pair")
        for code in st.LONE_SURROGATES:
            self.assertIn(f'"\\u{code:04X}"', self.strings)


class ToolTest(unittest.TestCase):
    def test_a_text_two_times_in_the_tables_is_an_error(self) -> None:
        # A copy in two groups, and a copy in one group, of one key. The
        # same text for another key is not a copy.
        key = st.REGEX_KEY
        cases = {
            "two groups": ([("one", key, ["/a/", "/b/"]), ("two", key, ["/b/"])], "one", "two"),
            "one group": ([("one", key, ["/y/", "/y/"])], "one", "one"),
        }
        for name, (groups, first, second) in cases.items():
            with self.subTest(name), self.assertRaises(st.StandardTextsError) as raised:
                st.texts_of(groups)
            message = str(raised.exception)
            self.assertIn(groups[-1][2][-1], message)
            self.assertIn(f"group {first!r}", message)
            self.assertIn(f"group {second!r}", message)
        self.assertEqual(
            st.texts_of([("one", key, ['"a"']), ("two", st.STRING_KEY, ['"a"'])]),
            {key: ['"a"'], st.STRING_KEY: ['"a"']},
        )

    def test_the_tool_stops_on_a_copy(self) -> None:
        def groups() -> list:
            return [("one", st.REGEX_KEY, ["/a/"]), ("two", st.REGEX_KEY, ["/a/"])]

        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(st.LANGUAGES, {"javascript": groups}):
            out = Path(folder) / "out.json"
            with contextlib.redirect_stderr(io.StringIO()) as err, contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(st.main(["javascript", str(out)]), 1)
            self.assertIn("standard_texts: ", err.getvalue())
            self.assertIn("/a/", err.getvalue())
            self.assertFalse(out.exists())

    def test_bad_arguments(self) -> None:
        for args in ([], ["ruby", "out"], ["javascript"]):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(st.main(args), 2)
                self.assertIn("usage:", err.getvalue())


if __name__ == "__main__":
    unittest.main()
