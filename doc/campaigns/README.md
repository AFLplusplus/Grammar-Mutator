# Smoke campaign results

This folder holds the results of the smoke campaign. A smoke campaign runs
real `afl-fuzz` runs with the mutator. A result is a comparison point for a
later change.

A campaign is a quick engineering check. By default, it does one run for each
setup, so it gives no statistics over many trials. A small difference between two
results can be noise.

## What a campaign runs

The campaign runs four runs. By default, the runs go one after another. With
`--parallel`, they go at the same time (see
[Run the runs at the same time](#run-the-runs-at-the-same-time)).

| Run | Target | Grammar | Mode |
|---|---|---|---|
| `js-custom` | JerryScript v3.0.0 | JavaScript `.g4` | `AFL_CUSTOM_MUTATOR_ONLY=1` |
| `js-mixed` | JerryScript v3.0.0 | JavaScript `.g4` | the custom mutator and the AFL++ stages |
| `ruby-custom` | mruby 4.0.0 | Ruby `.g4` | `AFL_CUSTOM_MUTATOR_ONLY=1` |
| `ruby-mixed` | mruby 4.0.0 | Ruby `.g4` | the custom mutator and the AFL++ stages |

`js-status` is an extra run. It is not in the default runs. It is like
`js-custom`, but its target is the sample harness
`campaign/harness/jerry-status.c` (JerryScript v3.0.0 with line information).
The harness runs the same files as `jerry` and reports the result of each run
to the mutator (see [../harness-status.md](../harness-status.md)). The report
then shows the harness results of the run. Select it with
`--runs js-status`, for example next to `js-custom`. The harness starts the
fork server of AFL++ after the engine start and after `shims.js`. A run then
does only the work of its own test file (see
[../harness-status.md](../harness-status.md#deferred-start)). `ruby-status`
does the same after the engine start. The harness comes from
the working tree, also for an older mutator commit. A mutator commit without
the status channel (before release 1.6.0) gives no harness results.

`ruby-status` is the same extra run for mruby. It is like `ruby-custom`, but
its target is the sample harness `campaign/harness/mruby-status.c` (mruby
4.0.0). The harness runs the file as `mruby` runs it, and reports a parse
error, an exception, or no error. The two status runs are custom-only runs.
So a test of a mutator change can read the validity of each stage from them
(see the [statistics file](../statistics-file.md#results-for-each-stage)).
It reads this validity next to the edges and the executions per second. For
each run with a reporting harness, the report shows the harness results and
a table of the validity of each stage.

A check ran 1,000 outputs of the `outputs` mode (40 JavaScript seeds). For 997
outputs, the harness gave the same result class as the validity module
(`grammar_mutator.campaign.validity`) gave from the output of `jerry`. Two
outputs stopped the engine with a fatal error, so the harness gave no report.
One thrown value had no error type.
[chunk-store-performance.md](../chunk-store-performance.md#fuzzing-campaigns)
gives the result shares of a 1-hour `js-status` run.

`qjs-custom`, `qjs-mixed`, and `qjs-status` are three more extra runs. They
are the JavaScript runs on QuickJS 2021-03-27 (commit `2788d71e`, the
revision of the QuickJS target of Fuzzilli), with the same mutator build.
The target is `qjs --script -I shims.js @@`. `qjs` runs only its first file
argument, so `shims.js` comes with `-I`. `--script` turns off the module
detection of `qjs`. `qjs-status` is like `qjs-custom` (with
`AFL_CUSTOM_MUTATOR_ONLY=1`), but its target is the sample harness
`campaign/harness/qjs-status.c` (see
[../harness-status.md](../harness-status.md#quickjs)). It is a custom-only
run, as the other status runs. Select them with `--runs`, for example
`--runs qjs-custom,qjs-status`. QuickJS is a held-out
target: use it to check a change, not to tune one.

The campaign can also run the other fuzzers: Fuzzilli, Nautilus, and AFL++
with a dictionary of the grammar. These runs are not in the default runs.
See [../baselines.md](../baselines.md).

| Run | Tool | Target |
|---|---|---|
| `js-afl-dict`, `ruby-afl-dict`, `qjs-afl-dict` | AFL++ with `-x`, no custom mutator | the target builds of the campaign |
| `js-nautilus`, `ruby-nautilus`, `qjs-nautilus` | Nautilus with its own grammars | builds with the classic AFL instrumentation |
| `js-fuzzilli`, `qjs-fuzzilli` | Fuzzilli, no seeds | builds with the Fuzzilli patches (QuickJS: also our patch, a new context for each script) |
| `js-fuzzilli-seeded`, `qjs-fuzzilli-seeded` | Fuzzilli with the seeds, compiled to FuzzIL | builds with the Fuzzilli patches (QuickJS: also our patch) |

A Nautilus or Fuzzilli run needs a second image,
`campaign/baselines/Dockerfile`. The script builds it from the campaign
image when a run of this start needs it: a run of `--only`, or of the
selection without `--only`. The table "Other fuzzers" of the report
shows the Nautilus and Fuzzilli runs. The AFL++ runs with a dictionary are
in the tables of the AFL++ runs.

Each run fuzzes for 4 hours by default, so a full campaign takes 16 hours, or
4 hours with `--parallel`.
Before the time starts, the campaign parses the JavaScript seeds into trees
once, and AFL++ runs each seed a few times (the dry run). For the JavaScript
seeds, each step takes about 5 minutes on an Apple M4. On a Ryzen 5 3600X,
the parse takes about 8 minutes and the dry run about 11 minutes. Each run
uses `-t 1000` (`--afl-timeout`) and `GRAMMAR_MUTATOR_STATS_SECONDS=60` (see
[../statistics-file.md](../statistics-file.md)). AFL++ and the mutator use their
defaults for all other settings. At the pinned AFL++ commit, the defaults
include the deterministic stage of AFL++, so the mixed runs also have the
`flip`, `arith`, and `int` stages. `AFL_CUSTOM_MUTATOR_ONLY` turns this
stage off in the custom runs. `--mixed-no-det` turns it off in the mixed
runs (`afl-fuzz -z`), and `--afl-dict-no-det` turns it off in the AFL++
runs with a dictionary. `--mixed-dict` gives the mixed runs the dictionary of
the AFL++ runs with a dictionary (`-x`, see
[../baselines.md](../baselines.md#afl-with-a-dictionary)).
The default of `TRIMMING_STEPS` changed from no limit to 100 with the
results of [2026-12-02](2026-12-02/README.md). The baseline 2026-12-01 had
no limit. So a campaign of a later commit also has this difference from the
baseline. Later, the default of `TRIMMING_STEPS` changed to 30, and the new
setting `FUZZ_STEPS_MAX` got a default of 700.

The targets are `jerry shims.js @@` (see
[javascript-seeds.md](../javascript-seeds.md)), `mruby @@` (see
[sample-fuzzing-targets.md](../sample-fuzzing-targets.md) and
[ruby-seeds.md](../ruby-seeds.md)), and for the qjs runs,
`qjs --script -I shims.js @@`. With `--harness status`, the mixed runs and
the AFL++ runs with a dictionary use the status harness of the target, as
the status runs do. So these runs fuzz the same program.

## How it works

`campaign/run-campaign.sh` does these steps:

1. It builds the Docker image of `campaign/Dockerfile`. The image holds
   AFL++ at a fixed commit (the build argument `AFLPP_COMMIT`, which
   `--aflpp-commit` sets), the three targets with AFL++ instrumentation,
   their source coverage builds (see [Coverage builds](#coverage-builds)),
   uv, and three builds of the mutator (JavaScript, and two Ruby grammars:
   see [The Ruby grammar](#the-ruby-grammar)). The mutator comes from one
   git commit (`--ref`, default `HEAD`), not from the working tree. The
   script warns if
   the working tree has changes. The campaign tools come from the working
   tree: the scripts, the Python package (`tools/grammar_mutator`), and the
   sources of the sample harnesses. The image runs the package with uv. It
   compiles the harnesses with the status header
   (`include/grammar_mutator_status.h`) of the working tree. Then it checks
   them with `grammar_mutator.campaign.harness_check`.
   The image builds a mutator commit with the Python package, and an older
   commit (release 1.6.0 and before) with the old Python scripts.
2. It writes `versions.txt` to the result folder.
3. It starts a container that downloads the JavaScript test suites into
   the Docker volume. Only the first campaign of a volume downloads them.
   This step needs the network.
4. It starts the container of the campaign with no network
   (`--network none`), so that a seed or an output cannot send packets.
   `--allow-network` gives this container the default Docker network. The
   container makes the seeds, runs the runs, and writes the report. Each
   run starts the target in its own folder, `runs/<UTC time>/<run>/work` in
   the volume, because some seeds write files to the current folder (see
   [ruby-seeds.md](../ruby-seeds.md#files-that-seeds-write)).

The work data (the JavaScript test suites, the seeds, and the AFL++ output
folders) stays in a Docker volume, because a bind mount on macOS is slow for
the many small file writes of AFL++. The current test case of each run stays
in a tmpfs. Only the result folder goes to the host.

## Seeds

The seed sets are in `campaign/seeds/`. Two campaigns with the same seed sets
can be compared.

- `javascript.txt`: the names of the JavaScript seeds. The campaign downloads
  the test suites at fixed commits with the JavaScript seed recipe
  (`python -m grammar_mutator.seeds.javascript fetch`), and keeps the named
  seeds. The JavaScript runs also get the tree files of the seeds from the
  `grammar_parser-javascript` of the build under test.
- `quickjs.txt`: the names of the seeds of the qjs runs: the seeds of
  `javascript.txt` that QuickJS runs with no error. The `filter` step of
  the seed recipe made the list with the command
  `qjs --script -I {shims} {seed}` (see
  [Make the QuickJS list again](#make-the-quickjs-list-again)). The qjs runs
  get the tree files of these seeds.
- `ruby.txt`: the names of the Ruby seeds, the default Ruby set (1,191
  seeds). The campaign makes the seeds from the tests and benchmarks of the
  mruby 4.0.0 source in the image, with the Ruby seed recipe
  (`python -m grammar_mutator.seeds.ruby fetch`, see
  [ruby-seeds.md](../ruby-seeds.md)). Then it keeps the named seeds.
- `ruby-generated/`: the Ruby seed files of the grammar generator (100
  seeds). This was the Ruby set before `ruby.txt`. Select it with
  `--ruby-seeds generated`, for example to compare the two sets.
- `hashes.txt`: the SHA-256 of the JavaScript seed set, of each Ruby seed
  set, of `shims.js`, and of the QuickJS seed set.

The Ruby runs get no tree files. The mutator parses each seed. Each
campaign makes and checks both Ruby sets, and `versions.txt` names the set
of the Ruby runs (`ruby_seeds: mruby` or `ruby_seeds: generated`).

The results before 2026-12-07 used the generated set. In their
`versions.txt`, `seeds_ruby_sha256` is the hash of the generated set. Now
`seeds_ruby_sha256` is the hash of the mruby set, and
`seeds_ruby_generated_sha256` is the hash of the generated set. So do not
compare a Ruby run of an older result with a Ruby run of the mruby set.

A change of the seed recipe or `shims.js` can change the seed content behind
the same names. So the campaign compares the hashes with `hashes.txt`. If a
hash is different, the campaign stops before the first run and tells you to
make new seed sets. `versions.txt` of each result also holds the hashes.

### Seed subsets

`--seed-count N` starts the runs from a small seed set, so that the coverage
comes from the fuzzer and not from the seeds:

```bash
campaign/run-campaign.sh --runs js-status,js-afl-dict,js-fuzzilli-seeded --seed-count 100
```

The rule is fixed: sort the seeds of a set by the SHA-256 of their content,
as hex text, in ascending order, and keep the first `N`. Two seeds with the
same content go by their file names. The order uses only the content. So the
subset does not depend on file names, on coverage, or on results. A larger
`N` gives a set that holds each smaller set. An `N` larger than a set keeps
the whole set.

The campaign checks the hashes of the full sets first. Then it replaces the
seed folder of each target (`js`, `qjs`, and the Ruby set of `--ruby-seeds`)
with its subset. Every step that reads the seeds then gets the subset:

- the custom, mixed, and status runs, and their tree files;
- the AFL++ runs with a dictionary;
- the FuzzIL compile and the import of the seeded Fuzzilli runs (the import
  takes the whole subset, so `--fuzzilli-seed-sample` cannot go with
  `--seed-count`);
- the seed sample of the validity check;
- the seed profile of the replay ("above the seeds").

The subset of the QuickJS set can hold seeds that the JavaScript subset
does not hold. So the tree parse and the FuzzIL compile read the seeds of
both subsets.

`versions.txt` gets the line `seed_count: N`, or `seed_count: all` without
the option. `--resume` and `--replay` take the value from the result
folder. They stop if `--seed-count` gives another value. A result older than
the option has no line, and it used all seeds.

The `seeds` line of `run.txt` gives the seed count of each run. The hashes
in `versions.txt` stay the hashes of the full sets.

#### Size limit of a seed

`--seed-max-bytes N` leaves out the seeds with more than `N` bytes. A very
large seed takes a long time for each run. AFL++ fuzzes each seed in turn.
The limit is one rule
for all tools:

```bash
campaign/run-campaign.sh --runs js-status,js-afl-dict,js-fuzzilli-seeded --seed-count 100 --seed-max-bytes 100000
```

`N` is a whole number from 1 to 1073741824. The size of a seed is the size
of its file in bytes. The limit applies before `--seed-count`: the subset
holds the first seeds, in the hash order, among the seeds of at most `N`
bytes. With the limit only, the seed folder holds all seeds of at most `N`
bytes. The rule looks at no coverage and at no result. The steps that get
the subset are the steps of the list above, and the QuickJS set gets the
same rule. The check of the full sets comes first, so the hashes in
`versions.txt` stay the hashes of the full sets. The campaign stops with a
message that names the target if the limit leaves no seed in its seed set.
It then writes no record.

`--seed-max-bytes` cannot go with `--fuzzilli-seed-sample`, for the reason
that `--seed-count` cannot: the sample is for the seeded Fuzzilli runs only,
so the other seeded tools would get other seeds. No other option stops it.

The result folder records the limit:

- `versions.txt` gets the line `seed_max_bytes: N`, or `seed_max_bytes: none`
  without the option, and the line `seed_left_out: js=A qjs=B ruby=C` (the
  number of seeds that the limit leaves out of each target).
- `seeds-left-out.txt` has the names of these seeds, one for each line, as
  `TARGET/NAME` (for example `js/seed-0042.js`), in the hash order.

`--resume` and `--replay` take the value from the `seed_max_bytes` line of
the result folder, and stop if `--seed-max-bytes` gives another value. A
result older than the option has no line, and it used no limit. The
`seed_max_bytes` line must be the same when you compare two results.

### Target dictionary

With a small seed set, the test cases hold few names of the builtin
functions of a target (for example `clz32` or `each_with_index`). The names
are strings in the target program. `--token-dict` makes a dictionary of names
from these strings, and adds the standard literal texts of the language of
the target:

```bash
campaign/run-campaign.sh --runs js-status,js-mixed,js-afl-dict --seed-count 100 --token-dict
```

The container makes the dictionary once for each target of the runs, before
the first run. The program is the status harness of the target
(`/opt/harness/jerry-status`, `/opt/harness/mruby-status`, or
`/opt/harness/qjs-status`), because it holds the engine. The tool
`grammar_mutator.grammar.token_dict` only reads the bytes of the file. It
runs no program, and it uses no seed, no coverage, and no result of a run.
A QuickJS dictionary exists only if a QuickJS run is in the campaign.

The target program must be an ELF file. The tool reads only the sections
whose name starts with `.rodata`. It does not read the code, the symbol
tables, or the debug sections, so machine code and the names of C functions
give no text. A string is a run of printable ASCII characters with 2 to 64
characters, with a NUL byte or the section start before it and a NUL byte
after it. A longer run is not a string. A file that is not ELF, or that has
no `.rodata` section, is an error. For each token key of the target, the
tool keeps each string that the pattern of the key matches from its start to
its end. It removes each string that is a terminal of the grammar of the
mutator (a keyword is not a name). The data of the targets is in
`in-container.sh`:

| Target | Token key | Pattern |
|---|---|---|
| JavaScript, QuickJS | `<Identifier>` | `[A-Za-z_$][A-Za-z0-9_$]*` |
| Ruby | `<IDENTIFIER__type>` | `[a-z_][A-Za-z0-9_]*[?!]?` |
| Ruby | `<CONSTANT__type>` | `[A-Z][A-Za-z0-9_]*` |

Then the tool adds the files of standard literal texts of the language of
the target (`--texts`, see
[grammars/standard-texts](../../grammars/standard-texts/README.md)). These
texts come from the language standard, not from the target. The tool checks
the keys of the texts against the token keys of the parse map of the
mutator build (`--parse-map`). The JavaScript targets (JerryScript and
QuickJS) get the same file, with texts for `<RegularExpressionLiteral>` and
`<StringLiteral>`. For example, `/\p{Script=Greek}/u` and `"NFKD"`. The Ruby
target has no file for now, so its dictionary holds only names. The texts of
a key come after its names, and the tool keeps each text once. It does not
remove a terminal from these texts, because each text is a full literal.
The image holds the files in `/opt/campaign/standard-texts`.

A status harness gives some hundreds to some thousands of texts. The rule has
three accepted limits:

- A name that the linker stores only as the end of a longer string is not
  found. For example, `prototype` is not in the JerryScript dictionary.
- Some names of environment variables and of error constants stay in the
  dictionary, because they are NUL-separated strings of `.rodata` too.
- The terminals that the tool removes come only from the grammar of the
  mutator build of the run. For Ruby, this is the `.g4` grammar (or
  `ruby.json` with `--ruby-grammar json`), not the union of both grammars that
  `--mixed-dict` uses.

The tool stops, and the campaign stops, in three cases:

- A key gets no name.
- The ELF file has a broken section table.
- A file of standard texts is bad. For example, it is not JSON, or it has a
  key that is not a token key of the build. A text of 0 bytes or of more
  than 256 bytes also makes it bad.

The container makes the dictionary of a target only if a run uses it. A
Ruby mutator run with `--ruby-grammar json` and no mixed run or AFL++ run
with a dictionary uses none.

Each run gets the dictionary like this:

- Each mutator run (custom, mixed, and status) gets the setting `TOKEN_DICT`
  with the path of `token-dict.json` of its target. A Ruby run with
  `--ruby-grammar json` gets no `TOKEN_DICT`, because the JSON grammar has no
  token key.
- Each mixed run and each AFL++ run with a dictionary also gets
  `names.dict`, the same texts as an AFL++ dictionary, as an `afl-fuzz -x`
  option after the dictionary of the grammar (`--mixed-dict`, or the
  dictionary of the AFL++ run). So the AFL++ baseline gets the same names
  and standard texts. AFL++ takes at most four `-x` options, and a token of
  at most 128 bytes. A run has at most two options, a name has at most 64
  bytes, and a standard text has at most 128 bytes. A longer text of a
  file of standard texts stays in `token-dict.json`, but `names.dict` leaves
  it out, and `make.txt` gets the line `left_out`. A non-ASCII byte gets a
  `\xNN` escape. With more than 256 tokens, AFL++ uses the tokens with a
  random chance in its deterministic stage.
- The Nautilus and Fuzzilli runs get nothing.

The campaign sets `TOKEN_DICT` itself, so `--env TOKEN_DICT=...` cannot go
with `--token-dict`. `--token-dict` cannot go with `--validity`.

`versions.txt` gets the line `token_dict: yes`, or `token_dict: no` without
the option. `--resume` and `--replay` take the value from the result folder.
They stop if `--token-dict` is given and the campaign did not use it. A result
older than the option has no line, and it used no dictionary. The folder of
the work volume `token-dict/<target>/` keeps `token-dict.json`, `names.dict`,
and `make.txt` (the number of texts for each key, the line `names`, and
the line `left_out` if `names.dict` leaves out texts), and a resume uses
them again. The result folder of each run keeps `token-dict.json` and
`names.dict`. The `run.txt` of a run has the line `token_dict_texts` (the
number of texts for each key, for a run with `TOKEN_DICT`) and the line
`names_dictionary_texts` (the number of different texts of `names.dict`,
for a run with `names.dict`). A JavaScript run has a count for
`<Identifier>`, `<RegularExpressionLiteral>`, and `<StringLiteral>`. A
campaign that started before the standard texts keeps its dictionary on a
resume.

The subset tool also runs alone. It prints the number of copied files:

```bash
python -m grammar_mutator.campaign.collect subset SRC DEST COUNT [--max-bytes N] [--left-out FILE]
```

`COUNT` can be `all`. With `--max-bytes N`, only the files of at most `N`
bytes count, before `COUNT`. A limit that leaves no file is an error with
the exit status 3. `--left-out FILE` writes the names of the files over the
limit to `FILE`.

### Donor snippets

With a small seed set, the test cases hold few calls of the builtin
functions of a target. `--donor-snippets` makes one small call for each
builtin function that the target finds by reflection, and gives these
snippets to each mutator run as donor files (the setting `DONOR_DIR`, see
[Donor Files](../chunk-store.md#donor-files)). The tool uses its default
limits, so the folder also has the operator snippets (JavaScript) and the
calls with result texts as arguments (JavaScript and Ruby):

```bash
campaign/run-campaign.sh --runs js-status,js-afl-dict --seed-count 100 --donor-snippets
```

The container makes the snippets once for each target of a mutator run,
before the first run. The tool is `grammar_mutator.donors.reflect` (see
[donor-snippets.md](../donor-snippets.md)). Its target command is the status
harness of the target with the arguments of a fuzzing run, under
`stdbuf -oL`. For JavaScript and QuickJS, the harness runs `shims.js` first.
The tool uses no seed, no coverage, and no result of a run. A QuickJS
target gets snippets only if a QuickJS mutator run is in the campaign.

Each run gets the snippets like this:

- Each mutator run (custom, mixed, and status) gets `DONOR_DIR` with the
  folder of the snippets of its target. A Ruby run with
  `--ruby-grammar json` gets them too.
- The AFL++ runs with a dictionary, and the Nautilus and Fuzzilli runs, get
  nothing. So the snippets are an input gain of the mutator runs only.
  Report this gain apart when you compare the tools.

The campaign sets `DONOR_DIR` itself, so `--env DONOR_DIR=...` cannot go
with `--donor-snippets`. `--donor-snippets` cannot go with `--validity`.

`versions.txt` gets the line `donor_snippets: yes`, or `donor_snippets: no`
without the option, and the line `donor_snippets_<target>: N` (the number of
snippets of all three sets) for each target. `--resume` and `--replay` take the value from the
result folder. They stop if `--donor-snippets` is given and the campaign did
not use it. A result older than the option has no line, and it used no
snippets. The folder of the work volume `donor-snippets/<target>/` keeps
`snippets/`, `summary.json`, and `make.txt` (the counts), and a resume uses
them again. The result folder gets `donor-snippets-<target>.tar.gz` (the
snippets) and `donor-snippets-<target>.json` (the summary). The `run.txt`
of a mutator run has the line `donor_snippets` (the number of snippets).

### Make new seed sets

```bash
campaign/run-campaign.sh --new-seed-sets
```

The option makes new sets, uses them for the campaign, and writes them to
`seed-sets/` in the result folder:

- JavaScript: the `filter` step of the seed recipe keeps the seeds that
  JerryScript runs, and `afl-cmin` makes the smallest set with the same
  coverage.
- QuickJS: the `filter` step keeps the seeds of the new JavaScript set that
  QuickJS runs.
- Ruby (`ruby.txt`): the `filter` step of the Ruby seed recipe keeps the
  seeds that mruby runs with no error in 1 s.
- Ruby (`ruby-generated/`): `grammar_generator-ruby 100 1000` with the
  random seed 1.

To keep the new sets, copy `javascript.txt`, `quickjs.txt`, `ruby.txt`,
`ruby-generated/`, and `hashes.txt` to `campaign/seeds/` and commit them. New
seed sets start a new baseline: do not compare a result with a result of
other seed sets. The filter and `afl-cmin` depend on time limits, so a second
pass gives a different JavaScript set.

### Make the QuickJS list again

`--new-seed-sets` also makes a new JavaScript set. To make only the QuickJS
list and `hashes.txt` again from the committed sets, run the `filter` step
and the `hashes` step in the image. `IMAGE` is the image of a campaign.
`VOLUME` is the volume of a campaign with the committed sets and with no
`--seed-count` and no `--seed-max-bytes`, which has the full seeds in
`/work/seeds/`:

```bash
PY="uv run --project /opt/campaign/python --frozen --no-default-groups --quiet python"
docker run --rm -v VOLUME:/work IMAGE sh -c "
  rm -rf /work/qjs-kept
  $PY -m grammar_mutator.seeds.javascript filter -j \$(nproc) \
    --cmd '/opt/quickjs-2788d71e/qjs --script -I {shims} {seed}' \
    --shims /work/seeds/shims.js /work/seeds/js /work/qjs-kept >&2
  ls /work/qjs-kept | LC_ALL=C sort" > campaign/seeds/quickjs.txt
docker run --rm -v VOLUME:/work IMAGE sh -c "
  $PY -m grammar_mutator.campaign.collect hashes /work/seeds/js \
    /work/seeds/ruby-mruby /work/seeds/ruby-generated /work/seeds/shims.js \
    /work/qjs-kept" > campaign/seeds/hashes.txt
```

`-j $(nproc)` gives one run for each CPU of the container. The default of
`-j` counts all CPUs of the host, also in a container with fewer CPUs. More
runs at the same time give more timeouts. The filter has a time limit of 1 s
for each seed, so a second pass on a loaded machine can give a different
list.

The committed list comes from this filter, with 4 CPUs: QuickJS runs 5,423
of the 5,574 JavaScript seeds with no error. Of the other 151 seeds, 137
fail, 12 time out, and 2 crash QuickJS:
`jstests_stress_promise-inline-reaction.js` (SIGSEGV) and
`test262_staging_sm_Proxy_proxy-no-receiver-overwrite.js` (SIGABRT).

## Coverage builds

The image also has a source coverage build of each target, with no AFL++
instrumentation. A coverage build counts the lines, regions, and functions
of the target sources that a corpus runs. The same build measures the
corpus of each tool. [../coverage.md](../coverage.md) describes the builds
and the profile steps.

| Target | Coverage binary | Command |
|---|---|---|
| JerryScript v3.0.0 | `/opt/coverage/jerryscript/jerry-status` | `jerry-status shims.js @@` |
| mruby 4.0.0 | `/opt/coverage/mruby/mruby-status` | `mruby-status @@` |
| QuickJS 2021-03-27 | `/opt/coverage/quickjs/qjs` | `qjs --script -I shims.js @@` |

The JerryScript and mruby builds are the builds of the status harness.
They use the engine options of the status harness build, and the changes
of the proof file of the target. The QuickJS build has the build options
of the campaign `qjs`. `llvm-profdata` and `llvm-cov` of the same LLVM are on
the PATH of the image.

To get the profile and the coverage totals of a seed set or a queue, run
the module `grammar_mutator.coverage.profile` in the image. This command
uses the JavaScript seeds of the campaign volume, and writes the profile to
`coverage/js.profdata`:

```bash
docker run --rm -v grammar-mutator-campaign:/work:ro -v "$PWD/coverage:/out" \
  grammar-mutator-campaign:<commit> \
  uv run --project /opt/campaign/python --frozen --no-default-groups --quiet \
  python -m grammar_mutator.coverage.profile /work/seeds/js /out/js.profdata \
  -- /opt/coverage/jerryscript/jerry-status /work/seeds/shims.js @@
```

The module prints the run results and the covered lines, regions, and
functions. Then `llvm-cov report` or `llvm-cov show` in the image reads the
profile.

### Replay the queues

Each run keeps the test cases of its AFL++ queue in `queue.tar.gz` in its
run folder. A Nautilus or Fuzzilli run keeps its corpus files there. The
archive holds no tree files. `--replay` replays the queues of a finished
campaign on the coverage builds:

```bash
campaign/run-campaign.sh --replay /path/to/campaign-result --ref <mutator commit> \
  --cpuset-cpus 2,4,5,8
```

The replay runs in the container of the campaign image. The commit of
`--ref` gives only the image. Use the mutator commit of the campaign, so
that the image comes from the cache. The coverage tools come from the
working tree. The replay does these steps:

1. It makes the seed sets as a campaign does. It stops if their hashes are
   not the hashes in `versions.txt` of the campaign. Then it cuts the seed
   sets to the `seed_count` and the `seed_max_bytes` of the campaign (see
   [Seed subsets](#seed-subsets) and
   [Size limit of a seed](#size-limit-of-a-seed)).
2. For each target of the campaign runs, it replays the seed set once.
3. It replays the queue of each run folder with `queue.tar.gz`. A run folder
   without the archive, or with an archive that holds no queue, gets a log
   line, and the replay goes on with the other runs. A Nautilus or Fuzzilli
   run with an empty corpus has no archive.
4. For a run, it uses the coverage build and the command of its target.
   The command is `jerry-status shims.js @@` for the `js-` runs. It is
   `mruby-status @@` for the `ruby-` runs, and `qjs --script -I shims.js @@`
   for the `qjs-` runs. The replay of the `js-` and `ruby-` runs uses the
   proved exclude list of the image with `--exclude-strict`. Then the
   replay fails if a corpus covers excluded code.
5. It stops each run after 5 times the `afl-fuzz -t` of the campaign, but
   not before 5000 ms. The `afl_timeout_ms` line of
   `versions.txt` holds `-t` (1000 for an older campaign).
6. It writes the reports and a summary table.

The replay makes the seed sets of `campaign/seeds` again. So it can replay
only a campaign that used them. Before the image build, the script compares
each hash of `campaign/seeds/hashes.txt` with `versions.txt` of the
campaign, and stops if one is different. A campaign with `--new-seed-sets`
used other seed sets: commit its seed sets to `campaign/seeds` first.

The Ruby runs of a campaign used one Ruby seed set (`ruby_seeds` in
`versions.txt`). The replay of the Ruby seeds must use the same set. So
give the set of the campaign with `--ruby-seeds`, for example
`--ruby-seeds generated`. The script stops if the two sets are different.

The result goes to `DIR/coverage` (then `-2`, `-3`, and so on), or to
`--out`. The folder holds `versions.txt`, `platform.txt`, `README.md` with
the summary table, one folder `seeds-<target>` for each seed set, and one
folder for each run. Each corpus folder holds `coverage.md`,
`coverage.json`, `corpus.profdata`, and `replay.log`. The reports give the
coverage in two scopes: all code, and the code outside the exclude list of
the target (the reachable code). [../coverage.md](../coverage.md#replay-and-coverage-reports)
describes the reports and the exclude lists.

The replay uses the volume of `--volume` for the seeds and the extracted
queues. A replay that stops before its end leaves no result folder.

A queue archive is large: 8 MB after 10 minutes of a JavaScript run, mostly
the seeds. `.gitignore` keeps the archives under `doc/campaigns/` out of
git, so a committed result has no queue. Keep the result folders with the
archives on a local disk, for example outside the repository with `--out`.
A replay folder is about 4 MB.

## Compare the tools

A campaign can run several tools on a target, with repeats. After the
replay, one command compares the tools:

```bash
uv run python -m grammar_mutator.campaign.compare /path/to/campaign-result \
  [--subject js-mixed,ruby-mixed] [--margin 1.0] [--json out.json]
```

The command reads `DIR/coverage/<run>-<i>/coverage.json` and prints
Markdown. A campaign with no repeats has the folders `<run>`. If `DIR` holds
more than one replay folder (`coverage`, `coverage-2`, and so on), the
command reads the newest. If `DIR` holds none, it reads `DIR/<run>/` itself.
The first line of the output names the folder that it read. The target of a
run is the part of its name before the first `-`. The tool is the rest of the
name, for example `mixed` or `afl-dict`. The subject is the `mixed` run of
each target, unless `--subject` names other runs. The command exits with 1
if a `--subject` run has no reports, or if two reports of one target do not
give the same number of included regions.

For each target, the report has:

- A table with the regions of each run in the included scope, the median,
  the lowest, and the highest run, and the median regions above the seeds.
  The columns A12 and p compare the subject with the tool. A12 is the
  Vargha-Delaney measure: the chance that a run of the subject covers more
  than a run of the tool, with half weight for ties. p is the exact
  two-sided Mann-Whitney U test p-value. It is `n/a` for more than 10 runs.
  The row `seeds` gives the regions of the seed set (the folder
  `seeds-<target>`). It is not a tool: it has no verdict and no list of files.
- The reachable regions: the included total of the coverage build.
- The verdict. It is `met` if every run of the subject
  covers more regions than every run of each other tool, and the median of
  the subject leads the best other median by at least `--margin` points of the
  reachable regions. A target with fewer than 3 runs of the subject or of a
  tool gets the line `no verdict: fewer than 3 runs of <tool>`.
- For each other tool, the 20 files where it covers more than the subject.
  For each function, the value is the highest covered regions in
  a run of the tool minus the highest in a run of the subject. Only
  positive values count. The table gives the sum for each file and its 3
  largest functions.

## The Ruby grammar

The image builds the Ruby mutator from two grammars: the Ruby `.g4`
grammar of `grammars/g4/ruby/` (in `/opt/gm-ruby-g4`) and
`grammars/ruby.json` (in `/opt/gm-ruby`). `--ruby-grammar` selects the build
of the Ruby runs and of the validity check. The default is `g4`.
`versions.txt` names the grammar (`ruby_grammar: g4` or
`ruby_grammar: json`).

The `.g4` grammar became the default on 2026-12-07. With the mruby seed set,
three 1-hour `ruby-custom` runs for each grammar gave these results:

| Grammar | Edges (mean of 3) | Edges (range) | Corpus (mean of 3) | Outputs with no error (validity check) | Seeds with a tree that has all of their text |
|---|---:|---:|---:|---:|---:|
| Ruby `.g4` | 18,640 | 18,526 to 18,708 | 17,517 | 21.5% | 702 of 1,191 |
| `ruby.json` | 14,474 | 14,471 to 14,480 | 5,774 | 1.6% | 0 of 1,191 |

These runs used an older seed prelude. With the current prelude, 853 seeds
had a `.g4` tree, and 21.8% of the `.g4` outputs of the validity check ran
with no error. With the local changes of the grammar, 1,037 seeds have a
tree. The runs were not done again, because the edge ranges of the two
grammars are far apart.

The seeds alone reach 13,426 edges. So the `.g4` runs found about five
times as many new edges as the `ruby.json` runs.
[customizing-grammars.md](../customizing-grammars.md#the-ruby-g4-grammar)
gives the cause. The Ruby runs of the results before 2026-12-07 used
`ruby.json`. Do not compare them with the Ruby runs of the `.g4` grammar.

The repository does not hold the Ruby `.g4` files (upstream gives no
license). The image build fetches them with the fetch module of the mutator
commit (`grammar_mutator.grammar.fetch_g4`). The module checks out the
pinned grammars-v4 commit and checks the SHA-256 of each file. Then it
applies its local changes and checks the SHA-256 of each changed file. A mutator commit with neither
the files nor the module gets no `.g4` build. Its Ruby runs use
`ruby.json`, also with `--ruby-grammar g4`. To compare such a commit
with a newer commit, give `--ruby-grammar json` to both campaigns. The
generated Ruby seed set always comes from the `ruby.json` build.

## Requirements

- Docker. On macOS, Docker Desktop with 16 GB of memory. On a Linux host,
  the script sets no memory limit.
- Disk space in Docker for the volume: about 1.2 GB for the JavaScript test
  suites, and more for the AFL++ output folders.
- 16 hours for a full campaign, or 4 hours with `--parallel`. On macOS, the
  script runs `caffeinate -i` while it runs, so the Mac does not go to
  sleep. A laptop with a closed lid can still go to sleep.
- On a Linux host, set `core_pattern` to `core` before a campaign:

  ```bash
  echo core | sudo tee /proc/sys/kernel/core_pattern
  ```

  The container uses the value of the host. If the value starts with `|`,
  the kernel starts a program at each crash of the target, and AFL++ waits
  for it. The script warns about this value. On Ubuntu, apport sets the `|`
  value again at each boot.
- Do not do other heavy work on the computer during a campaign. It can move a
  run to a slow core.

## How to run a campaign

```bash
campaign/run-campaign.sh
```

Options:

| Option | Default | Description |
|---|---|---|
| `--seconds N` | 14400 | The time of each run in seconds. |
| `--runs LIST` | the four runs of the table | The runs to do, separated by commas, for example `ruby-custom,ruby-mixed`. The extra runs are `js-status`, `ruby-status`, `qjs-custom`, `qjs-mixed`, `qjs-status`, and the runs of the other fuzzers (see [../baselines.md](../baselines.md)). |
| `--repeat N` | 1 | Run each selected run N times. See [Repeat the runs](#repeat-the-runs). |
| `--only LIST` | all | Run only these runs of the selection, separated by commas. Give the names of their result folders, for example `js-status-2,ruby-status-1` with `--repeat`. |
| `--ref REF` | `HEAD` | The git commit of the mutator. |
| `--aflpp-commit SHA` | the `AFLPP_COMMIT` of `campaign/Dockerfile` | The AFL++ commit of the image: a full commit hash of 40 hex characters. It goes to the image build as the build argument `AFLPP_COMMIT`. The line `afl_commit` of `versions.txt` gives the commit of the image. Without the option, the build does not set the argument and keeps its layer cache. |
| `--harness H` | `shell` | The target of the mixed runs and of the AFL++ runs with a dictionary: `shell` (the shell of the engine) or `status` (the status harness of the target, as in the status runs). The custom, status, Nautilus, and Fuzzilli runs do not change. |
| `--afl-timeout MS` | 1000 | The time limit of one run of the target in ms, from 5 to 10000: the `afl-fuzz -t` of each AFL++ run, and the time limit of the validity check. The Nautilus and Fuzzilli runs do not change. |
| `--mixed-dict` | off | Give each mixed run also `afl-fuzz -x` with the dictionary of the grammar (the dictionary of the AFL++ runs with a dictionary). The result folder of the run holds `grammar.dict`. |
| `--mixed-no-det` | off | Give each mixed run also `afl-fuzz -z`: no deterministic stage. The script stops before any run if no mixed run starts (`--only` and `--repeat` count). |
| `--afl-dict-no-det` | off | Give each AFL++ run with a dictionary (`js-afl-dict`, `ruby-afl-dict`, `qjs-afl-dict`) also `afl-fuzz -z`: no deterministic stage. The script stops before any run if no such run starts (`--only` and `--repeat` count). |
| `--parallel CPUS` | off | Run the runs at the same time, each on its own CPU. `CPUS` has one CPU number for each run, in the run order `js-custom`, `js-mixed`, `js-status`, `ruby-custom`, `ruby-mixed`, `ruby-status`, `qjs-custom`, `qjs-mixed`, `qjs-status`, `js-afl-dict`, `js-nautilus`, `js-fuzzilli`, `js-fuzzilli-seeded`, `ruby-afl-dict`, `ruby-nautilus`, `qjs-afl-dict`, `qjs-nautilus`, `qjs-fuzzilli`, `qjs-fuzzilli-seeded`, separated by commas. With `--repeat`, give one CPU for each repeat. See [Run the runs at the same time](#run-the-runs-at-the-same-time). |
| `--cpuset-cpus LIST` | all CPUs | The CPUs that the container can use (`docker run --cpuset-cpus`), for example `0-3` or `2,3,8,9`. The CPUs of `--parallel` must be in this list. |
| `--new-seed-sets` | off | Make new seed sets (see above). |
| `--allow-network` | off | Give the container of the runs the default Docker network. By default, it has no network (see [How it works](#how-it-works)). |
| `--ruby-seeds SET` | `mruby` | The Ruby seed set of the Ruby runs and of the validity check: `mruby` (`campaign/seeds/ruby.txt`) or `generated` (`campaign/seeds/ruby-generated/`). See [Seeds](#seeds). |
| `--ruby-grammar G` | `g4` | The grammar of the Ruby mutator of the Ruby runs and of the validity check: `g4` (the Ruby `.g4` grammar in `grammars/g4/ruby/`) or `json` (`grammars/ruby.json`). See [The Ruby grammar](#the-ruby-grammar). |
| `--build-only` | off | Build the image and stop. With a Nautilus or Fuzzilli run in `--runs` (or in `--only`, if given), also build the image of the other fuzzers. |
| `--jobs N` | the number of CPUs | The number of parallel make jobs of the builds in the images: the coverage builds, the mutator builds, and the other fuzzers. |
| `--volume NAME` | `grammar-mutator-campaign` | The Docker volume of the work data. |
| `--out DIR` | `doc/campaigns/<UTC date>` | The result folder. A second result on the same day adds `-2`, a third adds `-3`, and so on. With `--validity`, the default is `doc/validity/<UTC date>`. With `--replay DIR`, the default is `DIR/coverage`. |
| `--seed-count N` | all seeds | Use only the first `N` seeds of each seed set, in the order of the SHA-256 of their content. All runs, the validity check, and the replay get this subset. `--resume` and `--replay` take the value of the result folder. It cannot go with `--fuzzilli-seed-sample`. See [Seed subsets](#seed-subsets). |
| `--seed-max-bytes N` | no limit | Leave out the seeds of more than `N` bytes (1 to 1073741824). The limit applies before `--seed-count`. All runs, the validity check, and the replay get the same seeds. `--resume` and `--replay` take the value of the result folder. It cannot go with `--fuzzilli-seed-sample`. See [Size limit of a seed](#size-limit-of-a-seed). |
| `--token-dict` | off | Make a dictionary for each target: the names from the strings of its status harness, and the standard literal texts of its language. Each mutator run gets it as `TOKEN_DICT`, and each mixed run and each AFL++ run with a dictionary gets it as a second `afl-fuzz -x` dictionary. `--resume` and `--replay` take the value of the result folder. It cannot go with `--validity` or with `--env TOKEN_DICT`. See [Target dictionary](#target-dictionary). |
| `--donor-snippets` | off | Give each mutator run the donor snippets of its target as `DONOR_DIR`. A snippet is one small call of a builtin function that the status harness of the target finds by reflection, one operator expression (JavaScript), or a call with a result text as its argument. The container makes them for each target of a mutator run before the runs. The other fuzzers get nothing. `--resume` and `--replay` take the value of the result folder. It cannot go with `--validity` or with `--env DONOR_DIR`. See [Donor snippets](#donor-snippets). |
| `--validity` | off | Run the validity check in place of the fuzzing runs. See [../validity/README.md](../validity/README.md). The settings of `--env` reach the benchmark program of the check, and `--afl-timeout` sets its time limit. It cannot go with `--runs`, `--seconds`, `--parallel`, `--repeat`, `--only`, or `--resume`. It also cannot go with `--fuzzilli-import-mode`, `--fuzzilli-seed-sample`, or `--fuzzilli-max-instructions`. It also cannot go with `--new-seed-sets`, `--harness`, `--mixed-dict`, `--mixed-no-det`, `--afl-dict-no-det`, `--token-dict`, or `--donor-snippets`. |
| `--validity-targets LIST` | all targets | Check only these targets of the validity check, separated by commas, for example `js,ruby`. Only with `--validity`. |
| `--replay DIR` | off | Replay the queues of the campaign result `DIR` on the coverage builds, in place of the fuzzing runs. The campaign must have used the seed sets of `campaign/seeds`. See [Replay the queues](#replay-the-queues). It cannot go with `--runs`, `--seconds`, `--parallel`, `--env`, `--repeat`, `--only`, `--resume`, `--fuzzilli-import-mode`, `--fuzzilli-seed-sample`, `--fuzzilli-max-instructions`, `--new-seed-sets`, `--harness`, `--afl-timeout`, `--mixed-dict`, `--mixed-no-det`, `--afl-dict-no-det`, or `--validity`. |
| `--resume` | off | Continue a stopped campaign in the result folder of `--out`. See [Resume a stopped campaign](#resume-a-stopped-campaign). It cannot go with `--new-seed-sets`. |
| `--fuzzilli-seed-sample N` | all seeds | Import only the programs of a fixed sample of `N` seeds for the seeded Fuzzilli runs. It cannot go with `--seed-count` or `--seed-max-bytes`. See [../baselines.md](../baselines.md#seeded-runs). |
| `--fuzzilli-max-instructions N` | 10000 | Leave out the seed programs with more than `N` FuzzIL instructions from the seed import (`0`: no limit). See [../baselines.md](../baselines.md#seeded-runs). |
| `--fuzzilli-import-mode MODE` | `default` | The corpus import mode of Fuzzilli for the seed import of the seeded Fuzzilli runs: `default`, `unminimized`, or `full`. See [../baselines.md](../baselines.md#seeded-runs). |
| `--env NAME=VALUE` | none | Set a mutator setting for each run, for example `--env RANDOM_MUTATION_STEPS=100`. These names take a whole number: `RULES_MUTATION_STEPS`, `RANDOM_MUTATION_STEPS`, `RANDOM_RECURSIVE_MUTATION_STEPS`, `SPLICING_MUTATION_STEPS`, `TRIMMING_STEPS`, `PARSE_TIME_BUDGET_MS`, `PARSE_CACHE_STATES`, `OUTPUT_HASHES`, `RULES_MUTATION_ONCE`, `FUZZ_STEPS_MAX`, `FUZZ_PICK_MS`, `CHUNK_STORE_MAX_MB`, `SPLICE_RARE_DONORS`, `SPLICE_MAX_NODES`, `REGEN_SIZE_FACTOR`, `POOL_FIRST_PERCENT`, `TOKEN_MUTATION_STEPS`, and `TOKEN_DICT_PERCENT` (see the main `README.md`). These names take a word or a path: `ALTERNATIVE_WEIGHTS`, `STAGE_WEIGHTS`, `DONOR_DIR`, and `TOKEN_DICT`. The mutator of this version reads all four. `ALTERNATIVE_WEIGHTS` is a weight file (see [../alternative-weights.md](../alternative-weights.md)). `STAGE_WEIGHTS` is `fixed` or `adaptive` (see [../mutations.md](../mutations.md#adaptive-weights)). `DONOR_DIR` is a folder of donor files (see [../chunk-store.md](../chunk-store.md#donor-files)). `TOKEN_DICT` is a dictionary of token texts (see [../mutations.md](../mutations.md#token-stage)). A mutator that does not read a setting ignores it. A word or a path can hold letters, digits, and `_ . / : + -`. A path is a path in the container, for example a file of the mutator commit under `/opt/gm-js/`. Give the option once for each setting. |

A failed run does not stop the next run. Each run writes its files to the
result folder when it ends. A run that does not stop at its time (for
example, a mutator that hangs) gets SIGINT 900 s after its planned end, and
SIGKILL 60 s later.

If you press Ctrl-C, run `docker stop grammar-mutator-campaign`, or close the
terminal, the campaign stops the current step. It collects the current run
and writes the report. The runs that finished stay in the result folder. A
campaign that stops before its first run leaves no result folder.

Only one campaign can use a volume at a time. The container has the name of
the volume, so a second campaign with the same volume stops at once.

### Run the runs at the same time

With `--parallel`, the runs go at the same time, and `afl-fuzz -b` keeps each
run on one CPU. The first CPU of the list goes to the first run in the run
order (`js-custom`, `js-mixed`, `js-status`, `ruby-custom`, `ruby-mixed`,
`ruby-status`, `qjs-custom`, `qjs-mixed`, `qjs-status`, and then the runs
of the other fuzzers in the order of the option table), the second CPU to
the second run, and so on. A Nautilus or Fuzzilli run uses `taskset` in
place of `afl-fuzz -b`. With `--runs`, only the selected runs count. With
`--repeat`, each repeat counts, and the repeats of one run are next to each
other. Without `--parallel`, AFL++ picks the CPU of each run.

Choose the CPUs with care:

- Use one CPU on each physical core. Two CPUs of one core share the core,
  so both runs get slower.
- Put the same number of runs on each L3 cache. The runs on one L3 cache
  share it.
- Do not use CPU 0. It gets the most interrupts.

`lscpu -e` shows the core (`CORE`) and the L3 cache (the last number of
`L1d:L1i:L2:L3`) of each CPU. On a Ryzen 5 3600X, CPU n and CPU n+6 are one
core, CPUs 0 to 2 share one L3 cache, and CPUs 3 to 5 share the other. This
command puts one JavaScript run and one Ruby run on each L3 cache, and keeps
CPUs 0 and 3 free:

```bash
campaign/run-campaign.sh --parallel 1,4,2,5
```

The time of a run starts after its dry run. So the JavaScript runs start to
fuzz later than the Ruby runs (about 11 minutes on a Ryzen 5 3600X), and
they also stop later.

The runs at the same time share the L3 cache and the memory. Also, a CPU
boosts less when more cores are busy. So compare a run only with a run of
the same run mode (see [How to compare two results](#how-to-compare-two-results)).

Do not use `--parallel` on macOS. Docker Desktop runs in a VM, and a CPU of
the VM can move between the performance cores and the efficiency cores.

### Repeat the runs

A test of a mutator change needs more than one run of each setup.
`--repeat N` runs each selected run N times in one campaign. Repeat i of a
run has its own result folder, `<run>-<i>`, and its `run.txt` has the lines
`repeat: i` and `repeats: N`. Without `--repeat`, a run folder has the name
of the run. For example, this command runs two repeats of each status run
for 1 hour. The four runs go at the same time, on four cores of a Ryzen 5
3600X, and the container can use only these CPUs:

```bash
campaign/run-campaign.sh --runs js-status,ruby-status --repeat 2 \
  --seconds 3600 --cpuset-cpus 1,2,4,5 --parallel 1,2,4,5
```

The report then has a table of the repeats: for each run, the median, the
lowest, and the highest edges, the median executions per second, and the
median share of OK results.

### Run one run again

To run one run again, for example after a failure, give the old result folder
and the run:

```bash
campaign/run-campaign.sh --out doc/campaigns/<date> --runs js-mixed
```

The run replaces its folder. `versions.txt` and `platform.txt` are written
again. Each `run.txt` holds the mutator commit, the image ID, and the run
mode of its run. The report notes a run of another mutator commit or of
another run mode than `versions.txt`. In a parallel campaign, give the CPU
of the run again (for example `--runs js-mixed --parallel 4`). The run then
runs alone, so its run mode is different, and the report notes the other
runs.

### Resume a stopped campaign

`--resume` continues a campaign after a stop, for example after the machine
or the container stopped. Give the result folder and the options of the stopped campaign
again. Give `--ref` with the `mutator_commit` of `versions.txt`, because
the default `HEAD` can be a newer commit:

```bash
campaign/run-campaign.sh --runs ruby-custom --seconds 3600 \
  --ref <mutator_commit> --out doc/campaigns/<date> --resume
```

The script compares these values with `versions.txt`: the mutator commit,
`--seconds`, `--runs`, `--repeat`, and `--volume`. It also compares
`--ruby-grammar`, `--ruby-seeds`, `--fuzzilli-import-mode`,
`--fuzzilli-seed-sample`, and `--fuzzilli-max-instructions`. It also
compares `--harness`, `--afl-timeout`, `--mixed-dict`, `--mixed-no-det`,
`--afl-dict-no-det`, and the `--env` settings. An option that is not in the
command of `versions.txt` has its default there. The script stops if one of
them is different. The
resume takes the seed count from the `seed_count` line of `versions.txt`,
and stops if `--seed-count` gives another value. It does the same for the
`seed_max_bytes` line and `--seed-max-bytes`. It takes the dictionary choice
from the `token_dict` line, and stops if `--token-dict` is given and the
campaign did not use it. After the image build, it also compares the AFL++
commit of the image with the `afl_commit` line of `versions.txt`. If the
default of `campaign/Dockerfile` changed after the stop, give
`--aflpp-commit` with the old commit.
`--only`, `--parallel`, and `--cpuset-cpus` can be different. The container
also stops if the volume does not have the work folder of `versions.txt`.

The `work_folder` line of `versions.txt` names the folder of the AFL++
output folders in the volume. For each run, the container then does one of
these steps:

- A run that ended by itself has the mark `finished` in its work folder,
  and the line `finished: yes` in its `run.txt`. It stays as it is.
- A stopped AFL++ run continues from its AFL++ output folder with
  `afl-fuzz -i -`. AFL++ reads the old `run_time` from `fuzzer_stats`, so
  `-V` gets only the time that is left. `run.txt` loses the counts of the
  stopped session, and gets the lines `resumes` and `resumed_utc`. The
  output of each resumed session goes to `afl-fuzz-resume-<N>.log`.
- A stopped Fuzzilli run continues from its storage folder with Fuzzilli
  `--resume`, for the time that is left. Fuzzilli first imports its corpus
  again, as a seeded run does at its start.
- A stopped Nautilus run starts again for the time that is left. Nautilus
  cannot continue a session. The stopped session first moves aside to
  `workdir-<i>`, with its corpus and its crash files.
- An AFL++ run without `fuzzer_stats` starts again. A Fuzzilli or Nautilus
  run without `times.txt` starts again.

The time of a Fuzzilli or Nautilus run comes from `times.txt` of the run
step, which it writes every 30 s while the tool runs. A resume keeps the
files of the stopped session as `times-<i>.txt`, `tool-<i>.log`, and
`run-<i>.log`. See
[../baselines.md](../baselines.md#resumed-runs).

`in-container.sh --resume --dry-run` prints the step of each run and
changes no file. The unit tests use it for one VM with three runs (a
finished run, a stopped run, and a run that did not start), and for a
stopped Fuzzilli run and a stopped Nautilus run.

AFL++ moves the old crash and hang files of a resumed run to
`crashes.<time>` and `hangs.<time>`. The counts in `run.txt` include these
folders. `versions.txt` and `platform.txt` stay, and `versions.txt` gets a
`resume` line with the time and the image ID. The report notes each run
that resumed.

A run continues from the last state on the disk. AFL++ writes
`fuzzer_stats` every 60 s, but each queue entry at once. So after a stop
without warning, a resumed run keeps all queue entries. But it can fuzz up
to 60 s more than planned for each stop. AFL++ writes no `plot_data` line
in the first 60 s of each session, so the coverage over time has a gap
after each resume. Each resumed session of the mutator starts its counts
again from 0 in `grammar_mutator_stats`. The report sums the harness
results and the stage values over these sessions. Its growth window of the
parse cache starts no earlier than the last session.

A check on a Ryzen 5 3600X stopped a 120 s `ruby-custom` run after 83 s and
resumed it. AFL++ did a fast resume (no dry run). The run ended at a run
time of 120 s with all queue entries of the first session.

### Disk space

The volume keeps the AFL++ output folders of each campaign in
`runs/<UTC time>/`, and each mutator commit adds an image. To see the space:

```bash
docker system df -v
```

To remove the output folders of the old campaigns, the work data, or the old
images:

```bash
docker run --rm -v grammar-mutator-campaign:/work ubuntu:24.04 \
  sh -c 'rm -rf /work/runs/*'
docker volume rm grammar-mutator-campaign
docker images --format '{{.Repository}}:{{.Tag}}' grammar-mutator-campaign \
  | xargs docker rmi
docker images --format '{{.Repository}}:{{.Tag}}' grammar-mutator-baselines \
  | xargs docker rmi
```

On a Linux host, the container writes its files as root. At the end, the
script gives the files of the campaign (not the other files in `--out`) to
the user who runs it. With rootless Docker, the files belong to the user
already, and the script does not change them.

## What a result folder holds

- `README.md`: a hand-written part and a generated part between two marker
  lines.
- `platform.txt`: the output of `src/benchmark/platform.sh` in the
  container, the system and CPU of the host, the CPU count and memory of
  Docker, `core_pattern`, and the CPU frequency settings
  (`cpufreq_driver`, `cpufreq_governor`, `cpufreq_epp`, and
  `cpufreq_boost`). A value that the kernel does not give is `unknown`. On
  macOS, the values are those of the Docker VM.
- `versions.txt`: the versions and the settings of the campaign:
  - the mutator commit, the state of the working tree, the commit of the
    working tree (`tools_commit`: the campaign tools, the harnesses, and
    the exclude lists come from it), the base image, the AFL++ commit, the
    target versions, and the compiler and package versions;
  - the image ID and the command (without `--out`);
  - the run mode: `run_mode: sequential`, or `run_mode: parallel` and the
    CPU of each run, for example `js-custom@1`;
  - the mutator settings of `--env` (`env_<NAME>` lines);
  - the afl-fuzz options of the runs: `harness`, `afl_timeout_ms`,
    `mixed_dict`, `mixed_no_det`, and `afl_dict_no_det`;
  - the SHA-256 of each seed set (the full sets), the size of the seed
    subset (`seed_count`, see [Seed subsets](#seed-subsets)), and the size
    limit of a seed (`seed_max_bytes`, and `seed_left_out` with a limit);
  - the work folder of the output folders of the runs in the volume
    (`work_folder`), and a `resume` line for each resume;
  - with the image of the other fuzzers, the Fuzzilli and Nautilus commits,
    the Swift, Rust, and Node.js versions, and the ID of the campaign image
    that it starts from (`campaign_image_id`).
- One folder for each run (for each repeat with `--repeat`):
  - `run.txt`: the start time, the planned time, the seed and tree counts,
    the run mode, and the CPU (`any` if AFL++ picks it). Then the mutator
    commit, the image ID, the folder of the corpus in the volume
    (`corpus_path`), the repeat (only with `--repeat`), and the resumes
    (only after `--resume`). Then the exit code, the number of seeds that
    timed out (`seed_timeouts`), the queue, crash, and hang counts, and the
    queue entries by stage. A run that ended by itself (not by a stop) also
    has the line `finished: yes`;
  - `fuzzer_stats` and `plot_data` of AFL++;
  - `queue.tar.gz`: the test cases of the AFL++ queue (`queue/<name>`),
    without the tree files, for the coverage replay (see
    [Replay the queues](#replay-the-queues)). A Nautilus or Fuzzilli run
    keeps its corpus files there;
  - `grammar_mutator_stats` of the mutator;
  - `afl-fuzz-end.txt`: the end of the AFL++ output, only if the run failed;
  - `grammar.dict`: the dictionary of an AFL++ run with a dictionary, or of
    a mixed run with `--mixed-dict`;
  - `token-dict.json` and `names.dict`: the dictionary of the target,
    with `--token-dict` (see [Target dictionary](#target-dictionary));
  - `crashes.tar.gz`: the crash files of an AFL++ run (`crashes/<name>`,
    and `crashes/crashes.<time>/<name>` for the old files of a resumed
    run), without `README.txt`, only if the run has crash files. Git
    ignores the file, so the crash files stay private;
  - for a Nautilus or Fuzzilli run, in place of the AFL++ files:
    `stats.txt` (the last statistics of the tool) and `tool-end.txt` (the
    end of the output of the tool, only if the run failed). See
    [../baselines.md](../baselines.md#result-files) for the lines that
    such a run adds to `run.txt`.
- `seed-sets/`: only with `--new-seed-sets`.
- `coverage/`: the coverage reports of `--replay` (see
  [Replay the queues](#replay-the-queues)).

The module `grammar_mutator.campaign.report` writes the generated part. The
container runs it at the end of a campaign. If `README.md` does not exist, the
module writes one with the headings and the markers. To write it again, for
example after you edit the hand-written part:

```bash
uv run python -m grammar_mutator.campaign.report doc/campaigns/<date>
```

Add `--check` to see if the file is up to date. `make test-python` checks
every committed result with the markers. Do not edit the generated part by
hand.

## How to compare two results

Compare two results only if most lines of their `versions.txt` files have
the same values. These lines can be different: `mutator_ref`,
`mutator_commit`, `working_tree`, `tools_commit`, `image_id`, `command`,
`work_folder`, `resume`, and the `env_` lines. Also, `platform.txt` must show
the same machine (`host_system`, `host_cpu`, and the Docker CPUs and memory)
with the same settings (`core_pattern` and the `cpufreq_` lines).
The `env_` lines are the mutator settings. If they are different, the
comparison shows the effect of the settings. The `run_mode` line must be the
same, because the runs at the same time share the L3 cache and the memory.
The `seed_count` and `seed_max_bytes` lines must be the same too, because
another subset gives the runs other seeds.

With `-t`, AFL++ skips a seed that times out and does not stop. So a slower
CPU can change the seeds that a run uses, while the seed hashes stay the
same. Look at the seeds that timed out before you compare two runs.

The generated part has these tables:

- Runs: the executions per second, the edges, the corpus size, the crashes,
  and the hangs of each run. The note column names a run of another
  mutator commit or run mode than `versions.txt`. It also names the seeds
  that timed out and the resumes of a run.
- Repeats (only with `--repeat`): the median, the lowest, and the highest
  edges, the median executions per second, and the median share of OK
  results of the repeats of each run.
- Coverage over time: the edges at 15 minutes, 1 hour, 2 hours, and 4 hours.
- Finds by stage: the queue entries of each run by the stage that found
  them.
- Validity by stage: the outputs of each stage, and the shares of the
  harness results of their runs. The table shows only if a harness reported
  and the statistics files have the stage values. A line under the table
  tells if the sums over the stages are equal to the totals.
- Stage weights (only for runs whose weights changed, for example with
  `--env STAGE_WEIGHTS=adaptive`): the weights of the random, random
  recursive, and splicing mutations. The table gives the first, the last,
  the lowest, and the highest weight in the statistics file.
- Parse cache: the parse counts, the ANTLR prediction states, and the heap,
  next to the `cache` mode result in
  [../benchmarks/2026-11-27-2/](../benchmarks/2026-11-27-2/README.md). If
  the statistics files have them, the table also shows the parses by source
  and the new entries that got the tree of a fuzz or trim output (see
  [../statistics-file.md](../statistics-file.md)).

## Results

- [2026-11-29](2026-11-29/README.md): release 1.3.0, the committed seed
  sets, and the AFL++ defaults. This is the first baseline.
- [2026-11-29-2](2026-11-29-2/README.md): as 2026-11-29, but at most 100
  mutations of each kind for each queue entry. `js-custom` and
  `ruby-custom`, 1 hour each. Neither run found more edges than the
  baseline in its first hour.
- [2026-11-29-3](2026-11-29-3/README.md): as 2026-11-29-2, and also at most
  100 trimming steps. `js-custom`, 1 hour. In 1 hour, it found more edges,
  queue entries, and crash files than the baseline `js-custom` in 4 hours.
- [2026-12-01](2026-12-01/README.md): the first baseline on a Linux host
  with an AMD Ryzen 5 3600X. The mutator of `439db42`, the committed seed
  sets, and the AFL++ defaults. The four runs ran at the same time
  (`--parallel`). Do not compare it with the results above: they ran on
  another machine.
- [2026-12-01-2](2026-12-01-2/README.md): as 2026-11-29-3, on the machine
  of 2026-12-01. `js-custom`, 1 hour, alone on one core. In 1 hour, it
  found more edges, queue entries, and crash files than the baseline
  `js-custom` of 2026-12-01 in 4 hours.
- [2026-12-02](2026-12-02/README.md): the first of four campaigns that
  choose the default of `TRIMMING_STEPS`. `js-custom` and `ruby-custom`,
  1 hour, at most 100 trimming steps. Its README compares the four
  results. The default became 100.
- [2026-12-02-2](2026-12-02-2/README.md): as 2026-12-02, but at most 200
  trimming steps. It ran at the same time as 2026-12-02.
- [2026-12-02-3](2026-12-02-3/README.md): as 2026-12-02, and also at most
  100 mutations of each kind for each queue entry.
- [2026-12-02-4](2026-12-02-4/README.md): as 2026-12-02-3, but at most 200
  trimming steps. It ran at the same time as 2026-12-02-3.
