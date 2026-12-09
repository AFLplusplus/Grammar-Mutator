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
class TokenDict : public TokenTest {};

TEST_F(TokenTexts, ReadsTheDictionary) {

  if (!token_keys_exist()) GTEST_SKIP() << kNoTokenKey;
  uint32_t type = number_type();
  ASSERT_NE(type, 0u);
  // A repeated text and a repeated key count once. An escape gives its byte.
  string path =
      write_file("dict.json", "{" + json_quote(key_of(type)) +
                                  ": [\"7\", \"a\\u0041\", \"7\"]," +
                                  json_quote(key_of(type)) + ": [\"" +
                                  string(TOKEN_TEXT_MAX, 'x') + "\"]}");
  ASSERT_TRUE(token_dict_load(path.c_str()));
  set<string> texts;
  for (uint32_t i = 0; i < token_dict_count(type); ++i) {

    token_text_t t = token_dict_text(type, i);
    texts.insert(string((const char *)t.text, t.len));

  }

  EXPECT_EQ(token_dict_count(type), 3u);
  EXPECT_EQ(texts, set<string>({"7", "aA", string(TOKEN_TEXT_MAX, 'x')}));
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
