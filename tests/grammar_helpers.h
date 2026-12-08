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

      // A terminal: a JSON string. A surrogate pair (😀) gives two
      // 3-byte sequences, which is not the UTF-8 of the letter. No sample
      // grammar has one.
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

#endif  // GRAMMAR_MUTATOR_GRAMMAR_HELPERS_H
