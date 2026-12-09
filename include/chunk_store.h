#ifndef __CHUNK_STORE_H__
#define __CHUNK_STORE_H__

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "tree.h"

#ifdef __cplusplus
extern "C" {

#endif

/*
  The chunk store keeps each unique subtree of the added trees once, as a flat
  record whose children are the ids of other records. The splicing mutation
  picks a chunk of the node type of the replaced node. A chunk id stays valid
  until chunk_store_clear.
*/

// The id of no chunk
#define CHUNK_NONE UINT32_MAX

// The default memory bound of the store in MiB (CHUNK_STORE_MAX_MB)
#define CHUNK_STORE_DEFAULT_MAX_MB 1024

// The largest value of CHUNK_STORE_MAX_MB (1 TiB)
#define CHUNK_STORE_MAX_MAX_MB 1048576

// Start an empty store with no memory bound
void chunk_store_init(void);

// Add the subtrees of a new queue entry that the store does not have. A known
// root adds nothing. If the add can pass the memory bound, or if the store is
// full (CHUNK_STORE_MAX_CHUNKS), it adds nothing and counts a full add.
void chunk_store_add_tree(tree_t *tree);

// The result of chunk_store_keep_tree
typedef enum {

  CHUNK_STORE_ADDED,     // the store has the tree now
  CHUNK_STORE_FULL,      // the bound or CHUNK_STORE_MAX_CHUNKS stopped the add
  CHUNK_STORE_NO_MEMORY  // memory ran out

} chunk_store_add_t;

// Add the subtrees of an entry that the store took before (a picked entry,
// or an entry after a trim), or of a donor file, as chunk_store_add_tree
// does. It does not change the seen counts. A stop at the bound does not
// count as a full add. If the add stops, the store does not change.
chunk_store_add_t chunk_store_keep_tree(tree_t *tree);

// The largest number of chunks (the hash table holds twice as many slots)
#define CHUNK_STORE_MAX_CHUNKS (UINT32_C(1) << 30)

// Free the store
void chunk_store_clear(void);

// Pick a random chunk of the node type `type`, in the order that the store
// took the chunks. Return CHUNK_NONE, and draw no random number, if the type
// has no chunk. Terminal leaves (type 0) have no chunks to pick.
uint32_t chunk_store_pick(uint32_t type);

// The node type of a chunk
uint32_t chunk_store_type(uint32_t id);

// The number of bytes of the text of a chunk
uint32_t chunk_store_text_len(uint32_t id);

// Write the text of a chunk (chunk_store_text_len bytes) to `out`. Return
// false if the id is not a chunk. The walk uses the stack that the add
// reserved, so it does not allocate.
bool chunk_store_write_text(uint32_t id, uint8_t *out);

// Return true if the text of a chunk equals the text of the leaves of the
// subtree `i` of `t`
bool chunk_store_text_equal(uint32_t id, const ftree_t *t, uint32_t i);

// Append the records of a chunk to the empty tree `out`. Return false if
// memory runs out; `out` is then empty.
bool chunk_store_to_ftree(uint32_t id, ftree_t *out);

// Append the records of a chunk to the end of `t`, under `parent`, as
// ftree_append does. `parent` is FT_NONE only if `t` is empty. Do not change
// the size of `parent`; the caller calls ftree_close later. Return the index
// of the copy. Return FT_NONE if `id` is not a chunk, if `oom` is set, if
// `parent` is not valid, or if memory runs out. The last two cases set `oom`.
uint32_t chunk_store_append(uint32_t id, ftree_t *t, uint32_t parent);

// Set the memory bound of the store in bytes; 0 means no bound
void chunk_store_set_max_bytes(size_t bytes);

// Return the bound in MiB from CHUNK_STORE_MAX_MB: unset or empty gives
// CHUNK_STORE_DEFAULT_MAX_MB; "0" gives 0 (no bound). Any value other than a
// whole number up to CHUNK_STORE_MAX_MAX_MB prints a warning and gives the
// default.
uint32_t chunk_store_max_mb_from_env(void);

// The number of times the store met a chunk in new queue entries
// (chunk_store_add_tree): 1 when it took the chunk, and 1 more for each place
// where a later entry has it as a known subtree that is not inside a larger
// known subtree. A repeat inside one entry counts again. A picked or trimmed
// entry (chunk_store_keep_tree) does not count. It stops at UINT32_MAX.
uint32_t chunk_store_seen(uint32_t id);

// SPLICE_RARE_DONORS: a pick keeps a uniform pick with the probability
// 1/seen, and tries at most 8 times (the last try is kept). So the weight of
// a chunk is about 1/seen.
void chunk_store_set_rare_donors(bool on);

// SPLICE_MAX_NODES: the store takes no chunk of more than `n` nodes. 0 means
// no limit. Set it before the first add.
void chunk_store_set_max_nodes(uint32_t n);

// SPLICE_RARE_DONORS from the environment: "1" gives true; unset, empty, and
// "0" give false. Any other value prints a warning and gives false.
bool splice_rare_donors_from_env(void);

// SPLICE_MAX_NODES from the environment: a whole number up to UINT32_MAX;
// unset and empty give 0. Any other value prints a warning and gives 0.
uint32_t splice_max_nodes_from_env(void);

// The number of chunks, the allocated bytes of the store, and the number of
// adds that the bound stopped
size_t   chunk_store_count(void);
size_t   chunk_store_bytes(void);
uint64_t chunk_store_full_adds(void);

#ifdef __cplusplus

}

#endif

#endif
