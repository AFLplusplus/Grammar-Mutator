#include <cstdlib>
#include <cstring>
#include <string>

#include "flat_tree.h"
#include "tree.h"
#include "f1_c_fuzz.h"
#include "utils.h"

#include "gtest/gtest.h"
#include "gtest_ext.h"

// The fixture of test_tree.cpp: output "{{123}}". Records in pre-order:
// 0 root, 1 "{", 2 copy of the root without the outer braces (size 5),
// 3 "{", 4 inner node (size 2), 5 "123", 6 "}", 7 "}".
static void build_fixture(ftree_t *t) {

  uint32_t r = ftree_open(t, FT_NONE, 1, 1);
  ftree_leaf(t, r, 0, 0, "{", 1);
  uint32_t c = ftree_open(t, r, 1, 1);
  ftree_leaf(t, c, 0, 0, "{", 1);
  uint32_t m = ftree_open(t, c, 1, 0);
  ftree_leaf(t, m, 0, 0, "123", 3);
  ftree_close(t, m);
  ftree_leaf(t, c, 0, 0, "}", 1);
  ftree_close(t, c);
  ftree_leaf(t, r, 0, 0, "}", 1);
  ftree_close(t, r);

}

static std::string to_string(ftree_t *t) {

  uint8_t *buf = nullptr;
  size_t   size = 0, len = 0;
  EXPECT_TRUE(ftree_to_buf(t, &buf, &size, &len));
  std::string s((char *)buf, len);
  free(buf);
  return s;

}

TEST(FlatTreeTest, NodeRecordIs28Bytes) {

  EXPECT_EQ(sizeof(fnode_t), 28u);

}

TEST(FlatTreeTest, BuildFixture) {

  ftree_t t;
  ftree_init(&t);
  build_fixture(&t);
  EXPECT_FALSE(t.oom);
  ASSERT_EQ(t.n, 8u);
  EXPECT_TRUE(ftree_check(&t));

  const uint32_t size[8] = {8, 1, 5, 1, 2, 1, 1, 1};
  const uint32_t parent[8] = {FT_NONE, 0, 0, 2, 2, 4, 2, 0};
  for (uint32_t i = 0; i < 8; ++i) {

    EXPECT_EQ(t.nodes[i].size, size[i]) << i;
    EXPECT_EQ(t.nodes[i].parent, parent[i]) << i;

  }

  EXPECT_EQ(t.nodes[0].rule, 1u);
  EXPECT_EQ(t.nodes[4].rule, 0u);
  EXPECT_EQ(t.nodes[5].val_len, 3u);
  EXPECT_MEMEQ(t.vals + t.nodes[5].val_off, "123", 3);

  EXPECT_EQ(to_string(&t), "{{123}}");
  const uint32_t byte_off[8] = {0, 0, 1, 1, 2, 2, 5, 6};
  for (uint32_t i = 0; i < 8; ++i)
    EXPECT_EQ(t.nodes[i].byte_off, byte_off[i]) << i;

  ftree_free(&t);
  EXPECT_EQ(t.nodes, nullptr);
  EXPECT_EQ(t.n, 0u);

}

TEST(FlatTreeTest, CheckRejectsBadTrees) {

  ftree_t t;
  ftree_init(&t);
  EXPECT_TRUE(ftree_check(&t));  // empty

  build_fixture(&t);
  ASSERT_TRUE(ftree_check(&t));

  t.nodes[2].size = 4;  // children no longer end at the end of the subtree
  EXPECT_FALSE(ftree_check(&t));
  t.nodes[2].size = 5;
  t.nodes[3].parent = 0;
  EXPECT_FALSE(ftree_check(&t));
  t.nodes[3].parent = 2;
  t.nodes[5].val_off = t.vals_len;  // value out of range
  EXPECT_FALSE(ftree_check(&t));
  t.nodes[5].val_off = 2;
  EXPECT_TRUE(ftree_check(&t));
  t.nodes[2].val_len = 1;  // a node with children has no value
  EXPECT_FALSE(ftree_check(&t));
  t.nodes[2].val_len = 0;
  t.nodes[1].type = 0;
  t.nodes[1].size = 2;  // a terminal has no children
  EXPECT_FALSE(ftree_check(&t));

  ftree_free(&t);

}

TEST(FlatTreeTest, Clone) {

  ftree_t t, c;
  ftree_init(&t);
  ftree_init(&c);
  build_fixture(&t);
  to_string(&t);
  ASSERT_TRUE(ftree_clone(&c, &t));
  EXPECT_NE(c.nodes, t.nodes);
  EXPECT_NE(c.vals, t.vals);
  EXPECT_EQ(c.n, t.n);
  EXPECT_TRUE(ftree_check(&c));
  EXPECT_TRUE(ftree_equal(&t, 0, &c, 0));
  EXPECT_EQ(to_string(&c), "{{123}}");

  // the copy is independent
  c.vals[c.nodes[5].val_off] = '9';
  EXPECT_FALSE(ftree_equal(&t, 0, &c, 0));
  EXPECT_EQ(to_string(&t), "{{123}}");
  EXPECT_EQ(to_string(&c), "{{923}}");

  // clone into a used tree, and an empty one
  ftree_t e;
  ftree_init(&e);
  ASSERT_TRUE(ftree_clone(&c, &e));
  EXPECT_EQ(c.n, 0u);
  EXPECT_TRUE(ftree_check(&c));
  ASSERT_TRUE(ftree_clone(&c, &t));
  EXPECT_TRUE(ftree_equal(&t, 0, &c, 0));

  ftree_free(&t);
  ftree_free(&c);
  ftree_free(&e);

}

TEST(FlatTreeTest, EqualSubtreesAndText) {

  ftree_t t;
  ftree_init(&t);
  build_fixture(&t);
  // subtree 2 (copy of the root minus the outer braces) differs from the root
  EXPECT_FALSE(ftree_equal(&t, 0, &t, 2));
  EXPECT_TRUE(ftree_equal(&t, 3, &t, 1));  // "{" and "{"
  EXPECT_FALSE(ftree_equal(&t, 3, &t, 7));
  EXPECT_TRUE(ftree_text_equal(&t, 3, &t, 1));
  EXPECT_FALSE(ftree_text_equal(&t, 3, &t, 7));

  // same text, other shape and other rule
  ftree_t u;
  ftree_init(&u);
  uint32_t r = ftree_open(&u, FT_NONE, 2, 5);
  ftree_leaf(&u, r, 0, 0, "1", 1);
  ftree_leaf(&u, r, 0, 0, "2", 1);
  ftree_leaf(&u, r, 0, 0, "3", 1);
  ftree_close(&u, r);
  EXPECT_TRUE(ftree_text_equal(&t, 5, &u, 0));
  EXPECT_FALSE(ftree_equal(&t, 5, &u, 0));
  EXPECT_FALSE(ftree_equal(&t, 4, &u, 0));

  ftree_free(&t);
  ftree_free(&u);

}

TEST(FlatTreeTest, ConvertGeneratedTrees) {

  srand(1);
  random_set_seed(1);
  for (int k = 0; k < 50; ++k) {

    tree_t *g = gen_init__(1000);
    ASSERT_NE(g, nullptr);
    ASSERT_TRUE(tree_to_buf(g));

    ftree_t t;
    ftree_init(&t);
    ASSERT_TRUE(ftree_from_node(&t, g->root));
    EXPECT_TRUE(ftree_check(&t));
    EXPECT_EQ(to_string(&t), std::string((char *)g->data_buf, g->data_len));

    node_t *back = ftree_to_node(&t, 0);
    ASSERT_NE(back, nullptr);
    EXPECT_TRUE(node_equal(back, g->root));
    EXPECT_EQ(back->parent, nullptr);
    node_free(back);

    // a subtree converts alone, and its text matches node_text_equal
    uint32_t j = t.n / 2;
    node_t  *sub = ftree_to_node(&t, j);
    ASSERT_NE(sub, nullptr);
    ftree_t s;
    ftree_init(&s);
    ASSERT_TRUE(ftree_from_node(&s, sub));
    EXPECT_EQ(s.n, t.nodes[j].size);
    EXPECT_TRUE(ftree_equal(&t, j, &s, 0));
    EXPECT_TRUE(ftree_text_equal(&t, j, &s, 0));
    EXPECT_TRUE(node_text_equal(sub, sub));
    node_free(sub);

    ftree_free(&s);
    ftree_free(&t);
    tree_free(g);

  }

}

TEST(FlatTreeTest, NullChildIsSkipped) {

  node_t *root = node_create_with_rule_id(1, 2);
  node_init_subnodes(root, 4);
  node_set_subnode(root, 0, node_create_with_val(0, "a", 1));
  node_set_subnode(root, 2, node_create_with_val(0, "b", 1));
  // children 1 and 3 stay NULL

  ftree_t t;
  ftree_init(&t);
  ASSERT_TRUE(ftree_from_node(&t, root));
  EXPECT_EQ(t.n, 3u);
  EXPECT_TRUE(ftree_check(&t));
  EXPECT_EQ(to_string(&t), "ab");

  tree_t *tree = tree_create();
  node_free(tree->root);
  tree->root = root;
  ASSERT_TRUE(tree_to_buf(tree));
  EXPECT_EQ(std::string((char *)tree->data_buf, tree->data_len), "ab");
  tree_free(tree);

  // a node whose children are all NULL has no value
  node_t *lone = node_create_with_rule_id(1, 0);
  node_init_subnodes(lone, 2);
  ftree_t u;
  ftree_init(&u);
  ASSERT_TRUE(ftree_from_node(&u, lone));
  EXPECT_EQ(u.n, 1u);
  EXPECT_TRUE(ftree_check(&u));
  EXPECT_EQ(to_string(&u), "");
  node_free(lone);

  ftree_free(&t);
  ftree_free(&u);

}

TEST(FlatTreeTest, FromNodeNeedsEmptyTree) {

  ftree_t t;
  ftree_init(&t);
  build_fixture(&t);
  node_t *n = node_create_with_val(0, "x", 1);
  EXPECT_FALSE(ftree_from_node(&t, n));
  EXPECT_EQ(t.n, 8u);
  EXPECT_TRUE(ftree_check(&t));
  node_free(n);
  ftree_free(&t);

}

TEST(FlatTreeTest, DeepChain) {

  const uint32_t depth = 1000000;
  ftree_t        t;
  ftree_init(&t);

  uint32_t parent = FT_NONE;
  for (uint32_t d = 0; d < depth; ++d)
    parent = ftree_open(&t, parent, 1, 0);
  ASSERT_FALSE(t.oom);
  uint32_t leaf = ftree_leaf(&t, parent, 0, 0, "x", 1);
  ASSERT_NE(leaf, FT_NONE);
  for (uint32_t i = depth; i-- > 0;)
    ftree_close(&t, i);

  EXPECT_EQ(t.n, depth + 1);
  EXPECT_EQ(t.nodes[0].size, depth + 1);
  EXPECT_TRUE(ftree_check(&t));
  EXPECT_EQ(to_string(&t), "x");
  EXPECT_EQ(t.nodes[depth].byte_off, 0u);

  ftree_t c;
  ftree_init(&c);
  ASSERT_TRUE(ftree_clone(&c, &t));
  EXPECT_TRUE(ftree_equal(&t, 0, &c, 0));
  EXPECT_TRUE(ftree_text_equal(&t, 0, &c, 0));

  node_t *n = ftree_to_node(&t, 0);
  ASSERT_NE(n, nullptr);
  ftree_t d;
  ftree_init(&d);
  ASSERT_TRUE(ftree_from_node(&d, n));
  EXPECT_TRUE(ftree_check(&d));
  EXPECT_TRUE(ftree_equal(&t, 0, &d, 0));
  node_free(n);

  ftree_free(&t);
  ftree_free(&c);
  ftree_free(&d);

}

TEST(FlatTreeTest, OomWritesNothing) {

  ftree_t t;
  ftree_init(&t);
  uint32_t r = ftree_open(&t, FT_NONE, 1, 0);
  ASSERT_EQ(r, 0u);
  ftree_leaf(&t, r, 0, 0, "ab", 2);
  ftree_close(&t, r);
  ASSERT_TRUE(ftree_check(&t));

  t.oom = true;
  EXPECT_EQ(ftree_open(&t, r, 1, 0), FT_NONE);
  EXPECT_EQ(ftree_leaf(&t, r, 0, 0, "cd", 2), FT_NONE);
  ftree_close(&t, r);
  EXPECT_EQ(t.n, 2u);
  EXPECT_EQ(t.vals_len, 2u);
  EXPECT_EQ(t.nodes[0].size, 2u);

  ftree_close(&t, FT_NONE);  // no crash

  ftree_clear(&t);
  EXPECT_FALSE(t.oom);
  EXPECT_EQ(t.n, 0u);
  EXPECT_NE(t.nodes, nullptr);  // arrays are kept
  EXPECT_NE(ftree_leaf(&t, FT_NONE, 0, 0, "z", 1), FT_NONE);
  EXPECT_EQ(to_string(&t), "z");

  ftree_free(&t);

}

TEST(FlatTreeTest, BuilderRejectsBadParent) {

  ftree_t t;
  ftree_init(&t);
  EXPECT_EQ(ftree_leaf(&t, 0, 0, 0, "a", 1), FT_NONE);  // root needs FT_NONE
  EXPECT_EQ(t.n, 0u);
  uint32_t r = ftree_open(&t, FT_NONE, 1, 0);
  EXPECT_EQ(r, 0u);
  EXPECT_EQ(ftree_leaf(&t, FT_NONE, 0, 0, "a", 1), FT_NONE);  // second root
  EXPECT_EQ(ftree_leaf(&t, 5, 0, 0, "a", 1), FT_NONE);
  EXPECT_EQ(t.n, 1u);
  ftree_free(&t);

}

TEST(FlatTreeTest, Reserve) {

  ftree_t t;
  ftree_init(&t);
  ASSERT_TRUE(ftree_reserve(&t, 100, 1000));
  EXPECT_GE(t.cap, 100u);
  EXPECT_GE(t.vals_cap, 1000u);
  const fnode_t *nodes = t.nodes;
  uint32_t       r = ftree_open(&t, FT_NONE, 1, 0);
  for (int i = 0; i < 90; ++i)
    ftree_leaf(&t, r, 0, 0, "0123456789", 10);
  ftree_close(&t, r);
  EXPECT_EQ(t.nodes, nodes);  // no regrowth within the reserve
  EXPECT_TRUE(ftree_check(&t));
  EXPECT_EQ(to_string(&t).size(), 900u);
  ftree_free(&t);

}
