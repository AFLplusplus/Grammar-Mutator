#ifndef __FLAT_TREE_H__
#define __FLAT_TREE_H__

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "tree.h"

#ifdef __cplusplus
extern "C" {

#endif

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
  uint32_t byte_off;  // output offset of the first byte, set by ftree_to_buf

} fnode_t;

typedef struct {

  fnode_t *nodes;
  uint32_t n;    // the number of used records
  uint32_t cap;  // the number of allocated records

  uint8_t *vals;
  uint32_t vals_len;  // the number of used value bytes
  uint32_t vals_cap;  // the number of allocated value bytes

  bool oom;  // set when an allocation failed. The builder then writes nothing.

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
// the parent is not valid, or if memory runs out. The last case sets `oom`.
uint32_t ftree_open(ftree_t *t, uint32_t parent, uint32_t type, uint32_t rule);

// Add a node with no children and with the value `val`. The rules of
// ftree_open apply.
uint32_t ftree_leaf(ftree_t *t, uint32_t parent, uint32_t type, uint32_t rule,
                    const void *val, uint32_t len);

// Set the size of node `i` to the number of records added since it. Do nothing
// for FT_NONE or after `oom`.
void ftree_close(ftree_t *t, uint32_t i);

// Copy `src` into `dst`. `dst` must be a valid tree. Its old arrays are freed
// on success. The copy has one array of records and one array of values. On
// failure, return false and leave `dst` as it was.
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

#ifdef __cplusplus

}

#endif

#endif
