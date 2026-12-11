# Standard literal texts

A file in this folder gives literal texts from the standard of a language.
The file has the format of the setting `TOKEN_DICT` (see
[Token Stage](../../doc/mutations.md#token-stage)): a JSON object from a token
key of the grammar to a list of texts. Each text is one full literal of its
token type, of 1 to 128 bytes.

A literal is one token, so a tree mutation cannot write a text inside it.
Some engine code needs a fixed text inside a literal, for example
`/\p{Script=Greek}/u` or `"NFKD"`. The seeds seldom hold such texts, and the
generator writes random characters in a literal. These files give the texts.

With `--token-dict`, a campaign adds the file of the language of each target
to the dictionary of the target. The mutator runs get the texts in
`TOKEN_DICT`. The mixed runs and the AFL++ runs with a dictionary get the
same texts in `names.dict`. See
[Target dictionary](../../doc/campaigns/README.md#target-dictionary).

| File | Language | Keys |
|---|---|---|
| `javascript.json` | JavaScript | `<RegularExpressionLiteral>`, `<StringLiteral>` |

Ruby has no file for now.

## The rule of the JavaScript file

The texts come only from two sources:

- ECMA-262, 16th edition (ECMAScript 2025), section 22.2 (RegExp): the
  tables of the non-binary and the binary Unicode property aliases, the
  table of the binary Unicode properties of strings, and the pattern syntax.
- The Unicode Standard, version 16.0: the values and aliases of
  `General_Category` and `Script` (`PropertyValueAliases.txt`), and the
  characters of the normalization and case data (`UnicodeData.txt`,
  `SpecialCasing.txt`, `CaseFolding.txt`).

No text and no choice comes from the source of an engine or from a coverage
result. The tables are in `tools/grammar_mutator/grammar/standard_texts.py`,
with the rule for each group:

| Group | Key | Rule |
|---|---|---|
| binary properties | regular expression | `/\p{X}/u` for each name and each alias of the 53 binary properties |
| `General_Category` | regular expression | `/\p{X}/u` for each value and each alias, and one `gc=` or `General_Category=` form for each value |
| `Script` and `Script_Extensions` | regular expression | For each script value, the long name and the short name, spread over the four prefixes `Script=`, `sc=`, `Script_Extensions=`, and `scx=` |
| property forms | regular expression | `\P{...}`, a class, a negated class, and the case-fold flags `iu` and `iv`, for the case properties and one script |
| properties of strings | regular expression | Two `v` forms for each of the 7 properties of strings |
| pattern syntax | regular expression | Named groups and `\k<name>`, lookbehind, the flags `d`, `s`, `y`, and `v`, modifiers, set operations, `\u{...}` escapes, and class escapes with `iu` |
| case-fold characters | regular expression | `/c/iu` and `/[\u{X}]/iu` for each character with a special case mapping or folding |
| normalization forms | string | `"NFC"`, `"NFD"`, `"NFKC"`, and `"NFKD"` |
| sample strings | string | Combining marks, Hangul, compatibility characters, special casing, and characters outside the BMP, each raw and as `\u` escapes, and two lone surrogates as escapes |
| language tags | string | The languages of the conditional mappings of `SpecialCasing.txt` (`lt`, `tr`, `az`), each alone and with a region |

The script values keep the count low: each script gets its long name with
one prefix and its short name with another prefix. So each script has a
`Script` form and a `Script_Extensions` form, and each prefix gets long and
short names. `PropertyValueAliases.txt` also lists `Hrkt`
(`Katakana_Or_Hiragana`), but no character has this value, and the
development check rejected it on two engines. So the file does not hold it.

The unit tests (`tests/python/test_standard_texts.py`) check the rule. For
example, each binary property name is in a `\p{...}` text. The check
`tests/g4/check_standard_texts.sh` makes sure that the lexer of the
repository reads each text as one token of its type.

## Make the file again

The repository holds both the tables and the made file. The campaign reads
the made file, so it does not run the tool. A change of the file shows each
added or removed text in the diff. A unit test makes sure that the file is
the output of the tool.

```bash
uv run python -m grammar_mutator.grammar.standard_texts javascript grammars/standard-texts/javascript.json
```

The command prints the number of texts of each group and of each key.

## Add a file for another language

1. Add a function that returns the groups of the language to
   `standard_texts.py`, and add it to `LANGUAGES`. Take the tables only from
   the standard of the language.
2. Make the file with the command above, with the name of the language.
3. Add the tests of the rule to `tests/python/test_standard_texts.py`.
4. Give the file to the targets of the language: `TOKEN_TEXTS` in
   `token_target` of `campaign/in-container.sh`.
5. Run `tests/g4/check_standard_texts.sh` with the grammar of the language.
