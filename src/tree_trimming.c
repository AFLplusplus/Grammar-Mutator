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

bool subtree_trimming(tree_t *tree, uint32_t node, tree_edit_t *edit) {

  if (unlikely(!tree || node >= tree->ft.n)) return false;

  // A terminal node has no minimal subtree
  uint32_t type = tree->ft.nodes[node].type;
  if (unlikely(type == 0)) return false;

  // generate the minimal subtree
  ftree_t *min = &edit->scratch;
  ftree_clear(min);
  int      consumed = 0;
  uint32_t root = gen_funcs[type](min, FT_NONE, 0, &consumed, -1);
  if (root == FT_NONE || min->oom) return false;

  edit->node = node;
  edit->root = 0;
  edit->from_base = false;
  edit->from_chunk = false;
  return true;

}

bool recursive_trimming(tree_t *tree, uint32_t child, tree_edit_t *edit) {

  if (unlikely(!tree)) return false;

  // If there is no edge, the output has the bytes of the input. The root has
  // no parent, so it has no edge.
  if (child == FT_NONE || child == 0) {

    edit->node = FT_NONE;
    return true;

  }

  if (unlikely(child >= tree->ft.n)) return false;

  // The tail takes the place of its parent. If the parent is the root, the
  // result is the tail.
  edit->node = tree->ft.nodes[child].parent;
  edit->root = child;
  edit->from_base = true;
  edit->from_chunk = false;
  return true;

}
