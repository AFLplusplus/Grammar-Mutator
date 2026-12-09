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
"""Turn the tests and the benchmarks of mruby into Ruby seeds.

Usage: python -m grammar_mutator.seeds.ruby fetch [--source DIR] DEST
       python -m grammar_mutator.seeds.ruby filter --cmd CMD ...
       python -m grammar_mutator.seeds.ruby count ...
       python -m grammar_mutator.seeds.ruby -h | --help

The subcommands are:

  fetch   Get the mruby sources and write one seed for each test block.
  filter  Keep only the seeds that a Ruby engine runs in time.
  count   Count the seeds of each suite.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import textwrap
from collections import Counter
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from grammar_mutator.seeds.javascript import (
    DEFAULT_TIMEOUT_S,
    BuildSummary,
    CliError,
    Suite,
    _check_empty,
    _check_folders,
    _count,
    engine_template,
    fetch_repo,
    filter_report,
    run_filter,
    write_summary,
)

MRUBY_URL = "https://github.com/mruby/mruby"
# The commit of the tag 4.0.0, the mruby of the campaign image
MRUBY_COMMIT = "831da26b9021de0369d17b71b5667e2941a1a32d"
MRUBY_VERSION = "4.0.0"

# The suites. A seed name starts with the suite name.
SUITES: tuple[Suite, ...] = (
    Suite("test", MRUBY_URL, MRUBY_COMMIT, ".", ("test/t",)),
    Suite("mrbgems", MRUBY_URL, MRUBY_COMMIT, ".", ("mrbgems",)),
    Suite("benchmark", MRUBY_URL, MRUBY_COMMIT, ".", ("benchmark",)),
)
# The paths of the source that the recipe reads. version.h gives the
# version of a source folder.
SOURCE_PATHS = ["include/mruby", "test/t", "mrbgems", "benchmark"]
# The files of each suite, below the source folder
SUITE_GLOBS = {
    "test": "test/t/*.rb",
    "mrbgems": "mrbgems/*/test/*.rb",
    "benchmark": "benchmark/*.rb",
}

# The size limit of a seed in bytes. A larger seed parses slowly, and the
# mutator works on many smaller trees better than on a few large ones.
MAX_SEED_BYTES = 16384

# A call that can start a shell command: IO.popen, IO._popen, open("|...),
# %x(...), or a pair of backticks on one line (also in a string or a
# comment). Such a seed is dropped: under AFL++, a mutated command runs in
# the shell, and each run costs a process start.
_PROCESS = re.compile(r"\b_?popen\b|(?<!\w)open\s*\(?\s*[\"']\||%x\W|`[^`'\"\n]+`")
# A use of a socket class. Such a seed is dropped: a mutated host name or
# address makes each run send packets, for example DNS queries.
_NETWORK = re.compile(
    r"\b(?:Socket|Addrinfo|BasicSocket|IPSocket|TCPSocket|TCPServer|UDPSocket|UNIXSocket|UNIXServer)\b"
)

_NAME_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")
_VERSION_PART = re.compile(r"^#define MRUBY_RELEASE_(MAJOR|MINOR|TEENY) (\d+)", re.M)

# The head of an assert block: `assert(...) do`, `assert "..." do |x|`, or
# `assert(...) {`. The block ends at the first `end` (or `}`) with the
# indent of the head.
_HEAD = re.compile(
    r"^(?P<indent>[ \t]*)assert(?=[ \t(]).*?(?:\bdo(?P<do>)|\{)(?:[ \t]*\|[^|\n]*\|)?[ \t]*$",
)


@dataclass(frozen=True)
class Helper:
    """One assert helper of the prelude of a seed.

    `source` is the Ruby definition. `needs` names the helpers that it
    calls; they come before it in HELPERS.
    """

    name: str
    source: str
    needs: tuple[str, ...] = ()


def _helper(name: str, source: str, needs: tuple[str, ...] = ()) -> Helper:
    """Make a Helper from a Ruby definition with the indent of the code."""
    return Helper(name, textwrap.dedent(source).lstrip("\n"), needs)


# The assert helpers of mruby test/assert.rb, with the same checks. Where
# mruby compares a result with true or false, the helper does too. A failed
# check raises a RuntimeError, so the run stops with an error. (In mruby,
# the test runner counts the failure and runs on.) _str_match? knows only
# the `*` and `?` patterns of mruby, not `[...]`, `{...}`, and `\`.
HELPERS: tuple[Helper, ...] = (
    _helper(
        "_str_match?",
        """
        def _str_match?(pat, str)
          return str.empty? if pat.empty?
          return (0..str.size).any? { |i| _str_match?(pat[1..-1], str[i..-1]) } if pat[0] == "*"
          !str.empty? && (pat[0] == "?" || pat[0] == str[0]) && _str_match?(pat[1..-1], str[1..-1])
        end
        """,
    ),
    _helper(
        "assert",
        """
        def assert(str = "assert", iso = "")
          yield
        end
        """,
    ),
    _helper(
        "assert_true",
        """
        def assert_true(obj, msg = nil, diff = nil)
          raise "assert_true failed" unless obj == true
          obj
        end
        """,
    ),
    _helper(
        "assert_false",
        """
        def assert_false(obj, msg = nil, diff = nil)
          raise "assert_false failed" if obj
          true
        end
        """,
    ),
    _helper(
        "assert_equal",
        """
        def assert_equal(exp, act = nil, msg = nil, &block)
          act = block.call if block
          raise "assert_equal failed" unless (exp == act) == true
          true
        end
        """,
    ),
    _helper(
        "assert_not_equal",
        """
        def assert_not_equal(exp, act = nil, msg = nil, &block)
          act = block.call if block
          raise "assert_not_equal failed" if exp == act
          true
        end
        """,
    ),
    _helper(
        "assert_same",
        """
        def assert_same(exp, act, msg = nil)
          raise "assert_same failed" unless exp.equal?(act) == true
          true
        end
        """,
    ),
    _helper(
        "assert_not_same",
        """
        def assert_not_same(exp, act, msg = nil)
          raise "assert_not_same failed" unless exp.equal?(act) == false
          true
        end
        """,
    ),
    _helper(
        "assert_nil",
        """
        def assert_nil(obj, msg = nil)
          raise "assert_nil failed" unless obj.nil? == true
          true
        end
        """,
    ),
    _helper(
        "assert_not_nil",
        """
        def assert_not_nil(obj, msg = nil)
          raise "assert_not_nil failed" if obj.nil?
          true
        end
        """,
    ),
    _helper(
        "assert_include",
        """
        def assert_include(collection, obj, msg = nil)
          raise "assert_include failed" unless collection.include?(obj) == true
          true
        end
        """,
    ),
    _helper(
        "assert_not_include",
        """
        def assert_not_include(collection, obj, msg = nil)
          raise "assert_not_include failed" unless collection.include?(obj) == false
          true
        end
        """,
    ),
    _helper(
        "assert_predicate",
        """
        def assert_predicate(obj, op, msg = nil)
          raise "assert_predicate failed" unless obj.__send__(op) == true
          true
        end
        """,
    ),
    _helper(
        "assert_not_predicate",
        """
        def assert_not_predicate(obj, op, msg = nil)
          raise "assert_not_predicate failed" unless obj.__send__(op) == false
          true
        end
        """,
    ),
    _helper(
        "assert_operator",
        """
        def assert_operator(obj, op, *args)
          ret = args.empty? ? obj.__send__(op) : obj.__send__(op, args[0])
          raise "assert_operator failed" unless ret == true
          true
        end
        """,
    ),
    _helper(
        "assert_not_operator",
        """
        def assert_not_operator(obj, op, *args)
          ret = args.empty? ? obj.__send__(op) : obj.__send__(op, args[0])
          raise "assert_not_operator failed" unless ret == false
          true
        end
        """,
    ),
    _helper(
        "assert_match",
        """
        def assert_match(pat, str, msg = nil)
          raise "assert_match failed" unless _str_match?(pat, str)
          true
        end
        """,
        ("_str_match?",),
    ),
    _helper(
        "assert_not_match",
        """
        def assert_not_match(pat, str, msg = nil)
          raise "assert_not_match failed" if _str_match?(pat, str)
          true
        end
        """,
        ("_str_match?",),
    ),
    _helper(
        "assert_kind_of",
        """
        def assert_kind_of(cls, obj, msg = nil)
          raise "assert_kind_of failed" unless obj.kind_of?(cls) == true
          true
        end
        """,
    ),
    _helper(
        "assert_float",
        """
        def assert_float(exp, act, msg = nil)
          e, a = exp.to_f, act.to_f
          ok = e.finite? && a.finite? ? (e - a).abs <= 1e-10 : (e.nan? ? a.nan? : e == a)
          raise "assert_float failed" unless ok
          true
        end
        """,
    ),
    _helper(
        "assert_raise",
        """
        def assert_raise(*exc)
          exc.pop if exc.last.is_a?(String)
          exc = [StandardError] if exc.empty?
          begin
            yield
          rescue Exception => e
            raise "assert_raise failed" unless exc.any? { |c| c === e }
            return e
          end
          raise "assert_raise failed"
        end
        """,
    ),
    _helper(
        "assert_nothing_raised",
        """
        def assert_nothing_raised(msg = nil)
          yield
          true
        rescue Exception
          raise "assert_nothing_raised failed"
        end
        """,
    ),
    _helper(
        "assert_raise_with_message",
        """
        def assert_raise_with_message(exc, exp_msg, msg = nil, &block)
          e = assert_raise(exc, &block)
          raise "assert_raise_with_message failed" unless (exp_msg == e.message) == true
          true
        end
        """,
        ("assert_raise",),
    ),
    _helper(
        "assert_raise_with_message_pattern",
        """
        def assert_raise_with_message_pattern(exc, exp_msg, msg = nil, &block)
          e = assert_raise(exc, &block)
          raise "assert_raise_with_message_pattern failed" unless _str_match?(exp_msg, e.message)
          true
        end
        """,
        ("_str_match?", "assert_raise"),
    ),
    _helper(
        "pass",
        """
        def pass
          true
        end
        """,
    ),
    _helper(
        "flunk",
        """
        def flunk(msg = "Epic Fail!", diff = "")
          raise "flunk"
        end
        """,
    ),
    _helper(
        "skip",
        """
        def skip(cause = "")
          raise NotImplementedError, "skip"
        end
        """,
    ),
)

# A call of a helper: the whole name, not after `.`, `@`, or `$`
_CALLS = {h.name: re.compile(r"(?<![\w.@$])" + re.escape(h.name) + r"(?![\w?!])") for h in HELPERS}


def assert_blocks(text: str) -> list[tuple[int, str | None]]:
    """Return the line number and the body of each assert block of `text`.

    The body is the text between the head line and the end line, as it is.
    A block can be in another block, or in an `if`; each block counts. The
    body is None if the block has no end with the indent of its head.
    """
    lines = text.splitlines(keepends=True)
    blocks: list[tuple[int, str | None]] = []
    for index, line in enumerate(lines):
        head = _HEAD.match(line.rstrip("\r\n"))
        if not head:
            continue
        closing = r"end\b" if head.group("do") is not None else r"\}"
        end = re.compile(re.escape(head.group("indent")) + closing)
        body: str | None = None
        for stop in range(index + 1, len(lines)):
            if end.match(lines[stop]):
                body = "".join(lines[index + 1 : stop])
                break
        blocks.append((index + 1, body))
    return blocks


def helpers_for(body: str) -> list[str]:
    """Return the names of the helpers that `body` calls, with the helpers
    that they need, in the order of HELPERS."""
    by_name = {h.name: h for h in HELPERS}
    wanted = {name for name, call in _CALLS.items() if call.search(body)}
    todo = list(wanted)
    while todo:
        for need in by_name[todo.pop()].needs:
            if need not in wanted:
                wanted.add(need)
                todo.append(need)
    return [h.name for h in HELPERS if h.name in wanted]


def seed_text(body: str) -> str:
    """Return the seed of a block body: the helpers that it calls, then the
    body."""
    by_name = {h.name: h for h in HELPERS}
    return "".join(by_name[name].source for name in helpers_for(body)) + body


def seed_name(suite: str, rel: str, line: int | None) -> str:
    """Return the seed name of the block at `line` of the file `rel`.

    A benchmark (line None) is one seed for the whole file.
    """
    parts = PurePosixPath(rel).with_suffix("").parts
    if suite == "test":
        parts = parts[2:]  # test/t/
    elif suite == "mrbgems":
        parts = (parts[1], *parts[3:])  # mrbgems/<gem>/test/
    else:
        parts = parts[1:]
    safe = "".join(c if c in _NAME_CHARS else "_" for c in "_".join(parts))
    tail = "" if line is None else f"_{line:04d}"
    return f"{suite}_{safe}{tail}.rb"


def source_version(root: Path) -> str:
    """Return the version in include/mruby/version.h, or "" if unknown."""
    try:
        text = (root / "include" / "mruby" / "version.h").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    parts = dict(_VERSION_PART.findall(text))
    if set(parts) != {"MAJOR", "MINOR", "TEENY"}:
        return ""
    return "{}.{}.{}".format(parts["MAJOR"], parts["MINOR"], parts["TEENY"])


def _suite_seeds(root: Path, suite: str, rel: str) -> list[tuple[str, str | None]]:
    """Return the name and the body of each seed of one file."""
    text = (root / rel).read_bytes().decode("utf-8", errors="surrogateescape")
    if suite == "benchmark":
        return [(seed_name(suite, rel, None), text)]
    return [(seed_name(suite, rel, line), body) for line, body in assert_blocks(text)]


def build_seeds(root: Path, seeds_dir: Path, max_bytes: int = MAX_SEED_BYTES) -> BuildSummary:
    """Write the seeds of the mruby source `root` to `seeds_dir/<suite>/`.

    A seed is dropped if its block has no end, its body is empty, it can
    start a shell command, it uses a socket, it is larger than `max_bytes`,
    or an earlier seed has the same bytes.
    """
    _check_empty(seeds_dir)
    summary = BuildSummary(Counter(), Counter(), {})
    seen: set[bytes] = set()
    for suite in SUITES:
        dropped: Counter = Counter()
        summary.dropped[suite.name] = dropped
        rels = sorted(p.relative_to(root).as_posix() for p in root.glob(SUITE_GLOBS[suite.name]) if p.is_file())
        for rel in rels:
            summary.files[suite.name] += 1
            for name, body in _suite_seeds(root, suite.name, rel):
                if body is None:
                    dropped["no-end"] += 1
                    continue
                data = seed_text(body).encode("utf-8", errors="surrogateescape")
                if not body.strip():
                    dropped["empty"] += 1
                elif _PROCESS.search(body):
                    dropped["process"] += 1
                elif _NETWORK.search(body):
                    dropped["network"] += 1
                elif len(data) > max_bytes:
                    dropped["too-large"] += 1
                elif data in seen:
                    dropped["duplicate"] += 1
                else:
                    seen.add(data)
                    out = seeds_dir / suite.name
                    out.mkdir(parents=True, exist_ok=True)
                    (out / name).write_bytes(data)
                    summary.seeds[suite.name] += 1
    return summary


def _fetch(dest: Path, source: Path | None) -> int:
    _check_empty(dest / "seeds")
    if source is None:
        print(f"[*] fetching mruby at {MRUBY_COMMIT}")
        root = fetch_repo(MRUBY_URL, MRUBY_COMMIT, SOURCE_PATHS, dest / "src" / "mruby")
    else:
        root = source
    version = source_version(root)
    if version != MRUBY_VERSION:
        raise CliError(f"[-] {root} is not mruby {MRUBY_VERSION} (version: {version or 'unknown'})")
    summary = build_seeds(root, dest / "seeds")
    write_summary(dest / "summary.txt", SUITES, summary)
    print((dest / "summary.txt").read_text(), end="")
    return 0


def _filter(args: argparse.Namespace) -> int:
    _check_folders(args.seeds, args.out)
    template = engine_template(args.cmd)
    summary = run_filter(template, None, args.seeds, args.out, args.timeout, args.jobs)
    print(filter_report(summary))
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m grammar_mutator.seeds.ruby",
        description="Turn the mruby tests and benchmarks into Ruby seeds.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    fetch = sub.add_parser("fetch", help="get the mruby sources, write the seeds")
    fetch.add_argument(
        "--source",
        type=Path,
        metavar="DIR",
        help=f"use this mruby {MRUBY_VERSION} source folder; do not download",
    )
    fetch.add_argument("dest", type=Path, help="working folder")
    filt = sub.add_parser("filter", help="keep seeds that an engine runs")
    filt.add_argument("--cmd", required=True, help="engine command; {seed} is the placeholder")
    filt.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S, metavar="S")
    filt.add_argument("-j", "--jobs", type=int, default=os.cpu_count() or 1, metavar="N")
    filt.add_argument("seeds", type=Path, help="folder of seeds")
    filt.add_argument("out", type=Path, help="empty folder for kept seeds")
    count = sub.add_parser("count", help="count seeds for each suite")
    count.add_argument("seeds", type=Path, help="folder of seeds")
    count.add_argument("trees", type=Path, nargs="?", help="folder of trees")
    args = parser.parse_args(argv)
    if args.command == "filter" and not args.timeout > 0:
        parser.error("--timeout must be greater than 0")
    if args.command == "filter" and args.jobs < 1:
        parser.error("-j must be at least 1")
    try:
        if args.command == "filter":
            return _filter(args)
        if args.command == "count":
            return _count(args)
        return _fetch(args.dest, args.source)
    except CliError as err:
        print(err.message, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("[-] Interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
