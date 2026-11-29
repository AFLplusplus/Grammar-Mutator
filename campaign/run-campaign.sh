#!/bin/sh
# Build the smoke campaign image and run the campaign in Docker.
#
# Usage: campaign/run-campaign.sh [options]
# See usage() below and doc/campaigns/README.md.
set -eu

usage() {
  cat <<'EOF'
Usage: campaign/run-campaign.sh [options]

Build the smoke campaign image, run the fuzzing runs one after another in a
container, and write a result folder.

Options:
  --seconds N      the time of each run in seconds (default: 14400)
  --runs LIST      the runs to do, separated by commas (default:
                   js-custom,js-mixed,ruby-custom,ruby-mixed)
  --ref REF        the git commit of the mutator (default: HEAD)
  --new-seed-sets  make new seed sets and write them to the result folder
  --build-only     build the image and stop
  --volume NAME    the Docker volume of the work data
                   (default: grammar-mutator-campaign)
  --out DIR        the result folder (default: doc/campaigns/<UTC date>,
                   then -2, -3, ... if it exists)
  -h, --help       show this text
EOF
}

die() {
  echo "run-campaign.sh: $*" >&2
  exit 1
}

# Keep a Mac awake for the whole campaign
if [ "$(uname -s)" = Darwin ] && [ -z "${GM_CAMPAIGN_AWAKE:-}" ] \
   && command -v caffeinate >/dev/null 2>&1; then
  GM_CAMPAIGN_AWAKE=1 exec caffeinate -i "$0" "$@"
fi

seconds=14400
runs=js-custom,js-mixed,ruby-custom,ruby-mixed
ref=HEAD
new_seed_sets=no
build_only=no
volume=grammar-mutator-campaign
out=

# Keep the original arguments for versions.txt
command_line="campaign/run-campaign.sh $*"

while [ $# -gt 0 ]; do
  case "$1" in
    --seconds) [ $# -ge 2 ] || die "--seconds needs a value"; seconds=$2; shift ;;
    --runs) [ $# -ge 2 ] || die "--runs needs a value"; runs=$2; shift ;;
    --ref) [ $# -ge 2 ] || die "--ref needs a value"; ref=$2; shift ;;
    --new-seed-sets) new_seed_sets=yes ;;
    --build-only) build_only=yes ;;
    --volume) [ $# -ge 2 ] || die "--volume needs a value"; volume=$2; shift ;;
    --out) [ $# -ge 2 ] || die "--out needs a value"; out=$2; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
  esac
  shift
done

case "$seconds" in
  ''|*[!0-9]*) die "--seconds must be a whole number of seconds" ;;
esac
[ "$seconds" -gt 0 ] || die "--seconds must be more than 0"
for run in $(echo "$runs" | tr ',' ' '); do
  case "$run" in
    js-custom|js-mixed|ruby-custom|ruby-mixed) ;;
    *) die "unknown run $run" ;;
  esac
done

root=$(git rev-parse --show-toplevel 2>/dev/null) \
  || die "run the script in the Grammar-Mutator repository"
cd "$root"

commit=$(git rev-parse --verify --quiet "$ref^{commit}") || die "unknown ref $ref"
short=$(git rev-parse --short "$commit")
if [ -n "$(git status --porcelain)" ]; then
  echo "run-campaign.sh: warning: the working tree has changes; the mutator uses commit $commit" >&2
fi

image="grammar-mutator-campaign:$short"

# The context folder holds the mutator commit and the tools of the working tree
context=$(mktemp -d "${TMPDIR:-/tmp}/gm-campaign.XXXXXX")
trap 'rm -rf "${context:?}"' EXIT
git archive --format=tar -o "$context/mutator.tar" "$commit"
mkdir "$context/tools"
cp campaign/in-container.sh campaign/collect.py campaign/report.py \
  src/benchmark/platform.sh "$context/tools/"
cp -R grammars/g4/javascript/seeds "$context/tools/js-seed-tool"
if [ -d campaign/seeds ]; then
  cp -R campaign/seeds "$context/tools/seeds"
fi

echo "[*] Build the image $image (mutator commit $commit)"
docker build -f campaign/Dockerfile -t "$image" "$context"

if [ "$build_only" = yes ]; then
  echo "[+] The image $image is ready"
  exit 0
fi

# The result folder: --out, or the next free doc/campaigns/<UTC date>[-N]
if [ -z "$out" ]; then
  base=doc/campaigns/$(date -u +%Y-%m-%d)
  out=$base
  n=2
  while [ -e "$out" ]; do
    out=$base-$n
    n=$((n + 1))
  done
fi
mkdir -p "$out"
out=$(cd "$out" && pwd)

{
  echo "mutator_ref: $ref"
  echo "mutator_commit: $commit"
  echo "afl_commit: $(docker run --rm "$image" git -C /opt/aflplusplus rev-parse HEAD)"
  echo "jerryscript: v3.0.0"
  echo "mruby: 4.0.0"
  echo "image_id: $(docker image inspect -f '{{.Id}}' "$image")"
  echo "command: $command_line"
} > "$out/versions.txt"

set -- --seconds "$seconds" --runs "$runs"
if [ "$new_seed_sets" = yes ]; then
  set -- "$@" --new-seed-sets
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
echo "[*] Run the campaign; the result goes to $out"
# A trap (not an ignored signal) lets Ctrl-C reach "docker run", which passes
# it to the container. The script then waits for the container to stop.
trap 'echo "run-campaign.sh: stopping the campaign" >&2' INT
status=0
docker run --rm --init --stop-timeout 120 \
  -v "$volume:/work" -v "$out:/results/$name" \
  --tmpfs /afl-tmp:rw,size=256m \
  -e GM_DOCKER_CPUS="$(docker info --format '{{.NCPU}}')" \
  -e GM_DOCKER_MEMORY="$(docker info --format '{{.MemTotal}}')" \
  -e GM_HOST_SYSTEM="$host_system" -e GM_HOST_CPU="${host_cpu:-unknown}" \
  "$image" /opt/campaign/in-container.sh --result "/results/$name" "$@" \
  || status=$?
echo "[*] The result is in $out"
exit "$status"
