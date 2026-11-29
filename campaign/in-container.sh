#!/bin/bash
# Run the smoke campaign in the container. campaign/run-campaign.sh starts
# this script. /work is the Docker volume of the work data. The result folder
# on the host is mounted under its own name, so that report.py names a new
# README.md after it.
#
# Usage: in-container.sh [--seconds N] [--runs LIST] [--new-seed-sets]
#                        [--result DIR]
set -eu

seconds=14400
runs=js-custom,js-mixed,ruby-custom,ruby-mixed
new_seed_sets=no
RESULT=/result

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

log() {
  echo "[*] $(date -u +%H:%M:%S) $*"
}

collect() {
  python3 "$TOOLS/collect.py" "$@"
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
python3 "$TOOLS/js-seed-tool/get_seeds.py" fetch "$FETCH" > "$LOGS/fetch.log" 2>&1 \
  || { tail -20 "$LOGS/fetch.log"; die "the seed download failed"; }

if [ "$new_seed_sets" = yes ]; then
  new=$WORK/new-seed-sets
  rm -rf "${new:?}"
  mkdir -p "$new/flat" "$RESULT/seed-sets"

  log "keep the JavaScript seeds that JerryScript runs"
  python3 "$TOOLS/js-seed-tool/get_seeds.py" filter --cmd "$JERRY {shims} {seed}" \
    "$FETCH/seeds" "$new/kept" > "$LOGS/filter.log" 2>&1 \
    || { tail -20 "$LOGS/filter.log"; die "the seed filter failed"; }
  find "$new/kept" -type f -exec cp -t "$new/flat" {} +

  log "minimize the kept seeds with afl-cmin ($(find "$new/flat" -type f | wc -l) seeds)"
  AFL_SKIP_CPUFREQ=1 afl-cmin -i "$new/flat" -o "$new/cmin" -T all -t 1000 \
    -- "$JERRY" "$FETCH/shims.js" @@ > "$LOGS/cmin.log" 2>&1 \
    || { tail -20 "$LOGS/cmin.log"; die "afl-cmin failed"; }
  find "$new/cmin" -maxdepth 1 -type f ! -name '.*' -exec basename {} \; \
    | LC_ALL=C sort > "$RESULT/seed-sets/javascript.txt"

  log "make the Ruby seeds"
  /opt/gm-ruby/grammar_generator-ruby 100 1000 "$new/ruby" "$new/ruby-trees" 1 \
    > "$LOGS/generator.log" 2>&1
  cp -R "$new/ruby" "$RESULT/seed-sets/ruby"

  js_list=$RESULT/seed-sets/javascript.txt
  ruby_set=$RESULT/seed-sets/ruby
  seed_sets=new
else
  js_list=$TOOLS/seeds/javascript.txt
  ruby_set=$TOOLS/seeds/ruby
  seed_sets=committed
  [ -f "$js_list" ] && [ -d "$ruby_set" ] \
    || die "no committed seed sets in campaign/seeds; use --new-seed-sets"
fi

log "select the seed sets"
collect select "$js_list" "$FETCH/seeds" "$SEEDS/js" > /dev/null
rm -rf "${SEEDS:?}/ruby"
cp -R "$ruby_set" "$SEEDS/ruby"
cp "$FETCH/shims.js" "$SEEDS/shims.js"
{
  echo "seeds_javascript_sha256: $(collect seed-sha "$SEEDS/js")"
  echo "seeds_ruby_sha256: $(collect seed-sha "$SEEDS/ruby")"
  echo "shims_sha256: $(sha256sum "$SEEDS/shims.js" | cut -d ' ' -f 1)"
  echo "seed_sets: $seed_sets"
} >> "$RESULT/versions.txt"

# The settings of every run. The mutator and AFL++ use their defaults for
# everything else.
export AFL_NO_UI=1
export AFL_SKIP_CPUFREQ=1
export AFL_I_DONT_CARE_ABOUT_MISSING_CRASHES=1
export AFL_TMPDIR=/afl-tmp
export GRAMMAR_MUTATOR_STATS_SECONDS=60

stamp=$(date -u +%Y%m%dT%H%M%SZ)
current_pid=
current_run=
current_out=

report() {
  python3 "$TOOLS/report.py" "$RESULT" || echo "in-container.sh: report.py failed" >&2
}

# Collect one run. Keep the end of the AFL++ output if the run failed.
finish_run() {
  local run=$1 out=$2 status=$3
  collect run "$out/default" "$RESULT/$run" --exit-code "$status"
  if [ "$status" -ne 0 ]; then
    tail -n 30 "$out/afl-fuzz.log" > "$RESULT/$run/afl-fuzz-end.txt" 2>/dev/null || true
  fi
}

# On Ctrl-C or "docker stop": stop the current run, collect it, and write the
# report. The runs that finished stay in the result folder.
on_stop() {
  trap '' INT TERM
  echo "in-container.sh: stopped" >&2
  if [ -n "$current_pid" ]; then
    kill -INT "$current_pid" 2>/dev/null || true
    status=0
    wait "$current_pid" || status=$?
    finish_run "$current_run" "$current_out" "$status"
  fi
  report
  exit 130
}
trap on_stop INT TERM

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
      /opt/gm-js/grammar_parser-javascript "$seeds" "$js_trees.tmp" \
        > "$WORK/runs/$stamp/parse.log" 2>&1 || true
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
  timeout --signal=INT $((seconds + 900)) \
    afl-fuzz -i "$seeds" -o "$out" -V "$seconds" -t 1000 -- "${target[@]}" \
    > "$out/afl-fuzz.log" 2>&1 &
  current_pid=$!
  status=0
  wait "$current_pid" || status=$?
  current_pid=
  finish_run "$run" "$out" "$status"
  log "$run: done, exit status $status"
done

report
log "the campaign is done"
