Harness Status
===

A harness can tell the mutator how each run of the target ended: with no error, a syntax error, or a run error.
The mutator counts these results for its fuzz outputs in the [statistics file](statistics-file.md), in total and for each stage.
So the counts show how many outputs the target accepts, which coverage alone does not show.
Without such a harness, the mutator works the same way, and the counts show "no report".

## The Channel

The channel is a System V shared memory segment with one status record.
The target gets the id of the segment from an environment variable.
So the harness needs no file, no pipe, and no library of the mutator:

![The status channel between the mutator, the shared record, and the harness](images/harness-status-channel.svg)

1. `afl_custom_init` makes the segment and puts its id in `GRAMMAR_MUTATOR_STATUS_SHM_ID`, which the target gets from `afl-fuzz`.
2. The harness attaches the segment once, with `gm_status_attach()`.
3. At the end of each run, the harness writes the record with `gm_status_report()`.
4. `afl_custom_post_run` reads the record and counts the result, in total and for the stage of the output. With `STAGE_WEIGHTS=adaptive`, the OK results also change the weights of the mutations (see [Adaptive Weights](mutations.md#adaptive-weights)).
5. The mutator sets the result to `GM_RESULT_NONE` again, so a run with no report reads as no report.

Only the runs of the fuzz outputs count, not the calibration runs, the trim runs, or the runs of other AFL++ stages.
A crash or a timeout before the report gives "no report", but a report stays if the target crashes after it.
AFL++ calls `afl_custom_post_run` from version 4.09c. With an older AFL++, all counts stay 0.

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
| `result` | `GM_RESULT_OK` (1), `GM_RESULT_SYNTAX` (2), `GM_RESULT_ERROR` (3), or `GM_RESULT_OTHER` (4). A run with no report reads as `GM_RESULT_NONE` (0). |
| `error` | The error class. The harness defines the values; 0 means none. |
| `stop` | The byte offset in the input where the run stopped, or `GM_STOP_NONE` if the harness does not know it. |

## Deferred Start

A harness that is built with an AFL++ compiler (`afl-clang-fast`, `afl-clang-lto`, or `afl-gcc-fast`) can start the fork server late.
AFL++ calls this the deferred fork server.
Each run is then a copy of the process at the call of `__AFL_INIT()`, so the work before the call runs only once:

![Two timelines: the fork server at main, and the deferred start](images/harness-deferred-start.svg)

The JerryScript and mruby harnesses call `harness_start()` of [harness-common.h](../campaign/harness/harness-common.h).
The work before the call is the engine start and the run of all files but the last (for JerryScript, the helper script `shims.js`).
`harness_start()` writes the output that waits in a buffer, so that no run writes it again, and then calls `__AFL_INIT()`.
The harness attaches the status segment before the call, because the mutator makes the segment before the fork server starts.
It reads the test file after the call, because AFL++ writes the file again for each run.
These AFL++ compilers set the macro `__AFL_HAVE_MANUAL_CONTROL`. With another compiler, `harness_start()` does nothing.
The QuickJS harness has no deferred start.

Each run starts with the same state of the engine.
So the random seed of the engine (for example `Math.random` in JerryScript, or `Random` in mruby) is the same in each run.

The work before the call never gives a report.
If an earlier file fails, the harness prints the error and stops.
The exit code is 1, or for mruby the status of a call of `exit`.
With the deferred start, this happens before the fork server starts.
So `afl-fuzz` stops at the start with "Fork server handshake failed".
Set `AFL_DEBUG_CHILD=1` to see the error of the harness above this message.
A build with no deferred start (for example gcc in QEMU mode) has the same failure in each run, with no report.
The statistics file then counts these runs in `status_none` and `<stage>_none`.

## Sample Harnesses

The sample harnesses are in [campaign/harness/](../campaign/harness/).
The campaign runs `js-status`, `ruby-status`, and `qjs-status` use them (see [campaigns/README.md](campaigns/README.md)).
The campaign image builds them and checks them with `python -m grammar_mutator.campaign.harness_check jerry|mruby|qjs HARNESS TARGET`.
The check runs the harness on small files.
It compares the record with the expected record, and the exit code with that of the target.

### JerryScript

[campaign/harness/jerry-status.c](../campaign/harness/jerry-status.c) runs the files of its command line as the `jerry` shell of JerryScript v3.0.0 does.
The error class is the `jerry_error_t` value of an unhandled exception (see the table of [QuickJS](#quickjs)).
For a parse error, the stop offset is the location in the error message.
For a run error, it is the location of the last throw in the input.
This location is exact only to the line.
It can be in an earlier statement on the same line, and in top-level code on an earlier line.

### mruby

[campaign/harness/mruby-status.c](../campaign/harness/mruby-status.c) runs a file as the `mruby` command of mruby 4.0.0 runs its program file.
More files run in order, each with its own top-level local variables, as the `-r` option of `mruby` loads them.
For the last file, the results are:

| Result | Error class | Stop offset | When |
|---|---|---|---|
| `GM_RESULT_SYNTAX` | 1 (`SyntaxError`) | The last byte that the lexer read when it found the first error | The mruby parser rejected the file |
| `GM_RESULT_SYNTAX` | 3 (`ScriptError`) | `GM_STOP_NONE` | The code generation failed (for example "too many formal arguments") |
| `GM_RESULT_ERROR` | The class of the exception | The start of the line of the innermost frame in the file | The run stopped at an exception. A `SyntaxError` of `eval` at run time is also an error of the run. |
| `GM_RESULT_OK` | 0 | The length of the file | The run ended with no exception |
| `GM_RESULT_OK` | 0 | As for an exception | The run called `exit` (only with the mruby-exit gem) |

The error class is the place of the exception class in the list at the top of the file (4 is `NoMethodError`).
For a parse error, the stop offset is the bad token if the token has one byte.
The default build of mruby 4.0.0 has no mruby-exit gem.
So in the campaign image, `exit` is an undefined method, and it gives `GM_RESULT_ERROR` with `NoMethodError`.
The harness compiles with the flags of `mruby-config`, because these flags change the data structures of mruby.

### QuickJS

[campaign/harness/qjs-status.c](../campaign/harness/qjs-status.c) is a sample harness for QuickJS (version 2021-03-27, commit `2788d71e`).
It runs the files of its command line as `qjs --script -I FILE ... LAST_FILE` does.
Each file is a script, also if it starts with `import` or `export`.
For the last file, an exception of the compile step gives `GM_RESULT_SYNTAX`.
An exception of the run gives `GM_RESULT_ERROR`, also for a `SyntaxError` (for example from `JSON.parse`).
An exception of an earlier file gives `GM_RESULT_OTHER`.
QuickJS gives the line of an error, but not the column.
So the stop offset of an error is `GM_STOP_NONE`. For `GM_RESULT_OK`, it is the length of the last file.

The two JavaScript harnesses use the numbers of `jerry_error_t`, so they give the same number for the same class:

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

After the last file, each JavaScript harness runs the jobs and the timers as the shell of its engine does.
In both, an unhandled rejection of a promise gives `GM_RESULT_OK`.
An exception of a job gives `GM_RESULT_ERROR` in jerry-status.
In qjs-status, an exception of a job or of a timer keeps `GM_RESULT_OK`, because `qjs` keeps the exit code 0.
A job that calls `std.exit()` ends the run before the report.
