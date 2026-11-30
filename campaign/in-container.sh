#!/bin/bash
# Run the smoke campaign in the container. campaign/run-campaign.sh starts
# this script. /work is the Docker volume of the work data. The result folder
# on the host is mounted under its own name, so that report.py names a new
# README.md after it.
#
# Usage: in-container.sh [--seconds N] [--runs LIST] [--new-seed-sets]
#                        [--result DIR] [--env NAME=VALUE]...
set -eu

seconds=14400
runs=js-custom,js-mixed,ruby-custom,ruby-mixed
new_seed_sets=no
RESULT=/result
# The mutator settings of --env. run-campaign.sh checks them.
envs=()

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
    *) die "unknown option $1" ;;
  esac
  shift
done

TOOLS=/opt/campaign
JERRY=/opt/jerryscript-3.0.0/build/bin/jerry
MRUBY=/opt/mruby-4.0.0/bin/mruby
WORK=/work
FETCH=$WORK/js-fetch
SEEDS=$WORK/seeds
LOGS=$WORK/logs

# The runs in their fixed order
RUN_ORDER="js-custom js-mixed ruby-custom ruby-mixed"

# The time limit of the tree parse of the JavaScript seeds in seconds. A
# seed without a tree file is parsed by the mutator instead.
PARSE_LIMIT=3600

# The time after the planned end of a run, and after a stop, before the run
# is stopped by force (SIGINT, then SIGKILL)
GUARD_SECONDS=900
KILL_AFTER=60

log() {
  echo "[*] $(date -u +%H:%M:%S) $*"
}

collect() {
  python3 "$TOOLS/collect.py" "$@"
}

# The process of the long step or of the run that is active now
step_pid=
current_run=
current_out=
report_failed=no

report() {
  # The report needs at least one run folder
  if ! compgen -G "$RESULT/*/run.txt" > /dev/null; then
    return 0
  fi
  if ! python3 "$TOOLS/report.py" "$RESULT"; then
    echo "in-container.sh: report.py failed" >&2
    report_failed=yes
  fi
}

# Collect one run. Keep the end of the AFL++ output if the run failed.
finish_run() {
  local run=$1 out=$2 status=$3
  collect run "$out/default" "$RESULT/$run" --exit-code "$status"
  if [ "$status" -ne 0 ]; then
    tail -n 30 "$out/afl-fuzz.log" > "$RESULT/$run/afl-fuzz-end.txt" 2>/dev/null || true
  fi
}

# On Ctrl-C, "docker stop", or a hangup: stop the active step or run. A run
# is collected. Then write the report. The runs that finished stay in the
# result folder.
on_stop() {
  trap '' INT TERM HUP
  echo "in-container.sh: stopped" >&2
  if [ -n "$step_pid" ]; then
    if [ -n "$current_run" ]; then
      kill -INT "$step_pid" 2>/dev/null || true
    else
      kill -TERM "$step_pid" 2>/dev/null || true
    fi
    status=0
    wait "$step_pid" || status=$?
    if [ -n "$current_run" ]; then
      finish_run "$current_run" "$current_out" "$status"
    fi
  fi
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

mkdir -p "$LOGS" "$SEEDS"

"$TOOLS/platform.sh" > "$RESULT/platform.txt"
{
  echo "host_system: ${GM_HOST_SYSTEM:-unknown}"
  echo "host_cpu: ${GM_HOST_CPU:-unknown}"
  echo "docker_cpus: ${GM_DOCKER_CPUS:-unknown}"
  echo "docker_memory: ${GM_DOCKER_MEMORY:-unknown}"
} >> "$RESULT/platform.txt"

# The JavaScript seeds come from the pinned test suites. The download stays in
# the volume. The seed tool needs an empty seeds folder, so the seeds are made
# again from the download each time.
log "make the JavaScript seeds from the test suites"
rm -rf "${FETCH:?}/seeds"
step python3 "$TOOLS/js-seed-tool/get_seeds.py" fetch "$FETCH" > "$LOGS/fetch.log" 2>&1 \
  || { tail -20 "$LOGS/fetch.log"; die "the seed download failed"; }

if [ "$new_seed_sets" = yes ]; then
  new=$WORK/new-seed-sets
  rm -rf "${new:?}"
  mkdir -p "$new/flat" "$RESULT/seed-sets"

  log "keep the JavaScript seeds that JerryScript runs"
  step python3 "$TOOLS/js-seed-tool/get_seeds.py" filter --cmd "$JERRY {shims} {seed}" \
    "$FETCH/seeds" "$new/kept" > "$LOGS/filter.log" 2>&1 \
    || { tail -20 "$LOGS/filter.log"; die "the seed filter failed"; }
  find "$new/kept" -type f -exec cp -t "$new/flat" {} +

  log "minimize the kept seeds with afl-cmin ($(find "$new/flat" -type f | wc -l) seeds)"
  AFL_SKIP_CPUFREQ=1 step afl-cmin -i "$new/flat" -o "$new/cmin" -T all -t 1000 \
    -- "$JERRY" "$FETCH/shims.js" @@ > "$LOGS/cmin.log" 2>&1 \
    || { tail -20 "$LOGS/cmin.log"; die "afl-cmin failed"; }
  find "$new/cmin" -maxdepth 1 -type f ! -name '.*' -exec basename {} \; \
    | LC_ALL=C sort > "$RESULT/seed-sets/javascript.txt"

  log "make the Ruby seeds"
  /opt/gm-ruby/grammar_generator-ruby 100 1000 "$new/ruby" "$new/ruby-trees" 1 \
    > "$LOGS/generator.log" 2>&1 \
    || { tail -20 "$LOGS/generator.log"; die "the Ruby seed generator failed"; }
  cp -R "$new/ruby" "$RESULT/seed-sets/ruby"

  js_list=$RESULT/seed-sets/javascript.txt
  ruby_set=$RESULT/seed-sets/ruby
  seed_sets=new
else
  js_list=$TOOLS/seeds/javascript.txt
  ruby_set=$TOOLS/seeds/ruby
  seed_sets=committed
  if [ ! -f "$js_list" ] || [ ! -d "$ruby_set" ] \
     || [ ! -f "$TOOLS/seeds/hashes.txt" ]; then
    die "no committed seed sets in campaign/seeds; use --new-seed-sets"
  fi
fi

log "select the seed sets"
collect select "$js_list" "$FETCH/seeds" "$SEEDS/js" > /dev/null
rm -rf "${SEEDS:?}/ruby"
cp -R "$ruby_set" "$SEEDS/ruby"
cp "$FETCH/shims.js" "$SEEDS/shims.js"
collect hashes "$SEEDS/js" "$SEEDS/ruby" "$SEEDS/shims.js" > "$WORK/hashes.txt"
if [ "$seed_sets" = new ]; then
  cp "$WORK/hashes.txt" "$RESULT/seed-sets/hashes.txt"
elif ! collect check-hashes "$TOOLS/seeds/hashes.txt" \
    "$SEEDS/js" "$SEEDS/ruby" "$SEEDS/shims.js"; then
  # The seed names are the same, but the seed tool or shims.js changed the
  # content. A campaign with other seeds cannot be compared with the
  # baseline.
  die "the seeds are not the committed seed sets; make new seed sets with --new-seed-sets (this starts a new baseline)"
fi
{
  cat "$WORK/hashes.txt"
  echo "seed_sets: $seed_sets"
} >> "$RESULT/versions.txt"

# The settings of every run. The mutator and AFL++ use their defaults for
# everything else.
export AFL_NO_UI=1
export AFL_SKIP_CPUFREQ=1
export AFL_I_DONT_CARE_ABOUT_MISSING_CRASHES=1
export AFL_TMPDIR=/afl-tmp
export GRAMMAR_MUTATOR_STATS_SECONDS=60
for pair in "${envs[@]}"; do
  export "${pair?}"
  log "mutator setting $pair"
done

stamp=$(date -u +%Y%m%dT%H%M%SZ)

for run in $RUN_ORDER; do
  case ",$runs," in
    *",$run,"*) ;;
    *) continue ;;
  esac
  case "$run" in
    js-*)
      seeds=$SEEDS/js
      library=/opt/gm-js/libgrammarmutator-javascript.so
      target=("$JERRY" "$SEEDS/shims.js" @@)
      ;;
    ruby-*)
      seeds=$SEEDS/ruby
      library=/opt/gm-ruby/libgrammarmutator-ruby.so
      target=("$MRUBY" @@)
      ;;
  esac
  out=$WORK/runs/$stamp/$run
  dest=$RESULT/$run
  rm -rf "${dest:?}"
  mkdir -p "$out/default" "$dest"

  # The JavaScript runs get the tree files of the seeds. The parse takes
  # minutes, so it runs once for each campaign.
  trees=0
  if [ "$run" = js-custom ] || [ "$run" = js-mixed ]; then
    js_trees=$WORK/runs/$stamp/js-trees
    if [ ! -d "$js_trees" ]; then
      log "parse the JavaScript seeds into trees"
      step timeout "$PARSE_LIMIT" /opt/gm-js/grammar_parser-javascript \
        "$seeds" "$js_trees.tmp" > "$WORK/runs/$stamp/parse.log" 2>&1 || true
      mkdir -p "$js_trees.tmp"
      mv "$js_trees.tmp" "$js_trees"
    fi
    cp -R "$js_trees" "$out/default/trees"
    trees=$(find "$out/default/trees" -type f | wc -l)
  fi
  {
    echo "run: $run"
    echo "start_utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "planned_seconds: $seconds"
    echo "seeds: $(find "$seeds" -type f | wc -l)"
    echo "seed_trees: $trees"
    echo "mutator_commit: ${GM_MUTATOR_COMMIT:-unknown}"
    echo "image_id: ${GM_IMAGE_ID:-unknown}"
  } > "$dest/run.txt"

  if [ "${run#*-}" = custom ]; then
    export AFL_CUSTOM_MUTATOR_ONLY=1
  else
    unset AFL_CUSTOM_MUTATOR_ONLY
  fi
  export AFL_CUSTOM_MUTATOR_LIBRARY=$library

  log "$run: fuzz for $seconds s"
  current_run=$run
  current_out=$out
  # A custom mutator that hangs does not give control back to AFL++, so
  # SIGINT alone cannot stop the run. --kill-after sends SIGKILL then.
  status=0
  step timeout --signal=INT --kill-after="$KILL_AFTER" \
    $((10#$seconds + GUARD_SECONDS)) \
    afl-fuzz -i "$seeds" -o "$out" -V "$seconds" -t 1000 -- "${target[@]}" \
    > "$out/afl-fuzz.log" 2>&1 || status=$?
  current_run=
  finish_run "$run" "$out" "$status"
  log "$run: done, exit status $status"
done

report
if [ "$report_failed" = yes ]; then
  exit 1
fi
log "the campaign is done"
