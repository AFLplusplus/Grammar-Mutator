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
"""Check a dictionary of token texts against the token keys of a .g4 build.

The mutator reads the dictionary of TOKEN_DICT (see doc/mutations.md). The
file is a JSON object from a token key to a list of texts. A text is a string
of 1 to 256 bytes. The mutator stops at the start if the file is bad. Run this
command before a run. The mutator is the authority: a file that this command
accepts is a file that the mutator accepts. The command is stricter in one
point: the file must be UTF-8. The mutator also reads other bytes in a string.

The token keys are in the parse map of the build (grammars/g4_parse_map.json,
or f1/parse_map.json in a CMake build folder).

The module needs only the standard library and other modules of this package.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from grammar_mutator.grammar.alternatives import object_pairs, parse_weights
from grammar_mutator.grammar.g4_c_gen import GrammarError, token_keys_of

if TYPE_CHECKING:
    from collections.abc import Sequence

# The largest number of bytes of a text. The mutator uses the same limit
# (TOKEN_TEXT_MAX in include/token_texts.h).
TEXT_MAX = 256


def text_bytes(text: str) -> int:
    """Return the number of UTF-8 bytes of a text, as the mutator counts them."""
    return len(text.encode("utf-8", "surrogatepass"))


def check_token_dict(token_keys: Sequence[str], token_dict: Any) -> list[str]:
    """Return the problems of a dictionary. Each problem stops the mutator.

    `token_dict` is a dict, or the result of parse_weights. A repeated key and
    a repeated text are not problems: the mutator reads all texts once.
    """
    pairs = object_pairs(token_dict)
    if pairs is None:
        return ["the dictionary is not a JSON object"]
    problems = []
    for key, texts in pairs:
        if key not in token_keys:
            problems.append(f"the grammar has no token type {json.dumps(key)}")
            continue
        if not isinstance(texts, list):
            problems.append(f"the value of {json.dumps(key)} is not a JSON list")
            continue
        for text in texts:
            if not isinstance(text, str):
                problems.append(f"a text of {json.dumps(key)} is not a string")
            elif not text:
                problems.append(f"a text of {json.dumps(key)} has 0 bytes")
            elif text_bytes(text) > TEXT_MAX:
                problems.append(f"a text of {json.dumps(key)} has more than {TEXT_MAX} bytes")
    return problems


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("parse_map", type=Path, help="the parse map of the .g4 build")
    parser.add_argument("dict", type=Path, help="the dictionary to check")
    args = parser.parse_args(argv)

    try:
        token_keys = token_keys_of(json.loads(args.parse_map.read_text(encoding="utf-8")))
        token_dict = parse_weights(args.dict.read_text(encoding="utf-8"))
    except (OSError, ValueError, GrammarError) as e:
        print(f"[-] {e}", file=sys.stderr)
        return 1
    problems = check_token_dict(token_keys, token_dict)
    for problem in problems:
        print(f"[-] {args.dict}: {problem}", file=sys.stderr)
    if problems:
        return 1
    count = sum(len(texts) for _key, texts in object_pairs(token_dict) or [])
    print(f"[+] The {count} texts of {args.dict} match the token keys")
    return 0


if __name__ == "__main__":
    sys.exit(main())
