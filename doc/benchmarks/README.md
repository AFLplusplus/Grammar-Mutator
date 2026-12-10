# Benchmark results

This folder holds recorded results of the benchmark program. A result is a
comparison point for a later performance change.

Each result has its own folder. The folder name is the date of the run, as
`YYYY-MM-DD`. A second result on the same day adds `-2`, a third adds `-3`,
and so on. Do not make a folder for each release. Record a result when you
need a comparison point.

## What a result folder holds

- `README.md` with these items:
  - what the result measured: the commit, and the release whose library code
    it has;
  - the build commands and the build type;
  - the seeds: the source, the version, the count, and the command that made
    them;
  - the exact benchmark commands;
  - a generated part between two marker lines: the platform, the wall time of
    each command, and the tables of the main numbers. The module
    `grammar_mutator.benchmark.report` writes it from the `.txt` files.
- The raw output of each command, in one `.txt` file for each command.
- `platform.txt`: the output of `src/benchmark/platform.sh`.

## How to record a result

The program `benchmark-<name>` is in `src/benchmark/` after a make build, and
in `<build>/src/benchmark/` after a CMake build.

1. Build with optimization. Use make, or CMake with the default
   `RelWithDebInfo` build type. See
   [building-grammar-mutator.md](../building-grammar-mutator.md).
2. Make the seeds. For the JavaScript `.g4` grammar, download the JerryScript
   test files:

   ```bash
   src/benchmark/get-jerryscript-seeds.sh jerry-seeds
   ```

   For any grammar, use the generator:

   ```bash
   grammar_generator-<name> 100 1000 jerry-seeds trees 1
   ```

   Both commands make the folder `jerry-seeds`. The benchmark commands below
   use this folder. Use your own folder name if you prefer, and use it in
   every command.

3. Save the platform facts:

   ```bash
   src/benchmark/platform.sh > platform.txt
   ```

4. Run the benchmark commands. Save the output of each command in its own
   file. Name each file `<name>-run.txt` or `<name>-digest.txt`, so a result
   with two grammars keeps both:

   ```bash
   benchmark-<name> run -e 5 -n 5000 -t 2000 jerry-seeds > <name>-run.txt
   benchmark-<name> digest -n 200 -t 20 jerry-seeds > <name>-digest.txt
   ```

   The mutator drops a known output and an output above the size limit, as
   in AFL++ (`OUTPUT_HASHES`). The `run` mode counts these calls in
   `skip_pct`. Its `dup_pct` and `same_pct` count only the other outputs.
   Each call picks its stage, so the `steps` of a stage record are the calls
   that used the stage. The `run` and `digest` modes make the old number of
   calls for each entry: the rules steps of one pick plus `-n` for each of
   the other three stages (the random recursive stage only for a tree with a
   recursion).

   The `cache` mode measures the ANTLR parse cache. It parses the seeds, and
   then it parses random mutants of them. At each interval it prints the
   number of cached prediction states, the heap in use, and the time of a
   parse. It clears the cache as the mutator does (`PARSE_CACHE_STATES`; `0`
   for no limit). Name its files `<name>-cache.txt`:

   ```bash
   benchmark-<name> cache -m 100000 jerry-seeds > <name>-cache.txt
   ```

   The script reads the grammar and the mode from the first line of each
   file, not from the file name.

5. Make the result folder `doc/benchmarks/<date>/`. Put the `.txt` files in
   it. Write the hand-written parts of `README.md`, and end them with these
   two marker lines:

   ```
   <!-- report.py: start of the generated part -->
   <!-- report.py: end of the generated part -->
   ```

6. Write the generated part between the markers:

   ```bash
   uv run python -m grammar_mutator.benchmark.report doc/benchmarks/<date>
   ```

   The module replaces only the text between the markers. If `README.md` does
   not exist, the module writes one with the headings and the markers. Add `--check` to
   see if the file is up to date. `make test-python` checks every committed
   result with the markers. Do not edit the generated part by hand.
7. Add a line for the folder to the list below.

## The outputs mode

The `outputs` mode does not measure time. It writes each output of the
mutator to a file, so that a target can run it:

```bash
benchmark-<name> outputs -s 1 -n 25 -t 25 SEED_DIR OUT_DIR
```

For each seed with a tree, the mode writes the seed and its outputs in the
folders `seed`, `rules`, `random`, `recursive`, `splice`, and `trim` of
OUT_DIR. With `TOKEN_MUTATION_STEPS` and a grammar with token keys (a `.g4`
build), the token stage also has a folder `token`, and the `outputs` record
has a `token` count. The `run` mode then also prints a `token` stage record.
Each trim step fails, so each trim output is the seed with one change.
`OUT_DIR/outputs.tsv` has one line for each file: the stage, the path, the
seed name, and the size in bytes. OUT_DIR must be missing or empty. The same
options give the same files. The validity check uses this mode (see
[../validity/README.md](../validity/README.md)).

## Results

- [2026-11-27](2026-11-27/README.md): the library of release 1.2.0, with the
  JavaScript `.g4` grammar and `ruby.json`, on an Apple M4 with macOS 26.6.2.
- [2026-11-27-2](2026-11-27-2/README.md): the growth of the ANTLR parse cache
  (`cache` mode), with the same seeds and machine as the first result.
