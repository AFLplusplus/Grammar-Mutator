/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

 */

#ifndef GRAMMAR_MUTATOR_GRAMMAR_HELPERS_H
#define GRAMMAR_MUTATOR_GRAMMAR_HELPERS_H

// Test helpers that read the rules of the grammar of the build from the tables
// of the generator (f1_c_fuzz.h). The unit tests run with each sample grammar.
// A test that needs a property that the grammar does not have skips, and the
// reason names the property. These helpers find the properties from the
// rules, not from generated trees, so a skip cannot hide a generator bug.

#include <cstdint>
#include <cstdlib>
#include <string>
#include <vector>

#include "f1_c_fuzz.h"
#include "tree.h"
#include "utils.h"

// The number of node types, with the terminal type 0
static const uint32_t kNodeTypes =
    sizeof(node_num_rules) / sizeof(node_num_rules[0]);

// One symbol of a rule: a nonterminal (its node type), or a terminal (type 0
// and its bytes)
struct rule_symbol {

  uint32_t    type;
  std::string text;

};

// The node type of the JSON key `key`, or 0 if no node type has it
static inline uint32_t type_of_key(const std::string &key) {

  for (uint32_t type = 1; type < kNodeTypes; ++type)
    if (key == std::string(node_type_keys[type].text, node_type_keys[type].len))
      return type;
  return 0;

}

// Append the UTF-8 bytes of the code point `code` to `out`
static inline void append_utf8(std::string *out, unsigned long code) {

  if (code < 0x80) {

    *out += (char)code;

  } else if (code < 0x800) {

    *out += (char)(0xC0 | (code >> 6));
    *out += (char)(0x80 | (code & 0x3F));

  } else {

    *out += (char)(0xE0 | (code >> 12));
    *out += (char)(0x80 | ((code >> 6) & 0x3F));
    *out += (char)(0x80 | (code & 0x3F));

  }

}

// The symbols of rule `rule` of the node type `type`. The text of the rule in
// node_rule_texts has the symbols with one space between them. A nonterminal
// is its JSON key, and a terminal is a JSON string (alternative_text in
// alternatives.py). A terminal gets its UTF-8 bytes, as the generator writes
// it. Set `*ok` to false if the text has a form that the function cannot
// read.
static inline std::vector<rule_symbol> rule_symbols(uint32_t type,
                                                    uint32_t rule, bool *ok) {

  std::vector<rule_symbol> symbols;
  const alt_text_t        *t = &node_rule_texts[type][rule];
  const std::string        text(t->text, t->len);
  *ok = true;
  size_t i = 0;
  while (i < text.size()) {

    if (text[i] == '"') {

      // A terminal: a JSON string. json.dumps (ensure_ascii=False) writes
      // a letter outside ASCII as raw UTF-8. Only a quote, a backslash, and
      // a control character get an escape.
      std::string bytes;
      for (++i; i < text.size() && text[i] != '"'; ++i) {

        if (text[i] != '\\') {

          bytes += text[i];
          continue;

        }

        if (++i >= text.size()) break;
        char c = text[i];
        if (c == 'u' && i + 4 < text.size()) {

          append_utf8(&bytes,
                      strtoul(text.substr(i + 1, 4).c_str(), nullptr, 16));
          i += 4;
          continue;

        }

        const std::string from = "nrtbf", to = "\n\r\t\b\f";
        size_t            at = from.find(c);
        bytes += at == std::string::npos ? c : to[at];

      }

      if (i >= text.size()) {

        *ok = false;
        return symbols;

      }

      symbols.push_back({0, bytes});
      ++i;  // the closing quote

    } else {

      // A nonterminal: its JSON key, up to the next space
      size_t end = text.find(' ', i);
      if (end == std::string::npos) end = text.size();
      uint32_t child = type_of_key(text.substr(i, end - i));
      if (!child) {

        *ok = false;
        return symbols;

      }

      symbols.push_back({child, std::string()});
      i = end;

    }

    if (i < text.size()) {

      if (text[i] != ' ') {

        *ok = false;
        return symbols;

      }

      ++i;

    }

  }

  return symbols;

}

// The node types of the nonterminal symbols of the rules of `type`
static inline std::vector<uint32_t> child_types(uint32_t type) {

  std::vector<uint32_t> types;
  for (uint32_t rule = 0; rule < node_num_rules[type]; ++rule) {

    bool ok;
    for (const rule_symbol &s : rule_symbols(type, rule, &ok))
      if (s.type) types.push_back(s.type);

  }

  return types;

}

// Return true if a node of `type` can have a descendant of `target`
static inline bool type_reaches(uint32_t type, uint32_t target,
                                std::vector<bool> *seen) {

  for (uint32_t child : child_types(type)) {

    if (child == target) return true;
    if ((*seen)[child]) continue;
    (*seen)[child] = true;
    if (type_reaches(child, target, seen)) return true;

  }

  return false;

}

// Return true if a rule of the grammar can reach itself. Only then can a tree
// have a recursion edge (a node with a descendant of its own type), and only
// then can a tree be larger than a fixed size.
static inline bool grammar_is_recursive() {

  // The grammar of a build does not change, so find the answer once
  static const bool recursive = [] {

    for (uint32_t type = 1; type < kNodeTypes; ++type) {

      std::vector<bool> seen(kNodeTypes, false);
      if (type_reaches(type, type, &seen)) return true;

    }

    return false;

  }();

  return recursive;

}

// The reason of a skip for a grammar that is not recursive
static const char *const kNotRecursive =
    "no rule of the grammar can reach itself, so no tree has a recursion edge";

// The largest number of bytes of a subtree of `type`, for a grammar that is
// not recursive
static inline size_t max_bytes_of(uint32_t type) {

  size_t most = 0;
  for (uint32_t rule = 0; rule < node_num_rules[type]; ++rule) {

    bool   ok;
    size_t bytes = 0;
    for (const rule_symbol &s : rule_symbols(type, rule, &ok))
      bytes += s.type ? max_bytes_of(s.type) : s.text.size();
    if (bytes > most) most = bytes;

  }

  return most;

}

// The largest number of bytes of a test case of the grammar. It is SIZE_MAX
// for a recursive grammar. The start rule is node type 1, as in gen_init__.
static inline size_t grammar_max_bytes() {

  return grammar_is_recursive() ? SIZE_MAX : max_bytes_of(1);

}

// The number of trees of `type`, for a grammar that is not recursive. The
// count stops at UINT64_MAX.
static inline uint64_t trees_of(uint32_t type) {

  uint64_t count = 0;
  for (uint32_t rule = 0; rule < node_num_rules[type]; ++rule) {

    bool     ok;
    uint64_t product = 1;
    for (const rule_symbol &s : rule_symbols(type, rule, &ok)) {

      if (!s.type) continue;
      uint64_t n = trees_of(s.type);
      product = n && product > UINT64_MAX / n ? UINT64_MAX : product * n;

    }

    count = count > UINT64_MAX - product ? UINT64_MAX : count + product;

  }

  return count;

}

// The number of trees of the grammar, from the start rule. It is UINT64_MAX
// for a recursive grammar.
static inline uint64_t grammar_tree_count() {

  return grammar_is_recursive() ? UINT64_MAX : trees_of(1);

}

// The reason of a skip for a grammar with one tree only
static const char *const kOneTree =
    "the grammar has only one tree, so no mutation can change a test case";

// The largest value of `count(type) + the sum over the children` in a tree of
// `type`, for a grammar that is not recursive. The child sum takes the rule
// with the largest sum.
template <class Count>
static size_t max_sum_of(uint32_t type, Count count) {

  size_t most = 0;
  for (uint32_t rule = 0; rule < node_num_rules[type]; ++rule) {

    bool   ok;
    size_t sum = 0;
    for (const rule_symbol &s : rule_symbols(type, rule, &ok))
      if (s.type) sum += max_sum_of(s.type, count);
    if (sum > most) most = sum;

  }

  return count(type) + most;

}

// The largest number of nonterminal nodes of a tree of the grammar. It is
// SIZE_MAX for a recursive grammar.
static inline size_t grammar_max_nonterminals() {

  if (grammar_is_recursive()) return SIZE_MAX;
  return max_sum_of(1, [](uint32_t) { return (size_t)1; });

}

// The largest number of rules pairs (rules_mutation_count) of a tree of the
// grammar, with no alternative weights: each node has a pair for each other
// rule of its type. It is SIZE_MAX for a recursive grammar, because a cycle of
// rules with an end has a rule with two or more alternatives.
static inline size_t grammar_max_rules_pairs() {

  if (grammar_is_recursive()) return SIZE_MAX;
  return max_sum_of(1, [](uint32_t type) {

    return node_num_rules[type] ? (size_t)node_num_rules[type] - 1 : 0;

  });

}

// Return true if a node type has subtrees of two or more sizes, so that a
// new subtree can be larger than the old one
static inline bool grammar_sizes_vary() {

  if (grammar_is_recursive()) return true;
  for (uint32_t type = 1; type < kNodeTypes; ++type)
    if (max_bytes_of(type) > node_min_lens[type]) return true;
  return false;

}

// The first tree of gen_init__(max_len) with one of the random seeds `first`
// to `first + tries - 1` for which `pred(tree)` is true, or NULL. The random
// state is then the state after the generation of the tree.
template <class Pred>
static tree_t *generated_tree(uint64_t first, int tries, int max_len,
                              Pred pred) {

  for (int k = 0; k < tries; ++k) {

    random_set_seed(first + k);
    tree_t *tree = gen_init__(max_len);
    if (tree && pred(tree)) return tree;
    tree_free(tree);

  }

  return nullptr;

}

#endif  // GRAMMAR_MUTATOR_GRAMMAR_HELPERS_H
