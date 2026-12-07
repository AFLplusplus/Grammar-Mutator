#ifndef __TREE_MUTATION_H__
#define __TREE_MUTATION_H__

#include "tree.h"

#ifdef __cplusplus
extern "C" {

#endif

/**
 * Set the max tree length for the mutation module. The default valude is 1000
 * @param max_len The maximal tree length
 */
void tree_set_max_len(size_t max_len);

/**
 * Set the size factor of the regeneration. With a factor above 0, the random
 * and rules mutations size the limit of a new subtree by the replaced
 * subtree (see regen_limit). The default is 0: the max tree length is the
 * limit.
 * @param factor The size factor
 */
void tree_set_regen_factor(size_t factor);

// The smallest generation limit of a sized regeneration, in bytes. It lets
// an empty node get a subtree.
#define REGEN_MIN_LIMIT 32

/**
 * Calculate the generation limit for a replaced node.
 * @param  global   The max tree length
 * @param  min_cost The minimal cost of the node type (node_min_lens)
 * @param  factor   The size factor. 0 gives `global`.
 * @param  bytes    The bytes of the replaced subtree
 * @return          min(global, max(min_cost, REGEN_MIN_LIMIT, factor * bytes)),
 *                  or `global` if
 *                  `factor` is 0
 */
size_t regen_limit(size_t global, size_t min_cost, size_t factor, size_t bytes);

/**
 * Calculate the generation limit that the random and rules mutations use for
 * the node `node` of `tree`. It reads the max tree length and the size factor.
 * @param  tree A flat tree
 * @param  node A node of the tree
 * @return      The max tree length if the factor is 0; otherwise regen_limit
 */
size_t regen_limit_for(const ftree_t *tree, uint32_t node);

/**
 * Reference: "NAUTILUS: Fishing for Deep Bugs with Grammars", NDSS 2019
 * Link:
 * https://www.syssec.ruhr-uni-bochum.de/media/emma/veroeffentlichungen/2018/12/17/NDSS19-Nautilus.pdf
 */
/*
  Each mutation gives its output as an edit of the input tree (see tree_edit_t
  in tree.h), not as a new tree. Each mutation makes one replacement. A
  generated donor goes into the first scratch tree of the edit (`scratch[0]`);
  a splice donor is a chunk of the chunk store. An edit that changes nothing
  gives an output with the bytes of the input.
*/

/**
 * Pick a random node of a tree and replace it with a randomly-generated new
 * subtree rooted in the same type. The pick uses the counts of tree_get_size.
 * @param  tree A parsing tree
 * @param  edit Receives the output. No change if each try gave the text of
 *              the picked node.
 * @return      True on success. False if the tree has no node to pick (no
 *              counts, or counts of 0) or if there is not sufficient memory.
 */
bool random_mutation(tree_t *tree, tree_edit_t *edit);

/**
 * Sequentially replace each node of the input tree with one subtree generated
 * by all other possible rules.
 * @param  tree    A parsing tree
 * @param  node    The index of a non-terminal node in the tree
 * @param  rule_id A possible rule index to replace the non-terminal node
 * @param  edit    Receives the output
 * @return         True on success. False if `node` is not a non-terminal node
 *                 of the tree, if `rule_id` is not a rule of the node type or
 *                 is the rule of the node, or if memory ran out.
 */
bool rules_mutation(tree_t *tree, uint32_t node, uint32_t rule_id,
                    tree_edit_t *edit);

/**
 * Calculate the total number of possible rules mutations.
 * @param  tree A parsing tree
 * @return      The total number of possible rules mutations
 */
size_t rules_mutation_count(tree_t *tree);

/**
 * Pick a random recursion of a tree and repeats that recursion 2^n times
 * (0 < n < 16). This creates trees with higher degree of nesting. The pick
 * uses the counts of tree_get_size.
 * @param  tree       A parsing tree
 * @param  n          Recursion factor
 * @param  max_growth The most bytes that the repetition may add to the input
 * @param  edit       Receives the output. No change if the tree has no edge
 *                    to pick (no counts, or counts of 0).
 * @return            True on success. False if the repetition would add more
 *                    than `max_growth` bytes or if memory ran out.
 */
bool random_recursive_mutation(tree_t *tree, uint8_t n, size_t max_growth,
                               tree_edit_t *edit);

/**
 * Combine inputs that found different paths by taking a subtree from one
 * interesting input and placing it in another input: it replaces one of the
 * subtrees with a “fitting” subtree from another tree in the queue. To do so,
 * it picks a random internal node, which becomes the root of the subtree to be
 * replaced. Then it picks from a tree in the queue a random subtree that is
 * rooted in the same nonterminal to replace the old subtree. The pick uses
 * the counts of tree_get_size.
 * @param  tree A parsing tree
 * @param  edit Receives the output. No change if each try had no chunk or
 *              gave the text of the picked node, or if the copy of a chunk
 *              ran out of memory.
 * @return      True on success. False if the tree has no node to pick (no
 *              counts, or counts of 0).
 */
bool splicing_mutation(tree_t *tree, tree_edit_t *edit);

#ifdef __cplusplus

}

#endif

#endif
