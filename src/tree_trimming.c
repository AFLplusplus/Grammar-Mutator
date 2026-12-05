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

#include "f1_c_fuzz.h"
#include "tree_trimming.h"

tree_t *subtree_trimming(tree_t *tree, uint32_t node) {

  if (unlikely(!tree || node >= tree->ft.n)) return NULL;

  // A terminal node has no minimal subtree
  uint32_t type = tree->ft.nodes[node].type;
  if (unlikely(type == 0)) return NULL;

  // generate the minimal subtree
  gen_func_t gen_func = gen_funcs[type];
  int        consumed = 0;
  node_t    *min_node = gen_func(0, &consumed, -1);
  ftree_t    min;
  ftree_init(&min);

  tree_t *trimmed_tree = NULL;
  if (min_node && ftree_from_node(&min, min_node))
    trimmed_tree = tree_replace(tree, node, &min, 0);
  node_free(min_node);
  ftree_free(&min);
  return trimmed_tree;

}

tree_t *recursive_trimming(tree_t *tree, uint32_t child) {

  if (unlikely(!tree)) return NULL;

  // If there is no edge, return the original tree. The root has no parent, so
  // it has no edge.
  if (child == FT_NONE || child == 0) return tree_clone(tree);
  if (unlikely(child >= tree->ft.n)) return NULL;

  // The tail takes the place of its parent. If the parent is the root, the
  // result is the tail.
  return tree_replace(tree, tree->ft.nodes[child].parent, &tree->ft, child);

}
