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
#include "alt_weights.h"
#include "f1_c_fuzz.h"
#include "chunk_store.h"
#include "token_texts.h"
#include "utils.h"

static size_t max_tree_len = 1000;
static size_t regen_factor = 0;

void tree_set_max_len(size_t max_len) {

  max_tree_len = max_len;

}

// The number of bytes that a subtree serializes to
static size_t subtree_data_len(const ftree_t *t, uint32_t i) {

  size_t data_len = 0;
  for (uint32_t k = i; k < i + t->nodes[i].size; ++k)
    if (t->nodes[k].size == 1) data_len += t->nodes[k].val_len;
  return data_len;

}

void tree_set_regen_factor(size_t factor) {

  regen_factor = factor;

}

size_t regen_limit(size_t global, size_t min_cost, size_t factor,
                   size_t bytes) {

  if (!factor) return global;
  size_t limit = bytes > SIZE_MAX / factor ? SIZE_MAX : factor * bytes;
  if (limit < min_cost) limit = min_cost;
  if (limit < REGEN_MIN_LIMIT) limit = REGEN_MIN_LIMIT;
  return limit < global ? limit : global;

}

// The tries of the random and splicing mutations. A try fails if the new
// subtree has the same text as the node that it replaces, because the output
// then has the bytes of the input.
#define MUTATION_TRIES 8

size_t regen_limit_for(const ftree_t *tree, uint32_t node) {

  if (!regen_factor) return max_tree_len;
  return regen_limit(max_tree_len, node_min_lens[tree->nodes[node].type],
                     regen_factor, subtree_data_len(tree, node));

}

// The share of the child calls, in percent, that try a chunk of the store
// (POOL_FIRST_PERCENT). 0 turns the hook off.
static uint32_t pool_first_percent = 0;

// The picks of the hook for one child call. A pick fails if the text of the
// chunk is longer than the limit of the child.
#define POOL_TRIES 8

void tree_set_pool_first_percent(uint32_t percent) {

  pool_first_percent = percent < 100 ? percent : 100;

}

bool tree_pool_child(ftree_t *t, uint32_t parent, uint32_t type, int max_len,
                     int *consumed) {

  // No chunk fits in a limit below 0. Stop before any random draw.
  if (max_len < 0) return false;
  if (pool_first_percent < 100 && random_below(100) >= pool_first_percent)
    return false;

  for (int i = 0; i < POOL_TRIES; ++i) {

    uint32_t chunk = chunk_store_pick(type);
    if (chunk == CHUNK_NONE) return false;
    uint32_t len = chunk_store_text_len(chunk);
    if (len > (uint32_t)max_len) continue;

    // If memory runs out, the append sets `oom`, and generate() fails
    chunk_store_append(chunk, t, parent);
    *consumed = (int)len;
    return true;

  }

  return false;

}

// Generate a subtree to replace the node `node` of `tree` into the tree `out`,
// which this function clears first. The subtree has the type of the node. Its
// limit follows the size of the node (see regen_limit_for). With
// POOL_FIRST_PERCENT, parts below the root can come from the chunk store.
// With TOKEN_DICT, a token node can get a dictionary text. Return false if
// memory runs out.
static bool generate(ftree_t *out, const ftree_t *tree, uint32_t node,
                     int rule_id) {

  uint32_t type = tree->nodes[node].type;
  size_t   limit = regen_limit_for(tree, node);

  ftree_clear(out);
  int consumed = 0;
  gen_child_hook = pool_first_percent ? tree_pool_child : NULL;
  gen_token_hook = token_dict_gen_on() ? token_dict_gen_hook : NULL;
  uint32_t root = gen_funcs[type](out, FT_NONE, (int)limit, &consumed, rule_id);
  gen_child_hook = NULL;
  gen_token_hook = NULL;
  return root != FT_NONE && !out->oom;

}

// Set the edit of a try: the node `node` of `tree` gets the root of the
// scratch donor. Below the root, a donor root of another type does not replace
// the node, and the edit changes nothing.
static void set_try_edit(tree_t *tree, uint32_t node, tree_edit_t *edit) {

  bool other_type =
      node && edit->scratch[0].nodes[0].type != tree->ft.nodes[node].type;
  tree_edit_clear(edit);
  if (!other_type) tree_edit_add(edit, tree, node, TREE_DONOR_SCRATCH, 0, 0);

}

// Pick a non-terminal node with the counts of tree_get_size. Return FT_NONE if
// the tree has no counts or no such node.
static uint32_t pick_node(tree_t *tree) {

  if (unlikely(!tree->nt_size)) return FT_NONE;
  return ftree_pick_non_term(&tree->ft, tree->nt_size);

}

bool random_mutation(tree_t *tree, tree_edit_t *edit) {

  if (unlikely(!tree)) return false;

  tree_edit_clear(edit);
  for (int i = 0; i < MUTATION_TRIES; ++i) {

    // Randomly pick a node in the tree
    uint32_t node = pick_node(tree);
    if (unlikely(node == FT_NONE)) {

      // The tree has no counts, or its counts are 0
      fprintf(stderr, "The tree has no node to pick (%s)\n", __func__);
      return false;

    }

    // Generate a new subtree
    if (unlikely(!generate(&edit->scratch[0], &tree->ft, node, -1)))
      return false;

    if (ftree_text_equal(&tree->ft, node, &edit->scratch[0], 0)) continue;

    set_try_edit(tree, node, edit);
    return true;

  }

  // Each try gave the same text, so the output has the bytes of the input
  return true;

}

bool rules_mutation(tree_t *tree, uint32_t node, uint32_t rule_id,
                    tree_edit_t *edit) {

  if (unlikely(!tree)) return false;
  if (unlikely(node >= tree->ft.n)) return false;
  uint32_t type = tree->ft.nodes[node].type;
  if (unlikely(type == 0)) return false;
  if (unlikely(rule_id >= node_num_rules[type])) return false;

  // Note: this may not be an error case
  if (unlikely(tree->ft.nodes[node].rule == rule_id)) return false;

  // Generate a new subtree
  if (!generate(&edit->scratch[0], &tree->ft, node, (int)rule_id)) return false;
  tree_edit_clear(edit);
  tree_edit_add(edit, tree, node, TREE_DONOR_SCRATCH, 0, 0);
  return true;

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

    // Count each rule of a weight above 0, except the rule of the node. An
    // unknown rule id has no skipped alternative.
    bool own = f->rule < node_num_rules[f->type] &&
               alt_weights_get(f->type, f->rule) > 0;
    ret += alt_weights_rules_on(f->type) - (own ? 1 : 0);
    ++i;

  }

  return ret;

}

bool random_recursive_mutation(tree_t *tree, uint8_t n, size_t max_growth,
                               tree_edit_t *edit) {

  if (unlikely(!tree)) return false;

  // Pick the edge and check the growth on the original tree. A failed check
  // then costs no repetition.
  uint32_t parent, child;
  if (!tree->re_size ||
      !ftree_pick_recursion_edge(&tree->ft, tree->re_size, &parent, &child)) {

    // no recursion edge: the output has the bytes of the input
    tree_edit_clear(edit);
    return true;

  }

  size_t num = (size_t)1 << n;

  // Every repetition adds the parent without the tail to the input. Check it
  // before the repetitions are built, which may need much memory.
  size_t parent_len = subtree_data_len(&tree->ft, parent);
  size_t tail_len = subtree_data_len(&tree->ft, child);
  if ((parent_len - tail_len) * num > max_growth) return false;

  // The subtree of `num + 1` copies of the parent, each one in the place of
  // the tail of the one before, and the tail at the bottom
  if (!ftree_repeat(&edit->scratch[0], &tree->ft, parent, child, n))
    return false;
  tree_edit_clear(edit);
  tree_edit_add(edit, tree, parent, TREE_DONOR_SCRATCH, 0, 0);
  return true;

}

bool splicing_mutation(tree_t *tree, tree_edit_t *edit) {

  if (unlikely(!tree)) return false;

  tree_edit_clear(edit);
  for (int i = 0; i < MUTATION_TRIES; ++i) {

    // randomly pick a node in the tree
    uint32_t node = pick_node(tree);
    if (unlikely(node == FT_NONE)) {

      // The tree has no counts, or its counts are 0
      fprintf(stderr, "The tree has no node to pick (%s)\n", __func__);
      return false;

    }

    // pick a subtree, in which the root type is the same as the picked node,
    // from the chunk store. A try without a chunk also fails.
    uint32_t chunk = chunk_store_pick(tree->ft.nodes[node].type);
    if (chunk == CHUNK_NONE) continue;

    // The edit reads the chunk in the store. The records of the chunk are
    // built only if AFL++ keeps the output (tree_edit_apply).
    if (chunk_store_text_equal(chunk, &tree->ft, node)) continue;

    tree_edit_clear(edit);
    tree_edit_add(edit, tree, node, TREE_DONOR_CHUNK, chunk, 0);
    return true;

  }

  // Each try gave the same text or no chunk, so the output has the bytes of the
  // input
  return true;

}

bool token_mutation(tree_t *tree, const token_list_t *list, tree_edit_t *edit) {

  tree_edit_clear(edit);
  if (unlikely(!tree) || !list->n_picks) return false;

  // The node, then the source, then a text of the source
  uint32_t e = list->picks[random_below(list->n_picks)];
  uint32_t counts[TOKEN_SOURCES];
  int      sources[TOKEN_SOURCES], n = 0;
  token_candidate_counts(list, e, counts);
  for (int s = 0; s < TOKEN_SOURCES; ++s)
    if (counts[s]) sources[n++] = s;
  int          source = sources[random_below((uint32_t)n)];
  token_text_t text =
      token_candidate(list, e, source, random_below(counts[source]));

  ftree_t *out = &edit->scratch[0];
  ftree_clear(out);
  if (token_node_add(out, FT_NONE, list->entries[e].type, text) == FT_NONE ||
      out->oom)
    return false;
  return tree_edit_add(edit, tree, list->entries[e].node, TREE_DONOR_SCRATCH, 0,
                       0);

}
