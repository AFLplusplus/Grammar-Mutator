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

#include <dirent.h>
#include <sys/stat.h>
#include <unistd.h>

#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <string>
#include <vector>

#include "tree.h"
#include "chunk_store.h"
#include "../src/chunk_store_internal.h"
#include "tree_mutation.h"
#include "f1_c_fuzz.h"
#include "utils.h"

#include "gtest/gtest.h"
#include "gtest_ext.h"
#include "tree_edit_helpers.h"
#include "grammar_helpers.h"

// The bytes of a node_t tree, from a tree_t copy of it
static std::string node_bytes(node_t *root) {

  tree_t *t = tree_from_nodes(node_clone(root));
  EXPECT_NE(t, nullptr);
  if (!t) return std::string();
  EXPECT_TRUE(tree_to_buf(t));
  std::string bytes((const char *)t->data_buf, t->data_len);
  tree_free(t);
  return bytes;

}

// The fixture keeps the node_t tree (node1 is its root) for the tests of the
// node functions, and `tree`, a tree_t copy of it. The records of `tree` in
// pre-order: 0 node1, 1 "{", 2 copy of node1, 3 "{", 4 node3, 5 node5, 6 "}",
// 7 node4.
class TreeTest : public ::testing::Test {

 protected:
  tree_t *tree;
  node_t *node1;
  node_t *node2;
  node_t *node3;
  node_t *node4;
  node_t *node5;

  TreeTest() {

    tree = nullptr;
    node1 = nullptr;
    node2 = nullptr;
    node3 = nullptr;
    node4 = nullptr;
    node5 = nullptr;

  }

  ~TreeTest() override = default;

  void SetUp() override {

    node1 = node_create_with_rule_id(1, 1);
    node2 = node_create_with_val(0, "{", 1);
    node3 = node_create_with_rule_id(1, 0);
    node4 = node_create_with_val(0, "}", 1);
    node5 = node_create_with_val(0, "123", 3);

    node_init_subnodes(node1, 3);
    node_set_subnode(node1, 0, node2);
    node_set_subnode(node1, 2, node4);

    node_init_subnodes(node3, 1);
    node_set_subnode(node3, 0, node5);

    auto _node = node_clone(node1);
    node_set_subnode(node1, 1, _node);
    node_set_subnode(_node, 1, node3);
    tree = tree_from_nodes(node_clone(node1));
    ASSERT_NE(tree, nullptr);

  }

  void TearDown() override {

    tree_free(tree);
    tree = nullptr;
    node_free(node1);
    node1 = nullptr;
    node2 = nullptr;
    node3 = nullptr;
    node4 = nullptr;
    node5 = nullptr;

  }

};

TEST_F(TreeTest, NodeCreate) {

  auto node = node_create(0);  // terminal node

  EXPECT_EQ(node->id, 0);

  EXPECT_EQ(node->recursion_edge_size, 0);
  EXPECT_EQ(node->non_term_size, 0);

  EXPECT_EQ(node->val_buf, nullptr);
  EXPECT_EQ(node->val_size, 0);
  EXPECT_EQ(node->val_len, 0);

  EXPECT_EQ(node->parent, nullptr);

  EXPECT_EQ(node->subnodes, nullptr);
  EXPECT_EQ(node->subnode_count, 0);

  node_free(node);

}

TEST_F(TreeTest, NodeCreateWithVal) {

  auto node = node_create_with_val(0, "test", 4);  // terminal node

  EXPECT_MEMEQ(node->val_buf, "test", 4);

  node_free(node);

}

TEST_F(TreeTest, InitSubnodes) {

  // terminal node
  auto term_node = node_create_with_val(0, "test", 4);
  node_init_subnodes(term_node, 100);
  EXPECT_EQ(term_node->subnode_count, 0);
  EXPECT_EQ(term_node->subnodes, nullptr);
  node_free(term_node);

  // non-terminal node
  auto non_term_node = node_create(1);
  node_init_subnodes(non_term_node, 3);
  EXPECT_EQ(non_term_node->subnode_count, 3);
  EXPECT_NE(non_term_node->subnodes, nullptr);

  node_init_subnodes(non_term_node, 10);
  EXPECT_EQ(non_term_node->subnode_count, 10);
  EXPECT_NE(non_term_node->subnodes, nullptr);

  node_init_subnodes(non_term_node, 0);
  EXPECT_EQ(non_term_node->subnode_count, 0);
  EXPECT_EQ(non_term_node->subnodes, nullptr);

  node_free(non_term_node);

}

TEST_F(TreeTest, NodeFree) {

  auto node1 = node_create(1);
  auto node2 = node_create(2);
  auto node3 = node_create(3);
  auto node4 = node_create_with_val(0, "abc", 3);
  auto node5 = node_create_with_val(0, "xyz", 3);

  node_init_subnodes(node1, 2);
  node_set_subnode(node1, 0, node2);
  node_set_subnode(node1, 1, node3);
  node_init_subnodes(node2, 1);
  node_set_subnode(node2, 0, node4);
  node_init_subnodes(node3, 1);
  node_set_subnode(node3, 0, node5);

  node_free(node1);

  // No need for any assertions
  // This test case is mainly for Valgrind memory check

}

TEST_F(TreeTest, NodeSetVal) {

  node_set_val(nullptr, "test", 4);  // no error

  auto node = node_create(1);
  // TODO: uncomment the following three lines after updating polled string
  //  node_set_val(node, "test", 4);
  //  EXPECT_EQ(node->val_size, 0);
  //  EXPECT_EQ(node->val_buf, nullptr);

  node_set_val(node, "test", 0);
  EXPECT_EQ(node->val_size, 0);
  EXPECT_EQ(node->val_len, 0);
  EXPECT_EQ(node->val_buf, nullptr);

  node_set_val(node, nullptr, 100);
  EXPECT_EQ(node->val_size, 0);
  EXPECT_EQ(node->val_len, 0);
  EXPECT_EQ(node->val_buf, nullptr);

  node_set_val(node, "test", 4);
  EXPECT_GE(node->val_size, node->val_len);
  EXPECT_EQ(node->val_len, 4);
  EXPECT_NE(node->val_buf, nullptr);
  EXPECT_MEMEQ(node->val_buf, "test", 4);

  node_free(node);

}

TEST_F(TreeTest, NodeSetSubnode) {

  node_set_subnode(nullptr, 1000, nullptr);  // no error

  auto subnode = node_create_with_val(0, "test", 4);
  auto term_node = node_create_with_val(0, "test", 4);
  // actually, the following function call does not initialize the subnode array
  node_init_subnodes(term_node, 3);
  node_set_subnode(term_node, 0, subnode);
  EXPECT_EQ(term_node->subnode_count, 0);
  EXPECT_EQ(term_node->subnodes, nullptr);

  node_free(term_node);

  auto node = node_create(1);
  node_init_subnodes(node, 1);
  node_set_subnode(node, 1, subnode);
  EXPECT_EQ(node->subnodes[0], nullptr);

  node_set_subnode(node, 0, subnode);
  EXPECT_EQ(node->subnodes[0], subnode);
  EXPECT_EQ(subnode->parent, node);

  node_free(node);

}

TEST_F(TreeTest, DumpTreeToBuffer) {

  tree_to_buf(tree);

  EXPECT_MEMEQ("{{123}}", tree->data_buf, tree->data_len);

}

TEST_F(TreeTest, ParseTreeFromBuffer) {

  // A manually constructed tree, which does not follow the grammar
  tree_to_buf(tree);
  tree_t *recovered_tree = tree_from_buf(tree->data_buf, tree->data_len);
  EXPECT_FALSE(tree_equal(tree, recovered_tree));
  tree_free(recovered_tree);

  // Generate a correct tree based on the existing grammar
  tree_t *tree2 = gen_init__(0);
  tree_to_buf(tree2);
  tree_t *recovered_tree2 = tree_from_buf(tree2->data_buf, tree2->data_len);
  EXPECT_TRUE(tree_equal(tree2, recovered_tree2));
  tree_to_buf(recovered_tree2);
  EXPECT_MEMEQ(tree2->data_buf, recovered_tree2->data_buf,
               recovered_tree2->data_len);
  tree_free(tree2);
  tree_free(recovered_tree2);

}

// The terminal of a rule with one terminal. Return false for another rule.
static bool one_terminal(uint32_t type, uint32_t rule, std::string *terminal) {

  bool                     ok;
  std::vector<rule_symbol> symbols = rule_symbols(type, rule, &ok);
  if (!ok || symbols.size() != 1 || symbols[0].type) return false;
  *terminal = symbols[0].text;
  return true;

}

// Return true if each rule of the node type is one terminal, and the type has
// two rules or more. ANTLR makes such a rule one set of tokens.
static bool is_set_type(uint32_t type) {

  // The answers, found once for each type: -1 for not known yet
  static std::vector<int> known(kNodeTypes, -1);
  if (known[type] < 0) {

    std::string terminal;
    known[type] = node_num_rules[type] >= 2;
    for (uint32_t rule = 0; known[type] && rule < node_num_rules[type]; ++rule)
      if (!one_terminal(type, rule, &terminal)) known[type] = 0;

  }

  return known[type] == 1;

}

// A rule of one terminal per alternative: the rule id of a parsed node must be
// the alternative of its text. ANTLR matches such a rule as one set of
// tokens. The generated parser then gives the first alternative for all.
TEST_F(TreeTest, ParseGivesTheRuleIdOfAOneTerminalAlternative) {

  bool any = false;
  for (uint32_t type = 1; type < kNodeTypes; ++type)
    any = any || is_set_type(type);
  if (!any)
    GTEST_SKIP() << "no rule of the grammar has one terminal in each "
                    "of two or more alternatives";

  size_t checked = 0, not_first = 0;
  for (uint64_t seed = 1; seed <= 100; ++seed) {

    random_set_seed(seed);
    tree_t *gen = gen_init__(200);
    ASSERT_NE(gen, nullptr);
    ASSERT_TRUE(tree_to_buf(gen));
    tree_t *parsed = tree_from_buf(gen->data_buf, gen->data_len);
    tree_free(gen);
    if (!parsed) continue;
    const ftree_t *ft = &parsed->ft;
    for (uint32_t i = 0; i + 1 < ft->n; ++i) {

      const fnode_t *f = &ft->nodes[i];
      const fnode_t *child = &ft->nodes[i + 1];
      if (!f->type || !is_set_type(f->type) || f->size != 2 || child->type)
        continue;
      ASSERT_LT(f->rule, node_num_rules[f->type]);
      std::string terminal;
      ASSERT_TRUE(one_terminal(f->type, f->rule, &terminal));
      std::string text((const char *)ft->vals + child->val_off, child->val_len);
      EXPECT_EQ(terminal, text) << node_type_str(f->type) << " " << f->rule;
      ++checked;
      if (f->rule) ++not_first;

    }

    tree_free(parsed);

  }

  // The generator makes the rules of a set at random, so the parses must give
  // other rules than the first one too
  EXPECT_GT(checked, 0u);
  EXPECT_GT(not_first, 0u);

}

// The generator gives each rule its symbols: a nonterminal child of the type
// of the symbol, and a terminal child with the bytes of the terminal (UTF-8)
TEST_F(TreeTest, GeneratedRuleHasTheSymbolsOfTheRule) {

  size_t terminals = 0;
  for (uint32_t type = 1; type < kNodeTypes; ++type) {

    for (uint32_t rule = 0; rule < node_num_rules[type]; ++rule) {

      bool                     ok;
      std::vector<rule_symbol> symbols = rule_symbols(type, rule, &ok);
      ASSERT_TRUE(ok) << node_type_str(type) << " " << rule;
      ftree_t t;
      ftree_init(&t);
      random_set_seed(rule);
      int consumed = 0;
      ASSERT_EQ(gen_funcs[type](&t, FT_NONE, 1000, &consumed, (int)rule), 0u);
      ASSERT_FALSE(t.oom);
      EXPECT_EQ(t.nodes[0].rule, rule);
      std::vector<uint32_t> children;
      for (uint32_t c = 1; c < t.nodes[0].size; c += t.nodes[c].size)
        children.push_back(c);
      ASSERT_EQ(children.size(), symbols.size())
          << node_type_str(type) << " " << rule;
      for (size_t k = 0; k < symbols.size(); ++k) {

        const fnode_t *c = &t.nodes[children[k]];
        EXPECT_EQ(c->type, symbols[k].type)
            << node_type_str(type) << " " << rule << " " << k;
        if (symbols[k].type) continue;
        EXPECT_EQ(std::string((const char *)t.vals + c->val_off, c->val_len),
                  symbols[k].text)
            << node_type_str(type) << " " << rule << " " << k;
        ++terminals;

      }

      ftree_free(&t);

    }

  }

  EXPECT_GT(terminals, 0u);

}

TEST_F(TreeTest, ClonedTreeShouldEqual) {

  tree_t *new_tree = tree_clone(tree);

  EXPECT_TRUE(tree_equal(tree, new_tree));

  tree_free(new_tree);

}

TEST_F(TreeTest, ClonedTreeHaveIdenticalDataBuffer) {

  tree_t *new_tree = tree_clone(tree);

  tree_to_buf(tree);
  tree_to_buf(new_tree);

  EXPECT_EQ(tree->data_len, new_tree->data_len);
  EXPECT_MEMEQ(tree->data_buf, new_tree->data_buf, tree->data_len);

  tree_free(new_tree);

}

TEST_F(TreeTest, TreeEqualIsNodeEqual) {

  tree_t *new_tree = tree_clone(tree);
  tree_t *other = tree_from_nodes(node_clone(node3));
  ASSERT_NE(other, nullptr);
  node_t *a = ftree_to_node(&tree->ft, 0);
  node_t *b = ftree_to_node(&new_tree->ft, 0);
  node_t *c = ftree_to_node(&other->ft, 0);

  EXPECT_EQ(tree_equal(nullptr, nullptr), node_equal(nullptr, nullptr));
  EXPECT_TRUE(tree_equal(tree, new_tree));
  EXPECT_EQ(tree_equal(tree, new_tree), node_equal(a, b));
  EXPECT_FALSE(tree_equal(tree, other));
  EXPECT_EQ(tree_equal(tree, other), node_equal(a, c));
  EXPECT_FALSE(tree_equal(tree, nullptr));

  node_free(a);
  node_free(b);
  node_free(c);
  tree_free(other);
  tree_free(new_tree);

}

TEST_F(TreeTest, TreeGetSize) {

  size_t tree_size = tree_get_size(tree);
  EXPECT_EQ(tree_size, 3);

}

TEST_F(TreeTest, NullNodeEqual) {

  EXPECT_TRUE(node_equal(nullptr, nullptr));

  node_t *node = node_create(0);
  EXPECT_FALSE(node_equal(node, nullptr));

  node_free(node);

}

TEST_F(TreeTest, ReplaceNode) {

  node_get_size(node1);

  node_t *_node = node_create_with_val(0, "null", 4);

  EXPECT_TRUE(node_replace_subnode(node5->parent, node5, _node));
  EXPECT_EQ(node_bytes(node1), "{{null}}");

  EXPECT_TRUE(node_replace_subnode(_node->parent, _node, node5));
  EXPECT_EQ(node_bytes(node1), "{{123}}");

  node_free(_node);

}

TEST_F(TreeTest, PickNonTermNodeNeverNull) {

  node_t *picked_node = nullptr;

  node_t *_start = node_create(1);
  node_get_size(_start);
  for (int i = 0; i < 100; ++i) {

    picked_node = node_pick_non_term_subnode(_start);
    EXPECT_EQ(picked_node->non_term_size, 1);
    EXPECT_NE(picked_node->id, 0);
    EXPECT_EQ(picked_node, _start);

  }

  // start -> json
  _start->subnode_count = 1;
  _start->subnodes = (node_t **)malloc(1 * sizeof(node_t *));
  node_t *_json = node_create(1);
  node_set_subnode(_start, 0, _json);
  node_get_size(_start);
  EXPECT_EQ(_start->non_term_size, 2);

  for (int i = 0; i < 100; ++i) {

    picked_node = node_pick_non_term_subnode(_start);
    EXPECT_NE(picked_node->id, 0);
    EXPECT_TRUE(picked_node == _start || picked_node == _json);

  }

  node_free(_start);

}

TEST_F(TreeTest, PickRecursionEdgeNeverNull) {

  auto node1 = node_create(1);
  auto node2 = node_create(1);
  auto node3 = node_create(1);
  auto node4 = node_create(1);
  auto node5 = node_create(2);
  auto node6 = node_create(1);
  auto node7 = node_create_with_val(0, "test", 4);

  edge_t picked_edge = {nullptr, nullptr, 0};

  node_init_subnodes(node1, 3);
  node_set_subnode(node1, 0, node2);
  node_set_subnode(node1, 1, node3);
  node_set_subnode(node1, 2, node7);
  node_init_subnodes(node3, 3);
  node_set_subnode(node3, 0, node4);
  node_set_subnode(node3, 1, node5);
  node_set_subnode(node3, 2, node6);

  node_get_size(node1);
  EXPECT_EQ(node1->recursion_edge_size, 4);
  for (int i = 0; i < 100; ++i) {

    picked_edge = node_pick_recursion_edge(node1);
    if (picked_edge.parent == node1) {

      if (picked_edge.subnode == node2) {

        EXPECT_EQ(picked_edge.subnode_offset, 0);

      } else if (picked_edge.subnode == node3) {

        EXPECT_EQ(picked_edge.subnode_offset, 1);

      } else {

        // should not reach here
        EXPECT_FALSE(true);
        break;

      }

    } else if (picked_edge.parent == node3) {

      if (picked_edge.subnode == node4) {

        EXPECT_EQ(picked_edge.subnode_offset, 0);

      } else if (picked_edge.subnode == node6) {

        EXPECT_EQ(picked_edge.subnode_offset, 2);

      } else {

        // should not reach here
        EXPECT_FALSE(true);
        break;

      }

    } else {

      // should not reach here
      EXPECT_FALSE(true);
      break;

    }

  }

  node_free(node1);

}

TEST_F(TreeTest, TreeGetRecursionEdges) {

  EXPECT_EQ(tree->re_list, nullptr);
  EXPECT_EQ(tree_pop_recursion_edge(tree), FT_NONE);
  ASSERT_TRUE(tree_get_recursion_edges(tree));
  EXPECT_NE(tree->re_list, nullptr);

  // The edges in pre-order: node1 -> its copy (record 2), then the copy ->
  // node3 (record 4)
  EXPECT_EQ(tree->re_count, 2u);
  EXPECT_EQ(tree_recursion_edges_left(tree), 2u);
  EXPECT_EQ(tree_pop_recursion_edge(tree), 2u);
  EXPECT_EQ(tree->ft.nodes[2].parent, 0u);
  EXPECT_EQ(tree_recursion_edges_left(tree), 1u);
  EXPECT_EQ(tree_pop_recursion_edge(tree), 4u);
  EXPECT_EQ(tree->ft.nodes[4].parent, 2u);
  EXPECT_EQ(tree_recursion_edges_left(tree), 0u);
  EXPECT_EQ(tree_pop_recursion_edge(tree), FT_NONE);

  // A new walk starts at the first edge again
  ASSERT_TRUE(tree_get_recursion_edges(tree));
  EXPECT_EQ(tree_pop_recursion_edge(tree), 2u);

}

TEST_F(TreeTest, TreeGetNonTerminalNodes) {

  EXPECT_EQ(tree->nt_list, nullptr);
  EXPECT_EQ(tree_pop_non_terminal(tree), FT_NONE);
  ASSERT_TRUE(tree_get_non_terminal_nodes(tree));
  EXPECT_NE(tree->nt_list, nullptr);

  EXPECT_EQ(tree->nt_count, 3u);
  EXPECT_EQ(tree_non_terminals_left(tree), 3u);
  EXPECT_EQ(tree_pop_non_terminal(tree), 0u);
  EXPECT_EQ(tree_pop_non_terminal(tree), 2u);
  EXPECT_EQ(tree_non_terminals_left(tree), 1u);
  EXPECT_EQ(tree_pop_non_terminal(tree), 4u);
  EXPECT_EQ(tree_non_terminals_left(tree), 0u);
  EXPECT_EQ(tree_pop_non_terminal(tree), FT_NONE);

  ASSERT_TRUE(tree_get_non_terminal_nodes(tree));
  EXPECT_EQ(tree_non_terminals_left(tree), 3u);

}

// The counts of each subtree, as node_get_size gives them
TEST_F(TreeTest, TreeGetSizeSetsTheCounts) {

  EXPECT_EQ(tree->nt_size, nullptr);
  EXPECT_EQ(tree->re_size, nullptr);
  EXPECT_EQ(tree_get_size(tree), 3u);
  ASSERT_NE(tree->nt_size, nullptr);
  ASSERT_NE(tree->re_size, nullptr);
  const uint32_t want_nt[8] = {3, 0, 2, 0, 1, 0, 0, 0};
  const uint32_t want_re[8] = {2, 0, 1, 0, 0, 0, 0, 0};
  for (uint32_t i = 0; i < 8; ++i) {

    EXPECT_EQ(tree->nt_size[i], want_nt[i]) << i;
    EXPECT_EQ(tree->re_size[i], want_re[i]) << i;

  }

  node_get_size(node1);
  EXPECT_EQ(tree->nt_size[0], node1->non_term_size);
  EXPECT_EQ(tree->re_size[0], node1->recursion_edge_size);

}

// tree_from_nodes takes the node_t tree. A NULL root gives no tree.
TEST(TreeFromNodes, ConvertsAndFreesTheNodes) {

  EXPECT_EQ(tree_from_nodes(nullptr), nullptr);

  // A NULL child is skipped
  node_t *root = node_create_with_rule_id(1, 2);
  node_init_subnodes(root, 3);
  node_set_subnode(root, 0, node_create_with_val(0, "a", 1));
  node_set_subnode(root, 2, node_create_with_val(0, "b", 1));
  tree_t *tree = tree_from_nodes(root);  // frees `root`
  ASSERT_NE(tree, nullptr);
  EXPECT_EQ(tree->ft.n, 3u);
  EXPECT_TRUE(ftree_check(&tree->ft));
  EXPECT_EQ(tree->ft.nodes[0].type, 1u);
  EXPECT_EQ(tree->ft.nodes[0].rule, 2u);
  ASSERT_TRUE(tree_to_buf(tree));
  EXPECT_EQ(std::string((char *)tree->data_buf, tree->data_len), "ab");
  tree_free(tree);

}

// An empty tree (tree_create) has no node, no bytes, and no step
TEST(TreeFromNodes, EmptyTree) {

  tree_t *tree = tree_create();
  ASSERT_NE(tree, nullptr);
  EXPECT_EQ(tree_get_size(tree), 0u);
  EXPECT_TRUE(tree_to_buf(tree));
  EXPECT_EQ(tree->data_len, 0u);
  EXPECT_TRUE(tree_serialize(tree));
  EXPECT_EQ(tree->ser_len, 0u);
  EXPECT_TRUE(tree_get_non_terminal_nodes(tree));
  EXPECT_TRUE(tree_get_recursion_edges(tree));
  EXPECT_EQ(tree_non_terminals_left(tree), 0u);
  EXPECT_EQ(tree_recursion_edges_left(tree), 0u);
  EXPECT_EQ(rules_mutation_count(tree), 0u);

  tree_t *copy = tree_clone(tree);
  ASSERT_NE(copy, nullptr);
  EXPECT_TRUE(tree_equal(tree, copy));
  tree_free(copy);
  tree_free(tree);

}

TEST_F(TreeTest, TreeSerializeDeserialize) {

  tree_serialize(tree);
  // The mark and the version (5 bytes), the node count (1 byte), and the 8
  // nodes: each non-terminal node has 3 one-byte fields, each leaf has 2 and
  // its value (7 value bytes in all).
  EXPECT_EQ(tree->ser_len, 5 + 1 + 3 * 3 + 5 * 2 + 7);

  tree_t *new_tree = tree_deserialize(tree->ser_buf, tree->ser_len);

  EXPECT_TRUE(tree_equal(tree, new_tree));

  tree_free(new_tree);

}

TEST_F(TreeTest, FormatTwoStartsWithMark) {

  tree_serialize(tree);
  ASSERT_GE(tree->ser_len, 5u);
  const uint8_t mark[5] = {0x89, 'G', 'M', 'T', TREE_FILE_VERSION};
  EXPECT_EQ(memcmp(tree->ser_buf, mark, sizeof(mark)), 0);
  EXPECT_EQ(TREE_FILE_VERSION, 2);

}

// Append the little-endian bytes of the four header fields of a format 1 node,
// then its value
static void put_format_one_node(std::string &out, uint32_t id, uint32_t rule_id,
                                uint32_t           subnode_count,
                                const std::string &val) {

  for (uint32_t v : {id, rule_id, subnode_count, (uint32_t)val.size()})
    for (int i = 0; i < 4; ++i)
      out.push_back((char)((v >> (8 * i)) & 0xFF));
  out += val;

}

TEST(TreeFile, ReadsFormatOne) {

  // A tree file of an older version: a root of type 1 with an unknown rule,
  // and two leaves, one of them not ASCII
  std::string data;
  put_format_one_node(data, 1, RULE_ID_UNKNOWN, 2, "");
  put_format_one_node(data, 0, 0, 0, "a");
  put_format_one_node(data, 0, 0, 0, "\xc3\xa9");

  node_t *root = node_create_with_rule_id(1, RULE_ID_UNKNOWN);
  node_init_subnodes(root, 2);
  node_set_subnode(root, 0, node_create_with_val(0, "a", 1));
  node_set_subnode(root, 1, node_create_with_val(0, "\xc3\xa9", 2));
  tree_t *expected = tree_from_nodes(root);
  ASSERT_NE(expected, nullptr);

  tree_t *tree = tree_deserialize((const uint8_t *)data.data(), data.size());
  ASSERT_NE(tree, nullptr);
  EXPECT_TRUE(tree_equal(tree, expected));

  tree_to_buf(tree);
  EXPECT_EQ(std::string((char *)tree->data_buf, tree->data_len), "a\xc3\xa9");

  tree_free(tree);
  tree_free(expected);

}

TEST(TreeFile, FormatTwoLargeFields) {

  // Fields that need more than one varint byte: a type of 300, a rule id of
  // 70000, a value of 200 bytes, and a node with 130 children
  node_t *root = node_create_with_rule_id(300, 70000);
  node_init_subnodes(root, 130);
  std::string big(200, 'v');
  node_set_subnode(root, 0, node_create_with_val(0, big.data(), big.size()));
  for (uint32_t i = 1; i < 130; ++i)
    node_set_subnode(root, i, node_create_with_val(0, "x", 1));

  tree_t *tree = tree_from_nodes(root);
  ASSERT_NE(tree, nullptr);
  ASSERT_TRUE(tree_serialize(tree));

  tree_t *copy = tree_deserialize(tree->ser_buf, tree->ser_len);
  ASSERT_NE(copy, nullptr);
  EXPECT_TRUE(tree_equal(tree, copy));
  EXPECT_EQ(copy->ft.nodes[0].type, 300u);
  EXPECT_EQ(copy->ft.nodes[0].rule, 70000u);

  tree_free(copy);
  tree_free(tree);

}

TEST(TreeFile, FormatTwoRuleIdUnknown) {

  node_t *root = node_create_with_rule_id(2, RULE_ID_UNKNOWN);
  node_init_subnodes(root, 1);
  node_t *mid = node_create_with_rule_id(3, 0);
  node_set_subnode(root, 0, mid);
  // A non-terminal node with no children keeps its value
  node_set_val(mid, "m", 1);

  tree_t *tree = tree_from_nodes(root);
  ASSERT_NE(tree, nullptr);
  ASSERT_TRUE(tree_serialize(tree));

  tree_t *copy = tree_deserialize(tree->ser_buf, tree->ser_len);
  ASSERT_NE(copy, nullptr);
  EXPECT_TRUE(tree_equal(tree, copy));
  EXPECT_EQ(copy->ft.nodes[0].rule, RULE_ID_UNKNOWN);
  EXPECT_EQ(copy->ft.nodes[1].rule, 0u);
  ASSERT_TRUE(tree_to_buf(copy));
  EXPECT_EQ(std::string((char *)copy->data_buf, copy->data_len), "m");

  tree_free(copy);
  tree_free(tree);

}

TEST(TreeFile, NodeWithValueAndNullChildrenKeepsItsBytes) {

  // The node has a value and subnodes, but every subnode is NULL. The tree
  // prints nothing for the node. The file must not give it a value.
  node_t *root = node_create_with_rule_id(2, 0);
  node_init_subnodes(root, 2);
  node_set_val(root, "v", 1);

  tree_t *tree = tree_from_nodes(root);  // frees `root`
  ASSERT_NE(tree, nullptr);
  ASSERT_TRUE(tree_to_buf(tree));
  std::string before((const char *)tree->data_buf, tree->data_len);
  EXPECT_EQ(before, "");  // as the node_t tree prints it
  ASSERT_TRUE(tree_serialize(tree));

  tree_t *copy = tree_deserialize(tree->ser_buf, tree->ser_len);
  ASSERT_NE(copy, nullptr);
  tree_to_buf(copy);
  std::string after((const char *)copy->data_buf, copy->data_len);
  EXPECT_EQ(before, after);

  tree_free(copy);
  tree_free(tree);

}

TEST_F(TreeTest, FormatTwoRejectsBadData) {

  ASSERT_TRUE(tree_serialize(tree));
  const std::string good((char *)tree->ser_buf, tree->ser_len);
  auto              parse = [](const std::string &d) {

    return tree_deserialize((const uint8_t *)d.data(), d.size());

  };

  tree_t *check = parse(good);
  ASSERT_NE(check, nullptr);
  tree_free(check);

  // Each truncation, and one byte more
  for (size_t len = 0; len < good.size(); ++len)
    EXPECT_EQ(parse(good.substr(0, len)), nullptr) << len;
  EXPECT_EQ(parse(good + "x"), nullptr);

  // Another version
  std::string bad = good;
  bad[4] = 3;
  EXPECT_EQ(parse(bad), nullptr);

  // The node count (byte 5 is 8) one too high and one too low
  bad = good;
  bad[5] = 9;
  EXPECT_EQ(parse(bad), nullptr);
  bad[5] = 7;
  EXPECT_EQ(parse(bad), nullptr);

  // A node count that the data cannot hold: UINT32_MAX in 5 varint bytes
  const std::string head = good.substr(0, 5);
  const std::string rest = good.substr(6);
  EXPECT_EQ(parse(head + std::string("\xff\xff\xff\xff\x0f", 5) + rest),
            nullptr);
  // A varint of 6 bytes, and a 5th byte above 32 bits
  EXPECT_EQ(parse(head + std::string("\x88\x80\x80\x80\x80\x00", 6) + rest),
            nullptr);
  EXPECT_EQ(parse(head + std::string("\x88\x80\x80\x80\x10", 5) + rest),
            nullptr);

  // The root (bytes 6 to 8: type, rule id + 1, child count) with a child
  // count of UINT32_MAX
  EXPECT_EQ(parse(good.substr(0, 8) + std::string("\xff\xff\xff\xff\x0f", 5) +
                  good.substr(9)),
            nullptr);

  // The first leaf (bytes 9 to 11: type 0, length 1, "{") with a value length
  // beyond the end
  bad = good;
  bad[10] = 0x7f;
  EXPECT_EQ(parse(bad), nullptr);

}

TEST_F(TreeTest, DeserializeRejectsBadLengths) {

  // Format 1 data of a tree with a root and three leaves
  std::string good;
  put_format_one_node(good, 1, 1, 3, "");
  put_format_one_node(good, 0, 0, 0, "{");
  put_format_one_node(good, 0, 0, 0, "}");
  put_format_one_node(good, 0, 0, 0, "}");
  tree_t *check = tree_deserialize((const uint8_t *)good.data(), good.size());
  ASSERT_NE(check, nullptr);
  tree_free(check);

  // The fields of the root node: id, rule_id, subnode_count, val_len
  const size_t   subnode_count_offset = 8, val_len_offset = 12;
  const uint32_t bad_values[] = {UINT32_MAX, 0x10000000};
  for (size_t offset : {subnode_count_offset, val_len_offset}) {

    for (uint32_t bad : bad_values) {

      std::string data = good;
      memcpy(&data[offset], &bad, sizeof(bad));
      EXPECT_EQ(tree_deserialize((const uint8_t *)data.data(), data.size()),
                nullptr)
          << offset << " " << bad;

    }

  }

  // A leaf (id 0) with a subnode
  const uint32_t leaf_with_child[8] = {0, 0, 1, 0, 0, 0, 0, 0};
  EXPECT_EQ(tree_deserialize((const uint8_t *)leaf_with_child,
                             sizeof(leaf_with_child)),
            nullptr);

  // A tree file that ends early
  for (size_t len : {(size_t)0, (size_t)15, good.size() - 1})
    EXPECT_EQ(tree_deserialize((const uint8_t *)good.data(), len), nullptr)
        << len;

}

TEST_F(TreeTest, DeepTreeNoRecursion) {

  // A chain of non-terminal nodes with one leaf "x" at the bottom
  const size_t depth = 1000000;
  node_t      *cur = node_create_with_val(0, "x", 1);
  for (size_t i = 0; i < depth; ++i) {

    node_t *parent = node_create(1);
    node_init_subnodes(parent, 1);
    node_set_subnode(parent, 0, cur);
    cur = parent;

  }

  tree_t *tree = tree_from_nodes(cur);
  ASSERT_NE(tree, nullptr);

  EXPECT_EQ(tree_get_size(tree), depth);
  EXPECT_EQ(tree->re_size[0], depth - 1);

  tree_to_buf(tree);
  ASSERT_EQ(tree->data_len, 1u);
  EXPECT_EQ(tree->data_buf[0], 'x');

  tree_serialize(tree);
  tree_t *new_tree = tree_deserialize(tree->ser_buf, tree->ser_len);
  ASSERT_NE(new_tree, nullptr);
  EXPECT_TRUE(tree_equal(tree, new_tree));
  tree_free(new_tree);

  new_tree = tree_clone(tree);
  EXPECT_TRUE(tree_equal(tree, new_tree));
  EXPECT_EQ(new_tree->ft.nodes[1].parent, 0u);
  tree_free(new_tree);

  tree_get_non_terminal_nodes(tree);
  EXPECT_EQ(tree_non_terminals_left(tree), depth);

  tree_get_recursion_edges(tree);
  EXPECT_EQ(tree_recursion_edges_left(tree), depth - 1);

  random_set_seed(0);
  EXPECT_NE(ftree_pick_non_term(&tree->ft, tree->nt_size), FT_NONE);
  uint32_t parent = FT_NONE, child = FT_NONE;
  EXPECT_TRUE(
      ftree_pick_recursion_edge(&tree->ft, tree->re_size, &parent, &child));
  EXPECT_NE(child, FT_NONE);

  tree_free(tree);

}

#if defined(ENABLE_PARSING_ARRAY_RB) && defined(ARRAY_RB_PATH)
TEST_F(TreeTest, ParseArrayRb) {

  tree_t *array_rb_tree = load_tree_from_test_case(ARRAY_RB_PATH);
  tree_to_buf(array_rb_tree);
  EXPECT_EQ(array_rb_tree->data_len, 4052);
  tree_free(array_rb_tree);

}

#endif

#if defined(RUBY_CASES_DIR)
// Each .rb file in RUBY_CASES_DIR fits grammars/ruby.json. So the
// parser keeps every byte, and the tree gives the file again.
TEST_F(TreeTest, RubyCasesRoundTrip) {

  DIR *dir = opendir(RUBY_CASES_DIR);
  ASSERT_NE(dir, nullptr);

  int            count = 0;
  struct dirent *entry;
  while ((entry = readdir(dir)) != nullptr) {

    std::string name = entry->d_name;
    if (name.size() <= 3 || name.compare(name.size() - 3, 3, ".rb") != 0)
      continue;

    std::ifstream file(std::string(RUBY_CASES_DIR) + "/" + name,
                       std::ios::binary);
    ASSERT_TRUE(file.good()) << name;
    std::string content((std::istreambuf_iterator<char>(file)),
                        std::istreambuf_iterator<char>());

    parse_status_t status = PARSE_THREAD_ERROR;
    tree_t *tree = tree_parse((const uint8_t *)content.data(), content.size(),
                              nullptr, &status);
    ASSERT_NE(tree, nullptr) << name;
    EXPECT_EQ(status, PARSE_OK) << name;
    ASSERT_TRUE(tree_to_buf(tree)) << name;
    EXPECT_EQ(std::string((const char *)tree->data_buf, tree->data_len),
              content)
        << name;
    tree_free(tree);
    ++count;

  }

  closedir(dir);
  EXPECT_EQ(count, 6);

}

#endif

/**
 * A known issue: ANTLRInputStream does not accept string with special
 * character (https://github.com/antlr/antlr4/issues/2036)
 */
TEST_F(TreeTest, ParseSpecialCharacter) {

  char special_str[] = "\xFD";
  auto len = strlen(special_str);
  auto tree = tree_from_buf((const uint8_t *)special_str, len);
  EXPECT_EQ(tree, nullptr);

}

TEST_F(TreeTest, TreeParseReportsStatus) {

  parse_status_t status = PARSE_THREAD_ERROR;
  char           bad[] = "\xFD";
  EXPECT_EQ(tree_parse((const uint8_t *)bad, 1, nullptr, &status), nullptr);
  EXPECT_EQ(status, PARSE_NOT_UTF8);

  // A generated tree gives a valid test case for any grammar
  tree_t *gen = gen_init__(0);
  tree_to_buf(gen);
  status = PARSE_THREAD_ERROR;
  tree_t *parsed = tree_parse(gen->data_buf, gen->data_len, nullptr, &status);
  EXPECT_NE(parsed, nullptr);
  EXPECT_EQ(status, PARSE_OK);
  tree_free(parsed);
  tree_free(gen);

  // The status pointer may be NULL
  EXPECT_EQ(tree_parse((const uint8_t *)bad, 1, nullptr, nullptr), nullptr);

}

// Return true if the tree has a terminal node without a value. A token from
// the lexer has at least one character. So for the JSON shim, such a node is a
// token that ANTLR made up in recovery.
static bool has_empty_terminal(const tree_t *tree) {

  for (uint32_t i = 0; i < tree->ft.n; ++i) {

    const fnode_t *f = &tree->ft.nodes[i];
    if (f->type == 0 && f->size == 1 && f->val_len == 0) return true;

  }

  return false;

}

// ANTLR can make up a token in error recovery (its text is "<missing X>").
// That text is not in the input, so the tree must not hold it.
TEST_F(TreeTest, RecoveredMissingTokenIsNotInTheTree) {

  const char *inputs[] = {"def a.b(1", "a=[1,2", "a=(1", "a = b.c(1"};
  int         made_up = 0;
  for (const char *input : inputs) {

    parse_status_t status = PARSE_THREAD_ERROR;
    tree_t        *t =
        tree_parse((const uint8_t *)input, strlen(input), nullptr, &status);
    if (!t) continue;  // a grammar that rejects the input has nothing to check

    EXPECT_EQ(status, PARSE_OK) << input;  // a recovered tree is still OK
    tree_to_buf(t);
    std::string bytes((const char *)t->data_buf, t->data_len);
    EXPECT_EQ(bytes.find("<missing"), std::string::npos)
        << input << " -> " << bytes;
    if (has_empty_terminal(t)) ++made_up;
    tree_free(t);

  }

  // The CI runs the unit tests with the Ruby grammar. There, at least one
  // input must make ANTLR make up a token, so that the test checks something.
  if (strcmp(GRAMMAR_NAME, "ruby") == 0) EXPECT_GT(made_up, 0);

}

TEST_F(TreeTest, EmptyTestCaseFile) {

  const char *fn = "empty_test_case_file";
  FILE       *f = fopen(fn, "wb");
  ASSERT_NE(f, nullptr);
  fclose(f);

  // A raw value that is not a valid status proves that the parser ran. The
  // code stores it as bytes, so the enum never holds a value out of its range.
  static_assert(sizeof(parse_status_t) == sizeof(unsigned),
                "the test needs a status the size of unsigned");
  const unsigned sentinel = 99;
  parse_status_t status;
  memcpy(&status, &sentinel, sizeof(status));
  tree_t  *t = load_tree_from_test_case_ex(fn, nullptr, &status);
  unsigned after;
  memcpy(&after, &status, sizeof(after));
  EXPECT_NE(after, sentinel);
  if (t) tree_free(t);
  remove(fn);

}

// An empty tree file and a folder give no tree, and each failed read keeps no
// file descriptor open. With the folder, open succeeds and mmap fails.
TEST_F(TreeTest, FailedTreeFileReadsKeepNoDescriptor) {

  const char *empty = "empty_tree_file";
  const char *folder = "tree_file_folder";
  std::filesystem::remove_all(folder);
  FILE *f = fopen(empty, "wb");
  ASSERT_NE(f, nullptr);
  fclose(f);
  ASSERT_EQ(mkdir(folder, 0700), 0);

  int before = dup(0);
  close(before);
  for (int i = 0; i < 64; ++i)
    EXPECT_EQ(read_tree_from_file(empty), nullptr);
  for (int i = 0; i < 4; ++i)
    EXPECT_EQ(read_tree_from_file(folder), nullptr);
  int after = dup(0);
  close(after);
  EXPECT_EQ(after, before);

  remove(empty);
  rmdir(folder);

}

TEST_F(TreeTest, MissingTestCaseFileKeepsStatus) {

  parse_status_t status = PARSE_OK;
  EXPECT_EQ(
      load_tree_from_test_case_ex("no_such_test_case_file", nullptr, &status),
      nullptr);
  EXPECT_EQ(status, PARSE_OK);

}

TEST_F(TreeTest, ParserCacheStatesAreStableOnReparse) {

  tree_t *gen = gen_init__(0);
  tree_to_buf(gen);
  std::string input((const char *)gen->data_buf, gen->data_len);
  tree_free(gen);

  parse_status_t status = PARSE_SYNTAX_ERROR;
  tree_t        *parsed =
      tree_parse((const uint8_t *)input.data(), input.size(), nullptr, &status);
  ASSERT_NE(parsed, nullptr);
  EXPECT_EQ(status, PARSE_OK);
  tree_free(parsed);

  size_t parser1 = 0, lexer1 = 0;
  ASSERT_TRUE(tree_parser_cache_states(&parser1, &lexer1));
  // The ruby grammar has two decisions that need prediction, and a generated
  // input does not reach them. So the parser count can stay 0 here.
  EXPECT_GT(lexer1, 0u);

  parsed =
      tree_parse((const uint8_t *)input.data(), input.size(), nullptr, &status);
  ASSERT_NE(parsed, nullptr);
  tree_free(parsed);

  size_t parser2 = 0, lexer2 = 0;
  ASSERT_TRUE(tree_parser_cache_states(&parser2, &lexer2));
  EXPECT_EQ(parser2, parser1);
  EXPECT_EQ(lexer2, lexer1);

}

TEST_F(TreeTest, NotUtf8InputDoesNotTouchTheCache) {

  size_t parser1 = 0, lexer1 = 0;
  ASSERT_TRUE(tree_parser_cache_states(&parser1, &lexer1));

  parse_status_t status = PARSE_OK;
  EXPECT_EQ(tree_parse((const uint8_t *)"\xff\xfe", 2, nullptr, &status),
            nullptr);
  EXPECT_EQ(status, PARSE_NOT_UTF8);

  size_t parser2 = 0, lexer2 = 0;
  ASSERT_TRUE(tree_parser_cache_states(&parser2, &lexer2));
  EXPECT_EQ(parser2, parser1);
  EXPECT_EQ(lexer2, lexer1);

}

// Return the bytes of a generated tree. Such bytes are a valid test case for
// any grammar.
static std::string generated_input() {

  tree_t *gen = gen_init__(0);
  tree_to_buf(gen);
  std::string input((const char *)gen->data_buf, gen->data_len);
  tree_free(gen);
  return input;

}

// Parse "input" with no time limit and return the serialized tree, or an
// empty string if the parse gives no tree
static std::string parse_serialized(const std::string &input) {

  tree_t *t =
      tree_parse((const uint8_t *)input.data(), input.size(), nullptr, nullptr);
  if (!t) return std::string();
  tree_serialize(t);
  std::string bytes((const char *)t->ser_buf, t->ser_len);
  tree_free(t);
  return bytes;

}

// A clear empties both caches, and a parse after it gives the same tree
TEST(TreeParserCache, ClearEmptiesCachesAndKeepsTrees) {

  std::string input = generated_input();
  std::string before = parse_serialized(input);
  ASSERT_FALSE(before.empty());

  size_t parser = 0, lexer = 0;
  ASSERT_TRUE(tree_parser_cache_states(&parser, &lexer));
  EXPECT_GT(parser + lexer, 0u);

  ASSERT_TRUE(tree_parser_cache_clear());
  ASSERT_TRUE(tree_parser_cache_states(&parser, &lexer));
  EXPECT_EQ(parser, 0u);
  EXPECT_EQ(lexer, 0u);

  EXPECT_EQ(parse_serialized(input), before);
  ASSERT_TRUE(tree_parser_cache_states(&parser, &lexer));
  EXPECT_GT(parser + lexer, 0u);

}

// Two clears in a row work, and the states stay 0
TEST(TreeParserCache, ClearOfEmptyCacheKeepsZero) {

  size_t parser = 1, lexer = 1;
  EXPECT_TRUE(tree_parser_cache_clear());
  EXPECT_TRUE(tree_parser_cache_clear());
  ASSERT_TRUE(tree_parser_cache_states(&parser, &lexer));
  EXPECT_EQ(parser, 0u);
  EXPECT_EQ(lexer, 0u);

}

// A parse that the grammar rejects or repairs can leave a part of a DFA. A
// clear after it and the next parse still work, and give the same tree.
TEST(TreeParserCache, ParseAfterBadInputAndClear) {

  std::string input = generated_input();
  std::string before = parse_serialized(input);
  ASSERT_FALSE(before.empty());

  const char *bad[] = {"def a.b(1", "a=[1,2", "{\"a\":", "((((", "}{"};
  for (const char *b : bad)
    parse_serialized(b);

  ASSERT_TRUE(tree_parser_cache_clear());
  for (const char *b : bad)
    parse_serialized(b);
  ASSERT_TRUE(tree_parser_cache_clear());

  size_t parser = 1, lexer = 1;
  ASSERT_TRUE(tree_parser_cache_states(&parser, &lexer));
  EXPECT_EQ(parser + lexer, 0u);
  EXPECT_EQ(parse_serialized(input), before);

}

// A parse that the time limit stops can leave a part of a DFA. A clear after
// it and the next parse still work, and give the same tree.
TEST(TreeParserCache, ClearAfterTimeStop) {

  std::string input = generated_input();
  std::string before = parse_serialized(input);
  ASSERT_FALSE(before.empty());
  ASSERT_TRUE(tree_parser_cache_clear());

  // After the warm-up, the limit is 1 ns, so the parse stops at the first check
  parse_budget_t *budget = parse_budget_create();
  ASSERT_NE(budget, nullptr);
  parse_budget_set_min_ns(budget, 1);
  for (int i = 0; i < PARSE_BUDGET_WARMUP; ++i)
    parse_budget_record(budget, 1, 1000);
  parse_status_t status = PARSE_OK;
  tree_t        *t =
      tree_parse((const uint8_t *)input.data(), input.size(), budget, &status);
  parse_budget_free(budget);
  EXPECT_EQ(t, nullptr);
  EXPECT_EQ(status, PARSE_LIMIT);
  tree_free(t);

  ASSERT_TRUE(tree_parser_cache_clear());
  size_t parser = 1, lexer = 1;
  ASSERT_TRUE(tree_parser_cache_states(&parser, &lexer));
  EXPECT_EQ(parser + lexer, 0u);
  EXPECT_EQ(parse_serialized(input), before);

}

// A non-terminal node with one leaf for each given text
static node_t *text_node(std::initializer_list<const char *> texts) {

  node_t *node = node_create(1);
  node_init_subnodes(node, texts.size());
  size_t i = 0;
  for (const char *text : texts)
    node_set_subnode(node, i++, node_create_with_val(0, text, strlen(text)));
  return node;

}

TEST(TreeTextEqual, SameTextDifferentShape) {

  node_t *a = text_node({"ab"});
  node_t *b = text_node({"a", "b"});
  EXPECT_TRUE(node_text_equal(a, b));
  EXPECT_TRUE(node_text_equal(b, a));
  EXPECT_TRUE(node_text_equal(a, a));
  node_free(a);
  node_free(b);

}

TEST(TreeTextEqual, DifferentText) {

  node_t *ab = text_node({"ab"});
  node_t *ac = text_node({"a", "c"});
  node_t *abc = text_node({"a", "bc"});
  EXPECT_FALSE(node_text_equal(ab, ac));
  EXPECT_FALSE(node_text_equal(ab, abc));
  EXPECT_FALSE(node_text_equal(abc, ab));
  node_free(ab);
  node_free(ac);
  node_free(abc);

}

// Give each non-terminal node the unknown rule id, as the .g4 matcher does for
// token nodes
static void set_unknown_rule_ids(node_t *root) {

  std::vector<node_t *> stack{root};
  while (!stack.empty()) {

    node_t *node = stack.back();
    stack.pop_back();
    if (node->id == 0) continue;
    node->rule_id = RULE_ID_UNKNOWN;
    for (uint32_t i = 0; i < node->subnode_count; ++i)
      if (node->subnodes[i]) stack.push_back(node->subnodes[i]);

  }

}

TEST(TreeTextEqual, UnknownRuleIdToken) {

  tree_t *gen = gen_init__(0);
  ASSERT_NE(gen, nullptr);
  node_t *orig = ftree_to_node(&gen->ft, 0);
  ASSERT_NE(orig, nullptr);
  node_t *copy = node_clone(orig);
  ASSERT_NE(copy, nullptr);
  set_unknown_rule_ids(copy);
  EXPECT_FALSE(node_equal(orig, copy));
  EXPECT_TRUE(node_text_equal(orig, copy));
  node_free(copy);
  node_free(orig);
  tree_free(gen);

}

TEST(TreeTextEqual, NullSubnode) {

  node_t *a = node_create(1);
  node_init_subnodes(a, 2);
  node_set_subnode(a, 1, node_create_with_val(0, "x", 1));
  node_t *b = text_node({"x"});
  EXPECT_TRUE(node_text_equal(a, b));
  EXPECT_TRUE(node_text_equal(b, a));
  node_free(a);
  node_free(b);

}

// A chain of "depth" non-terminal nodes. Each node has the next node first and
// then a leaf "x", so that a walk keeps one leaf of each level on its stack.
// The bottom node has the leaf "end".
static node_t *deep_chain(size_t depth, const char *end) {

  node_t *bottom = text_node({end});
  for (size_t i = 0; i < depth; ++i) {

    node_t *node = node_create(1);
    node_init_subnodes(node, 2);
    node_set_subnode(node, 0, bottom);
    node_set_subnode(node, 1, node_create_with_val(0, "x", 1));
    bottom = node;

  }

  return bottom;

}

// A walk deeper than the frames on the C stack moves its frames to the heap
TEST(TreeTextEqual, DeepTree) {

  node_t *a = deep_chain(1000, "end");
  node_t *b = deep_chain(1000, "end");
  node_t *c = deep_chain(1000, "eNd");
  EXPECT_TRUE(node_text_equal(a, b));
  EXPECT_FALSE(node_text_equal(a, c));
  node_free(a);
  node_free(b);
  node_free(c);

}

// The base tree of the edit tests. Records in pre-order: 0 root, 1 "" (an
// empty first leaf), 2 "(", 3 outer, 4 "{", 5 inner, 6 "123", 7 "}", 8 ")",
// 9 "" (an empty last leaf). Its bytes are "({123})".
static tree_t *edit_base() {

  node_t *root = node_create(2);
  node_t *outer = node_create(1);
  node_t *inner = node_create(1);
  node_init_subnodes(inner, 1);
  node_set_subnode(inner, 0, node_create_with_val(0, "123", 3));
  node_init_subnodes(outer, 3);
  node_set_subnode(outer, 0, node_create_with_val(0, "{", 1));
  node_set_subnode(outer, 1, inner);
  node_set_subnode(outer, 2, node_create_with_val(0, "}", 1));
  node_init_subnodes(root, 5);
  node_set_subnode(root, 0, node_create_with_val(0, "", 0));
  node_set_subnode(root, 1, node_create_with_val(0, "(", 1));
  node_set_subnode(root, 2, outer);
  node_set_subnode(root, 3, node_create_with_val(0, ")", 1));
  node_set_subnode(root, 4, node_create_with_val(0, "", 0));
  tree_t *tree = tree_from_nodes(root);
  EXPECT_NE(tree, nullptr);
  if (tree) EXPECT_TRUE(tree_to_buf(tree));
  return tree;

}

// Set the scratch tree `slot` of `e` to the tree <1> -> "X" + <1> + "Y", where
// the inner <1> has no children and no bytes. Records: 0 the root, 1 "X", 2 the
// empty inner node, 3 "Y".
static void set_scratch_donor(tree_edit_t *e, uint8_t slot = 0) {

  ftree_t *d = &e->scratch[slot];
  ftree_clear(d);
  uint32_t root = ftree_open(d, FT_NONE, 1, 0);
  ftree_leaf(d, root, 0, 0, "X", 1);
  ftree_leaf(d, root, 1, 0, "", 0);
  ftree_leaf(d, root, 0, 0, "Y", 1);
  ftree_close(d, root);
  ASSERT_FALSE(d->oom);

}

// Make `e` an edit with one replacement
static void set_one(tree_edit_t *e, const tree_t *base, uint32_t node,
                    uint8_t donor, uint32_t root) {

  tree_edit_clear(e);
  ASSERT_TRUE(tree_edit_add(e, base, node, donor, root, 0));

}

// Set the list of `e` to one replacement with no checks, for the tests of bad
// edits
static void force_one(tree_edit_t *e, uint32_t node, uint8_t donor,
                      uint32_t root) {

  e->count = 1;
  e->repl[0] = {node, root, donor, 0};

}

// No change: the bytes and the tree of the base
TEST(TreeEdit, NoChangeGivesTheBase) {

  tree_t *base = edit_base();
  ASSERT_NE(base, nullptr);
  tree_edit_t e;
  tree_edit_init(&e);
  EXPECT_EQ(e.count, 0u);
  EXPECT_EQ(edit_bytes(base, &e), "({123})");
  tree_t *copy = tree_edit_apply(base, &e);
  ASSERT_NE(copy, nullptr);
  EXPECT_NE(copy, base);
  EXPECT_TRUE(tree_equal(copy, base));
  tree_free(copy);
  tree_edit_free(&e);
  tree_free(base);

}

// A scratch donor at the root (the output is the donor), at the empty first
// leaf (no prefix), at the empty last leaf (no suffix), and at an inner node
TEST(TreeEdit, ScratchDonorAtTheEdges) {

  tree_t *base = edit_base();
  ASSERT_NE(base, nullptr);
  tree_edit_t e;
  tree_edit_init(&e);
  ASSERT_NO_FATAL_FAILURE(set_scratch_donor(&e));

  const struct {

    uint32_t    node, root;
    const char *bytes;

  } cases[] = {

      {0, 0, "XY"},       {1, 0, "XY({123})"}, {9, 0, "({123})XY"},
      {2, 0, "XY{123})"}, {8, 0, "({123}XY"},  {3, 0, "(XY)"},
      {5, 0, "({XY})"},   {6, 0, "({XY})"},    {3, 1, "(X)"},
      {9, 2, "({123})"},  {0, 3, "Y"},         {1, 2, "({123})"},

  };

  for (const auto &c : cases) {

    set_one(&e, base, c.node, TREE_DONOR_SCRATCH, c.root);
    EXPECT_EQ(edit_bytes(base, &e), c.bytes) << c.node << " " << c.root;
    EXPECT_EQ(applied_bytes(base, &e), c.bytes) << c.node << " " << c.root;

  }

  tree_edit_free(&e);
  tree_free(base);

}

// Every pair of a replaced node and a donor root, with a scratch donor and
// with the base tree as the donor, gives the bytes of the applied tree
TEST(TreeEdit, EachNodeAndDonorGivesTheBytesOfTheAppliedTree) {

  tree_t *base = edit_base();
  ASSERT_NE(base, nullptr);
  tree_edit_t e;
  tree_edit_init(&e);
  ASSERT_NO_FATAL_FAILURE(set_scratch_donor(&e));

  for (uint32_t i = 0; i < base->ft.n; ++i) {

    for (uint32_t j = 0; j < e.scratch[0].n; ++j) {

      set_one(&e, base, i, TREE_DONOR_SCRATCH, j);
      EXPECT_EQ(edit_bytes(base, &e), applied_bytes(base, &e)) << i << " " << j;

    }

    for (uint32_t j = 0; j < base->ft.n; ++j) {

      set_one(&e, base, i, TREE_DONOR_BASE, j);
      EXPECT_EQ(edit_bytes(base, &e), applied_bytes(base, &e)) << i << " " << j;

    }

  }

  // The base tree as the donor: the tail of a recursion takes the place of its
  // parent, at the root and below it
  set_one(&e, base, 3, TREE_DONOR_BASE, 5);
  EXPECT_EQ(edit_bytes(base, &e), "(123)");
  set_one(&e, base, 0, TREE_DONOR_BASE, 3);
  EXPECT_EQ(edit_bytes(base, &e), "{123}");

  tree_edit_free(&e);
  tree_free(base);

}

// A store chunk as the donor gives the bytes and the tree of the same donor
// as a scratch tree, for every replaced node and every donor subtree
TEST(TreeEdit, ChunkDonorGivesTheBytesOfTheScratchDonor) {

  tree_t *base = edit_base();
  ASSERT_NE(base, nullptr);
  tree_edit_t e;
  tree_edit_init(&e);
  ASSERT_NO_FATAL_FAILURE(set_scratch_donor(&e));

  chunk_store_init();
  tree_t *donor = tree_create();
  ASSERT_TRUE(ftree_clone(&donor->ft, &e.scratch[0]));
  chunk_store_add_tree(donor);

  for (uint32_t i = 0; i < base->ft.n; ++i) {

    for (uint32_t j = 0; j < donor->ft.n; ++j) {

      uint32_t id = chunk_store_find(&donor->ft, j);
      ASSERT_NE(id, CHUNK_NONE);
      set_one(&e, base, i, TREE_DONOR_SCRATCH, j);
      std::string want = edit_bytes(base, &e);
      tree_t     *want_tree = tree_edit_apply(base, &e);
      ASSERT_NE(want_tree, nullptr);

      set_one(&e, base, i, TREE_DONOR_CHUNK, id);
      EXPECT_EQ(edit_bytes(base, &e), want) << i << " " << j;
      tree_t *got_tree = tree_edit_apply(base, &e);
      ASSERT_NE(got_tree, nullptr);
      EXPECT_TRUE(tree_equal(got_tree, want_tree)) << i << " " << j;
      tree_free(got_tree);
      tree_free(want_tree);

    }

  }

  // A chunk id that the store does not have
  uint8_t *buf = nullptr;
  size_t   size = 0, len = 1;
  force_one(&e, 3, TREE_DONOR_CHUNK, (uint32_t)chunk_store_count());
  EXPECT_FALSE(tree_edit_bytes(base, &e, &buf, &size, &len));
  EXPECT_EQ(len, 0u);
  EXPECT_EQ(tree_edit_apply(base, &e), nullptr);
  free(buf);

  chunk_store_clear();
  tree_free(donor);
  tree_edit_free(&e);
  tree_free(base);

}

// Two replacements: the leaf "(" gets the scratch "XY", and the leaf ")" gets
// the base subtree of "123"
TEST(TreeEdit, TwoReplacementsGiveBothChanges) {

  tree_t *base = edit_base();
  ASSERT_NE(base, nullptr);
  tree_edit_t e;
  tree_edit_init(&e);
  ASSERT_NO_FATAL_FAILURE(set_scratch_donor(&e));
  // The second add comes first in the list order
  ASSERT_TRUE(tree_edit_add(&e, base, 8, TREE_DONOR_BASE, 5, 0));
  ASSERT_TRUE(tree_edit_add(&e, base, 2, TREE_DONOR_SCRATCH, 0, 0));
  ASSERT_EQ(e.count, 2u);
  EXPECT_EQ(e.repl[0].node, 2u);
  EXPECT_EQ(e.repl[1].node, 8u);
  EXPECT_EQ(edit_bytes(base, &e), "XY{123}123");
  EXPECT_EQ(applied_bytes(base, &e), "XY{123}123");
  tree_edit_free(&e);
  tree_free(base);

}

// Two neighbor leaves: no base bytes between the two donors
TEST(TreeEdit, AdjacentReplacements) {

  tree_t *base = edit_base();
  ASSERT_NE(base, nullptr);
  tree_edit_t e;
  tree_edit_init(&e);
  ASSERT_NO_FATAL_FAILURE(set_scratch_donor(&e, 0));
  ASSERT_NO_FATAL_FAILURE(set_scratch_donor(&e, 1));
  ASSERT_TRUE(
      tree_edit_add(&e, base, 2, TREE_DONOR_SCRATCH, 1, 0));  // "(" -> "X"
  ASSERT_TRUE(
      tree_edit_add(&e, base, 3, TREE_DONOR_SCRATCH, 3, 1));  // outer -> "Y"
  EXPECT_EQ(edit_bytes(base, &e), "XY)");
  EXPECT_EQ(applied_bytes(base, &e), "XY)");
  tree_edit_free(&e);
  tree_free(base);

}

// A base donor reads the original base, also if its root is in another
// replaced subtree
TEST(TreeEdit, BaseDonorReadsTheOriginalBase) {

  tree_t *base = edit_base();
  ASSERT_NE(base, nullptr);
  tree_edit_t e;
  tree_edit_init(&e);
  ASSERT_NO_FATAL_FAILURE(set_scratch_donor(&e));
  ASSERT_TRUE(
      tree_edit_add(&e, base, 5, TREE_DONOR_SCRATCH, 1, 0));  // inner -> "X"
  ASSERT_TRUE(
      tree_edit_add(&e, base, 9, TREE_DONOR_BASE, 5, 0));  // "" -> inner
  ASSERT_TRUE(
      tree_edit_add(&e, base, 1, TREE_DONOR_BASE, 6, 0));  // "" -> "123"
  EXPECT_EQ(edit_bytes(base, &e), "123({X})123");
  EXPECT_EQ(applied_bytes(base, &e), "123({X})123");
  tree_edit_free(&e);
  tree_free(base);

}

TEST(TreeEdit, OverlapIsRefused) {

  tree_t *base = edit_base();
  ASSERT_NE(base, nullptr);
  tree_edit_t e;
  tree_edit_init(&e);

  const struct {

    uint32_t first, second;

  } cases[] = {{0, 2}, {2, 0}, {3, 6}, {6, 3}, {5, 5}, {3, 4}};

  for (const auto &c : cases) {

    tree_edit_clear(&e);
    ASSERT_TRUE(tree_edit_add(&e, base, c.first, TREE_DONOR_BASE, 6, 0));
    EXPECT_FALSE(tree_edit_add(&e, base, c.second, TREE_DONOR_BASE, 6, 0))
        << c.first << " " << c.second;
    EXPECT_EQ(e.count, 1u);
    EXPECT_EQ(e.repl[0].node, c.first);

  }

  // A node that the base does not have
  tree_edit_clear(&e);
  EXPECT_FALSE(tree_edit_add(&e, base, base->ft.n, TREE_DONOR_BASE, 6, 0));
  EXPECT_EQ(e.count, 0u);
  tree_edit_free(&e);
  tree_free(base);

}

TEST(TreeEdit, FullListIsRefused) {

  // A root with ten leaves "0" to "9"
  tree_t  *base = tree_create();
  uint32_t root = ftree_open(&base->ft, FT_NONE, 1, 0);
  for (char c = '0'; c <= '9'; ++c)
    ftree_leaf(&base->ft, root, 0, 0, &c, 1);
  ftree_close(&base->ft, root);
  ASSERT_TRUE(tree_to_buf(base));

  tree_edit_t e;
  tree_edit_init(&e);
  for (uint32_t k = 0; k < TREE_EDIT_MAX; ++k)
    ASSERT_TRUE(tree_edit_add(&e, base, 1 + k, TREE_DONOR_BASE, 10, 0));
  EXPECT_FALSE(tree_edit_add(&e, base, 9, TREE_DONOR_BASE, 10, 0));
  EXPECT_EQ(e.count, (uint32_t)TREE_EDIT_MAX);
  EXPECT_EQ(edit_bytes(base, &e), "9999999989");
  EXPECT_EQ(applied_bytes(base, &e), "9999999989");
  tree_edit_free(&e);
  tree_free(base);

}

// A scratch donor, a base donor, and a chunk donor in one edit
TEST(TreeEdit, MixedDonors) {

  tree_t *base = edit_base();
  ASSERT_NE(base, nullptr);
  tree_edit_t e;
  tree_edit_init(&e);
  ASSERT_NO_FATAL_FAILURE(set_scratch_donor(&e));

  chunk_store_init();
  tree_t *donor = tree_create();
  ASSERT_TRUE(ftree_clone(&donor->ft, &e.scratch[0]));
  chunk_store_add_tree(donor);
  uint32_t y = chunk_store_find(&donor->ft, 3);  // the leaf "Y"
  ASSERT_NE(y, CHUNK_NONE);

  ASSERT_TRUE(tree_edit_add(&e, base, 1, TREE_DONOR_SCRATCH, 0, 0));  // "XY"
  ASSERT_TRUE(tree_edit_add(&e, base, 5, TREE_DONOR_CHUNK, y, 0));    // "Y"
  ASSERT_TRUE(tree_edit_add(&e, base, 9, TREE_DONOR_BASE, 4, 0));     // "{"
  EXPECT_EQ(edit_bytes(base, &e), "XY({Y}){");
  EXPECT_EQ(applied_bytes(base, &e), "XY({Y}){");

  chunk_store_clear();
  tree_free(donor);
  tree_edit_free(&e);
  tree_free(base);

}

// A list that tree_edit_add cannot build (unsorted, or with an overlap)
// gives no bytes and no tree
TEST(TreeEdit, HandBuiltBadListIsRefused) {

  tree_t *base = edit_base();
  ASSERT_NE(base, nullptr);
  tree_edit_t e;
  tree_edit_init(&e);
  ASSERT_NO_FATAL_FAILURE(set_scratch_donor(&e));

  uint8_t       *buf = nullptr;
  size_t         size = 0, len = 1;
  const uint32_t lists[][2] = {{9, 3}, {3, 5}, {5, 5}};
  for (const auto &l : lists) {

    e.count = 2;
    e.repl[0] = {l[0], 1, TREE_DONOR_SCRATCH, 0};
    e.repl[1] = {l[1], 1, TREE_DONOR_SCRATCH, 0};
    EXPECT_FALSE(tree_edit_bytes(base, &e, &buf, &size, &len))
        << l[0] << " " << l[1];
    EXPECT_EQ(tree_edit_apply(base, &e), nullptr) << l[0] << " " << l[1];

  }

  // A count above TREE_EDIT_MAX
  e.count = TREE_EDIT_MAX + 1;
  EXPECT_FALSE(tree_edit_add(&e, base, 9, TREE_DONOR_BASE, 6, 0));
  EXPECT_EQ(tree_edit_apply(base, &e), nullptr);

  free(buf);
  tree_edit_free(&e);
  tree_free(base);

}

// Every list of one to three replacements on the base, with a scratch, a base,
// or a chunk donor, gives the tree of the replacements applied one by one
// (from the last to the first, each donor from the original base) and the
// bytes of that tree
TEST(TreeEdit, EachListGivesTheTreeOfOneByOneReplacements) {

  tree_t *base = edit_base();
  ASSERT_NE(base, nullptr);
  tree_edit_t e;
  tree_edit_init(&e);
  ASSERT_NO_FATAL_FAILURE(set_scratch_donor(&e));

  chunk_store_init();
  tree_t *donor = tree_create();
  ASSERT_TRUE(ftree_clone(&donor->ft, &e.scratch[0]));
  chunk_store_add_tree(donor);

  // The donors: the leaf "X" of the scratch tree, the base node "123", and the
  // chunk of "Y"
  const uint8_t  kinds[3] = {TREE_DONOR_SCRATCH, TREE_DONOR_BASE,
                             TREE_DONOR_CHUNK};
  const uint32_t roots[3] = {1, 6, chunk_store_find(&donor->ft, 3)};
  ASSERT_NE(roots[2], CHUNK_NONE);
  const ftree_t *donor_of[3] = {&e.scratch[0], &base->ft, &donor->ft};
  const uint32_t donor_root[3] = {1, 6, 3};

  const uint32_t n = base->ft.n;
  size_t         lists = 0;
  for (uint32_t a = 1; a < n; ++a)
    for (uint32_t b = a; b < n; ++b)
      for (uint32_t c = b; c < n; ++c)
        for (int da = 0; da < 3; ++da)
          for (int db = 0; db < 3; ++db)
            for (int dc = 0; dc < 3; ++dc) {

              // The replaced nodes: a, then b and c if they are larger and
              // apart from the earlier ones
              uint32_t nodes[3] = {a, b, c};
              int      kind[3] = {da, db, dc};
              uint32_t picked[3];
              int      dk[3], count = 0;
              for (int k = 0; k < 3; ++k) {

                if (k && nodes[k] == nodes[k - 1]) continue;
                if (count &&
                    nodes[k] < picked[count - 1] +
                                   base->ft.nodes[picked[count - 1]].size)
                  continue;
                picked[count] = nodes[k];
                dk[count++] = kind[k];

              }

              if (count < 3 && (db || dc)) continue;  // each list once
              tree_edit_clear(&e);
              // Add in reverse order: the list sorts itself
              for (int k = count; k-- > 0;)
                ASSERT_TRUE(tree_edit_add(&e, base, picked[k], kinds[dk[k]],
                                          roots[dk[k]], 0));

              // The reference: one tree_replace at a time, from the last
              tree_t *want = tree_clone(base);
              for (int k = count; k-- > 0;) {

                tree_t *next = tree_replace(want, picked[k], donor_of[dk[k]],
                                            donor_root[dk[k]]);
                tree_free(want);
                want = next;
                ASSERT_NE(want, nullptr);

              }

              tree_t *got = tree_edit_apply(base, &e);
              ASSERT_NE(got, nullptr);
              EXPECT_TRUE(ftree_check(&got->ft));
              EXPECT_TRUE(tree_equal(got, want));
              ASSERT_TRUE(tree_to_buf(want));
              EXPECT_EQ(
                  edit_bytes(base, &e),
                  std::string((const char *)want->data_buf, want->data_len));
              tree_free(got);
              tree_free(want);
              ++lists;

            }

  EXPECT_GT(lists, 1000u);
  chunk_store_clear();
  tree_free(donor);
  tree_edit_free(&e);
  tree_free(base);

}

// An edit that is not in range, or a base whose bytes are gone, gives no
// bytes and does not read past the buffer
TEST(TreeEdit, BadEditGivesNoBytes) {

  tree_t *base = edit_base();
  ASSERT_NE(base, nullptr);
  tree_edit_t e;
  tree_edit_init(&e);
  ASSERT_NO_FATAL_FAILURE(set_scratch_donor(&e));

  uint8_t *buf = nullptr;
  size_t   size = 0, len = 1;
  force_one(&e, base->ft.n, TREE_DONOR_SCRATCH, 0);
  EXPECT_FALSE(tree_edit_bytes(base, &e, &buf, &size, &len));
  EXPECT_EQ(len, 0u);
  force_one(&e, 3, TREE_DONOR_SCRATCH, e.scratch[0].n);
  EXPECT_FALSE(tree_edit_bytes(base, &e, &buf, &size, &len));
  force_one(&e, 3, TREE_DONOR_BASE, base->ft.n);
  EXPECT_FALSE(tree_edit_bytes(base, &e, &buf, &size, &len));
  force_one(&e, 3, 7, 0);  // no such donor kind
  EXPECT_FALSE(tree_edit_bytes(base, &e, &buf, &size, &len));
  EXPECT_EQ(tree_edit_apply(base, &e), nullptr);

  // A donor range that is not in range: a subtree past the end of the records,
  // and a value past the end of the value bytes
  force_one(&e, 3, TREE_DONOR_SCRATCH, 0);
  ftree_t *d = &e.scratch[0];
  uint32_t size0 = d->nodes[0].size;
  d->nodes[0].size = d->n + 1;
  len = 1;
  EXPECT_FALSE(tree_edit_bytes(base, &e, &buf, &size, &len));
  EXPECT_EQ(len, 0u);
  d->nodes[0].size = size0;
  uint32_t leaf = 0;
  while (d->nodes[leaf].size != 1)
    ++leaf;
  uint32_t val_len = d->nodes[leaf].val_len;
  d->nodes[leaf].val_len = d->vals_len + 1;
  len = 1;
  EXPECT_FALSE(tree_edit_bytes(base, &e, &buf, &size, &len));
  EXPECT_EQ(len, 0u);
  d->nodes[leaf].val_len = val_len;
  EXPECT_TRUE(tree_edit_bytes(base, &e, &buf, &size, &len));

  // The byte offsets are past the end of the bytes
  force_one(&e, 3, TREE_DONOR_SCRATCH, 0);
  base->data_len = 2;
  len = 1;
  EXPECT_FALSE(tree_edit_bytes(base, &e, &buf, &size, &len));
  EXPECT_EQ(len, 0u);

  free(buf);
  tree_edit_free(&e);
  tree_free(base);

}

int main(int argc, char **argv) {

  ::testing::InitGoogleTest(&argc, argv);
  return RUN_ALL_TESTS();

}
