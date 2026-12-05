/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Written by Shengtuo Hu

   Copyright 2020 AFLplusplus Project. All rights reserved.

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

   A grammar-based custom mutator written for GSoC '20.

 */

#include <exception>

#include <antlr4-runtime.h>
#include <GrammarLexer.h>
#include <GrammarParser.h>

#include "antlr4_shim.h"
#include "parse_clock.h"
#include "prediction_cache.h"

using namespace antlr4;

// Append the ANTLR tree `t` to the flat tree `ft`, under `parent`, in
// pre-order. Return false if `t` is not a rule or a terminal, or if memory
// runs out.
static bool append_parse_tree(ftree_t *ft, uint32_t parent,
                              antlr4::tree::ParseTree *t) {
  if (antlrcpp::is<antlr4::tree::ErrorNode *>(t)) {
    // error - treat the error portion as a terminal node
    // we do not want to lose test case information
    auto terminal_node = dynamic_cast<antlr4::tree::TerminalNode *>(t);
    // ANTLR can make up a token in recovery (its text is "<missing X>"). Such
    // a token has no start index and is not in the input. Give it no value,
    // so that the tree bytes stay the input bytes.
    auto symbol = terminal_node->getSymbol();
    if (symbol && symbol->getStartIndex() == INVALID_INDEX) {
      return ftree_leaf(ft, parent, 0, 0, nullptr, 0) != FT_NONE;
    }
    auto text = terminal_node->getText();
    return ftree_leaf(ft, parent, 0, 0, text.c_str(),
                      (uint32_t)text.length()) != FT_NONE;
  }

  // terminal node
  if (antlrcpp::is<antlr4::tree::TerminalNode *>(t)) {
    auto terminal_node = dynamic_cast<antlr4::tree::TerminalNode *>(t);
    auto text = terminal_node->getText();
    return ftree_leaf(ft, parent, 0, 0, text.c_str(),
                      (uint32_t)text.length()) != FT_NONE;
  }

  if (!antlrcpp::is<antlr4::ParserRuleContext *>(t)) {
    // No parse tree has a child that is neither a rule nor a terminal. The
    // check guards against a future ANTLR node type.
    return false;
  }

  // non-terminal node
  auto non_terminal_node = dynamic_cast<antlr4::ParserRuleContext *>(t);
  uint32_t i = ftree_open(ft, parent, non_terminal_node->getRuleIndex(),
                          non_terminal_node->getAltNumber() - 1);
  if (i == FT_NONE) return false;
  for (auto &child : t->children) {
    if (!append_parse_tree(ft, i, child)) return false;
  }
  ftree_close(ft, i);

  return true;
}

tree_t *tree_parse(const uint8_t *data_buf, size_t data_size,
                   parse_budget_t *budget, parse_status_t *status) {
  tree_t  *tree = nullptr;
  uint64_t start = parse_budget_now_ns();
  uint64_t elapsed = 0;
  size_t   token_count = 0;

  // A returned tree means PARSE_OK, even if ANTLR recovered from errors.
  // NULL means PARSE_SYNTAX_ERROR, PARSE_NOT_UTF8 if the input is not UTF-8,
  // or PARSE_LIMIT if the time limit stopped the parse.
  if (status) *status = PARSE_SYNTAX_ERROR;

  /**
   * Use try/catch to handle exceptions from ANTLR4 runtime library. If any
   * errors occur, a nullptr will be returned.
   *
   * A known issue: ANTLRInputStream does not accept string with special
   * character (https://github.com/antlr/antlr4/issues/2036)
   */
  try {
    ANTLRInputStream input((const char *)data_buf, data_size);
    GrammarLexer     lexer(&input);
    prediction_cache::install_lexer_cache(lexer);
    // Disable lexer error output
    lexer.removeErrorListener(&ConsoleErrorListener::INSTANCE);

    parse_clock::TimedTokenStream tokens(&lexer);
    tokens.fill();

    // The time limit of the parse (none in the warm-up of the budget)
    parse_clock::Clock clock;
    if (budget) {
      clock.deadline = parse_budget_deadline_ns(
          start, parse_budget_limit_ns(budget, tokens.size()));
    }

    tokens.clock = &clock;

    GrammarParser parser(&tokens);
    // Disable parser error output
    parser.removeErrorListener(&ConsoleErrorListener::INSTANCE);
    parse_clock::ClockListener clock_listener(clock);
    parser.addParseListener(&clock_listener);
    parse_clock::install_timed_simulator(parser, clock);

    antlr4::tree::ParseTree *parse_tree = parser.entry();
    elapsed = parse_budget_now_ns() - start;
    token_count = tokens.size();
    tokens.clock = nullptr;
    if (!parse_tree->children.size()) {
#ifdef DEBUG_BUILD
      fprintf(stderr, "ANTLR4 parsing error: No child nodes\n");
#endif
      return nullptr;
    }

    // A root that is not a rule gives no tree. Neither does a rule with the
    // index 0, which would be a terminal node (type 0). Such a tree has no
    // non-terminal node and breaks every mutation that picks one.
    // For a grammar with one entry key (`entry : start EOF`), error recovery
    // gives a rule root for every input, so no test input reaches this
    // return. A grammar with more entry keys can reach it.
    auto root = dynamic_cast<antlr4::ParserRuleContext *>(
        parse_tree->children[0]);
    if (!root || root->getRuleIndex() == 0) return nullptr;
    tree = tree_create();
    if (!tree) return nullptr;
    // No memory makes append_parse_tree throw std::bad_alloc or return false.
    // A test input cannot cause this, so no test covers it.
    bool appended = false;
    try {
      appended = append_parse_tree(&tree->ft, FT_NONE, root);
    } catch (...) {
      tree_free(tree);  // an exception must not leak the tree
      throw;
    }
    if (!appended) {
      // The caller reports this as a syntax error.
      tree_free(tree);
      return nullptr;
    }
  } catch (const parse_clock::StopParse &) {
    if (status) *status = PARSE_LIMIT;
    return nullptr;
  } catch (antlr4::IllegalArgumentException &e) {
    // ANTLRInputStream throws this for bytes that are not UTF-8
    if (status) *status = PARSE_NOT_UTF8;
#ifdef DEBUG_BUILD
    fprintf(stderr, "ANTLR4 parsing error: %s\n", e.what());
#endif
    return nullptr;
  } catch (std::exception &e) {
    // This includes std::bad_alloc. The status stays PARSE_SYNTAX_ERROR, so
    // the caller sees no memory as a syntax error.
#ifdef DEBUG_BUILD
    fprintf(stderr, "ANTLR4 parsing error: %s\n", e.what());
#endif
    return nullptr;
  }

  // Record the speed of a successful parse
  if (budget) parse_budget_record(budget, elapsed, token_count);

  if (status) *status = PARSE_OK;
  return tree;
}
