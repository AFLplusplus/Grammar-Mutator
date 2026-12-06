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
#include "chunk_store.h"
#include "../src/chunk_store_internal.h"
#include "utils.h"

#include <string>
#include <vector>

#include "gtest/gtest.h"

using namespace std;

class ChunkStoreTest : public ::testing::Test {

 protected:
  ChunkStoreTest() = default;

  void SetUp() override {

    chunk_store_init();

  }

  void TearDown() override {

    chunk_store_clear();

  }

};

static size_t num_seen_chunks() {

  int         num_seen = 0;
  const char *key;
  map_iter_t  iter = map_iter(&seen_chunks);
  while ((key = map_next(&seen_chunks, &iter))) {

    ++num_seen;

  }

  return num_seen;

}

TEST_F(ChunkStoreTest, SeenChunk) {

  auto node1 = node_create_with_val(1, "test", 4);
  auto node2 = node_clone(node1);

  // check the comparator
  char node1_hash[16 + 1];
  hash_node(node1, node1_hash);
  EXPECT_EQ(map_set(&seen_chunks, node1_hash, node1), 0);
  char node2_hash[16 + 1];
  hash_node(node1, node2_hash);
  EXPECT_NE(map_get(&seen_chunks, node2_hash), nullptr);
  EXPECT_EQ(*map_get(&seen_chunks, node2_hash), node1);

  EXPECT_EQ(num_seen_chunks(), 1);

  node_free(node1);
  node_free(node2);

}

TEST_F(ChunkStoreTest, AddNode) {

  auto node1 = node_create(1);
  auto node2 = node_create_with_val(0, "\r", 1);
  node_init_subnodes(node1, 1);
  node_set_subnode(node1, 0, node2);

  // chunk store should de-duplicate the clones:
  chunk_store_take_node(node_clone(node1));
  chunk_store_take_node(node_clone(node1));
  chunk_store_take_node(node_clone(node1));
  chunk_store_take_node(node_clone(node2));
  EXPECT_EQ(num_seen_chunks(), 2);

  chunk_list_t **p_node_list = map_get(&chunk_store, node_type_str(node1->id));
  ASSERT_NE(p_node_list, nullptr);
  chunk_list_t *node_list = *p_node_list;

  // We expect only 1 node added to the node1->id matching list:
  EXPECT_EQ(node_list->size, 1);

  node_free(node1);

}

TEST_F(ChunkStoreTest, AddTree) {

  // "{" + "123" + "}"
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

  chunk_store_add_tree(tree);
  EXPECT_EQ(num_seen_chunks(), 4);
  chunk_list_t **p_node_list = map_get(&chunk_store, node_type_str(1));
  ASSERT_NE(p_node_list, nullptr);
  chunk_list_t *node_list = *p_node_list;
  EXPECT_EQ(node_list->size, 2);

  // The chunks in pre-order: the root, then the leaf of type 1
  node_t *first = node_list->nodes[0];
  node_t *second = node_list->nodes[1];
  ASSERT_NE(first, nullptr);
  ASSERT_NE(second, nullptr);
  EXPECT_EQ(first->subnode_count, 3u);
  EXPECT_EQ(second->subnode_count, 0u);
  EXPECT_EQ(second->val_len, 3u);

  // A known tree adds nothing
  chunk_store_hashed_nodes = 0;
  chunk_store_add_tree(tree);
  EXPECT_EQ(num_seen_chunks(), 4);
  EXPECT_EQ(node_list->size, 2);
  EXPECT_EQ(chunk_store_hashed_nodes, 4u);

  // A tree with one new node adds only that node
  tree_t *other = tree_clone(tree);
  ASSERT_NE(other, nullptr);
  other->ft.nodes[0].rule = 5;
  chunk_store_add_tree(other);
  EXPECT_EQ(num_seen_chunks(), 5);
  EXPECT_EQ(node_list->size, 3);
  tree_free(other);

  tree_free(tree);

}

TEST_F(ChunkStoreTest, GetAlternativeNode) {

  // input: nullptr, output: nullptr
  EXPECT_EQ(chunk_store_get_alternative_node(nullptr), nullptr);

  // input: a node that is not in the chunk store, output: nullptr
  auto node = node_create(1);
  EXPECT_EQ(chunk_store_get_alternative_node(node), nullptr);

  chunk_store_take_node(node_clone(node));
  // input: a node that has been saved in the chunk store, output: the same node
  auto _node = chunk_store_get_alternative_node(node);
  EXPECT_TRUE(node_equal(_node, node));

  // A peek gives the stored chunk of the type, not a copy
  node_t *peek = chunk_store_peek_alternative_node(1);
  ASSERT_NE(peek, nullptr);
  EXPECT_NE(peek, _node);
  EXPECT_TRUE(node_equal(peek, node));
  EXPECT_EQ(chunk_store_peek_alternative_node(2), nullptr);

  node_free(node);
  node_free(_node);

}

TEST_F(ChunkStoreTest, PickFollowsTheTakeOrder) {

  // A pick draws an index below the chunk count of the type. The index counts
  // the chunks in the order that the store took them. So one seed always gives
  // the same chunks.
  const uint32_t   count = 1000;
  vector<node_t *> taken;
  for (uint32_t i = 0; i < count; ++i) {

    string  val = to_string(i);
    node_t *node = node_create_with_val(1, val.c_str(), val.size());
    taken.push_back(node);
    chunk_store_take_node(node);

  }

  chunk_list_t **chunks = map_get(&chunk_store, node_type_str(1));
  ASSERT_NE(chunks, nullptr);
  ASSERT_EQ((*chunks)->size, count);

  random_set_seed(7);
  vector<uint32_t> draws;
  for (int i = 0; i < 200; ++i)
    draws.push_back(random_below(count));

  random_set_seed(7);
  for (uint32_t draw : draws)
    EXPECT_EQ(chunk_store_peek_alternative_node(1), taken[draw]);

}

TEST_F(ChunkStoreTest, DeepChainIsLinear) {

  // A chain of nodes with one leaf at the bottom. Every subtree is different
  const size_t depth = 200000;
  node_t      *cur = node_create_with_val(0, "x", 1);
  for (size_t i = 0; i < depth; ++i) {

    node_t *parent = node_create(1);
    node_init_subnodes(parent, 1);
    node_set_subnode(parent, 0, cur);
    cur = parent;

  }

  tree_t *tree = tree_from_nodes(cur);
  ASSERT_NE(tree, nullptr);

  const size_t node_count = depth + 1;
  chunk_store_hashed_nodes = 0;
  chunk_store_add_tree(tree);
  EXPECT_LE(chunk_store_hashed_nodes, 2 * node_count);
  EXPECT_EQ(num_seen_chunks(), node_count);

  tree_free(tree);

}

int main(int argc, char **argv) {

  ::testing::InitGoogleTest(&argc, argv);
  return RUN_ALL_TESTS();

}
