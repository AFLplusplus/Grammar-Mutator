#ifndef __TOKEN_TEXTS_H__
#define __TOKEN_TEXTS_H__

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "tree.h"

#ifdef __cplusplus
extern "C" {

#endif

/*
  Texts for the token types of a .g4 grammar (TOKEN_DICT), and the candidate
  texts of the token stage (TOKEN_MUTATION_STEPS). A token node is a node
  whose type is a token key (node_type_is_token in f1_c_fuzz.h). A JSON
  grammar has no token key. See doc/mutations.md, "Token Stage".
*/

// The largest number of bytes of a dictionary text
#define TOKEN_TEXT_MAX 256

// The default of TOKEN_DICT_PERCENT
#define TOKEN_DICT_PERCENT_DEFAULT 50

// One text: its bytes and their number
typedef struct {

  const uint8_t *text;
  uint32_t       len;

} token_text_t;

// Return true if the grammar has a token key
bool token_keys_exist(void);

/**
 * Read a dictionary file and use its texts. The function first removes the
 * texts of an earlier file. The file is a JSON object from a token key (the
 * key of the JSON grammar of the build) to a list of texts. A text is a
 * string of 1 to TOKEN_TEXT_MAX bytes. The function removes repeated texts.
 * @param  path The path of the dictionary file
 * @return      False if the file is not a good dictionary. The function then
 *              prints a message, and the mutator has no texts.
 */
bool token_dict_load(const char *path);

// Remove the texts of the dictionary
void token_dict_clear(void);

// Return the number of dictionary texts of a node type
uint32_t token_dict_count(uint32_t type);

// Return the dictionary text `i` of a node type (i < token_dict_count). The
// texts of a type are in byte order.
token_text_t token_dict_text(uint32_t type, uint32_t i);

// Set TOKEN_DICT_PERCENT: the share of the generated nodes of a type with
// dictionary texts that get a dictionary text. A value above 100 gives 100.
void token_dict_set_percent(uint32_t percent);

/**
 * Set up the token settings. Read the dictionary of TOKEN_DICT, and set the
 * share of the generator. A grammar with no token key ignores the settings,
 * and gives one warning if one of them is set.
 * @param  steps   The value of TOKEN_MUTATION_STEPS. Receives 0 if the
 *                 grammar has no token key.
 * @param  percent The value of TOKEN_DICT_PERCENT
 * @return         False for a bad dictionary (see token_dict_load)
 */
bool token_texts_load_from_env(size_t *steps, uint32_t percent);

// Return true if the generator writes dictionary texts: a type has texts,
// and the share is above 0
bool token_dict_gen_on(void);

/**
 * The token hook of the generator (gen_token_hook in f1_c_fuzz.h). If the
 * type has dictionary texts, in the share of TOKEN_DICT_PERCENT, it adds a
 * token node with one dictionary text under `parent`. The text can be longer
 * than the limit of the node.
 * @param  t        The tree that the generator builds
 * @param  parent   The parent of the node in `t`
 * @param  type     The node type
 * @param  consumed Receives the text length
 * @return          The new node, or FT_NONE if the generator must build the
 *                  node
 */
uint32_t token_dict_gen_hook(ftree_t *t, uint32_t parent, uint32_t type,
                             int *consumed);

/**
 * Add a token node of the type `type` with one leaf with `text` under
 * `parent`, in the shape of a parsed token: the node has the rule
 * RULE_ID_UNKNOWN, and the leaf has the type 0.
 * @return The token node, or FT_NONE if a builder call failed (see
 *         ftree_open)
 */
uint32_t token_node_add(ftree_t *t, uint32_t parent, uint32_t type,
                        token_text_t text);

#ifdef __cplusplus

}

#endif

#endif
