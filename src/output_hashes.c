/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Written by Shengtuo Hu

   Copyright 2020 AFLplusplus Project. All rights reserved.

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

   A grammar-based custom mutator written for GSoC '20.

 */

#include <stdio.h>
#include <stdlib.h>

#include "output_hashes.h"

#define XXH_INLINE_ALL
#include "xxhash.h"

struct output_hashes {

  uint32_t  size;
  uint64_t *slots;  // 0: an empty slot

};

uint32_t output_hashes_size_from_env(void) {

  const char *ptr = getenv("OUTPUT_HASHES");
  if (!ptr || !*ptr) return OUTPUT_HASHES_DEFAULT;

  uint32_t size = 0;
  for (const char *p = ptr; *p; ++p) {

    if (*p < '0' || *p > '9' ||
        size > (OUTPUT_HASHES_MAX - (uint32_t)(*p - '0')) / 10) {

      fprintf(stderr,
              "[grammar mutator] warning: OUTPUT_HASHES must be a whole number "
              "from 0 to %u. The mutator uses %u.\n",
              (unsigned)OUTPUT_HASHES_MAX, (unsigned)OUTPUT_HASHES_DEFAULT);
      return OUTPUT_HASHES_DEFAULT;

    }

    size = size * 10 + (uint32_t)(*p - '0');

  }

  return size;

}

output_hashes_t *output_hashes_create(uint32_t size) {

  if (size == 0) return NULL;

  output_hashes_t *hashes = malloc(sizeof(output_hashes_t));
  if (!hashes) return NULL;

  hashes->size = size;
  hashes->slots = calloc(size, sizeof(uint64_t));
  if (!hashes->slots) {

    free(hashes);
    return NULL;

  }

  return hashes;

}

void output_hashes_free(output_hashes_t *hashes) {

  if (!hashes) return;
  free(hashes->slots);
  free(hashes);

}

uint64_t output_hash(const uint8_t *buf, size_t len) {

  uint64_t hash = XXH3_64bits(buf, len);
  return hash ? hash : 1;

}

bool output_hashes_add(output_hashes_t *hashes, uint64_t hash) {

  if (hash == 0) hash = 1;
  uint64_t *slot = &hashes->slots[hash % hashes->size];
  if (*slot == hash) return false;
  *slot = hash;
  return true;

}
