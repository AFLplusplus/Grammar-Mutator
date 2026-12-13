# Triage of the Crash Files

The campaign targets have no sanitizer. A run counts only the bugs that crash
the target by themselves. A read past a buffer, a use after free, or
undefined behavior that does not crash is lost. The triage replays the saved
crash files of the campaigns on builds with AddressSanitizer (ASan),
UndefinedBehaviorSanitizer (UBSan), and assertions. It groups the reports and
tells which reports are still in the current upstream code.

## How to Run It

```bash
campaign/run-campaign.sh --triage /path/to/results --ref <mutator commit>
```

`--triage DIR` finds each `crashes.tar.gz` below `DIR`, at any depth. So
`DIR` can be one campaign result or a folder of many results. The script
builds the triage image ([campaign/triage/Dockerfile](../campaign/triage/Dockerfile))
from the campaign image. One container with no network then does the steps
below. The report goes to `DIR/triage` (then `-2`, `-3`, ...), or to `--out`.

1. Take the AFL++ crash files (`crashes/id:*`, and `crashes/crashes.<time>/id:*`
   of a resumed run) of each archive. The engine comes from the run name:
   `js-` is JerryScript, `qjs-` is QuickJS, and `ruby-` is mruby. A Fuzzilli
   or Nautilus run, and another file in an archive, get a skip line.
2. Keep one copy of each file content. Each input keeps the list of its runs.
3. Run each input on the campaign build and on the upstream build of its
   engine, with a time limit of 5 s.
4. Group the reports, and write the report.

`--dry-run` of `in-container.sh` prints the archives that the triage takes.
The module `grammar_mutator.campaign.triage` has the steps as commands:
`collect`, `run`, and `report`.

## The Builds

| Engine | Campaign build | Upstream build |
|---|---|---|
| JerryScript | v3.0.0 | `b7069350` (2025-10-08) |
| mruby | 4.0.0 | `39021c3e` (2026-12-13) |
| QuickJS | `2788d71e` | `1cbb32a0` (2026-12-12) |

Each build uses the engine options of the status harness build, and links
the status harness of the runs. The JavaScript builds run `shims.js` before
the input, as the runs do. The compiler wrapper
[san-clang](../campaign/triage/san-clang) adds the sanitizer flags:

- `-fsanitize=address,undefined -fno-sanitize-recover=undefined -g -O1`;
- the assertions: the JerryScript Debug build type with `--logging=on`,
  `MRB_DEBUG` for mruby, and the default `assert` of QuickJS.

Some settings differ from a plain sanitizer build, because the plain build
stops an unchanged engine on an empty input or on a small normal program:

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

Each build ends with three checks. The engine library calls the ASan and
UBSan checks. The harness holds the ASan runtime. An empty input exits with
code 0. `/opt/triage/versions.txt` names the source of each build.

## The Report

The result folder holds:

| File | Content |
|---|---|
| `report.md`, `report.json` | the builds and the keys |
| `<engine>-<version>.json` | the result of each input on one build |
| `inputs/` | the smallest input of each key |
| `versions.txt` | the builds, the mutator commit, and the image |

The result of an input is one of four outcomes. Only a report is a bug:

- report: a sanitizer report, an assertion failure, or a signal;
- timeout: the run went past the time limit;
- exit: an exit code other than 0, with no report (for example a
  `SyntaxError`);
- clean: exit code 0.

A key is the kind of the report and the first three function names of the
program in the stack. The frames of the sanitizer runtime, of the C library,
and of the assertion functions do not count. For an assertion, the key also
has the assertion text. A stack overflow is a kind of its own, in a separate
table: the larger frames of a sanitizer build can cause it.

How to read a row: "Builds" gives the inputs of the key on each build. "On
upstream" is yes if the upstream build shows the key, so the bug is still
there. "Runs" gives the run folders that found the inputs.

A "no" does not always mean that upstream fixed the bug. The parentheses
give the outcome of the inputs of the key on each build that does not show
the key. "Other report" means a report with other frames: a function can have
another name in the other version. Read the row of that report too, and
compare the two before you decide that a bug is fixed.

The crash inputs stay in the result folder. Do not put a crash input of a
bug that is not public into the repository, a test, or a pull request.
