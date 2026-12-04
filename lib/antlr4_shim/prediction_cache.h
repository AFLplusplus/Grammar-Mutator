/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

 */

/*
   The prediction caches of the ANTLR parsers and lexers, one for each ATN
   (the matcher tests use many grammars in one process).

   The generated code keeps its caches in static data, and the runtime cannot
   empty a context cache. So this module owns the caches. It gives them to the
   simulators of each parse and replaces them at a clear.

   Threads that parse at the same time share the caches. Clear or count only
   when no parse runs.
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

  const antlr4::atn::ATN                              *atn = nullptr;
  std::vector<antlr4::dfa::DFA>                        dfa;  // one per decision
  std::unique_ptr<antlr4::atn::PredictionContextCache> contexts;

};

// Return the cache of a parser ATN. The first call makes it. Many threads can
// call it at the same time.
Cache &parser_cache(const antlr4::atn::ATN &atn);

// Return the cache of a lexer ATN, as parser_cache() does
Cache &lexer_cache(const antlr4::atn::ATN &atn);

// Return the DFA states in all parser caches
size_t parser_states();

// Return the DFA states in all lexer caches
size_t lexer_states();

// Empty all caches
void reset();

// Give "lexer" a simulator that uses the cache of its ATN. Call it before the
// lexer reads a token.
void install_lexer_cache(antlr4::Lexer &lexer);

}  // namespace prediction_cache

#endif
