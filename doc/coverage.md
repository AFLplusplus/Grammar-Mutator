Source Coverage
===

The AFL++ edge count of a run depends on the instrumentation of AFL++, its map size, and its hash collisions.
Another fuzzer counts its coverage in another way.
Source coverage counts the lines, regions, and functions of the target sources that a corpus runs.
One coverage build measures the corpus of each tool in the same way, so the results of two tools can be compared.

This document tells what the coverage builds are and where they are.
It also tells how a coverage profile and the coverage reports of a corpus are made.

## The Coverage Builds

The campaign image ([campaign/Dockerfile](../campaign/Dockerfile)) has a source coverage build of each target:

| Target | Coverage binary | Sources | Build options |
|---|---|---|---|
| JerryScript v3.0.0 | `/opt/coverage/jerryscript/jerry-status` | `/opt/coverage/jerryscript/src`, a copy of `/opt/jerryscript-3.0.0` with the blanked macro lines | the options of the status harness build (`build-status`): `--profile=es.next --lto=off --stack-limit=15 --error-messages=on --line-info=on --vm-throw=on --jerry-cmdline=off`, and the options of the proof file |
| mruby 4.0.0 | `/opt/coverage/mruby/mruby-status` | `/opt/coverage/mruby/src`, a copy of `/opt/mruby-4.0.0`, with the generated sources in `src/build` | the default build configuration, as the status harness build, with the changes of [mruby.rb](../campaign/coverage/mruby.rb) and the proof file |
| QuickJS 2021-03-27 (commit `2788d71e`) | `/opt/coverage/quickjs/qjs-status` | `/opt/coverage/quickjs/src`, a copy of `/opt/quickjs-2788d71e` | the options of the campaign build: `CONFIG_CLANG=y CONFIG_LTO=`, only the library `libquickjs.a`, and the proof file |

Each build is the build of the replay harness: the status harness ([campaign/harness](../campaign/harness)), linked with the engine libraries of a coverage build.
The harness runs one file with the engine, as the `js-status`, `ruby-status`, and `qjs-status` runs do.
So the code of the shell (`jerry`, `mruby`, or `qjs`), for example its option parser, is not in the build.
The command line is the command line of the status run.
The proof file of the target can change the build (see [Excluded Code](#excluded-code)).

Each build uses clang source-based coverage (`-fprofile-instr-generate -fcoverage-mapping`).
It has no AFL++ instrumentation.
The build commands are the commands of the campaign build.
Only the compiler is different: [campaign/coverage/cov-clang](../campaign/coverage/cov-clang) replaces `afl-clang-fast`.
`cov-clang` calls the clang of AFL++ (LLVM 18) with the coverage flags, as `afl-clang-fast` calls it with the AFL++ flags.

`afl-clang-fast` also adds `-g`, `-funroll-loops`, `-fPIC`, and the macros of AFL++ (for example `FUZZING_BUILD_MODE_UNSAFE_FOR_PRODUCTION`).
The coverage builds do not add them.
These flags change the speed, the machine code, and the debug information.
The three targets do not use the macros, so the program behavior stays the same.
Only the stack use can be different: the coverage counters and the flags change the size of the stack frames.
So a deep recursion can stop at another depth.
This can occur near the stack limit of JerryScript (`--stack-limit=15`, in KB).
It can also occur near the stack size of the process (8 MB by default), for example in mruby.

The image puts `llvm-profdata` and `llvm-cov` of the same LLVM on the PATH.
The profile runtime comes from the `libclang-rt-18-dev` package of the installed clang version.
The package holds all sanitizer runtimes (about 60 MB with its dependencies), so the image keeps only the profile runtime (about 160 KB).
After each coverage build, [campaign/coverage/cov-check](../campaign/coverage/cov-check) runs the binary once and prints the totals line of `llvm-cov report`.
`cov-check` fails if a step fails, or if `llvm-cov` gives no totals line (for example, for a binary without coverage mapping).
So the image build stops if a coverage build gives no coverage data.
With `--proofs`, `cov-check` also checks each proof of the proof file (see [Proofs](#proofs)).

The image builds the engines in layer 8, and links the harness in a late layer, after the harness sources.
Layer 8 gets only the inputs of the engine builds, in `tools/coverage-build/` of the context.
These inputs are `cov-clang`, `mruby.rb`, and the option and macro lines of the proof files.
The other coverage files (`cov-check`, `cov-traps`, `cov-trap.h`, and the full proof files) come with the late layer, in `/opt/campaign/coverage`.
So a change of a harness, a trap, a reason, or `cov-check` does not build the engines again.

### Adding a Target

1. Build the engine with the commands of its status harness build. Use `CC=/opt/coverage/bin/cov-clang` (and `cov-clang++` for C++) in place of `afl-clang-fast`.
2. Set `LLVM_PROFILE_FILE=/dev/null` for the build, so that the tools that the build runs write no profile.
3. Build in a copy of the source folder under `/opt/coverage/<target>/`. Do not change the campaign build.
4. Build the engine again with `gc-clang` for the proof "not linked" (see [Proofs](#proofs)).
5. Link the harness with each build. Keep the binary, the libraries, and the generated sources.
6. Run `cov-check --proofs` on the binary, and make the exclude list with `reachable not-linked`.

## How a Profile Is Made

Three steps give the coverage of a corpus:

1. Each run of the coverage binary writes a raw profile (`.profraw`). `LLVM_PROFILE_FILE` gives the file name. The profile runtime makes an empty file when the process starts, and writes the counts when the process exits. So a run that stops at a signal or at the time limit leaves an empty file.
2. `llvm-profdata merge` adds the counts of the raw profiles into one indexed profile (`.profdata`).
3. `llvm-cov` reads the indexed profile and the binary, and reports the coverage.

The module `grammar_mutator.coverage.profile` does these steps for a corpus:

```bash
python -m grammar_mutator.coverage.profile CORPUS PROFDATA [--timeout-ms N] [--jobs N] \
  [--llvm-profdata PATH] [--llvm-cov PATH] -- COMMAND...
```

- `CORPUS` is a seed folder or an AFL++ queue folder. Folders and hidden files (for example `.state`) are not test cases.
- `COMMAND` is the target command, as for `afl-fuzz`. `@@` stands for the path of the test case. The first word is the coverage binary.
- The module replaces `PROFDATA`. It makes the folder of `PROFDATA` if necessary.
- Each run reads a copy of its test case with a path of one length (see [Replay and Coverage Reports](#replay-and-coverage-reports)).
- Each run has an empty working folder of its own, `/tmp/gm-coverage/slot-NN/work-<8 digits>`. Some test cases write and delete files in the current folder, for example the mruby file tests. So two runs at the same time must not share a folder.
- Each run writes its own raw profile, `<index>-%p.profraw`: the index of the test case and the process id. The raw profiles go to a temporary folder next to `PROFDATA`.
- After each 256 runs, the module merges the raw profiles into `PROFDATA`, and removes them. So the raw profiles of a large queue do not fill the disk.
- The module skips the empty raw profiles. With `--failure-mode=all`, a raw profile that `llvm-profdata` cannot read gives a warning, not an error. The module shows the warning and counts these profiles (`unreadable profiles`).
- The time limit of a run is 5000 ms by default. `--jobs` runs this many test cases at the same time (default: the CPUs that the process can use). Both values must be 1 or more.
- At the end, the module prints the run results and the totals of `llvm-cov`: the covered lines, regions, and functions, and their share.

The run results are `ok` (exit code 0), `exit` (another exit code), `timeout`, and `signal`.
A run with another exit code still writes its profile.

For example, in the campaign image, with the seed sets of the campaign volume (the subsets, after a campaign with `--seed-count` or `--seed-max-bytes`):

```bash
docker run --rm -v grammar-mutator-campaign:/work:ro -v "$PWD/coverage:/out" \
  grammar-mutator-campaign:<commit> \
  uv run --project /opt/campaign/python --frozen --no-default-groups --quiet \
  python -m grammar_mutator.coverage.profile /work/seeds/js /out/js.profdata \
  -- /opt/coverage/jerryscript/jerry-status /work/seeds/shims.js @@
```

The output has this form:

```text
runs: <runs> (ok <n>, exit <n>, timeout <n>, signal <n>)
unreadable profiles: <n>
lines: <covered> of <count> (<share>)
regions: <covered> of <count> (<share>)
functions: <covered> of <count> (<share>)
```

In the image, `llvm-cov` then reads the profile.
For example, `report` gives the totals of each file, and `show` gives the counts of each line of one file:

```bash
llvm-cov report -instr-profile=/out/js.profdata /opt/coverage/jerryscript/jerry-status
llvm-cov show -instr-profile=/out/js.profdata /opt/coverage/jerryscript/jerry-status \
  /opt/jerryscript-3.0.0/jerry-core/parser/js/js-lexer.c
```

For mruby, the command is `/opt/coverage/mruby/mruby-status @@`, and the seed folder is `/work/seeds/ruby`.
For QuickJS, the command is `/opt/coverage/quickjs/qjs-status /work/seeds/shims.js @@`, and the seed folder is `/work/seeds/qjs`.

A campaign run uses the `afl-fuzz -t` of `--afl-timeout` (default: 1000 ms).
So a queue entry ran in less than this time in the campaign build.
A coverage run can be slower.
So the campaign replay gives the module `--timeout-ms` with 5 times this time, but not less than 5000 ms.
It reads the time from the `afl_timeout_ms` line of `versions.txt` (see [campaigns/README.md](campaigns/README.md#replay-the-queues)).
Without `--timeout-ms`, the module uses 5000 ms.

## Replay and Coverage Reports

Coverage is measured outside the fuzzers.
The same replay measures the corpus of each tool.
Each test case runs once in the coverage build of its target.
The command line is that of the status run of the target.
The module `grammar_mutator.coverage.replay` replays a corpus and writes the reports:

```bash
python -m grammar_mutator.coverage.replay run CORPUS OUT [--seeds DIR | --seeds-profile PROFDATA] \
  [--exclude FILE] [--timeout-ms N] [--jobs N] [--llvm-profdata PATH] [--llvm-cov PATH] -- COMMAND...
python -m grammar_mutator.coverage.replay diff BINARY A B [--names NAME_A NAME_B] [--exclude FILE] \
  [--llvm-cov PATH] [--json FILE]
python -m grammar_mutator.coverage.replay summary FOLDER
```

`run` replays the corpus `CORPUS` (a seed folder or an AFL++ queue) and writes these files to `OUT`:

- `corpus.profdata`: the merged profile of the corpus.
- `seeds.profdata`: the merged profile of the seed folder of `--seeds`.
- `coverage.json`: the report for programs (see [The JSON Report](#the-json-report)).
- `coverage.md`: the same report as Markdown, for persons.

The module prints the totals of the corpus at the end.
Each test case runs as in `grammar_mutator.coverage.profile` (see [How a Profile Is Made](#how-a-profile-is-made)).
`COMMAND`, the time limit, the jobs, and the run results are the same.
A run that stops at the time limit or at a signal writes no profile.
The report gives the name and the result of each such run ("lost runs").
It also counts the raw profiles that `llvm-profdata` cannot read ("unreadable profiles").
A stage in which no run writes a readable profile has no coverage; that is not an error.

A target can use the path of the test case.
For example, mruby makes a symbol of the script name, and a short symbol takes another path in `symbol.c` than a long one.
The names of queue entries and seeds have different lengths, and each tool names its files in another way.
Also the length of the path can change the coverage: two replays of one JerryScript queue with paths of other lengths gave 4 other regions in the error printer.
So each run reads a copy of the test case with a path of one length on each machine: `/tmp/gm-coverage/slot-NN/<8 digits>`.
The path does not use `TMPDIR`.
A slot (`slot-00` to `slot-99`) is the copy folder of one process.
A process locks the first free slot with a lock file, so replays can run at the same time.
A single replay gets `slot-00` on each machine.
The process makes the slot folder at the start and removes it at the end.
If a process stops before its end, the next process that locks the slot removes the old copies.
The module `grammar_mutator.coverage.profile` makes the copies, so its profiles and the replay profiles can be compared.

A target can still give other coverage in two replays of one corpus.
For example, `jerry` seeds its random numbers (`Math.random`) with the time.
A test case that prints a random number can then take another branch.
Two replays of one JerryScript queue with other `TMPDIR` values differed by 1 region of 39,632, in `Number.prototype.toString`.

### The Stages of a Queue

AFL++ puts the stage that found a queue entry in the `op:` part of the file name.
The replay groups the test cases by this label, as the campaign report does:

- `seed`: a seed (`orig:` before the first `op:`). The original name can hold an `op:` part, for example if the seeds are the queue of an earlier run.
- `gm-rules`, `gm-random`, `gm-recursive`, `gm-splice`: the stages of the mutator.
- `ptrim`: the outputs of the trim of the custom mutator. AFL++ gives them this label, also in a run with only the custom mutator. The Markdown report adds a note to the label.
- The AFL++ stages in mixed mode, for example `havoc`, `splice`, `flip1`, `arith8`, `int16`, and `quick`.
- `other`: a name without `op:` and `orig:`, for example a file of a seed folder.

Each stage gets its own profile.
The profile of the corpus is the merge of the stage profiles, so each test case runs only once.
For each stage, the report gives these values:

| Value | Meaning |
|---|---|
| Entries | The test cases of the stage. |
| Lost | The runs of the stage that wrote no profile. |
| Regions, Functions | The covered regions and functions of the test cases of the stage. |
| Unique regions | The covered regions that no other stage of the corpus covers. |
| Regions above the seeds | The covered regions that the replay of the seed set does not cover. |

A queue entry covers the code of its parent entry too.
So the regions of two stages overlap much, and "Unique regions" is the better measure of what one stage adds.

### Coverage above the Seeds

With `--seeds` or `--seeds-profile`, the report compares the corpus with the seed set:

- Above the seeds: the regions and functions that the corpus covers and the seed replay does not cover.
- Only in the seeds: the regions and functions that the seed replay covers and the corpus does not cover.

An AFL++ queue holds the seeds, so "only in the seeds" is near 0 for a queue of the same seed set.
It is not always 0: after a successful trim, AFL++ writes the queue entry again, also a seed.
The trim keeps the coverage of the campaign build (the AFL++ checksum), not the source coverage.
The report measures the value.
A seed that times out in the campaign build can still run in the coverage build, because the replay uses its own time limit.
Replay the seed set once for each target, and give its profile to the replay of each queue with `--seeds-profile`.
For a campaign with `--seed-count` or `--seed-max-bytes`, the seed set is the subset of the campaign, so that "above the seeds" uses the seeds that the runs got.

`diff` compares the profiles of two corpora `A` and `B` of one coverage build, for example the queues of two tools.
It gives the covered regions and functions of both, of only `A`, and of only `B`, and the functions of each side.

### Region Sets

The totals of a report are the totals of `llvm-cov`.
The difference between two corpora and the stage values need the set of covered regions.
The module reads it from the functions of `llvm-cov export`:

- A region is a code region of a function: its file, its start and end, and the start of its function.
- The regions of one place in one function count each time. For example, a macro that a function expands two times gives two regions.
- `llvm-cov` counts the function records with the same start in the same file as one function (the instantiations of one function). The module does the same.

For example, JerryScript makes 61 dispatch routines of its built-in objects from one template (`ecma-builtin-internal-routines-template.inc.h`, line 173).
They have one start, so `llvm-cov` counts them as one function.
For the totals of such a function, `llvm-cov` takes the record with the most covered regions.
A region set takes a region as covered if one record covers it.
So the region count of a set can be higher than the `llvm-cov` total, but not lower.
In the JerryScript exit check, the difference is 30 regions, all from these dispatch routines.
The file of a region is the file of its function, as in the file totals of `llvm-cov`.

### Excluded Code

A coverage build can hold code that no test case can reach.
The report gives the totals, the difference, and the stages in two scopes:

- `all`: all code of the coverage build.
- `included`: the code that the exclude list of the target does not name.

The exclude list of each target is `/opt/coverage/<target>/exclude.txt`.
The image build makes it, and a tool proves each entry (see [Proofs](#proofs)).
Code with no proof stays in the count.
Give the list with `--exclude`.

An entry of a list is a path prefix of the source file names in the `llvm-cov` output; a folder ends with `/`.
An entry can also be a file and a function name, separated by spaces.
The function name has no file prefix: `llvm-cov` names a static function `<file>:<name>`, and the entry gives only `<name>`.
A comment line above each entry gives the reason.
The module warns about an entry that matches no file or function.
With `--exclude-strict`, the replay fails instead (see "Strict replay" below).
The replay of each target is strict.

The totals of the scope `included` are the `llvm-cov` file totals of the files that no path entry names.
From these totals, the module removes the totals of each function that a function entry names.
The lines of a function come from `llvm-cov report -show-functions`.

#### Proofs

A region leaves the count of a target only through one of these proofs:

1. Not in the target. The coverage build is the build of the status harness, so the code of the shell is not in it. A build option of the proof file can also turn a feature off.
2. Not linked. A second build of the same sources lets the linker remove each function that no kept code or kept data object uses. The list of the removed functions is the proof.
3. Dead by a macro. The body of an assert macro is `do { if (false) { ... } } while (0)` when the asserts are off. The build blanks the lines of the `if (false)` statement, so the coverage build does not hold its regions.
4. Trap. The link replaces a function that only a switch of the shell can call with a function that stops the program.

Each proof input is a line of the proof file of the target, [campaign/coverage/proofs](../campaign/coverage/proofs), with a comment line above it that gives the reason.
The review of this file is the review of the count.
A line has one of these forms:

| Line | Proof | Change of the build | Check of `cov-check` |
|---|---|---|---|
| `option TEXT PATH` | Not in the target | JerryScript: the compile flag `TEXT`. mruby: `--without-gem=NAME` leaves out the gem `NAME` ([mruby.rb](../campaign/coverage/mruby.rb)). QuickJS: none; the image build stops. `PATH` is a source file or folder of the feature. | The original source holds `PATH`, and the coverage build holds no region of `PATH`. So the check shows the effect of the option, not only its text in a log. |
| `macro NAME FILE A-B` | Dead by a macro | The lines `A` to `B` of `FILE` each become a lone backslash, so no other line moves. | See below. |
| `trap NAME` | Trap | [cov-traps](../campaign/coverage/cov-traps) writes `traps.c` with a function `__wrap_NAME` that calls `cov_trap` of [cov-trap.h](../campaign/coverage/cov-trap.h). The link option `-Wl,--wrap=NAME` sends each call of `NAME` to it, so the archive member of `NAME` is not linked. | The binary defines `__wrap_NAME` and does not define `NAME` (`nm --defined-only`). |

An option proof changes the program, not only the count.
The status build keeps the feature, but the coverage build does not have it.
So the replay of a test case that uses the feature runs in another way.
Also, the start code of the feature leaves the count, and the status build runs it for each test case:

- JerryScript: the coverage build gives a syntax error for a file with `import(`. No code of the file runs, so the replay loses all regions of this test case.
- mruby: the socket classes are not defined. The replay of a script stops with an error at the first use of a socket class. The replay loses the regions after this point.
- mruby: the build also leaves out the gem `mruby-error`, because only the socket gem needs it.
- mruby: the start functions of the gems `mruby-socket`, `hal-posix-socket`, and `mruby-error` run at each start of the status build.
  Their generated `gem_init.c` wrappers run too.
  In a build with these gems, one run of a short script covers 487 of their 1,299 regions.
  Most of them (473) are in `mrb_mruby_socket_gem_init`, which defines the socket classes and constants.
  These 487 regions leave the count, and each test case covers them in the status build.

In two local queues of the status harnesses (1,271 JavaScript and 1,053 Ruby test cases), no test case used `import(` or a socket class.
To keep a feature in the count, remove its option line from the proof file.

A proof file is ASCII text with LF line ends.
A carriage return, another control character (also a tab), or a byte outside ASCII is an error.
A trap line is exactly `trap NAME`: no space before it, one space, and a C identifier with nothing after it.
Another form of a trap line is an error.
`grammar_mutator.coverage.proofs` is the only reader of a proof file.
`cov-traps` does not read the lines: it gets the trap names from `python -m grammar_mutator.coverage.proofs traps PROOFS`.
If the reader stops with an error, `cov-traps` writes no `traps.c` and prints no option.

The checks of a macro line prove that the change did what the line says:

- In the original source (`/opt/<target>`), the lines are one `if (false)` (or `if (0)`) statement, with balanced braces, in a definition of `NAME` whose body is `do { STATEMENT } while (0)`. The condition is a constant, so the statement never runs.
- The changed source has the same number of lines. Only the lines `A` to `B` are different, and each is a lone backslash. So the regions of all other code keep their positions.
- The `llvm-cov export` output of the coverage build has no code region that starts or ends in these lines.
- It has a region in another line of the definition (the `do` and the `while (0)`). So the build uses this definition, not another one (for example the definition with the asserts on).

The `do` and `while (0)` regions stay, because they run each time that the code around them runs.
JerryScript leaves variables and parameters that only an assert used, so its build turns off the warnings about unused code (`-Wno-unused -Wno-unused-parameter`).
Warnings do not change the code.

`cov_trap` writes the profile and stops the program with `abort`.
The exclude list names `traps.c` and `cov-trap.h`.
So a strict replay fails if a test case gets to a trap.
In the build with no coverage flags, `__llvm_profile_write_file` is not defined, and the trap only stops the program.

The tool fails when a proof names code that the build does not hold.
For example, a macro line for a macro that no linked function uses fails, because the build has no region of the definition.

#### The Second Build

The proof "not linked" needs a second build of the same sources, options, and proof inputs, with no coverage flags.
[cov-clang](../campaign/coverage/cov-clang), called as `gc-clang`, compiles it with `-ffunction-sections -fdata-sections -Xclang -disable-llvm-passes`.
So each function and each data object has its own section.
The harness link adds `-Wl,--gc-sections -Wl,--print-gc-sections`, and keeps the output in `gc/link.log`.
The mruby library of both builds is a thin archive, so the linker output names the folder of each object.
Two mruby gems have a `class.c`, for example.

Without the LLVM passes, nothing is inlined.
So each call of the source stays a call in the object.
The linker removes a data object only if no kept section refers to it.
It then removes a function only if no kept code calls it or takes its address, and no kept data object holds its address.
The optimizations of the coverage build can only remove references to the functions and data objects of the target. They never add one.
They add only references to the C library, for example to `bcmp` or `fwrite`.
So a function that the coverage build can run is never in the list.
Also, a table that the coverage build keeps and uses stays in the second build.
With inlining, a function can be a part of each of its callers.
Then the linker can remove its own copy, and the list would name code that runs.

One section for each data object makes the proof stronger.
Without it, the data objects of a file share a few sections, for example `.data` and `.rodata`. One used object keeps all objects of its section.
A table of function pointers then keeps its functions, also when no kept code uses the table.
For example, tables of function pointers hold the methods of the QuickJS bignum classes (BigFloat, BigDecimal, and the operators).
Only `JS_AddIntrinsicBigFloat` and the other start functions of these classes use the tables, and the harness does not call them.
Without the flag, these methods stay in the count.

The proof is sound only under these conditions:

- The not-linked step reads only the sections of functions (see [The Not-Linked Step](#the-not-linked-step)). A removed data section (`.rodata.NAME`, `.data.NAME`, `.data.rel.ro.NAME`, or `.bss.NAME`) gives no entry.
  This is also true when `NAME` is the name of a function. For example, clang puts the jump table of a function `F` in `.rodata.F`.
- The target reaches no code in a way that the linker cannot see.
  Examples are a lookup by symbol name at run time, a section that only a `__start_` or `__stop_` symbol keeps, and a table in assembly.
  A search of the three targets for `dlsym`, `__start_`, `__stop_`, section attributes, and assembly files found no such way:
  - QuickJS: `dlsym` in `quickjs-libc.c` finds `js_init_module` in a shared library that a module import loads. It does not find code of the harness.
  - JerryScript: the section attributes of `config.h` are in comments, and their macros are empty by default. The `.S` file is for NuttX, and the build does not use it.
  - JerryScript: only the unit tests use the module constructors of `jerry-ext`, and the build does not hold the unit tests.
  - mruby: no hit.
- The link uses the GNU ld of the image with the options above. Another linker or other link options need a new check.

The strict replay stays the guard (see [Strict replay](#strict-replay)).
If a test case covers a function of the list, the replay fails.

The function list of the coverage report and the kept functions of the second build agree.
A replay of the test files in `tests/g4/corpus` on these builds gave these numbers.
The numbers do not depend on the replayed files, because the report lists each function of the build, also with no count.
The table needs the function list of the report, the linker output, and the function sections of the linked objects.

| | JerryScript | mruby | QuickJS |
|---|---|---|---|
| Functions of the coverage report | 2,015 | 2,736 | 1,936 |
| Kept by the linker, and in the report | 1,802 | 2,554 | 1,650 |
| Removed by the linker, and in the report (the list) | 199 | 74 | 148 |
| Removed by the linker, and not in the report | 0 | 21 | 18 |
| In the report, with no section in the second build | 14 | 108 | 138 |
| Kept by the linker, and not in the report | 63 | 502 | 135 |

The differences have these causes. None of them excludes code that the coverage build can run:

- A function of a header, for example a static function of `khash.h` or `libbf.h`: the report names the header. The linker output names the object of the source file. `--functions` leaves out the removed functions that the report does not hold (21 in mruby, 18 in QuickJS), so they stay in the count.
- An unused static function, for example a dump function of QuickJS: the second build does not emit it. The report holds it with no count, so it stays in the count.
- The 61 dispatch routines of the JerryScript template: the report counts them as one function of the template header. The second build names the files that include the template.
- The harness and the traps: their objects are not below the build root, so the not-linked step skips them. They stay in the count.
- mruby copies its headers to `src/build/host/include`, so the report can name a header two times.

The image runs these steps for each target (see the late layer of [campaign/Dockerfile](../campaign/Dockerfile)):

```bash
cov-traps PROOFS traps.c    # mruby: prints the --wrap options of the link
cov-check --proofs PROOFS --source SRC --original ORIGINAL BINARY FILE
python -m grammar_mutator.coverage.replay run CHECK_FOLDER OUT -- BINARY @@
python -m grammar_mutator.coverage.reachable not-linked gc/link.log SRC not-linked.txt \
    --build-root gc --functions OUT/coverage.json
```

`exclude.txt` is `not-linked.txt` and, if the proof file has a trap, the entries of `traps.c` and `cov-trap.h`.

#### The Proofs of QuickJS

The QuickJS build uses two proofs: not in the target, and not linked.
Its proof file, [quickjs.txt](../campaign/coverage/proofs/quickjs.txt), has no proof line:

- No option line. A test case can use all features of the status build: the `std` and `os` modules through `import()`, workers, jobs, and timers. An option would remove code that a test case can reach. The image build stops if the file gets an option line.
- No macro line. QuickJS has no macro with an `if (false)` body. Its asserts use the `assert` of the C library, and the build keeps them. So an assert that fails is code in the count.
- No trap line. The harness has no switch of the shell. The second build removes each function that no linked code calls.

Before, QuickJS had a hand-written list for the coverage build of the shell `qjs`.
Each entry of that list now leaves the count through a proof:

| Old entry | Proof now |
|---|---|
| `qjs.c`: `help` and the 7 functions of the trace allocator (`js_trace_malloc` and others) | Not in the target: the build does not hold `qjs.c`. |
| `quickjs.c`: `JS_DetectModule` | Not linked. |
| `quickjs.c`: `JS_AddIntrinsicBigFloat`, `JS_AddIntrinsicBigDecimal`, `JS_AddIntrinsicOperators`, `JS_EnableBignumExt` | Not linked. The functions of these extensions are also not linked, for example `js_bigfloat_constructor`. |
| `quickjs.c`: `JS_SetMemoryLimit`, `JS_SetMaxStackSize` | Not linked. |
| `quickjs.c`: `JS_ComputeMemoryUsage`, `JS_DumpMemoryUsage` | Not linked. |
| `quickjs-libc.c`: `js_std_eval_binary`, `js_std_promise_rejection_tracker` | Not linked. |

The generated list names 148 functions: the 11 functions of the old list in `quickjs.c` and `quickjs-libc.c`, and 137 more.
The 137 more are functions that no kept code or kept data object uses.
Examples are the API functions `JS_NewError` and `JS_WriteObject`, the functions and methods of the bignum extensions, and the helpers of the memory usage dump.

The totals of the two builds, with a replay of the QuickJS seed set (5,423 files):

| Build and list | Scope | Lines | Regions |
|---|---|---|---|
| Before: the shell `qjs`, the hand-written list | `all` | 37,780 of 54,083 (69.86%) | 29,374 of 41,427 (70.91%) |
| | `included` | 37,780 of 53,468 (70.66%) | 29,374 of 41,132 (71.41%) |
| Now: the harness `qjs-status`, the generated list | `all` | 37,716 of 53,807 (70.09%) | 29,327 of 41,288 (71.03%) |
| | `included` | 37,716 of 50,038 (75.37%) | 29,327 of 38,520 (76.13%) |

The new build has no `qjs.c` (99 of 249 regions covered), and it has the harness (38 of 80 regions) and the status header (8 of 30).
The generated list removes 2,768 regions, the hand-written list removed 295.
In `quickjs.c`, the harness covers 6 more regions. Two come from the separate compile and run steps of the harness (`JS_EvalFunction`). Four are in the parser.
The strict replay of the new build passes: no test case covers excluded code.

A replay through the harness runs a test case as the shell does.
The harness gives the same global functions, the same `scriptArgs`, and the same module loader.
It runs `shims.js` and the test case as scripts, and runs the jobs and timers after the last file.
The exit code is the exit code of `qjs`.
A check ran each file through `qjs --script -I shims.js FILE` and through the harness. It used 5,423 seeds, 808 files of a Fuzzilli corpus, and 6,289 entries of an AFL++ queue.
Each file gave the same exit code and the same standard output on both (463 queue entries exit with 1).
So a replay of the queue of another fuzzer gives the same runs as with the shell.
One difference: a test case that starts the coverage build with `os.exec` can give it no option, because the harness has none.

#### The Not-Linked Step

```bash
python -m grammar_mutator.coverage.reachable not-linked LINKER_LOG SOURCE_ROOT OUT \
    --build-root DIR [--build-root DIR ...] [--link-dir DIR] [--functions COVERAGE_JSON]
```

The command reads the lines of GNU ld (`removing unused section '.text.f' in file 'a.o'`) and of lld (`removing unused section a.o:(.text.f)`).
A line can start with a prefix that ends with `: `, for example `/usr/bin/ld: ` or `ld.lld: `.
The object is a file, or `ARCHIVE(MEMBER)`.
The command reads only the objects below a `--build-root` (give the option more than one time).
A relative object or archive path of the log is relative to `--link-dir` (default: the current folder).
For an archive member, the path of the archive counts.
The command skips each other object, for example one of the C library, and prints how many sections of how many objects it skipped.
A line with the words "removing unused section" in another form is an error. A line without these words is other output, and the command skips it.
The command keeps only the sections of functions: `.text.NAME`, `.text.unlikely.NAME`, `.text.hot.NAME`, and `.text.startup.NAME`.
It finds the source of each object. The source is the file below `SOURCE_ROOT` with the name of the object without `.o` or `.obj`. For example, `a.c.obj` and `a.o` both mean `a.c`. The suffixes `.c`, `.cc`, and `.cpp` count.
A CMake object path (`.../<target>.dir/<folders>/<name>.o`) gives the folders of the source. The path of the file must end with them, because a file of another package can have the same name. CMake writes a leading `__` folder for each `../` of a source outside the folder of the target. The command drops each leading `__`. A `__` that is not leading is a normal folder. If no folder is left, the path takes the one source with the base name. An object with no such source is an error.
If two files still have this name, the folders of the object path choose one. A source that stays ambiguous is an error.
The list has one `FILE FUNCTION` entry for each removed function, sorted.
The comment `# not linked: the linker removed this function (OBJECT)` is above each file group. OBJECT is the object as the log gives it, so a person can see an odd mapping. If the entries of a file come from more than one object, each entry has its own comment. If one function comes from more than one object, OBJECT is the sorted list of the objects, separated by `, `: `(a.o, x/a.o)`.
`--functions` reads the `coverage.json` of the coverage build. The command then leaves out each function that the coverage build does not hold, and prints how many.

The reachable code of a target is the regions of the coverage build that the generated list does not name.
The next command prints the excluded functions by file (functions, regions, and the reason). It also prints the counts of all, excluded, and reachable regions. It counts each file one time, also when two path entries name it.

```bash
python -m grammar_mutator.coverage.reachable report EXCLUDE COVERAGE_JSON
```

#### Strict replay

`replay.py run ... --exclude FILE --exclude-strict` checks the list against the corpus.
After the replay and the reports, the run fails with exit code 3 in these cases:

- The corpus or the seeds cover a region of an excluded function or of an excluded path. The message is `excluded code is covered: FILE FUNCTION (N regions)`. A file of a path entry that has no function record gives the message with only `FILE`.
- An entry matches no file or function of the coverage build. Without the option, this is a warning. With the option, it gives exit code 3.

Without `--exclude-strict`, the behavior does not change.

### The Markdown Report

`coverage.md` has these sections:

- Runs: the test cases, the run results, and the unreadable profiles of the corpus and of the seeds.
- Totals: the lines, regions, and functions of the corpus and of the seeds, in both scopes.
- Above the seeds: the regions and functions above the seeds and only in the seeds, in both scopes.
- Stages: one table for each scope (see [The Stages of a Queue](#the-stages-of-a-queue)).
- Lost runs: the name and the result of each run that wrote no profile.
- Files: the totals of each file, if a path entry excludes the file, and its regions above the seeds and only in the seeds.
- Functions above the seeds, and functions only in the seeds.

`summary` prints one table row for each subfolder of `FOLDER` with a `coverage.json`.

### The JSON Report

`coverage.json` is one JSON object.
Other tools can read it, so its fields stay the same in one version.
A change that removes or renames a field increments `version`.
A pair is `{"covered": N, "count": N}`.
A count of `null` means "no seeds".

| Field | Value |
|---|---|
| `format` | `"grammar-mutator-coverage"` |
| `version` | `1` |
| `command` | The command of a run, with `@@`. |
| `timeout_ms` | The time limit of a run. |
| `exclude` | The entries of the exclude list, in its order. |
| `corpus` | `files`: the test cases. `runs`: the count of each result (`ok`, `exit`, `timeout`, `signal`). `lost`: a list of `{"file", "result"}`. `unreadable`: the raw profiles that `llvm-profdata` cannot read. |
| `seeds` | The same for the seed folder of `--seeds`, or `null`. |
| `scopes` | `all` and `included`, each with the fields of the next table. |
| `files` | A list with one object for each file, sorted by the file name: `file`, `excluded` (a path entry names the file), and the pairs `lines`, `regions`, and `functions`. |
| `functions` | A list with one object for each function, sorted by the file, the line, and the column of the function start: `name`, `file`, `line`, `count` (the execution count), `excluded`, and the pair `regions`. |

The fields of a scope:

| Field | Value |
|---|---|
| `totals` | `corpus` and `seeds` (or `null`), each with the pairs `lines`, `regions`, and `functions` of the code of the scope. |
| `above_seeds` | `{"regions": N, "functions": N}`, or `null`. |
| `diff` | The difference between the corpus (`a`) and the seeds (`b`), or `null`. `regions` and `functions` have `both`, `only_a`, and `only_b`. `files` is a list of `{"file", "only_a", "only_b"}` of the regions. `functions_only_a` and `functions_only_b` are lists of `{"name", "file", "line"}`. |
| `stages` | One object for each stage: `stage`, `entries`, `lost`, `regions`, `functions`, `unique_regions`, and `above_seeds` (or `null`). |

`diff --json` writes an object with `format`, `version`, `a` and `b` (the names), `exclude`, and `scopes`, with one difference for each scope.

### Replay a Campaign

`campaign/run-campaign.sh --replay DIR` replays the queues of the campaign result `DIR` in the campaign image.
Each run of a campaign keeps its queue in `queue.tar.gz`.
The replay needs the seed sets of the campaign in `campaign/seeds`.
It takes the seed subset of the campaign from the `seed_count` and `seed_max_bytes` lines of its `versions.txt`, and replays that subset as the seed set.
See [campaigns/README.md](campaigns/README.md#replay-the-queues).
