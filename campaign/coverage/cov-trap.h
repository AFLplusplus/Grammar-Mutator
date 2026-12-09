/*
   The trap of the coverage builds (see doc/coverage.md). The image build
   makes traps.c from the trap lines of a proof file: for each function
   NAME, a function __wrap_NAME that calls cov_trap. The link option
   -Wl,--wrap=NAME sends each call of NAME to __wrap_NAME, so the archive
   member of NAME is not linked.

   cov_trap writes the profile of the coverage build, and stops the
   program. The exclude list names this file and traps.c. So a strict
   replay of a test case that gets to a trap fails. In the build with no
   coverage instrumentation, __llvm_profile_write_file is not defined.

 */

#ifndef COV_TRAP_H
#define COV_TRAP_H

#include <stdio.h>
#include <stdlib.h>

extern int __llvm_profile_write_file(void) __attribute__((weak));

static void cov_trap(const char *name) {

  fprintf(stderr, "cov-trap: the program called %s\n", name);
  if (__llvm_profile_write_file) __llvm_profile_write_file();
  abort();

}

#endif
