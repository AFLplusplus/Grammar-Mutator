# Source coverage

The AFL++ edge count of a run depends on the instrumentation of AFL++, its
map size, and its hash collisions. Other fuzzers count their coverage in
other ways. Source coverage counts the lines, regions, and functions of the
target sources that a corpus runs. One coverage build measures the corpus of
each tool in the same way, so the results of two tools compare.

## How it works

![The reachable code](images/coverage-reachable.svg)

1. The proof file of a target gives build options, dead macro lines, and
   traps (see [Proofs](#proofs)).
2. The coverage build links the status harness with the engine libraries of
   a build with clang source-based coverage.
3. A second build of the same sources has no coverage flags. Its linker
   removes each function that no kept code or data object uses.
4. `cov-check` checks each proof on the coverage build. If a proof does not
   hold, the image build stops.
5. `reachable not-linked` writes the removed functions to `not-linked.txt`.
   The exclude list is this list and the files of the traps.
6. A replay runs each test case once on the coverage build. The scope `all`
   counts all code. The scope `included`, the reachable code, leaves out the
   code of the exclude list.
7. The replay of a campaign is strict: it fails if a corpus covers excluded
   code.

## The coverage builds

| Target | Coverage binary | Build options |
|---|---|---|
| JerryScript v3.0.0 | `/opt/coverage/jerryscript/jerry-status` | the options of the status harness build, and the proof file |
| mruby 4.0.0 | `/opt/coverage/mruby/mruby-status` | the default build configuration with the changes of [mruby.rb](../campaign/coverage/mruby.rb), and the proof file |
| QuickJS 2021-03-27 (commit `2788d71e`) | `/opt/coverage/quickjs/qjs-status` | `CONFIG_CLANG=y CONFIG_LTO=`, only `libquickjs.a`, and the proof file |

Each build runs in `/opt/coverage/<target>/src`, a copy of the engine source
with the blanked macro lines, and `llvm-cov` reads the sources there. Each
binary links the status harness ([campaign/harness](../campaign/harness)),
which runs one file as the status runs do. So the code of the shell, for
example its option parser, is not in the build.

The build commands are those of the campaign build, with another compiler:
[cov-clang](../campaign/coverage/cov-clang) replaces `afl-clang-fast`. It
calls the clang of AFL++ (LLVM 18) with
`-fprofile-instr-generate -fcoverage-mapping`, with no AFL++
instrumentation. The targets do not use the AFL++ macros, so the program
behavior stays the same. Only the stack use can change, so a deep recursion
can stop at another depth.

After each coverage build, [cov-check](../campaign/coverage/cov-check) runs
the binary once and prints the totals line of `llvm-cov report`. If a step
fails, or if `llvm-cov` gives no totals line, the image build stops.

### Add a target

1. Build the engine with the commands of its status harness build. Use
   `CC=/opt/coverage/bin/cov-clang` (and `cov-clang++` for C++) in place of
   `afl-clang-fast`.
2. Set `LLVM_PROFILE_FILE=/dev/null` for the build, so that the tools that
   the build runs write no profile.
3. Build in a copy of the source folder under `/opt/coverage/<target>/`. Do
   not change the campaign build.
4. Build the engine again with `gc-clang` (see
   [The second build](#the-second-build)).
5. Link the harness with each build. Keep the binary, the libraries, and the
   generated sources.
6. Run `cov-check --proofs` on the binary. Make the exclude list with
   `reachable not-linked`.

## Replay a corpus

Each run of the coverage binary writes a raw profile to the file of
`LLVM_PROFILE_FILE`. The profile runtime makes an empty file at the start
and writes the counts at the exit. So a run that stops at a signal or at the
time limit writes no profile. `llvm-profdata merge` adds the raw profiles
into one profile, and `llvm-cov` reports its coverage.

The module `grammar_mutator.coverage.replay` replays a corpus and writes the
reports:

```bash
python -m grammar_mutator.coverage.replay run CORPUS OUT [--seeds DIR | --seeds-profile PROFDATA] \
  [--exclude FILE [--exclude-strict]] [--timeout-ms N] [--jobs N] \
  [--llvm-profdata PATH] [--llvm-cov PATH] -- COMMAND...
python -m grammar_mutator.coverage.replay diff BINARY A B [--names NAME_A NAME_B] [--exclude FILE] \
  [--llvm-cov PATH] [--json FILE]
python -m grammar_mutator.coverage.replay summary FOLDER
python -m grammar_mutator.coverage.profile CORPUS PROFDATA [--timeout-ms N] [--jobs N] \
  [--llvm-profdata PATH] [--llvm-cov PATH] -- COMMAND...
```

- `CORPUS` is a seed folder or an AFL++ queue folder. Folders and hidden
  files (for example `.state`) are not test cases.
- `COMMAND` is the target command, as for `afl-fuzz`: `@@` is the path of
  the test case. The first word is the coverage binary.
- The time limit of a run is 5000 ms by default. `--jobs` runs this many
  test cases at the same time (default: the CPUs of the process).
- After each 256 runs, the module merges the raw profiles and removes them,
  so that they do not fill the disk. It counts the raw profiles that
  `llvm-profdata` cannot read.
- A run result is `ok` (exit code 0), `exit` (another exit code), `timeout`,
  or `signal`. A run with another exit code still writes its profile.

`run` writes the merged profile `corpus.profdata` to `OUT`, and
`seeds.profdata` for `--seeds`. It also writes the reports `coverage.json`
(see [The JSON report](#the-json-report)) and `coverage.md`. The reports
name each run that wrote no profile ("lost runs"). `diff` compares the
profiles of two corpora `A` and `B` of one coverage build, for example the
queues of two tools. `summary` prints one table row for each subfolder of
`FOLDER` with a `coverage.json`. `profile` merges the runs into `PROFDATA`
and prints the run results and the totals, with no reports.

For example, this command makes the profile of the JavaScript seed set of
the campaign volume:

```bash
docker run --rm -v grammar-mutator-campaign:/work:ro -v "$PWD/coverage:/out" \
  grammar-mutator-campaign:<commit> \
  uv run --project /opt/campaign/python --frozen --no-default-groups --quiet \
  python -m grammar_mutator.coverage.profile /work/seeds/js /out/js.profdata \
  -- /opt/coverage/jerryscript/jerry-status /work/seeds/shims.js @@
```

For mruby, the command is `/opt/coverage/mruby/mruby-status @@`, with the
seeds in `/work/seeds/ruby`. For QuickJS, it is
`/opt/coverage/quickjs/qjs-status /work/seeds/shims.js @@`, with the seeds
in `/work/seeds/qjs`. Then `llvm-cov report` and `llvm-cov show` of the
image read the profile.

### One path for each test case

A target can use the path of the test case. For example, mruby makes a
symbol of the script name, and a short symbol takes another path in
`symbol.c`. So each run reads a copy of the test case with a path of one
length: `/tmp/gm-coverage/slot-NN/<8 digits>`. Each process locks the first
free slot (`slot-00` to `slot-99`), so a single replay always gets
`slot-00`. Each run also gets an empty working folder, because some test
cases write files to the current folder.

Two replays of one corpus can still differ a little. For example, the
JerryScript harness seeds `Math.random` with the time.

### The stages of a queue

AFL++ puts the stage that found a queue entry in the `op:` part of the file
name. The replay groups the test cases by this label:

- `seed`: a seed (`orig:` before the first `op:`).
- `gm-rules`, `gm-random`, `gm-recursive`, `gm-splice`, `gm-token`: the
  stages of the mutator.
- `ptrim`: the outputs of the trim of the custom mutator.
- The AFL++ stages of a mixed run, for example `havoc` and `splice`.
- `other`: a name without `op:` and `orig:`.

Each stage gets its own profile, and the profile of the corpus is their
merge. So each test case runs only once. For each stage, the report gives
these values:

| Value | Meaning |
|---|---|
| Entries | The test cases of the stage. |
| Lost | The runs of the stage that wrote no profile. |
| Regions, Functions | The covered regions and functions of the stage. |
| Unique regions | The covered regions that no other stage of the corpus covers. |
| Regions above the seeds | The covered regions that the replay of the seed set does not cover. |

A queue entry covers the code of its parent entry too. So "Unique regions"
is the better measure of what one stage adds.

### Coverage above the seeds

With `--seeds` or `--seeds-profile`, the report gives the regions and
functions above the seeds and only in the seeds. An AFL++ queue holds the
seeds, so "only in the seeds" is near 0. It is not always 0, because a trim
keeps the AFL++ coverage, not the source coverage. Replay the seed set once
for each target. Give its profile to the replay of each queue with
`--seeds-profile`.

### Region sets

The totals of a report are the totals of `llvm-cov`. The difference and the
stage values come from the covered code regions of `llvm-cov export`. The
function records with the same start in the same file are one function, as
in `llvm-cov`. A region is covered if one record covers it. So the count of
a region set can be higher than the `llvm-cov` total, but not lower.

## Excluded code

A coverage build can hold code that no test case can reach. So the report
gives each value in the scopes `all` and `included`. The exclude list of
each target is `/opt/coverage/<target>/exclude.txt`. The image build makes
it, and a proof supports each entry. Code with no proof stays in the count.
Give the list with `--exclude`.

An entry is a path prefix of the source file names in the `llvm-cov` output.
A folder ends with `/`. An entry can also be a file and a function name,
separated by a space. The function name has no file prefix, also for a
static function (`llvm-cov` names it `<file>:<name>`). A line that starts
with `#` is a comment, and a comment above each entry gives the reason. The
module warns about an entry that matches no file or function.

The totals of the scope `included` start from the `llvm-cov` totals of the
files that no path entry names. The module subtracts the totals of each
function that a function entry names.

### Proofs

A region leaves the count of a target only through one of these proofs:

1. Not in the target. The coverage build is the build of the status harness,
   so the code of the shell is not in it. A build option of the proof file
   can also turn a feature off.
2. Not linked. A second build of the same sources lets the linker remove each
   function that no kept code or kept data object uses. The list of the
   removed functions is the proof.
3. Dead by a macro. The body of an assert macro is
   `do { if (false) { ... } } while (0)` when the asserts are off. The build
   blanks the lines of the `if (false)` statement, so the coverage build does
   not hold its regions.
4. Trap. The link replaces a function that only a switch of the shell can
   call with a function that stops the program.

Each proof input is a line of the proof file of the target, in
[campaign/coverage/proofs](../campaign/coverage/proofs), with a comment line
above it that gives the reason. The review of this file is the review of the
count. A line has one of these forms:

| Line | Proof | Change of the build | Check of `cov-check` |
|---|---|---|---|
| `option TEXT PATH` | Not in the target | JerryScript: the compile flag `TEXT`. mruby: `--without-gem=NAME` leaves out the gem `NAME` ([mruby.rb](../campaign/coverage/mruby.rb)). QuickJS: none; the image build stops. `PATH` is a source file or folder of the feature. | The original source holds `PATH`, and the coverage build holds no region of `PATH`. So the check shows the effect of the option, not only its text in a log. |
| `macro NAME FILE A-B` | Dead by a macro | The lines `A` to `B` of `FILE` each become a lone backslash, so no other line moves. | See below. |
| `trap NAME` | Trap | [cov-traps](../campaign/coverage/cov-traps) writes `traps.c` with a function `__wrap_NAME` that calls `cov_trap` of [cov-trap.h](../campaign/coverage/cov-trap.h). The link option `-Wl,--wrap=NAME` sends each call of `NAME` to it, so the archive member of `NAME` is not linked. | The binary defines `__wrap_NAME` and does not define `NAME` (`nm --defined-only`). |

The checks of a macro line prove that the change did what the line says:

- In the original source (`/opt/<target>`), the lines are one `if (false)`
  (or `if (0)`) statement, with balanced braces, in a definition of `NAME`
  whose body is `do { STATEMENT } while (0)`. The condition is a constant,
  so the statement never runs.
- The changed source has the same number of lines. Only the lines `A` to `B`
  are different, and each is a lone backslash. So the regions of all other
  code keep their positions.
- The `llvm-cov export` output of the coverage build has no code region that
  starts or ends in these lines.
- It has a region in another line of the definition (the `do` and the
  `while (0)`). So the build uses this definition, not another one (for
  example the definition with the asserts on).

The `do` and `while (0)` regions stay, because they run each time that the
code around them runs.

`cov_trap` writes the profile and stops the program with `abort`. The
exclude list names `traps.c` and `cov-trap.h`, so a strict replay fails if a
test case gets to a trap.

A proof file is ASCII text with LF line ends. A carriage return, another
control character (also a tab), or a byte outside ASCII is an error. A trap
line is exactly `trap NAME`: no space before it, one space, and a C
identifier with nothing after it. Another form of a trap line is an error.
`grammar_mutator.coverage.proofs` is the only reader of a proof file.
`cov-traps` gets the trap names from
`python -m grammar_mutator.coverage.proofs traps PROOFS`. If the reader stops
with an error, `cov-traps` writes no `traps.c` and prints no option.

The check also fails when a proof names code that the build does not hold,
for example a macro that no linked function uses.

#### The effect of an option

An option proof changes the program, not only the count. The status build
keeps the feature, but the coverage build does not have it:

- JerryScript: a file with `import(` gives a syntax error, so the replay
  loses all regions of this test case.
- mruby: the socket classes are not defined, so the replay of a script stops
  at the first use of one. The build also leaves out the gem `mruby-error`,
  because only the socket gem needs it. The start functions of these gems
  leave the count, but the status build runs them for each test case.

To keep a feature in the count, remove its option line from the proof file.

#### The second build

The proof "not linked" needs a second build of the same sources, options, and
proof inputs, with no coverage flags. `gc-clang` (a link to
[cov-clang](../campaign/coverage/cov-clang)) compiles it with `-ffunction-sections -fdata-sections -Xclang -disable-llvm-passes`. So
each function and each data object has its own section. The harness link
adds `-Wl,--gc-sections -Wl,--print-gc-sections`, and writes the output to
`gc/link.log`. The mruby library is a thin archive, so the log names the
folder of each object.

These rules make sure that the list names no function that the coverage
build can run:

- Without the LLVM passes, nothing is inlined. So each call of the source
  stays a call, and the linker keeps the function. With inlining, the linker
  could remove the copy of a function that runs inside its callers.
- The linker removes a data object only if no kept section refers to it. A
  table of function pointers keeps its functions only if a kept section uses
  the table.
- The optimizations of the coverage build only remove references to the code
  of the target. They add only references to the C library, for example to
  `bcmp`.

The proof is sound only under these conditions:

- The not-linked step reads only the sections of functions. A removed data
  section (for example `.rodata.F`, the jump table of a function `F`) gives
  no entry.
- The target reaches no code in a way that the linker cannot see, for
  example a lookup by symbol name or a table in assembly. A search of the
  three targets for `dlsym`, `__start_`, `__stop_`, section attributes, and
  assembly files found no such way.
- The link uses the GNU ld of the image with the options above. Another
  linker or other link options need a new check.

The strict replay stays the guard: if a test case covers a function of the
list, the replay fails. Some removed functions stay in the count.
`--functions` leaves out each function that the coverage report does not
hold. The not-linked step skips the objects outside the build root, for
example the harness and the traps.

The image runs these steps for each target (see the late layer of
[campaign/Dockerfile](../campaign/Dockerfile)):

```bash
cov-traps PROOFS traps.c    # mruby: prints the --wrap options of the link
cov-check --proofs PROOFS --source SRC --original ORIGINAL BINARY FILE
python -m grammar_mutator.coverage.replay run CHECK_FOLDER OUT -- BINARY @@
python -m grammar_mutator.coverage.reachable not-linked gc/link.log SRC not-linked.txt \
    --build-root gc --functions OUT/coverage.json
```

`exclude.txt` is `not-linked.txt` and, if the proof file has a trap, the
entries of `traps.c` and `cov-trap.h`.

#### The proofs of QuickJS

The QuickJS proof file, [quickjs.txt](../campaign/coverage/proofs/quickjs.txt),
has no proof line. Its code leaves the count only as "not in the target" and
"not linked":

- No option line, because a test case can use all features of the status
  build, for example the `std` and `os` modules. The image build stops if
  the file gets an option line.
- No macro line, because the asserts of QuickJS use the `assert` of the C
  library, and the build keeps them.
- No trap line, because the harness has no switch of the shell.

The harness runs a test case as `qjs --script -I shims.js FILE` does (see
[harness-status.md](harness-status.md#quickjs)).

#### The not-linked step

```bash
python -m grammar_mutator.coverage.reachable not-linked LINKER_LOG SOURCE_ROOT OUT \
    --build-root DIR [--build-root DIR ...] [--link-dir DIR] [--functions COVERAGE_JSON]
```

The command reads the lines of GNU ld
(`removing unused section '.text.f' in file 'a.o'`) and of lld
(`removing unused section a.o:(.text.f)`). It keeps only the objects below a
`--build-root`, and only the sections of functions (`.text.NAME`,
`.text.unlikely.NAME`, `.text.hot.NAME`, and `.text.startup.NAME`). It
finds the source of each object below `SOURCE_ROOT` by name and by the
folders of the object path. An object with no source or with two sources is
an error. A "removing unused section" line in another form is an error
too.

The list has one `FILE FUNCTION` entry for each removed function, sorted. A
comment above each file group gives the reason and the objects:
`# not linked: the linker removed this function (OBJECT)`.

The next command prints the excluded functions by file, and the counts of
all, excluded, and reachable regions:

```bash
python -m grammar_mutator.coverage.reachable report EXCLUDE COVERAGE_JSON
```

#### Strict replay

`replay.py run ... --exclude FILE --exclude-strict` checks the list against
the corpus. After the replay and the reports, the run fails with exit code 3
in these cases:

- The corpus or the seeds cover a region of an excluded function or of an
  excluded path. The message is
  `excluded code is covered: FILE FUNCTION (N regions)`. A file of a path
  entry that has no function record gives the message with only `FILE`.
- An entry matches no file or function of the coverage build. Without the
  option, this is a warning.

Without `--exclude-strict`, the behavior does not change. The replay of a
campaign is strict for each target.

## The JSON report

`coverage.md` gives the runs, the totals, the stages, the lost runs, and the
files. It also gives the coverage above the seeds and only in the seeds.
`coverage.json` holds the same data for programs. Its fields stay the same in one version. A change that
removes or renames a field increments `version`. A pair is
`{"covered": N, "count": N}`. A count of `null` means "no seeds".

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
| `files` | One object for each file, sorted by the file name: `file`, `excluded` (a path entry names the file), and the pairs `lines`, `regions`, and `functions`. |
| `functions` | One object for each function, sorted by its start: `name`, `file`, `line`, `count` (the execution count), `excluded`, and the pair `regions`. |

The fields of a scope:

| Field | Value |
|---|---|
| `totals` | `corpus` and `seeds` (or `null`), each with the pairs `lines`, `regions`, and `functions` of the code of the scope. |
| `above_seeds` | `{"regions": N, "functions": N}`, or `null`. |
| `diff` | The difference between the corpus (`a`) and the seeds (`b`), or `null`. `regions` and `functions` have `both`, `only_a`, and `only_b`. `files` is a list of `{"file", "only_a", "only_b"}` of the regions. `functions_only_a` and `functions_only_b` are lists of `{"name", "file", "line"}`. |
| `stages` | One object for each stage: `stage`, `entries`, `lost`, `regions`, `functions`, `unique_regions`, and `above_seeds` (or `null`). |

`diff --json` writes an object with `format`, `version`, `a` and `b` (the
names), `exclude`, and `scopes`, with one difference for each scope.

## Replay a campaign

`campaign/run-campaign.sh --replay DIR` replays the queues of the campaign
result `DIR` in the campaign image.
[campaigns/README.md](campaigns/README.md#replay-the-queues) gives the
command and its checks. The replay does these steps:

1. It makes the seed sets of `campaign/seeds` again, and checks their hashes
   against `versions.txt`. It uses the seed subset of the `seed_count` and
   `seed_max_bytes` lines.
2. It sets the time limit of a run to 5 times the `afl_timeout_ms` of
   `versions.txt`, but not less than 5000 ms. A coverage run can be slower
   than the run of the campaign.
3. For each target of the runs, it replays the seed set once, to
   `seeds-<target>`.
4. For each run folder, it extracts `queue.tar.gz` and replays the queue
   with the seed profile of its target. A run folder with no queue archive,
   or with an empty one, gets a log line. The replay goes on with the other
   runs.
5. At the end, it writes `README.md` with the table of `summary`.

Each replay is strict, with the exclude list of its target. The replay uses
the Docker volume of `--volume`, and extracts each queue to
`replay/<UTC time>` there. Each replayed corpus gets a folder with
`coverage.md`, `coverage.json`, its merged profile, and `replay.log`. If the
replay stops before its end, the script removes the result folder that it
made.
