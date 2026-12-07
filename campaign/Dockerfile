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
ARG AFLPP_COMMIT=2b0c164f7a3dc7d3c9d140ebad9051918bec06ef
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
# kept. llvm-profdata and llvm-cov of the same LLVM go on the PATH. The
# coverage scripts come after the apt step, so that a change of a script does
# not run that step again.
RUN apt-get update \
 && cd /tmp \
 && apt-get download "libclang-rt-18-dev=$(dpkg-query -W -f='${Version}' clang-18)" \
 && dpkg-deb --fsys-tarfile libclang-rt-18-dev_*.deb \
    | tar -x -C / --wildcards '*/libclang_rt.profile-*.a' \
 && rm -rf /tmp/libclang-rt-18-dev_*.deb /var/lib/apt/lists/* \
 && ln -s /usr/lib/llvm-18/bin/llvm-profdata /usr/lib/llvm-18/bin/llvm-cov \
      /usr/local/bin/
COPY tools/coverage/ /opt/coverage/bin/
RUN ln -s cov-clang /opt/coverage/bin/cov-clang++

# MAKE_JOBS is the number of parallel make jobs of the coverage builds and of
# the mutator builds (default: the number of CPUs). It comes after the apt
# step, so that a new value does not run that step again.
ARG MAKE_JOBS

# Each coverage build goes to /opt/coverage/<target>/, with the generated
# sources that llvm-cov can show. llvm-cov reads the other sources from the
# source folder of the campaign build, for example /opt/mruby-4.0.0. With
# LLVM_PROFILE_FILE=/dev/null, the tools that a build runs write no profile.
# cov-check runs the binary once and prints the totals of llvm-cov.
#
# JerryScript: the options of build/bin/jerry
RUN cd /opt/jerryscript-3.0.0 \
 && LLVM_PROFILE_FILE=/dev/null CC=/opt/coverage/bin/cov-clang \
      python3 tools/build.py --toolchain= --profile=es.next --lto=off \
      --stack-limit=15 --error-messages=on \
      --builddir=/opt/coverage/jerryscript/build -j "${MAKE_JOBS:-$(nproc)}" \
 && mv /opt/coverage/jerryscript/build/bin/jerry /opt/coverage/jerryscript/ \
 && rm -rf /opt/coverage/jerryscript/build \
 && /opt/coverage/bin/cov-check /opt/coverage/jerryscript/jerry --version

# mruby: the default build configuration. MRUBY_BUILD_DIR and INSTALL_DIR
# put the build in /opt/coverage/mruby, so the campaign build bin/mruby does
# not change.
RUN cd /opt/mruby-4.0.0 \
 && LLVM_PROFILE_FILE=/dev/null CC=/opt/coverage/bin/cov-clang \
      CXX=/opt/coverage/bin/cov-clang++ LD=/opt/coverage/bin/cov-clang \
      MRUBY_BUILD_DIR=/opt/coverage/mruby/build \
      INSTALL_DIR=/opt/coverage/mruby/bin rake -m -j"${MAKE_JOBS:-$(nproc)}" \
 && cp /opt/coverage/mruby/build/host/bin/mruby /opt/coverage/mruby/ \
 && rm -rf /opt/coverage/mruby/bin \
 && find /opt/coverage/mruby/build -type f ! -name '*.c' ! -name '*.h' -delete \
 && find /opt/coverage/mruby/build -type d -empty -delete \
 && /opt/coverage/bin/cov-check /opt/coverage/mruby/mruby --version

# QuickJS: the options of the campaign qjs. QuickJS builds in its source
# folder, so the build runs in a copy with no files of the campaign build.
# The copy keeps the sources that llvm-cov shows, also the generated repl.c
# and qjscalc.c. "qjs -h" exits with 1, so cov-check runs a short script.
RUN mkdir -p /opt/coverage/quickjs \
 && cp -a /opt/quickjs-2788d71e /opt/coverage/quickjs/src \
 && cd /opt/coverage/quickjs/src \
 && make clean >/dev/null \
 && LLVM_PROFILE_FILE=/dev/null make -j"${MAKE_JOBS:-$(nproc)}" \
      CC=/opt/coverage/bin/cov-clang CONFIG_CLANG=y CONFIG_LTO= qjs \
      >/tmp/quickjs-cov-build.log 2>&1 \
    || { tail -40 /tmp/quickjs-cov-build.log; exit 1; } \
 && mv qjs /opt/coverage/quickjs/ \
 && rm -rf .obj qjsc /tmp/quickjs-cov-build.log \
 && /opt/coverage/bin/cov-check /opt/coverage/quickjs/qjs -e 'print(1)'

# Layer 9: the mutator of one commit, built for ruby.json, for the JavaScript
# .g4 grammar, and for the Ruby .g4 grammar. The .g4 builds reuse the ANTLR
# C++ runtime of the ruby.json build. The repository does not hold the Ruby
# .g4 files (upstream gives no license). The fetch module of the commit
# (grammar_mutator.grammar.fetch_g4) downloads them from grammars-v4 at the
# pinned commit and checks the SHA-256 of each file. A commit with neither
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
