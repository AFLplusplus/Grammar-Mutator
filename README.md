# Grammar Mutator - AFL++

[![Grammar Mutator CI](https://github.com/AFLplusplus/Grammar-Mutator/actions/workflows/main.yml/badge.svg)](https://github.com/AFLplusplus/Grammar-Mutator/actions/workflows/main.yml)
[![Release](https://img.shields.io/github/v/release/AFLplusplus/Grammar-Mutator)](https://github.com/AFLplusplus/Grammar-Mutator/releases)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

A grammar-based custom mutator for AFL++ to handle highly-structured inputs.

- Developer: [Shengtuo Hu (h1994st)](https://github.com/h1994st)
- Mentors: [Marc Heuse](https://github.com/vanhauser-thc), [Andrea Fioraldi](https://github.com/andreafioraldi)

## Contents

- [Overview](#overview)
- [Results](#results)
- [Quick Start](#quick-start)
- [Prerequisites](#prerequisites)
- [Building the Grammar Mutator](#building-the-grammar-mutator)
- [Seeds](#seeds)
- [Fuzzing](#fuzzing)
- [Configuration](#configuration)
- [Documentation](#documentation)
- [Contact and Contributions](#contact-and-contributions)

## Overview

The grammar mutator lets AFL++ fuzz targets that read highly-structured inputs, such as JSON or Ruby.
It does not mutate a byte buffer.
It parses each test case into a tree, changes the tree, and writes the tree back as bytes.
It uses ideas from the [F1 fuzzer](https://github.com/vrthra/F1) for test case generation and from [Nautilus](https://github.com/nautilus-fuzz/nautilus) for the mutations.

This repository includes:

- Grammars in a JSON format or in the ANTLR 4 format (`.g4`), for example from [grammars-v4](https://github.com/antlr/grammars-v4)
- Tree-based mutation and trimming (see [mutations.md](doc/mutations.md))
- An ANTLR 4 shim that parses test cases while AFL++ runs
- Tools that generate seeds (`grammar_generator`) and parse existing seeds (`grammar_parser`, for `.g4` grammars)
- Sample grammars and a script that converts Nautilus Python grammars

The [Nautilus paper](https://www.syssec.ruhr-uni-bochum.de/media/emma/veroeffentlichungen/2018/12/17/NDSS19-Nautilus.pdf) explains tree-based mutation and trimming.
A [fuzzing writeup on Apache](https://securitylab.github.com/research/fuzzing-apache-1) uses the AFL++ Grammar Mutator.

## Results

In a comparison of 1-hour runs, Grammar-Mutator covers more reachable code than Fuzzilli, Nautilus, and AFL++ with a dictionary.
Each of its runs is above each run of the other tools, on three script engines:

| Target | Grammar-Mutator (median share of the reachable code) | Lead over the best other tool |
|---|---:|---|
| JerryScript 3.0.0 | 87.8% | +6.2 points over Fuzzilli with seeds |
| mruby 4.0.0 | 69.3% | +19.0 points over AFL++ with a dictionary |
| QuickJS | 70.0% | +3.4 points over Fuzzilli with seeds |

![Share of the reachable code that each tool covers in 1 hour](doc/images/efficacy-results-comparison.svg)

Three changes of release 1.7.0 give the largest gains.
They are custom-only mode, donor calls of the builtin functions, and about 10 times as many JerryScript executions per second.

This is a comparison of 1-hour runs, not a comprehensive evaluation.
Each tool had 3 runs of 1 hour, with the same 100 seeds, on one machine.
QuickJS is a held-out target: no setting was tuned on it.
[efficacy-results.md](doc/efficacy-results.md) gives the setup, the gain of each change, and the commands.

## Quick Start

```bash
make antlr-jar                         # download the ANTLR 4.13.2 jar
make GRAMMAR_FILE=grammars/ruby.json   # build the mutator for a grammar
./grammar_generator-ruby 100 1000 ./seeds ./trees
mkdir -p out/default && cp -r trees out/default

export AFL_CUSTOM_MUTATOR_LIBRARY=./libgrammarmutator-ruby.so
export AFL_CUSTOM_MUTATOR_ONLY=1
afl-fuzz -i seeds -o out -- /path/to/target @@
```

The sections below explain each step.

## Prerequisites

Install these packages:

```bash
sudo apt install valgrind default-jre python3
```

The build needs the ANTLR 4.13.2 jar (Java 11 or later).
In the Grammar-Mutator folder, `make antlr-jar` downloads it.
You can also download it yourself:

```bash
wget https://www.antlr.org/download/antlr-4.13.2-complete.jar
sudo cp -f antlr-4.13.2-complete.jar /usr/local/lib
```

The build looks for the jar in the Grammar-Mutator folder and in `/usr/local/lib`.
If the jar is in another place, add `ANTLR_JAR_LOCATION=...` to the make command.

A `.g4` grammar needs [uv](https://docs.astral.sh/uv/) for the Python tools.
Install it as its documentation tells you, for example:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

A JSON grammar does not need uv.
Without uv, the build runs the Python tools with `python3`.
To use `python3` when uv is installed, add `UV=` to the make command (`-DUV=` for CMake).

The grammar mutator uses the latest custom mutator APIs of AFL++.
Use the latest `stable` or `dev` branch of [AFL++](https://github.com/AFLplusplus/AFLplusplus):

```bash
git clone https://github.com/AFLplusplus/AFLplusplus.git
cd AFLplusplus
make distrib
sudo make install
```

## Building the Grammar Mutator

Set the grammar with `GRAMMAR_FILE`.
It can be one of two kinds:

- **A JSON grammar file.** The `grammars` folder has several, such as `json.json`, `ruby.json`, and `http.json`.
- **An ANTLR 4 grammar (`.g4` files).** A grammar from [grammars-v4](https://github.com/antlr/grammars-v4) works directly. Give all its `.g4` files, for example the lexer and the parser grammar. `grammars/g4` has samples for JSON, JavaScript, and Ruby.

```bash
# A JSON grammar
make GRAMMAR_FILE=grammars/ruby.json

# An ANTLR 4 grammar (needs uv): one combined grammar ...
make GRAMMAR_FILE=grammars/g4/JSON.g4

# ... or a lexer grammar and a parser grammar. This grammar has action code,
# so it also needs its C++ base classes (G4_SUPPORT_DIR).
make GRAMMAR_FILE="grammars/g4/javascript/JavaScriptLexer.g4 grammars/g4/javascript/JavaScriptParser.g4" \
     G4_SUPPORT_DIR=grammars/g4/javascript/Cpp

# The Ruby grammar has no action code. Upstream gives no license for its
# files, so fetch them first (grammars/g4/ruby/README.md).
uv run python -m grammar_mutator.grammar.fetch_g4 ruby
make GRAMMAR_FILE="grammars/g4/ruby/RubyLexer.g4 grammars/g4/ruby/RubyParser.g4"
```

To check a JSON grammar before a build, run `uv run python -m grammar_mutator.grammar.check grammars/ruby.json` (see [Check a JSON Grammar](doc/customizing-grammars.md#check-a-json-grammar)).
[customizing-grammars.md](doc/customizing-grammars.md) explains both kinds of grammar and the [limits of `.g4` grammars](doc/customizing-grammars.md#antlr-4-grammars-g4).
Pull requests with new grammars are welcome! :-)

### Output Files

The build writes these files to the `src` folder, with symbolic links in the repository root:

- `libgrammarmutator-<name>.so`: the custom mutator library for AFL++
- `grammar_generator-<name>`: makes seeds and their trees (see [Generating Seeds](#generating-seeds))
- `grammar_parser-<name>`: parses existing seeds into trees, for a `.g4` grammar only (see [Using Existing Seeds](#using-existing-seeds))

The name comes from the grammar file, so you can build the mutator for more than one grammar:

- A JSON grammar: the file name, cut at the first underscore, dash, or dot. So `ruby.json` gives `ruby`.
- A `.g4` grammar: the last file name without `Lexer` or `Parser`. So the JavaScript example gives `javascript`.
- Your own name: add `GRAMMAR_FILENAME=yourname` to the make command.

[building-grammar-mutator.md](doc/building-grammar-mutator.md) gives the full build steps, to fork the project, fix bugs, or contribute.

## Seeds

Generate seeds from the grammar, or use existing seeds.
In both cases, give the mutator the trees of the seeds, so that it does not parse them again.

### Generating Seeds

`grammar_generator-<name>` makes seeds and their tree files from the grammar of the build.
A larger maximum tree size usually gives more complex seeds.
The generator writes no empty seed and no seed twice.
If 100 tries in a row give no new seed, it stops with fewer than `<max_num>` seeds.

```bash
# Usage:
# ./grammar_generator-<name> <max_num> <max_size> <seed_output_dir> <tree_output_dir> [<random seed>]
./grammar_generator-ruby 100 1000 ./seeds ./trees
```

Then [copy the trees](#copying-the-trees).

### Using Existing Seeds

Your own seeds do not have to match the grammar.
The mutator parses each seed when AFL++ loads it.
If the grammar does not cover a seed:

- **A JSON grammar:** the lexer drops the text that no token matches. So with the small grammar `grammars/ruby.json`, a real Ruby file loses most of its text (see [ruby-seeds.md](doc/ruby-seeds.md#validity-of-the-outputs)). For real Ruby files, use the Ruby `.g4` grammar in `grammars/g4/ruby`.
- **A `.g4` grammar:** a seed with a syntax error gets no tree, and the grammar mutator does not change it. The other AFL++ stages change it, unless `AFL_CUSTOM_MUTATOR_ONLY` is set. With `AFL_CUSTOM_MUTATOR_ONLY=1`, AFL++ does not fuzz this seed at all.

Two documents give seed recipes: [ruby-seeds.md](doc/ruby-seeds.md) (the tests and benchmarks of mruby) and [javascript-seeds.md](doc/javascript-seeds.md) (the test suites of JavaScript engines).

With a `.g4` grammar, parse the seeds before you fuzz, so that `afl-fuzz` starts faster:

```bash
./grammar_parser-javascript ./seeds ./trees
```

Then [copy the trees](#copying-the-trees).
[Parse Existing Test Cases](doc/customizing-grammars.md#parse-existing-test-cases) gives the skip reasons, the parse time limit, and `G4_SUPPORT_DIR`.

### Copying the Trees

Copy the `trees` folder, with this exact name, into the output folder of `afl-fuzz` (for example `-o out` with the default fuzzer name `default`):

```bash
mkdir -p out/default
cp -r trees out/default
```

With more than one fuzzer instance (`-M`/`-S` sync mode), do this for each instance, for example `fuzzer1` to `fuzzer8`:

```bash
for i in 1 2 3 4 5 6 7 8; do
  mkdir -p out/fuzzer$i
  cp -r trees out/fuzzer$i/
done
```

The mutator and the tools also read the tree files of older versions (see [Tree Files](doc/flat-tree.md#tree-files)).

## Fuzzing

### Instrumenting the Target

[sample-fuzzing-targets.md](doc/sample-fuzzing-targets.md) shows how to build the sample fuzzing targets.

### Running the Fuzzer

This example uses the Ruby grammar (`grammars/ruby.json`) and the `mruby` target:

```bash
export AFL_CUSTOM_MUTATOR_LIBRARY=./libgrammarmutator-ruby.so
export AFL_CUSTOM_MUTATOR_ONLY=1
afl-fuzz -i seeds -o out -- /path/to/target @@
```

The start is slow with large seeds, and with seeds that have no tree.
A large `<max_size>` for `grammar_generator-<name>` gives large seeds.
The mutator parses each seed that has no tree, so [copy the trees](#copying-the-trees) of the seeds.

AFL++ adds the stage to the name of each case that a stage of the mutator finds, in `queue/`, `crashes/`, and `hangs/`.
The labels are `op:gm-rules`, `op:gm-random`, `op:gm-recursive`, `op:gm-splice`, and `op:gm-token`.
[mutations.md](doc/mutations.md) explains these stages.

### Statistics

To see what the mutator does during a run, set `GRAMMAR_MUTATOR_STATS_SECONDS`:

```bash
export GRAMMAR_MUTATOR_STATS_SECONDS=60
```

Each AFL++ instance then writes a line every 60 seconds to `grammar_mutator_stats` in its output folder (for example `out/default/`).
[statistics-file.md](doc/statistics-file.md) gives the meaning of each value.

### Harness Results

A harness can report how each run of the target ended: with no error, with a syntax error, or with another error.
The statistics file then counts these results (see [harness-status.md](doc/harness-status.md)).
Without such a harness, the mutator works the same way.

## Configuration

All settings of the mutator are optional environment variables.
[doc/settings.md](doc/settings.md) gives each setting with its default and its effect.
For example:

```bash
export RANDOM_MUTATION_STEPS=2000
export SPLICING_MUTATION_STEPS=500
export RULES_MUTATION_STEPS=10000
export TRIMMING_STEPS=10000
export AFL_CUSTOM_MUTATOR_LIBRARY=./libgrammarmutator-ruby.so
export AFL_CUSTOM_MUTATOR_ONLY=1
afl-fuzz -i seeds -o out -- /path/to/target @@
```

## Documentation

[doc/README.md](doc/README.md) lists all documents: the guides, the design of the mutator, and the results.

## Contact and Contributions

We welcome questions and contributions! Feel free to open an issue or submit a pull request.
Read [CONTRIBUTING.md](CONTRIBUTING.md) before you open a pull request.
Send all pull requests to `stable`, the only long-lived branch.
See [CHANGELOG.md](CHANGELOG.md) and the [GitHub releases](https://github.com/AFLplusplus/Grammar-Mutator/releases) for the changes in each version.
