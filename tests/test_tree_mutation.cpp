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

#include <array>
#include <functional>
#include <set>
#include <string>
#include <vector>

#include "chunk_store.h"
#include "custom_mutator.h"
#include "f1_c_fuzz.h"
#include "tree.h"
#include "tree_mutation.h"
#include "utils.h"
#include "../src/chunk_store_internal.h"

#include "gtest/gtest.h"
#include "gtest_ext.h"
#include "tree_edit_helpers.h"
#include "grammar_helpers.h"

// The bytes of a tree
static std::string bytes_of(tree_t *tree) {

  EXPECT_TRUE(tree_to_buf(tree));
  return std::string((const char *)tree->data_buf, tree->data_len);

}

TEST(TreeMutationTest, RandomMutation) {

  random_set_seed(0);  // Fix the random seed

  auto tree = tree_from_nodes(node_create(1));
  ASSERT_NE(tree, nullptr);
  tree_get_size(tree);

  tree_t *mutated_tree = random_mutation_tree(tree);
  bool    ret = tree_equal(mutated_tree, tree);
  EXPECT_FALSE(ret);

  tree_free(tree);
  tree_free(mutated_tree);

}

// A tree without the counts of tree_get_size (for example after a failed
// count), or with a count of 0 at the root, has no node to pick. The random
// and splicing mutations return NULL and do not stop the program.
TEST(TreeMutationTest, MutationOfATreeWithoutSizesReturnsNull) {

  auto tree = tree_from_nodes(node_create(1));
  ASSERT_NE(tree, nullptr);
  ASSERT_EQ(tree->nt_size, nullptr);

  EXPECT_EQ(random_mutation_tree(tree), nullptr);
  EXPECT_EQ(splicing_mutation_tree(tree), nullptr);

  ASSERT_EQ(tree_get_size(tree), 1u);
  tree->nt_size[0] = 0;
  EXPECT_EQ(random_mutation_tree(tree), nullptr);
  EXPECT_EQ(splicing_mutation_tree(tree), nullptr);

  tree_free(tree);

}

// A terminal root has no node to pick and no edge
TEST(TreeMutationTest, MutationOfATerminalRoot) {

  auto tree = tree_from_nodes(node_create_with_val(0, "x", 1));
  ASSERT_NE(tree, nullptr);
  EXPECT_EQ(tree_get_size(tree), 0u);
  EXPECT_EQ(random_mutation_tree(tree), nullptr);
  EXPECT_EQ(splicing_mutation_tree(tree), nullptr);
  EXPECT_EQ(rules_mutation_tree(tree, 0, 0), nullptr);
  tree_t *copy = random_recursive_mutation_tree(tree, 1, SIZE_MAX);
  ASSERT_NE(copy, nullptr);
  EXPECT_TRUE(tree_equal(copy, tree));
  tree_free(copy);
  tree_free(tree);

}

TEST(TreeMutationTest, RandomRecursiveMutation) {

  random_set_seed(0);  // Fix the random seed

  auto node1 = node_create(1);
  auto node2 = node_create_with_val(0, "{", 1);
  auto node3 = node_create_with_val(1, "123", 3);
  auto node4 = node_create_with_val(0, "}", 1);

  node_init_subnodes(node1, 3);
  node_set_subnode(node1, 0, node2);
  node_set_subnode(node1, 1, node3);
  node_set_subnode(node1, 2, node4);
  auto tree = tree_from_nodes(node1);
  ASSERT_NE(tree, nullptr);

  tree_get_size(tree);

  tree_to_buf(tree);
  EXPECT_MEMEQ("{123}", tree->data_buf, tree->data_len);

  tree_t *mutated_tree = random_recursive_mutation_tree(tree, 1, SIZE_MAX);
  tree_to_buf(mutated_tree);
  EXPECT_MEMEQ("{{{123}}}", mutated_tree->data_buf, mutated_tree->data_len);
  bool ret = tree_equal(mutated_tree, tree);
  EXPECT_FALSE(ret);

  tree_free(tree);
  tree_free(mutated_tree);

}

// The picked edge is below the root, next to a NULL subnode. The mutation finds
// the same place in its copy of the tree.
TEST(TreeMutationTest, RandomRecursiveMutationBelowTheRoot) {

  random_set_seed(0);

  auto root = node_create(2);
  auto node1 = node_create(1);
  node_init_subnodes(node1, 3);
  node_set_subnode(node1, 0, node_create_with_val(0, "{", 1));
  node_set_subnode(node1, 1, node_create_with_val(1, "123", 3));
  node_set_subnode(node1, 2, node_create_with_val(0, "}", 1));
  node_init_subnodes(root, 4);
  node_set_subnode(root, 0, node_create_with_val(0, "(", 1));
  node_set_subnode(root, 2, node1);
  node_set_subnode(root, 3, node_create_with_val(0, ")", 1));
  auto tree = tree_from_nodes(root);
  ASSERT_NE(tree, nullptr);
  tree_get_size(tree);

  tree_t *mutated_tree = random_recursive_mutation_tree(tree, 1, SIZE_MAX);
  ASSERT_NE(mutated_tree, nullptr);
  tree_to_buf(mutated_tree);
  EXPECT_MEMEQ("({{{123}}})", mutated_tree->data_buf, mutated_tree->data_len);
  tree_to_buf(tree);
  EXPECT_MEMEQ("({123})", tree->data_buf, tree->data_len);

  tree_free(tree);
  tree_free(mutated_tree);

}

// A tree without counts, or with a count of 0 at the root, has no edge to
// pick. The mutation gives a copy.
TEST(TreeMutationTest, RecursiveMutationOfATreeWithoutSizesGivesACopy) {

  auto node1 = node_create(1);
  node_init_subnodes(node1, 3);
  node_set_subnode(node1, 0, node_create_with_val(0, "{", 1));
  node_set_subnode(node1, 1, node_create_with_val(1, "123", 3));
  node_set_subnode(node1, 2, node_create_with_val(0, "}", 1));
  auto tree = tree_from_nodes(node1);
  ASSERT_NE(tree, nullptr);
  ASSERT_EQ(tree->re_size, nullptr);

  tree_t *mutated_tree = random_recursive_mutation_tree(tree, 1, SIZE_MAX);
  ASSERT_NE(mutated_tree, nullptr);
  EXPECT_NE(mutated_tree, tree);
  EXPECT_TRUE(tree_equal(mutated_tree, tree));
  tree_free(mutated_tree);

  tree_get_size(tree);
  ASSERT_EQ(tree->re_size[0], 1u);
  tree->re_size[0] = 0;
  mutated_tree = random_recursive_mutation_tree(tree, 1, SIZE_MAX);
  ASSERT_NE(mutated_tree, nullptr);
  EXPECT_TRUE(tree_equal(mutated_tree, tree));

  tree_free(tree);
  tree_free(mutated_tree);

}

// Each repetition adds the bytes of the parent without the tail. A growth of
// exactly `max_growth` bytes passes; one byte less fails.
TEST(TreeMutationTest, RandomRecursiveMutationGrowthLimit) {

  random_set_seed(0);
  auto node1 = node_create(1);
  node_init_subnodes(node1, 3);
  node_set_subnode(node1, 0, node_create_with_val(0, "{", 1));
  node_set_subnode(node1, 1, node_create_with_val(1, "123", 3));
  node_set_subnode(node1, 2, node_create_with_val(0, "}", 1));
  auto tree = tree_from_nodes(node1);
  ASSERT_NE(tree, nullptr);
  tree_get_size(tree);

  // n = 3: 8 repetitions of 2 bytes
  EXPECT_EQ(random_recursive_mutation_tree(tree, 3, 15), nullptr);
  tree_t *mutated_tree = random_recursive_mutation_tree(tree, 3, 16);
  ASSERT_NE(mutated_tree, nullptr);
  EXPECT_TRUE(ftree_check(&mutated_tree->ft));
  EXPECT_EQ(bytes_of(mutated_tree), "{{{{{{{{{123}}}}}}}}}");
  // 9 copies of the parent and the tail, each with its two braces
  EXPECT_EQ(mutated_tree->ft.n, 9u * 3 + 1);
  EXPECT_EQ(bytes_of(tree), "{123}");

  tree_free(mutated_tree);
  tree_free(tree);

}

// The repetition of an edge whose parent adds no bytes. The growth check
// passes for any count, and the chain has 2^n + 1 copies of the parent.
TEST(TreeMutationTest, RandomRecursiveMutationLongChain) {

  random_set_seed(0);
  auto root = node_create(2);
  auto node1 = node_create(1);
  node_init_subnodes(node1, 2);
  node_set_subnode(node1, 0, node_create(3));
  node_set_subnode(node1, 1, node_create_with_val(1, "x", 1));
  node_init_subnodes(root, 2);
  node_set_subnode(root, 0, node1);
  node_set_subnode(root, 1, node_create_with_val(0, "!", 1));
  auto tree = tree_from_nodes(root);
  ASSERT_NE(tree, nullptr);
  tree_get_size(tree);

  tree_t *mutated_tree = random_recursive_mutation_tree(tree, 15, 0);
  ASSERT_NE(mutated_tree, nullptr);
  EXPECT_TRUE(ftree_check(&mutated_tree->ft));
  EXPECT_EQ(bytes_of(mutated_tree), "x!");
  // The root, the "!" leaf, 2^15 + 1 copies of node1 with its empty child,
  // and the tail
  EXPECT_EQ(mutated_tree->ft.n, 2 + ((1u << 15) + 1) * 2 + 1);
  EXPECT_EQ(mutated_tree->ft.nodes[1].size, ((1u << 15) + 1) * 2 + 1);

  tree_free(mutated_tree);
  tree_free(tree);

}

TEST(TreeMutationTest, SplicingMutation) {

  random_set_seed(0);  // Fix the random seed

  // tree1: "{" + "123" + "}"
  auto node1 = node_create(1);  // <1> -> "{" + <2> + "}"
  auto node2 = node_create_with_val(0, "{", 1);
  auto node3 = node_create(2);  // <2> -> "123"
  auto node4 = node_create_with_val(0, "}", 1);
  auto node5 = node_create_with_val(0, "123", 3);

  // tree2: "321"
  auto node6 = node_create(2);  // <2> -> "321"
  auto node7 = node_create_with_val(0, "321", 3);

  node_init_subnodes(node1, 3);
  node_set_subnode(node1, 0, node2);
  node_set_subnode(node1, 1, node3);
  node_set_subnode(node1, 2, node4);

  node_init_subnodes(node3, 1);
  node_set_subnode(node3, 0, node5);

  node_init_subnodes(node6, 1);
  node_set_subnode(node6, 0, node7);

  auto tree1 = tree_from_nodes(node1);
  auto tree2 = tree_from_nodes(node6);
  ASSERT_NE(tree1, nullptr);
  ASSERT_NE(tree2, nullptr);
  tree_get_size(tree2);

  chunk_store_init();

  // mutate NULL
  auto tree3 = splicing_mutation_tree(nullptr);
  EXPECT_EQ(tree3, nullptr);

  // empty chunk store - return an identical tree
  tree3 = splicing_mutation_tree(tree2);
  EXPECT_TRUE(tree_equal(tree3, tree2));

  // add tree1 and all its subtrees to the chunk store
  chunk_store_add_tree(tree1);

  auto tree4 = splicing_mutation_tree(tree2);
  tree_to_buf(tree4);
  EXPECT_MEMEQ(tree4->data_buf, "123", 3);

  // The edit reads the chunk in the store; it does not copy it
  tree_edit_t e;
  tree_edit_init(&e);
  ASSERT_TRUE(splicing_mutation(tree2, &e));
  ASSERT_EQ(e.count, 1u);
  EXPECT_EQ(e.repl[0].donor, TREE_DONOR_CHUNK);
  EXPECT_EQ(e.scratch[0].n, 0u);

  // The edit stays valid when the store grows and its arrays move
  {

    std::string before = edit_bytes(tree2, &e);
    for (int k = 0; k < 50; ++k) {

      random_set_seed(100 + k);
      tree_t *more = gen_init__(40);
      ASSERT_NE(more, nullptr);
      chunk_store_add_tree(more);
      tree_free(more);

    }

    EXPECT_EQ(edit_bytes(tree2, &e), before);
    EXPECT_EQ(applied_bytes(tree2, &e), before);

  }

  // The next mutation with the same edit does not keep the chunk donor
  ASSERT_TRUE(random_mutation(tree2, &e));
  EXPECT_TRUE(e.count == 0 || e.repl[0].donor != TREE_DONOR_CHUNK);
  tree_t *after = tree_edit_apply(tree2, &e);
  ASSERT_NE(after, nullptr);
  EXPECT_TRUE(tree_to_buf(after));
  tree_free(after);
  tree_edit_free(&e);

  chunk_store_clear();
  tree_free(tree1);
  tree_free(tree2);
  tree_free(tree3);
  tree_free(tree4);

}

// For 50 generated trees and each mutation, the edit bytes are the bytes of
// the tree that the edit builds. The helpers check it at each output.
TEST(TreeMutationTest, EditBytesOfGeneratedTrees) {

  random_set_seed(0);
  chunk_store_init();
  std::vector<tree_t *> trees;
  for (int k = 0; k < 50; ++k) {

    tree_t *tree = gen_init__(1000);
    ASSERT_NE(tree, nullptr);
    tree_get_size(tree);
    chunk_store_add_tree(tree);
    trees.push_back(tree);

  }

  size_t outputs = 0, rules_outputs = 0;
  for (tree_t *tree : trees) {

    for (int r = 0; r < 4; ++r) {

      tree_t *out = random_mutation_tree(tree);
      EXPECT_NE(out, nullptr);
      outputs += out != nullptr;
      tree_free(out);
      out = splicing_mutation_tree(tree);
      EXPECT_NE(out, nullptr);
      outputs += out != nullptr;
      tree_free(out);
      // A repetition that grows too much gives no tree
      out = random_recursive_mutation_tree(tree, random_below(11), 1 << 10);
      outputs += out != nullptr;
      tree_free(out);

    }

    // The first rules pairs, the root first
    ASSERT_TRUE(tree_get_non_terminal_nodes(tree));
    for (int r = 0; r < 8; ++r) {

      uint32_t node = tree_pop_non_terminal(tree);
      if (node == FT_NONE) break;
      uint32_t type = tree->ft.nodes[node].type;
      for (uint32_t rule = 0; rule < (uint32_t)node_num_rules[type]; ++rule) {

        if (rule == tree->ft.nodes[node].rule) continue;
        tree_t *out = rules_mutation_tree(tree, node, rule);
        EXPECT_NE(out, nullptr);
        rules_outputs += out != nullptr;
        tree_free(out);

      }

    }

  }

  EXPECT_GE(outputs, 50u * 8);
  // A grammar whose trees have at most one rules pair (for example two trees)
  // gives that pair for each tree
  if (grammar_max_rules_pairs() <= 1)
    EXPECT_EQ(rules_outputs, 50u * grammar_max_rules_pairs());
  else
    EXPECT_GT(rules_outputs, 50u);
  chunk_store_clear();
  for (tree_t *tree : trees)
    tree_free(tree);

}

class TreeMutationUniquenessTest : public ::testing::Test {

 protected:
  // The serialized trees: equal bytes mean equal types, rules, and values
  std::set<std::string> tree_hash_set;

  TreeMutationUniquenessTest() = default;

  void SetUp() override {

  }

  void TearDown() override {

    // clean the set
    tree_hash_set.clear();

  }

  using mutation_func = std::function<tree_t *(tree_t *)>;
  void RunTest(size_t mutation_num, double ratio, const mutation_func &func) {

    random_set_seed(0);  // Fix the random seed

    // create a tree
    auto tmp_tree = gen_init__(1000);
    tree_get_size(tmp_tree);

    tree_t *tree;

    for (size_t i = 0; i < mutation_num; ++i) {

      // mutate
      tree = func(tmp_tree);

      // insert the serialized tree into the set
      ASSERT_TRUE(tree_serialize(tree));
      tree_hash_set.insert(
          std::string((const char *)tree->ser_buf, tree->ser_len));

      // free the tree
      tree_free(tree);

    }

    // free the tree
    tree_free(tmp_tree);

    // count the number
    EXPECT_GE(tree_hash_set.size(), ratio * mutation_num);

  }

};

TEST_F(TreeMutationUniquenessTest, RandomMutation) {

  RunTest(default_random_mutation_steps, 0, random_mutation_tree);

}

TEST_F(TreeMutationUniquenessTest, RandomRecursiveMutation) {

  const unsigned RRM_GROWTH = 10;

  RunTest(default_random_recursive_mutation_steps, 0, [&](tree_t *tree) {

    auto n = random_below(RRM_GROWTH + 1);
    return random_recursive_mutation_tree(tree, n, SIZE_MAX);

  });

}

TEST_F(TreeMutationUniquenessTest, SplicingMutation) {

  // initialize the chunk store
  chunk_store_init();

  // add 5 randomly generated trees
  for (int i = 0; i < 5; ++i) {

    tree_t *tree = gen_init__(1000);
    chunk_store_add_tree(tree);
    tree_free(tree);

  }

  RunTest(default_splicing_mutation_steps, 0, splicing_mutation_tree);

  // clear the chunk store
  chunk_store_clear();

}

TEST(TreeMutationTest, DeepTreeRulesMutationCount) {

  if (grammar_tree_count() == 1) GTEST_SKIP() << kOneTree;
  // Pick a node type with at least two rules
  uint32_t id = 0;
  for (uint32_t i = 1; i < sizeof(node_num_rules) / sizeof(node_num_rules[0]);
       ++i) {

    if (node_num_rules[i] >= 2) {

      id = i;
      break;

    }

  }

  ASSERT_NE(id, 0u);

  // A chain of nodes of this type, each with a known rule id
  const size_t depth = 1000000;
  node_t      *cur = node_create_with_val(0, "x", 1);
  for (size_t i = 0; i < depth; ++i) {

    node_t *parent = node_create_with_rule_id(id, 0);
    node_init_subnodes(parent, 1);
    node_set_subnode(parent, 0, cur);
    cur = parent;

  }

  tree_t *tree = tree_from_nodes(cur);
  ASSERT_NE(tree, nullptr);

  EXPECT_EQ(rules_mutation_count(tree), depth * (node_num_rules[id] - 1));

  tree_free(tree);

}

TEST(TreeMutationTest, UnknownRuleIdCountsEveryRule) {

  tree_t *tree = gen_init__(100);
  size_t  before = rules_mutation_count(tree);
  ASSERT_GT(node_num_rules[tree->ft.nodes[0].type], 0);

  tree->ft.nodes[0].rule = RULE_ID_UNKNOWN;
  EXPECT_EQ(rules_mutation_count(tree), before + 1);

  tree_free(tree);

}

// The share of "n" outputs of "func" that have the text of "tree"
static double same_text_share(tree_t *tree, size_t n,
                              const std::function<tree_t *(tree_t *)> &func) {

  size_t same = 0;
  for (size_t i = 0; i < n; ++i) {

    tree_t *out = func(tree);
    EXPECT_NE(out, nullptr);
    if (out && ftree_text_equal(&out->ft, 0, &tree->ft, 0)) ++same;
    tree_free(out);

  }

  return (double)same / (double)n;

}

// Give each non-terminal node the unknown rule id, as the .g4 matcher does for
// token nodes
static void set_unknown_rule_ids(tree_t *tree) {

  for (uint32_t i = 0; i < tree->ft.n; ++i)
    if (tree->ft.nodes[i].type != 0) tree->ft.nodes[i].rule = RULE_ID_UNKNOWN;

}

TEST(TreeMutationTest, RandomMutationAvoidsSameText) {

  if (grammar_tree_count() == 1) GTEST_SKIP() << kOneTree;
  random_set_seed(0);
  tree_t *tree = gen_init__(1000);
  ASSERT_TRUE(tree_get_size(tree));
  EXPECT_LT(same_text_share(tree, 2000, random_mutation_tree), 0.02);
  tree_free(tree);

}

TEST(TreeMutationTest, RandomMutationAvoidsSameTextOfUnknownRuleIds) {

  if (grammar_tree_count() == 1) GTEST_SKIP() << kOneTree;
  random_set_seed(0);
  tree_t *tree = gen_init__(1000);
  set_unknown_rule_ids(tree);
  ASSERT_TRUE(tree_get_size(tree));
  EXPECT_LT(same_text_share(tree, 2000, random_mutation_tree), 0.02);
  tree_free(tree);

}

// The next generated tree with at least `nodes` nonterminal nodes. After 100
// trees, the largest of them, for a grammar with only small trees.
static tree_t *next_tree_with(size_t nodes) {

  tree_t *best = nullptr;
  for (int k = 0; k < 100; ++k) {

    tree_t *tree = gen_init__(1000);
    if (!tree || !tree_get_non_terminal_nodes(tree)) {

      tree_free(tree);
      continue;

    }

    if (!best || tree_non_terminals_left(tree) > tree_non_terminals_left(best))
      std::swap(best, tree);
    tree_free(tree);
    if (tree_non_terminals_left(best) >= nodes) break;

  }

  return best;

}

TEST(TreeMutationTest, SplicingAvoidsSameText) {

  if (grammar_tree_count() == 1)
    GTEST_SKIP() << "the grammar has only one tree, so each chunk has the "
                    "text of the node";
  // Small trees (for example JSON "0") have nodes with no chunk of another
  // text. So take trees with 20 or more nonterminal nodes.
  random_set_seed(0);
  tree_t *tree = next_tree_with(20);
  tree_t *other = next_tree_with(20);
  ASSERT_NE(tree, nullptr);
  ASSERT_NE(other, nullptr);
  ASSERT_TRUE(tree_get_size(tree));
  chunk_store_init();
  chunk_store_add_tree(tree);
  chunk_store_add_tree(other);
  EXPECT_LT(same_text_share(tree, 2000, splicing_mutation_tree), 0.02);
  chunk_store_clear();
  tree_free(tree);
  tree_free(other);

}

TEST(TreeMutationTest, SplicingWithOnlyItsOwnChunksGivesTheCopy) {

  random_set_seed(0);
  // "{" + "123" + "}"
  node_t *root = node_create(1);
  node_t *inner = node_create(2);
  node_init_subnodes(root, 3);
  node_set_subnode(root, 0, node_create_with_val(0, "{", 1));
  node_set_subnode(root, 1, inner);
  node_set_subnode(root, 2, node_create_with_val(0, "}", 1));
  node_init_subnodes(inner, 1);
  node_set_subnode(inner, 0, node_create_with_val(0, "123", 3));
  tree_t *tree = tree_from_nodes(root);
  ASSERT_NE(tree, nullptr);
  ASSERT_TRUE(tree_get_size(tree));

  // Each node type has one chunk, and it has the text of the node
  chunk_store_init();
  chunk_store_add_tree(tree);
  EXPECT_EQ(same_text_share(tree, 100, splicing_mutation_tree), 1.0);
  chunk_store_clear();
  tree_free(tree);

}

// The rules mutation replaces the node with a new subtree of the rule. At the
// root, the new subtree is the whole tree.
TEST(TreeMutationTest, RulesMutationReplacesTheNode) {

  if (grammar_tree_count() == 1) GTEST_SKIP() << kOneTree;
  // A node type with at least two rules
  uint32_t id = 0;
  for (uint32_t i = 1; i < sizeof(node_num_rules) / sizeof(node_num_rules[0]);
       ++i) {

    if (node_num_rules[i] >= 2) {

      id = i;
      break;

    }

  }

  ASSERT_NE(id, 0u);

  // "(" + <id> + ")" under a root of another type
  node_t *root = node_create_with_rule_id(id == 1 ? 2 : 1, 0);
  node_t *node = node_create_with_rule_id(id, 0);
  node_init_subnodes(node, 1);
  node_set_subnode(node, 0, node_create_with_val(0, "v", 1));
  node_init_subnodes(root, 3);
  node_set_subnode(root, 0, node_create_with_val(0, "(", 1));
  node_set_subnode(root, 1, node);
  node_set_subnode(root, 2, node_create_with_val(0, ")", 1));
  tree_t *tree = tree_from_nodes(root);
  ASSERT_NE(tree, nullptr);

  // Bad arguments
  EXPECT_EQ(rules_mutation_tree(nullptr, 1, 1), nullptr);
  EXPECT_EQ(rules_mutation_tree(tree, FT_NONE, 1), nullptr);
  EXPECT_EQ(rules_mutation_tree(tree, tree->ft.n, 1), nullptr);
  EXPECT_EQ(rules_mutation_tree(tree, 2, (uint32_t)node_num_rules[id]),
            nullptr);
  // Records: 0 root, 1 "(", 2 the node, 3 "v", 4 ")"
  EXPECT_EQ(rules_mutation_tree(tree, 1, 0), nullptr);  // a terminal node
  EXPECT_EQ(rules_mutation_tree(tree, 2, 0), nullptr);  // the same rule

  // An inner node: the prefix and the suffix stay
  random_set_seed(0);
  tree_t *out = rules_mutation_tree(tree, 2, 1);
  ASSERT_NE(out, nullptr);
  EXPECT_TRUE(ftree_check(&out->ft));
  EXPECT_EQ(out->ft.nodes[2].type, id);
  EXPECT_EQ(out->ft.nodes[2].rule, 1u);
  EXPECT_EQ(out->ft.nodes[2].parent, 0u);
  std::string text = bytes_of(out);
  ASSERT_GE(text.size(), 2u);
  EXPECT_EQ(text.front(), '(');
  EXPECT_EQ(text.back(), ')');
  tree_free(out);

  // The root: the result is the new subtree
  tree->ft.nodes[0].type = id;
  random_set_seed(0);
  out = rules_mutation_tree(tree, 0, 1);
  ASSERT_NE(out, nullptr);
  EXPECT_TRUE(ftree_check(&out->ft));
  EXPECT_EQ(out->ft.nodes[0].type, id);
  EXPECT_EQ(out->ft.nodes[0].rule, 1u);
  // The same draws give the same subtree as a generator call
  random_set_seed(0);
  int     consumed = 0;
  tree_t *want = tree_create();
  ASSERT_NE(want, nullptr);
  ASSERT_NE(gen_funcs[id](&want->ft, FT_NONE, 1000, &consumed, 1), FT_NONE);
  EXPECT_TRUE(tree_equal(out, want));
  tree_free(want);
  tree_free(out);

  tree_free(tree);

}

// The bytes of the leaves in the subtree of node `i`
static size_t subtree_bytes(const ftree_t *t, uint32_t i) {

  size_t sum = 0;
  for (uint32_t k = i; k < i + t->nodes[i].size; ++k)
    sum += t->nodes[k].val_len;
  return sum;

}

TEST(RegenLimitTest, Formula) {

  // Off: the global limit
  EXPECT_EQ(regen_limit(1000, 20, 0, 5), 1000u);
  EXPECT_EQ(regen_limit(1000, 20, 0, 0), 1000u);
  // The factor times the bytes of the replaced subtree
  EXPECT_EQ(regen_limit(1000, 20, 2, 100), 200u);
  // The cap: the global limit
  EXPECT_EQ(regen_limit(1000, 20, 50, 100), 1000u);
  EXPECT_EQ(regen_limit(1000, 20, 1, 5000), 1000u);
  // The floor: the minimal cost of the type
  EXPECT_EQ(regen_limit(1000, 100, 2, 3), 100u);
  EXPECT_EQ(regen_limit(1000, 100, 1, 0), 100u);
  // The fixed floor: an empty node of a type with no minimal cost
  EXPECT_EQ(regen_limit(1000, 0, 1, 0), (size_t)REGEN_MIN_LIMIT);
  EXPECT_EQ(regen_limit(1000, 20, 2, 3), (size_t)REGEN_MIN_LIMIT);
  // The cap wins if the global limit is below the floors
  EXPECT_EQ(regen_limit(10, 20, 2, 3), 10u);
  EXPECT_EQ(regen_limit(10, 100, 2, 3), 10u);
  // No overflow
  EXPECT_EQ(regen_limit(1000, 20, SIZE_MAX, SIZE_MAX), 1000u);

}

class RegenSizeTest : public testing::Test {

 protected:
  void TearDown() override {

    tree_set_regen_factor(0);
    tree_set_max_len(1000);

  }

};

// Run random mutations of generated trees. Check that each new subtree has at
// most min(global, max(minimal cost, floor, factor * bytes)) bytes, or the
// minimal cost if that is more. The factor and the global limit are set.
static void check_random_bound(size_t global, size_t factor) {

  tree_edit_t e;
  tree_edit_init(&e);
  int checked = 0;
  for (int k = 0; k < 40; ++k) {

    random_set_seed(500 + k);
    tree_t *tree = gen_init__(400);
    ASSERT_NE(tree, nullptr);
    tree_get_size(tree);
    for (int j = 0; j < 40; ++j) {

      ASSERT_TRUE(random_mutation(tree, &e));
      if (e.count != 1 || e.repl[0].donor != TREE_DONOR_SCRATCH) continue;
      uint32_t node = e.repl[0].node;
      size_t   min_cost = node_min_lens[tree->ft.nodes[node].type];
      size_t   limit = std::max<size_t>(min_cost, REGEN_MIN_LIMIT);
      limit = std::max(limit, factor * subtree_bytes(&tree->ft, node));
      limit = std::min(limit, global);
      EXPECT_LE(subtree_bytes(&e.scratch[0], 0), std::max(limit, min_cost));
      ++checked;

    }

    tree_free(tree);

  }

  tree_edit_free(&e);
  EXPECT_GT(checked, 100);

}

TEST_F(RegenSizeTest, RandomMutationUsesTheSizedLimit) {

  if (grammar_tree_count() == 1) GTEST_SKIP() << kOneTree;
  tree_set_regen_factor(1);
  check_random_bound(1000, 1);

}

// The global limit caps a large factor
TEST_F(RegenSizeTest, RandomMutationKeepsTheGlobalCap) {

  if (grammar_tree_count() == 1) GTEST_SKIP() << kOneTree;
  tree_set_max_len(50);
  tree_set_regen_factor(UINT32_MAX);
  check_random_bound(50, UINT32_MAX);

}

// The limit of a node: the global limit caps a large factor, and the factor 0
// gives the global limit
TEST_F(RegenSizeTest, LimitOfANode) {

  // A node with more than 50 bytes, so that the global limit 50 is below its
  // size. The root is the largest node.
  if (grammar_max_bytes() <= 50)
    GTEST_SKIP() << "no test case of the grammar has more than 50 bytes";
  tree_t *tree = generated_tree(3, 100, 400, [](tree_t *t) {

    return subtree_bytes(&t->ft, 0) > 50;

  });

  ASSERT_NE(tree, nullptr);
  uint32_t big = 0;

  tree_set_max_len(50);
  tree_set_regen_factor(UINT32_MAX);
  EXPECT_EQ(regen_limit_for(&tree->ft, big), 50u);
  tree_set_regen_factor(0);
  EXPECT_EQ(regen_limit_for(&tree->ft, big), 50u);
  tree_set_max_len(1000);
  EXPECT_EQ(regen_limit_for(&tree->ft, big), 1000u);
  tree_set_regen_factor(1);
  EXPECT_EQ(regen_limit_for(&tree->ft, big),
            std::min<size_t>(1000, subtree_bytes(&tree->ft, big)));
  tree_free(tree);

}

// afl_custom_init reads REGEN_SIZE_FACTOR and sets the factor
TEST_F(RegenSizeTest, InitReadsTheEnvironment) {

  if (grammar_tree_count() == 1) GTEST_SKIP() << kOneTree;
  setenv("REGEN_SIZE_FACTOR", "1", 1);
  my_mutator_t *data = afl_custom_init(nullptr, 0);
  unsetenv("REGEN_SIZE_FACTOR");
  ASSERT_NE(data, nullptr);
  check_random_bound(1000, 1);
  afl_custom_deinit(data);

}

// The same trees give a larger output with the factor off
TEST_F(RegenSizeTest, OffKeepsTheGlobalLimit) {

  if (!grammar_sizes_vary())
    GTEST_SKIP() << "each node type of the grammar has subtrees of one size";
  tree_edit_t e;
  tree_edit_init(&e);
  bool larger = false;
  for (int k = 0; k < 40 && !larger; ++k) {

    random_set_seed(500 + k);
    tree_t *tree = gen_init__(400);
    ASSERT_NE(tree, nullptr);
    tree_get_size(tree);
    for (int j = 0; j < 40; ++j) {

      ASSERT_TRUE(random_mutation(tree, &e));
      if (e.count != 1 || e.repl[0].donor != TREE_DONOR_SCRATCH) continue;
      uint32_t node = e.repl[0].node;
      if (subtree_bytes(&e.scratch[0], 0) >
          std::max(node_min_lens[tree->ft.nodes[node].type],
                   subtree_bytes(&tree->ft, node)))
        larger = true;

    }

    tree_free(tree);

  }

  tree_edit_free(&e);
  EXPECT_TRUE(larger);

}

// The rules mutation gives the subtree that the generator gives with the sized
// limit and the same random draws. A forced rule can need more than the limit,
// so the check compares the trees, not the sizes.
TEST_F(RegenSizeTest, RulesMutationUsesTheSizedLimit) {

  if (grammar_tree_count() == 1) GTEST_SKIP() << kOneTree;
  tree_set_regen_factor(2);
  tree_edit_t e;
  tree_edit_init(&e);
  // At least 20 trees. A grammar with small trees has few rules per tree, so
  // it needs more trees for the counts.
  int checked = 0, below_global = 0;
  for (int k = 0;
       k < 20 || ((checked <= 200 || below_global <= 100) && k < 2000); ++k) {

    random_set_seed(900 + k);
    tree_t *tree = gen_init__(400);
    ASSERT_NE(tree, nullptr);
    for (uint32_t node = 0; node < tree->ft.n; ++node) {

      uint32_t type = tree->ft.nodes[node].type;
      if (!type || tree->ft.nodes[node].size == 1) continue;
      size_t limit = regen_limit(1000, node_min_lens[type], 2,
                                 subtree_bytes(&tree->ft, node));
      for (uint32_t rule = 0; rule < node_num_rules[type]; ++rule) {

        random_set_seed(7);
        if (!rules_mutation(tree, node, rule, &e)) continue;
        ftree_t want;
        ftree_init(&want);
        random_set_seed(7);
        int consumed = 0;
        ASSERT_NE(
            gen_funcs[type](&want, FT_NONE, (int)limit, &consumed, (int)rule),
            FT_NONE);
        EXPECT_TRUE(ftree_equal(&e.scratch[0], 0, &want, 0));
        ftree_free(&want);
        ++checked;
        if (limit < 1000) ++below_global;

      }

    }

    tree_free(tree);

  }

  tree_edit_free(&e);
  EXPECT_GT(checked, 200);
  EXPECT_GT(below_global, 100);

}

// The tests of POOL_FIRST_PERCENT: the hook of the generator takes child
// subtrees from the chunk store
class PoolFirstTest : public testing::Test {

 protected:
  void SetUp() override {

    chunk_store_init();

  }

  void TearDown() override {

    tree_set_pool_first_percent(0);
    chunk_store_clear();

  }

};

// A tree of a node of the type `type` and the rule `rule`, with one leaf
static tree_t *one_leaf_tree(uint32_t type, uint32_t rule,
                             const std::string &text) {

  node_t *root = node_create_with_rule_id(type, rule);
  node_init_subnodes(root, 1);
  node_set_subnode(root, 0, node_create_with_val(0, text.data(), text.size()));
  return tree_from_nodes(root);

}

// The first non-terminal child of node `i`, or FT_NONE
static uint32_t first_non_terminal_child(const ftree_t *t, uint32_t i) {

  for (uint32_t c = i + 1; c < i + t->nodes[i].size; c += t->nodes[c].size)
    if (t->nodes[c].type) return c;
  return FT_NONE;

}

// Return true if a node type with at least two rules has a rule with a
// nonterminal symbol. find_parent_rule then finds a rule.
static bool has_parent_rule() {

  for (uint32_t type = 1; type < kNodeTypes; ++type) {

    if (node_num_rules[type] < 2) continue;
    for (uint32_t rule = 0; rule < node_num_rules[type]; ++rule) {

      bool ok;
      for (const rule_symbol &s : rule_symbols(type, rule, &ok))
        if (s.type) return true;

    }

  }

  return false;

}

static const char *const kNoParentRule =
    "no node type with two or more rules has a rule with a nonterminal";

// Find a node type with at least two rules, and a rule of it whose subtree
// has a non-terminal child. Set `child` to the type of the first such child.
static bool find_parent_rule(uint32_t *type, uint32_t *rule, uint32_t *child) {

  ftree_t t;
  ftree_init(&t);
  size_t n_types = sizeof(node_num_rules) / sizeof(node_num_rules[0]);
  for (uint32_t ty = 1; ty < n_types; ++ty) {

    if (node_num_rules[ty] < 2) continue;
    for (uint32_t r = 0; r < node_num_rules[ty]; ++r) {

      ftree_clear(&t);
      int consumed = 0;
      random_set_seed(1);
      if (gen_funcs[ty](&t, FT_NONE, 1000, &consumed, (int)r) == FT_NONE)
        continue;
      uint32_t c = first_non_terminal_child(&t, 0);
      if (c == FT_NONE) continue;
      *type = ty;
      *rule = r;
      *child = t.nodes[c].type;
      ftree_free(&t);
      return true;

    }

  }

  ftree_free(&t);
  return false;

}

// The hook adds a chunk of the type under the parent if its text fits in the
// limit. It sets the length of the text.
TEST_F(PoolFirstTest, HookAddsAChunkThatFits) {

  tree_t *donor = one_leaf_tree(1, 0, "abc");
  ASSERT_NE(donor, nullptr);
  chunk_store_add_tree(donor);
  tree_set_pool_first_percent(100);

  ftree_t t;
  ftree_init(&t);
  uint32_t root = ftree_open(&t, FT_NONE, 2, 0);
  int      consumed = -1;
  // The text is longer than the limit
  EXPECT_FALSE(tree_pool_child(&t, root, 1, 2, &consumed));
  // The type has no chunk
  EXPECT_FALSE(tree_pool_child(&t, root, 2, 100, &consumed));
  EXPECT_EQ(t.n, 1u);
  EXPECT_EQ(consumed, -1);

  // The text has the length of the limit
  EXPECT_TRUE(tree_pool_child(&t, root, 1, 3, &consumed));
  EXPECT_EQ(consumed, 3);
  EXPECT_EQ(t.nodes[1].parent, root);
  ftree_close(&t, root);
  EXPECT_FALSE(t.oom);
  EXPECT_TRUE(ftree_check(&t));
  EXPECT_TRUE(ftree_equal(&t, 1, &donor->ft, 0));

  ftree_free(&t);
  tree_free(donor);

}

// The hook takes a chunk in about POOL_FIRST_PERCENT percent of the calls
TEST_F(PoolFirstTest, HookFollowsThePercent) {

  tree_t *donor = one_leaf_tree(1, 0, "");
  ASSERT_NE(donor, nullptr);
  chunk_store_add_tree(donor);

  ftree_t t;
  ftree_init(&t);
  random_set_seed(3);
  int taken[2] = {0, 0};
  for (int k = 0; k < 2; ++k) {

    tree_set_pool_first_percent(k ? 100 : 50);
    for (int i = 0; i < 1000; ++i) {

      ftree_clear(&t);
      uint32_t root = ftree_open(&t, FT_NONE, 2, 0);
      int      consumed = 0;
      if (tree_pool_child(&t, root, 1, 10, &consumed)) ++taken[k];

    }

  }

  EXPECT_GT(taken[0], 400);
  EXPECT_LT(taken[0], 600);
  EXPECT_EQ(taken[1], 1000);
  ftree_free(&t);
  tree_free(donor);

}

// The hook picks again if a chunk does not fit, up to 8 times
TEST_F(PoolFirstTest, HookPicksAgain) {

  tree_t *small = one_leaf_tree(1, 0, "a");
  tree_t *large = one_leaf_tree(1, 0, std::string(2000, 'b'));
  ASSERT_NE(small, nullptr);
  ASSERT_NE(large, nullptr);
  chunk_store_add_tree(small);
  chunk_store_add_tree(large);
  tree_set_pool_first_percent(100);

  ftree_t t;
  ftree_init(&t);
  random_set_seed(4);
  int taken = 0;
  for (int i = 0; i < 100; ++i) {

    ftree_clear(&t);
    uint32_t root = ftree_open(&t, FT_NONE, 2, 0);
    int      consumed = 0;
    if (!tree_pool_child(&t, root, 1, 10, &consumed)) continue;
    EXPECT_EQ(consumed, 1);
    ++taken;

  }

  // One pick takes the small chunk in about half of the calls; 8 picks miss
  // it in 1 of 256 calls
  EXPECT_GE(taken, 95);
  ftree_free(&t);
  tree_free(small);
  tree_free(large);

}

// A limit below 0 admits no chunk. The hook then makes no random draw.
TEST_F(PoolFirstTest, HookRejectsANegativeLimit) {

  tree_t *donor = one_leaf_tree(1, 0, "");
  ASSERT_NE(donor, nullptr);
  chunk_store_add_tree(donor);
  tree_set_pool_first_percent(50);

  ftree_t t;
  ftree_init(&t);
  uint32_t root = ftree_open(&t, FT_NONE, 2, 0);
  int      consumed = -7;
  random_set_seed(6);
  EXPECT_FALSE(tree_pool_child(&t, root, 1, -1, &consumed));
  uint32_t next = random_below(1000);
  random_set_seed(6);
  EXPECT_EQ(next, random_below(1000));
  EXPECT_EQ(t.n, 1u);
  EXPECT_EQ(consumed, -7);
  ftree_free(&t);
  tree_free(donor);

}

// A value above 100 gives 100: each call takes the chunk, with no percent
// draw. The type has one chunk, so the pick makes no draw either.
TEST_F(PoolFirstTest, PercentAbove100Gives100) {

  tree_t *donor = one_leaf_tree(1, 0, "");
  ASSERT_NE(donor, nullptr);
  chunk_store_add_tree(donor);
  tree_set_pool_first_percent(150);

  ftree_t t;
  ftree_init(&t);
  random_set_seed(8);
  for (int i = 0; i < 100; ++i) {

    ftree_clear(&t);
    uint32_t root = ftree_open(&t, FT_NONE, 2, 0);
    int      consumed = -1;
    ASSERT_TRUE(tree_pool_child(&t, root, 1, 10, &consumed)) << i;
    EXPECT_EQ(consumed, 0);

  }

  uint32_t next = random_below(1000);
  random_set_seed(8);
  EXPECT_EQ(next, random_below(1000));
  ftree_free(&t);
  tree_free(donor);

}

// The setting 0: the mutation does not use the store. Its new subtree is the
// one of a generator call with the same draws.
TEST_F(PoolFirstTest, OffKeepsTheGeneratorOutput) {

  uint32_t type, rule, child;
  if (!has_parent_rule()) GTEST_SKIP() << kNoParentRule;
  ASSERT_TRUE(find_parent_rule(&type, &rule, &child));
  std::vector<tree_t *> donors;
  for (int k = 0; k < 5; ++k) {

    random_set_seed(100 + k);
    donors.push_back(gen_init__(1000));
    ASSERT_NE(donors.back(), nullptr);
    chunk_store_add_tree(donors.back());

  }

  tree_t *tree = one_leaf_tree(type, rule ? 0 : 1, "v");
  ASSERT_NE(tree, nullptr);
  tree_set_pool_first_percent(0);
  for (uint64_t seed = 0; seed < 20; ++seed) {

    random_set_seed(seed);
    tree_t *out = rules_mutation_tree(tree, 0, rule);
    ASSERT_NE(out, nullptr);
    random_set_seed(seed);
    ftree_t want;
    ftree_init(&want);
    int consumed = 0;
    ASSERT_NE(gen_funcs[type](&want, FT_NONE, 1000, &consumed, (int)rule),
              FT_NONE);
    EXPECT_TRUE(ftree_equal(&out->ft, 0, &want, 0)) << seed;
    ftree_free(&want);
    tree_free(out);

  }

  tree_free(tree);
  for (tree_t *d : donors)
    tree_free(d);

}

// The generator outside the mutations (grammar_generator) does not use the
// store, also with the setting 100 and after a mutation that used the hook
TEST_F(PoolFirstTest, GeneratorOutsideTheMutationsIgnoresTheSetting) {

  for (int k = 0; k < 5; ++k) {

    random_set_seed(200 + k);
    tree_t *donor = gen_init__(1000);
    ASSERT_NE(donor, nullptr);
    chunk_store_add_tree(donor);
    tree_free(donor);

  }

  for (uint64_t seed = 0; seed < 10; ++seed) {

    tree_set_pool_first_percent(100);
    random_set_seed(300 + seed);
    tree_t *tree = gen_init__(1000);
    ASSERT_NE(tree, nullptr);
    ASSERT_TRUE(tree_get_size(tree));
    tree_t *mutated = random_mutation_tree(tree);
    ASSERT_NE(mutated, nullptr);
    tree_free(mutated);
    tree_free(tree);

    tree_set_pool_first_percent(100);
    random_set_seed(seed);
    tree_t *with = gen_init__(1000);
    tree_set_pool_first_percent(0);
    random_set_seed(seed);
    tree_t *without = gen_init__(1000);
    ASSERT_NE(with, nullptr);
    ASSERT_NE(without, nullptr);
    EXPECT_TRUE(tree_equal(with, without)) << seed;
    tree_free(with);
    tree_free(without);

  }

}

// The setting 100 and a chunk of the child type that fits. The rules mutation
// keeps the forced rule at the root, and the child is the chunk.
TEST_F(PoolFirstTest, FittingChunkIsTheChild) {

  uint32_t type, rule, child;
  if (!has_parent_rule()) GTEST_SKIP() << kNoParentRule;
  ASSERT_TRUE(find_parent_rule(&type, &rule, &child));
  // The shortest text of the child type always fits in the limit of the child
  tree_t *donor =
      one_leaf_tree(child, 0, std::string(node_min_lens[child], 'z'));
  tree_t *tree = one_leaf_tree(type, rule ? 0 : 1, "v");
  ASSERT_NE(donor, nullptr);
  ASSERT_NE(tree, nullptr);
  chunk_store_add_tree(donor);
  tree_set_pool_first_percent(100);

  for (uint64_t seed = 0; seed < 10; ++seed) {

    random_set_seed(seed);
    tree_t *out = rules_mutation_tree(tree, 0, rule);
    ASSERT_NE(out, nullptr);
    EXPECT_EQ(out->ft.nodes[0].type, type);
    EXPECT_EQ(out->ft.nodes[0].rule, rule);
    uint32_t c = first_non_terminal_child(&out->ft, 0);
    ASSERT_NE(c, FT_NONE);
    EXPECT_TRUE(ftree_equal(&out->ft, c, &donor->ft, 0)) << seed;
    tree_free(out);

  }

  tree_free(tree);
  tree_free(donor);

}

// The setting 100 and a chunk that does not fit: the generator builds the
// child as with the setting 0, with the same draws
TEST_F(PoolFirstTest, ChunkAboveTheLimitIsNotUsed) {

  uint32_t type, rule, child;
  if (!has_parent_rule()) GTEST_SKIP() << kNoParentRule;
  ASSERT_TRUE(find_parent_rule(&type, &rule, &child));
  tree_t *donor = one_leaf_tree(child, 0, std::string(1001, 'z'));
  tree_t *tree = one_leaf_tree(type, rule ? 0 : 1, "v");
  ASSERT_NE(donor, nullptr);
  ASSERT_NE(tree, nullptr);
  chunk_store_add_tree(donor);

  for (uint64_t seed = 0; seed < 10; ++seed) {

    tree_set_pool_first_percent(100);
    random_set_seed(seed);
    tree_t *with = rules_mutation_tree(tree, 0, rule);
    tree_set_pool_first_percent(0);
    random_set_seed(seed);
    tree_t *without = rules_mutation_tree(tree, 0, rule);
    ASSERT_NE(with, nullptr);
    ASSERT_NE(without, nullptr);
    EXPECT_TRUE(tree_equal(with, without)) << seed;
    tree_free(with);
    tree_free(without);

  }

  tree_free(tree);
  tree_free(donor);

}

// Return true if a node type with at least two rules has a rule whose first
// nonterminal symbol has a rule with another first nonterminal symbol.
// find_grandchild needs such rules.
static bool has_grandchild_rule() {

  bool ok;
  for (uint32_t type = 1; type < kNodeTypes; ++type) {

    if (node_num_rules[type] < 2) continue;
    for (uint32_t rule = 0; rule < node_num_rules[type]; ++rule) {

      for (const rule_symbol &c : rule_symbols(type, rule, &ok)) {

        if (!c.type) continue;
        for (uint32_t r = 0; r < node_num_rules[c.type]; ++r) {

          for (const rule_symbol &g : rule_symbols(c.type, r, &ok)) {

            if (!g.type) continue;
            if (g.type != c.type) return true;
            break;

          }

        }

        break;

      }

    }

  }

  return false;

}

// Find a node type with at least two rules, a rule of it, and a seed. The
// generated subtree of the rule has a first non-terminal child of the type
// `child`. That child has a first non-terminal child of another type,
// `grandchild`.
static bool find_grandchild(uint32_t *type, uint32_t *rule, uint64_t *seed,
                            uint32_t *child, uint32_t *grandchild) {

  ftree_t t;
  ftree_init(&t);
  size_t n_types = sizeof(node_num_rules) / sizeof(node_num_rules[0]);
  for (uint32_t ty = 1; ty < n_types; ++ty) {

    if (node_num_rules[ty] < 2) continue;
    for (uint32_t r = 0; r < node_num_rules[ty]; ++r) {

      for (uint64_t s = 0; s < 20; ++s) {

        ftree_clear(&t);
        int consumed = 0;
        random_set_seed(s);
        if (gen_funcs[ty](&t, FT_NONE, 1000, &consumed, (int)r) == FT_NONE)
          continue;
        uint32_t c = first_non_terminal_child(&t, 0);
        if (c == FT_NONE) continue;
        uint32_t g = first_non_terminal_child(&t, c);
        if (g == FT_NONE || t.nodes[g].type == t.nodes[c].type) continue;
        *type = ty;
        *rule = r;
        *seed = s;
        *child = t.nodes[c].type;
        *grandchild = t.nodes[g].type;
        ftree_free(&t);
        return true;

      }

    }

  }

  ftree_free(&t);
  return false;

}

// The hook works at every depth. The child type has no chunk, so the generator
// builds the child. The first non-terminal child of that child is the chunk
// of its type.
TEST_F(PoolFirstTest, ChunkBelowAGeneratedChild) {

  uint32_t type, rule, child, grandchild;
  uint64_t seed;
  if (!has_grandchild_rule())
    GTEST_SKIP() << "no node type with two or more rules has a rule whose "
                    "first nonterminal has a rule with another nonterminal";
  ASSERT_TRUE(find_grandchild(&type, &rule, &seed, &child, &grandchild));
  // The shortest text of the type always fits in the limit of the node
  tree_t *donor =
      one_leaf_tree(grandchild, 0, std::string(node_min_lens[grandchild], 'z'));
  tree_t *tree = one_leaf_tree(type, rule ? 0 : 1, "v");
  ASSERT_NE(donor, nullptr);
  ASSERT_NE(tree, nullptr);
  chunk_store_add_tree(donor);
  tree_set_pool_first_percent(100);

  // Up to the grandchild, the draws are the same as in find_grandchild: the
  // root has the forced rule, and the child type has no chunk
  random_set_seed(seed);
  tree_t *out = rules_mutation_tree(tree, 0, rule);
  ASSERT_NE(out, nullptr);
  uint32_t c = first_non_terminal_child(&out->ft, 0);
  ASSERT_NE(c, FT_NONE);
  EXPECT_EQ(out->ft.nodes[c].type, child);
  uint32_t g = first_non_terminal_child(&out->ft, c);
  ASSERT_NE(g, FT_NONE);
  EXPECT_TRUE(ftree_equal(&out->ft, g, &donor->ft, 0));

  tree_free(out);
  tree_free(tree);
  tree_free(donor);

}

// The random mutation also uses the hook. With the setting 100, the chunk is
// in more than 10 of 300 new subtrees. The setting 0 never adds it.
TEST_F(PoolFirstTest, RandomMutationUsesTheStore) {

  uint32_t type, rule, child;
  if (!has_parent_rule()) GTEST_SKIP() << kNoParentRule;
  ASSERT_TRUE(find_parent_rule(&type, &rule, &child));
  const std::string text(node_min_lens[child] + 7, 'q');
  tree_t           *donor = one_leaf_tree(child, 0, text);
  ASSERT_NE(donor, nullptr);
  chunk_store_add_tree(donor);

  // The setting 100 first. A grammar with few nodes of the child type in the
  // new subtrees needs more than 300 mutations. The setting 0 then runs as
  // many mutations.
  tree_edit_t e;
  tree_edit_init(&e);
  int found[2] = {0, 0};
  int steps = 0;
  for (int k = 1; k >= 0; --k) {

    tree_set_pool_first_percent(k ? 100 : 0);
    random_set_seed(11);
    tree_t *tree = gen_init__(1000);
    ASSERT_NE(tree, nullptr);
    ASSERT_TRUE(tree_get_size(tree));
    int i = 0;
    for (; k ? i < 300 || (found[1] <= 10 && i < 5000) : i < steps; ++i) {

      ASSERT_TRUE(random_mutation(tree, &e));
      if (e.count != 1 || e.repl[0].donor != TREE_DONOR_SCRATCH) continue;
      const ftree_t *s = &e.scratch[0];
      for (uint32_t j = 1; j < s->n; ++j)
        if (ftree_equal(s, j, &donor->ft, 0)) ++found[k];

    }

    if (k) steps = i;
    tree_free(tree);

  }

  EXPECT_EQ(found[0], 0);
  EXPECT_GT(found[1], 10);
  tree_edit_free(&e);
  tree_free(donor);

}

// afl_custom_init reads POOL_FIRST_PERCENT
TEST_F(PoolFirstTest, InitReadsTheEnvironment) {

  uint32_t type, rule, child;
  if (!has_parent_rule()) GTEST_SKIP() << kNoParentRule;
  ASSERT_TRUE(find_parent_rule(&type, &rule, &child));
  setenv("POOL_FIRST_PERCENT", "100", 1);
  my_mutator_t *data = afl_custom_init(nullptr, 0);
  unsetenv("POOL_FIRST_PERCENT");
  ASSERT_NE(data, nullptr);

  tree_t *donor =
      one_leaf_tree(child, 0, std::string(node_min_lens[child], 'z'));
  tree_t *tree = one_leaf_tree(type, rule ? 0 : 1, "v");
  ASSERT_NE(donor, nullptr);
  ASSERT_NE(tree, nullptr);
  chunk_store_add_tree(donor);
  random_set_seed(0);
  tree_t *out = rules_mutation_tree(tree, 0, rule);
  ASSERT_NE(out, nullptr);
  uint32_t c = first_non_terminal_child(&out->ft, 0);
  ASSERT_NE(c, FT_NONE);
  EXPECT_TRUE(ftree_equal(&out->ft, c, &donor->ft, 0));

  tree_free(out);
  tree_free(tree);
  tree_free(donor);
  afl_custom_deinit(data);

}
