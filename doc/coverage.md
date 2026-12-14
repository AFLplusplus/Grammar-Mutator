# Source Coverage

The AFL++ edge count of a run depends on the instrumentation of AFL++, its
map size, and its hash collisions. Other fuzzers count their coverage in
other ways. Source coverage counts the lines, regions, and functions of the
target sources that a corpus runs. One coverage build measures the corpus of
each tool in the same way, so the results of two tools compare.

## How It Works

The campaign image builds each target two times: a coverage build, and a
second build that proves which functions no test case can reach. The proof
file of the target and the linker log of the second build give the exclude
list (see [Proofs](#proofs)). A replay counts all code (scope `all`) and the
reachable code that the list does not name (scope `included`).

![The reachable code](images/coverage-reachable.svg)

## The Coverage Builds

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

### Add a Target

1. Copy the engine source to `/opt/coverage/<target>/`. Do not change the
   campaign build.
2. Build it with the commands of its status harness build, once with
   `CC=/opt/coverage/bin/cov-clang` and once with `gc-clang`.
3. Set `LLVM_PROFILE_FILE=/dev/null` for the builds, so that the tools that
   the build runs write no profile.
4. Link the harness with each build.
5. Run the steps of [The Not-Linked Step](#the-not-linked-step).

## Replay a Corpus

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
  [--llvm-cov PATH] [--json FILE] [--by-folder DEPTH]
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
(see [The JSON Report](#the-json-report)) and `coverage.md`. The reports
name each run that wrote no profile ("lost runs"). `diff` compares the
profiles of two corpora `A` and `B` of one coverage build, for example the
queues of two tools. `--by-folder DEPTH` adds a table of the regions in each
folder, cut to `DEPTH` parts of the path. The folders where `B` covers the
most regions that `A` does not cover come first. `summary` prints one table
row for each subfolder of `FOLDER` with a `coverage.json`. `profile` merges the runs into `PROFDATA`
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

The seed folder and the command of each target:

| Target | Seed folder | Command |
|---|---|---|
| JerryScript | `/work/seeds/js` | `/opt/coverage/jerryscript/jerry-status /work/seeds/shims.js @@` |
| mruby | `/work/seeds/ruby` | `/opt/coverage/mruby/mruby-status @@` |
| QuickJS | `/work/seeds/qjs` | `/opt/coverage/quickjs/qjs-status /work/seeds/shims.js @@` |

A target can use the path of the test case. For example, mruby makes a
symbol of the script name, and a short symbol takes another code path. So
each run reads a copy of the test case at a path of one length:
`/tmp/gm-coverage/slot-NN/<8 digits>`. Each run also has its own empty
working folder, because some test cases write files to the current folder.

Two replays of one corpus can still differ a little. For example, the
JerryScript harness seeds `Math.random` with the time.

### The Stages of a Queue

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

The stage values and the differences come from sets of covered regions. The
function records with the same start in the same file count as one
function, as in `llvm-cov`. A region is covered if one of these records
covers it. So a region set can count more regions than the `llvm-cov` total,
but not fewer.

### Coverage above the Seeds

With `--seeds` or `--seeds-profile`, the report gives the regions and
functions above the seeds and only in the seeds. An AFL++ queue holds the
seeds, so "only in the seeds" is near 0. It is not always 0, because a trim
keeps the AFL++ coverage, not the source coverage. Replay the seed set once
for each target. Give its profile to the replay of each queue with
`--seeds-profile`.

## Excluded Code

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
| `option TEXT PATH` | Not in the target | The build option `TEXT` turns off the feature of `PATH` (a file or folder). | The original source holds `PATH`, and the coverage build holds no region of `PATH`. |
| `macro NAME FILE A-B` | Dead by a macro | The lines `A` to `B` of `FILE` each become a lone backslash, so no other line moves. | See below. |
| `trap NAME` | Trap | The link option `-Wl,--wrap=NAME` sends each call of `NAME` to `__wrap_NAME`. | The binary defines `__wrap_NAME` and does not define `NAME` (`nm --defined-only`). |

For an option line, JerryScript gets the compile flag `TEXT`. mruby gets
`--without-gem=NAME`, which leaves out the gem `NAME`
([mruby.rb](../campaign/coverage/mruby.rb)). QuickJS takes no option line,
and the image build stops if it gets one. The check shows the effect of the
option, not only its text in a log.

For a trap line, [cov-traps](../campaign/coverage/cov-traps) writes
`traps.c` with a function `__wrap_NAME` that calls `cov_trap` of
[cov-trap.h](../campaign/coverage/cov-trap.h). So the archive member of
`NAME` is not linked. `cov_trap` writes the profile and stops the program
with `abort`. The exclude list names `traps.c` and `cov-trap.h`, so a strict
replay fails if a test case gets to a trap.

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

#### The Effect of an Option

An option proof changes the program, not only the count: the status build
keeps the feature, but the coverage build does not. In JerryScript, a file
with `import(` gives a syntax error. In mruby, a script stops at the first
use of a socket class. The mruby build also leaves out the gem
`mruby-error`, because only the socket gem needs it. The start code of these
gems leaves the count, although the status build runs it for each test case.
To keep a feature in the count, remove its option line from the proof file.

#### The Second Build

The proof "not linked" needs a second build of the same sources, options,
and proof inputs, with no coverage flags. `gc-clang` (a link to
[cov-clang](../campaign/coverage/cov-clang)) compiles it with
`-ffunction-sections -fdata-sections -Xclang -disable-llvm-passes`. So each
function and each data object has its own section, and nothing is inlined.
The harness link adds `-Wl,--gc-sections -Wl,--print-gc-sections`, and
writes the output to `gc/link.log`. The linker removes a function only if no
kept code calls it or takes its address, and no kept data object holds its
address.

The proof is sound only under these conditions:

- The not-linked step reads only the sections of functions, not the removed
  data sections.
- The target reaches no code in a way that the linker cannot see, for
  example a lookup by symbol name or a table in assembly.
- The link uses the GNU ld of the image with the options above.

The strict replay stays the guard: if a test case covers a function of the
list, the replay fails.

#### The Proofs of QuickJS

The QuickJS proof file, [quickjs.txt](../campaign/coverage/proofs/quickjs.txt),
has no proof line, so its code leaves the count only as "not in the target"
or "not linked". A test case can reach each feature of the status build,
for example the `std` and `os` modules, so the file has no option line.
QuickJS has no dead assert macro, because its asserts use the `assert` of
the C library. The harness runs a test case as
`qjs --script -I shims.js FILE` does (see
[harness-status.md](harness-status.md#quickjs)).

#### The Not-Linked Step

The image runs these steps for each target (see the late layer of
[campaign/Dockerfile](../campaign/Dockerfile)):

```bash
cov-traps PROOFS traps.c    # mruby: prints the --wrap options of the link
cov-check --proofs PROOFS --source SRC --original ORIGINAL BINARY FILE
python -m grammar_mutator.coverage.replay run CHECK_FOLDER OUT -- BINARY @@
python -m grammar_mutator.coverage.reachable not-linked gc/link.log SRC not-linked.txt \
    --build-root gc --functions OUT/coverage.json
```

`reachable not-linked` reads the lines of GNU ld
(`removing unused section '.text.f' in file 'a.o'`) and of lld
(`removing unused section a.o:(.text.f)`). It keeps only the objects below a
`--build-root` (give the option more than one time for more roots). A
relative object or archive path of the log is relative to `--link-dir`
(default: the current folder). It keeps only the sections of functions
(`.text.NAME`, `.text.unlikely.NAME`, `.text.hot.NAME`, and
`.text.startup.NAME`), and finds the source of each object below `SRC`.
With `--functions COVERAGE_JSON`, the list names only the functions that the
coverage report holds. An object with no source or with two sources is an
error. A line with the words "removing unused section" in another form is an
error too.

`not-linked.txt` has one `FILE FUNCTION` entry for each removed function,
sorted. A comment above each file group gives the reason and the objects:
`# not linked: the linker removed this function (OBJECT)`. `exclude.txt` is
`not-linked.txt` and, if the proof file has a trap, the entries of `traps.c`
and `cov-trap.h`.

The next command prints the excluded functions by file, and the counts of
all, excluded, and reachable regions:

```bash
python -m grammar_mutator.coverage.reachable report EXCLUDE COVERAGE_JSON
```

#### Strict Replay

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

## The JSON Report

`coverage.md` gives the runs, the totals, the stages, the lost runs, and the
files. It also gives the coverage above the seeds and only in the seeds.
`coverage.json` holds the same data for programs. Its fields stay the same
in one version. A change that removes or renames a field increments
`version`. A pair is `{"covered": N, "count": N}`. A count of `null` means
"no seeds".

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
names), `exclude`, and `scopes`, with one difference for each scope. With
`--by-folder`, it also has `folders`, with one object for each folder (all
files):

- `folder` and `regions`, the count of all regions of the folder;
- `covered_a` and `covered_b`, the covered regions of `A` and of `B`;
- `only_a` and `only_b`, the covered regions of one profile only;
- `functions_a` and `functions_b`, the covered functions of `A` and of `B`.

## Replay a Campaign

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

## V8

V8 has no coverage build in the campaign image. The V8 build script makes
one (`v8-cov`, see [v8.md](v8.md)): the status harness with the source
coverage of the V8 compiler. The V8 image also holds `llvm-profdata` and
`llvm-cov` of that compiler (`/opt/v8/llvm/`), because the profile format
must match the compiler. V8 has no proof file, so only the scope `all`
counts.

To compare the corpora of two groups of runs, for example our V8 runs and
the `v8-fuzzilli` runs:

1. Build the triage image with the V8 image. It copies the V8 image to
   `/opt/triage/v8bin/`.

   ```bash
   campaign/run-campaign.sh --build-only --runs v8-status --harness status \
     --engine-build upstream --v8-image grammar-mutator-v8:REVISION
   ```

2. Extract the `queue.tar.gz` of each run folder to a folder of its own,
   for example `corpus/<run>`. The archive of a Fuzzilli run holds its
   corpus programs.
3. Replay each corpus with the same command. Give the same `GM_V8_FLAGS` to
   all replays (see the limits below).

   ```bash
   docker run --rm -e GM_V8_FLAGS=--expose-externalize-string \
     -v "$PWD/corpus:/in:ro" -v "$PWD/coverage:/out" \
     grammar-mutator-triage:<commit> \
     uv run --project /opt/campaign/python --frozen --no-default-groups --quiet \
     python -m grammar_mutator.coverage.replay run /in/<run> /out/<run> --jobs 12 \
     --llvm-profdata /opt/triage/v8bin/llvm/llvm-profdata \
     --llvm-cov /opt/triage/v8bin/llvm/llvm-cov \
     -- /opt/triage/v8bin/v8-cov/v8-status \
     /opt/campaign/python/tools/grammar_mutator/seeds/shims.js @@
   ```

4. Merge the `corpus.profdata` files of each group with
   `llvm-profdata merge`. Give the merged profile of our runs as `A`, and
   the profile of the other tool as `B`, to `diff --by-folder 3`. The
   folder table then starts with the largest gaps of our runs. Depth 3
   gives the V8 folders, for example `src/compiler/turboshaft`.

The replay runs each Fuzzilli program in the status harness, not in d8. So
some programs reach less code than in Fuzzilli, and the gap of our runs
looks smaller:

- The harness has no d8 shell objects. `shims.js` makes `Realm`, `d8`, and
  `Worker` empty functions, so a code string of `Realm.eval`, a worker
  body, and the `d8.test` objects do not run.
- The harness has none of the fixed flags of the Fuzzilli `v8` profile, for
  example `--expose-externalize-string`, `--expose-fast-api`, `--harmony`,
  and `--future`. Without the first flag, a call of
  `createExternalizableString` stops the program. `GM_V8_FLAGS` gives it to
  all replays.
- Fuzzilli gives each d8 process random flags too. The replay does not.

A report of the gap gives the share of the Fuzzilli programs that use these
names, and the share of the replay runs with the result `exit`. Two more
notes for a report: the CSA and Torque builtins run from the snapshot, so
`src/builtins` holds only the C++ builtins. The folders below `gen/` hold
generated code, apart from `src/`.
