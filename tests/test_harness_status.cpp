/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

   Tests of the status channel between a harness and the mutator.

 */

#include <sys/ipc.h>
#include <sys/shm.h>
#include <sys/wait.h>
#include <unistd.h>

#include <algorithm>
#include <cstdint>
#include <cstdlib>
#include <fstream>
#include <string>
#include <vector>

#include "custom_mutator.h"
#include "f1_c_fuzz.h"
#include "grammar_mutator_status.h"
#include "tree.h"
#include "tree_mutation.h"
#include "utils.h"

#include "gtest/gtest.h"
#include "grammar_helpers.h"

using namespace std;

// Run the helper status_reporter (a harness) in a child process with fork and
// exec, as the forkserver starts a target. The helper finds the segment
// through the environment variable. ARGS is "RESULT ERROR STOP", or "none"
// for a run with no report. The helper must find the segment.
static void run_reporter(const char *result, const char *error = nullptr,
                         const char *stop = nullptr) {

  pid_t pid = fork();
  ASSERT_GE(pid, 0);
  if (pid == 0) {

    if (error)
      execl(STATUS_REPORTER, "status_reporter", result, error, stop,
            (char *)nullptr);
    else
      execl(STATUS_REPORTER, "status_reporter", result, (char *)nullptr);
    _exit(127);

  }

  int status = 0;
  ASSERT_EQ(waitpid(pid, &status, 0), pid);
  ASSERT_TRUE(WIFEXITED(status));
  ASSERT_EQ(WEXITSTATUS(status), 0);

}

class HarnessStatusTest : public ::testing::Test {

 protected:
  my_mutator_t *data = nullptr;

  void SetUp() override {

    unsetenv(GM_STATUS_ENV);
    data = afl_custom_init(nullptr, 0);
    ASSERT_NE(data, nullptr);

  }

  void TearDown() override {

    if (data) afl_custom_deinit(data);

  }

  // Start a new mutator, so that each case of a test has no old counts
  void restart() {

    afl_custom_deinit(data);
    data = nullptr;
    unsetenv(GM_STATUS_ENV);
    data = afl_custom_init(nullptr, 0);

  }

};

TEST_F(HarnessStatusTest, InitMakesSegmentAndSetsVariable) {

  ASSERT_NE(data->status, nullptr);
  const char *id = getenv(GM_STATUS_ENV);
  ASSERT_NE(id, nullptr);
  EXPECT_EQ(string(id), to_string(data->status_shm_id));
  EXPECT_EQ(data->status->magic, GM_STATUS_MAGIC);
  EXPECT_EQ(data->status->version, (uint32_t)GM_STATUS_VERSION);
  EXPECT_EQ(sizeof(gm_status_t), 64u);

}

// The run of a fuzz output counts by the result of the child. A child with no
// report counts as none. A bad harness writes a result that version 1 does not
// have, and the run counts as other.
TEST_F(HarnessStatusTest, ChildReportIsCountedForFuzzOutput) {

  const struct {

    const char *name;
    const char *result;  // the arguments of the reporter
    const char *error;
    const char *stop;
    int         counted;  // the GM_RESULT_* value that the run counts for
    bool        details;  // check the error, the stop, and the report count

  } rows[] = {

      {"error", "3", "4", "17", GM_RESULT_ERROR, true},
      {"no_report", "none", nullptr, nullptr, GM_RESULT_NONE, false},
      {"garbage", "99", "0", "0", GM_RESULT_OTHER, false},

  };

  for (const auto &row : rows) {

    SCOPED_TRACE(row.name);
    restart();
    ASSERT_NE(data, nullptr);
    data->status_pending = true;
    run_reporter(row.result, row.error, row.stop);

    afl_custom_post_run(data);

    for (int r = GM_RESULT_NONE; r <= GM_RESULT_OTHER; ++r)
      EXPECT_EQ(data->status_counts[r], r == row.counted ? 1u : 0u) << r;
    EXPECT_EQ(data->last_status.result, (uint32_t)row.counted);
    EXPECT_EQ(data->status->result, (uint32_t)GM_RESULT_NONE);
    EXPECT_FALSE(data->status_pending);
    if (row.details) {

      EXPECT_EQ(data->last_status.error, 4u);
      EXPECT_EQ(data->last_status.stop, 17u);
      EXPECT_EQ(data->last_status.reports, 1u);

    }

  }

}

// The sum of the counts of all stages and results
static uint64_t stage_count_sum(const my_mutator_t *data) {

  uint64_t sum = 0;
  for (int s = 0; s < MUTATOR_STAGE_COUNT; ++s)
    for (int r = 0; r < GM_RESULT_COUNT; ++r)
      sum += data->stage_status_counts[s][r];
  return sum;

}

// The result of a fuzz output counts for the stage of the output. An output
// with no known stage counts only in the totals. A run that is not of a fuzz
// output counts for no stage and not in the totals.
TEST_F(HarnessStatusTest, ChildReportIsCountedForItsStage) {

  {

    SCOPED_TRACE("stage");
    data->described_stage = MUTATOR_STAGE_SPLICE;
    data->status_pending = true;
    run_reporter("2", "5", "3");  // GM_RESULT_SYNTAX
    afl_custom_post_run(data);
    data->described_stage = MUTATOR_STAGE_RULES;
    data->status_pending = true;
    run_reporter("none");
    afl_custom_post_run(data);

    EXPECT_EQ(data->stage_status_counts[MUTATOR_STAGE_SPLICE][GM_RESULT_SYNTAX],
              1u);
    EXPECT_EQ(data->stage_status_counts[MUTATOR_STAGE_RULES][GM_RESULT_NONE],
              1u);
    EXPECT_EQ(stage_count_sum(data), 2u);

    // A run that is not of a fuzz output counts for no stage
    run_reporter("1", "0", "5");
    afl_custom_post_run(data);
    EXPECT_EQ(stage_count_sum(data), 2u);

  }

  {

    SCOPED_TRACE("no_stage");
    restart();
    ASSERT_NE(data, nullptr);
    data->described_stage = UINT8_MAX;
    data->status_pending = true;
    run_reporter("1", "0", "5");  // GM_RESULT_OK
    afl_custom_post_run(data);
    EXPECT_EQ(data->status_counts[GM_RESULT_OK], 1u);
    EXPECT_EQ(stage_count_sum(data), 0u);

  }

  {

    SCOPED_TRACE("no_fuzz_output");
    restart();
    ASSERT_NE(data, nullptr);
    run_reporter("1", "0", "5");  // GM_RESULT_OK
    afl_custom_post_run(data);

    for (int r = GM_RESULT_NONE; r <= GM_RESULT_OTHER; ++r)
      EXPECT_EQ(data->status_counts[r], 0u);
    EXPECT_EQ(data->status->result, (uint32_t)GM_RESULT_NONE);

  }

}

// An output that the mutator drops gives AFL++ no run, so the next run must
// not count as a fuzz output.
TEST_F(HarnessStatusTest, DroppedFuzzOutputSetsNoFlag) {

  string out_dir = "afl_test_status_out";
  ASSERT_TRUE(create_directory(out_dir.c_str()));
  ASSERT_TRUE(create_directory((out_dir + "/queue").c_str()));
  ASSERT_TRUE(create_directory((out_dir + "/trees").c_str()));
  string fn = out_dir + "/queue/entry";

  tree_set_max_len(100);
  random_set_seed(1234);
  tree_t *tree = gen_init__(20);
  ASSERT_NE(tree, nullptr);
  ASSERT_TRUE(tree_to_buf(tree));
  ASSERT_GT(tree->data_len, 2u);
  ASSERT_TRUE(dump_tree_to_test_case(tree, fn.c_str()));
  ASSERT_TRUE(write_tree_to_file(tree, (out_dir + "/trees/entry").c_str()));
  tree_free(tree);

  ASSERT_EQ(afl_custom_queue_get(data, (const uint8_t *)fn.c_str()), 1);
  uint32_t count = grammar_mutator_fuzz_steps(data);
  ASSERT_GT(count, 0u);
  uint32_t dropped = 0;
  for (uint32_t i = 0; i < count; ++i) {

    uint8_t *buf = nullptr;
    // max_size 1: the mutator drops each output that is too big. A grammar
    // with test cases of 1 byte (for example JSON "0") also gives outputs.
    size_t n = afl_custom_fuzz(data, nullptr, 0, &buf, nullptr, 0, 1);
    EXPECT_EQ(data->status_pending, n > 0);
    EXPECT_LE(n, 1u);
    // If each test case has 2 bytes or more, each output is too big
    if (node_min_lens[1] > 1) EXPECT_EQ(n, 0u);
    if (!n) ++dropped;

  }

  EXPECT_GT(dropped, 0u);

  remove_directory(out_dir.c_str());

}

TEST_F(HarnessStatusTest, FuzzOutputSetsFlagAndQueueGetClearsIt) {

  if (grammar_tree_count() == 1) GTEST_SKIP() << kOneTree;
  string out_dir = "afl_test_status_out2";
  ASSERT_TRUE(create_directory(out_dir.c_str()));
  ASSERT_TRUE(create_directory((out_dir + "/queue").c_str()));
  ASSERT_TRUE(create_directory((out_dir + "/trees").c_str()));
  string fn = out_dir + "/queue/entry";

  tree_set_max_len(100);
  random_set_seed(1234);
  tree_t *tree = gen_init__(20);
  ASSERT_NE(tree, nullptr);
  ASSERT_TRUE(tree_to_buf(tree));
  ASSERT_TRUE(dump_tree_to_test_case(tree, fn.c_str()));
  ASSERT_TRUE(write_tree_to_file(tree, (out_dir + "/trees/entry").c_str()));
  tree_free(tree);

  ASSERT_EQ(afl_custom_queue_get(data, (const uint8_t *)fn.c_str()), 1);
  uint32_t count = grammar_mutator_fuzz_steps(data);
  bool     got_output = false;
  for (uint32_t i = 0; i < count && !got_output; ++i) {

    uint8_t *buf = nullptr;
    size_t   n = afl_custom_fuzz(data, nullptr, 0, &buf, nullptr, 0, 1 << 20);
    EXPECT_EQ(data->status_pending, n > 0);
    got_output = n > 0;

  }

  ASSERT_TRUE(got_output);
  ASSERT_EQ(afl_custom_queue_get(data, (const uint8_t *)fn.c_str()), 1);
  EXPECT_FALSE(data->status_pending);

  remove_directory(out_dir.c_str());

}

// last_status keeps the last counted run; a run with no report clears the
// error and the stop with the result
TEST_F(HarnessStatusTest, LastStatusKeepsCountedRuns) {

  data->status_pending = true;
  run_reporter("3", "4", "17");  // counted
  afl_custom_post_run(data);
  run_reporter("1", "0", "5");  // not counted: no fuzz output
  afl_custom_post_run(data);
  EXPECT_EQ(data->last_status.result, (uint32_t)GM_RESULT_ERROR);
  EXPECT_EQ(data->last_status.error, 4u);
  EXPECT_EQ(data->last_status.stop, 17u);

  data->status_pending = true;
  run_reporter("none");
  afl_custom_post_run(data);
  EXPECT_EQ(data->last_status.result, (uint32_t)GM_RESULT_NONE);
  EXPECT_EQ(data->last_status.error, 0u);
  EXPECT_EQ(data->last_status.stop, GM_STOP_NONE);
  EXPECT_EQ(data->status->error, 0u);
  EXPECT_EQ(data->status->stop, GM_STOP_NONE);

}

TEST_F(HarnessStatusTest, InitTrimClearsFlag) {

  data->status_pending = true;
  afl_custom_init_trim(data, nullptr, 0);
  EXPECT_FALSE(data->status_pending);

}

// The end of a pick (FUZZ_STEPS_MAX) gives no output, so no flag
TEST(HarnessStatusPick, EndOfPickSetsNoFlag) {

  string out_dir = "afl_test_status_pick";
  ASSERT_TRUE(create_directory(out_dir.c_str()));
  ASSERT_TRUE(create_directory((out_dir + "/queue").c_str()));
  ASSERT_TRUE(create_directory((out_dir + "/trees").c_str()));
  string fn = out_dir + "/queue/entry";
  tree_set_max_len(100);
  random_set_seed(1234);
  tree_t *tree = gen_init__(20);
  ASSERT_NE(tree, nullptr);
  ASSERT_TRUE(tree_to_buf(tree));
  ASSERT_TRUE(dump_tree_to_test_case(tree, fn.c_str()));
  ASSERT_TRUE(write_tree_to_file(tree, (out_dir + "/trees/entry").c_str()));
  tree_free(tree);

  setenv("FUZZ_STEPS_MAX", "1", 1);
  setenv("OUTPUT_HASHES", "0", 1);
  my_mutator_t *data = afl_custom_init(nullptr, 0);
  unsetenv("FUZZ_STEPS_MAX");
  unsetenv("OUTPUT_HASHES");
  ASSERT_NE(data, nullptr);
  ASSERT_EQ(afl_custom_queue_get(data, (const uint8_t *)fn.c_str()), 1);
  grammar_mutator_fuzz_steps(data);
  uint8_t *buf = nullptr;
  afl_custom_fuzz(data, nullptr, 0, &buf, nullptr, 0, 1 << 20);  // step 1
  for (int k = 0; k < 3; ++k) {

    buf = nullptr;
    EXPECT_EQ(afl_custom_fuzz(data, nullptr, 0, &buf, nullptr, 0, 1 << 20), 0u);
    EXPECT_FALSE(data->status_pending);

  }

  afl_custom_deinit(data);
  remove_directory(out_dir.c_str());

}

TEST_F(HarnessStatusTest, AttachFailsWithoutChannel) {

  unsetenv(GM_STATUS_ENV);
  EXPECT_EQ(gm_status_attach(), nullptr);
  setenv(GM_STATUS_ENV, "x", 1);
  EXPECT_EQ(gm_status_attach(), nullptr);
  setenv(GM_STATUS_ENV, "", 1);
  EXPECT_EQ(gm_status_attach(), nullptr);

  // A removed segment
  int id = shmget(IPC_PRIVATE, 4096, IPC_CREAT | 0600);
  ASSERT_GE(id, 0);
  ASSERT_EQ(shmctl(id, IPC_RMID, nullptr), 0);
  setenv(GM_STATUS_ENV, to_string(id).c_str(), 1);
  EXPECT_EQ(gm_status_attach(), nullptr);

  // A segment with no magic
  id = shmget(IPC_PRIVATE, 4096, IPC_CREAT | 0600);
  ASSERT_GE(id, 0);
  setenv(GM_STATUS_ENV, to_string(id).c_str(), 1);
  EXPECT_EQ(gm_status_attach(), nullptr);
  ASSERT_EQ(shmctl(id, IPC_RMID, nullptr), 0);

  gm_status_report(nullptr, GM_RESULT_OK, 0, 0);  // does nothing

}

TEST_F(HarnessStatusTest, PostRunWithoutSegment) {

  gm_status_t *keep = data->status;
  data->status = nullptr;
  data->status_pending = true;
  afl_custom_post_run(data);
  for (int r = GM_RESULT_NONE; r <= GM_RESULT_OTHER; ++r)
    EXPECT_EQ(data->status_counts[r], 0u);
  data->status = keep;

}

TEST_F(HarnessStatusTest, TwoInstances) {

  my_mutator_t *other = afl_custom_init(nullptr, 0);
  ASSERT_NE(other, nullptr);
  ASSERT_NE(other->status, nullptr);
  EXPECT_NE(other->status_shm_id, data->status_shm_id);
  // The variable names the segment of the last instance
  EXPECT_EQ(string(getenv(GM_STATUS_ENV)), to_string(other->status_shm_id));

  // The first instance stops; the second still gets reports
  afl_custom_deinit(data);
  data = nullptr;
  other->status_pending = true;
  run_reporter("2", "5", "3");  // GM_RESULT_SYNTAX

  afl_custom_post_run(other);
  EXPECT_EQ(other->status_counts[GM_RESULT_SYNTAX], 1u);
  afl_custom_deinit(other);

}

// The counts of afl_custom_post_run reach the statistics file
TEST(HarnessStatusStats, PostRunCountsReachStatsFile) {

  string out_dir = "afl_test_status_stats";
  ASSERT_TRUE(create_directory(out_dir.c_str()));
  ASSERT_TRUE(create_directory((out_dir + "/queue").c_str()));
  ASSERT_TRUE(create_directory((out_dir + "/trees").c_str()));
  string fn = out_dir + "/queue/entry";

  tree_set_max_len(100);
  random_set_seed(1234);
  tree_t *tree = gen_init__(20);
  ASSERT_NE(tree, nullptr);
  ASSERT_TRUE(tree_to_buf(tree));
  ASSERT_TRUE(dump_tree_to_test_case(tree, fn.c_str()));
  ASSERT_TRUE(write_tree_to_file(tree, (out_dir + "/trees/entry").c_str()));
  tree_free(tree);

  setenv("GRAMMAR_MUTATOR_STATS_SECONDS", "60", 1);
  my_mutator_t *data = afl_custom_init(nullptr, 0);
  unsetenv("GRAMMAR_MUTATOR_STATS_SECONDS");
  ASSERT_NE(data, nullptr);
  ASSERT_NE(data->stats, nullptr);
  // The first entry opens the file in the output folder of the instance
  ASSERT_EQ(afl_custom_queue_get(data, (const uint8_t *)fn.c_str()), 1);

  data->status_pending = true;
  run_reporter("1", "0", "9");  // GM_RESULT_OK
  afl_custom_post_run(data);
  data->status_pending = true;
  run_reporter("none");
  afl_custom_post_run(data);
  afl_custom_deinit(data);  // writes the last line

  std::ifstream in(out_dir + "/grammar_mutator_stats");
  string        line, last;
  while (std::getline(in, line))
    last = line;
  // The values 15 to 19 are ok, syntax, error, other, none
  vector<string> fields;
  size_t         pos = 0;
  while (pos <= last.size()) {

    size_t comma = last.find(',', pos);
    if (comma == string::npos) comma = last.size();
    string cell = last.substr(pos, comma - pos);
    cell.erase(0, cell.find_first_not_of(' '));
    fields.push_back(cell);
    pos = comma + 1;

  }

  ASSERT_GE(fields.size(), 20u);
  EXPECT_EQ(vector<string>(fields.begin() + 15, fields.begin() + 20),
            vector<string>({"1", "0", "0", "0", "1"}));

  remove_directory(out_dir.c_str());

}

// The values of the last line of a statistics file. With `header`, the names
// of the header line, without its "# ".
static vector<string> last_stats_fields(const string &path,
                                        bool          header = false) {

  std::ifstream in(path);
  string        line, last;
  while (std::getline(in, line)) {

    last = line;
    if (header) break;

  }

  if (header) last.erase(0, 2);
  vector<string> fields;
  size_t         pos = 0;
  while (pos <= last.size()) {

    size_t comma = last.find(',', pos);
    if (comma == string::npos) comma = last.size();
    string cell = last.substr(pos, comma - pos);
    cell.erase(0, cell.find_first_not_of(' '));
    fields.push_back(cell);
    pos = comma + 1;

  }

  return fields;

}

// The outputs of afl_custom_fuzz and the results of their runs reach the
// stage columns of the statistics file. The sums of the stage columns are
// the totals.
TEST(HarnessStatusStats, FuzzOutputResultsReachStageColumns) {

  // Each output with new bytes gives a run. The test needs more than 10 runs.
  if (grammar_tree_count() < 12)
    GTEST_SKIP() << "the grammar has fewer than 12 trees, and the output "
                    "hashes drop an output with known bytes";
  string out_dir = "afl_test_status_stage";
  ASSERT_TRUE(create_directory(out_dir.c_str()));
  ASSERT_TRUE(create_directory((out_dir + "/queue").c_str()));
  ASSERT_TRUE(create_directory((out_dir + "/trees").c_str()));
  string fn = out_dir + "/queue/entry";

  tree_set_max_len(100);
  random_set_seed(1234);
  tree_t *tree = gen_init__(20);
  ASSERT_NE(tree, nullptr);
  ASSERT_TRUE(tree_to_buf(tree));
  ASSERT_TRUE(dump_tree_to_test_case(tree, fn.c_str()));
  ASSERT_TRUE(write_tree_to_file(tree, (out_dir + "/trees/entry").c_str()));
  tree_free(tree);

  setenv("GRAMMAR_MUTATOR_STATS_SECONDS", "60", 1);
  my_mutator_t *data = afl_custom_init(nullptr, 0);
  unsetenv("GRAMMAR_MUTATOR_STATS_SECONDS");
  ASSERT_NE(data, nullptr);
  ASSERT_EQ(afl_custom_queue_get(data, (const uint8_t *)fn.c_str()), 1);
  uint32_t count = grammar_mutator_fuzz_steps(data);
  ASSERT_GT(count, 0u);

  // The expected values: for each stage, the outputs and the counts by
  // GM_RESULT_* value
  uint64_t          outputs[MUTATOR_STAGE_COUNT] = {};
  uint64_t          results[MUTATOR_STAGE_COUNT][GM_RESULT_COUNT] = {};
  const char *const reports[] = {"none", "1", "2", "3", "4"};
  uint64_t          total = 0, runs = 0;
  for (uint32_t i = 0; i < count && i < 60; ++i) {

    data->described_stage = UINT8_MAX;
    uint8_t *buf = nullptr;
    size_t   n = afl_custom_fuzz(data, nullptr, 0, &buf, nullptr, 0, 1 << 20);
    if (data->described_stage == UINT8_MAX) continue;
    ASSERT_LT(data->described_stage, MUTATOR_STAGE_COUNT);
    ++outputs[data->described_stage];
    ++total;
    if (!n) continue;  // a dropped output gives AFL++ no run
    int r = (int)(runs++ % GM_RESULT_COUNT);
    if (r == GM_RESULT_NONE)
      run_reporter(reports[r]);
    else
      run_reporter(reports[r], "0", "0");
    afl_custom_post_run(data);
    ++results[data->described_stage][r];

  }

  afl_custom_deinit(data);  // writes the last line
  ASSERT_GT(runs, 10u);

  const string   stats_path = out_dir + "/grammar_mutator_stats";
  vector<string> fields = last_stats_fields(stats_path);
  vector<string> names = last_stats_fields(stats_path, true);
  ASSERT_EQ(fields.size(), 59u);
  ASSERT_EQ(names.size(), fields.size());
  EXPECT_EQ(fields[12], to_string(total));  // fuzz_outputs
  uint64_t sums[GM_RESULT_COUNT] = {};
  size_t   stages_with_runs = 0;
  for (int s = 0; s < MUTATOR_STAGE_COUNT; ++s) {

    // outputs, ok, syntax, error, other, none
    vector<string> want = {to_string(outputs[s])};
    for (int r : {GM_RESULT_OK, GM_RESULT_SYNTAX, GM_RESULT_ERROR,
                  GM_RESULT_OTHER, GM_RESULT_NONE}) {

      want.push_back(to_string(results[s][r]));
      sums[r] += results[s][r];

    }

    // Find the first column of the stage by its name in the header
    const char *const prefixes[MUTATOR_STAGE_COUNT] = {

        "rules", "random", "recursive", "splice", "token"};
    auto column =
        std::find(names.begin(), names.end(), string(prefixes[s]) + "_outputs");
    ASSERT_NE(column, names.end()) << s;
    auto begin = fields.begin() + (column - names.begin());
    EXPECT_EQ(vector<string>(begin, begin + 6), want) << s;
    uint64_t got = 0;
    for (int r = 0; r < GM_RESULT_COUNT; ++r)
      got += results[s][r];
    if (got) ++stages_with_runs;

  }

  // The totals: status_ok, status_syntax, status_error, status_other,
  // status_none
  EXPECT_EQ(
      vector<string>(fields.begin() + 15, fields.begin() + 20),
      vector<string>(
          {to_string(sums[GM_RESULT_OK]), to_string(sums[GM_RESULT_SYNTAX]),
           to_string(sums[GM_RESULT_ERROR]), to_string(sums[GM_RESULT_OTHER]),
           to_string(sums[GM_RESULT_NONE])}));
  EXPECT_GE(stages_with_runs, 2u);

  remove_directory(out_dir.c_str());

}
