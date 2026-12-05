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

#include "tree_mutation.h"
#include "f1_c_fuzz.h"
#include "chunk_store.h"

static size_t max_tree_len = 1000;

void tree_set_max_len(size_t max_len) {

  max_tree_len = max_len;

}

// The tries of the random and splicing mutations. A try fails if the new
// subtree has the same text as the node that it replaces, because the output
// then has the bytes of the input.
#define MUTATION_TRIES 8

// Set `out` to the records of the generated node_t tree `root`, and free
// `root`. Return false if `root` is NULL or if memory runs out.
static bool take_generated(ftree_t *out, node_t *root) {

  ftree_clear(out);
  bool ok = root && ftree_from_node(out, root);
  node_free(root);
  return ok;

}

// Return the output of a try: `tree` with the node `node` replaced by the root
// of `d`. Below the root, a donor root of another type does not replace the
// node, and the output is a copy of `tree`.
static tree_t *try_output(tree_t *tree, uint32_t node, const ftree_t *d) {

  if (node && d->nodes[0].type != tree->ft.nodes[node].type)
    return tree_clone(tree);
  return tree_replace(tree, node, d, 0);

}

// Pick a non-terminal node with the counts of tree_get_size. Return FT_NONE if
// the tree has no counts or no such node.
static uint32_t pick_node(tree_t *tree) {

  if (unlikely(!tree->nt_size)) return FT_NONE;
  return ftree_pick_non_term(&tree->ft, tree->nt_size);

}

tree_t *random_mutation(tree_t *tree) {

  if (unlikely(!tree)) return NULL;

  ftree_t gen;
  ftree_init(&gen);
  for (int i = 0; i < MUTATION_TRIES; ++i) {

    // Randomly pick a node in the tree
    uint32_t node = pick_node(tree);
    if (unlikely(node == FT_NONE)) {

      // The tree has no counts, or its counts are 0
      fprintf(stderr, "The tree has no node to pick (%s)\n", __func__);
      ftree_free(&gen);
      return NULL;

    }

    // Generate a new subtree
    gen_func_t gen_func = gen_funcs[tree->ft.nodes[node].type];
    int        consumed = 0;
    if (unlikely(
            !take_generated(&gen, gen_func(max_tree_len, &consumed, -1)))) {

      ftree_free(&gen);
      return NULL;

    }

    if (ftree_text_equal(&tree->ft, node, &gen, 0)) continue;

    tree_t *mutated_tree = try_output(tree, node, &gen);
    ftree_free(&gen);
    return mutated_tree;

  }

  // Each try gave the same text, so the output has the bytes of the input
  ftree_free(&gen);
  return tree_clone(tree);

}

tree_t *rules_mutation(tree_t *tree, uint32_t node, uint32_t rule_id) {

  if (unlikely(!tree)) return NULL;
  if (unlikely(node >= tree->ft.n)) return NULL;
  uint32_t type = tree->ft.nodes[node].type;
  if (unlikely(type == 0)) return NULL;
  if (unlikely(rule_id >= node_num_rules[type])) return NULL;

  // Note: this may not be an error case
  if (unlikely(tree->ft.nodes[node].rule == rule_id)) return NULL;

  // Generate a new subtree
  ftree_t gen;
  ftree_init(&gen);
  gen_func_t gen_func = gen_funcs[type];
  int        consumed = 0;
  tree_t    *mutated_tree = NULL;
  if (take_generated(&gen, gen_func(max_tree_len, &consumed, rule_id)))
    mutated_tree = tree_replace(tree, node, &gen, 0);
  ftree_free(&gen);
  return mutated_tree;

}

size_t rules_mutation_count(tree_t *tree) {

  if (unlikely(!tree)) return 0;

  const ftree_t *t = &tree->ft;
  size_t         ret = 0;
  for (uint32_t i = 0; i < t->n;) {

    const fnode_t *f = &t->nodes[i];
    if (f->type == 0) {

      ++i;
      continue;

    }

    // The count does not go into the subtree of a node type without rules
    if (unlikely(node_num_rules[f->type] <= 0)) {

      i += f->size;
      continue;

    }

    // An unknown rule id has no skipped alternative, so count every rule.
    ret += f->rule >= node_num_rules[f->type] ? node_num_rules[f->type]
                                              : node_num_rules[f->type] - 1;
    ++i;

  }

  return ret;

}

// The number of bytes that a subtree serializes to
static size_t subtree_data_len(const ftree_t *t, uint32_t i) {

  size_t data_len = 0;
  for (uint32_t k = i; k < i + t->nodes[i].size; ++k)
    if (t->nodes[k].size == 1) data_len += t->nodes[k].val_len;
  return data_len;

}

tree_t *random_recursive_mutation(tree_t *tree, uint8_t n, size_t max_growth) {

  if (unlikely(!tree)) return NULL;

  // Pick the edge and check the growth on the original tree. A failed check
  // then costs no copy of the tree.
  uint32_t parent, child;
  if (!tree->re_size ||
      !ftree_pick_recursion_edge(&tree->ft, tree->re_size, &parent, &child)) {

    // no recursion edge, return a copy of the original one
    return tree_clone(tree);

  }

  size_t num = (size_t)1 << n;

  // Every repetition adds the parent without the tail to the input. Check it
  // before the repetitions are built, which may need much memory.
  size_t parent_len = subtree_data_len(&tree->ft, parent);
  size_t tail_len = subtree_data_len(&tree->ft, child);
  if ((parent_len - tail_len) * num > max_growth) return NULL;

  // Build the subtree of `num + 1` copies of the parent, each one in the place
  // of the tail of the one before, and the tail at the bottom. `layer` is the
  // subtree of the parent. `chain` holds `copies` copies of the parent. Its
  // tail is at `copies * tail`, because each copy puts the same number of
  // records before its tail. A chain with its tail replaced by a copy of
  // itself has twice the copies.
  const uint32_t tail = child - parent;
  ftree_t        layer, chain, next;
  ftree_init(&layer);
  ftree_init(&chain);
  ftree_init(&next);
  bool     ok = ftree_append(&layer, FT_NONE, &tree->ft, parent) != FT_NONE &&
                ftree_clone(&chain, &layer);
  uint32_t copies = 1;
  for (uint8_t k = 0; ok && k < n; ++k) {

    ok = ftree_replace(&next, &chain, copies * tail, &chain, 0);
    ftree_t swap = chain;
    chain = next;
    next = swap;
    copies *= 2;

  }

  // The last copy goes on top: the parent with the chain in place of its tail
  ok = ok && ftree_replace(&next, &layer, tail, &chain, 0);

  tree_t *mutated_tree = ok ? tree_replace(tree, parent, &next, 0) : NULL;
  ftree_free(&layer);
  ftree_free(&chain);
  ftree_free(&next);
  return mutated_tree;

}

tree_t *splicing_mutation(tree_t *tree) {

  if (unlikely(!tree)) return NULL;

  ftree_t donor;
  ftree_init(&donor);
  for (int i = 0; i < MUTATION_TRIES; ++i) {

    // randomly pick a node in the tree
    uint32_t node = pick_node(tree);
    if (unlikely(node == FT_NONE)) {

      // The tree has no counts, or its counts are 0
      fprintf(stderr, "The tree has no node to pick (%s)\n", __func__);
      ftree_free(&donor);
      return NULL;

    }

    // pick a subtree, in which the root type is the same as the picked node,
    // from the chunk store. A try without a chunk also fails.
    node_t *chunk =
        chunk_store_peek_alternative_node(tree->ft.nodes[node].type);
    if (!chunk) continue;

    ftree_clear(&donor);
    if (unlikely(!ftree_from_node(&donor, chunk))) {

      // Out of memory: the output has the bytes of the input
      ftree_free(&donor);
      return tree_clone(tree);

    }

    if (ftree_text_equal(&tree->ft, node, &donor, 0)) continue;

    tree_t *mutated_tree = try_output(tree, node, &donor);
    ftree_free(&donor);
    return mutated_tree;

  }

  // Each try gave the same text or no chunk, so the output has the bytes of the
  // input
  ftree_free(&donor);
  return tree_clone(tree);

}
