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
#include "utils.h"
#include "node_stack.h"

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

edge_t node_get_parent_edge(node_t *node) {

  edge_t ret = {NULL, NULL, 0};
  if (!node) return ret;
  if (!node->parent) return ret;

  ret.parent = node->parent;
  ret.subnode = node;

  node_t *parent = node->parent;
  for (uint32_t i = 0; i < parent->subnode_count; ++i) {

    if (node == parent->subnodes[i]) {

      ret.subnode_offset = i;
      break;

    }

  }

  return ret;

}

bool _node_to_buf(tree_t *tree, node_t *node) {

  if (!tree || !node) return true;

  node_stack_t stack = {0};
  bool         ok = node_stack_push(&stack, node, 0, 0);

  while (ok && stack.len) {

    node = node_stack_pop(&stack).node;

    // dump `val` if this is a leaf node
    if (node->subnode_count == 0) {

      if (node->val_len == 0) continue;

      size_t   data_len = tree->data_len;
      uint8_t *data_buf =
          maybe_grow(BUF_PARAMS(tree, data), data_len + node->val_len);
      if (!data_buf) {

        perror("tree output buffer allocation (maybe_grow)");
        ok = false;
        break;

      }

      memcpy(data_buf + data_len, node->val_buf, node->val_len);
      tree->data_len += node->val_len;
      continue;

    }

    ok = node_stack_push_children(&stack, node, 0);

  }

  node_stack_free(&stack);
  return ok;

}

bool _node_get_recursion_edges(tree_t *tree, node_t *node) {

  if (!tree || !node) return true;

  // Visit the nodes in pre-order; the edge of a node comes with the node.
  // If an allocation fails, the walk stops and returns false. The list is then
  // short, and the caller must not use it.
  node_stack_t stack = {0};
  bool         ok = node_stack_push(&stack, node, 0, 0);
  node_t      *root = node;

  while (ok && stack.len) {

    node_frame_t f = node_stack_pop(&stack);
    node = f.node;

    if (node != root && node->parent && node->parent->id == node->id) {

      edge_t *edge = malloc(sizeof(edge_t));
      if (!edge || !list_append(tree->recursion_edge_list, edge)) {

        free(edge);
        ok = false;
        break;

      }

      edge->parent = node->parent;
      edge->subnode = node;
      edge->subnode_offset = f.idx;

    }

    ok = node_stack_push_children(&stack, node, 0);

  }

  node_stack_free(&stack);
  return ok;

}

bool _node_get_non_terminal_nodes(tree_t *tree, node_t *node) {

  if (!tree || !node) return true;

  // If an allocation fails, the walk stops and returns false. The list is then
  // short, and the caller must not use it.
  node_stack_t stack = {0};
  bool         ok = node_stack_push(&stack, node, 0, 0);

  while (ok && stack.len) {

    node = node_stack_pop(&stack).node;
    if (node->id == 0) continue;

    ok = list_append(tree->non_terminal_node_list, node) != NULL &&
         node_stack_push_children(&stack, node, 0);

  }

  node_stack_free(&stack);
  return ok;

}

// The mark at the start of a tree file of format 2 and later. A format 1 file
// starts with the type of the root, a small number, so it never has this mark.
static const uint8_t tree_file_mark[4] = {0x89, 'G', 'M', 'T'};

// The number of bytes of an unsigned LEB128 varint
static size_t varint_len(uint32_t v) {

  size_t n = 1;
  while (v >= 0x80) {

    v >>= 7;
    ++n;

  }

  return n;

}

static uint8_t *put_varint(uint8_t *p, uint32_t v) {

  while (v >= 0x80) {

    *p++ = (uint8_t)(v | 0x80);
    v >>= 7;

  }

  *p++ = (uint8_t)v;
  return p;

}

// Read an unsigned LEB128 varint of at most 5 bytes. Return false at the end of
// the data, and for a 6th byte or a value above 32 bits.
static bool get_varint(const uint8_t *buf, size_t len, size_t *pos,
                       uint32_t *out) {

  uint32_t v = 0;
  for (int i = 0; i < 5; ++i) {

    if (*pos >= len) return false;
    uint8_t b = buf[(*pos)++];
    if (i == 4 && b > 0x0F) return false;
    v |= (uint32_t)(b & 0x7F) << (7 * i);
    if (!(b & 0x80)) {

      *out = v;
      return true;

    }

  }

  return false;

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

// The sink that builds `node_t` nodes. Each frame is an open node and the
// index of its next child.
typedef struct {

  node_t      *root;
  node_stack_t open;

} node_sink_t;

static bool node_sink_add(void *ctx, const tree_file_node_t *in) {

  node_sink_t *s = ctx;
  node_t      *node = node_create_with_rule_id(in->type, in->rule_id);
  if (!node) return false;
  if (in->val_len) {

    node_set_val(node, in->val, in->val_len);
    if (node->val_len != in->val_len) {

      node_free(node);
      return false;

    }

  }

  if (in->child_count) {

    node_init_subnodes(node, in->child_count);
    if (!node->subnodes) {

      node_free(node);
      return false;

    }

  }

  if (!s->root) {

    s->root = node;

  } else {

    node_frame_t *top = &s->open.items[s->open.len - 1];
    node_set_subnode(top->node, top->idx++, node);

  }

  if (in->child_count && !node_stack_push(&s->open, node, 0, 0)) return false;
  while (s->open.len && s->open.items[s->open.len - 1].idx ==
                            s->open.items[s->open.len - 1].node->subnode_count)
    --s->open.len;
  return true;

}

node_t *_node_deserialize(const uint8_t *data_buf, size_t data_size,
                          size_t *consumed_size) {

  // Decode from the offset in `*consumed_size`, as the callers expect
  size_t start = consumed_size ? *consumed_size : 0;
  if (!data_buf || start > data_size) return NULL;
  node_sink_t sink = {0};
  size_t      used = 0;
  bool        ok = tree_file_decode(data_buf + start, data_size - start, &used,
                                    node_sink_add, &sink);
  node_stack_free(&sink.open);
  if (!ok) {

    // The children that the decode did not reach are NULL
    node_free(sink.root);
    return NULL;

  }

  if (consumed_size) *consumed_size += used;
  return sink.root;

}

// Write the tree in format 2. Two walks: the first finds the size, the second
// writes the bytes.
static bool _node_serialize(tree_t *tree, node_t *root) {

  if (!tree || !root) return true;

  size_t total = 0, count = 0;
  for (int pass = 0; pass < 2; ++pass) {

    uint8_t *p = NULL;
    if (pass == 1) {

      size_t header = sizeof(tree_file_mark) + 1 + varint_len((uint32_t)count);
      uint8_t *ser_buf = maybe_grow(BUF_PARAMS(tree, ser), header + total);
      if (!ser_buf) {

        perror("tree serialization buffer allocation (maybe_grow)");
        return false;

      }

      p = ser_buf;
      memcpy(p, tree_file_mark, sizeof(tree_file_mark));
      p += sizeof(tree_file_mark);
      *p++ = TREE_FILE_VERSION;
      p = put_varint(p, (uint32_t)count);

    }

    node_stack_t stack = {0};
    bool         ok = node_stack_push(&stack, root, 0, 0);
    while (ok && stack.len) {

      node_t *node = node_stack_pop(&stack).node;
      // A child can be NULL after a parse error. The file has only the
      // children that exist.
      uint32_t children = 0;
      for (uint32_t i = 0; node->id && i < node->subnode_count; ++i)
        children += node->subnodes[i] != NULL;
      uint32_t rule = node->rule_id == RULE_ID_UNKNOWN ? 0 : node->rule_id + 1;
      bool     has_val = children == 0;
      // A node with subnodes prints no value, so the file keeps none.
      uint32_t val_len = node->subnode_count ? 0 : node->val_len;
      if (pass == 0) {

        total += varint_len(node->id);
        if (node->id) total += varint_len(rule) + varint_len(children);
        if (has_val) total += varint_len(val_len) + val_len;
        ++count;

      } else {

        p = put_varint(p, node->id);
        if (node->id) {

          p = put_varint(p, rule);
          p = put_varint(p, children);

        }

        if (has_val) {

          p = put_varint(p, val_len);
          if (val_len) memcpy(p, node->val_buf, val_len);
          p += val_len;

        }

      }

      ok = node_stack_push_children(&stack, node, 0);

    }

    node_stack_free(&stack);
    if (!ok) return false;
    if (pass == 1) tree->ser_len = p - tree->ser_buf;

  }

  return true;

}

inline tree_t *tree_create() {

  return calloc(1, sizeof(tree_t));

}

void tree_free(tree_t *tree) {

  if (!tree) return;

  // root node
  node_free(tree->root);
  tree->root = NULL;

  // data buf
  if (tree->data_buf) {

    free(tree->data_buf);
    tree->data_buf = NULL;
    tree->data_size = 0;
    tree->data_len = 0;

  }

  // ser buf
  if (tree->ser_buf) {

    free(tree->ser_buf);
    tree->ser_buf = NULL;
    tree->ser_size = 0;
    tree->ser_len = 0;

  }

  // non-ternimal node list
  if (tree->non_terminal_node_list) {

    // no need to free the data for each node
    list_free(tree->non_terminal_node_list);
    tree->non_terminal_node_list = NULL;

  }

  // recursion edge list
  if (tree->recursion_edge_list) {

    list_free_with_data_free_func(tree->recursion_edge_list, free);
    tree->recursion_edge_list = NULL;

  }

  free(tree);

}

bool tree_to_buf(tree_t *tree) {

  if (!tree) return false;

  maybe_grow(BUF_PARAMS(tree, data), TREE_BUF_PREALLOC_SIZE);
  tree->data_len = 0;

  if (!_node_to_buf(tree, tree->root)) {

    // Do not leave a short buffer that looks complete.
    tree->data_len = 0;
    return false;

  }

  return true;

}

bool tree_serialize(tree_t *tree) {

  if (!tree) return false;

  maybe_grow(BUF_PARAMS(tree, ser), TREE_BUF_PREALLOC_SIZE);
  tree->ser_len = 0;

  if (!_node_serialize(tree, tree->root)) {

    tree->ser_len = 0;
    return false;

  }

  return true;

}

tree_t *tree_deserialize(const uint8_t *data_buf, size_t data_size) {

  size_t  consumed_size = 0;
  node_t *root = _node_deserialize(data_buf, data_size, &consumed_size);
  if (!root) return NULL;
  if (consumed_size > data_size) {

    node_free(root);
    return NULL;

  }

  tree_t *tree = tree_create();
  tree->root = root;
  return tree;

}

tree_t *tree_clone(tree_t *tree) {

  tree_t *new_tree = tree_create();
  new_tree->root = node_clone(tree->root);
  if (tree->root && !new_tree->root) {

    tree_free(new_tree);
    return NULL;

  }

  // Do not clone the data buffer, as the cloned tree is likely for mutations
  new_tree->data_buf = NULL;
  new_tree->data_size = 0;
  new_tree->data_len = 0;

  return new_tree;

}

inline bool tree_equal(tree_t *tree_a, tree_t *tree_b) {

  if (tree_a == tree_b) return true;
  if (!tree_a || !tree_b) return false;
  return node_equal(tree_a->root, tree_b->root);

}

inline size_t tree_get_size(tree_t *tree) {

  if (tree->root->id == 0) return 0;
  if (!node_get_size(tree->root)) return 0;
  return tree->root->non_term_size;

}

bool tree_get_recursion_edges(tree_t *tree) {

  if (!tree) return false;

  if (tree->recursion_edge_list)
    list_free_with_data_free_func(tree->recursion_edge_list, free);
  tree->recursion_edge_list = list_create();
  if (!tree->recursion_edge_list) return false;

  if (_node_get_recursion_edges(tree, tree->root)) return true;

  // Leave an empty list, so that no caller uses a short one
  list_free_with_data_free_func(tree->recursion_edge_list, free);
  tree->recursion_edge_list = list_create();
  return false;

}

bool tree_get_non_terminal_nodes(tree_t *tree) {

  if (!tree) return false;

  if (tree->non_terminal_node_list) list_free(tree->non_terminal_node_list);
  tree->non_terminal_node_list = list_create();
  if (!tree->non_terminal_node_list) return false;

  if (_node_get_non_terminal_nodes(tree, tree->root)) return true;

  // Leave an empty list, so that no caller uses a short one
  list_free(tree->non_terminal_node_list);
  tree->non_terminal_node_list = list_create();
  return false;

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

  tree_t *tree = NULL;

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

  size_t file_size = info.st_size;
  if (file_size == 0) {

    // Do not map an empty file. Parse an empty buffer.
    close(fd);
    static const uint8_t empty = 0;
    return tree_parse(&empty, 0, budget, status);

  }

  uint8_t *buf =
      (uint8_t *)mmap(0, file_size, PROT_READ | PROT_WRITE, MAP_PRIVATE, fd, 0);
  if (unlikely(buf == MAP_FAILED)) {

    perror("Cannot map the test case file to the memory");
    close(fd);
    return NULL;

  }

  close(fd);

  // Parse the data to build the tree
  tree = tree_parse(buf, file_size, budget, status);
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
