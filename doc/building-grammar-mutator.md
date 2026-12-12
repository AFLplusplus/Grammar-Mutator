Building Grammar Mutator
===

## Prerequisites

The build needs these tools and packages:

```bash
sudo apt install valgrind default-jre python3
# ANTLR 4.13.2 needs Java 11 or later. In the Grammar-Mutator folder,
# `make antlr-jar` downloads the jar that matches the build. Or download it:
wget https://www.antlr.org/download/antlr-4.13.2-complete.jar
sudo mv antlr-4.13.2-complete.jar /usr/local/lib
```

The Python tools are one package in `tools/grammar_mutator` (see `pyproject.toml`).
[uv](https://docs.astral.sh/uv/) installs their dependencies with the versions in `uv.lock`.
A build with a `.g4` grammar needs uv. A build with a JSON grammar does not need it.

- With make, uv puts the dependencies in `.venv`. `make deps` installs all of them: the ANTLR runtime of the `.g4` tools (the dependency group `g4`) and the development tools (clang-format, ruff, and ty).
- With CMake, uv puts the dependencies in the `venv` folder of the build folder.
- A JSON grammar build needs only the standard library. With uv, it installs only the package, so it needs no network access.
- Without uv, a JSON grammar build runs the package with `python3` and `PYTHONPATH=tools`. To use `python3` when uv is installed, add `UV=` to the make command, or `-DUV=` to the cmake command.

The mutator uses the latest custom mutator API of AFL++.
So use the latest `dev` or `stable` branch of [AFL++](https://github.com/AFLplusplus/AFLplusplus/tree/dev):

```bash
git clone https://github.com/AFLplusplus/AFLplusplus.git
cd AFLplusplus
make distrib
sudo make install
```

## Get the Source Code

Clone the Grammar Mutator repository from GitHub:

```bash
git clone https://github.com/AFLplusplus/Grammar-Mutator
```

## Compile

The build works with GNU make and with CMake. Both have these options:

```
ENABLE_TESTING - compiles test cases
ENABLE_DEBUG - compiles with '-g' option for debug purposes
FIXED_FUZZ_COUNT - exports afl_custom_fuzz_count, so that each pick has a fixed
                   number of fuzz steps and not the energy of AFL++. Run
                   `make clean` before you change it on a make build.
GRAMMAR_FILE - the path to the input grammar file (required)
GRAMMAR_FILENAME - name that will be used in the naming of the generated grammar
                   files, e.g. "ruby" => ./grammar_generator-ruby
ANTLR_JAR_LOCATION - the path to ANTLR4 jar file
UV - the uv program (default: uv from PATH). With UV= (make) or -DUV=
     (CMake), a JSON grammar build runs the Python tools with python3.
```

A `.g4` grammar has two more options, `GRAMMAR_START` and `G4_SUPPORT_DIR`, and its own name rule (see [customizing-grammars.md](customizing-grammars.md)).

The shared library and the grammar generator get the name of the grammar file, so you can build the mutators of more grammars.
For a JSON grammar, the name is the file name, cut at the first underscore, dash, or dot.
For example, `ruby.json` gives `ruby`, so the build makes `grammar_generator-ruby` and `libgrammarmutator-ruby.so`.
To set another name, add `GRAMMAR_FILENAME=yourname` to the make command.
The build writes `libgrammarmutator-$GRAMMAR.so` and `grammar_generator-$GRAMMAR` to the `src` folder.
A `.g4` build also writes `grammar_parser-$GRAMMAR`.

### Makefile

```bash
make ENABLE_TESTING=1 \
     ANTLR_JAR_LOCATION=/usr/local/lib/antlr-4.13.2-complete.jar \
     GRAMMAR_FILE=grammars/ruby.json \
     GRAMMAR_FILENAME=ruby
# Generated targets: libgrammarmutator-ruby.so, grammar_generator-ruby
make test
make test_memcheck  # if with Valgrind installed
```

### CMake

CMake builds only in a separate build folder. A build in the source folder stops on purpose.

```bash
mkdir build
cd build
cmake -DENABLE_TESTING=ON \
      -DANTLR_JAR_LOCATION=/usr/local/lib/antlr-4.13.2-complete.jar \
      -DGRAMMAR_FILE=$(realpath ../grammars/ruby.json) \
      -DGRAMMAR_FILENAME=ruby ../
# Generated targets: libgrammarmutator-ruby.so, grammar_generator-ruby
make test
make test_memcheck  # if with Valgrind installed
```

### Unit Tests with Other Grammars

The unit tests pass with each sample JSON grammar in `grammars/`.
A test reads the rules of the grammar of the build (`tests/grammar_helpers.h`).
If the grammar does not have a property that the test needs, the test skips and gives the reason.
For example, `test.json` has no recursive rule, so a test of the recursive trimming skips.
The CI job `grammar-tests` runs `make test` with each other sample grammar; `make-build` and `cmake-build` use `ruby.json`.
