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

#include <string>

#include "f1_c_fuzz.h"
#include "tree.h"
#include "tree_trimming.h"
#include "utils.h"

#include "gtest/gtest.h"
#include "gtest_ext.h"

TEST(TreeTrimmingTest, SubtreeTrimming) {

  random_set_seed(0);  // Fix the random seed

  auto tree = tree_from_nodes(node_create(1));
  ASSERT_NE(tree, nullptr);

  // trim `value` subnode
  tree_t *trimmed_tree = subtree_trimming(tree, 0);
  // TODO: actually, the result should be nullptr
  bool ret = tree_equal(trimmed_tree, tree);
  EXPECT_FALSE(ret);

  tree_free(tree);
  tree_free(trimmed_tree);

}

TEST(TreeTrimmingTest, RecursiveTrimming) {

  random_set_seed(0);  // Fix the random seed

  auto node1 = node_create(1);
  auto node2 = node_create_with_val(0, "{", 1);
  auto node3 = node_create(1);
  auto node4 = node_create_with_val(0, "}", 1);
  auto node5 = node_create_with_val(0, "123", 3);

  node_init_subnodes(node1, 3);
  node_set_subnode(node1, 0, node2);
  node_set_subnode(node1, 2, node4);

  node_init_subnodes(node3, 1);
  node_set_subnode(node3, 0, node5);

  auto _node = node_clone(node1);
  node_set_subnode(node1, 1, _node);
  node_set_subnode(_node, 1, node3);
  auto tree = tree_from_nodes(node1);
  ASSERT_NE(tree, nullptr);

  tree_get_size(tree);
  tree_to_buf(tree);
  EXPECT_MEMEQ("{{123}}", tree->data_buf, tree->data_len);

  // The edge from the root (record 0) to its copy (record 2)
  tree_t *trimmed_tree = recursive_trimming(tree, 2);
  tree_to_buf(trimmed_tree);
  EXPECT_MEMEQ("{123}", trimmed_tree->data_buf, trimmed_tree->data_len);
  bool ret = tree_equal(trimmed_tree, tree);
  EXPECT_FALSE(ret);

  tree_free(tree);
  tree_free(trimmed_tree);

}

// The tree "(" + <1> + ")" where <1> is "{" + <1> + "}" and the inner <1>
// is "123"
static tree_t *nested_tree() {

  node_t *root = node_create(2);
  node_t *outer = node_create(1);
  node_t *inner = node_create(1);
  node_init_subnodes(inner, 1);
  node_set_subnode(inner, 0, node_create_with_val(0, "123", 3));
  node_init_subnodes(outer, 3);
  node_set_subnode(outer, 0, node_create_with_val(0, "{", 1));
  node_set_subnode(outer, 1, inner);
  node_set_subnode(outer, 2, node_create_with_val(0, "}", 1));
  node_init_subnodes(root, 3);
  node_set_subnode(root, 0, node_create_with_val(0, "(", 1));
  node_set_subnode(root, 1, outer);
  node_set_subnode(root, 2, node_create_with_val(0, ")", 1));
  return tree_from_nodes(root);

}

// Records of nested_tree: 0 root, 1 "(", 2 outer, 3 "{", 4 inner, 5 "123",
// 6 "}", 7 ")"
TEST(TreeTrimmingTest, RecursiveTrimmingBelowTheRoot) {

  tree_t *tree = nested_tree();
  ASSERT_NE(tree, nullptr);

  tree_t *trimmed_tree = recursive_trimming(tree, 4);
  ASSERT_NE(trimmed_tree, nullptr);
  EXPECT_TRUE(ftree_check(&trimmed_tree->ft));
  ASSERT_TRUE(tree_to_buf(trimmed_tree));
  EXPECT_MEMEQ("(123)", trimmed_tree->data_buf, trimmed_tree->data_len);
  EXPECT_EQ(trimmed_tree->ft.n, 5u);
  EXPECT_EQ(trimmed_tree->ft.nodes[2].parent, 0u);

  // The input tree stays as it was
  ASSERT_TRUE(tree_to_buf(tree));
  EXPECT_MEMEQ("({123})", tree->data_buf, tree->data_len);

  tree_free(trimmed_tree);
  tree_free(tree);

}

// No edge (FT_NONE) or the root as the child gives a copy. A bad index gives
// no tree.
TEST(TreeTrimmingTest, RecursiveTrimmingWithoutEdge) {

  tree_t *tree = nested_tree();
  ASSERT_NE(tree, nullptr);
  for (uint32_t child : {FT_NONE, 0u}) {

    tree_t *copy = recursive_trimming(tree, child);
    ASSERT_NE(copy, nullptr);
    EXPECT_TRUE(tree_equal(copy, tree));
    tree_free(copy);

  }

  EXPECT_EQ(recursive_trimming(tree, tree->ft.n), nullptr);
  tree_free(tree);

}

// A trimmed inner node gets the minimal subtree of its type. The prefix and
// the suffix stay.
TEST(TreeTrimmingTest, SubtreeTrimmingBelowTheRoot) {

  random_set_seed(0);
  tree_t *tree = nested_tree();
  ASSERT_NE(tree, nullptr);

  tree_t *trimmed_tree = subtree_trimming(tree, 2);
  ASSERT_NE(trimmed_tree, nullptr);
  EXPECT_TRUE(ftree_check(&trimmed_tree->ft));
  EXPECT_EQ(trimmed_tree->ft.nodes[2].type, 1u);
  EXPECT_EQ(trimmed_tree->ft.nodes[2].parent, 0u);
  ASSERT_TRUE(tree_to_buf(trimmed_tree));
  std::string text((char *)trimmed_tree->data_buf, trimmed_tree->data_len);
  ASSERT_GE(text.size(), 2u);
  EXPECT_EQ(text.front(), '(');
  EXPECT_EQ(text.back(), ')');

  // The same draws give the minimal subtree of the generator
  random_set_seed(0);
  int     consumed = 0;
  tree_t *min = tree_create();
  ASSERT_NE(min, nullptr);
  ASSERT_NE(gen_funcs[1](&min->ft, FT_NONE, 0, &consumed, -1), FT_NONE);
  EXPECT_TRUE(ftree_equal(&trimmed_tree->ft, 2, &min->ft, 0));
  tree_free(min);

  // A terminal node, FT_NONE, and a bad index give no tree
  EXPECT_EQ(subtree_trimming(tree, 1), nullptr);
  EXPECT_EQ(subtree_trimming(tree, FT_NONE), nullptr);
  EXPECT_EQ(subtree_trimming(tree, tree->ft.n), nullptr);

  tree_free(trimmed_tree);
  tree_free(tree);

}
