#ifndef __NODE_STACK_H__
#define __NODE_STACK_H__

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "tree.h"

// A growable stack of node frames. It replaces the call stack in the tree
// walks, so that the depth of a tree does not limit them.
typedef struct {

  node_t  *node;
  uint32_t idx;  // the child index of `node` in its parent
  size_t   aux;  // free for the caller

} node_frame_t;

typedef struct {

  node_frame_t *items;
  size_t        len;
  size_t        cap;
  bool          on_heap;  // false: `items` is NULL or a buffer of the caller

} node_stack_t;

// Start a stack on a buffer of the caller with "cap" frames. A push past "cap"
// moves the frames to the heap. A short walk then needs no heap memory.
static inline void node_stack_init_on(node_stack_t *s, node_frame_t *buf,
                                      size_t cap) {

  s->items = buf;
  s->len = 0;
  s->cap = cap;
  s->on_heap = false;

}

// Push one frame. Return false, and leave the stack as it was, if the stack
// cannot grow. The caller must stop its walk and report the failure.
static inline bool node_stack_push(node_stack_t *s, node_t *node, uint32_t idx,
                                   size_t aux) {

  if (s->len == s->cap) {

    size_t        cap = s->cap ? s->cap * 2 : 64;
    node_frame_t *items = s->on_heap
                              ? realloc(s->items, cap * sizeof(node_frame_t))
                              : malloc(cap * sizeof(node_frame_t));
    if (!items) {

      perror("node_stack_push (realloc)");
      return false;

    }

    if (!s->on_heap && s->len) memcpy(items, s->items, s->len * sizeof(*items));
    s->items = items;
    s->cap = cap;
    s->on_heap = true;

  }

  s->items[s->len].node = node;
  s->items[s->len].idx = idx;
  s->items[s->len].aux = aux;
  ++s->len;
  return true;

}

static inline node_frame_t node_stack_pop(node_stack_t *s) {

  return s->items[--s->len];

}

// Push the non-NULL children of `node` so that the first child pops first.
// Return false if a push fails. Some children are then on the stack.
static inline bool node_stack_push_children(node_stack_t *s, node_t *node,
                                            size_t aux) {

  for (uint32_t i = node->subnode_count; i-- > 0;) {

    if (node->subnodes[i] && !node_stack_push(s, node->subnodes[i], i, aux))
      return false;

  }

  return true;

}

static inline void node_stack_free(node_stack_t *s) {

  if (s->on_heap) free(s->items);
  s->items = NULL;
  s->len = s->cap = 0;
  s->on_heap = false;

}

#endif
