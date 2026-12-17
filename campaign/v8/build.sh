#!/bin/bash
# Build V8 for the bug lane: the status harness (campaign/harness/v8-status.cc)
# as a target of the V8 build, in two builds. See doc/v8.md.
#
# Usage: campaign/v8/build.sh WORK AFL_SRC [REVISION]
#   WORK      a folder with room (about 80 GB): depot_tools, v8, and out/
#   AFL_SRC   the AFL++ source folder (include/ and instrumentation/): the
#             script compiles afl-compiler-rt.o (the runtime of trace-pc-guard
#             and of the fork server) with the compiler and the system root
#             of the V8 build, so that it links with V8
#   REVISION  a V8 commit (default: the head of main)
#
# The builds:
#   v8-upstream      no debug build, DCHECKs and heap checks on, the coverage
#                    of trace-pc-guard for AFL++
#   v8-upstream-san  the same with ASan
# The outputs: WORK/out/v8-upstream/v8-status, WORK/out/v8-upstream-san/
# v8-status with the shared libraries of its build, and WORK/out/REVISION
# (the V8 commit and version).
#
# The machine needs git, python3, curl, and xz. The V8 tools download the
# compiler and the system root of the build.
set -euo pipefail

[ $# -ge 2 ] || { echo "Usage: $0 WORK AFL_SRC [REVISION]" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
harness=$here/../harness
status_header=$here/../../include/grammar_mutator_status.h
work=$1
afl_src=$(realpath "$2")
revision=${3:-}
jobs=${JOBS:-$(nproc)}

mkdir -p "$work"
cd "$work"
if [ ! -d depot_tools ]; then
  git clone -q --depth 1 https://chromium.googlesource.com/chromium/tools/depot_tools.git
fi
export PATH=$work/depot_tools:$PATH
# The first use sets up the Python of depot_tools; later uses do not update it
if [ ! -e depot_tools/python3_bin_reldir.txt ]; then
  (cd depot_tools && ./ensure_bootstrap)
fi
export DEPOT_TOOLS_UPDATE=0
if [ ! -d v8 ]; then
  fetch v8
fi
cd v8
git fetch -q origin main
git checkout -q --detach "${revision:-origin/main}"
gclient sync -D -j "$jobs"

# The harness, the status header, and the AFL++ runtime go into the V8 tree.
# The target of the harness goes at the end of BUILD.gn, once, as the target
# of samples/hello-world.cc. The runtime of AFL++ gives the functions of
# trace-pc-guard and the fork server.
mkdir -p samples/gm
cp "$harness/v8-status.cc" "$harness/v8-natives.h" "$status_header" samples/gm/
# The runtime of AFL++ with the C library of the system root of V8 (an object
# of the host C library can need newer symbols, for example __isoc23_strtol)
sysroot=$(find build/linux -maxdepth 1 -name 'debian_*_amd64-sysroot' | head -n 1)
[ -n "$sysroot" ] || { echo "no system root of the V8 build in build/linux" >&2; exit 1; }
third_party/llvm-build/Release+Asserts/bin/clang --sysroot="$sysroot" -O3 -fPIC -w \
  -I "$afl_src/include" -I "$afl_src/instrumentation" -DVERSION='"++"' -DAFL_PATH='""' -DBIN_PATH='""' \
  -c "$afl_src/instrumentation/afl-compiler-rt.o.c" -o samples/gm/afl-compiler-rt.o
# The V8 checkout of an earlier build can hold an older target: start again
# from the BUILD.gn of the commit
git checkout -q -- BUILD.gn
if ! grep -q 'v8_executable("gm_v8_status")' BUILD.gn; then
  cat >> BUILD.gn <<'EOF'

# The status harness of the Grammar-Mutator bug lane (campaign/v8/build.sh)
v8_executable("gm_v8_status") {
  # The object file of the AFL++ runtime goes to the link as a source: the
  # template of v8_executable sets ldflags itself
  sources = [
    "samples/gm/afl-compiler-rt.o",
    "samples/gm/v8-status.cc",
  ]
  include_dirs = [ "samples/gm" ]
  defines = [ "GM_AFL_DEFER" ]
  configs = [ ":internal_config_base" ]
  deps = [
    ":v8",
    ":v8_libbase",
    ":v8_libplatform",
    "//build/win:default_exe_manifest",
  ]
}
EOF
fi

common='is_debug=false dcheck_always_on=true v8_enable_verify_heap=true
  v8_use_external_startup_data=false icu_use_data_file=false
  is_component_build=false treat_warnings_as_errors=false symbol_level=1
  target_cpu="x64" sanitizer_coverage_flags="trace-pc-guard"'
for build in v8-upstream v8-upstream-san; do
  args=$common
  [ "$build" = v8-upstream ] || args="$args is_asan=true"
  gn gen "out/$build" --args="$(echo "$args" | tr '\n' ' ')"
  autoninja -C "out/$build" -j "$jobs" gm_v8_status
  mkdir -p "$work/out/$build"
  cp "out/$build/gm_v8_status" "$work/out/$build/v8-status"
  # The ASan build needs libsanitizer_shared_hooks.so next to the harness
  # (its run path is $ORIGIN)
  find "out/$build" -maxdepth 1 -name '*.so' -exec cp {} "$work/out/$build/" \;
  # afl-fuzz starts the fork server late only if the program holds this text
  # (see v8-status.cc); without it, each run starts V8 again
  grep -q -a '##SIG_AFL_DEFER_FORKSRV##' "$work/out/$build/v8-status" \
    || { echo "$build: the harness has no marker of the deferred start" >&2; exit 1; }
done
{
  echo "v8-upstream: $(git rev-parse HEAD)"
  echo "v8-version: $(sed -n 's/^#define V8_\(MAJOR\|MINOR\|BUILD\|PATCH\)_VERSION \([0-9]*\)$/\2/p' include/v8-version.h | paste -sd.)"
} > "$work/out/REVISION"
cat "$work/out/REVISION"
