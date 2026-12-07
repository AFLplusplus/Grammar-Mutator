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
"""List the alternatives of a JSON grammar as the keys of a weight file.

The mutator reads the weight file of ALTERNATIVE_WEIGHTS (see
doc/alternative-weights.md). The file gives a weight to an alternative by its
nonterminal and its text. The text is the symbols of the alternative, joined by
one space. A nonterminal is its name, for example <expr>. A terminal is a JSON
string with its quotes, for example " " or "\\n".
The command prints a weight file with weight 1 for each alternative of each
nonterminal that has two or more alternatives. With --check, it checks a
weight file against the grammar.

The grammar is a JSON grammar, or the JSON grammar that a .g4 build writes
(grammars/g4_grammar.json, or f1/grammar.json in a CMake build folder).

The module needs only the standard library and f1_common.py.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from grammar_mutator.grammar.f1_common import LimitFuzzer
from grammar_mutator.grammar.g4_c_gen import GrammarError

if TYPE_CHECKING:
    from collections.abc import Container, Sequence

# The largest weight. The mutator uses the same limit (ALT_WEIGHT_MAX in
# include/alt_weights.h).
WEIGHT_MAX = 1e9


def alternative_text(symbols: Sequence[str], nonterminals: Container[str]) -> str:
    """Return the text of an alternative: its symbols, joined by one space.

    A symbol in `nonterminals` stays as it is. A terminal becomes a JSON
    string with its quotes. A letter outside ASCII stays a letter, and a
    control character gets an escape (for example "\\n").
    """
    return " ".join(s if s in nonterminals else json.dumps(s, ensure_ascii=False) for s in symbols)


def generated_alternatives(grammar: dict[str, list[list[str]]]) -> dict[str, list[list[str]]]:
    """Return the alternatives of each key in F1 order.

    f1_c_gen.py uses this order. The position of an alternative is its rule
    id. An alternative without a finite cost is not in the list.
    """
    cost = LimitFuzzer(grammar).cost
    return {k: [rule for _cost, rule in cost[k]] for k in grammar}


def weights_template(grammar: dict[str, list[list[str]]], contains: str | None = None) -> dict[str, dict[str, int]]:
    """Return a weight file with weight 1 for each alternative of each choice.

    A choice is a nonterminal with two or more alternatives. With `contains`,
    keep only the alternatives whose text has this text.
    """
    template = {}
    for k, rules in generated_alternatives(grammar).items():
        if len(rules) < 2:
            continue
        texts = [alternative_text(rule, grammar) for rule in rules]
        texts = [text for text in texts if contains is None or contains in text]
        if texts:
            template[k] = dict.fromkeys(texts, 1)
    return template


def check_grammar(grammar: Any) -> None:
    """Raise GrammarError if `grammar` is not an object of lists of lists of strings."""
    if not isinstance(grammar, dict) or not all(
        isinstance(rules, list)
        and all(isinstance(rule, list) and all(isinstance(symbol, str) for symbol in rule) for rule in rules)
        for rules in grammar.values()
    ):
        msg = "the grammar is not a JSON object of lists of lists of strings"
        raise GrammarError(msg)


class JsonObject(list):
    """The key and value pairs of a JSON object, in file order, with repeated keys."""


def parse_weights(text: str) -> Any:
    """Read the text of a weight file. Each JSON object becomes a JsonObject.

    The mutator reads each object of a nonterminal that the file repeats, so
    this function keeps the repeated keys. Raise ValueError for bad JSON.
    """
    return json.loads(text, parse_constant=reject_constant, object_pairs_hook=JsonObject)


def object_pairs(value: Any) -> list[tuple[str, Any]] | None:
    """Return the key and value pairs of a JSON object, or None for another value."""
    if isinstance(value, dict):
        return list(value.items())
    if isinstance(value, JsonObject):
        return list(value)
    return None


def check_weight(value: Any) -> str | None:
    """Return the problem of one weight, or None for a good weight."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "is not a number"
    # NaN fails each comparison. Python compares a large int with a float
    # without an overflow.
    if not 0 <= value <= WEIGHT_MAX:
        return f"is not a number from 0 to {WEIGHT_MAX:g}"
    return None


def check_weights(grammar: dict[str, list[list[str]]], weights: Any) -> list[str]:
    """Return the problems of a weight file.

    The problems are bad values, repeated keys, and keys that match nothing.
    `weights` is a dict, or the result of parse_weights. The mutator warns
    about the same keys.
    """
    pairs = object_pairs(weights)
    if pairs is None:
        return ["the weight file is not a JSON object"]
    texts = {
        k: {alternative_text(rule, grammar) for rule in rules} for k, rules in generated_alternatives(grammar).items()
    }
    problems = []
    names = set()
    for k, value in pairs:
        if k in names:
            problems.append(f"the file lists the nonterminal {json.dumps(k)} more than once")
        names.add(k)
        listed = object_pairs(value)
        if listed is None:
            problems.append(f"the value of {json.dumps(k)} is not a JSON object")
            continue
        seen = set()
        for text, weight in listed:
            problem = check_weight(weight)
            if problem:
                problems.append(f"the weight of {json.dumps(k)} {json.dumps(text)} {problem}")
            if text in seen:
                problems.append(
                    f"the nonterminal {json.dumps(k)} lists the alternative {json.dumps(text)} more than once"
                )
            seen.add(text)
        if k not in texts:
            problems.append(f"the grammar has no nonterminal {json.dumps(k)}")
            continue
        problems.extend(
            f"the nonterminal {json.dumps(k)} has no alternative {json.dumps(text)}"
            for text, _weight in listed
            if text not in texts[k]
        )
    return problems


def reject_constant(name: str) -> float:
    """Reject NaN and Infinity, which are not JSON."""
    msg = f"{name} is not a JSON number"
    raise ValueError(msg)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("grammar", type=Path, help="the JSON grammar")
    parser.add_argument("--contains", metavar="TEXT", help="list only the alternatives whose text has TEXT")
    parser.add_argument("--check", metavar="WEIGHTS", type=Path, help="check this weight file against the grammar")
    args = parser.parse_args(argv)

    try:
        grammar = json.loads(args.grammar.read_text(encoding="utf-8"))
        check_grammar(grammar)
        if args.check is None:
            print(json.dumps(weights_template(grammar, args.contains), indent=2))
            return 0
        weights = parse_weights(args.check.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"[-] {e}", file=sys.stderr)
        return 1
    problems = check_weights(grammar, weights)
    for problem in problems:
        print(f"[-] {args.check}: {problem}", file=sys.stderr)
    if problems:
        return 1
    count = sum(len(object_pairs(value) or []) for _k, value in object_pairs(weights) or [])
    print(f"[+] The {count} weights of {args.check} match the grammar")
    return 0


if __name__ == "__main__":
    sys.exit(main())
