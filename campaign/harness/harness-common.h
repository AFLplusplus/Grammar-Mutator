/*
   The parts that the sample harnesses share (see doc/harness-status.md of the
   mutator). They read an input file, make a byte offset fit the `stop`
   field of the status record, and start the AFL++ fork server late.

   A harness includes this file after grammar_mutator_status.h.

 */

#ifndef HARNESS_COMMON_H
#define HARNESS_COMMON_H

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#include "grammar_mutator_status.h"

// Start the AFL++ fork server (the deferred start). Each run is then a copy
// of the process at this call, so the work before it is done once. A harness
// calls this after the common work and before it reads the test file. Output
// that waits in a buffer is written first, so no run writes it again. A
// compiler that is not afl-clang-fast does nothing here.
#ifdef __AFL_HAVE_MANUAL_CONTROL
  #define harness_start() \
    do {                  \
                          \
      fflush(NULL);       \
      __AFL_INIT();       \
                          \
    } while (0)
#else
  #define harness_start() ((void)0)
#endif

// Read a whole file. Return NULL if it cannot be read.
static uint8_t *read_file(const char *path, size_t *len) {

  FILE *f = fopen(path, "rb");
  if (!f) return NULL;
  size_t   cap = 4096, n = 0;
  uint8_t *buf = malloc(cap);
  while (buf) {

    n += fread(buf + n, 1, cap - n, f);
    if (n < cap) break;
    uint8_t *more = realloc(buf, cap * 2);
    if (!more) {

      free(buf);
      buf = NULL;
      break;

    }

    buf = more;
    cap *= 2;

  }

  if (buf && ferror(f)) {

    free(buf);
    buf = NULL;

  }

  fclose(f);
  *len = n;
  return buf;

}

// A byte offset as a `stop` value. An offset that does not fit gives the
// largest value below GM_STOP_NONE.
static uint32_t stop_at(size_t off) {

  return off > GM_STOP_NONE - 1 ? GM_STOP_NONE - 1 : (uint32_t)off;

}

#endif
