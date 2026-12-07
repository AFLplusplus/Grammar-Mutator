Harness Status
===

A harness can tell the mutator how each run of the target ended.
The input ran with no error, the parser of the target rejected it, or the run stopped at an error.
The mutator counts these results for its fuzz outputs in the [statistics file](statistics-file.md).
The counts show how many outputs the target accepts, which coverage alone does not show.
The mutator works the same way without a harness that reports. The counts then show "no report".

## The Channel

The channel is a System V shared memory segment that holds one status record.
The target gets the id of the segment from an environment variable.
So the harness needs no file, no pipe, and no library of the mutator:

![The status channel between the mutator, the shared record, and the harness](harness-status/channel.svg)

1. `afl_custom_init` makes the segment before AFL++ starts the target. It puts the id of the segment in the environment variable `GRAMMAR_MUTATOR_STATUS_SHM_ID`. The target gets this variable from `afl-fuzz`.
2. The harness attaches the segment once, with `gm_status_attach()`.
3. At the end of each run, the harness writes the record with `gm_status_report()`.
4. `afl_custom_post_run` reads the record after each run of the target, and counts the result.
5. The mutator then sets the result to `GM_RESULT_NONE`, so a run with no report reads as no report.

AFL++ calls `afl_custom_post_run` from version 4.09c.
With an older AFL++, all five counts stay 0.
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

## Sample Harness

[campaign/harness/jerry-status.c](../campaign/harness/jerry-status.c) is a sample harness for JerryScript.
It runs the files of its command line as the `jerry` shell does.
It reports the `jerry_error_t` value of an unhandled exception as the error class.
For a parse error, the stop offset is the location in the error message. For a run error, it is the location of the last throw in the input.
The line information of JerryScript makes this location exact only to the line.
It can be in an earlier statement on the same line.
In top-level code, it can be on an earlier line.
The smoke campaign runs this harness in its `js-status` run (see [campaigns/README.md](campaigns/README.md)).
