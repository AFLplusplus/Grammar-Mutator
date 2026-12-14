# Triage of the Crash Files

The campaign targets have no sanitizer. A run counts only the bugs that crash
the target by themselves. A read past a buffer, a use after free, or
undefined behavior that does not crash is lost. The triage replays the saved
crash files of the campaigns on builds with AddressSanitizer (ASan),
UndefinedBehaviorSanitizer (UBSan), and assertions. It groups the reports and
tells which reports are still in the current upstream code.

## How to Run It

```bash
campaign/run-campaign.sh --triage /path/to/results
```

`--triage DIR` finds each `crashes.tar.gz` below `DIR`, at any depth. So
`DIR` can be one campaign result or a folder of many results. The script
builds the triage image ([campaign/triage/Dockerfile](../campaign/triage/Dockerfile))
from the campaign image of `--ref` (default: `HEAD`). One container with no
network then does the steps below. The report goes to `DIR/triage` (then
`-2`, `-3`, ...), or to `--out`, which must be empty or new.

1. Take the AFL++ crash files of each archive: `crashes/id:*`, and
   `crashes/crashes.<time>/id:*` of a resumed run. A Fuzzilli or Nautilus
   run, a corrupt archive, and another file in an archive get a skip line.
2. Find the engine and the target of each run. The engine comes from the run
   name: `js-` is JerryScript, `qjs-` is QuickJS, and `ruby-` is mruby. The
   target is the target of the run (see the next list).
3. Keep one copy of each file content. Each input keeps the list of its runs.
4. Run each input on the campaign build and on the upstream build of its
   engine and target, with a time limit of 5 s. The inputs of the JerryScript
   harness also run on the 32-bit upstream build.
5. Group the reports, and write the report.

The target of a run follows the rule of the campaign:

- A `status` run used the status harness.
- A `custom` run used the shell of the engine.
- A `mixed` or `afl-dict` run used the status harness if its campaign had
  `--harness status` (`harness: status` in `versions.txt`). Else it used the
  shell.

`--dry-run` of `in-container.sh` prints the archives that the triage takes,
with the engine and the target of each. The module
`grammar_mutator.campaign.triage` has the steps as commands: `collect`,
`run`, and `report`. A stop (Ctrl-C or `docker stop`) ends the current step
at once and leaves no `README.md`.

## The Builds

| Engine | Campaign build | Upstream build |
|---|---|---|
| JerryScript | v3.0.0 | `b7069350` (2025-10-08); also `jerryscript-upstream32` |
| mruby | 4.0.0 | `39021c3e` (2026-12-13) |
| QuickJS | `2788d71e` | `1cbb32a0` (2026-12-12) |

Each version of an engine has two programs: the status harness of the runs,
and the shell (`jerry`, `qjs`, `mruby`). The 32-bit JerryScript build has the
status harness only. The harness uses the engine options
of the status harness build. The shell uses the options of the shell build
of the campaign. The JavaScript programs run `shims.js` before the input, as
the runs do. The compiler wrapper [san-clang](../campaign/triage/san-clang)
adds the sanitizer flags:

- `-fsanitize=address,undefined -fno-sanitize-recover=undefined -g -O1`;
- the assertions: the JerryScript Debug build type with `--logging=on`,
  `MRB_DEBUG` for mruby, and the default `assert` of QuickJS.

Some settings differ from a plain sanitizer build. Without them, an
unchanged engine gives a false report on an empty input or a small program:

- Five UBSan checks are off in all builds: `function`, `pointer-overflow`,
  `float-cast-overflow`, `shift-base`, and `nonnull-attribute`. All builds
  have the same checks, so a campaign build and an upstream build compare.
- Stack-use-after-return detection is off. It moves the local variables to
  the heap, and the stack limit check of JerryScript then fails at each call.
- The JerryScript stack limit is 32 KB in place of 15 KB. A sanitizer build
  has larger stack frames. With 32 KB, both builds stop a simple recursive
  function after 40 calls.
- The QuickJS harness uses the module loader with import attributes on
  upstream (`QJS_STATUS_IMPORT_ATTRIBUTES`).
- The QuickJS builds get `-D__SANITIZE_ADDRESS__=1`. Upstream QuickJS puts
  each block of 512 bytes or less in an arena of its own allocator. ASan
  cannot see a memory error inside an arena. QuickJS uses `malloc()` for all
  blocks only with this macro, and clang 18 does not define it. The bug
  lane build `upstream-san` gets the same macro. Each QuickJS sanitizer
  build ends with a probe ([quickjs-asan-probe.c](../campaign/triage/quickjs-asan-probe.c)),
  which frees a small object and then reads it. The build stops if ASan gives
  no heap-use-after-free report (`check-asan-objects`).

JerryScript keeps its objects in a static engine heap. ASan then sees only an
access past the whole heap, not a use-after-free or an overflow of one
object. The build `jerryscript-upstream32` uses the system allocator, where
each engine object is a `malloc()` block:

- The engine stores each object pointer in a 32-bit compressed pointer. So a
  pointer must fit in 32 bits, and the build is 32-bit
  (`-m32 --system-allocator=on --cpointer-32bit=on`). The ASan job of the
  JerryScript CI uses the same options.
- The engine also keeps freed chunks of 8 and 16 bytes in its own pools.
  [jerryscript-pools-free.patch](../campaign/triage/jerryscript-pools-free.patch)
  gives each chunk back to `free()` at once, so ASan sees a use of a freed
  chunk.
- The build ends with a probe
  ([jerryscript-asan-probe.c](../campaign/triage/jerryscript-asan-probe.c)).
  The probe frees an engine object, runs a usual garbage collection, and
  reads the object. The build stops if ASan gives no heap-use-after-free
  report.
- It has the status harness only, and the triage runs the `jerryscript`
  group on it too. A key of this build counts as a key of the upstream code.
- The costs: each JerryScript harness input runs a third time, and a 32-bit
  sanitizer build is slower. The system allocator has no heap limit (the
  static heap has 512 KB), so an input that runs out of the engine heap
  elsewhere can run on. The frames are smaller, so a deep recursion goes
  further before the stack limit.

Each program ends its build with three checks. The engine library calls the
ASan and UBSan checks. The program holds the ASan runtime. An empty input
exits with code 0. `/opt/triage/versions.txt` names the source of each build
and the compiler.

## The Report

The result folder holds:

| File | Content |
|---|---|
| `report.md`, `report.json` | the builds and the keys |
| `<group>-<version>.json` | the result of each input on one build |
| `inputs/` | the smallest input of each key |
| `versions.txt` | the builds, the compiler, the mutator and tools commits, and the image |

A group is the engine for the inputs of the harness (for example
`jerryscript`), and `<engine>-shell` for the inputs of the shell. Each group
has its own keys.

The result of an input is one of five outcomes. Only a report is a bug:

- report: a sanitizer report, an engine failure, or a signal. Each report
  ends with a signal, because the sanitizers stop with SIGABRT.
- timeout: the run went past the time limit.
- killed: SIGKILL, which only the kernel sends when the memory is full.
- exit: an exit code other than 0 (for example a `SyntaxError`). Text that
  looks like a report does not change it.
- clean: exit code 0.

A run can allocate at most about 4 GB (`soft_rss_limit_mb`): above that, an
allocation fails. A key is the kind of the report and the first three
function names of the program in the stack. The frames of the sanitizer
runtime, of the C library, and of the engine failure functions do not count.
The kinds are:

- the ASan kind of the `SUMMARY` line, for example `heap-buffer-overflow`;
- `runtime error: ...`, the UBSan check, without its values;
- `assertion`, with the assertion text;
- `unreachable` and `fatal`, the other JerryScript failures (for example
  `JERRY_FATAL_REF_COUNT_LIMIT`);
- `stack-overflow`, in a separate table: the larger frames of a sanitizer
  build can cause it;
- `signal N`, a signal with no report.

How to read a row: "Builds" gives the inputs of the key on each build. "On
upstream" is yes if an upstream build (also `jerryscript-upstream32`) shows
the key, so the bug is still there. "Runs" gives the run folders that found the inputs.

A "no" does not always mean that upstream fixed the bug. The parentheses
give the outcome of the inputs of the key on each build that does not show
the key. "Other report" means a report with other frames: a function can have
another name in the other version. Read the row of that report too, and
compare the two before you decide that a bug is fixed.

The crash inputs stay in the result folder. Do not put a crash input of a
bug that is not public into the repository, a test, or a pull request.

## Bug Lane

The campaigns of the comparison fuzz fixed engine versions. A bug report
needs a bug in the code of today, so the bug lane fuzzes the upstream
engines of the triage image:

```bash
campaign/run-campaign.sh --runs qjs-status --harness status \
  --engine-build upstream-san --seconds 43200 --token-dict --donor-snippets
```

- `--engine-build upstream` runs AFL++ builds of the status harnesses of
  the upstream engines, with the options of the campaign builds.
- `--engine-build upstream-san` adds the options of the triage builds: ASan,
  UBSan, the assertions, and the stack limit of 32 KB for JerryScript. A run
  then also stops at a memory error that does not crash. The runs are slower.
- The runs use the triage image (`run-campaign.sh` builds it), and need
  `--harness status`. Only the status, mixed, and AFL++ dictionary runs can
  use the bug lane.
- `versions.txt` records `engine_build` and the upstream commits. A result
  of the bug lane has no coverage replay: the coverage builds have the engine
  versions of the comparison.

The crash files of the bug lane go through the triage as usual.

### Seed Sets of the Upstream Builds

The committed seed sets come from JerryScript 3.0.0. The JavaScript set is
the suite seeds that JerryScript runs, minimized on its coverage. The
QuickJS set is a part of it. So the QuickJS and V8 runs get no seed for a
feature that JerryScript does not have. With `--upstream-seed-sets`, the bug
lane gives these runs the sets of their own upstream builds:

- The qjs runs take `campaign/seeds/quickjs-upstream.txt`.
- The v8 runs take `campaign/seeds/v8-upstream.txt`.
- The other runs keep the committed sets.

`campaign/seeds/hashes-upstream.txt` holds the hash of each set, and
`versions.txt` records `upstream_seed_sets` and the hashes. Make the sets
again for new upstream commits (in the triage image, with the downloaded
suites in `FETCH`):

1. Keep the suite seeds that the build runs without an error:

   ```bash
   python3 -m grammar_mutator.seeds.javascript filter -j "$(nproc)" --timeout 5 \
     --cmd "/opt/triage/quickjs-upstream/qjs --script -I {shims} {seed}" \
     --shims FETCH/shims.js FETCH/seeds KEPT
   ```

   For V8, use the command `/opt/triage/bug/v8-upstream/v8-status {shims} {seed}`.
   The V8 build runs the intrinsics of the seeds (see [V8](v8.md)), so the
   set keeps the V8 tests whose forced optimizations add coverage.

2. Put the kept seeds of 51,200 bytes or less in one folder, and minimize
   them on the AFL++ build of the bug lane:

   ```bash
   afl-cmin -i FLAT -o CMIN -T all -t 1000 \
     -- /opt/triage/bug/quickjs-upstream/qjs-status FETCH/shims.js @@
   ```

   For V8, use `/opt/triage/bug/v8-upstream/v8-status`. Both use `-t 1000`, the
   time limit of the runs, so the set has no seed that times out in a run.

3. Write the sorted names of `CMIN` to the list, and the `collect seed-sha`
   of each selected set to `hashes-upstream.txt`.

## Minimize an Input

`minimize` makes one input smaller and keeps its report key. It is for the
reproducer of a report:

```bash
python -m grammar_mutator.campaign.triage minimize INPUT OUT [--key KEY] -- \
  /opt/triage/quickjs-upstream/qjs-status SHIMS @@
```

1. The command runs INPUT once. It stops if INPUT gives no report, or another
   key than `--key`. Without `--key`, it keeps the key of INPUT.
2. It removes whole lines, then single bytes. Each removal that still gives
   the key stays. A pass with no removal tries smaller parts.
3. It writes the smallest input to OUT, and prints the key, the sizes, and
   the number of runs.

`--max-runs` (default 2000) stops the removals after that many runs. OUT
then holds the smallest input so far, which still gives the key. The runs use
the sanitizer options of `run`, and each run has an empty folder.

For a v8 input of a campaign with `--v8-flags`, give the V8 harness the same
flags. The `v8_flags` line of the `versions.txt` of the triage has them,
separated by commas. Set `GM_V8_FLAGS` to them with spaces, for example
`GM_V8_FLAGS='--turbolev' python -m grammar_mutator.campaign.triage minimize ...`.
The `README.md` of the triage gives the value.
