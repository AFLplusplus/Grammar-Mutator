# Changelog

## 1.8.0 (2026-12-17)

<!-- Release notes generated using configuration in .github/release.yml at stable -->

## What's Changed
* feat: add an option to use the campaign images as they are by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/159
* feat: add a triage of the crash files on sanitizer builds by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/161
* feat: add a minimize command to the crash triage by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/162
* feat: add a bug lane that fuzzes the upstream engines by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/163
* fix: remove two causes of false crashes in the harnesses by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/164
* feat: add a V8 status harness and a V8 build script by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/165
* feat: run V8 in the bug lane and triage its crashes by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/166
* feat: add seed sets of the upstream builds to the bug lane by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/167
* fix: let ASan see the small objects of upstream QuickJS by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/168
* feat: run the V8 intrinsics of the seeds and add V8 flags by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/169
* feat: let ASan see the objects of 32-bit JerryScript by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/170
* feat: add a Fuzzilli run and a coverage replay on V8 by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/171
* fix: remove a cut fast resume file before an AFL++ resume by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/172
* fix: remove the process methods from the mruby harness by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/173
* fix: build another V8 revision in an earlier work folder by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/174
* feat: accept more Ruby forms in the Ruby grammar by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/175
* feat: abort the mruby harness on a code generator bug by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/176
* feat: add pattern matching to the Ruby grammar by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/177


**Full Changelog**: https://github.com/AFLplusplus/Grammar-Mutator/compare/v1.7.0...v1.8.0

## 1.7.0 (2026-12-12)

<!-- Release notes generated using configuration in .github/release.yml at stable -->

## What's Changed
* build: move the Python tools into one package that uv manages by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/119
* feat: count the harness results of each mutation stage by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/120
* feat: add QuickJS as a target of the smoke campaign by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/121
* feat: use seeds from the mruby tests in the Ruby campaign runs by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/122
* feat: add source coverage builds of the campaign targets by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/123
* feat: replay campaign queues on the coverage builds by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/124
* feat: add the Ruby .g4 grammar to the campaign and a check of JSON grammars by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/125
* feat: run Fuzzilli, Nautilus, and AFL++ with a dictionary in the campaign by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/126
* feat: add REGEN_SIZE_FACTOR to size the regenerated subtree by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/127
* feat: add POOL_FIRST_PERCENT to take generated children from the chunk store by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/128
* feat: add ALTERNATIVE_WEIGHTS to weight the alternatives of the grammar by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/129
* feat: add adaptive weights for the random, recursive, and splicing mutations by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/130
* feat: resume stopped campaigns by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/131
* fix: correct rule ids and UTF-8 terminals, and test every sample grammar by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/132
* ci: run fewer CI jobs by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/133
* test: remove repeated unit tests by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/134
* feat: add the comparison options to the campaign by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/138
* feat: prove the excluded code of the coverage reports by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/139
* feat: add a report that compares the tools of a campaign by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/140
* perf: start the status harnesses after the engine start by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/142
* feat: add FUZZ_PICK_MS to limit the time of one pick by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/143
* feat: add DONOR_DIR with donor files for the chunk store by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/144
* feat: add a tool that makes donor snippets by reflection by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/145
* feat: add texts for token types and a token stage by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/146
* feat: add operator and result-text donor snippets by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/148
* feat: add standard literal texts for JavaScript by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/153
* fix: accept three more forms in the Ruby .g4 grammar by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/147
* fix: write a Ruby variable with a sigil as one token by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/151
* fix: write a JS private name and ?. as one token each by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/152
* feat: prove the excluded code of the QuickJS coverage build by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/149
* feat: give each data object a section in the second build by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/150
* docs: shorten the documents and add figures by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/157
* docs: add the efficacy results of the mutator by @h1994st in https://github.com/AFLplusplus/Grammar-Mutator/pull/158


**Full Changelog**: https://github.com/AFLplusplus/Grammar-Mutator/compare/v1.6.0...v1.7.0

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
