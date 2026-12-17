#!/bin/bash
# Run the smoke campaign in the container. campaign/run-campaign.sh starts
# this script. /work is the Docker volume of the work data. The result folder
# on the host is mounted under its own name, so that the campaign report
# names a new README.md after it.
#
# Usage: in-container.sh [--seconds N] [--runs LIST] [--new-seed-sets]
#                        [--result DIR] [--env NAME=VALUE]...
#                        [--repeat N] [--only LIST] [--parallel MAP]
#                        [--resume] [--dry-run] [--ruby-seeds SET]
#                        [--ruby-grammar GRAMMAR] [--fuzzilli-import-mode MODE]
#                        [--fuzzilli-seed-sample N]
#                        [--fuzzilli-max-instructions N] [--harness H]
#                        [--afl-timeout MS] [--mixed-dict] [--mixed-no-det]
#                        [--afl-dict-no-det]
#                        [--seed-count N] [--seed-max-bytes N] [--token-dict]
#                        [--donor-snippets] [--upstream-seed-sets]
#                        [--v8-flags LIST]
#        in-container.sh --validity [--result DIR] [--ruby-seeds SET]
#                        [--ruby-grammar GRAMMAR] [--afl-timeout MS]
#                        [--env NAME=VALUE]... [--validity-targets LIST]
#                        [--seed-count N] [--seed-max-bytes N]
#        in-container.sh --replay CAMPAIGN [--result DIR] [--ruby-seeds SET]
#                        [--seed-count N] [--seed-max-bytes N]
#        in-container.sh --fetch-only
#        in-container.sh --triage RESULTS [--result DIR] [--dry-run]
#
# With --fetch-only, the script only downloads the JavaScript test suites
# into the volume, and stops. run-campaign.sh runs this step with the
# network, and the other steps with no network.
#
# With --validity, the script makes and checks the seeds as for a campaign,
# and then runs the validity check in place of the fuzzing runs.
#
# With --repeat N (N > 1), each selected run runs N times. Repeat i of a run
# has the name <run>-<i>, for example js-status-2, for its result folder.
# --only keeps only the named repeats (or runs) of the selection.
#
# With --resume, the script continues the campaign of the result folder
# after a stop. The work folder of the campaign is the work_folder line of
# versions.txt. A run that ended by itself has the finished mark and stays.
# A stopped AFL++ run continues from its output folder (afl-fuzz -i -) for
# the rest of its time, without a cut fastresume.bin (see
# drop_broken_fastresume). A run without fuzzer_stats starts again. A stopped
# Fuzzilli run continues from its storage folder (Fuzzilli --resume) for the
# rest of its time. A stopped Nautilus run starts a new session for the rest
# of its time. Its stopped session stays in workdir-<i>, with its corpus and
# its crash files, and the result counts all sessions. A Fuzzilli or
# Nautilus run without times.txt starts again.
#
# With --dry-run, the script prints the plan of each run and stops: the
# first lines of its run.txt, the target, the mutator library, the seeds, the
# mode, the working folder of the target, and the kind of the run. For an
# AFL++ run, it also prints the dictionary (if any) and the afl-fuzz command
# of the first start. With --resume, also the resume step of each run and
# the input and time of afl-fuzz. With --replay, it prints the replay plan
# of each run folder. The plan has the target, the exclude list, the
# exclude options, the command, and the time limit of one replay run. A dry
# run changes no file and needs no container.
#
# The tests set these variables, for a dry run and for a run outside the
# image:
# - GM_WORK_DIR: the work folder (default /work).
# - GM_PYTHON: the Python of the campaign tools (default: uv in the image).
# - GM_OPT: the folder of the mutator builds (default /opt).
# - GM_TOOLS: the folder of the campaign tools and the committed seed sets
#   (default /opt/campaign).
# - GM_AFL_TMP: the parent of the temporary folder of each run (default
#   /afl-tmp).
# - GM_FUNCTIONS_ONLY: with the value 1, a source of this file only defines
#   the functions and stops (default: not set).
# - GM_TRIAGE: the folder of the sanitizer builds of --triage (default
#   /opt/triage).
# run-campaign.sh sets the other GM_ variables: the facts of the host and of
# Docker, the mutator commit, and the image ID.
#
# With --replay, the script makes and checks the seeds as for a campaign.
# Then it replays the seed sets and the queues of the campaign result folder
# CAMPAIGN on the source coverage builds, and writes the coverage reports.
#
# With --triage, the script replays the AFL++ crash files of the campaign
# results below RESULTS (at any depth) on the sanitizer builds of the triage
# image (doc/triage.md): each engine on its campaign version and on its
# upstream build. It writes the report, the result of each build, and the
# smallest input of each report to the result folder. It needs no seeds and
# no work volume. With --dry-run, it prints the crash archives that it takes.
#
# Without --parallel, the runs go one after another, and AFL++ picks the CPU
# of each run. With --parallel, the runs go at the same time. MAP holds
# run@cpu pairs (with the names of the repeats), separated by commas, for
# example js-custom@1,js-mixed@4. run-campaign.sh makes MAP and checks it.
#
# SET is the Ruby seed set of the Ruby runs and of the validity check:
# mruby (the default) or generated.
#
# GRAMMAR is the grammar of the Ruby mutator of the Ruby runs and of the
# validity check: g4 (the default, the Ruby .g4 grammar in /opt/gm-ruby-g4)
# or json (grammars/ruby.json in /opt/gm-ruby). The image has no g4 build for
# a mutator commit without the .g4 grammar. Then the script uses json.
#
# H is the target of the mixed runs and of the AFL++ runs with a dictionary:
# shell (the default, the shell of the engine) or status (the status harness
# of the target). MS is the afl-fuzz -t of each AFL++ run and the time limit
# of the validity check (default: 1000). --mixed-dict gives each mixed run
# also the dictionary of the grammar (-x), and --mixed-no-det gives it -z.
# --afl-dict-no-det gives each AFL++ run with a dictionary -z.
# With --validity-targets, the validity check checks only the targets of
# LIST, separated by commas.
#
# With --seed-count N, the seed folder of each target holds only the first N
# seeds of its set, in the order of the SHA-256 of their content. The cut
# comes after the hash check of the full sets. Every later step that reads
# the seeds gets the subset.
#
# With --seed-max-bytes N, the subset holds only the seeds of at most N bytes.
# The limit applies before --seed-count. The result folder gets the file
# seeds-left-out.txt (the names of the seeds that the limit leaves out, one
# for each line, as TARGET/NAME, in the hash order) and the line
# seed_left_out of versions.txt (the number for each target).
#
# With --token-dict, the script makes a dictionary for each target of the
# runs: the names from the strings of the status harness of the target, and
# the standard literal texts of its language, if it has a file of them (see
# make_token_dict). Each mutator run gets the file as its setting TOKEN_DICT
# (not a Ruby run with --ruby-grammar json: its grammar has no token key).
# Each mixed run and each AFL++ run with a dictionary also gets the same
# texts as a second afl-fuzz dictionary (-x), after the dictionary of the
# grammar.
#
# With --donor-snippets, the script makes donor snippets for each target of
# the mutator runs: one small call for each builtin function that the status
# harness of the target finds by reflection (see make_donor_snippets). Each
# mutator run gets the folder as its setting DONOR_DIR.
set -eu

# The folder of the mutator builds of the image, and the folder of the
# campaign tools. A test sets GM_OPT and GM_TOOLS to its own folders.
OPT=${GM_OPT:-/opt}
TOOLS=${GM_TOOLS:-/opt/campaign}
# The parent of the temporary folder of each run (AFL_TMPDIR of AFL++,
# TMPDIR of Nautilus), a tmpfs of the container. A test sets GM_AFL_TMP to
# its own folder.
AFL_TMP=${GM_AFL_TMP:-/afl-tmp}

log() {
  echo "[*] $(date -u +%H:%M:%S) $*"
}

# Select the Ruby mutator build of the grammar $1 (g4 or json): set RUBY_GM
# and ruby_grammar. Both builds make libgrammarmutator-ruby.so. The image has
# no g4 build for a mutator commit without the Ruby .g4 grammar. Then use
# json. The generated Ruby seed set always comes from the ruby.json build.
select_ruby_mutator() {
  ruby_grammar=$1
  RUBY_GM=$OPT/gm-ruby
  if [ "$ruby_grammar" = g4 ]; then
    if [ -f "$OPT/gm-ruby-g4/libgrammarmutator-ruby.so" ]; then
      RUBY_GM=$OPT/gm-ruby-g4
    else
      log "the mutator commit has no Ruby .g4 grammar; the Ruby mutator uses grammars/ruby.json"
      ruby_grammar=json
    fi
  fi
}

# Print the benchmark program of the validity target $1 with the grammar
# name $2 and the mutator build $3 (default: the target name). Two targets of
# one language share a build. The Ruby build comes from select_ruby_mutator.
validity_bench() {
  local gm=$OPT/gm-${3:-$1}
  if [ "$1" = ruby ]; then
    gm=$RUBY_GM
  fi
  echo "$gm/src/benchmark/benchmark-$2"
}

# Run a command with the mutator settings of --env (the array envs). The
# validity check runs the benchmark program so.
with_settings() {
  env "${envs[@]}" "$@"
}

# Print the mutator settings of --env as env_<NAME> lines, as in
# versions.txt. The settings.txt of the validity check holds them.
settings_lines() {
  local pair
  for pair in "${envs[@]}"; do
    echo "env_${pair%%=*}: ${pair#*=}"
  done
}

# Import the FuzzIL programs of the seeds of the target $1 (js or qjs) into
# Fuzzilli: see the call below. The function reads the settings of the
# campaign at the time of the call.
fuzzilli_import() {
  local prefix=$1 seeds profile target dir jobs programs
  local -a import_jobs=() select=()
  case "$prefix" in
    js) seeds=$SEEDS/js profile=jerryscript target=$FUZZILLI_JERRY ;;
    qjs) seeds=$SEEDS/qjs profile=qjs target=$FUZZILLI_QJS ;;
  esac
  # A stop during an import leaves its folder, and Fuzzilli refuses a
  # storage folder that is not empty. So each import starts in an empty
  # folder.
  dir=$fuzzilli_imported/$prefix
  rm -rf "${dir:?}"
  mkdir -p "$dir"
  # A fixed sample of the seeds (--fuzzilli-seed-sample), and the size limit
  # of a seed program (--fuzzilli-max-instructions)
  if [ "$fuzzilli_seed_sample" -gt 0 ]; then
    select+=(--sample "$fuzzilli_seed_sample" --rng-seed "$FUZZILLI_SAMPLE_RNG_SEED")
  fi
  if [ "$fuzzilli_max_instructions" -gt 0 ]; then
    select+=(--max-instructions "$fuzzilli_max_instructions")
  fi
  "${PY[@]}" -m grammar_mutator.campaign.baselines select "$fuzzilli_seeds/fzil" "$seeds" \
    "$dir/programs" "${select[@]}" > "$dir/select.txt" \
    || die "$prefix: the selection of the FuzzIL programs failed"
  programs=$(find "$dir/programs" -name '*.fzil' | wc -l)
  [ "$programs" -gt 0 ] || die "$prefix: no seed of the target compiled to FuzzIL"
  jobs=$(nproc)
  if [ "$jobs" -gt 1 ]; then
    import_jobs=(--jobs="$jobs" --parallelImport)
  fi
  log "$prefix: import $programs FuzzIL programs into Fuzzilli ($fuzzilli_import_mode mode, $jobs jobs)"
  step "${PY[@]}" -m grammar_mutator.campaign.baselines run --seconds "$IMPORT_LIMIT" \
    --log "$dir/tool.log" --times "$dir/times.txt" --start-after "$FUZZILLI_IMPORTED" \
    --start-limit "$IMPORT_LIMIT" --grace "$KILL_AFTER" -- \
    stdbuf -oL "$FUZZILLI" --profile="$profile" --storagePath="$dir/storage" \
    --importCorpus="$dir/programs" --corpusImportMode="$fuzzilli_import_mode" \
    --shutdownAfterImport "${import_jobs[@]}" "$target" > "$dir/run.log" 2>&1 \
    || { tail -20 "$dir/tool.log"; die "$prefix: the Fuzzilli import failed"; }
  {
    grep -v '^seeds:' "$dir/select.txt"
    echo "compile_seconds: $(sed -n 's/^compile_seconds: //p' "$fuzzilli_seeds/compile.txt")"
    echo "seed_import_seconds: $(sed -n 's/^import_seconds: //p' "$dir/times.txt")"
    echo "seeds_imported: $(find "$dir/storage/corpus" -name '*.fzil' | wc -l)"
    echo "fuzzilli_import_mode: $fuzzilli_import_mode"
  } > "$dir/import.txt"
  log "$prefix: the import kept $(sed -n 's/^seeds_imported: //p' "$dir/import.txt") programs in $(sed -n 's/^seed_import_seconds: //p' "$dir/import.txt") s"
}

# Copy the JavaScript seeds, the QuickJS seeds, and the V8 seeds (if
# --upstream-seed-sets gives them) into the new folder $1. The committed
# QuickJS seeds are a part of the JavaScript seeds. But with --seed-count, the
# QuickJS subset can hold seeds that the JavaScript subset does not hold, and
# the sets of the upstream builds are not a part of the JavaScript set. The
# tree parse and the FuzzIL compile read this folder, so that each run gets the
# trees and programs of its seeds. A seed of two sets has the same content in
# both.
js_qjs_seeds() {
  rm -rf "${1:?}"
  mkdir -p "$1"
  cp -R "$SEEDS/qjs/." "$1/"
  if [ -d "$SEEDS/v8" ]; then
    cp -R "$SEEDS/v8/." "$1/"
  fi
  cp -R "$SEEDS/js/." "$1/"
}

# Copy the tree files of the seeds in the folder $1 from the tree folder $2
# into the new folder $3. Then print the number of files in $3. The tree
# folder can hold the trees of seeds that are not in $1 (see js_qjs_seeds).
# Return 1 if a copy fails. The caller runs the function in a command
# substitution, where set -e has no effect.
seed_trees() {
  local path
  local -a files=()
  mkdir -p "$3" || return 1
  for path in "$1"/*; do
    if [ -f "$2/${path##*/}" ]; then
      files+=("$2/${path##*/}")
    fi
  done
  if [ "${#files[@]}" -gt 0 ]; then
    printf '%s\0' "${files[@]}" | xargs -0 cp -t "$3" -- || return 1
  fi
  find "$3" -type f | wc -l
}

# Print the number of the next kept session of the Nautilus or Fuzzilli run
# in the folder $1: the first number with no file of a kept session.
session_number() {
  local n=1
  while [ -e "$1/tool-$n.log" ] || [ -e "$1/times-$n.txt" ] \
    || [ -e "$1/run-$n.log" ] || [ -e "$1/workdir-$n" ]; do
    n=$((n + 1))
  done
  echo "$n"
}

# Before a resume of the Nautilus or Fuzzilli ($2) run in the folder $1,
# keep the files of the stopped session i (session_number) as tool-i.log,
# times-i.txt, and run-i.log. Nautilus cannot continue a session. So its
# work folder (with the corpus and the crash files) stays as workdir-i, and
# a new session starts. Fuzzilli goes on in its storage folder (--resume). A
# stop during its resume import leaves storage/old_corpus, and Fuzzilli
# refuses that folder. So these programs go back to storage/corpus.
keep_session() {
  local out=$1 kind=$2 n name
  n=$(session_number "$out")
  for name in tool.log times.txt run.log; do
    if [ -e "$out/$name" ]; then
      mv "$out/$name" "$out/${name%.*}-$n.${name##*.}"
    fi
  done
  case "$kind" in
    nautilus)
      if [ -e "$out/workdir" ]; then
        mv "$out/workdir" "$out/workdir-$n"
      fi
      ;;
    fuzzilli)
      if [ -d "$out/storage/old_corpus" ]; then
        mkdir -p "$out/storage/corpus"
        find "$out/storage/old_corpus" -mindepth 1 -maxdepth 1 -type f \
          -exec mv -n -t "$out/storage/corpus" -- {} +
        rm -rf "$out/storage/old_corpus"
      fi
      ;;
  esac
}

# Before a resume of the AFL++ run in the folder $1, remove its
# fastresume.bin if the gzip stream is cut short. A stop of the machine (for
# example a spot VM) can end afl-fuzz while it writes the file, and AFL++
# then stops with "Short read from trace_mini". Without the file, AFL++
# calibrates the queue again.
drop_broken_fastresume() {
  local file=$1/default/fastresume.bin
  if [ -f "$file" ] && ! gzip -t "$file" 2> /dev/null; then
    rm -f "$file"
    echo "[*] $file is cut short: AFL++ calibrates the queue again"
  fi
}

# A test sources this file with GM_FUNCTIONS_ONLY=1 to get the functions
# above. Then the file stops here.
if [ "${GM_FUNCTIONS_ONLY:-}" = 1 ]; then
  return 0
fi

seconds=14400
runs=js-custom,js-mixed,ruby-custom,ruby-mixed
new_seed_sets=no
RESULT=/result
# The mutator settings of --env. run-campaign.sh checks them.
envs=()
parallel=
validity=no
repeat=1
dry_run=no
ruby_seeds=mruby
fetch_only=no
replay=
triage=
ruby_grammar=g4
# The settings of the seed import of the seeded Fuzzilli runs:
# - the corpus import mode of Fuzzilli;
# - the size of a fixed sample of the seeds (0: all seeds);
# - the largest seed program in FuzzIL instructions (0: no limit).
# run-campaign.sh gives the defaults.
fuzzilli_import_mode=default
fuzzilli_seed_sample=0
fuzzilli_max_instructions=0
only=
resume=no
# The afl-fuzz options of the runs. run-campaign.sh checks them.
harness=shell
# The engine build of the status runs: campaign, upstream, or upstream-san
# (the bug lane). run-campaign.sh checks it.
engine_build=campaign
# yes: the qjs runs and the v8 runs take the seed sets of the upstream builds
# (campaign/seeds/quickjs-upstream.txt and v8-upstream.txt)
upstream_seed_sets=no
# More V8 flags of the v8 runs, separated by commas (--v8-flags). The runs
# get them with spaces in GM_V8_FLAGS. run-campaign.sh checks them.
v8_flags=
afl_timeout=1000
mixed_dict=no
mixed_no_det=no
afl_dict_no_det=no
validity_targets=
# The size of the seed subset of each target (empty: all seeds).
# run-campaign.sh checks it.
seed_count=
# The size limit of a seed in bytes (empty: no limit). run-campaign.sh checks
# it.
seed_max_bytes=
# yes: the runs get the dictionary of their target (--token-dict)
token_dict=no
# yes: the mutator runs get the donor snippets of their target
# (--donor-snippets)
donor_snippets=no

die() {
  echo "in-container.sh: $*" >&2
  exit 1
}

while [ $# -gt 0 ]; do
  case "$1" in
    --seconds) seconds=$2; shift ;;
    --runs) runs=$2; shift ;;
    --new-seed-sets) new_seed_sets=yes ;;
    --result) RESULT=$2; shift ;;
    --env) envs+=("$2"); shift ;;
    --parallel) parallel=$2; shift ;;
    --repeat) repeat=$2; shift ;;
    --dry-run) dry_run=yes ;;
    --only) only=$2; shift ;;
    --resume) resume=yes ;;
    --validity) validity=yes ;;
    --ruby-seeds) ruby_seeds=$2; shift ;;
    --fetch-only) fetch_only=yes ;;
    --replay) replay=$2; shift ;;
    --triage) triage=$2; shift ;;
    --ruby-grammar) ruby_grammar=$2; shift ;;
    --fuzzilli-import-mode) fuzzilli_import_mode=$2; shift ;;
    --fuzzilli-seed-sample) fuzzilli_seed_sample=$2; shift ;;
    --fuzzilli-max-instructions) fuzzilli_max_instructions=$2; shift ;;
    --harness) harness=$2; shift ;;
    --engine-build) engine_build=$2; shift ;;
    --upstream-seed-sets) upstream_seed_sets=yes ;;
    --v8-flags) v8_flags=$2; shift ;;
    --afl-timeout) afl_timeout=$2; shift ;;
    --mixed-dict) mixed_dict=yes ;;
    --mixed-no-det) mixed_no_det=yes ;;
    --afl-dict-no-det) afl_dict_no_det=yes ;;
    --validity-targets) validity_targets=$2; shift ;;
    --seed-count) seed_count=$2; shift ;;
    --seed-max-bytes) seed_max_bytes=$2; shift ;;
    --token-dict) token_dict=yes ;;
    --donor-snippets) donor_snippets=yes ;;
    *) die "unknown option $1" ;;
  esac
  shift
done
case "$ruby_seeds" in
  mruby|generated) ;;
  *) die "unknown Ruby seed set $ruby_seeds" ;;
esac
case "$ruby_grammar" in
  g4|json) ;;
  *) die "unknown Ruby grammar $ruby_grammar" ;;
esac
case "$harness" in
  shell|status) ;;
  *) die "unknown harness $harness" ;;
esac
case "$engine_build" in
  campaign|upstream|upstream-san) ;;
  *) die "unknown engine build $engine_build" ;;
esac
if [ "$upstream_seed_sets" = yes ] && [ "$engine_build" = campaign ]; then
  die "--upstream-seed-sets needs --engine-build upstream or upstream-san"
fi
# The campaign sets TOKEN_DICT of each run itself
if [ "$token_dict" = yes ]; then
  for pair in "${envs[@]}"; do
    case "$pair" in
      TOKEN_DICT=*) die "--env TOKEN_DICT cannot go with --token-dict (the campaign sets TOKEN_DICT for each run)" ;;
    esac
  done
fi
# The campaign sets DONOR_DIR of each mutator run itself
if [ "$donor_snippets" = yes ]; then
  for pair in "${envs[@]}"; do
    case "$pair" in
      DONOR_DIR=*) die "--env DONOR_DIR cannot go with --donor-snippets (the campaign sets DONOR_DIR for each run)" ;;
    esac
  done
fi

# Run a module of the Python package of the campaign tools (the package
# grammar_mutator of the working tree, in $TOOLS/python). uv passes SIGINT
# and SIGTERM to Python.
PY=(uv run --project "$TOOLS/python" --frozen --no-default-groups --quiet python)
if [ -n "${GM_PYTHON:-}" ]; then
  PY=("$GM_PYTHON")
fi

# The targets of the validity check, one line each: the name, the grammar,
# and the mutator build. --validity-targets keeps only the named targets.
# An unknown name stops the check before any work.
validity_lines=()
if [ "$validity" = yes ]; then
  targets_only=()
  if [ -n "$validity_targets" ]; then
    targets_only=(--only "$validity_targets")
  fi
  lines=$("${PY[@]}" -m grammar_mutator.campaign.validity targets "${targets_only[@]}") \
    || die "--validity-targets: $validity_targets names a target that the validity check does not have"
  mapfile -t validity_lines <<< "$lines"
fi

JERRY=/opt/jerryscript-3.0.0/build/bin/jerry
# The sample harnesses that report the run status (js-status and
# ruby-status), from the campaign files of the working tree
JERRY_STATUS=$OPT/harness/jerry-status
MRUBY_STATUS=$OPT/harness/mruby-status
# QuickJS and its sample harness (qjs-status). qjs runs the -I file first.
# --script turns off its module detection, as in the harness.
QJS=/opt/quickjs-2788d71e/qjs
QJS_STATUS=$OPT/harness/qjs-status
MRUBY=/opt/mruby-4.0.0/bin/mruby
# The mruby source of the image. The Ruby seed recipe reads its tests and
# benchmarks.
MRUBY_SRC=/opt/mruby-4.0.0
# The source coverage builds (doc/coverage.md). The folder of each build
# holds its exclude list.
COVERAGE=/opt/coverage
# The other fuzzers and their target builds, in the image of
# campaign/baselines/Dockerfile (doc/baselines.md)
FUZZILLI=/opt/fuzzilli/FuzzilliCli
FUZZILTOOL=/opt/fuzzilli/FuzzILTool
FUZZILLI_JERRY=/opt/fuzzilli-targets/jerryscript-3.0.0/build/bin/jerry
FUZZILLI_QJS=/opt/fuzzilli-targets/quickjs-2788d71e/qjs
# d8 of Fuzzilli, from the V8 image of run-campaign.sh --v8-image
FUZZILLI_V8=/opt/fuzzilli-targets/v8/d8
NAUTILUS=/opt/nautilus/fuzzer
NAUTILUS_CONFIG=/opt/nautilus/config.ron
NAUTILUS_GRAMMARS=/opt/nautilus/grammars
NAUTILUS_TARGET=/opt/nautilus-targets/old-forkserver.sh
NAUTILUS_JERRY=/opt/nautilus-targets/jerryscript-3.0.0/build/bin/jerry
NAUTILUS_QJS=/opt/nautilus-targets/quickjs-2788d71e/qjs
NAUTILUS_MRUBY=/opt/nautilus-targets/mruby-4.0.0/bin/mruby
# The log lines of Fuzzilli at the end of a corpus import (--importCorpus)
# and at the end of an import of its storage folder (--resume)
FUZZILLI_IMPORTED="Existing corpus import took"
FUZZILLI_RESUMED="Corpus import after resume took"
WORK=${GM_WORK_DIR:-/work}
FETCH=$WORK/js-fetch
RUBY_FETCH=$WORK/ruby-fetch
SEEDS=$WORK/seeds
LOGS=$WORK/logs

# The runs in their fixed order
RUN_ORDER="js-custom js-mixed js-status ruby-custom ruby-mixed ruby-status qjs-custom qjs-mixed qjs-status v8-status
js-afl-dict js-nautilus js-fuzzilli js-fuzzilli-seeded ruby-afl-dict ruby-nautilus
qjs-afl-dict qjs-nautilus qjs-fuzzilli qjs-fuzzilli-seeded v8-fuzzilli"

# The time limit of the tree parse of the JavaScript seeds in seconds. A
# seed without a tree file is parsed by the mutator instead.
PARSE_LIMIT=3600

# The time limits of the seeded Fuzzilli runs in seconds:
# - the compile of the seeds to FuzzIL (once for each campaign);
# - the corpus import of the programs (once for each target);
# - the import of the imported corpus at the start of a run.
# The import times do not count as run time. The step check-cpus stops a
# campaign with too few CPUs for these limits (doc/baselines.md).
COMPILE_LIMIT=3600
IMPORT_LIMIT=86400
RESUME_LIMIT=3600
# The random seed of the sample of --fuzzilli-seed-sample
FUZZILLI_SAMPLE_RNG_SEED=1

# The time limit of a run is the planned time plus GUARD_SECONDS. timeout
# counts from the start of afl-fuzz, but -V counts from the end of the dry
# run. So the guard also holds the dry run (about 11 minutes for the
# JavaScript seeds on a Ryzen 5 3600X). At the time limit, the run gets
# SIGINT. KILL_AFTER seconds after SIGINT or a stop, it gets SIGKILL.
GUARD_SECONDS=3600
KILL_AFTER=60

# The mark in the work folder of a run that ended by itself, not by a stop
# (FINISHED_MARK of grammar_mutator.campaign.collect)
FINISHED_MARK=finished

# The mutator build of the Ruby runs and of the validity check
select_ruby_mutator "$ruby_grammar"

collect() {
  "${PY[@]}" -m grammar_mutator.campaign.collect "$@"
}

# Print the V8 flags (as --v8-flags gives them, with commas) of the campaigns
# below the folder $1 that have v8 runs: the v8_flags line of their
# versions.txt (none for a campaign without the line). Print nothing if
# there is no such campaign or none of them has flags. Stop if two of these
# campaigns have other flags.
triage_v8_flags() {
  local file value values=
  while IFS= read -r file; do
    grep -q -- '^command: .* --runs [^ ]*v8-' "$file" || continue
    value=$(sed -n 's/^v8_flags: //p' "$file" | head -n 1)
    value=${value:-none}
    case " $values " in
      *" $value "*) ;;
      *) values="$values${values:+ }$value" ;;
    esac
  done < <(find "$1" -name versions.txt | LC_ALL=C sort)
  case "$values" in
    *" "*) die "the v8 runs below $1 have other --v8-flags (${values// /, }); triage each campaign apart" ;;
    ''|none) echo "" ;;
    *) echo "$values" ;;
  esac
}

# The process of the long step that is active now
step_pid=
# The process, the output folder, and the afl-fuzz output of each active run
# (by the name of the repeat)
declare -A RUN_PID=() RUN_OUT=() RUN_LOG=()
# The names of the repeats of the selected runs, in their order, and the run
# and the repeat number of each name (set below)
instances=()
declare -A INSTANCE_RUN=() INSTANCE_REPEAT=()
report_failed=no

report() {
  # The report needs at least one run folder
  if ! compgen -G "$RESULT/*/run.txt" > /dev/null; then
    return 0
  fi
  if ! "${PY[@]}" -m grammar_mutator.campaign.report "$RESULT"; then
    echo "in-container.sh: the campaign report failed" >&2
    report_failed=yes
  fi
}

# The kind of a run or of a repeat (see instances): the mutator (custom,
# mixed, status), AFL++ with a dictionary (afl-dict), Nautilus, or Fuzzilli.
# A repeat <run>-<i> has the kind of its run (INSTANCE_RUN).
run_kind() {
  case "${INSTANCE_RUN[$1]:-$1}" in
    *-afl-dict) echo afl-dict ;;
    *-nautilus) echo nautilus ;;
    *-fuzzilli|*-fuzzilli-seeded) echo fuzzilli ;;
    *) echo mutator ;;
  esac
}

# Collect one run. Keep the end of the output of the fuzzer if the run
# failed. The seeds that timed out come from the output of the first afl-fuzz
# session.
finish_run() {
  local run=$1 out=$2 status=$3 kind
  kind=$(run_kind "$run")
  case "$kind" in
    nautilus|fuzzilli)
      "${PY[@]}" -m grammar_mutator.campaign.baselines collect "$kind" "$out" \
        "$RESULT/$run" --exit-code "$status"
      if [ "$status" -ne 0 ]; then
        tail -n 30 "$out/tool.log" > "$RESULT/$run/tool-end.txt" 2>/dev/null || true
      fi
      ;;
    *)
      collect run "$out/default" "$RESULT/$run" --exit-code "$status" \
        --log "$out/afl-fuzz.log"
      if [ "$status" -ne 0 ]; then
        tail -n 30 "${RUN_LOG[$run]:-$out/afl-fuzz.log}" > "$RESULT/$run/afl-fuzz-end.txt" 2>/dev/null || true
      fi
      ;;
  esac
}

# On Ctrl-C, "docker stop", or a hangup: stop the active step or the active
# runs. Each active run is collected. Then write the report. The runs that
# finished stay in the result folder.
on_stop() {
  trap '' INT TERM HUP
  echo "in-container.sh: stopped" >&2
  local run status
  if [ -n "$step_pid" ]; then
    kill -TERM "$step_pid" 2>/dev/null || true
    wait "$step_pid" || true
  fi
  # Signal all runs before the first wait. A run can need KILL_AFTER seconds
  # to stop, and "docker stop" waits only 120 s.
  for run in "${!RUN_PID[@]}"; do
    kill -INT "${RUN_PID[$run]}" 2>/dev/null || true
  done
  for run in "${instances[@]}"; do
    [ -n "${RUN_PID[$run]:-}" ] || continue
    status=0
    wait "${RUN_PID[$run]}" || status=$?
    finish_run "$run" "${RUN_OUT[$run]}" "$status"
  done
  report
  exit 130
}
trap on_stop INT TERM HUP

# Run a long step in the background and wait for it, so that a stop does not
# wait for the end of the step
step() {
  "$@" &
  step_pid=$!
  local status=0
  wait "$step_pid" || status=$?
  step_pid=
  return "$status"
}

# Print the first line of a file, or "unknown"
read_or_unknown() {
  local value=
  value=$(head -n 1 "$1" 2>/dev/null) || value=
  echo "${value:-unknown}"
}

# The sanitizer builds of --triage: <engine>-<version>/<harness>, and
# versions.txt (campaign/triage/Dockerfile)
TRIAGE=${GM_TRIAGE:-/opt/triage}
# The bug lane (--engine-build upstream or upstream-san): the status runs use
# the AFL++ builds of the status harnesses of the upstream engines, in the
# triage image: $TRIAGE/bug/<engine>-<build>/<harness>. The build with the
# sanitizers needs the options of afl-fuzz: a report stops the run with
# SIGABRT, and no symbols (afl-fuzz keeps the crash file).
# V8 has only the builds of the bug lane (doc/v8.md): no V8_STATUS for the
# engine build of the comparison
V8_STATUS=
if [ "$engine_build" != campaign ]; then
  V8_STATUS=$TRIAGE/bug/v8-$engine_build/v8-status
  JERRY_STATUS=$TRIAGE/bug/jerryscript-$engine_build/jerry-status
  MRUBY_STATUS=$TRIAGE/bug/mruby-$engine_build/mruby-status
  QJS_STATUS=$TRIAGE/bug/quickjs-$engine_build/qjs-status
fi
if [ "$engine_build" = upstream-san ]; then
  export ASAN_OPTIONS="abort_on_error=1:symbolize=0:detect_leaks=0:allocator_may_return_null=1:handle_abort=1:malloc_context_size=0"
  export UBSAN_OPTIONS="halt_on_error=1:abort_on_error=1:print_stacktrace=0:symbolize=0"
fi

# A stop of the triage ends the current step at once. It writes no
# README.md, so the result does not look finished. (on_stop is for the runs
# of a campaign.)
triage_stop() {
  trap '' INT TERM HUP
  echo "in-container.sh: stopped" >&2
  if [ -n "$step_pid" ]; then
    kill -TERM "$step_pid" 2>/dev/null || true
    wait "$step_pid" || true
  fi
  exit 130
}

# --triage: collect the AFL++ crash files below $triage (one copy of each
# content), run them on the campaign and upstream builds of their engine (and
# the JerryScript harness inputs also on the 32-bit upstream build),
# and write the report to $RESULT. The JavaScript builds run shims.js before
# the input, as the runs do. Each module command is a step, so that a stop
# does not wait for its end.
triage_main() {
  local work folder group engine shims version build
  local -a target
  trap triage_stop INT TERM HUP
  work=$(mktemp -d "${TMPDIR:-/tmp}/gm-triage.XXXXXX")
  mkdir -p "$RESULT"
  log "collect the AFL++ crash files below $triage"
  step "${PY[@]}" -m grammar_mutator.campaign.triage collect "$triage" "$work/inputs" \
    || die "the collection of the crash files failed"
  set -- "$work/inputs"/*/
  [ -d "$1" ] || { rm -rf "$work"; die "no AFL++ crash file below $triage"; }
  # A group is an engine (the inputs of the status harness) or <engine>-shell
  # (the inputs of the shell). The shells get the arguments of the runs.
  shims=$TOOLS/python/tools/grammar_mutator/seeds/shims.js
  # The v8 inputs run with the V8 flags of their campaign (--v8-flags)
  v8_run_flags=$(triage_v8_flags "$triage") || exit 1
  for folder in "$@"; do
    group=$(basename "$folder")
    case "$group" in
      jerryscript) engine=jerryscript; target=(jerry-status "$shims") ;;
      jerryscript-shell) engine=jerryscript; target=(jerry "$shims") ;;
      quickjs) engine=quickjs; target=(qjs-status "$shims") ;;
      quickjs-shell) engine=quickjs; target=(qjs --script -I "$shims") ;;
      v8) engine=v8; target=(v8-status "$shims") ;;
      mruby) engine=mruby; target=(mruby-status) ;;
      mruby-shell) engine=mruby; target=(mruby) ;;
      *) die "no sanitizer build for the group $group" ;;
    esac
    # V8 has only an upstream build (the ASan build of the bug lane). The
    # status harness of JerryScript also runs on the 32-bit upstream build
    # with the system allocator, where ASan sees each engine object.
    versions=(campaign upstream)
    if [ "$engine" = v8 ]; then
      versions=(upstream)
    elif [ "$group" = jerryscript ]; then
      versions=(campaign upstream upstream32)
    fi
    run_env=()
    if [ "$engine" = v8 ]; then
      run_env=(env GM_V8_FLAGS="${v8_run_flags//,/ }")
    fi
    for version in "${versions[@]}"; do
      build=$group-$version
      log "run the inputs of $group on $build"
      step ${run_env[@]+"${run_env[@]}"} "${PY[@]}" -m grammar_mutator.campaign.triage run "$folder" "$RESULT" --build "$build" \
        -- "$TRIAGE/$engine-$version/${target[0]}" "${target[@]:1}" @@ \
        || die "the run of the inputs on $build failed"
    done
  done
  step "${PY[@]}" -m grammar_mutator.campaign.triage report "$RESULT" \
    --sources "$work/inputs/sources.json" --inputs "$work/inputs" \
    || die "the triage report failed"
  {
    cat "$TRIAGE/versions.txt"
    echo "mutator_commit: ${GM_MUTATOR_COMMIT:-unknown}"
    echo "image_id: ${GM_IMAGE_ID:-unknown}"
    echo "tools_commit: ${GM_TOOLS_COMMIT:-unknown}"
    echo "working_tree: ${GM_WORKING_TREE:-unknown}"
    echo "v8_flags: ${v8_run_flags:-none}"
  } > "$RESULT/versions.txt"
  # README.md comes last: it marks a finished triage
  {
    echo "# Triage of the crash files"
    echo
    echo "The AFL++ crash files of the campaign results, on the sanitizer builds of"
    echo "the triage image (doc/triage.md). report.md gives the reports, and"
    echo "versions.txt the builds. inputs/ holds the smallest input of each report."
    if [ -n "$v8_run_flags" ]; then
      echo
      echo "The v8 inputs ran with the V8 flags of their campaign. Run one again with"
      echo "GM_V8_FLAGS='${v8_run_flags//,/ }' in the environment of the V8 harness."
    fi
  } > "$RESULT/README.md"
  rm -rf "$work"
  log "the triage report is in $RESULT/report.md"
}

if [ -n "$triage" ]; then
  if [ "$dry_run" = yes ]; then
    "${PY[@]}" -m grammar_mutator.campaign.triage collect "$triage" --dry-run
  else
    triage_main
  fi
  exit 0
fi

# The JavaScript seed recipe downloads the test suites only once for each
# volume. Later fetch steps find the download and need no network.
if [ "$fetch_only" = yes ]; then
  mkdir -p "$LOGS"
  log "download the JavaScript test suites"
  rm -rf "${FETCH:?}/seeds"
  step "${PY[@]}" -m grammar_mutator.seeds.javascript fetch "$FETCH" > "$LOGS/fetch.log" 2>&1 \
    || { tail -20 "$LOGS/fetch.log"; die "the seed download failed"; }
  exit 0
fi

# The selected runs in the run order
selected=()
for run in $RUN_ORDER; do
  case ",$runs," in
    *",$run,"*) selected+=("$run") ;;
  esac
done
# V8 has only the builds of the bug lane. Fuzzilli runs its own d8.
for run in "${selected[@]}"; do
  case "$run:$engine_build" in
    v8-fuzzilli:*) ;;
    v8-*:campaign) die "the run $run needs --engine-build upstream or upstream-san" ;;
  esac
done
# The bug lane (--engine-build upstream or upstream-san) has only the status
# harnesses of the upstream engines, so each run must run the status harness
if [ "$engine_build" != campaign ]; then
  [ "$harness" = status ] \
    || die "--engine-build $engine_build needs --harness status: the bug lane runs the status harness"
  for run in "${selected[@]}"; do
    case "${run#*-}" in
      status|mixed|afl-dict) ;;
      *) die "--engine-build $engine_build: the run $run does not run the status harness (only status, mixed, and afl-dict runs)" ;;
    esac
  done
fi
# The sets of the upstream builds are for the qjs and v8 runs
if [ "$upstream_seed_sets" = yes ]; then
  set_run=no
  for run in "${selected[@]}"; do
    case "$run" in
      qjs-*|v8-*) set_run=yes ;;
    esac
  done
  [ "$set_run" = yes ] || die "--upstream-seed-sets needs a qjs or v8 run"
fi
# The V8 flags need a run that uses them
if [ -n "$v8_flags" ]; then
  v8_run=no
  for run in "${selected[@]}"; do
    case "$run" in
      v8-status) v8_run=yes ;;
    esac
  done
  # Fuzzilli gives d8 its own flags, so only the v8-status runs take them
  [ "$v8_run" = yes ] || die "--v8-flags needs a v8-status run"
fi
# The repeats of the selected runs, in the run order: the run name, or
# <run>-1 to <run>-N with --repeat N. INSTANCE_RUN gives the run of a repeat.
case "$repeat" in
  ''|*[!0-9]*|0*) die "--repeat must be a whole number greater than 0" ;;
esac
for run in "${selected[@]}"; do
  if [ "$repeat" -eq 1 ]; then
    instances+=("$run")
    INSTANCE_RUN[$run]=$run
    INSTANCE_REPEAT[$run]=1
  else
    for ((i = 1; i <= repeat; i++)); do
      instances+=("$run-$i")
      INSTANCE_RUN[$run-$i]=$run
      INSTANCE_REPEAT[$run-$i]=$i
    done
  fi
done

# --only keeps the named repeats, in the run order. run-campaign.sh checks
# the names.
if [ -n "$only" ]; then
  kept=()
  for run in "${instances[@]}"; do
    case ",$only," in
      *",$run,"*) kept+=("$run") ;;
    esac
  done
  instances=("${kept[@]}")
fi

# The CPU of each run with --parallel
declare -A RUN_CPU=()
run_mode=sequential
if [ -n "$parallel" ]; then
  run_mode="parallel $parallel"
  IFS=, read -r -a pairs <<< "$parallel"
  for pair in "${pairs[@]}"; do
    RUN_CPU[${pair%@*}]=${pair#*@}
  done
  for run in "${instances[@]}"; do
    [ -n "${RUN_CPU[$run]:-}" ] || die "--parallel has no CPU for $run"
  done
fi

# The folder of the AFL++ output folders of this campaign
stamp=$(date -u +%Y%m%dT%H%M%SZ)
RUNS_DIR=$WORK/runs/$stamp

# The folder of the dictionary (--token-dict) of the target of the run $1,
# in the work folder of the campaign (see make_token_dict). It holds
# token-dict.json (the setting TOKEN_DICT), names.dict (the AFL++ dictionary),
# and make.txt (the counts of the texts).
token_dict_folder() {
  echo "$RUNS_DIR/token-dict/${1%%-*}"
}

# The token keys and the patterns of the names of a target ($1: js, qjs, or
# ruby), as the arguments --token of the token_dict tool in TOKEN_ARGS, its
# status harness in TOKEN_PROGRAM, and the grammar of its mutator in
# TOKEN_GRAMMAR. The pattern of a key matches the whole text of a name, and
# the keys are the token keys of the grammar of the target. The JavaScript
# runs have one key. The Ruby .g4 grammar has one key for the names of
# methods and variables and one for the names of constants. The terminals of
# the grammar of the mutator are no names. Only this grammar counts: the
# Ruby json grammar has the names of many methods as terminals, and the Ruby
# .g4 grammar must get them as names.
# TOKEN_TEXTS holds the files of standard literal texts of the language of
# the target (grammars/standard-texts in the repository, standard-texts in
# the campaign tools). JavaScript has one file. Ruby has none for now.
# TOKEN_PARSE_MAP is the parse map of the mutator build. The tool checks
# the keys of the texts against its token keys.
token_target() {
  TOKEN_TEXTS=()
  TOKEN_PARSE_MAP=
  case "$1" in
    js|qjs|v8)
      TOKEN_ARGS=(--token '<Identifier>=[A-Za-z_$][A-Za-z0-9_$]*')
      TOKEN_TEXTS=("$TOOLS/standard-texts/javascript.json")
      TOKEN_PARSE_MAP=$OPT/gm-js/grammars/g4_parse_map.json
      TOKEN_GRAMMAR=$OPT/gm-js/grammars/g4_grammar.json
      TOKEN_PROGRAM=$JERRY_STATUS
      if [ "$1" = qjs ]; then
        TOKEN_PROGRAM=$QJS_STATUS
      elif [ "$1" = v8 ]; then
        TOKEN_PROGRAM=$V8_STATUS
      fi
      ;;
    ruby)
      TOKEN_ARGS=(--token '<IDENTIFIER__type>=[a-z_][A-Za-z0-9_]*[?!]?'
                  --token '<CONSTANT__type>=[A-Z][A-Za-z0-9_]*')
      TOKEN_PROGRAM=$MRUBY_STATUS
      TOKEN_GRAMMAR=$RUBY_GM/grammars/g4_grammar.json
      if [ "$ruby_grammar" = json ]; then
        TOKEN_GRAMMAR=$RUBY_GM/grammars/ruby.json
      fi
      ;;
  esac
}

# Make the dictionary of the target of the run $1 (once for each campaign: a
# resume keeps it). The names are the strings of the status harness of the
# target, because it holds the engine. The standard texts (TOKEN_TEXTS) come
# after them. The files do not depend on a seed, on coverage, or on a result
# of a run. make.txt has these lines:
# - KEY=N for each key;
# - names=N, the number of texts of names.dict;
# - left_out=N, only if names.dict leaves out texts of more than 128 bytes.
make_token_dict() {
  local folder file what
  local -a texts=()
  folder=$(token_dict_folder "$1")
  [ ! -f "$folder/make.txt" ] || return 0
  token_target "${1%%-*}"
  what="the strings of $TOKEN_PROGRAM"
  for file in ${TOKEN_TEXTS[@]+"${TOKEN_TEXTS[@]}"}; do
    if [ ${#texts[@]} -eq 0 ]; then
      texts=(--parse-map "$TOKEN_PARSE_MAP")
    fi
    texts+=(--texts "$file")
    what="$what and the texts of $file"
  done
  mkdir -p "$folder"
  log "${1%%-*}: make the dictionary from $what"
  "${PY[@]}" -m grammar_mutator.grammar.token_dict strings "$TOKEN_PROGRAM" "${TOKEN_ARGS[@]}" \
    --grammar "$TOKEN_GRAMMAR" ${texts[@]+"${texts[@]}"} \
    --out "$folder/token-dict.json" --afl-dict "$folder/names.dict" \
    > "$folder/make.tmp" 2>&1 \
    || { cat "$folder/make.tmp"; die "${1%%-*}: the dictionary of the target failed"; }
  mv "$folder/make.tmp" "$folder/make.txt"
}

# The folder of the donor snippets (--donor-snippets) of the target of the
# run $1, in the work folder of the campaign (see make_donor_snippets). It
# holds snippets/ (the setting DONOR_DIR), summary.json, and make.txt (the
# counts).
donor_folder() {
  echo "$RUNS_DIR/donor-snippets/${1%%-*}"
}

# Make the donor snippets of the target of the run $1 (once for each
# campaign: a resume keeps them). The tool runs its reflection script in the
# status harness of the target, with the arguments of a fuzzing run of the
# harness (RUN_STATUS_TARGET of plan_run). stdbuf makes the harness write
# each line at once, so that the tool sees the probe that stopped it. The
# snippets do not depend on a seed, on coverage, or on a result of a run.
# The result folder gets the snippets as one archive and the summary, and
# versions.txt gets the number of snippets (once, also after a stop between
# make.txt and the line). No snippet stops the campaign: the tool did not
# work for this target.
make_donor_snippets() {
  local folder target language cmd count arg
  folder=$(donor_folder "$1")
  target=${1%%-*}
  if [ -f "$folder/make.txt" ]; then
    record_donor_snippets "$target" "$folder"
    return 0
  fi
  plan_run "$1"
  language=javascript
  if [ "$target" = ruby ]; then
    language=ruby
  fi
  cmd="stdbuf -oL"
  # The V8 flags of the runs (--v8-flags) can add builtins
  if [ -n "$RUN_V8_FLAGS" ]; then
    cmd="env $(printf '%q' "GM_V8_FLAGS=$RUN_V8_FLAGS") $cmd"
  fi
  for arg in "${RUN_STATUS_TARGET[@]}"; do
    if [ "$arg" = @@ ]; then
      arg="{script}"
    fi
    cmd="$cmd $(printf '%q' "$arg")"
  done
  rm -rf "${folder:?}"
  mkdir -p "$folder"
  log "$target: make the donor snippets by reflection in ${RUN_STATUS_TARGET[0]}"
  step "${PY[@]}" -m grammar_mutator.donors.reflect "$language" "$folder/snippets" --cmd "$cmd" \
    > "$folder/make.tmp" 2>&1 \
    || { cat "$folder/make.tmp"; die "$target: the donor snippets failed"; }
  # DONOR_DIR reads each file of its folder, so the summary goes next to it
  mv "$folder/snippets/summary.json" "$folder/summary.json"
  count=$(sed -n 's/^snippets=//p' "$folder/make.tmp")
  if [ "${count:-0}" = 0 ]; then
    cat "$folder/make.tmp"
    die "$target: the donor snippets tool made no snippet (see $folder)"
  fi
  tar -czf "$RESULT/.donor-snippets-$target.tar.gz.partial" -C "$folder" snippets
  mv "$RESULT/.donor-snippets-$target.tar.gz.partial" "$RESULT/donor-snippets-$target.tar.gz"
  cp "$folder/summary.json" "$RESULT/donor-snippets-$target.json"
  mv "$folder/make.tmp" "$folder/make.txt"
  record_donor_snippets "$target" "$folder"
  log "$target: $count donor snippets"
}

# Write the line donor_snippets_<target> ($1) of versions.txt from make.txt
# of the folder $2, if versions.txt does not have it
record_donor_snippets() {
  grep -q "^donor_snippets_$1: " "$RESULT/versions.txt" 2>/dev/null \
    || echo "donor_snippets_$1: $(sed -n 's/^snippets=//p' "$2/make.txt")" >> "$RESULT/versions.txt"
}

# Set the plan of one run. RUN is the name of a repeat (see instances). The
# function sets RUN_BASE (the run), RUN_KIND (see run_kind), RUN_SEEDS (or
# "none"), RUN_LIBRARY, and RUN_TARGET (the command of the target). It also
# sets RUN_MODE (the AFL++ settings of the mode), RUN_DIR (the output
# folder), and RUN_WORK (the working folder of the target). RUN_CORPUS is
# the corpus that a replay runs, in the volume. For the other fuzzers, it
# sets RUN_DICT (the grammars of the dictionary), RUN_PROFILE and
# RUN_FUZZILLI_TARGET (Fuzzilli), and RUN_GRAMMAR (Nautilus). The target of a
# Nautilus run is the build of the same engine with the classic AFL
# instrumentation. A status run, and with --harness status also a mixed run
# and an AFL++ run with a dictionary, runs the status harness of the
# target. RUN_AFL_DICT is yes if afl-fuzz gets the dictionary of the
# grammar, and RUN_AFL_ARGS holds the other afl-fuzz options of the run (see
# afl_command). Some seeds and outputs write files to the current folder
# (see doc/ruby-seeds.md), so each run has its own working folder.
# RUN_STATUS_TARGET is the command of the status harness of the target, and
# RUN_DONOR_DIR is the folder of the donor snippets of a mutator run with
# --donor-snippets (or empty).
plan_run() {
  local -a status_target=()
  RUN_BASE=${INSTANCE_RUN[$1]}
  RUN_KIND=$(run_kind "$1")
  RUN_DIR=$RUNS_DIR/$1
  RUN_WORK=$RUN_DIR/work
  RUN_MODE=()
  RUN_PROFILE=
  RUN_FUZZILLI_TARGET=
  RUN_AFL_DICT=no
  RUN_AFL_ARGS=()
  RUN_TOKEN_DICT=
  RUN_V8_FLAGS=
  RUN_NAMES_DICT=
  RUN_DONOR_DIR=
  case "$RUN_BASE" in
    js-*)
      RUN_SEEDS=$SEEDS/js
      RUN_LIBRARY=/opt/gm-js/libgrammarmutator-javascript.so
      RUN_TARGET=("$JERRY" "$SEEDS/shims.js" @@)
      status_target=("$JERRY_STATUS" "$SEEDS/shims.js" @@)
      if [ "$RUN_KIND" = nautilus ]; then
        RUN_TARGET=("$NAUTILUS_JERRY" "$SEEDS/shims.js" @@)
      fi
      RUN_DICT=("$OPT/gm-js/grammars/g4_grammar.json")
      RUN_PROFILE=jerryscript
      RUN_FUZZILLI_TARGET=$FUZZILLI_JERRY
      RUN_GRAMMAR=$NAUTILUS_GRAMMARS/javascript_new.py
      ;;
    ruby-*)
      RUN_SEEDS=$SEEDS/ruby
      RUN_LIBRARY=$RUBY_GM/libgrammarmutator-ruby.so
      RUN_TARGET=("$MRUBY" @@)
      status_target=("$MRUBY_STATUS" @@)
      if [ "$RUN_KIND" = nautilus ]; then
        RUN_TARGET=("$NAUTILUS_MRUBY" @@)
      fi
      # The dictionary of a target is fixed: it does not follow
      # --ruby-grammar. For Ruby, it is the union of ruby.json and of the
      # Ruby .g4 grammar. A mutator commit without the .g4 grammar has no
      # .g4 build, so ruby.json alone gives the dictionary.
      RUN_DICT=("$OPT/gm-ruby/grammars/ruby.json")
      if [ -f "$OPT/gm-ruby-g4/grammars/g4_grammar.json" ]; then
        RUN_DICT+=("$OPT/gm-ruby-g4/grammars/g4_grammar.json")
      fi
      RUN_GRAMMAR=$NAUTILUS_GRAMMARS/ruby_custom.py
      ;;
    v8-*)
      # V8 takes the mutator and the dictionary of JerryScript, and its own
      # seed set (--upstream-seed-sets) or the JavaScript seeds
      RUN_SEEDS=$SEEDS/js
      if [ "$upstream_seed_sets" = yes ]; then
        RUN_SEEDS=$SEEDS/v8
      fi
      if [ "$RUN_KIND" != fuzzilli ]; then
        RUN_V8_FLAGS=${v8_flags//,/ }
      fi
      RUN_LIBRARY=/opt/gm-js/libgrammarmutator-javascript.so
      RUN_TARGET=("$V8_STATUS" "$SEEDS/shims.js" @@)
      status_target=("$V8_STATUS" "$SEEDS/shims.js" @@)
      RUN_DICT=("$OPT/gm-js/grammars/g4_grammar.json")
      RUN_PROFILE=v8
      RUN_FUZZILLI_TARGET=$FUZZILLI_V8
      ;;
    qjs-*)
      RUN_SEEDS=$SEEDS/qjs
      RUN_LIBRARY=/opt/gm-js/libgrammarmutator-javascript.so
      RUN_TARGET=("$QJS" --script -I "$SEEDS/shims.js" @@)
      status_target=("$QJS_STATUS" "$SEEDS/shims.js" @@)
      if [ "$RUN_KIND" = nautilus ]; then
        RUN_TARGET=("$NAUTILUS_QJS" --script -I "$SEEDS/shims.js" @@)
      fi
      RUN_DICT=("$OPT/gm-js/grammars/g4_grammar.json")
      RUN_PROFILE=qjs
      RUN_FUZZILLI_TARGET=$FUZZILLI_QJS
      RUN_GRAMMAR=$NAUTILUS_GRAMMARS/javascript_new.py
      ;;
  esac
  # The status runs are custom-only runs with a harness
  case "${RUN_BASE#*-}" in
    custom|status) RUN_MODE=(AFL_CUSTOM_MUTATOR_ONLY=1) ;;
  esac
  RUN_STATUS_TARGET=("${status_target[@]}")
  case "$harness:${RUN_BASE#*-}" in
    *:status|status:mixed|status:afl-dict) RUN_TARGET=("${status_target[@]}") ;;
  esac
  # The afl-fuzz options of the dictionary runs and of the mixed runs
  case "${RUN_BASE#*-}" in
    afl-dict)
      RUN_AFL_DICT=yes
      if [ "$afl_dict_no_det" = yes ]; then
        RUN_AFL_ARGS=(-z)
      fi
      ;;
    mixed)
      if [ "$mixed_dict" = yes ]; then
        RUN_AFL_DICT=yes
      fi
      if [ "$mixed_no_det" = yes ]; then
        RUN_AFL_ARGS=(-z)
      fi
      ;;
  esac
  # The dictionary of the target (--token-dict, see
  # make_token_dict). A mutator run gets it as TOKEN_DICT, if its grammar has
  # the token keys (not the Ruby json grammar). A mixed run and an AFL++ run
  # with a dictionary get its AFL++ dictionary.
  if [ "$token_dict" = yes ]; then
    case "$RUN_KIND" in
      mutator) [ "$ruby_grammar:${RUN_BASE%%-*}" = json:ruby ] || RUN_TOKEN_DICT=$(token_dict_folder "$RUN_BASE")/token-dict.json ;;
    esac
    case "${RUN_BASE#*-}" in
      mixed|afl-dict) RUN_NAMES_DICT=$(token_dict_folder "$RUN_BASE")/names.dict ;;
    esac
  fi
  # The donor snippets of the target (--donor-snippets, see
  # make_donor_snippets): each mutator run gets them as DONOR_DIR
  if [ "$donor_snippets" = yes ] && [ "$RUN_KIND" = mutator ]; then
    RUN_DONOR_DIR=$(donor_folder "$RUN_BASE")/snippets
  fi
  # Nautilus and the seedless Fuzzilli runs take no seeds
  case "$RUN_KIND" in
    mutator|afl-dict) RUN_CORPUS=${RUN_DIR#"$WORK"/}/default/queue ;;
    nautilus)
      RUN_SEEDS=none
      RUN_CORPUS=${RUN_DIR#"$WORK"/}/workdir/outputs/queue
      ;;
    fuzzilli)
      case "$RUN_BASE" in
        *-fuzzilli) RUN_SEEDS=none ;;
      esac
      RUN_CORPUS=${RUN_DIR#"$WORK"/}/corpus
      # Fuzzilli runs its own build of the engine
      RUN_TARGET=("$RUN_FUZZILLI_TARGET")
      ;;
  esac
}

# Set AFL_CMD to the afl-fuzz command of the run of plan_run. CPU ($1) is a
# CPU number, or "any" to let AFL++ pick the CPU. INPUT ($2) is the seed
# folder, or - to continue the run. TIME ($3) is the run time in seconds.
# The dictionary of the grammar is the file grammar.dict of the output
# folder. The dictionary of the target (names.dict) comes after it.
afl_command() {
  AFL_CMD=(afl-fuzz)
  if [ "$1" != any ]; then
    AFL_CMD+=(-b "$1")
  fi
  AFL_CMD+=(-i "$2" -o "$RUN_DIR" -V "$3" -t "$afl_timeout")
  if [ "$RUN_AFL_DICT" = yes ]; then
    AFL_CMD+=(-x "$RUN_DIR/grammar.dict")
  fi
  if [ -n "$RUN_NAMES_DICT" ]; then
    AFL_CMD+=(-x "$RUN_NAMES_DICT")
  fi
  AFL_CMD+=("${RUN_AFL_ARGS[@]}" -- "${RUN_TARGET[@]}")
}

# Set the replay plan of the run folder RUN. REPLAY_TARGET is the seed set in
# $SEEDS, and REPLAY_LIST is the exclude list. REPLAY_CMD is the command line
# of the coverage build. REPLAY_OPTIONS holds the exclude options of the
# replay. Each target uses the coverage build of its status harness, with
# the command line of the status run. Its list holds the proved exclusions
# that the image build makes, and its replay is strict. Return 1 for a run
# with no coverage build.
replay_plan() {
  case "$1" in
    js-*)
      REPLAY_TARGET=js
      REPLAY_LIST=$COVERAGE/jerryscript/exclude.txt
      REPLAY_CMD=("$COVERAGE/jerryscript/jerry-status" "$SEEDS/shims.js" @@)
      ;;
    ruby-*)
      REPLAY_TARGET=ruby
      REPLAY_LIST=$COVERAGE/mruby/exclude.txt
      REPLAY_CMD=("$COVERAGE/mruby/mruby-status" @@)
      ;;
    qjs-*)
      REPLAY_TARGET=qjs
      REPLAY_LIST=$COVERAGE/quickjs/exclude.txt
      REPLAY_CMD=("$COVERAGE/quickjs/qjs-status" "$SEEDS/shims.js" @@)
      ;;
    *) return 1 ;;
  esac
  REPLAY_OPTIONS=(--exclude "$REPLAY_LIST" --exclude-strict)
}

# The run folders of the campaign result $replay that have a queue archive
# with a queue, in REPLAY_RUNS. A run folder without the archive, or with an
# archive that holds no queue (an empty corpus), gets a log line.
replay_runs() {
  local folder run
  REPLAY_RUNS=()
  for folder in "$replay"/*/; do
    run=$(basename "$folder")
    if [ -f "$folder/queue.tar.gz" ]; then
      if tar -tzf "$folder/queue.tar.gz" 2>/dev/null | grep -q '^queue/.'; then
        REPLAY_RUNS+=("$run")
      else
        log "$run: the queue archive holds no queue; skip it"
      fi
    elif [ -f "$folder/run.txt" ]; then
      log "$run: no queue.tar.gz (the run failed, or it is older than the queue archive); skip it"
    fi
  done
  [ "${#REPLAY_RUNS[@]}" -gt 0 ] || die "no run folder in $replay has a queue to replay"
}

# Print the first lines of the run.txt of one run: RUN is the name of a
# repeat, CPU its CPU (or "any"), SEEDS and TREES the counts, and CORPUS the
# corpus that a replay runs
run_header() {
  local run=$1 cpu=$2 seed_count=$3 trees=$4 corpus=$5
  echo "run: $run"
  echo "start_utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "planned_seconds: $seconds"
  echo "seeds: $seed_count"
  echo "seed_trees: $trees"
  echo "run_mode: $run_mode"
  echo "cpu: $cpu"
  echo "mutator_commit: ${GM_MUTATOR_COMMIT:-unknown}"
  echo "image_id: ${GM_IMAGE_ID:-unknown}"
  echo "corpus_path: $corpus"
  if [ "$repeat" -gt 1 ]; then
    echo "repeat: ${INSTANCE_REPEAT[$run]}"
    echo "repeats: $repeat"
  fi
}

# Set REPLAY_TIMEOUT_MS, the time limit of one run of the coverage replay in
# ms. A queue entry ran in less than the afl-fuzz -t of the campaign (the
# afl_timeout_ms line of its versions.txt; 1000 for an older campaign). A
# coverage build can be slower. So the limit is 5 times that time, but not
# less than 5000 ms.
replay_timeout() {
  local ms
  ms=$(sed -n 's/^afl_timeout_ms: //p' "$replay/versions.txt" | head -n 1)
  ms=${ms:-1000}
  case "$ms" in
    ''|*[!0-9]*|0*) die "the afl_timeout_ms line of $replay/versions.txt is not a whole number ($ms)" ;;
  esac
  [ "${#ms}" -le 5 ] || die "the afl_timeout_ms line of $replay/versions.txt is too large ($ms)"
  REPLAY_TIMEOUT_MS=$((ms * 5))
  if [ "$REPLAY_TIMEOUT_MS" -lt 5000 ]; then
    REPLAY_TIMEOUT_MS=5000
  fi
}

if [ "$dry_run" = yes ] && [ -n "$replay" ]; then
  replay_runs
  replay_timeout
  for run in "${REPLAY_RUNS[@]}"; do
    echo "== $run"
    if replay_plan "$run"; then
      echo "target: $REPLAY_TARGET"
      echo "exclude: $REPLAY_LIST"
      echo "options: ${REPLAY_OPTIONS[*]}"
      echo "command: ${REPLAY_CMD[*]}"
      echo "timeout_ms: $REPLAY_TIMEOUT_MS"
    else
      echo "target: none"
    fi
  done
  exit 0
fi
# A bad afl_timeout_ms line stops the replay before the long steps
if [ -n "$replay" ]; then
  replay_timeout
fi

# With --resume: set RUNS_DIR to the work folder of the stopped campaign
# (the work_folder line of versions.txt)
resume_folder() {
  work_folder=$(sed -n 's/^work_folder: //p' "$RESULT/versions.txt" 2>/dev/null | tail -n 1)
  [ -n "$work_folder" ] || die "--resume: versions.txt has no work_folder line"
  RUNS_DIR=$WORK/$work_folder
  # The first start makes this folder before its first run. Without it
  # (for example in another volume), each run would start again and lose
  # its result.
  [ -d "$RUNS_DIR" ] ||
    die "--resume: the volume has no work folder $work_folder; give the --volume of the stopped campaign"
}

# With --resume: set the step of one run. RESUME_STEP is "finished" (the run
# ended by itself), "fresh" (it starts again), or "resume" (it continues);
# RESUME_ARGS holds the time left and the number of the resume. Only a run
# that is not a dry run changes its run.txt.
resume_step() {
  local run=$1 line
  local -a words dry=()
  if [ "$dry_run" = yes ]; then
    dry=(--dry-run)
  fi
  line=$(collect resume "$RUNS_DIR/$run" "$RESULT/$run" "$seconds" "${dry[@]}") \
    || die "$run: the resume step failed"
  read -r -a words <<< "$line"
  RESUME_STEP=${words[0]:-}
  RESUME_ARGS=("${words[@]:1}")
  case "$RESUME_STEP" in
    finished|fresh) RESUME_ARGS=() ;;
    resume) ;;
    *) die "$run: unknown resume step $line" ;;
  esac
}

# The checks before any work, for the runs of this start (the repeats of
# --only, $2 and on): the harness of a status run, the image of the other
# fuzzers for a Nautilus or Fuzzilli run, and the CPUs of a seeded Fuzzilli
# run. Its seed compile and seed import need a number of CPUs to end in
# their time limits. With $1 = print, print the checks (for the dry run).
# With $1 = run, do them.
start_checks() {
  local mode=$1 run base program need image=no cpus=no checked=" "
  shift
  for run in "$@"; do
    # The runs of the status harness (see plan_run). Each harness is
    # checked once.
    base=${INSTANCE_RUN[$run]:-$run}
    program=
    # The strings of the status harness make the dictionary of the target
    need=no
    case "$harness:${base#*-}" in
      *:status|status:mixed|status:afl-dict) need=yes ;;
    esac
    # A run that uses the dictionary of its target (see plan_run)
    if [ "$token_dict" = yes ]; then
      plan_run "$run"
      if [ -n "$RUN_TOKEN_DICT$RUN_NAMES_DICT" ]; then
        need=yes
      fi
    fi
    # A mutator run with the donor snippets: the reflection runs in the
    # status harness
    if [ "$donor_snippets" = yes ] && [ "$(run_kind "$run")" = mutator ]; then
      need=yes
    fi
    if [ "$need" = yes ]; then
      case "${base%%-*}" in
        js) program=$JERRY_STATUS ;;
        ruby) program=$MRUBY_STATUS ;;
        qjs) program=$QJS_STATUS ;;
        v8) program=$V8_STATUS ;;
      esac
    fi
    case "$checked" in
      *" $program "*) program= ;;
    esac
    if [ -z "$program" ]; then
      :
    elif [ "$mode" = print ]; then
      echo "check: harness $program"
    elif [ ! -x "$program" ]; then
      die "$run needs the harness $program (campaign/harness/${program##*/}.c)"
    fi
    if [ -n "$program" ]; then
      checked="$checked$program "
    fi
    case "$(run_kind "$run")" in
      nautilus|fuzzilli) image=yes ;;
    esac
    # d8 of Fuzzilli comes from the V8 image (run-campaign.sh --v8-image)
    if [ "$base" = v8-fuzzilli ]; then
      case "$checked" in
        *" $FUZZILLI_V8 "*) ;;
        *)
          if [ "$mode" = print ]; then
            echo "check: d8 of Fuzzilli $FUZZILLI_V8"
          elif [ ! -x "$FUZZILLI_V8" ]; then
            die "$run needs d8 of Fuzzilli $FUZZILLI_V8: give run-campaign.sh a --v8-image with the build d8-fuzzilli (campaign/v8/build.sh)"
          fi
          checked="$checked$FUZZILLI_V8 "
          ;;
      esac
    fi
    case "${INSTANCE_RUN[$run]:-$run}" in
      *-fuzzilli-seeded) cpus=yes ;;
    esac
  done
  if [ "$image" = yes ]; then
    if [ "$mode" = print ]; then
      echo "check: the image of the other fuzzers"
    elif [ ! -x "$NAUTILUS" ] || [ ! -x "$FUZZILLI" ]; then
      die "the Nautilus and Fuzzilli runs need the image of campaign/baselines/Dockerfile"
    fi
  fi
  if [ "$cpus" = yes ]; then
    if [ "$mode" = print ]; then
      echo "check: the CPUs of the seed import"
    else
      "${PY[@]}" -m grammar_mutator.campaign.baselines check-cpus \
        --import-mode "$fuzzilli_import_mode" --sample "$fuzzilli_seed_sample" || exit 1
    fi
  fi
  # V8 prints an error for an unknown flag or a bad value of GM_V8_FLAGS and
  # ignores it (and the flags after it), so the runs would not get the flags
  if [ -n "$v8_flags" ]; then
    if [ "$mode" = print ]; then
      echo "check: v8 flags ${v8_flags//,/ }"
    else
      check_v8_flags
    fi
  fi
}

# Stop if the V8 harness does not take the flags of --v8-flags: it runs an
# empty file with them, and V8 writes a line that starts with "Error: "
check_v8_flags() {
  local out error
  out=$(GM_V8_FLAGS="${v8_flags//,/ }" ASAN_OPTIONS=detect_leaks=0 "$V8_STATUS" /dev/null 2>&1) || true
  error=$(printf '%s\n' "$out" | grep -m 1 '^Error: ' || true)
  [ -z "$error" ] || die "--v8-flags: V8 does not take ${v8_flags//,/ } ($error)"
}

if [ "$dry_run" = yes ]; then
  if [ "$resume" = yes ]; then
    resume_folder
  fi
  start_checks print "${instances[@]}"
  for run in "${instances[@]}"; do
    plan_run "$run"
    echo "== $run"
    run_header "$run" "${RUN_CPU[$run]:-any}" - - "$RUN_CORPUS"
    echo "target: ${RUN_TARGET[*]}"
    echo "library: $RUN_LIBRARY"
    echo "seeds_dir: $RUN_SEEDS"
    echo "work_dir: $RUN_WORK"
    echo "kind: $RUN_KIND"
    if [ "$RUN_AFL_DICT" = yes ]; then
      echo "dictionary: ${RUN_DICT[*]}"
    fi
    if [ -n "$RUN_TOKEN_DICT" ]; then
      echo "token_dict: $RUN_TOKEN_DICT"
    fi
    if [ -n "$RUN_NAMES_DICT" ]; then
      echo "names_dictionary: $RUN_NAMES_DICT"
    fi
    if [ -n "$RUN_DONOR_DIR" ]; then
      echo "donor_dir: $RUN_DONOR_DIR"
    fi
    if [ -n "$RUN_V8_FLAGS" ]; then
      echo "v8_flags: $RUN_V8_FLAGS"
    fi
    case "$RUN_KIND" in
      fuzzilli) echo "fuzzilli_target: $RUN_PROFILE $RUN_FUZZILLI_TARGET" ;;
      mutator|afl-dict)
        afl_command "${RUN_CPU[$run]:-any}" "$RUN_SEEDS" "$seconds"
        echo "afl_command: ${AFL_CMD[*]}"
        ;;
    esac
    if [ "${#RUN_MODE[@]}" -gt 0 ]; then
      echo "mode: ${RUN_MODE[*]}"
    else
      echo "mode: mixed"
    fi
    if [ "$resume" = yes ]; then
      resume_step "$run"
      echo "resume: $RESUME_STEP${RESUME_ARGS[*]:+ ${RESUME_ARGS[*]}}"
      case "$RUN_KIND:$RESUME_STEP" in
        fuzzilli:resume)
          echo "tool_seconds: ${RESUME_ARGS[0]}"
          echo "tool_continue: fuzzilli --resume from its storage"
          ;;
        nautilus:resume)
          echo "tool_seconds: ${RESUME_ARGS[0]}"
          echo "tool_continue: a new session; the stopped session stays as session $(session_number "$RUNS_DIR/$run")"
          ;;
        fuzzilli:fresh|nautilus:fresh) echo "tool_seconds: $seconds" ;;
        *:resume) echo "afl_input: -"; echo "afl_seconds: ${RESUME_ARGS[0]}" ;;
        *:fresh) echo "afl_input: $RUN_SEEDS"; echo "afl_seconds: $seconds" ;;
      esac
    fi
  done
  exit 0
fi

start_checks run "${instances[@]}"

if [ -n "$parallel" ]; then
  # Stop before the long steps if the container cannot use a CPU
  python3 -c '
import os
import sys

allowed = os.sched_getaffinity(0)
for cpu in sys.argv[1:]:
    if int(cpu) not in allowed:
        sys.exit(f"in-container.sh: CPU {cpu} is not available in the container")
' "${RUN_CPU[@]}" || exit 1
fi

mkdir -p "$LOGS" "$SEEDS"

# The kernel settings that change the speed. On macOS, these are the values
# of the Docker VM.
# A resume keeps platform.txt of the first start.
CPUFREQ=/sys/devices/system/cpu/cpu0/cpufreq
if [ "$resume" = no ]; then
  "$TOOLS/platform.sh" > "$RESULT/platform.txt"
  {
    echo "host_system: ${GM_HOST_SYSTEM:-unknown}"
    echo "host_cpu: ${GM_HOST_CPU:-unknown}"
    echo "docker_cpus: ${GM_DOCKER_CPUS:-unknown}"
    echo "docker_memory: ${GM_DOCKER_MEMORY:-unknown}"
    echo "core_pattern: $(read_or_unknown /proc/sys/kernel/core_pattern)"
    echo "cpufreq_driver: $(read_or_unknown "$CPUFREQ/scaling_driver")"
    echo "cpufreq_governor: $(read_or_unknown "$CPUFREQ/scaling_governor")"
    echo "cpufreq_epp: $(read_or_unknown "$CPUFREQ/energy_performance_preference")"
    echo "cpufreq_boost: $(read_or_unknown /sys/devices/system/cpu/cpufreq/boost)"
  } >> "$RESULT/platform.txt"
fi

# The JavaScript seeds come from the pinned test suites. The download stays in
# the volume. The seed tool needs an empty seeds folder, so the seeds are made
# again from the download each time.
log "make the JavaScript seeds from the test suites"
rm -rf "${FETCH:?}/seeds"
step "${PY[@]}" -m grammar_mutator.seeds.javascript fetch "$FETCH" > "$LOGS/fetch.log" 2>&1 \
  || { tail -20 "$LOGS/fetch.log"; die "the seed download failed"; }

# The Ruby seeds come from the tests and benchmarks of the mruby source in
# the image. They are made again each time, as the JavaScript seeds.
log "make the Ruby seeds from the mruby sources"
rm -rf "${RUBY_FETCH:?}"
step "${PY[@]}" -m grammar_mutator.seeds.ruby fetch --source "$MRUBY_SRC" "$RUBY_FETCH" \
  > "$LOGS/ruby-fetch.log" 2>&1 \
  || { tail -20 "$LOGS/ruby-fetch.log"; die "the Ruby seed recipe failed"; }

if [ "$new_seed_sets" = yes ]; then
  new=$WORK/new-seed-sets
  rm -rf "${new:?}"
  mkdir -p "$new/flat" "$RESULT/seed-sets"

  log "keep the JavaScript seeds that JerryScript runs"
  step "${PY[@]}" -m grammar_mutator.seeds.javascript filter --cmd "$JERRY {shims} {seed}" \
    "$FETCH/seeds" "$new/kept" > "$LOGS/filter.log" 2>&1 \
    || { tail -20 "$LOGS/filter.log"; die "the seed filter failed"; }
  find "$new/kept" -type f -exec cp -t "$new/flat" {} +

  log "minimize the kept seeds with afl-cmin ($(find "$new/flat" -type f | wc -l) seeds)"
  AFL_SKIP_CPUFREQ=1 step afl-cmin -i "$new/flat" -o "$new/cmin" -T all -t 1000 \
    -- "$JERRY" "$FETCH/shims.js" @@ > "$LOGS/cmin.log" 2>&1 \
    || { tail -20 "$LOGS/cmin.log"; die "afl-cmin failed"; }
  find "$new/cmin" -maxdepth 1 -type f ! -name '.*' -exec basename {} \; \
    | LC_ALL=C sort > "$RESULT/seed-sets/javascript.txt"

  # One run for each CPU of the container: the default counts all CPUs of
  # the host, and more runs give more timeouts
  log "keep the new JavaScript seeds that QuickJS runs"
  step "${PY[@]}" -m grammar_mutator.seeds.javascript filter -j "$(nproc)" \
    --cmd "$QJS --script -I {shims} {seed}" --shims "$FETCH/shims.js" \
    "$new/cmin" "$new/qjs" > "$LOGS/filter-qjs.log" 2>&1 \
    || { tail -20 "$LOGS/filter-qjs.log"; die "the QuickJS seed filter failed"; }
  find "$new/qjs" -type f -exec basename {} \; \
    | LC_ALL=C sort > "$RESULT/seed-sets/quickjs.txt"

  # The filter runs in its own folder, because some mruby tests write
  # files to the current folder
  log "keep the Ruby seeds that mruby runs"
  mkdir -p "$new/ruby-cwd"
  step env -C "$new/ruby-cwd" "${PY[@]}" -m grammar_mutator.seeds.ruby filter \
    -j "$(nproc)" --cmd "$MRUBY {seed}" "$RUBY_FETCH/seeds" "$new/ruby-kept" \
    > "$LOGS/ruby-filter.log" 2>&1 \
    || { tail -20 "$LOGS/ruby-filter.log"; die "the Ruby seed filter failed"; }
  find "$new/ruby-kept" -type f -exec basename {} \; \
    | LC_ALL=C sort > "$RESULT/seed-sets/ruby.txt"

  log "make the generated Ruby seeds"
  /opt/gm-ruby/grammar_generator-ruby 100 1000 "$new/ruby-generated" "$new/ruby-trees" 1 \
    > "$LOGS/generator.log" 2>&1 \
    || { tail -20 "$LOGS/generator.log"; die "the Ruby seed generator failed"; }
  cp -R "$new/ruby-generated" "$RESULT/seed-sets/ruby-generated"

  js_list=$RESULT/seed-sets/javascript.txt
  qjs_list=$RESULT/seed-sets/quickjs.txt
  ruby_list=$RESULT/seed-sets/ruby.txt
  generated_set=$RESULT/seed-sets/ruby-generated
  seed_sets=new
else
  js_list=$TOOLS/seeds/javascript.txt
  qjs_list=$TOOLS/seeds/quickjs.txt
  ruby_list=$TOOLS/seeds/ruby.txt
  generated_set=$TOOLS/seeds/ruby-generated
  seed_sets=committed
  if [ ! -f "$js_list" ] || [ ! -f "$qjs_list" ] || [ ! -f "$ruby_list" ] \
     || [ ! -d "$generated_set" ] \
     || [ ! -f "$TOOLS/seeds/hashes.txt" ]; then
    die "no committed seed sets in campaign/seeds; use --new-seed-sets"
  fi
fi

# The Ruby runs and the validity check use the Ruby set of --ruby-seeds in
# $SEEDS/ruby. The campaign checks the hashes of both Ruby sets.
log "select the seed sets (Ruby: $ruby_seeds)"
collect select "$js_list" "$FETCH/seeds" "$SEEDS/js" > /dev/null
collect select "$qjs_list" "$FETCH/seeds" "$SEEDS/qjs" > /dev/null
collect select "$ruby_list" "$RUBY_FETCH/seeds" "$SEEDS/ruby-mruby" > /dev/null
rm -rf "${SEEDS:?}/ruby-generated" "${SEEDS:?}/ruby"
cp -R "$generated_set" "$SEEDS/ruby-generated"
cp -R "$SEEDS/ruby-$ruby_seeds" "$SEEDS/ruby"
cp "$FETCH/shims.js" "$SEEDS/shims.js"
collect hashes "$SEEDS/js" "$SEEDS/ruby-mruby" "$SEEDS/ruby-generated" "$SEEDS/shims.js" \
  "$SEEDS/qjs" > "$WORK/hashes.txt"
if [ "$seed_sets" = new ]; then
  cp "$WORK/hashes.txt" "$RESULT/seed-sets/hashes.txt"
elif ! collect check-hashes "$TOOLS/seeds/hashes.txt" \
    "$SEEDS/js" "$SEEDS/ruby-mruby" "$SEEDS/ruby-generated" "$SEEDS/shims.js" \
    "$SEEDS/qjs"; then
  # The seed names are the same, but the seed tool or shims.js changed the
  # content. A campaign with other seeds cannot be compared with the
  # baseline. A replay cannot make new seed sets.
  if [ -n "$replay" ]; then
    die "the seeds are not the committed seed sets; a replay needs the seed sets of the campaign"
  fi
  die "the seeds are not the committed seed sets; make new seed sets with --new-seed-sets (this starts a new baseline)"
fi
# --upstream-seed-sets: the QuickJS set of the upstream build replaces the
# committed QuickJS set (after the check of the committed sets), and V8 gets
# the set of its build. Each set has its hash in hashes-upstream.txt, and the
# result records it.
rm -rf "${SEEDS:?}/v8"
if [ "$upstream_seed_sets" = yes ]; then
  upstream_hashes=$TOOLS/seeds/hashes-upstream.txt
  for file in quickjs-upstream.txt v8-upstream.txt hashes-upstream.txt; do
    [ -f "$TOOLS/seeds/$file" ] || die "no upstream seed sets in campaign/seeds ($file)"
  done
  log "select the seed sets of the upstream builds (QuickJS and V8)"
  collect select "$TOOLS/seeds/quickjs-upstream.txt" "$FETCH/seeds" "$SEEDS/qjs" > /dev/null
  collect select "$TOOLS/seeds/v8-upstream.txt" "$FETCH/seeds" "$SEEDS/v8" > /dev/null
  for pair in quickjs:qjs v8:v8; do
    key=seeds_${pair%%:*}_upstream_sha256
    expected=$(sed -n "s/^$key: //p" "$upstream_hashes" | head -n 1)
    actual=$(collect seed-sha "$SEEDS/${pair#*:}") || die "the hash of the seed set $key failed"
    [ -n "$expected" ] && [ "$expected" = "$actual" ] \
      || die "the seeds are not the upstream seed sets ($key)"
    echo "$key: $actual" >> "$WORK/hashes.txt"
  done
fi
# A replay needs the seeds of its campaign: both Ruby sets and the QuickJS
# set, as in the check of the committed sets. The check sees the full sets,
# so it comes before the cut below.
if [ -n "$replay" ]; then
  collect check-hashes "$replay/versions.txt" "$SEEDS/js" "$SEEDS/ruby-mruby" \
    "$SEEDS/ruby-generated" "$SEEDS/shims.js" "$SEEDS/qjs" \
    || die "the seeds are not the seeds of the campaign in $replay"
fi
# --seed-count: replace the seed folder of each target with its subset. The
# Ruby folder holds the set of --ruby-seeds. The work folder of a campaign
# is new (a resume uses the same seed count), so no step reads trees or
# FuzzIL programs of another subset. The tree parse and the FuzzIL compile
# read the folder JS_QJS_SEEDS. Without a subset, it is the JavaScript seed
# folder, which holds the QuickJS seeds. With a subset or with
# --upstream-seed-sets, it holds the seeds of all sets (js_qjs_seeds).
rm -rf "${SEEDS:?}/js-qjs"
JS_QJS_SEEDS=$SEEDS/js
seed_left_out=
if [ -n "$seed_count" ] || [ -n "$seed_max_bytes" ]; then
  # --seed-max-bytes: the names of the seeds over the limit go to
  # seeds-left-out.txt of the result, and their numbers to versions.txt
  limit_args=()
  subset_targets=(js qjs ruby)
  if [ "$upstream_seed_sets" = yes ]; then
    subset_targets+=(v8)
  fi
  for target in "${subset_targets[@]}"; do
    if [ -n "$seed_max_bytes" ]; then
      limit_args=(--max-bytes "$seed_max_bytes" --left-out "$WORK/left-out-$target.txt")
    fi
    # collect subset exits with 3 if the limit leaves no seed, and with 1
    # for any other failure. Both print their own message.
    subset_status=0
    subset_size=$(collect subset "$SEEDS/$target" "$SEEDS/$target.subset" "${seed_count:-all}" ${limit_args[@]+"${limit_args[@]}"}) \
      || subset_status=$?
    if [ "$subset_status" = 3 ]; then
      die "$target: the size limit of $seed_max_bytes bytes leaves no seed"
    elif [ "$subset_status" != 0 ]; then
      exit "$subset_status"
    fi
    rm -rf "${SEEDS:?}/$target"
    mv "$SEEDS/$target.subset" "$SEEDS/$target"
    log "$target: keep $subset_size seeds in the order of the content hash"
    if [ -n "$seed_max_bytes" ]; then
      left_out_size=$(wc -l < "$WORK/left-out-$target.txt" | tr -d ' ')
      seed_left_out="$seed_left_out${seed_left_out:+ }$target=$left_out_size"
      log "$target: leave out $left_out_size seeds of more than $seed_max_bytes bytes"
    fi
  done
  # The record comes after the last cut, so that a stop leaves none
  if [ -n "$seed_max_bytes" ]; then
    for target in "${subset_targets[@]}"; do
      sed "s|^|$target/|" "$WORK/left-out-$target.txt"
    done > "$RESULT/seeds-left-out.txt"
  fi
  JS_QJS_SEEDS=$SEEDS/js-qjs
  js_qjs_seeds "$JS_QJS_SEEDS"
elif [ "$upstream_seed_sets" = yes ]; then
  JS_QJS_SEEDS=$SEEDS/js-qjs
  js_qjs_seeds "$JS_QJS_SEEDS"
fi
# versions.txt of a resume has these lines from the first start
if [ "$resume" = no ]; then
  {
    cat "$WORK/hashes.txt"
    echo "seed_sets: $seed_sets"
    echo "upstream_seed_sets: $upstream_seed_sets"
    echo "ruby_seeds: $ruby_seeds"
    echo "ruby_grammar: $ruby_grammar"
    if [ -n "$seed_max_bytes" ]; then
      echo "seed_left_out: $seed_left_out"
    fi
  } >> "$RESULT/versions.txt"
fi

# The settings of the validity check: the seeds for each target, the random
# seed of the sample and of the mutator, the outputs for each stage and seed,
# the trim steps for each seed, and the time limit of one run in ms (the -t
# of the campaign runs)
VALIDITY_SAMPLE=50
VALIDITY_RNG_SEED=1
VALIDITY_STEPS=25
VALIDITY_TRIMS=25
VALIDITY_TIMEOUT_MS=$afl_timeout

# The validity check: for each target of the validity module, choose the seeds,
# write the outputs of each stage, run each output in the target, and write
# the results. The outputs stay in the volume, in validity/<stamp>. The
# result folder gets the files only at the end, so a check that stops early
# leaves no part of a result there.
validity_check() {
  local stamp target grammar build seeds bench dir line entry
  local -a targets=()
  local -A outputs_line=()
  stamp=$(date -u +%Y%m%dT%H%M%SZ)
  targets=("${validity_lines[@]}")
  [ -n "${targets[0]:-}" ] || die "the validity module names no target"
  for entry in "${targets[@]}"; do
    read -r target grammar build <<< "$entry"
    # The seed set of a target has its name
    seeds=$SEEDS/$target
    bench=$(validity_bench "$target" "$grammar" "$build")
    [ -d "$seeds" ] || die "$target: no seed set in $seeds"
    [ -x "$bench" ] || die "$target: no benchmark program $bench"
    dir=$WORK/validity/$stamp/$target
    mkdir -p "$dir"
    log "$target: choose $VALIDITY_SAMPLE seeds"
    "${PY[@]}" -m grammar_mutator.campaign.validity sample "$seeds" "$VALIDITY_SAMPLE" \
      "$VALIDITY_RNG_SEED" "$dir/seeds" \
      || die "$target: the seed sample failed"
    log "$target: write the outputs of each stage"
    step with_settings "$bench" outputs -s "$VALIDITY_RNG_SEED" -n "$VALIDITY_STEPS" \
      -t "$VALIDITY_TRIMS" "$dir/seeds" "$dir/out" > "$dir/outputs.log" 2>&1 \
      || { tail -20 "$dir/outputs.log"; die "$target: the outputs mode failed"; }
    line=$(grep '^outputs ' "$dir/outputs.log") \
      || die "$target: the outputs mode printed no outputs line"
    outputs_line[$target]=$line
    log "$target: run each output in the target"
    step "${PY[@]}" -m grammar_mutator.campaign.validity classify "$target" "$dir/out" \
      "$dir/results.tsv" --timeout-ms "$VALIDITY_TIMEOUT_MS" \
      --jerry "$JERRY" --shims "$SEEDS/shims.js" --mruby "$MRUBY" --qjs "$QJS" \
      || die "$target: the classify step failed"
  done
  for entry in "${targets[@]}"; do
    read -r target grammar <<< "$entry"
    cp "$WORK/validity/$stamp/$target/results.tsv" "$RESULT/results-$target.tsv"
  done
  {
    echo "sample: $VALIDITY_SAMPLE"
    echo "rng_seed: $VALIDITY_RNG_SEED"
    echo "steps: $VALIDITY_STEPS"
    echo "trims: $VALIDITY_TRIMS"
    echo "timeout_ms: $VALIDITY_TIMEOUT_MS"
    settings_lines
    for entry in "${targets[@]}"; do
      read -r target grammar <<< "$entry"
      echo "outputs_$target: ${outputs_line[$target]}"
    done
    echo "work_folder: validity/$stamp"
  } > "$RESULT/settings.txt"
  "${PY[@]}" -m grammar_mutator.campaign.validity report "$RESULT" || die "the report failed"
  log "the validity check is done"
}


# Replay one corpus with the coverage module. The output folder gets the
# output of the module in replay.log. The module runs in the empty folder
# REPLAY_CWD, and each test case runs in an empty folder of its own (some
# test cases write files to the current folder).
replay_corpus() {
  local name=$1 corpus=$2
  shift 2
  mkdir -p "$RESULT/$name"
  step env -C "$REPLAY_CWD" "${PY[@]}" -m grammar_mutator.coverage.replay run "$corpus" "$RESULT/$name" \
    --timeout-ms "$REPLAY_TIMEOUT_MS" "$@" > "$RESULT/$name/replay.log" 2>&1 \
    || { tail -20 "$RESULT/$name/replay.log"; die "$name: the coverage replay failed"; }
}

# The coverage replay: replay the seed set of each target once, and then the
# queue of each run of the campaign. The replay of a run uses the coverage
# build and the command line of its target. The queues are extracted to the
# volume, in replay/<stamp>. The result folder gets README.md only at the
# end.
replay_queues() {
  local stamp dir run target
  local -a cmd=() options=()
  local -A replayed=()
  replay_runs
  log "the time limit of one replay run is $REPLAY_TIMEOUT_MS ms"
  stamp=$(date -u +%Y%m%dT%H%M%SZ)
  dir=$WORK/replay/$stamp
  REPLAY_CWD=$dir/cwd
  mkdir -p "$dir" "$REPLAY_CWD"
  for run in "${REPLAY_RUNS[@]}"; do
    if ! replay_plan "$run"; then
      log "$run: no coverage build for this run; skip it"
      continue
    fi
    target=$REPLAY_TARGET
    options=("${REPLAY_OPTIONS[@]}")
    cmd=("${REPLAY_CMD[@]}")
    if [ -z "${replayed[$target]:-}" ]; then
      log "$target: replay the seed set ($(find "$SEEDS/$target" -type f | wc -l) seeds)"
      replay_corpus "seeds-$target" "$SEEDS/$target" "${options[@]}" -- "${cmd[@]}"
      replayed[$target]=yes
    fi
    log "$run: replay the queue"
    rm -rf "${dir:?}/$run"
    mkdir -p "$dir/$run"
    tar -xzf "$replay/$run/queue.tar.gz" -C "$dir/$run"
    replay_corpus "$run" "$dir/$run/queue" \
      --seeds-profile "$RESULT/seeds-$target/corpus.profdata" "${options[@]}" -- "${cmd[@]}"
    rm -rf "${dir:?}/$run"
  done
  {
    echo "# Coverage replay"
    echo
    echo "The seed sets and the queues of the campaign, replayed on the source coverage builds"
    echo "(see doc/coverage.md in the Grammar-Mutator repository)."
    echo "Each folder holds coverage.md, coverage.json, and the merged profile of one corpus."
    echo "The columns above the seeds and the included columns leave out the excluded paths of the target."
    echo
    "${PY[@]}" -m grammar_mutator.coverage.replay summary "$RESULT"
  } > "$RESULT/.README.md.partial"
  mv "$RESULT/.README.md.partial" "$RESULT/README.md"
  log "the coverage replay is done"
}

if [ "$validity" = yes ]; then
  validity_check
  exit 0
fi
if [ -n "$replay" ]; then
  replay_queues
  exit 0
fi

# The settings of every run. The mutator and AFL++ use their defaults for
# everything else. start_run sets the settings that differ between runs.
export AFL_NO_UI=1
export AFL_SKIP_CPUFREQ=1
export AFL_I_DONT_CARE_ABOUT_MISSING_CRASHES=1
export GRAMMAR_MUTATOR_STATS_SECONDS=60
for pair in "${envs[@]}"; do
  export "${pair?}"
  log "mutator setting $pair"
done

# The work folder of the output folders of the runs. versions.txt names it,
# so that a resume finds it. A resume uses the work folder of the first
# start.
if [ "$resume" = no ]; then
  {
    echo "harness: $harness"
    echo "engine_build: $engine_build"
    # The upstream commits of the bug lane (versions.txt of the triage image)
    if [ "$engine_build" != campaign ] && [ -f "$TRIAGE/versions.txt" ]; then
      grep -E '^[a-z]+-upstream: ' "$TRIAGE/versions.txt" || true
    fi
    echo "afl_timeout_ms: $afl_timeout"
    echo "mixed_dict: $mixed_dict"
    echo "mixed_no_det: $mixed_no_det"
    echo "afl_dict_no_det: $afl_dict_no_det"
    echo "work_folder: ${RUNS_DIR#"$WORK"/}"
  } >> "$RESULT/versions.txt"
else
  resume_folder
  log "resume the campaign in $work_folder"
fi
mkdir -p "$RUNS_DIR"

# --token-dict: the dictionary of each target that has a run that
# uses it (a mutator run with a token key, a mixed run, or an AFL++ run with
# a dictionary) in this start. The status harness of the
# target exists (start_checks).
if [ "$token_dict" = yes ]; then
  made=" "
  for run in "${instances[@]}"; do
    plan_run "$run"
    case "$made" in
      *" ${run%%-*} "*) continue ;;
    esac
    # Only a target with a run that uses the dictionary gets one
    if [ -n "$RUN_TOKEN_DICT$RUN_NAMES_DICT" ]; then
      make_token_dict "$run"
      made="$made${run%%-*} "
    fi
  done
fi

# --donor-snippets: the donor snippets of each target that has a mutator run
# in this start. The status harness of the target exists (start_checks).
if [ "$donor_snippets" = yes ]; then
  for run in "${instances[@]}"; do
    if [ "$(run_kind "$run")" = mutator ]; then
      make_donor_snippets "$run"
    fi
  done
fi

# The runs of the repeats of this start (--only), each once
kept_runs=" "
for run in "${instances[@]}"; do
  case "$kept_runs" in
    *" ${INSTANCE_RUN[$run]} "*) ;;
    *) kept_runs="$kept_runs${INSTANCE_RUN[$run]} " ;;
  esac
done

# The JavaScript runs get the tree files of the seeds. The parse takes
# minutes, so it runs once for each campaign, before the first run. The
# parse reads the JavaScript seeds and the QuickJS seeds, so the qjs runs use
# the same trees. A resume keeps the trees of the first start.
js_trees=$RUNS_DIR/js-trees
for run in $kept_runs; do
  case "$(run_kind "$run"):$run" in
    mutator:js-*|mutator:qjs-*|mutator:v8-*)
      if [ ! -d "$js_trees" ]; then
        log "parse the JavaScript seeds into trees"
        rm -rf "${js_trees:?}.tmp"
        step timeout "$PARSE_LIMIT" "$OPT/gm-js/grammar_parser-javascript" \
          "$JS_QJS_SEEDS" "$js_trees.tmp" > "$RUNS_DIR/parse.log" 2>&1 || true
        mkdir -p "$js_trees.tmp"
        mv "$js_trees.tmp" "$js_trees"
      fi
      break
      ;;
  esac
done

# The seeded Fuzzilli runs get the seeds as FuzzIL programs. The compile
# runs once for each campaign, on the JavaScript seeds and the QuickJS seeds
# (JS_QJS_SEEDS). A seed runs after shims.js, so each program starts with
# shims.js. A resume keeps the programs of the first start (the compile
# writes compile.txt at its end).
fuzzilli_seeds=$RUNS_DIR/fuzzilli-seeds
case "$kept_runs" in
  *"-fuzzilli-seeded "*)
    if [ ! -f "$fuzzilli_seeds/compile.txt" ]; then
      log "compile the JavaScript seeds to FuzzIL programs"
      step timeout "$COMPILE_LIMIT" "${PY[@]}" -m grammar_mutator.campaign.baselines compile \
        "$JS_QJS_SEEDS" "$SEEDS/shims.js" "$fuzzilli_seeds" --tool "$FUZZILTOOL" \
        --jobs "$(nproc)" > "$RUNS_DIR/compile.log" 2>&1 \
        || { tail -20 "$RUNS_DIR/compile.log"; die "the seed compile failed"; }
      log "$(tail -n 1 "$RUNS_DIR/compile.log")"
    fi
    ;;
esac

# Import the FuzzIL programs of the seeds of a target (js or qjs) into
# Fuzzilli, once for each campaign. The import uses all CPUs of the
# container (the parallel import of Fuzzilli). Each seeded run of the target
# then starts from a copy of the imported corpus.
fuzzilli_imported=$RUNS_DIR/fuzzilli-import
# A resume keeps the import of the first start
for prefix in js qjs; do
  case "$kept_runs" in
    *" $prefix-fuzzilli-seeded "*)
      if [ ! -f "$fuzzilli_imported/$prefix/import.txt" ]; then
        fuzzilli_import "$prefix"
      fi
      ;;
  esac
done

# Start one run in the background. RUN is the name of a repeat (see
# instances). CPU is a CPU number, or "any" to let AFL++ pick the CPU. To
# continue a stopped run, LEFT is its time left in seconds and COUNT is the
# number of this resume ("collect resume" gives them and writes run.txt).
start_run() {
  local run=$1 cpu=$2 left=${3:-} count=${4:-} out dest time log what trees=0 seed_count input token_folder
  local -a pin=() tool=() import=() run_env=()
  plan_run "$run"
  out=$RUN_DIR
  dest=$RESULT/$run
  # Each run has its own AFL_TMPDIR, because AFL++ writes .cur_input there
  mkdir -p "$AFL_TMP/$run"
  if [ -n "$left" ]; then
    # The run continues for the time left ("collect resume"). AFL++
    # continues from its output folder, and its time counts on from the
    # run_time of fuzzer_stats. Fuzzilli continues from its storage folder,
    # and Nautilus starts a new session (see keep_session). Their time comes
    # from the times files of the run step.
    input=-
    time=$left
    log=$out/afl-fuzz-resume-$count.log
    mkdir -p "$RUN_WORK"
    case "$RUN_KIND" in
      nautilus|fuzzilli) keep_session "$out" "$RUN_KIND" ;;
      *) drop_broken_fastresume "$out" ;;
    esac
  else
    input=$RUN_SEEDS
    time=$seconds
    log=$out/afl-fuzz.log
    rm -rf "${dest:?}" "${out:?}"
    mkdir -p "$out" "$RUN_WORK" "$dest"
    case "$RUN_KIND" in
      mutator|afl-dict) mkdir -p "$out/default" ;;
    esac
    if [ "$RUN_KIND" != mutator ]; then
      :
    elif [ "${run%%-*}" = js ] || [ "${run%%-*}" = qjs ] || [ "${run%%-*}" = v8 ]; then
      # Only the trees of the seeds of the run (all JavaScript targets)
      trees=$(seed_trees "$RUN_SEEDS" "$js_trees" "$out/default/trees") \
        || die "$run: the copy of the tree files failed"
    fi
    # A seeded Fuzzilli run starts from a copy of the imported corpus of its
    # target
    case "$RUN_KIND:$RUN_BASE" in
      fuzzilli:*-fuzzilli-seeded)
        mkdir -p "$out/storage"
        cp -R "$fuzzilli_imported/${run%%-*}/storage/corpus" "$out/storage/corpus"
        cp "$fuzzilli_imported/${run%%-*}/import.txt" "$out/compile.txt"
        ;;
    esac
    seed_count=0
    if [ "$RUN_SEEDS" != none ]; then
      seed_count=$(find "$RUN_SEEDS" -type f | wc -l)
    fi
    run_header "$run" "$cpu" "$seed_count" "$trees" "$RUN_CORPUS" > "$dest/run.txt"
  fi

  what="fuzz for $time s"
  if [ -n "$left" ]; then
    what="continue (resume $count) for the $time s left"
  fi
  if [ "$cpu" = any ]; then
    log "$run: $what"
  else
    pin=(taskset -c "$cpu")
    log "$run: $what on CPU $cpu"
  fi
  case "$RUN_KIND" in
    nautilus|fuzzilli)
      if [ "$RUN_KIND" = nautilus ]; then
        # Nautilus keeps its input file in TMPDIR. It uses the default
        # settings of its config.ron for all that the command does not set.
        mkdir -p "$out/workdir"
        tool=(env TMPDIR="$AFL_TMP/$run" "$NAUTILUS" -c "$NAUTILUS_CONFIG" -g "$RUN_GRAMMAR"
              -o "$out/workdir" -- "$NAUTILUS_TARGET" "${RUN_TARGET[@]}")
        import=()
      else
        # stdbuf makes Fuzzilli write each line at once, so that the run
        # step sees the end of the import
        tool=(stdbuf -oL "$FUZZILLI" --profile="$RUN_PROFILE" --storagePath="$out/storage")
        import=()
        # A seeded run starts from the imported corpus in its storage
        # folder, and a run that continues goes on in its storage folder.
        # Fuzzilli imports these programs again (--resume). The time counts
        # from the end of that import. With no program, Fuzzilli imports
        # nothing and writes no end line.
        if [ "$RUN_SEEDS" != none ] || [ -n "$left" ]; then
          tool+=(--resume)
          if [ -n "$(find "$out/storage/corpus" -name '*.fzil' -print -quit 2>/dev/null)" ]; then
            import=(--start-after "$FUZZILLI_RESUMED" --start-limit "$RESUME_LIMIT")
          fi
        fi
        tool+=("$RUN_FUZZILLI_TARGET")
      fi
      # The tool runs in the working folder of the run, as AFL++ does
      "${pin[@]}" env -C "$RUN_WORK" timeout --signal=INT --kill-after="$KILL_AFTER" \
        $((10#$time + GUARD_SECONDS + RESUME_LIMIT)) \
        "${PY[@]}" -m grammar_mutator.campaign.baselines run --seconds "$time" \
        --log "$out/tool.log" --times "$out/times.txt" --grace "$KILL_AFTER" \
        "${import[@]}" -- "${tool[@]}" > "$out/run.log" 2>&1 &
      ;;
    *)
      # An AFL++ run with a dictionary is plain AFL++ (no custom mutator)
      if [ "$RUN_KIND" = afl-dict ]; then
        if [ -z "$left" ]; then
          echo "tool: afl++" >> "$dest/run.txt"
        fi
      else
        run_env=(AFL_CUSTOM_MUTATOR_LIBRARY="$RUN_LIBRARY")
        if [ -n "$RUN_TOKEN_DICT" ]; then
          run_env+=(TOKEN_DICT="$RUN_TOKEN_DICT")
        fi
        if [ -n "$RUN_DONOR_DIR" ]; then
          run_env+=(DONOR_DIR="$RUN_DONOR_DIR")
          if [ -z "$left" ]; then
            echo "donor_snippets: $(sed -n 's/^snippets=//p' "$(donor_folder "$run")/make.txt")" >> "$dest/run.txt"
          fi
        fi
      fi
      # The V8 flags of the run (--v8-flags): the V8 harness reads them
      if [ -n "$RUN_V8_FLAGS" ]; then
        run_env+=(GM_V8_FLAGS="$RUN_V8_FLAGS")
        if [ -z "$left" ]; then
          echo "v8_flags: $RUN_V8_FLAGS" >> "$dest/run.txt"
        fi
      fi
      # The dictionary of the grammar of the target (see plan_run). A run
      # that continues keeps its dictionary.
      if [ "$RUN_AFL_DICT" = yes ] && [ -z "$left" ]; then
        "${PY[@]}" -m grammar_mutator.grammar.afl_dict "${RUN_DICT[@]}" \
          "$out/grammar.dict" > "$out/dict.txt" 2>&1 \
          || { cat "$out/dict.txt"; die "$run: the dictionary failed"; }
        cp "$out/grammar.dict" "$dest/grammar.dict"
        {
          echo "dictionary_tokens: $(cut -d' ' -f1 "$out/dict.txt")"
          echo "dictionary_grammars: ${RUN_DICT[*]#"$OPT"/}"
        } >> "$dest/run.txt"
      fi
      # The dictionary of the target (see plan_run). A run that
      # continues keeps its files in the result folder.
      if [ -n "$RUN_TOKEN_DICT$RUN_NAMES_DICT" ] && [ -z "$left" ]; then
        token_folder=$(token_dict_folder "$run")
        cp "$token_folder/token-dict.json" "$token_folder/names.dict" "$dest/"
        {
          if [ -n "$RUN_TOKEN_DICT" ]; then
            echo "token_dict_texts: $(grep '^<' "$token_folder/make.txt" | tr '\n' ' ' | sed 's/ $//')"
          fi
          if [ -n "$RUN_NAMES_DICT" ]; then
            echo "names_dictionary_texts: $(sed -n 's/^names=//p' "$token_folder/make.txt")"
          fi
        } >> "$dest/run.txt"
      fi
      afl_command "$cpu" "$input" "$time"
      # A custom mutator that hangs does not give control back to AFL++, so
      # SIGINT alone cannot stop the run. --kill-after sends SIGKILL then.
      env -C "$RUN_WORK" "${run_env[@]}" AFL_TMPDIR="$AFL_TMP/$run" \
        "${RUN_MODE[@]}" \
        timeout --signal=INT --kill-after="$KILL_AFTER" \
        $((10#$time + GUARD_SECONDS)) \
        "${AFL_CMD[@]}" > "$log" 2>&1 &
      ;;
  esac
  RUN_PID[$run]=$!
  RUN_OUT[$run]=$out
  RUN_LOG[$run]=$log
}

# Wait for one run and collect it. The run ended by itself (not by a stop),
# so it gets the finished mark, and a resume does not run it again.
wait_run() {
  local run=$1 status=0
  wait "${RUN_PID[$run]}" || status=$?
  unset "RUN_PID[$run]"
  finish_run "$run" "${RUN_OUT[$run]}" "$status"
  : > "${RUN_OUT[$run]}/$FINISHED_MARK"
  # The result folder has the mark too, so that a resume never starts the
  # run again, also if its work folder is lost
  echo "finished: yes" >> "$RESULT/$run/run.txt"
  log "$run: done, exit status $status"
}

# Start each run. A resume continues a stopped run, starts a run that did
# not start, and skips a finished run.
for run in "${instances[@]}"; do
  how=()
  if [ "$resume" = yes ]; then
    resume_step "$run"
    if [ "$RESUME_STEP" = finished ]; then
      log "$run: finished before the stop"
      continue
    fi
    how=("${RESUME_ARGS[@]}")
  fi
  if [ "$run_mode" = sequential ]; then
    start_run "$run" any "${how[@]}"
    wait_run "$run"
  else
    start_run "$run" "${RUN_CPU[$run]}" "${how[@]}"
  fi
done
if [ "$run_mode" != sequential ]; then
  for run in "${instances[@]}"; do
    [ -n "${RUN_PID[$run]:-}" ] || continue
    wait_run "$run"
  done
fi

report
if [ "$report_failed" = yes ]; then
  exit 1
fi
log "the campaign is done"
