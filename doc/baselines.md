# Other fuzzers

The smoke campaign can run three other fuzzers next to the mutator:
Fuzzilli, Nautilus, and AFL++ with a dictionary of the grammar. They are the
baselines of the [comparison of the tools](campaigns/README.md#compare-the-tools).
This page tells how the campaign builds and runs each one, and which options
it uses.

No baseline run is in the default runs. Select the runs with `--runs`:

```bash
campaign/run-campaign.sh --seconds 600 --jobs 4 \
  --runs js-afl-dict,js-nautilus,js-fuzzilli,qjs-fuzzilli \
  --parallel 1,2,4,5
```

The seeded Fuzzilli runs import the seeds for hours before their time starts
(see [Seeded runs](#seeded-runs)). Put them in their own campaign:

```bash
campaign/run-campaign.sh --seconds 21600 --jobs 4 \
  --runs js-fuzzilli-seeded,qjs-fuzzilli-seeded --parallel 1,4
```

The `v8-fuzzilli` run needs the V8 image of the bug lane (see
[v8.md](v8.md)), which holds d8 of Fuzzilli:

```bash
campaign/run-campaign.sh --seconds 86400 --runs v8-fuzzilli --repeat 8 \
  --parallel 0,1,2,3,4,5,6,7 --v8-image grammar-mutator-v8:REVISION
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
| `v8-fuzzilli` | Fuzzilli | d8 of `--v8-image` (`d8-fuzzilli`, the V8 commit of the bug lane) | none (FuzzIL) | none |

Fuzzilli has no Ruby support, so there is no `ruby-fuzzilli` run.

## Fair comparison

![The fair setup](images/baselines-setup.svg)

- All tools fuzz the same engine revision: JerryScript v3.0.0, mruby 4.0.0,
  and QuickJS `2788d71e`. Each target build starts from the source tarball
  of the campaign image, with the same SHA-256. For V8, all builds of one
  `--v8-image` come from one V8 checkout at one commit.
- Each tool runs in its documented setup. The sections below give each
  option that is not the default of the tool, and its reason.
- Each run has the same time, and the steps that prepare the seeds do not
  count. The time of an AFL++ run starts after its dry run. The time of a
  seeded Fuzzilli run starts after its corpus import. The tree parse of the
  JavaScript seeds runs once, before the first run.
- All seeded tools of a campaign get the same seeds, also with a
  [seed subset or a size limit](campaigns/README.md#seed-subsets).
- The counts of a tool (the AFL++ edges, the coverage of Fuzzilli) do not
  compare, because each tool has its own build. So each run keeps its corpus
  as files, and one [coverage build](coverage.md) replays each corpus.

The JerryScript patch of Fuzzilli names an older revision, but it applies to
v3.0.0 with no offset. So the Fuzzilli build uses v3.0.0, as the other tools
do.

## The image

`campaign/baselines/Dockerfile` makes the image of the other fuzzers. It
starts from the campaign image of the same mutator commit, so it has the
same AFL++, targets, seeds, and campaign tools. `run-campaign.sh` builds it
as `grammar-mutator-baselines:<commit>` when a selected run is a Nautilus or
Fuzzilli run. The AFL++ runs with a dictionary need only the campaign image.
To build the image only:

```bash
campaign/run-campaign.sh --build-only --runs js-fuzzilli --jobs 4
```

The image pins Fuzzilli `ebad433f` (Swift 6.3.3) and Nautilus `90f92f5`
(Rust 1.99.0).

### Fuzzilli builds of the targets

Each build applies the patch of the `Targets/` folder of Fuzzilli, and then
builds with `CC=clang-18`. The patches add the REPRL interface and the edge
coverage of Fuzzilli.

- JerryScript: `Targets/Jerryscript/Patches/jerryscript.patch`, then the
  options of `fuzzbuild.sh`, with `--toolchain=` as in the campaign builds.
- QuickJS: `Targets/QJS/Patches/*.patch`, then our patch
  `campaign/baselines/patches/qjs-reprl-new-context.patch`, then `make qjs`.
  Link time optimization stays on, the default of QuickJS.

The REPRL loop of the QuickJS target of Fuzzilli runs all scripts of a
process in one context. So the global `const`, `let`, and `class` names of
one program stay. The next program with the same name (for example `v0`)
fails with a redeclaration error. Then Fuzzilli often stops at its start
(`Initial corpus generation failed`). For each script, our patch makes a
new context of the same runtime with `JS_NewCustomContext(rt)`, and adds the
helpers with `js_std_add_helpers`. Before the context goes away, the loop
runs all pending jobs, because a job keeps its context with no reference
count. The JerryScript target starts its engine again for each script, so it
has no such problem.

V8 needs no patch: d8 has the REPRL interface and the coverage of Fuzzilli
when its build has `v8_fuzzilli=true`. The V8 build script makes this d8
with the options of `Targets/V8/fuzzbuild.sh`, at the V8 commit of the other
V8 builds (`d8-fuzzilli`, see [v8.md](v8.md)). The image of the other
fuzzers takes only d8 and `REVISION` from `--v8-image`, in
`/opt/fuzzilli-targets/v8/`. d8 gets the REPRL check and the short Fuzzilli
run of the other targets. `versions.txt` records the V8 commit
(`fuzzilli_v8`). Fuzzilli gives d8 the flags of its `v8` profile, so
`--v8-flags` is only for the `v8-status` runs.

### Nautilus builds of the targets

The fork server of Nautilus speaks the old AFL protocol, and it reads a
fixed map of 65,536 bytes. So Nautilus gets its own builds of the three
targets: the build options of the campaign image, with
`AFL_LLVM_INSTRUMENT=CLASSIC`. Nautilus starts a target with only two
variables of its own. So the target command starts with
`campaign/baselines/old-forkserver.sh`, which sets `AFL_OLD_FORKSERVER=1`.

## How each run works

An AFL++ or Nautilus run uses the target command of the campaign runs of its
language: `jerry shims.js @@`, `qjs --script -I shims.js @@`, or `mruby @@`.
With `--harness status`, an AFL++ run with a dictionary uses the status
harness of its target, as the mixed runs do. The Nautilus runs do not
change.

### AFL++ with a dictionary

The run is plain AFL++, with no custom mutator, on the target build of the
campaign:

```
afl-fuzz -i SEEDS -o OUT -V SECONDS -t MS -x grammar.dict -- TARGET
```

The options are those of the campaign runs, plus `-x`. `MS` is the value of
`--afl-timeout` (default: 1000). The module
`grammar_mutator.grammar.afl_dict` writes the dictionary from the literals
of the JSON grammars of the mutator builds:

```bash
uv run python -m grammar_mutator.grammar.afl_dict grammars/ruby.json \
  grammars/g4_grammar.json ruby.dict
```

For JavaScript, the grammar is the JSON grammar of the `.g4` build
(`grammars/g4_grammar.json`). For Ruby, it is the union of
`grammars/ruby.json` and the JSON grammar of the Ruby `.g4` build. The
dictionary does not follow `--ruby-grammar`. Each different literal of the
grammars becomes one token. The module writes one `"value"` line for each
token, with the escapes `\\`, `\"`, and `\xNN`. AFL++ drops a token above
128 bytes, so the module leaves it out.

At the pinned AFL++ commit, the deterministic stage is on by default, and
these runs keep it. So AFL++ writes each token over the input and inserts it
at each position, and havoc picks tokens at random. With more than 256
tokens, as in the Ruby dictionary, AFL++ writes each token over the input
with a chance of 256/N at each position. `--afl-dict-no-det` gives these
runs `afl-fuzz -z`, with no deterministic stage.

With `--token-dict`, a run also gets `names.dict` of the target as a second
`-x` (see [Target dictionary](campaigns/README.md#target-dictionary)). The
result folder of the run holds `grammar.dict`. `run.txt` gets
`dictionary_tokens` (the token count), `dictionary_grammars`, and
`names_dictionary_texts`.

### Nautilus

```
fuzzer -c /opt/nautilus/config.ron -g GRAMMAR -o WORKDIR -- old-forkserver.sh TARGET
```

The command sets only the paths. All other settings are those of
`config.ron` of Nautilus:

- 1 thread, and a time limit of 200 ms for each run;
- a bitmap of 65,536 bytes;
- trees of at most 1,000 nodes;
- 100 generated inputs at the start of each round.

Nautilus takes no seeds. It keeps its input file in `TMPDIR`, the tmpfs of
the run.

Nautilus has no time limit, so the run step
(`grammar_mutator.campaign.baselines run`) stops it with SIGINT at the end
of the time. Nautilus writes its queue to `WORKDIR/outputs/queue`, the
crashes to `outputs/signaled`, and the timeouts to `outputs/timeout`.

### Fuzzilli

```
FuzzilliCli --profile=PROFILE --storagePath=STORAGE [--resume] TARGET
```

`PROFILE` is `jerryscript`, `qjs`, or `v8`. All other settings are the
defaults of Fuzzilli and of its profile, for example 1 job and the mutation
engine. The time limit of the `jerryscript` and `qjs` profiles is 250 ms.
The `v8` profile measures its time limit at the start, in the range 300 to
900 ms (the AFL++ runs have 1000 ms). The options that are not defaults:

- `--storagePath`: Fuzzilli writes its corpus, its crashes, and its settings
  there. Without it, Fuzzilli keeps no corpus for the replay.
- `--resume` (a seeded run, or a run that continues after a stop): Fuzzilli
  first imports the corpus of the storage folder.

The run step stops Fuzzilli with SIGINT at the end of the time. `stdbuf -oL`
makes Fuzzilli write each output line at once, so that the run step sees
the end of the import.

#### Seeded runs

A seeded run gets the seeds through the JavaScript compiler of Fuzzilli.
The campaign does these steps before the first run:

1. The seed compile, once for each campaign.
   `grammar_mutator.campaign.baselines compile` compiles each JavaScript and
   QuickJS seed with `FuzzILTool --compile`, which runs the Babel parser of
   Fuzzilli in Node.js. A campaign runs a seed after `shims.js`, so the
   program is `shims.js` and then the seed. `compile.tsv` names each seed
   that the compiler cannot read, with the reason.
2. The selection, once for each target.
   `grammar_mutator.campaign.baselines select` picks the programs of the
   seeds of the target. It leaves out each program with more than 10,000
   FuzzIL instructions (`--fuzzilli-max-instructions N`; `0` turns the limit
   off).
3. The seed import, once for each target, on all CPUs of the container:

   ```
   FuzzilliCli --profile=PROFILE --storagePath=IMPORT --importCorpus=PROGRAMS
     --corpusImportMode=MODE --shutdownAfterImport --jobs=N --parallelImport TARGET
   ```

   The default import mode keeps the programs that find new coverage, and
   minimizes them. The minimization needs many executions, so the import
   takes hours. The campaign stops if an import takes more than 24 hours. A
   stopped parallel import keeps no program.
4. Each seeded run starts from a copy of the imported corpus (`--resume`).
   Fuzzilli imports it again with no minimization. The time of the run
   starts at the log line `Corpus import after resume took ...`.

A FuzzIL program can have at most 65,535 instructions. One round of
Fuzzilli does 5 mutations, and each can append a whole corpus program. So a
corpus program must stay below 65,535 / 6 instructions, and the default
limit is 10,000. Above 65,535, a release build of Fuzzilli stops with SIGILL
and no message.

`--fuzzilli-seed-sample N` imports only the programs of a fixed sample of
`N` seeds of each target, with the sample rule of the validity check. Use it
for a quick check of the default mode. `--fuzzilli-import-mode MODE` selects
another import mode for a quick check:

- `unminimized`: keep the programs with new coverage, with no minimization.
- `full`: keep all programs that run with no error.

Both take minutes, not hours. The comparison uses the default mode, and the
report notes another mode.

#### CPUs of the seeded runs

The seed compile (1 hour) and each seed import (24 hours) have fixed time
limits. So `grammar_mutator.campaign.baselines check-cpus` stops a campaign
with a seeded run at its start if the container has too few CPUs. The
compile needs 2 CPUs, and the default import of all seeds needs 4.

A campaign imports the seeds once for each target, before its first run. So
give the repetitions to one campaign with `--repeat N`: each repeat of a
seeded run starts from a copy of the same import.

## Result files

A Nautilus or Fuzzilli run has no AFL++ files. The collect step
(`grammar_mutator.campaign.baselines collect`) adds these lines to its
`run.txt`:

| Key | Value |
|---|---|
| `tool` | `nautilus` or `fuzzilli` (`afl++` for an AFL++ run with a dictionary) |
| `stop` | How the run ended. `deadline`: the time ran out. `signal`: the run step got SIGINT or SIGTERM. `exit`: the tool stopped. `start-limit`: the import took too long. `no-start`: the tool stopped in the import. |
| `import_seconds`, `fuzz_seconds` | the import time at the start of the run, and the run time after it |
| `execs` | all executions, also those of the import |
| `corpus` | the corpus files for the replay |
| `crashes` | the crash files (Fuzzilli: the unique crashes) |
| `timeouts` | the timeouts (Fuzzilli: its count; Nautilus: its timeout files) |
| `crashes_total` | the crashes that the tool counted |
| `tool_coverage`, `correctness_rate`, `timeout_rate`, `tool_corpus`, `interesting_samples` | the last statistics of Fuzzilli |
| `tool_import_seconds` | the import time that Fuzzilli logs |
| `seeds_compiled`, `compile_seconds` | the seed compile (seeded runs) |
| `seeds_imported`, `seed_import_seconds`, `fuzzilli_import_mode` | the seed import (seeded runs) |
| `tool_queue`, `tool_chunks`, `asan_crashes` | the last status screen of Nautilus |

Each run folder also has `stats.txt`, the last statistics of the tool. A
failed run also has `tool-end.txt`, the end of the output of the tool. The
campaign report shows these runs in the table "Other fuzzers". The AFL++
runs with a dictionary are in the tables of the AFL++ runs.

### Resumed runs

`run-campaign.sh --resume` continues a stopped campaign (see
[Resume a stopped campaign](campaigns/README.md#resume-a-stopped-campaign)).
While the tool runs, the run step writes `times.txt` every 30 s. So the
resume knows the fuzz time of a stopped session, minus at most 30 s.

- A stopped Fuzzilli run continues from its storage folder with `--resume`,
  for the time that is left. The time counts from the end of its import.
- A stopped Nautilus run starts again for the time that is left, because
  Nautilus cannot continue a session. The stopped session `i` moves to
  `workdir-<i>`, and a file of its corpus gets the prefix `s<i>-` in
  `queue.tar.gz`.

The collect step adds the line `sessions`. The counts and the times add up
over all sessions. The rates, the coverage, and the corpus size of the tool
are those of the last session.

## Corpus for the replay

Each `run.txt` has the line `corpus_path`: the corpus folder of the run in
the Docker volume, relative to its root.

| Tool | Corpus folder |
|---|---|
| AFL++ (mutator and dictionary runs) | `runs/<UTC time>/<run>/default/queue`, as AFL++ writes it |
| Nautilus | `runs/<UTC time>/<run>/workdir/outputs/queue` (a resumed run also has `workdir-<i>/outputs/queue`) |
| Fuzzilli | `runs/<UTC time>/<run>/corpus`: links to the JavaScript files of the corpus of Fuzzilli (`storage/corpus/*.js`) |

Fuzzilli writes each corpus program as JavaScript, lifted from FuzzIL. So
all corpus files run in the targets with the target commands above. The
collect step writes the corpus files to `queue.tar.gz` in the result folder
of the run (members `queue/<name>`), as an AFL++ run keeps its queue. An
empty corpus gives no archive. So `--replay` replays these runs as it
replays the AFL++ runs (see [Replay a Campaign](coverage.md#replay-a-campaign)).

## Limits

- The JavaScript compiler of Fuzzilli does not read all JavaScript, and the
  instruction limit leaves out the largest programs. So the seeded runs do
  not get all seeds.
- The Nautilus and Fuzzilli builds have another instrumentation than the
  campaign builds, so their speed can differ a little. The Fuzzilli build of
  QuickJS also keeps link time optimization.
- The Nautilus grammars are small, so their programs have few kinds of
  statements.
