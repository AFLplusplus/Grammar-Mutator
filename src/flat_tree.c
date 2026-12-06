#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "flat_tree.h"
#include "tree.h"
#include "node_stack.h"
#include "tree_file_format.h"
#include "utils.h"

// The largest number of records. The index FT_NONE is not a record.
#define FT_MAX_NODES ((uint64_t)FT_NONE - 1)

void ftree_init(ftree_t *t) {

  memset(t, 0, sizeof(*t));

}

void ftree_free(ftree_t *t) {

  free(t->nodes);
  free(t->vals);
  ftree_init(t);

}

void ftree_clear(ftree_t *t) {

  t->n = 0;
  t->vals_len = 0;
  t->oom = false;

}

// Make room for the total of `nodes` records and `vals` value bytes. Return
// false if this is too much or if memory runs out. Do not set `oom` here.
static bool ftree_grow(ftree_t *t, uint64_t nodes, uint64_t vals) {

  if (nodes > FT_MAX_NODES || vals > UINT32_MAX) return false;

  if (nodes > t->cap) {

    uint64_t cap = (uint64_t)t->cap * 2;
    if (cap < nodes) cap = nodes;
    if (cap < 16) cap = 16;
    if (cap > FT_MAX_NODES) cap = FT_MAX_NODES;
    // On a 32-bit host, the byte size can be larger than SIZE_MAX.
    if (cap > SIZE_MAX / sizeof(fnode_t)) return false;
    fnode_t *p = realloc(t->nodes, (size_t)cap * sizeof(fnode_t));
    if (!p) {

      perror("flat tree records (realloc)");
      return false;

    }

    t->nodes = p;
    t->cap = (uint32_t)cap;

  }

  if (vals > t->vals_cap) {

    uint64_t cap = (uint64_t)t->vals_cap * 2;
    if (cap < vals) cap = vals;
    if (cap < 64) cap = 64;
    if (cap > UINT32_MAX) cap = UINT32_MAX;
    uint8_t *p = realloc(t->vals, (size_t)cap);
    if (!p) {

      perror("flat tree values (realloc)");
      return false;

    }

    t->vals = p;
    t->vals_cap = (uint32_t)cap;

  }

  return true;

}

bool ftree_reserve(ftree_t *t, uint32_t nodes, uint32_t val_bytes) {

  return ftree_grow(t, (uint64_t)t->n + nodes,
                    (uint64_t)t->vals_len + val_bytes);

}

// Add one record. Return its index or FT_NONE.
static uint32_t ftree_add(ftree_t *t, uint32_t parent, uint32_t type,
                          uint32_t rule, const void *val, uint32_t len) {

  if (t->oom) return FT_NONE;
  if (parent == FT_NONE ? t->n != 0 : parent >= t->n) {

    t->oom = true;
    return FT_NONE;

  }

  if (!ftree_grow(t, (uint64_t)t->n + 1, (uint64_t)t->vals_len + len)) {

    t->oom = true;
    return FT_NONE;

  }

  uint32_t i = t->n++;
  fnode_t *f = &t->nodes[i];
  f->type = type;
  f->rule = rule;
  f->size = 1;
  f->parent = parent;
  f->val_off = t->vals_len;
  f->val_len = len;
  f->byte_off = 0;
  if (len) memcpy(t->vals + t->vals_len, val, len);
  t->vals_len += len;
  return i;

}

uint32_t ftree_open(ftree_t *t, uint32_t parent, uint32_t type, uint32_t rule) {

  return ftree_add(t, parent, type, rule, NULL, 0);

}

uint32_t ftree_leaf(ftree_t *t, uint32_t parent, uint32_t type, uint32_t rule,
                    const void *val, uint32_t len) {

  return ftree_add(t, parent, type, rule, val, len);

}

void ftree_close(ftree_t *t, uint32_t i) {

  if (i == FT_NONE || t->oom || i >= t->n) return;
  t->nodes[i].size = t->n - i;

}

bool ftree_clone(ftree_t *dst, const ftree_t *src) {

  fnode_t *nodes = NULL;
  uint8_t *vals = NULL;

  if (dst == src) return false;

  if (src->n) {

    nodes = malloc((size_t)src->n * sizeof(fnode_t));
    if (!nodes) {

      perror("flat tree clone (malloc)");
      return false;

    }

    memcpy(nodes, src->nodes, (size_t)src->n * sizeof(fnode_t));

  }

  if (src->vals_len) {

    vals = malloc(src->vals_len);
    if (!vals) {

      perror("flat tree clone (malloc)");
      free(nodes);
      return false;

    }

    memcpy(vals, src->vals, src->vals_len);

  }

  ftree_free(dst);
  dst->nodes = nodes;
  dst->n = dst->cap = src->n;
  dst->vals = vals;
  dst->vals_len = dst->vals_cap = src->vals_len;
  dst->oom = src->oom;
  return true;

}

bool ftree_to_buf(ftree_t *t, uint8_t **buf, size_t *buf_size, size_t *len) {

  *len = 0;

  size_t total = 0;
  for (uint32_t i = 0; i < t->n; ++i)
    if (t->nodes[i].size == 1) total += t->nodes[i].val_len;

  if (!maybe_grow((void **)buf, buf_size, total)) {

    perror("flat tree output buffer (maybe_grow)");
    return false;

  }

  size_t pos = 0;
  for (uint32_t i = 0; i < t->n; ++i) {

    fnode_t *f = &t->nodes[i];
    f->byte_off = (uint32_t)pos;
    if (f->size == 1 && f->val_len) {

      memcpy(*buf + pos, t->vals + f->val_off, f->val_len);
      pos += f->val_len;

    }

  }

  *len = pos;
  return true;

}

bool ftree_check(const ftree_t *t) {

  if (t->n > t->cap || t->vals_len > t->vals_cap) return false;
  if (t->n == 0) return true;

  if (t->nodes[0].size != t->n || t->nodes[0].parent != FT_NONE) return false;

  for (uint32_t p = 0; p < t->n; ++p) {

    const fnode_t *f = &t->nodes[p];
    if (f->size == 0 || (uint64_t)p + f->size > t->n) return false;

    if (f->size == 1) {

      if ((uint64_t)f->val_off + f->val_len > t->vals_len) return false;

    } else {

      if (f->type == 0 || f->val_len != 0) return false;

      // The children must follow each other and fill the subtree exactly.
      uint64_t c = (uint64_t)p + 1;
      uint64_t end = (uint64_t)p + f->size;
      while (c < end) {

        if (t->nodes[c].parent != p || t->nodes[c].size == 0) return false;
        c += t->nodes[c].size;

      }

      if (c != end) return false;

    }

  }

  return true;

}

bool ftree_from_node(ftree_t *t, const node_t *root) {

  if (t->n != 0) return false;
  if (!root) return true;

  const uint32_t vals_start = t->vals_len;
  node_stack_t   stack = {0};
  bool           ok = node_stack_push(&stack, (node_t *)root, 0, FT_NONE);

  while (ok && stack.len) {

    node_frame_t f = node_stack_pop(&stack);
    node_t      *node = f.node;
    uint32_t     parent = (uint32_t)f.aux;

    uint32_t children = 0;
    for (uint32_t k = 0; k < node->subnode_count; ++k)
      if (node->subnodes[k]) ++children;

    uint32_t i;
    if (children == 0) {

      // A node with only NULL children has no bytes in node_t either.
      uint32_t len = node->subnode_count == 0 ? node->val_len : 0;
      i = ftree_leaf(t, parent, node->id, node->rule_id, node->val_buf, len);
      ok = i != FT_NONE;

    } else {

      i = ftree_open(t, parent, node->id, node->rule_id);
      ok = i != FT_NONE && node_stack_push_children(&stack, node, i);

    }

  }

  node_stack_free(&stack);

  if (!ok) {

    t->n = 0;
    t->vals_len = vals_start;
    return false;

  }

  // The records are in pre-order, so a child has a larger index than its
  // parent. Add the sizes from the end.
  for (uint32_t i = t->n; i-- > 1;)
    t->nodes[t->nodes[i].parent].size += t->nodes[i].size;

  return true;

}

node_t *ftree_to_node(const ftree_t *t, uint32_t i) {

  const uint32_t sz = t->nodes[i].size;
  node_t       **ptrs = calloc(sz, sizeof(node_t *));
  uint32_t      *fill = calloc(sz, sizeof(uint32_t));
  node_t        *root = NULL;
  bool           ok = ptrs && fill;

  for (uint32_t k = 0; ok && k < sz; ++k) {

    const fnode_t *f = &t->nodes[i + k];
    node_t        *node;

    if (f->size == 1 && f->val_len)
      node = node_create_with_val(f->type, t->vals + f->val_off, f->val_len);
    else
      node = node_create(f->type);
    if (!node) {

      ok = false;
      break;

    }

    node->rule_id = f->rule;
    ptrs[k] = node;

    if (f->size > 1) {

      uint32_t count = 0;
      for (uint32_t c = k + 1; c < k + f->size; c += t->nodes[i + c].size)
        ++count;
      node_init_subnodes(node, count);
      if (node->subnode_count != count) ok = false;

    }

    // Attach at once, so that the root owns the node if a later step fails.
    if (k == 0) {

      root = node;

    } else {

      uint32_t p = f->parent - i;
      node_set_subnode(ptrs[p], fill[p]++, node);

    }

  }

  free(ptrs);
  free(fill);

  if (!ok) {

    // Every created node hangs under the root. So this frees all of them.
    node_free(root);
    return NULL;

  }

  return root;

}

bool ftree_equal(const ftree_t *a, uint32_t i, const ftree_t *b, uint32_t j) {

  if (a == b && i == j) return true;
  if (a->nodes[i].size != b->nodes[j].size) return false;

  for (uint32_t k = 0; k < a->nodes[i].size; ++k) {

    const fnode_t *x = &a->nodes[i + k];
    const fnode_t *y = &b->nodes[j + k];
    if (x->type != y->type || x->rule != y->rule || x->size != y->size ||
        x->val_len != y->val_len)
      return false;
    if (x->val_len &&
        memcmp(a->vals + x->val_off, b->vals + y->val_off, x->val_len) != 0)
      return false;

  }

  return true;

}

// A cursor over the leaf values of a subtree.
typedef struct {

  const ftree_t *t;
  uint32_t       next;  // the next record to look at
  uint32_t       end;
  const uint8_t *cur;  // the rest of the current value
  uint32_t       left;

} ft_cursor_t;

static void ft_cursor_next(ft_cursor_t *c) {

  while (c->left == 0 && c->next < c->end) {

    const fnode_t *f = &c->t->nodes[c->next++];
    if (f->size == 1) {

      c->cur = c->t->vals + f->val_off;
      c->left = f->val_len;

    }

  }

}

bool ftree_text_equal(const ftree_t *a, uint32_t i, const ftree_t *b,
                      uint32_t j) {

  if (a == b && i == j) return true;

  ft_cursor_t x = {a, i, i + a->nodes[i].size, NULL, 0};
  ft_cursor_t y = {b, j, j + b->nodes[j].size, NULL, 0};

  for (;;) {

    ft_cursor_next(&x);
    ft_cursor_next(&y);
    if (!x.left || !y.left) return !x.left && !y.left;

    uint32_t n = x.left < y.left ? x.left : y.left;
    if (memcmp(x.cur, y.cur, n) != 0) return false;
    x.cur += n;
    x.left -= n;
    y.cur += n;
    y.left -= n;

  }

}

bool ftree_replace(ftree_t *out, const ftree_t *t, uint32_t i, const ftree_t *d,
                   uint32_t j) {

  if (out == t || out == d) return false;

  ftree_clear(out);

  const uint32_t old_size = t->nodes[i].size;
  const uint32_t new_size = d->nodes[j].size;
  const uint32_t suffix = i + old_size;  // the first record after the subtree

  // The value bytes of the donor leaves
  uint64_t donor_vals = 0;
  for (uint32_t k = j; k < j + new_size; ++k)
    if (d->nodes[k].size == 1) donor_vals += d->nodes[k].val_len;

  uint64_t total = (uint64_t)t->n - old_size + new_size;
  if (total > FT_MAX_NODES || donor_vals > UINT32_MAX) return false;
  if (!ftree_grow(out, total, (uint64_t)t->vals_len + donor_vals)) return false;

  fnode_t *o = out->nodes;

  // Prefix, then the donor copy, then the suffix.
  memcpy(o, t->nodes, (size_t)i * sizeof(fnode_t));
  if (t->vals_len) memcpy(out->vals, t->vals, t->vals_len);
  out->vals_len = t->vals_len;

  for (uint32_t k = 0; k < new_size; ++k) {

    const fnode_t *src = &d->nodes[j + k];
    fnode_t       *dst = &o[i + k];
    *dst = *src;
    dst->parent = k == 0 ? t->nodes[i].parent : src->parent - j + i;
    if (src->size == 1) {

      dst->val_off = out->vals_len;
      if (src->val_len)
        memcpy(out->vals + out->vals_len, d->vals + src->val_off, src->val_len);
      out->vals_len += src->val_len;

    }

  }

  const uint32_t new_suffix = i + new_size;
  memcpy(o + new_suffix, t->nodes + suffix,
         (size_t)(t->n - suffix) * sizeof(fnode_t));
  for (uint32_t k = new_suffix; k < total; ++k)
    if (o[k].parent != FT_NONE && o[k].parent >= suffix)
      o[k].parent = o[k].parent - suffix + new_suffix;

  // The ancestors of the replaced subtree change their sizes.
  for (uint32_t a = t->nodes[i].parent; a != FT_NONE; a = o[a].parent)
    o[a].size = o[a].size - old_size + new_size;

  out->n = (uint32_t)total;
  return true;

}

bool ftree_compact(ftree_t *t) {

  uint64_t live = 0;
  for (uint32_t i = 0; i < t->n; ++i)
    if (t->nodes[i].size == 1) live += t->nodes[i].val_len;
  if (live == t->vals_len) return true;  // no byte to drop

  uint8_t *vals = malloc(live ? (size_t)live : 1);
  if (!vals) {

    perror("flat tree compact (malloc)");
    return false;

  }

  // A node with children gets the offset of the next value and no bytes
  uint32_t pos = 0;
  for (uint32_t i = 0; i < t->n; ++i) {

    fnode_t *f = &t->nodes[i];
    if (f->size == 1 && f->val_len) {

      memcpy(vals + pos, t->vals + f->val_off, f->val_len);
      f->val_off = pos;
      pos += f->val_len;

    } else {

      f->val_off = pos;

    }

  }

  free(t->vals);
  t->vals = vals;
  t->vals_len = t->vals_cap = pos;
  return true;

}

uint32_t ftree_append(ftree_t *t, uint32_t parent, const ftree_t *d,
                      uint32_t j) {

  if (t->oom || t == d) return FT_NONE;
  if (parent == FT_NONE ? t->n != 0 : parent >= t->n) {

    t->oom = true;
    return FT_NONE;

  }

  const uint32_t size = d->nodes[j].size;
  uint64_t       vals = 0;
  for (uint32_t k = j; k < j + size; ++k)
    if (d->nodes[k].size == 1) vals += d->nodes[k].val_len;

  if (!ftree_grow(t, (uint64_t)t->n + size, (uint64_t)t->vals_len + vals)) {

    t->oom = true;
    return FT_NONE;

  }

  const uint32_t base = t->n;
  for (uint32_t k = 0; k < size; ++k) {

    const fnode_t *src = &d->nodes[j + k];
    fnode_t       *dst = &t->nodes[base + k];
    *dst = *src;
    dst->byte_off = 0;
    dst->parent = k == 0 ? parent : src->parent - j + base;
    if (src->size == 1) {

      dst->val_off = t->vals_len;
      if (src->val_len)
        memcpy(t->vals + t->vals_len, d->vals + src->val_off, src->val_len);
      t->vals_len += src->val_len;

    }

  }

  t->n += size;
  return base;

}

// Copy the subtree at `p` of `t` to the empty tree `out`, with the subtree at
// its descendant `c` replaced by one leaf with no value (the type and rule of
// `c`). Only the bytes of the other leaves are copied. Return false if memory
// runs out.
static bool ft_copy_part(ftree_t *out, const ftree_t *t, uint32_t p,
                         uint32_t c) {

  const uint32_t end = p + t->nodes[p].size;
  const uint32_t cut = t->nodes[c].size - 1;  // the records that go

  uint64_t vals = 0;
  for (uint32_t k = p; k < end; k += k == c ? cut + 1 : 1)
    if (k != c && t->nodes[k].size == 1) vals += t->nodes[k].val_len;
  if (!ftree_grow(out, (uint64_t)t->nodes[p].size - cut, vals)) return false;

  // A record after the subtree at `c` moves `cut` places to the front. No
  // parent is in that subtree.
  uint32_t i = 0;
  for (uint32_t k = p; k < end; ++i) {

    const fnode_t *src = &t->nodes[k];
    fnode_t       *dst = &out->nodes[i];
    *dst = *src;
    dst->byte_off = 0;
    if (k == p)
      dst->parent = FT_NONE;
    else
      dst->parent = src->parent - p - (src->parent > c ? cut : 0);

    if (k == c) {

      dst->size = 1;
      dst->val_off = out->vals_len;
      dst->val_len = 0;
      k += cut + 1;
      continue;

    }

    // An ancestor of `c` loses the records that go
    if (k < c && k + src->size > c) dst->size = src->size - cut;
    if (src->size == 1) {

      dst->val_off = out->vals_len;
      if (src->val_len)
        memcpy(out->vals + out->vals_len, t->vals + src->val_off, src->val_len);
      out->vals_len += src->val_len;

    }

    ++k;

  }

  out->n = i;
  return true;

}

bool ftree_repeat(ftree_t *out, const ftree_t *t, uint32_t p, uint32_t c,
                  uint32_t n) {

  if (out == t) return false;
  ftree_clear(out);
  if (p >= t->n || c <= p || c >= p + t->nodes[p].size || n > 31) return false;

  // `part` is the subtree at `p` with a placeholder leaf in the place of the
  // subtree at `c`. Each copy of `part` puts `tail` records before its
  // placeholder. So in `chain`, which holds `copies` nested copies of `part`,
  // the bottom placeholder is at `copies * tail`. A chain with its bottom
  // placeholder replaced by a copy of itself has twice the copies. The
  // placeholder has no bytes, so no copy keeps dead bytes, and the subtree at
  // `c` is copied once, at the end.
  const uint32_t tail = c - p;
  ftree_t        part, chain, next;
  ftree_init(&part);
  ftree_init(&chain);
  ftree_init(&next);
  bool     ok = ft_copy_part(&part, t, p, c) && ftree_clone(&chain, &part);
  uint32_t copies = 1;
  for (uint32_t k = 0; ok && k < n; ++k) {

    ok = ftree_replace(&next, &chain, copies * tail, &chain, 0);
    ftree_t swap = chain;
    chain = next;
    next = swap;
    copies *= 2;

  }

  // One more copy on top, then the subtree at `c` in place of the bottom
  // placeholder
  ok = ok && ftree_replace(&next, &part, tail, &chain, 0) &&
       ftree_replace(out, &next, (copies + 1) * tail, t, c);
  ftree_free(&part);
  ftree_free(&chain);
  ftree_free(&next);
  if (!ok) ftree_clear(out);
  return ok;

}

void ftree_count(const ftree_t *t, uint32_t *nt, uint32_t *re) {

  for (uint32_t i = 0; i < t->n; ++i) {

    nt[i] = t->nodes[i].type != 0;
    re[i] = 0;

  }

  // A child has a larger index than its parent. So the children are final
  // when the loop reaches the parent.
  for (uint32_t i = t->n; i-- > 1;) {

    uint32_t p = t->nodes[i].parent;
    nt[p] += nt[i];
    re[p] += re[i] + (t->nodes[p].type == t->nodes[i].type);

  }

}

uint32_t ftree_pick_non_term(const ftree_t *t, const uint32_t *nt) {

  if (t->n == 0) return FT_NONE;

  uint32_t node = 0;
  while (1) {

    if (nt[node] == 0) return FT_NONE;

    uint32_t prob = random_below(nt[node]);
    if (prob < 1) return node;
    prob -= 1;

    uint32_t       next = FT_NONE;
    const uint32_t end = node + t->nodes[node].size;
    for (uint32_t c = node + 1; c < end; c += t->nodes[c].size) {

      if (t->nodes[c].type == 0) continue;
      if (prob < nt[c]) {

        next = c;
        break;

      }

      prob -= nt[c];

    }

    if (next == FT_NONE) return FT_NONE;
    node = next;

  }

}

bool ftree_pick_recursion_edge(const ftree_t *t, const uint32_t *re,
                               uint32_t *parent, uint32_t *child) {

  if (t->n == 0) return false;

  uint32_t node = 0;
  while (1) {

    if (re[node] == 0) return false;

    uint32_t       prob = random_below(re[node]);
    uint32_t       next = FT_NONE;
    const uint32_t end = node + t->nodes[node].size;

    for (uint32_t c = node + 1; c < end; c += t->nodes[c].size) {

      if (t->nodes[node].type == t->nodes[c].type) {

        if (prob < 1) {

          *parent = node;
          *child = c;
          return true;

        }

        prob -= 1;

      }

      if (prob < re[c]) {

        next = c;
        break;

      }

      prob -= re[c];

    }

    if (next == FT_NONE) return false;
    node = next;

  }

}

uint32_t ftree_non_terminals(const ftree_t *t, uint32_t *out) {

  uint32_t n = 0;
  for (uint32_t i = 0; i < t->n; ++i)
    if (t->nodes[i].type != 0) out[n++] = i;
  return n;

}

uint32_t ftree_recursion_edges(const ftree_t *t, uint32_t *child) {

  uint32_t n = 0;
  for (uint32_t i = 1; i < t->n; ++i)
    if (t->nodes[t->nodes[i].parent].type == t->nodes[i].type) child[n++] = i;
  return n;

}

// The number of direct children of record `i`
static uint32_t ft_child_count(const ftree_t *t, uint32_t i) {

  uint32_t       count = 0;
  const uint32_t end = i + t->nodes[i].size;
  for (uint32_t c = i + 1; c < end; c += t->nodes[c].size)
    ++count;
  return count;

}

bool ftree_serialize(const ftree_t *t, uint8_t **buf, size_t *buf_size,
                     size_t *len) {

  *len = 0;
  if (t->n == 0) return true;

  // The first pass finds the size. The second pass writes the bytes.
  size_t total = 0;
  for (uint32_t i = 0; i < t->n; ++i) {

    const fnode_t *f = &t->nodes[i];
    total += varint_len(f->type);
    if (f->type) {

      uint32_t rule = f->rule == RULE_ID_UNKNOWN ? 0 : f->rule + 1;
      total += varint_len(rule) + varint_len(ft_child_count(t, i));

    }

    if (f->size == 1) total += varint_len(f->val_len) + f->val_len;

  }

  size_t header = sizeof(tree_file_mark) + 1 + varint_len(t->n);
  if (!maybe_grow((void **)buf, buf_size, header + total)) {

    perror("flat tree serialization buffer (maybe_grow)");
    return false;

  }

  uint8_t *p = *buf;
  memcpy(p, tree_file_mark, sizeof(tree_file_mark));
  p += sizeof(tree_file_mark);
  *p++ = TREE_FILE_VERSION;
  p = put_varint(p, t->n);

  for (uint32_t i = 0; i < t->n; ++i) {

    const fnode_t *f = &t->nodes[i];
    p = put_varint(p, f->type);
    if (f->type) {

      p = put_varint(p, f->rule == RULE_ID_UNKNOWN ? 0 : f->rule + 1);
      p = put_varint(p, ft_child_count(t, i));

    }

    if (f->size == 1) {

      p = put_varint(p, f->val_len);
      if (f->val_len) memcpy(p, t->vals + f->val_off, f->val_len);
      p += f->val_len;

    }

  }

  *len = (size_t)(p - *buf);
  return true;

}

// An open node and the number of children that it still waits for
typedef struct {

  uint32_t index;
  uint32_t left;

} ft_open_t;

typedef struct {

  ftree_t   *t;
  ft_open_t *open;
  size_t     len, cap;
  uint32_t   base;  // the parent of the root

} ft_sink_t;

static bool ft_sink_add(void *ctx, const tree_file_node_t *in) {

  ft_sink_t *s = ctx;
  ftree_t   *t = s->t;
  uint32_t   parent = s->len ? s->open[s->len - 1].index : s->base;
  uint32_t   i;

  // A node with children has no value in a flat tree. So drop it.
  if (in->child_count == 0)
    i = ftree_leaf(t, parent, in->type, in->rule_id, in->val, in->val_len);
  else
    i = ftree_open(t, parent, in->type, in->rule_id);
  if (i == FT_NONE) return false;

  if (s->len) --s->open[s->len - 1].left;

  if (in->child_count) {

    if (s->len == s->cap) {

      size_t     cap = s->cap ? s->cap * 2 : 64;
      ft_open_t *p = realloc(s->open, cap * sizeof(ft_open_t));
      if (!p) {

        perror("flat tree file stack (realloc)");
        t->oom = true;
        return false;

      }

      s->open = p;
      s->cap = cap;

    }

    s->open[s->len++] = (ft_open_t){i, in->child_count};

  }

  // Close each node that has all its children.
  while (s->len && s->open[s->len - 1].left == 0) {

    ftree_close(t, s->open[s->len - 1].index);
    --s->len;

  }

  return true;

}

bool ftree_deserialize(ftree_t *t, const uint8_t *buf, size_t len) {

  ftree_clear(t);

  ft_sink_t s = {t, NULL, 0, 0, FT_NONE};
  bool      ok = tree_file_decode(buf, len, NULL, ft_sink_add, &s) && !t->oom &&
                 s.len == 0 && t->n != 0;
  free(s.open);

  if (!ok) ftree_clear(t);
  return ok;

}

uint32_t ftree_append_records(ftree_t *t, uint32_t parent, const fnode_t *recs,
                              uint32_t n, const uint8_t *vals,
                              uint32_t vals_len) {

  if (t->oom || !n) return FT_NONE;
  if (parent == FT_NONE ? t->n != 0 : parent >= t->n) {

    t->oom = true;
    return FT_NONE;

  }

  if (!ftree_reserve(t, n, vals_len)) {

    t->oom = true;
    return FT_NONE;

  }

  // One copy of the records and one of the values, then move the parents
  // and the value offsets
  const uint32_t base = t->n, vbase = t->vals_len;
  fnode_t       *dst = t->nodes + base;
  memcpy(dst, recs, (size_t)n * sizeof(fnode_t));
  dst[0].parent = parent;
  for (uint32_t k = 0; k < n; ++k) {

    if (k) dst[k].parent += base;
    dst[k].val_off += vbase;
    dst[k].byte_off = 0;

  }

  if (vals_len) memcpy(t->vals + vbase, vals, vals_len);
  t->n += n;
  t->vals_len += vals_len;
  return base;

}
