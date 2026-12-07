/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

 */

#ifndef GRAMMAR_MUTATOR_ALT_WEIGHTS_HELPERS_H
#define GRAMMAR_MUTATOR_ALT_WEIGHTS_HELPERS_H

#include <cstdio>
#include <string>

#include "alt_weights.h"
#include "f1_c_fuzz.h"

// A JSON string with the bytes of `s`. With `escape_ascii`, each ASCII byte
// becomes a \u escape.
static inline std::string json_str(const std::string &s,
                                   bool               escape_ascii = false) {

  std::string out = "\"";
  for (unsigned char c : s) {

    if (c < 0x20 || c == '"' || c == '\\' || (escape_ascii && c < 0x80)) {

      char buf[8];
      snprintf(buf, sizeof(buf), "\\u%04x", c);
      out += buf;

    } else {

      out += (char)c;

    }

  }

  return out + "\"";

}

// The name of a node type in a weight file
static inline std::string name_of(uint32_t type) {

  return std::string(node_type_keys[type].text, node_type_keys[type].len);

}

// The text of a rule in a weight file
static inline std::string text_of(uint32_t type, uint32_t rule) {

  const alt_text_t *t = &node_rule_texts[type][rule];
  return std::string(t->text, t->len);

}

// Write `text` to the file `path`. Return false on an error.
static inline bool write_text_file(const char *path, const std::string &text) {

  FILE *f = fopen(path, "wb");
  if (!f) return false;
  bool ok = fwrite(text.data(), 1, text.size(), f) == text.size();
  return fclose(f) == 0 && ok;

}

// A weight file with one weight for a rule of a node type
static inline std::string one_weight_file(uint32_t type, uint32_t rule,
                                          const char *weight) {

  return "{" + json_str(name_of(type)) + ": {" + json_str(text_of(type, rule)) +
         ": " + weight + "}}";

}

#endif  // GRAMMAR_MUTATOR_ALT_WEIGHTS_HELPERS_H
