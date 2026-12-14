# The image of the other fuzzers of the smoke campaign: Fuzzilli, Nautilus,
# and the target builds that they need (doc/baselines.md).
#
# The image starts from the campaign image of one mutator commit
# (BASE_IMAGE). So it has the same AFL++, targets, seeds, and campaign tools.
# campaign/run-campaign.sh builds it when a selected run needs it. The build
# context is campaign/baselines/. Each tool and each target build is fetched
# at a fixed commit or checksum.

ARG BASE_IMAGE
# The V8 builds (run-campaign.sh --v8-image): d8 of Fuzzilli in
# /opt/v8/d8-fuzzilli/d8 and /opt/v8/REVISION (campaign/v8/build.sh). Without
# it, the stage gm-no-v8 gives a folder with no build.
ARG V8_IMAGE=gm-no-v8
FROM scratch AS gm-no-v8
COPY no-v8/ /opt/v8/
FROM ${V8_IMAGE} AS v8bin
# Only d8 and REVISION go on: the V8 image also holds the large harness
# builds of the bug lane
FROM ${BASE_IMAGE} AS v8pick
COPY --from=v8bin /opt/v8/ /v8/
RUN mkdir -p /pick \
 && if [ -e /v8/d8-fuzzilli/d8 ]; then cp /v8/d8-fuzzilli/d8 /v8/REVISION /pick/; fi

# Stage 1: Fuzzilli at a fixed commit, built with the official Swift image of
# a fixed release, pinned by its digest. Package.resolved fixes the versions
# of the Swift packages. --static-swift-stdlib links the Swift runtime into
# the programs, so that the last stage needs no Swift toolchain.
FROM swift:6.3.3-noble@sha256:e8632d8862bd2a9d81c71a1a64f573debfafd2648054ff2c5eceb42a938ab10e AS fuzzilli
ARG FUZZILLI_COMMIT=ebad433f4298a45e79a23f00096675ef75362f22
ARG MAKE_JOBS
RUN git init -q /src/fuzzilli \
 && cd /src/fuzzilli \
 && git remote add origin https://github.com/googleprojectzero/fuzzilli \
 && git fetch -q --depth 1 origin "$FUZZILLI_COMMIT" \
 && git checkout -q FETCH_HEAD \
 && test "$(git rev-parse HEAD)" = "$FUZZILLI_COMMIT"
COPY fuzzilli/Package.resolved /src/fuzzilli/Package.resolved
RUN cd /src/fuzzilli \
 && swift build -c release -j "${MAKE_JOBS:-$(nproc)}" --static-swift-stdlib \
      --force-resolved-versions --product FuzzilliCli \
 && swift build -c release -j "${MAKE_JOBS:-$(nproc)}" --static-swift-stdlib \
      --force-resolved-versions --product FuzzILTool \
 && mkdir -p /out/fuzzilli \
 && cp .build/release/FuzzilliCli .build/release/FuzzILTool /out/fuzzilli/ \
 && cp -R .build/release/Fuzzilli_Fuzzilli.resources /out/fuzzilli/ \
 && cp -R Targets /out/fuzzilli/ \
 && git rev-parse HEAD > /out/fuzzilli/COMMIT \
 && swift --version 2>&1 | head -n 1 > /out/fuzzilli/SWIFT_VERSION

# Stage 2: Nautilus at a fixed commit, built with a fixed Rust release. The
# stage uses the Ubuntu image of the campaign image (the same digest). So
# Nautilus links the Python library of the last stage. This stage does not
# depend on the mutator commit, so a new commit does not build it again.
# The Python bindings of Nautilus (pyo3 0.18) know Python 3.11 at most.
# PYO3_USE_ABI3_FORWARD_COMPATIBILITY lets them build for Python 3.12.
# Cargo.lock of Nautilus fixes the versions of the crates. It names the old
# version 0.3.0 of the Nautilus crates, so "cargo update --workspace" sets
# their version first. The check after it stops the build if any other line
# of the file changed.
FROM ubuntu:24.04@sha256:562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b AS nautilus
ARG DEBIAN_FRONTEND=noninteractive
ARG MAKE_JOBS
ARG RUSTUP_VERSION=1.29.3
ARG RUST_VERSION=1.99.0
ARG NAUTILUS_COMMIT=90f92f5b5febc7bbc11493bd9794b33dedf73804
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential ca-certificates \
      curl git python3-dev \
 && rm -rf /var/lib/apt/lists/*
RUN case "$(uname -m)" in \
      x86_64) triple=x86_64-unknown-linux-gnu; \
              sum=b1c8cb14e30889e7e2999e6b69e62d9e9b9ffc0f4df8180564d306d9680e6c55 ;; \
      aarch64) triple=aarch64-unknown-linux-gnu; \
               sum=9f608c142e0e38a78957d0661ba1dfaf0b6fb37184cfaa4b9a0aa57af6184282 ;; \
      *) echo "no rustup-init for $(uname -m)"; exit 1 ;; \
    esac \
 && curl -fsSL -o /tmp/rustup-init \
      "https://static.rust-lang.org/rustup/archive/$RUSTUP_VERSION/$triple/rustup-init" \
 && echo "$sum  /tmp/rustup-init" | sha256sum -c - \
 && chmod +x /tmp/rustup-init \
 && /tmp/rustup-init -y -q --no-modify-path --profile minimal \
      --default-toolchain "$RUST_VERSION" \
 && rm /tmp/rustup-init
ENV PATH=/root/.cargo/bin:$PATH
RUN git init -q /src/nautilus \
 && cd /src/nautilus \
 && git remote add origin https://github.com/nautilus-fuzz/nautilus \
 && git fetch -q --depth 1 origin "$NAUTILUS_COMMIT" \
 && git checkout -q FETCH_HEAD \
 && test "$(git rev-parse HEAD)" = "$NAUTILUS_COMMIT" \
 && cargo update -q --workspace \
 && ! git diff -U0 Cargo.lock | grep '^[-+][^-+]' | grep -v '^[-+]version = ' \
 && PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1 \
      cargo build -q --release --locked -j "${MAKE_JOBS:-$(nproc)}" \
      --bin fuzzer --bin generator \
 && mkdir -p /out/nautilus \
 && cp target/release/fuzzer target/release/generator config.ron /out/nautilus/ \
 && cp -R grammars /out/nautilus/ \
 && git rev-parse HEAD > /out/nautilus/COMMIT \
 && rustc --version > /out/nautilus/RUST_VERSION

# Stage 3: the image of the runs
FROM ${BASE_IMAGE}
ARG DEBIAN_FRONTEND=noninteractive
ARG MAKE_JOBS

# Layer 1: the packages of the tools:
# - Node.js for the JavaScript parser of Fuzzilli (the seeded runs);
# - the clang runtime libraries (clang links one for -fsanitize-coverage);
# - the Python library that Nautilus links.
RUN apt-get update \
 && apt-get install -y --no-install-recommends nodejs npm libclang-rt-18-dev \
      libpython3.12t64 \
 && rm -rf /var/lib/apt/lists/*

# Layer 2: the target sources of the campaign image, fetched again with the
# same checksums. The JerryScript tarball must hold the commit of the v3.0.0
# tag (git get-tar-commit-id reads it). Fuzzilli's JerryScript patch names
# an older commit, but it applies to v3.0.0 with no offset, so all tools fuzz
# the same revision.
RUN mkdir -p /opt/baselines/src \
 && cd /opt/baselines/src \
 && curl -fsSL -o jerryscript.tar.gz \
      https://github.com/jerryscript-project/jerryscript/archive/refs/tags/v3.0.0.tar.gz \
 && echo "4d586d922ba575d95482693a45169ebe6cb539c4b5a0d256a6651a39e47bf0fc  jerryscript.tar.gz" \
    | sha256sum -c - \
 && test "$(gzip -dc jerryscript.tar.gz | git get-tar-commit-id)" = 50200152feb724a74a5f64e44d7885151537cfad \
 && curl -fsSL -o quickjs.tar.gz \
      https://github.com/bellard/quickjs/archive/2788d71e823b522b178db3b3660ce93689534e6d.tar.gz \
 && echo "0e1d2eb5545a08f484d17f1770ffa6402a7b8d3f91a5587dcd6b8a4a4488c048  quickjs.tar.gz" \
    | sha256sum -c - \
 && test "$(gzip -dc quickjs.tar.gz | git get-tar-commit-id)" = 2788d71e823b522b178db3b3660ce93689534e6d \
 && curl -fsSL -o mruby.tar.gz \
      https://github.com/mruby/mruby/archive/refs/tags/4.0.0.tar.gz \
 && echo "e2ea271dbed14e9f2b33df773ae447b747dbc242ce2675022c0a57efea85a7b4  mruby.tar.gz" \
    | sha256sum -c -

# Layer 3: Fuzzilli, its JavaScript parser, and its target patches
COPY --from=fuzzilli /out/fuzzilli /opt/fuzzilli
COPY fuzzilli-parser/package.json fuzzilli-parser/package-lock.json \
     /opt/fuzzilli/Fuzzilli_Fuzzilli.resources/Parser/
RUN cd /opt/fuzzilli/Fuzzilli_Fuzzilli.resources/Parser \
 && npm ci --ignore-scripts --no-audit --no-fund --loglevel=error \
 && printf 'function f(a) { return a + 1; }\nf(1);\n' > /tmp/check.js \
 && /opt/fuzzilli/FuzzILTool --compile /tmp/check.js > /dev/null \
 && test -s /tmp/check.fzil \
 && rm /tmp/check.js /tmp/check.fzil

# Layer 4: the Fuzzilli builds of the targets, as Fuzzilli's Targets/ folder
# says: the patch, then the build script (JerryScript: fuzzbuild.sh; QuickJS:
# "make qjs") with clang. "--toolchain=" is the option of the campaign
# builds of JerryScript.
#
# The QuickJS patch of Fuzzilli runs all scripts in one context. So the
# global names of one Fuzzilli program stay, and the next program that
# declares them fails ("redeclaration of 'v0'"). Then the start of Fuzzilli
# often fails ("Initial corpus generation failed"). patches/ has our patch
# on top of Fuzzilli's patch: a new context for each script.
#
# Two checks follow. The REPRL check runs two scripts with the same global
# declarations in one process of each build. A short Fuzzilli run passes
# the start-up tests of Fuzzilli.
COPY patches/ /opt/baselines/patches/
RUN mkdir -p /opt/fuzzilli-targets \
 && tar -xzf /opt/baselines/src/jerryscript.tar.gz -C /opt/fuzzilli-targets \
 && cd /opt/fuzzilli-targets/jerryscript-3.0.0 \
 && patch -p1 < /opt/fuzzilli/Targets/Jerryscript/Patches/jerryscript.patch \
 && CC=clang-18 python3 tools/build.py --toolchain= \
      --compile-flag=-fsanitize-coverage=trace-pc-guard --profile=es.next \
      --lto=off --compile-flag=-D_POSIX_C_SOURCE=200809 \
      --compile-flag=-Wno-strict-prototypes --stack-limit=15 \
      > /tmp/jerry-build.log 2>&1 || { tail -40 /tmp/jerry-build.log; exit 1; } \
 && test -x build/bin/jerry \
 && tar -xzf /opt/baselines/src/quickjs.tar.gz -C /opt/fuzzilli-targets \
 && mv /opt/fuzzilli-targets/quickjs-2788d71e823b522b178db3b3660ce93689534e6d \
       /opt/fuzzilli-targets/quickjs-2788d71e \
 && cd /opt/fuzzilli-targets/quickjs-2788d71e \
 && for patch in /opt/fuzzilli/Targets/QJS/Patches/*.patch; do patch -p1 < "$patch"; done \
 && patch -p1 < /opt/baselines/patches/qjs-reprl-new-context.patch \
 && make -j"${MAKE_JOBS:-$(nproc)}" CC=clang-18 qjs > /tmp/qjs-build.log 2>&1 \
    || { tail -40 /tmp/qjs-build.log; exit 1; } \
 && test -x qjs \
 && for command in "/opt/fuzzilli-targets/jerryscript-3.0.0/build/bin/jerry --reprl-fuzzilli" \
                   "/opt/fuzzilli-targets/quickjs-2788d71e/qjs --reprl"; do \
      uv run --project /opt/campaign/python --frozen --no-dev \
        python -m grammar_mutator.campaign.reprl check -- $command || exit 1; \
    done \
 && for target in jerryscript:/opt/fuzzilli-targets/jerryscript-3.0.0/build/bin/jerry \
                  qjs:/opt/fuzzilli-targets/quickjs-2788d71e/qjs; do \
      /opt/fuzzilli/FuzzilliCli --profile="${target%%:*}" --maxIterations=50 \
        --logLevel=warning "${target#*:}" > /tmp/fuzzilli-check.log 2>&1 \
        || { tail -40 /tmp/fuzzilli-check.log; exit 1; }; \
    done

# Layer 5: the Nautilus builds of the targets: the build options of the
# campaign image, with the classic AFL instrumentation and its 64 KiB map.
# The fork server of Nautilus speaks the old AFL protocol and reads a fixed
# map of 65,536 bytes. old-forkserver.sh starts a target with
# AFL_OLD_FORKSERVER=1.
COPY old-forkserver.sh /opt/nautilus-targets/old-forkserver.sh
RUN mkdir -p /opt/nautilus-targets \
 && export AFL_LLVM_INSTRUMENT=CLASSIC \
 && tar -xzf /opt/baselines/src/jerryscript.tar.gz -C /opt/nautilus-targets \
 && cd /opt/nautilus-targets/jerryscript-3.0.0 \
 && CC=afl-clang-fast python3 tools/build.py --toolchain= --profile=es.next \
      --lto=off --stack-limit=15 --error-messages=on \
      > /tmp/jerry-build.log 2>&1 || { tail -40 /tmp/jerry-build.log; exit 1; } \
 && test -x build/bin/jerry \
 && tar -xzf /opt/baselines/src/quickjs.tar.gz -C /opt/nautilus-targets \
 && mv /opt/nautilus-targets/quickjs-2788d71e823b522b178db3b3660ce93689534e6d \
       /opt/nautilus-targets/quickjs-2788d71e \
 && cd /opt/nautilus-targets/quickjs-2788d71e \
 && make -j"${MAKE_JOBS:-$(nproc)}" CC=afl-clang-fast CONFIG_CLANG=y CONFIG_LTO= qjs \
      > /tmp/qjs-build.log 2>&1 || { tail -40 /tmp/qjs-build.log; exit 1; } \
 && test -x qjs \
 && tar -xzf /opt/baselines/src/mruby.tar.gz -C /opt/nautilus-targets \
 && cd /opt/nautilus-targets/mruby-4.0.0 \
 && CC=afl-clang-fast CXX=afl-clang-fast++ LD=afl-clang-fast \
      rake -m -j"${MAKE_JOBS:-$(nproc)}" > /tmp/mruby-build.log 2>&1 \
    || { tail -40 /tmp/mruby-build.log; exit 1; } \
 && test -x bin/mruby \
 && for target in /opt/nautilus-targets/jerryscript-3.0.0/build/bin/jerry \
                  /opt/nautilus-targets/quickjs-2788d71e/qjs \
                  /opt/nautilus-targets/mruby-4.0.0/bin/mruby; do \
      size=$(AFL_DUMP_MAP_SIZE=1 "$target"); \
      [ "$size" -le 65536 ] || { echo "$target: map size $size"; exit 1; }; \
    done

# Layer 6: Nautilus and its grammars. The generator checks that Nautilus
# reads the Python grammars with the Python of this image.
COPY --from=nautilus /out/nautilus /opt/nautilus
RUN for grammar in javascript_new ruby_custom; do \
      /opt/nautilus/generator -g "/opt/nautilus/grammars/$grammar.py" -t 30 -n 1 \
        > /tmp/nautilus-check.txt \
      && test -s /tmp/nautilus-check.txt || exit 1; \
    done \
 && rm /tmp/nautilus-check.txt

# Layer 7: d8 of Fuzzilli from the V8 image (the v8-fuzzilli runs), at the
# V8 commit of the bug lane. It gets the checks of the other targets: the
# REPRL check and a short Fuzzilli run. Without --v8-image, there is no d8.
COPY --from=v8pick /pick/ /opt/fuzzilli-targets/v8/
RUN if [ -e /opt/fuzzilli-targets/v8/d8 ]; then \
      uv run --project /opt/campaign/python --frozen --no-dev \
        python -m grammar_mutator.campaign.reprl check -- /opt/fuzzilli-targets/v8/d8 || exit 1; \
      /opt/fuzzilli/FuzzilliCli --profile=v8 --maxIterations=50 \
           --logLevel=warning /opt/fuzzilli-targets/v8/d8 > /tmp/fuzzilli-check.log 2>&1 \
      || { tail -40 /tmp/fuzzilli-check.log; exit 1; }; \
    fi
