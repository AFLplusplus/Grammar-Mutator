# Grammar Mutator - AFL++

[![Grammar Mutator CI](https://github.com/AFLplusplus/Grammar-Mutator/actions/workflows/main.yml/badge.svg)](https://github.com/AFLplusplus/Grammar-Mutator/actions/workflows/main.yml)

A grammar-based custom mutator for AFL++ to handle highly-structured inputs.

- Developer: [Shengtuo Hu (h1994st)](https://github.com/h1994st)
- Mentors: [Marc Heuse](https://github.com/vanhauser-thc), [Andrea Fioraldi](https://github.com/andreafioraldi)

## Contents

- [Overview](#overview)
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
- Tree-based mutation: rules mutation, random mutation, random recursive mutation, splicing mutation
- Tree-based trimming: subtree trimming, recursive trimming
- An ANTLR 4 shim that parses test cases while AFL++ runs
- Tools that generate seeds (`grammar_generator`) and parse existing seeds (`grammar_parser`, for `.g4` grammars)
- Sample grammars and a script that converts Nautilus Python grammars
- Unit tests

For more details about tree-based mutation, trimming, and grammar-based fuzzing, refer to the [Nautilus paper](https://www.syssec.ruhr-uni-bochum.de/media/emma/veroeffentlichungen/2018/12/17/NDSS19-Nautilus.pdf).
A fuzzing writeup on Apache that uses the AFL++ Grammar Mutator is at
[https://securitylab.github.com/research/fuzzing-apache-1](https://securitylab.github.com/research/fuzzing-apache-1).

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

The Python tools are one package in `tools/grammar_mutator`.
[uv](https://docs.astral.sh/uv/) installs their dependencies into `.venv`, with the versions in `uv.lock`.
A `.g4` grammar needs uv. Install it as its documentation tells you, for example:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

A JSON grammar does not need uv.
With uv, a JSON grammar build installs only the package, so it needs no network access.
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
The grammar can be one of two kinds:

- **A JSON grammar file.** There are several in the `grammars` folder, such as `json.json`, `ruby.json`, and `http.json`.
- **An ANTLR 4 grammar (`.g4` files).** You can use a grammar from [grammars-v4](https://github.com/antlr/grammars-v4) directly. Give all its `.g4` files, for example the lexer grammar and the parser grammar. Samples are in `grammars/g4`: JSON, JavaScript, and Ruby.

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

To check a JSON grammar for problems before a build, run `uv run python -m grammar_mutator.grammar.check grammars/ruby.json` (see [Check a JSON Grammar](doc/customizing-grammars.md#check-a-json-grammar)).

Refer to [customizing-grammars.md](doc/customizing-grammars.md) for both kinds of grammar.
Its [ANTLR 4 section](doc/customizing-grammars.md#antlr-4-grammars-g4) gives the limits of `.g4` grammars.
Pull requests with new grammars are welcome! :-)

### Output Files

The build creates these files in the `src` folder, with symbolic links to them in the repository root:

- `libgrammarmutator-<name>.so`: the custom mutator library for AFL++
- `grammar_generator-<name>`: makes seeds and their trees (see [Generating Seeds](#generating-seeds))
- `grammar_parser-<name>`: parses existing seeds into trees, for a `.g4` grammar only (see [Using Existing Seeds](#using-existing-seeds))

The name comes from the grammar file, so you can build the mutator for more than one grammar:

- For a JSON grammar, the build cuts the file name at the first underscore, dash, or dot. So `ruby.json` gives `ruby`.
- For a `.g4` grammar, the name is the last file name without `Lexer` or `Parser`. So the JavaScript example above gives `javascript`.
- To set your own name, add `GRAMMAR_FILENAME=yourname` to the make command.

To fork the project, fix bugs, or contribute, refer to [building-grammar-mutator.md](doc/building-grammar-mutator.md) for the full build instructions.

## Seeds

Before you fuzz the target, prepare the seeds.
You can generate seeds from the grammar, or use existing seeds.
In both cases, you can give the mutator the trees of the seeds, so that it does not parse them again.

### Generating Seeds

`grammar_generator-<name>` makes seeds and their tree files from the grammar of the build.
You can set the number of seeds and the maximum tree size.
A larger tree usually gives a more complex seed.
The generator does not write empty seeds or the same seed twice.
If 100 tries in a row give no new seed, it stops early and writes fewer than `<max_num>` seeds.

```bash
# Usage:
# ./grammar_generator-<name> <max_num> <max_size> <seed_output_dir> <tree_output_dir> [<random seed>]
./grammar_generator-ruby 100 1000 ./seeds ./trees
```

Then [copy the trees](#copying-the-trees).

### Using Existing Seeds

You can give your own seeds to the fuzzer.
They do not have to match the grammar.
The mutator parses each seed when AFL++ loads it.
What happens with a seed that the grammar does not cover depends on the kind of grammar:

- **A JSON grammar:** the parser keeps a bad part as a terminal node in the tree. But the lexer drops the text that no token of the grammar matches. For example, `grammars/ruby.json` is a small Ruby grammar, so the tree of a real Ruby file loses most of its text (see [ruby-seeds.md](doc/ruby-seeds.md#validity-of-the-outputs)). For real Ruby files, use the Ruby `.g4` grammar in `grammars/g4/ruby`.
- **A `.g4` grammar:** a seed with a syntax error gets no tree, and the grammar mutator does not change it. The other AFL++ stages change it, unless `AFL_CUSTOM_MUTATOR_ONLY` is set. With `AFL_CUSTOM_MUTATOR_ONLY=1`, AFL++ does not fuzz this seed at all.

For Ruby, [ruby-seeds.md](doc/ruby-seeds.md) gives a recipe that makes seeds from the tests and benchmarks of mruby 4.0.0.

For JavaScript, [javascript-seeds.md](doc/javascript-seeds.md) gives a recipe that makes seeds from the test suites of JavaScript engines (test262, V8, and WebKit).

With a `.g4` grammar, you can parse the seeds before you fuzz.
This makes the start of `afl-fuzz` faster:

```bash
./grammar_parser-javascript ./seeds ./trees
```

Then [copy the trees](#copying-the-trees).
The [ANTLR 4 section](doc/customizing-grammars.md#parse-existing-test-cases) of customizing-grammars.md gives the skip reasons, the parse time limit, and `G4_SUPPORT_DIR`.

### Copying the Trees

Copy the `trees` folder, with this exact name, into the output folder of `afl-fuzz` (for example `-o out` with the default fuzzer name `default`):

```bash
mkdir -p out/default
cp -r trees out/default
```

If you use more than one fuzzer instance (`-M`/`-S` sync mode), do this for each instance.
For example, for the instances `fuzzer1` to `fuzzer8`:

```bash
for i in 1 2 3 4 5 6 7 8; do
  mkdir -p out/fuzzer$i
  cp -r trees out/fuzzer$i/
done
```

The tree files have a compact format with a version mark.
The mutator and the tools still read the tree files of older versions, so you do not have to make the trees again.
The mutator writes each new tree file in the compact format.
An older mutator cannot read these tree files. It parses the test case again.
[flat-tree.md](doc/flat-tree.md#tree-files) describes the formats.

## Fuzzing

### Instrumenting the Target

Refer to [sample-fuzzing-targets.md](doc/sample-fuzzing-targets.md) to build the sample fuzzing targets.

### Running the Fuzzer

This example uses the Ruby grammar (`grammars/ruby.json`) and the `mruby` target:

```bash
export AFL_CUSTOM_MUTATOR_LIBRARY=./libgrammarmutator-ruby.so
export AFL_CUSTOM_MUTATOR_ONLY=1
afl-fuzz -i seeds -o out -- /path/to/target @@
```

The fuzzer can be slow at the start, for two reasons:

- Large seeds take more time to load. A large `<max_size>` for `grammar_generator-<name>` gives large seeds.
- The mutator must parse each seed that has no tree. To skip this step, copy the trees of the seeds (see [Copying the Trees](#copying-the-trees)).

AFL++ adds the mutation stage to the name of each case that a mutation stage finds, in `queue/`, `crashes/`, and `hangs/`: `op:gm-rules`, `op:gm-random`, `op:gm-recursive`, or `op:gm-splice`.
[mutations.md](doc/mutations.md) explains these mutations.

### Statistics

To see what the mutator does during a run, set `GRAMMAR_MUTATOR_STATS_SECONDS`:

```bash
export GRAMMAR_MUTATOR_STATS_SECONDS=60
```

Each AFL++ instance then writes a line every 60 seconds to `grammar_mutator_stats` in its output folder (for example `out/default/`).
Each line holds the parse counts, the heap, the dropped outputs, the harness results, the size of the chunk store, and the stage weights.
It also holds the outputs and the harness results of each stage of the mutator.
[statistics-file.md](doc/statistics-file.md) gives the meaning of each value.

### Harness Results

A harness that you write for the target can report how each run ended: with no error, with a syntax error, or with another error.
The statistics file then counts these results for the outputs of the mutator.
[harness-status.md](doc/harness-status.md) shows how a harness reports the result.
Without such a harness, the mutator works the same way.

## Configuration

The mutator reads these environment variables.
All of them are optional.

| Variable | Default | Effect | Details |
|---|---|---|---|
| `RANDOM_MUTATION_STEPS` | 1000 | The weight of the random mutation. `0` turns it off. | [Fuzz Steps](doc/mutations.md#fuzz-steps) |
| `RANDOM_RECURSIVE_MUTATION_STEPS` | 1000 | The weight of the random recursive mutation. `0` turns it off. | [Fuzz Steps](doc/mutations.md#fuzz-steps) |
| `SPLICING_MUTATION_STEPS` | 1000 | The weight of the splicing mutation. `0` turns it off. | [Fuzz Steps](doc/mutations.md#fuzz-steps) |
| `STAGE_WEIGHTS` | `fixed` | `adaptive` changes the three weights above during the run, by the finds for each output and the valid outputs for each run of each mutation. | [Adaptive Weights](doc/mutations.md#adaptive-weights) |
| `RULES_MUTATION_STEPS` | 1000 | The largest number of rules mutations in one pick of an entry. `0` turns the rules mutation off. | [Rules Mutation](doc/mutations.md#rules-mutation) |
| `RULES_MUTATION_ONCE` | 1 | `1`: the rules mutation of an entry goes on in its next pick. `0`: it starts again at each pick. | [Rules Mutation](doc/mutations.md#rules-mutation) |
| `ALTERNATIVE_WEIGHTS` | no file | The path of a JSON file that gives weights to alternatives of the grammar. The generator picks rules by weight, and the rules mutation skips rules of weight 0. | [alternative-weights.md](doc/alternative-weights.md) |
| `FUZZ_STEPS_MAX` | 700 | The largest number of fuzz steps in one pick of an entry. `0` removes the limit. | [Fuzz Steps](doc/mutations.md#fuzz-steps) |
| `FUZZ_PICK_MS` | 0 (off) | The longest wall time of one pick of an entry, in ms (0 to 3600000). After this time, the rest of the pick gives no output. | [Fuzz Steps](doc/mutations.md#fuzz-steps) |
| `REGEN_SIZE_FACTOR` | 0 (off) | With a value F above 0, the limit of a new subtree is F × the bytes of the replaced node, from 32 to 1000. A forced rule can go above it. | [Sized Regeneration](doc/mutations.md#sized-regeneration) |
| `TRIMMING_STEPS` | 30 | The largest number of trimming steps for each queue entry. `0` turns trimming off. | [Trimming](doc/mutations.md#trimming) |
| `OUTPUT_HASHES` | 1048576 (8 MiB) | The number of output hashes that the duplicate check keeps. `0` turns the check off. | [Dropped Outputs](doc/mutations.md#dropped-outputs) |
| `SPLICE_RARE_DONORS` | 0 | `1` makes the splicing mutation and the children from the store (`POOL_FIRST_PERCENT`) prefer subtrees that the queue repeats less. | [Picking a Donor](doc/chunk-store.md#picking-a-donor) |
| `SPLICE_MAX_NODES` | 0 (no limit) | The largest subtree, in nodes, that the splicing mutation or `POOL_FIRST_PERCENT` inserts. | [Limits](doc/chunk-store.md#limits) |
| `POOL_FIRST_PERCENT` | 0 (off) | In this percent (0 to 100) of the nonterminal children that the generator adds below the root, it first tries a chunk of the store. Only the random and rules mutations use it. A try fails if no chunk of the type fits in the limit of the child. | [Children from the Chunk Store](doc/mutations.md#children-from-the-chunk-store) |
| `DONOR_DIR` | no folder | The path of a folder of donor files. At the start, the mutator adds the subtrees of each file to the chunk store. The files are not queue entries. A folder that does not exist stops AFL++. | [Donor Files](doc/chunk-store.md#donor-files) |
| `TOKEN_MUTATION_STEPS` | 0 (off) | The weight of the token mutation, which replaces the text of one token. Only a `.g4` grammar has tokens. It is a share of the steps that are not rules steps: 1000 with the defaults gives one quarter of them. | [Token Stage](doc/mutations.md#token-stage) |
| `TOKEN_DICT` | no file | The path of a JSON file with texts for the token types of a `.g4` grammar. The token mutation and the generator use them. A bad file stops the mutator at the start. `grammars/standard-texts` has a file of standard literal texts for JavaScript. | [Token Stage](doc/mutations.md#token-stage) |
| `TOKEN_DICT_PERCENT` | 50 | The share in percent (0 to 100) of the generated nodes of a token type that get a dictionary text. Only a type with dictionary texts counts. | [Token Stage](doc/mutations.md#token-stage) |
| `CHUNK_STORE_MAX_MB` | 1024 | The largest memory of the chunk store in MiB. `0` removes the limit. | [Limits](doc/chunk-store.md#limits) |
| `PARSE_TIME_BUDGET_MS` | 50 | The smallest time limit in ms for the parse of a test case. `0` removes the limit. | [Parse Time Limit](doc/parsing.md#parse-time-limit) |
| `PARSE_CACHE_STATES` | 25000 | The largest number of states in the parse cache. `0` removes the limit. | [Parse Cache](doc/parsing.md#parse-cache) |
| `GRAMMAR_MUTATOR_STATS_SECONDS` | no file | Write a line of statistics every this many seconds (1 to 86400) to `grammar_mutator_stats` in the AFL++ output folder of the instance. | [statistics-file.md](doc/statistics-file.md) |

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

### Guides

- [customizing-grammars.md](doc/customizing-grammars.md): the JSON grammar format, ANTLR 4 grammars and their limits, and the parse time limit
- [sample-fuzzing-targets.md](doc/sample-fuzzing-targets.md): build the sample targets `json-parser` and `mruby`
- [javascript-seeds.md](doc/javascript-seeds.md): make JavaScript seeds from the test suites of JavaScript engines
- [ruby-seeds.md](doc/ruby-seeds.md): make Ruby seeds from the tests and benchmarks of mruby
- [alternative-weights.md](doc/alternative-weights.md): make some alternatives of a grammar rare with a weight file
- [donor-snippets.md](doc/donor-snippets.md): make donor files for `DONOR_DIR`, one small call for each builtin function of a target, by reflection
- [harness-status.md](doc/harness-status.md): report the result of each run of the target to the mutator
- [coverage.md](doc/coverage.md): the source coverage builds of the campaign targets, the coverage replay of a corpus, and the coverage reports
- [building-grammar-mutator.md](doc/building-grammar-mutator.md): the full build instructions, to fork the project, fix bugs, or contribute

### How the Mutator Works

- [flat-tree.md](doc/flat-tree.md): the flat tree in memory and the tree files on disk
- [parsing.md](doc/parsing.md): where a queue entry gets its tree, the parse time limit, and the parse cache
- [mutations.md](doc/mutations.md): the fuzz steps, the edits that give the outputs, the four mutations, the dropped outputs, and trimming
- [chunk-store.md](doc/chunk-store.md): the store of subtrees for the splicing mutation, and its donor settings
- [statistics-file.md](doc/statistics-file.md): the values of the statistics file

### Results

- [flat-tree-performance.md](doc/flat-tree-performance.md): the speed and the memory of the flat tree, compared with release 1.4.0
- [chunk-store-performance.md](doc/chunk-store-performance.md): the speed and the memory of the flat chunk store, compared with release 1.5.0
- [benchmarks](doc/benchmarks/README.md), [campaigns](doc/campaigns/README.md), and [validity](doc/validity/README.md): the benchmark program, the smoke campaigns, and the validity check, with their recorded results

## Contact and Contributions

We welcome questions and contributions! Feel free to open an issue or submit a pull request.
Read [CONTRIBUTING.md](CONTRIBUTING.md) before you open a pull request.

### Branches and Releases

`stable` is the only long-lived branch.
Send all pull requests to `stable`.

The `dev` branch is abandoned.
It stays in the repository for history, but it does not get new changes.

[Release Please](https://github.com/googleapis/release-please) makes the releases from `stable`.
See [CHANGELOG.md](CHANGELOG.md) and the [GitHub releases](https://github.com/AFLplusplus/Grammar-Mutator/releases) for the changes in each version.
