#ifndef __ALT_WEIGHTS_H__
#define __ALT_WEIGHTS_H__

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {

#endif

/*
  Alternative weights (ALTERNATIVE_WEIGHTS). A JSON file gives a weight to an
  alternative of a nonterminal: {"<nonterminal>": {"<text>": weight, ...}}.
  The text of an alternative is its symbols, joined by one space. A
  nonterminal is its name (<expr>), and a terminal is a JSON string with its
  quotes (" " or "\n"). An alternative that the file does not list has the
  weight 1. The generator
  picks a rule by weight, and the rules stage skips the rules of weight 0.
  See doc/alternative-weights.md.
*/

// The largest weight. grammar_mutator.grammar.alternatives uses the same
// limit.
#define ALT_WEIGHT_MAX 1e9

// The text of a key, as UTF-8 bytes, and its length. The generated code has
// the key of each node type (node_type_keys) and of each rule
// (node_rule_texts). The loader compares them with the decoded keys of the
// file.
typedef struct {

  const char *text;
  size_t      len;

} alt_text_t;

/**
 * Read a weight file and use its weights. The function first removes the
 * weights of an earlier file. A key that matches no nonterminal or no
 * alternative gives a warning, and the function ignores it.
 * @param  path    The path of the weight file
 * @param  unknown Receives the number of keys that match nothing (can be NULL)
 * @return         False if the file is not a good weight file. The function
 *                 then prints a warning, and the generator uses no weights.
 */
bool alt_weights_load(const char *path, size_t *unknown);

// Read the weight file of ALTERNATIVE_WEIGHTS. Unset or empty gives no
// weights. Return false for a bad file (see alt_weights_load).
bool alt_weights_load_from_env(void);

// Remove the weights. The generator then picks each rule with the same chance.
void alt_weights_clear(void);

// Return true if a weight file gives a weight to one or more alternatives
bool alt_weights_active(void);

// Return the weight of a rule of a node type (1 if the file does not list it)
double alt_weights_get(uint32_t type, uint32_t rule);

// Return the number of rules of a node type that have a weight above 0
size_t alt_weights_rules_on(uint32_t type);

/**
 * Pick one of the first `n` rules of a node type by weight. The generated code
 * calls it. Without a weight for the node type, it gives random_below(n). If
 * the `n` rules all have the weight 0, it also gives random_below(n).
 * @param  type The node type
 * @param  n    The number of rules that fit the length limit (rules 0 to n-1)
 * @return      The rule id
 */
int alt_weights_pick(uint32_t type, int n);

#ifdef __cplusplus

}

#endif

#endif
