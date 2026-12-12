#!/bin/sh
# Check the command line behavior of grammar_parser-<name>.
# Usage: tests/g4/test_grammar_parser.sh <grammar name> [<test name>...]
# Run it from the repository root after a build of a .g4 grammar. Set
# BUILD_DIR for CMake. The grammar must accept JSON arrays of numbers, for
# example "[1, [2]]". The JSON and the JavaScript grammars both do.
# The script reads the tree files with the Python package (tree_file in
# tools/grammar_mutator/grammar). It runs the package with uv, or with
# python3 if uv is missing.
set -eu

if [ $# -lt 1 ]; then
  echo "Usage: $0 <grammar name> [<test name>...]" >&2
  exit 2
fi
name=$1
shift

if [ -n "${BUILD_DIR:-}" ]; then
  parser=$BUILD_DIR/src/grammar_parser-$name
else
  parser=./grammar_parser-$name
fi
if [ ! -x "$parser" ]; then
  echo "[-] Cannot find $parser. Build the grammar first." >&2
  exit 2
fi
case $parser in
  /*) ;;
  *) parser=$(pwd)/$parser ;;
esac
root=$(pwd)

# Run the Python package. tree_file needs only the standard library.
if command -v uv > /dev/null 2>&1; then
  py() { uv run --project "$root" --frozen --no-default-groups --quiet python "$@"; }
else
  py() { PYTHONPATH="$root/tools${PYTHONPATH:+:$PYTHONPATH}" python3 "$@"; }
fi

work=$(mktemp -d)
trap 'chmod -R u+rwx "$work" 2>/dev/null; rm -rf "$work"' EXIT

failed=0
count=0

# Report a failure of the current test
fail() {
  echo "    $*"
  : > "$dir/.failed"
}

# Run the parser with the arguments. Keep the exit code in $code, the standard
# output in $dir/stdout, and the standard error in $dir/stderr.
run() {
  code=0
  "$parser" "$@" > "$dir/stdout" 2> "$dir/stderr" || code=$?
}

expect_code() {
  if [ "$code" -ne "$1" ]; then
    fail "exit code $code, expected $1"
    sed 's/^/      /' "$dir/stderr"
  fi
}

# expect_file FILE TEXT: FILE has exactly TEXT (with no newline at the end)
expect_file() {
  printf '%s' "$2" > "$dir/expected"
  if ! cmp -s "$1" "$dir/expected"; then
    fail "$1 is not as expected:"
    diff "$dir/expected" "$1" | sed 's/^/      /' || true
  fi
}

expect_in_file() {
  if ! grep -qF -- "$2" "$1"; then
    fail "$1 does not have \"$2\":"
    sed 's/^/      /' "$1"
  fi
}

# The leaves of a tree file, joined
tree_text() {
  py -c 'import sys
from grammar_mutator.grammar.tree_file import deserialize, text
sys.stdout.write(text(deserialize(open(sys.argv[1], "rb").read())))' "$1"
}

expect_tree() {
  if [ ! -f "$1" ]; then
    fail "no tree file $1"
    return
  fi
  tree_text "$1" > "$dir/tree_text"
  expect_file "$dir/tree_text" "$2"
}

# Write an input with more than 200,000 rule levels: nested arrays for JSON
# and Ruby, nested parentheses for JavaScript. Each Ruby array level has
# about 27 rule levels, and the parse time grows faster than the depth
# (grammars/g4/ruby/README.md). So Ruby gets 9,000 levels (about 15 s), not
# 110,000 (more than 3 minutes and 7 GB).
deep_input() {
  depth=110000
  case $name in
    javascript) open='(' close=')' ;;
    ruby) open='[' close=']' depth=9000 ;;
    *) open='[' close=']' ;;
  esac
  awk -v n="$depth" -v o="$open" -v c="$close" \
    'BEGIN { for (i = 0; i < n; i++) printf "%s", o; printf "1"; for (i = 0; i < n; i++) printf "%s", c }'
}

# The parser is a program, not a script
test_is_a_program() {
  if [ "$(head -c 2 "$parser")" = "#!" ]; then
    fail "$parser is a script"
  fi
}

test_writes_trees_and_reports_skips() {
  mkdir -p seeds/sub
  printf '[1, [2]]' > seeds/a.json
  printf '[1, 2]\n' > "seeds/sub/b c.json"
  printf '{' > seeds/bad.json
  printf '[]' > seeds/sub/a.json
  printf '\377\376' > seeds/x.bin
  # AFL++ changes each space in a queue name to "_", so "b c.json" and
  # "b_c.json" have the same tree name.
  printf '[3]' > seeds/sub/b_c.json
  run seeds out/trees
  expect_code 0
  ls out/trees > list
  expect_file list "a.json
b_c.json
"
  expect_tree out/trees/a.json '[1, [2]]'
  expect_tree out/trees/b_c.json '[1, 2]
'
  expect_file stderr "[!] bad.json: syntax error
[!] sub/a.json: duplicate name
[!] sub/b_c.json: duplicate name
[!] x.bin: not UTF-8
"
  expect_file stdout "[+] Parsed 2 of 6 files; skipped: not UTF-8 1, syntax error 1, parser limit 0, duplicate name 2, no match 0
"
}

test_space_gives_underscore() {
  mkdir seeds
  printf '[1]' > "seeds/a b c.json"
  run seeds trees
  expect_code 0
  expect_tree "trees/a_b_c.json" '[1]'
}

test_reads_subfolders() {
  mkdir -p seeds/one/two
  printf '[1]' > seeds/one/two/deep.json
  run seeds trees
  expect_code 0
  expect_tree trees/deep.json '[1]'
  expect_file stdout "[+] Parsed 1 of 1 files; skipped: not UTF-8 0, syntax error 0, parser limit 0, duplicate name 0, no match 0
"
}

test_reports_parser_limit() {
  mkdir seeds
  deep_input > seeds/deep.json
  run seeds trees
  expect_code 0
  expect_file stderr "[!] deep.json: parser limit
"
  expect_in_file stdout "parser limit 1,"
}

test_jobs_give_the_same_output() {
  mkdir -p seeds/sub
  for i in 00 01 02 03 04 05 06 07 08 09 10 11; do
    printf '[1%s, [1]]' "$i" > "seeds/$i.json"
  done
  printf '{' > seeds/bad.json
  printf '\377' > seeds/x.bin
  printf '[]' > seeds/sub/03.json
  for jobs in 1 4; do
    mkdir "out$jobs"
    run -j "$jobs" seeds "out$jobs/trees"
    echo "$code" > "out$jobs/code"
    mv stdout stderr "out$jobs/"
  done
  if ! diff -r out1 out4 > differences; then
    fail "-j 1 and -j 4 give different output:"
    sed 's/^/      /' differences
  fi
  find out1/trees -type f | wc -l | tr -d ' ' > tree_count
  expect_file tree_count "12
"
  expect_in_file out1/stdout "not UTF-8 1, syntax error 1, parser limit 0, duplicate name 1,"
}

# expect_usage_error ARGS...: the parser exits 2 with a message
expect_usage_error() {
  run "$@"
  if [ "$code" -ne 2 ]; then
    fail "arguments \"$*\": exit code $code, expected 2"
  fi
  expect_in_file stderr "[-] "
}

test_bad_options_exit_2() {
  mkdir seeds
  expect_usage_error -j 0 seeds trees
  expect_usage_error -j x seeds trees
  expect_usage_error -j
  expect_usage_error -x seeds trees
  expect_usage_error seeds
  expect_usage_error seeds trees more
  if [ -e trees ]; then
    fail "a bad command line made the folder trees"
  fi
}

test_read_error_exits_2() {
  if [ "$(id -u)" -eq 0 ]; then
    echo "    skipped: root can read any file"
    return
  fi
  mkdir seeds
  for f in a b c; do printf '[]' > "seeds/$f.json"; done
  chmod 0 seeds/b.json
  run -j 2 seeds trees
  chmod 644 seeds/b.json
  expect_code 2
  expect_in_file stderr "[-] Cannot read b.json: "
}

test_read_error_on_a_duplicate_name_exits_2() {
  if [ "$(id -u)" -eq 0 ]; then
    echo "    skipped: root can read any file"
    return
  fi
  # A read error wins over the duplicate name
  mkdir -p seeds/sub
  printf '[]' > seeds/a.json
  printf '[1]' > seeds/sub/a.json
  chmod 0 seeds/sub/a.json
  run seeds trees
  chmod 644 seeds/sub/a.json
  expect_code 2
  expect_in_file stderr "[-] Cannot read sub/a.json: "
}

test_readdir_error_exits_2() {
  # readdir_error.c makes each readdir call fail
  if ! ${CC:-cc} -shared -fPIC -o readdir_error.so "$root/tests/g4/readdir_error.c" 2> cc_errors; then
    echo "    skipped: cannot compile readdir_error.c"
    sed 's/^/      /' cc_errors
    return
  fi
  mkdir seeds
  printf '[]' > seeds/a.json
  code=0
  (
    LD_PRELOAD=$dir/readdir_error.so
    DYLD_INSERT_LIBRARIES=$dir/readdir_error.so
    export LD_PRELOAD DYLD_INSERT_LIBRARIES
    "$parser" seeds trees
  ) > stdout 2> stderr || code=$?
  expect_code 2
  expect_in_file stderr "[-] Cannot read the folder seeds: "
  if [ -e trees ]; then
    fail "a readdir error made the folder trees"
  fi
}

test_write_error_exits_2() {
  if [ "$(id -u)" -eq 0 ]; then
    echo "    skipped: root can write in a folder with mode 555"
    return
  fi
  mkdir seeds trees
  printf '[]' > seeds/a.json
  chmod 555 trees
  run seeds trees
  chmod 755 trees
  expect_code 2
  expect_in_file stderr "[-] Cannot write the tree of a.json: "
}

test_mkdir_error_exits_2() {
  mkdir seeds
  printf '[]' > seeds/a.json
  printf 'x' > file
  run seeds file/sub
  expect_code 2
  expect_in_file stderr "[-] Cannot make the folder file/sub: "
}

test_empty_folder_argument_exits_2() {
  mkdir seeds
  printf '[]' > seeds/a.json
  run seeds ""
  expect_code 2
  expect_in_file stderr "[-] TREES_DIR must not be empty"
  run "" trees
  expect_code 2
  expect_in_file stderr "[-] SEEDS_DIR must not be empty"
  ls > list
  expect_file list "list
seeds
stderr
stdout
"
}

test_removes_the_old_tree_of_a_skipped_file() {
  mkdir seeds
  printf '[]' > seeds/a.json
  run seeds trees
  expect_code 0
  if [ ! -f trees/a.json ]; then
    fail "no tree for a.json"
  fi
  printf '[' > seeds/a.json
  run seeds trees
  expect_code 0
  if [ -e trees/a.json ]; then
    fail "the old tree of a.json stays"
  fi
}

test_removes_an_old_format_one_tree() {
  mkdir seeds trees
  printf '[' > seeds/a.json
  # A tree file of format 1: four little-endian uint32 fields, then the value
  py -c 'import sys
from grammar_mutator.grammar.tree_file import Node, serialize
open(sys.argv[1], "wb").write(serialize(Node(0, 0, "[1]"), version=1))' trees/a.json
  if [ "$(head -c 4 trees/a.json | od -An -tx1 | tr -d ' \n')" = 89474d54 ]; then
    fail "trees/a.json is not a format 1 file"
  fi
  run seeds trees
  expect_code 0
  if [ -e trees/a.json ]; then
    fail "the old format 1 tree of a.json stays"
  fi
  expect_file stderr "[!] a.json: syntax error
"
}

test_keeps_a_file_that_is_not_a_tree() {
  mkdir seeds trees
  printf '[' > seeds/a.json
  printf 'notes' > trees/a.json
  run seeds trees
  expect_code 0
  expect_file trees/a.json 'notes'
  expect_file stderr "[!] a.json: syntax error
[!] trees/a.json is not a tree. It stays.
"
}

test_duplicate_names_follow_the_file_system() {
  # A file system that ignores case (macOS) gives A.json and a.json one tree
  # file. A file system with case (Linux) gives two.
  mkdir -p seeds/sub
  printf '[]' > seeds/A.json
  printf '[1]' > seeds/sub/a.json
  : > probe
  run seeds trees
  expect_code 0
  expect_tree trees/A.json '[]'
  if [ -e PROBE ]; then
    expect_file stderr "[!] sub/a.json: duplicate name
"
  else
    expect_file stderr ""
    expect_tree trees/a.json '[1]'
  fi
}

test_refuses_trees_in_the_seeds_folder() {
  mkdir seeds
  printf '[]' > seeds/a.json
  ln -s seeds link
  set -- seeds seeds/trees seeds/../seeds link link/trees "$dir/seeds/x/y"
  : > probe
  if [ -e PROBE ]; then
    # A file system that ignores case
    set -- "$@" SEEDS SEEDS/trees
  fi
  for trees in "$@"; do
    run seeds "$trees"
    if [ "$code" -ne 2 ]; then
      fail "TREES_DIR $trees: exit code $code, expected 2"
    fi
    expect_file stderr "[-] TREES_DIR must not be SEEDS_DIR or a folder in SEEDS_DIR
"
  done
  expect_file seeds/a.json '[]'
  ls seeds > list
  expect_file list "a.json
"
  # A sibling folder through ".." is not in SEEDS_DIR.
  run seeds seeds/../other
  expect_code 0
  expect_file stderr ""
  expect_tree other/a.json '[]'
}

test_prints_undecodable_file_names() {
  if [ "$(uname -s)" = Darwin ]; then
    echo "    skipped: macOS file names must be UTF-8"
    return
  fi
  mkdir seeds
  if ! printf '[' > "seeds/$(printf 'bad\377.json')" 2>/dev/null; then
    echo "    skipped: the file system needs UTF-8 file names"
    return
  fi
  printf '[1]' > "seeds/$(printf 'caf\303\251.json')"
  run seeds trees
  expect_code 0
  printf '[!] bad\\xff.json: syntax error\n' > expected_err
  if ! cmp -s stderr expected_err; then
    fail "the file names are not as expected:"
    od -c stderr | sed 's/^/      /'
  fi
  expect_tree "trees/$(printf 'caf\303\251.json')" '[1]'
}

test_seeds_dir_that_is_not_a_folder_exits_2() {
  printf '[]' > file
  run file trees
  expect_code 2
  expect_file stderr "[-] Not a folder: file
"
  run missing trees
  expect_code 2
  expect_file stderr "[-] Not a folder: missing
"
}

# The generator writes a space after each token. A variable with a sigil
# (@x, @@x, $g) must be one token, because Ruby rejects "@ x". The check reads
# the variableRef nodes of the trees of generated outputs. A string literal
# has no variableRef node, so the check sees only variables.
test_ruby_generated_variables() {
  if [ "$name" != ruby ]; then
    echo "    skipped: only for the Ruby grammar"
    return
  fi
  # The test runs in its own folder, so the path must not be relative (as
  # for the parser above)
  case ${BUILD_DIR:-} in
    "") header=$root/include/f1_c_fuzz.h ;;
    /*) header=$BUILD_DIR/f1/include/f1_c_fuzz.h ;;
    *) header=$root/$BUILD_DIR/f1/include/f1_c_fuzz.h ;;
  esac
  # The node type of a tree node is its number in the enum of the header
  node_id=$(awk '/^enum node_type/ { on = 1; n = -1; next }
    on && $1 ~ /^NODE_/ { n++ }
    on && $1 == "NODE_VARIABLEREF," { print n; exit }' "$header")
  if [ -z "$node_id" ]; then
    fail "no NODE_VARIABLEREF in $header"
    return
  fi
  generator=$(dirname "$parser")/grammar_generator-$name
  "$generator" 200 1000 seeds generated_trees 1 > generator_log 2>&1
  run seeds trees
  expect_code 0
  py -c 'import sys
from pathlib import Path
from grammar_mutator.grammar.tree_file import deserialize
def text(node):
    return node.val if not node.children else "".join(text(c) for c in node.children)
node_id = int(sys.argv[2])
split = 0
sigils = 0
for path in sorted(Path(sys.argv[1]).iterdir()):
    stack = [deserialize(path.read_bytes())]
    while stack:
        node = stack.pop()
        stack.extend(node.children)
        if node.id == node_id and text(node).startswith(("@", "$")):
            sigils += 1
            # Only the separator after the token is a space
            split += any(c.isspace() for c in text(node).rstrip())
print(f"split {split}, variables with a sigil {sigils > 0}")' trees "$node_id" > counts
  expect_file counts "split 0, variables with a sigil True
"
}

# A JavaScript private name (#x) and the optional member access (?.) are
# each one token. A space in them is a syntax error, as in the language.
test_javascript_private_names() {
  if [ "$name" != javascript ]; then
    echo "    skipped: only for the JavaScript grammar"
    return
  fi
  mkdir seeds
  printf 'class A { #x = 1; get() { return this.#x; } }\n' > seeds/field.js
  printf 'class A { #enum; #if() {} static #class; }\n' > seeds/reserved.js
  printf 'class A { #x; static has(o) { return #x in o; } }\n' > seeds/in.js
  printf 'class A { #x; static get(o) { return o?.#x; } }\n' > seeds/optional.js
  printf 'a?.b?.(1)?.[0]?.c.d;\n' > seeds/member.js
  printf 'class A { #x; m() { return this.#x / 2 / 1; } }\n' > seeds/division.js
  printf '#!/usr/bin/env node\nlet a = 1;\n' > seeds/hashbang.js
  printf 'class A { # x = 1; }\n' > seeds/split_name.js
  printf 'class A { #x; m() { return this.# x; } }\n' > seeds/split_use.js
  printf 'a ? . b;\n' > seeds/split_optional.js
  run seeds trees
  expect_code 0
  for f in field reserved in optional member division hashbang; do
    expect_tree "trees/$f.js" "$(cat "seeds/$f.js")
"
  done
  expect_file stderr "[!] split_name.js: syntax error
[!] split_optional.js: syntax error
[!] split_use.js: syntax error
"
}

# subtree_texts TREE: the text of each subtree of TREE, with no blanks at the
# start and at the end, one on each line
subtree_texts() {
  if [ ! -f "$1" ]; then
    fail "no tree file $1"
    return
  fi
  py -c 'import sys
from grammar_mutator.grammar.tree_file import deserialize
texts = {}
def walk(node):
    if not node.children:
        return node.val
    text = "".join(walk(child) for child in node.children)
    texts[text.strip()] = True
    return text
sys.setrecursionlimit(100000)
walk(deserialize(open(sys.argv[1], "rb").read()))
sys.stdout.write("".join(t + "\n" for t in texts))' "$1"
}

# expect_subtree TREE TEXT: a subtree of TREE has exactly TEXT
expect_subtree() {
  subtree_texts "$1" > "$dir/subtrees"
  if ! grep -qxF -- "$2" "$dir/subtrees"; then
    fail "$1 has no subtree \"$2\""
  fi
}

# expect_no_subtree TREE TEXT: no subtree of TREE has exactly TEXT
expect_no_subtree() {
  subtree_texts "$1" > "$dir/subtrees"
  if grep -qxF -- "$2" "$dir/subtrees"; then
    fail "$1 has the subtree \"$2\""
  fi
}

# The tree of "#x in obj" has the operator precedence of the language:
# PrivateIdentifier in ShiftExpression
test_javascript_private_in_tree() {
  if [ "$name" != javascript ]; then
    echo "    skipped: only for the JavaScript grammar"
    return
  fi
  mkdir seeds
  printf 'class A { #x; m(a, b) { return #x in a < b; } }\n' > seeds/relational.js
  printf 'class A { #x; m(a, b) { return #x in a << b; } }\n' > seeds/shift.js
  printf 'class A { #x; m(a, b) { return a?.#x in b; } }\n' > seeds/optional.js
  run seeds trees
  expect_code 0
  expect_file stderr ""
  # (#x in a) < b
  expect_subtree trees/relational.js '#x in a'
  expect_no_subtree trees/relational.js 'a < b'
  # #x in (a << b)
  expect_subtree trees/shift.js '#x in a << b'
  expect_subtree trees/shift.js 'a << b'
  # (a?.#x) in b
  expect_subtree trees/optional.js 'a?.#x'
  expect_no_subtree trees/optional.js '#x in b'
}

# The generator writes a private name and the optional member access with no
# space, and the parser gives a tree for such a test case again
test_javascript_generated_private_names() {
  if [ "$name" != javascript ]; then
    echo "    skipped: only for the JavaScript grammar"
    return
  fi
  generator=$(dirname "$parser")/grammar_generator-$name
  "$generator" 200 200 seeds generated_trees 1 > generator_log 2>&1
  run seeds trees
  expect_code 0
  # Each token of a tree is a leaf. A literal of a parser rule is a leaf with
  # no token node above it. A split private name has the literal "#", and a
  # split optional member access has the literals "?" and ".". The check
  # skips the token nodes: a template string has one token for each
  # character, for example "#".
  py -c 'import re, sys
from pathlib import Path
from grammar_mutator.grammar.tree_file import deserialize
TOKEN_NODE = 0xFFFFFFFF
split = 0
names = 0
optional = 0
for path in sorted(Path(sys.argv[1]).iterdir()):
    literals = []
    stack = [(deserialize(path.read_bytes()), 0)]
    while stack:
        node, parent_rule = stack.pop()
        if node.children:
            stack.extend((child, node.rule_id) for child in reversed(node.children))
        elif re.match(r"#[A-Za-z_$\\]", node.val):
            names += 1
        elif node.val.strip() and parent_rule != TOKEN_NODE:
            literals.append(node.val)
    for i, literal in enumerate(literals):
        if literal == "#" or (literal == "?" and literals[i + 1 : i + 2] == ["."]):
            split += 1
        elif literal == "?.":
            optional += 1
print(f"split {split}, private names {names > 0}, ?. {optional > 0}")' trees > counts
  expect_file counts "split 0, private names True, ?. True
"
}

all_tests="
test_is_a_program
test_writes_trees_and_reports_skips
test_space_gives_underscore
test_reads_subfolders
test_reports_parser_limit
test_jobs_give_the_same_output
test_bad_options_exit_2
test_read_error_exits_2
test_read_error_on_a_duplicate_name_exits_2
test_readdir_error_exits_2
test_write_error_exits_2
test_mkdir_error_exits_2
test_empty_folder_argument_exits_2
test_removes_the_old_tree_of_a_skipped_file
test_removes_an_old_format_one_tree
test_keeps_a_file_that_is_not_a_tree
test_duplicate_names_follow_the_file_system
test_refuses_trees_in_the_seeds_folder
test_prints_undecodable_file_names
test_seeds_dir_that_is_not_a_folder_exits_2
test_ruby_generated_variables
test_javascript_private_names
test_javascript_private_in_tree
test_javascript_generated_private_names
"
if [ $# -gt 0 ]; then
  all_tests=$*
fi

for t in $all_tests; do
  count=$((count + 1))
  dir=$work/$t
  mkdir "$dir"
  status=0
  (cd "$dir" && "$t") > "$work/log" 2>&1 || status=$?
  if [ "$status" -eq 0 ] && [ ! -e "$dir/.failed" ]; then
    echo "[ OK ] $t"
    cat "$work/log"
  else
    echo "[FAIL] $t"
    cat "$work/log"
    failed=$((failed + 1))
  fi
done

echo "$count tests, $failed failed"
[ "$failed" -eq 0 ]
