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

#ifndef __CHUNK_STORE_INTERNAL_H__
#define __CHUNK_STORE_INTERNAL_H__

#include "chunk_store.h"

#ifdef __cplusplus
extern "C" {

#endif

// Instrumentation for tests: the number of nodes that the hash passes have
// visited. A linear hash visits each node of an added tree once.
extern size_t chunk_store_hashed_nodes;

// Instrumentation for tests: the base records that the text compares visit
extern size_t chunk_store_text_steps;

// For tests: the number of slots of the hash table
uint32_t chunk_store_table_slots(void);

// For tests: lower the largest number of chunks (CHUNK_STORE_MAX_CHUNKS)
void chunk_store_set_max_chunks(uint32_t n);

// For tests: the id of the chunk of the subtree `i` of `t`, or CHUNK_NONE if
// the store does not have it
uint32_t chunk_store_find(const ftree_t *t, uint32_t i);

// For tests: set the seen count of a chunk
void chunk_store_set_seen(uint32_t id, uint32_t seen);

#ifdef __cplusplus

}

#endif

#endif
