#ifndef __TREE_TRIMMING_H__
#define __TREE_TRIMMING_H__

#include "tree.h"

#ifdef __cplusplus
extern "C" {

#endif

/**
 * Reference: "NAUTILUS: Fishing for Deep Bugs with Grammars", NDSS 2019
 * Link:
 * https://www.syssec.ruhr-uni-bochum.de/media/emma/veroeffentlichungen/2018/12/17/NDSS19-Nautilus.pdf
 */
/**
 * For each nonterminal, this function generates the smallest possible subtree.
 * Then, this function sequentially replaces each node’s subtree with the
 * smallest possible subtree at this position
 * @param  tree A tree
 * @param  node The index of the non-terminal node that needs to be trimmed
 * @param  edit Receives the output: the node gets the minimal subtree, which
 *              is in the first scratch tree of the edit (`scratch[0]`)
 * @return      True on success. False if `node` is not a non-terminal node of
 *              the tree, or if memory ran out.
 */
bool subtree_trimming(tree_t *tree, uint32_t node, tree_edit_t *edit);

/**
 * Reduce the amount of recursions by identifying recursions and replacing them
 * one at a time
 * @param  tree  A tree
 * @param  child The child index of the recursion edge that needs to be
 *               trimmed. The edge is (parent of `child`, `child`).
 * @param  edit  Receives the output: the parent gets the subtree of `child`
 *               of the same tree. No change if `child` is FT_NONE (no edge)
 *               or the root.
 * @return       True on success. False if `child` is not in the tree.
 */
bool recursive_trimming(tree_t *tree, uint32_t child, tree_edit_t *edit);

#ifdef __cplusplus

}

#endif

#endif
