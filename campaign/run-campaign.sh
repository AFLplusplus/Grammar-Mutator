#!/bin/sh
# Build the smoke campaign image and run the campaign in Docker.
#
# Usage: campaign/run-campaign.sh [options]
# See usage() below and doc/campaigns/README.md.
set -eu

usage() {
  cat <<'EOF'
Usage: campaign/run-campaign.sh [options]

Build the smoke campaign image, run the fuzzing runs in a container (one
after another, or at the same time with --parallel), and write a result
folder. With --validity, run the validity check of the mutator outputs in
place of the fuzzing runs. With --replay, replay the queues of a finished
campaign on the source coverage builds. A first container downloads the
JavaScript test suites into the volume. The container of the runs gets no
network.

Options:
  --seconds N      the time of each run in seconds (default: 14400)
  --runs LIST      the runs to do, separated by commas (default:
                   js-custom,js-mixed,ruby-custom,ruby-mixed). js-status
                   and ruby-status are like js-custom and ruby-custom, but
                   their targets are the sample harnesses
                   campaign/harness/jerry-status.c and mruby-status.c.
                   qjs-custom, qjs-mixed, and qjs-status are the
                   JavaScript runs on QuickJS; qjs-status runs
                   campaign/harness/qjs-status.c. The runs of the other
                   fuzzers (doc/baselines.md) are js-afl-dict,
                   ruby-afl-dict, qjs-afl-dict (AFL++ with a dictionary of
                   the grammar), js-nautilus, ruby-nautilus, qjs-nautilus,
                   js-fuzzilli, qjs-fuzzilli, js-fuzzilli-seeded,
                   qjs-fuzzilli-seeded, and v8-fuzzilli (Fuzzilli on d8 of
                   --v8-image); a Nautilus or Fuzzilli run of
                   --only (or of the selection) also builds the image
                   campaign/baselines/Dockerfile
  --repeat N       run each run N times (default: 1); repeat i of a run
                   has the result folder <run>-<i>, for example js-status-2
  --only LIST      run only these runs of the selection, separated by
                   commas, with their result folder names (for example
                   js-status-2,ruby-status-1 with --repeat); the other runs
                   of the selection do not run
  --ref REF        the git commit of the mutator (default: HEAD)
  --parallel CPUS  run the runs at the same time, each on its own CPU;
                   CPUS has one CPU number for each run, in the run order
                   js-custom, js-mixed, js-status, ruby-custom, ruby-mixed,
                   ruby-status, qjs-custom, qjs-mixed, qjs-status,
                   js-afl-dict, js-nautilus, js-fuzzilli,
                   js-fuzzilli-seeded, ruby-afl-dict, ruby-nautilus,
                   qjs-afl-dict, qjs-nautilus, qjs-fuzzilli,
                   qjs-fuzzilli-seeded, separated by commas (for example
                   1,4,2,5); with --repeat, one CPU for each repeat, the
                   repeats of a run next to each other
  --cpuset-cpus LIST
                   the CPUs of the campaign container (docker run
                   --cpuset-cpus), for example 0-3
  --new-seed-sets  make new seed sets and write them to the result folder
  --allow-network  give the container of the runs the default Docker
                   network (default: no network)
  --ruby-seeds SET the Ruby seed set of the Ruby runs and of the validity
                   check: mruby (default; the tests and benchmarks of mruby
                   4.0.0, campaign/seeds/ruby.txt) or generated (the seeds
                   of the grammar generator, campaign/seeds/ruby-generated)
  --ruby-grammar G the grammar of the Ruby mutator of the Ruby runs and of
                   the validity check: g4 (default; grammars/g4/ruby/, the
                   Ruby .g4 grammar) or json (grammars/ruby.json). A
                   mutator commit without the .g4 grammar uses json
  --build-only     build the image (and the image of the other fuzzers,
                   if a run of --only or of the selection needs it) and
                   stop
  --no-build       do not build the images: use the images of the mutator
                   commit as they are (for example images from a
                   registry), and stop if one is missing (not with
                   --build-only)
  --jobs N         the number of parallel make jobs of the builds in the
                   images (default: the number of CPUs)
  --volume NAME    the Docker volume of the work data
                   (default: grammar-mutator-campaign)
  --out DIR        the result folder (default: doc/campaigns/<UTC date>,
                   or doc/validity/<UTC date> with --validity, then -2,
                   -3, ... if it exists)
  --aflpp-commit SHA
                   the AFL++ commit of the image, 40 hex characters
                   (default: the AFLPP_COMMIT of campaign/Dockerfile)
  --harness H      the target of the mixed runs and of the AFL++ runs with a
                   dictionary: shell (default; the shell of the engine) or
                   status (the status harness of the target, as in the
                   status runs)
  --engine-build B the engine build of the status runs: campaign (default;
                   the engine versions of the comparison), upstream (AFL++
                   builds of today's upstream engines), or upstream-san (the
                   same with ASan, UBSan, and the assertions). upstream and
                   upstream-san are the bug lane: they need --harness
                   status, and the runs use the triage image
                   (campaign/triage/Dockerfile, doc/triage.md)
  --v8-image REF   an image with the V8 builds of the bug lane in /opt/v8/
                   (campaign/v8/build.sh); the triage image copies them, and
                   the image of the other fuzzers copies d8 of Fuzzilli. The
                   v8-status and v8-fuzzilli runs need it.
  --upstream-seed-sets
                   the bug lane only: the qjs runs and the v8 runs take the
                   seed sets that their upstream builds run
                   (campaign/seeds/quickjs-upstream.txt and v8-upstream.txt,
                   doc/triage.md); the other runs keep the committed sets
  --v8-flags LIST  more V8 flags for the v8-status runs: a list of --name or
                   --name=value, separated by commas (the variable
                   GM_V8_FLAGS of the V8 harness, doc/v8.md); the triage of
                   the campaign uses them again
  --afl-timeout MS the time limit of one run of the target in ms, from 5 to
                   10000: the afl-fuzz -t of each AFL++ run, and the time
                   limit of the validity check (default: 1000)
  --mixed-dict     give each mixed run also the dictionary of the grammar
                   (afl-fuzz -x, the dictionary of the AFL++ runs with a
                   dictionary)
  --mixed-no-det   give each mixed run also afl-fuzz -z (no deterministic
                   stage); stop if no mixed run starts
  --afl-dict-no-det
                   give each AFL++ run with a dictionary also afl-fuzz -z
                   (no deterministic stage); stop if no such run starts
  --seed-count N   use only the first N seeds of each seed set, in the
                   order of the SHA-256 of their content (default: all
                   seeds). All runs, the validity check, and the replay
                   get this subset. --resume and --replay take the value
                   of the result folder
  --seed-max-bytes N
                   leave out the seeds of more than N bytes (1 to
                   1073741824; default: no limit). The limit applies before
                   --seed-count. All runs, the validity check, and the
                   replay get the same seeds. --resume and --replay take
                   the value of the result folder
  --token-dict     give each mutator run a dictionary of its target (the
                   setting TOKEN_DICT), and each mixed run and each AFL++
                   run with a dictionary the same texts as a second
                   afl-fuzz dictionary (-x, after the dictionary of
                   --mixed-dict). The container makes the dictionary for
                   each target from the strings of its status harness (the
                   names), and adds the standard literal texts of its
                   language (grammars/standard-texts; JavaScript only). It
                   uses no seed, no coverage, and no result of a run. A Ruby
                   mutator run with --ruby-grammar json gets no TOKEN_DICT.
                   --resume and --replay take the value of the result
                   folder; not with --validity or --env TOKEN_DICT
  --donor-snippets give each mutator run donor snippets of its target (the
                   setting DONOR_DIR): one small call for each builtin
                   function that the status harness of the target finds by
                   reflection (doc/donor-snippets.md). The container makes
                   them for each target of a mutator run before the runs.
                   The other fuzzers get nothing. --resume and --replay
                   take the value of the result folder; not with
                   --validity or --env DONOR_DIR
  --validity       run the validity check: write the outputs of each stage
                   for a fixed sample of seeds, run them in JerryScript,
                   mruby, and QuickJS, and count the results (not with
                   --runs, --seconds, --parallel, --repeat, --only,
                   --resume, --fuzzilli-import-mode, --fuzzilli-seed-sample,
                   --fuzzilli-max-instructions, --new-seed-sets, --harness,
                   --mixed-dict, --mixed-no-det, --afl-dict-no-det,
                   --token-dict, or --donor-snippets). The mutator
                   settings of --env reach the benchmark program of the
                   check
  --validity-targets LIST
                   check only these targets of the validity check,
                   separated by commas, for example js,ruby (default: all
                   targets; only with --validity)
  --replay DIR     replay the queues of the campaign result DIR on the
                   source coverage builds, and write the coverage reports
                   to DIR/coverage (then -2, -3, ... if it exists; or to
                   --out); not with --runs, --seconds, --parallel, --env,
                   --repeat, --only, --resume, --fuzzilli-import-mode,
                   --fuzzilli-seed-sample, --fuzzilli-max-instructions,
                   --new-seed-sets, --harness, --afl-timeout, --mixed-dict,
                   --mixed-no-det, --afl-dict-no-det, or --validity
  --triage DIR     replay the AFL++ crash files of the campaign results below
                   DIR on the sanitizer builds of the triage image
                   (campaign/triage/Dockerfile, doc/triage.md): the status
                   harness or the shell, as each run used it. Write the
                   report to DIR/triage (then -2, -3, ... if it exists; or
                   to an empty --out). Not with the options that --replay
                   refuses, --replay, --token-dict, --donor-snippets,
                   --seed-count, --seed-max-bytes, --allow-network,
                   --ruby-seeds, --ruby-grammar, or --volume
  --resume         continue the campaign in the result folder of --out
                   after a stop: the finished runs stay, a stopped AFL++
                   run continues from its output folder (afl-fuzz -i -)
                   and a stopped Fuzzilli run from its storage (--resume)
                   for the rest of its time, a stopped Nautilus run starts
                   a new session for the rest of its time (the stopped
                   session stays), and a run that did not start starts.
                   Give the options of the stopped campaign again.
                   versions.txt stays and gets a resume line (not with
                   --new-seed-sets)
  --fuzzilli-import-mode MODE
                   the corpus import mode of Fuzzilli for the seeded
                   Fuzzilli runs: default (keep the programs with new
                   coverage and minimize them), unminimized, or full
                   (default: default)
  --fuzzilli-seed-sample N
                   import only the programs of a fixed sample of N seeds
                   for the seeded Fuzzilli runs (default: all seeds; not
                   with --seed-count or --seed-max-bytes)
  --fuzzilli-max-instructions N
                   leave out the seed programs with more than N FuzzIL
                   instructions from the seed import (default: 10000;
                   0: no limit)
  --env NAME=VALUE set a mutator setting for each run (once each). These names
                   take a whole number: RULES_MUTATION_STEPS,
                   RANDOM_MUTATION_STEPS, RANDOM_RECURSIVE_MUTATION_STEPS,
                   SPLICING_MUTATION_STEPS, TRIMMING_STEPS,
                   PARSE_TIME_BUDGET_MS, PARSE_CACHE_STATES, OUTPUT_HASHES,
                   RULES_MUTATION_ONCE, FUZZ_STEPS_MAX, FUZZ_PICK_MS,
                   CHUNK_STORE_MAX_MB, SPLICE_RARE_DONORS, SPLICE_MAX_NODES,
                   REGEN_SIZE_FACTOR, POOL_FIRST_PERCENT,
                   TOKEN_MUTATION_STEPS, TOKEN_DICT_PERCENT. These names
                   take a word or a path in the container (letters, digits,
                   and _ . / : + -):
                   ALTERNATIVE_WEIGHTS, STAGE_WEIGHTS, DONOR_DIR, TOKEN_DICT.
                   A mutator that does not read a setting ignores it
  -h, --help       show this text
EOF
}

die() {
  echo "run-campaign.sh: $*" >&2
  exit 1
}

# The mutator settings of --env: NAME=VALUE pairs, separated by spaces. A
# name and a value cannot hold a space or a pattern character, because the
# script splits the list into words.
envs=

add_env() {
  name=${1%%=*}
  case "$name" in
    RULES_MUTATION_STEPS|RANDOM_MUTATION_STEPS|RANDOM_RECURSIVE_MUTATION_STEPS|\
    SPLICING_MUTATION_STEPS|TRIMMING_STEPS|PARSE_TIME_BUDGET_MS|\
    PARSE_CACHE_STATES|OUTPUT_HASHES|RULES_MUTATION_ONCE|FUZZ_STEPS_MAX) kind=number ;;
    CHUNK_STORE_MAX_MB|SPLICE_RARE_DONORS|SPLICE_MAX_NODES) kind=number ;;
    REGEN_SIZE_FACTOR|FUZZ_PICK_MS) kind=number ;;
    POOL_FIRST_PERCENT|TOKEN_MUTATION_STEPS|TOKEN_DICT_PERCENT) kind=number ;;
    # A word, or a path in the container
    ALTERNATIVE_WEIGHTS|STAGE_WEIGHTS|DONOR_DIR|TOKEN_DICT) kind=word ;;
    *) die "--env: $name is not a mutator setting" ;;
  esac
  case "$1" in
    *=*) ;;
    *) die "--env: $name needs a value (NAME=VALUE)" ;;
  esac
  if [ "$kind" = number ]; then
    case "${1#*=}" in
      ''|*[!0-9]*) die "--env: the value of $name must be a whole number" ;;
    esac
  else
    case "${1#*=}" in
      ''|*[!A-Za-z0-9_./:+-]*)
        die "--env: the value of $name must be a word or a path (letters, digits, and _ . / : + -)" ;;
    esac
  fi
  case " $envs " in
    *" $name="*) die "--env: $name is set more than once" ;;
  esac
  envs="${envs:+$envs }$1"
}

# Print the number of words in a list
count_words() {
  # The words are run names and CPU numbers, so no word is a pattern
  # shellcheck disable=SC2086
  set -- $1
  echo $#
}

seconds=14400
runs=js-custom,js-mixed,ruby-custom,ruby-mixed
ref=HEAD
parallel=
new_seed_sets=no
ruby_seeds=mruby
ruby_seeds_set=no
allow_network=no
ruby_grammar=g4
ruby_grammar_set=no
build_only=no
no_build=no
volume=grammar-mutator-campaign
volume_set=no
out=
validity=no
replay=
triage=
jobs=
jobs_set=no
repeat=1
repeat_set=no
cpuset=
cpuset_set=no
fuzzilli_import_mode=default
fuzzilli_seed_sample=0
# A FuzzIL program can have at most 65,535 instructions. One round of
# Fuzzilli does 5 mutations, and each can append a whole corpus program. So
# a seed program must stay below 65,535 / 6 instructions.
fuzzilli_max_instructions=10000
only=
only_set=no
resume=no
aflpp_commit=
aflpp_commit_set=no
harness=shell
engine_build=campaign
v8_image=
# yes: the qjs and v8 runs take the seed sets of the upstream builds
upstream_seed_sets=no
# More V8 flags of the v8 runs (--v8-flags), separated by commas
v8_flags=
afl_timeout=1000
mixed_dict=no
mixed_no_det=no
afl_dict_no_det=no
validity_targets=
validity_targets_set=no
# The size of the seed subset of each target, or "all"
seed_count=all
seed_count_set=no
seed_max_bytes=none
seed_max_bytes_set=no
# yes: the dictionary of each target (--token-dict)
token_dict=no
token_dict_set=no
# yes: the donor snippets of each target (--donor-snippets)
donor_snippets=no
donor_snippets_set=no
# The options that --validity and --replay cannot go with, as they were given
run_options=
# The options that only --replay cannot go with
replay_refused=

while [ $# -gt 0 ]; do
  case "$1" in
    --seconds) [ $# -ge 2 ] || die "--seconds needs a value"; seconds=$2; run_options="$run_options --seconds"; shift ;;
    --runs) [ $# -ge 2 ] || die "--runs needs a value"; runs=$2; run_options="$run_options --runs"; shift ;;
    --ref) [ $# -ge 2 ] || die "--ref needs a value"; ref=$2; shift ;;
    --parallel) [ $# -ge 2 ] && [ -n "$2" ] || die "--parallel needs a value"; parallel=$2; run_options="$run_options --parallel"; shift ;;
    --repeat) [ $# -ge 2 ] || die "--repeat needs a value"; repeat=$2; repeat_set=yes; run_options="$run_options --repeat"; shift ;;
    --only) [ $# -ge 2 ] && [ -n "$2" ] || die "--only needs a value"; only=$2; only_set=yes; run_options="$run_options --only"; shift ;;
    --resume) resume=yes; run_options="$run_options --resume" ;;
    --cpuset-cpus) [ $# -ge 2 ] || die "--cpuset-cpus needs a value"; cpuset=$2; cpuset_set=yes; shift ;;
    --new-seed-sets) new_seed_sets=yes; run_options="$run_options --new-seed-sets" ;;
    --ruby-seeds) [ $# -ge 2 ] || die "--ruby-seeds needs a value"; ruby_seeds=$2; ruby_seeds_set=yes; shift ;;
    --allow-network) allow_network=yes ;;
    --ruby-grammar) [ $# -ge 2 ] || die "--ruby-grammar needs a value"; ruby_grammar=$2; ruby_grammar_set=yes; shift ;;
    --validity) validity=yes ;;
    --replay) [ $# -ge 2 ] || die "--replay needs a value"; replay=$2; shift ;;
    --triage) [ $# -ge 2 ] || die "--triage needs a value"; triage=$2; shift ;;
    --build-only) build_only=yes ;;
    --no-build) no_build=yes ;;
    --jobs) [ $# -ge 2 ] || die "--jobs needs a value"; jobs=$2; jobs_set=yes; shift ;;
    --volume) [ $# -ge 2 ] || die "--volume needs a value"; volume=$2; volume_set=yes; shift ;;
    --out) [ $# -ge 2 ] || die "--out needs a value"; out=$2; shift ;;
    --env) [ $# -ge 2 ] || die "--env needs a value"; add_env "$2"; replay_refused="$replay_refused --env"; shift ;;
    --aflpp-commit) [ $# -ge 2 ] || die "--aflpp-commit needs a value"; aflpp_commit=$2; aflpp_commit_set=yes; shift ;;
    --harness) [ $# -ge 2 ] || die "--harness needs a value"; harness=$2; run_options="$run_options --harness"; shift ;;
    --engine-build) [ $# -ge 2 ] || die "--engine-build needs a value"; engine_build=$2; run_options="$run_options --engine-build"; shift ;;
    --upstream-seed-sets) upstream_seed_sets=yes; run_options="$run_options --upstream-seed-sets" ;;
    --v8-flags) [ $# -ge 2 ] && [ -n "$2" ] || die "--v8-flags needs a value"; v8_flags=$2; run_options="$run_options --v8-flags"; shift ;;
    --v8-image) [ $# -ge 2 ] && [ -n "$2" ] || die "--v8-image needs a value"; v8_image=$2; run_options="$run_options --v8-image"; shift ;;
    --afl-timeout)
      [ $# -ge 2 ] || die "--afl-timeout needs a value"
      afl_timeout=$2
      replay_refused="$replay_refused --afl-timeout"
      shift
      ;;
    --mixed-dict) mixed_dict=yes; run_options="$run_options --mixed-dict" ;;
    --mixed-no-det) mixed_no_det=yes; run_options="$run_options --mixed-no-det" ;;
    --afl-dict-no-det) afl_dict_no_det=yes; run_options="$run_options --afl-dict-no-det" ;;
    --seed-count) [ $# -ge 2 ] || die "--seed-count needs a value"; seed_count=$2; seed_count_set=yes; shift ;;
    --seed-max-bytes) [ $# -ge 2 ] || die "--seed-max-bytes needs a value"; seed_max_bytes=$2; seed_max_bytes_set=yes; shift ;;
    --token-dict) token_dict=yes; token_dict_set=yes ;;
    --donor-snippets) donor_snippets=yes; donor_snippets_set=yes ;;
    --validity-targets)
      [ $# -ge 2 ] || die "--validity-targets needs a value"
      validity_targets=$2
      validity_targets_set=yes
      shift
      ;;
    --fuzzilli-import-mode)
      [ $# -ge 2 ] || die "--fuzzilli-import-mode needs a value"
      case "$2" in
        default|unminimized|full) fuzzilli_import_mode=$2 ;;
        *) die "--fuzzilli-import-mode must be default, unminimized, or full" ;;
      esac
      run_options="$run_options --fuzzilli-import-mode"
      shift
      ;;
    --fuzzilli-max-instructions)
      [ $# -ge 2 ] || die "--fuzzilli-max-instructions needs a value"
      case "$2" in
        0) ;;
        ''|*[!0-9]*|0*) die "--fuzzilli-max-instructions must be a whole number" ;;
      esac
      fuzzilli_max_instructions=$2
      run_options="$run_options --fuzzilli-max-instructions"
      shift
      ;;
    --fuzzilli-seed-sample)
      [ $# -ge 2 ] || die "--fuzzilli-seed-sample needs a value"
      case "$2" in
        ''|*[!0-9]*|0*) die "--fuzzilli-seed-sample must be a whole number greater than 0" ;;
      esac
      fuzzilli_seed_sample=$2
      run_options="$run_options --fuzzilli-seed-sample"
      shift
      ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
  esac
  shift
done

if [ "$validity" = yes ]; then
  for option in $run_options; do
    die "--validity cannot go with $option"
  done
  [ "$token_dict_set" = no ] || die "--validity cannot go with --token-dict"
  [ "$donor_snippets_set" = no ] || die "--validity cannot go with --donor-snippets"
fi
# The container sets TOKEN_DICT of each run from the dictionary of its target
if [ "$token_dict_set" = yes ]; then
  case " $envs " in
    *" TOKEN_DICT="*) die "--env TOKEN_DICT cannot go with --token-dict (the campaign sets TOKEN_DICT for each run)" ;;
  esac
fi
# The container sets DONOR_DIR of each mutator run from the donor snippets
if [ "$donor_snippets_set" = yes ]; then
  case " $envs " in
    *" DONOR_DIR="*) die "--env DONOR_DIR cannot go with --donor-snippets (the campaign sets DONOR_DIR for each run)" ;;
  esac
fi
# The campaign result of --replay: a folder with versions.txt and at least
# one run folder with the queue archive. The path becomes absolute, because
# the script changes its folder below.
if [ -n "$replay" ]; then
  for option in $run_options $replay_refused; do
    die "--replay cannot go with $option"
  done
  [ "$validity" = no ] || die "--replay cannot go with --validity"
  [ -f "$replay/versions.txt" ] || die "--replay: $replay holds no campaign result (no versions.txt)"
  set -- "$replay"/*/queue.tar.gz
  [ -f "$1" ] || die "--replay: no run folder in $replay has queue.tar.gz"
  replay=$(cd "$replay" && pwd)
fi
[ "$no_build" = no ] || [ "$build_only" = no ] || die "--no-build cannot go with --build-only"
# The campaign results of --triage: the path becomes absolute, because the
# script changes its folder below. The triage uses no seeds and no mutator,
# so the options of the runs and of the seeds have no effect.
if [ -n "$triage" ]; then
  for option in $run_options $replay_refused; do
    die "--triage cannot go with $option"
  done
  [ -z "$replay" ] || die "--triage cannot go with --replay"
  [ "$validity" = no ] || die "--triage cannot go with --validity"
  [ "$token_dict_set" = no ] || die "--triage cannot go with --token-dict"
  [ "$donor_snippets_set" = no ] || die "--triage cannot go with --donor-snippets"
  [ "$seed_count_set" = no ] || die "--triage cannot go with --seed-count"
  [ "$seed_max_bytes_set" = no ] || die "--triage cannot go with --seed-max-bytes"
  # The triage container has no network, no Ruby seeds or grammar, and no volume
  [ "$allow_network" = no ] || die "--triage cannot go with --allow-network"
  [ "$ruby_seeds_set" = no ] || die "--triage cannot go with --ruby-seeds"
  [ "$ruby_grammar_set" = no ] || die "--triage cannot go with --ruby-grammar"
  [ "$volume_set" = no ] || die "--triage cannot go with --volume"
  [ -d "$triage" ] || die "--triage: $triage is not a folder"
  # A file of an earlier triage in --out would go into the new report
  if [ -n "$out" ] && [ -d "$out" ] && [ -n "$(ls -A "$out")" ]; then
    die "--triage: --out $out is not empty"
  fi
  triage=$(cd "$triage" && pwd)
fi
if [ "$resume" = yes ]; then
  [ "$new_seed_sets" = no ] || die "--resume cannot go with --new-seed-sets"
  [ -n "$out" ] || die "--resume needs --out (the result folder of the stopped campaign)"
  [ -f "$out/versions.txt" ] || die "--resume: no versions.txt in $out"
fi

case "$seconds" in
  ''|*[!0-9]*|0*) die "--seconds must be a whole number of seconds without a leading 0" ;;
esac
case "$ruby_seeds" in
  mruby|generated) ;;
  *) die "--ruby-seeds: unknown Ruby seed set $ruby_seeds (mruby or generated)" ;;
esac
case "$ruby_grammar" in
  g4|json) ;;
  *) die "--ruby-grammar: unknown Ruby grammar $ruby_grammar (g4 or json)" ;;
esac
# The commit goes to the image build: a full commit hash, so that the image
# does not depend on the branches of the AFL++ repository
if [ "$aflpp_commit_set" = yes ]; then
  case "$aflpp_commit" in
    *[!0-9a-f]*) aflpp_commit_ok=no ;;
    *) aflpp_commit_ok=yes ;;
  esac
  if [ "$aflpp_commit_ok" = no ] || [ "${#aflpp_commit}" -ne 40 ]; then
    die "--aflpp-commit needs a commit hash of 40 hex characters (0-9, a-f)"
  fi
fi
case "$harness" in
  shell|status) ;;
  *) die "--harness: unknown harness $harness (shell or status)" ;;
esac
case "$engine_build" in
  campaign|upstream|upstream-san) ;;
  *) die "--engine-build: unknown engine build $engine_build (campaign, upstream, or upstream-san)" ;;
esac
if [ "$engine_build" != campaign ] && [ "$harness" != status ]; then
  die "--engine-build $engine_build needs --harness status: the bug lane runs the status harness"
fi
if [ "$upstream_seed_sets" = yes ]; then
  [ "$engine_build" != campaign ] || die "--upstream-seed-sets needs --engine-build upstream or upstream-san"
  [ "$new_seed_sets" = no ] || die "--upstream-seed-sets cannot go with --new-seed-sets"
  case ",$runs," in
    *,qjs-*|*,v8-*) ;;
    *) die "--upstream-seed-sets needs a qjs or v8 run" ;;
  esac
fi
# --v8-flags: each item is --name or --name=value, so the list has no space
# and the harness can split it
if [ -n "$v8_flags" ]; then
  case "$v8_flags" in
    ,*|*,|*,,*) die "--v8-flags: $v8_flags is not a list of V8 flags" ;;
  esac
  # Split at the commas only, with no file name patterns
  set -f
  old_ifs=$IFS
  IFS=,
  for flag in $v8_flags; do
    name=${flag#--}
    value=
    case "$flag" in
      *=*) name=${name%%=*}; value=${flag#*=} ;;
    esac
    bad=no
    case "$flag" in --*) ;; *) bad=yes ;; esac
    case "$name" in ''|*[!A-Za-z0-9_-]*) bad=yes ;; esac
    case "$flag" in
      *=*) case "$value" in ''|*[!A-Za-z0-9_.:+-]*) bad=yes ;; esac ;;
    esac
    [ "$bad" = no ] || die "--v8-flags: $flag is not a V8 flag (--name or --name=value, separated by commas)"
  done
  IFS=$old_ifs
  set +f
  # Fuzzilli gives d8 its own flags, so only the v8-status runs take them
  case ",$runs," in
    *,v8-status,*) ;;
    *) die "--v8-flags needs a v8-status run" ;;
  esac
fi
# Only digits, no leading 0, and at most five digits, so that the number
# test cannot overflow
case "$afl_timeout" in
  ''|*[!0-9]*|0*) afl_timeout_ok=no ;;
  *) afl_timeout_ok=yes ;;
esac
if [ "$afl_timeout_ok" = no ] || [ "${#afl_timeout}" -gt 5 ] \
   || [ "$afl_timeout" -lt 5 ] || [ "$afl_timeout" -gt 10000 ]; then
  die "--afl-timeout must be a whole number from 5 to 10000"
fi
if [ "$validity_targets_set" = yes ]; then
  [ "$validity" = yes ] || die "--validity-targets needs --validity"
  # The container checks the names against the targets of the validity
  # module. A name has only letters and digits.
  case "$validity_targets" in
    ''|,*|*,|*,,*|*[!a-z0-9,]*)
      die "--validity-targets needs target names separated by commas, for example js,ruby" ;;
  esac
fi
if [ "$seed_count_set" = yes ]; then
  case "$seed_count" in
    ''|*[!0-9]*|0*) die "--seed-count must be a whole number greater than 0" ;;
  esac
  # All seeded tools of a campaign get the same seeds
  [ "$fuzzilli_seed_sample" = 0 ] || die "--seed-count cannot go with --fuzzilli-seed-sample"
fi
if [ "$seed_max_bytes_set" = yes ]; then
  # The length check comes first, so that the number compare cannot overflow
  case "$seed_max_bytes" in
    ''|*[!0-9]*|0*) die "--seed-max-bytes must be a whole number from 1 to 1073741824" ;;
  esac
  if [ "${#seed_max_bytes}" -gt 10 ] || [ "$seed_max_bytes" -gt 1073741824 ]; then
    die "--seed-max-bytes must be a whole number from 1 to 1073741824"
  fi
  [ "$fuzzilli_seed_sample" = 0 ] || die "--seed-max-bytes cannot go with --fuzzilli-seed-sample"
fi
if [ "$jobs_set" = yes ]; then
  case "$jobs" in
    ''|*[!0-9]*|0*) die "--jobs must be a whole number greater than 0" ;;
  esac
fi
# The CPU list goes to docker run: only digits, commas, and dashes (no line
# end, no space), in the form 0-3,5
if [ "$cpuset_set" = yes ]; then
  case "$cpuset" in
    ''|*[!0-9,-]*) cpuset_ok=no ;;
    *) cpuset_ok=yes ;;
  esac
  if [ "$cpuset_ok" = no ] \
     || ! printf '%s\n' "$cpuset" | grep -Eqx '[0-9]+(-[0-9]+)?(,[0-9]+(-[0-9]+)?)*'; then
    die "--cpuset-cpus needs CPU numbers or ranges separated by commas, for example 0-3"
  fi
fi
if [ "$repeat_set" = yes ]; then
  case "$repeat" in
    ''|*[!0-9]*|0*) die "--repeat must be a whole number greater than 0" ;;
  esac
fi
for run in $(echo "$runs" | tr ',' ' '); do
  case "$run" in
    js-custom|js-mixed|js-status|ruby-custom|ruby-mixed|ruby-status) ;;
    qjs-custom|qjs-mixed|qjs-status) ;;
    v8-status)
      [ "$engine_build" != campaign ] || die "the run $run needs --engine-build upstream or upstream-san"
      ;;
    v8-fuzzilli)
      # The image build takes d8 from the V8 image. With --no-build, the
      # image of the other fuzzers already holds it.
      [ -n "$v8_image" ] || [ "$no_build" = yes ] || die "the run $run needs --v8-image (d8 of Fuzzilli)"
      ;;
    js-afl-dict|js-nautilus|js-fuzzilli|js-fuzzilli-seeded) ;;
    ruby-afl-dict|ruby-nautilus) ;;
    qjs-afl-dict|qjs-nautilus|qjs-fuzzilli|qjs-fuzzilli-seeded) ;;
    *) die "unknown run $run" ;;
  esac
done

# The selected runs in the run order, each once
selected=
for run in js-custom js-mixed js-status ruby-custom ruby-mixed ruby-status \
           qjs-custom qjs-mixed qjs-status v8-status \
           js-afl-dict js-nautilus js-fuzzilli js-fuzzilli-seeded \
           ruby-afl-dict ruby-nautilus \
           qjs-afl-dict qjs-nautilus qjs-fuzzilli qjs-fuzzilli-seeded v8-fuzzilli; do
  case ",$runs," in
    *",$run,"*) selected="${selected:+$selected }$run" ;;
  esac
done

# The repeats of the selected runs, in the run order: the run names, or
# <run>-1 to <run>-N with --repeat N. Each repeat has its own result folder.
instances=
for run in $selected; do
  if [ "$repeat" -eq 1 ]; then
    instances="${instances:+$instances }$run"
  else
    i=1
    while [ "$i" -le "$repeat" ]; do
      instances="${instances:+$instances }$run-$i"
      i=$((i + 1))
    done
  fi
done

# --only keeps the named repeats, in the run order
if [ "$only_set" = yes ]; then
  only_words=$(echo "$only" | tr ',' ' ')
  seen=" "
  for name in $only_words; do
    case " $instances " in
      *" $name "*) ;;
      *) die "--only: $name is not a run of the selection (runs: $instances)" ;;
    esac
    case "$seen" in
      *" $name "*) die "--only: $name is in the list more than once" ;;
    esac
    seen="$seen$name "
  done
  kept=
  for name in $instances; do
    case "$seen" in
      *" $name "*) kept="${kept:+$kept }$name" ;;
    esac
  done
  instances=$kept
fi

# An option for one run kind needs a run of this kind in the runs that start
# (a repeat <run>-<i> has the kind of its run). The script stops before any
# run, so an option with no effect does not stay hidden.
needs_run_kind() {
  [ "$2" = yes ] || return 0
  for name in $instances; do
    case "$name" in
      *-"$3"|*-"$3"-[0-9]*) return 0 ;;
    esac
  done
  die "$1 needs $4 in the runs (runs: ${instances:-none})"
}
needs_run_kind --mixed-no-det "$mixed_no_det" mixed "a mixed run (js-mixed, ruby-mixed, or qjs-mixed)"
needs_run_kind --afl-dict-no-det "$afl_dict_no_det" afl-dict \
  "an AFL++ run with a dictionary (js-afl-dict, ruby-afl-dict, or qjs-afl-dict)"

# A Nautilus or Fuzzilli run of this start (--only) needs the image of the
# other fuzzers. A repeat <run>-<i> has the kind of its run.
baselines=no
for name in $instances; do
  case "$name" in
    *-nautilus|*-nautilus-[0-9]*|*-fuzzilli|*-fuzzilli-[0-9]*) baselines=yes ;;
    *-fuzzilli-seeded|*-fuzzilli-seeded-[0-9]*) baselines=yes ;;
  esac
done

# --parallel gives the n-th CPU to the n-th repeat. The map holds run@cpu
# pairs, for example js-custom@1,js-mixed@4.
run_mode=sequential
map=
if [ -n "$parallel" ]; then
  if ! printf '%s\n' "$parallel" | grep -Eqx '(0|[1-9][0-9]*)(,(0|[1-9][0-9]*))*'; then
    die "--parallel needs CPU numbers separated by commas, for example 1,4,2,5"
  fi
  cpus=$(echo "$parallel" | tr ',' ' ')
  n_runs=$(count_words "$instances")
  n_cpus=$(count_words "$cpus")
  if [ "$n_runs" -ne "$n_cpus" ]; then
    die "--parallel needs one CPU for each run (runs: $n_runs, CPUs: $n_cpus)"
  fi
  seen=" "
  for cpu in $cpus; do
    case "$seen" in
      *" $cpu "*) die "CPU $cpu is in --parallel more than once" ;;
    esac
    seen="$seen$cpu "
  done
  i=1
  for run in $instances; do
    map="${map:+$map,}$run@$(echo "$parallel" | cut -d, -f"$i")"
    i=$((i + 1))
  done
  run_mode="parallel $map"
fi

root=$(git rev-parse --show-toplevel 2>/dev/null) \
  || die "run the script in the Grammar-Mutator repository"
cd "$root"

# A replay makes the seed sets of campaign/seeds again. So the campaign must
# have used them: each hash of campaign/seeds/hashes.txt must be in its
# versions.txt. A campaign with --new-seed-sets used other seed sets.
if [ -n "$replay" ]; then
  while IFS= read -r line; do
    case "$line" in
      *:*) ;;
      *) continue ;;
    esac
    if ! grep -qxF "$line" "$replay/versions.txt"; then
      die "--replay: the campaign in $replay used other seeds than campaign/seeds (${line%%:*} differs); a replay needs the seed sets of the campaign in campaign/seeds"
    fi
  done < campaign/seeds/hashes.txt
  # The Ruby runs of the campaign used one of the two Ruby seed sets. The
  # replay gives the same set to the replay of the seeds (--ruby-seeds).
  campaign_ruby=$(sed -n 's/^ruby_seeds: //p' "$replay/versions.txt" | head -n 1)
  if [ "$campaign_ruby" != "$ruby_seeds" ]; then
    die "--replay: the Ruby runs of the campaign in $replay used the Ruby seed set ${campaign_ruby:-unknown}, not $ruby_seeds; give --ruby-seeds ${campaign_ruby:-SET}"
  fi
  # The coverage builds have the engine versions of the comparison, so a run
  # of the bug lane (the upstream engines) has no coverage build
  campaign_engines=$(sed -n 's/^engine_build: //p' "$replay/versions.txt" | head -n 1)
  if [ -n "$campaign_engines" ] && [ "$campaign_engines" != campaign ]; then
    die "--replay: the campaign in $replay ran the upstream engines (engine_build: $campaign_engines); the coverage builds have the engine versions of the comparison"
  fi
fi

# --resume and --replay use the seed subset of the campaign: the seed_count
# and seed_max_bytes lines of its versions.txt. A campaign older than the
# option has no line and used all seeds. Print the value of the line $2 of the
# versions.txt $1. $3 is the word for no limit (all or none).
campaign_seed_value() {
  value=$(sed -n "s/^$2: //p" "$1" | head -n 1)
  case "${value:-$3}" in
    "$3") echo "$3" ;;
    *[!0-9]*|0*) die "the $2 line of $1 is not a whole number or $3 ($value)" ;;
    *) echo "$value" ;;
  esac
}
if [ -n "$replay" ]; then
  campaign_count=$(campaign_seed_value "$replay/versions.txt" seed_count all) || exit 1
  if [ "$seed_count_set" = yes ] && [ "$seed_count" != "$campaign_count" ]; then
    die "--replay: the campaign in $replay used the seed count $campaign_count, not $seed_count"
  fi
  seed_count=$campaign_count
  campaign_limit=$(campaign_seed_value "$replay/versions.txt" seed_max_bytes none) || exit 1
  if [ "$seed_max_bytes_set" = yes ] && [ "$seed_max_bytes" != "$campaign_limit" ]; then
    die "--replay: the campaign in $replay used the seed size limit $campaign_limit, not $seed_max_bytes"
  fi
  seed_max_bytes=$campaign_limit
fi
if [ "$resume" = yes ]; then
  campaign_count=$(campaign_seed_value "$out/versions.txt" seed_count all) || exit 1
  if [ "$seed_count_set" = yes ] && [ "$seed_count" != "$campaign_count" ]; then
    die "--resume: --seed-count $seed_count is not the seed count of the stopped campaign ($campaign_count)"
  fi
  seed_count=$campaign_count
  campaign_limit=$(campaign_seed_value "$out/versions.txt" seed_max_bytes none) || exit 1
  if [ "$seed_max_bytes_set" = yes ] && [ "$seed_max_bytes" != "$campaign_limit" ]; then
    die "--resume: --seed-max-bytes $seed_max_bytes is not the seed size limit of the stopped campaign ($campaign_limit)"
  fi
  seed_max_bytes=$campaign_limit
fi

# --resume and --replay use the dictionary choice and the donor choice of
# the campaign: the token_dict and donor_snippets lines of its versions.txt
# (a campaign older than an option has no line and did not use it). An
# option cannot add a dictionary or donors to a campaign that had none.
# Print the yes or no value of the line $2 of the file $1.
campaign_choice() {
  value=$(sed -n "s/^$2: //p" "$1" | head -n 1)
  case "${value:-no}" in
    yes|no) echo "${value:-no}" ;;
    *) die "the $2 line of $1 is not yes or no ($value)" ;;
  esac
}
if [ -n "$replay" ]; then
  campaign_token=$(campaign_choice "$replay/versions.txt" token_dict) || exit 1
  if [ "$token_dict_set" = yes ] && [ "$campaign_token" = no ]; then
    die "--replay: the campaign in $replay used no dictionary of the targets, so --token-dict is wrong"
  fi
  token_dict=$campaign_token
  campaign_donors=$(campaign_choice "$replay/versions.txt" donor_snippets) || exit 1
  if [ "$donor_snippets_set" = yes ] && [ "$campaign_donors" = no ]; then
    die "--replay: the campaign in $replay used no donor snippets, so --donor-snippets is wrong"
  fi
  donor_snippets=$campaign_donors
fi
if [ "$resume" = yes ]; then
  campaign_token=$(campaign_choice "$out/versions.txt" token_dict) || exit 1
  if [ "$token_dict_set" = yes ] && [ "$campaign_token" = no ]; then
    die "--resume: --token-dict is not an option of the stopped campaign"
  fi
  token_dict=$campaign_token
  campaign_donors=$(campaign_choice "$out/versions.txt" donor_snippets) || exit 1
  if [ "$donor_snippets_set" = yes ] && [ "$campaign_donors" = no ]; then
    die "--resume: --donor-snippets is not an option of the stopped campaign"
  fi
  donor_snippets=$campaign_donors
fi

commit=$(git rev-parse --verify --quiet "$ref^{commit}") || die "unknown ref $ref"
short=$(git rev-parse --short "$commit")

# A resume continues the runs of the stopped campaign, so it needs the same
# mutator commit, time, runs, repeats, volume, seeds, Ruby grammar, seed
# import, mutator settings, and afl-fuzz options. The AFL++ commit is
# compared after the image build (see below).
# versions.txt holds them: the commit, the command, and the env_ lines.
if [ "$resume" = yes ]; then
  old_commit=$(sed -n 's/^mutator_commit: //p' "$out/versions.txt" | head -n 1)
  [ "$old_commit" = "$commit" ] \
    || die "--resume: the mutator commit $commit is not the commit of the stopped campaign ($old_commit); give --ref $old_commit"
  old_command=$(sed -n 's/^command: //p' "$out/versions.txt" | head -n 1)
  # Print the value of the option $1 in the command of the stopped
  # campaign, or $2 if the command does not have it
  old_value() {
    printf '%s\n' "$old_command" | awk -v name="$1" -v value="$2" '
      { for (i = 1; i < NF; i++) if ($i == name) { value = $(i + 1); break } }
      END { print value }'
  }
  old_seconds=$(old_value --seconds unknown)
  [ "$old_seconds" = "$seconds" ] \
    || die "--resume: --seconds $seconds is not the time of the stopped campaign ($old_seconds)"
  old_runs=$(old_value --runs unknown)
  [ "$old_runs" = "$runs" ] \
    || die "--resume: --runs $runs is not the runs of the stopped campaign ($old_runs)"
  old_repeat=$(old_value --repeat 1)
  [ "$old_repeat" = "$repeat" ] \
    || die "--resume: --repeat $repeat is not the repeats of the stopped campaign ($old_repeat)"
  # The AFL++ output folders of the stopped campaign are in its volume
  old_volume=$(old_value --volume grammar-mutator-campaign)
  [ "$old_volume" = "$volume" ] \
    || die "--resume: --volume $volume is not the volume of the stopped campaign ($old_volume)"
  # The seeds, the Ruby grammar, and the seed import of the runs. The
  # command has an option only if it is not the default.
  # Stop if the option $1 (default $2) of the stopped campaign is not $3
  same_value() {
    old=$(old_value "$1" "$2")
    [ "$old" = "$3" ] \
      || die "--resume: $1 $3 is not the value of the stopped campaign ($old)"
  }
  same_value --ruby-grammar g4 "$ruby_grammar"
  same_value --ruby-seeds mruby "$ruby_seeds"
  same_value --fuzzilli-import-mode default "$fuzzilli_import_mode"
  same_value --fuzzilli-seed-sample 0 "$fuzzilli_seed_sample"
  same_value --fuzzilli-max-instructions 10000 "$fuzzilli_max_instructions"
  same_value --harness shell "$harness"
  same_value --engine-build campaign "$engine_build"
  same_value --v8-flags none "${v8_flags:-none}"
  # Another V8 image is another V8: the builds of the bug lane and d8 of
  # Fuzzilli come from it. An older campaign did not record the option, so
  # compare it only if the command of the stopped campaign has it.
  case " $old_command " in
    *" --v8-image "*) same_value --v8-image none "${v8_image:-none}" ;;
  esac
  same_value --afl-timeout 1000 "$afl_timeout"
  # Stop if the option $1 (a flag) is in the command of the stopped campaign
  # and $2 is no, or the reverse
  same_flag() {
    case " $old_command " in
      *" $1 "*) [ "$2" = yes ] || die "--resume: the stopped campaign has $1; give it again" ;;
      *) [ "$2" = no ] || die "--resume: $1 is not an option of the stopped campaign" ;;
    esac
  }
  same_flag --mixed-dict "$mixed_dict"
  same_flag --mixed-no-det "$mixed_no_det"
  same_flag --afl-dict-no-det "$afl_dict_no_det"
  same_flag --upstream-seed-sets "$upstream_seed_sets"
  old_envs=$(sed -n 's/^env_\([^:]*\): /\1=/p' "$out/versions.txt" | LC_ALL=C sort | tr '\n' ' ')
  # The pairs have no space and no pattern character (see add_env)
  # shellcheck disable=SC2086
  new_envs=$(for pair in $envs; do echo "$pair"; done | LC_ALL=C sort | tr '\n' ' ')
  [ "$old_envs" = "$new_envs" ] \
    || die "--resume: the mutator settings (--env) are not the settings of the stopped campaign (${old_envs:-none})"
fi
working_tree=clean
if [ -n "$(git status --porcelain)" ]; then
  working_tree=changed
  echo "run-campaign.sh: warning: the working tree has changes; the mutator uses commit $commit" >&2
fi

# A core_pattern pipe makes the kernel start a program at each crash, and
# AFL++ waits for it. The container uses the value of the host.
if [ "$(uname -s)" = Linux ] && [ -r /proc/sys/kernel/core_pattern ]; then
  case "$(cat /proc/sys/kernel/core_pattern)" in
    '|'*)
      echo "run-campaign.sh: warning: core_pattern sends crashes to a program; AFL++ waits for it at each crash. Run: echo core | sudo tee /proc/sys/kernel/core_pattern" >&2
      ;;
  esac
fi

# One campaign at a time for each volume: two campaigns would change the seeds
# of each other. The container has the name of the volume. The triage uses no
# volume.
if [ "$build_only" = no ] && [ -z "$triage" ] \
   && [ -n "$(docker ps -q --filter "name=^${volume}\$")" ]; then
  die "a campaign with the volume $volume is running"
fi

# Keep a Mac awake while this script runs
if [ "$(uname -s)" = Darwin ] && command -v caffeinate >/dev/null 2>&1; then
  caffeinate -i -w $$ &
fi

image="grammar-mutator-campaign:$short"

if [ "$no_build" = yes ]; then
  # Use the images as they are. Each image must exist.
  need_image() {
    docker image inspect "$1" > /dev/null 2>&1 \
      || die "--no-build: there is no image $1; build it first (--build-only)"
  }
  need_image "$image"
  if [ "$baselines" = yes ]; then
    campaign_image=$image
    image="grammar-mutator-baselines:$short"
    need_image "$image"
  fi
  if [ -n "$triage" ] || [ "$engine_build" != campaign ]; then
    image="grammar-mutator-triage:$short"
    need_image "$image"
  fi
  echo "[*] Use the image $image as it is (--no-build)"
else
  # The context folder holds the mutator commit and the tools of the working
  # tree. python/ holds the Python package: the campaign modules, the
  # JavaScript seed recipe, and the harness check. harness/ holds the harness
  # sources and the status header. coverage-build/ holds the inputs of the
  # engine builds of the coverage builds. These are the compiler wrapper, the
  # mruby build configuration, and the option and macro lines of the proof
  # files. coverage/ holds the files of the late layer: the check of the
  # coverage builds, the trap script and header, and the full proof files.
  # standard-texts/ holds the files of standard literal texts (--token-dict).
  context=$(mktemp -d "${TMPDIR:-/tmp}/gm-campaign.XXXXXX")
  trap 'rm -rf "${context:?}"' EXIT
  git archive --format=tar -o "$context/mutator.tar" "$commit"
  mkdir "$context/tools" "$context/tools/python" "$context/tools/harness" \
    "$context/tools/coverage" "$context/tools/coverage-build" \
    "$context/tools/coverage-build/proofs"
  cp campaign/in-container.sh src/benchmark/platform.sh "$context/tools/"
  cp pyproject.toml uv.lock .python-version "$context/tools/python/"
  tar -cf - --exclude=__pycache__ tools | tar -xf - -C "$context/tools/python"
  cp campaign/harness/*.c campaign/harness/*.h include/grammar_mutator_status.h \
    "$context/tools/harness/"
  cp campaign/coverage/cov-clang campaign/coverage/mruby.rb "$context/tools/coverage-build/"
  for proofs in campaign/coverage/proofs/*.txt; do
    grep -E '^(option|macro) ' "$proofs" > "$context/tools/coverage-build/proofs/${proofs##*/}" || true
  done
  cp campaign/coverage/cov-check campaign/coverage/cov-traps campaign/coverage/cov-trap.h \
    "$context/tools/coverage/"
  cp -R campaign/coverage/proofs "$context/tools/coverage/proofs"
  # The files of standard literal texts of the languages (--token-dict)
  cp -R grammars/standard-texts "$context/tools/standard-texts"
  if [ -d campaign/seeds ]; then
    cp -R campaign/seeds "$context/tools/seeds"
  fi

  echo "[*] Build the image $image (mutator commit $commit)"
  if [ -n "$jobs" ]; then
    set -- --build-arg "MAKE_JOBS=$jobs"
  else
    set --
  fi
  # Without --aflpp-commit, the build uses the default of the Dockerfile and
  # keeps the layer cache of the earlier builds
  if [ -n "$aflpp_commit" ]; then
    docker build "$@" --build-arg "AFLPP_COMMIT=$aflpp_commit" \
      -f campaign/Dockerfile -t "$image" "$context"
  else
    docker build "$@" -f campaign/Dockerfile -t "$image" "$context"
  fi

  # --v8-image gives the next images the V8 builds: d8 of Fuzzilli to the
  # image of the other fuzzers, and the builds of the bug lane to the triage
  # image
  if [ -n "$v8_image" ]; then
    set -- "$@" --build-arg "V8_IMAGE=$v8_image"
  fi

  # The image of the other fuzzers starts from the campaign image. Its context
  # is campaign/baselines/ of the working tree.
  if [ "$baselines" = yes ]; then
    campaign_image=$image
    image="grammar-mutator-baselines:$short"
    echo "[*] Build the image $image of the other fuzzers"
    docker build "$@" --build-arg "BASE_IMAGE=$campaign_image" \
      -f campaign/baselines/Dockerfile -t "$image" campaign/baselines
  fi

  # The triage image (the sanitizer builds) starts from the campaign image.
  # Its context is campaign/triage/ of the working tree. The bug lane
  # (--engine-build upstream or upstream-san) runs in it too.
  if [ -n "$triage" ] || [ "$engine_build" != campaign ]; then
    campaign_image=$image
    image="grammar-mutator-triage:$short"
    echo "[*] Build the image $image of the sanitizer builds"
    docker build "$@" --build-arg "BASE_IMAGE=$campaign_image" \
      -f campaign/triage/Dockerfile -t "$image" campaign/triage
  fi
fi

if [ "$build_only" = yes ]; then
  echo "[+] The image $image is ready"
  exit 0
fi

# --triage: one container with no network replays the crash files on the
# sanitizer builds (doc/triage.md). It needs no seeds and no work volume.
# The result folder is --out, or the next free DIR/triage[-N]. The triage
# leaves a result only at its end, when it writes README.md: else the
# script removes the folder that it made.
if [ -n "$triage" ]; then
  new_folder=no
  if [ -z "$out" ]; then
    out=$triage/triage
    n=2
    while [ -e "$out" ]; do
      out=$triage/triage-$n
      n=$((n + 1))
    done
    new_folder=yes
  fi
  mkdir -p "$out"
  out=$(cd "$out" && pwd)
  name=$(basename "$out")
  image_id=$(docker image inspect -f '{{.Id}}' "$image")
  echo "[*] Replay the crash files below $triage on the sanitizer builds; the result goes to $out"
  status=0
  docker run --rm --init --network none ${cpuset:+--cpuset-cpus "$cpuset"} \
    -v "$triage:/campaign:ro" -v "$out:/results/$name" \
    -e GM_MUTATOR_COMMIT="$commit" -e GM_IMAGE_ID="$image_id" \
    -e GM_TOOLS_COMMIT="$(git rev-parse HEAD)" -e GM_WORKING_TREE="$working_tree" \
    "$image" /opt/campaign/in-container.sh --result "/results/$name" --triage /campaign \
    || status=$?
  # The container writes its files as root (see the campaign below). Give
  # only the files of the triage to the user.
  if [ "$(uname -s)" = Linux ] && [ "$(id -u)" -ne 0 ]; then
    case "$(docker info --format '{{.SecurityOptions}}' 2>/dev/null)" in
      *name=rootless*) ;;
      *)
        paths=
        for path in "$out"/README.md "$out"/report.md "$out"/versions.txt "$out"/inputs "$out"/*.json; do
          if [ -e "$path" ]; then
            paths="$paths /result/${path##*/}"
          fi
        done
        # The paths are fixed names and build names without spaces
        # shellcheck disable=SC2086
        [ -z "$paths" ] || docker run --rm -v "$out:/result" "$image" chown -R "$(id -u):$(id -g)" $paths \
          || echo "run-campaign.sh: warning: cannot give the files in $out to the user" >&2
        ;;
    esac
  fi
  if [ "$new_folder" = yes ] && [ ! -e "$out/README.md" ]; then
    rm -rf "$out"
  fi
  exit "$status"
fi

# A resume needs the AFL++ commit of the stopped campaign. The default of
# the Dockerfile can be newer than that commit. So compare the commit of the
# image with the afl_commit line of versions.txt.
if [ "$resume" = yes ]; then
  old_afl=$(sed -n 's/^afl_commit: //p' "$out/versions.txt" | head -n 1)
  [ -n "$old_afl" ] || die "--resume: versions.txt has no afl_commit line"
  new_afl=$(docker run --rm "$image" git -C /opt/aflplusplus rev-parse HEAD)
  [ "$new_afl" = "$old_afl" ] \
    || die "--resume: the image has the AFL++ commit $new_afl, not the commit of the stopped campaign ($old_afl); give --aflpp-commit $old_afl"
fi

# The result folder: --out, or the next free doc/campaigns/<UTC date>[-N]
# (doc/validity/<UTC date>[-N] with --validity, DIR/coverage[-N] with
# --replay DIR)
new_folder=no
if [ -z "$out" ]; then
  if [ -n "$replay" ]; then
    base=$replay/coverage
  elif [ "$validity" = yes ]; then
    base=doc/validity/$(date -u +%Y-%m-%d)
  else
    base=doc/campaigns/$(date -u +%Y-%m-%d)
  fi
  out=$base
  n=2
  while [ -e "$out" ]; do
    out=$base-$n
    n=$((n + 1))
  done
  new_folder=yes
fi
mkdir -p "$out"
out=$(cd "$out" && pwd)

# The command without --out: a path can hold the user name
if [ -n "$replay" ]; then
  command_line="campaign/run-campaign.sh --replay ${replay##*/} --ref $ref"
  run_mode=replay
elif [ "$validity" = yes ]; then
  command_line="campaign/run-campaign.sh --validity --ref $ref"
  run_mode=validity
else
  command_line="campaign/run-campaign.sh --seconds $seconds --runs $runs --ref $ref"
fi
if [ -n "$aflpp_commit" ]; then
  command_line="$command_line --aflpp-commit $aflpp_commit"
fi
if [ "$repeat" -ne 1 ]; then
  command_line="$command_line --repeat $repeat"
fi
if [ "$only_set" = yes ]; then
  command_line="$command_line --only $only"
fi
if [ -n "$parallel" ]; then
  command_line="$command_line --parallel $parallel"
fi
if [ -n "$cpuset" ]; then
  command_line="$command_line --cpuset-cpus $cpuset"
fi
if [ "$new_seed_sets" = yes ]; then
  command_line="$command_line --new-seed-sets"
fi
if [ "$ruby_seeds" != mruby ]; then
  command_line="$command_line --ruby-seeds $ruby_seeds"
fi
if [ "$ruby_grammar" != g4 ]; then
  command_line="$command_line --ruby-grammar $ruby_grammar"
fi
if [ "$allow_network" = yes ]; then
  command_line="$command_line --allow-network"
fi
if [ "$volume" != grammar-mutator-campaign ]; then
  command_line="$command_line --volume $volume"
fi
for pair in $envs; do
  command_line="$command_line --env $pair"
done
if [ "$fuzzilli_import_mode" != default ]; then
  command_line="$command_line --fuzzilli-import-mode $fuzzilli_import_mode"
fi
if [ "$fuzzilli_seed_sample" -gt 0 ]; then
  command_line="$command_line --fuzzilli-seed-sample $fuzzilli_seed_sample"
fi
if [ "$fuzzilli_max_instructions" != 10000 ]; then
  command_line="$command_line --fuzzilli-max-instructions $fuzzilli_max_instructions"
fi
if [ "$harness" != shell ]; then
  command_line="$command_line --harness $harness"
fi
if [ "$engine_build" != campaign ]; then
  command_line="$command_line --engine-build $engine_build"
fi
if [ "$upstream_seed_sets" = yes ]; then
  command_line="$command_line --upstream-seed-sets"
fi
if [ -n "$v8_flags" ]; then
  command_line="$command_line --v8-flags $v8_flags"
fi
if [ -n "$v8_image" ]; then
  command_line="$command_line --v8-image $v8_image"
fi
if [ "$afl_timeout" != 1000 ]; then
  command_line="$command_line --afl-timeout $afl_timeout"
fi
if [ "$mixed_dict" = yes ]; then
  command_line="$command_line --mixed-dict"
fi
if [ "$mixed_no_det" = yes ]; then
  command_line="$command_line --mixed-no-det"
fi
if [ "$afl_dict_no_det" = yes ]; then
  command_line="$command_line --afl-dict-no-det"
fi
if [ "$validity_targets_set" = yes ]; then
  command_line="$command_line --validity-targets $validity_targets"
fi
if [ "$seed_count_set" = yes ]; then
  command_line="$command_line --seed-count $seed_count"
fi
if [ "$seed_max_bytes_set" = yes ]; then
  command_line="$command_line --seed-max-bytes $seed_max_bytes"
fi
if [ "$token_dict_set" = yes ]; then
  command_line="$command_line --token-dict"
fi
if [ "$donor_snippets_set" = yes ]; then
  command_line="$command_line --donor-snippets"
fi

image_id=$(docker image inspect -f '{{.Id}}' "$image")
# A resume keeps versions.txt of the stopped campaign. The image of a resume
# can be a new build of the same commits, for example on a new machine.
if [ "$resume" = yes ]; then
  echo "resume: $(date -u +%Y-%m-%dT%H:%M:%SZ) image_id $image_id" >> "$out/versions.txt"
else
  {
    echo "mutator_ref: $ref"
    echo "mutator_commit: $commit"
    echo "working_tree: $working_tree"
    # The campaign tools (scripts, Python package, harnesses, exclude lists)
    # come from the working tree
    echo "tools_commit: $(git rev-parse HEAD)"
    echo "base_image: $(sed -n 's/^FROM //p' campaign/Dockerfile)"
    # The versions in the image, read from the image
    # shellcheck disable=SC2016
    docker run --rm "$image" sh -c '
      echo "afl_commit: $(git -C /opt/aflplusplus rev-parse HEAD)"
      echo "jerryscript: $(/opt/jerryscript-3.0.0/build/bin/jerry --version 2>&1 | head -n 1)"
      echo "mruby: $(/opt/mruby-4.0.0/bin/mruby --version 2>&1 | head -n 1)"
      echo "quickjs: $(cat /opt/quickjs-2788d71e/VERSION) (commit 2788d71e)"
      echo "clang: $(clang-18 --version | head -n 1)"
      dpkg-query -W -f="package_\${Package}: \${Version}\n" clang-18 llvm-18 libc6 gcc-13
      if [ -f /opt/fuzzilli/COMMIT ]; then
        echo "fuzzilli_commit: $(cat /opt/fuzzilli/COMMIT)"
        echo "swift: $(cat /opt/fuzzilli/SWIFT_VERSION)"
        echo "nautilus_commit: $(cat /opt/nautilus/COMMIT)"
        echo "rust: $(cat /opt/nautilus/RUST_VERSION)"
        echo "node: $(node --version)"
      fi
      if [ -f /opt/fuzzilli-targets/v8/REVISION ]; then
        echo "fuzzilli_v8: $(paste -sd " " /opt/fuzzilli-targets/v8/REVISION)"
      fi'
    if [ "$baselines" = yes ]; then
      echo "campaign_image_id: $(docker image inspect -f '{{.Id}}' "$campaign_image")"
    fi
    echo "image_id: $image_id"
    echo "command: $command_line"
    echo "run_mode: $run_mode"
    echo "seed_count: $seed_count"
    echo "seed_max_bytes: $seed_max_bytes"
    echo "token_dict: $token_dict"
    echo "donor_snippets: $donor_snippets"
    echo "v8_flags: ${v8_flags:-none}"
    for pair in $envs; do
      echo "env_${pair%%=*}: ${pair#*=}"
    done
    if [ "$baselines" = yes ]; then
      echo "fuzzilli_import_mode: $fuzzilli_import_mode"
      echo "fuzzilli_seed_sample: $fuzzilli_seed_sample"
      echo "fuzzilli_max_instructions: $fuzzilli_max_instructions"
    fi
  } > "$out/versions.txt"
fi

set -- --seconds "$seconds" --runs "$runs"
if [ "$repeat" -ne 1 ]; then
  set -- "$@" --repeat "$repeat"
fi
if [ "$only_set" = yes ]; then
  set -- "$@" --only "$only"
fi
if [ -n "$parallel" ]; then
  set -- "$@" --parallel "$map"
fi
if [ "$resume" = yes ]; then
  set -- "$@" --resume
fi
if [ "$new_seed_sets" = yes ]; then
  set -- "$@" --new-seed-sets
fi
for pair in $envs; do
  set -- "$@" --env "$pair"
done
if [ "$fuzzilli_import_mode" != default ]; then
  set -- "$@" --fuzzilli-import-mode "$fuzzilli_import_mode"
fi
if [ "$fuzzilli_seed_sample" -gt 0 ]; then
  set -- "$@" --fuzzilli-seed-sample "$fuzzilli_seed_sample"
fi
set -- "$@" --fuzzilli-max-instructions "$fuzzilli_max_instructions"
set -- "$@" --harness "$harness" --afl-timeout "$afl_timeout"
if [ "$mixed_dict" = yes ]; then
  set -- "$@" --mixed-dict
fi
if [ "$mixed_no_det" = yes ]; then
  set -- "$@" --mixed-no-det
fi
if [ "$afl_dict_no_det" = yes ]; then
  set -- "$@" --afl-dict-no-det
fi
if [ "$token_dict" = yes ]; then
  set -- "$@" --token-dict
fi
if [ "$donor_snippets" = yes ]; then
  set -- "$@" --donor-snippets
fi
# The validity check takes the time limit, the mutator settings, and the
# targets
if [ "$validity" = yes ]; then
  set -- --validity --afl-timeout "$afl_timeout"
  for pair in $envs; do
    set -- "$@" --env "$pair"
  done
  if [ "$validity_targets_set" = yes ]; then
    set -- "$@" --validity-targets "$validity_targets"
  fi
fi
if [ -n "$replay" ]; then
  set -- --replay /campaign
fi
if [ "$seed_count" != all ]; then
  set -- "$@" --seed-count "$seed_count"
fi
if [ "$seed_max_bytes" != none ]; then
  set -- "$@" --seed-max-bytes "$seed_max_bytes"
fi
set -- "$@" --ruby-seeds "$ruby_seeds" --ruby-grammar "$ruby_grammar"
if [ "$engine_build" != campaign ]; then
  set -- "$@" --engine-build "$engine_build"
fi
if [ "$upstream_seed_sets" = yes ]; then
  set -- "$@" --upstream-seed-sets
fi
if [ -n "$v8_flags" ]; then
  set -- "$@" --v8-flags "$v8_flags"
fi

# The container cannot see the CPU model of the host on all machines
if [ "$(uname -s)" = Darwin ]; then
  host_system="$(sw_vers -productName) $(sw_vers -productVersion)"
  host_cpu=$(sysctl -n machdep.cpu.brand_string 2>/dev/null || echo unknown)
else
  host_system=$(uname -sr)
  host_cpu=$(sed -n 's/^model name[[:space:]]*: //p' /proc/cpuinfo 2>/dev/null | head -n 1)
fi

name=$(basename "$out")
if [ -n "$replay" ]; then
  echo "[*] Replay the queues of $replay; the result goes to $out"
  result_files="README.md platform.txt versions.txt"
elif [ "$validity" = yes ]; then
  echo "[*] Run the validity check; the result goes to $out"
  result_files="README.md platform.txt versions.txt settings.txt"
else
  echo "[*] Run the campaign; the result goes to $out"
  result_files="README.md platform.txt versions.txt seed-sets $instances"
fi
# A trap (not an ignored signal) lets Ctrl-C and a hangup reach "docker run",
# which passes them to the container. The script then waits for the container
# to stop.
trap 'echo "run-campaign.sh: stopping the campaign" >&2' INT HUP
status=0
# The download of the test suites needs the network. The runs do not: a seed
# or a mutated output must not reach the network. So the download runs in
# its own container first.
echo "[*] Download the test suites into the volume $volume"
docker run --rm --init ${cpuset:+--cpuset-cpus "$cpuset"} --name "$volume" -v "$volume:/work" \
  "$image" /opt/campaign/in-container.sh --fetch-only \
  || status=$?
network=none
if [ "$allow_network" = yes ]; then
  network=default
fi
[ "$status" -ne 0 ] || docker run --rm --init --network "$network" \
  ${cpuset:+--cpuset-cpus "$cpuset"} --stop-timeout 120 --name "$volume" \
  -v "$volume:/work" -v "$out:/results/$name" \
  ${replay:+-v} ${replay:+"$replay:/campaign:ro"} \
  --tmpfs /afl-tmp:rw,size=256m \
  -e GM_DOCKER_CPUS="$(docker info --format '{{.NCPU}}')" \
  -e GM_DOCKER_MEMORY="$(docker info --format '{{.MemTotal}}')" \
  -e GM_HOST_SYSTEM="$host_system" -e GM_HOST_CPU="${host_cpu:-unknown}" \
  -e GM_MUTATOR_COMMIT="$commit" -e GM_IMAGE_ID="$image_id" \
  "$image" /opt/campaign/in-container.sh --result "/results/$name" "$@" \
  || status=$?

# On a Linux host, the container writes its files as root. Give the files of
# the campaign (not all of --out) to the user who runs this script. Rootless
# Docker writes them as this user, and a chown would give them to another ID.
if [ "$(uname -s)" = Linux ] && [ "$(id -u)" -ne 0 ]; then
  case "$(docker info --format '{{.SecurityOptions}}' 2>/dev/null)" in
    *name=rootless*) ;;
    *)
      paths=
      for path in $result_files; do
        if [ -e "$out/$path" ]; then
          paths="$paths /result/$path"
        fi
      done
      # One results file for each target of the validity check
      if [ "$validity" = yes ]; then
        for file in "$out"/results-*.tsv; do
          if [ -e "$file" ]; then
            paths="$paths /result/${file##*/}"
          fi
        done
      fi
      # One folder for each replayed corpus. The replay writes replay.log
      # first, and run names have no spaces.
      if [ -n "$replay" ]; then
        for file in "$out"/*/replay.log; do
          if [ -e "$file" ]; then
            folder=${file%/replay.log}
            paths="$paths /result/${folder##*/}"
          fi
        done
      fi
      # The paths are fixed names without spaces
      # shellcheck disable=SC2086
      docker run --rm -v "$out:/result" "$image" \
        chown -R "$(id -u):$(id -g)" $paths \
        || echo "run-campaign.sh: warning: cannot give the files in $out to the user" >&2
      ;;
  esac
fi

# A campaign that stopped before its first run leaves no result. A validity
# check leaves a result only at its end, when it writes settings.txt. A
# replay leaves a result only at its end, when it writes README.md. Remove
# the folder that this script made, so that the next campaign gets its name.
# For a campaign: the first match of the glob, or the glob itself.
if [ -n "$replay" ]; then
  set -- "$out/README.md"
elif [ "$validity" = yes ]; then
  set -- "$out/settings.txt"
else
  set -- "$out"/*/run.txt
fi
if [ "$new_folder" = yes ] && [ ! -e "$1" ]; then
  rm -rf "${out:?}"
  echo "run-campaign.sh: the campaign stopped before its first result; no result" >&2
  exit "$status"
fi
echo "[*] The result is in $out"
exit "$status"
