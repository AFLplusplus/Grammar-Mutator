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

TEST(ParseCacheEnv, UnsetOrEmptyGivesDefault) {

  unsetenv(kVar);
  EXPECT_EQ(parse_cache_states_from_env(), PARSE_CACHE_DEFAULT_STATES);

  string err;
  EXPECT_EQ(states_from("", &err), PARSE_CACHE_DEFAULT_STATES);
  EXPECT_EQ(err, "");

}

TEST(ParseCacheEnv, ZeroTurnsTheLimitOff) {

  string err;
  EXPECT_EQ(states_from("0", &err), 0u);
  EXPECT_EQ(err, "");

}

TEST(ParseCacheEnv, WholeNumber) {

  string err;
  EXPECT_EQ(states_from("1234", &err), 1234u);
  EXPECT_EQ(err, "");
  EXPECT_EQ(states_from("4294967295", &err), 4294967295u);
  EXPECT_EQ(err, "");

}

TEST(ParseCacheEnv, BadValueGivesDefault) {

  const string warning =
      "[grammar mutator] warning: PARSE_CACHE_STATES must be a whole number "
      "from 0 to 4294967295. The mutator uses " +
      std::to_string(PARSE_CACHE_DEFAULT_STATES) + ".\n";
  const char *values[] = {"abc", "-1",  "+5",         " 5",
                          "5 ",  "12x", "4294967296", "99999999999999999999"};
  for (const char *value : values) {

    string err;
    EXPECT_EQ(states_from(value, &err), PARSE_CACHE_DEFAULT_STATES) << value;
    EXPECT_EQ(err, warning) << value;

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

TEST(ParseCacheCheck, ZeroNeverClears) {

  size_t states = parse_and_count();
  ASSERT_GT(states, 1u);
  EXPECT_FALSE(parse_cache_check(0));
  EXPECT_EQ(count_states(), states);

}

TEST(ParseCacheCheck, AtLimitKeepsCache) {

  size_t states = parse_and_count();
  ASSERT_GT(states, 1u);
  EXPECT_FALSE(parse_cache_check((uint32_t)states));
  EXPECT_EQ(count_states(), states);

}

TEST(ParseCacheCheck, AboveLimitClears) {

  ASSERT_GT(parse_and_count(), 1u);
  EXPECT_TRUE(parse_cache_check(1));
  size_t parser = 1, lexer = 1;
  ASSERT_TRUE(tree_parser_cache_states(&parser, &lexer));
  EXPECT_EQ(parser, 0u);
  EXPECT_EQ(lexer, 0u);
  EXPECT_FALSE(parse_cache_check(1));

}
