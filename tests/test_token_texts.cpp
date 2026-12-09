/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

 */

// The tests of the token texts (TOKEN_DICT, TOKEN_DICT_PERCENT) and of the
// token stage (TOKEN_MUTATION_STEPS). The tests that need a token key run
// with a .g4 grammar (the CI runs them with grammars/g4/JSON.g4). With a JSON
// grammar, they skip, and the other tests check that nothing changes.

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <set>
#include <string>
#include <vector>

#include "gtest/gtest.h"
#include "custom_mutator.h"
#include "f1_c_fuzz.h"
#include "token_texts.h"
#include "tree.h"
#include "tree_mutation.h"
#include "utils.h"
#include "grammar_helpers.h"

namespace fs = std::filesystem;
using std::set;
using std::string;
using std::vector;

static const char *kNoTokenKey =
    "the grammar has no token key (a JSON grammar)";
// A test case of the .g4 sample grammars (JSON, JavaScript, Ruby) with three
// number tokens of one type (two with the same text), and one more number
static const string kNumbers = "[1, 22, 22, 1.5]";
// The boundary numbers of the token stage
static const vector<string> kBoundary = {

    "0",
    "1",
    "127",
    "128",
    "255",
    "256",
    "32767",
    "32768",
    "65535",
    "65536",
    "2147483647",
    "2147483648",
    "4294967295",
    "4294967296",
    "9007199254740991",
    "9007199254740992",
    "18446744073709551615"};
// The settings of the tests. A value in the shell must not change them.
static const char *const kSettings[] = {

    "TOKEN_DICT",
    "TOKEN_MUTATION_STEPS",
    "TOKEN_DICT_PERCENT",
    "RANDOM_MUTATION_STEPS",
    "RANDOM_RECURSIVE_MUTATION_STEPS",
    "SPLICING_MUTATION_STEPS",
    "RULES_MUTATION_STEPS",
    "OUTPUT_HASHES",
    "STAGE_WEIGHTS",
    "ALTERNATIVE_WEIGHTS",
    "FUZZ_STEPS_MAX",
    "GRAMMAR_MUTATOR_STATS_SECONDS"};

// A token node of a tree and its text
struct token {

  uint32_t node, type;
  size_t   off;
  string   text;

};

// The text of the subtree at `i` of `t`
static string subtree_text(const ftree_t *t, uint32_t i) {

  string text;
  for (uint32_t k = i; k < i + t->nodes[i].size; ++k)
    if (t->nodes[k].size == 1)
      text.append((const char *)t->vals + t->nodes[k].val_off,
                  t->nodes[k].val_len);
  return text;

}

// The token nodes of a tree in pre-order. The bytes of the tree must be set.
static vector<token> tokens_of(const tree_t *tree) {

  vector<token>  out;
  const ftree_t *t = &tree->ft;
  for (uint32_t i = 0; i < t->n;) {

    if (t->nodes[i].type && node_type_is_token[t->nodes[i].type]) {

      out.push_back(
          {i, t->nodes[i].type, t->nodes[i].byte_off, subtree_text(t, i)});
      i += t->nodes[i].size;

    } else {

      ++i;

    }

  }

  return out;

}

// The parse of `text`, with its bytes, or NULL
static tree_t *parsed(const string &text) {

  tree_t *tree = tree_from_buf((const uint8_t *)text.data(), text.size());
  if (tree && !tree_to_buf(tree)) {

    tree_free(tree);
    return nullptr;

  }

  return tree;

}

// The node type of the number "1" in the parse of kNumbers, or 0
static uint32_t number_type() {

  tree_t *tree = parsed(kNumbers);
  if (!tree) return 0;
  uint32_t type = 0;
  for (const token &tok : tokens_of(tree))
    if (tok.text == "1") type = tok.type;
  tree_free(tree);
  return type;

}

// The text as a JSON string
static string json_quote(const string &text) {

  string out = "\"";
  for (unsigned char c : text) {

    if (c == '"' || c == '\\') {

      out += '\\';
      out += (char)c;

    } else if (c < 0x20) {

      char buf[8];
      snprintf(buf, sizeof(buf), "\\u%04x", c);
      out += buf;

    } else {

      out += (char)c;

    }

  }

  return out + "\"";

}

// The JSON key of a node type
static string key_of(uint32_t type) {

  return string(node_type_keys[type].text, node_type_keys[type].len);

}

static bool all_digits(const string &text) {

  if (text.empty()) return false;
  for (char c : text)
    if (c < '0' || c > '9') return false;
  return true;

}

// Return true if `out` is `in` with the text of exactly one token of
// `tokens` replaced by a candidate text: a dictionary text (`dict` of the
// type `dict_type`), the text of another token of its type, or a boundary
// number for a text of digits. Mark the source of the text in `saw`.
static bool one_token_replaced(const string &in, const vector<token> &tokens,
                               uint32_t dict_type, const vector<string> &dict,
                               const string &out, bool saw[TOKEN_SOURCES]) {

  bool found = false;
  for (const token &tok : tokens) {

    size_t end = tok.off + tok.text.size();
    size_t tail = in.size() - end;
    if (out.size() < tok.off + tail ||
        out.compare(0, tok.off, in, 0, tok.off) != 0 ||
        out.compare(out.size() - tail, tail, in, end, tail) != 0)
      continue;
    string text = out.substr(tok.off, out.size() - tok.off - tail);
    if (text == tok.text) continue;
    bool in_dict = tok.type == dict_type &&
                   std::find(dict.begin(), dict.end(), text) != dict.end();
    bool in_tree = false;
    for (const token &t : tokens)
      if (t.type == tok.type && t.text == text) in_tree = true;
    bool in_numbers =
        all_digits(tok.text) &&
        std::find(kBoundary.begin(), kBoundary.end(), text) != kBoundary.end();
    if (!in_dict && !in_tree && !in_numbers) continue;
    found = true;
    if (in_dict && !in_tree) saw[TOKEN_SOURCE_DICT] = true;
    if (in_tree && !in_dict) saw[TOKEN_SOURCE_TREE] = true;
    if (in_numbers && !in_dict && !in_tree) saw[TOKEN_SOURCE_NUMBER] = true;

  }

  return found;

}

class TokenTest : public ::testing::Test {

 protected:
  fs::path      dir;
  my_mutator_t *data = nullptr;
  size_t        saved[5];

  void SetUp() override {

    for (const char *name : kSettings)
      unsetenv(name);
    string tmpl = (fs::temp_directory_path() / "gm_token_XXXXXX").string();
    ASSERT_NE(mkdtemp(tmpl.data()), nullptr);
    dir = tmpl;
    fs::create_directories(dir / "out" / "default" / "queue");
    saved[0] = default_random_mutation_steps;
    saved[1] = default_random_recursive_mutation_steps;
    saved[2] = default_splicing_mutation_steps;
    saved[3] = default_rules_mutation_steps;
    saved[4] = default_trimming_steps;

  }

  void TearDown() override {

    stop();
    token_dict_clear();
    token_dict_set_percent(TOKEN_DICT_PERCENT_DEFAULT);
    for (const char *name : kSettings)
      unsetenv(name);
    default_random_mutation_steps = saved[0];
    default_random_recursive_mutation_steps = saved[1];
    default_splicing_mutation_steps = saved[2];
    default_rules_mutation_steps = saved[3];
    default_trimming_steps = saved[4];
    std::error_code ec;
    fs::remove_all(dir, ec);

  }

  // Write a file into the test folder and return its path
  string write_file(const string &name, const string &bytes) {

    fs::path path = dir / name;
    std::ofstream(path, std::ios::binary) << bytes;
    return path.string();

  }

  // Write a queue entry and return its path
  string write_entry(const string &name, const string &bytes) {

    return write_file("out/default/queue/" + name, bytes);

  }

  // Start the mutator with the settings in `env`. Each output runs, because
  // OUTPUT_HASHES is 0.
  void start(const vector<std::pair<string, string>> &env) {

    stop();
    setenv("OUTPUT_HASHES", "0", 1);
    for (const auto &pair : env)
      setenv(pair.first.c_str(), pair.second.c_str(), 1);
    data = afl_custom_init(nullptr, 0);  // fixed random seed
    for (const char *name : kSettings)
      unsetenv(name);
    ASSERT_NE(data, nullptr);

  }

  // Start the mutator with 1000 token steps in each pick and no other step
  void start_token_steps(const string &dict) {

    vector<std::pair<string, string>> env = {

        {"TOKEN_MUTATION_STEPS", "1000"},
        {"FUZZ_STEPS_MAX", "0"},
        {"RANDOM_MUTATION_STEPS", "0"},
        {"RANDOM_RECURSIVE_MUTATION_STEPS", "0"},
        {"SPLICING_MUTATION_STEPS", "0"},
        {"RULES_MUTATION_STEPS", "0"}};
    if (!dict.empty()) env.push_back({"TOKEN_DICT", dict});
    start(env);

  }

  void stop() {

    if (data) afl_custom_deinit(data);
    data = nullptr;

  }

  // Run `count` fuzz calls. Return the outputs; an empty string is no output.
  vector<string> fuzz(uint32_t count) {

    vector<string> outputs;
    for (uint32_t i = 0; i < count; ++i) {

      uint8_t *buf = nullptr;
      size_t len = afl_custom_fuzz(data, nullptr, 0, &buf, nullptr, 0, 1 << 20);
      outputs.push_back(buf ? string((const char *)buf, len) : string());

    }

    return outputs;

  }

  // The dictionary {"<number type>": texts}
  string number_dict(uint32_t type, const vector<string> &texts) {

    string json = "{" + json_quote(key_of(type)) + ": [";
    for (size_t i = 0; i < texts.size(); ++i)
      json += (i ? ", " : "") + json_quote(texts[i]);
    return write_file("dict.json", json + "]}");

  }

};

class TokenTexts : public TokenTest {};
class TokenStage : public TokenTest {};
class TokenDict : public TokenTest {};

TEST_F(TokenTexts, ReadsTheDictionary) {

  if (!token_keys_exist()) GTEST_SKIP() << kNoTokenKey;
  uint32_t type = number_type();
  ASSERT_NE(type, 0u);
  // A repeated text and a repeated key count once. An escape gives its
  // bytes, also a NUL byte.
  string path = write_file("dict.json",
                           "{" + json_quote(key_of(type)) +
                               R"(: ["7", "a\u0041", "7", "q\"b\\c\u0000d"],)" +
                               json_quote(key_of(type)) + ": [\"" +
                               string(TOKEN_TEXT_MAX, 'x') + "\"]}");
  ASSERT_TRUE(token_dict_load(path.c_str()));
  set<string> texts;
  for (uint32_t i = 0; i < token_dict_count(type); ++i) {

    token_text_t t = token_dict_text(type, i);
    texts.insert(string((const char *)t.text, t.len));

  }

  EXPECT_EQ(token_dict_count(type), 4u);
  EXPECT_EQ(texts, set<string>({"7", "aA", string("q\"b\\c\0d", 7),
                                string(TOKEN_TEXT_MAX, 'x')}));
  for (uint32_t other = 0; other < kNodeTypes; ++other)
    if (other != type) EXPECT_EQ(token_dict_count(other), 0u) << other;

  // A new load removes the old texts
  ASSERT_TRUE(token_dict_load(write_file("empty.json", "{}").c_str()));
  EXPECT_EQ(token_dict_count(type), 0u);

}

TEST_F(TokenTexts, ABadFileStops) {

  if (!token_keys_exist()) GTEST_SKIP() << kNoTokenKey;
  uint32_t type = number_type();
  ASSERT_NE(type, 0u);
  uint32_t other = 0;  // a node type that is not a token key
  for (uint32_t t = 1; t < kNodeTypes && !other; ++t)
    if (!node_type_is_token[t]) other = t;
  ASSERT_NE(other, 0u);
  const string key = json_quote(key_of(type));
  const struct {

    const char *name;
    string      json;
    const char *message;

  } rows[] = {

      {"not_json", "{" + key + ": [\"7\"", "not a good dictionary"},
      {"no_list", "{" + key + ": \"7\"}", "not a good dictionary"},
      {"empty_text", "{" + key + ": [\"\"]}", "0 bytes"},
      {"long_text",
       "{" + key + ": [\"" + string(TOKEN_TEXT_MAX + 1, 'x') + "\"]}",
       "more than 256 bytes"},
      {"not_a_token_key", "{" + json_quote(key_of(other)) + ": [\"7\"]}",
       "no token type"},
      {"unknown_key", "{\"<no such key>\": [\"7\"]}", "no token type"},

  };

  for (const auto &row : rows) {

    SCOPED_TRACE(row.name);
    string path = write_file(string(row.name) + ".json", row.json);
    testing::internal::CaptureStderr();
    bool   ok = token_dict_load(path.c_str());
    string err = testing::internal::GetCapturedStderr();
    EXPECT_FALSE(ok);
    EXPECT_NE(err.find(row.message), string::npos) << err;
    EXPECT_EQ(token_dict_count(type), 0u);

  }

  // The start of the mutator stops with the message
  string bad = write_file("bad.json", "{" + key + ": [\"\"]}");
  EXPECT_EXIT(
      {

        setenv("TOKEN_DICT", bad.c_str(), 1);
        afl_custom_init(nullptr, 0);

      },

      testing::ExitedWithCode(1), "TOKEN_DICT");

}

TEST_F(TokenTexts, CandidatesOfANode) {

  if (!token_keys_exist()) GTEST_SKIP() << kNoTokenKey;
  uint32_t type = number_type();
  ASSERT_NE(type, 0u);
  ASSERT_TRUE(token_dict_load(number_dict(type, {"1", "7"}).c_str()));
  tree_t *tree = parsed(kNumbers);
  ASSERT_NE(tree, nullptr);
  vector<token> tokens = tokens_of(tree);
  token_list_t  list;
  token_list_init(&list);
  ASSERT_TRUE(token_list_build(&list, tree));
  ASSERT_EQ(list.n, tokens.size());

  bool saw_one = false, saw_fraction = false;
  for (uint32_t e = 0; e < list.n; ++e) {

    const token_entry_t &entry = list.entries[e];
    const token         *tok = nullptr;
    for (const token &t : tokens)
      if (t.node == entry.node) tok = &t;
    ASSERT_NE(tok, nullptr);
    SCOPED_TRACE(tok->text);

    // The expected candidates of each source
    set<string> want[TOKEN_SOURCES];
    for (uint32_t i = 0; i < token_dict_count(tok->type); ++i) {

      token_text_t t = token_dict_text(tok->type, i);
      want[TOKEN_SOURCE_DICT].insert(string((const char *)t.text, t.len));

    }

    for (const token &t : tokens)
      if (t.type == tok->type) want[TOKEN_SOURCE_TREE].insert(t.text);
    if (all_digits(tok->text))
      want[TOKEN_SOURCE_NUMBER].insert(kBoundary.begin(), kBoundary.end());
    for (set<string> &w : want)
      w.erase(tok->text);

    uint32_t counts[TOKEN_SOURCES];
    token_candidate_counts(&list, e, counts);
    for (int s = 0; s < TOKEN_SOURCES; ++s) {

      set<string> got;
      for (uint32_t k = 0; k < counts[s]; ++k) {

        token_text_t t = token_candidate(&list, e, s, k);
        got.insert(string((const char *)t.text, t.len));

      }

      EXPECT_EQ(got.size(), counts[s]) << s;  // no repeated text
      EXPECT_EQ(got, want[s]) << s;

    }

    if (tok->text == "1") {

      saw_one = true;
      EXPECT_EQ(want[TOKEN_SOURCE_DICT], set<string>({"7"}));
      EXPECT_EQ(want[TOKEN_SOURCE_TREE].count("22"), 1u);
      EXPECT_EQ(counts[TOKEN_SOURCE_NUMBER], TOKEN_NUMBERS - 1);

    }

    if (tok->text == "1.5") {

      saw_fraction = true;
      EXPECT_EQ(counts[TOKEN_SOURCE_NUMBER], 0u);

    }

  }

  EXPECT_TRUE(saw_one);
  EXPECT_TRUE(saw_fraction);
  token_list_free(&list);
  tree_free(tree);

}

TEST_F(TokenStage, ReplacesOneTokenText) {

  if (!token_keys_exist()) GTEST_SKIP() << kNoTokenKey;
  uint32_t type = number_type();
  ASSERT_NE(type, 0u);
  const vector<string> dict = {"7", "1"};
  string               entry = write_entry("x", kNumbers);
  ASSERT_NO_FATAL_FAILURE(start_token_steps(number_dict(type, dict)));
  tree_t *tree = parsed(kNumbers);
  ASSERT_NE(tree, nullptr);
  vector<token> tokens = tokens_of(tree);
  tree_free(tree);

  ASSERT_EQ(afl_custom_queue_get(data, (const uint8_t *)entry.c_str()), 1);
  vector<string> outputs = fuzz(200);
  bool           saw[TOKEN_SOURCES] = {false, false, false};
  for (const string &out : outputs) {

    ASSERT_FALSE(out.empty());
    // The output is the input with the text of exactly one token replaced
    // by a candidate text
    bool found = one_token_replaced(kNumbers, tokens, type, dict, out, saw);
    EXPECT_TRUE(found) << out;

  }

  // The step picks the source first, so each source gives outputs
  EXPECT_TRUE(saw[TOKEN_SOURCE_DICT]);
  EXPECT_TRUE(saw[TOKEN_SOURCE_TREE]);
  EXPECT_TRUE(saw[TOKEN_SOURCE_NUMBER]);
  EXPECT_STREQ(afl_custom_describe(data, 64), "op:gm-token");

}

TEST_F(TokenStage, TheNewNodeHasTheParsedShape) {

  if (!token_keys_exist()) GTEST_SKIP() << kNoTokenKey;
  uint32_t type = number_type();
  ASSERT_NE(type, 0u);
  string entry = write_entry("x", kNumbers);
  ASSERT_NO_FATAL_FAILURE(
      start_token_steps(number_dict(type, {"7", "9007199254740993"})));
  ASSERT_EQ(afl_custom_queue_get(data, (const uint8_t *)entry.c_str()), 1);
  for (int i = 0; i < 40; ++i) {

    // Check the edit of each output before the next call
    string out = fuzz(1)[0];
    ASSERT_FALSE(out.empty());
    SCOPED_TRACE(out);
    // The new subtree is a token node with an unknown rule and one leaf
    const tree_edit_t *edit = &data->out_edit;
    ASSERT_EQ(edit->count, 1u);
    const ftree_t *donor = &edit->scratch[edit->repl[0].slot];
    ASSERT_EQ(donor->n, 2u);
    EXPECT_TRUE(node_type_is_token[donor->nodes[0].type]);
    EXPECT_EQ(donor->nodes[0].rule, RULE_ID_UNKNOWN);
    EXPECT_EQ(donor->nodes[1].type, 0u);
    EXPECT_EQ(donor->nodes[1].rule, 0u);

    // The tree of the output is the tree that the parser gives for its bytes
    tree_t *kept = tree_edit_apply(data->tree_cur, edit);
    tree_t *again = parsed(out);
    ASSERT_NE(kept, nullptr);
    ASSERT_NE(again, nullptr);
    ASSERT_TRUE(tree_to_buf(kept));
    EXPECT_EQ(string((const char *)kept->data_buf, kept->data_len), out);
    EXPECT_TRUE(tree_equal(kept, again));
    tree_free(kept);
    tree_free(again);

  }

}

// The token stage takes the share N / (N + W) of the steps that are not rules
// steps (the slots), at fixed places. W is the sum of the weights of the
// random, random recursive, and splicing mutations of the pick. A counter
// for the whole run gives the places, so the share does not depend on the
// length of a pick, on FUZZ_STEPS_MAX, or on the adaptive weights.
TEST_F(TokenStage, StepsAreAShareOfThePick) {

  if (!token_keys_exist()) GTEST_SKIP() << kNoTokenKey;
  string entry = write_entry("x", kNumbers);
  const struct {

    const char *mode, *max;

  } rows[] = {{"fixed", "0"}, {"adaptive", "0"}, {"fixed", "700"}};

  for (const auto &row : rows) {

    SCOPED_TRACE(string(row.mode) + " " + row.max);
    ASSERT_NO_FATAL_FAILURE(start({{"TOKEN_MUTATION_STEPS", "200"},
                                   {"RANDOM_MUTATION_STEPS", "200"},
                                   {"RANDOM_RECURSIVE_MUTATION_STEPS", "200"},
                                   {"SPLICING_MUTATION_STEPS", "200"},
                                   {"RULES_MUTATION_STEPS", "0"},
                                   {"FUZZ_STEPS_MAX", row.max},
                                   {"STAGE_WEIGHTS", row.mode}}));
    ASSERT_EQ(afl_custom_queue_get(data, (const uint8_t *)entry.c_str()), 1);
    grammar_mutator_fuzz_steps(data);
    // The weight of the random recursive mutation counts only for a tree
    // with a recursion
    uint64_t weights = data->total_random_mutation_steps +
                       data->total_random_recursive_mutation_steps +
                       data->total_splicing_mutation_steps;
    ASSERT_EQ((200 + weights) % 200, 0u);
    uint64_t every = (200 + weights) / 200;
    // 1000 calls: FUZZ_STEPS_MAX=700 ends the steps of the pick at 700
    uint32_t         steps = string(row.max) == "0" ? 1000 : 700;
    vector<uint32_t> token_steps;
    for (uint32_t k = 0; k < 1000; ++k) {

      data->described_stage = UINT8_MAX;
      fuzz(1);
      if (k >= steps) EXPECT_EQ(data->described_stage, UINT8_MAX) << k;
      if (data->described_stage == MUTATOR_STAGE_TOKEN)
        token_steps.push_back(k);

    }

    ASSERT_EQ(token_steps.size(), steps / every);
    for (uint32_t i = 0; i < token_steps.size(); ++i)
      EXPECT_EQ(token_steps[i], every * i + every - 1) << i;

  }

}

// The stages of `calls` fuzz calls of one pick of `entry`. A call with no
// output gives UINT8_MAX.
static vector<int> pick_stages(my_mutator_t *data, const string &entry,
                               int calls) {

  vector<int> stages;
  EXPECT_EQ(afl_custom_queue_get(data, (const uint8_t *)entry.c_str()), 1);
  grammar_mutator_fuzz_steps(data);
  for (int k = 0; k < calls; ++k) {

    data->described_stage = UINT8_MAX;
    uint8_t *buf = nullptr;
    afl_custom_fuzz(data, nullptr, 0, &buf, nullptr, 0, 1 << 20);
    stages.push_back(data->described_stage);

  }

  return stages;

}

// The rules steps keep every second step while the entry has rules pairs
// left, as with no token step. The token stage takes one quarter of the
// other steps with N = 1000 and the default weights.
TEST_F(TokenStage, RulesStepsKeepTheirTurn) {

  if (!token_keys_exist()) GTEST_SKIP() << kNoTokenKey;
  string      entry = write_entry("x", kNumbers);
  vector<int> stages[2];
  for (int run = 0; run < 2; ++run) {

    ASSERT_NO_FATAL_FAILURE(start({{"TOKEN_MUTATION_STEPS", run ? "1000" : "0"},
                                   {"FUZZ_STEPS_MAX", "0"}}));
    stages[run] = pick_stages(data, entry, 400);

  }

  ASSERT_EQ(data->total_random_recursive_mutation_steps, 1000u)
      << "the tree has a recursion";
  size_t rules = 0, slots = 0, tokens = 0;
  for (size_t k = 0; k < stages[1].size(); ++k) {

    bool rule[2] = {stages[0][k] == MUTATOR_STAGE_RULES,
                    stages[1][k] == MUTATOR_STAGE_RULES};
    EXPECT_EQ(rule[0], rule[1]) << k;
    if (rule[1]) {

      ++rules;
      EXPECT_EQ(k % 2, 0u) << k;

    } else {

      ++slots;
      if (stages[1][k] == MUTATOR_STAGE_TOKEN) ++tokens;

    }

  }

  EXPECT_GT(rules, 5u);
  EXPECT_EQ(tokens, slots / 4);

}

// With rules pairs left and the three other weights 0, the rules steps and
// the token steps take turns
TEST_F(TokenStage, RulesAndTokenStepsTakeTurns) {

  if (!token_keys_exist()) GTEST_SKIP() << kNoTokenKey;
  string entry = write_entry("x", kNumbers);
  ASSERT_NO_FATAL_FAILURE(start({{"TOKEN_MUTATION_STEPS", "50"},
                                 {"RANDOM_MUTATION_STEPS", "0"},
                                 {"RANDOM_RECURSIVE_MUTATION_STEPS", "0"},
                                 {"SPLICING_MUTATION_STEPS", "0"},
                                 {"FUZZ_STEPS_MAX", "0"}}));
  vector<int> stages = pick_stages(data, entry, 20);
  ASSERT_GE(data->total_rules_mutation_steps, 10u);
  for (size_t k = 0; k < stages.size(); ++k)
    EXPECT_EQ(stages[k], k % 2 ? MUTATOR_STAGE_TOKEN : MUTATOR_STAGE_RULES)
        << k;

}

// With no rules pairs and the three other weights 0, each step is a token
// step
TEST_F(TokenStage, EachStepIsATokenStepWithNoOtherStage) {

  if (!token_keys_exist()) GTEST_SKIP() << kNoTokenKey;
  string entry = write_entry("x", kNumbers);
  ASSERT_NO_FATAL_FAILURE(start_token_steps(""));
  for (int stage : pick_stages(data, entry, 50))
    EXPECT_EQ(stage, MUTATOR_STAGE_TOKEN);

}

// A small weight keeps its share over many short picks: the counter runs
// over the whole run, so a pick does not start with a token step
TEST_F(TokenStage, ASmallWeightKeepsItsShareOverManyPicks) {

  if (!token_keys_exist()) GTEST_SKIP() << kNoTokenKey;
  string entry = write_entry("x", kNumbers);
  ASSERT_NO_FATAL_FAILURE(
      start({{"TOKEN_MUTATION_STEPS", "1"}, {"RULES_MUTATION_STEPS", "0"}}));
  size_t   tokens = 0, slots = 0;
  uint64_t weights = 0;
  for (int pick = 0; pick < 600; ++pick) {

    for (int stage : pick_stages(data, entry, 10)) {

      ++slots;
      if (stage == MUTATOR_STAGE_TOKEN) ++tokens;

    }

    weights = 1 + data->total_random_mutation_steps +
              data->total_random_recursive_mutation_steps +
              data->total_splicing_mutation_steps;

  }

  double share = (double)slots / (double)weights;
  EXPECT_LE(std::abs((double)tokens - share), 1.0) << tokens << " " << share;

}

// The token outputs do not count for the adaptive weights
TEST_F(TokenStage, TokenOutputsDoNotCountForTheAdaptiveWeights) {

  if (!token_keys_exist()) GTEST_SKIP() << kNoTokenKey;
  string entry = write_entry("x", kNumbers);
  setenv("STAGE_WEIGHTS", "adaptive", 1);
  ASSERT_NO_FATAL_FAILURE(start_token_steps(""));
  ASSERT_EQ(afl_custom_queue_get(data, (const uint8_t *)entry.c_str()), 1);
  size_t outputs = 0;
  for (const string &out : fuzz(50))
    if (!out.empty()) ++outputs;
  EXPECT_EQ(outputs, 50u);
  EXPECT_EQ(data->stage_weights.period_outputs, 0u);

}

// A token step can replace a token node that a token step made
TEST_F(TokenStage, ASecondStepOnAReplacedNode) {

  if (!token_keys_exist()) GTEST_SKIP() << kNoTokenKey;
  uint32_t type = number_type();
  ASSERT_NE(type, 0u);
  const vector<string> dict = {"7", "65"};
  string               entry = write_entry("x", kNumbers);
  ASSERT_NO_FATAL_FAILURE(start_token_steps(number_dict(type, dict)));
  ASSERT_EQ(afl_custom_queue_get(data, (const uint8_t *)entry.c_str()), 1);
  string first = fuzz(1)[0];
  ASSERT_FALSE(first.empty());
  tree_t *kept = tree_edit_apply(data->tree_cur, &data->out_edit);
  ASSERT_NE(kept, nullptr);
  ASSERT_TRUE(tree_to_buf(kept));
  ASSERT_EQ(string((const char *)kept->data_buf, kept->data_len), first);
  uint32_t replaced = data->out_edit.repl[0].node;

  vector<token> tokens = tokens_of(kept);
  token_list_t  list;
  token_list_init(&list);
  ASSERT_TRUE(token_list_build(&list, kept));
  bool picked = false;
  for (uint32_t i = 0; i < list.n_picks; ++i)
    if (list.entries[list.picks[i]].node == replaced) picked = true;
  EXPECT_TRUE(picked);

  tree_edit_t edit;
  tree_edit_init(&edit);
  bool     saw[TOKEN_SOURCES] = {false, false, false};
  uint8_t *buf = nullptr;
  size_t   size = 0, len = 0;
  size_t   on_replaced = 0;
  for (int i = 0; i < 100; ++i) {

    ASSERT_TRUE(token_mutation(kept, &list, &edit));
    ASSERT_TRUE(tree_edit_bytes(kept, &edit, &buf, &size, &len));
    string out((const char *)buf, len);
    EXPECT_TRUE(one_token_replaced(first, tokens, type, dict, out, saw)) << out;
    if (edit.repl[0].node == replaced) ++on_replaced;

  }

  EXPECT_GT(on_replaced, 0u);
  free(buf);
  tree_edit_free(&edit);
  token_list_free(&list);
  tree_free(kept);

}

// A dictionary text with a NUL byte reaches the output, the tree of the
// output, and its tree file
TEST_F(TokenStage, ATextWithANulByteWorks) {

  if (!token_keys_exist()) GTEST_SKIP() << kNoTokenKey;
  uint32_t type = number_type();
  ASSERT_NE(type, 0u);
  const string nul(
      "4\0"
      "2",
      3);
  string path = write_file(
      "dict.json", "{" + json_quote(key_of(type)) + R"(: ["4\u00002"]})");
  string entry = write_entry("x", kNumbers);
  ASSERT_NO_FATAL_FAILURE(start_token_steps(path));
  ASSERT_EQ(afl_custom_queue_get(data, (const uint8_t *)entry.c_str()), 1);
  bool seen = false;
  for (int i = 0; i < 200 && !seen; ++i) {

    string out = fuzz(1)[0];
    if (out.find(nul) == string::npos) continue;
    seen = true;
    tree_t *kept = tree_edit_apply(data->tree_cur, &data->out_edit);
    ASSERT_NE(kept, nullptr);
    string file = (dir / "tree").string();
    ASSERT_TRUE(write_tree_to_file(kept, file.c_str()));
    tree_t *again = read_tree_from_file(file.c_str());
    ASSERT_NE(again, nullptr);
    ASSERT_TRUE(tree_to_buf(again));
    EXPECT_EQ(string((const char *)again->data_buf, again->data_len), out);
    EXPECT_TRUE(tree_equal(kept, again));
    tree_free(kept);
    tree_free(again);

  }

  EXPECT_TRUE(seen);

}

TEST_F(TokenStage, NoCandidateGivesNoOutput) {

  if (!token_keys_exist()) GTEST_SKIP() << kNoTokenKey;
  // Each token of "[]" is the only one of its type, and it has no digits
  string empty = write_entry("empty", "[]");
  string one = write_entry("one", "[1]");
  ASSERT_NO_FATAL_FAILURE(start_token_steps(""));
  ASSERT_EQ(afl_custom_queue_get(data, (const uint8_t *)empty.c_str()), 1);
  ASSERT_NE(data->tree_cur, nullptr);
  for (const string &out : fuzz(20))
    EXPECT_TRUE(out.empty()) << out;

  // A number has the boundary numbers as candidates
  ASSERT_EQ(afl_custom_queue_get(data, (const uint8_t *)one.c_str()), 1);
  for (const string &out : fuzz(20))
    EXPECT_FALSE(out.empty());

}

// With the settings off, the outputs do not change. A JSON grammar ignores
// the settings, with one warning.
TEST_F(TokenStage, OffGivesTheSameOutputs) {

  tree_t *tree = generated_tree(1, 100, 100, [](tree_t *t) {

    if (!tree_to_buf(t) || t->data_len < 4) return false;
    tree_t *p = tree_from_buf(t->data_buf, t->data_len);
    tree_free(p);
    return p != nullptr;

  });

  ASSERT_NE(tree, nullptr);
  string entry =
      write_entry("x", string((const char *)tree->data_buf, tree->data_len));
  tree_free(tree);
  string dict = token_keys_exist() ? number_dict(number_type(), {"7", "8"})
                                   : write_file("dict.json", "{}");

  vector<string> outputs[2];
  string         err;
  for (int run = 0; run < 2; ++run) {

    vector<std::pair<string, string>> env;
    if (run == 1 && token_keys_exist())
      env = {{"TOKEN_DICT", dict},
             {"TOKEN_DICT_PERCENT", "0"},
             {"TOKEN_MUTATION_STEPS", "0"}};
    if (run == 1 && !token_keys_exist())
      // Bad values give no other warning
      env = {{"TOKEN_DICT", dict},
             {"TOKEN_DICT_PERCENT", "x"},
             {"TOKEN_MUTATION_STEPS", "y"}};
    testing::internal::CaptureStderr();
    start(env);
    err = testing::internal::GetCapturedStderr();
    ASSERT_NE(data, nullptr);
    ASSERT_EQ(afl_custom_queue_get(data, (const uint8_t *)entry.c_str()), 1);
    outputs[run] = fuzz(300);
    stop();

  }

  EXPECT_EQ(outputs[0], outputs[1]);
  size_t real = 0;
  for (const string &out : outputs[0])
    if (!out.empty()) ++real;
  EXPECT_GT(real, 200u);
  if (!token_keys_exist()) {

    size_t lines = 0;
    for (char c : err)
      if (c == '\n') ++lines;
    EXPECT_EQ(lines, 1u) << err;
    EXPECT_NE(err.find("TOKEN_DICT"), string::npos) << err;

  } else {

    EXPECT_EQ(err, "");

  }

}

TEST_F(TokenStage, HasItsOwnStatisticsRow) {

  bool   tokens = token_keys_exist();
  string entry = write_entry("x", kNumbers);
  setenv("GRAMMAR_MUTATOR_STATS_SECONDS", "3600", 1);
  ASSERT_NO_FATAL_FAILURE(start_token_steps(""));
  size_t outputs = 0;
  if (tokens) {

    ASSERT_EQ(afl_custom_queue_get(data, (const uint8_t *)entry.c_str()), 1);
    for (const string &out : fuzz(30))
      if (!out.empty()) ++outputs;
    EXPECT_EQ(outputs, 30u);

  } else {

    // The stats file opens at the first entry
    afl_custom_queue_get(data, (const uint8_t *)entry.c_str());

  }

  stop();

  std::ifstream in(dir / "out" / "default" / MUTATOR_STATS_FILE_NAME);
  string        header, line, last;
  ASSERT_TRUE((bool)std::getline(in, header));
  while (std::getline(in, line))
    last = line;
  // The token columns are the last columns
  const string columns =
      ", token_outputs, token_ok, token_syntax, token_error, token_other, "
      "token_none";
  ASSERT_GE(header.size(), columns.size());
  EXPECT_EQ(header.substr(header.size() - columns.size()), columns);

  vector<string> names, values;
  for (const string *text : {&header, &last}) {

    vector<string> &out = text == &header ? names : values;
    size_t          start = text == &header ? 2 : 0;  // "# "
    for (;;) {

      size_t end = text->find(", ", start);
      out.push_back(text->substr(start, end - start));
      if (end == string::npos) break;
      start = end + 2;

    }

  }

  ASSERT_EQ(names.size(), values.size());
  auto value = [&](const string &name) {

    for (size_t i = 0; i < names.size(); ++i)
      if (names[i] == name) return values[i];
    return string("<none>");

  };

  EXPECT_EQ(value("token_outputs"), std::to_string(outputs));
  EXPECT_EQ(value("fuzz_outputs"), std::to_string(outputs));
  EXPECT_EQ(value("random_outputs"), "0");

}

TEST_F(TokenDict, TheGeneratorWritesDictionaryTexts) {

  if (!token_keys_exist()) GTEST_SKIP() << kNoTokenKey;
  uint32_t type = number_type();
  ASSERT_NE(type, 0u);
  // The generator does not make such long numbers by chance
  const set<string> dict = {"1234567890987654321", "98765432123456789"};
  ASSERT_TRUE(token_dict_load(
      number_dict(type, vector<string>(dict.begin(), dict.end())).c_str()));
  tree_t *tree = parsed(kNumbers);
  ASSERT_NE(tree, nullptr);
  ASSERT_TRUE(tree_get_size(tree));

  // A root of the new subtree always comes from its generator function. A
  // node below it can come from a copied minimal tree, which keeps its text.
  for (uint32_t percent : {100u, 0u}) {

    SCOPED_TRACE(percent);
    token_dict_set_percent(percent);
    random_set_seed(1);
    tree_edit_t edit;
    tree_edit_init(&edit);
    size_t roots = 0, below = 0, below_dict = 0;
    for (int i = 0; i < 300; ++i) {

      ASSERT_TRUE(random_mutation(tree, &edit));
      const ftree_t *t = &edit.scratch[0];
      for (uint32_t k = 0; k < t->n; ++k) {

        if (t->nodes[k].type != type) continue;
        string text = subtree_text(t, k);
        bool   in_dict = dict.count(text) == 1;
        if (k == 0)
          ++roots;
        else
          ++below;
        if (in_dict) {

          if (k) ++below_dict;
          EXPECT_EQ(t->nodes[k].rule, RULE_ID_UNKNOWN);
          EXPECT_EQ(t->nodes[k].size, 2u);

        }

        if (percent == 0) EXPECT_FALSE(in_dict) << text;
        if (percent == 100 && k == 0) EXPECT_TRUE(in_dict) << text;

      }

    }

    EXPECT_GT(roots, 0u);
    EXPECT_GT(below, 0u);
    // With 100 percent, the children of the generator get texts too
    if (percent == 100) EXPECT_GT(below_dict, 0u);
    tree_edit_free(&edit);

  }

  tree_free(tree);

}

TEST_F(TokenDict, EachSubtreeGivesTheLengthOfItsText) {

  if (!token_keys_exist()) GTEST_SKIP() << kNoTokenKey;
  uint32_t type = number_type();
  ASSERT_NE(type, 0u);
  // A text above the limit leaves a negative length for the next siblings.
  // Each of them gets its minimal tree, and must give the length of that tree.
  ASSERT_TRUE(token_dict_load(number_dict(type, {string(200, '7')}).c_str()));
  token_dict_set_percent(100);
  gen_token_hook = token_dict_gen_hook;
  random_set_seed(1);
  ftree_t t;
  ftree_init(&t);
  size_t n_types = sizeof(gen_funcs) / sizeof(gen_funcs[0]), checked = 0;
  for (uint32_t gen_type = 1; gen_type < n_types; ++gen_type) {

    // The limit fits the root, so only the children can get a minimal tree
    for (int extra = 0; extra <= 40; extra += 4) {

      int max_len = (int)node_min_lens[gen_type] + extra;
      ftree_clear(&t);
      int consumed = 0;
      if (gen_funcs[gen_type](&t, FT_NONE, max_len, &consumed, -1) == FT_NONE)
        continue;
      EXPECT_FALSE(t.oom);
      EXPECT_EQ((uint32_t)consumed, t.vals_len)
          << node_type_str((int)gen_type) << " max_len=" << max_len;
      ++checked;

    }

  }

  gen_token_hook = NULL;
  ftree_free(&t);
  EXPECT_GT(checked, 0u);

}
