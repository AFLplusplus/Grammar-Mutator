/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

 */

#include <cstdio>
#include <cstdlib>

#include <set>
#include <string>
#include <utility>
#include <vector>

#include "alt_weights.h"
#include "f1_c_fuzz.h"
#include "flat_tree.h"
#include "tree.h"
#include "tree_mutation.h"
#include "utils.h"

#include "gtest/gtest.h"
#include "alt_weights_helpers.h"

using std::string;

static const uint32_t kNumTypes =
    sizeof(node_num_rules) / sizeof(node_num_rules[0]);

// Return true if each rule of the node type has its own text, so that a key
// names one rule
static bool texts_are_unique(uint32_t type) {

  std::set<string> texts;
  for (uint32_t rule = 0; rule < node_num_rules[type]; ++rule)
    texts.insert(text_of(type, rule));
  return texts.size() == node_num_rules[type];

}

// The first node type with at least `rules` rules, each with its own text.
// Return 0 if the grammar has none.
static uint32_t type_with_rules(size_t rules) {

  for (uint32_t type = 1; type < kNumTypes; ++type)
    if (node_num_rules[type] >= rules && texts_are_unique(type)) return type;
  return 0;

}

class AltWeightsTest : public ::testing::Test {

 protected:
  const char *path = "alt_weights_test.json";
  uint32_t    type = 0;

  void SetUp() override {

    type = type_with_rules(3);
    if (!type) GTEST_SKIP() << "the grammar has no node type with 3 rules";

  }

  void TearDown() override {

    alt_weights_clear();
    remove(path);

  }

  // Write `text` to the weight file and load it
  bool load(const string &text, size_t *unknown = nullptr) {

    EXPECT_TRUE(write_text_file(path, text));
    return alt_weights_load(path, unknown);

  }

  // A weight file that gives `weights` to the first rules of `type`
  string file_of(const std::vector<string> &weights) {

    string text = "{" + json_str(name_of(type)) + ": {";
    for (size_t i = 0; i < weights.size(); ++i) {

      if (i) text += ", ";
      text += json_str(text_of(type, i)) + ": " + weights[i];

    }

    return text + "}}";

  }

  // The rules that `count` picks of the first `n` rules of `type` give
  std::vector<size_t> pick_counts(int n, int count) {

    std::vector<size_t> counts(node_num_rules[type], 0);
    for (int i = 0; i < count; ++i) {

      int rule = alt_weights_pick(type, n);
      EXPECT_GE(rule, 0);
      EXPECT_LT(rule, n);
      if (rule >= 0 && rule < n) ++counts[rule];

    }

    return counts;

  }

};

TEST_F(AltWeightsTest, GoodFileSetsTheWeights) {

  size_t unknown = 99;
  ASSERT_TRUE(load(file_of({"1", "0.5", "0"}), &unknown));
  EXPECT_EQ(unknown, 0u);
  EXPECT_TRUE(alt_weights_active());
  EXPECT_EQ(alt_weights_get(type, 0), 1.0);
  EXPECT_EQ(alt_weights_get(type, 1), 0.5);
  EXPECT_EQ(alt_weights_get(type, 2), 0.0);
  EXPECT_EQ(alt_weights_rules_on(type), node_num_rules[type] - 1);

  // The other node types keep the weight 1 for each rule
  uint32_t other = type == 1 ? 2 : 1;
  EXPECT_EQ(alt_weights_get(other, 0), 1.0);
  EXPECT_EQ(alt_weights_rules_on(other), node_num_rules[other]);

}

TEST_F(AltWeightsTest, EscapesInKeysAreDecoded) {

  string text = "{" + json_str(name_of(type), true) + ": {" +
                json_str(text_of(type, 1), true) + ": 2.5e-1}}";
  size_t unknown = 99;
  ASSERT_TRUE(load(text, &unknown));
  EXPECT_EQ(unknown, 0u);
  EXPECT_EQ(alt_weights_get(type, 1), 0.25);

}

// A key with a \u escape and a key with the UTF-8 bytes of the same letter
// are the same key. The warning of an unknown key shows the decoded bytes.
TEST_F(AltWeightsTest, EscapedAndRawLettersGiveTheSameKey) {

  std::vector<std::pair<string, string>> pairs = {

      {"\"\\\"\\u00e9\\\"\"", "\"\\\"\xc3\xa9\\\"\""},
      {"\"\\ud83d\\ude00\"", "\"\xf0\x9f\x98\x80\""}};
  for (const auto &pair : pairs) {

    string err[2];
    for (int i = 0; i < 2; ++i) {

      const string &key = i ? pair.second : pair.first;
      testing::internal::CaptureStderr();
      size_t unknown = 0;
      EXPECT_TRUE(load("{" + json_str(name_of(type)) + ": {" + key + ": 1}}",
                       &unknown));
      err[i] = testing::internal::GetCapturedStderr();
      EXPECT_EQ(unknown, 1u) << key;

    }

    EXPECT_EQ(err[0], err[1]);
    EXPECT_NE(err[0].find(pair.second.substr(1, pair.second.size() - 2)),
              string::npos)
        << err[0];

  }

}

TEST_F(AltWeightsTest, UnknownKeysAreCountedAndIgnored) {

  string text = "{\"<no such nonterminal>\": {\"x\": 2}, " +
                json_str(name_of(type)) + ": {\"no such text\": 3, " +
                json_str(text_of(type, 1)) + ": 4}}";
  size_t unknown = 0;
  ASSERT_TRUE(load(text, &unknown));
  EXPECT_EQ(unknown, 2u);
  EXPECT_EQ(alt_weights_get(type, 1), 4.0);
  EXPECT_EQ(alt_weights_get(type, 0), 1.0);

}

// The loader reads each object of a nonterminal that the file repeats, and
// warns about it
TEST_F(AltWeightsTest, RepeatedNonterminalIsReadTwiceWithAWarning) {

  string name = json_str(name_of(type));
  string text = "{" + name + ": {" + json_str(text_of(type, 1)) + ": 0.5}, " +
                name + ": {" + json_str(text_of(type, 2)) + ": 0}}";
  size_t unknown = 99;
  testing::internal::CaptureStderr();
  ASSERT_TRUE(load(text, &unknown));
  string err = testing::internal::GetCapturedStderr();
  EXPECT_EQ(unknown, 0u);
  EXPECT_EQ(alt_weights_get(type, 1), 0.5);
  EXPECT_EQ(alt_weights_get(type, 2), 0.0);
  EXPECT_NE(err.find("lists the nonterminal"), string::npos) << err;
  EXPECT_NE(err.find("more than once"), string::npos) << err;

}

// For an alternative that an object repeats, the last weight counts
TEST_F(AltWeightsTest, RepeatedAlternativeUsesTheLastWeight) {

  string key = json_str(text_of(type, 1));
  string text =
      "{" + json_str(name_of(type)) + ": {" + key + ": 0.5, " + key + ": 2}}";
  testing::internal::CaptureStderr();
  ASSERT_TRUE(load(text));
  string err = testing::internal::GetCapturedStderr();
  EXPECT_EQ(alt_weights_get(type, 1), 2.0);
  EXPECT_NE(err.find("lists the alternative"), string::npos) << err;
  EXPECT_NE(err.find("more than once"), string::npos) << err;

}

TEST_F(AltWeightsTest, FileWithOnlyUnknownKeysGivesNoWeights) {

  size_t unknown = 0;
  ASSERT_TRUE(load("{\"<no such nonterminal>\": {\"x\": 0}}", &unknown));
  EXPECT_EQ(unknown, 1u);
  EXPECT_FALSE(alt_weights_active());

}

// After 10 warnings about keys, one line gives the number of the others
TEST_F(AltWeightsTest, WarningsAboutKeysStopAfterTen) {

  string text = "{";
  for (int i = 0; i < 12; ++i)
    text += (i ? ", " : "") + string("\"<none ") + std::to_string(i) +
            ">\": {\"x\": 1}";
  text += "}";
  size_t unknown = 0;
  testing::internal::CaptureStderr();
  ASSERT_TRUE(load(text, &unknown));
  string err = testing::internal::GetCapturedStderr();
  EXPECT_EQ(unknown, 12u);

  size_t lines = 0;
  for (size_t at = err.find("has no nonterminal"); at != string::npos;
       at = err.find("has no nonterminal", at + 1))
    ++lines;
  EXPECT_EQ(lines, 10u) << err;
  EXPECT_NE(err.find("<none 9>"), string::npos) << err;
  EXPECT_EQ(err.find("<none 10>"), string::npos) << err;
  EXPECT_NE(err.find("ALTERNATIVE_WEIGHTS: 2 more keys give a warning."),
            string::npos)
      << err;

}

// An empty ALTERNATIVE_WEIGHTS gives no weights and no warning
TEST_F(AltWeightsTest, EmptySettingGivesNoWeights) {

  ASSERT_TRUE(load(file_of({"1", "0.5"})));
  ASSERT_TRUE(alt_weights_active());
  setenv("ALTERNATIVE_WEIGHTS", "", 1);
  testing::internal::CaptureStderr();
  EXPECT_TRUE(alt_weights_load_from_env());
  string err = testing::internal::GetCapturedStderr();
  unsetenv("ALTERNATIVE_WEIGHTS");
  EXPECT_FALSE(alt_weights_active());
  EXPECT_EQ(err, "");

}

TEST_F(AltWeightsTest, BadFileGivesNoWeights) {

  string name = json_str(name_of(type)), text = json_str(text_of(type, 1));
  std::vector<string> bad = {

      "",
      "{",
      "[]",
      "{" + name + ": 1}",
      "{" + name + ": {" + text + ": -1}}",
      "{" + name + ": {" + text + ": \"1\"}}",
      "{" + name + ": {" + text + ": true}}",
      "{" + name + ": {" + text + ": 1e999}}",
      "{" + name + ": {" + text + ": 2e9}}",
      "{" + name + ": {" + text + ": 01}}",
      "{" + name + ": {" + text + ": 1.}}",
      "{" + name + ": {" + text + ": 1},}",
      "{" + name + ": {" + text + ": 1}} x",
      "{" + name + ": {" + text + " 1}}",
      "{" + name + ": {\"a\\qb\": 1}}",
      "{" + name + ": {\"a\\u12\": 1}}",
      "{" + name + ": {\"a\nb\": 1}}",

  };

  for (const string &file : bad) {

    ASSERT_TRUE(load(file_of({"1", "0.5"})));
    ASSERT_TRUE(alt_weights_active());
    EXPECT_FALSE(load(file)) << file;
    EXPECT_FALSE(alt_weights_active()) << file;
    EXPECT_EQ(alt_weights_get(type, 1), 1.0) << file;

  }

  ASSERT_TRUE(load(file_of({"1", "0.5"})));
  remove(path);
  EXPECT_FALSE(alt_weights_load(path, nullptr));
  EXPECT_FALSE(alt_weights_active());

}

// A pick makes the same random draw as the generator without weights, if the
// node type has no weight, or if all rules that fit have the weight 0
TEST_F(AltWeightsTest, PickWithoutWeightsDrawsAsRandomBelow) {

  uint32_t other = type == 1 ? 2 : 1;
  struct Case {

    const char *name;
    bool        zero_rules;  // else: a file with a weight of another type
    bool        with_file;
    uint64_t    seed;

  };

  const Case cases[] = {

      {"no file", false, false, 42},
      {"file of another type", false, true, 42},
      {"all rules that fit have the weight 0", true, true, 3},

  };

  for (const Case &c : cases) {

    SCOPED_TRACE(c.name);
    alt_weights_clear();
    if (c.zero_rules) {

      ASSERT_TRUE(load(file_of({"0", "0"})));

    } else if (c.with_file) {

      ASSERT_TRUE(load(one_weight_file(other, 0, "0")));
      ASSERT_TRUE(alt_weights_active());

    }

    // The zero-weight case picks among two rules. The others vary the number.
    auto rules_at = [&](int i) -> uint32_t {

      return c.zero_rules ? 2 : (uint32_t)(1 + i % node_num_rules[type]);

    };

    std::vector<int> picks, draws;
    random_set_seed(c.seed);
    for (int i = 0; i < 300; ++i)
      picks.push_back(alt_weights_pick(type, rules_at(i)));
    random_set_seed(c.seed);
    for (int i = 0; i < 300; ++i)
      draws.push_back((int)random_below(rules_at(i)));
    EXPECT_EQ(picks, draws);
    if (c.zero_rules)
      EXPECT_NE(std::set<int>(picks.begin(), picks.end()).size(), 1u);

  }

}

TEST_F(AltWeightsTest, WeightsChangeTheShares) {

  std::vector<string> weights(node_num_rules[type], "0");
  weights[0] = "9";
  weights[1] = "1";
  ASSERT_TRUE(load(file_of(weights)));
  random_set_seed(2);
  std::vector<size_t> counts = pick_counts((int)node_num_rules[type], 4000);
  EXPECT_EQ(counts[0] + counts[1], 4000u);
  double share = (double)counts[0] / 4000.0;
  EXPECT_GT(share, 0.85);
  EXPECT_LT(share, 0.95);

  // A rule that the file does not list keeps a positive weight
  ASSERT_TRUE(load(file_of({"0"})));
  random_set_seed(1);
  int                 n = (int)node_num_rules[type];
  std::vector<size_t> unlisted = pick_counts(n, 3000);
  EXPECT_EQ(unlisted[0], 0u);
  for (int rule = 1; rule < n; ++rule)
    EXPECT_GT(unlisted[rule], 0u) << rule;

}

// The rule of the root of `count` generated subtrees of `node_type`
static std::vector<size_t> root_rules(uint32_t node_type, int count) {

  std::vector<size_t> counts(node_num_rules[node_type], 0);
  ftree_t             t;
  ftree_init(&t);
  for (int i = 0; i < count; ++i) {

    ftree_clear(&t);
    int consumed = 0;
    if (gen_funcs[node_type](&t, FT_NONE, 200, &consumed, -1) == FT_NONE ||
        t.oom) {

      ADD_FAILURE() << "the generator failed";
      break;

    }

    uint32_t rule = t.nodes[0].rule;
    if (rule < counts.size()) ++counts[rule];

  }

  ftree_free(&t);
  return counts;

}

TEST_F(AltWeightsTest, GeneratorDoesNotPickARuleOfWeightZero) {

  // A node type that the generator makes with rule 0 and with another rule
  uint32_t found = 0;
  random_set_seed(4);
  for (uint32_t t = 1; t < kNumTypes && !found; ++t) {

    // Below the minimal length, the generator copies a minimal tree
    if (node_num_rules[t] < 2 || node_min_lens[t] > 200 || !texts_are_unique(t))
      continue;
    std::vector<size_t> counts = root_rules(t, 50);
    if (counts[0] > 0 && counts[0] < 50) found = t;

  }

  if (!found) GTEST_SKIP() << "no node type has two rules that fit";
  type = found;
  ASSERT_TRUE(load(file_of({"0"})));
  std::vector<size_t> counts = root_rules(type, 300);
  EXPECT_EQ(counts[0], 0u);

}

TEST_F(AltWeightsTest, RulesCountSkipsTheRulesOfWeightZero) {

  random_set_seed(5);
  tree_t *tree = nullptr;
  // A tree with several rules pairs and a node of a type with two or more rules
  uint32_t node = FT_NONE;
  for (int i = 0; i < 100 && node == FT_NONE; ++i) {

    tree_free(tree);
    tree = gen_init__(1000);
    ASSERT_NE(tree, nullptr);
    if (rules_mutation_count(tree) < 5) continue;
    for (uint32_t k = 0; k < tree->ft.n; ++k) {

      uint32_t t = tree->ft.nodes[k].type;
      if (t && node_num_rules[t] >= 2 && texts_are_unique(t) &&
          tree->ft.nodes[k].rule < node_num_rules[t]) {

        node = k;
        break;

      }

    }

  }

  ASSERT_NE(node, FT_NONE);
  type = tree->ft.nodes[node].type;
  size_t before = rules_mutation_count(tree);

  // Give the weight 0 to a rule other than the rule of the node
  uint32_t off = tree->ft.nodes[node].rule == 0 ? 1 : 0;
  ASSERT_TRUE(load(one_weight_file(type, off, "0")));
  ASSERT_EQ(alt_weights_get(type, off), 0.0);

  // Each node of the type with another rule loses one pair
  size_t lost = 0;
  for (uint32_t k = 0; k < tree->ft.n; ++k)
    if (tree->ft.nodes[k].type == type && tree->ft.nodes[k].rule != off) ++lost;
  EXPECT_GT(lost, 0u);
  EXPECT_EQ(rules_mutation_count(tree), before - lost);
  tree_free(tree);

}
