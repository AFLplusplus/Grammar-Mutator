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
"""Make the file of standard literal texts of a language.

Usage: python -m grammar_mutator.grammar.standard_texts javascript OUT

A file of standard texts is a JSON object from a token key of the grammar to
a list of texts: the format of the setting TOKEN_DICT of the mutator. The
campaign adds the texts to the dictionary of each target of the language
(token_dict --texts). Each text is a full literal of its token type, of 1 to
128 bytes, so an AFL++ dictionary can also hold it.

The JavaScript texts follow one rule. The tables come only from two sources:

- ECMA-262, 16th edition (ECMAScript 2025), section 22.2 (RegExp): the
  tables of the non-binary and binary Unicode property aliases, the table of
  the binary Unicode properties of strings, and the pattern syntax.
- The Unicode Standard, version 16.0: the values and aliases of
  General_Category and Script in PropertyValueAliases.txt, and the
  characters of the normalization and case data (UnicodeData.txt,
  SpecialCasing.txt, CaseFolding.txt).

No text comes from an engine or from a coverage result. The command prints
one line GROUP=N for each group of the rule, and one line KEY=N for each key.
grammars/standard-texts/README.md describes the rule.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REGEX_KEY = "<RegularExpressionLiteral>"
STRING_KEY = "<StringLiteral>"

# The largest text in bytes: the largest token of an AFL++ dictionary
# (afl_dict.MAX_TOKEN_BYTES). The mutator accepts 256 bytes.
MAX_TEXT_BYTES = 128

# ECMA-262: the binary Unicode properties of \p{...} (u or v flag), each with
# its alias, or None if the table gives no alias.
BINARY_PROPERTIES = (
    ("ASCII", None),
    ("ASCII_Hex_Digit", "AHex"),
    ("Alphabetic", "Alpha"),
    ("Any", None),
    ("Assigned", None),
    ("Bidi_Control", "Bidi_C"),
    ("Bidi_Mirrored", "Bidi_M"),
    ("Case_Ignorable", "CI"),
    ("Cased", None),
    ("Changes_When_Casefolded", "CWCF"),
    ("Changes_When_Casemapped", "CWCM"),
    ("Changes_When_Lowercased", "CWL"),
    ("Changes_When_NFKC_Casefolded", "CWKCF"),
    ("Changes_When_Titlecased", "CWT"),
    ("Changes_When_Uppercased", "CWU"),
    ("Dash", None),
    ("Default_Ignorable_Code_Point", "DI"),
    ("Deprecated", "Dep"),
    ("Diacritic", "Dia"),
    ("Emoji", None),
    ("Emoji_Component", "EComp"),
    ("Emoji_Modifier", "EMod"),
    ("Emoji_Modifier_Base", "EBase"),
    ("Emoji_Presentation", "EPres"),
    ("Extended_Pictographic", "ExtPict"),
    ("Extender", "Ext"),
    ("Grapheme_Base", "Gr_Base"),
    ("Grapheme_Extend", "Gr_Ext"),
    ("Hex_Digit", "Hex"),
    ("IDS_Binary_Operator", "IDSB"),
    ("IDS_Trinary_Operator", "IDST"),
    ("ID_Continue", "IDC"),
    ("ID_Start", "IDS"),
    ("Ideographic", "Ideo"),
    ("Join_Control", "Join_C"),
    ("Logical_Order_Exception", "LOE"),
    ("Lowercase", "Lower"),
    ("Math", None),
    ("Noncharacter_Code_Point", "NChar"),
    ("Pattern_Syntax", "Pat_Syn"),
    ("Pattern_White_Space", "Pat_WS"),
    ("Quotation_Mark", "QMark"),
    ("Radical", None),
    ("Regional_Indicator", "RI"),
    ("Sentence_Terminal", "STerm"),
    ("Soft_Dotted", "SD"),
    ("Terminal_Punctuation", "Term"),
    ("Unified_Ideograph", "UIdeo"),
    ("Uppercase", "Upper"),
    ("Variation_Selector", "VS"),
    ("White_Space", "space"),
    ("XID_Continue", "XIDC"),
    ("XID_Start", "XIDS"),
)

# ECMA-262: the binary Unicode properties of strings (v flag only)
STRING_PROPERTIES = (
    "Basic_Emoji",
    "Emoji_Keycap_Sequence",
    "RGI_Emoji_Modifier_Sequence",
    "RGI_Emoji_Flag_Sequence",
    "RGI_Emoji_Tag_Sequence",
    "RGI_Emoji_ZWJ_Sequence",
    "RGI_Emoji",
)

# ECMA-262: the non-binary properties, each with its alias
GENERAL_CATEGORY = ("General_Category", "gc")
SCRIPT = ("Script", "sc")
SCRIPT_EXTENSIONS = ("Script_Extensions", "scx")

# Unicode 16.0, PropertyValueAliases.txt: the values of General_Category, in
# the order of the file. Each value is (short name, long name, other
# aliases...).
GENERAL_CATEGORY_VALUES = (
    ("C", "Other"),
    ("Cc", "Control", "cntrl"),
    ("Cf", "Format"),
    ("Cn", "Unassigned"),
    ("Co", "Private_Use"),
    ("Cs", "Surrogate"),
    ("L", "Letter"),
    ("LC", "Cased_Letter"),
    ("Ll", "Lowercase_Letter"),
    ("Lm", "Modifier_Letter"),
    ("Lo", "Other_Letter"),
    ("Lt", "Titlecase_Letter"),
    ("Lu", "Uppercase_Letter"),
    ("M", "Mark", "Combining_Mark"),
    ("Mc", "Spacing_Mark"),
    ("Me", "Enclosing_Mark"),
    ("Mn", "Nonspacing_Mark"),
    ("N", "Number"),
    ("Nd", "Decimal_Number", "digit"),
    ("Nl", "Letter_Number"),
    ("No", "Other_Number"),
    ("P", "Punctuation", "punct"),
    ("Pc", "Connector_Punctuation"),
    ("Pd", "Dash_Punctuation"),
    ("Pe", "Close_Punctuation"),
    ("Pf", "Final_Punctuation"),
    ("Pi", "Initial_Punctuation"),
    ("Po", "Other_Punctuation"),
    ("Ps", "Open_Punctuation"),
    ("S", "Symbol"),
    ("Sc", "Currency_Symbol"),
    ("Sk", "Modifier_Symbol"),
    ("Sm", "Math_Symbol"),
    ("So", "Other_Symbol"),
    ("Z", "Separator"),
    ("Zl", "Line_Separator"),
    ("Zp", "Paragraph_Separator"),
    ("Zs", "Space_Separator"),
)

# Unicode 16.0, PropertyValueAliases.txt: the values of Script (the values of
# Script_Extensions are the same), in the order of the file. Each value is
# (short name, long name, other aliases...).
SCRIPT_VALUES = (
    ("Adlm", "Adlam"),
    ("Aghb", "Caucasian_Albanian"),
    ("Ahom", "Ahom"),
    ("Arab", "Arabic"),
    ("Armi", "Imperial_Aramaic"),
    ("Armn", "Armenian"),
    ("Avst", "Avestan"),
    ("Bali", "Balinese"),
    ("Bamu", "Bamum"),
    ("Bass", "Bassa_Vah"),
    ("Batk", "Batak"),
    ("Beng", "Bengali"),
    ("Bhks", "Bhaiksuki"),
    ("Bopo", "Bopomofo"),
    ("Brah", "Brahmi"),
    ("Brai", "Braille"),
    ("Bugi", "Buginese"),
    ("Buhd", "Buhid"),
    ("Cakm", "Chakma"),
    ("Cans", "Canadian_Aboriginal"),
    ("Cari", "Carian"),
    ("Cham", "Cham"),
    ("Cher", "Cherokee"),
    ("Chrs", "Chorasmian"),
    ("Copt", "Coptic", "Qaac"),
    ("Cpmn", "Cypro_Minoan"),
    ("Cprt", "Cypriot"),
    ("Cyrl", "Cyrillic"),
    ("Deva", "Devanagari"),
    ("Diak", "Dives_Akuru"),
    ("Dogr", "Dogra"),
    ("Dsrt", "Deseret"),
    ("Dupl", "Duployan"),
    ("Egyp", "Egyptian_Hieroglyphs"),
    ("Elba", "Elbasan"),
    ("Elym", "Elymaic"),
    ("Ethi", "Ethiopic"),
    ("Gara", "Garay"),
    ("Geor", "Georgian"),
    ("Glag", "Glagolitic"),
    ("Gong", "Gunjala_Gondi"),
    ("Gonm", "Masaram_Gondi"),
    ("Goth", "Gothic"),
    ("Gran", "Grantha"),
    ("Grek", "Greek"),
    ("Gujr", "Gujarati"),
    ("Gukh", "Gurung_Khema"),
    ("Guru", "Gurmukhi"),
    ("Hang", "Hangul"),
    ("Hani", "Han"),
    ("Hano", "Hanunoo"),
    ("Hatr", "Hatran"),
    ("Hebr", "Hebrew"),
    ("Hira", "Hiragana"),
    ("Hluw", "Anatolian_Hieroglyphs"),
    ("Hmng", "Pahawh_Hmong"),
    ("Hmnp", "Nyiakeng_Puachue_Hmong"),
    ("Hrkt", "Katakana_Or_Hiragana"),
    ("Hung", "Old_Hungarian"),
    ("Ital", "Old_Italic"),
    ("Java", "Javanese"),
    ("Kali", "Kayah_Li"),
    ("Kana", "Katakana"),
    ("Kawi", "Kawi"),
    ("Khar", "Kharoshthi"),
    ("Khmr", "Khmer"),
    ("Khoj", "Khojki"),
    ("Kits", "Khitan_Small_Script"),
    ("Knda", "Kannada"),
    ("Krai", "Kirat_Rai"),
    ("Kthi", "Kaithi"),
    ("Lana", "Tai_Tham"),
    ("Laoo", "Lao"),
    ("Latn", "Latin"),
    ("Lepc", "Lepcha"),
    ("Limb", "Limbu"),
    ("Lina", "Linear_A"),
    ("Linb", "Linear_B"),
    ("Lisu", "Lisu"),
    ("Lyci", "Lycian"),
    ("Lydi", "Lydian"),
    ("Mahj", "Mahajani"),
    ("Maka", "Makasar"),
    ("Mand", "Mandaic"),
    ("Mani", "Manichaean"),
    ("Marc", "Marchen"),
    ("Medf", "Medefaidrin"),
    ("Mend", "Mende_Kikakui"),
    ("Merc", "Meroitic_Cursive"),
    ("Mero", "Meroitic_Hieroglyphs"),
    ("Mlym", "Malayalam"),
    ("Modi", "Modi"),
    ("Mong", "Mongolian"),
    ("Mroo", "Mro"),
    ("Mtei", "Meetei_Mayek"),
    ("Mult", "Multani"),
    ("Mymr", "Myanmar"),
    ("Nagm", "Nag_Mundari"),
    ("Nand", "Nandinagari"),
    ("Narb", "Old_North_Arabian"),
    ("Nbat", "Nabataean"),
    ("Newa", "Newa"),
    ("Nkoo", "Nko"),
    ("Nshu", "Nushu"),
    ("Ogam", "Ogham"),
    ("Olck", "Ol_Chiki"),
    ("Onao", "Ol_Onal"),
    ("Orkh", "Old_Turkic"),
    ("Orya", "Oriya"),
    ("Osge", "Osage"),
    ("Osma", "Osmanya"),
    ("Ougr", "Old_Uyghur"),
    ("Palm", "Palmyrene"),
    ("Pauc", "Pau_Cin_Hau"),
    ("Perm", "Old_Permic"),
    ("Phag", "Phags_Pa"),
    ("Phli", "Inscriptional_Pahlavi"),
    ("Phlp", "Psalter_Pahlavi"),
    ("Phnx", "Phoenician"),
    ("Plrd", "Miao"),
    ("Prti", "Inscriptional_Parthian"),
    ("Rjng", "Rejang"),
    ("Rohg", "Hanifi_Rohingya"),
    ("Runr", "Runic"),
    ("Samr", "Samaritan"),
    ("Sarb", "Old_South_Arabian"),
    ("Saur", "Saurashtra"),
    ("Sgnw", "SignWriting"),
    ("Shaw", "Shavian"),
    ("Shrd", "Sharada"),
    ("Sidd", "Siddham"),
    ("Sind", "Khudawadi"),
    ("Sinh", "Sinhala"),
    ("Sogd", "Sogdian"),
    ("Sogo", "Old_Sogdian"),
    ("Sora", "Sora_Sompeng"),
    ("Soyo", "Soyombo"),
    ("Sund", "Sundanese"),
    ("Sunu", "Sunuwar"),
    ("Sylo", "Syloti_Nagri"),
    ("Syrc", "Syriac"),
    ("Tagb", "Tagbanwa"),
    ("Takr", "Takri"),
    ("Tale", "Tai_Le"),
    ("Talu", "New_Tai_Lue"),
    ("Taml", "Tamil"),
    ("Tang", "Tangut"),
    ("Tavt", "Tai_Viet"),
    ("Telu", "Telugu"),
    ("Tfng", "Tifinagh"),
    ("Tglg", "Tagalog"),
    ("Thaa", "Thaana"),
    ("Thai", "Thai"),
    ("Tibt", "Tibetan"),
    ("Tirh", "Tirhuta"),
    ("Tnsa", "Tangsa"),
    ("Todr", "Todhri"),
    ("Toto", "Toto"),
    ("Tutg", "Tulu_Tigalari"),
    ("Ugar", "Ugaritic"),
    ("Vaii", "Vai"),
    ("Vith", "Vithkuqi"),
    ("Wara", "Warang_Citi"),
    ("Wcho", "Wancho"),
    ("Xpeo", "Old_Persian"),
    ("Xsux", "Cuneiform"),
    ("Yezi", "Yezidi"),
    ("Yiii", "Yi"),
    ("Zanb", "Zanabazar_Square"),
    ("Zinh", "Inherited", "Qaai"),
    ("Zyyy", "Common"),
    ("Zzzz", "Unknown"),
)

# The prefixes of a script value. Script i gets its long name with
# SCRIPT_PREFIXES[i % 4], its short name with SCRIPT_PREFIXES[(i + 2) % 4],
# and each other alias with SCRIPT_PREFIXES[(i + 1) % 4]. So each script has
# a Script and a Script_Extensions form, and each prefix gets long and short
# names.
SCRIPT_PREFIXES = ("Script", "sc", "Script_Extensions", "scx")

# The property forms: the sign \P, a character class, a negated class, and
# the case-fold flag i with u and with v. They apply to the case properties
# of the standard (the binary case properties and the cased letter
# categories) and to one value of Script and of Script_Extensions. %s is the
# property.
FORM_PROPERTIES = (
    "Lowercase",
    "Uppercase",
    "Cased",
    "Changes_When_Casefolded",
    "LC",
    "Lu",
    "Ll",
    "Lt",
    "Script=Greek",
    "Script_Extensions=Latin",
)
FORM_TEMPLATES = (
    r"/\P{%s}/u",
    r"/[\p{%s}]/u",
    r"/[^\p{%s}0-9]/u",
    r"/[\P{%s}_]/u",
    r"/\p{%s}/iu",
    r"/\P{%s}/iu",
    r"/[^\P{%s}]/iu",
    r"/\P{%s}/iv",
    r"/[^\p{%s}]/iv",
)

# The forms of the binary properties of strings (v flag). %s is the property.
STRING_PROPERTY_TEMPLATES = (r"/\p{%s}/v", r"/^[\p{%s}--\q{x}]+$/v")

# The other forms of the pattern syntax of ECMA-262 that need a fixed text.
# The texts are in groups. Each group names the syntax it shows.
SYNTAX_TEXTS = (
    (
        "named groups and \\k<name>",
        (
            r"/(?<year>\d{4})-(?<month>\d{2})-(?<day>\d{2})/u",
            r"/(?<a>.)\k<a>/",
            r"/(?<a>.)\k<a>/u",
            r"/\k<a>(?<a>b)/",
            r"/(?<a>(?<b>.))\k<b>\k<a>/",
            r"/(?<a>x)|(?<a>y)/",
            r"/(?:(?<a>x)|(?<a>y))\k<a>/",
            r"/(?<$_1>.)\k<$_1>/",
            r"/(?<π>.)\k<π>/u",
            r"/(?<\u{3c0}>.)\k<π>/u",
            r"/(?<\u0061>.)\k<a>/",
            r"/\k<a>/",
        ),
    ),
    (
        "lookbehind and lookahead",
        (
            r"/(?<=\$)\d+(\.\d*)?/",
            r"/(?<!\$)\d+/",
            r"/(?<=(\d+)(\d+))$/",
            r"/(?<=\1(a))b/",
            r"/(?<!a|bc)d/u",
            r"/(?<=\p{Lu})\p{Ll}/u",
            r"/a(?=b)/",
            r"/a(?!b)/",
        ),
    ),
    (
        "flags d, s, y, and v",
        (
            r"/a/d",
            r"/(a)(?<b>b)?/dg",
            r"/./s",
            r"/^.$/su",
            r"/a/y",
            r"/a|b/gy",
            r"/^a$/m",
            r"/a/dgimsuy",
            r"/a/dgimsvy",
            r"/./v",
        ),
    ),
    (
        "modifiers",
        (
            r"/(?i:a)b/",
            r"/(?-i:a)b/i",
            r"/(?m:^a)/",
            r"/(?s:.)./",
            r"/(?i-s:a.)/s",
        ),
    ),
    (
        "set operations and string literals of the v flag",
        (
            r"/[\p{L}--\p{Script=Latin}]/v",
            r"/[\p{L}&&\p{ASCII}]/v",
            r"/[[a-z]--[aeiou]]/v",
            r"/[\w--\d]/v",
            r"/[\d&&[0-4]]/v",
            r"/[[a-z][0-9]]/v",
            r"/[[[a-z]&&[^aeiou]]--[xyz]]/v",
            r"/[\p{Lu}&&\p{Script=Greek}]/iv",
            r"/[\q{abc|d|}]/v",
            r"/[\q{\u{1F1E9}\u{1F1EA}}]/v",
            r"/[\p{RGI_Emoji}--\q{\u{1F600}}]/v",
            r"/[\-\!\#\%]/v",
        ),
    ),
    (
        "\\u{...} escapes",
        (
            r"/\u{1F600}/u",
            r"/[\u{10000}-\u{10FFFF}]/u",
            r"/\u{0}/u",
            r"/\u{10FFFF}/u",
            r"/\u{00000041}/u",
            r"/\uD83D\uDE00/u",
            r"/[\uD83D\uDE00]/u",
            r"/\u{61}/",
        ),
    ),
    (
        "class escapes with i and u",
        (
            r"/\w/iu",
            r"/\W/iu",
            r"/\b/iu",
            r"/[^\W]/iu",
        ),
    ),
)

# Unicode: 13 characters whose case data is not a simple one-to-one change.
# Each gets the case-fold forms /c/iu and /[\u{X}]/iu. The rule: each
# character is in one of these four groups.
# - A full case folding to more than one character (status F in
#   CaseFolding.txt).
# - A character that folds or maps to the same letter as another character.
# - A titlecase letter (General_Category Lt).
# - A cased letter outside the BMP.
CASE_FOLD_CHARACTERS = (
    # Full case folding to more than one character
    0x00DF,  # LATIN SMALL LETTER SHARP S (ss)
    0x1E9E,  # LATIN CAPITAL LETTER SHARP S (ss)
    0x0130,  # LATIN CAPITAL LETTER I WITH DOT ABOVE (i, COMBINING DOT ABOVE)
    0x0390,  # GREEK SMALL LETTER IOTA WITH DIALYTIKA AND TONOS (3 characters)
    0xFB03,  # LATIN SMALL LIGATURE FFI (ffi)
    # The same letter as another character
    0x0131,  # LATIN SMALL LETTER DOTLESS I (uppercase I)
    0x017F,  # LATIN SMALL LETTER LONG S (folds to s)
    0x212A,  # KELVIN SIGN (folds to k)
    0x212B,  # ANGSTROM SIGN (folds to U+00E5)
    0x03C2,  # GREEK SMALL LETTER FINAL SIGMA (folds to U+03C3)
    0x03A3,  # GREEK CAPITAL LETTER SIGMA (folds to U+03C3)
    # A titlecase letter
    0x01C5,  # LATIN CAPITAL LETTER D WITH SMALL LETTER Z WITH CARON
    # A cased letter outside the BMP
    0x10400,  # DESERET CAPITAL LETTER LONG I
)

# ECMA-262, String.prototype.normalize: the four normalization forms
NORMALIZATION_FORMS = ("NFC", "NFD", "NFKC", "NFKD")

# Unicode: sample strings for the normalization and case functions. Each is
# a tuple of code points. Each gets a raw form and a \u form.
STRING_SAMPLES = (
    # Combining marks (canonical decomposition and composition)
    (0x0065, 0x0301),  # e, COMBINING ACUTE ACCENT
    (0x00E9,),  # LATIN SMALL LETTER E WITH ACUTE
    (0x1E9B, 0x0323),  # LONG S WITH DOT ABOVE, COMBINING DOT BELOW
    (0x0041, 0x030A),  # A, COMBINING RING ABOVE
    (0x212B,),  # ANGSTROM SIGN (a singleton decomposition)
    (0x0061, 0x0328, 0x0301),  # a, COMBINING OGONEK, COMBINING ACUTE ACCENT
    # Hangul syllables and conjoining jamo
    (0xAC00, 0xAC01),  # HANGUL SYLLABLE GA, GAG
    (0x1100, 0x1161, 0x11A8),  # CHOSEONG KIYEOK, JUNGSEONG A, JONGSEONG KIYEOK
    # Compatibility characters
    (0xFB01,),  # LATIN SMALL LIGATURE FI
    (0x2460,),  # CIRCLED DIGIT ONE
    (0x00BD,),  # VULGAR FRACTION ONE HALF
    (0xFF76,),  # HALFWIDTH KATAKANA LETTER KA
    (0x2075,),  # SUPERSCRIPT FIVE
    # Special casing
    (0x00DF,),  # LATIN SMALL LETTER SHARP S
    (0x0130,),  # LATIN CAPITAL LETTER I WITH DOT ABOVE
    (0x0149,),  # LATIN SMALL LETTER N PRECEDED BY APOSTROPHE
    (0x01C5,),  # LATIN CAPITAL LETTER D WITH SMALL LETTER Z WITH CARON
    (0x0390,),  # GREEK SMALL LETTER IOTA WITH DIALYTIKA AND TONOS
    (0xFB03,),  # LATIN SMALL LIGATURE FFI
    (0x0391, 0x03A3),  # GREEK CAPITAL ALPHA, SIGMA (the final sigma rule)
    (0x0069, 0x0307),  # i, COMBINING DOT ABOVE
    # Characters outside the BMP (a surrogate pair each)
    (0x1F600,),  # GRINNING FACE
    (0x10400,),  # DESERET CAPITAL LETTER LONG I
    (0x1D400,),  # MATHEMATICAL BOLD CAPITAL A
)

# ECMA-262: lone surrogates (String.prototype.isWellFormed and toWellFormed).
# A lone surrogate is not UTF-8, so it has only the \u form.
LONE_SURROGATES = (0xD800, 0xDFFF)

# Unicode SpecialCasing.txt: the languages of its conditional mappings
# (Lithuanian, Turkish, Azeri), each alone and with a region, for
# toLocaleLowerCase and toLocaleUpperCase
LANGUAGE_TAGS = ("lt", "tr", "az", "lt-LT", "tr-TR", "az-Latn-AZ")


def u_escape(code: int) -> str:
    """Return the \\u escape of one code point: one escape, or a surrogate
    pair of escapes above U+FFFF."""
    if code > 0xFFFF:
        code -= 0x10000
        return f"\\u{0xD800 + (code >> 10):04X}\\u{0xDC00 + (code & 0x3FF):04X}"
    return f"\\u{code:04X}"


def javascript_groups() -> list:
    """Return the groups of the JavaScript rule: (group name, key, texts)."""
    groups = []
    names = [name for pair in BINARY_PROPERTIES for name in pair if name]
    groups.append(("binary properties", REGEX_KEY, [f"/\\p{{{name}}}/u" for name in names]))

    texts = [f"/\\p{{{name}}}/u" for value in GENERAL_CATEGORY_VALUES for name in value]
    # Value i gets one prefix form: the prefix and the name change in turn
    for index, value in enumerate(GENERAL_CATEGORY_VALUES):
        prefix = GENERAL_CATEGORY[index % 2]
        name = value[(index // 2) % 2]
        texts.append(f"/\\p{{{prefix}={name}}}/u")
    groups.append(("General_Category", REGEX_KEY, texts))

    texts = []
    for index, (short, long, *aliases) in enumerate(SCRIPT_VALUES):
        texts.append(f"/\\p{{{SCRIPT_PREFIXES[index % 4]}={long}}}/u")
        texts.append(f"/\\p{{{SCRIPT_PREFIXES[(index + 2) % 4]}={short}}}/u")
        texts.extend(f"/\\p{{{SCRIPT_PREFIXES[(index + 1) % 4]}={alias}}}/u" for alias in aliases)
    groups.append(("Script and Script_Extensions", REGEX_KEY, texts))

    texts = [template % name for name in FORM_PROPERTIES for template in FORM_TEMPLATES]
    groups.append(("property forms", REGEX_KEY, texts))

    texts = [template % name for name in STRING_PROPERTIES for template in STRING_PROPERTY_TEMPLATES]
    groups.append(("properties of strings", REGEX_KEY, texts))

    for name, syntax in SYNTAX_TEXTS:
        groups.append((name, REGEX_KEY, list(syntax)))

    texts = []
    for code in CASE_FOLD_CHARACTERS:
        texts.append(f"/{chr(code)}/iu")
        texts.append(f"/[\\u{{{code:X}}}]/iu")
    groups.append(("case-fold characters", REGEX_KEY, texts))

    groups.append(("normalization forms", STRING_KEY, [f'"{form}"' for form in NORMALIZATION_FORMS]))
    texts = []
    for sample in STRING_SAMPLES:
        texts.append('"' + "".join(chr(code) for code in sample) + '"')
        texts.append('"' + "".join(u_escape(code) for code in sample) + '"')
    texts.extend('"' + u_escape(code) + '"' for code in LONE_SURROGATES)
    groups.append(("sample strings", STRING_KEY, texts))
    groups.append(("language tags", STRING_KEY, [f'"{tag}"' for tag in LANGUAGE_TAGS]))
    return groups


class StandardTextsError(Exception):
    """A problem with the tables. The message tells the person."""


def texts_of(groups: list) -> dict:
    """Return the texts of GROUPS for each key, in the order of the groups.
    A text that is two times in the groups of one key is an error: it shows
    a wrong table entry."""
    result: dict = {}
    group_of: dict = {}
    for name, key, texts in groups:
        keep = result.setdefault(key, [])
        for text in texts:
            if (key, text) in group_of:
                first = group_of[(key, text)]
                msg = f"the text {text} of {key} is in group {first!r} and in group {name!r}"
                raise StandardTextsError(msg)
            group_of[(key, text)] = name
            keep.append(text)
    return result


LANGUAGES = {"javascript": javascript_groups}


def main(argv: list) -> int:
    if len(argv) != 2 or argv[0] not in LANGUAGES:
        print(f"usage: python -m grammar_mutator.grammar.standard_texts {{{','.join(LANGUAGES)}}} OUT", file=sys.stderr)
        return 2
    groups = LANGUAGES[argv[0]]()
    try:
        texts = texts_of(groups)
    except StandardTextsError as exc:
        print(f"standard_texts: {exc}", file=sys.stderr)
        return 1
    for key, values in texts.items():
        for text in values:
            if not 1 <= len(text.encode("utf-8")) <= MAX_TEXT_BYTES:
                print(f"standard_texts: a text of {key} has more than {MAX_TEXT_BYTES} bytes: {text}", file=sys.stderr)
                return 1
    # The file is UTF-8 with the characters as they are, so a reader can
    # check them
    Path(argv[1]).write_text(json.dumps(texts, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for name, key, values in groups:
        print(f"{name} ({key})={len(values)}")
    print("\n".join(f"{key}={len(values)}" for key, values in texts.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
