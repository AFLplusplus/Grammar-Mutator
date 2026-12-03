/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

 */

/*
   The prediction caches of the ANTLR parser and lexer. The JSON shim
   (antlr4_shim.cpp) and the .g4 matcher (g4_matcher_antlr.cpp) use them.

   The ANTLR runtime keeps the earlier prediction decisions in a DFA list (one
   DFA for each decision) and in a context cache. The generated code shares one
   of each in static data, and it never frees them. The runtime cannot empty a
   context cache. So this module owns its own DFA lists and context caches. It
   gives them to the simulators of each parse, and it replaces them at a clear.
   The shared caches of the generated code stay empty.

   Each ATN (the parser or the lexer of one grammar) has its own cache. A
   mutator has one grammar, but the matcher tests parse with many grammars in
   one process.

   Many threads can parse at the same time (grammar_parser-<name> -j N). They
   share the caches, as they share the static caches of the generated code. A
   clear and a state count must run only when no parse runs.
 */

#ifndef __PREDICTION_CACHE_H__
#define __PREDICTION_CACHE_H__

#include <cstddef>
#include <memory>
#include <vector>

#include "antlr4-runtime.h"

namespace prediction_cache {

// The prediction cache of one ATN
struct Cache {

  // The ATN of the cache
  const antlr4::atn::ATN *atn = nullptr;

  // One DFA for each decision state of the ATN
  std::vector<antlr4::dfa::DFA> dfa;

  // The context cache
  std::unique_ptr<antlr4::atn::PredictionContextCache> contexts;

};

// Return the cache of the parser ATN "atn". The first call for an ATN makes
// the cache. Many threads can call this at the same time.
Cache &parser_cache(const antlr4::atn::ATN &atn);

// Return the cache of the lexer ATN "atn", as parser_cache() does
Cache &lexer_cache(const antlr4::atn::ATN &atn);

// Return the number of DFA states in all parser caches (0 before the first
// parse)
size_t parser_states();

// Return the number of DFA states in all lexer caches (0 before the first
// parse)
size_t lexer_states();

// Replace the DFA list and the context cache of each cache with empty ones
void reset();

// Give "lexer" a new simulator that uses the lexer cache of its ATN. The lexer
// deletes its old simulator. Call this before the lexer reads a token.
void install_lexer_cache(antlr4::Lexer &lexer);

}  // namespace prediction_cache

#endif
