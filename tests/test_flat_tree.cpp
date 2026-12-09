#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "flat_tree.h"
#include "tree.h"
#include "f1_c_fuzz.h"
#include "utils.h"

#include "gtest/gtest.h"
#include "gtest_ext.h"
#include "grammar_helpers.h"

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

// The output bytes of a node_t tree: the values of the nodes with no
// children, in pre-order. A NULL child gives no bytes.
static std::string node_bytes(const node_t *root) {

  std::string                 out;
  std::vector<const node_t *> stack{root};
  while (!stack.empty()) {

    const node_t *n = stack.back();
    stack.pop_back();
    if (n->subnode_count == 0) {

      out.append((const char *)n->val_buf, n->val_len);
      continue;

    }

    for (uint32_t k = n->subnode_count; k-- > 0;)
      if (n->subnodes[k]) stack.push_back(n->subnodes[k]);

  }

  return out;

}

// Generate a node_t tree with the same random draws as gen_init__
static node_t *gen_node_tree(int max_len) {

  ftree_t t;
  ftree_init(&t);
  int      consumed = 0;
  uint32_t root = gen_funcs[1](&t, FT_NONE, max_len, &consumed, -1);
  node_t  *g = root == FT_NONE ? NULL : ftree_to_node(&t, root);
  ftree_free(&t);
  return g;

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

    node_t *g = gen_node_tree(1000);
    ASSERT_NE(g, nullptr);

    ftree_t t;
    ftree_init(&t);
    ASSERT_TRUE(ftree_from_node(&t, g));
    EXPECT_TRUE(ftree_check(&t));
    EXPECT_EQ(to_string(&t), node_bytes(g));

    node_t *back = ftree_to_node(&t, 0);
    ASSERT_NE(back, nullptr);
    EXPECT_TRUE(node_equal(back, g));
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
    node_free(g);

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

  EXPECT_EQ(node_bytes(root), "ab");
  node_free(root);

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

  // A bad parent for the root sets the flag. The next call cannot make a
  // root out of its first child.
  ftree_t t;
  ftree_init(&t);
  EXPECT_FALSE(t.oom);
  EXPECT_EQ(ftree_leaf(&t, 0, 0, 0, "a", 1), FT_NONE);  // root needs FT_NONE
  EXPECT_TRUE(t.oom);
  EXPECT_EQ(t.n, 0u);
  EXPECT_EQ(ftree_open(&t, FT_NONE, 1, 0), FT_NONE);
  EXPECT_EQ(t.n, 0u);

  // A second root sets the flag.
  ftree_clear(&t);
  uint32_t r = ftree_open(&t, FT_NONE, 1, 0);
  EXPECT_EQ(r, 0u);
  EXPECT_EQ(ftree_leaf(&t, FT_NONE, 0, 0, "a", 1), FT_NONE);  // second root
  EXPECT_TRUE(t.oom);
  EXPECT_EQ(t.n, 1u);

  // A parent index past the last node drops the node. The flag then shows
  // the error, and the builder writes nothing more.
  ftree_clear(&t);
  r = ftree_open(&t, FT_NONE, 1, 0);
  EXPECT_NE(ftree_leaf(&t, r, 0, 0, "a", 1), FT_NONE);
  EXPECT_FALSE(t.oom);
  EXPECT_EQ(ftree_leaf(&t, 5, 0, 0, "b", 1), FT_NONE);
  EXPECT_TRUE(t.oom);
  EXPECT_EQ(ftree_leaf(&t, r, 0, 0, "c", 1), FT_NONE);
  EXPECT_EQ(t.n, 2u);
  EXPECT_EQ(t.vals_len, 1u);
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

// ---- Replace, append, counts, picks, and lists ----

#include <unordered_map>
#include <vector>

// The nodes of a node_t tree in pre-order.
static std::vector<node_t *> preorder(node_t *root) {

  std::vector<node_t *> out;
  std::vector<node_t *> stack{root};
  while (!stack.empty()) {

    node_t *n = stack.back();
    stack.pop_back();
    out.push_back(n);
    for (uint32_t k = n->subnode_count; k-- > 0;)
      if (n->subnodes[k]) stack.push_back(n->subnodes[k]);

  }

  return out;

}

// Make a generated node_t tree and the matching flat tree.
static node_t *make_tree(ftree_t *f, int max_len) {

  node_t *g = gen_node_tree(max_len);
  EXPECT_NE(g, nullptr);
  ftree_init(f);
  EXPECT_TRUE(ftree_from_node(f, g));
  return g;

}

// The node_t reference of ftree_replace. `donor` is owned by the result. The
// node at pre-order position `i` of `root` is replaced. Return the new root.
static node_t *ref_replace(node_t *root, uint32_t i, node_t *donor) {

  node_t *copy = node_clone(root);
  node_t *old = preorder(copy)[i];
  if (!old->parent) {

    node_free(copy);
    return donor;

  }

  EXPECT_TRUE(node_replace_subnode(old->parent, old, donor));
  node_free(old);
  return copy;

}

// Compare `out` with the node_t result: check, bytes, and node_equal.
static void expect_same_as(ftree_t *out, node_t *ref) {

  EXPECT_TRUE(ftree_check(out));
  EXPECT_EQ(to_string(out), node_bytes(ref));
  node_t *back = ftree_to_node(out, 0);
  EXPECT_NE(back, nullptr);
  if (back) EXPECT_TRUE(node_equal(back, ref));
  node_free(back);
  node_free(ref);

}

TEST(FlatTreeTest, ReplaceMatchesNodeReplace) {

  srand(2);
  random_set_seed(2);
  ftree_t out;
  ftree_init(&out);
  int replaced = 0;

  for (int k = 0; k < 50; ++k) {

    ftree_t               t;
    node_t               *g = make_tree(&t, 1000);
    std::vector<node_t *> pre = preorder(g);
    ASSERT_EQ(pre.size(), t.n);

    for (int r = 0; r < 20; ++r) {

      uint32_t i = random_below(t.n);
      if (t.nodes[i].type == 0) continue;

      int     consumed = 0;
      ftree_t d;
      ftree_init(&d);
      if (gen_funcs[t.nodes[i].type](&d, FT_NONE, 150, &consumed, -1) ==
          FT_NONE) {

        ftree_free(&d);
        continue;

      }

      node_t *donor = ftree_to_node(&d, 0);
      ASSERT_NE(donor, nullptr);
      ASSERT_TRUE(ftree_replace(&out, &t, i, &d, 0));
      ++replaced;
      expect_same_as(&out, ref_replace(g, i, donor));

      // the input trees stay as they were
      EXPECT_TRUE(ftree_check(&t));
      ftree_free(&d);

    }

    ftree_free(&t);
    node_free(g);

  }

  EXPECT_GT(replaced, 300);
  ftree_free(&out);

}

TEST(FlatTreeTest, ReplaceAtRootAndWithPartOfDonor) {

  srand(3);
  random_set_seed(3);
  ftree_t out;
  ftree_init(&out);

  for (int k = 0; k < 20; ++k) {

    ftree_t t, d;
    node_t *g = make_tree(&t, 500);
    node_t *h = make_tree(&d, 500);

    // the root of `t` becomes the root of `d`
    ASSERT_TRUE(ftree_replace(&out, &t, 0, &d, 0));
    EXPECT_TRUE(ftree_equal(&out, 0, &d, 0));
    EXPECT_EQ(out.n, d.n);
    expect_same_as(&out, node_clone(h));

    // a donor subtree at j > 0 of a larger tree: pick a same-type pair
    for (uint32_t i = 1; i < t.n; ++i) {

      if (t.nodes[i].type == 0) continue;
      for (uint32_t j = 0; j < d.n; ++j) {

        if (d.nodes[j].type != t.nodes[i].type) continue;
        ASSERT_TRUE(ftree_replace(&out, &t, i, &d, j));
        expect_same_as(&out, ref_replace(g, i, node_clone(preorder(h)[j])));
        goto next;

      }

    }

  next:
    ftree_free(&t);
    ftree_free(&d);
    node_free(g);
    node_free(h);

  }

  ftree_free(&out);

}

TEST(FlatTreeTest, ReplaceAtLeaf) {

  ftree_t t, d, out;
  ftree_init(&t);
  ftree_init(&d);
  ftree_init(&out);
  build_fixture(&t);  // record 5 is the leaf "123"
  build_fixture(&d);
  node_t *root = ftree_to_node(&t, 0);
  ASSERT_NE(root, nullptr);

  // A leaf replaced by a donor subtree, and by the whole donor. node_t needs
  // the same node type for a replace, so check these results by hand.
  const struct {

    uint32_t    j;
    const char *text;

  } subtrees[] = {{2, "{{{123}}}"}, {4, "{{123}}"}, {0, "{{{{123}}}}"}};

  for (auto &c : subtrees) {

    ASSERT_TRUE(ftree_replace(&out, &t, 5, &d, c.j));
    EXPECT_TRUE(ftree_check(&out));
    EXPECT_EQ(out.n, t.n - 1 + d.nodes[c.j].size);
    EXPECT_EQ(out.nodes[5].parent, 4u);
    EXPECT_TRUE(ftree_equal(&out, 5, &d, c.j));
    EXPECT_EQ(to_string(&out), c.text);
    EXPECT_TRUE(ftree_check(&t));

  }

  // A donor leaf (a terminal, so node_t can do the same replace). Use the
  // first, a middle, and the last leaf of the tree.
  const uint32_t leaves[] = {1, 5, 7};
  for (uint32_t i : leaves) {

    node_t *donor = ftree_to_node(&d, 6);
    ASSERT_NE(donor, nullptr);
    ASSERT_TRUE(ftree_replace(&out, &t, i, &d, 6));
    expect_same_as(&out, ref_replace(root, i, donor));
    EXPECT_TRUE(ftree_check(&t));

  }

  // a root that is a leaf
  ftree_t l;
  ftree_init(&l);
  ftree_leaf(&l, FT_NONE, 0, 0, "x", 1);
  ASSERT_TRUE(ftree_replace(&out, &l, 0, &d, 5));
  EXPECT_EQ(to_string(&out), "123");
  ASSERT_TRUE(ftree_replace(&out, &l, 0, &d, 2));
  EXPECT_EQ(to_string(&out), "{123}");

  node_free(root);
  ftree_free(&t);
  ftree_free(&d);
  ftree_free(&l);
  ftree_free(&out);

}

TEST(FlatTreeTest, ReplaceAndCloneRejectAnAliasedOutput) {

  ftree_t t, d, out;
  ftree_init(&t);
  ftree_init(&d);
  ftree_init(&out);
  build_fixture(&t);
  build_fixture(&d);
  ftree_t before;
  ftree_init(&before);
  ASSERT_TRUE(ftree_clone(&before, &t));

  EXPECT_FALSE(ftree_replace(&t, &t, 2, &d, 4));
  EXPECT_FALSE(ftree_replace(&d, &t, 2, &d, 4));
  EXPECT_FALSE(ftree_replace(&t, &t, 2, &t, 4));
  EXPECT_EQ(t.n, before.n);
  EXPECT_TRUE(ftree_check(&t));
  EXPECT_TRUE(ftree_equal(&t, 0, &before, 0));
  EXPECT_EQ(to_string(&t), "{{123}}");
  EXPECT_TRUE(ftree_check(&d));
  EXPECT_EQ(to_string(&d), "{{123}}");

  EXPECT_FALSE(ftree_clone(&t, &t));
  EXPECT_EQ(t.n, before.n);
  EXPECT_TRUE(ftree_equal(&t, 0, &before, 0));
  EXPECT_EQ(to_string(&t), "{{123}}");

  // the same calls work with another output
  EXPECT_TRUE(ftree_replace(&out, &t, 2, &d, 4));
  EXPECT_TRUE(ftree_check(&out));

  ftree_free(&t);
  ftree_free(&d);
  ftree_free(&out);
  ftree_free(&before);

}

TEST(FlatTreeTest, ReplaceWithDescendantOfSameTree) {

  if (!grammar_is_recursive()) GTEST_SKIP() << kNotRecursive;
  srand(4);
  random_set_seed(4);
  ftree_t out;
  ftree_init(&out);
  int pairs = 0;

  for (int k = 0; k < 50; ++k) {

    ftree_t               t;
    node_t               *g = make_tree(&t, 1000);
    std::vector<node_t *> pre = preorder(g);

    for (uint32_t i = 0; i < t.n; ++i) {

      if (t.nodes[i].type == 0 || t.nodes[i].size == 1) continue;
      for (uint32_t j = i + 1; j < i + t.nodes[i].size; ++j) {

        if (t.nodes[j].type != t.nodes[i].type) continue;
        ASSERT_TRUE(ftree_replace(&out, &t, i, &t, j));
        ++pairs;
        expect_same_as(&out, ref_replace(g, i, node_clone(pre[j])));
        EXPECT_LT(out.n, t.n);
        break;

      }

    }

    ftree_free(&t);
    node_free(g);

  }

  EXPECT_GT(pairs, 50);
  ftree_free(&out);

}

TEST(FlatTreeTest, ReplaceKeepsValuesOfOtherLeaves) {

  // fixture "{{123}}": replace the inner node (record 4) by a donor "9"
  ftree_t t, d, out;
  ftree_init(&t);
  ftree_init(&d);
  ftree_init(&out);
  build_fixture(&t);
  uint32_t m = ftree_open(&d, FT_NONE, 1, 0);
  ftree_leaf(&d, m, 0, 0, "98", 2);
  ftree_close(&d, m);

  ASSERT_TRUE(ftree_replace(&out, &t, 4, &d, 0));
  EXPECT_TRUE(ftree_check(&out));
  EXPECT_EQ(to_string(&out), "{{98}}");
  EXPECT_EQ(out.n, 8u);
  EXPECT_EQ(out.nodes[0].size, 8u);
  EXPECT_EQ(out.nodes[2].size, 5u);
  EXPECT_EQ(out.nodes[4].parent, 2u);
  EXPECT_EQ(out.nodes[6].parent, 2u);  // the suffix keeps its parent
  EXPECT_EQ(out.nodes[7].parent, 0u);

  // a larger donor moves the suffix
  ftree_clear(&d);
  m = ftree_open(&d, FT_NONE, 1, 0);
  ftree_leaf(&d, m, 0, 0, "a", 1);
  ftree_leaf(&d, m, 0, 0, "b", 1);
  ftree_leaf(&d, m, 0, 0, "c", 1);
  ftree_close(&d, m);
  ASSERT_TRUE(ftree_replace(&out, &t, 4, &d, 0));
  EXPECT_TRUE(ftree_check(&out));
  EXPECT_EQ(to_string(&out), "{{abc}}");
  EXPECT_EQ(out.n, 10u);

  ftree_free(&t);
  ftree_free(&d);
  ftree_free(&out);

}

// A replace keeps the bytes of the old subtree. A compact drops them and
// keeps the records and the output bytes.
TEST(FlatTreeTest, CompactKeepsOnlyLiveBytes) {

  // fixture "{{123}}": replace the inner node (record 4) by a donor "98"
  ftree_t t, d, out;
  ftree_init(&t);
  ftree_init(&d);
  ftree_init(&out);
  build_fixture(&t);
  uint32_t m = ftree_open(&d, FT_NONE, 1, 0);
  ftree_leaf(&d, m, 0, 0, "98", 2);
  ftree_close(&d, m);
  ASSERT_TRUE(ftree_replace(&out, &t, 4, &d, 0));
  ASSERT_EQ(out.vals_len, 9u);  // "{{123}}" and "98"

  ftree_t before;
  ftree_init(&before);
  ASSERT_TRUE(ftree_clone(&before, &out));
  ASSERT_TRUE(ftree_compact(&out));
  EXPECT_TRUE(ftree_check(&out));
  EXPECT_EQ(out.vals_len, 6u);  // "{{98}}"
  EXPECT_LE(out.vals_len, out.vals_cap);
  EXPECT_EQ(to_string(&out), "{{98}}");
  EXPECT_TRUE(ftree_equal(&out, 0, &before, 0));
  ASSERT_EQ(out.n, before.n);
  for (uint32_t i = 0; i < out.n; ++i) {

    EXPECT_EQ(out.nodes[i].size, before.nodes[i].size) << i;
    EXPECT_EQ(out.nodes[i].parent, before.nodes[i].parent) << i;
    EXPECT_LE((uint64_t)out.nodes[i].val_off + out.nodes[i].val_len,
              out.vals_len)
        << i;

  }

  // A compact tree stays as it is
  ASSERT_TRUE(ftree_compact(&out));
  EXPECT_EQ(out.vals_len, 6u);
  EXPECT_EQ(to_string(&out), "{{98}}");

  // An empty tree, and a tree whose leaves have no bytes
  ftree_t e;
  ftree_init(&e);
  EXPECT_TRUE(ftree_compact(&e));
  EXPECT_EQ(e.vals_len, 0u);
  uint32_t r = ftree_open(&e, FT_NONE, 1, 0);
  ftree_leaf(&e, r, 1, 0, nullptr, 0);
  ftree_close(&e, r);
  EXPECT_TRUE(ftree_compact(&e));
  EXPECT_TRUE(ftree_check(&e));
  EXPECT_EQ(to_string(&e), "");

  ftree_free(&e);
  ftree_free(&before);
  ftree_free(&t);
  ftree_free(&d);
  ftree_free(&out);

}

// The compact of generated trees after many replaces
TEST(FlatTreeTest, CompactAfterReplaces) {

  srand(10);
  random_set_seed(10);
  ftree_t out;
  ftree_init(&out);

  for (int k = 0; k < 20; ++k) {

    ftree_t t;
    node_t *g = make_tree(&t, 500);
    // Replace a subtree by one of its descendants, a few times. Each replace
    // keeps the old bytes.
    for (int r = 0; r < 5; ++r) {

      uint32_t i = random_below(t.n);
      if (t.nodes[i].size == 1) continue;
      uint32_t j = i + 1 + random_below(t.nodes[i].size - 1);
      ASSERT_TRUE(ftree_replace(&out, &t, i, &t, j));
      ftree_t swap = t;
      t = out;
      out = swap;

    }

    std::string text = to_string(&t);
    ftree_t     before;
    ftree_init(&before);
    ASSERT_TRUE(ftree_clone(&before, &t));
    ASSERT_TRUE(ftree_compact(&t));
    EXPECT_TRUE(ftree_check(&t));
    EXPECT_EQ(t.vals_len, text.size());
    EXPECT_EQ(to_string(&t), text);
    EXPECT_TRUE(ftree_equal(&t, 0, &before, 0));

    ftree_free(&before);
    ftree_free(&t);
    node_free(g);

  }

  ftree_free(&out);

}

TEST(FlatTreeTest, AppendBuildsTree) {

  srand(5);
  random_set_seed(5);

  for (int k = 0; k < 20; ++k) {

    ftree_t  d;
    node_t  *g = make_tree(&d, 500);
    uint32_t j1 = random_below(d.n), j2 = random_below(d.n);

    ftree_t s1, s2, t;
    ftree_init(&s1);
    ftree_init(&s2);
    ftree_init(&t);
    ASSERT_EQ(ftree_append(&s1, FT_NONE, &d, j1), 0u);
    ASSERT_EQ(ftree_append(&s2, FT_NONE, &d, j2), 0u);
    EXPECT_TRUE(ftree_check(&s1));
    EXPECT_TRUE(ftree_equal(&s1, 0, &d, j1));
    EXPECT_EQ(s1.n, d.nodes[j1].size);

    uint32_t r = ftree_open(&t, FT_NONE, 1, 0);
    uint32_t a1 = ftree_append(&t, r, &d, j1);
    uint32_t a2 = ftree_append(&t, r, &d, j2);
    ftree_close(&t, r);
    EXPECT_EQ(a1, 1u);
    EXPECT_EQ(a2, 1 + s1.n);
    EXPECT_TRUE(ftree_check(&t));
    EXPECT_TRUE(ftree_equal(&t, a1, &d, j1));
    EXPECT_TRUE(ftree_equal(&t, a2, &d, j2));
    EXPECT_EQ(t.nodes[a1].parent, r);
    EXPECT_EQ(t.nodes[a2].parent, r);
    EXPECT_EQ(to_string(&t), to_string(&s1) + to_string(&s2));

    ftree_free(&s1);
    ftree_free(&s2);
    ftree_free(&t);
    ftree_free(&d);
    node_free(g);

  }

}

TEST(FlatTreeTest, AppendRejectsBadArguments) {

  ftree_t d, t;
  ftree_init(&d);
  ftree_init(&t);
  build_fixture(&d);

  EXPECT_EQ(ftree_append(&t, 0, &d, 0), FT_NONE);  // empty t needs FT_NONE
  EXPECT_EQ(t.n, 0u);
  EXPECT_TRUE(t.oom);
  ftree_clear(&t);
  ASSERT_EQ(ftree_append(&t, FT_NONE, &d, 2), 0u);
  EXPECT_FALSE(t.oom);
  EXPECT_EQ(ftree_append(&t, FT_NONE, &d, 2), FT_NONE);  // a second root
  EXPECT_TRUE(t.oom);
  ftree_clear(&t);
  ASSERT_EQ(ftree_append(&t, FT_NONE, &d, 2), 0u);
  EXPECT_EQ(ftree_append(&t, 99, &d, 2), FT_NONE);
  EXPECT_TRUE(t.oom);
  EXPECT_EQ(t.n, 5u);
  EXPECT_TRUE(ftree_check(&t));

  t.oom = true;
  EXPECT_EQ(ftree_append(&t, 0, &d, 2), FT_NONE);
  EXPECT_EQ(t.n, 5u);

  ftree_free(&t);
  ftree_free(&d);

}

// The tree "(" + P + ")" with P = "{" + T + "}" and T = <1> over one leaf of
// `big` bytes. Records: 0 root, 1 "(", 2 P, 3 "{", 4 T, 5 the big leaf, 6 "}",
// 7 ")".
static void build_big_tail(ftree_t *t, const std::string &big) {

  uint32_t r = ftree_open(t, FT_NONE, 2, 0);
  ftree_leaf(t, r, 0, 0, "(", 1);
  uint32_t p = ftree_open(t, r, 1, 0);
  ftree_leaf(t, p, 0, 0, "{", 1);
  uint32_t c = ftree_open(t, p, 1, 1);
  ftree_leaf(t, c, 0, 0, big.data(), (uint32_t)big.size());
  ftree_close(t, c);
  ftree_leaf(t, p, 0, 0, "}", 1);
  ftree_close(t, p);
  ftree_leaf(t, r, 0, 0, ")", 1);
  ftree_close(t, r);

}

// The repeat copies the tail once. So the result keeps no dead value bytes:
// its value buffer holds only the bytes of its leaves, for any count.
TEST(FlatTreeTest, RepeatKeepsNoDeadBytes) {

  const std::string big(100000, 'x');
  ftree_t           t, out;
  ftree_init(&t);
  ftree_init(&out);
  build_big_tail(&t, big);
  ASSERT_TRUE(ftree_check(&t));

  for (uint32_t n : {0u, 1u, 4u, 10u}) {

    ASSERT_TRUE(ftree_repeat(&out, &t, 2, 4, n)) << n;
    EXPECT_TRUE(ftree_check(&out)) << n;
    const uint32_t copies = (1u << n) + 1;
    // Each copy of P has P, "{", and "}". The tail has T and its leaf.
    EXPECT_EQ(out.n, copies * 3 + 2) << n;
    EXPECT_EQ(out.vals_len, copies * 2 + big.size()) << n;
    EXPECT_EQ(to_string(&out),
              std::string(copies, '{') + big + std::string(copies, '}'))
        << n;

  }

  ftree_free(&out);
  ftree_free(&t);

}

TEST(FlatTreeTest, RepeatRejectsBadArguments) {

  ftree_t t, out;
  ftree_init(&t);
  ftree_init(&out);
  build_fixture(&t);  // record 2 has the subtree [2, 7)
  ASSERT_TRUE(ftree_repeat(&out, &t, 2, 4, 1));
  EXPECT_FALSE(ftree_repeat(&out, &t, 2, 2, 1));  // c is p
  EXPECT_EQ(out.n, 0u);
  EXPECT_FALSE(ftree_repeat(&out, &t, 2, 7, 1));  // c is after the subtree
  EXPECT_FALSE(ftree_repeat(&out, &t, 2, 1, 1));  // c is before p
  EXPECT_FALSE(ftree_repeat(&out, &t, 8, 9, 1));  // p is not in the tree
  EXPECT_FALSE(ftree_repeat(&out, &t, 2, 4, 32));
  EXPECT_FALSE(ftree_repeat(&t, &t, 2, 4, 1));  // out is t
  EXPECT_EQ(t.n, 8u);
  ftree_free(&out);
  ftree_free(&t);

}

// The node_t reference of ftree_repeat for a child at `offset` of `p`:
// `copies` copies of `p` without that child, each in the place of the child in
// the copy before, and a copy of the child at the bottom.
static node_t *ref_repeat(node_t *p, uint32_t offset, size_t copies) {

  node_t *bottom = node_clone(p->subnodes[offset]);
  for (size_t k = 0; k < copies; ++k) {

    node_t *copy = node_clone(p);
    node_free(copy->subnodes[offset]);
    node_set_subnode(copy, offset, bottom);
    bottom = copy;

  }

  return bottom;

}

TEST(FlatTreeTest, RepeatMatchesNodeRepeat) {

  srand(9);
  random_set_seed(9);
  ftree_t out;
  ftree_init(&out);
  int repeats = 0;

  for (int k = 0; k < 30; ++k) {

    ftree_t               t;
    node_t               *g = make_tree(&t, 500);
    std::vector<node_t *> pre = preorder(g);
    ASSERT_EQ(pre.size(), t.n);

    for (int r = 0; r < 5; ++r) {

      // A random node with children, and a random child of it
      uint32_t p = random_below(t.n);
      if (t.nodes[p].size == 1) continue;
      uint32_t offset = random_below(pre[p]->subnode_count);
      if (!pre[p]->subnodes[offset]) continue;
      uint32_t c = p + 1;
      for (uint32_t i = 0; i < offset; ++i)
        c += t.nodes[c].size;
      ASSERT_EQ(pre[c], pre[p]->subnodes[offset]);

      uint32_t n = random_below(4);
      ASSERT_TRUE(ftree_repeat(&out, &t, p, c, n));
      ++repeats;
      expect_same_as(&out, ref_repeat(pre[p], offset, (1u << n) + 1));

    }

    ftree_free(&t);
    node_free(g);

  }

  EXPECT_GT(repeats, 30);
  ftree_free(&out);

}

TEST(FlatTreeTest, CountOfFixture) {

  // types: records 0, 2, 4 have type 1; the others are terminals
  ftree_t t;
  ftree_init(&t);
  build_fixture(&t);
  uint32_t nt[8], re[8];
  ftree_count(&t, nt, re);
  const uint32_t want_nt[8] = {3, 0, 2, 0, 1, 0, 0, 0};
  const uint32_t want_re[8] = {2, 0, 1, 0, 0, 0, 0, 0};
  for (int i = 0; i < 8; ++i) {

    EXPECT_EQ(nt[i], want_nt[i]) << i;
    EXPECT_EQ(re[i], want_re[i]) << i;

  }

  uint32_t list[8];
  EXPECT_EQ(ftree_non_terminals(&t, list), 3u);
  EXPECT_EQ(list[0], 0u);
  EXPECT_EQ(list[1], 2u);
  EXPECT_EQ(list[2], 4u);
  EXPECT_EQ(ftree_recursion_edges(&t, list), 2u);
  EXPECT_EQ(list[0], 2u);
  EXPECT_EQ(list[1], 4u);

  ftree_free(&t);

}

TEST(FlatTreeTest, CountMatchesNodeGetSize) {

  srand(6);
  random_set_seed(6);
  for (int k = 0; k < 50; ++k) {

    ftree_t t;
    node_t *g = make_tree(&t, 1000);
    ASSERT_TRUE(node_get_size(g));
    ASSERT_GT(g->non_term_size, 0u);
    std::vector<node_t *> pre = preorder(g);
    std::vector<uint32_t> nt(t.n), re(t.n);
    ftree_count(&t, nt.data(), re.data());
    for (uint32_t i = 0; i < t.n; ++i) {

      ASSERT_EQ(nt[i], pre[i]->non_term_size) << k << " " << i;
      ASSERT_EQ(re[i], pre[i]->recursion_edge_size) << k << " " << i;

    }

    // tree_get_size gives the same counts
    tree_t *tree = tree_from_nodes(node_clone(g));
    ASSERT_NE(tree, nullptr);
    EXPECT_EQ(tree_get_size(tree), g->non_term_size);
    for (uint32_t i = 0; i < t.n; ++i) {

      ASSERT_EQ(tree->nt_size[i], nt[i]) << k << " " << i;
      ASSERT_EQ(tree->re_size[i], re[i]) << k << " " << i;

    }

    tree_free(tree);
    ftree_free(&t);
    node_free(g);

  }

}

TEST(FlatTreeTest, PicksMakeTheSameDrawsAsNodePicks) {

  if (!grammar_is_recursive()) GTEST_SKIP() << kNotRecursive;
  srand(7);
  int with_edges = 0;

  for (int k = 0; k < 50; ++k) {

    ftree_t t;
    node_t *g = make_tree(&t, 1000);
    ASSERT_TRUE(node_get_size(g));
    ASSERT_GT(g->non_term_size, 0u);
    std::vector<node_t *>                  pre = preorder(g);
    std::unordered_map<node_t *, uint32_t> index;
    for (uint32_t i = 0; i < pre.size(); ++i)
      index[pre[i]] = i;

    std::vector<uint32_t> nt(t.n), re(t.n);
    ftree_count(&t, nt.data(), re.data());
    if (re[0]) ++with_edges;

    // non-terminal picks
    random_set_seed(100 + k);
    std::vector<uint32_t> flat;
    for (int d = 0; d < 1000; ++d)
      flat.push_back(ftree_pick_non_term(&t, nt.data()));
    uint32_t flat_next = random_below(1000003);

    random_set_seed(100 + k);
    for (int d = 0; d < 1000; ++d) {

      node_t *n = node_pick_non_term_subnode(g);
      ASSERT_NE(n, nullptr);
      ASSERT_EQ(flat[d], index[n]) << k << " " << d;

    }

    EXPECT_EQ(flat_next, random_below(1000003));  // same number of draws

    // recursion edge picks
    random_set_seed(200 + k);
    std::vector<uint32_t> fp, fc;
    for (int d = 0; d < 1000; ++d) {

      uint32_t p = 7, c = 7;
      bool     ok = ftree_pick_recursion_edge(&t, re.data(), &p, &c);
      EXPECT_EQ(ok, re[0] != 0);
      if (!ok) {

        EXPECT_EQ(p, 7u);  // nothing is set
        EXPECT_EQ(c, 7u);

      }

      fp.push_back(p);
      fc.push_back(c);

    }

    flat_next = random_below(1000003);

    random_set_seed(200 + k);
    for (int d = 0; d < 1000; ++d) {

      edge_t e = node_pick_recursion_edge(g);
      if (!e.parent) {

        ASSERT_EQ(re[0], 0u);
        continue;

      }

      ASSERT_EQ(fp[d], index[e.parent]) << k << " " << d;
      ASSERT_EQ(fc[d], index[e.subnode]) << k << " " << d;
      ASSERT_EQ(t.nodes[fc[d]].parent, fp[d]);

    }

    EXPECT_EQ(flat_next, random_below(1000003));

    ftree_free(&t);
    node_free(g);

  }

  EXPECT_GT(with_edges, 5);

}

// A chain of `depth` nodes of one type, with a leaf at the end.
static void build_chain(ftree_t *t, uint32_t depth) {

  uint32_t parent = FT_NONE;
  for (uint32_t d = 0; d < depth; ++d)
    parent = ftree_open(t, parent, 1, 0);
  ASSERT_FALSE(t->oom);
  ASSERT_NE(ftree_leaf(t, parent, 0, 0, "x", 1), FT_NONE);
  for (uint32_t i = depth; i-- > 0;)
    ftree_close(t, i);

}

TEST(FlatTreeTest, PicksOnChainMatchNodePicks) {

  // The node_t walk is recursive, so compare on a shorter chain.
  const uint32_t depth = 2000;
  ftree_t        t;
  ftree_init(&t);
  build_chain(&t, depth);
  node_t *root = ftree_to_node(&t, 0);
  ASSERT_NE(root, nullptr);
  ASSERT_TRUE(node_get_size(root));
  std::vector<node_t *> pre = preorder(root);
  ASSERT_EQ(pre.size(), t.n);
  std::unordered_map<node_t *, uint32_t> index;
  for (uint32_t i = 0; i < pre.size(); ++i)
    index[pre[i]] = i;

  std::vector<uint32_t> nt(t.n), re(t.n);
  ftree_count(&t, nt.data(), re.data());
  EXPECT_EQ(nt[0], depth);
  EXPECT_EQ(re[0], depth - 1);

  random_set_seed(31);
  std::vector<uint32_t> flat, fp, fc;
  for (int k = 0; k < 500; ++k) {

    flat.push_back(ftree_pick_non_term(&t, nt.data()));
    uint32_t p = 0, c = 0;
    ASSERT_TRUE(ftree_pick_recursion_edge(&t, re.data(), &p, &c));
    fp.push_back(p);
    fc.push_back(c);

  }

  random_set_seed(31);
  for (int k = 0; k < 500; ++k) {

    node_t *n = node_pick_non_term_subnode(root);
    ASSERT_NE(n, nullptr);
    ASSERT_EQ(flat[k], index[n]) << k;
    edge_t e = node_pick_recursion_edge(root);
    ASSERT_NE(e.parent, nullptr);
    ASSERT_EQ(fp[k], index[e.parent]) << k;
    ASSERT_EQ(fc[k], index[e.subnode]) << k;

  }

  node_free(root);
  ftree_free(&t);

}

TEST(FlatTreeTest, PicksOnDeepChain) {

  // The flat picks use a loop, so a long chain needs no stack.
  const uint32_t depth = 100000;
  ftree_t        t;
  ftree_init(&t);
  build_chain(&t, depth);

  std::vector<uint32_t> nt(t.n), re(t.n);
  ftree_count(&t, nt.data(), re.data());
  EXPECT_EQ(nt[0], depth);
  EXPECT_EQ(re[0], depth - 1);

  random_set_seed(32);
  uint32_t deepest = 0;
  for (int k = 0; k < 200; ++k) {

    uint32_t i = ftree_pick_non_term(&t, nt.data());
    ASSERT_LT(i, depth);  // every node but the leaf
    ASSERT_NE(t.nodes[i].type, 0u);
    if (i > deepest) deepest = i;

    uint32_t p = 0, c = 0;
    ASSERT_TRUE(ftree_pick_recursion_edge(&t, re.data(), &p, &c));
    ASSERT_LT(c, depth);  // the leaf is not of the same type
    ASSERT_EQ(t.nodes[c].parent, p);
    ASSERT_EQ(p + 1, c);

  }

  EXPECT_GT(deepest, depth / 2);  // the picks reach deep nodes

  std::vector<uint32_t> list(t.n);
  EXPECT_EQ(ftree_non_terminals(&t, list.data()), depth);
  EXPECT_EQ(ftree_recursion_edges(&t, list.data()), depth - 1);
  ftree_free(&t);

}

TEST(FlatTreeTest, PicksOnTreesWithoutChoice) {

  ftree_t t;
  ftree_init(&t);
  EXPECT_EQ(ftree_pick_non_term(&t, nullptr), FT_NONE);  // empty
  uint32_t p, c;
  EXPECT_FALSE(ftree_pick_recursion_edge(&t, nullptr, &p, &c));

  // a root terminal has no non-terminal node
  ftree_leaf(&t, FT_NONE, 0, 0, "x", 1);
  uint32_t nt = 9, re = 9;
  ftree_count(&t, &nt, &re);
  EXPECT_EQ(nt, 0u);
  EXPECT_EQ(re, 0u);
  EXPECT_EQ(ftree_pick_non_term(&t, &nt), FT_NONE);
  EXPECT_EQ(ftree_non_terminals(&t, &p), 0u);
  EXPECT_EQ(ftree_recursion_edges(&t, &p), 0u);
  ftree_free(&t);

}

TEST(FlatTreeTest, TextEqualOnUnequalPairsMatchesNodeTextEqual) {

  srand(9);
  random_set_seed(9);
  int equal = 0, unequal = 0;

  for (int k = 0; k < 40; ++k) {

    ftree_t               t;
    node_t               *g = make_tree(&t, 500);
    std::vector<node_t *> pre = preorder(g);
    ASSERT_EQ(pre.size(), t.n);

    for (int r = 0; r < 200; ++r) {

      uint32_t i = random_below(t.n), j = random_below(t.n);
      bool     want = node_text_equal(pre[i], pre[j]);
      ASSERT_EQ(ftree_text_equal(&t, i, &t, j), want)
          << k << " " << i << " " << j;
      want ? ++equal : ++unequal;

    }

    ftree_free(&t);
    node_free(g);

  }

  EXPECT_GT(equal, 50);
  EXPECT_GT(unequal, 500);

  // Hand-made pairs: a value change, a prefix, and other split points.
  ftree_t a, b;
  ftree_init(&a);
  ftree_init(&b);
  uint32_t r = ftree_open(&a, FT_NONE, 1, 0);
  ftree_leaf(&a, r, 0, 0, "ab", 2);
  ftree_leaf(&a, r, 0, 0, "cd", 2);
  ftree_close(&a, r);
  const char *texts[][3] = {

      {"abcd", "", ""}, {"abce", "", ""}, {"abc", "", ""},  {"abcde", "", ""},
      {"a", "bc", "d"}, {"a", "bc", "x"}, {"", "abcd", ""}, {"", "", ""}};
  for (auto &tx : texts) {

    ftree_clear(&b);
    uint32_t s = ftree_open(&b, FT_NONE, 1, 0);
    for (const char *v : tx)
      ftree_leaf(&b, s, 0, 0, v, (uint32_t)strlen(v));
    ftree_close(&b, s);
    node_t *na = ftree_to_node(&a, 0);
    node_t *nb = ftree_to_node(&b, 0);
    ASSERT_NE(na, nullptr);
    ASSERT_NE(nb, nullptr);
    EXPECT_EQ(ftree_text_equal(&a, 0, &b, 0), node_text_equal(na, nb))
        << tx[0] << "|" << tx[1] << "|" << tx[2];
    EXPECT_EQ(ftree_text_equal(&b, 0, &a, 0), node_text_equal(nb, na));
    node_free(na);
    node_free(nb);

  }

  EXPECT_FALSE(ftree_text_equal(&a, 0, &b, 0));  // the last text is empty
  ftree_free(&a);
  ftree_free(&b);

}

TEST(FlatTreeTest, ListsMatchNodeLists) {

  srand(8);
  random_set_seed(8);
  for (int k = 0; k < 50; ++k) {

    ftree_t                                t;
    node_t                                *g = make_tree(&t, 1000);
    std::vector<node_t *>                  pre = preorder(g);
    std::unordered_map<node_t *, uint32_t> index;
    for (uint32_t i = 0; i < pre.size(); ++i)
      index[pre[i]] = i;

    // The node_t reference: the non-terminal nodes in pre-order, and each
    // node below the root with a parent of the same type
    std::vector<uint32_t> want_nt, want_child, want_parent;
    for (uint32_t i = 0; i < pre.size(); ++i) {

      if (pre[i]->id != 0) want_nt.push_back(i);
      if (i && pre[i]->parent->id == pre[i]->id) {

        want_child.push_back(i);
        want_parent.push_back(index[pre[i]->parent]);

      }

    }

    std::vector<uint32_t> out(t.n);
    uint32_t              n = ftree_non_terminals(&t, out.data());
    ASSERT_EQ(n, want_nt.size());
    for (uint32_t i = 0; i < n; ++i)
      ASSERT_EQ(out[i], want_nt[i]) << k << " " << i;

    n = ftree_recursion_edges(&t, out.data());
    ASSERT_EQ(n, want_child.size());
    for (uint32_t i = 0; i < n; ++i) {

      ASSERT_EQ(out[i], want_child[i]) << k << " " << i;
      ASSERT_EQ(t.nodes[out[i]].parent, want_parent[i]);

    }

    // The lists of a tree_t give the same indices in the same order
    tree_t *tree = tree_from_nodes(node_clone(g));
    ASSERT_NE(tree, nullptr);
    ASSERT_TRUE(tree_get_non_terminal_nodes(tree));
    ASSERT_TRUE(tree_get_recursion_edges(tree));
    ASSERT_EQ(tree_non_terminals_left(tree), want_nt.size());
    ASSERT_EQ(tree_recursion_edges_left(tree), want_child.size());
    for (uint32_t want : want_nt)
      ASSERT_EQ(tree_pop_non_terminal(tree), want);
    for (uint32_t want : want_child)
      ASSERT_EQ(tree_pop_recursion_edge(tree), want);
    EXPECT_EQ(tree_pop_non_terminal(tree), FT_NONE);
    EXPECT_EQ(tree_pop_recursion_edge(tree), FT_NONE);
    tree_free(tree);

    ftree_free(&t);
    node_free(g);

  }

}

// ---- tree files

static void put_varint(std::string &out, uint32_t v) {

  while (v >= 0x80) {

    out.push_back((char)(v | 0x80));
    v >>= 7;

  }

  out.push_back((char)v);

}

// The node_t reference of the tree file format 2. A NULL child is skipped.
static std::string serialize_node(const node_t *root) {

  std::string                 body;
  uint32_t                    count = 0;
  std::vector<const node_t *> stack{root};
  while (!stack.empty()) {

    const node_t *n = stack.back();
    stack.pop_back();
    ++count;
    uint32_t children = 0;
    for (uint32_t k = 0; n->id && k < n->subnode_count; ++k)
      children += n->subnodes[k] != nullptr;
    put_varint(body, n->id);
    if (n->id) {

      put_varint(body, n->rule_id == RULE_ID_UNKNOWN ? 0 : n->rule_id + 1);
      put_varint(body, children);

    }

    if (children == 0) {

      // A node with subnodes prints no value, so the file keeps none.
      uint32_t len = n->subnode_count ? 0 : n->val_len;
      put_varint(body, len);
      body.append((const char *)n->val_buf, len);

    }

    for (uint32_t k = n->subnode_count; k-- > 0;)
      if (n->subnodes[k]) stack.push_back(n->subnodes[k]);

  }

  std::string out("\x89GMT", 4);
  out.push_back((char)TREE_FILE_VERSION);
  put_varint(out, count);
  return out + body;

}

// The bytes of tree_serialize for a tree_t copy of a node_t tree
static std::string serialize_tree(const node_t *root) {

  tree_t *tree = tree_from_nodes(node_clone((node_t *)root));
  EXPECT_NE(tree, nullptr);
  if (!tree) return std::string();
  EXPECT_TRUE(tree_serialize(tree));
  std::string out((char *)tree->ser_buf, tree->ser_len);
  tree_free(tree);
  return out;

}

static std::string serialize_flat(const ftree_t *t) {

  uint8_t *buf = nullptr;
  size_t   size = 0, len = 0;
  EXPECT_TRUE(ftree_serialize(t, &buf, &size, &len));
  std::string s((char *)buf, len);
  free(buf);
  return s;

}

TEST(FlatTreeTest, SerializeMatchesTreeSerialize) {

  srand(2);
  random_set_seed(2);
  for (int k = 0; k < 50; ++k) {

    ftree_t t;
    node_t *g = make_tree(&t, 1000);
    ASSERT_NE(g, nullptr);
    EXPECT_EQ(serialize_flat(&t), serialize_node(g));
    EXPECT_EQ(serialize_tree(g), serialize_node(g));

    ftree_t back;
    ftree_init(&back);
    std::string bytes = serialize_flat(&t);
    ASSERT_TRUE(
        ftree_deserialize(&back, (const uint8_t *)bytes.data(), bytes.size()));
    EXPECT_TRUE(ftree_check(&back));
    EXPECT_TRUE(ftree_equal(&t, 0, &back, 0));

    // A used tree is cleared first.
    ASSERT_TRUE(
        ftree_deserialize(&back, (const uint8_t *)bytes.data(), bytes.size()));
    EXPECT_EQ(back.n, t.n);

    ftree_free(&back);
    ftree_free(&t);
    node_free(g);

  }

}

TEST(FlatTreeTest, SerializeLargeFieldsAndUnknownRule) {

  node_t *root = node_create_with_rule_id(300, 70000);
  node_init_subnodes(root, 131);
  std::string big(200, 'v');
  node_set_subnode(root, 0, node_create_with_val(0, big.data(), big.size()));
  for (uint32_t i = 1; i < 130; ++i)
    node_set_subnode(root, i, node_create_with_val(0, "x", 1));
  node_t *u = node_create_with_rule_id(5, RULE_ID_UNKNOWN);
  node_set_subnode(root, 130, u);

  ftree_t t;
  ftree_init(&t);
  ASSERT_TRUE(ftree_from_node(&t, root));
  std::string bytes = serialize_flat(&t);
  EXPECT_EQ(bytes, serialize_node(root));
  EXPECT_EQ(serialize_tree(root), bytes);

  ftree_t back;
  ftree_init(&back);
  ASSERT_TRUE(
      ftree_deserialize(&back, (const uint8_t *)bytes.data(), bytes.size()));
  EXPECT_TRUE(ftree_equal(&t, 0, &back, 0));
  EXPECT_EQ(back.nodes[0].rule, 70000u);
  EXPECT_EQ(back.nodes[back.n - 1].rule, RULE_ID_UNKNOWN);

  ftree_free(&back);
  ftree_free(&t);
  node_free(root);

}

TEST(FlatTreeTest, SerializeEmptyTree) {

  ftree_t t;
  ftree_init(&t);
  EXPECT_EQ(serialize_flat(&t), "");
  EXPECT_FALSE(ftree_deserialize(&t, (const uint8_t *)"", 0));
  EXPECT_EQ(t.n, 0u);

}

static void put_v1(std::string &out, uint32_t id, uint32_t rule, uint32_t count,
                   const std::string &val) {

  for (uint32_t v : {id, rule, count, (uint32_t)val.size()})
    for (int i = 0; i < 4; ++i)
      out.push_back((char)((v >> (8 * i)) & 0xFF));
  out += val;

}

TEST(FlatTreeTest, DeserializeFormatOne) {

  std::string data;
  put_v1(data, 1, RULE_ID_UNKNOWN, 2, "");
  put_v1(data, 0, 0, 0, "a");
  put_v1(data, 2, 3, 1, "dropped");  // a value on a node with children
  put_v1(data, 0, 0, 0, "\xc3\xa9");

  node_t *root = node_create_with_rule_id(1, RULE_ID_UNKNOWN);
  node_init_subnodes(root, 2);
  node_set_subnode(root, 0, node_create_with_val(0, "a", 1));
  node_t *mid = node_create_with_rule_id(2, 3);
  node_init_subnodes(mid, 1);
  node_set_subnode(mid, 0, node_create_with_val(0, "\xc3\xa9", 2));
  node_set_subnode(root, 1, mid);

  ftree_t want;
  ftree_init(&want);
  ASSERT_TRUE(ftree_from_node(&want, root));

  ftree_t t;
  ftree_init(&t);
  ASSERT_TRUE(ftree_deserialize(&t, (const uint8_t *)data.data(), data.size()));
  EXPECT_TRUE(ftree_check(&t));
  EXPECT_TRUE(ftree_equal(&t, 0, &want, 0));
  EXPECT_EQ(to_string(&t), "a\xc3\xa9");

  for (size_t cut = 0; cut < data.size(); ++cut) {

    EXPECT_FALSE(ftree_deserialize(&t, (const uint8_t *)data.data(), cut))
        << cut;
    EXPECT_EQ(t.n, 0u);
    EXPECT_TRUE(ftree_check(&t));

  }

  node_free(root);
  ftree_free(&want);
  ftree_free(&t);

}

TEST(FlatTreeTest, DeserializeRejectsTruncatedAndTrailing) {

  srand(3);
  random_set_seed(3);
  ftree_t     t;
  node_t     *g = make_tree(&t, 200);
  std::string good = serialize_flat(&t);

  ftree_t r;
  ftree_init(&r);
  for (size_t cut = 0; cut < good.size(); ++cut) {

    EXPECT_FALSE(ftree_deserialize(&r, (const uint8_t *)good.data(), cut))
        << cut;
    EXPECT_EQ(r.n, 0u);
    EXPECT_TRUE(ftree_check(&r));

  }

  std::string more = good + "x";
  EXPECT_FALSE(
      ftree_deserialize(&r, (const uint8_t *)more.data(), more.size()));
  EXPECT_EQ(r.n, 0u);

  ftree_free(&r);
  ftree_free(&t);
  node_free(g);

}

TEST(FlatTreeTest, SerializeDeepChain) {

  const uint32_t depth = 1000000;
  ftree_t        t;
  ftree_init(&t);
  uint32_t parent = FT_NONE;
  for (uint32_t d = 0; d < depth; ++d)
    parent = ftree_open(&t, parent, 1, 0);
  ASSERT_NE(ftree_leaf(&t, parent, 0, 0, "x", 1), FT_NONE);
  for (uint32_t i = depth; i-- > 0;)
    ftree_close(&t, i);

  uint8_t *buf = nullptr;
  size_t   size = 0, len = 0;
  ASSERT_TRUE(ftree_serialize(&t, &buf, &size, &len));

  ftree_t back;
  ftree_init(&back);
  ASSERT_TRUE(ftree_deserialize(&back, buf, len));
  EXPECT_TRUE(ftree_check(&back));
  EXPECT_EQ(back.n, depth + 1);
  EXPECT_TRUE(ftree_equal(&t, 0, &back, 0));

  free(buf);
  ftree_free(&back);
  ftree_free(&t);

}

TEST(FlatTreeTest, SingleNodeTreesMatchTreeSerialize) {

  // a root leaf, and a root non-terminal with no children
  node_t *roots[2] = {node_create_with_val(0, "abc", 3),
                      node_create_with_rule_id(7, 2)};
  for (node_t *root : roots) {

    ftree_t t;
    ftree_init(&t);
    ASSERT_TRUE(ftree_from_node(&t, root));
    ASSERT_EQ(t.n, 1u);

    std::string bytes = serialize_flat(&t);
    EXPECT_EQ(bytes, serialize_node(root));
    EXPECT_EQ(serialize_tree(root), bytes);

    ftree_t back;
    ftree_init(&back);
    ASSERT_TRUE(
        ftree_deserialize(&back, (const uint8_t *)bytes.data(), bytes.size()));
    EXPECT_TRUE(ftree_equal(&t, 0, &back, 0));

    ftree_free(&back);
    ftree_free(&t);
    node_free(root);

  }

}

TEST(FlatTreeTest, AppendRecordsUnderParent) {

  // A static tree in pre-order: a root of type 5 (rule 1) with the leaves "ab"
  // and "c". The parents are relative to the first record, and the value
  // offsets are relative to the value bytes.
  static const fnode_t recs[] = {{5, 1, 3, FT_NONE, 0, 0, 0},
                                 {0, 0, 1, 0, 0, 2, 0},
                                 {0, 0, 1, 0, 2, 1, 0}};
  static const uint8_t vals[] = {'a', 'b', 'c'};

  // As the root of an empty tree
  ftree_t e;
  ftree_init(&e);
  ASSERT_EQ(ftree_append_records(&e, FT_NONE, recs, 3, vals, 3), 0u);
  EXPECT_TRUE(ftree_check(&e));
  uint8_t *buf = nullptr;
  size_t   size = 0, len = 0;
  ASSERT_TRUE(ftree_to_buf(&e, &buf, &size, &len));
  EXPECT_EQ(std::string((char *)buf, len), "abc");

  // Under a parent, after a leaf, so that the parents and the value offsets
  // move
  ftree_t t;
  ftree_init(&t);
  uint32_t r = ftree_open(&t, FT_NONE, 1, 0);
  ASSERT_NE(r, FT_NONE);
  ftree_leaf(&t, r, 0, 0, "x", 1);
  uint32_t c = ftree_append_records(&t, r, recs, 3, vals, 3);
  ASSERT_EQ(c, 2u);
  ftree_close(&t, r);
  EXPECT_TRUE(ftree_check(&t));
  EXPECT_EQ(t.n, 5u);
  EXPECT_EQ(t.nodes[c].parent, r);
  EXPECT_EQ(t.nodes[c + 1].parent, c);
  EXPECT_EQ(t.nodes[c + 2].parent, c);
  EXPECT_TRUE(ftree_equal(&t, c, &e, 0));
  ASSERT_TRUE(ftree_to_buf(&t, &buf, &size, &len));
  EXPECT_EQ(std::string((char *)buf, len), "xabc");

  // A bad parent changes nothing and sets the flag, as in ftree_open
  const uint32_t n = t.n, nvals = t.vals_len;
  EXPECT_EQ(ftree_append_records(&t, FT_NONE, recs, 3, vals, 3), FT_NONE);
  EXPECT_TRUE(t.oom);
  t.oom = false;
  EXPECT_EQ(ftree_append_records(&t, t.n, recs, 3, vals, 3), FT_NONE);
  EXPECT_TRUE(t.oom);
  EXPECT_EQ(t.n, n);
  EXPECT_EQ(t.vals_len, nvals);

  // After a failure the builder writes nothing
  EXPECT_EQ(ftree_append_records(&t, r, recs, 3, vals, 3), FT_NONE);
  EXPECT_EQ(t.n, n);

  free(buf);
  ftree_free(&e);
  ftree_free(&t);

}

TEST(FlatTreeTest, GeneratorMinimalTreesAreValid) {

  // A limit of -1 is below the minimal length of every type (even a length of
  // 0), so each generator function takes one of its minimal trees, which the
  // generated code keeps as static records
  const size_t types = sizeof(node_min_lens) / sizeof(node_min_lens[0]);
  ftree_t      t;
  ftree_init(&t);
  for (uint32_t type = 1; type < types; ++type) {

    for (uint64_t seed = 0; seed < 32; ++seed) {

      random_set_seed(seed);
      ftree_clear(&t);
      int consumed = 0;
      ASSERT_EQ(gen_funcs[type](&t, FT_NONE, -1, &consumed, -1), 0u)
          << type << " " << seed;
      ASSERT_FALSE(t.oom);
      ASSERT_TRUE(ftree_check(&t)) << type << " " << seed;
      EXPECT_EQ(t.nodes[0].type, type);

    }

  }

  ftree_free(&t);

}
