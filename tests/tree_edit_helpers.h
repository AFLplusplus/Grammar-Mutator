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

// Test helpers for the edits of the mutations and the trims (tree_edit_t).
// Each "..._tree" helper runs one mutation or trim step and returns the tree
// that its edit builds (tree_edit_apply), or NULL if the step failed. It also
// checks that tree_edit_bytes gives the bytes of that tree.

#ifndef GRAMMAR_MUTATOR_TREE_EDIT_HELPERS_H
#define GRAMMAR_MUTATOR_TREE_EDIT_HELPERS_H

#include <cstdlib>
#include <string>

#include "tree.h"
#include "tree_mutation.h"
#include "tree_trimming.h"

#include "gtest/gtest.h"

// The bytes that tree_edit_bytes gives for the edit `e` of `base`. The bytes
// and the byte offsets of `base` must be valid (tree_to_buf).
static inline std::string edit_bytes(const tree_t *base, const tree_edit_t *e) {

  uint8_t *buf = nullptr;
  size_t   size = 0, len = 0;
  EXPECT_TRUE(tree_edit_bytes(base, e, &buf, &size, &len));
  std::string bytes(buf ? (const char *)buf : "", len);
  free(buf);
  return bytes;

}

// The bytes of the tree that tree_edit_apply builds for the edit `e` of
// `base`
static inline std::string applied_bytes(tree_t *base, const tree_edit_t *e) {

  tree_t *out = tree_edit_apply(base, e);
  EXPECT_NE(out, nullptr);
  if (!out) return "<no tree>";
  EXPECT_TRUE(ftree_check(&out->ft));
  EXPECT_TRUE(tree_to_buf(out));
  std::string bytes((const char *)out->data_buf, out->data_len);
  tree_free(out);
  return bytes;

}

// Return the tree of the edit `e` of `base`, or NULL if `ok` is false. Check
// that the edit bytes are the bytes of this tree. Free the scratch tree of
// `e`.
static inline tree_t *edit_result(tree_t *base, bool ok, tree_edit_t *e) {

  tree_t *out = ok ? tree_edit_apply(base, e) : nullptr;
  if (ok) EXPECT_NE(out, nullptr);
  if (out) {

    EXPECT_TRUE(ftree_check(&out->ft));
    EXPECT_TRUE(tree_to_buf(base));
    std::string bytes = edit_bytes(base, e);
    EXPECT_TRUE(tree_to_buf(out));
    EXPECT_EQ(bytes, std::string((const char *)out->data_buf, out->data_len));

  }

  tree_edit_free(e);
  return out;

}

static inline tree_t *random_mutation_tree(tree_t *tree) {

  tree_edit_t e;
  tree_edit_init(&e);
  bool ok = random_mutation(tree, &e);
  return edit_result(tree, ok, &e);

}

static inline tree_t *rules_mutation_tree(tree_t *tree, uint32_t node,
                                          uint32_t rule_id) {

  tree_edit_t e;
  tree_edit_init(&e);
  bool ok = rules_mutation(tree, node, rule_id, &e);
  return edit_result(tree, ok, &e);

}

static inline tree_t *random_recursive_mutation_tree(tree_t *tree, uint8_t n,
                                                     size_t max_growth) {

  tree_edit_t e;
  tree_edit_init(&e);
  bool ok = random_recursive_mutation(tree, n, max_growth, &e);
  return edit_result(tree, ok, &e);

}

static inline tree_t *splicing_mutation_tree(tree_t *tree) {

  tree_edit_t e;
  tree_edit_init(&e);
  bool ok = splicing_mutation(tree, &e);
  return edit_result(tree, ok, &e);

}

static inline tree_t *subtree_trimming_tree(tree_t *tree, uint32_t node) {

  tree_edit_t e;
  tree_edit_init(&e);
  bool ok = subtree_trimming(tree, node, &e);
  return edit_result(tree, ok, &e);

}

static inline tree_t *recursive_trimming_tree(tree_t *tree, uint32_t child) {

  tree_edit_t e;
  tree_edit_init(&e);
  bool ok = recursive_trimming(tree, child, &e);
  return edit_result(tree, ok, &e);

}

#endif  // GRAMMAR_MUTATOR_TREE_EDIT_HELPERS_H
