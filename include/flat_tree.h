#ifndef __FLAT_TREE_H__
#define __FLAT_TREE_H__

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {

#endif

// The node_t tree of tree.h. tree.h includes this file, so it cannot be
// included here. This typedef is the same as the one in tree.h.
typedef struct tree_node node_t;

// A flat tree keeps all nodes in one array, in pre-order. A node has the
// records of its subtree right after it. So the subtree of node `i` is the
// index range [i, i + size). All leaf values are in one byte buffer.

// The parent of the root. A failed builder call also gives this index.
#define FT_NONE UINT32_MAX

// One node record. Only a node with no children (size == 1) has a value. A
// terminal node has type 0.
typedef struct {

  uint32_t type;      // node type
  uint32_t rule;      // rule id
  uint32_t size;      // the number of records in the subtree, with this one
  uint32_t parent;    // index of the parent, or FT_NONE for the root
  uint32_t val_off;   // offset of the value in `vals`
  uint32_t val_len;   // length of the value
  uint32_t byte_off;  // output offset of the first byte. It is valid only
                      // after ftree_to_buf. ftree_replace leaves it stale.

} fnode_t;

typedef struct {

  fnode_t *nodes;
  uint32_t n;    // the number of used records
  uint32_t cap;  // the number of allocated records

  uint8_t *vals;
  uint32_t vals_len;  // the number of used value bytes
  uint32_t vals_cap;  // the number of allocated value bytes

  // Set when a builder call failed: no memory, or a parent that is not valid
  // (see ftree_open). The builder then writes nothing. The caller checks it
  // after the build.
  bool oom;

} ftree_t;

// Set all fields to zero.
void ftree_init(ftree_t *t);

// Free the arrays. Then call ftree_init.
void ftree_free(ftree_t *t);

// Remove all nodes and clear `oom`. Keep the arrays.
void ftree_clear(ftree_t *t);

// Make room for `nodes` more records and `val_bytes` more value bytes. Return
// false if memory runs out. The tree is then unchanged.
bool ftree_reserve(ftree_t *t, uint32_t nodes, uint32_t val_bytes);

// Add a node that gets children. Add the children next. Then call
// ftree_close. `parent` is FT_NONE only for the root (n == 0). Return the
// index of the node. Return FT_NONE, and write nothing, if `oom` is set, if
// the parent is not valid, or if memory runs out. The last two cases set
// `oom`, so that all later calls fail too. The check finds only a parent
// index past the last node and a second root. It does not find a parent that
// is a leaf or a closed node.
uint32_t ftree_open(ftree_t *t, uint32_t parent, uint32_t type, uint32_t rule);

// Add a node with no children and with the value `val`. The rules of
// ftree_open apply.
uint32_t ftree_leaf(ftree_t *t, uint32_t parent, uint32_t type, uint32_t rule,
                    const void *val, uint32_t len);

// Set the size of node `i` to the number of records added since it. Do nothing
// for FT_NONE or after `oom`.
void ftree_close(ftree_t *t, uint32_t i);

// Copy `src` into `dst`. `dst` must be a valid tree. Its old arrays are freed
// on success. The copy has one array of records and one array of values. `dst`
// must not be `src`. On failure, return false and leave `dst` as it was.
bool ftree_clone(ftree_t *dst, const ftree_t *src);

// Write the leaf values in order to the buffer `*buf` (a maybe_grow buffer
// with the allocated size `*buf_size`). Set `*len` to the number of bytes. Set
// `byte_off` of every node to the output offset of its first byte. On failure,
// return false and set `*len` to 0.
bool ftree_to_buf(ftree_t *t, uint8_t **buf, size_t *buf_size, size_t *len);

// Return true if the sizes, the parents, and the values are all in range. An
// empty tree is valid. This function is for tests.
bool ftree_check(const ftree_t *t);

// Append the tree under `root` to `t`. `t` must be empty. NULL children are
// skipped. The value of a node with children is dropped. On failure, return
// false and remove the new nodes.
bool ftree_from_node(ftree_t *t, const node_t *root);

// Return a node_t copy of the subtree at `i`, with the parents set. Return NULL
// if memory runs out.
node_t *ftree_to_node(const ftree_t *t, uint32_t i);

// Return true if both subtrees have the same fields as node_equal compares:
// type, rule, shape, and values.
bool ftree_equal(const ftree_t *a, uint32_t i, const ftree_t *b, uint32_t j);

// Return true if the leaves of both subtrees give the same bytes, as
// node_text_equal does.
bool ftree_text_equal(const ftree_t *a, uint32_t i, const ftree_t *b,
                      uint32_t j);

// Set `out` to `t` with the subtree at `i` replaced by the subtree at `j` of
// `d`. `d` may be `t`. `out` must not be `t` or `d`: for such an output, return
// false and change nothing. The old arrays of `out` are reused. The field
// `byte_off` of the result is stale. Call ftree_to_buf to set it. Only the
// value bytes of `t` and of the donor leaves are copied; the old bytes of the
// replaced subtree stay in `out->vals`. On failure, return false and leave
// `out` empty.
bool ftree_replace(ftree_t *out, const ftree_t *t, uint32_t i, const ftree_t *d,
                   uint32_t j);

// Drop the value bytes that no leaf uses (for example the bytes of a subtree
// that ftree_replace replaced): copy the values of the leaves in record order
// to a new buffer, and set each `val_off` again. The records and the output
// bytes do not change. On failure, return false and leave `t` as it was.
bool ftree_compact(ftree_t *t);

// Copy the subtree at `j` of `d` to the end of `t`, under `parent`. `parent`
// is FT_NONE only if `t` is empty. `d` must not be `t`. Do not change the size
// of `parent`; the caller calls ftree_close later. Return the index of the
// copy. Return FT_NONE if `oom` is set, if `parent` is not valid, or if memory
// runs out. The last two cases set `oom`.
uint32_t ftree_append(ftree_t *t, uint32_t parent, const ftree_t *d,
                      uint32_t j);

// Set `out` to the subtree at `p` of `t` with the subtree of its descendant
// `c` repeated: 2^n + 1 copies of the part of the subtree at `p` outside the
// subtree at `c`, each copy in the place of `c` in the copy above it, and the
// subtree at `c` at the bottom. `out` must not be `t`. The old arrays of `out`
// are reused. On failure (bad arguments, a result that is too large, or no
// memory), return false and leave `out` empty.
bool ftree_repeat(ftree_t *out, const ftree_t *t, uint32_t p, uint32_t c,
                  uint32_t n);

// Set nt[i] to the number of non-terminal nodes in the subtree of `i` (0 for a
// terminal). Set re[i] to the number of recursion edges in it (a parent and a
// child of the same type). These are the values of node_get_size. Both arrays
// have t->n entries.
void ftree_count(const ftree_t *t, uint32_t *nt, uint32_t *re);

// Pick a non-terminal node. Make the same random draws as
// node_pick_non_term_subnode. `nt` comes from ftree_count. Return FT_NONE if
// there is no such node.
uint32_t ftree_pick_non_term(const ftree_t *t, const uint32_t *nt);

// Pick a recursion edge. Make the same random draws as
// node_pick_recursion_edge. `re` comes from ftree_count. Return false, and set
// nothing, if there is no edge.
bool ftree_pick_recursion_edge(const ftree_t *t, const uint32_t *re,
                               uint32_t *parent, uint32_t *child);

// Write the indices of the non-terminal nodes in pre-order to `out` (t->n
// entries). Return the count. The order is the one of
// tree_get_non_terminal_nodes.
uint32_t ftree_non_terminals(const ftree_t *t, uint32_t *out);

// Write the child index of each recursion edge in pre-order to `child` (t->n
// entries). Return the count. The parent is nodes[child].parent. The order is
// the one of tree_get_recursion_edges.
uint32_t ftree_recursion_edges(const ftree_t *t, uint32_t *child);

// Write the tree in the tree file format 2 to the buffer `*buf` (a maybe_grow
// buffer with the allocated size `*buf_size`). Set `*len` to the number of
// bytes. The bytes are the same as tree_serialize gives for the same tree. An
// empty tree gives 0 bytes. On failure, return false and set `*len` to 0.
bool ftree_serialize(const ftree_t *t, uint8_t **buf, size_t *buf_size,
                     size_t *len);

// Clear `t`, then read a tree file of format 1 or 2 into it. The value of a
// node with children is dropped, as a flat tree has values only on nodes with
// no children. On bad data or no memory, return false and leave `t` empty.
bool ftree_deserialize(ftree_t *t, const uint8_t *buf, size_t len);

// Append a static tree to the end of `t`, under `parent`, with one copy of the
// records and one of the values. The `n` records are in pre-order; the parent
// of the first record is ignored, the other parents are relative to the first
// record, and the value offsets are relative to `vals`. `parent` is FT_NONE
// only if `t` is empty. Do not change the size of `parent`; the caller calls
// ftree_close later. Return the index of the new root, or FT_NONE if `oom` is
// set, if `parent` is not valid, if `n` is 0, or if memory runs out. A parent
// that is not valid and no memory set `oom`.
uint32_t ftree_append_records(ftree_t *t, uint32_t parent, const fnode_t *recs,
                              uint32_t n, const uint8_t *vals,
                              uint32_t vals_len);

#ifdef __cplusplus

}

#endif

#endif
