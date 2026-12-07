/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

 */

#include <cstdint>
#include <cstdlib>
#include <string>
#include <vector>

#include "gtest/gtest.h"
#include "stage_weights.h"

using std::string;

static const char *kVar = "STAGE_WEIGHTS";

// The fuzz stages of the weighted mutations
static const uint8_t kRandom = 1, kRecursive = 2, kSplice = 3;

// Return the mode for STAGE_WEIGHTS=value, and the text on stderr
static stage_weights_mode_t mode_from(const char *value, string *err) {

  setenv(kVar, value, 1);
  testing::internal::CaptureStderr();
  stage_weights_mode_t mode = stage_weights_mode_from_env();
  *err = testing::internal::GetCapturedStderr();
  unsetenv(kVar);
  return mode;

}

TEST(StageWeightsEnv, Mode) {

  string err;
  unsetenv(kVar);
  EXPECT_EQ(stage_weights_mode_from_env(), STAGE_WEIGHTS_FIXED);
  EXPECT_EQ(mode_from("", &err), STAGE_WEIGHTS_FIXED);
  EXPECT_EQ(err, "");
  EXPECT_EQ(mode_from("fixed", &err), STAGE_WEIGHTS_FIXED);
  EXPECT_EQ(err, "");
  EXPECT_EQ(mode_from("adaptive", &err), STAGE_WEIGHTS_ADAPTIVE);
  EXPECT_EQ(err, "");

  const string warning =
      "[grammar mutator] warning: STAGE_WEIGHTS must be fixed or adaptive. "
      "The mutator uses fixed.\n";
  for (const char *value :
       {"Adaptive", "ADAPTIVE", "adaptive ", " adaptive", "adapt", "1", "0"}) {

    EXPECT_EQ(mode_from(value, &err), STAGE_WEIGHTS_FIXED) << value;
    EXPECT_EQ(err, warning) << value;

  }

}

// Weights of 1000 for each stage, and a helper that counts the events of a
// stage
class StageWeightsTest : public ::testing::Test {

 protected:
  stage_weights_t w;

  void SetUp() override {

    const size_t configured[STAGE_WEIGHTS_COUNT] = {1000, 1000, 1000};
    stage_weights_init(&w, configured);

  }

  // Count "n" outputs of "stage", with "finds" finds. AFL++ runs all outputs
  // but "dropped", and the harness reports "ok" of the runs as OK. The period
  // does not end.
  void count(uint8_t stage, int n, int finds, int ok, int dropped = 0) {

    for (int i = 0; i < n; ++i) {

      w.period_outputs = 0;
      stage_weights_count_output(&w, stage);

    }

    for (int i = 0; i < n - dropped; ++i)
      stage_weights_count_run(&w, stage, i < ok);
    for (int i = 0; i < finds; ++i)
      stage_weights_count_find(&w, stage);
    w.period_outputs = 0;

  }

  // The current weight of index "i" in step variables
  double weight(int i) {

    return (double)w.current[i] / STAGE_WEIGHTS_ONE;

  }

  // The weights that the statistics file shows
  std::vector<uint64_t> shown() {

    uint64_t out[STAGE_WEIGHTS_COUNT];
    stage_weights_shown(&w, out);
    return std::vector<uint64_t>(out, out + STAGE_WEIGHTS_COUNT);

  }

};

TEST_F(StageWeightsTest, InitKeepsTheConfiguredWeights) {

  for (int i = 0; i < STAGE_WEIGHTS_COUNT; ++i) {

    EXPECT_EQ(w.configured[i], 1000u) << i;
    EXPECT_EQ(w.current[i], 1000 * STAGE_WEIGHTS_ONE) << i;
    EXPECT_EQ(w.draw[i], 1000 * STAGE_WEIGHTS_ONE) << i;
    EXPECT_EQ(w.outputs[i], 0u) << i;
    EXPECT_EQ(w.runs[i], 0u) << i;

  }

  // A larger configured weight counts as STAGE_WEIGHT_MAX, as in the fixed
  // mode. The draw weights keep the ratios, at most STAGE_WEIGHT_MAX each.
  const size_t huge[STAGE_WEIGHTS_COUNT] = {SIZE_MAX, 0, 7};
  stage_weights_init(&w, huge);
  EXPECT_EQ(w.configured[0], (uint64_t)STAGE_WEIGHT_MAX);
  EXPECT_EQ(w.current[0], STAGE_WEIGHT_MAX * STAGE_WEIGHTS_ONE);
  EXPECT_EQ(w.current[1], 0u);
  EXPECT_EQ(w.current[2], 7 * STAGE_WEIGHTS_ONE);
  EXPECT_EQ(w.draw[0], (uint64_t)STAGE_WEIGHT_MAX);
  EXPECT_EQ(w.draw[1], 0u);
  EXPECT_EQ(w.draw[2], 7u);

}

// The counts of a stage go to its index. The rules stage and other values
// count nothing.
TEST_F(StageWeightsTest, CountsGoToTheirStage) {

  stage_weights_count_output(&w, kRecursive);
  stage_weights_count_output(&w, kRecursive);
  stage_weights_count_find(&w, kSplice);
  stage_weights_count_run(&w, kRandom, true);
  stage_weights_count_run(&w, kRandom, false);
  stage_weights_count_run(&w, kSplice, false);
  stage_weights_count_output(&w, 0);
  stage_weights_count_find(&w, 0);
  stage_weights_count_run(&w, UINT8_MAX, true);
  stage_weights_count_output(&w, 4);

  EXPECT_EQ(w.outputs[0], 0u);
  EXPECT_EQ(w.outputs[1], 2 * STAGE_WEIGHTS_ONE);
  EXPECT_EQ(w.outputs[2], 0u);
  EXPECT_EQ(w.runs[0], 2 * STAGE_WEIGHTS_ONE);
  EXPECT_EQ(w.runs[1], 0u);
  EXPECT_EQ(w.runs[2], STAGE_WEIGHTS_ONE);
  EXPECT_EQ(w.finds[0] + w.finds[1], 0u);
  EXPECT_EQ(w.finds[2], STAGE_WEIGHTS_ONE);
  EXPECT_EQ(w.ok[0], STAGE_WEIGHTS_ONE);
  EXPECT_EQ(w.ok[1] + w.ok[2], 0u);
  // Each output of each stage counts for the period
  EXPECT_EQ(w.period_outputs, 4u);

}

// The finds per output move the weights. Shares 1/6, 1/6, 4/6 of the find
// rates give 3 * 1000 * share.
TEST_F(StageWeightsTest, MoreFindsRaiseAWeight) {

  count(kRandom, 1000, 10, 0);
  count(kRecursive, 1000, 10, 0);
  count(kSplice, 1000, 40, 0);
  stage_weights_update(&w);
  EXPECT_NEAR(weight(0), 500, 2);
  EXPECT_NEAR(weight(1), 500, 2);
  EXPECT_NEAR(weight(2), 2000, 2);

  // The rate counts, not the number of finds: half the outputs of the random
  // mutation with the same finds double its rate
  SetUp();
  count(kRandom, 500, 10, 0);
  count(kRecursive, 1000, 10, 0);
  count(kSplice, 1000, 10, 0);
  stage_weights_update(&w);
  EXPECT_NEAR(weight(0), 1500, 2);
  EXPECT_NEAR(weight(1), 750, 2);
  EXPECT_NEAR(weight(2), 750, 2);

}

// With a harness, the OK share of the runs also moves the weights. The score
// is the mean of the two shares.
TEST_F(StageWeightsTest, ValidOutputsRaiseAWeight) {

  // Only OK reports: shares 1/4, 1/4, 2/4
  count(kRandom, 1000, 0, 100);
  count(kRecursive, 1000, 0, 100);
  count(kSplice, 1000, 0, 200);
  stage_weights_update(&w);
  EXPECT_NEAR(weight(0), 750, 2);
  EXPECT_NEAR(weight(1), 750, 2);
  EXPECT_NEAR(weight(2), 1500, 2);

  // Finds: shares 2/4, 1/4, 1/4. OK: shares 1/4, 1/4, 2/4. Means: 3/8, 2/8,
  // 3/8.
  SetUp();
  count(kRandom, 1000, 20, 100);
  count(kRecursive, 1000, 10, 100);
  count(kSplice, 1000, 10, 200);
  stage_weights_update(&w);
  EXPECT_NEAR(weight(0), 1125, 2);
  EXPECT_NEAR(weight(1), 750, 2);
  EXPECT_NEAR(weight(2), 1125, 2);

}

// Each output uses a step, also a dropped output, so the find rate is per
// output. The recursive mutation drops 3/4 of its outputs: per output, its
// find rates give the shares 1/4, 2/4, 1/4. Per run, they would give 1/10,
// 8/10, 1/10 (300, 2400, 300).
TEST_F(StageWeightsTest, DroppedOutputsLowerTheFindRate) {

  count(kRandom, 1000, 10, 0);
  count(kRecursive, 1000, 20, 0, 750);
  count(kSplice, 1000, 10, 0);
  stage_weights_update(&w);
  EXPECT_NEAR(weight(0), 750, 2);
  EXPECT_NEAR(weight(1), 1500, 2);
  EXPECT_NEAR(weight(2), 750, 2);

}

// Only a run can be valid, so the OK rate is per run. The recursive mutation
// drops 3/4 of its outputs: per run, its OK rates give the shares 1/4, 2/4,
// 1/4. Per output, they would give 2/5, 1/5, 2/5 (1200, 600, 1200).
TEST_F(StageWeightsTest, OkRateIsPerRun) {

  count(kRandom, 1000, 0, 250);
  count(kRecursive, 1000, 0, 125, 750);
  count(kSplice, 1000, 0, 250);
  stage_weights_update(&w);
  EXPECT_NEAR(weight(0), 750, 2);
  EXPECT_NEAR(weight(1), 1500, 2);
  EXPECT_NEAR(weight(2), 750, 2);

}

// A stage with no finds and no valid output keeps a tenth of its configured
// weight
TEST_F(StageWeightsTest, FloorKeepsEachStage) {

  count(kRandom, 1000, 0, 0);
  count(kRecursive, 1000, 30, 0);
  count(kSplice, 1000, 30, 0);
  stage_weights_update(&w);
  EXPECT_EQ(w.current[0], 100 * STAGE_WEIGHTS_ONE);
  EXPECT_NEAR(weight(1), 1500, 2);
  EXPECT_NEAR(weight(2), 1500, 2);

  const size_t small[STAGE_WEIGHTS_COUNT] = {5, 5, 5};
  stage_weights_init(&w, small);
  count(kRandom, 1000, 0, 0);
  count(kRecursive, 1000, 30, 0);
  count(kSplice, 1000, 0, 0);
  stage_weights_update(&w);
  EXPECT_EQ(w.current[0], STAGE_WEIGHTS_ONE / 2);
  EXPECT_EQ(w.current[1], 15 * STAGE_WEIGHTS_ONE);
  EXPECT_EQ(w.current[2], STAGE_WEIGHTS_ONE / 2);

}

// A stage with the configured weight 0 stays 0, also with counts. The other
// stages share the mean of the two active stages.
TEST_F(StageWeightsTest, ZeroConfiguredWeightStaysZero) {

  const size_t configured[STAGE_WEIGHTS_COUNT] = {1000, 0, 3000};
  stage_weights_init(&w, configured);
  count(kRandom, 1000, 10, 50);
  count(kRecursive, 1000, 500, 900);
  count(kSplice, 1000, 10, 50);
  stage_weights_update(&w);
  EXPECT_EQ(w.current[1], 0u);
  EXPECT_NEAR(weight(0), 1000, 2);
  EXPECT_NEAR(weight(2), 3000, 2);

}

// With no finds and no OK report, the weights stay as they are
TEST_F(StageWeightsTest, NoSignalKeepsTheWeights) {

  w.current[0] = 123;
  count(kRandom, 1000, 0, 0);
  count(kRecursive, 1000, 0, 0);
  stage_weights_update(&w);
  EXPECT_EQ(w.current[0], 123u);
  EXPECT_EQ(w.current[1], 1000 * STAGE_WEIGHTS_ONE);
  EXPECT_EQ(w.current[2], 1000 * STAGE_WEIGHTS_ONE);

}

// The weights change after each STAGE_WEIGHTS_PERIOD outputs
TEST_F(StageWeightsTest, UpdateAtTheEndOfEachPeriod) {

  for (int i = 0; i < 10; ++i)
    stage_weights_count_find(&w, kSplice);
  for (int i = 1; i < STAGE_WEIGHTS_PERIOD; ++i)
    ASSERT_FALSE(stage_weights_count_output(&w, (uint8_t)(i % 4))) << i;
  EXPECT_EQ(weight(2), 1000);
  EXPECT_TRUE(stage_weights_count_output(&w, kRandom));
  EXPECT_EQ(w.period_outputs, 0u);
  EXPECT_GT(weight(2), 1000);
  EXPECT_LT(weight(0), 1000);
  EXPECT_FALSE(stage_weights_count_output(&w, kRandom));

}

// After an update, each count loses 1/32 (rounded up, so that a count can
// reach 0)
TEST_F(StageWeightsTest, UpdateDecaysTheCounts) {

  count(kRandom, 64, 32, 1, 32);
  w.ok[1] = 1;
  stage_weights_update(&w);
  EXPECT_EQ(w.outputs[0], 62 * STAGE_WEIGHTS_ONE);
  EXPECT_EQ(w.runs[0], 31 * STAGE_WEIGHTS_ONE);
  EXPECT_EQ(w.finds[0], 31 * STAGE_WEIGHTS_ONE);
  EXPECT_EQ(w.ok[0], STAGE_WEIGHTS_ONE - STAGE_WEIGHTS_ONE / 32);
  EXPECT_EQ(w.ok[1], 0u);

}

// Huge counts and weights give no overflow: the counts stop at the largest
// value, and the rates stay right
TEST_F(StageWeightsTest, HugeCountsDoNotOverflow) {

  const size_t configured[STAGE_WEIGHTS_COUNT] = {SIZE_MAX, SIZE_MAX, SIZE_MAX};
  stage_weights_init(&w, configured);
  for (int i = 0; i < STAGE_WEIGHTS_COUNT; ++i) {

    w.outputs[i] = UINT64_MAX;
    w.runs[i] = UINT64_MAX;
    w.ok[i] = UINT64_MAX;

  }

  w.finds[0] = UINT64_MAX / 2;
  w.finds[1] = UINT64_MAX / 4;
  w.finds[2] = UINT64_MAX / 4;
  stage_weights_count_output(&w, kRandom);
  stage_weights_count_run(&w, kRandom, true);
  stage_weights_count_find(&w, kRandom);
  EXPECT_EQ(w.outputs[0], UINT64_MAX);
  EXPECT_EQ(w.runs[0], UINT64_MAX);
  EXPECT_EQ(w.ok[0], UINT64_MAX);

  w.period_outputs = 0;
  w.finds[0] = UINT64_MAX / 2;
  stage_weights_update(&w);
  // Finds: shares 2/4, 1/4, 1/4. OK: shares 1/3 each.
  const double c = STAGE_WEIGHT_MAX;
  const double f[STAGE_WEIGHTS_COUNT] = {3 * (0.5 + 1.0 / 3) / 2,
                                         3 * (0.25 + 1.0 / 3) / 2,
                                         3 * (0.25 + 1.0 / 3) / 2};
  for (int i = 0; i < STAGE_WEIGHTS_COUNT; ++i) {

    EXPECT_NEAR(weight(i) / c, f[i], 1e-4) << i;
    EXPECT_LE(w.draw[i], (uint64_t)STAGE_WEIGHT_MAX) << i;
    EXPECT_NEAR((double)w.draw[i] / w.draw[1], f[i] / f[1], 1e-4) << i;

  }

  // All finds in one stage give the largest factor, 3
  w.finds[0] = UINT64_MAX;
  w.finds[1] = w.finds[2] = 0;
  w.ok[0] = UINT64_MAX;
  w.ok[1] = w.ok[2] = 0;
  stage_weights_update(&w);
  EXPECT_EQ(w.current[0], 3 * STAGE_WEIGHT_MAX * STAGE_WEIGHTS_ONE);
  EXPECT_EQ(w.current[1], STAGE_WEIGHT_MAX * STAGE_WEIGHTS_ONE / 10);
  EXPECT_LE(w.draw[0], (uint64_t)STAGE_WEIGHT_MAX);
  EXPECT_NEAR((double)w.draw[0] / w.draw[1], 30, 1e-3);

}

// More finds than outputs count as the outputs: the rate is at most 1
TEST_F(StageWeightsTest, RateIsAtMostOne) {

  count(kRandom, 10, 1000, 0);
  count(kRecursive, 10, 10, 0);
  count(kSplice, 10, 0, 0);
  stage_weights_update(&w);
  EXPECT_NEAR(weight(0), 1500, 2);
  EXPECT_NEAR(weight(1), 1500, 2);
  EXPECT_EQ(weight(2), 100);

}

// Small configured weights adapt too: the weights keep 16 fraction bits.
// Shares 4/6, 1/6, 1/6 give 2, 0.5, 0.5 (a draw of 4:1:1).
TEST_F(StageWeightsTest, SmallWeightsAdapt) {

  const size_t ones[STAGE_WEIGHTS_COUNT] = {1, 1, 1};
  stage_weights_init(&w, ones);
  count(kRandom, 1000, 40, 0);
  count(kRecursive, 1000, 10, 0);
  count(kSplice, 1000, 10, 0);
  stage_weights_update(&w);
  EXPECT_NEAR(weight(0), 2, 1e-3);
  EXPECT_NEAR(weight(1), 0.5, 1e-3);
  EXPECT_NEAR(weight(2), 0.5, 1e-3);
  EXPECT_NEAR((double)w.draw[0] / w.draw[1], 4, 1e-3);
  EXPECT_NEAR((double)w.draw[0] / w.draw[2], 4, 1e-3);

  // Shares 2/4, 1/4, 1/4 give 3, 1.5, 1.5 (a draw of 2:1:1)
  const size_t twos[STAGE_WEIGHTS_COUNT] = {2, 2, 2};
  stage_weights_init(&w, twos);
  count(kRandom, 1000, 20, 0);
  count(kRecursive, 1000, 10, 0);
  count(kSplice, 1000, 10, 0);
  stage_weights_update(&w);
  EXPECT_NEAR(weight(0), 3, 1e-3);
  EXPECT_NEAR(weight(1), 1.5, 1e-3);
  EXPECT_NEAR(weight(2), 1.5, 1e-3);
  EXPECT_NEAR((double)w.draw[0] / w.draw[1], 2, 1e-3);

}

// A stage with no outputs in the window has no rates (0/0). It keeps its
// weight, and the other stages share the scores.
TEST_F(StageWeightsTest, StageWithNoOutputsKeepsItsWeight) {

  w.current[1] = 777 * STAGE_WEIGHTS_ONE;
  count(kRandom, 1000, 10, 100);
  count(kSplice, 1000, 30, 300);
  stage_weights_update(&w);
  EXPECT_EQ(w.current[1], 777 * STAGE_WEIGHTS_ONE);
  // Shares 1/4 and 3/4 of the two stages with outputs
  EXPECT_NEAR(weight(0), 500, 2);
  EXPECT_NEAR(weight(2), 1500, 2);

}

// The statistics file shows the weights in step variables, rounded to the
// nearest whole number, and at least 1 for a stage that is not off. In the
// fixed mode, these are the weights of the draw.
TEST_F(StageWeightsTest, ShownWeights) {

  const size_t configured[STAGE_WEIGHTS_COUNT] = {500000000, 0, SIZE_MAX};
  stage_weights_init(&w, configured);
  EXPECT_EQ(shown(),
            std::vector<uint64_t>({500000000, 0, (uint64_t)STAGE_WEIGHT_MAX}));

  const size_t small[STAGE_WEIGHTS_COUNT] = {1, 1, 3};
  stage_weights_init(&w, small);
  count(kRandom, 1000, 40, 0);
  count(kRecursive, 1000, 0, 0);
  count(kSplice, 1000, 10, 0);
  stage_weights_update(&w);
  // 2.4, 0.1 (the floor), and 1.8 (the floor 0.3 is lower)
  EXPECT_NEAR(weight(0), 2.4, 1e-3);
  EXPECT_NEAR(weight(1), 0.1, 1e-3);
  EXPECT_NEAR(weight(2), 1.8, 1e-3);
  EXPECT_EQ(shown(), std::vector<uint64_t>({2, 1, 2}));

}
