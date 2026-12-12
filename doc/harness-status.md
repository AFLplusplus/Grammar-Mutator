Harness Status
===

A harness can tell the mutator how each run of the target ended.
The input ran with no error, the parser of the target rejected it, or the run stopped at an error.
The mutator counts these results for its fuzz outputs in the [statistics file](statistics-file.md), in total and for each stage.
The counts show how many outputs the target accepts, which coverage alone does not show.
The mutator works the same way without a harness that reports. The counts then show "no report".

## The Channel

The channel is a System V shared memory segment that holds one status record.
The target gets the id of the segment from an environment variable.
So the harness needs no file, no pipe, and no library of the mutator:

![The status channel between the mutator, the shared record, and the harness](images/harness-status-channel.svg)

1. `afl_custom_init` makes the segment before AFL++ starts the target. It puts the id of the segment in the environment variable `GRAMMAR_MUTATOR_STATUS_SHM_ID`. The target gets this variable from `afl-fuzz`.
2. The harness attaches the segment once, with `gm_status_attach()`.
3. At the end of each run, the harness writes the record with `gm_status_report()`.
4. `afl_custom_post_run` reads the record after each run of the target, and counts the result. It counts the result also for the stage of the output (see [Results for Each Stage](statistics-file.md#results-for-each-stage)). With `STAGE_WEIGHTS=adaptive`, the OK results also change the weights of the mutations (see [Adaptive Weights](mutations.md#adaptive-weights)).
5. The mutator then sets the result to `GM_RESULT_NONE`, so a run with no report reads as no report.

AFL++ calls `afl_custom_post_run` from version 4.09c.
With an older AFL++, all five counts stay 0, and the counts of each stage also stay 0.
The mutator counts only the runs of the fuzz outputs, not the calibration runs, the trim runs, or the runs of other AFL++ stages.
A crash or a timeout before the report gives "no report". A report stays if the target crashes after it.

## Writing a Harness

The harness includes [include/grammar_mutator_status.h](../include/grammar_mutator_status.h).
It attaches the segment once, and writes one record at the end of each run:

```c
#include "grammar_mutator_status.h"

int main(int argc, char **argv) {
  gm_status_t *status = gm_status_attach();  // NULL without the mutator
  /* ... read the input, parse it, and run it ... */
  if (parse_failed)
    gm_status_report(status, GM_RESULT_SYNTAX, error_class, stop_offset);
  else if (run_failed)
    gm_status_report(status, GM_RESULT_ERROR, error_class, stop_offset);
  else
    gm_status_report(status, GM_RESULT_OK, 0, input_length);
  return 0;
}
```

Without the mutator, `gm_status_attach()` gives NULL, and `gm_status_report()` then does nothing.
So the same harness also runs outside AFL++.

The record has these fields:

| Field | Meaning |
|---|---|
| `result` | `GM_RESULT_OK` (1), `GM_RESULT_SYNTAX` (2), `GM_RESULT_ERROR` (3), or `GM_RESULT_OTHER` (4). The mutator sets it to `GM_RESULT_NONE` (0) after each run, so a run with no report reads as 0. |
| `error` | The error class. The harness defines the values; 0 means none. |
| `stop` | The byte offset in the input where the run stopped, or `GM_STOP_NONE` if the harness does not know it. |

## Deferred Start

A harness that is built with an AFL++ compiler (`afl-clang-fast`, `afl-clang-lto`, or `afl-gcc-fast`) can start the fork server late.
AFL++ calls this the deferred fork server.
Each run is then a copy of the process at the call of `__AFL_INIT()`.
So the work before the call runs once, not once for each run.
The JerryScript and mruby harnesses call `harness_start()` of [harness-common.h](../campaign/harness/harness-common.h).
It writes the output that waits in a buffer, and then calls `__AFL_INIT()`.
The AFL++ compilers set the macro `__AFL_HAVE_MANUAL_CONTROL`.
With another compiler, the macro is not set, and `harness_start()` does nothing.
The harness then works as before, if the common work has no error.

The common work is the engine start and the run of all files but the last.
For JerryScript, an earlier file is the helper script `shims.js`.
Each run reads and runs only the last file, the test file of the run.
The harness reads the test file after the call, because AFL++ writes the file again for each run.
The harness attaches the status segment before the call, because the mutator makes the segment before the fork server starts.
Each run still writes its own report.

The common work never gives a report.
If an earlier file fails, the harness prints the error and stops.
Its exit code is 1, or for mruby the status of a call of `exit`.
It stops before the fork server starts, so no run exists to report on.
`afl-fuzz` then stops at the start with "Fork server handshake failed".
It says that the target terminated before the handshake.
Set `AFL_DEBUG_CHILD=1` to see the error of the harness above this message.

Some builds have no deferred start, for example gcc in QEMU mode, or a fork server at `main`.
There, `afl-fuzz` does not stop at the start.
The same failure then happens in each run.
The harness stops with the same exit code and writes no report.
Before the deferred start, these runs reported `GM_RESULT_OTHER`.
Now the [statistics file](statistics-file.md) counts all these runs in `status_none` and `<stage>_none`.
Run alone, the harness prints the error and exits with the same code.

The state of the engine is the same at the start of each run.
So the random seed of the engine (for example `Math.random` in JerryScript, or `Random` in mruby) is the same in each run.

## Sample Harnesses

The sample harnesses are in [campaign/harness/](../campaign/harness/).
The JerryScript and mruby harnesses share the code that reads an input file ([harness-common.h](../campaign/harness/harness-common.h)).
The campaign image builds them and checks them with `python -m grammar_mutator.campaign.harness_check jerry|mruby|qjs HARNESS TARGET`.
The check runs the harness on small files.
It compares the record and the exit code with the expected values.
It also compares the exit code with the exit code of the target.

### JerryScript

[campaign/harness/jerry-status.c](../campaign/harness/jerry-status.c) is a sample harness for JerryScript.
It runs the files of its command line as the `jerry` shell does.
The fork server starts before the last file (see [Deferred Start](#deferred-start)).
It reports the `jerry_error_t` value of an unhandled exception as the error class.
For a parse error, the stop offset is the location in the error message. For a run error, it is the location of the last throw in the input.
The line information of JerryScript makes this location exact only to the line.
It can be in an earlier statement on the same line.
In top-level code, it can be on an earlier line.
The smoke campaign runs this harness in its `js-status` run (see [campaigns/README.md](campaigns/README.md)).

### mruby

[campaign/harness/mruby-status.c](../campaign/harness/mruby-status.c) is a sample harness for mruby 4.0.0.
It runs a file as the `mruby` command runs its program file.
More files run in order, each with its own top-level local variables, as the `-r` option of `mruby` loads them.
An error or a call of `exit` in an earlier file ends the run with no report.
The fork server starts before the last file (see [Deferred Start](#deferred-start)).
For the last file, the results are:

| Result | Error class | Stop offset | When |
|---|---|---|---|
| `GM_RESULT_SYNTAX` | 1 (`SyntaxError`) | The last byte that the lexer read when it found the first error | The mruby parser rejected the file |
| `GM_RESULT_SYNTAX` | 3 (`ScriptError`) | `GM_STOP_NONE` | The code generation failed, for example for a method with 32 parameters ("too many formal arguments") |
| `GM_RESULT_ERROR` | The class of the exception | The start of the line of the innermost frame in the file | The run stopped at an exception. A `SyntaxError` of `eval` at run time is also an error of the run. |
| `GM_RESULT_OK` | 0 | The length of the file | The run ended with no exception |
| `GM_RESULT_OK` | 0 | As for an exception | The run called `exit` (only with the mruby-exit gem) |

The error class is the number of the exception class in the list at the top of the file.
For example, 1 is `SyntaxError`, and 4 is `NoMethodError`.
For a parse error, the stop offset is the bad token if the token has one byte.
For a run error, mruby keeps only the line.
`exit` needs the mruby-exit gem, which the default build of mruby 4.0.0 does not have.
So in the campaign image, `exit` is an undefined method, and it gives `GM_RESULT_ERROR` with `NoMethodError`.
The harness compiles with the flags of `mruby-config`, because the flags of the mruby build change its data structures.
The smoke campaign runs this harness in its `ruby-status` run.

### QuickJS

[campaign/harness/qjs-status.c](../campaign/harness/qjs-status.c) is a sample harness for QuickJS (version 2021-03-27, commit `2788d71e`).
It runs the files of its command line as `qjs --script -I FILE ... LAST_FILE` does.
Each file is a script, also if it starts with `import` or `export`.
An exception of the compile step of the last file is `GM_RESULT_SYNTAX`. An exception of the run is `GM_RESULT_ERROR`, also when it is a `SyntaxError` (for example from `JSON.parse`).

The error class uses the numbers of `jerry_error_t`, so the JerryScript and QuickJS harnesses give the same number for the same class:

| Class | Exception |
|---:|---|
| 0 | A thrown value that is not an error object, for example `throw 5` |
| 1 | `Error`, or an error object with none of the prototypes below in its chain |
| 2 | `EvalError` |
| 3 | `RangeError` |
| 4 | `ReferenceError` |
| 5 | `SyntaxError` |
| 6 | `TypeError` |
| 7 | `URIError` |
| 8 | `AggregateError` |
| 9 | `InternalError` (QuickJS only: a full stack or full memory) |

The class comes from the first of these prototypes in the prototype chain of the error object.
So a subclass gets the class of its base, and a change of the `name` property does not change the class.
QuickJS gives the line of an error, but not the column.
So the stop offset of an error is `GM_STOP_NONE`. For `GM_RESULT_OK`, it is the length of the last file.

Each harness follows the shell of its engine for the jobs and the timers after the last file.
In both JavaScript harnesses, an unhandled rejection of a promise gives `GM_RESULT_OK`.
In qjs-status, an exception of a job or of a timer also keeps `GM_RESULT_OK`, because `qjs` prints it and keeps the exit code 0.
In jerry-status, an exception of a job gives `GM_RESULT_ERROR`.
A job that calls `std.exit()` ends the run before the report, so the run has no report.
The smoke campaign runs this harness in its `qjs-status` run.
