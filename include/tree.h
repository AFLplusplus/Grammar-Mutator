#ifndef __TREE_H__
#define __TREE_H__

#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <time.h>
#include <string.h>
#include <stdbool.h>

#include "helpers.h"
#include "list.h"
#include "parse_budget.h"
#include "flat_tree.h"

#ifdef __cplusplus
extern "C" {

#endif

// A parsed node whose alternative is not known. The rules mutation tries every
// alternative.
#define RULE_ID_UNKNOWN UINT32_MAX

typedef struct tree_node node_t;
struct tree_node {

  uint32_t id;       // node type
  uint32_t rule_id;  // rule id

  // uint8_t *val_buf;
  // size_t   val_size;
  BUF_VAR(uint8_t, val);
  uint32_t val_len;

  node_t *parent;  // parent node

  node_t **subnodes;
  uint32_t subnode_count;

  // The following two sizes are calculated by `node_get_size`
  size_t recursion_edge_size;  // the total number of recursion edges in the
  // subtree
  size_t non_term_size;  // the number of non-terminal nodes in the subtree

};

typedef struct edge edge_t;
struct edge {

  node_t *parent;
  node_t *subnode;
  size_t  subnode_offset;

};

/**
 * Create a node and allocate the memory
 * @param  id The type of the node
 * @return    A newly created node
 */
node_t *node_create(uint32_t id);

/**
 * Create a node and allocate the memory
 * @param  id      The type of the node
 * @param  rule_id The index of the grammar rule of this node
 * @return         A newly created node
 */
node_t *node_create_with_rule_id(uint32_t id, uint32_t rule_id);

/**
 * Create a node and allocate the memory with a given value
 * @param  id      The type of the node
 * @param  val_buf The buffer of the attached value
 * @param  val_len The size of the attached value
 * @return         A newly created node
 */
node_t *node_create_with_val(uint32_t id, const void *val_buf, size_t val_len);

/**
 * Initialize the subnode array.
 * @param node The node
 * @param n    The size of the subnode array
 */
void node_init_subnodes(node_t *node, size_t n);

/**
 * Destroy the node and recursively free all memory
 * @param node The node
 */
void node_free(node_t *node);

/**
 * Destroy the node and free its memory but do not recurse
 * and destroy the subnodes.
 * This is dangerous and should only be used if you plan to
 * manually free all the subnodes as well!
 * @param node The node
 */
void node_free_only_self(node_t *node);

/**
 * Set the concrete value for the node
 * @param node    The node
 * @param val_buf The buffer of the attached value
 * @param val_len The size of the attached value
 */
void node_set_val(node_t *node, const void *val_buf, size_t val_len);

/**
 * Set i-th subnode. `i` should be less than the number of subnodes. (i.e., i <
 * node->subnode_count)
 * @param node    The node
 * @param i       The index of the subnode
 * @param subnode The added subnode
 */
void node_set_subnode(node_t *node, size_t i, node_t *subnode);

/**
 * Clone a node, including all subnodes
 * @param  node The node
 * @return      A newly created node with the same data as `node`
 */
node_t *node_clone(node_t *node);

/**
 * Compare recursively whether two nodes have the same values and subnodes
 * @param  node_a One node
 * @param  node_b Another node
 * @return        True (1) if two nodes are the same; otherwise, false (0)
 */
bool node_equal(node_t *node_a, node_t *node_b);

// Return true if the leaves of both subtrees give the same bytes. The rule ids
// and the shapes can differ. A NULL node or subnode gives no bytes. If the walk
// runs out of memory, return false.
bool node_text_equal(node_t *node_a, node_t *node_b);

/**
 * Calculate the total number of non-terminal subnodes and the total number of
 * recursive edges in the tree
 * @param  node The root node of a tree
 * @return      True on success. False if the walk ran out of memory. The sizes
 *              of `node` are then 0.
 */
bool node_get_size(node_t *node);

/**
 * Replace `subnode` in a stree (`root`) with `new_subnode`. Note that, this
 * function will not destroy `subnode` and free its memory.
 * @param root         The root node of a tree
 * @param subnode      A subnode or the root node
 * @param replace_node A new subnode that will be added
 * @return             True (1) if the subnode has been successfully replaced;
 *                     otherwise, false (0)
 */
bool node_replace_subnode(node_t *root, node_t *subnode, node_t *new_subnode);

/**
 * Uniformly pick a subnode in a tree (`node`). As we track the number of
 * non-terminal nodes while adding the subnode (see `node_append_subnode`), for
 * each node node in a tree, the probability of being selected is `1 / the
 * number of non-terminal subnodes in the tree`.
 *
 * Alternative solution: We can first apply pre-order traversal on the tree
 * and dump the tree to an array. Then, randomly pick an element in the array.
 * @param node The root node of a tree
 * @return     The randomly picked subnode
 */
node_t *node_pick_non_term_subnode(node_t *node);

/**
 * Similar to `node_pick_non_term_subnode`, this function uniformly picks a
 * recursion edge, in which two end points have the same node type (i.e., `id`).
 * @param node The root node of a tree
 * @return     The randomly picked recursion edge
 */
edge_t node_pick_recursion_edge(node_t *node);

// A parse tree. The nodes are records of a flat tree, in pre-order. A node is
// an index of `ft.nodes`, and the root is the index 0.
typedef struct tree {

  ftree_t ft;  // the nodes and the values

  // The number of non-terminal nodes and of recursion edges in the subtree of
  // each node (ft.n entries each, see ftree_count). tree_get_size sets them.
  // NULL before, or if memory ran out.
  uint32_t *nt_size, *re_size;

  // The non-terminal nodes in pre-order (tree_get_non_terminal_nodes), and
  // the read position of tree_pop_non_terminal
  uint32_t *nt_list;
  uint32_t  nt_count, nt_pos;

  // The child index of each recursion edge in pre-order
  // (tree_get_recursion_edges), and the read position of
  // tree_pop_recursion_edge. The parent is ft.nodes[child].parent.
  uint32_t *re_list;
  uint32_t  re_count, re_pos;

  // uint8_t *data_buf;
  // size_t   data_size;
  BUF_VAR(uint8_t, data);
  size_t data_len;  // data_len <= data_size

  // uint8_t *ser_buf;
  // size_t   ser_size;
  BUF_VAR(uint8_t, ser);
  size_t ser_len;  // ser_len <= ser_size

} tree_t;

/**
 * Create an empty tree and allocate the memory
 * @return A newly created tree, or NULL if memory ran out
 */
tree_t *tree_create();

/**
 * Create a tree from a node_t tree. The function frees `root`. NULL children
 * are skipped.
 * @param  root The root of a node_t tree
 * @return      A newly created tree, or NULL if `root` is NULL or if memory ran
 *              out
 */
tree_t *tree_from_nodes(node_t *root);

/**
 * Destroy the tree and free all memory
 * @param tree The parsing tree
 */
void tree_free(tree_t *tree);

/**
 * Convert a parsing tree into a concrete test case stored in the data buffer
 * @param  tree The parsing tree
 * @return      True on success. False if memory ran out. `data_len` is then 0.
 */
bool tree_to_buf(tree_t *tree);

/**
 * The result of one parse. A parser that returns a tree sets PARSE_OK.
 * A parser that returns NULL sets another value.
 */
typedef enum {

  PARSE_OK,
  PARSE_NOT_UTF8,
  PARSE_SYNTAX_ERROR,
  PARSE_LIMIT,
  PARSE_NO_MATCH,
  PARSE_THREAD_ERROR

} parse_status_t;

/**
 * Parse the given buffer to construct a parsing tree. Each ANTLR shim
 * defines this function.
 * @param  buf    The buffer of a test case
 * @param  len    The size of the buffer
 * @param  budget The parse time budget, or NULL for no budget
 * @param  status Receives the result of the parse, or NULL
 * @return        A newly created tree, or NULL if the parse fails
 */
tree_t *tree_parse(const uint8_t *buf, size_t len, parse_budget_t *budget,
                   parse_status_t *status);

/**
 * Count the prediction (DFA) states in the parser and lexer caches
 * (lib/antlr4_shim/prediction_cache.cpp). Both are 0 before the first parse.
 * Call it only when no parse runs.
 * @param  parser_states Receives the number of states of the parser cache
 * @param  lexer_states  Receives the number of states of the lexer cache
 * @return               true on success, false on an error
 */
bool tree_parser_cache_states(size_t *parser_states, size_t *lexer_states);

/**
 * Empty the parser and lexer caches. The next parses are slower and give the
 * same trees, but a slower parse can pass its time limit. Call it only when no
 * parse runs.
 * @return true on success, false on an error
 */
bool tree_parser_cache_clear(void);

/**
 * Parse the given buffer to construct a parsing tree
 * @param  data_buf  The buffer of a test case
 * @param  data_size The size of the buffer
 * @return           A newly created tree
 */
tree_t *tree_from_buf(const uint8_t *data_buf, size_t data_size);

// The version of the tree files that the code writes. A file of version 2 or
// later starts with the bytes 0x89 'G' 'M' 'T' and the version byte. A file
// with no mark is version 1.
#define TREE_FILE_VERSION 2

// One node of a tree file, in pre-order. A node with children has no value.
typedef struct {

  uint32_t       type;
  uint32_t       rule_id;
  uint32_t       child_count;
  const uint8_t *val;
  uint32_t       val_len;

} tree_file_node_t;

// Receives each node of a tree file. Return false to stop the decode.
typedef bool (*tree_file_sink_t)(void *ctx, const tree_file_node_t *node);

/**
 * Decode a tree file of version 1 or 2, and give each node to `sink` in
 * pre-order
 * @param  buf      The bytes of the tree file
 * @param  len      The number of bytes
 * @param  consumed Receives the number of bytes of the tree, or NULL. A
 *                  version 2 tree uses all the bytes.
 * @param  sink     Receives each node
 * @param  ctx      Given to `sink`
 * @return          True if the data holds a complete tree and the sink took
 *                  each node. False for bad data, for another version, or if
 *                  the sink stopped.
 */
bool tree_file_decode(const uint8_t *buf, size_t len, size_t *consumed,
                      tree_file_sink_t sink, void *ctx);

/**
 * Serialize a given tree into binary data, in the tree file format of
 * TREE_FILE_VERSION
 * @param tree    A given tree
 * @return        True on success. False if memory ran out. `ser_len` is then 0.
 */
bool tree_serialize(tree_t *tree);

/**
 * Deserialize the data to recover a tree. The data can be of tree file
 * version 1 or 2.
 * @param data_buf  The buffer of a serialized tree
 * @param data_size The size of the buffer
 * @return          A newly created tree, or NULL if the data is bad
 */
tree_t *tree_deserialize(const uint8_t *data_buf, size_t data_size);

/**
 * Clone a parsing tree
 * @param  tree The parsing tree
 * @return      A newly created tree with the same data as `tree`, or NULL if
 *              memory ran out
 */
tree_t *tree_clone(tree_t *tree);

/**
 * Make a new tree: `tree` with the subtree of node `i` replaced by the subtree
 * of node `j` of `d`. `d` can be the flat tree of `tree`. If `i` is the root,
 * the new tree is a copy of the subtree of `j`.
 * @param  tree The tree
 * @param  i    A node of `tree`
 * @param  d    The donor tree
 * @param  j    A node of `d`
 * @return      A newly created tree, or NULL if memory ran out
 */
tree_t *tree_replace(tree_t *tree, uint32_t i, const ftree_t *d, uint32_t j);

// The largest number of replacements in one edit
#define TREE_EDIT_MAX 8

// The donor of a replacement
enum {

  TREE_DONOR_SCRATCH = 0,  // the subtree `root` of the scratch tree `slot`
  TREE_DONOR_BASE = 1,     // the subtree `root` of the base tree
  TREE_DONOR_CHUNK = 2     // the chunk `root` of the chunk store

};

// One replacement: the subtree of the node `node` of the base tree gets the
// place of the donor subtree
typedef struct {

  uint32_t node;   // the replaced node of the base tree
  uint32_t root;   // the donor root: a node or a chunk id (see `donor`)
  uint8_t  donor;  // TREE_DONOR_*
  uint8_t  slot;   // the scratch tree of a scratch donor

} tree_repl_t;

/*
  One output of a mutation or of a trim step, as a change of a base tree: a
  list of replacements, sorted by the replaced node. No replaced node is in
  the subtree of another one. Every donor reads the original base tree, not
  the tree of the other replacements. With no replacement, the edit changes
  nothing, and the output is the base tree. The edit does not point to the
  base tree. Each call gets the base tree, and it must be the tree that the
  edit was made from.
*/
typedef struct {

  uint32_t    count;                   // the number of replacements
  tree_repl_t repl[TREE_EDIT_MAX];     // sorted by `node`
  ftree_t     scratch[TREE_EDIT_MAX];  // the donor trees of scratch donors. The
                                       // next edit keeps their arrays.

} tree_edit_t;

// Set an edit with no change and empty scratch trees
void tree_edit_init(tree_edit_t *e);

// Free the scratch trees of the edit. Then call tree_edit_init.
void tree_edit_free(tree_edit_t *e);

// Remove all replacements. Keep the scratch trees for the next edit.
void tree_edit_clear(tree_edit_t *e);

/**
 * Add a replacement to an edit, at its place in the sorted list
 * @param  e     The edit
 * @param  base  The base tree of the edit
 * @param  node  The replaced node of `base`
 * @param  donor TREE_DONOR_*
 * @param  root  The donor root
 * @param  slot  The scratch tree of a scratch donor
 * @return       False, with no change, if the list is full, if `node` is not
 *               a node of `base`, or if the replacement overlaps one in the
 *               list (one replaced node in the subtree of the other). The
 *               donor is not checked here; tree_edit_bytes and
 *               tree_edit_apply check it.
 */
bool tree_edit_add(tree_edit_t *e, const tree_t *base, uint32_t node,
                   uint8_t donor, uint32_t root, uint8_t slot);

/**
 * Write the output bytes of an edit without a new tree: the bytes of `base`,
 * with the bytes of each donor subtree in place of the bytes of its replaced
 * node. `data_buf`, `data_len`, and the byte offsets
 * of `base` must be the values that tree_to_buf gives for its nodes now.
 * @param  base     The base tree of the edit
 * @param  e        The edit
 * @param  buf      A maybe_grow buffer. It receives the bytes.
 * @param  buf_size The allocated size of `*buf`
 * @param  len      Receives the number of bytes
 * @return          True on success. False if memory ran out or if the edit
 *                  or the byte offsets are not in range. `*len` is then 0.
 */
bool tree_edit_bytes(const tree_t *base, const tree_edit_t *e, uint8_t **buf,
                     size_t *buf_size, size_t *len);

/**
 * Make the output tree of an edit: the replacements applied to `base` (one
 * replacement is tree_replace), or a copy of `base` if the edit changes
 * nothing. The new tree gives the bytes of tree_edit_bytes.
 * @param  base The base tree of the edit
 * @param  e    The edit
 * @return      A newly created tree, or NULL if memory ran out or if the edit
 *              is not in range
 */
tree_t *tree_edit_apply(tree_t *base, const tree_edit_t *e);

/**
 * Compare whether two parsing trees have the same architecture, and
 * corresponding nodes have the same values
 * @param  tree_a One paring tree
 * @param  tree_b Another parsing tree
 * @return        True (1) if two trees are the same; otherwise, false (0)
 */
bool tree_equal(tree_t *tree_a, tree_t *tree_b);

/**
 * Calculate the size of a given tree (i.e., the total number of non-terminal
 * nodes in a tree). Also set the counts `nt_size` and `re_size` of each node.
 * @param  tree A given tree
 * @return      The total number of non-terminal nodes in this tree. 0 if the
 *              root is a terminal node, if the tree is empty, or if memory ran
 *              out. In the last case, `nt_size` and `re_size` are NULL.
 */
size_t tree_get_size(tree_t *tree);

/**
 * Get all recursion edges in the tree, and store their child indices in
 * `re_list` in pre-order. The read position starts at the first edge.
 * @param tree A given tree
 * @return     True on success. False if memory ran out. The list is then
 *             empty, and the caller must not take steps from it.
 */
bool tree_get_recursion_edges(tree_t *tree);

/**
 * Get all non-terminal nodes in the tree, and store their indices in
 * `nt_list` in pre-order. The read position starts at the first node.
 * @param tree A given tree
 * @return     True on success. False if memory ran out. The list is then
 *             empty, and the caller must not take steps from it.
 */
bool tree_get_non_terminal_nodes(tree_t *tree);

// Return the next node of `nt_list` and move the read position. Return FT_NONE
// at the end of the list.
uint32_t tree_pop_non_terminal(tree_t *tree);

// Return the child index of the next edge of `re_list` and move the read
// position. Return FT_NONE at the end of the list.
uint32_t tree_pop_recursion_edge(tree_t *tree);

// The number of nodes of `nt_list` after the read position
uint32_t tree_non_terminals_left(const tree_t *tree);

// The number of edges of `re_list` after the read position
uint32_t tree_recursion_edges_left(const tree_t *tree);

/**
 * Read/Deserialize a tree from a file
 * @param filename The path to the tree file
 * @return         The deserialized tree. NULL if the file is missing or empty,
 *                 or does not hold a tree.
 */
tree_t *read_tree_from_file(const char *filename);

/**
 * Load/Parse a tree from a test case file
 * @param filename The path to the fuzzing test case
 * @return         The parsed tree
 */
tree_t *load_tree_from_test_case(const char *filename);

/**
 * Load/Parse a tree from a test case file, with a budget and a status.
 * If the code cannot open or read the file, it returns NULL and does not
 * change "status". The caller sets "status" to PARSE_OK before the call.
 * So NULL with PARSE_OK means that the code did not read the file.
 * @param filename The path to the fuzzing test case
 * @param budget   The parse time budget, or NULL
 * @param status   Receives the result of the parse, or NULL
 * @return         The parsed tree, or NULL
 */
tree_t *load_tree_from_test_case_ex(const char     *filename,
                                    parse_budget_t *budget,
                                    parse_status_t *status);

/**
 * Parse the first "file_size" bytes of the open file "fd", as
 * load_tree_from_test_case_ex does. The function does not close "fd". If it
 * cannot map the file, it returns NULL and does not change "status".
 */
tree_t *load_tree_from_fd_ex(int fd, size_t file_size, parse_budget_t *budget,
                             parse_status_t *status);

/**
 * Write/Serialize a tree to a file. On an error, the function prints a message
 * and returns false. If there is not sufficient memory to serialize the tree,
 * or if the write is not complete, it also removes the file.
 * @param tree     The tree to be written to the file
 * @param filename The path to the tree file
 * @return         True on success; otherwise, false
 */
bool write_tree_to_file(tree_t *tree, const char *filename);

/**
 * Dump a tree to a test case file. On an error, the function prints a message
 * and returns false. If there is not sufficient memory to unparse the tree, or
 * if the write is not complete, it also removes the file.
 * @param tree     The tree to be written to the file
 * @param filename The path to the test case file
 * @return         True on success; otherwise, false
 */
bool dump_tree_to_test_case(tree_t *tree, const char *filename);

#ifdef __cplusplus

}

#endif

#endif
