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

#define XXH_INLINE_ALL
#include "xxhash.h"
#include "chunk_store.h"
#include "chunk_store_internal.h"
#include "helpers.h"
#include "utils.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/*
  The store keeps each unique subtree once. A chunk is one record: a leaf
  holds its value in `vals`; a node with children holds the ids of the chunks
  of its children in `kids`. Equal subtrees in the added trees share one
  chunk, as the children of other chunks. The hash of a subtree covers the
  type, the rule, the value, and the hashes of the children, so two subtrees
  with the same hash are taken as equal.
*/

typedef struct {

  uint32_t type, rule;
  uint32_t first;     // a leaf: value offset in vals; else first slot in kids
  uint32_t count;     // a leaf: value length; else the number of children
  uint32_t size;      // the number of nodes of the subtree (1 for a leaf)
  uint32_t text_len;  // the number of bytes of the subtree text

} chunk_t;

// The chunks of one node type, in the order that the store took them
typedef struct {

  uint32_t *ids;
  uint32_t  n, cap;

} pick_list_t;

// A frame of the walks over the children of a chunk
typedef struct {

  uint32_t id;    // the chunk
  uint32_t next;  // the next child to visit
  uint32_t node;  // the record of the chunk in the output tree (to_ftree)

} frame_t;

static chunk_t *chunks;
static uint32_t n_chunks, cap_chunks;
// The meetings of each chunk (chunk_store_seen). They are not in chunk_t, so
// that the walks of the splice read records of 24 bytes.
static uint32_t *seens;
static uint32_t  cap_seens;
// The hash of each chunk. The hash table keeps only chunk ids, and a probe
// reads the hash here.
static uint64_t    *chunk_hash;
static uint32_t     cap_chunk_hash;
static uint32_t    *kids;
static uint32_t     n_kids, cap_kids;
static uint8_t     *vals;
static uint32_t     n_vals, cap_vals;
static pick_list_t *picks;
static uint32_t     n_types;
static size_t       pick_bytes;  // the bytes of all pick lists
// The hash table: each slot is a chunk id plus 1; 0 is an empty slot
static uint32_t *table;
static uint32_t  table_cap, table_used;
static frame_t  *stack;
static uint32_t  stack_cap;

static size_t   max_bytes;
static uint64_t full_adds;
static uint32_t max_chunks = CHUNK_STORE_MAX_CHUNKS;

// The size limits of the arrays: a capacity is a power of two that fits in
// 32 bits, so an array holds at most 2^31 entries
#define ARRAY_MAX (UINT32_C(1) << 31)
static bool     rare_donors;
static uint32_t max_nodes;

// The tries of a pick with rare donors
#define RARE_DONOR_TRIES 8

// Instrumentation for tests: the number of nodes that the hash passes visit.
size_t chunk_store_hashed_nodes = 0;
size_t chunk_store_text_steps = 0;

void chunk_store_init(void) {

  chunks = NULL;
  seens = NULL;
  cap_seens = 0;
  chunk_hash = NULL;
  cap_chunk_hash = 0;
  kids = NULL;
  vals = NULL;
  picks = NULL;
  table = NULL;
  stack = NULL;
  n_chunks = cap_chunks = n_kids = cap_kids = n_vals = cap_vals = 0;
  n_types = 0;
  pick_bytes = 0;
  table_cap = table_used = 0;
  stack_cap = 0;
  max_bytes = 0;
  full_adds = 0;
  max_chunks = CHUNK_STORE_MAX_CHUNKS;
  rare_donors = false;
  max_nodes = 0;

}

void chunk_store_clear(void) {

  for (uint32_t t = 0; t < n_types; ++t)
    free(picks[t].ids);
  free(picks);
  free(chunks);
  free(seens);
  free(chunk_hash);
  free(kids);
  free(vals);
  free(table);
  free(stack);
  chunk_store_init();

}

size_t chunk_store_count(void) {

  return n_chunks;

}

size_t chunk_store_bytes(void) {

  return (size_t)cap_chunks * sizeof(chunk_t) +
         (size_t)cap_seens * sizeof(uint32_t) +
         (size_t)cap_chunk_hash * sizeof(uint64_t) +
         (size_t)cap_kids * sizeof(uint32_t) + (size_t)cap_vals +
         (size_t)table_cap * sizeof(uint32_t) +
         (size_t)n_types * sizeof(pick_list_t) + pick_bytes +
         (size_t)stack_cap * sizeof(frame_t);

}

uint64_t chunk_store_full_adds(void) {

  return full_adds;

}

void chunk_store_set_max_bytes(size_t bytes) {

  max_bytes = bytes;

}

void chunk_store_set_max_chunks(uint32_t n) {

  max_chunks = n < CHUNK_STORE_MAX_CHUNKS ? n : CHUNK_STORE_MAX_CHUNKS;

}

void chunk_store_set_rare_donors(bool on) {

  rare_donors = on;

}

void chunk_store_set_max_nodes(uint32_t n) {

  max_nodes = n;

}

bool splice_rare_donors_from_env(void) {

  const char *ptr = getenv("SPLICE_RARE_DONORS");
  if (!ptr || !*ptr || !strcmp(ptr, "0")) return false;
  if (!strcmp(ptr, "1")) return true;
  fprintf(stderr,
          "[grammar mutator] warning: SPLICE_RARE_DONORS must be 0 or 1. The "
          "mutator uses 0.\n");
  return false;

}

uint32_t splice_max_nodes_from_env(void) {

  const char *ptr = getenv("SPLICE_MAX_NODES");
  if (!ptr || !*ptr) return 0;

  uint32_t n = 0;
  for (const char *p = ptr; *p; ++p) {

    if (*p < '0' || *p > '9' || n > (UINT32_MAX - (uint32_t)(*p - '0')) / 10) {

      fprintf(stderr,
              "[grammar mutator] warning: SPLICE_MAX_NODES must be a whole "
              "number from 0 to %u. The mutator uses 0 (no limit).\n",
              UINT32_MAX);
      return 0;

    }

    n = n * 10 + (uint32_t)(*p - '0');

  }

  return n;

}

uint32_t chunk_store_max_mb_from_env(void) {

  const char *ptr = getenv("CHUNK_STORE_MAX_MB");
  if (!ptr || !*ptr) return CHUNK_STORE_DEFAULT_MAX_MB;

  uint32_t mb = 0;
  for (const char *p = ptr; *p; ++p) {

    if (*p < '0' || *p > '9' ||
        mb > (CHUNK_STORE_MAX_MAX_MB - (uint32_t)(*p - '0')) / 10) {

      fprintf(stderr,
              "[grammar mutator] warning: CHUNK_STORE_MAX_MB must be a whole "
              "number from 0 to %u. The mutator uses %u.\n",
              CHUNK_STORE_MAX_MAX_MB, CHUNK_STORE_DEFAULT_MAX_MB);
      return CHUNK_STORE_DEFAULT_MAX_MB;

    }

    mb = mb * 10 + (uint32_t)(*p - '0');

  }

  return mb;

}

// The capacity after a growth to hold `need` entries: double from `cap`
static size_t grown_cap(size_t cap, size_t need) {

  size_t c = cap ? cap : 16;
  while (c < need)
    c *= 2;
  return c;

}

// Make room for `need` entries of `elem` bytes in `*arr`. Return false if
// memory runs out; `*arr` is then unchanged.
static bool reserve(void **arr, uint32_t *cap, size_t need, size_t elem) {

  if (need <= *cap) return true;
  size_t c = grown_cap(*cap, need);
  if (c > UINT32_MAX) return false;
  void *p = realloc(*arr, c * elem);
  if (!p) return false;
  *arr = p;
  *cap = (uint32_t)c;
  return true;

}

// The slot of a hash: its slot if the table has it, else the empty slot where
// it goes. The table must have an empty slot.
static uint32_t *find_slot(uint64_t hash) {

  uint32_t mask = table_cap - 1;
  uint32_t i = (uint32_t)(hash ^ (hash >> 32)) & mask;
  while (table[i] && chunk_hash[table[i] - 1] != hash)
    i = (i + 1) & mask;
  return &table[i];

}

// The chunk id of a hash, or CHUNK_NONE
static uint32_t lookup(uint64_t hash) {

  if (!table_cap) return CHUNK_NONE;
  uint32_t *s = find_slot(hash);
  return *s ? *s - 1 : CHUNK_NONE;

}

// The slots that hold `need` entries at most three quarters full
static size_t table_slots_for(uint32_t need) {

  return ((size_t)need * 4 + 2) / 3;

}

// Make the table hold `need` entries at most three quarters full. Return false
// if memory runs out; the table is then unchanged.
static bool table_reserve(uint32_t need) {

  if (table_slots_for(need) <= table_cap) return true;
  size_t c = grown_cap(table_cap, table_slots_for(need));
  if (c > ((size_t)1 << 31)) return false;
  uint32_t *t = calloc(c, sizeof(uint32_t));
  if (!t) return false;
  uint32_t *old = table;
  uint32_t  old_cap = table_cap;
  table = t;
  table_cap = (uint32_t)c;
  for (uint32_t i = 0; i < old_cap; ++i)
    if (old[i]) *find_slot(chunk_hash[old[i] - 1]) = old[i];
  free(old);
  return true;

}

// Hash the subtree `root` of `t` and its nodes. `hashes` gets one hash for
// each record of the subtree (index k - root); `text` gets the text length of
// each one if it is not NULL. The hash covers the type, the rule, the value
// length and the value of a leaf, and the hashes of the children.
static void hash_subtree(const ftree_t *t, uint32_t root, uint64_t *hashes,
                         uint32_t *text) {

  uint32_t end = root + t->nodes[root].size;
  chunk_store_hashed_nodes += end - root;
  XXH3_state_t hash;

  // A child has a larger index than its parent, so it gets its hash first
  for (uint32_t i = end; i-- > root;) {

    const fnode_t *f = &t->nodes[i];
    uint32_t       val_len = f->size == 1 ? f->val_len : 0;
    uint32_t       len = val_len;
    XXH3_64bits_reset(&hash);
    XXH3_64bits_update(&hash, &f->type, sizeof(f->type));
    XXH3_64bits_update(&hash, &f->rule, sizeof(f->rule));
    XXH3_64bits_update(&hash, &val_len, sizeof(val_len));
    XXH3_64bits_update(&hash, val_len ? t->vals + f->val_off : NULL, val_len);
    for (uint32_t c = i + 1; c < i + f->size; c += t->nodes[c].size) {

      XXH3_64bits_update(&hash, &hashes[c - root], sizeof(uint64_t));
      if (text) len += text[c - root];

    }

    hashes[i - root] = XXH3_64bits_digest(&hash);
    if (text) text[i - root] = len;

  }

}

uint32_t chunk_store_find(const ftree_t *t, uint32_t i) {

  if (!t || i >= t->n) return CHUNK_NONE;
  uint64_t *hashes = malloc((size_t)t->nodes[i].size * sizeof(uint64_t));
  if (!hashes) return CHUNK_NONE;
  hash_subtree(t, i, hashes, NULL);
  uint32_t id = lookup(hashes[0]);
  free(hashes);
  return id;

}

// The extra bytes of a growth of an array of `cap` entries to `need` entries
static size_t growth(uint32_t cap, size_t need, size_t elem) {

  return need <= cap ? 0 : (grown_cap(cap, need) - cap) * elem;

}

// Add a tree. `entry` is true for a new queue entry: then a stop at the bound
// counts as a full add. If the bound stops the add, or if memory runs out,
// the store does not change.
static chunk_store_add_t add_tree(tree_t *tree, bool entry) {

  if (!tree || !tree->ft.n) return CHUNK_STORE_ADDED;
  const ftree_t *t = &tree->ft;
  uint32_t       n = t->n;

  uint64_t         *hashes = malloc((size_t)n * sizeof(uint64_t));
  uint32_t         *text = malloc((size_t)n * sizeof(uint32_t));
  uint32_t         *ids = malloc((size_t)n * sizeof(uint32_t));
  uint32_t         *need = NULL;   // the nodes of each type, at most new
  uint32_t         *fresh = NULL;  // the records of the new chunks
  chunk_store_add_t result = CHUNK_STORE_FULL;
  if (!hashes || !text || !ids) goto oom;
  hash_subtree(t, 0, hashes, text);

  // A known tree adds nothing. A new entry meets its root again.
  uint32_t known = lookup(hashes[0]);
  if (known != CHUNK_NONE) {

    if (entry && seens[known] < UINT32_MAX) ++seens[known];
    result = CHUNK_STORE_ADDED;
    goto done;

  }

  // The worst case: all nodes that can become chunks (with SPLICE_MAX_NODES,
  // only the nodes of at most max_nodes nodes) are new. Find their number,
  // their largest type, and their number for each type.
  uint32_t max_type = 0, n_small = 0;
  for (uint32_t i = 0; i < n; ++i) {

    if (max_nodes && t->nodes[i].size > max_nodes) continue;
    ++n_small;
    if (t->nodes[i].type > max_type) max_type = t->nodes[i].type;

  }

  need = calloc((size_t)max_type + 1, sizeof(uint32_t));
  fresh = malloc((size_t)n * sizeof(uint32_t));
  if (!need || !fresh) goto oom;
  for (uint32_t i = 0; i < n; ++i) {

    if (max_nodes && t->nodes[i].size > max_nodes) continue;
    if (t->nodes[i].type) ++need[t->nodes[i].type];

  }

  // The size limits of the arrays. The value bytes of the leaves are text[0];
  // a tree from ftree_replace can hold more bytes in `vals` that no leaf
  // uses.
  uint32_t leaf_bytes = text[0];
  if ((uint64_t)n_chunks + n_small > max_chunks ||
      (uint64_t)n_vals + leaf_bytes > ARRAY_MAX ||
      (uint64_t)n_kids + n_small > ARRAY_MAX) {

    if (entry) ++full_adds;
    goto done;

  }

  // The bound: the exact growth of each array for the worst case
  if (max_bytes) {

    size_t more =
        growth(cap_chunks, (size_t)n_chunks + n_small, sizeof(chunk_t)) +
        growth(cap_seens, (size_t)n_chunks + n_small, sizeof(uint32_t)) +
        growth(cap_chunk_hash, (size_t)n_chunks + n_small, sizeof(uint64_t)) +
        growth(cap_kids, (size_t)n_kids + n_small, sizeof(uint32_t)) +
        growth(cap_vals, (size_t)n_vals + leaf_bytes, 1) +
        growth(stack_cap, n_small, sizeof(frame_t));
    size_t want = table_slots_for(table_used + n_small);
    if (want > table_cap)
      more += (grown_cap(table_cap, want) - table_cap) * sizeof(uint32_t);
    if (max_type >= n_types)
      more += ((size_t)max_type + 1 - n_types) * sizeof(pick_list_t);
    for (uint32_t ty = 1; ty <= max_type; ++ty) {

      if (!need[ty]) continue;
      pick_list_t *p = ty < n_types ? &picks[ty] : NULL;
      more += growth(p ? p->cap : 0, (size_t)(p ? p->n : 0) + need[ty],
                     sizeof(uint32_t));

    }

    if (chunk_store_bytes() + more > max_bytes) {

      if (entry) ++full_adds;
      goto done;

    }

  }

  // Make room for the worst case first, so that the add cannot stop halfway
  if (!reserve((void **)&chunks, &cap_chunks, (size_t)n_chunks + n_small,
               sizeof(chunk_t)) ||
      !reserve((void **)&seens, &cap_seens, (size_t)n_chunks + n_small,
               sizeof(uint32_t)) ||
      !reserve((void **)&chunk_hash, &cap_chunk_hash,
               (size_t)n_chunks + n_small, sizeof(uint64_t)) ||
      !reserve((void **)&kids, &cap_kids, (size_t)n_kids + n_small,
               sizeof(uint32_t)) ||
      !reserve((void **)&vals, &cap_vals, (size_t)n_vals + leaf_bytes, 1) ||
      !reserve((void **)&stack, &stack_cap, n_small, sizeof(frame_t)) ||
      !table_reserve(table_used + n_small))
    goto oom;
  if (max_type >= n_types) {

    pick_list_t *p = realloc(picks, ((size_t)max_type + 1) * sizeof(*p));
    if (!p) goto oom;
    memset(p + n_types, 0, ((size_t)max_type + 1 - n_types) * sizeof(*p));
    picks = p;
    n_types = max_type + 1;

  }

  for (uint32_t ty = 1; ty <= max_type; ++ty) {

    if (!need[ty]) continue;
    pick_list_t *p = &picks[ty];
    uint32_t     old_cap = p->cap;
    if (!reserve((void **)&p->ids, &p->cap, (size_t)p->n + need[ty],
                 sizeof(uint32_t)))
      goto oom;
    pick_bytes += (size_t)(p->cap - old_cap) * sizeof(uint32_t);

  }

  // Pre-order: a known subtree gives its id, and the pass skips it. A new node
  // gets the next id. The parent of a node is new, so it goes before its
  // children, as in the old store.
  uint32_t n_fresh = 0;
  for (uint32_t i = 0; i < n;) {

    const fnode_t *f = &t->nodes[i];

    // A node above the size limit gets no chunk; the pass goes on into its
    // children
    if (max_nodes && f->size > max_nodes) {

      ids[i] = CHUNK_NONE;
      ++i;
      continue;

    }

    uint32_t *s = find_slot(hashes[i]);
    if (*s) {

      ids[i] = *s - 1;
      if (entry && seens[ids[i]] < UINT32_MAX) ++seens[ids[i]];
      i += f->size;
      continue;

    }

    uint32_t id = n_chunks++;
    chunk_hash[id] = hashes[i];
    *s = id + 1;
    ++table_used;
    ids[i] = id;
    fresh[n_fresh++] = i;

    chunk_t *c = &chunks[id];
    c->type = f->type;
    c->rule = f->rule;
    c->size = f->size;
    c->text_len = text[i];
    seens[id] = 1;
    if (f->size == 1) {

      c->first = n_vals;
      c->count = f->val_len;
      if (f->val_len) memcpy(vals + n_vals, t->vals + f->val_off, f->val_len);
      n_vals += f->val_len;

    } else {

      c->first = 0;
      c->count = 0;

    }

    if (f->type) {

      pick_list_t *p = &picks[f->type];
      p->ids[p->n++] = id;

    }

    ++i;

  }

  // The child ids of the new chunks. The children of a new node were all
  // visited, so each has an id.
  for (uint32_t k = 0; k < n_fresh; ++k) {

    uint32_t i = fresh[k];
    if (t->nodes[i].size == 1) continue;
    chunk_t *c = &chunks[ids[i]];
    c->first = n_kids;
    for (uint32_t ch = i + 1; ch < i + t->nodes[i].size;
         ch += t->nodes[ch].size) {

      kids[n_kids++] = ids[ch];
      ++c->count;

    }

  }

  result = CHUNK_STORE_ADDED;
  goto done;

oom:
  perror("chunk_store_add_tree (out of memory)");
  result = CHUNK_STORE_NO_MEMORY;

done:
  free(hashes);
  free(text);
  free(ids);
  free(need);
  free(fresh);
  return result;

}

void chunk_store_add_tree(tree_t *tree) {

  add_tree(tree, true);

}

chunk_store_add_t chunk_store_keep_tree(tree_t *tree) {

  return add_tree(tree, false);

}

uint32_t chunk_store_pick(uint32_t type) {

  if (!type || type >= n_types || !picks[type].n) return CHUNK_NONE;
  pick_list_t *p = &picks[type];
  if (!rare_donors) return p->ids[random_below(p->n)];

  // Keep a pick with the probability 1/seen. A chunk seen once is kept at
  // once, with no second random number.
  uint32_t id = CHUNK_NONE;
  for (int k = 0; k < RARE_DONOR_TRIES; ++k) {

    id = p->ids[random_below(p->n)];
    uint32_t seen = seens[id];
    if (seen <= 1 || random_below(seen) == 0) break;

  }

  return id;

}

uint32_t chunk_store_type(uint32_t id) {

  return id < n_chunks ? chunks[id].type : 0;

}

uint32_t chunk_store_seen(uint32_t id) {

  return id < n_chunks ? seens[id] : 0;

}

void chunk_store_set_seen(uint32_t id, uint32_t seen) {

  if (id < n_chunks) seens[id] = seen;

}

uint32_t chunk_store_text_len(uint32_t id) {

  return id < n_chunks ? chunks[id].text_len : 0;

}

// Make the walk stack hold `depth` frames. Return false if memory runs out.
static bool stack_reserve(uint32_t depth) {

  return reserve((void **)&stack, &stack_cap, depth, sizeof(frame_t));

}

// Call `leaf` for the value of each leaf of a chunk, in order. Stop and return
// false if `leaf` returns false or if memory runs out.
static bool walk_leaves(uint32_t id,
                        bool (*leaf)(const uint8_t *, uint32_t, void *),
                        void *user) {

  if (id >= n_chunks) return false;
  if (chunks[id].size == 1)
    return leaf(vals + chunks[id].first, chunks[id].count, user);

  // A chunk of `size` nodes is at most `size` deep
  if (!stack_reserve(chunks[id].size)) return false;
  uint32_t depth = 0;
  stack[depth++] = (frame_t){id, 0, 0};
  while (depth) {

    frame_t       *fr = &stack[depth - 1];
    const chunk_t *c = &chunks[fr->id];
    if (fr->next == c->count) {

      --depth;
      continue;

    }

    uint32_t       child = kids[c->first + fr->next++];
    const chunk_t *cc = &chunks[child];
    if (cc->size == 1) {

      if (!leaf(vals + cc->first, cc->count, user)) return false;

    } else {

      stack[depth++] = (frame_t){child, 0, 0};

    }

  }

  return true;

}

static bool write_leaf(const uint8_t *val, uint32_t len, void *user) {

  uint8_t **out = user;
  if (len) memcpy(*out, val, len);
  *out += len;
  return true;

}

bool chunk_store_write_text(uint32_t id, uint8_t *out) {

  return walk_leaves(id, write_leaf, &out);

}

// The leaves of a subtree of a flat tree, as a stream of bytes to compare
typedef struct {

  const ftree_t *t;
  uint32_t       k, end;  // the next record, and the end of the subtree
  uint32_t       off;     // the next byte of the value of record k

} cursor_t;

static bool compare_leaf(const uint8_t *val, uint32_t len, void *user) {

  cursor_t *cur = user;
  while (len) {

    // The next leaf with bytes left
    while (cur->k < cur->end && (cur->t->nodes[cur->k].size != 1 ||
                                 cur->off == cur->t->nodes[cur->k].val_len)) {

      ++cur->k;
      cur->off = 0;

    }

    if (cur->k == cur->end) return false;
    const fnode_t *f = &cur->t->nodes[cur->k];
    uint32_t       part = f->val_len - cur->off;
    if (part > len) part = len;
    if (memcmp(cur->t->vals + f->val_off + cur->off, val, part)) return false;
    cur->off += part;
    val += part;
    len -= part;

  }

  return true;

}

bool chunk_store_text_equal(uint32_t id, const ftree_t *t, uint32_t i) {

  if (id >= n_chunks || !t || i >= t->n) return false;

  // The text lengths first. Stop as soon as the subtree has more bytes than
  // the chunk, so that a small chunk against a large subtree costs little.
  uint32_t end = i + t->nodes[i].size;
  uint64_t len = 0, want = chunks[id].text_len;
  for (uint32_t k = i; k < end; ++k) {

    ++chunk_store_text_steps;
    if (t->nodes[k].size == 1) len += t->nodes[k].val_len;
    if (len > want) return false;

  }

  if (len != want) return false;
  cursor_t cur = {t, i, end, 0};
  return walk_leaves(id, compare_leaf, &cur);

}

uint32_t chunk_store_append(uint32_t id, ftree_t *t, uint32_t parent) {

  if (id >= n_chunks || !t || t->oom) return FT_NONE;
  const chunk_t *root = &chunks[id];
  if (!ftree_reserve(t, root->size, root->text_len) ||
      (root->size > 1 && !stack_reserve(root->size))) {

    t->oom = true;
    return FT_NONE;

  }

  if (root->size == 1)
    return ftree_leaf(t, parent, root->type, root->rule, vals + root->first,
                      root->count);

  uint32_t top = ftree_open(t, parent, root->type, root->rule);
  if (top == FT_NONE) return FT_NONE;
  uint32_t depth = 0;
  stack[depth++] = (frame_t){id, 0, top};
  while (depth && !t->oom) {

    frame_t       *fr = &stack[depth - 1];
    const chunk_t *c = &chunks[fr->id];
    if (fr->next == c->count) {

      ftree_close(t, fr->node);
      --depth;
      continue;

    }

    uint32_t       child = kids[c->first + fr->next++];
    const chunk_t *cc = &chunks[child];
    if (cc->size == 1) {

      ftree_leaf(t, fr->node, cc->type, cc->rule, vals + cc->first, cc->count);

    } else {

      uint32_t node = ftree_open(t, fr->node, cc->type, cc->rule);
      stack[depth++] = (frame_t){child, 0, node};

    }

  }

  return t->oom ? FT_NONE : top;

}

bool chunk_store_to_ftree(uint32_t id, ftree_t *out) {

  if (id >= n_chunks || !out || out->n) return false;
  if (chunk_store_append(id, out, FT_NONE) != FT_NONE) return true;
  ftree_clear(out);
  out->oom = false;
  return false;

}

uint32_t chunk_store_table_slots(void) {

  return table_cap;

}
