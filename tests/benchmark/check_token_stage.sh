#!/bin/sh
# Check the token stage in the run and outputs modes of the benchmark program.
# Usage: tests/benchmark/check_token_stage.sh <grammar name> <seed dir>
# The grammar must have token keys (a .g4 grammar). Run it from the repository
# root after a build. Set BUILD_DIR for CMake.
set -eu

if [ $# -ne 2 ]; then
  echo "Usage: $0 <grammar name> <seed dir>" >&2
  exit 2
fi
name=$1
seeds=$2

unset TOKEN_MUTATION_STEPS TOKEN_DICT TOKEN_DICT_PERCENT PARSE_TIME_BUDGET_MS

bench=${BUILD_DIR:-.}/src/benchmark/benchmark-$name
if [ ! -x "$bench" ]; then
  echo "[-] Cannot find $bench. Build the grammar first." >&2
  exit 2
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

fail() {
  echo "[-] $1" >&2
  exit 1
}

# The value of the field $2 in the outputs record of the file $1
outputs_field() {
  sed -n "s/^outputs .* $2=\\([0-9]*\\).*/\\1/p" "$1"
}

# Without token steps: no token record, no token folder, and no token count
"$bench" run -e 2 -n 5 -t 2 "$seeds" > "$work/run0.txt"
if grep -q ' stage=token ' "$work/run0.txt"; then
  fail "run: a token record without token steps"
fi
"$bench" outputs -n 5 -t 2 "$seeds" "$work/out0" > "$work/out0.txt"
[ ! -e "$work/out0/token" ] || fail "outputs: a token folder without token steps"
if grep '^outputs ' "$work/out0.txt" | grep -q ' token='; then
  fail "outputs: a token count without token steps"
fi
echo "[+] without token steps, the run and outputs modes have no token stage"

# With token steps: the token stage has its records, its folder, and its count
TOKEN_MUTATION_STEPS=5 "$bench" run -e 2 -n 5 -t 2 "$seeds" > "$work/run1.txt"
grep -Eq '^stage entry=[^ ]+ stage=token steps=[1-9]' "$work/run1.txt" ||
  fail "run: no token record"
TOKEN_MUTATION_STEPS=5 "$bench" outputs -n 5 -t 2 "$seeds" "$work/out1" > "$work/out1.txt"
grep -Eq '^outputs seeds=[0-9]+ trees=[0-9]+ rules=[0-9]+ random=[0-9]+ recursive=[0-9]+ splice=[0-9]+ token=[0-9]+ trim=[0-9]+ empty=[0-9]+ dropped=[0-9]+$' \
  "$work/out1.txt" || fail "outputs: bad outputs record: $(grep '^outputs ' "$work/out1.txt")"
token=$(outputs_field "$work/out1.txt" token)
[ "$token" -gt 0 ] || fail "outputs: no token output"
[ "$(ls "$work/out1/token" | wc -l)" -eq "$token" ] ||
  fail "outputs: the token count is not the number of token files"
tab=$(printf '\t')
[ "$(grep -c "^token$tab" "$work/out1/outputs.tsv")" -eq "$token" ] ||
  fail "outputs: the token count is not the number of token lines"
echo "[+] with token steps, the run and outputs modes show the token stage"
