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

#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include <cstdint>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <string>
#include <vector>

#include "gtest/gtest.h"
#include "custom_mutator.h"
#include "f1_c_fuzz.h"
#include "chunk_store.h"
#include "mutator_stats.h"
#include "tree_mutation.h"
#include "utils.h"
#include "grammar_helpers.h"

namespace fs = std::filesystem;
using std::string;
using std::vector;

static const char *kVar = "GRAMMAR_MUTATOR_STATS_SECONDS";
static const char *kHeader =
    "# unix_time, parses, failed_parses, limit_parses, parser_states, "
    "lexer_states, heap_kb, pick_parses, new_parses, fuzz_trees, trim_trees, "
    "cache_clears, fuzz_outputs, dup_outputs, big_outputs, status_ok, "
    "status_syntax, status_error, status_other, status_none, chunks, "
    "chunk_kb, full_adds, rules_outputs, rules_ok, rules_syntax, rules_error, "
    "rules_other, rules_none, random_outputs, random_ok, random_syntax, "
    "random_error, random_other, random_none, recursive_outputs, "
    "recursive_ok, recursive_syntax, recursive_error, recursive_other, "
    "recursive_none, splice_outputs, splice_ok, splice_syntax, splice_error, "
    "splice_other, splice_none, random_weight, recursive_weight, "
    "splice_weight, pick_time_limits, donor_files, donor_failed, "
    "token_outputs, "
    "token_ok, token_syntax, token_error, token_other, token_none";
// The number of values in a line
static const size_t kColumns = 59;
// The first stage column, and the columns of each stage: outputs, ok,
// syntax, error, other, none
static const size_t kStageColumn = 23;
static const size_t kStageWidth = 6;
// The first of the three columns of the stage weights
static const size_t kWeightColumn = 47;
static const size_t kWeightEnd = kWeightColumn + STAGE_WEIGHTS_COUNT;
// The column of pick_time_limits
static const size_t kPickLimitColumn = 50;
// The column of donor_files; donor_failed comes after it
static const size_t kDonorColumn = 51;
// The first column of the token stage
static const size_t kTokenColumn = 53;

// The first column of a stage. The token stage comes after the donor columns.
static size_t stage_column(size_t stage) {

  return stage == MUTATOR_STAGE_TOKEN ? kTokenColumn
                                      : kStageColumn + stage * kStageWidth;

}

static const uint64_t kSecond = 1000000000ull;

// The lines of the file "path", without the line ends
static vector<string> read_lines(const fs::path &path) {

  vector<string> lines;
  std::ifstream  in(path);
  string         line;
  while (std::getline(in, line))
    lines.push_back(line);
  return lines;

}

// The values of a statistics line
static vector<string> split_fields(const string &line) {

  vector<string> fields;
  size_t         start = 0;
  for (;;) {

    size_t end = line.find(", ", start);
    fields.push_back(line.substr(start, end - start));
    if (end == string::npos) break;
    start = end + 2;

  }

  return fields;

}

// The number of times "needle" occurs in "text"
static size_t count_of(const string &text, const string &needle) {

  size_t count = 0;
  for (size_t at = text.find(needle); at != string::npos;
       at = text.find(needle, at + needle.size()))
    ++count;
  return count;

}

// A temporary folder for each test
class MutatorStatsFile : public ::testing::Test {

 protected:
  fs::path dir;

  void SetUp() override {

    // A value in the shell must not change the tests
    unsetenv("PARSE_CACHE_STATES");
    unsetenv("DONOR_DIR");
    unsetenv("OUTPUT_HASHES");
    string tmpl = (fs::temp_directory_path() / "gm_stats_XXXXXX").string();
    ASSERT_NE(mkdtemp(tmpl.data()), nullptr);
    dir = tmpl;

  }

  void TearDown() override {

    std::error_code ec;
    fs::remove_all(dir, ec);
    unsetenv(kVar);
    unsetenv("PARSE_CACHE_STATES");
    unsetenv("OUTPUT_HASHES");

  }

  fs::path stats_file(const fs::path &folder) const {

    return folder / MUTATOR_STATS_FILE_NAME;

  }

};

TEST(MutatorStatsEnv, Values) {

  unsetenv(kVar);
  EXPECT_EQ(mutator_stats_seconds_from_env(), 0u);

  struct {

    const char *value;
    uint32_t    seconds;
    bool        warns;

  } cases[] = {

      {"", 0, false},          {"0", 0, false},
      {"1", 1, false},         {"60", 60, false},
      {"86400", 86400, false}, {"86401", 0, true},
      {"-5", 0, true},         {"60s", 0, true},
      {" 60", 0, true},        {"99999999999999999999999", 0, true},

  };

  for (const auto &c : cases) {

    setenv(kVar, c.value, 1);
    testing::internal::CaptureStderr();
    EXPECT_EQ(mutator_stats_seconds_from_env(), c.seconds) << c.value;
    string err = testing::internal::GetCapturedStderr();
    EXPECT_EQ(count_of(err, kVar), c.warns ? 1u : 0u) << c.value;

  }

  unsetenv(kVar);

}

TEST_F(MutatorStatsFile, FirstLineAtOpen) {

  mutator_stats_t *stats = mutator_stats_create(60);
  ASSERT_NE(stats, nullptr);
  mutator_stats_open(stats, dir.c_str(), kSecond);

  vector<string> lines = read_lines(stats_file(dir));
  ASSERT_EQ(lines.size(), 2u);
  EXPECT_EQ(lines[0], kHeader);

  vector<string> fields = split_fields(lines[1]);
  ASSERT_EQ(fields.size(), kColumns);
  EXPECT_GT(std::stoll(fields[0]), 0);
  EXPECT_EQ(fields[1], "0");
  EXPECT_EQ(fields[2], "0");
  EXPECT_EQ(fields[3], "0");
  EXPECT_GE(std::stoll(fields[4]), 0);
  EXPECT_GE(std::stoll(fields[5]), 0);

  mutator_stats_free(stats);

}

TEST_F(MutatorStatsFile, LineEveryInterval) {

  const uint64_t   t0 = kSecond;
  mutator_stats_t *stats = mutator_stats_create(60);
  ASSERT_NE(stats, nullptr);
  mutator_stats_open(stats, dir.c_str(), t0);

  mutator_stats_tick(stats, t0 + 60 * kSecond - 1);
  EXPECT_EQ(read_lines(stats_file(dir)).size(), 2u);
  mutator_stats_tick(stats, t0 + 60 * kSecond);
  EXPECT_EQ(read_lines(stats_file(dir)).size(), 3u);
  mutator_stats_tick(stats, t0 + 60 * kSecond + 1);
  EXPECT_EQ(read_lines(stats_file(dir)).size(), 3u);
  mutator_stats_tick(stats, t0 + 120 * kSecond);
  EXPECT_EQ(read_lines(stats_file(dir)).size(), 4u);

  mutator_stats_free(stats);

}

// Each row starts a new statistics file and gives its counts. "before" runs
// before the file opens, "act" runs after it, and "check" reads the first line
// (right after the open) and the last line (after the tick at 61 s).
struct StatsRow {

  const char *name;
  void (*before)(mutator_stats_t *);
  void (*act)(mutator_stats_t *);
  void (*check)(const vector<string> &first, const vector<string> &last);

};

static void stats_counts_act(mutator_stats_t *stats) {

  mutator_stats_count_parse(stats, MUTATOR_PARSE_PICK, true, PARSE_OK);
  mutator_stats_count_parse(stats, MUTATOR_PARSE_NEW, false,
                            PARSE_SYNTAX_ERROR);
  mutator_stats_count_parse(stats, MUTATOR_PARSE_NEW, false, PARSE_LIMIT);
  mutator_stats_count_own_tree(stats, MUTATOR_TREE_FUZZ);
  mutator_stats_count_own_tree(stats, MUTATOR_TREE_TRIM);
  mutator_stats_count_own_tree(stats, MUTATOR_TREE_TRIM);

}

static void stats_counts_check(const vector<string> &,
                               const vector<string> &last) {

  EXPECT_EQ(last[1], "3");
  EXPECT_EQ(last[2], "2");
  EXPECT_EQ(last[3], "1");
  EXPECT_EQ(last[7], "1");   // pick_parses
  EXPECT_EQ(last[8], "2");   // new_parses
  EXPECT_EQ(last[9], "1");   // fuzz_trees
  EXPECT_EQ(last[10], "2");  // trim_trees

}

static void stats_cache_act(mutator_stats_t *stats) {

  mutator_stats_count_cache_clear(stats);
  mutator_stats_count_cache_clear(stats);
  mutator_stats_count_cache_clear(nullptr);  // does nothing

}

static void stats_cache_check(const vector<string> &first,
                              const vector<string> &last) {

  EXPECT_EQ(first[11], "0");
  EXPECT_EQ(last[11], "2");

}

static void stats_output_act(mutator_stats_t *stats) {

  mutator_stats_count_output(stats, MUTATOR_STAGE_RULES, MUTATOR_OUTPUT_RUN);
  mutator_stats_count_output(stats, MUTATOR_STAGE_RANDOM, MUTATOR_OUTPUT_DUP);
  mutator_stats_count_output(stats, MUTATOR_STAGE_SPLICE, MUTATOR_OUTPUT_BIG);
  // does nothing
  mutator_stats_count_output(nullptr, MUTATOR_STAGE_RULES, MUTATOR_OUTPUT_RUN);

}

static void stats_output_check(const vector<string> &first,
                               const vector<string> &last) {

  EXPECT_EQ(first[12], "0");
  EXPECT_EQ(last[12], "3");  // fuzz_outputs
  EXPECT_EQ(last[13], "1");  // dup_outputs
  EXPECT_EQ(last[14], "1");  // big_outputs

}

// The results of the harness status, in the order ok, syntax, error, other,
// none (the counts come by GM_RESULT_* value: none first)
static void stats_status_act(mutator_stats_t *stats) {

  const uint64_t counts[5] = {7, 1, 2, 3, 4};
  const uint64_t stages[MUTATOR_STAGE_COUNT][GM_RESULT_COUNT] = {};
  mutator_stats_set_status(stats, counts, stages);
  mutator_stats_set_status(nullptr, counts, stages);  // does nothing

}

static void stats_status_check(const vector<string> &first,
                               const vector<string> &last) {

  EXPECT_EQ(vector<string>(first.begin() + 15, first.begin() + 20),
            vector<string>({"0", "0", "0", "0", "0"}));
  EXPECT_EQ(vector<string>(last.begin() + 15, last.begin() + 20),
            vector<string>({"1", "2", "3", "4", "7"}));

}

// The columns of each stage: the outputs, then the harness results in the
// order ok, syntax, error, other, none (the counts come by GM_RESULT_* value)
static void stats_stage_act(mutator_stats_t *stats) {

  mutator_stats_count_output(stats, MUTATOR_STAGE_RULES, MUTATOR_OUTPUT_RUN);
  mutator_stats_count_output(stats, MUTATOR_STAGE_RECURSIVE,
                             MUTATOR_OUTPUT_RUN);
  mutator_stats_count_output(stats, MUTATOR_STAGE_RECURSIVE,
                             MUTATOR_OUTPUT_DUP);
  mutator_stats_count_output(stats, MUTATOR_STAGE_SPLICE, MUTATOR_OUTPUT_BIG);
  mutator_stats_count_output(stats, MUTATOR_STAGE_TOKEN, MUTATOR_OUTPUT_RUN);
  // A stage that does not exist counts only in fuzz_outputs
  mutator_stats_count_output(stats, MUTATOR_STAGE_COUNT, MUTATOR_OUTPUT_RUN);
  const uint64_t counts[GM_RESULT_COUNT] = {0, 0, 0, 0, 0};
  const uint64_t stages[MUTATOR_STAGE_COUNT][GM_RESULT_COUNT] = {

      {1, 2, 3, 4, 5},
      {6, 7, 8, 9, 10},
      {11, 12, 13, 14, 15},
      {16, 17, 18, 19, 20},
      {21, 22, 23, 24, 25}};
  mutator_stats_set_status(stats, counts, stages);

}

static void stats_stage_check(const vector<string> &first,
                              const vector<string> &last) {

  for (size_t i = kStageColumn; i < kColumns; ++i)
    EXPECT_EQ(first[i], "0") << i;
  EXPECT_EQ(last[12], "6");  // fuzz_outputs
  const vector<vector<string>> want = {{"1", "2", "3", "4", "5", "1"},
                                       {"0", "7", "8", "9", "10", "6"},
                                       {"2", "12", "13", "14", "15", "11"},
                                       {"1", "17", "18", "19", "20", "16"},
                                       {"1", "22", "23", "24", "25", "21"}};
  for (size_t s = 0; s < MUTATOR_STAGE_COUNT; ++s) {

    auto begin = last.begin() + stage_column(s);
    EXPECT_EQ(vector<string>(begin, begin + kStageWidth), want[s]) << s;

  }

}

// The weights of the random, random recursive, and splicing mutations. The
// first line has the weights of the first call too.
static void stats_weight_before(mutator_stats_t *stats) {

  const uint64_t first[STAGE_WEIGHTS_COUNT] = {1000, 0, 7};
  mutator_stats_set_weights(stats, first);

}

static void stats_weight_act(mutator_stats_t *stats) {

  const uint64_t first[STAGE_WEIGHTS_COUNT] = {1000, 0, 7};
  const uint64_t last[STAGE_WEIGHTS_COUNT] = {STAGE_WEIGHT_MAX, 1, 250};
  mutator_stats_set_weights(stats, last);
  mutator_stats_set_weights(nullptr, first);  // does nothing

}

static void stats_weight_check(const vector<string> &first,
                               const vector<string> &last) {

  EXPECT_EQ(
      vector<string>(first.begin() + kWeightColumn, first.begin() + kWeightEnd),
      vector<string>({"1000", "0", "7"}));
  EXPECT_EQ(
      vector<string>(last.begin() + kWeightColumn, last.begin() + kWeightEnd),
      vector<string>({std::to_string(STAGE_WEIGHT_MAX), "1", "250"}));

}

// The picks that the time limit ended
static void stats_pick_limit_act(mutator_stats_t *stats) {

  mutator_stats_count_pick_time_limit(stats);
  mutator_stats_count_pick_time_limit(stats);
  mutator_stats_count_pick_time_limit(nullptr);  // does nothing

}

static void stats_pick_limit_check(const vector<string> &first,
                                   const vector<string> &last) {

  EXPECT_EQ(first[kPickLimitColumn], "0");
  EXPECT_EQ(last[kPickLimitColumn], "2");
  EXPECT_EQ(vector<string>(last.begin() + kWeightColumn,
                           last.begin() + kWeightColumn + 3),
            vector<string>({"0", "0", "0"}));
  EXPECT_EQ(
      vector<string>(last.begin() + kDonorColumn, last.begin() + kTokenColumn),
      vector<string>({"0", "0"}));

}

// The donor files that gave a tree, and the donor files that failed
static void stats_donor_before(mutator_stats_t *stats) {

  mutator_stats_set_donors(stats, 2, 1);

}

static void stats_donor_act(mutator_stats_t *stats) {

  mutator_stats_set_donors(stats, 5, 3);
  mutator_stats_set_donors(nullptr, 9, 9);  // does nothing

}

static void stats_donor_check(const vector<string> &first,
                              const vector<string> &last) {

  EXPECT_EQ(vector<string>(first.begin() + kDonorColumn,
                           first.begin() + kTokenColumn),
            vector<string>({"2", "1"}));
  EXPECT_EQ(
      vector<string>(last.begin() + kDonorColumn, last.begin() + kTokenColumn),
      vector<string>({"5", "3"}));
  EXPECT_EQ(last[kPickLimitColumn], "0");

}

TEST_F(MutatorStatsFile, ColumnsOfTheCounts) {

  const StatsRow rows[] = {

      {"counts", nullptr, stats_counts_act, stats_counts_check},
      {"cache_clears", nullptr, stats_cache_act, stats_cache_check},
      {"outputs", nullptr, stats_output_act, stats_output_check},
      {"status", nullptr, stats_status_act, stats_status_check},
      {"stages", nullptr, stats_stage_act, stats_stage_check},
      {"weights", stats_weight_before, stats_weight_act, stats_weight_check},
      {"pick_time_limits", nullptr, stats_pick_limit_act,
       stats_pick_limit_check},
      {"donors", stats_donor_before, stats_donor_act, stats_donor_check},

  };

  for (const StatsRow &row : rows) {

    SCOPED_TRACE(row.name);
    const fs::path folder = dir / row.name;
    fs::create_directories(folder);
    mutator_stats_t *stats = mutator_stats_create(60);
    EXPECT_NE(stats, nullptr);
    if (!stats) continue;
    if (row.before) row.before(stats);
    mutator_stats_open(stats, folder.c_str(), kSecond);
    row.act(stats);
    mutator_stats_tick(stats, 61 * kSecond);

    // Read the file before the free, which writes a last line
    vector<string> lines = read_lines(stats_file(folder));
    mutator_stats_free(stats);
    EXPECT_EQ(lines.size(), 3u);
    if (lines.size() != 3u) continue;
    EXPECT_EQ(lines[0], kHeader);
    vector<string> first = split_fields(lines[1]);
    vector<string> last = split_fields(lines[2]);
    EXPECT_EQ(first.size(), kColumns);
    EXPECT_EQ(last.size(), kColumns);
    if (first.size() != kColumns || last.size() != kColumns) continue;
    row.check(first, last);

  }

}

// The size of the chunk store
TEST_F(MutatorStatsFile, StoreColumns) {

  chunk_store_init();
  tree_set_max_len(30);
  random_set_seed(3);
  tree_t *tree = gen_init__(30);
  ASSERT_NE(tree, nullptr);
  chunk_store_add_tree(tree);
  tree_free(tree);

  mutator_stats_t *stats = mutator_stats_create(60);
  ASSERT_NE(stats, nullptr);
  mutator_stats_open(stats, dir.c_str(), kSecond);
  vector<string> lines = read_lines(stats_file(dir));
  ASSERT_EQ(lines.size(), 2u);
  vector<string> first = split_fields(lines[1]);
  ASSERT_EQ(first.size(), kColumns);
  EXPECT_EQ(first[20], std::to_string(chunk_store_count()));
  EXPECT_EQ(first[21], std::to_string(chunk_store_bytes() / 1024));
  EXPECT_EQ(first[22], "0");
  EXPECT_GT(chunk_store_count(), 0u);

  mutator_stats_free(stats);
  chunk_store_clear();

}

TEST_F(MutatorStatsFile, LastLineAtFree) {

  mutator_stats_t *stats = mutator_stats_create(60);
  ASSERT_NE(stats, nullptr);
  mutator_stats_open(stats, dir.c_str(), kSecond);
  mutator_stats_free(stats);

  EXPECT_EQ(read_lines(stats_file(dir)).size(), 3u);

}

TEST_F(MutatorStatsFile, HeaderOnceOnAppend) {

  for (int run = 0; run < 2; ++run) {

    mutator_stats_t *stats = mutator_stats_create(60);
    ASSERT_NE(stats, nullptr);
    mutator_stats_open(stats, dir.c_str(), kSecond);
    mutator_stats_free(stats);

  }

  vector<string> lines = read_lines(stats_file(dir));
  ASSERT_EQ(lines.size(), 5u);
  EXPECT_EQ(lines[0], kHeader);
  for (size_t i = 1; i < lines.size(); ++i)
    EXPECT_NE(lines[i][0], '#') << i;

}

TEST_F(MutatorStatsFile, SecondOpenIsNoOp) {

  fs::path a = dir / "a", b = dir / "b";
  ASSERT_TRUE(fs::create_directory(a));
  ASSERT_TRUE(fs::create_directory(b));

  mutator_stats_t *stats = mutator_stats_create(60);
  ASSERT_NE(stats, nullptr);
  mutator_stats_open(stats, a.c_str(), kSecond);
  mutator_stats_open(stats, b.c_str(), kSecond);
  mutator_stats_free(stats);

  EXPECT_TRUE(fs::exists(stats_file(a)));
  EXPECT_FALSE(fs::exists(stats_file(b)));

}

TEST_F(MutatorStatsFile, OpenFailureKeepsOff) {

  // A folder with the name of the file makes the open fail
  ASSERT_TRUE(fs::create_directory(stats_file(dir)));

  mutator_stats_t *stats = mutator_stats_create(60);
  ASSERT_NE(stats, nullptr);
  testing::internal::CaptureStderr();
  mutator_stats_open(stats, dir.c_str(), kSecond);
  mutator_stats_open(stats, dir.c_str(), kSecond);
  mutator_stats_tick(stats, 61 * kSecond);
  mutator_stats_free(stats);
  string err = testing::internal::GetCapturedStderr();

  EXPECT_EQ(count_of(err, "cannot open the statistics file"), 1u);
  EXPECT_TRUE(fs::is_directory(stats_file(dir)));

}

TEST_F(MutatorStatsFile, FileIsCloseOnExec) {

  mutator_stats_t *stats = mutator_stats_create(60);
  ASSERT_NE(stats, nullptr);
  mutator_stats_open(stats, dir.c_str(), kSecond);

  // Find the descriptor of the file. The fuzzed target must not get it.
  struct stat want;
  ASSERT_EQ(stat(stats_file(dir).c_str(), &want), 0);
  int found = 0;
  for (int fd = 3; fd < 1024; ++fd) {

    struct stat got;
    if (fstat(fd, &got) || got.st_dev != want.st_dev ||
        got.st_ino != want.st_ino)
      continue;
    ++found;
    EXPECT_TRUE(fcntl(fd, F_GETFD) & FD_CLOEXEC) << fd;

  }

  EXPECT_EQ(found, 1);
  mutator_stats_free(stats);

}

// The mutator with the statistics file on or off. Each test starts the
// mutator in the output folder of one AFL++ instance.
class MutatorStatsMutator : public MutatorStatsFile {

 protected:
  my_mutator_t *data = nullptr;
  // A valid entry: the bytes of a generated tree with 4 bytes or more, so
  // that a limit of 3 bytes drops its outputs. The tests start the mutator
  // after SetUp, so the generation does not change the random draws of a
  // test.
  string valid;

  void SetUp() override {

    MutatorStatsFile::SetUp();
    tree_t *tree = generated_tree(1, 100, 100, [](tree_t *t) {

      return tree_to_buf(t) && t->data_len >= 4;

    });

    ASSERT_NE(tree, nullptr);
    valid.assign((const char *)tree->data_buf, tree->data_len);
    tree_free(tree);

  }

  // Set or unset the variable, make "<instance>/queue", and start the mutator
  void start(const char *seconds, const fs::path &instance) {

    if (seconds)
      setenv(kVar, seconds, 1);
    else
      unsetenv(kVar);
    fs::create_directories(instance / "queue");
    data = afl_custom_init(nullptr, 0);  // fixed random seed
    ASSERT_NE(data, nullptr);

  }

  void stop() {

    if (data) afl_custom_deinit(data);
    data = nullptr;

  }

  void TearDown() override {

    stop();
    MutatorStatsFile::TearDown();

  }

  // Write the test case "name" with "bytes" into "folder"
  static string write_entry(const fs::path &folder, const char *name,
                            const string &bytes) {

    fs::path path = folder / name;
    std::ofstream(path, std::ios::binary) << bytes;
    return path.string();

  }

  uint8_t queue_get(const string &fn) {

    return afl_custom_queue_get(data, (const uint8_t *)fn.c_str());

  }

};

// An entry that is not UTF-8, so the parser rejects it
static const string kNotUtf8 = "\xff\xfe\n";

TEST_F(MutatorStatsMutator, OffByDefault) {

  fs::path instance = dir / "out" / "default";
  ASSERT_NO_FATAL_FAILURE(start(nullptr, instance));
  queue_get(write_entry(instance / "queue", "a", valid));
  stop();

  EXPECT_FALSE(fs::exists(stats_file(instance)));

}

TEST_F(MutatorStatsMutator, NoFileOutsideQueue) {

  fs::path instance = dir / "out" / "default";
  ASSERT_NO_FATAL_FAILURE(start("3600", instance));
  fs::create_directories(dir / "seeds");
  queue_get(write_entry(dir / "seeds", "a", valid));
  stop();

  for (const auto &entry : fs::recursive_directory_iterator(dir))
    EXPECT_NE(entry.path().filename(), MUTATOR_STATS_FILE_NAME) << entry.path();

}

TEST_F(MutatorStatsMutator, CountsRealParses) {

  fs::path instance = dir / "out" / "default";
  ASSERT_NO_FATAL_FAILURE(start("3600", instance));
  string a = write_entry(instance / "queue", "a", valid);
  string b = write_entry(instance / "queue", "b", kNotUtf8);
  EXPECT_EQ(queue_get(a), 1);
  queue_get(b);
  queue_get(b);  // the rejected set skips the parse
  queue_get((instance / "queue" / "missing").string());  // not read, no parse
  stop();

  // The cache belongs to the process, and nothing parses after the last line
  size_t parser_states = 0, lexer_states = 0;
  ASSERT_TRUE(tree_parser_cache_states(&parser_states, &lexer_states));

  vector<string> lines = read_lines(stats_file(instance));
  ASSERT_EQ(lines.size(), 3u);
  EXPECT_EQ(lines[0], kHeader);
  vector<string> first = split_fields(lines[1]);
  ASSERT_EQ(first.size(), kColumns);
  EXPECT_EQ(first[1], "0");

  vector<string> last = split_fields(lines[2]);
  ASSERT_EQ(last.size(), kColumns);
  EXPECT_EQ(last[1], "2");
  EXPECT_EQ(last[2], "1");
  EXPECT_EQ(last[3], "0");
  EXPECT_EQ(last[4], std::to_string(parser_states));
  EXPECT_EQ(last[5], std::to_string(lexer_states));
  EXPECT_GT(lexer_states, 0u);  // every parse uses the lexer cache
  EXPECT_NE(std::stoll(last[6]), 0);
  EXPECT_EQ(last[7], "2");  // both parses come from afl_custom_queue_get
  EXPECT_EQ(last[8], "0");

}

// AFL++ calls afl_custom_queue_new_entry for each seed before it calls
// afl_custom_queue_get, so this call opens the file in a real run. So the
// parse of a seed with no tree file counts as a new parse, and the pick reads
// the tree file that the parse wrote.
TEST_F(MutatorStatsMutator, ParseOfANewEntryCountsAsNewParse) {

  const struct {

    const char *name;
    const char *entry;
    bool        pick;

  } rows[] = {

      {"first_open", "x", false},
      {"seed", "id:000000,time:0,execs:0,orig:s1", true},

  };

  for (const auto &row : rows) {

    SCOPED_TRACE(row.name);
    fs::path instance = dir / "out" / row.name;
    ASSERT_NO_FATAL_FAILURE(start("3600", instance));
    string fn = write_entry(instance / "queue", row.entry, valid);
    afl_custom_queue_new_entry(data, (const uint8_t *)fn.c_str(), nullptr);
    if (row.pick) EXPECT_EQ(queue_get(fn), 1);
    stop();

    vector<string> lines = read_lines(stats_file(instance));
    EXPECT_EQ(lines.size(), 3u);
    if (lines.size() != 3u) continue;
    vector<string> first = split_fields(lines[1]);
    vector<string> last = split_fields(lines[2]);
    EXPECT_EQ(first.size(), kColumns);
    EXPECT_EQ(last.size(), kColumns);
    if (first.size() != kColumns || last.size() != kColumns) continue;
    EXPECT_EQ(first[1], "0");  // the line before the parse
    EXPECT_EQ(last[1], "1");   // parses
    EXPECT_EQ(last[7], "0");   // pick_parses
    EXPECT_EQ(last[8], "1");   // new_parses

  }

}

// With a limit of 1 state, the parse of a new entry fills the cache above the
// limit. So the mutator clears the cache after the parse. With a limit of 0,
// the mutator keeps the cache.
TEST_F(MutatorStatsMutator, ParseCacheLimitClearsOrKeepsTheCache) {

  const struct {

    const char *limit;
    bool        clears;

  } rows[] = {{"1", true}, {"0", false}};

  for (const auto &row : rows) {

    SCOPED_TRACE(row.limit);
    setenv("PARSE_CACHE_STATES", row.limit, 1);
    fs::path instance = dir / "out" / (string("limit_") + row.limit);
    ASSERT_NO_FATAL_FAILURE(start("3600", instance));
    string x = write_entry(instance / "queue", "x", valid);
    afl_custom_queue_new_entry(data, (const uint8_t *)x.c_str(), nullptr);
    stop();

    // A row that keeps the cache starts at 0, so a missing write fails
    size_t parser_states = row.clears ? 1 : 0, lexer_states = parser_states;
    EXPECT_TRUE(tree_parser_cache_states(&parser_states, &lexer_states));
    if (row.clears) {

      EXPECT_EQ(parser_states, 0u);
      EXPECT_EQ(lexer_states, 0u);

    } else {

      EXPECT_GT(lexer_states, 0u);

    }

    vector<string> last = split_fields(read_lines(stats_file(instance)).back());
    EXPECT_EQ(last.size(), kColumns);
    if (last.size() != kColumns) continue;
    EXPECT_EQ(last[1], "1");  // parses
    if (row.clears) {

      EXPECT_EQ(last[4], "0");   // parser_states
      EXPECT_EQ(last[5], "0");   // lexer_states
      EXPECT_EQ(last[11], "1");  // cache_clears

    } else {

      EXPECT_EQ(last[11], "0");  // cache_clears

    }

  }

}

// afl_custom_fuzz counts each output, the dropped outputs by reason, and each
// output for its stage (also a dropped output)
TEST_F(MutatorStatsMutator, FuzzCountsTheOutputsByReasonAndStage) {

  fs::path instance = dir / "out" / "default";
  ASSERT_NO_FATAL_FAILURE(start("3600", instance));
  ASSERT_EQ(queue_get(write_entry(instance / "queue", "x", valid)), 1);
  uint32_t count = grammar_mutator_fuzz_steps(data);
  ASSERT_GT(count, 0u);
  uint64_t seen[MUTATOR_STAGE_COUNT] = {};
  for (uint32_t i = 0; i < count; ++i) {

    // A limit of 3 bytes drops most outputs of the entry (4 bytes or more).
    // The stage of an output is the stage that afl_custom_describe gives.
    data->described_stage = UINT8_MAX;
    uint8_t *buf = nullptr;
    afl_custom_fuzz(data, nullptr, 0, &buf, nullptr, 0, 3);
    ASSERT_LT(data->described_stage, MUTATOR_STAGE_COUNT) << i;
    ++seen[data->described_stage];

  }

  stop();

  vector<string> last = split_fields(read_lines(stats_file(instance)).back());
  ASSERT_EQ(last.size(), kColumns);
  uint64_t outputs = std::stoull(last[12]);
  uint64_t dup = std::stoull(last[13]);
  uint64_t big = std::stoull(last[14]);
  EXPECT_EQ(outputs, count);
  EXPECT_GT(big, 0u);
  EXPECT_LE(dup + big, outputs);
  size_t stages_with_outputs = 0;
  for (size_t s = 0; s < MUTATOR_STAGE_COUNT; ++s) {

    EXPECT_EQ(last[stage_column(s)], std::to_string(seen[s])) << s;
    if (seen[s]) ++stages_with_outputs;

  }

  // The outputs of more than one stage, so a count in the wrong stage fails
  EXPECT_GE(stages_with_outputs, 2u)
      << seen[0] << " " << seen[1] << " " << seen[2] << " " << seen[3];

}

// The file shows the weights of the draw in the fixed mode, also a large
// weight. In the adaptive mode, it shows the current weights after each
// update.
TEST_F(MutatorStatsMutator, StageWeightsReachTheFile) {

  // afl_custom_init sets the global weight from RANDOM_MUTATION_STEPS. Set it
  // back for the other tests.
  struct Restore {

    size_t saved = default_random_mutation_steps;
    ~Restore() {

      default_random_mutation_steps = saved;

    }

  } restore;

  for (const char *mode : {"fixed", "adaptive"}) {

    bool     fixed = string(mode) == "fixed";
    fs::path instance = dir / mode / "default";
    setenv("RANDOM_MUTATION_STEPS", fixed ? "500000000" : "300", 1);
    setenv("STAGE_WEIGHTS", mode, 1);
    ASSERT_NO_FATAL_FAILURE(start("3600", instance));
    unsetenv("RANDOM_MUTATION_STEPS");
    unsetenv("STAGE_WEIGHTS");
    ASSERT_EQ(queue_get(write_entry(instance / "queue", "x", valid)), 1);
    // The next output ends the period. All finds come from the splicing
    // mutation.
    stage_weights_t &w = data->stage_weights;
    w.period_outputs = STAGE_WEIGHTS_PERIOD - 1;
    for (int s = 0; s < STAGE_WEIGHTS_COUNT; ++s)
      w.outputs[s] = 100 * STAGE_WEIGHTS_ONE;
    w.finds[2] = 10 * STAGE_WEIGHTS_ONE;
    uint8_t *buf = nullptr;
    afl_custom_fuzz(data, nullptr, 0, &buf, nullptr, 0, 1 << 20);
    uint64_t shown[STAGE_WEIGHTS_COUNT];
    stage_weights_shown(&w, shown);
    vector<uint64_t> want(shown, shown + STAGE_WEIGHTS_COUNT);
    stop();

    vector<string> lines = read_lines(stats_file(instance));
    ASSERT_GE(lines.size(), 3u);
    vector<string> first = split_fields(lines[1]);
    vector<string> last = split_fields(lines.back());
    ASSERT_EQ(first.size(), kColumns);
    ASSERT_EQ(last.size(), kColumns);
    const string random = fixed ? "500000000" : "300";
    EXPECT_EQ(vector<string>(first.begin() + kWeightColumn,
                             first.begin() + kWeightEnd),
              vector<string>({random, "1000", "1000"}))
        << mode;
    if (fixed) {

      EXPECT_EQ(want, vector<uint64_t>({500000000, 1000, 1000}));
      EXPECT_EQ(vector<string>(last.begin() + kWeightColumn,
                               last.begin() + kWeightEnd),
                vector<string>({random, "1000", "1000"}));

    } else {

      // Floors for the random and the random recursive mutation
      EXPECT_EQ(want, vector<uint64_t>({30, 100, 3000}));
      EXPECT_EQ(vector<string>(last.begin() + kWeightColumn,
                               last.begin() + kWeightEnd),
                vector<string>({"30", "100", "3000"}));

    }

  }

}

TEST_F(MutatorStatsMutator, TicksFromFuzz) {

  fs::path instance = dir / "out" / "default";
  ASSERT_NO_FATAL_FAILURE(start("1", instance));
  string a = write_entry(instance / "queue", "a", valid);
  ASSERT_EQ(queue_get(a), 1);
  ASSERT_GT(grammar_mutator_fuzz_steps(data), 0u);
  EXPECT_EQ(read_lines(stats_file(instance)).size(), 2u);

  usleep(1100000);
  uint8_t *buf = nullptr;
  afl_custom_fuzz(data, (uint8_t *)valid.data(), valid.size(), &buf, nullptr, 0,
                  4096);
  EXPECT_EQ(read_lines(stats_file(instance)).size(), 3u);

}

TEST_F(MutatorStatsMutator, SameOutputsWithStats) {

  vector<uint64_t> hashes[2];
  for (int run = 0; run < 2; ++run) {

    fs::path instance = dir / ("out" + std::to_string(run)) / "default";
    ASSERT_NO_FATAL_FAILURE(start(run ? "3600" : nullptr, instance));
    string a = write_entry(instance / "queue", "a", valid);
    ASSERT_EQ(queue_get(a), 1);
    uint32_t num = grammar_mutator_fuzz_steps(data);
    ASSERT_GT(num, 0u);
    for (uint32_t i = 0; i < num && i < 200; ++i) {

      uint8_t *buf = nullptr;
      size_t size = afl_custom_fuzz(data, (uint8_t *)valid.data(), valid.size(),
                                    &buf, nullptr, 0, 4096);
      hashes[run].push_back(hash_bytes(buf, size));

    }

    stop();

  }

  EXPECT_TRUE(fs::exists(stats_file(dir / "out1" / "default")));
  EXPECT_EQ(hashes[0].size(), hashes[1].size());
  EXPECT_EQ(hashes[0], hashes[1]);

}

class DonorDir : public MutatorStatsMutator {};

// The donor files of DONOR_DIR have their own two columns. Their parses do
// not count in the columns of the parses of queue entries.
TEST_F(DonorDir, HasItsStatisticsColumns) {

  fs::path instance = dir / "out" / "default";
  fs::path donors = dir / "donors";
  fs::create_directories(donors);
  write_entry(donors, "a", valid);
  write_entry(donors, "b", kNotUtf8);
  write_entry(donors, "c", valid);
  setenv("DONOR_DIR", donors.c_str(), 1);
  ASSERT_NO_FATAL_FAILURE(start("3600", instance));
  unsetenv("DONOR_DIR");
  EXPECT_EQ(queue_get(write_entry(instance / "queue", "a", valid)), 1);
  stop();

  vector<string> lines = read_lines(stats_file(instance));
  ASSERT_EQ(lines.size(), 3u);
  EXPECT_EQ(lines[0], kHeader);
  for (size_t i = 1; i < lines.size(); ++i) {

    vector<string> fields = split_fields(lines[i]);
    ASSERT_EQ(fields.size(), kColumns);
    EXPECT_EQ(fields[kDonorColumn], "2");
    EXPECT_EQ(fields[kDonorColumn + 1], "1");

  }

  vector<string> last = split_fields(lines.back());
  EXPECT_EQ(last[1], "1");  // parses: only the parse of the queue entry
  EXPECT_EQ(last[2], "0");  // failed_parses
  EXPECT_EQ(last[7], "1");  // pick_parses
  EXPECT_EQ(last[8], "0");  // new_parses

}

// Write a random tree as the queue entry "name" of "instance", with its tree
// file. Return the name of the queue entry.
static string write_tree_entry(const fs::path &instance, const char *name,
                               tree_t *tree) {

  fs::create_directories(instance / "trees");
  string fn = (instance / "queue" / name).string();
  dump_tree_to_test_case(tree, fn.c_str());
  write_tree_to_file(tree, (instance / "trees" / name).string().c_str());
  return fn;

}

// The bytes that the tree file "path" gives
static string tree_file_bytes(const fs::path &path) {

  tree_t *tree = read_tree_from_file(path.string().c_str());
  if (!tree) return "<no tree file>";
  tree_to_buf(tree);
  string bytes((const char *)tree->data_buf, tree->data_len);
  tree_free(tree);
  return bytes;

}

// A new entry from the last fuzz output gets the tree of that output, with no
// parse
TEST_F(MutatorStatsMutator, FuzzOutputGetsItsTree) {

  if (grammar_tree_count() == 1) GTEST_SKIP() << kOneTree;
  fs::path instance = dir / "out" / "default";
  ASSERT_NO_FATAL_FAILURE(start("3600", instance));
  random_set_seed(1234);
  tree_t *tree = gen_init__(20);
  string  a = write_tree_entry(instance, "a", tree);
  tree_free(tree);
  ASSERT_EQ(queue_get(a), 1);
  ASSERT_GT(grammar_mutator_fuzz_steps(data), 0u);
  uint8_t *buf = nullptr;
  size_t   size = afl_custom_fuzz(data, nullptr, 0, &buf, nullptr, 0, 1 << 20);
  ASSERT_NE(buf, nullptr);
  string output((const char *)buf, size);
  string a_new = write_entry(instance / "queue", "a_new", output);
  afl_custom_queue_new_entry(data, (const uint8_t *)a_new.c_str(),
                             (const uint8_t *)a.c_str());
  stop();

  vector<string> last = split_fields(read_lines(stats_file(instance)).back());
  ASSERT_EQ(last.size(), kColumns);
  EXPECT_EQ(last[1], "0");   // parses
  EXPECT_EQ(last[9], "1");   // fuzz_trees
  EXPECT_EQ(last[10], "0");  // trim_trees
  EXPECT_EQ(tree_file_bytes(instance / "trees" / "a_new"), output);

}

// The bytes of the tree that a parse of "bytes" gives. A parse does not always
// give the same bytes back.
static string parsed_bytes(const string &bytes) {

  tree_t *tree = tree_from_buf((const uint8_t *)bytes.data(), bytes.size());
  if (!tree) return "<no tree file>";
  tree_to_buf(tree);
  string out((const char *)tree->data_buf, tree->data_len);
  tree_free(tree);
  return out;

}

// A random tree with at least 10 nonterminal nodes, so that its trim has
// many steps. Most generated Ruby trees are small, so try several seeds.
static tree_t *big_tree() {

  for (uint64_t seed = 1; seed <= 1000; ++seed) {

    random_set_seed(seed);
    tree_t *tree = gen_init__(200);
    if (tree && tree_get_non_terminal_nodes(tree) &&
        tree_non_terminals_left(tree) >= 10)
      return tree;
    tree_free(tree);

  }

  return nullptr;

}

// The trim of a queue entry, for the tests of trim finds
class MutatorStatsTrim : public MutatorStatsMutator {

 protected:
  fs::path instance;
  string   entry;

  void SetUp() override {

    MutatorStatsMutator::SetUp();
    // big_tree needs 10 nonterminal nodes
    if (grammar_max_nonterminals() < 10)
      GTEST_SKIP() << "no tree of the grammar has 10 nonterminal nodes";

  }

  // Start the mutator with the statistics file, pick a random entry, and
  // start its trim. The trim has more than 2 steps.
  void start_trim() {

    instance = dir / "out" / "default";
    ASSERT_NO_FATAL_FAILURE(start("3600", instance));
    tree_t *tree = big_tree();
    ASSERT_NE(tree, nullptr);
    entry = write_tree_entry(instance, "t", tree);
    tree_free(tree);
    ASSERT_EQ(queue_get(entry), 1);
    ASSERT_GT(afl_custom_init_trim(data, nullptr, 0), 2);

  }

  // Run one trim step that fails, as a step with new coverage does. Return
  // the bytes of the step.
  string failed_step() {

    uint8_t *buf = nullptr;
    size_t   size = afl_custom_trim(data, &buf);
    string   bytes = buf ? string((const char *)buf, size) : string();
    afl_custom_post_trim(data, 0);
    return bytes;

  }

  // AFL++ saves "bytes" as the new entry "name" after the trim step
  void new_entry(const char *name, const string &bytes) {

    string fn = write_entry(instance / "queue", name, bytes);
    afl_custom_queue_new_entry(data, (const uint8_t *)fn.c_str(),
                               (const uint8_t *)entry.c_str());

  }

  vector<string> last_line() {

    return split_fields(read_lines(stats_file(instance)).back());

  }

};

// AFL++ saves a failed trim step with new coverage after the post-trim call.
// The new entry gets the trimmed tree, with no parse. The run then stops with
// the tree of the next failed step still kept.
TEST_F(MutatorStatsTrim, TrimFindGetsTheTrimmedTree) {

  ASSERT_NO_FATAL_FAILURE(start_trim());
  string bytes = failed_step();
  ASSERT_FALSE(bytes.empty());
  new_entry("t_new", bytes);
  failed_step();
  stop();

  vector<string> last = last_line();
  ASSERT_EQ(last.size(), kColumns);
  EXPECT_EQ(last[1], "0");   // parses
  EXPECT_EQ(last[9], "0");   // fuzz_trees
  EXPECT_EQ(last[10], "1");  // trim_trees
  EXPECT_EQ(tree_file_bytes(instance / "trees" / "t_new"), bytes);

}

// Only the tree of the last failed step is kept. A new entry with the bytes
// of an earlier step gets a parse. The first steps can give the same bytes,
// so step until the bytes change.
TEST_F(MutatorStatsTrim, TrimKeepsOnlyTheLastFailedStep) {

  ASSERT_NO_FATAL_FAILURE(start_trim());
  string first = failed_step();
  string later = first;
  for (int i = 0; i < 9 && later == first; ++i)
    later = failed_step();
  ASSERT_NE(later, first);
  new_entry("t_old", first);
  stop();

  vector<string> last = last_line();
  ASSERT_EQ(last.size(), kColumns);
  EXPECT_EQ(last[8], "1");   // new_parses
  EXPECT_EQ(last[10], "0");  // trim_trees
  EXPECT_EQ(tree_file_bytes(instance / "trees" / "t_old"), parsed_bytes(first));

}

// A new entry with other bytes after a failed step (for example a find of an
// AFL++ stage) gets a parse, not the kept tree
TEST_F(MutatorStatsTrim, StaleTrimTreeIsNotSaved) {

  ASSERT_NO_FATAL_FAILURE(start_trim());
  string trimmed = failed_step();
  // A generated test case with other bytes. The first trim step gives the
  // minimal tree, which the generator also gives for a small size limit.
  tree_t *t = generated_tree(1, 100, 1000, [&trimmed](tree_t *x) {

    return tree_to_buf(x) &&
           string((const char *)x->data_buf, x->data_len) != trimmed;

  });

  ASSERT_NE(t, nullptr);
  string other((const char *)t->data_buf, t->data_len);
  tree_free(t);
  new_entry("t_other", other);
  stop();

  vector<string> last = last_line();
  ASSERT_EQ(last.size(), kColumns);
  EXPECT_EQ(last[8], "1");   // new_parses
  EXPECT_EQ(last[10], "0");  // trim_trees
  EXPECT_EQ(tree_file_bytes(instance / "trees" / "t_other"),
            parsed_bytes(other));

}
