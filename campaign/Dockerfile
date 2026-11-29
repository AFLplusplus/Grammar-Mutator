# The image of the smoke campaign: AFL++, the two targets with AFL++
# instrumentation, and the mutator builds of one commit.
#
# campaign/run-campaign.sh makes the build context and builds this file. The
# context holds mutator.tar (a "git archive" of the mutator commit) and tools/
# (the campaign scripts of the working tree). Each part has its own layer, so
# a campaign on a new commit builds only the last two layers again.

FROM ubuntu:24.04

ARG DEBIAN_FRONTEND=noninteractive

# Layer 1: the packages. wget and unzip get the ANTLR C++ runtime for the
# mutator build. Ruby, rake, bison, and gperf are for mruby. CMake is for
# JerryScript.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      build-essential clang-18 llvm-18 llvm-18-dev lld-18 git ca-certificates \
      curl wget unzip python3 python3-venv default-jre-headless uuid-dev \
      ruby rake bison gperf cmake \
 && rm -rf /var/lib/apt/lists/*

# Layer 2: AFL++ at a fixed commit
ARG AFLPP_COMMIT=2b0c164f7a3dc7d3c9d140ebad9051918bec06ef
RUN git clone -q https://github.com/AFLplusplus/AFLplusplus /opt/aflplusplus \
 && cd /opt/aflplusplus \
 && git checkout -q "$AFLPP_COMMIT" \
 && make -j"$(nproc)" LLVM_CONFIG=llvm-config-18 >/tmp/afl-build.log 2>&1 \
    || { tail -40 /tmp/afl-build.log; exit 1; } \
 && test -x afl-fuzz && test -x afl-clang-fast && test -x afl-cmin
ENV PATH=/opt/aflplusplus:$PATH

# Layer 3: JerryScript v3.0.0 with the build options of the JavaScript seed
# recipe (doc/javascript-seeds.md). "--toolchain=" turns off the default
# toolchain file of Linux aarch64, which sets its own C compiler.
RUN curl -fsSL -o /tmp/jerryscript.tar.gz \
      https://github.com/jerryscript-project/jerryscript/archive/refs/tags/v3.0.0.tar.gz \
 && echo "4d586d922ba575d95482693a45169ebe6cb539c4b5a0d256a6651a39e47bf0fc  /tmp/jerryscript.tar.gz" \
    | sha256sum -c - \
 && tar -xzf /tmp/jerryscript.tar.gz -C /opt \
 && rm /tmp/jerryscript.tar.gz \
 && cd /opt/jerryscript-3.0.0 \
 && CC=afl-clang-fast python3 tools/build.py --toolchain= --profile=es.next \
      --lto=off --stack-limit=15 --error-messages=on \
 && test -x build/bin/jerry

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

# Layer 5: the ANTLR 4.13.2 JAR
RUN curl -fsSL -o /opt/antlr-4.13.2-complete.jar \
      https://www.antlr.org/download/antlr-4.13.2-complete.jar \
 && echo "eae2dfa119a64327444672aff63e9ec35a20180dc5b8090b7a6ab85125df4d76  /opt/antlr-4.13.2-complete.jar" \
    | sha256sum -c -

# Layer 6: the mutator of one commit, built for ruby.json and for the
# JavaScript .g4 grammar. The JavaScript build reuses the ANTLR C++ runtime of
# the ruby.json build.
ADD mutator.tar /opt/gm-src/
RUN cp -a /opt/gm-src /opt/gm-ruby \
 && cd /opt/gm-ruby \
 && make -j"$(nproc)" GRAMMAR_FILE=grammars/ruby.json \
      ANTLR_JAR_LOCATION=/opt/antlr-4.13.2-complete.jar \
 && test -f libgrammarmutator-ruby.so && test -x grammar_generator-ruby
RUN cp -a /opt/gm-src /opt/gm-js \
 && cp -a /opt/gm-ruby/third_party/antlr4-cpp-runtime/. \
      /opt/gm-js/third_party/antlr4-cpp-runtime/ \
 && cd /opt/gm-js \
 && make deps \
 && make -j"$(nproc)" \
      GRAMMAR_FILE="grammars/g4/javascript/JavaScriptLexer.g4 grammars/g4/javascript/JavaScriptParser.g4" \
      G4_SUPPORT_DIR=grammars/g4/javascript/Cpp \
      ANTLR_JAR_LOCATION=/opt/antlr-4.13.2-complete.jar \
 && test -f libgrammarmutator-javascript.so && test -x grammar_parser-javascript

# The campaign tools of the working tree
COPY tools/ /opt/campaign/
