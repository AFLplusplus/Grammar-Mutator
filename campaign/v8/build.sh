#!/bin/bash
# Build V8 for the bug lane: the status harness (campaign/harness/v8-status.cc)
# as a target of the V8 build, in three builds, and d8 for Fuzzilli. See
# doc/v8.md.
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
#   v8-cov           the source coverage of clang (no AFL++), for the replay
#   d8-fuzzilli      d8 with the options of Targets/V8/fuzzbuild.sh of
#                    Fuzzilli (v8_fuzzilli=true), for the v8-fuzzilli runs
# The outputs: WORK/out/<build>/v8-status (d8-fuzzilli: WORK/out/d8-fuzzilli/
# d8) with the shared libraries of its build, WORK/out/llvm/ (llvm-profdata
# and llvm-cov of the V8 compiler, which read the profiles of v8-cov), and
# WORK/out/REVISION (the V8 commit and version).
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
# The checkout of an earlier build has the harness target at the end of
# BUILD.gn (below), and git refuses to check out another commit over it.
# Start again from the BUILD.gn of the commit.
git checkout -q -- BUILD.gn
git checkout -q --detach "${revision:-origin/main}"
gclient sync -D -j "$jobs"
# The compiler of V8. "update.py --package=coverage_tools" replaces this
# folder with the coverage tools, so an earlier run of it can leave a folder
# with no clang: then fetch the compiler again.
if [ ! -x "third_party/llvm-build/Release+Asserts/bin/clang" ]; then
  rm -rf "third_party/llvm-build/Release+Asserts"
  python3 tools/clang/scripts/update.py
fi
# llvm-profdata and llvm-cov of the V8 compiler (the profile format of v8-cov
# must match them), from the coverage package of the same compiler revision,
# in a folder of their own
clang_revision=$(python3 tools/clang/scripts/update.py --print-revision)
cov_tools=$work/llvm-coverage-$clang_revision
if [ ! -d "$cov_tools" ]; then
  mkdir -p "$cov_tools.tmp"
  curl -fsSL "https://commondatastorage.googleapis.com/chromium-browser-clang/Linux_x64/llvm-code-coverage-$clang_revision.tar.xz" \
    | tar -xJ -C "$cov_tools.tmp"
  mv "$cov_tools.tmp" "$cov_tools"
fi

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
if ! grep -q 'v8_executable("gm_v8_status")' BUILD.gn; then
  cat >> BUILD.gn <<'EOF'

# The status harness of the Grammar-Mutator bug lane (campaign/v8/build.sh)
v8_executable("gm_v8_status_cov") {
  # The coverage build: no AFL++ runtime, no deferred fork server
  sources = [ "samples/gm/v8-status.cc" ]
  include_dirs = [ "samples/gm" ]
  configs = [ ":internal_config_base" ]
  deps = [
    ":v8",
    ":v8_libbase",
    ":v8_libplatform",
    "//build/win:default_exe_manifest",
  ]
}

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
  target_cpu="x64"'
afl_cov='sanitizer_coverage_flags="trace-pc-guard"'
for build in v8-upstream v8-upstream-san v8-cov d8-fuzzilli; do
  case $build in
    v8-upstream) args="$common $afl_cov"; target=gm_v8_status ;;
    v8-upstream-san) args="$common $afl_cov is_asan=true"; target=gm_v8_status ;;
    v8-cov) args="$common use_clang_coverage=true"; target=gm_v8_status_cov ;;
    # The options of Targets/V8/fuzzbuild.sh of Fuzzilli
    d8-fuzzilli) args="$common $afl_cov v8_static_library=true v8_enable_partition_alloc=false v8_fuzzilli=true"; target=d8 ;;
  esac
  gn gen "out/$build" --args="$(echo "$args" | tr '\n' ' ')"
  autoninja -C "out/$build" -j "$jobs" "$target"
  mkdir -p "$work/out/$build"
  if [ "$build" = d8-fuzzilli ]; then
    cp "out/$build/d8" "$work/out/$build/d8"
  else
    cp "out/$build/$target" "$work/out/$build/v8-status"
  fi
  # The ASan build needs libsanitizer_shared_hooks.so next to the harness
  # (its run path is $ORIGIN)
  find "out/$build" -maxdepth 1 -name '*.so' -exec cp {} "$work/out/$build/" \;
done
# afl-fuzz starts the fork server late only if the program holds this text
# (see v8-status.cc); without it, each run starts V8 again
for build in v8-upstream v8-upstream-san; do
  grep -q -a '##SIG_AFL_DEFER_FORKSRV##' "$work/out/$build/v8-status" \
    || { echo "$build: the harness has no marker of the deferred start" >&2; exit 1; }
done
mkdir -p "$work/out/llvm"
for tool in llvm-profdata llvm-cov; do
  path=$(find "$cov_tools" -type f -name "$tool" | head -n 1)
  [ -n "$path" ] || { echo "no $tool in the coverage package $cov_tools" >&2; exit 1; }
  cp "$path" "$work/out/llvm/$tool"
done
check=$(mktemp -d)
printf 'function f(a) { return a + 1; }\nfor (let i = 0; i < 200; i++) f(i);\n' > "$check/hot.js"
# The coverage build writes a profile that its llvm-cov reads
LLVM_PROFILE_FILE="$check/cov.profraw" "$work/out/v8-cov/v8-status" "$check/hot.js"
"$work/out/llvm/llvm-profdata" merge -o "$check/cov.profdata" "$check/cov.profraw"
"$work/out/llvm/llvm-cov" report -instr-profile="$check/cov.profdata" "$work/out/v8-cov/v8-status" | grep '^TOTAL' \
  || { echo "v8-cov: llvm-cov gives no totals" >&2; exit 1; }
# d8 has the built-in function of Fuzzilli (v8_fuzzilli=true). Without the
# channel of Fuzzilli, FUZZILLI_PRINT writes to stdout.
grep -q gm-fuzzilli-ok < <("$work/out/d8-fuzzilli/d8" -e 'fuzzilli("FUZZILLI_PRINT", "gm-fuzzilli-ok")' 2> /dev/null) \
  || { echo "d8-fuzzilli: d8 has no fuzzilli() function" >&2; exit 1; }
rm -rf "$check"
{
  echo "v8-upstream: $(git rev-parse HEAD)"
  # The four parts of the version (include/v8-version.h), for example 16.1.7.0
  echo "v8-version: $(sed -n 's/^#define V8_\(MAJOR_VERSION\|MINOR_VERSION\|BUILD_NUMBER\|PATCH_LEVEL\) \([0-9]*\)$/\2/p' include/v8-version.h | paste -sd.)"
} > "$work/out/REVISION"
cat "$work/out/REVISION"
