/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

   The status channel between the harness of a target and the mutator.

   The mutator makes a System V shared memory segment before AFL++ starts the
   forkserver, and puts its id in the environment variable GM_STATUS_ENV. The
   harness attaches the segment with gm_status_attach() and writes one record
   with gm_status_report() for each run. The mutator reads the record after
   each run and sets `result` to GM_RESULT_NONE again.

   A harness includes only this file. It needs no library of the mutator. A
   harness that runs without the mutator gets NULL from gm_status_attach(),
   and gm_status_report() then does nothing.

 */

#ifndef __GRAMMAR_MUTATOR_STATUS_H__
#define __GRAMMAR_MUTATOR_STATUS_H__

#include <errno.h>
#include <stdint.h>
#include <stdlib.h>
#include <sys/ipc.h>
#include <sys/shm.h>

#ifdef __cplusplus
extern "C" {

#endif

// The environment variable with the id of the segment
#define GM_STATUS_ENV "GRAMMAR_MUTATOR_STATUS_SHM_ID"

// The first field of the record: "GMS1"
#define GM_STATUS_MAGIC 0x31534d47u

// The version of the record
#define GM_STATUS_VERSION 1

// The size of the segment
#define GM_STATUS_SHM_SIZE 4096

// `stop` when the harness does not know where the run stopped
#define GM_STOP_NONE UINT32_MAX

// The result of a run
enum {

  GM_RESULT_NONE = 0,    // no report: no harness, a crash, or a timeout
  GM_RESULT_OK = 1,      // the input ran with no error
  GM_RESULT_SYNTAX = 2,  // the parser of the target rejected the input
  GM_RESULT_ERROR = 3,   // the input parsed, and the run stopped at an error
  GM_RESULT_OTHER = 4    // another failure that the harness defines

};

// The number of result values
#define GM_RESULT_COUNT 5

// The status record. The mutator sets `magic` and `version`. The harness
// writes `error` and `stop`, adds 1 to `reports`, and writes `result` last.
typedef struct {

  uint32_t magic;
  uint32_t version;
  uint32_t reports;  // the number of reports in this segment
  uint32_t result;   // GM_RESULT_*
  uint32_t error;    // the error class that the harness defines; 0 = none
  uint32_t stop;     // byte offset in the input where the run stopped
  uint32_t reserved[10];

} gm_status_t;

// Attach the segment of the mutator. Return NULL if the variable is not set or
// is not a number, if the attach fails, or if the record is not version 1.
static inline gm_status_t *gm_status_attach(void) {

  const char *text = getenv(GM_STATUS_ENV);
  if (!text || !*text) return NULL;

  char *end = NULL;
  errno = 0;
  long id = strtol(text, &end, 10);
  if (errno || *end || id < 0 || id > INT32_MAX) return NULL;

  void *mem = shmat((int)id, NULL, 0);
  if (mem == (void *)-1) return NULL;

  gm_status_t *s = (gm_status_t *)mem;
  if (s->magic != GM_STATUS_MAGIC || s->version != GM_STATUS_VERSION) {

    shmdt(mem);
    return NULL;

  }

  return s;

}

// Write the status of this run. `stop` is a byte offset in the input, or
// GM_STOP_NONE. Do nothing if `s` is NULL.
static inline void gm_status_report(gm_status_t *s, uint32_t result,
                                    uint32_t error, uint32_t stop) {

  if (!s) return;
  volatile gm_status_t *v = s;
  v->error = error;
  v->stop = stop;
  v->reports = v->reports + 1;
  v->result = result;

}

#ifdef __cplusplus

}

#endif

#endif
