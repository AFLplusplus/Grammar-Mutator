/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

 */

#include "prediction_cache.h"

#include <map>
#include <mutex>

#include "tree.h"

namespace prediction_cache {

namespace {

// The caches of one kind (the parsers or the lexers), one for each ATN. A map
// does not move its values, so a reference to a cache stays valid.
struct Caches {

  std::mutex                                 lock;
  std::map<const antlr4::atn::ATN *, Cache> by_atn;

};

Caches &parser_caches() {

  static Caches caches;
  return caches;

}

Caches &lexer_caches() {

  static Caches caches;
  return caches;

}

// Make a new DFA list and a new context cache for the ATN of "cache". The old
// ones free their states.
void fill(Cache &cache) {

  const antlr4::atn::ATN &atn = *cache.atn;
  size_t                  count = atn.getNumberOfDecisions();

  std::vector<antlr4::dfa::DFA> dfa;
  dfa.reserve(count);
  for (size_t i = 0; i < count; ++i)
    dfa.emplace_back(atn.getDecisionState(i), i);

  cache.dfa.swap(dfa);
  cache.contexts = std::make_unique<antlr4::atn::PredictionContextCache>();

}

Cache &find(Caches &caches, const antlr4::atn::ATN &atn) {

  std::lock_guard<std::mutex> guard(caches.lock);
  auto [it, made] = caches.by_atn.try_emplace(&atn);
  if (made) {

    try {

      it->second.atn = &atn;
      fill(it->second);

    } catch (...) {

      caches.by_atn.erase(it);
      throw;

    }

  }

  return it->second;

}

size_t count_states(Caches &caches) {

  std::lock_guard<std::mutex> guard(caches.lock);
  size_t                      count = 0;
  for (const auto &entry : caches.by_atn)
    for (const auto &dfa : entry.second.dfa)
      count += dfa.states.size();
  return count;

}

void refill_all(Caches &caches) {

  std::lock_guard<std::mutex> guard(caches.lock);
  for (auto &entry : caches.by_atn)
    fill(entry.second);

}

}  // namespace

Cache &parser_cache(const antlr4::atn::ATN &atn) {

  return find(parser_caches(), atn);

}

Cache &lexer_cache(const antlr4::atn::ATN &atn) {

  return find(lexer_caches(), atn);

}

size_t parser_states() {

  return count_states(parser_caches());

}

size_t lexer_states() {

  return count_states(lexer_caches());

}

void reset() {

  refill_all(parser_caches());
  refill_all(lexer_caches());

}

void install_lexer_cache(antlr4::Lexer &lexer) {

  Cache &cache = lexer_cache(lexer.getATN());
  lexer.setInterpreter(new antlr4::atn::LexerATNSimulator(
      &lexer, lexer.getATN(), cache.dfa, *cache.contexts));

}

}  // namespace prediction_cache

bool tree_parser_cache_states(size_t *parser_states, size_t *lexer_states) {

  if (!parser_states || !lexer_states) return false;

  try {

    *parser_states = prediction_cache::parser_states();
    *lexer_states = prediction_cache::lexer_states();

  } catch (...) {

    // No exception may cross the C frames of the caller
    return false;

  }

  return true;

}

bool tree_parser_cache_clear(void) {

  try {

    prediction_cache::reset();

  } catch (...) {

    // No exception may cross the C frames of the caller
    return false;

  }

  return true;

}
