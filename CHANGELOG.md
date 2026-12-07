# Changelog

## 1.6.0 (2026-12-07)

<!-- Release notes generated using configuration in .github/release.yml at stable -->

## What's Changed
* feat: read the run status of the target from its harness by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/111
* perf: keep the chunk store in flat arrays by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/112
* refactor: make an edit a list of replacements that do not overlap by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/113
* feat: add optional donor weights and a size limit for the splice by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/114
* perf: keep only chunk ids in the hash table of the chunk store by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/115
* docs: add the chunk store results and the design documents by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/116


**Full Changelog**: https://github.com/AFLplusplus/Grammar-Mutator/compare/v1.5.0...v1.6.0

## 1.5.0 (2026-12-06)

<!-- Release notes generated using configuration in .github/release.yml at stable -->

## What's Changed
* feat: write tree files in a compact format by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/102
* refactor: add a flat tree type by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/103
* perf: keep each tree in a flat array of nodes by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/104
* perf: keep the minimal trees of the generator as flat records by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/105
* perf: write each output from byte ranges of the current tree by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/106
* perf: pick a splice chunk in constant time by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/107
* docs: add the performance results of the flat tree by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/108


**Full Changelog**: https://github.com/AFLplusplus/Grammar-Mutator/compare/v1.4.0...v1.5.0

## 1.4.0 (2026-12-05)

<!-- Release notes generated using configuration in .github/release.yml at stable -->

## What's Changed
* feat: add a smoke campaign setup for real AFL++ runs by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/89
* fix: keep statement ends in generated and trimmed .g4 test cases by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/91
* feat: run the smoke campaign runs at the same time by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/92
* feat: limit the trimming steps of each entry by default by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/93
* feat: add a validity check for the mutator outputs by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/94
* feat: keep the tree of each trim find by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/95
* feat: limit the size of the parse cache by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/96
* feat: drop fuzz outputs that bring nothing new by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/97
* feat: run the rules stage of each entry once by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/98
* feat: let AFL++ set the number of fuzz steps by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/99
* feat: limit the fuzz steps of a pick and trim less by default by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/100


**Full Changelog**: https://github.com/AFLplusplus/Grammar-Mutator/compare/v1.3.0...v1.4.0

## 1.3.0 (2026-11-28)

<!-- Release notes generated using configuration in .github/release.yml at stable -->

## What's Changed
* feat: replace the benchmark program with parse, run, and digest modes by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/83
* docs: record the benchmark result of release 1.2.0 by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/85
* feat: measure the ANTLR parse cache in the benchmark program by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/86
* feat: add a JavaScript seed recipe from engine test suites by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/87
* feat: write mutator statistics to a file in the AFL++ output folder by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/88


**Full Changelog**: https://github.com/AFLplusplus/Grammar-Mutator/compare/v1.2.0...v1.3.0

## 1.2.0 (2026-11-25)

<!-- Release notes generated using configuration in .github/release.yml at stable -->

## What's Changed
* perf: skip the AFL++ splice buffer by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/75
* feat: name the mutation stage in queue file names by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/77
* fix: keep the current tree when a new entry has no original file by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/78
* fix: free the recursion edges that a trim step skips by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/79
* perf: remove repeated tree copies and walks by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/80
* fix: close the tree file on errors and fix remove_directory by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/81
* fix: stop the parse hang of ambiguous grammars by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/82


**Full Changelog**: https://github.com/AFLplusplus/Grammar-Mutator/compare/v1.1.0...v1.2.0

## 1.1.0 (2026-11-22)

<!-- Release notes generated using configuration in .github/release.yml at stable -->

## What's Changed
* ci: use GitHub release notes and add version.h by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/70
* ci: skip the build jobs for documentation-only pull requests by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/72
* docs: give the release effect of each commit type by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/73
* feat: parse .g4 test cases with the ANTLR C++ runtime by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/74


**Full Changelog**: https://github.com/AFLplusplus/Grammar-Mutator/compare/v1.0.0...v1.1.0

## 1.0.0 (2026-11-21)


### Features

* parse existing test cases with ANTLR 4 (.g4) grammars ([#67](https://github.com/AFLplusplus/Grammar-Mutator/issues/67)) ([29f3dd6](https://github.com/AFLplusplus/Grammar-Mutator/commit/29f3dd6aa6e686eb3e8a90e385a3cfbb5b162032))
* support ANTLR 4 (.g4) grammars for generation ([#66](https://github.com/AFLplusplus/Grammar-Mutator/issues/66)) ([7e54100](https://github.com/AFLplusplus/Grammar-Mutator/commit/7e54100149c969803a8aeeaf5e1f56d61133cf9c))
