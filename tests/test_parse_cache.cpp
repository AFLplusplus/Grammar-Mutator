/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

 */

#include <cstdlib>
#include <string>

#include "gtest/gtest.h"
#include "f1_c_fuzz.h"
#include "parse_cache.h"
#include "tree.h"

using std::string;

static const char *kVar = "PARSE_CACHE_STATES";

// Return the value of PARSE_CACHE_STATES=value, and the text on stderr
static uint32_t states_from(const char *value, string *err) {

  setenv(kVar, value, 1);
  testing::internal::CaptureStderr();
  uint32_t states = parse_cache_states_from_env();
  *err = testing::internal::GetCapturedStderr();
  unsetenv(kVar);
  return states;

}

TEST(ParseCacheEnv, FromEnv) {

  const string warning =
      "[grammar mutator] warning: PARSE_CACHE_STATES must be a whole number "
      "from 0 to 4294967295. The mutator uses " +
      std::to_string(PARSE_CACHE_DEFAULT_STATES) + ".\n";

  // A NULL value means unset. A bad value gives the default and a warning.
  struct Row {

    const char *value;
    uint32_t    states;
    bool        warns;

  };

  const Row rows[] = {

      {nullptr, PARSE_CACHE_DEFAULT_STATES, false},
      {"", PARSE_CACHE_DEFAULT_STATES, false},
      {"0", 0u, false},
      {"1234", 1234u, false},
      {"4294967295", 4294967295u, false},
      {"abc", PARSE_CACHE_DEFAULT_STATES, true},
      {"-1", PARSE_CACHE_DEFAULT_STATES, true},
      {"+5", PARSE_CACHE_DEFAULT_STATES, true},
      {" 5", PARSE_CACHE_DEFAULT_STATES, true},
      {"5 ", PARSE_CACHE_DEFAULT_STATES, true},
      {"12x", PARSE_CACHE_DEFAULT_STATES, true},
      {"4294967296", PARSE_CACHE_DEFAULT_STATES, true},
      {"99999999999999999999", PARSE_CACHE_DEFAULT_STATES, true}};
  for (const Row &row : rows) {

    SCOPED_TRACE(row.value ? row.value : "(unset)");
    string err;
    if (row.value) {

      EXPECT_EQ(states_from(row.value, &err), row.states);

    } else {

      unsetenv(kVar);
      EXPECT_EQ(parse_cache_states_from_env(), row.states);

    }

    if (row.value) EXPECT_EQ(err, row.warns ? warning : "");

  }

}

// Parse a generated test case, so that the caches have states. Return the sum
// of the parser states and the lexer states.
static size_t parse_and_count() {

  tree_t *gen = gen_init__(0);
  tree_to_buf(gen);
  tree_t *t = tree_parse(gen->data_buf, gen->data_len, nullptr, nullptr);
  EXPECT_NE(t, nullptr);
  tree_free(t);
  tree_free(gen);

  size_t parser = 0, lexer = 0;
  EXPECT_TRUE(tree_parser_cache_states(&parser, &lexer));
  return parser + lexer;

}

static size_t count_states() {

  size_t parser = 0, lexer = 0;
  EXPECT_TRUE(tree_parser_cache_states(&parser, &lexer));
  return parser + lexer;

}

// Keep this test before the other tests that parse: no cache exists yet
TEST(ParseCacheFirst, ClearBeforeFirstParse) {

  EXPECT_EQ(count_states(), 0u);
  EXPECT_TRUE(tree_parser_cache_clear());
  EXPECT_EQ(count_states(), 0u);
  EXPECT_GT(parse_and_count(), 1u);

}

TEST(ParseCacheCheck, ClearsOnlyAboveTheLimit) {

  // A limit of 0 means no limit. A cache at the limit stays. A cache above the
  // limit is cleared once.
  struct Row {

    const char *name;
    bool        zero_limit;
    bool        at_limit;
    bool        clears;

  };

  const Row rows[] = {{"zero never clears", true, false, false},
                      {"at the limit keeps the cache", false, true, false},
                      {"above the limit clears", false, false, true}};
  for (const Row &row : rows) {

    SCOPED_TRACE(row.name);
    size_t states = parse_and_count();
    EXPECT_GT(states, 1u);
    if (states <= 1) continue;
    uint32_t limit = row.zero_limit ? 0 : row.at_limit ? (uint32_t)states : 1;
    EXPECT_EQ(parse_cache_check(limit), row.clears);
    if (row.clears) {

      size_t parser = 1, lexer = 1;
      ASSERT_TRUE(tree_parser_cache_states(&parser, &lexer));
      EXPECT_EQ(parser, 0u);
      EXPECT_EQ(lexer, 0u);
      EXPECT_FALSE(parse_cache_check(limit));

    } else {

      EXPECT_EQ(count_states(), states);

    }

  }

}
