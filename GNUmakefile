#
# american fuzzy lop++ - grammar mutator
# --------------------------------------
#
# Written by Shengtuo Hu
#
# Copyright 2020 AFLplusplus Project. All rights reserved.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at:
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# A grammar-based custom mutator written for GSoC '20.
#

export ENABLE_DEBUG
export FIXED_FUZZ_COUNT
export ENABLE_TESTING

BUILD = yes
ifeq "$(filter $(MAKECMDGOALS),test)" "test"
  override BUILD = no
endif
ifeq "$(filter $(MAKECMDGOALS),test_memcheck)" "test_memcheck"
  override BUILD = no
endif
ifeq "$(filter $(MAKECMDGOALS),clean)" "clean"
  override BUILD = no
endif
ifeq "$(filter $(MAKECMDGOALS),help)" "help"
  override BUILD = no
endif
ifeq "$(filter $(MAKECMDGOALS),code-format)" "code-format"
  override BUILD = no
endif
ifeq "$(filter $(MAKECMDGOALS),deps)" "deps"
  override BUILD = no
endif
ifeq "$(filter $(MAKECMDGOALS),antlr-jar)" "antlr-jar"
  override BUILD = no
endif
ifeq "$(filter $(MAKECMDGOALS),test-python)" "test-python"
  override BUILD = no
endif
ifeq "$(filter $(MAKECMDGOALS),format-deps)" "format-deps"
  override BUILD = no
endif

# ANTLR version. The ANTLR jar must have the same version as the C++ runtime
# in third_party/antlr4-cpp-runtime.
export ANTLR_VERSION = 4.13.2
# The jar that "make antlr-jar" downloads into this folder
ANTLR_JAR = antlr-$(ANTLR_VERSION)-complete.jar

ifeq ($(BUILD),yes)

  ifeq "$(ANTLR_JAR_LOCATION)" ""
    ANTLR_JAR_LOCATION = $(shell ls antlr-$(ANTLR_VERSION)-complete.jar 2>/dev/null)
  endif

  ifeq "$(ANTLR_JAR_LOCATION)" ""
    ANTLR_JAR_LOCATION = $(shell ls /usr/local/lib/antlr-$(ANTLR_VERSION)-complete.jar 2>/dev/null)
  endif

  ifeq "$(ANTLR_JAR_LOCATION)" ""
    $(error Missing antlr4.jar path. Please specify it's path using: make ANTLR_JAR_LOCATION=<path>)
  else
    TEMP := $(abspath $(ANTLR_JAR_LOCATION))
    override ANTLR_JAR_LOCATION := $(TEMP)
  endif
  # Check whether ANTLR jar exists
  ifeq (,$(wildcard $(ANTLR_JAR_LOCATION)))
    $(error Unable to find antlr4.jar in $(ANTLR_JAR_LOCATION))
  endif
  ANTLR_NAME := $(basename $(shell basename $(ANTLR_JAR_LOCATION)))
  $(info Found $(ANTLR_NAME): $(ANTLR_JAR_LOCATION))
  # Check the version of the ANTLR jar
  ANTLR_JAR_VERSION := $(shell java -jar $(ANTLR_JAR_LOCATION) 2>/dev/null | sed -n 's/.*Version \([0-9.]*\).*/\1/p')
  ifneq "$(ANTLR_JAR_VERSION)" "$(ANTLR_VERSION)"
    $(error The ANTLR jar has version '$(ANTLR_JAR_VERSION)', but the build needs $(ANTLR_VERSION): $(ANTLR_JAR_LOCATION))
  endif

  ifndef GRAMMAR_FILE
    $(error Missing the grammar file path. Please specify it's path using: make GRAMMAR_FILE=<path>)
  else
    TEMP := $(abspath $(GRAMMAR_FILE))
    override GRAMMAR_FILE := $(TEMP)
  endif
  # Check whether each grammar file exists
  $(foreach f,$(GRAMMAR_FILE),$(if $(wildcard $(f)),,$(error The grammar file does not exist: $(f))))
  # A JSON grammar is one .json file. An ANTLR grammar is one or more .g4
  # files, for example a lexer grammar and a parser grammar.
  G4_FILES := $(filter %.g4,$(GRAMMAR_FILE))
  ifneq "$(G4_FILES)" ""
    ifneq "$(G4_FILES)" "$(GRAMMAR_FILE)"
      $(error Do not mix .g4 files with other grammar files: $(GRAMMAR_FILE))
    endif
    # g4_to_json.py writes this JSON grammar and the parse map from the .g4
    # files
    GRAMMAR_JSON := $(CURDIR)/grammars/g4_grammar.json
    PARSE_MAP := $(CURDIR)/grammars/g4_parse_map.json
    # The work folder for the .g4 files (transformGrammar.py changes them)
    G4_WORK_DIR := $(CURDIR)/grammars/g4_work
    # The sub-makes compile the C++ parser of the .g4 grammar and
    # grammar_parser-<name>
    override G4_BUILD := 1
    # The folder with the C++ base classes and the rewrite script of a grammar
    # with action code, for example grammars-v4 javascript/javascript/Cpp
    ifdef G4_SUPPORT_DIR
      ifneq "$(words $(G4_SUPPORT_DIR))" "1"
        $(error G4_SUPPORT_DIR must not have spaces: $(G4_SUPPORT_DIR))
      endif
      override G4_SUPPORT_DIR := $(abspath $(G4_SUPPORT_DIR))
      ifeq (,$(wildcard $(G4_SUPPORT_DIR)/.))
        $(error G4_SUPPORT_DIR is not a folder: $(G4_SUPPORT_DIR))
      endif
    endif
  else
    ifneq "$(words $(GRAMMAR_FILE))" "1"
      $(error Give one JSON grammar file: $(GRAMMAR_FILE))
    endif
    ifdef GRAMMAR_START
      $(error GRAMMAR_START works only with .g4 grammar files)
    endif
    ifdef G4_SUPPORT_DIR
      $(error G4_SUPPORT_DIR works only with .g4 grammar files)
    endif
    GRAMMAR_JSON := $(GRAMMAR_FILE)
    override G4_BUILD :=
  endif
  export G4_BUILD
  # .grammar records the grammar files, the start rule, and the support
  # folder. A change in them makes the build generate the code again.
  GRAMMAR_STAMP := $(strip $(GRAMMAR_FILE) $(GRAMMAR_START) $(G4_SUPPORT_DIR))
  ifneq "$(shell cat .grammar 2> /dev/null)" "$(GRAMMAR_STAMP)"
    # Create or update .grammar. Make 3.81 compares file times in full
    # seconds. Wait one second first, so that .grammar is newer than each
    # file of the last build, and the build makes all of them again.
    $(info Create or update .grammar)
    $(shell sleep 1; echo $(GRAMMAR_STAMP) > .grammar)
  endif
  ifndef GRAMMAR_FILENAME
    ifneq "$(G4_FILES)" ""
      # For example, JavaScriptLexer.g4 JavaScriptParser.g4 give "javascript"
      GRAMMAR_FILENAME := $(shell basename $(lastword $(G4_FILES)) .g4 | sed -E 's/(Parser|Lexer)$$//' | tr A-Z a-z)
    else
      GRAMMAR_FILENAME := $(shell basename $(GRAMMAR_FILE) | sed 's/[_.-].*//' | tr A-Z a-z)
    endif
    $(info Selected grammar name: $(GRAMMAR_FILENAME) (from $(GRAMMAR_FILE)))
  else
    $(info Selected grammar name: $(GRAMMAR_FILENAME))
  endif

endif

# The Python tools are the package grammar_mutator in tools/ (see
# pyproject.toml). uv runs them in .venv with the versions of uv.lock. A JSON
# grammar build needs only the standard library. So with uv, it installs only
# the package (no download), and without uv, python3 runs the package from
# tools/. Set UV= to use python3 when uv is installed. A .g4 build also
# installs the ANTLR runtime (the dependency group g4).
ifeq "$(origin UV)" "undefined"
  UV := $(shell command -v uv 2> /dev/null)
endif
GRAMMAR_TOOLS = tools/grammar_mutator/grammar
UV_RUN = "$(UV)" run --project "$(CURDIR)" --frozen
ifneq "$(UV)" ""
  PYTHON = $(UV_RUN) --no-default-groups python
else
  PYTHON = PYTHONPATH="$(CURDIR)/tools$${PYTHONPATH:+:$$PYTHONPATH}" python3
endif
G4_PYTHON = $(UV_RUN) --no-default-groups --group g4 python
# Stop a target that needs uv (a .g4 build, test-python, deps)
NEED_UV = $(if $(UV),,$(error This target needs uv. See https://docs.astral.sh/uv/))
C_FLAGS_OPT =
CXX_FLAGS_OPT =
export C_FLAGS_OPT
export CXX_FLAGS_OPT

GEN_FILES = \
	.grammar \
	grammars/Grammar.g4 \
	grammars/g4_grammar.json grammars/g4_parse_map.json grammars/g4_work \
	grammars/antlr4/generated \
	src/f1_c_fuzz.c include/f1_c_fuzz.h \
	lib/antlr4_shim/generated

.PHONY: all
all: build

# Generation. f1_c_gen writes the header first and then the source file.
# The rule of the header runs it: a rule with the two targets runs it twice
# under make -j, and make 3.81 has no grouped targets. The rule of the source
# file runs the generator only if the source file is missing. f1_c_gen
# imports other modules of the grammar subpackage, so a change in any module
# of the subpackage makes the generated code again. The parse map of a .g4
# build gives the token keys.
F1_GEN = $(PYTHON) -m grammar_mutator.grammar.f1_c_gen $(GRAMMAR_JSON) $(CURDIR) $(if $(G4_FILES),$(PARSE_MAP))
GRAMMAR_MODULES = $(wildcard $(GRAMMAR_TOOLS)/*.py)

include/f1_c_fuzz.h: $(GRAMMAR_MODULES) .grammar $(GRAMMAR_JSON) $(if $(G4_FILES),$(PARSE_MAP))
	$(F1_GEN)

src/f1_c_fuzz.c: include/f1_c_fuzz.h
	@test -f $@ || $(F1_GEN)

# The Python parser for .g4 files, from the ANTLR 4 meta-grammar. A build
# finds the jar (ANTLR_JAR_LOCATION). "make test-python" does not, so it uses
# (and downloads) ANTLR_JAR.
META_PARSER = grammars/antlr4/generated/ANTLRv4Parser.py
META_ANTLR_JAR = $(or $(ANTLR_JAR_LOCATION),$(ANTLR_JAR))

$(META_PARSER): grammars/antlr4/ANTLRv4Lexer.g4 grammars/antlr4/ANTLRv4Parser.g4 $(META_ANTLR_JAR)
	java -jar $(META_ANTLR_JAR) -Dlanguage=Python3 \
	     -Xexact-output-dir -o grammars/antlr4/generated $(filter %.g4,$^)

ifneq "$(G4_FILES)" ""
# A .g4 build needs uv: g4_to_json needs the antlr4 package
$(GRAMMAR_JSON): .grammar $(GRAMMAR_TOOLS)/g4_to_json.py $(META_PARSER) $(G4_FILES)
	$(NEED_UV)
	$(G4_PYTHON) -m grammar_mutator.grammar.g4_to_json $(if $(GRAMMAR_START),--start $(GRAMMAR_START)) \
	     --parse-map $(PARSE_MAP) -o $@ $(G4_FILES)

# g4_to_json writes the parse map with the JSON grammar
$(PARSE_MAP): $(GRAMMAR_JSON)
	@test -f $@ || { echo "Missing $@. Run make clean."; exit 1; }

# The C++ parser in lib/antlr4_shim/generated: the parse tables
# (g4_grammar.cpp), the ANTLR lexer and parser from the .g4 files (changed by
# transformGrammar.py, if the support folder has it), and the C++ base classes
# of the support folder. Without G4_SUPPORT_DIR, a grammar with action code
# fails at the C++ compile step with a hint. The lexer and parser stay in the
# global namespace (no -package), because the base classes use their names
# without a namespace. The target is the file that the recipe writes last.
SHIM_GENERATED = lib/antlr4_shim/generated/g4_grammar.cpp
$(SHIM_GENERATED): .grammar $(G4_FILES) $(if $(G4_SUPPORT_DIR),$(wildcard $(G4_SUPPORT_DIR)/*)) \
                           $(GRAMMAR_JSON) $(PARSE_MAP) $(GRAMMAR_TOOLS)/g4_c_gen.py
	@$(MAKE) -C lib clean
	rm -rf "$(G4_WORK_DIR)"
	mkdir -p "$(G4_WORK_DIR)" lib/antlr4_shim/generated
	cp $(G4_FILES) "$(G4_WORK_DIR)/"
	$(if $(G4_SUPPORT_DIR),if [ -f "$(G4_SUPPORT_DIR)/transformGrammar.py" ]; then \
	     (cd "$(G4_WORK_DIR)" && $(PYTHON) "$(G4_SUPPORT_DIR)/transformGrammar.py"); fi)
	$(if $(G4_SUPPORT_DIR),for f in "$(G4_SUPPORT_DIR)"/*.cpp "$(G4_SUPPORT_DIR)"/*.h; do \
	     [ ! -f "$$f" ] || cp "$$f" lib/antlr4_shim/generated/ || exit 1; done)
	java -jar $(ANTLR_JAR_LOCATION) -Dlanguage=Cpp -Xexact-output-dir \
	     -o lib/antlr4_shim/generated "$(G4_WORK_DIR)"/*.g4
	$(PYTHON) -m grammar_mutator.grammar.g4_c_gen --grammar $(GRAMMAR_JSON) --parse-map $(PARSE_MAP) \
	     --namespace g4build -o lib/antlr4_shim/generated
else
grammars/Grammar.g4: $(GRAMMAR_TOOLS)/f1_g4_translate.py $(GRAMMAR_TOOLS)/f1_common.py .grammar $(GRAMMAR_JSON)
	$(PYTHON) -m grammar_mutator.grammar.f1_g4_translate $(GRAMMAR_JSON) ./grammars

SHIM_GENERATED = lib/antlr4_shim/generated
$(SHIM_GENERATED): grammars/Grammar.g4 .grammar
	@$(MAKE) -C lib clean
	java -jar $(ANTLR_JAR_LOCATION) \
	     -Dlanguage=Cpp -DcontextSuperClass=antlr4::RuleContextWithAltNum \
	     -o lib/antlr4_shim/generated \
	     $(abspath grammars/Grammar.g4)
endif

.PHONY: build
build: src/f1_c_fuzz.c include/f1_c_fuzz.h third_party build_lib
	@$(MAKE) -C src all GRAMMAR_FILE="$(GRAMMAR_FILE)" GRAMMAR_FILENAME=$(GRAMMAR_FILENAME)
	@ln -sf src/grammar_generator-$(GRAMMAR_FILENAME) grammar_generator-$(GRAMMAR_FILENAME)
	@ln -sf src/libgrammarmutator-$(GRAMMAR_FILENAME).so libgrammarmutator-$(GRAMMAR_FILENAME).so
ifneq "$(G4_FILES)" ""
	@ln -sf src/grammar_parser-$(GRAMMAR_FILENAME) grammar_parser-$(GRAMMAR_FILENAME)
endif

.PHONY: build_lib
build_lib: $(SHIM_GENERATED) src/f1_c_fuzz.c include/f1_c_fuzz.h third_party
	@$(MAKE) -C lib all

ifdef ENABLE_TESTING
all: build_test

.PHONY: build_test
build_test: build third_party
	@$(MAKE) -C tests build GRAMMAR_FILE="$(GRAMMAR_FILE)" GRAMMAR_FILENAME=$(GRAMMAR_FILENAME)
endif

.PHONY: third_party
third_party:
	@$(MAKE) -C third_party

.PHONY: test
test:
	@$(MAKE) -C tests all GRAMMAR_FILENAME=$(GRAMMAR_FILENAME)

.PHONY: test_memcheck
test_memcheck:
	@$(MAKE) -C tests memcheck

# Unit tests for the Python tools (tests/python). Some tests run the jar.
.PHONY: test-python
test-python: $(META_PARSER) $(META_ANTLR_JAR)
	$(NEED_UV)
	ANTLR_JAR=$(abspath $(META_ANTLR_JAR)) $(UV_RUN) python -m unittest discover -s tests/python

# The Python tools in .venv (the package and the dependency groups dev and
# g4), with the versions of uv.lock. The uv commands of the other targets also
# install them when necessary.
.PHONY: deps
deps:
	$(NEED_UV)
	"$(UV)" sync --project "$(CURDIR)" --frozen

.PHONY: format-deps
format-deps: deps

# The clang-format major version from pyproject.toml. Other major versions
# give different output.
CLANG_FORMAT_VERSION := $(shell sed -n 's/^ *"clang-format==\([0-9][0-9]*\)\..*/\1/p' pyproject.toml)

# Download the ANTLR jar that matches ANTLR_VERSION into this folder. Build
# scripts (for example AFL++'s build_grammar_mutator.sh) can use this target, so
# that they do not need to know the ANTLR version.
.PHONY: antlr-jar
antlr-jar: $(ANTLR_JAR)

$(ANTLR_JAR):
	wget -q -O $@.tmp https://www.antlr.org/download/$@ && mv $@.tmp $@

# The format tool takes clang-format from .venv (uv installs it), else from
# CLANG_FORMAT_BIN, clang-format-$(CLANG_FORMAT_VERSION), or clang-format.
ifneq "$(UV)" ""
  FORMAT_PYTHON = $(UV_RUN) python
else
  FORMAT_PYTHON = $(PYTHON)
endif

.PHONY: code-format
code-format: export LLVM_VERSION = $(CLANG_FORMAT_VERSION)
code-format:
	$(FORMAT_PYTHON) -m grammar_mutator.format.custom_format -i \
	     src/*.c src/benchmark/*.c src/benchmark/*.h tests/*.cpp src/*.h tests/*.h include/*.h

.PHONY: clean
clean:
	@$(MAKE) -C lib $@
	@$(MAKE) -C src $@
	@$(MAKE) -C tests $@
	@$(MAKE) -C third_party $@
	@rm -rf $(GEN_FILES)
	@rm -rf grammars/__pycache__ grammars/antlr4/__pycache__
	@# The files of older .g4 builds
	@rm -rf src/grammar_parser-*.d grammars/g4_python
	@rm -f grammar_generator-* libgrammarmutator-*.so grammar_parser-* src/grammar_parser-*

.PHONY: help
help:
	@echo "HELP --- the following make targets exist:"
	@echo "=========================================="
	@echo "all: compiles everything"
	@echo "build: compiles the grammar mutator library"
	@echo "build_test: compiles all test cases (if ENABLE_TESTING=1)"
	@echo "test: runs the testing framework (if ENABLE_TESTING=1)"
	@echo "test_memcheck: runs Valgrind with all test cases to pinpoint memory leaks"
	@echo "               (if ENABLE_TESTING=1 and have Valgrind)"
	@echo "test-python: runs the unit tests of the Python tools"
	@echo "clean: cleans everything compiled"
	@echo "antlr-jar: downloads the ANTLR $(ANTLR_VERSION) jar into this folder"
	@echo "code-format: format the code with clang-format $(CLANG_FORMAT_VERSION)"
	@echo "deps: install the Python tools (uv.lock) into .venv with uv"
	@echo "format-deps: same as deps"
	@echo "help: shows help information"
	@echo "=========================================="
	@echo
	@echo "Known build environment options:"
	@echo "=========================================="
	@echo "ENABLE_TESTING - compiles test cases"
	@echo "ENABLE_DEBUG - compiles with '-g' option for debug purposes"
	@echo "GRAMMAR_FILE - the path to the input grammar file: one .json file, or one or"
	@echo "               more ANTLR 4 .g4 files (for example \"Lexer.g4 Parser.g4\")"
	@echo "GRAMMAR_START - the start rule of a .g4 grammar (default: the first parser rule)"
	@echo "G4_SUPPORT_DIR - for a .g4 grammar with action code: the grammars-v4 folder of the"
	@echo "                 C++ target (for example javascript/javascript/Cpp)"
	@echo "GRAMMAR_FILENAME - name that will be used in the naming of the generated grammar"
	@echo "                   files, e.g. \"ruby\" => ./grammar_generator-ruby"
	@echo "ANTLR_JAR_LOCATION - the path to ANTLR4 jar file"
	@echo "UV - the uv program (default: uv from PATH). With UV= a JSON grammar build"
	@echo "     runs the Python tools with python3."
	@echo "=========================================="
	@echo "e.g.: make ENABLE_TESTING=1 GRAMMAR_FILE=./grammars/ruby.json \\"
	@echo "           ANTLR_JAR_LOCATION=./antlr-$(ANTLR_VERSION)-complete.jar"
