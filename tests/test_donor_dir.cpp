/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

 */

// The donor files of DONOR_DIR: the mutator adds the subtrees of each file
// of the folder to the chunk store at the start. The tests work with each
// sample grammar: the donor files are generated trees that the parser of the
// build parses again.

#include <sys/stat.h>
#include <unistd.h>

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
#include "chunk_store.h"
#include "f1_c_fuzz.h"
#include "tree.h"
#include "tree_mutation.h"
#include "utils.h"
#include "../src/chunk_store_internal.h"

namespace fs = std::filesystem;
using std::string;
using std::vector;

static const char *const kTooFewTrees =
    "the grammar gives too few different trees that the parser parses again";

// A test case that is not UTF-8, so the parser rejects it
static const string kNotUtf8 = "\xff\xfe\n";

// The settings that change the store or the outputs. A value in the shell
// must not change the tests.
static const char *const kSettings[] = {

    "DONOR_DIR",
    "OUTPUT_HASHES",
    "STAGE_WEIGHTS",
    "RULES_MUTATION_STEPS",
    "RANDOM_MUTATION_STEPS",
    "RANDOM_RECURSIVE_MUTATION_STEPS",
    "SPLICING_MUTATION_STEPS",
    "TRIMMING_STEPS",
    "RULES_MUTATION_ONCE",
    "FUZZ_STEPS_MAX",
    "ALTERNATIVE_WEIGHTS",
    "CHUNK_STORE_MAX_MB",
    "SPLICE_RARE_DONORS",
    "SPLICE_MAX_NODES",
    "POOL_FIRST_PERCENT",
    "REGEN_SIZE_FACTOR",
    "GRAMMAR_MUTATOR_STATS_SECONDS",
    "PARSE_CACHE_STATES",
    "PARSE_TIME_BUDGET_MS"};

// The bytes of a tree
static string tree_text(tree_t *tree) {

  if (!tree_to_buf(tree)) return "";
  return string((const char *)tree->data_buf, tree->data_len);

}

// Up to `n` texts of generated trees. Each text is not empty, the parser
// gives a tree for it in 200 ms, and no text is a part of another text. So the
// root of each text is a new chunk. A small tree is often a part of a larger
// one, so the function takes the longest texts first. The time limit leaves
// out a text that an ambiguous grammar parses very slowly.
static vector<string> generated_donor_texts(size_t n) {

  // A budget after its warm-up, with a limit of 200 ms for each parse
  parse_budget_t *budget = parse_budget_create();
  if (!budget) return {};
  parse_budget_set_min_ns(budget, 200 * 1000 * 1000);
  for (int i = 0; i < PARSE_BUDGET_WARMUP; ++i)
    parse_budget_record(budget, 1, 1000);

  std::set<string> generated;
  for (uint64_t seed = 1; seed <= 200; ++seed) {

    random_set_seed(seed);
    tree_t *tree = gen_init__(1000);
    string  text = tree ? tree_text(tree) : "";
    tree_free(tree);
    if (!text.empty()) generated.insert(text);

  }

  vector<string> longest(generated.begin(), generated.end());
  std::stable_sort(
      longest.begin(), longest.end(),
      [](const string &a, const string &b) { return a.size() > b.size(); });

  vector<string> texts;
  for (const string &text : longest) {

    if (texts.size() == n) break;
    bool part = false;
    for (const string &t : texts)
      if (t.find(text) != string::npos) part = true;
    if (part) continue;

    parse_status_t status = PARSE_OK;
    tree_t        *parsed =
        tree_parse((const uint8_t *)text.data(), text.size(), budget, &status);
    if (!parsed) continue;
    tree_free(parsed);
    texts.push_back(text);

  }

  parse_budget_free(budget);
  return texts;

}

// The largest number of donor texts that a test uses
static const size_t kMaxDonorTexts = 6;

// The first `n` (at most kMaxDonorTexts) texts of generated_donor_texts. The
// generation runs once for all tests.
static vector<string> donor_texts(size_t n) {

  static const vector<string> all = generated_donor_texts(kMaxDonorTexts);
  return vector<string>(all.begin(), all.begin() + std::min(n, all.size()));

}

// The text of the chunk `id`
static string chunk_text(uint32_t id) {

  string text(chunk_store_text_len(id), '\0');
  if (!chunk_store_write_text(id, (uint8_t *)text.data())) return "<none>";
  return text;

}

// The first chunk with the text `text`, or CHUNK_NONE
static uint32_t chunk_with_text(const string &text) {

  for (uint32_t id = 0; id < chunk_store_count(); ++id)
    if (chunk_store_text_len(id) == text.size() && chunk_text(id) == text)
      return id;
  return CHUNK_NONE;

}

// The type and the text of each chunk, in the order of the ids
static vector<string> store_contents() {

  vector<string> all;
  for (uint32_t id = 0; id < chunk_store_count(); ++id)
    all.push_back(std::to_string(chunk_store_type(id)) + ":" + chunk_text(id));
  return all;

}

static void write_file(const fs::path &path, const string &bytes) {

  std::ofstream(path, std::ios::binary) << bytes;

}

class DonorDir : public ::testing::Test {

 protected:
  fs::path      dir, donors, queue;
  my_mutator_t *data = nullptr;
  string        printed;
  size_t        saved_steps[4];

  void SetUp() override {

    for (const char *name : kSettings)
      unsetenv(name);
    string tmpl = (fs::temp_directory_path() / "gm_donor_XXXXXX").string();
    ASSERT_NE(mkdtemp(tmpl.data()), nullptr);
    dir = tmpl;
    donors = dir / "donors";
    queue = dir / "out" / "default" / "queue";
    fs::create_directories(donors);
    fs::create_directories(queue);
    tree_set_max_len(100);
    saved_steps[0] = default_rules_mutation_steps;
    saved_steps[1] = default_random_mutation_steps;
    saved_steps[2] = default_random_recursive_mutation_steps;
    saved_steps[3] = default_splicing_mutation_steps;

  }

  void TearDown() override {

    stop();
    default_rules_mutation_steps = saved_steps[0];
    default_random_mutation_steps = saved_steps[1];
    default_random_recursive_mutation_steps = saved_steps[2];
    default_splicing_mutation_steps = saved_steps[3];
    std::error_code ec;
    fs::remove_all(dir, ec);
    for (const char *name : kSettings)
      unsetenv(name);

  }

  // Start the mutator with DONOR_DIR set to `folder`, or unset for NULL. Keep
  // the text that the start prints in `printed`.
  void start(const char *folder) {

    if (folder)
      setenv("DONOR_DIR", folder, 1);
    else
      unsetenv("DONOR_DIR");
    testing::internal::CaptureStderr();
    data = afl_custom_init(nullptr, 0);  // fixed random seed
    printed = testing::internal::GetCapturedStderr();
    unsetenv("DONOR_DIR");
    ASSERT_NE(data, nullptr);

  }

  void stop() {

    if (data) afl_custom_deinit(data);
    data = nullptr;

  }

  // End the warm-up of the parse budget and set a limit of 1 ns, so that each
  // later parse passes the time limit
  void force_parse_limit() {

    ASSERT_NE(data->budget, nullptr);
    parse_budget_set_min_ns(data->budget, 1);
    for (int i = 0; i < PARSE_BUDGET_WARMUP; ++i)
      parse_budget_record(data->budget, 1, 1000);

  }

  // Load the donor files of `folder` into the started mutator, and keep the
  // text that the load prints in `printed`
  void load(const fs::path &folder) {

    testing::internal::CaptureStderr();
    grammar_mutator_load_donors(data, folder.c_str());
    printed = testing::internal::GetCapturedStderr();

  }

  // Give the seed `text` to the mutator as a new entry, pick it, and return
  // `n` fuzz outputs
  vector<string> outputs_of_seed(const string &text, size_t n) {

    const fs::path fn = queue / "seed";
    write_file(fn, text);
    afl_custom_queue_new_entry(data, (const uint8_t *)fn.c_str(), nullptr);
    vector<string> outs;
    if (afl_custom_queue_get(data, (const uint8_t *)fn.c_str()) != 1)
      return outs;
    for (size_t i = 0; i < n; ++i) {

      uint8_t *buf = nullptr;
      size_t   len =
          afl_custom_fuzz(data, nullptr, 0, &buf, nullptr, 0, (size_t)1 << 20);
      outs.push_back(buf ? string((const char *)buf, len) : "<none>");

    }

    return outs;

  }

};

// The store holds the subtrees of each donor file, also the whole file. A
// donor file is not a queue entry, so it gets no tree file.
TEST_F(DonorDir, AddsTheSubtreesOfEachFile) {

  vector<string> texts = donor_texts(3);
  if (texts.size() < 3) GTEST_SKIP() << kTooFewTrees;
  for (size_t i = 0; i < texts.size(); ++i)
    write_file(donors / ("d" + std::to_string(i)), texts[i]);

  ASSERT_NO_FATAL_FAILURE(start(nullptr));
  EXPECT_EQ(chunk_store_count(), 0u);
  for (const string &text : texts)
    EXPECT_EQ(chunk_with_text(text), CHUNK_NONE);
  stop();

  ASSERT_NO_FATAL_FAILURE(start(donors.c_str()));
  EXPECT_EQ(data->donor_files, 3u);
  EXPECT_EQ(data->donor_failed, 0u);
  for (const string &text : texts) {

    uint32_t id = chunk_with_text(text);
    EXPECT_NE(id, CHUNK_NONE) << text;
    // The root of the file has a nonterminal type, so a splice can pick it
    if (id != CHUNK_NONE) EXPECT_NE(chunk_store_type(id), 0u);

  }

  size_t files = 0;
  for (const auto &entry : fs::recursive_directory_iterator(dir)) {

    EXPECT_NE(entry.path().filename(), "trees") << entry.path();
    if (entry.is_regular_file()) ++files;

  }

  EXPECT_EQ(files, 3u);

}

// A splice of a seed puts a subtree of a donor file into an output
TEST_F(DonorDir, ASpliceCanUseADonorSubtree) {

  vector<string> texts = donor_texts(5);
  if (texts.size() < 5) GTEST_SKIP() << kTooFewTrees;
  const string seed = texts[0];
  for (size_t i = 1; i < texts.size(); ++i)
    write_file(donors / ("d" + std::to_string(i)), texts[i]);

  // The texts of the donor chunks of a nonterminal type that the seed does
  // not hold
  ASSERT_NO_FATAL_FAILURE(start(donors.c_str()));
  vector<string> donor_only;
  for (uint32_t id = 0; id < chunk_store_count(); ++id) {

    string text = chunk_text(id);
    if (chunk_store_type(id) && !text.empty() &&
        seed.find(text) == string::npos)
      donor_only.push_back(text);

  }

  stop();
  ASSERT_FALSE(donor_only.empty());

  // Count the outputs of the splicing mutation that hold a donor-only text
  auto hits = [&](const char *folder) {

    default_rules_mutation_steps = 0;
    default_random_mutation_steps = 0;
    default_random_recursive_mutation_steps = 0;
    default_splicing_mutation_steps = 1;
    setenv("OUTPUT_HASHES", "0", 1);
    start(folder);
    size_t count = 0;
    for (const string &out : outputs_of_seed(seed, 300)) {

      for (const string &text : donor_only) {

        if (out.find(text) == string::npos) continue;
        ++count;
        break;

      }

    }

    stop();
    return count;

  };

  size_t with_donors = hits(donors.c_str());
  size_t without_donors = hits(nullptr);
  EXPECT_GT(with_donors, without_donors);

}

// A file that does not parse, an empty file, and a file above the size limit
// count as failed. A sub-folder and a link are left out and not counted.
TEST_F(DonorDir, AFileThatDoesNotParseIsLeftOut) {

  vector<string> texts = donor_texts(1);
  if (texts.empty()) GTEST_SKIP() << kTooFewTrees;
  write_file(donors / "a_good", texts[0]);
  write_file(donors / "b_bad", kNotUtf8);
  write_file(donors / "c_empty", "");
  write_file(donors / "d_big", string(DONOR_MAX_BYTES + 1, 'x'));
  fs::create_directories(donors / "e_folder");
  write_file(donors / "e_folder" / "inside", texts[0]);
  fs::create_symlink(donors / "a_good", donors / "f_link");

  ASSERT_NO_FATAL_FAILURE(start(donors.c_str()));
  EXPECT_EQ(data->donor_files, 1u);
  EXPECT_EQ(data->donor_failed, 3u);
  EXPECT_NE(chunk_with_text(texts[0]), CHUNK_NONE);
  // The start prints the two counts
  EXPECT_NE(
      printed.find("files with a tree 1, failed files 3 (parse failures 1)"),
      string::npos)
      << printed;

}

TEST_F(DonorDir, AnEmptyFolderIsNotAnError) {

  ASSERT_NO_FATAL_FAILURE(start(donors.c_str()));
  EXPECT_EQ(data->donor_files, 0u);
  EXPECT_EQ(data->donor_failed, 0u);
  EXPECT_EQ(chunk_store_count(), 0u);
  stop();

  // A folder with only a sub-folder has no donor file either
  fs::create_directories(donors / "sub");
  ASSERT_NO_FATAL_FAILURE(start(donors.c_str()));
  EXPECT_EQ(data->donor_files, 0u);
  EXPECT_EQ(data->donor_failed, 0u);

}

// AFL++ does not check a NULL return of afl_custom_init, so a bad folder
// stops the process with a message
TEST_F(DonorDir, AFolderThatDoesNotExistStops) {

  GTEST_FLAG_SET(death_test_style, "threadsafe");
  const string missing = (dir / "missing").string();
  setenv("DONOR_DIR", missing.c_str(), 1);
  EXPECT_EXIT(afl_custom_init(nullptr, 0), ::testing::ExitedWithCode(1),
              "DONOR_DIR.*missing");

  // A file is not a folder
  const string file = (dir / "file").string();
  write_file(file, "x");
  setenv("DONOR_DIR", file.c_str(), 1);
  EXPECT_EXIT(afl_custom_init(nullptr, 0), ::testing::ExitedWithCode(1),
              "DONOR_DIR.*file");
  unsetenv("DONOR_DIR");

}

// The mutator reads the files in the order of their names, so the roots of
// the files get their chunk ids in this order. Two runs give the same store.
TEST_F(DonorDir, TheOrderOfTheFilesIsTheNameOrder) {

  vector<string> texts = donor_texts(6);
  if (texts.size() < 6) GTEST_SKIP() << kTooFewTrees;
  // Write the files in an order that is not the name order, and not its
  // reverse
  for (size_t i : {3, 0, 5, 1, 4, 2})
    write_file(donors / ("f" + std::to_string(i)), texts[i]);

  ASSERT_NO_FATAL_FAILURE(start(donors.c_str()));
  uint32_t last = 0;
  for (size_t i = 0; i < texts.size(); ++i) {

    uint32_t id = chunk_with_text(texts[i]);
    ASSERT_NE(id, CHUNK_NONE) << i;
    if (i) EXPECT_GT(id, last) << i;
    last = id;

  }

  vector<string> first = store_contents();
  stop();

  ASSERT_NO_FATAL_FAILURE(start(donors.c_str()));
  EXPECT_EQ(store_contents(), first);

}

// With DONOR_DIR unset, empty, or an empty folder, the outputs are the same,
// and the start prints no donor line
TEST_F(DonorDir, OffChangesNothing) {

  vector<string> texts = donor_texts(1);
  if (texts.empty()) GTEST_SKIP() << kTooFewTrees;

  ASSERT_NO_FATAL_FAILURE(start(nullptr));
  EXPECT_EQ(printed, "");
  vector<string> off = outputs_of_seed(texts[0], 200);
  size_t         chunks = chunk_store_count();
  stop();

  for (const char *folder : {"", donors.c_str()}) {

    SCOPED_TRACE(folder);
    ASSERT_NO_FATAL_FAILURE(start(folder));
    EXPECT_EQ(outputs_of_seed(texts[0], 200), off);
    EXPECT_EQ(chunk_store_count(), chunks);
    EXPECT_EQ(data->donor_files, 0u);
    stop();

  }

}

// A donor file does not raise the seen count of a chunk (SPLICE_RARE_DONORS),
// so its subtrees do not look like subtrees that many queue entries share. A
// queue entry still raises it.
TEST_F(DonorDir, ADonorDoesNotRaiseTheSeenCount) {

  vector<string> texts = donor_texts(1);
  if (texts.empty()) GTEST_SKIP() << kTooFewTrees;
  write_file(donors / "a", texts[0]);
  write_file(donors / "b", texts[0]);

  ASSERT_NO_FATAL_FAILURE(start(donors.c_str()));
  EXPECT_EQ(data->donor_files, 2u);
  uint32_t id = chunk_with_text(texts[0]);
  ASSERT_NE(id, CHUNK_NONE);
  EXPECT_EQ(chunk_store_seen(id), 1u);

  const fs::path fn = queue / "seed";
  write_file(fn, texts[0]);
  afl_custom_queue_new_entry(data, (const uint8_t *)fn.c_str(), nullptr);
  EXPECT_EQ(chunk_store_seen(id), 2u);

}

// When the store is full, the files after it are left out and count as
// failed, with one warning
TEST_F(DonorDir, AFullStoreLeavesOutTheRestOfTheFiles) {

  vector<string> texts = donor_texts(2);
  if (texts.size() < 2) GTEST_SKIP() << kTooFewTrees;
  write_file(donors / "a", texts[0]);
  ASSERT_NO_FATAL_FAILURE(start(donors.c_str()));
  ASSERT_EQ(data->donor_files, 1u);
  size_t chunks = chunk_store_count();

  // "b" does not fit. "c" has only known subtrees, so it fits, but the load
  // leaves it out after "b".
  const fs::path more = dir / "more";
  fs::create_directories(more);
  write_file(more / "b", texts[1]);
  write_file(more / "c", texts[0]);
  write_file(more / "d", texts[1]);
  chunk_store_set_max_chunks((uint32_t)chunks);
  load(more);

  EXPECT_EQ(data->donor_files, 1u);
  EXPECT_EQ(data->donor_failed, 3u);
  EXPECT_EQ(chunk_store_count(), chunks);
  size_t warnings = 0;
  for (size_t at = printed.find("is full"); at != string::npos;
       at = printed.find("is full", at + 1))
    ++warnings;
  EXPECT_EQ(warnings, 1u) << printed;

}

static const char *const kDonorLimitWarning =
    "donor files that passed the parse time limit: ";

// A file of exactly DONOR_MAX_BYTES gets a parse. A larger file gets none.
// The files are not UTF-8, so a parse fails at once, and the start line
// counts it as a parse failure.
TEST_F(DonorDir, AFileOfTheSizeLimitIsParsed) {

  ASSERT_NO_FATAL_FAILURE(start(nullptr));

  const fs::path at_limit = dir / "at_limit";
  fs::create_directories(at_limit);
  write_file(at_limit / "a", string(DONOR_MAX_BYTES, '\xff'));
  load(at_limit);
  EXPECT_EQ(data->donor_failed, 1u);
  EXPECT_NE(printed.find("failed files 1 (parse failures 1)"), string::npos)
      << printed;

  const fs::path above = dir / "above";
  fs::create_directories(above);
  write_file(above / "a", string(DONOR_MAX_BYTES + 1, '\xff'));
  load(above);
  EXPECT_EQ(data->donor_failed, 2u);
  EXPECT_NE(printed.find("failed files 1 (parse failures 0)"), string::npos)
      << printed;

}

// A donor parse that passes the time limit gets its own warning. It does not
// use the warning of the queue entries, which a later entry still prints.
TEST_F(DonorDir, ADonorParseThatPassesTheLimitHasItsOwnWarning) {

  vector<string> texts = donor_texts(1);
  if (texts.empty()) GTEST_SKIP() << kTooFewTrees;
  write_file(donors / "a", texts[0]);
  write_file(donors / "b", texts[0]);
  ASSERT_NO_FATAL_FAILURE(start(nullptr));
  ASSERT_NO_FATAL_FAILURE(force_parse_limit());

  load(donors);
  EXPECT_EQ(data->donor_failed, 2u);
  EXPECT_NE(printed.find(string(kDonorLimitWarning) + "2."), string::npos)
      << printed;
  EXPECT_EQ(printed.find("entry"), string::npos) << printed;

  const fs::path fn = queue / "seed";
  write_file(fn, texts[0]);
  testing::internal::CaptureStderr();
  afl_custom_queue_new_entry(data, (const uint8_t *)fn.c_str(), nullptr);
  printed = testing::internal::GetCapturedStderr();
  EXPECT_NE(printed.find("so the entry has no tree"), string::npos) << printed;

}

// A file that the mutator cannot open counts as failed
TEST_F(DonorDir, AFileThatTheMutatorCannotReadFails) {

  if (geteuid() == 0) GTEST_SKIP() << "root can read a file of mode 000";
  vector<string> texts = donor_texts(1);
  if (texts.empty()) GTEST_SKIP() << kTooFewTrees;
  write_file(donors / "a", texts[0]);
  write_file(donors / "b", texts[0]);
  ASSERT_EQ(chmod((donors / "b").c_str(), 0), 0);

  ASSERT_NO_FATAL_FAILURE(start(donors.c_str()));
  EXPECT_EQ(data->donor_files, 1u);
  EXPECT_EQ(data->donor_failed, 1u);
  EXPECT_NE(printed.find("failed files 1 (parse failures 0)"), string::npos)
      << printed;

}
