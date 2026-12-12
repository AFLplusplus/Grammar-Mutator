# Benchmark results

This folder holds recorded results of the benchmark program. A result is a
comparison point for a later performance change. Record a result when you
need a comparison point, not for each release.

Each result has its own folder, named by the date of the run as
`YYYY-MM-DD`. A second result on the same day adds `-2`, a third adds `-3`,
and so on.

## What a result folder holds

- `README.md`: a hand-written part and a generated part. The hand-written
  part gives these items:
  - the commit, and the release of its library code;
  - the build commands and the build type;
  - the seeds: the source, the version, the count, and the command;
  - the exact benchmark commands.

  The generated part gives the platform, the wall time of each command, and
  the tables of the main numbers.
- The raw output of each command, in one `.txt` file for each command.
- `platform.txt`: the output of `src/benchmark/platform.sh`.

## How to record a result

The program `benchmark-<name>` is in `src/benchmark/` after a make build, and
in `<build>/src/benchmark/` after a CMake build.

1. Build with optimization. Use make, or CMake with the default
   `RelWithDebInfo` build type. See
   [building-grammar-mutator.md](../building-grammar-mutator.md).
2. Make the seeds in the folder `jerry-seeds`, which the commands below use.
   For the JavaScript `.g4` grammar, download the JerryScript test files:

   ```bash
   src/benchmark/get-jerryscript-seeds.sh jerry-seeds
   ```

   Or, for any grammar, use the generator:

   ```bash
   grammar_generator-<name> 100 1000 jerry-seeds trees 1
   ```

3. Save the platform facts:

   ```bash
   src/benchmark/platform.sh > platform.txt
   ```

4. Run the benchmark commands, and save the output of each command in its
   own file. A file name with the grammar name keeps the files of two
   grammars apart:

   ```bash
   benchmark-<name> run -e 5 -n 5000 -t 2000 jerry-seeds > <name>-run.txt
   benchmark-<name> digest -n 200 -t 20 jerry-seeds > <name>-digest.txt
   benchmark-<name> cache -m 100000 jerry-seeds > <name>-cache.txt
   ```

   The report reads the grammar and the mode from the first line of each
   file, not from the file name.

5. Make the result folder `doc/benchmarks/<date>/`, and put the `.txt` files
   in it. Write the hand-written part of `README.md`, and end it with these
   two marker lines:

   ```
   <!-- report.py: start of the generated part -->
   <!-- report.py: end of the generated part -->
   ```

6. Write the generated part between the markers:

   ```bash
   uv run python -m grammar_mutator.benchmark.report doc/benchmarks/<date>
   ```

   The module replaces only the text between the markers. With no
   `README.md`, it writes one with the headings and the markers. With
   `--check`, it only checks that the file is up to date, as
   `make test-python` does for each committed result. Do not edit the
   generated part by hand.
7. Add a line for the folder to the list below.

## The modes

- `run` times the fuzz calls of each stage: for each entry, the rules steps
  of one pick and `-n` calls of each other stage. The `steps` of a stage
  record are the calls that used the stage. `skip_pct` is the share of the
  calls that the mutator dropped: a known output (the duplicate check of
  `OUTPUT_HASHES`) or one above the size limit. `dup_pct` and `same_pct`
  count only the other outputs.
- `digest` makes the same calls and the trim steps, and prints one hash of
  all outputs. A change that keeps the outputs keeps the hash.
- `cache` parses the seeds and random mutants of them, and prints the
  cached prediction states, the heap, and the parse time at each interval.
  It clears the cache as the mutator does (`PARSE_CACHE_STATES`).
- `outputs` writes each output to a file, so that a target can run it. The
  validity check uses it (see [../validity/README.md](../validity/README.md)):

  ```bash
  benchmark-<name> outputs -s 1 -n 25 -t 25 SEED_DIR OUT_DIR
  ```

  OUT_DIR must be missing or empty. The mode writes each seed with a tree
  and its outputs to the folders `seed`, `rules`, `random`, `recursive`,
  `splice`, and `trim`. `OUT_DIR/outputs.tsv` has one line for each file:
  the stage, the path, the seed name, and the size in bytes. The same
  options give the same files.

With `TOKEN_MUTATION_STEPS` and a grammar with token keys (a `.g4` build),
`run` also prints a `token` stage. `outputs` then also writes a `token`
folder, and its `outputs` record has a `token` count.

## Results

- [2026-11-27](2026-11-27/README.md): the library of release 1.2.0, with the
  JavaScript `.g4` grammar and `ruby.json`, on an Apple M4 with macOS 26.6.2.
- [2026-11-27-2](2026-11-27-2/README.md): the growth of the ANTLR parse cache
  (`cache` mode), with the same seeds and machine as the first result.
