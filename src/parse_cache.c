/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

 */

#include "parse_cache.h"

#include <stdio.h>
#include <stdlib.h>

#include "tree.h"

uint32_t parse_cache_states_from_env(void) {

  const char *ptr = getenv("PARSE_CACHE_STATES");
  if (!ptr || !*ptr) return PARSE_CACHE_DEFAULT_STATES;

  uint32_t states = 0;
  for (const char *p = ptr; *p; ++p) {

    if (*p < '0' || *p > '9' ||
        states > (UINT32_MAX - (uint32_t)(*p - '0')) / 10) {

      fprintf(stderr,
              "[grammar mutator] warning: PARSE_CACHE_STATES must be a whole "
              "number from 0 to 4294967295. The mutator uses %u.\n",
              (unsigned)PARSE_CACHE_DEFAULT_STATES);
      return PARSE_CACHE_DEFAULT_STATES;

    }

    states = states * 10 + (uint32_t)(*p - '0');

  }

  return states;

}

bool parse_cache_check(uint32_t max_states) {

  if (max_states == 0) return false;

  size_t parser_states = 0;
  size_t lexer_states = 0;
  if (!tree_parser_cache_states(&parser_states, &lexer_states)) return false;
  if (parser_states + lexer_states <= max_states) return false;

  return tree_parser_cache_clear();

}
