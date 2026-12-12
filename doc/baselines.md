# Other fuzzers

The smoke campaign can run three other fuzzers next to the mutator:
Fuzzilli, Nautilus, and AFL++ with a dictionary of the grammar. They are the
baselines of the comparison of the mutator with other tools. This page tells
what each baseline is, how the campaign builds and runs it, which options it
uses, and what its limits are.

`campaign/run-campaign.sh` runs a baseline as a run of a campaign (see
[campaigns/README.md](campaigns/README.md)). No baseline run is in the default
runs. Select the runs with `--runs`, for example:

```bash
campaign/run-campaign.sh --seconds 600 --jobs 4 \
  --runs js-afl-dict,js-nautilus,js-fuzzilli,qjs-fuzzilli \
  --parallel 1,2,4,5
```

The seeded Fuzzilli runs need a seed import of hours before their time
starts (see [Seeded runs](#seeded-runs)). Put them in their own campaign:

```bash
campaign/run-campaign.sh --seconds 21600 --jobs 4 \
  --runs js-fuzzilli-seeded,qjs-fuzzilli-seeded --parallel 1,4
```

## The runs

| Run | Tool | Target build | Grammar | Seeds |
|---|---|---|---|---|
| `js-afl-dict` | AFL++ | JerryScript v3.0.0 of the campaign image | dictionary of the JavaScript `.g4` grammar | the JavaScript seed set |
| `ruby-afl-dict` | AFL++ | mruby 4.0.0 of the campaign image | dictionary of `ruby.json` and the Ruby `.g4` grammar | the Ruby seed set |
| `qjs-afl-dict` | AFL++ | QuickJS `2788d71e` of the campaign image | dictionary of the JavaScript `.g4` grammar | the QuickJS seed set |
| `js-nautilus` | Nautilus | JerryScript v3.0.0, classic AFL instrumentation | `javascript_new.py` of Nautilus | none |
| `ruby-nautilus` | Nautilus | mruby 4.0.0, classic AFL instrumentation | `ruby_custom.py` of Nautilus | none |
| `qjs-nautilus` | Nautilus | QuickJS `2788d71e`, classic AFL instrumentation | `javascript_new.py` of Nautilus | none |
| `js-fuzzilli` | Fuzzilli | JerryScript v3.0.0 with the Fuzzilli patch | none (FuzzIL) | none |
| `js-fuzzilli-seeded` | Fuzzilli | JerryScript v3.0.0 with the Fuzzilli patch | none (FuzzIL) | the JavaScript seed set, compiled to FuzzIL |
| `qjs-fuzzilli` | Fuzzilli | QuickJS `2788d71e` with the Fuzzilli patch and our patch | none (FuzzIL) | none |
| `qjs-fuzzilli-seeded` | Fuzzilli | QuickJS `2788d71e` with the Fuzzilli patch and our patch | none (FuzzIL) | the QuickJS seed set, compiled to FuzzIL |

Fuzzilli has no Ruby support, so there is no `ruby-fuzzilli` run.

## Fair comparison

These rules come from the roadmap of the efficacy phase:

- All tools fuzz the same engine revision: JerryScript v3.0.0, mruby 4.0.0,
  and QuickJS `2788d71e`. Each target build starts from the source tarball
  of the campaign image, with the same SHA-256.
- Each tool runs in its documented setup. The sections below list each
  option that is not the default of the tool, and the reason.
- Each run has the same time, and the steps that prepare the seeds do not
  count as run time:
  - The time of an AFL++ run starts after its dry run, in which AFL++ runs
    each seed (about 11 minutes for the JavaScript seeds on a Ryzen 5
    3600X).
  - Before the first run, one parse on all CPUs of the container gives the
    mutator runs the trees of the JavaScript seeds (about 8 minutes).
  - The time of a seeded Fuzzilli run starts after the seed import and
    after its own import of the imported corpus. The report gives the
    import times.
- All seeded tools of a campaign get the same seeds. With `--seed-count N`,
  the mutator runs, the AFL++ runs with a dictionary, and the seeded
  Fuzzilli runs all start from the same subset (see
  [campaigns/README.md](campaigns/README.md#seed-subsets)). With
  `--seed-max-bytes N`, all of them also leave out the same seeds of more
  than `N` bytes (see
  [campaigns/README.md](campaigns/README.md#size-limit-of-a-seed)).
- The counts that a tool gives (the AFL++ edges, the coverage of Fuzzilli)
  do not compare between tools, because each tool has its own build. The
  comparison uses the coverage of a replay of each corpus through one
  source coverage build. So each run keeps its corpus as files (see
  [Corpus for the replay](#corpus-for-the-replay)).

Fuzzilli's JerryScript target names the revision `38e05b45`. This commit is
29 commits before v3.0.0 (`50200152`). Its patch changes only
`jerry-main/`, and it applies to v3.0.0 with no offset. So the Fuzzilli
build uses v3.0.0, as the other tools do. The image build checks that the
tarball holds the commit of the tag (`git get-tar-commit-id`).

## The image

`campaign/baselines/Dockerfile` makes the image of the baselines. It starts
from the campaign image of the same mutator commit, so it has the same AFL++,
target builds, seeds, and campaign tools. `run-campaign.sh` builds it when a
run of this start (of `--only`, or of the selection without `--only`) is a
Nautilus or Fuzzilli run, with the tag
`grammar-mutator-baselines:<commit>`. The AFL++ runs with a dictionary need
only the campaign image. To build the image only:

```bash
campaign/run-campaign.sh --build-only --runs js-fuzzilli --jobs 4
```

The image fetches each tool at a fixed commit from its public repository,
and checks the commit. The build has three stages:

1. Fuzzilli `ebad433f` with Swift 6.3.3 (the official image, pinned by its
   digest). `campaign/baselines/fuzzilli/Package.resolved` fixes the
   versions of the Swift packages. `--static-swift-stdlib` puts the Swift
   runtime in the programs, so the last stage needs no Swift toolchain.
2. Nautilus `90f92f5` with Rust 1.99.0 (rustup 1.29.3, pinned by its
   checksum). The stage starts from the Ubuntu image of the campaign image
   (`ubuntu:24.04` with the same digest), not from the campaign image. So
   Nautilus links the Python 3.12 of the last stage, and a new mutator
   commit does not build this stage again. `Cargo.lock` of Nautilus fixes
   the crates. It names the old version 0.3.0 of the Nautilus crates, so
   `cargo update --workspace` sets their version first. A check stops the
   build if another line changes. The Python bindings of Nautilus (pyo3
   0.18) know Python 3.11 at most, so the build sets
   `PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1`.
3. The image of the runs, from the campaign image. It adds:
   - Node.js (the Ubuntu package) and the packages of the JavaScript parser
     of Fuzzilli (`@babel/parser` and `protobufjs`) at the versions of
     `campaign/baselines/fuzzilli-parser/package-lock.json`;
   - the Fuzzilli builds of JerryScript and QuickJS;
   - the Nautilus builds of JerryScript, QuickJS, and mruby;
   - Nautilus, its `config.ron`, and its grammars.

The build checks each part:

- FuzzILTool compiles a small program.
- The REPRL check (`grammar_mutator.campaign.reprl check`) runs two
  scripts with the same global declarations in one process of each
  Fuzzilli build. Both must run with no error (see
  [Fuzzilli builds of the targets](#fuzzilli-builds-of-the-targets)).
- A short Fuzzilli run on each Fuzzilli build passes the start-up tests of
  Fuzzilli.
- The map of each Nautilus build is 64 KiB or smaller.
- The Nautilus generator reads both grammars.

On a Ryzen 5 3600X with 4 make jobs, the Fuzzilli stage takes about 7
minutes.

### Fuzzilli builds of the targets

As the `Targets/` folder of Fuzzilli says: the patch, then the build.

- JerryScript: `Targets/Jerryscript/Patches/jerryscript.patch`, then the
  options of `fuzzbuild.sh` with `CC=clang-18`, and `--toolchain=` as in
  the campaign builds of JerryScript.
- QuickJS: `Targets/QJS/Patches/*.patch`, then our patch
  `campaign/baselines/patches/qjs-reprl-new-context.patch`, then
  `make qjs` with `CC=clang-18`. The patch of Fuzzilli turns on the clang
  options and the coverage instrumentation. Link time optimization stays
  on, the default of the QuickJS makefile.

The patches add the REPRL interface and the edge coverage of Fuzzilli. The
image installs `libclang-rt-18-dev`, because clang links its runtime for
`-fsanitize-coverage`.

Our QuickJS patch fixes a problem of the QuickJS target of Fuzzilli at
commit ebad433f. Its REPRL loop runs all scripts of a process in one
context. So the global `const`, `let`, and `class` names of one Fuzzilli
program stay. The next program that declares the same name (Fuzzilli
names its variables `v0`, `v1`, and so on) fails:

```
SyntaxError: redeclaration of 'v0'
```

Then most programs fail. Fuzzilli also runs each new program again to
check its coverage, and this second run fails too. So the first 100
generated programs often give no corpus program, and Fuzzilli stops at its
start:

```
[Fuzzer] Initial corpus generation failed, corpus is still empty. Is the evaluator working correctly?
```

In a check of 2026-12-07, 8 of 10 starts of `FuzzilliCli --profile=qjs`
stopped in this way, with exit 255 after about 2 s. The correctness rate
was about 3%, and each valid program had "Aspect Intersection Nil". The
JerryScript target has no such problem, because its REPRL loop starts the
engine again for each script.

Our patch gives each script a new context of the same runtime. The new
context gets the same helpers (`print`, `console`, `scriptArgs`, and the
`std` and `os` modules) as the first context. Before the context goes
away, the loop runs all pending jobs, because a job of QuickJS keeps its
context with no reference count. Fuzzilli, QuickJS, and the patch of
Fuzzilli keep their pins.

### Nautilus builds of the targets

The fork server of Nautilus speaks the old AFL protocol, and it reads a
fixed map of 65,536 bytes. So Nautilus gets its own builds of the three
targets: the build options of the campaign image, with
`AFL_LLVM_INSTRUMENT=CLASSIC`. Nautilus starts a target with only its own
two variables (`__AFL_SHM_ID` and `ASAN_OPTIONS`). So the target command
starts with `campaign/baselines/old-forkserver.sh`, which sets
`AFL_OLD_FORKSERVER=1` and then runs the target.

## How each run works

An AFL++ or Nautilus run uses the target command of the campaign runs of
its language. The commands are `jerry shims.js @@`,
`qjs --script -I shims.js @@`, and `mruby @@`. With `--harness status`, an
AFL++ run with a dictionary uses the status harness of its target, as the
mixed runs do. So both runs fuzz the same program. The Nautilus runs do not
change.

### AFL++ with a dictionary

The module `grammar_mutator.grammar.afl_dict` writes the dictionary from the
literals of JSON grammars of the mutator builds. The dictionary of a target
is fixed: it does not follow the settings of the mutator runs, for example
`--ruby-grammar`. For JavaScript, it is the grammar that the `.g4` build
writes (`grammars/g4_grammar.json`). For Ruby, it is the union of
`grammars/ruby.json` and of the JSON grammar of the Ruby `.g4` build. A
mutator commit without the Ruby `.g4` grammar has no `.g4` build, so its
Ruby dictionary comes from `ruby.json` alone. The line
`dictionary_grammars` of `run.txt` names the grammars. A literal is a rule
symbol that is not a nonterminal of its grammar. Each different literal
that is not empty becomes one token, in its UTF-8 bytes:

```bash
uv run python -m grammar_mutator.grammar.afl_dict grammars/ruby.json \
  grammars/g4_grammar.json ruby.dict
```

The module follows the dictionary reader of AFL++. It writes one
`"value"` line for each token. It uses the escapes `\\` and `\"`, and
`\xNN` for each byte outside the printable ASCII range. AFL++ drops a
token above 128 bytes, so the module leaves it out and counts it.

At the pinned AFL++ commit, the deterministic stage is on by default, and
these runs keep it. With `--afl-dict-no-det`, these runs get `afl-fuzz -z`,
and the first two stages below do not run. AFL++ uses the tokens in three
stages (`src/afl-fuzz-one.c` of commit 3385f711):

- "user extras (over)" writes a token over the input at each position.
  With more than 256 tokens (`MAX_DET_EXTRAS`), it uses each token with a
  probability of 256/N at each position (line 1792).
- "user extras (insert)" inserts each token at each position (line 1849).
- The havoc stage picks a token at random from all tokens (lines 3493 and
  3516).

The JavaScript dictionary has 182 tokens, so the first stage uses all of
them. The Ruby dictionary has 1,295 tokens: 1,173 from `ruby.json`, 168
from the `.g4` grammar, and 46 in both. So the first stage uses about 20%
of them at each position. The 10-minute check of 2026-12-07 used the
dictionary of `ruby.json` alone.

The run is plain AFL++, with no custom mutator, on the target build of the
campaign:

```
afl-fuzz -i SEEDS -o OUT -V SECONDS -t MS -x grammar.dict -- TARGET
```

The options are those of the campaign runs, plus `-x`. `MS` is the value of
`--afl-timeout` (default: 1000). The result folder of the run holds
`grammar.dict`, and `run.txt` holds the token count (`dictionary_tokens`)
and the grammars (`dictionary_grammars`).

With `--token-dict`, the run gets a second dictionary, `names.dict`: the names
of the target from the strings of its status harness, and the standard
literal texts of its language (JavaScript only), as
`-x grammar.dict -x names.dict`. The mutator runs of the campaign get the same
texts as the setting `TOKEN_DICT`, so each fuzzer sees the same input. See
[Target dictionary](campaigns/README.md#target-dictionary). The line
`names_dictionary_texts` of `run.txt` holds the number of texts. The grammar
dictionary and `names.dict` can hold the same text. AFL++ keeps both.

### Nautilus

```
fuzzer -c /opt/nautilus/config.ron -g GRAMMAR -o WORKDIR -- old-forkserver.sh TARGET
```

The command sets only the paths: the grammar, the work folder, and the
target. All other settings are those of `config.ron` of Nautilus:

- 1 thread;
- a time limit of 200 ms for each run;
- a bitmap of 65,536 bytes;
- trees of at most 1,000 nodes;
- 100 generated inputs at the start of each round.

Nautilus keeps its input file in `TMPDIR`, which the run sets to the tmpfs
of the run. Nautilus takes no seeds.

Nautilus has no time limit. The run step
(`grammar_mutator.campaign.baselines run`) stops it with SIGINT after the
time of the run. Nautilus writes its queue to `WORKDIR/outputs/queue`, the
crashes to `outputs/signaled`, and the time-outs to `outputs/timeout`. The
collect step reads the last status screen of Nautilus for the execution
count.

### Fuzzilli

```
FuzzilliCli --profile=PROFILE --storagePath=STORAGE [--resume] TARGET
```

`PROFILE` is `jerryscript` or `qjs`. All other settings are the defaults of
Fuzzilli and of its profile. For example, Fuzzilli runs 1 job with the
mutation engine and the basic corpus. The time limit of the profile is
250 ms. The options that are not defaults:

- `--storagePath`: Fuzzilli writes its corpus, its crashes, and its
  settings there. Without it, Fuzzilli keeps no corpus for the replay.
- `--resume` (seeded runs, and a run that continues after a stop): Fuzzilli
  first imports the corpus in the storage folder. For a seeded run, this
  corpus is a copy of the seed import (see below).

The run step stops Fuzzilli with SIGINT at the end of the time. `stdbuf -oL`
makes Fuzzilli write each output line at once.

#### Seeded runs

A seeded run gets the seeds through the JavaScript compiler of Fuzzilli.
The campaign does two steps before the first run:

1. The seed compile, once for each campaign. The step
   `grammar_mutator.campaign.baselines compile` compiles each JavaScript
   seed with `FuzzILTool --compile`, which runs the Babel parser of
   Fuzzilli in Node.js. A campaign runs a seed after `shims.js`, so the
   compiled program is `shims.js` and then the seed. A seed that the
   compiler cannot read is left out; `compile.tsv` in the work folder names
   each such seed and the reason. The compile reads the JavaScript seeds
   and the QuickJS seeds, so one compile serves both targets. (The
   QuickJS seeds are a part of the JavaScript seeds, but with
   `--seed-count` or `--seed-max-bytes` the two subsets can differ.)
2. The seed import, once for each target:

   ```
   FuzzilliCli --profile=PROFILE --storagePath=IMPORT --importCorpus=PROGRAMS
     --corpusImportMode=MODE --shutdownAfterImport --jobs=N --parallelImport TARGET
   ```

   The default import mode of Fuzzilli keeps the programs that find new
   coverage and minimizes them, so that the corpus holds small programs.
   The minimization needs many executions, so the import uses all CPUs of
   the container (`N`, the parallel import of Fuzzilli). It runs only once
   for each target. The import time is not run time. The step stops the
   campaign if the import takes more than 24 hours. The parallel import
   keeps its programs in the import workers until the end, so a stopped
   import keeps no program.

Before the import, the step `grammar_mutator.campaign.baselines select`
picks the programs of the seeds of the target. It leaves out each program
with more than 10,000 FuzzIL instructions (`--fuzzilli-max-instructions N`
sets another limit; `0` turns it off). There are two reasons:

- A FuzzIL program can have at most 65,535 instructions (the index of an
  instruction is a 16-bit number). One round of Fuzzilli does 5 mutations
  in a row, and each can append a whole corpus program (the combine
  mutator). So a corpus program must stay below 65,535 / 6 instructions.
  A release build of Fuzzilli does not check this limit: above it,
  Fuzzilli stops with SIGILL (a trap in `Code.append`, with no message).
- The minimization of the default mode takes much longer for a large
  program, and the import waits for its slowest program.

The limit leaves out 42 of the 5,254 compiled JavaScript seed programs
(0.8%). The largest compiled seed programs have 60,581, 60,000, 57,867, and
40,005 instructions; half of the programs have at most 810.

`--fuzzilli-seed-sample N` imports only the programs of a fixed sample of
`N` seeds of each target. The sample follows the rule of the validity
check, with the random seed 1. Use it for a quick check of the default
mode. It cannot go with `--seed-count` or `--seed-max-bytes`: with a seed
subset, the import takes all programs of the subset, so that each seeded
tool gets the same seeds.

Each seeded run then starts from a copy of the imported corpus (`--resume`).
Fuzzilli imports it again with no minimization, which takes seconds to
minutes. The time of the run starts at the log line `Corpus import after
resume took ...` of Fuzzilli. So this import does not count as run time
either.

`run-campaign.sh --fuzzilli-import-mode MODE` selects another import mode
of Fuzzilli for the seed import:

- `unminimized`: keep the programs with new coverage, with no minimization;
- `full`: keep all programs that run with no error.

Both take minutes, not hours. A quick check can use them, but the
comparison uses the default mode. The report notes another mode. These
modes keep the whole programs of the seeds (`shims.js` and the seed), so
the size limit is important for them. In the first 10-minute check of
2026-12-07 (no size limit), `js-fuzzilli-seeded` with `unminimized`
stopped with SIGILL after 499 s. Its imported corpus held programs of
60,581 and 25,851 instructions.

#### CPUs of the seeded runs

The seed compile and the seed import have fixed time limits. So a campaign
with a seeded Fuzzilli run needs a number of CPUs in its container. The
step `grammar_mutator.campaign.baselines check-cpus` stops the campaign at
its start, before any work, if the container has fewer CPUs. The check
runs only if a run of this start (of `--only`) is a seeded run:

| Step | Cost (measured) | Time limit | Fewest CPUs |
|---|---|---|---|
| Seed compile (5,574 seeds) | about 4,000 CPU seconds | 1 hour | 2 |
| Default seed import of all seeds | about 15 CPU hours (JerryScript) and 30 CPU hours (QuickJS); at most 6.6 and 17.7 hours on 4 CPUs | 24 hours for each target | 4 |
| Default seed import of a sample, or an import with no minimization | minutes (a sample of 300 seeds: up to 1 hour) | 24 hours | 2 (for the compile) |

A stopped parallel import keeps no program, so an import must end in its
limit. The limit of 24 hours holds the upper estimate of the QuickJS import
on 4 CPUs (17.7 hours) with a margin of more than 25%. A test checks this
relation (`DEFAULT_IMPORT_UPPER_HOURS` in `baselines.py`).

#### Cost of the default seed import

Checks on 2026-12-07 measured the default import on a fixed sample of 300
seeds of each target (`--fuzzilli-seed-sample 300`). They used 4 import
jobs on 4 CPUs of a Ryzen 5 3600X. The worker time adds up the busy import
workers of each minute (the "Connected nodes" of the statistics of
Fuzzilli):

| Target | Programs (300 seeds) | Kept | Import time | Worker time | Worker time for each program |
|---|---|---|---|---|---|
| JerryScript | 277 | 255 | 1,259 s | 47 minutes | 10.2 s |
| QuickJS | 285 | 259 | 3,572 s | 101 minutes | 21.3 s |

In both imports, a few slow programs kept one worker busy at the end. The
QuickJS import had one busy worker for its last 38 minutes. The estimates
for the full seed sets on 4 CPUs:

| Target | Programs | From the worker time | From the import time (upper) |
|---|---|---|---|
| JerryScript | 5,212 | 15 CPU hours, about 3.7 hours | 6.6 hours |
| QuickJS | 5,088 | 30 CPU hours, about 7.5 hours | 17.7 hours |

The upper estimate puts the slow programs one after another, as in a
sample; in the full set, the 4 workers share them. With no size limit, one
program of 60,000 instructions in the JerryScript sample was still in its
minimization after 51 minutes.

An earlier QuickJS measurement (285 programs, 161 kept, 1,778 s) is not
valid. It used the QuickJS Fuzzilli build before our patch, in which most
runs failed.

The default import of the full seed sets has not run yet. The first
scoreboard round does it. Plan the round so that the imports run once,
before the runs of all repetitions. One campaign imports the seeds once
for each target, before its first run. So give the repetitions to one
campaign with `--repeat N`: each repeat of a seeded run starts from a copy
of the same import. A second campaign imports the seeds again.

## Result files

A Nautilus or Fuzzilli run has no AFL++ files. The collect step
(`grammar_mutator.campaign.baselines collect`) adds these lines to its
`run.txt`:

| Key | Value |
|---|---|
| `tool` | `nautilus` or `fuzzilli` (`afl++` for an AFL++ run with a dictionary) |
| `stop` | why the run stopped: `deadline` (the time ran out), `signal`, `exit` (the tool stopped), `start-limit`, or `no-start` (the tool stopped before the end of the import) |
| `import_seconds` | the time from the start of the run to the end of its import of the imported corpus (seeded Fuzzilli runs) |
| `fuzz_seconds` | the run time after the import |
| `execs` | all executions of the tool, also those of the import |
| `corpus` | the number of corpus files for the replay |
| `crashes` | the crash files that the tool kept (Fuzzilli: the unique crashes) |
| `crashes_total` | the crashes that the tool counted |
| `timeouts` | the time-outs (Fuzzilli: its count; Nautilus: its time-out files) |
| `tool_coverage`, `correctness_rate`, `timeout_rate`, `tool_corpus`, `interesting_samples` | the values of the last statistics of Fuzzilli |
| `tool_import_seconds` | the import time that Fuzzilli logs at the start of a seeded run (`Corpus import after resume took ...`) |
| `seeds_compiled`, `compile_seconds` | the compiled seeds of the target, and the time of the seed compile (seeded Fuzzilli runs) |
| `seeds_imported`, `seed_import_seconds`, `fuzzilli_import_mode` | the programs that the seed import kept, its time, and its import mode (seeded Fuzzilli runs) |
| `tool_queue`, `tool_chunks`, `asan_crashes` | the values of the last status screen of Nautilus |

Each run folder also has `stats.txt`, the last statistics of the tool. A
failed run also has `tool-end.txt`, the end of the output of the tool.

### Resumed runs

`run-campaign.sh --resume` continues a stopped campaign (see
[campaigns/README.md](campaigns/README.md#resume-a-stopped-campaign)). The
run step writes `times.txt` every 30 s while the tool runs (`stop:
running`). So after a stop without warning, the resume knows the fuzz time
of the stopped session, minus at most 30 s.

- A stopped Fuzzilli run continues from its storage folder with
  `--resume`, for the time that is left. Fuzzilli imports its corpus again
  first, and the time counts from the end of this import. The crash files
  stay in the storage folder. A stop during this import leaves
  `storage/old_corpus`, which Fuzzilli refuses. So the next resume moves
  these programs back to `storage/corpus`.
- A stopped Nautilus run starts again for the time that is left, because
  Nautilus cannot continue a session. The stopped session i first moves to
  `workdir-<i>`, with its corpus and its crash files, as AFL++ keeps
  `crashes.<time>`.

The files of each stopped session stay as `times-<i>.txt`, `tool-<i>.log`,
and `run-<i>.log`. The collect step adds the line `sessions` (the number of
sessions). Over all sessions, it adds up `import_seconds`, `fuzz_seconds`,
`execs`, `crashes_total`, `asan_crashes`, `timeouts`, and
`interesting_samples`. The crash files, the time-out files, and the corpus
of all Nautilus sessions count, and `queue.tar.gz` holds the corpus files of
all sessions. A file of session i has the prefix `s<i>-` there. The other
values are of the last session. The
campaign report shows these runs in the table "Other fuzzers". The AFL++
runs with a dictionary are AFL++ runs, so they are in the tables of the
AFL++ runs.

## Corpus for the replay

Each `run.txt` has the line `corpus_path`: the corpus folder of the run in
the Docker volume, relative to its root.

| Tool | Corpus folder |
|---|---|
| AFL++ (mutator and dictionary runs) | `runs/<UTC time>/<run>/default/queue`, as AFL++ writes it |
| Nautilus | `runs/<UTC time>/<run>/workdir/outputs/queue` (a resumed run also has `workdir-<i>/outputs/queue`) |
| Fuzzilli | `runs/<UTC time>/<run>/corpus`: links to the JavaScript files of the corpus of Fuzzilli (`storage/corpus/*.js`) |

Fuzzilli writes each corpus program as JavaScript, lifted from FuzzIL. So
all corpus files run in the targets of the campaign with the target
commands above.

The collect step also writes the corpus files to `queue.tar.gz` in the
result folder of the run (members `queue/<name>`). An AFL++ run keeps its
queue in the same way. So `run-campaign.sh --replay` replays the Nautilus
and Fuzzilli runs on the coverage builds, with the command of the campaign
target (see [campaigns/README.md](campaigns/README.md#replay-the-queues)).

## Limits

- The QuickJS Fuzzilli build has our patch on top of the patch of
  Fuzzilli (a new context for each script). A new context costs about
  0.18 ms for each execution. The runtime still stays from one script to
  the next, for example its atoms and shapes.
- Both Fuzzilli patches (JerryScript and QuickJS) open a new FILE for each
  `fuzzilli('FUZZILLI_PRINT', ...)` call and do not close it. Fuzzilli
  starts the target again after 1,000 executions, so the leak stays
  small. Our patch does not change this.
- The JavaScript compiler of Fuzzilli does not read all JavaScript. A seed
  that it cannot read does not reach the seeded runs.
- The executions of a seeded Fuzzilli run include the executions of its
  import of the imported corpus. The report divides them by the import
  time plus the run time.
- The seed import in the default mode takes hours (see
  [Cost of the default seed import](#cost-of-the-default-seed-import)), and
  all runs of the campaign wait for it. Put the seeded Fuzzilli runs in
  their own campaign.
- The size limit leaves out the largest seed programs (0.8% of the
  JavaScript seeds), so the seeded runs do not get all seeds.
- The seed import and the seeded runs find the end of an import from a log
  line of Fuzzilli. A new Fuzzilli release that changes these lines stops
  the import or the run with `stop: no-start` or `stop: start-limit`.
- The Nautilus builds and the Fuzzilli builds have another instrumentation
  than the campaign builds. So their speed can differ a little. Only the
  replay gives coverage that compares.
- The Fuzzilli build of QuickJS keeps link time optimization (the QuickJS
  default); the campaign build turns it off for AFL++.
- The Nautilus grammars are small. They make programs with few kinds of
  statements, and they take no seeds by design.
- The image has the rustup checksum for aarch64, but only an x86_64 build
  has run.
