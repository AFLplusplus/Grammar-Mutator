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

#ifndef __OUTPUT_HASHES_H__
#define __OUTPUT_HASHES_H__

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {

#endif

// The default number of hashes (8 MiB) and the largest number (2 GiB)
#define OUTPUT_HASHES_DEFAULT 1048576
#define OUTPUT_HASHES_MAX 268435456

// A table of the hashes of the earlier outputs, with a fixed number of slots.
// A new hash replaces the old hash in its slot.
typedef struct output_hashes output_hashes_t;

// Read OUTPUT_HASHES. Unset or empty gives the default, and 0 turns the check
// off. A value that is not a whole number up to OUTPUT_HASHES_MAX gives a
// warning and the default.
uint32_t output_hashes_size_from_env(void);

// Make a table of "size" slots. NULL for 0 or if the memory is not available.
output_hashes_t *output_hashes_create(uint32_t size);
void             output_hashes_free(output_hashes_t *hashes);

// The hash of an output (XXH3, 64 bits). It is never 0.
uint64_t output_hash(const uint8_t *buf, size_t len);

// Return true if "hash" was not in its slot. The slot then holds it. Return
// false if the slot holds it already. A hash of 0 counts as 1.
bool output_hashes_add(output_hashes_t *hashes, uint64_t hash);

#ifdef __cplusplus

}

#endif

#endif
