/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

 */

#include "prediction_cache.h"

#include "tree.h"

namespace prediction_cache {

// Make a new DFA list and a new context cache for the ATN of "cache". The old
// ones free their states.
static void fill(Cache &cache) {

  const antlr4::atn::ATN &atn = *cache.atn;
  size_t                  count = atn.getNumberOfDecisions();

  std::vector<antlr4::dfa::DFA> dfa;
  dfa.reserve(count);
  for (size_t i = 0; i < count; ++i)
    dfa.emplace_back(atn.getDecisionState(i), i);

  cache.dfa.swap(dfa);
  cache.contexts = std::make_unique<antlr4::atn::PredictionContextCache>();

}

Cache &parser_cache() {

  static Cache cache;
  return cache;

}

Cache &lexer_cache() {

  static Cache cache;
  return cache;

}

void prepare(Cache &cache, const antlr4::atn::ATN &atn) {

  std::call_once(cache.once, [&cache, &atn] {

    cache.atn = &atn;
    fill(cache);

  });

}

size_t states(const Cache &cache) {

  size_t count = 0;
  for (const auto &dfa : cache.dfa)
    count += dfa.states.size();
  return count;

}

void reset(Cache &cache) {

  if (cache.atn) fill(cache);

}

void install_lexer_cache(antlr4::Lexer &lexer) {

  Cache &cache = lexer_cache();
  prepare(cache, lexer.getATN());
  lexer.setInterpreter(new antlr4::atn::LexerATNSimulator(
      &lexer, lexer.getATN(), cache.dfa, *cache.contexts));

}

}  // namespace prediction_cache

bool tree_parser_cache_states(size_t *parser_states, size_t *lexer_states) {

  if (!parser_states || !lexer_states) return false;

  try {

    *parser_states = prediction_cache::states(prediction_cache::parser_cache());
    *lexer_states = prediction_cache::states(prediction_cache::lexer_cache());

  } catch (...) {

    // No exception may cross the C frames of the caller
    return false;

  }

  return true;

}

bool tree_parser_cache_clear(void) {

  try {

    prediction_cache::reset(prediction_cache::parser_cache());
    prediction_cache::reset(prediction_cache::lexer_cache());

  } catch (...) {

    // No exception may cross the C frames of the caller
    return false;

  }

  return true;

}
