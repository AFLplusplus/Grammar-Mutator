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

#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/stat.h>
#include <sys/mman.h>

#include "tree.h"
#include "chunk_store.h"
#include "utils.h"
#include "node_stack.h"
#include "tree_file_format.h"

#define TREE_BUF_PREALLOC_SIZE (64)

node_t *node_create(uint32_t id) {

  node_t *node = calloc(1, sizeof(node_t));
  if (!node) {

    perror("node_create (calloc)");
    return NULL;

  }

  node->id = id;
  node->recursion_edge_size = 0;
  if (id != 0) {  // "0" means the terminal node
    node->non_term_size = 1;

  }

  return node;

}

node_t *node_create_with_rule_id(uint32_t id, uint32_t rule_id) {

  node_t *node = node_create(id);
  if (!node) return NULL;
  node->rule_id = rule_id;
  return node;

}

node_t *node_create_with_val(uint32_t id, const void *val_buf, size_t val_len) {

  node_t *node = node_create_with_rule_id(id, 0);

  if (val_buf) node_set_val(node, val_buf, val_len);

  return node;

}

void node_init_subnodes(node_t *node, size_t n) {

  if (node == NULL) return;
  if (node->id == 0) return;  // terminal node should not have subnodes

  if (n == 0) {

    // clear subnode array
    if (node->subnodes) {

      free(node->subnodes);
      node->subnodes = NULL;

    }

    node->subnode_count = 0;
    return;

  }

  // TODO: do we need to free subnodes before reallocation?
  if (node->subnodes) {

    node->subnodes = realloc(node->subnodes, n * sizeof(node_t *));

  } else {

    node->subnodes = calloc(n, sizeof(node_t *));

  }

  if (!node->subnodes) {

    perror("node_init_subnodes (realloc or calloc)");
    return;

  }

  node->subnode_count = n;

}

void node_free(node_t *node) {

  if (!node) return;

  // This function cannot report an error. If the stack cannot grow, the
  // function leaks the subtrees that it cannot push. A leak is better than a
  // crash here.
  node_stack_t stack = {0};
  if (!node_stack_push(&stack, node, 0, 0)) {

    node->subnode_count = 0;
    if (node->val_buf) free(node->val_buf);
    if (node->subnodes) free(node->subnodes);
    free(node);
    return;

  }

  while (stack.len) {

    node = node_stack_pop(&stack).node;

    // `subnode` may be NULL due to parsing errors
    for (uint32_t i = 0; i < node->subnode_count; ++i) {

      // On a push failure, the subtree of `subnode` leaks.
      if (likely(node->subnodes[i]))
        (void)node_stack_push(&stack, node->subnodes[i], i, 0);

    }

    node->id = 0;
    node->rule_id = 0;
    node->recursion_edge_size = 0;
    node->non_term_size = 0;
    node->parent = NULL;
    node->subnode_count = 0;
    if (node->val_buf) free(node->val_buf);
    if (node->subnodes) free(node->subnodes);
    free(node);

  }

  node_stack_free(&stack);

}

void node_free_only_self(node_t *node) {

  // Pretend we don't have any subnodes so that node_free() frees only
  // this node and does not walk into its subtree
  node->subnode_count = 0;
  node_free(node);

}

void node_set_val(node_t *node, const void *val_buf, size_t val_len) {

  if (node == NULL) return;
  // TODO: the following line is necessary, but we need to update the polled
  //  string
  // if (node->id != 0) return;  // non-terminal node should not have a value
  if (val_len == 0) return;
  if (!val_buf) return;

  uint8_t *buf = maybe_grow(BUF_PARAMS(node, val), val_len);
  if (!buf) {

    perror("node_set_val (maybe_grow)");
    return;

  }

  node->val_len = val_len;
  memcpy(buf, val_buf, val_len);

}

void node_set_subnode(node_t *node, size_t i, node_t *subnode) {

  if (node == NULL) return;
  if (node->id == 0) return;  // terminal node should not have subnodes
  if (i >= node->subnode_count) return;
  if (!node->subnodes) return;

  node->subnodes[i] = subnode;
  if (subnode) subnode->parent = node;  // set the parent

  // Note that, this function does not update the `recursion_edge_size` and
  // `non_term_size`

}

node_t *node_clone(node_t *node) {

  if (!node) return NULL;

  node_t *root = node_create(node->id);
  if (!root) return NULL;
  node_stack_t stack = {0};
  if (!node_stack_push(&stack, node, 0, (size_t)root)) {

    node_free(root);
    return NULL;

  }

  while (stack.len) {

    node_frame_t f = node_stack_pop(&stack);
    node_t      *src = f.node;
    node_t      *dst = (node_t *)f.aux;

    dst->rule_id = src->rule_id;
    dst->recursion_edge_size = src->recursion_edge_size;
    dst->non_term_size = src->non_term_size;

    node_set_val(dst, src->val_buf, src->val_len);
    dst->val_len = src->val_len;

    if (src->subnode_count != 0) {

      node_init_subnodes(dst, src->subnode_count);
      // A NULL subnode stays NULL
      for (uint32_t i = src->subnode_count; i-- > 0;) {

        if (!src->subnodes[i]) continue;
        node_t *child = node_create(src->subnodes[i]->id);
        if (!child) goto fail;
        node_set_subnode(dst, i, child);
        if (!node_stack_push(&stack, src->subnodes[i], i, (size_t)child))
          goto fail;

      }

    }

  }

  node_stack_free(&stack);
  return root;

fail:
  // Free the partial copy. Its children are linked, so it is a valid tree.
  node_stack_free(&stack);
  node_free(root);
  return NULL;

}

bool node_equal(node_t *node_a, node_t *node_b) {

  if (node_a == node_b) return true;
  if (!node_a || !node_b) return false;

  // frames hold the first node; `aux` holds the second
  // If a push fails, the function answers "not equal".
  node_stack_t stack = {0};
  if (!node_stack_push(&stack, node_a, 0, (size_t)node_b)) return false;
  bool equal = true;

  while (equal && stack.len) {

    node_frame_t f = node_stack_pop(&stack);
    node_t      *a = f.node;
    node_t      *b = (node_t *)f.aux;

    if (a == b) continue;
    if (!a || !b || a->id != b->id || a->rule_id != b->rule_id ||
        a->val_len != b->val_len ||
        memcmp(a->val_buf, b->val_buf, a->val_len) != 0 ||
        a->subnode_count != b->subnode_count) {

      equal = false;
      break;

    }

    // Do not consider the parent node while comparing two nodes
    for (uint32_t i = 0; i < a->subnode_count; ++i) {

      if (!node_stack_push(&stack, a->subnodes[i], i, (size_t)b->subnodes[i])) {

        equal = false;
        break;

      }

    }

  }

  node_stack_free(&stack);
  return equal;

}

// The frames of a text walk on the C stack. A deeper walk moves to the heap.
#define TEXT_CURSOR_FRAMES 32

// A walk over the leaf bytes of one subtree, in output order
typedef struct {

  node_stack_t stack;
  node_frame_t frames[TEXT_CURSOR_FRAMES];
  node_t      *leaf;    // the current leaf, NULL at the end
  size_t       offset;  // the next byte of `leaf`
  bool         failed;  // a push failed

} text_cursor_t;

// Move to the next leaf with bytes. Set `leaf` to NULL at the end.
static void text_cursor_next(text_cursor_t *c) {

  c->leaf = NULL;
  c->offset = 0;
  while (c->stack.len) {

    node_t *node = node_stack_pop(&c->stack).node;
    if (node->subnode_count == 0) {

      if (node->val_len == 0) continue;
      c->leaf = node;
      return;

    }

    if (!node_stack_push_children(&c->stack, node, 0)) {

      c->failed = true;
      return;

    }

  }

}

bool node_text_equal(node_t *node_a, node_t *node_b) {

  if (node_a == node_b) return true;

  text_cursor_t a, b;
  a.leaf = b.leaf = NULL;
  a.offset = b.offset = 0;
  a.failed = b.failed = false;
  node_stack_init_on(&a.stack, a.frames, TEXT_CURSOR_FRAMES);
  node_stack_init_on(&b.stack, b.frames, TEXT_CURSOR_FRAMES);
  bool equal = false;
  if ((node_a && !node_stack_push(&a.stack, node_a, 0, 0)) ||
      (node_b && !node_stack_push(&b.stack, node_b, 0, 0)))
    goto out;

  text_cursor_next(&a);
  text_cursor_next(&b);
  while (!a.failed && !b.failed) {

    if (!a.leaf || !b.leaf) {

      equal = !a.leaf && !b.leaf;
      break;

    }

    size_t n = a.leaf->val_len - a.offset;
    if (b.leaf->val_len - b.offset < n) n = b.leaf->val_len - b.offset;
    if (memcmp((const uint8_t *)a.leaf->val_buf + a.offset,
               (const uint8_t *)b.leaf->val_buf + b.offset, n) != 0)
      break;

    a.offset += n;
    b.offset += n;
    if (a.offset == a.leaf->val_len) text_cursor_next(&a);
    if (b.offset == b.leaf->val_len) text_cursor_next(&b);

  }

out:
  node_stack_free(&a.stack);
  node_stack_free(&b.stack);
  return equal;

}

bool node_get_size(node_t *node) {

  if (node == NULL) return true;

  // Collect the nodes in pre-order. Their reverse has every child before its
  // parent. A terminal node (id 0) is a boundary.
  node_stack_t stack = {0};
  node_stack_t order = {0};
  node_t      *top = node;
  bool         ok = node_stack_push(&stack, node, 0, 0);

  while (ok && stack.len) {

    node_frame_t f = node_stack_pop(&stack);
    ok = node_stack_push(&order, f.node, 0, 0);
    if (!ok) break;
    if (f.node->id == 0) continue;
    ok = node_stack_push_children(&stack, f.node, 0);

  }

  if (!ok) {

    // Set the sizes of the top node to 0. Then the picks find no node, and the
    // random and splicing mutations return NULL. grammar_mutator_fuzz_steps
    // calls this function again and plans no mutation if it fails.
    top->non_term_size = 0;
    top->recursion_edge_size = 0;
    node_stack_free(&stack);
    node_stack_free(&order);
    return false;

  }

  while (order.len) {

    node = node_stack_pop(&order).node;
    if (node->id == 0) {

      node->non_term_size = 0;
      node->recursion_edge_size = 0;
      continue;

    }

    node->non_term_size = 1;
    node->recursion_edge_size = 0;

    for (uint32_t i = 0; i < node->subnode_count; ++i) {

      node_t *subnode = node->subnodes[i];
      if (unlikely(!subnode)) continue;

      if (node->id == subnode->id) ++node->recursion_edge_size;
      node->recursion_edge_size += subnode->recursion_edge_size;
      node->non_term_size += subnode->non_term_size;

    }

  }

  node_stack_free(&stack);
  node_stack_free(&order);
  return true;

}

bool node_replace_subnode(node_t *root, node_t *subnode, node_t *new_subnode) {

  if (!root || !subnode || !new_subnode) return false;
  if (subnode->id != new_subnode->id) return false;
  if (root != subnode->parent) return false;

  node_t *cur = NULL;
  for (uint32_t i = 0; i < root->subnode_count; ++i) {

    cur = root->subnodes[i];

    if (cur == subnode) {

      root->subnodes[i] = new_subnode;
      new_subnode->parent = root;

      // Detach `subnode` from the parent
      cur->parent = NULL;

      return true;

    }

  }

  return false;

}

node_t *node_pick_non_term_subnode(node_t *node) {

  if (!node) return NULL;

  // Descend one level per pass. Each level draws a new random number.
  while (1) {

    if (node->non_term_size == 0) return NULL;

    size_t prob = random_below(node->non_term_size);
    if (prob < 1) return node;
    prob -= 1;

    node_t *next = NULL;
    for (uint32_t i = 0; i < node->subnode_count; ++i) {

      node_t *subnode = node->subnodes[i];

      // `subnode` may be NULL due to parsing errors
      if (unlikely(!subnode)) continue;

      if (subnode->id == 0) continue;  // "0" means the terminal node

      if (prob < subnode->non_term_size) {

        next = subnode;
        break;

      }

      prob -= subnode->non_term_size;

    }

    // should not reach here when `next` is NULL
    if (!next) return NULL;
    node = next;

  }

}

edge_t node_pick_recursion_edge(node_t *node) {

  edge_t ret = {NULL, NULL, 0};

  while (node) {

    if (node->recursion_edge_size == 0) return ret;

    size_t  prob = random_below(node->recursion_edge_size);
    node_t *next = NULL;

    for (uint32_t i = 0; i < node->subnode_count; ++i) {

      node_t *subnode = node->subnodes[i];

      // `subnode` may be NULL due to parsing errors
      if (unlikely(!subnode)) continue;

      // "node -> subnode" is a recursion edge
      if (node->id == subnode->id) {

        if (prob < 1) {

          // select this edge
          ret.parent = node;
          ret.subnode = subnode;
          ret.subnode_offset = i;
          return ret;

        }

        prob -= 1;

      }

      // pick from this subnode
      if (prob < subnode->recursion_edge_size) {

        next = subnode;
        break;

      }

      prob -= subnode->recursion_edge_size;

    }

    // should not reach here when `next` is NULL
    node = next;

  }

  return ret;

}

// The child counts of the open nodes during a decode. The top is the node that
// gets the next child.
typedef struct {

  uint32_t *left;
  size_t    len, cap;

} open_counts_t;

static bool open_counts_push(open_counts_t *s, uint32_t n) {

  if (s->len == s->cap) {

    size_t    cap = s->cap ? s->cap * 2 : 64;
    uint32_t *left = realloc(s->left, cap * sizeof(uint32_t));
    if (!left) {

      perror("tree_file_decode (realloc)");
      return false;

    }

    s->left = left;
    s->cap = cap;

  }

  s->left[s->len++] = n;
  return true;

}

// Count one decoded node with `child_count` children. Return false if memory
// runs out. After the root, the tree is complete when no node stays open.
static bool open_counts_add(open_counts_t *s, uint32_t child_count) {

  if (s->len) --s->left[s->len - 1];
  if (child_count && !open_counts_push(s, child_count)) return false;
  while (s->len && s->left[s->len - 1] == 0)
    --s->len;
  return true;

}

static bool decode_format_one(const uint8_t *buf, size_t len, size_t *consumed,
                              tree_file_sink_t sink, void *ctx) {

  // id, rule_id, subnode_count, val_len
  const size_t  header = 4 * sizeof(uint32_t);
  size_t        pos = 0;
  open_counts_t open = {0};
  bool          ok = true;
  // The nodes that the child counts promise, the root included. Each takes at
  // least `header` bytes, so the data limits them, and so the allocations.
  uint64_t promised = 1;

  do {

    if (len - pos < header) {

      ok = false;
      break;

    }

    tree_file_node_t node;
    memcpy(&node.type, buf + pos, sizeof(uint32_t));
    memcpy(&node.rule_id, buf + pos + 4, sizeof(uint32_t));
    memcpy(&node.child_count, buf + pos + 8, sizeof(uint32_t));
    memcpy(&node.val_len, buf + pos + 12, sizeof(uint32_t));
    pos += header;

    // A corrupt length must not read past the data or allocate too much. Each
    // child needs at least `header` bytes. A leaf (id 0) has no children.
    if ((node.type == 0 && node.child_count) || node.val_len > len - pos ||
        node.child_count > (len - pos - node.val_len) / header) {

      ok = false;
      break;

    }

    node.val = buf + pos;
    pos += node.val_len;
    promised += node.child_count;
    if (promised > len / header) {

      ok = false;
      break;

    }

    ok = sink(ctx, &node) && open_counts_add(&open, node.child_count);

  } while (ok && open.len);

  free(open.left);
  if (ok) *consumed = pos;
  return ok;

}

static bool decode_format_two(const uint8_t *buf, size_t len, size_t *consumed,
                              tree_file_sink_t sink, void *ctx) {

  size_t   pos = sizeof(tree_file_mark);
  uint32_t count = 0;
  if (pos >= len || buf[pos++] != TREE_FILE_VERSION) return false;
  // Each node takes at least 2 bytes, so the data limits the node count
  if (!get_varint(buf, len, &pos, &count) || count == 0 ||
      count > (len - pos) / 2)
    return false;

  open_counts_t open = {0};
  uint32_t      read = 0;
  bool          ok = true;
  // The nodes that the child counts promise, the root included. They must fit
  // in the node count, which limits the allocations.
  uint64_t promised = 1;

  do {

    tree_file_node_t node = {0};
    uint32_t         rule = 0;
    bool             has_val = true;

    ok = read < count && get_varint(buf, len, &pos, &node.type);
    if (ok && node.type != 0) {

      ok = get_varint(buf, len, &pos, &rule) &&
           get_varint(buf, len, &pos, &node.child_count);
      node.rule_id = rule ? rule - 1 : RULE_ID_UNKNOWN;
      has_val = node.child_count == 0;

    }

    promised += node.child_count;
    ok = ok && promised <= count;
    if (ok && has_val) {

      ok = get_varint(buf, len, &pos, &node.val_len) &&
           node.val_len <= len - pos;
      node.val = buf + pos;
      if (ok) pos += node.val_len;

    }

    ok = ok && sink(ctx, &node) && open_counts_add(&open, node.child_count);
    ++read;

  } while (ok && open.len);

  free(open.left);

  // A format 2 tree uses all its bytes
  if (!ok || read != count || pos != len) return false;
  *consumed = pos;
  return true;

}

bool tree_file_decode(const uint8_t *buf, size_t len, size_t *consumed,
                      tree_file_sink_t sink, void *ctx) {

  if (!buf || !sink) return false;
  size_t used = 0;
  bool   ok = len >= sizeof(tree_file_mark) &&
                      !memcmp(buf, tree_file_mark, sizeof(tree_file_mark))
                  ? decode_format_two(buf, len, &used, sink, ctx)
                  : decode_format_one(buf, len, &used, sink, ctx);
  if (ok && consumed) *consumed = used;
  return ok;

}

tree_t *tree_create() {

  tree_t *tree = calloc(1, sizeof(tree_t));
  if (!tree) perror("tree_create (calloc)");
  return tree;

}

tree_t *tree_from_nodes(node_t *root) {

  if (!root) return NULL;

  tree_t *tree = tree_create();
  if (!tree || !ftree_from_node(&tree->ft, root)) {

    node_free(root);
    tree_free(tree);
    return NULL;

  }

  node_free(root);
  return tree;

}

// Free the counts and the lists of the walks (`nt_*` and `re_*`). They are
// separate arrays. A flat tree free does not release them.
static void tree_free_walks(tree_t *tree) {

  free(tree->nt_size);
  free(tree->re_size);
  free(tree->nt_list);
  free(tree->re_list);
  tree->nt_size = tree->re_size = NULL;
  tree->nt_list = tree->re_list = NULL;
  tree->nt_count = tree->nt_pos = 0;
  tree->re_count = tree->re_pos = 0;

}

void tree_free(tree_t *tree) {

  if (!tree) return;

  ftree_free(&tree->ft);
  tree_free_walks(tree);

  // data buf
  free(tree->data_buf);
  tree->data_buf = NULL;
  tree->data_size = 0;
  tree->data_len = 0;

  // ser buf
  free(tree->ser_buf);
  tree->ser_buf = NULL;
  tree->ser_size = 0;
  tree->ser_len = 0;

  free(tree);

}

bool tree_to_buf(tree_t *tree) {

  if (!tree) return false;

  maybe_grow(BUF_PARAMS(tree, data), TREE_BUF_PREALLOC_SIZE);
  if (!ftree_to_buf(&tree->ft, &tree->data_buf, &tree->data_size,
                    &tree->data_len)) {

    // Do not leave a short buffer that looks complete.
    tree->data_len = 0;
    return false;

  }

  return true;

}

bool tree_serialize(tree_t *tree) {

  if (!tree) return false;

  maybe_grow(BUF_PARAMS(tree, ser), TREE_BUF_PREALLOC_SIZE);
  if (!ftree_serialize(&tree->ft, &tree->ser_buf, &tree->ser_size,
                       &tree->ser_len)) {

    tree->ser_len = 0;
    return false;

  }

  return true;

}

tree_t *tree_deserialize(const uint8_t *data_buf, size_t data_size) {

  if (!data_buf) return NULL;

  tree_t *tree = tree_create();
  if (!tree) return NULL;
  if (!ftree_deserialize(&tree->ft, data_buf, data_size)) {

    tree_free(tree);
    return NULL;

  }

  return tree;

}

tree_t *tree_clone(tree_t *tree) {

  tree_t *new_tree = tree_create();
  if (!new_tree) return NULL;

  // Do not clone the data buffer, the counts, or the lists, as the cloned tree
  // is likely for mutations
  if (!ftree_clone(&new_tree->ft, &tree->ft)) {

    tree_free(new_tree);
    return NULL;

  }

  return new_tree;

}

tree_t *tree_replace(tree_t *tree, uint32_t i, const ftree_t *d, uint32_t j) {

  tree_t *out = tree_create();
  if (!out) return NULL;

  // At the root, the output is a copy of the donor subtree
  bool ok = i == 0 ? ftree_append(&out->ft, FT_NONE, d, j) != FT_NONE
                   : ftree_replace(&out->ft, &tree->ft, i, d, j);
  if (!ok) {

    tree_free(out);
    return NULL;

  }

  return out;

}

void tree_edit_init(tree_edit_t *e) {

  e->count = 0;
  for (int k = 0; k < TREE_EDIT_MAX; ++k)
    ftree_init(&e->scratch[k]);

}

void tree_edit_free(tree_edit_t *e) {

  for (int k = 0; k < TREE_EDIT_MAX; ++k)
    ftree_free(&e->scratch[k]);
  tree_edit_init(e);

}

void tree_edit_clear(tree_edit_t *e) {

  e->count = 0;

}

bool tree_edit_add(tree_edit_t *e, const tree_t *base, uint32_t node,
                   uint8_t donor, uint32_t root, uint8_t slot) {

  if (e->count >= TREE_EDIT_MAX || !base || node >= base->ft.n) return false;
  const fnode_t *nodes = base->ft.nodes;
  uint64_t       end = (uint64_t)node + nodes[node].size;

  // Subtree ranges in pre-order are nested or apart. So two of them overlap
  // only if one is in the other.
  uint32_t at = 0;
  for (uint32_t k = 0; k < e->count; ++k) {

    uint32_t other = e->repl[k].node;
    uint64_t other_end = (uint64_t)other + nodes[other].size;
    if (node < other_end && other < end) return false;
    if (other < node) at = k + 1;

  }

  memmove(&e->repl[at + 1], &e->repl[at],
          (e->count - at) * sizeof(tree_repl_t));
  e->repl[at] = (tree_repl_t){node, root, donor, slot};
  ++e->count;
  return true;

}

// Set `*from` and `*to` to the output byte range of the subtree of node `i` of
// `tree`. The range ends at the first byte of the next record after the
// subtree, or at the end of the bytes. Return false if a value is not in range.
// A tree whose byte offsets were never built has offsets of 0. Such offsets
// are in range, so this check does not find them. The caller must check that
// the offsets are valid (`cur_bytes_ok` in the mutator). A stronger check
// needs a pass over the tree.
static bool subtree_bytes(const tree_t *tree, uint32_t i, size_t *from,
                          size_t *to) {

  const ftree_t *t = &tree->ft;
  if (i >= t->n) return false;
  uint32_t next = i + t->nodes[i].size;
  *from = t->nodes[i].byte_off;
  *to = next < t->n ? t->nodes[next].byte_off : tree->data_len;
  return *from <= *to && *to <= tree->data_len;

}

// The donor bytes of one replacement: a byte range of the base (`*d_from`),
// the text of a store chunk, or the leaves of a scratch tree. Set `*mid` to
// their number. Return false if the donor is not in range.
static bool donor_size(const tree_t *base, const tree_edit_t *e,
                       const tree_repl_t *r, size_t *d_from, size_t *mid) {

  *d_from = 0;
  *mid = 0;
  if (r->donor == TREE_DONOR_CHUNK) {

    if (r->root >= chunk_store_count()) return false;
    *mid = chunk_store_text_len(r->root);
    return true;

  }

  if (r->donor == TREE_DONOR_BASE) {

    size_t d_to = 0;
    if (!subtree_bytes(base, r->root, d_from, &d_to)) return false;
    *mid = d_to - *d_from;
    return true;

  }

  if (r->donor != TREE_DONOR_SCRATCH || r->slot >= TREE_EDIT_MAX) return false;

  // Check the donor ranges here. The copy trusts them.
  const ftree_t *d = &e->scratch[r->slot];
  if (r->root >= d->n) return false;
  uint64_t end = (uint64_t)r->root + d->nodes[r->root].size;
  if (end > d->n) return false;
  for (uint32_t k = r->root; k < end; ++k) {

    if (d->nodes[k].size != 1) continue;
    if ((uint64_t)d->nodes[k].val_off + d->nodes[k].val_len > d->vals_len)
      return false;
    *mid += d->nodes[k].val_len;

  }

  return true;

}

bool tree_edit_bytes(const tree_t *base, const tree_edit_t *e, uint8_t **buf,
                     size_t *buf_size, size_t *len) {

  *len = 0;
  if (e->count > TREE_EDIT_MAX) return false;

  // The base range and the donor bytes of each replacement, in order
  size_t from[TREE_EDIT_MAX], to[TREE_EDIT_MAX], d_from[TREE_EDIT_MAX],
      mid[TREE_EDIT_MAX];
  size_t total = 0, done = 0;
  for (uint32_t k = 0; k < e->count; ++k) {

    const tree_repl_t *r = &e->repl[k];
    if (!subtree_bytes(base, r->node, &from[k], &to[k]) || from[k] < done ||
        !donor_size(base, e, r, &d_from[k], &mid[k]))
      return false;
    total += (from[k] - done) + mid[k];
    done = to[k];

  }

  total += base->data_len - done;
  if (!maybe_grow((void **)buf, buf_size, total ? total : 1)) {

    perror("tree edit output buffer (maybe_grow)");
    return false;

  }

  uint8_t *out = *buf;
  done = 0;
  for (uint32_t k = 0; k < e->count; ++k) {

    const tree_repl_t *r = &e->repl[k];
    if (from[k] > done) memcpy(out, base->data_buf + done, from[k] - done);
    out += from[k] - done;
    if (r->donor == TREE_DONOR_CHUNK) {

      if (!chunk_store_write_text(r->root, out)) {

        *len = 0;
        return false;

      }

    } else if (r->donor == TREE_DONOR_BASE) {

      if (mid[k]) memcpy(out, base->data_buf + d_from[k], mid[k]);

    } else {

      const ftree_t *d = &e->scratch[r->slot];
      uint8_t       *p = out;
      for (uint32_t i = r->root; i < r->root + d->nodes[r->root].size; ++i) {

        const fnode_t *f = &d->nodes[i];
        if (f->size != 1 || !f->val_len) continue;
        memcpy(p, d->vals + f->val_off, f->val_len);
        p += f->val_len;

      }

    }

    out += mid[k];
    done = to[k];

  }

  if (base->data_len > done)
    memcpy(out, base->data_buf + done, base->data_len - done);
  *len = total;
  return true;

}

// Set `*d` and `*j` to the donor tree and root of a replacement. A chunk
// donor is built into `chunk`. Return false if the donor is not in range or
// if memory runs out.
static bool donor_tree(tree_t *base, const tree_edit_t *e, const tree_repl_t *r,
                       ftree_t *chunk, const ftree_t **d, uint32_t *j) {

  switch (r->donor) {

    case TREE_DONOR_SCRATCH:
      if (r->slot >= TREE_EDIT_MAX || r->root >= e->scratch[r->slot].n)
        return false;
      *d = &e->scratch[r->slot];
      *j = r->root;
      return true;
    case TREE_DONOR_BASE:
      if (r->root >= base->ft.n) return false;
      *d = &base->ft;
      *j = r->root;
      return true;
    case TREE_DONOR_CHUNK:
      // Build the records of the chunk only now, for an output that AFL++
      // keeps
      if (r->root >= chunk_store_count()) return false;
      ftree_clear(chunk);
      if (!chunk_store_to_ftree(r->root, chunk)) return false;
      *d = chunk;
      *j = 0;
      return true;
    default:
      return false;

  }

}

tree_t *tree_edit_apply(tree_t *base, const tree_edit_t *e) {

  if (!e->count) return tree_clone(base);
  if (e->count > TREE_EDIT_MAX) return NULL;

  // The list must be sorted with no overlap, as tree_edit_add builds it: the
  // last-to-first pass needs the nodes of the earlier replacements to stay in
  // place
  for (uint32_t k = 0; k < e->count; ++k) {

    uint32_t node = e->repl[k].node;
    if (node >= base->ft.n) return NULL;
    if (k) {

      uint32_t prev = e->repl[k - 1].node;
      if ((uint64_t)prev + base->ft.nodes[prev].size > node) return NULL;

    }

  }

  ftree_t chunk;
  ftree_init(&chunk);
  const ftree_t *d;
  uint32_t       j;
  tree_t        *out = NULL;

  if (e->count == 1) {

    if (donor_tree(base, e, &e->repl[0], &chunk, &d, &j))
      out = tree_replace(base, e->repl[0].node, d, j);
    ftree_free(&chunk);
    return out;

  }

  // From the last replacement to the first, so that the nodes of the earlier
  // replacements keep their indexes. A list of two or more has no root.
  ftree_t buf[2];
  ftree_init(&buf[0]);
  ftree_init(&buf[1]);
  const ftree_t *cur = &base->ft;
  int            next = 0;
  for (uint32_t k = e->count; k-- > 0;) {

    const tree_repl_t *r = &e->repl[k];
    if (!donor_tree(base, e, r, &chunk, &d, &j)) goto fail;
    ftree_clear(&buf[next]);
    if (!ftree_replace(&buf[next], cur, r->node, d, j)) goto fail;
    cur = &buf[next];
    next ^= 1;

  }

  // Drop the value bytes of the replaced subtrees, which each ftree_replace
  // keeps
  if (!ftree_compact(&buf[next ^ 1])) goto fail;
  out = tree_create();
  if (!out) goto fail;
  ftree_free(&out->ft);
  out->ft = *cur;
  ftree_free(&buf[next]);
  ftree_free(&chunk);
  return out;

fail:
  ftree_free(&buf[0]);
  ftree_free(&buf[1]);
  ftree_free(&chunk);
  return NULL;

}

bool tree_equal(tree_t *tree_a, tree_t *tree_b) {

  if (tree_a == tree_b) return true;
  if (!tree_a || !tree_b) return false;
  if (!tree_a->ft.n || !tree_b->ft.n) return tree_a->ft.n == tree_b->ft.n;
  return ftree_equal(&tree_a->ft, 0, &tree_b->ft, 0);

}

// Make `*arr` an array of `n` entries. Keep the old array if it has the same
// size. Return false if memory runs out. `*arr` is then NULL.
static bool tree_array(uint32_t **arr, uint32_t n) {

  uint32_t *p = realloc(*arr, (n ? n : 1) * sizeof(uint32_t));
  if (!p) {

    perror("tree walk array (realloc)");
    free(*arr);
    *arr = NULL;
    return false;

  }

  *arr = p;
  return true;

}

size_t tree_get_size(tree_t *tree) {

  if (!tree) return 0;
  if (!tree_array(&tree->nt_size, tree->ft.n) ||
      !tree_array(&tree->re_size, tree->ft.n)) {

    // Without the counts, the picks find no node, and the random and splicing
    // mutations return NULL. grammar_mutator_fuzz_steps calls this function
    // again and plans no mutation if it fails.
    free(tree->nt_size);
    free(tree->re_size);
    tree->nt_size = tree->re_size = NULL;
    return 0;

  }

  ftree_count(&tree->ft, tree->nt_size, tree->re_size);
  return tree->ft.n ? tree->nt_size[0] : 0;

}

bool tree_get_recursion_edges(tree_t *tree) {

  if (!tree) return false;

  tree->re_count = tree->re_pos = 0;
  if (!tree_array(&tree->re_list, tree->ft.n)) return false;
  tree->re_count = ftree_recursion_edges(&tree->ft, tree->re_list);
  return true;

}

bool tree_get_non_terminal_nodes(tree_t *tree) {

  if (!tree) return false;

  tree->nt_count = tree->nt_pos = 0;
  if (!tree_array(&tree->nt_list, tree->ft.n)) return false;
  tree->nt_count = ftree_non_terminals(&tree->ft, tree->nt_list);
  return true;

}

uint32_t tree_pop_non_terminal(tree_t *tree) {

  if (tree->nt_pos >= tree->nt_count) return FT_NONE;
  return tree->nt_list[tree->nt_pos++];

}

uint32_t tree_pop_recursion_edge(tree_t *tree) {

  if (tree->re_pos >= tree->re_count) return FT_NONE;
  return tree->re_list[tree->re_pos++];

}

uint32_t tree_non_terminals_left(const tree_t *tree) {

  return tree->nt_count - tree->nt_pos;

}

uint32_t tree_recursion_edges_left(const tree_t *tree) {

  return tree->re_count - tree->re_pos;

}

tree_t *read_tree_from_file(const char *filename) {

  tree_t *tree = NULL;

  // Read the corresponding serialized tree from file
  int fd = open(filename, O_RDONLY);
  if (unlikely(fd < 0)) return NULL;  // may not exist

  struct stat info;
  if (unlikely(fstat(fd, &info) != 0)) {

    // error, no file info
    perror("Cannot get file information");
    close(fd);
    return NULL;

  }

  // An empty tree file holds no tree. Do not map 0 bytes.
  size_t tree_file_size = info.st_size;
  if (tree_file_size == 0) {

    close(fd);
    return NULL;

  }

  uint8_t *tree_buf = (uint8_t *)mmap(0, tree_file_size, PROT_READ | PROT_WRITE,
                                      MAP_PRIVATE, fd, 0);
  if (unlikely(tree_buf == MAP_FAILED)) {

    perror("Cannot map the tree file to the memory");
    close(fd);
    return NULL;

  }

  close(fd);

  // Deserialize the data to recover the tree. A failure sets no errno, so do
  // not use perror.
  tree = tree_deserialize(tree_buf, tree_file_size);
  munmap(tree_buf, tree_file_size);
  if (unlikely(!tree)) {

    fprintf(stderr, "Cannot deserialize the tree file %s\n", filename);
    return NULL;

  }

  return tree;

}

tree_t *tree_from_buf(const uint8_t *data_buf, size_t data_size) {

  return tree_parse(data_buf, data_size, NULL, NULL);

}

tree_t *load_tree_from_test_case(const char *filename) {

  return load_tree_from_test_case_ex(filename, NULL, NULL);

}

/* If the code cannot open or read the file, it returns NULL and leaves
  "*status" as it is. The caller sets "*status" to PARSE_OK before the call.
  So NULL with PARSE_OK means "not read". The caller must not remember such
  an entry as rejected. */
tree_t *load_tree_from_test_case_ex(const char     *filename,
                                    parse_budget_t *budget,
                                    parse_status_t *status) {

  // Read the corresponding test case from file
  int fd = open(filename, O_RDONLY);
  if (unlikely(fd < 0)) return NULL;  // may not exist

  struct stat info;
  if (unlikely(fstat(fd, &info) != 0)) {

    // error, no file info
    perror("Cannot get file information");
    close(fd);
    return NULL;

  }

  tree_t *tree = load_tree_from_fd_ex(fd, info.st_size, budget, status);
  close(fd);
  return tree;

}

tree_t *load_tree_from_fd_ex(int fd, size_t file_size, parse_budget_t *budget,
                             parse_status_t *status) {

  if (file_size == 0) {

    // Do not map an empty file. Parse an empty buffer.
    static const uint8_t empty = 0;
    return tree_parse(&empty, 0, budget, status);

  }

  uint8_t *buf =
      (uint8_t *)mmap(0, file_size, PROT_READ | PROT_WRITE, MAP_PRIVATE, fd, 0);
  if (unlikely(buf == MAP_FAILED)) {

    perror("Cannot map the test case file to the memory");
    return NULL;

  }

  // Parse the data to build the tree
  tree_t *tree = tree_parse(buf, file_size, budget, status);
  munmap(buf, file_size);
  return tree;

}

// Write `len` bytes of `buf` to a new file. On an error, print a message,
// remove the incomplete file, and return false. `who` names the caller in the
// messages.
static bool write_whole_file(const char *filename, const uint8_t *buf,
                             size_t len, const char *who) {

  int fd = open(filename, O_WRONLY | O_CREAT | O_TRUNC, 0600);
  if (unlikely(fd < 0)) {

    fprintf(stderr, "Unable to create the file %s (%s): %s\n", filename, who,
            strerror(errno));
    return false;

  }

  ssize_t ret = write(fd, buf, len);
  int     err = errno;
  bool    ok = ret >= 0 && (size_t)ret == len;
  if (close(fd) != 0 && ok) {

    err = errno;
    ok = false;

  }

  if (unlikely(!ok)) {

    if (ret >= 0 && (size_t)ret != len)
      fprintf(stderr, "Short write to the file %s (%s)\n", filename, who);
    else
      fprintf(stderr, "Unable to write the file %s (%s): %s\n", filename, who,
              strerror(err));
    unlink(filename);
    return false;

  }

  return true;

}

bool write_tree_to_file(tree_t *tree, const char *filename) {

  // Serialize the tree. Without memory for it, leave no tree file.
  if (!tree_serialize(tree)) {

    fprintf(
        stderr,
        "Unable to serialize the tree: out of memory (write_tree_to_file)\n");
    unlink(filename);  // no old file of another tree stays
    return false;

  }

  return write_whole_file(filename, tree->ser_buf, tree->ser_len,
                          "write_tree_to_file");

}

bool dump_tree_to_test_case(tree_t *tree, const char *filename) {

  // Unparse the tree. Without memory for it, leave no test case file.
  if (!tree_to_buf(tree)) {

    fprintf(stderr,
            "Unable to unparse the tree: out of memory "
            "(dump_tree_to_test_case)\n");
    unlink(filename);  // no old file of another tree stays
    return false;

  }

  return write_whole_file(filename, tree->data_buf, tree->data_len,
                          "dump_tree_to_test_case");

}
