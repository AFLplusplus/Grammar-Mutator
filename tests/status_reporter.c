/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

   A helper of test_harness_status: a small harness that attaches the status
   segment of the mutator with grammar_mutator_status.h and reports once.

   Usage: status_reporter RESULT ERROR STOP
          status_reporter none        (attach, and write no report)

   The exit code is 0 if the harness found the segment, 3 if not, and 2 for
   a bad command line. The test starts it with fork and exec, as the
   forkserver starts a target.

 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "grammar_mutator_status.h"

int main(int argc, char **argv) {

  gm_status_t *status = gm_status_attach();
  if (argc == 2 && !strcmp(argv[1], "none")) return status ? 0 : 3;
  if (argc != 4) {

    fprintf(stderr, "Usage: %s RESULT ERROR STOP | none\n", argv[0]);
    return 2;

  }

  if (!status) return 3;
  gm_status_report(status, (uint32_t)strtoul(argv[1], NULL, 10),
                   (uint32_t)strtoul(argv[2], NULL, 10),
                   (uint32_t)strtoul(argv[3], NULL, 10));
  return 0;

}
