Source Coverage
===

The AFL++ edge count of a run depends on the instrumentation of AFL++, its map size, and its hash collisions.
Another fuzzer counts its coverage in another way.
Source coverage counts the lines, regions, and functions of the target sources that a corpus runs.
One coverage build measures the corpus of each tool in the same way, so the results of two tools can be compared.

This document tells what the coverage builds are, where they are, and how a coverage profile is made.

## The Coverage Builds

The campaign image ([campaign/Dockerfile](../campaign/Dockerfile)) has a source coverage build of each target:

| Target | Coverage binary | Sources | Build options |
|---|---|---|---|
| JerryScript v3.0.0 | `/opt/coverage/jerryscript/jerry` | `/opt/jerryscript-3.0.0` | the options of the campaign `jerry`: `--profile=es.next --lto=off --stack-limit=15 --error-messages=on` |
| mruby 4.0.0 | `/opt/coverage/mruby/mruby` | `/opt/mruby-4.0.0`, and the generated sources in `/opt/coverage/mruby/build` | the default build configuration, as the campaign `mruby` |
| QuickJS 2021-03-27 (commit `2788d71e`) | `/opt/coverage/quickjs/qjs` | `/opt/coverage/quickjs/src`, a copy of `/opt/quickjs-2788d71e` with the generated `repl.c` and `qjscalc.c` | the options of the campaign `qjs`: `CONFIG_CLANG=y CONFIG_LTO=` |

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

### Adding a Target

1. Build the target with the commands of its campaign build. Use `CC=/opt/coverage/bin/cov-clang` (and `cov-clang++` for C++) in place of `afl-clang-fast`.
2. Set `LLVM_PROFILE_FILE=/dev/null` for the build, so that the tools that the build runs write no profile.
3. Build in a folder under `/opt/coverage/<target>/`. Do not change the campaign build.
4. Keep the binary and the generated sources. Remove the other build files.
5. Run `cov-check` on the binary.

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
- Each run writes its own raw profile, `<index>-%p.profraw`: the index of the test case and the process id. The raw profiles go to a temporary folder next to `PROFDATA`.
- After each 256 runs, the module merges the raw profiles into `PROFDATA`, and removes them. So the raw profiles of a large queue do not fill the disk.
- The module skips the empty raw profiles. With `--failure-mode=all`, a raw profile that `llvm-profdata` cannot read gives a warning, not an error. The module shows the warning and counts these profiles (`unreadable profiles`).
- The time limit of a run is 5000 ms by default. `--jobs` runs this many test cases at the same time (default: the CPUs that the process can use). Both values must be 1 or more.
- At the end, the module prints the run results and the totals of `llvm-cov`: the covered lines, regions, and functions, and their share.

The run results are `ok` (exit code 0), `exit` (another exit code), `timeout`, and `signal`.
A run with another exit code still writes its profile.

For example, in the campaign image, with the seed sets of the campaign volume:

```bash
docker run --rm -v grammar-mutator-campaign:/work:ro -v "$PWD/coverage:/out" \
  grammar-mutator-campaign:<commit> \
  uv run --project /opt/campaign/python --frozen --no-default-groups --quiet \
  python -m grammar_mutator.coverage.profile /work/seeds/js /out/js.profdata \
  -- /opt/coverage/jerryscript/jerry /work/seeds/shims.js @@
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
llvm-cov report -instr-profile=/out/js.profdata /opt/coverage/jerryscript/jerry
llvm-cov show -instr-profile=/out/js.profdata /opt/coverage/jerryscript/jerry \
  /opt/jerryscript-3.0.0/jerry-core/parser/js/js-lexer.c
```

For mruby, the command is `/opt/coverage/mruby/mruby @@`, and the seed folder is `/work/seeds/ruby`.
For QuickJS, the command is `/opt/coverage/quickjs/qjs --script -I /work/seeds/shims.js @@`, and the seed folder is `/work/seeds/qjs`.

The campaign runs use `afl-fuzz -t 1000`, so a queue entry ran in less than 1 s in the campaign build.
The default time limit of the module is 5000 ms, so that a slower coverage run does not stop at the limit.
