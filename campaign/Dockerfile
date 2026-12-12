# The image of the smoke campaign: AFL++, the three targets with AFL++
# instrumentation, their source coverage builds, and the mutator builds of
# one commit.
#
# campaign/run-campaign.sh makes the build context and builds this file. The
# context holds mutator.tar (a "git archive" of the mutator commit) and tools/
# (the campaign tools of the working tree). tools/ holds the scripts, the
# Python package in python/, the harness sources in harness/, and the
# coverage scripts in coverage/. Each part has its own layer, so a campaign
# on a new commit builds only the last layers again.

# The base image is pinned by its digest, so that a rebuild after a Docker
# reset gets the same base. run-campaign.sh records the compiler and package
# versions in versions.txt.
FROM ubuntu:24.04@sha256:562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b

ARG DEBIAN_FRONTEND=noninteractive

# Layer 1: the packages. unzip extracts the ANTLR C++ runtime for the mutator
# build. Ruby, rake, bison, and gperf are for mruby. CMake is for
# JerryScript.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      build-essential clang-18 llvm-18 llvm-18-dev lld-18 git ca-certificates \
      curl unzip python3 python3-venv default-jre-headless uuid-dev \
      ruby rake bison gperf cmake \
 && rm -rf /var/lib/apt/lists/*

# Layer 2: AFL++ at a fixed commit. A fetch of only this commit works also if
# the upstream branch moves.
ARG AFLPP_COMMIT=3385f711ee104ac58c416397901e81b6898860c8
RUN git init -q /opt/aflplusplus \
 && cd /opt/aflplusplus \
 && git remote add origin https://github.com/AFLplusplus/AFLplusplus \
 && git fetch -q --depth 1 origin "$AFLPP_COMMIT" \
 && git checkout -q FETCH_HEAD \
 && make -j"$(nproc)" LLVM_CONFIG=llvm-config-18 >/tmp/afl-build.log 2>&1 \
    || { tail -40 /tmp/afl-build.log; exit 1; } \
 && test -x afl-fuzz && test -x afl-clang-fast && test -x afl-cmin
ENV PATH=/opt/aflplusplus:$PATH

# Layer 3: JerryScript v3.0.0 with the build options of the JavaScript seed
# recipe (doc/javascript-seeds.md). "--toolchain=" turns off the default
# toolchain file of Linux aarch64, which sets its own C compiler. A second
# build (build-status) makes the libraries of the sample harness.
RUN curl -fsSL -o /tmp/jerryscript.tar.gz \
      https://github.com/jerryscript-project/jerryscript/archive/refs/tags/v3.0.0.tar.gz \
 && echo "4d586d922ba575d95482693a45169ebe6cb539c4b5a0d256a6651a39e47bf0fc  /tmp/jerryscript.tar.gz" \
    | sha256sum -c - \
 && tar -xzf /tmp/jerryscript.tar.gz -C /opt \
 && rm /tmp/jerryscript.tar.gz \
 && cd /opt/jerryscript-3.0.0 \
 && CC=afl-clang-fast python3 tools/build.py --toolchain= --profile=es.next \
      --lto=off --stack-limit=15 --error-messages=on \
 && test -x build/bin/jerry \
 && CC=afl-clang-fast python3 tools/build.py --toolchain= --profile=es.next \
      --lto=off --stack-limit=15 --error-messages=on --line-info=on \
      --vm-throw=on --jerry-cmdline=off --builddir=build-status \
 && test -f build-status/lib/libjerry-core.a

# Layer 4: mruby 4.0.0 with the default build configuration. "rake -m" builds
# in parallel, as the mruby CI does.
RUN curl -fsSL -o /tmp/mruby.tar.gz \
      https://github.com/mruby/mruby/archive/refs/tags/4.0.0.tar.gz \
 && echo "e2ea271dbed14e9f2b33df773ae447b747dbc242ce2675022c0a57efea85a7b4  /tmp/mruby.tar.gz" \
    | sha256sum -c - \
 && tar -xzf /tmp/mruby.tar.gz -C /opt \
 && rm /tmp/mruby.tar.gz \
 && cd /opt/mruby-4.0.0 \
 && CC=afl-clang-fast CXX=afl-clang-fast++ LD=afl-clang-fast rake -m -j"$(nproc)" \
 && test -x bin/mruby

# Layer 5: QuickJS at a fixed commit, the revision of the QuickJS target of
# Fuzzilli. The build uses the default options with two changes.
# CONFIG_CLANG=y selects the flags for clang. CONFIG_LTO= turns off link time
# optimization, because afl-clang-fast does not instrument it. The harness
# of the qjs-status run links libquickjs.a of the same build.
RUN curl -fsSL -o /tmp/quickjs.tar.gz \
      https://github.com/bellard/quickjs/archive/2788d71e823b522b178db3b3660ce93689534e6d.tar.gz \
 && echo "0e1d2eb5545a08f484d17f1770ffa6402a7b8d3f91a5587dcd6b8a4a4488c048  /tmp/quickjs.tar.gz" \
    | sha256sum -c - \
 && tar -xzf /tmp/quickjs.tar.gz -C /opt \
 && rm /tmp/quickjs.tar.gz \
 && mv /opt/quickjs-2788d71e823b522b178db3b3660ce93689534e6d /opt/quickjs-2788d71e \
 && cd /opt/quickjs-2788d71e \
 && make -j"$(nproc)" CC=afl-clang-fast CONFIG_CLANG=y CONFIG_LTO= \
      qjs libquickjs.a >/tmp/quickjs-build.log 2>&1 \
    || { tail -40 /tmp/quickjs-build.log; exit 1; } \
 && test -x qjs && test -f libquickjs.a

# Layer 6: the ANTLR 4.13.2 JAR and C++ runtime source. With the zip file in
# its folder, the mutator build does not download it again.
RUN curl -fsSL -o /opt/antlr-4.13.2-complete.jar \
      https://www.antlr.org/download/antlr-4.13.2-complete.jar \
 && echo "eae2dfa119a64327444672aff63e9ec35a20180dc5b8090b7a6ab85125df4d76  /opt/antlr-4.13.2-complete.jar" \
    | sha256sum -c - \
 && curl -fsSL -o /opt/antlr4-cpp-runtime-4.13.2-source.zip \
      https://www.antlr.org/download/antlr4-cpp-runtime-4.13.2-source.zip \
 && echo "0ed13668906e86dbc0dcddf30fdee68c10203dea4e83852b4edb810821bee3c4  /opt/antlr4-cpp-runtime-4.13.2-source.zip" \
    | sha256sum -c -

# Layer 7: uv, from the official image, pinned by its digest. uv runs the
# Python package of a mutator commit and the campaign tools with the python3
# of the image.
COPY --from=ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f \
     /uv /uvx /usr/local/bin/
ENV UV_PYTHON_PREFERENCE=only-system

# Layer 8: the source coverage builds of the targets, for the coverage
# replay (doc/coverage.md). They have no AFL++ instrumentation. cov-clang
# calls the clang of AFL++ with the coverage flags. So each build uses the
# commands of its campaign build with only another compiler. The profile
# runtime comes from the libclang-rt package of the installed clang version.
# The package holds all sanitizer runtimes, so only the profile runtime is
# kept. llvm-profdata and llvm-cov of the same LLVM go on the PATH.
# tools/coverage-build/ holds the inputs of the engine builds: the compiler
# wrapper, the mruby config, and the option and macro lines of the proof
# files. It comes after the apt step, so a change does not run that step
# again. The other coverage files (tools/coverage/) come with the late
# layer. So a change of a trap, a reason, or cov-check does not build the
# engines again.
RUN apt-get update \
 && cd /tmp \
 && apt-get download "libclang-rt-18-dev=$(dpkg-query -W -f='${Version}' clang-18)" \
 && dpkg-deb --fsys-tarfile libclang-rt-18-dev_*.deb \
    | tar -x -C / --wildcards '*/libclang_rt.profile-*.a' \
 && rm -rf /tmp/libclang-rt-18-dev_*.deb /var/lib/apt/lists/* \
 && ln -s /usr/lib/llvm-18/bin/llvm-profdata /usr/lib/llvm-18/bin/llvm-cov \
      /usr/local/bin/
COPY tools/coverage-build/ /opt/coverage/bin/
RUN cd /opt/coverage/bin \
 && ln -s cov-clang cov-clang++ && ln -s cov-clang gc-clang && ln -s cov-clang gc-clang++

# MAKE_JOBS is the number of parallel make jobs of the coverage builds and of
# the mutator builds (default: the number of CPUs). It comes after the apt
# step, so that a new value does not run that step again.
ARG MAKE_JOBS

# The coverage builds are the builds of the status harnesses. This layer
# builds the engine libraries two times. The first
# build uses cov-clang (in cov/ or src/build/). The second build uses
# gc-clang for the proof "not linked" (in gc/). The late layer links the
# harness. Each build uses the engine options of the status harness build
# and the proof lines of its target (/opt/coverage/bin/proofs). The build
# runs in a copy of the source folder, /opt/coverage/<target>/src. In this
# copy, the build blanks the lines of each macro proof. llvm-cov reads the
# sources there. With
# LLVM_PROFILE_FILE=/dev/null, the tools that a build runs write no profile.
#
# JerryScript: the options of build-status. Each option proof adds a compile
# flag. The blanked asserts leave variables and parameters that only an
# assert used, so the warnings about unused code are off. Warnings do not
# change the code.
RUN cov=/opt/coverage/jerryscript \
 && proofs=/opt/coverage/bin/proofs/jerryscript.txt \
 && mkdir -p "$cov" \
 && cp -a /opt/jerryscript-3.0.0 "$cov/src" \
 && rm -rf "$cov/src/build" "$cov/src/build-status" \
 && sed -n 's/^macro //p' "$proofs" | while read -r name file lines; do \
      sed -i "${lines%-*},${lines#*-}s/.*/\\\\/" "$cov/src/$file" || exit 1; \
    done \
 && set -- $(sed -n 's/^option \([^ ]*\) .*/--compile-flag=\1/p' "$proofs") \
 && cd "$cov/src" \
 && for kind in cov gc; do \
      LLVM_PROFILE_FILE=/dev/null CC=/opt/coverage/bin/$kind-clang \
        python3 tools/build.py --toolchain= --profile=es.next --lto=off \
        --stack-limit=15 --error-messages=on --line-info=on --vm-throw=on \
        --jerry-cmdline=off --compile-flag=-Wno-unused \
        --compile-flag=-Wno-unused-parameter "$@" \
        --builddir=/opt/coverage/jerryscript/$kind -j "${MAKE_JOBS:-$(nproc)}" \
        > "$cov/$kind.log" 2>&1 \
        || { tail -40 "$cov/$kind.log"; exit 1; }; \
    done

# mruby: the default build configuration with the changes of mruby.rb. Each
# option proof leaves out a gem. The coverage build is in src/build, so that
# the generated sources of the build are in the source folder. The build in
# gc/build has the same folders below build/, so that the not-linked step
# finds the generated source of each object. INSTALL_DIR keeps the build
# from the bin folder of the source.
RUN cov=/opt/coverage/mruby \
 && proofs=/opt/coverage/bin/proofs/mruby.txt \
 && mkdir -p "$cov" \
 && cp -a /opt/mruby-4.0.0 "$cov/src" \
 && rm -rf "$cov/src/build" "$cov/src/bin" \
 && sed -n 's/^macro //p' "$proofs" | while read -r name file lines; do \
      sed -i "${lines%-*},${lines#*-}s/.*/\\\\/" "$cov/src/$file" || exit 1; \
    done \
 && { ! grep '^option ' "$proofs" | grep -v '^option --without-gem='; } \
 && gems=$(sed -n 's/^option --without-gem=\([^ ]*\) .*/\1/p' "$proofs") \
 && cd "$cov/src" \
 && for kind in cov gc; do \
      dir=$cov/src/build; [ "$kind" = cov ] || dir=$cov/gc/build; \
      LLVM_PROFILE_FILE=/dev/null MRUBY_CONFIG=/opt/coverage/bin/mruby.rb \
        COV_GEMS_OFF="$gems" CC=/opt/coverage/bin/$kind-clang \
        CXX=/opt/coverage/bin/$kind-clang++ LD=/opt/coverage/bin/$kind-clang \
        MRUBY_BUILD_DIR="$dir" INSTALL_DIR="/tmp/mruby-$kind" \
        rake -m -j"${MAKE_JOBS:-$(nproc)}" > "$cov/$kind.log" 2>&1 \
        || { tail -40 "$cov/$kind.log"; exit 1; }; \
      rm -rf "/tmp/mruby-$kind"; \
    done

# QuickJS: the options of the campaign build (CONFIG_CLANG=y CONFIG_LTO=),
# and only libquickjs.a, the library of the harness. QuickJS builds in its
# source folder, so the build runs in a copy with no files of the campaign
# build. OBJDIR puts the objects in cov/obj or gc/obj, and the library goes
# to cov/ or gc/. The proof file has no option line: an option would remove
# code that a test case can reach. The build stops if it gets one.
RUN cov=/opt/coverage/quickjs \
 && proofs=/opt/coverage/bin/proofs/quickjs.txt \
 && mkdir -p "$cov" \
 && cp -a /opt/quickjs-2788d71e "$cov/src" \
 && cd "$cov/src" \
 && make clean >/dev/null \
 && sed -n 's/^macro //p' "$proofs" | while read -r name file lines; do \
      sed -i "${lines%-*},${lines#*-}s/.*/\\\\/" "$cov/src/$file" || exit 1; \
    done \
 && { ! grep '^option ' "$proofs"; } \
 && for kind in cov gc; do \
      LLVM_PROFILE_FILE=/dev/null make -j"${MAKE_JOBS:-$(nproc)}" \
        CC=/opt/coverage/bin/$kind-clang CONFIG_CLANG=y CONFIG_LTO= \
        OBJDIR="$cov/$kind/obj" libquickjs.a > "$cov/$kind.log" 2>&1 \
        || { tail -40 "$cov/$kind.log"; exit 1; }; \
      mv libquickjs.a "$cov/$kind/"; \
    done

# Layer 9: the mutator of one commit, built for ruby.json, for the JavaScript
# .g4 grammar, and for the Ruby .g4 grammar. The .g4 builds reuse the ANTLR
# C++ runtime of the ruby.json build. The repository does not hold the Ruby
# .g4 files (upstream gives no license). The fetch module of the commit
# (grammar_mutator.grammar.fetch_g4) downloads them from grammars-v4 at the
# pinned commit and checks the SHA-256 of each file. Then it applies the local
# changes and checks the SHA-256 of each changed file. A commit with neither
# the files nor the module gets no /opt/gm-ruby-g4; its Ruby runs use
# ruby.json. A commit with the Python package (pyproject.toml and
# tools/grammar_mutator) runs its Python tools with uv. An older commit (1.6.0
# and before) has the old scripts: "make deps" installs their packages into
# .venv with pip.
ADD mutator.tar /opt/gm-src/
RUN cp -a /opt/gm-src /opt/gm-ruby \
 && cp /opt/antlr4-cpp-runtime-4.13.2-source.zip \
      /opt/gm-ruby/third_party/antlr4-cpp-runtime/ \
 && cd /opt/gm-ruby \
 && make -j"${MAKE_JOBS:-$(nproc)}" GRAMMAR_FILE=grammars/ruby.json \
      ANTLR_JAR_LOCATION=/opt/antlr-4.13.2-complete.jar \
 && test -f libgrammarmutator-ruby.so && test -x grammar_generator-ruby
RUN cp -a /opt/gm-src /opt/gm-js \
 && cp -a /opt/gm-ruby/third_party/antlr4-cpp-runtime/. \
      /opt/gm-js/third_party/antlr4-cpp-runtime/ \
 && cd /opt/gm-js \
 && if [ ! -f pyproject.toml ] || [ ! -d tools/grammar_mutator ]; then make deps; fi \
 && make -j"${MAKE_JOBS:-$(nproc)}" \
      GRAMMAR_FILE="grammars/g4/javascript/JavaScriptLexer.g4 grammars/g4/javascript/JavaScriptParser.g4" \
      G4_SUPPORT_DIR=grammars/g4/javascript/Cpp \
      ANTLR_JAR_LOCATION=/opt/antlr-4.13.2-complete.jar \
 && test -f libgrammarmutator-javascript.so && test -x grammar_parser-javascript
RUN cp -a /opt/gm-src /opt/gm-ruby-g4 \
 && cd /opt/gm-ruby-g4 \
 && if [ ! -f grammars/g4/ruby/RubyParser.g4 ] \
       && [ -f tools/grammar_mutator/grammar/fetch_g4.py ]; then \
      uv run --project . --frozen --no-default-groups \
        python -m grammar_mutator.grammar.fetch_g4 ruby; \
    fi \
 && if [ ! -f grammars/g4/ruby/RubyParser.g4 ]; then \
      echo "The mutator commit has no Ruby .g4 grammar"; \
      rm -rf /opt/gm-ruby-g4; exit 0; \
    fi \
 && cp -a /opt/gm-ruby/third_party/antlr4-cpp-runtime/. \
      /opt/gm-ruby-g4/third_party/antlr4-cpp-runtime/ \
 && make -j"${MAKE_JOBS:-$(nproc)}" \
      GRAMMAR_FILE="grammars/g4/ruby/RubyLexer.g4 grammars/g4/ruby/RubyParser.g4" \
      ANTLR_JAR_LOCATION=/opt/antlr-4.13.2-complete.jar \
 && test -f libgrammarmutator-ruby.so && test -x grammar_parser-ruby

# The campaign tools of the working tree, and the environment of their
# Python package
COPY tools/ /opt/campaign/
RUN uv sync --project /opt/campaign/python --frozen --no-default-groups

# The sample harnesses of the js-status and ruby-status runs come from the
# campaign files of the working tree. So they do not depend on the mutator
# commit. The JerryScript libraries of build-status have line information,
# so the harness can report where a run stopped. The mruby harness uses the
# flags of the mruby build (mruby-config). The harness check tests the
# status records of each harness.
RUN mkdir -p /opt/harness \
 && cd /opt/jerryscript-3.0.0 \
 && afl-clang-fast -O2 -I jerry-core/include -I jerry-ext/include \
      -I /opt/campaign/harness -o /opt/harness/jerry-status \
      /opt/campaign/harness/jerry-status.c \
      build-status/lib/libjerry-ext.a build-status/lib/libjerry-core.a \
      build-status/lib/libjerry-port.a -lm \
 && uv run --project /opt/campaign/python --frozen --no-default-groups \
      python -m grammar_mutator.campaign.harness_check jerry \
      /opt/harness/jerry-status build/bin/jerry \
 && config=/opt/mruby-4.0.0/bin/mruby-config \
 && afl-clang-fast $("$config" --cflags) -I /opt/campaign/harness \
      -o /opt/harness/mruby-status /opt/campaign/harness/mruby-status.c \
      $("$config" --ldflags) $("$config" --libs) \
 && uv run --project /opt/campaign/python --frozen --no-default-groups \
      python -m grammar_mutator.campaign.harness_check mruby \
      /opt/harness/mruby-status /opt/mruby-4.0.0/bin/mruby

# The sample harness of the qjs-status run, from the campaign files of the
# working tree
RUN cd /opt/quickjs-2788d71e \
 && afl-clang-fast -O2 -I . -I /opt/campaign/harness -o /opt/harness/qjs-status \
      /opt/campaign/harness/qjs-status.c libquickjs.a -lm -ldl -lpthread \
 && uv run --project /opt/campaign/python --frozen --no-default-groups \
      python -m grammar_mutator.campaign.harness_check \
      qjs /opt/harness/qjs-status ./qjs

# The coverage builds of the js-status, ruby-status, and qjs-status
# harnesses, from the harness sources of the working tree and the engine
# libraries of layer 8
# (doc/coverage.md). Each harness is linked two times. The coverage build
# goes to /opt/coverage/<target>/. The build with gc-clang goes to gc/. The
# linker writes the removed sections to gc/link.log. cov-check runs the
# coverage build once and checks each proof. A replay of one file gives the
# functions of the coverage build. The not-linked step then writes
# not-linked.txt from the linker output. exclude.txt, the list of the
# replay, is not-linked.txt and the files of the traps. The coverage files
# of the late layer are in /opt/campaign/coverage.
RUN cov=/opt/coverage/jerryscript \
 && py=/opt/campaign/python/.venv/bin/python \
 && flags="-O2 -I $cov/src/jerry-core/include -I $cov/src/jerry-ext/include -I /opt/campaign/harness" \
 && libs="lib/libjerry-ext.a lib/libjerry-core.a lib/libjerry-port.a" \
 && cd "$cov/cov" \
 && /opt/coverage/bin/cov-clang $flags -o "$cov/jerry-status" /opt/campaign/harness/jerry-status.c \
      $libs -lm \
 && cd "$cov/gc" \
 && /opt/coverage/bin/gc-clang $flags -o jerry-status /opt/campaign/harness/jerry-status.c \
      $libs -lm -Wl,--gc-sections -Wl,--print-gc-sections 2> link.log \
    || { tail -20 link.log; exit 1; } \
 && mkdir /tmp/check-js \
 && echo 'var check = 1;' > /tmp/check-js/check.js \
 && COV_CHECK_PYTHON=$py /opt/campaign/coverage/cov-check \
      --proofs /opt/campaign/coverage/proofs/jerryscript.txt --source "$cov/src" \
      --original /opt/jerryscript-3.0.0 "$cov/jerry-status" /tmp/check-js/check.js \
 && "$py" -m grammar_mutator.coverage.replay run /tmp/check-js /tmp/check-js-out \
      -- "$cov/jerry-status" @@ \
 && "$py" -m grammar_mutator.coverage.reachable not-linked link.log "$cov/src" \
      "$cov/not-linked.txt" --build-root "$cov/gc" --functions /tmp/check-js-out/coverage.json \
 && cp "$cov/not-linked.txt" "$cov/exclude.txt" \
 && rm -rf /tmp/check-js /tmp/check-js-out

# mruby: the harness uses the flags of the build (mruby-config). cov-traps
# writes traps.c with one function for each trap of the proof file, and
# prints the link options that send the calls of the function to it (--wrap).
# cov-traps gets the trap names from grammar_mutator.coverage.proofs.
RUN cov=/opt/coverage/mruby \
 && bin=/opt/campaign/coverage \
 && proofs=$bin/proofs/mruby.txt \
 && py=/opt/campaign/python/.venv/bin/python \
 && wraps=$(COV_CHECK_PYTHON=$py "$bin/cov-traps" "$proofs" "$cov/traps.c") \
 && config=$cov/src/build/host/bin/mruby-config \
 && /opt/coverage/bin/cov-clang $("$config" --cflags) -I /opt/campaign/harness \
      -I "$bin" -o "$cov/mruby-status" /opt/campaign/harness/mruby-status.c \
      "$cov/traps.c" $wraps $("$config" --ldflags) $("$config" --libs) \
 && config=$cov/gc/build/host/bin/mruby-config \
 && cd "$cov/gc" \
 && /opt/coverage/bin/gc-clang $("$config" --cflags) -I /opt/campaign/harness \
      -I "$bin" -o mruby-status /opt/campaign/harness/mruby-status.c \
      "$cov/traps.c" $wraps $("$config" --ldflags) $("$config" --libs) \
      -Wl,--gc-sections -Wl,--print-gc-sections 2> link.log \
    || { tail -20 link.log; exit 1; } \
 && mkdir /tmp/check-rb \
 && echo 'check = 1' > /tmp/check-rb/check.rb \
 && COV_CHECK_PYTHON=$py "$bin/cov-check" --proofs "$proofs" \
      --source "$cov/src" --original /opt/mruby-4.0.0 "$cov/mruby-status" /tmp/check-rb/check.rb \
 && "$py" -m grammar_mutator.coverage.replay run /tmp/check-rb /tmp/check-rb-out \
      -- "$cov/mruby-status" @@ \
 && "$py" -m grammar_mutator.coverage.reachable not-linked link.log "$cov/src" \
      "$cov/not-linked.txt" --build-root "$cov/gc" --functions /tmp/check-rb-out/coverage.json \
 && { cat "$cov/not-linked.txt"; \
      if [ -n "$wraps" ]; then \
        echo "# trap: the program stops in a trap of proofs/mruby.txt"; \
        echo "$cov/traps.c"; \
        echo "$bin/cov-trap.h"; \
      fi; } > "$cov/exclude.txt" \
 && rm -rf /tmp/check-rb /tmp/check-rb-out

# QuickJS: the harness links libquickjs.a, as the qjs-status build does
RUN cov=/opt/coverage/quickjs \
 && bin=/opt/campaign/coverage \
 && py=/opt/campaign/python/.venv/bin/python \
 && flags="-O2 -I $cov/src -I /opt/campaign/harness" \
 && libs="libquickjs.a -lm -ldl -lpthread" \
 && cd "$cov/cov" \
 && /opt/coverage/bin/cov-clang $flags -o "$cov/qjs-status" /opt/campaign/harness/qjs-status.c \
      $libs \
 && cd "$cov/gc" \
 && /opt/coverage/bin/gc-clang $flags -o qjs-status /opt/campaign/harness/qjs-status.c \
      $libs -Wl,--gc-sections -Wl,--print-gc-sections 2> link.log \
    || { tail -20 link.log; exit 1; } \
 && mkdir /tmp/check-qjs \
 && echo 'var check = 1;' > /tmp/check-qjs/check.js \
 && COV_CHECK_PYTHON=$py "$bin/cov-check" --proofs "$bin/proofs/quickjs.txt" \
      --source "$cov/src" --original /opt/quickjs-2788d71e "$cov/qjs-status" /tmp/check-qjs/check.js \
 && "$py" -m grammar_mutator.coverage.replay run /tmp/check-qjs /tmp/check-qjs-out \
      -- "$cov/qjs-status" @@ \
 && "$py" -m grammar_mutator.coverage.reachable not-linked link.log "$cov/src" \
      "$cov/not-linked.txt" --build-root "$cov/gc" --functions /tmp/check-qjs-out/coverage.json \
 && cp "$cov/not-linked.txt" "$cov/exclude.txt" \
 && rm -rf /tmp/check-qjs /tmp/check-qjs-out
