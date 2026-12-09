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
#include "tree_mutation.h"
#include "utils.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "gtest/gtest.h"

using namespace std;

class ChunkStoreTest : public ::testing::Test {

 protected:
  void SetUp() override {

    chunk_store_init();
    chunk_store_set_max_bytes(0);

  }

  void TearDown() override {

    chunk_store_clear();

  }

};

// A builder of small test trees. Types: 0 is a terminal leaf; 1 to 5 are
// non-terminal types.
struct TreeBuilder {

  tree_t *tree = tree_create();

  uint32_t open(uint32_t parent, uint32_t type) {

    return ftree_open(&tree->ft, parent, type, 0);

  }

  uint32_t leaf(uint32_t parent, const char *val) {

    return ftree_leaf(&tree->ft, parent, 0, 0, val, (uint32_t)strlen(val));

  }

  void close(uint32_t i) {

    ftree_close(&tree->ft, i);

  }

};

// A(B(x), C(y)) with the types A=1, B=2, C=3, or with C replaced by D=4(z)
static tree_t *make_abc(bool with_d = false) {

  TreeBuilder b;
  uint32_t    a = b.open(FT_NONE, 1);
  uint32_t    bb = b.open(a, 2);
  b.leaf(bb, "x");
  b.close(bb);
  uint32_t c = b.open(a, with_d ? 4 : 3);
  b.leaf(c, with_d ? "z" : "y");
  b.close(c);
  b.close(a);
  EXPECT_FALSE(b.tree->ft.oom);
  return b.tree;

}

// The text of the subtree `i` of `tree`
static string subtree_text(tree_t *tree, uint32_t i) {

  EXPECT_TRUE(tree_to_buf(tree));
  const ftree_t *t = &tree->ft;
  uint32_t       next = i + t->nodes[i].size;
  size_t         from = t->nodes[i].byte_off;
  size_t         to = next < t->n ? t->nodes[next].byte_off : tree->data_len;
  return string((const char *)tree->data_buf + from, to - from);

}

// A tree of one leaf (type 0) with the value `val`
static tree_t *make_one_leaf(const char *val) {

  TreeBuilder b;
  b.leaf(FT_NONE, val);
  return b.tree;

}

TEST_F(ChunkStoreTest, DedupKeepsOneCopy) {

  // A(B(x), B(x)): the second B(x) is the first one
  TreeBuilder b;
  uint32_t    a = b.open(FT_NONE, 1);
  for (int k = 0; k < 2; ++k) {

    uint32_t bb = b.open(a, 2);
    b.leaf(bb, "x");
    b.close(bb);

  }

  b.close(a);
  chunk_store_add_tree(b.tree);
  EXPECT_EQ(chunk_store_count(), 3u);  // A, B(x), x
  EXPECT_EQ(chunk_store_find(&b.tree->ft, 1), chunk_store_find(&b.tree->ft, 3));

  chunk_store_add_tree(b.tree);
  EXPECT_EQ(chunk_store_count(), 3u);
  tree_free(b.tree);

}

TEST_F(ChunkStoreTest, PickArraysFollowPreOrder) {

  tree_t *t1 = make_abc(false);
  tree_t *t2 = make_abc(true);
  chunk_store_add_tree(t1);
  chunk_store_add_tree(t2);

  // Type 1 has the two roots, in the add order
  uint32_t first = chunk_store_find(&t1->ft, 0);
  uint32_t second = chunk_store_find(&t2->ft, 0);
  ASSERT_NE(first, CHUNK_NONE);
  ASSERT_NE(second, CHUNK_NONE);
  ASSERT_NE(first, second);
  for (uint32_t seed = 0; seed < 20; ++seed) {

    random_set_seed(seed);
    uint32_t draw = random_below(2);
    random_set_seed(seed);
    EXPECT_EQ(chunk_store_pick(1), draw == 0 ? first : second);

  }

  // B(x) is in both trees but is stored once; C and D once each
  random_set_seed(1);
  EXPECT_EQ(chunk_store_pick(2), chunk_store_find(&t1->ft, 1));
  EXPECT_EQ(chunk_store_pick(3), chunk_store_find(&t1->ft, 3));
  EXPECT_EQ(chunk_store_pick(4), chunk_store_find(&t2->ft, 3));
  EXPECT_EQ(chunk_store_count(), 8u);  // A1, B, x, C, y, A2, D, z

  tree_free(t1);
  tree_free(t2);

}

TEST_F(ChunkStoreTest, NoTerminalPicks) {

  tree_t *t = make_abc();
  chunk_store_add_tree(t);
  EXPECT_EQ(chunk_store_pick(0), CHUNK_NONE);

  // A pick of a type with no chunks draws no random number
  random_set_seed(7);
  EXPECT_EQ(chunk_store_pick(5), CHUNK_NONE);
  uint32_t after = random_below(1000);
  random_set_seed(7);
  EXPECT_EQ(after, random_below(1000));
  tree_free(t);

}

TEST_F(ChunkStoreTest, ChunkRecordsAndText) {

  tree_set_max_len(30);
  random_set_seed(42);
  tree_t *tree = gen_init__(30);
  ASSERT_NE(tree, nullptr);
  chunk_store_add_tree(tree);

  ftree_t out;
  ftree_init(&out);
  for (uint32_t i = 0; i < tree->ft.n; ++i) {

    uint32_t id = chunk_store_find(&tree->ft, i);
    ASSERT_NE(id, CHUNK_NONE) << "node " << i;
    EXPECT_EQ(chunk_store_type(id), tree->ft.nodes[i].type);

    ftree_clear(&out);
    ASSERT_TRUE(chunk_store_to_ftree(id, &out));
    EXPECT_TRUE(ftree_check(&out));
    EXPECT_TRUE(ftree_equal(&out, 0, &tree->ft, i)) << "node " << i;

    string text = subtree_text(tree, i);
    ASSERT_EQ(chunk_store_text_len(id), text.size());
    string written(text.size(), '\0');
    chunk_store_write_text(id, (uint8_t *)written.data());
    EXPECT_EQ(written, text);
    EXPECT_TRUE(chunk_store_text_equal(id, &tree->ft, i));

  }

  // Another text gives false
  tree_t  *other = make_abc();
  uint32_t root = chunk_store_find(&tree->ft, 0);
  EXPECT_FALSE(chunk_store_text_equal(root, &other->ft, 0));

  ftree_free(&out);
  tree_free(other);
  tree_free(tree);

}

TEST_F(ChunkStoreTest, EmptyTextChunk) {

  // E(empty, empty) and its empty leaf
  TreeBuilder b;
  uint32_t    e = b.open(FT_NONE, 2);
  b.leaf(e, "");
  b.leaf(e, "");
  b.close(e);
  chunk_store_add_tree(b.tree);
  uint32_t id = chunk_store_find(&b.tree->ft, 0);
  ASSERT_NE(id, CHUNK_NONE);
  EXPECT_EQ(chunk_store_text_len(id), 0u);
  uint8_t guard = 0xAB;
  chunk_store_write_text(id, &guard);
  EXPECT_EQ(guard, 0xAB);
  EXPECT_TRUE(chunk_store_text_equal(id, &b.tree->ft, 0));
  EXPECT_TRUE(chunk_store_text_equal(id, &b.tree->ft, 1));

  ftree_t out;
  ftree_init(&out);
  ASSERT_TRUE(chunk_store_to_ftree(id, &out));
  EXPECT_TRUE(ftree_equal(&out, 0, &b.tree->ft, 0));
  ftree_free(&out);
  tree_free(b.tree);

}

// chunk_store_append adds the records of a chunk under a parent in another
// tree. The size of the parent changes only when the caller closes it.
TEST_F(ChunkStoreTest, AppendUnderAParent) {

  tree_t *src = make_abc();
  chunk_store_add_tree(src);
  uint32_t abc = chunk_store_find(&src->ft, 0);  // A(B(x), C(y))
  uint32_t y = chunk_store_find(&src->ft, 4);    // the leaf "y"
  ASSERT_NE(abc, CHUNK_NONE);
  ASSERT_NE(y, CHUNK_NONE);

  // Records: 0 E, 1 "<", 2 A, 3 B, 4 x, 5 C, 6 y, 7 y, 8 ">"
  TreeBuilder b;
  uint32_t    root = b.open(FT_NONE, 5);
  b.leaf(root, "<");
  EXPECT_EQ(chunk_store_append(abc, &b.tree->ft, root), 2u);
  EXPECT_EQ(b.tree->ft.nodes[root].size, 1u);
  EXPECT_EQ(chunk_store_append(y, &b.tree->ft, root), 7u);
  b.leaf(root, ">");
  b.close(root);
  ASSERT_FALSE(b.tree->ft.oom);
  EXPECT_TRUE(ftree_check(&b.tree->ft));
  EXPECT_EQ(b.tree->ft.nodes[2].parent, root);
  EXPECT_EQ(b.tree->ft.nodes[7].parent, root);
  EXPECT_TRUE(ftree_equal(&b.tree->ft, 2, &src->ft, 0));
  EXPECT_TRUE(ftree_equal(&b.tree->ft, 7, &src->ft, 4));
  EXPECT_EQ(subtree_text(b.tree, 0), "<xyy>");

  // An id that is not a chunk adds nothing and does not set `oom`
  uint32_t n = b.tree->ft.n;
  EXPECT_EQ(chunk_store_append(CHUNK_NONE, &b.tree->ft, root), FT_NONE);
  EXPECT_EQ(b.tree->ft.n, n);
  EXPECT_FALSE(b.tree->ft.oom);

  // A parent that is not valid sets `oom`. Then no call adds records.
  EXPECT_EQ(chunk_store_append(abc, &b.tree->ft, n), FT_NONE);
  EXPECT_TRUE(b.tree->ft.oom);
  EXPECT_EQ(chunk_store_append(y, &b.tree->ft, root), FT_NONE);
  EXPECT_EQ(b.tree->ft.n, n);

  tree_free(b.tree);
  tree_free(src);

}

TEST_F(ChunkStoreTest, KnownRootAddsNothing) {

  tree_t *t = make_abc();
  chunk_store_add_tree(t);
  size_t count = chunk_store_count();
  size_t bytes = chunk_store_bytes();
  chunk_store_hashed_nodes = 0;
  chunk_store_add_tree(t);
  EXPECT_EQ(chunk_store_hashed_nodes, (size_t)t->ft.n);
  EXPECT_EQ(chunk_store_count(), count);
  EXPECT_EQ(chunk_store_bytes(), bytes);
  tree_free(t);

}

TEST_F(ChunkStoreTest, BoundRefusesWholeTree) {

  tree_t *t1 = make_abc(false);
  tree_t *t2 = make_abc(true);
  chunk_store_add_tree(t1);
  size_t count = chunk_store_count();
  chunk_store_set_max_bytes(chunk_store_bytes() + 1);
  chunk_store_add_tree(t2);
  EXPECT_EQ(chunk_store_count(), count);
  EXPECT_EQ(chunk_store_full_adds(), 1u);
  EXPECT_EQ(chunk_store_pick(4), CHUNK_NONE);

  chunk_store_set_max_bytes(0);
  chunk_store_add_tree(t2);
  EXPECT_GT(chunk_store_count(), count);
  EXPECT_EQ(chunk_store_full_adds(), 1u);
  tree_free(t1);
  tree_free(t2);

}

TEST_F(ChunkStoreTest, ClearThenInit) {

  tree_t *t1 = make_abc(false);
  tree_t *t2 = make_abc(true);
  chunk_store_add_tree(t1);
  chunk_store_clear();
  chunk_store_init();
  EXPECT_EQ(chunk_store_count(), 0u);
  EXPECT_EQ(chunk_store_pick(1), CHUNK_NONE);
  chunk_store_add_tree(t2);
  EXPECT_EQ(chunk_store_count(), 5u);                   // A, B, x, D, z
  EXPECT_EQ(chunk_store_find(&t1->ft, 3), CHUNK_NONE);  // C(y) is gone
  tree_free(t1);
  tree_free(t2);

}

// A chain of nodes hashes each node once, so the time is linear in the depth
TEST_F(ChunkStoreTest, DeepChainIsLinear) {

  const uint32_t   node_count = 10000;
  TreeBuilder      b;
  uint32_t         parent = FT_NONE;
  vector<uint32_t> opened;
  for (uint32_t k = 0; k < node_count; ++k) {

    parent = b.open(parent, 1 + k % 5);
    opened.push_back(parent);

  }

  b.leaf(parent, "end");
  for (auto it = opened.rbegin(); it != opened.rend(); ++it)
    b.close(*it);
  ASSERT_FALSE(b.tree->ft.oom);

  chunk_store_hashed_nodes = 0;
  chunk_store_add_tree(b.tree);
  EXPECT_LE(chunk_store_hashed_nodes, 2 * (size_t)node_count + 2);
  EXPECT_EQ(chunk_store_count(), (size_t)node_count + 1);

  // The text and the records of the deepest chunk walk work without
  // recursion
  uint32_t root = chunk_store_find(&b.tree->ft, 0);
  EXPECT_EQ(chunk_store_text_len(root), 3u);
  ftree_t out;
  ftree_init(&out);
  ASSERT_TRUE(chunk_store_to_ftree(root, &out));
  EXPECT_EQ(out.n, node_count + 1);
  ftree_free(&out);
  tree_free(b.tree);

}

// A picked or trimmed entry (chunk_store_keep_tree) adds its new subtrees,
// but a stop at the bound is not a full add: the entry was added before
TEST_F(ChunkStoreTest, KeepTreeIsQuiet) {

  tree_t *t1 = make_abc(false);
  tree_t *t2 = make_abc(true);
  chunk_store_keep_tree(t1);
  EXPECT_EQ(chunk_store_count(), 5u);
  chunk_store_set_max_bytes(chunk_store_bytes());
  chunk_store_keep_tree(t2);
  EXPECT_EQ(chunk_store_full_adds(), 0u);
  chunk_store_add_tree(t2);
  EXPECT_EQ(chunk_store_full_adds(), 1u);
  EXPECT_EQ(chunk_store_count(), 5u);
  tree_free(t1);
  tree_free(t2);

}

// The bound check uses the exact growth of the arrays
TEST_F(ChunkStoreTest, BoundIsExact) {

  tree_set_max_len(30);
  random_set_seed(11);
  tree_t *tree = gen_init__(30);
  ASSERT_NE(tree, nullptr);
  chunk_store_add_tree(tree);
  size_t need = chunk_store_bytes();
  size_t count = chunk_store_count();

  chunk_store_clear();
  chunk_store_init();
  chunk_store_set_max_bytes(need);
  chunk_store_add_tree(tree);
  EXPECT_EQ(chunk_store_count(), count);
  EXPECT_EQ(chunk_store_full_adds(), 0u);

  chunk_store_clear();
  chunk_store_init();
  chunk_store_set_max_bytes(need - 1);
  chunk_store_add_tree(tree);
  EXPECT_EQ(chunk_store_count(), 0u);
  EXPECT_EQ(chunk_store_full_adds(), 1u);
  tree_free(tree);

}

// A tree from ftree_replace keeps the bytes of the replaced leaf in its value
// buffer. The store reserves only the bytes of the leaves.
TEST_F(ChunkStoreTest, StaleValueBytesAreNotReserved) {

  TreeBuilder b;
  uint32_t    r = b.open(FT_NONE, 1);
  string      big(100000, 'x');
  b.leaf(r, big.c_str());
  b.leaf(r, "z");
  b.close(r);
  tree_t *small = make_one_leaf("y");
  tree_t *out = tree_replace(b.tree, 1, &small->ft, 0);
  ASSERT_NE(out, nullptr);
  ASSERT_GT(out->ft.vals_len, 100000u);  // the stale bytes stay
  chunk_store_add_tree(out);
  EXPECT_LT(chunk_store_bytes(), 50000u);
  uint32_t id = chunk_store_find(&out->ft, 0);
  ASSERT_NE(id, CHUNK_NONE);
  EXPECT_EQ(chunk_store_text_len(id), 2u);
  tree_free(out);
  tree_free(small);
  tree_free(b.tree);

}

// A text compare stops early: a small chunk against a large subtree visits
// only a few records
TEST_F(ChunkStoreTest, TextCompareStopsEarly) {

  TreeBuilder b;
  uint32_t    r = b.open(FT_NONE, 1);
  for (int k = 0; k < 10000; ++k)
    b.leaf(r, "a");
  b.close(r);
  tree_t *one = make_one_leaf("b");
  chunk_store_add_tree(one);
  uint32_t id = chunk_store_find(&one->ft, 0);
  chunk_store_text_steps = 0;
  EXPECT_FALSE(chunk_store_text_equal(id, &b.tree->ft, 0));
  EXPECT_LE(chunk_store_text_steps, 4u);
  tree_free(one);
  tree_free(b.tree);

}

// At the size limit of its arrays, the store refuses an add as at the bound
TEST_F(ChunkStoreTest, ChunkLimitRefusesQuietly) {

  chunk_store_set_max_chunks(4);
  tree_t *t = make_abc();  // 5 new chunks
  chunk_store_add_tree(t);
  EXPECT_EQ(chunk_store_count(), 0u);
  EXPECT_EQ(chunk_store_full_adds(), 1u);
  tree_free(t);

}

// The hash table fills to three quarters before it doubles: 12 chunks fit in
// 16 slots, and the 13th makes 32
TEST_F(ChunkStoreTest, TableFillsToThreeQuarters) {

  // A chain of k nodes over one leaf has k + 1 unique subtrees
  auto chain = [](uint32_t k, const char *leaf) {

    TreeBuilder      b;
    vector<uint32_t> opened;
    uint32_t         parent = FT_NONE;
    for (uint32_t i = 0; i < k; ++i) {

      parent = b.open(parent, 1);
      opened.push_back(parent);

    }

    b.leaf(parent, leaf);
    for (auto it = opened.rbegin(); it != opened.rend(); ++it)
      b.close(*it);
    return b.tree;

  };

  tree_t *t11 = chain(11, "a");  // 12 chunks
  chunk_store_add_tree(t11);
  EXPECT_EQ(chunk_store_count(), 12u);
  EXPECT_EQ(chunk_store_table_slots(), 16u);
  tree_t *t0 = chain(0, "b");  // 1 more chunk
  chunk_store_add_tree(t0);
  EXPECT_EQ(chunk_store_count(), 13u);
  EXPECT_EQ(chunk_store_table_slots(), 32u);
  tree_free(t11);
  tree_free(t0);

}

// A(B(x), D(z)) with the leaf text of z given
static tree_t *make_abz(const char *z) {

  TreeBuilder b;
  uint32_t    a = b.open(FT_NONE, 1);
  uint32_t    bb = b.open(a, 2);
  b.leaf(bb, "x");
  b.close(bb);
  uint32_t d = b.open(a, 4);
  b.leaf(d, z);
  b.close(d);
  b.close(a);
  return b.tree;

}

// A tree of one node of type `type` with the leaf `val`
static tree_t *make_one(uint32_t type, const char *val) {

  TreeBuilder b;
  uint32_t    r = b.open(FT_NONE, type);
  b.leaf(r, val);
  b.close(r);
  return b.tree;

}

TEST_F(ChunkStoreTest, SeenCountsMeetings) {

  tree_t *t1 = make_abc(false);
  tree_t *t2 = make_abc(true);
  chunk_store_add_tree(t1);
  chunk_store_add_tree(t2);
  EXPECT_EQ(chunk_store_seen(chunk_store_find(&t1->ft, 1)), 2u);  // B(x)
  EXPECT_EQ(chunk_store_seen(chunk_store_find(&t1->ft, 2)), 1u);  // x
  EXPECT_EQ(chunk_store_seen(chunk_store_find(&t1->ft, 0)), 1u);  // A1
  EXPECT_EQ(chunk_store_seen(chunk_store_find(&t2->ft, 3)), 1u);  // D(z)
  chunk_store_add_tree(t1);  // a known root
  EXPECT_EQ(chunk_store_seen(chunk_store_find(&t1->ft, 0)), 2u);
  EXPECT_EQ(chunk_store_seen(chunk_store_find(&t1->ft, 1)), 2u);
  tree_free(t1);
  tree_free(t2);

}

TEST_F(ChunkStoreTest, SeenSaturates) {

  tree_t *t1 = make_abz("1");
  chunk_store_add_tree(t1);
  uint32_t b = chunk_store_find(&t1->ft, 1);
  chunk_store_set_seen(b, UINT32_MAX - 1);
  tree_t *t2 = make_abz("2");
  tree_t *t3 = make_abz("3");
  chunk_store_add_tree(t2);
  chunk_store_add_tree(t3);
  EXPECT_EQ(chunk_store_seen(b), UINT32_MAX);
  tree_free(t1);
  tree_free(t2);
  tree_free(t3);

}

TEST_F(ChunkStoreTest, RareDonorsPreferRareChunks) {

  tree_t *r = make_one(2, "r");
  tree_t *f = make_one(2, "f");
  chunk_store_add_tree(r);
  chunk_store_add_tree(f);
  uint32_t rare = chunk_store_find(&r->ft, 0);
  chunk_store_set_seen(chunk_store_find(&f->ft, 0), 1000);

  random_set_seed(5);
  int rare_on = 0, rare_off = 0;
  chunk_store_set_rare_donors(true);
  for (int k = 0; k < 2000; ++k)
    rare_on += chunk_store_pick(2) == rare;
  chunk_store_set_rare_donors(false);
  for (int k = 0; k < 2000; ++k)
    rare_off += chunk_store_pick(2) == rare;
  EXPECT_GT(rare_on, 1800);
  EXPECT_GT(rare_off, 800);
  EXPECT_LT(rare_off, 1200);
  tree_free(r);
  tree_free(f);

}

TEST_F(ChunkStoreTest, RareDonorsOneChunk) {

  tree_t *f = make_one(2, "f");
  chunk_store_add_tree(f);
  uint32_t only = chunk_store_find(&f->ft, 0);
  chunk_store_set_seen(only, 1000000);
  chunk_store_set_rare_donors(true);
  for (int k = 0; k < 100; ++k)
    EXPECT_EQ(chunk_store_pick(2), only);
  tree_free(f);

}

TEST_F(ChunkStoreTest, MaxNodesSkipsLargeChunks) {

  chunk_store_set_max_nodes(2);
  tree_t *t1 = make_abc(false);
  chunk_store_add_tree(t1);
  EXPECT_EQ(chunk_store_count(), 4u);  // B(x), x, C(y), y
  EXPECT_EQ(chunk_store_find(&t1->ft, 0), CHUNK_NONE);

  // A type with only larger chunks draws no random number
  random_set_seed(9);
  EXPECT_EQ(chunk_store_pick(1), CHUNK_NONE);
  uint32_t after = random_below(1000);
  random_set_seed(9);
  EXPECT_EQ(after, random_below(1000));

  // A large root with a known part below it: the known part is met again
  tree_t *t2 = make_abc(true);
  chunk_store_add_tree(t2);
  EXPECT_EQ(chunk_store_seen(chunk_store_find(&t1->ft, 1)), 2u);
  EXPECT_EQ(chunk_store_count(), 6u);  // and D(z), z
  tree_free(t1);
  tree_free(t2);

}

// A picked or trimmed entry (chunk_store_keep_tree) adds its new subtrees,
// but the store does not meet its known parts again, and a stop at the bound
// does not count
TEST_F(ChunkStoreTest, KeepTreeCountsNoMeetings) {

  chunk_store_set_max_nodes(2);
  tree_t *t1 = make_abc(false);
  chunk_store_add_tree(t1);
  uint32_t b = chunk_store_find(&t1->ft, 1);
  for (int k = 0; k < 3; ++k)
    chunk_store_keep_tree(t1);
  EXPECT_EQ(chunk_store_seen(b), 1u);

  // A kept tree adds its new subtrees, seen once
  tree_t *t2 = make_abc(true);
  chunk_store_keep_tree(t2);
  EXPECT_EQ(chunk_store_count(), 6u);
  EXPECT_EQ(chunk_store_seen(chunk_store_find(&t2->ft, 3)), 1u);
  EXPECT_EQ(chunk_store_seen(b), 1u);

  // At the bound, a kept tree is not a full add. A new node type makes the
  // store grow, so the add passes the bound.
  chunk_store_set_max_bytes(chunk_store_bytes());
  tree_t *t3 = make_one(5, "new");
  chunk_store_keep_tree(t3);
  EXPECT_EQ(chunk_store_full_adds(), 0u);
  chunk_store_add_tree(t3);
  EXPECT_EQ(chunk_store_full_adds(), 1u);
  tree_free(t1);
  tree_free(t2);
  tree_free(t3);

}

// A picked entry whose root is known: the store does not meet the root again
TEST_F(ChunkStoreTest, KeepKnownRootCountsNoMeeting) {

  tree_t *t1 = make_abc(false);
  chunk_store_add_tree(t1);
  uint32_t root = chunk_store_find(&t1->ft, 0);
  chunk_store_keep_tree(t1);
  chunk_store_keep_tree(t1);
  EXPECT_EQ(chunk_store_seen(root), 1u);
  chunk_store_add_tree(t1);
  EXPECT_EQ(chunk_store_seen(root), 2u);
  tree_free(t1);

}

TEST_F(ChunkStoreTest, KnownRootSeenSaturates) {

  tree_t *t1 = make_abc(false);
  chunk_store_add_tree(t1);
  uint32_t root = chunk_store_find(&t1->ft, 0);
  chunk_store_set_seen(root, UINT32_MAX - 1);
  chunk_store_add_tree(t1);
  chunk_store_add_tree(t1);
  EXPECT_EQ(chunk_store_seen(root), UINT32_MAX);
  tree_free(t1);

}

// With a size limit, the bound counts only the nodes that can become chunks
TEST_F(ChunkStoreTest, BoundCountsOnlySmallNodes) {

  chunk_store_set_max_nodes(2);
  tree_t *t1 = make_abc(false);
  chunk_store_add_tree(t1);

  // 20 large nodes over the known B(x): no array has to grow
  TreeBuilder      b;
  vector<uint32_t> opened;
  uint32_t         parent = FT_NONE;
  for (int k = 0; k < 20; ++k) {

    parent = b.open(parent, 5);
    opened.push_back(parent);

  }

  uint32_t bb = b.open(parent, 2);
  b.leaf(bb, "x");
  b.close(bb);
  for (auto it = opened.rbegin(); it != opened.rend(); ++it)
    b.close(*it);
  ASSERT_FALSE(b.tree->ft.oom);

  chunk_store_set_max_bytes(chunk_store_bytes());
  chunk_store_add_tree(b.tree);
  EXPECT_EQ(chunk_store_full_adds(), 0u);
  EXPECT_EQ(chunk_store_seen(chunk_store_find(&t1->ft, 1)), 2u);
  tree_free(t1);
  tree_free(b.tree);

}

// The table keeps only the chunk ids: a slot is 4 bytes (it was 16 bytes, a
// hash and an id). The hashes are in an array with the chunks. One-node trees
// with 4-byte values: the 3,073rd tree takes the need of the table to 6,146
// entries (more than three quarters of 8,192), so the table grows from 8,192
// to 16,384 slots. No other array grows at that add, so the bytes of the
// store grow by the new slots only.
TEST_F(ChunkStoreTest, TableKeepsOnlyIds) {

  vector<tree_t *> trees;
  bool             grew = false;
  for (int k = 0; k < 4000 && !grew; ++k) {

    char v[8];
    snprintf(v, sizeof(v), "%04d", k);
    trees.push_back(make_one(1, v));
    uint32_t slots = chunk_store_table_slots();
    size_t   bytes = chunk_store_bytes();
    chunk_store_add_tree(trees.back());
    if (slots == 8192 && chunk_store_table_slots() == 16384) {

      grew = true;
      EXPECT_EQ(k, 3072);
      EXPECT_EQ(chunk_store_bytes() - bytes, 8192 * sizeof(uint32_t));

    }

  }

  EXPECT_TRUE(grew);
  for (tree_t *t : trees)
    tree_free(t);

}

// True if the test runs under Valgrind. Valgrind 3.26 and later give their
// own heap counts to mallinfo2, so the heap check does not apply.
static bool under_valgrind() {

  const char *p = getenv("LD_PRELOAD");
  return p && strstr(p, "vgpreload");

}

// chunk_store_bytes() counts all the memory of the store: on 20,000 small
// trees (40,000 chunks, large arrays), the heap in use grows by that number
// within 5%. A missing array (the hashes are 8 bytes for each chunk) would
// show.
TEST_F(ChunkStoreTest, BytesMatchTheHeap) {

  vector<tree_t *> trees;
  for (int k = 0; k < 20000; ++k) {

    string v = "v" + to_string(k);
    trees.push_back(make_one(1, v.c_str()));

  }

  long heap0 = heap_in_use_kb();
  if (heap0 < 0 || under_valgrind()) {

    for (tree_t *t : trees)
      tree_free(t);
    GTEST_SKIP() << "no heap count of the process (Valgrind)";

  }

  for (tree_t *t : trees)
    chunk_store_add_tree(t);
  double grown_kb = (double)(heap_in_use_kb() - heap0);
  double store_kb = chunk_store_bytes() / 1024.0;
  EXPECT_EQ(chunk_store_count(), 40000u);
  EXPECT_NEAR(grown_kb, store_kb, store_kb * 0.05);
  for (tree_t *t : trees)
    tree_free(t);

}

// The table grows nine times; each subtree keeps the id of its add, and a
// second add of the same trees adds nothing
TEST_F(ChunkStoreTest, GrowthKeepsEveryId) {

  vector<tree_t *> trees;
  vector<uint32_t> ids;
  for (int k = 0; k < 3000; ++k) {

    string  v = "v" + to_string(k);
    tree_t *t = make_one(1, v.c_str());
    chunk_store_add_tree(t);
    ids.push_back(chunk_store_find(&t->ft, 0));
    ASSERT_NE(ids.back(), CHUNK_NONE);
    trees.push_back(t);

  }

  size_t count = chunk_store_count();
  EXPECT_EQ(count, 6000u);
  EXPECT_EQ(chunk_store_table_slots(), 8192u);
  for (size_t k = 0; k < trees.size(); ++k) {

    EXPECT_EQ(chunk_store_find(&trees[k]->ft, 0), ids[k]);
    chunk_store_add_tree(trees[k]);

  }

  EXPECT_EQ(chunk_store_count(), count);
  for (tree_t *t : trees)
    tree_free(t);

}

TEST(ChunkStoreEnv, SpliceSettingsWarn) {

  setenv("SPLICE_RARE_DONORS", "yes", 1);
  testing::internal::CaptureStderr();
  EXPECT_FALSE(splice_rare_donors_from_env());
  EXPECT_NE(testing::internal::GetCapturedStderr().find(
                "SPLICE_RARE_DONORS must be 0 or 1"),
            string::npos);
  unsetenv("SPLICE_RARE_DONORS");

  setenv("SPLICE_MAX_NODES", "-1", 1);
  testing::internal::CaptureStderr();
  EXPECT_EQ(splice_max_nodes_from_env(), 0u);
  EXPECT_NE(testing::internal::GetCapturedStderr().find(
                "SPLICE_MAX_NODES must be a whole number"),
            string::npos);
  unsetenv("SPLICE_MAX_NODES");

}

TEST(ChunkStoreEnv, SpliceSettingsFromEnv) {

  unsetenv("SPLICE_RARE_DONORS");
  EXPECT_FALSE(splice_rare_donors_from_env());
  setenv("SPLICE_RARE_DONORS", "1", 1);
  EXPECT_TRUE(splice_rare_donors_from_env());
  for (const char *off : {"0", "", "x", "2", "10"}) {

    setenv("SPLICE_RARE_DONORS", off, 1);
    EXPECT_FALSE(splice_rare_donors_from_env()) << off;

  }

  unsetenv("SPLICE_RARE_DONORS");

  unsetenv("SPLICE_MAX_NODES");
  EXPECT_EQ(splice_max_nodes_from_env(), 0u);
  setenv("SPLICE_MAX_NODES", "0", 1);
  EXPECT_EQ(splice_max_nodes_from_env(), 0u);
  setenv("SPLICE_MAX_NODES", "30", 1);
  EXPECT_EQ(splice_max_nodes_from_env(), 30u);
  setenv("SPLICE_MAX_NODES", "4294967295", 1);
  EXPECT_EQ(splice_max_nodes_from_env(), 4294967295u);
  for (const char *bad : {"x", "-1", "4294967296", "3a", ""}) {

    setenv("SPLICE_MAX_NODES", bad, 1);
    EXPECT_EQ(splice_max_nodes_from_env(), 0u) << bad;

  }

  unsetenv("SPLICE_MAX_NODES");

}

TEST(ChunkStoreEnv, MaxMbFromEnv) {

  unsetenv("CHUNK_STORE_MAX_MB");
  EXPECT_EQ(chunk_store_max_mb_from_env(), 1024u);
  setenv("CHUNK_STORE_MAX_MB", "0", 1);
  EXPECT_EQ(chunk_store_max_mb_from_env(), 0u);
  setenv("CHUNK_STORE_MAX_MB", "512", 1);
  EXPECT_EQ(chunk_store_max_mb_from_env(), 512u);
  setenv("CHUNK_STORE_MAX_MB", "1048576", 1);
  EXPECT_EQ(chunk_store_max_mb_from_env(), 1048576u);
  for (const char *bad : {"x", "-1", "1048577", "12a", ""}) {

    setenv("CHUNK_STORE_MAX_MB", bad, 1);
    EXPECT_EQ(chunk_store_max_mb_from_env(), 1024u) << bad;

  }

  unsetenv("CHUNK_STORE_MAX_MB");

}

int main(int argc, char **argv) {

  ::testing::InitGoogleTest(&argc, argv);
  return RUN_ALL_TESTS();

}
