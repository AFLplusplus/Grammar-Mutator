#!/bin/sh
# Check a file of standard literal texts (grammars/standard-texts) against a
# .g4 build.
# Usage: tests/g4/check_standard_texts.sh <grammar name> <texts file>
# Run it from the repository root after a build of the grammar. Set
# BUILD_DIR for CMake.
# The script checks that:
# - token_dict_check accepts the file with the parse map of the build;
# - grammar_parser-<name> gives a tree for each text alone (one input for
#   each text);
# - a node of the key of the text holds the full text. So the lexer reads
#   the text as one token of its type.
# The script runs the Python package with uv, or with python3 if uv is
# missing.
set -eu

if [ $# -ne 2 ]; then
  echo "Usage: $0 <grammar name> <texts file>" >&2
  exit 2
fi
name=$1
texts=$2

if [ -n "${BUILD_DIR:-}" ]; then
  parser=$BUILD_DIR/src/grammar_parser-$name
  parse_map=$BUILD_DIR/f1/parse_map.json
  grammar=$BUILD_DIR/f1/grammar.json
else
  parser=./grammar_parser-$name
  parse_map=grammars/g4_parse_map.json
  grammar=grammars/g4_grammar.json
fi
for file in "$parser" "$parse_map" "$grammar" "$texts"; do
  if [ ! -f "$file" ]; then
    echo "[-] Cannot find $file. Build the grammar first." >&2
    exit 2
  fi
done
root=$(pwd)

if command -v uv > /dev/null 2>&1; then
  py() { uv run --project "$root" --frozen --no-default-groups --quiet python "$@"; }
else
  py() { PYTHONPATH="$root/tools${PYTHONPATH:+:$PYTHONPATH}" python3 "$@"; }
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

py -m grammar_mutator.grammar.token_dict_check "$parse_map" "$texts"

# One input for each text: the file NNNNN holds the text and a line end.
# keys.txt gives the key of each file.
mkdir "$work/inputs" "$work/trees"
py - "$texts" "$work" << 'EOF'
import json
import sys
from pathlib import Path

texts = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
work = Path(sys.argv[2])
keys = []
for key, values in texts.items():
    for text in values:
        (work / "inputs" / f"{len(keys):05d}").write_bytes(text.encode("utf-8", "surrogatepass") + b"\n")
        keys.append(key)
(work / "keys.txt").write_text("".join(f"{key}\n" for key in keys), encoding="utf-8")
EOF

"$parser" "$work/inputs" "$work/trees" > "$work/summary" || {
  cat "$work/summary"
  echo "[-] grammar_parser-$name failed" >&2
  exit 1
}

py - "$grammar" "$work" << 'EOF'
import json
import sys
from pathlib import Path

from grammar_mutator.grammar.tree_file import TERM_ID, deserialize, text

# The node id of a key is its index in the grammar + 1
ids = {key: index + 1 for index, key in enumerate(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))}
work = Path(sys.argv[2])
keys = (work / "keys.txt").read_text(encoding="utf-8").splitlines()
bad = 0
for index, key in enumerate(keys):
    name = f"{index:05d}"
    value = (work / "inputs" / name).read_bytes()[:-1].decode("utf-8", "surrogatepass")
    tree = work / "trees" / name
    if not tree.exists():
        print(f"    no tree for {key} {value}")
        bad += 1
        continue
    stack = [deserialize(tree.read_bytes())]
    found = False
    while stack and not found:
        node = stack.pop()
        found = node.id != TERM_ID and node.id == ids.get(key) and text(node) == value
        stack.extend(node.children)
    if not found:
        print(f"    no {key} node with the text {value}")
        bad += 1
print(f"[{'-' if bad else '+'}] {len(keys) - bad} of {len(keys)} texts are one token of their type")
sys.exit(1 if bad else 0)
EOF
