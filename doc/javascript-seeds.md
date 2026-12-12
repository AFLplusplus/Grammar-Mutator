JavaScript Seeds from Engine Test Suites
===

This document gives a recipe that makes JavaScript seeds from the test suites of three JavaScript engines.
It also gives the result of one run.

The seeds decide the result of a campaign more than the mutation operators do.
The grammar mutator cannot make only valid programs.
So the seeds must bring declared variables, real API calls, and code that the engine compiles.
Engine test suites are the best public source of such code.

## Quick Start

You need:

- uv (see the [Prerequisites](../README.md#prerequisites)). The recipe needs only the standard library, so `PYTHONPATH=tools python3` also works.
- `git` 2.27 or later, and a network connection.
- About 3.3 GiB of disk space.
- A `.g4` build of the JavaScript grammar. A parse of one suite can use up to 7.1 GiB of memory.
- A JavaScript engine shell.

`DEST` is a work folder outside the repository.
The commands use JerryScript; [Engines](#engines) gives the commands of other engines.

```bash
# 1. Download the suites and write the seeds to DEST/seeds/<suite>/.
uv run python -m grammar_mutator.seeds.javascript fetch DEST

# 2. Keep the seeds that the engine runs without an error.
uv run python -m grammar_mutator.seeds.javascript filter \
    --cmd 'jerry {shims} {seed}' DEST/seeds DEST/jerry

# 3. Build the grammar, and parse the kept seeds into trees.
make GRAMMAR_FILE="grammars/g4/javascript/JavaScriptLexer.g4 grammars/g4/javascript/JavaScriptParser.g4" \
     G4_SUPPORT_DIR=grammars/g4/javascript/Cpp
for suite in test262 mjsunit jstests; do
  ./grammar_parser-javascript DEST/jerry/$suite DEST/trees
done
uv run python -m grammar_mutator.seeds.javascript count DEST/jerry DEST/trees

# 4. Fuzz.
mkdir -p out/default
cp -r DEST/trees out/default
export AFL_CUSTOM_MUTATOR_LIBRARY=./libgrammarmutator-javascript.so
export AFL_CUSTOM_MUTATOR_ONLY=1
afl-fuzz -i DEST/jerry -o out -- /path/to/jerry DEST/shims.js @@
```

- Put `DEST/shims.js` before `@@` in the target command. The engine must run it before each seed (see [shims.js](#shimsjs)).
- AFL++ reads the suite folders below `-i`. The mutator reads the trees from `out/default/trees` (see [Copying the Trees](../README.md#copying-the-trees)).
- To measure the parse rate of all the seeds, parse `DEST/seeds/$suite` instead.
- The recipe does not minimize the corpus. Do this next with `afl-cmin` and the instrumented engine.

## How It Works

### The Suites

| Suite name | Source | Folders |
|---|---|---|
| `test262` | [test262](https://github.com/tc39/test262), the conformance suite of the language | `test/annexB`, `built-ins`, `intl402`, `language`, `staging` |
| `mjsunit` | V8 | `test/mjsunit` |
| `jstests` | WebKit | `JSTests/stress`, `es6`, `ChakraCore`, `mozilla`, `regexp` |

The recipe (`tools/grammar_mutator/seeds/javascript.py`) pins each suite to one commit.

### fetch

`fetch` downloads only the needed folders of each suite at the pinned commit, to `DEST/src/`.
A second run with the same pins does not download again.
`DEST/seeds` must not exist, or it must be empty.

```
DEST/src/                               the downloaded suites
DEST/seeds/<suite>/<suite>_<path>.js    the seeds, one folder per suite
DEST/shims.js                           a copy of shims.js
DEST/summary.txt                        the pins, the counts, the drop reasons
```

The seed name is the path of the test file, with `/` and each unusual character changed to `_`.
AFL++ adds about 30 bytes to the name of an input file, and a file name has at most 255 bytes.
So the tool cuts a name longer than 200 bytes and adds a hash.

`fetch` drops these files, and `summary.txt` counts each reason for each suite:

| Reason | Dropped file |
|---|---|
| `negative-parse`, `negative-resolution` | A test262 test that must not parse, or must not resolve |
| `module`, `fixture` | A test262 module test, or a module helper (`*_FIXTURE.js`) |
| `harness` | A helper file: `mjsunit.js`, and `shell.js` and `browser.js` of `JSTests/mozilla` |
| `resources` | A file in a JSTests `resources/` folder |
| `too-large` | A file larger than 1,048,576 bytes, the largest AFL++ input |
| `slow-parse` | A file of the `EXCLUDE` list of the tool: alone, its parse takes more than 60 s |

`fetch` changes the text of a test in two cases only:

- A test262 test with the `onlyStrict` flag gets `"use strict";` at the top, as the test262 runners do.
- In mjsunit, a V8 runtime call `%Name(` becomes `__v8native("Name")(`. `shims.js` defines `__v8native`, and the arguments still run.

`%` is also the modulo operator, so the tool changes `%Name(` only where a call can start.
Examples are the start of a line and the text after `(`, `return`, or the head of an `if`, `while`, or `for`.
`_PREFIX_CHARS`, `_PREFIX_WORDS`, and `_CONTROL_WORDS` in the tool list these places.

### shims.js

The test files call shell functions, such as `assertEquals`, `print`, `$vm`, and `%OptimizeFunctionOnNextCall()`.
Other engines do not have them.
Also, an assert throws when a mutation changes a value.
An exception stops the seed, often before the engine compiles the code with the JIT.

So the engine runs `shims.js` first and then the seed, in one global context.
`fetch` copies the file from `tools/grammar_mutator/seeds/` to `DEST/shims.js`.
It defines the shell and harness functions of the three suites with these rules:

- An assert never throws: `assertEquals(1, 2)` does nothing.
- A callback or a string of code still runs, inside `try`/`catch`: `assertThrows(fn)` calls `fn`.
- A call on a shell object runs each function argument, never a string: `$vm.f(fn)` calls `fn`. `console` runs nothing.
- The assert functions are always replaced. Another name gets a shim only if the engine has no value for it, so `d8` and `jsc` keep their own helpers.
- The file uses ES5 syntax only and declares nothing at the top level. So a seed can declare the same name with `let`, `class`, or `function`.
- The file stays smaller than 10 KiB (10,240 bytes), because the engine parses it on each run.

Four shims do not run their code, because a real engine runs it in another thread, realm, or module: `new Worker(code)`, `Realm.eval(realm, code)`, `$262.agent.start(code)`, and `WScript.LoadModule(code)`.

These names get no shim:

- Built-ins, such as `Temporal` and `Intl`: a shim cannot add a built-in.
- The V8 WebAssembly test library (JerryScript has no WebAssembly), and the date library of the Mozilla tests (it is too large).
- A harness function that holds the test code, such as `generateBinaryTests`: a shim that does nothing hides that code.

**The accepted gap.** Many JSTests `stress` files define their own throwing helper, such as `shouldBe`, or throw inline.
The declaration of the seed replaces the shim, so a mutated value still throws, and the seed can stop early.
The recipe does not change these seeds.

### filter

`filter` runs the `--cmd` command once for each seed, without a shell.
It changes `{shims}` to the path of `shims.js` and `{seed}` to the path of the seed.
It copies a seed to the output folder, in its suite folder, if the command ends with status 0 within the time limit.
The output folder must not exist, or it must be empty.

| Option | Default | Meaning |
|---|---|---|
| `--cmd CMD` | (required) | The engine command. It must contain `{seed}`. |
| `--shims FILE` | `shims.js` next to the seed folder (`DEST/shims.js`) | The shims file. |
| `--timeout S` | 1 s, the default of AFL++ | The time limit of one run. |
| `-j N` | The number of CPUs | The number of runs at the same time. |

`filter` prints the kept, failed, timed-out, and crashed seeds of each suite, and the name and signal of each crash.
A crash is an engine bug or a problem of `shims.js`.
A loaded machine gives some time-outs, so the kept count can change a little from one run to the next.

#### Engines

| Engine | `--cmd` | Target command of `afl-fuzz` |
|---|---|---|
| JerryScript | `jerry {shims} {seed}` | `jerry DEST/shims.js @@` |
| V8 | `d8 {shims} {seed}` | `d8 DEST/shims.js @@` |
| JavaScriptCore | `jsc {shims} {seed}` | `jsc DEST/shims.js @@` |
| SpiderMonkey | `js -f {shims} -f {seed}` | `js -f DEST/shims.js -f @@` |
| QuickJS | `qjs --script -I {shims} {seed}` | `qjs --script -I DEST/shims.js @@` |

Each of these shells runs its file arguments in order, in one global context.
`qjs` runs only its first file argument, so `shims.js` comes with `-I`.
`--script` turns off the module detection of `qjs`, so a seed that starts with `import` or `export` is a script, as in the other shells.
A harness that runs inputs in one process must load `shims.js` itself.

### Parse

Run `grammar_parser-javascript` once for each suite, into one `trees` folder.
The tool keeps the trees that the folder already holds, and one process for each suite keeps the parser cache smaller.
`count` prints the number of seeds and trees of each suite.

`grammar_parser` has no time limit.
The threads share the parser cache, so some large JSTests files parse slowly when all threads run.
Then no new tree can come for a minute or more, but the run ends.

## Recorded Result

The run is on 2026-11-27, with the pins of the recipe and the JavaScript grammar of that date.

| Suite | Files | Dropped | Seeds | Trees | Kept by JerryScript |
|---|---:|---:|---:|---:|---:|
| test262 | 53,999 | 5,613 | 48,386 | 46,852 (96.8%) | 37,199 (76.9%) |
| mjsunit | 9,995 | 4 | 9,991 | 9,872 (98.8%) | 7,192 (72.0%) |
| jstests | 10,231 | 238 | 9,993 | 9,787 (97.9%) | 6,775 (67.8%) |
| total | 74,225 | 5,855 | 68,370 | 66,511 (97.3%) | 51,166 (74.8%) |

The Trees column counts the trees of all seeds, so the two last columns are independent.
49,929 of the 51,166 kept seeds have a tree.
A seed without a tree gets no grammar mutations.

Most filter drops come from the engine, not from the recipe.
test262 tests many built-ins that JerryScript v3.0.0 does not have, such as `Temporal`, `Intl`, and `Iterator`.

On an Apple M4 with 10 cores, the parse of all seeds of one suite takes 4 to 9 minutes.
`filter` takes 2.5 minutes for all suites.

The filter run uses a JerryScript v3.0.0 release build (`MinSizeRel`) with the default heap of 512 KB:

```bash
python3 tools/build.py --profile=es.next --lto=off --stack-limit=15 \
  --error-messages=on \
  --compile-flag=-Wno-enum-enum-conversion \
  --compile-flag=-Wno-unterminated-string-initialization
```

The two `--compile-flag` options are for Apple clang 21, which stops on two warnings without them.
Another compiler can need other flags, or none.
