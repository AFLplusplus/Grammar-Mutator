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

- `run` measures the time of the fuzz calls of each stage. For each entry,
  it makes the rules steps of one pick and `-n` calls for each other stage.
  The random recursive stage runs only for a tree with a recursion. Each
  call picks its stage, so the `steps` of a stage record are the calls that
  used the stage. The mutator drops a known output and an output above the
  size limit, as in AFL++ (`OUTPUT_HASHES`). `skip_pct` counts these calls.
  `dup_pct` and `same_pct` count only the other outputs.
- `digest` makes the same calls, a new entry from the last output of each
  seed, and the trim steps. It prints one hash of all outputs, so a change
  that keeps the outputs keeps the hash.
- `cache` measures the ANTLR parse cache. It parses the seeds, and then
  random mutants of them. At each interval, it prints the number of cached
  prediction states, the heap in use, and the time of a parse. It clears
  the cache as the mutator does (`PARSE_CACHE_STATES`; `0` for no limit).
- `outputs` does not measure time. It writes each output of the mutator to
  a file, so that a target can run it. The validity check uses this mode
  (see [../validity/README.md](../validity/README.md)):

  ```bash
  benchmark-<name> outputs -s 1 -n 25 -t 25 SEED_DIR OUT_DIR
  ```

  The mode writes each seed with a tree and its outputs to OUT_DIR, in the
  folders `seed`, `rules`, `random`, `recursive`, `splice`, and `trim`.
  Each trim step fails, so each trim output is the seed with
  one change. `OUT_DIR/outputs.tsv` has one line for each file: the stage,
  the path, the seed name, and the size in bytes. OUT_DIR must be missing
  or empty. The same options give the same files.

With `TOKEN_MUTATION_STEPS` and a grammar with token keys (a `.g4` build),
the `run` mode also prints a `token` stage record. The `outputs` mode then
writes a folder `token`, and its `outputs` record has a `token` count.

## Results

- [2026-11-27](2026-11-27/README.md): the library of release 1.2.0, with the
  JavaScript `.g4` grammar and `ruby.json`, on an Apple M4 with macOS 26.6.2.
- [2026-11-27-2](2026-11-27-2/README.md): the growth of the ANTLR parse cache
  (`cache` mode), with the same seeds and machine as the first result.
