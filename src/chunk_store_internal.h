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

#include "map.h"
#include "tree.h"

#ifdef __cplusplus
extern "C" {

#endif

// The chunks of one node type, in the order that the store took them. A pick
// reads one chunk at its index, so the time of a pick does not grow with the
// number of chunks.
typedef struct chunk_list {

  node_t **nodes;
  size_t   size;
  size_t   cap;

} chunk_list_t;

// Map of chunk lists, one list for each node type
typedef map_t(chunk_list_t *) chunk_list_map_t;
extern chunk_list_map_t chunk_store;

// Map of node hashes to pointers to stored nodes
// in the chunk_store. This can quickly identify if
// a node already exists in the chunk_store, by searching
// this map for an existing hash.
typedef map_t(node_t *) node_map_t;
extern node_map_t seen_chunks;

// Instrumentation for tests: the number of nodes that the hash passes have
// visited. A linear hash visits each node of an added tree once.
extern size_t chunk_store_hashed_nodes;

// private functions
void hash_node(node_t *node, char dest[16 + 1]);
void chunk_store_take_node(node_t *node);

#ifdef __cplusplus

}

#endif

#endif
