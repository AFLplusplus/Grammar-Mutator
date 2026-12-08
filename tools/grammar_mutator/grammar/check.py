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
"""Check a JSON grammar for problems that break the build or the parse.

Usage: python -m grammar_mutator.grammar.check [--start KEY] [--g4] [--strict] GRAMMAR.json

The check finds these problems. An error breaks the build or gives wrong
trees. A warning is a probable mistake.

- empty (error): a rule with no alternatives. The build fails.
- empty-terminal (error): an alternative with the terminal "". The build
  writes it as '' into the ANTLR grammar, and ANTLR stops (error 174).
- no-end (error): a rule that has no finite expansion, because each
  alternative needs a rule that never ends. The build fails.
- left-recursion (error): a rule that can start with itself. ANTLR rewrites
  direct left recursion, so the parse gives wrong rule ids (issue #28). For
  other left recursion (indirect, or after symbols that can be empty), the
  ANTLR step of the build fails.
- undefined (warning): a symbol that looks like a rule name (`<name>`) but is
  not a rule. The generator writes it as text.
- unreachable (warning): a rule that the start rule cannot reach. The
  generator never makes it. If no rule refers to it, the parser of the build
  also accepts it as another start rule.
- duplicate (warning): an alternative that is the same as an earlier
  alternative of its rule. The parser never selects the second one.

With --g4, the file is the JSON grammar of a .g4 build. Its parse uses the
.g4 files, so the check does not report direct left recursion, empty
terminals, or extra start rules of the parser.

The start rule is the first rule of the file, as for the generator. The
alternative numbers in the messages count from 1, in the order of the file.
The exit code is 1 if the check finds an error, 2 if it cannot read the
grammar, and 0 in all other cases. With --strict, a warning also gives the
exit code 1.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Sequence

from grammar_mutator.grammar.f1_common import LimitFuzzer

# typing.Dict, not dict[...]: this alias runs at import time on Python 3.8.
Grammar = Dict[str, List[List[str]]]

# A symbol with this form is a rule name. Terminals such as "<", "<=>", and
# "<<" do not have this form.
RULE_NAME = re.compile(r"<[A-Za-z_][A-Za-z0-9_.:-]*>")

# The kinds in the order of the output
KINDS = ["empty", "empty-terminal", "no-end", "left-recursion", "undefined", "unreachable", "duplicate"]


class GrammarError(Exception):
    """The grammar file cannot be read, or the start rule is not in it."""


@dataclass(frozen=True)
class Finding:
    level: str  # "error" or "warning"
    kind: str  # one of KINDS
    symbol: str  # the rule (or the undefined symbol) of the finding
    message: str

    def __str__(self) -> str:
        return f"{self.level}: {self.kind}: {self.symbol}: {self.message}"


def load_grammar(path: str | Path) -> Grammar:
    """Read a JSON grammar file and check its format."""
    try:
        with open(path, encoding="utf-8") as fp:
            data = json.load(fp)
    except OSError as e:
        raise GrammarError(f"{path}: {e.strerror}") from e
    except ValueError as e:
        raise GrammarError(f"{path}: not JSON: {e}") from e
    if not isinstance(data, dict):
        raise GrammarError(f"{path}: the grammar must be an object of rules")
    if not data:
        raise GrammarError(f"{path}: the grammar has no rules")
    for key, alternatives in data.items():
        if not isinstance(alternatives, list):
            raise GrammarError(f"{path}: {key}: the alternatives must be a list")
        for i, alternative in enumerate(alternatives, 1):
            if not isinstance(alternative, list):
                raise GrammarError(f"{path}: {key}: alternative {i} must be a list")
            if not all(isinstance(symbol, str) for symbol in alternative):
                raise GrammarError(f"{path}: {key}: alternative {i} must hold only strings")
    return data


def _nullable(grammar: Grammar) -> set[str]:
    """Return the rules that can expand to the empty string."""
    nullable: set[str] = set()
    changed = True
    while changed:
        changed = False
        for key, alternatives in grammar.items():
            if key in nullable:
                continue
            for alternative in alternatives:
                if all(symbol in nullable if symbol in grammar else symbol == "" for symbol in alternative):
                    nullable.add(key)
                    changed = True
                    break
    return nullable


def _left_edges(grammar: Grammar, nullable: set[str]) -> dict[str, list[tuple[str, int, bool]]]:
    """Return, for each rule, the rules that can start it.

    Each edge is (rule, alternative number, direct). The edge is direct if
    the rule is the first symbol of the alternative.
    """
    edges: dict[str, list[tuple[str, int, bool]]] = {key: [] for key in grammar}
    for key, alternatives in grammar.items():
        for number, alternative in enumerate(alternatives, 1):
            for position, symbol in enumerate(alternative):
                if symbol in grammar:
                    edges[key].append((symbol, number, position == 0))
                    if symbol not in nullable:
                        break
                elif symbol != "":
                    break
    return edges


def _components(keys: Sequence[str], edges: dict[str, list[tuple[str, int, bool]]]) -> list[list[str]]:
    """Return the strongly connected components of the left-edge graph.

    Tarjan's algorithm, with a loop in place of recursion, so that a deep
    grammar works.
    """
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    result: list[list[str]] = []
    counter = 0
    for root in keys:
        if root in index:
            continue
        work = [(root, 0)]
        while work:
            node, i = work.pop()
            if i == 0:
                index[node] = low[node] = counter
                counter += 1
                stack.append(node)
                on_stack.add(node)
            targets = edges[node]
            if i < len(targets):
                work.append((node, i + 1))
                target = targets[i][0]
                if target not in index:
                    work.append((target, 0))
                elif target in on_stack:
                    low[node] = min(low[node], index[target])
                continue
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                component = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    component.append(member)
                    if member == node:
                        break
                result.append(component)
    return result


def _cycle(start: str, members: set[str], edges: dict[str, list[tuple[str, int, bool]]]) -> list[str]:
    """Return the shortest left-edge path from start back to start."""
    previous: dict[str, str] = {}
    queue = [start]
    seen = {start}
    while queue:
        node = queue.pop(0)
        for target, _, _ in edges[node]:
            if target == start:
                path = [node]
                while path[-1] != start:
                    path.append(previous[path[-1]])
                return [*reversed(path), start]
            if target in members and target not in seen:
                seen.add(target)
                previous[target] = node
                queue.append(target)
    return [start, start]


def _left_recursion(grammar: Grammar, g4_build: bool) -> list[Finding]:
    nullable = _nullable(grammar)
    edges = _left_edges(grammar, nullable)
    order = {key: i for i, key in enumerate(grammar)}
    findings = []
    for component in _components(list(grammar), edges):
        members = set(component)
        first = min(component, key=order.__getitem__)
        if len(component) > 1:
            path = " -> ".join(_cycle(first, members, edges))
            findings.append(
                Finding(
                    "error",
                    "left-recursion",
                    first,
                    f"{path} (indirect left recursion: the ANTLR step of the build fails)",
                )
            )
            continue
        loops = [(number, direct) for target, number, direct in edges[first] if target == first]
        if not loops:
            continue
        number, direct = loops[0]
        if direct and g4_build:
            # The parse of a .g4 build uses the .g4 files
            continue
        if direct:
            message = (
                f"alternative {number} starts with {first} (direct left recursion: "
                "ANTLR rewrites it, so the parse of a JSON grammar build gives wrong rule ids)"
            )
        else:
            message = (
                f"alternative {number} can start with {first} after symbols that can be empty "
                "(left recursion: the ANTLR step of the build fails)"
            )
        findings.append(Finding("error", "left-recursion", first, message))
    return sorted(findings, key=lambda f: order[f.symbol])


def _reachable(grammar: Grammar, start: str) -> set[str]:
    seen = {start}
    work = [start]
    while work:
        for alternative in grammar[work.pop()]:
            for symbol in alternative:
                if symbol in grammar and symbol not in seen:
                    seen.add(symbol)
                    work.append(symbol)
    return seen


def check_grammar(grammar: Grammar, start: str | None = None, g4_build: bool = False) -> list[Finding]:
    """Check a grammar. Return the findings in the order of KINDS.

    `g4_build` is True for the JSON grammar of a .g4 build (see --g4).
    """
    if start is None:
        start = next(iter(grammar))
    elif start not in grammar:
        raise GrammarError(f"the start rule {start} is not in the grammar")
    findings: list[Finding] = []

    empty = [key for key, alternatives in grammar.items() if not alternatives]
    findings += [Finding("error", "empty", key, "the rule has no alternatives") for key in empty]

    if not g4_build:
        findings += [
            Finding(
                "error",
                "empty-terminal",
                key,
                f'alternative {number} has the empty terminal "" (ANTLR stops at the empty literal, error 174)',
            )
            for key, alternatives in grammar.items()
            for number, alternative in enumerate(alternatives, 1)
            if "" in alternative
        ]

    # A rule with no finite cost never ends (the cost of the generator)
    finite = LimitFuzzer(grammar).key_cost
    for key, alternatives in grammar.items():
        if key in finite or key in empty:
            continue
        blockers = sorted(
            {symbol for alternative in alternatives for symbol in alternative if symbol in grammar} - set(finite),
            key=list(grammar).index,
        )
        findings.append(
            Finding(
                "error",
                "no-end",
                key,
                "each alternative needs a rule that never ends: " + ", ".join(blockers),
            )
        )

    findings += _left_recursion(grammar, g4_build)

    undefined: dict[str, list[str]] = {}
    for key, alternatives in grammar.items():
        for alternative in alternatives:
            for symbol in alternative:
                if symbol not in grammar and RULE_NAME.fullmatch(symbol):
                    users = undefined.setdefault(symbol, [])
                    if key not in users:
                        users.append(key)
    findings += [
        Finding("warning", "undefined", symbol, "not a rule, used in " + ", ".join(users))
        for symbol, users in undefined.items()
    ]

    # The translator of a JSON grammar build makes each rule that no rule
    # refers to a start rule of the parser (f1_g4_translate.get_entry_key)
    reachable = _reachable(grammar, start)
    referenced = {symbol for alternatives in grammar.values() for alt in alternatives for symbol in alt}
    for key in grammar:
        if key in reachable:
            continue
        message = f"no path from the start rule {start}"
        if not g4_build and key not in referenced:
            message += "; no rule refers to it, so the parser also accepts it as another start rule"
        findings.append(Finding("warning", "unreachable", key, message))

    for key, alternatives in grammar.items():
        first_number: dict[tuple[str, ...], int] = {}
        for number, alternative in enumerate(alternatives, 1):
            text = tuple(alternative)
            if text in first_number:
                findings.append(
                    Finding(
                        "warning",
                        "duplicate",
                        key,
                        f"alternative {number} is the same as alternative {first_number[text]}",
                    )
                )
            else:
                first_number[text] = number

    return findings


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--start", help="the start rule (default: the first rule of the file)")
    parser.add_argument("--g4", action="store_true", help="the file is the JSON grammar of a .g4 build")
    parser.add_argument("--strict", action="store_true", help="give the exit code 1 also for a warning")
    parser.add_argument("grammar", help="the JSON grammar file")
    args = parser.parse_args(argv)
    try:
        findings = check_grammar(load_grammar(args.grammar), args.start, args.g4)
    except GrammarError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    for finding in findings:
        print(finding)
    errors = sum(f.level == "error" for f in findings)
    warnings = len(findings) - errors
    print(f"{_plural(errors, 'error')}, {_plural(warnings, 'warning')}")
    return 1 if errors or (args.strict and warnings) else 0


if __name__ == "__main__":
    sys.exit(main())
