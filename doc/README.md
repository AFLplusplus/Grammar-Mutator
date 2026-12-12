# Documents

The [README](../README.md) gives the user steps: build, seeds, and fuzzing.
This page lists the other documents.

## Guides

- [settings.md](settings.md): all settings of the mutator, with their defaults and effects
- [customizing-grammars.md](customizing-grammars.md): the JSON grammar format, ANTLR 4 grammars and their limits, and the parse time limit
- [building-grammar-mutator.md](building-grammar-mutator.md): the full build steps, to fork the project, fix bugs, or contribute
- [sample-fuzzing-targets.md](sample-fuzzing-targets.md): build the sample targets `json-parser` and `mruby`
- [javascript-seeds.md](javascript-seeds.md): make JavaScript seeds from the test suites of JavaScript engines
- [ruby-seeds.md](ruby-seeds.md): make Ruby seeds from the tests and benchmarks of mruby
- [alternative-weights.md](alternative-weights.md): make some alternatives of a grammar rare with a weight file
- [donor-snippets.md](donor-snippets.md): make donor files for `DONOR_DIR`, one small call for each builtin function of a target
- [harness-status.md](harness-status.md): report the result of each run of the target to the mutator

## Design

- [flat-tree.md](flat-tree.md): the flat tree in memory and the tree files on disk
- [parsing.md](parsing.md): where a queue entry gets its tree, the parse time limit, and the parse cache
- [mutations.md](mutations.md): the fuzz steps, the edits, the mutations and the token stage, the dropped outputs, and trimming
- [chunk-store.md](chunk-store.md): the store of subtrees for the splicing mutation, and the donor files
- [statistics-file.md](statistics-file.md): the values of the statistics file

## Results

- [benchmarks/README.md](benchmarks/README.md): the benchmark program and how to record a result
- [campaigns/README.md](campaigns/README.md): the smoke campaign: how to run it, its seeds, and the comparison of the tools
- [baselines.md](baselines.md): the other fuzzers of the campaign and the rules of a fair comparison
- [coverage.md](coverage.md): the source coverage builds of the campaign targets, the coverage replay of a corpus, and the reports
- [validity/README.md](validity/README.md): the validity check of the outputs of each mutation stage
- [flat-tree-performance.md](flat-tree-performance.md): the speed and the memory of the flat tree, compared with release 1.4.0
- [chunk-store-performance.md](chunk-store-performance.md): the speed and the memory of the flat chunk store, compared with release 1.5.0

The dated folders hold the recorded results:

- Benchmarks: [2026-11-27](benchmarks/2026-11-27/README.md), [2026-11-27-2](benchmarks/2026-11-27-2/README.md)
- Campaigns: [2026-11-29](campaigns/2026-11-29/README.md), [2026-11-29-2](campaigns/2026-11-29-2/README.md), [2026-11-29-3](campaigns/2026-11-29-3/README.md), [2026-12-01](campaigns/2026-12-01/README.md), [2026-12-01-2](campaigns/2026-12-01-2/README.md), [2026-12-02](campaigns/2026-12-02/README.md), [2026-12-02-2](campaigns/2026-12-02-2/README.md), [2026-12-02-3](campaigns/2026-12-02-3/README.md), [2026-12-02-4](campaigns/2026-12-02-4/README.md)
- Validity: [2026-12-02](validity/2026-12-02/README.md)

[TODO.md](TODO.md) lists ideas for future work.
