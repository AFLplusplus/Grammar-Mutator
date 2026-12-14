# The triage image (doc/triage.md): builds of the three targets with
# AddressSanitizer, UndefinedBehaviorSanitizer, and assertions. Each engine
# has a build of the version of the campaigns and a build of a fixed upstream
# commit. JerryScript also has a 32-bit upstream build (jerryscript-upstream32).
# Each build links the status harness of the campaign runs. The image starts
# from the campaign image, which holds the engine sources of the campaigns and
# the harness sources (/opt/campaign/harness). run-campaign.sh --triage gives
# BASE_IMAGE.
#
# The builds go to /opt/triage/<engine>-<version>/: the source copy in src/,
# the build log, and the harness. /opt/triage/versions.txt names the source of
# each build.
ARG BASE_IMAGE
# The V8 builds of the bug lane (run-campaign.sh --v8-image): an image with
# /opt/v8/<build>/v8-status and /opt/v8/REVISION (campaign/v8/build.sh).
# Without it, the stage gm-no-v8 gives a folder with no build.
ARG V8_IMAGE=gm-no-v8
FROM scratch AS gm-no-v8
COPY no-v8/ /opt/v8/
FROM ${V8_IMAGE} AS v8bin
FROM ${BASE_IMAGE}

ARG MAKE_JOBS
ARG DEBIAN_FRONTEND=noninteractive

# The sanitizer runtimes of clang 18 (compiler-rt), at the version of the
# clang of the campaign image: a runtime must match its compiler. The 32-bit
# C library files and gcc-multilib (it gives /usr/include/asm for -m32) are
# for the 32-bit JerryScript build (jerryscript-upstream32).
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      "libclang-rt-18-dev=$(dpkg-query -W -f='${Version}' clang-18)" libc6-dev-i386 gcc-multilib \
 && rm -rf /var/lib/apt/lists/*

COPY san-clang /opt/triage/bin/san-clang
RUN chmod 755 /opt/triage/bin/san-clang \
 && ln -s san-clang /opt/triage/bin/san-clang++

# The upstream code at fixed commits. A change of a commit needs a new SHA-256.
# JerryScript: master of 2025-10-08. mruby: master of 2026-12-13. QuickJS
# (bellard): master of 2026-12-12.
RUN mkdir -p /opt/triage/upstream \
 && cd /opt/triage/upstream \
 && curl -fsSL -o jerryscript.tar.gz \
      https://github.com/jerryscript-project/jerryscript/archive/b7069350c2e52e7dc721dfb75f067147bd79b39b.tar.gz \
 && echo "f3d7e86c28db90554e2b7c2cfe5e43c499fa83f756e0c72b5dbfe0c941525c82  jerryscript.tar.gz" | sha256sum -c - \
 && curl -fsSL -o mruby.tar.gz \
      https://github.com/mruby/mruby/archive/39021c3e99c273c845b0d7427a3b4fc129b7cd38.tar.gz \
 && echo "c13472577bfaf133b0b9db6fd92d2d3865098b7fd8166eef2adbf6056e9b549d  mruby.tar.gz" | sha256sum -c - \
 && curl -fsSL -o quickjs.tar.gz \
      https://github.com/bellard/quickjs/archive/1cbb32a0b5d235b04cfffb55889958b4ea147fed.tar.gz \
 && echo "82313221b9aa8bac101c0f0a656a5bd77d904091c4a493d04ba7fbeb90db1baa  quickjs.tar.gz" | sha256sum -c - \
 && for name in jerryscript mruby quickjs; do \
      mkdir "$name" && tar -xzf "$name.tar.gz" -C "$name" --strip-components=1 && rm "$name.tar.gz" || exit 1; \
    done \
 && { echo "jerryscript-campaign: v3.0.0"; \
      echo "jerryscript-upstream: b7069350c2e52e7dc721dfb75f067147bd79b39b"; \
      echo "mruby-campaign: 4.0.0"; \
      echo "mruby-upstream: 39021c3e99c273c845b0d7427a3b4fc129b7cd38"; \
      echo "quickjs-campaign: 2788d71e823b522b178db3b3660ce93689534e6d"; \
      echo "quickjs-upstream: 1cbb32a0b5d235b04cfffb55889958b4ea147fed"; \
      echo "compiler: clang-18 $(dpkg-query -W -f='${Version}' clang-18)"; } > /opt/triage/versions.txt

# Each build ends with three checks, because a build with no sanitizer finds
# nothing. The engine library must call the ASan and UBSan checks. (The
# harness always holds the sanitizer runtime, so only the library tells if the
# engine build used san-clang.) The harness must hold the ASan runtime. The
# harness must run an empty input with exit code 0, also with shims.js for the
# JavaScript targets, as in the runs.
ENV TRIAGE_SHIMS=/opt/campaign/python/tools/grammar_mutator/seeds/shims.js
RUN { echo '#!/bin/sh'; \
      echo '# triage-check: check one triage build. Usage: triage-check LIBRARY HARNESS [FILE...]'; \
      echo 'set -eu'; \
      echo 'for call in "U __asan_report_load" "U __ubsan_handle_"; do'; \
      echo '  nm "$1" 2>/dev/null | grep -q "$call" || { echo "$1 has no $call" >&2; exit 1; }'; \
      echo 'done'; \
      echo 'shift'; \
      echo 'nm "$1" | grep -q __asan_report || { echo "$1 has no ASan runtime" >&2; exit 1; }'; \
      echo ': > /tmp/triage-empty'; \
      echo 'ASAN_OPTIONS=detect_leaks=0 "$@" /tmp/triage-empty'; \
      echo 'rm -f /tmp/triage-empty'; } > /opt/triage/bin/triage-check \
 && chmod 755 /opt/triage/bin/triage-check
# check-asan-objects SRC: build the probe quickjs-asan-probe.c with the
# QuickJS library of SRC (san-clang; SAN_CC selects the compiler) and run it.
# The probe frees a small object and then reads it: ASan must report a
# heap-use-after-free. A QuickJS that keeps small blocks in an arena of its
# own allocator gives no report, so ASan cannot see its memory errors.
COPY quickjs-asan-probe.c /opt/triage/bin/quickjs-asan-probe.c
RUN { echo '#!/bin/sh'; \
      echo '# check-asan-objects: stop unless ASan sees a freed small object of a QuickJS build. Usage: check-asan-objects SRC'; \
      echo 'set -eu'; \
      echo '/opt/triage/bin/san-clang -I "$1" -o /tmp/asan-probe /opt/triage/bin/quickjs-asan-probe.c "$1/libquickjs.a" -lm -ldl -lpthread'; \
      echo 'if ASAN_OPTIONS=detect_leaks=0 /tmp/asan-probe > /tmp/asan-probe.log 2>&1; then'; \
      echo '  echo "$1: ASan cannot see a freed small object (an arena allocator?)" >&2'; \
      echo '  exit 1'; \
      echo 'fi'; \
      echo 'grep -q heap-use-after-free /tmp/asan-probe.log || { cat /tmp/asan-probe.log >&2; echo "$1: the probe gave no use-after-free report" >&2; exit 1; }'; \
      echo 'rm -f /tmp/asan-probe /tmp/asan-probe.log'; } > /opt/triage/bin/check-asan-objects \
 && chmod 755 /opt/triage/bin/check-asan-objects

# JerryScript: the options of the build of the status harness (build-status
# in campaign/Dockerfile), and the Debug build type, which keeps the
# assertions (no JERRY_NDEBUG). --logging=on prints the text of a failed
# assertion (ICE: Assertion ...). The stack frames of a sanitizer build are
# larger, so the stack limit is 32 KB in place of 15 KB: both builds stop a
# simple recursive function after 40 calls. The shell (jerry) has the options
# of the shell build of the campaign (build/bin/jerry), with the same changes.
RUN for version in campaign upstream; do \
      src=/opt/jerryscript-3.0.0; [ "$version" = campaign ] || src=/opt/triage/upstream/jerryscript; \
      out=/opt/triage/jerryscript-$version; \
      mkdir -p "$out" && cp -a "$src" "$out/src" && rm -rf "$out/src/build" "$out/src/build-status" \
      && cd "$out/src" \
      && CC=/opt/triage/bin/san-clang python3 tools/build.py --toolchain= --profile=es.next \
           --lto=off --stack-limit=32 --error-messages=on --line-info=on --vm-throw=on \
           --jerry-cmdline=off --build-type=Debug --logging=on --builddir="$out/build" \
           -j "${MAKE_JOBS:-$(nproc)}" > "$out/build.log" 2>&1 \
      || { tail -40 "$out/build.log"; exit 1; }; \
      /opt/triage/bin/san-clang -I "$out/src/jerry-core/include" -I "$out/src/jerry-ext/include" \
        -I /opt/campaign/harness -o "$out/jerry-status" /opt/campaign/harness/jerry-status.c \
        "$out/build/lib/libjerry-ext.a" "$out/build/lib/libjerry-core.a" \
        "$out/build/lib/libjerry-port.a" -lm \
      && /opt/triage/bin/triage-check "$out/build/lib/libjerry-core.a" "$out/jerry-status" "$TRIAGE_SHIMS" \
      || exit 1; \
      CC=/opt/triage/bin/san-clang python3 tools/build.py --toolchain= --profile=es.next \
           --lto=off --stack-limit=32 --error-messages=on --build-type=Debug --logging=on \
           --builddir="$out/build-shell" -j "${MAKE_JOBS:-$(nproc)}" > "$out/build-shell.log" 2>&1 \
      || { tail -40 "$out/build-shell.log"; exit 1; }; \
      cp "$out/build-shell/bin/jerry" "$out/jerry" \
      && /opt/triage/bin/triage-check "$out/build-shell/lib/libjerry-core.a" "$out/jerry" "$TRIAGE_SHIMS" \
      || exit 1; \
    done

# JerryScript upstream in a 32-bit build with the system allocator. Each
# engine object is then a malloc() block, so ASan sees a use-after-free or an
# overflow of one object. With the static engine heap, ASan sees only an
# access past the whole heap. The engine stores each object pointer in a
# 32-bit compressed pointer (--cpointer-32bit=on), so the build is 32-bit.
# The engine also keeps freed chunks of 8 and 16 bytes in its own pools:
# jerryscript-pools-free.patch gives each chunk back to free() at once. The
# build has the options of the upstream build above and the status harness
# only. The probe frees an engine object and reads it, and the build stops
# unless ASan reports it.
COPY jerryscript-asan-probe.c jerryscript-pools-free.patch /opt/triage/bin/
RUN out=/opt/triage/jerryscript-upstream32 \
 && mkdir -p "$out" && cp -a /opt/triage/upstream/jerryscript "$out/src" \
 && rm -rf "$out/src/build" "$out/src/build-status" \
 && cd "$out/src" \
 && patch -p1 < /opt/triage/bin/jerryscript-pools-free.patch \
 && { CC=/opt/triage/bin/san-clang python3 tools/build.py --toolchain= --profile=es.next \
        --lto=off --stack-limit=32 --error-messages=on --line-info=on --vm-throw=on \
        --jerry-cmdline=off --build-type=Debug --logging=on --compile-flag=-m32 --linker-flag=-m32 \
        --system-allocator=on --cpointer-32bit=on --builddir="$out/build" \
        -j "${MAKE_JOBS:-$(nproc)}" > "$out/build.log" 2>&1 \
      || { tail -40 "$out/build.log"; exit 1; }; } \
 && /opt/triage/bin/san-clang -m32 -I "$out/src/jerry-core/include" -I "$out/src/jerry-ext/include" \
      -I /opt/campaign/harness -o "$out/jerry-status" /opt/campaign/harness/jerry-status.c \
      "$out/build/lib/libjerry-ext.a" "$out/build/lib/libjerry-core.a" \
      "$out/build/lib/libjerry-port.a" -lm \
 && /opt/triage/bin/triage-check "$out/build/lib/libjerry-core.a" "$out/jerry-status" "$TRIAGE_SHIMS" \
 && /opt/triage/bin/san-clang -m32 -I "$out/src/jerry-core/include" -o /tmp/jerry-probe \
      /opt/triage/bin/jerryscript-asan-probe.c "$out/build/lib/libjerry-core.a" \
      "$out/build/lib/libjerry-port.a" -lm \
 && if ASAN_OPTIONS=detect_leaks=0 /tmp/jerry-probe > /tmp/jerry-probe.log 2>&1; then \
      echo "jerryscript-upstream32: ASan cannot see a freed engine object" >&2; exit 1; \
    fi \
 && { grep -q heap-use-after-free /tmp/jerry-probe.log \
      || { cat /tmp/jerry-probe.log >&2; echo "jerryscript-upstream32: the probe gave no use-after-free report" >&2; exit 1; }; } \
 && rm -f /tmp/jerry-probe /tmp/jerry-probe.log \
 && { echo "jerryscript-upstream32: $(sed -n 's/^jerryscript-upstream: //p' /opt/triage/versions.txt) (32-bit, system allocator, jerryscript-pools-free.patch)"; \
      echo "gcc-multilib: $(dpkg-query -W -f='${Version}' gcc-multilib)"; } >> /opt/triage/versions.txt

# mruby: the default build configuration, as the campaign build, with
# MRB_DEBUG for the assertions (mrb_assert). The harness uses the flags of the
# build (mruby-config). INSTALL_DIR keeps the build from the bin folder of
# the source. The shell (mruby) comes from the same build.
RUN for version in campaign upstream; do \
      src=/opt/mruby-4.0.0; [ "$version" = campaign ] || src=/opt/triage/upstream/mruby; \
      out=/opt/triage/mruby-$version; \
      mkdir -p "$out" && cp -a "$src" "$out/src" && rm -rf "$out/src/build" "$out/src/bin" \
      && cd "$out/src" \
      && SAN_DEFINES=-DMRB_DEBUG CC=/opt/triage/bin/san-clang CXX=/opt/triage/bin/san-clang++ \
           LD=/opt/triage/bin/san-clang MRUBY_BUILD_DIR="$out/src/build" \
           INSTALL_DIR=/tmp/mruby-triage rake -m -j"${MAKE_JOBS:-$(nproc)}" > "$out/build.log" 2>&1 \
      || { tail -40 "$out/build.log"; exit 1; }; \
      rm -rf /tmp/mruby-triage; \
      config=$out/src/build/host/bin/mruby-config; \
      SAN_DEFINES=-DMRB_DEBUG /opt/triage/bin/san-clang $("$config" --cflags) -I /opt/campaign/harness \
        -o "$out/mruby-status" /opt/campaign/harness/mruby-status.c \
        $("$config" --ldflags) $("$config" --libs) \
      && /opt/triage/bin/triage-check "$out/src/build/host/lib/libmruby.a" "$out/mruby-status" \
      && cp "$out/src/build/host/bin/mruby" "$out/mruby" \
      && /opt/triage/bin/triage-check "$out/src/build/host/lib/libmruby.a" "$out/mruby" || exit 1; \
    done

# QuickJS: the options of the campaign build (CONFIG_CLANG=y CONFIG_LTO=):
# libquickjs.a, the library of the harness, and the shell (qjs). The default
# build keeps the assertions (no NDEBUG). In the upstream code, the module loader takes
# the import attributes (QJS_STATUS_IMPORT_ATTRIBUTES in the harness).
# The upstream code puts each block of 512 bytes or less in an arena of its
# own allocator, so ASan cannot see a memory error in a small object. It uses
# malloc() for all blocks only if __SANITIZE_ADDRESS__ is defined, and clang
# 18 does not define it with -fsanitize=address: SAN_DEFINES gives it, and
# check-asan-objects stops the build if ASan cannot see a freed small object.
RUN for version in campaign upstream; do \
      src=/opt/quickjs-2788d71e; [ "$version" = campaign ] || src=/opt/triage/upstream/quickjs; \
      out=/opt/triage/quickjs-$version; \
      mkdir -p "$out" && cp -a "$src" "$out/src" \
      && cd "$out/src" \
      && make clean > /dev/null \
      && SAN_DEFINES=-D__SANITIZE_ADDRESS__=1 make -j"${MAKE_JOBS:-$(nproc)}" CC=/opt/triage/bin/san-clang \
           CONFIG_CLANG=y CONFIG_LTO= libquickjs.a qjs > "$out/build.log" 2>&1 \
      || { tail -40 "$out/build.log"; exit 1; }; \
      /opt/triage/bin/check-asan-objects "$out/src" || exit 1; \
      attrs=; [ "$version" = campaign ] || attrs=-DQJS_STATUS_IMPORT_ATTRIBUTES; \
      /opt/triage/bin/san-clang $attrs -I "$out/src" -I /opt/campaign/harness -o "$out/qjs-status" \
        /opt/campaign/harness/qjs-status.c "$out/src/libquickjs.a" -lm -ldl -lpthread \
      && /opt/triage/bin/triage-check "$out/src/libquickjs.a" "$out/qjs-status" "$TRIAGE_SHIMS" \
      && cp "$out/src/qjs" "$out/qjs" \
      && /opt/triage/bin/triage-check "$out/src/libquickjs.a" "$out/qjs" --script -I "$TRIAGE_SHIMS" || exit 1; \
    done

# The bug lane (run-campaign.sh --engine-build): AFL++ builds of the status
# harnesses of the upstream engines, so that runs fuzz the code of today.
# - upstream: the options of the status harness builds of the campaign image
#   (afl-clang-fast, no sanitizer);
# - upstream-san: the options of the triage builds above (the sanitizers of
#   san-clang, the assertions, the stack limit of 32 KB) with afl-clang-fast
#   (SAN_CC), so that a run also stops at a memory error that does not crash.
# Each harness must run an empty input with exit code 0.
RUN for kind in upstream upstream-san; do \
      out=/opt/triage/bug/jerryscript-$kind; \
      if [ "$kind" = upstream ]; then cc=afl-clang-fast; opts="--stack-limit=15"; \
      else cc=/opt/triage/bin/san-clang; opts="--stack-limit=32 --build-type=Debug --logging=on"; fi; \
      mkdir -p "$out" && cp -a /opt/triage/upstream/jerryscript "$out/src" \
      && cd "$out/src" \
      && SAN_CC=afl-clang-fast CC=$cc python3 tools/build.py --toolchain= --profile=es.next --lto=off \
           $opts --error-messages=on --line-info=on --vm-throw=on --jerry-cmdline=off \
           --builddir="$out/build" -j "${MAKE_JOBS:-$(nproc)}" > "$out/build.log" 2>&1 \
      || { tail -40 "$out/build.log"; exit 1; }; \
      SAN_CC=afl-clang-fast $cc -O2 -I "$out/src/jerry-core/include" -I "$out/src/jerry-ext/include" \
        -I /opt/campaign/harness -o "$out/jerry-status" /opt/campaign/harness/jerry-status.c \
        "$out/build/lib/libjerry-ext.a" "$out/build/lib/libjerry-core.a" "$out/build/lib/libjerry-port.a" -lm \
      && ASAN_OPTIONS=detect_leaks=0 "$out/jerry-status" "$TRIAGE_SHIMS" /dev/null || exit 1; \
    done \
 && for kind in upstream upstream-san; do \
      out=/opt/triage/bug/mruby-$kind; \
      if [ "$kind" = upstream ]; then cc=afl-clang-fast; cxx=afl-clang-fast++; defines=; \
      else cc=/opt/triage/bin/san-clang; cxx=/opt/triage/bin/san-clang++; defines=-DMRB_DEBUG; fi; \
      mkdir -p "$out" && cp -a /opt/triage/upstream/mruby "$out/src" && rm -rf "$out/src/build" "$out/src/bin" \
      && cd "$out/src" \
      && SAN_CC=afl-clang-fast SAN_CXX=afl-clang-fast++ SAN_DEFINES=$defines CC=$cc CXX=$cxx LD=$cc \
           MRUBY_BUILD_DIR="$out/src/build" INSTALL_DIR=/tmp/mruby-bug rake -m -j"${MAKE_JOBS:-$(nproc)}" \
           > "$out/build.log" 2>&1 \
      || { tail -40 "$out/build.log"; exit 1; }; \
      rm -rf /tmp/mruby-bug; \
      config=$out/src/build/host/bin/mruby-config; \
      SAN_CC=afl-clang-fast SAN_DEFINES=$defines $cc $("$config" --cflags) -I /opt/campaign/harness \
        -o "$out/mruby-status" /opt/campaign/harness/mruby-status.c \
        $("$config" --ldflags) $("$config" --libs) \
      && ASAN_OPTIONS=detect_leaks=0 "$out/mruby-status" /dev/null || exit 1; \
    done \
 && for kind in upstream upstream-san; do \
      out=/opt/triage/bug/quickjs-$kind; \
      cc=afl-clang-fast; [ "$kind" = upstream ] || cc=/opt/triage/bin/san-clang; \
      mkdir -p "$out" && cp -a /opt/triage/upstream/quickjs "$out/src" \
      && cd "$out/src" \
      && make clean > /dev/null \
      && SAN_CC=afl-clang-fast SAN_DEFINES=-D__SANITIZE_ADDRESS__=1 make -j"${MAKE_JOBS:-$(nproc)}" CC=$cc \
           CONFIG_CLANG=y CONFIG_LTO= libquickjs.a > "$out/build.log" 2>&1 \
      || { tail -40 "$out/build.log"; exit 1; }; \
      { [ "$kind" = upstream ] || SAN_CC=afl-clang-fast /opt/triage/bin/check-asan-objects "$out/src"; } || exit 1; \
      SAN_CC=afl-clang-fast $cc -O2 -DQJS_STATUS_IMPORT_ATTRIBUTES -I "$out/src" -I /opt/campaign/harness \
        -o "$out/qjs-status" /opt/campaign/harness/qjs-status.c "$out/src/libquickjs.a" -lm -ldl -lpthread \
      && ASAN_OPTIONS=detect_leaks=0 "$out/qjs-status" "$TRIAGE_SHIMS" /dev/null || exit 1; \
    done

# The V8 builds of the bug lane, if the V8 image has them: the AFL++ builds of
# the runs (bug/v8-upstream, bug/v8-upstream-san), and the ASan build again for
# the triage (v8-upstream). A build folder can hold shared libraries of the
# build (the ASan build has libsanitizer_shared_hooks.so). Each must run an empty input with exit code 0. The
# harness check of the AFL++ build checks the records and the intrinsics of
# the seeds (v8-natives.h). The V8 commit goes to versions.txt.
COPY --from=v8bin /opt/v8/ /opt/triage/v8bin/
RUN if [ -f /opt/triage/v8bin/REVISION ]; then \
      mkdir -p /opt/triage/bug/v8-upstream /opt/triage/bug/v8-upstream-san /opt/triage/v8-upstream \
      && cp -a /opt/triage/v8bin/v8-upstream/. /opt/triage/bug/v8-upstream/ \
      && cp -a /opt/triage/v8bin/v8-upstream-san/. /opt/triage/bug/v8-upstream-san/ \
      && cp -a /opt/triage/v8bin/v8-upstream-san/. /opt/triage/v8-upstream/ \
      && /opt/triage/bug/v8-upstream/v8-status "$TRIAGE_SHIMS" /dev/null \
      && ASAN_OPTIONS=detect_leaks=0 /opt/triage/bug/v8-upstream-san/v8-status "$TRIAGE_SHIMS" /dev/null \
      && uv run --project /opt/campaign/python --frozen --no-default-groups \
           python -m grammar_mutator.campaign.harness_check v8 /opt/triage/bug/v8-upstream/v8-status - \
      && cat /opt/triage/v8bin/REVISION >> /opt/triage/versions.txt || exit 1; \
    fi
