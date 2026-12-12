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

#include <dlfcn.h>

#include <cstdio>
#include <cstdint>
#include <cstdlib>
#include <fstream>

#include <algorithm>
#include <set>
#include <utility>
#include <vector>
#include <string>

#include "custom_mutator.h"
#include "output_hashes.h"
#include "f1_c_fuzz.h"
#include "tree.h"
#include "tree_mutation.h"
#include "utils.h"

#include "gtest/gtest.h"
#include "alt_weights_helpers.h"
#include "tree_edit_helpers.h"
#include "grammar_helpers.h"

using namespace std;

struct custom_mutator {

  my_mutator_t *data;

};

#ifdef DEBUG_BUILD
static void dump_test_case(uint8_t *buf, size_t buf_size) {

  fprintf(stderr, "%.*s\n", (int)buf_size, buf);

}

#endif

class CustomMutatorTest : public ::testing::Test {

 protected:
  afl_t                 *afl = nullptr;
  struct custom_mutator *mutator = nullptr;
  string                 out_dir = "afl_test_fuzz_out";
  string                 tree_out_dir = out_dir + "/trees";
  string                 queue_dir = out_dir + "/queue";

  CustomMutatorTest() {

    // Check whether the directory exists
    if (!create_directory(out_dir.c_str())) {

      perror("Cannot create the output directory (CustomMutatorTest)");
      exit(EXIT_FAILURE);

    }

    if (!create_directory(tree_out_dir.c_str())) {

      perror("Cannot create the tree output directory (CustomMutatorTest)");
      exit(EXIT_FAILURE);

    }

    if (!create_directory(queue_dir.c_str())) {

      perror("Cannot create the queue output directory (CustomMutatorTest)");
      exit(EXIT_FAILURE);

    }

    // Set max tree length
    tree_set_max_len(100);

  }

  ~CustomMutatorTest() override {

    remove_directory(out_dir.c_str());

  }

  void SetUp() override {

    // A value in the shell must not change the tests
    unsetenv("OUTPUT_HASHES");
    unsetenv("STAGE_WEIGHTS");
    unsetenv("RULES_MUTATION_STEPS");
    unsetenv("RULES_MUTATION_ONCE");
    unsetenv("ALTERNATIVE_WEIGHTS");
    mutator = (struct custom_mutator *)calloc(1, sizeof(struct custom_mutator));
    ASSERT_NE(mutator, nullptr);

    // Initialize the custom mutator
    mutator->data = afl_custom_init(afl, 0);  // fixed random seed
    ASSERT_NE(mutator->data, nullptr);

  }

  // Start the mutator again with OUTPUT_HASHES=0, for a test that needs an
  // output at each call. It sets the random seed to 0.
  void restart_without_output_hashes() {

    afl_custom_deinit(mutator->data);
    setenv("OUTPUT_HASHES", "0", 1);
    mutator->data = afl_custom_init(afl, 0);
    unsetenv("OUTPUT_HASHES");
    ASSERT_NE(mutator->data, nullptr);

  }

  // Run one pick of the entry "fn". Return the rules pairs of the pick as the
  // pre-order index of the node and the rule id.
  std::vector<std::pair<long, uint32_t>> rules_pick(const char *fn) {

    std::vector<std::pair<long, uint32_t>> pairs;
    EXPECT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn), 1);
    uint32_t count = grammar_mutator_fuzz_steps(mutator->data);
    for (uint32_t i = 0; i < count; ++i) {

      // The next rules pair, if this call is a rules step
      std::pair<long, uint32_t> next = {

          node_index(mutator->data->cur_rules_mutation_node),
          mutator->data->cur_rules_mutation_rule_id};
      uint8_t *buf = nullptr;
      mutator->data->described_stage = UINT8_MAX;
      afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0, 1 << 20);
      if (mutator->data->described_stage == 0) pairs.push_back(next);

    }

    return pairs;

  }

  // The pre-order index of a node, or -1 for none (FT_NONE)
  static long node_index(uint32_t node) {

    return node == FT_NONE ? -1 : (long)node;

  }

  void TearDown() override {

    // Deinitialize the custom mutator
    afl_custom_deinit(mutator->data);
    mutator->data = nullptr;
    free(mutator);
    mutator = nullptr;

  }

};

// Write a test case file, as AFL++ does before it calls
// `afl_custom_queue_new_entry`
static void write_test_case(const string &fn, const uint8_t *buf,
                            size_t buf_size) {

  FILE *f = fopen(fn.c_str(), "wb");
  ASSERT_NE(f, nullptr);
  ASSERT_EQ(fwrite(buf, 1, buf_size, f), buf_size);
  fclose(f);

}

TEST_F(CustomMutatorTest, Fuzzing) {

  uint8_t *buf = nullptr;
  size_t   buf_size;

  // prepare a tree
  auto tree = gen_init__(0);
  dump_tree_to_test_case(tree, "afl_test_fuzz_out/queue/fuzz_0");
  write_tree_to_file(tree, "afl_test_fuzz_out/trees/fuzz_0");

  uint8_t ret = afl_custom_queue_get(
      mutator->data, (const uint8_t *)"afl_test_fuzz_out/queue/fuzz_0");
  EXPECT_EQ(ret, 1);

  tree_get_size(tree);
  tree_to_buf(tree);
  tree_get_recursion_edges(tree);
  // The old count with no step limit
  mutator->data->fuzz_steps_max = 0;
  int num = grammar_mutator_fuzz_steps(mutator->data);
  int expected_num = rules_mutation_count(tree) +
                     default_random_mutation_steps +
                     default_splicing_mutation_steps;
  if (tree_recursion_edges_left(tree) > 0)
    expected_num += default_random_recursive_mutation_steps;
  EXPECT_EQ(num, expected_num);
  // 200 calls are enough. A call can drop its output.
  for (int i = 0; i < std::min(num, 200); ++i) {

    buf_size = afl_custom_fuzz(mutator->data, tree->data_buf, tree->data_len,
                               &buf, nullptr, 0, 4096);
    // A dropped output (too big or known) gives no buffer
    if (!buf) {

      EXPECT_EQ(buf_size, 0u);
      continue;

    }

    string fn_new = "afl_test_fuzz_out/queue/fuzz_0_" + to_string(i);
    write_test_case(fn_new, buf, buf_size);
    afl_custom_queue_new_entry(
        mutator->data, (const uint8_t *)fn_new.c_str(),
        (const uint8_t *)"afl_test_fuzz_out/queue/fuzz_0");

#ifdef DEBUG_BUILD
    fprintf(stderr, "=====%d=====\n", i + 1);
    dump_test_case(buf, buf_size);
#endif

  }

  tree_free(tree);

}

// Give each non-terminal node the unknown rule id, as grammar_parser does for
// token nodes. Return the number of rules mutation pairs of the tree.
static size_t set_unknown_rule_ids(tree_t *tree) {

  size_t pairs = 0;
  for (uint32_t i = 0; i < tree->ft.n; ++i) {

    fnode_t *f = &tree->ft.nodes[i];
    if (f->type == 0) continue;
    f->rule = RULE_ID_UNKNOWN;
    pairs += node_num_rules[f->type];

  }

  return pairs;

}

TEST_F(CustomMutatorTest, FuzzingUnknownRuleIds) {

  ASSERT_NO_FATAL_FAILURE(restart_without_output_hashes());
  uint8_t *buf = nullptr;

  auto   tree = gen_init__(0);
  size_t pairs = set_unknown_rule_ids(tree);
  ASSERT_GT(pairs, 0u);
  EXPECT_EQ(rules_mutation_count(tree), pairs);
  dump_tree_to_test_case(tree, "afl_test_fuzz_out/queue/fuzz_unknown_0");
  write_tree_to_file(tree, "afl_test_fuzz_out/trees/fuzz_unknown_0");

  ASSERT_EQ(afl_custom_queue_get(
                mutator->data,
                (const uint8_t *)"afl_test_fuzz_out/queue/fuzz_unknown_0"),
            1);
  ASSERT_GE(grammar_mutator_fuzz_steps(mutator->data), pairs);

  // Each rules mutation step has a node and a rule to try, also the last one.
  tree_to_buf(tree);
  for (size_t i = 0; i < pairs; ++i) {

    buf = nullptr;
    size_t buf_size = afl_custom_fuzz(mutator->data, tree->data_buf,
                                      tree->data_len, &buf, nullptr, 0, 4096);
    EXPECT_NE(buf, nullptr) << i;
    EXPECT_GT(buf_size, 0u) << i;

  }

  tree_free(tree);

}

TEST_F(CustomMutatorTest, FuzzingParsingError) {

  ASSERT_NO_FATAL_FAILURE(restart_without_output_hashes());
  uint8_t *buf = nullptr;
  size_t   buf_size;

  // prepare a tree that does not follow the grammar
  auto node1 = node_create_with_rule_id(1, 0);
  auto node2 = node_create_with_val(0, "\x01\x02\x03\x04", 4);
  node_init_subnodes(node1, 1);
  node_set_subnode(node1, 0, node2);
  auto tree = tree_from_nodes(node1);
  ASSERT_NE(tree, nullptr);

  dump_tree_to_test_case(tree, "afl_test_fuzz_out/queue/fuzz_parsing_error_0");
  // does not write the tree in advance, ask ANTLR4 shim to parse the test case
  //  write_tree_to_file(tree, "afl_test_fuzz_out/trees/fuzz_0");

  uint8_t ret = afl_custom_queue_get(
      mutator->data,
      (const uint8_t *)"afl_test_fuzz_out/queue/fuzz_parsing_error_0");
  EXPECT_EQ(ret, 1);

  tree_get_size(tree);
  tree_to_buf(tree);
  tree_get_recursion_edges(tree);
  // The old count with no step limit. The pick uses the tree of the parse,
  // not the tree that wrote the bytes, so it gets the count of the parse
  // tree. (With some grammars, both trees give the same count.)
  mutator->data->fuzz_steps_max = 0;
  int     num = grammar_mutator_fuzz_steps(mutator->data);
  tree_t *parsed = tree_from_buf(tree->data_buf, tree->data_len);
  ASSERT_NE(parsed, nullptr);
  EXPECT_FALSE(tree_equal(parsed, tree));
  tree_get_size(parsed);
  tree_get_recursion_edges(parsed);
  int expected_num = rules_mutation_count(parsed) +
                     default_random_mutation_steps +
                     default_splicing_mutation_steps;
  if (tree_recursion_edges_left(parsed) > 0)
    expected_num += default_random_recursive_mutation_steps;
  tree_free(parsed);
  EXPECT_EQ(num, expected_num);
  // 200 calls are enough. Each call must give an output.
  for (int i = 0; i < std::min(num, 200); ++i) {

    buf_size = afl_custom_fuzz(mutator->data, tree->data_buf, tree->data_len,
                               &buf, nullptr, 0, 4096);
    EXPECT_NE(buf, nullptr);
    string fn_new =
        "afl_test_fuzz_out/queue/fuzz_parsing_error_0_" + to_string(i);
    write_test_case(fn_new, buf, buf_size);
    afl_custom_queue_new_entry(
        mutator->data, (const uint8_t *)fn_new.c_str(),
        (const uint8_t *)"afl_test_fuzz_out/queue/fuzz_parsing_error_0");

#ifdef DEBUG_BUILD
    fprintf(stderr, "=====%d=====\n", i + 1);
    dump_test_case(buf, buf_size);
#endif

  }

  tree_free(tree);

}

TEST_F(CustomMutatorTest, FuzzingNoRulesMutation) {

  ASSERT_NO_FATAL_FAILURE(restart_without_output_hashes());
  uint8_t *buf = nullptr;
  size_t   buf_size;

  // prepare a tree that does not follow the grammar
  auto node1 = node_create_with_rule_id(1, 0);
  auto node2 = node_create_with_val(0, "test", 4);
  node_init_subnodes(node1, 1);
  node_set_subnode(node1, 0, node2);
  auto tree = tree_from_nodes(node1);
  ASSERT_NE(tree, nullptr);

  dump_tree_to_test_case(tree, "afl_test_fuzz_out/queue/fuzz_no_rules_mut_0");
  write_tree_to_file(tree, "afl_test_fuzz_out/trees/fuzz_no_rules_mut_0");

  uint8_t ret = afl_custom_queue_get(
      mutator->data,
      (const uint8_t *)"afl_test_fuzz_out/queue/fuzz_no_rules_mut_0");
  EXPECT_EQ(ret, 1);

  tree_get_size(tree);
  tree_to_buf(tree);
  tree_get_recursion_edges(tree);
  // The old count with no step limit
  mutator->data->fuzz_steps_max = 0;
  int num = grammar_mutator_fuzz_steps(mutator->data);
  int expected_num = rules_mutation_count(tree) +
                     default_random_mutation_steps +
                     default_splicing_mutation_steps;
  if (tree_recursion_edges_left(tree) > 0)
    expected_num += default_random_recursive_mutation_steps;
  EXPECT_EQ(num, expected_num);
  // 200 calls are enough. Each call must give an output.
  for (int i = 0; i < std::min(num, 200); ++i) {

    buf_size = afl_custom_fuzz(mutator->data, tree->data_buf, tree->data_len,
                               &buf, nullptr, 0, 4096);
    EXPECT_NE(buf, nullptr);
    string fn_new =
        "afl_test_fuzz_out/queue/fuzz_no_rules_mut_0_" + to_string(i);
    write_test_case(fn_new, buf, buf_size);
    afl_custom_queue_new_entry(
        mutator->data, (const uint8_t *)fn_new.c_str(),
        (const uint8_t *)"afl_test_fuzz_out/queue/fuzz_no_rules_mut_0");

#ifdef DEBUG_BUILD
    fprintf(stderr, "=====%d=====\n", i + 1);
    dump_test_case(buf, buf_size);
#endif

  }

  tree_free(tree);

}

// The sizes of a node can be larger than its node and edge lists. For example,
// a list walk that runs out of memory gives a short list. The trim stages take
// their step counts from the lists, so each step has a node or an edge.
TEST_F(CustomMutatorTest, TrimmingWithSizesLargerThanTheLists) {

  for (int success = 0; success <= 1; ++success) {

    random_set_seed(1234);
    auto         tree = gen_init__(20);
    const string fn = queue_dir + "/trim_sizes_" + to_string(success);
    dump_tree_to_test_case(tree, fn.c_str());
    ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
              1);

    tree_t *cur = mutator->data->tree_cur;
    ASSERT_NE(cur, nullptr);
    ASSERT_NE(cur->nt_size, nullptr);
    cur->nt_size[0] += 5;
    cur->re_size[0] += 5;

    int32_t stage_max = afl_custom_init_trim(mutator->data, nullptr, 0);
    EXPECT_EQ((size_t)stage_max,
              tree_non_terminals_left(cur) + tree_recursion_edges_left(cur));

    int32_t stage_cur = 0;
    while (stage_cur < stage_max) {

      uint8_t *buf = nullptr;
      afl_custom_trim(mutator->data, &buf);
      stage_cur = afl_custom_post_trim(mutator->data, success);

    }

    tree_free(tree);

  }

}

// A successful trim keeps the trimmed tree with only the bytes of its leaves.
// So the later outputs of the entry copy no dead bytes.
TEST_F(CustomMutatorTest, SuccessfulTrimKeepsNoDeadBytes) {

  // "(" + <1> + ")" where <1> is "{" + <1> + "}" and the inner <1> has 1000
  // bytes. The recursive trim below the root puts the inner <1> in the place
  // of the outer one.
  const string big(1000, 'x');
  node_t      *inner = node_create(1);
  node_init_subnodes(inner, 1);
  node_set_subnode(inner, 0, node_create_with_val(0, big.data(), big.size()));
  node_t *outer = node_create(1);
  node_init_subnodes(outer, 3);
  node_set_subnode(outer, 0, node_create_with_val(0, "{", 1));
  node_set_subnode(outer, 1, inner);
  node_set_subnode(outer, 2, node_create_with_val(0, "}", 1));
  node_t *root = node_create(2);
  node_init_subnodes(root, 3);
  node_set_subnode(root, 0, node_create_with_val(0, "(", 1));
  node_set_subnode(root, 1, outer);
  node_set_subnode(root, 2, node_create_with_val(0, ")", 1));
  tree_t *tree = tree_from_nodes(root);
  ASSERT_NE(tree, nullptr);

  const string fn = queue_dir + "/trim_dead_bytes";
  dump_tree_to_test_case(tree, fn.c_str());
  write_tree_to_file(tree, (tree_out_dir + "/trim_dead_bytes").c_str());
  tree_free(tree);
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
            1);
  ASSERT_GT(afl_custom_init_trim(mutator->data, nullptr, 0), 0);

  // Fail each subtree step. Then the recursive step succeeds.
  uint8_t *buf = nullptr;
  while (mutator->data->cur_trimming_stage == 0) {

    afl_custom_trim(mutator->data, &buf);
    afl_custom_post_trim(mutator->data, 0);

  }

  ASSERT_EQ(mutator->data->cur_trimming_stage, 1);
  ASSERT_GT(afl_custom_trim(mutator->data, &buf), 0u);
  afl_custom_post_trim(mutator->data, 1);

  tree_t *cur = mutator->data->tree_cur;
  ASSERT_NE(cur, nullptr);
  ASSERT_TRUE(tree_to_buf(cur));
  EXPECT_EQ(string((const char *)cur->data_buf, cur->data_len),
            "(" + big + ")");
  EXPECT_TRUE(ftree_check(&cur->ft));
  EXPECT_EQ(cur->ft.vals_len, cur->data_len);

}

// A successful trim step whose tree cannot be built (on no memory, or here
// for an edit out of range) drops the tree of the entry. It also starts the
// rules stage of the entry again, as a successful trim does.
TEST_F(CustomMutatorTest, TrimStepWithNoTreeResetsTheRulesState) {

  node_t *inner = node_create(1);
  node_init_subnodes(inner, 1);
  node_set_subnode(inner, 0, node_create_with_val(0, "x", 1));
  node_t *outer = node_create(1);
  node_init_subnodes(outer, 3);
  node_set_subnode(outer, 0, node_create_with_val(0, "{", 1));
  node_set_subnode(outer, 1, inner);
  node_set_subnode(outer, 2, node_create_with_val(0, "}", 1));
  node_t *root = node_create(2);
  node_init_subnodes(root, 3);
  node_set_subnode(root, 0, node_create_with_val(0, "(", 1));
  node_set_subnode(root, 1, outer);
  node_set_subnode(root, 2, node_create_with_val(0, ")", 1));
  tree_t *tree = tree_from_nodes(root);
  ASSERT_NE(tree, nullptr);

  const string fn = queue_dir + "/trim_no_tree";
  dump_tree_to_test_case(tree, fn.c_str());
  write_tree_to_file(tree, (tree_out_dir + "/trim_no_tree").c_str());
  tree_free(tree);
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
            1);
  size_t *done = mutator->data->rules_done_cur;
  ASSERT_NE(done, nullptr);
  *done = 5;

  ASSERT_GT(afl_custom_init_trim(mutator->data, nullptr, 0), 0);
  uint8_t *buf = nullptr;
  afl_custom_trim(mutator->data, &buf);
  ASSERT_TRUE(mutator->data->trim_step_ready);
  // An edit node past the last node makes tree_edit_apply give no tree.
  mutator->data->out_edit.count = 1;
  mutator->data->out_edit.repl[0] = {mutator->data->tree_cur->ft.n, 0,
                                     TREE_DONOR_SCRATCH, 0};
  afl_custom_post_trim(mutator->data, 1);

  EXPECT_EQ(mutator->data->tree_cur, nullptr);
  EXPECT_FALSE(mutator->data->cur_bytes_ok);
  EXPECT_FALSE(mutator->data->pick_ready);
  EXPECT_EQ(*done, 0u);

}

// A successful recursive trim step after a failed one leaves the tried edge
// out of the new edge list.
TEST_F(CustomMutatorTest, TrimDropsTheTriedRecursionEdgeFromTheNewList) {

  if (!grammar_is_recursive()) GTEST_SKIP() << kNotRecursive;
  // A small tree has no recursion edges. Take the first tree with 3 or more.
  random_set_seed(1234);
  tree_t *tree = nullptr;
  for (int i = 0; i < 100; ++i) {

    tree_free(tree);
    tree = gen_init__(1000);
    if (tree_get_recursion_edges(tree) && tree_recursion_edges_left(tree) >= 3)
      break;

  }

  ASSERT_GE(tree_recursion_edges_left(tree), 3u);
  const string fn = queue_dir + "/trim_skip_edges";
  dump_tree_to_test_case(tree, fn.c_str());
  write_tree_to_file(tree, (tree_out_dir + "/trim_skip_edges").c_str());
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
            1);
  // Give the trim enough steps to reach the recursive stage. The guard puts
  // the default back at the end of the test.
  struct TrimStepsGuard {

    size_t saved = default_trimming_steps;
    ~TrimStepsGuard() {

      default_trimming_steps = saved;

    }

  } guard;

  default_trimming_steps = 1000000000;
  ASSERT_GT(afl_custom_init_trim(mutator->data, nullptr, 0), 0);

  // Fail each subtree step
  uint8_t *buf = nullptr;
  while (mutator->data->cur_trimming_stage == 0) {

    afl_custom_trim(mutator->data, &buf);
    afl_custom_post_trim(mutator->data, 0);

  }

  ASSERT_EQ(mutator->data->cur_trimming_stage, 1);
  ASSERT_GE(mutator->data->total_recursive_trimming_steps, 2u);

  // The first recursive step fails
  afl_custom_trim(mutator->data, &buf);
  ASSERT_NE(buf, nullptr);
  afl_custom_post_trim(mutator->data, 0);

  // The next step succeeds. The trimmed tree still has recursion edges.
  afl_custom_trim(mutator->data, &buf);
  ASSERT_NE(buf, nullptr);
  tree_t *trimmed =
      tree_edit_apply(mutator->data->tree_cur, &mutator->data->out_edit);
  ASSERT_NE(trimmed, nullptr);
  ASSERT_TRUE(tree_get_recursion_edges(trimmed));
  size_t new_edges = tree_recursion_edges_left(trimmed);
  tree_free(trimmed);
  ASSERT_GE(new_edges, 1u);
  afl_custom_post_trim(mutator->data, 1);

  // The tried edge is not in the new list
  EXPECT_EQ(tree_recursion_edges_left(mutator->data->tree_cur), new_edges - 1);

  tree_free(tree);

}

// Run the trim of the current entry with each step failed. Return the number
// of steps.
static size_t count_failed_trim_steps(my_mutator_t *data, int32_t stage_max) {

  size_t   steps = 0;
  int32_t  stage_cur = 0;
  uint8_t *buf = nullptr;
  while (stage_cur < stage_max) {

    afl_custom_trim(data, &buf);
    stage_cur = afl_custom_post_trim(data, 0);
    ++steps;

  }

  return steps;

}

// The trim stops after TRIMMING_STEPS steps (default 30). 0 turns the trim
// off, and a very large value gives no limit in practice.
TEST_F(CustomMutatorTest, TrimmingStepsSetting) {

  const size_t kDefaultTrimmingSteps = 30;

  // The mutator keeps the last value that it read. So a value from the shell
  // stays in effect, and the default cannot come back.
  if (getenv("TRIMMING_STEPS"))
    GTEST_SKIP() << "TRIMMING_STEPS is set in the environment";
  // A tree with no recursion edge has a trim step for each nonterminal node
  if (grammar_max_nonterminals() <= kDefaultTrimmingSteps)
    GTEST_SKIP() << "no tree of the grammar has more than 30 trim steps";

  // Take the first tree with more trim steps than the default. Few trees are
  // this large, so try many. The lists of the tree give its step count.
  random_set_seed(1234);
  tree_t *tree = nullptr;
  size_t  tree_steps = 0;
  for (int i = 0; i < 5000 && tree_steps <= kDefaultTrimmingSteps; ++i) {

    tree_free(tree);
    tree = gen_init__(1000);
    tree_steps =
        tree_get_non_terminal_nodes(tree) && tree_get_recursion_edges(tree)
            ? tree_non_terminals_left(tree) + tree_recursion_edges_left(tree)
            : 0;

  }

  ASSERT_GT(tree_steps, kDefaultTrimmingSteps);

  // The tree file gives the entry this tree
  const string fn = queue_dir + "/trim_steps_setting";
  dump_tree_to_test_case(tree, fn.c_str());
  write_tree_to_file(tree, (tree_out_dir + "/trim_steps_setting").c_str());
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
            1);
  int32_t total = afl_custom_init_trim(mutator->data, nullptr, 0);
  ASSERT_EQ((size_t)total, tree_steps);

  // The default
  EXPECT_EQ(count_failed_trim_steps(mutator->data, total),
            kDefaultTrimmingSteps);

  // Read the setting again, and load the same entry (from its tree file)
  auto reinit = [&](const char *value) {

    setenv("TRIMMING_STEPS", value, 1);
    afl_custom_deinit(mutator->data);
    mutator->data = afl_custom_init(afl, 0);
    ASSERT_NE(mutator->data, nullptr);
    ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
              1);

  };

  ASSERT_NO_FATAL_FAILURE(reinit("0"));
  EXPECT_EQ(afl_custom_init_trim(mutator->data, nullptr, 0), 0);

  ASSERT_NO_FATAL_FAILURE(reinit("1000000000"));
  int32_t all = afl_custom_init_trim(mutator->data, nullptr, 0);
  EXPECT_EQ(all, total);
  EXPECT_EQ(count_failed_trim_steps(mutator->data, all), (size_t)all);

  // Put the default back for the next tests
  ASSERT_NO_FATAL_FAILURE(reinit(to_string(kDefaultTrimmingSteps).c_str()));
  unsetenv("TRIMMING_STEPS");
  tree_free(tree);

}

// Stale counts (here 0 at the root) do not stop the fuzz stages. They compute
// the counts again, so the random and splicing stages find a node.
TEST_F(CustomMutatorTest, FuzzingWithStaleRootSizes) {

  ASSERT_NO_FATAL_FAILURE(restart_without_output_hashes());
  random_set_seed(1234);
  auto         tree = gen_init__(20);
  const string fn = queue_dir + "/fuzz_stale_sizes";
  dump_tree_to_test_case(tree, fn.c_str());
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
            1);
  ASSERT_NE(mutator->data->tree_cur, nullptr);
  ASSERT_NE(mutator->data->tree_cur->nt_size, nullptr);
  mutator->data->tree_cur->nt_size[0] = 0;
  mutator->data->tree_cur->re_size[0] = 0;

  uint32_t num = grammar_mutator_fuzz_steps(mutator->data);
  ASSERT_GT(num, 0u);
  for (uint32_t i = 0; i < num; ++i) {

    uint8_t *buf = nullptr;
    afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0, 4096);
    ASSERT_NE(buf, nullptr) << i;

  }

  tree_free(tree);

}

// A tree with a terminal root has no node to mutate or trim
TEST_F(CustomMutatorTest, TerminalRootHasNoFuzzOrTrimSteps) {

  auto tree = tree_from_nodes(node_create_with_val(0, "x", 1));
  ASSERT_NE(tree, nullptr);
  const string fn = queue_dir + "/terminal_root";
  const string tree_fn = tree_out_dir + "/terminal_root";
  dump_tree_to_test_case(tree, fn.c_str());
  write_tree_to_file(tree, tree_fn.c_str());
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
            1);
  ASSERT_NE(mutator->data->tree_cur, nullptr);
  ASSERT_EQ(mutator->data->tree_cur->ft.nodes[0].type, 0u);

  EXPECT_EQ(grammar_mutator_fuzz_steps(mutator->data), 0u);
  EXPECT_EQ(afl_custom_init_trim(mutator->data, nullptr, 0), 0);

  // AFL++ calls the fuzz stage also for this entry. It gives no output.
  for (int i = 0; i < 5; ++i) {

    uint8_t *buf = nullptr;
    EXPECT_EQ(
        afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0, 1 << 20),
        0u);
    EXPECT_EQ(buf, nullptr);

  }

  tree_free(tree);

}

// The labels that `afl_custom_describe` gives for the stages 0 to 3
static const char *const kStageLabels[] = {"op:gm-rules", "op:gm-random",
                                           "op:gm-recursive", "op:gm-splice"};

// Write a random tree as a queue entry and its tree file. Return the name of
// the queue entry.
static string queue_random_tree(const string &queue_dir,
                                const string &tree_out_dir,
                                const string &name) {

  auto         tree = gen_init__(0);
  const string fn = queue_dir + "/" + name;
  dump_tree_to_test_case(tree, fn.c_str());
  write_tree_to_file(tree, (tree_out_dir + "/" + name).c_str());
  tree_free(tree);
  return fn;

}

// AFL++ calls `afl_custom_describe` after `afl_custom_fuzz` returns. The label
// must name the stage that the call picked.
TEST_F(CustomMutatorTest, DescribeNamesTheStageOfEachOutput) {

  ASSERT_NO_FATAL_FAILURE(restart_without_output_hashes());
  const string fn = queue_random_tree(queue_dir, tree_out_dir, "describe");
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
            1);
  uint32_t num = grammar_mutator_fuzz_steps(mutator->data);
  ASSERT_GT(num, 0u);

  for (uint32_t i = 0; i < num; ++i) {

    uint8_t *buf = nullptr;
    afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0, 4096);
    ASSERT_NE(buf, nullptr);
    // Each call picks its stage
    uint8_t stage = mutator->data->cur_fuzzing_stage;
    ASSERT_LT(stage, 4u);

    const char *label = afl_custom_describe(mutator->data, 256);
    ASSERT_NE(label, nullptr) << "step " << i;
    EXPECT_STREQ(label, kStageLabels[stage]) << "step " << i;

  }

}

// Without an output of the current entry, there is no label. AFL++ then uses
// its own description. AFL++ also gives the space left in the file name, and
// the label must fit in it.
TEST_F(CustomMutatorTest, DescribeIsNullBeforeTheFirstOutput) {

  if (grammar_tree_count() == 1) GTEST_SKIP() << kOneTree;
  const string fn = queue_random_tree(queue_dir, tree_out_dir, "describe_new");
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
            1);
  EXPECT_EQ(afl_custom_describe(mutator->data, 256), nullptr);

  ASSERT_GT(grammar_mutator_fuzz_steps(mutator->data), 0u);
  uint8_t *buf = nullptr;
  afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0, 4096);
  ASSERT_NE(buf, nullptr);
  EXPECT_NE(afl_custom_describe(mutator->data, 256), nullptr);

  // Each label starts with "op:gm-"
  EXPECT_STREQ(afl_custom_describe(mutator->data, 6), "op:gm");
  EXPECT_EQ(afl_custom_describe(mutator->data, 0), nullptr);

  // The next entry starts with no label again
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
            1);
  EXPECT_EQ(afl_custom_describe(mutator->data, 256), nullptr);

}

// AFL++ 5.03c and later can add a trimmed case to the queue during the trim
// loop. Then AFL++ calls `afl_custom_queue_new_entry` before the next
// `afl_custom_trim` call. See issue #57.
TEST_F(CustomMutatorTest, QueueNewEntryDuringTrim) {

  random_set_seed(1234);

  uint8_t *buf = nullptr;
  size_t   buf_size;
  int32_t  stage_cur;
  int32_t  stage_max;

  auto tree = gen_init__(20);
  dump_tree_to_test_case(tree, "afl_test_fuzz_out/queue/trim_new_entry_0");
  write_tree_to_file(tree, "afl_test_fuzz_out/trees/trim_new_entry_0");

  ASSERT_EQ(afl_custom_queue_get(
                mutator->data,
                (const uint8_t *)"afl_test_fuzz_out/queue/trim_new_entry_0"),
            1);
  tree_t *tree_cur = mutator->data->tree_cur;
  string  tree_fn_cur = mutator->data->tree_fn_cur;

  stage_cur = 0;
  stage_max =
      afl_custom_init_trim(mutator->data, tree->data_buf, tree->data_len);
  ASSERT_GT(stage_max, 1);

  int i = 0;
  while (stage_cur < stage_max) {

    buf_size = afl_custom_trim(mutator->data, &buf);
    ASSERT_NE(buf, nullptr);
    string trimmed((const char *)buf, buf_size);
    stage_cur = afl_custom_post_trim(mutator->data, 0);

    // Each trimmed case reaches new coverage
    string fn_new =
        "afl_test_fuzz_out/queue/trim_new_entry_0_" + to_string(i++);
    write_test_case(fn_new, (const uint8_t *)trimmed.data(), trimmed.size());
    afl_custom_queue_new_entry(
        mutator->data, (const uint8_t *)fn_new.c_str(),
        (const uint8_t *)"afl_test_fuzz_out/queue/trim_new_entry_0");

    // The trim loop still uses the current tree
    EXPECT_EQ(mutator->data->tree_cur, tree_cur);
    EXPECT_EQ(string(mutator->data->tree_fn_cur), tree_fn_cur);

  }

  tree_free(tree);

}

// A mutated tree from the previous queue entry must not become the tree of
// a case that AFL++ adds during the trim of the next queue entry.
TEST_F(CustomMutatorTest, QueueNewEntryDuringTrimAfterFuzzing) {

  if (grammar_tree_count() == 1) GTEST_SKIP() << kOneTree;
  random_set_seed(1234);

  uint8_t *buf = nullptr;
  size_t   buf_size;

  auto tree_a = gen_init__(20);
  dump_tree_to_test_case(tree_a, "afl_test_fuzz_out/queue/stale_a");
  write_tree_to_file(tree_a, "afl_test_fuzz_out/trees/stale_a");
  auto tree_b = gen_init__(20);
  dump_tree_to_test_case(tree_b, "afl_test_fuzz_out/queue/stale_b");
  write_tree_to_file(tree_b, "afl_test_fuzz_out/trees/stale_b");

  // Fuzz the first entry once. The mutated case is not interesting.
  ASSERT_EQ(
      afl_custom_queue_get(mutator->data,
                           (const uint8_t *)"afl_test_fuzz_out/queue/stale_a"),
      1);
  ASSERT_GT(grammar_mutator_fuzz_steps(mutator->data), 0u);
  afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0, 4096);
  ASSERT_NE(buf, nullptr);

  // Trim the second entry. The first trimmed case reaches new coverage.
  ASSERT_EQ(
      afl_custom_queue_get(mutator->data,
                           (const uint8_t *)"afl_test_fuzz_out/queue/stale_b"),
      1);
  ASSERT_GT(
      afl_custom_init_trim(mutator->data, tree_b->data_buf, tree_b->data_len),
      0);
  buf_size = afl_custom_trim(mutator->data, &buf);
  ASSERT_NE(buf, nullptr);
  string trimmed((const char *)buf, buf_size);
  afl_custom_post_trim(mutator->data, 0);

  write_test_case("afl_test_fuzz_out/queue/stale_new",
                  (const uint8_t *)trimmed.data(), trimmed.size());
  afl_custom_queue_new_entry(
      mutator->data, (const uint8_t *)"afl_test_fuzz_out/queue/stale_new",
      (const uint8_t *)"afl_test_fuzz_out/queue/stale_b");

  // The saved tree must match the queued case
  tree_t *saved = read_tree_from_file("afl_test_fuzz_out/trees/stale_new");
  ASSERT_NE(saved, nullptr);
  tree_to_buf(saved);
  EXPECT_EQ(string((const char *)saved->data_buf, saved->data_len), trimmed);
  tree_free(saved);

  tree_free(tree_a);
  tree_free(tree_b);

}

static void expect_no_tree_file(const string &fn) {

  FILE *f = fopen(fn.c_str(), "rb");
  EXPECT_EQ(f, nullptr) << fn;
  if (f) fclose(f);

}

static string valid_test_case() {

  tree_t *gen = gen_init__(0);
  tree_to_buf(gen);
  string content((const char *)gen->data_buf, gen->data_len);
  tree_free(gen);
  return content;

}

// An entry without a tree: the fuzz stages return no data, and the trim
// callbacks do nothing.
TEST_F(CustomMutatorTest, RejectedEntryReturnsOne) {

  const string fn = queue_dir + "/rejected_0";
  write_test_case(fn, (const uint8_t *)"\xFD", 1);

  EXPECT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
            1);
  EXPECT_EQ(mutator->data->tree_cur, nullptr);
  EXPECT_EQ(grammar_mutator_fuzz_steps(mutator->data), 0u);
  EXPECT_EQ(afl_custom_init_trim(mutator->data, nullptr, 0), 0);
  expect_no_tree_file(tree_out_dir + "/rejected_0");

  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
            1);
  // AFL++ calls the fuzz stage also for this entry. It gives no output.
  for (int i = 0; i < 5; ++i) {

    uint8_t *buf = nullptr;
    EXPECT_EQ(
        afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0, 1 << 20),
        0u);
    EXPECT_EQ(buf, nullptr);

  }

  // The fuzz call overwrites the buffer. The trim calls do nothing.
  uint8_t *buf = (uint8_t *)0x1;
  EXPECT_EQ(afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0, 4096),
            0u);
  EXPECT_EQ(buf, nullptr);
  EXPECT_EQ(afl_custom_init_trim(mutator->data, nullptr, 0), 0);
  buf = (uint8_t *)0x1;
  EXPECT_EQ(afl_custom_trim(mutator->data, &buf), 0u);
  EXPECT_EQ(buf, nullptr);
  EXPECT_EQ(afl_custom_post_trim(mutator->data, 1), 0);
  EXPECT_EQ(afl_custom_post_trim(mutator->data, 0), 0);
  expect_no_tree_file(tree_out_dir + "/rejected_0");

}

TEST_F(CustomMutatorTest, RejectedEntryIsNotParsedAgain) {

  const string fn = queue_dir + "/rejected_1";
  write_test_case(fn, (const uint8_t *)"\xFD", 1);
  EXPECT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
            1);
  EXPECT_EQ(mutator->data->tree_cur, nullptr);

  // The file is valid now, but the set answers
  string valid = valid_test_case();
  write_test_case(fn, (const uint8_t *)valid.data(), valid.size());
  EXPECT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
            1);
  EXPECT_EQ(mutator->data->tree_cur, nullptr);

  // Another entry name is a new key
  const string fn2 = queue_dir + "/accepted_1";
  write_test_case(fn2, (const uint8_t *)valid.data(), valid.size());
  EXPECT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn2.c_str()),
            1);
  EXPECT_NE(mutator->data->tree_cur, nullptr);

}

TEST_F(CustomMutatorTest, RejectedEntryOutsideQueue) {

  const string dir = out_dir + "/other";
  ASSERT_TRUE(create_directory(dir.c_str()));
  const string fn = dir + "/rejected_2";
  write_test_case(fn, (const uint8_t *)"\xFD", 1);
  EXPECT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
            1);
  EXPECT_EQ(mutator->data->tree_cur, nullptr);

  string valid = valid_test_case();
  write_test_case(fn, (const uint8_t *)valid.data(), valid.size());
  EXPECT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
            1);
  EXPECT_EQ(mutator->data->tree_cur, nullptr);

}

// Read the tree file of a queue entry and give its bytes
static string tree_file_text(const string &fn) {

  tree_t *saved = read_tree_from_file(fn.c_str());
  if (!saved) return "<no tree file>";
  tree_to_buf(saved);
  string text((const char *)saved->data_buf, saved->data_len);
  tree_free(saved);
  return text;

}

// A new entry that the parser rejects gets no tree file. The callback still
// returns 0 (the queue file does not change).
TEST_F(CustomMutatorTest, QueueNewEntryOfAnInvalidCaseWritesNoTree) {

  const string orig = queue_dir + "/new_orig";
  const string fn = queue_dir + "/new_bad";
  write_test_case(orig, (const uint8_t *)"x", 1);
  write_test_case(fn, (const uint8_t *)"\xFD", 1);

  EXPECT_EQ(
      afl_custom_queue_new_entry(mutator->data, (const uint8_t *)fn.c_str(),
                                 (const uint8_t *)orig.c_str()),
      0);
  expect_no_tree_file(tree_out_dir + "/new_bad");
  EXPECT_EQ(mutator->data->out_base, nullptr);

}

// An initial entry has no original file name. The callback writes its tree
// file and creates the trees folder. It does not change the current tree.
TEST_F(CustomMutatorTest, QueueNewEntryWithoutOriginalWritesTheTreeFile) {

  ASSERT_TRUE(remove_directory(tree_out_dir.c_str()));
  const string fn = queue_dir + "/new_init";
  string       valid = valid_test_case();
  write_test_case(fn, (const uint8_t *)valid.data(), valid.size());

  EXPECT_EQ(afl_custom_queue_new_entry(mutator->data,
                                       (const uint8_t *)fn.c_str(), nullptr),
            0);
  EXPECT_EQ(mutator->data->tree_cur, nullptr);
  EXPECT_EQ(tree_file_text(tree_out_dir + "/new_init"), valid);

}

// Give a random tree whose bytes are not "text". A short length gives the
// smallest tree, so the code asks for a long one.
static tree_t *tree_unlike(const string &text) {

  tree_t *tree = nullptr;
  for (int i = 0; i < 100; ++i) {

    tree_free(tree);
    tree = gen_init__(1000);
    tree_to_buf(tree);
    if (string((const char *)tree->data_buf, tree->data_len) != text) break;

  }

  return tree;

}

// Give the bytes of a file
static string file_bytes(const string &fn) {

  FILE *f = fopen(fn.c_str(), "rb");
  if (!f) return "<no file>";
  string bytes;
  char   chunk[4096];
  size_t n;
  while ((n = fread(chunk, 1, sizeof(chunk), f)) > 0)
    bytes.append(chunk, n);
  fclose(f);
  return bytes;

}

// AFL++ names an initial entry "id:...,orig:<seed name>". Its tree file is
// "trees/<seed name>", for example from grammar_generator. The callback uses
// that file and writes no other tree file.
TEST_F(CustomMutatorTest, QueueNewEntryOfASeedUsesItsTreeFile) {

  random_set_seed(1234);
  tree_t      *seed_tree = tree_unlike(valid_test_case());
  const string tree_fn = tree_out_dir + "/seed_1";
  write_tree_to_file(seed_tree, tree_fn.c_str());
  const string tree_file = file_bytes(tree_fn);

  const string name = "id:000000,time:0,execs:0,orig:seed_1";
  const string fn = queue_dir + "/" + name;
  dump_tree_to_test_case(seed_tree, fn.c_str());
  tree_free(seed_tree);

  EXPECT_EQ(afl_custom_queue_new_entry(mutator->data,
                                       (const uint8_t *)fn.c_str(), nullptr),
            0);
  // A parse of this entry gives another tree file
  EXPECT_EQ(file_bytes(tree_fn), tree_file);
  expect_no_tree_file(tree_out_dir + "/" + name);

}

// A tree file with the full name of a new entry can be left from an old run in
// the same output folder. If its tree does not give the bytes of the entry, the
// callback parses the entry and replaces the file.
TEST_F(CustomMutatorTest, QueueNewEntryReplacesAWrongTreeFile) {

  random_set_seed(1234);
  const string valid = valid_test_case();
  tree_t      *old_tree = tree_unlike(valid);
  const string name = "id:000001,src:000000,time:1,execs:1,op:havoc,+cov";
  write_tree_to_file(old_tree, (tree_out_dir + "/" + name).c_str());
  tree_free(old_tree);

  const string fn = queue_dir + "/" + name;
  write_test_case(fn, (const uint8_t *)valid.data(), valid.size());
  const string orig = queue_dir + "/id:000000,time:0,execs:0,orig:seed_0";

  EXPECT_EQ(
      afl_custom_queue_new_entry(mutator->data, (const uint8_t *)fn.c_str(),
                                 (const uint8_t *)orig.c_str()),
      0);
  EXPECT_EQ(tree_file_text(tree_out_dir + "/" + name), valid);

}

// AFL++ 5.03c and later give no original file name for a find in an IJON
// round. The find comes from the custom stage of the current entry. The
// callback must keep the tree that the stage uses.
TEST_F(CustomMutatorTest, QueueNewEntryWithoutOriginalKeepsTheCurrentTree) {

  if (grammar_tree_count() == 1) GTEST_SKIP() << kOneTree;
  ASSERT_NO_FATAL_FAILURE(restart_without_output_hashes());
  random_set_seed(1234);
  auto         tree = gen_init__(20);
  const string fn = queue_dir + "/keep_cur";
  dump_tree_to_test_case(tree, fn.c_str());
  write_tree_to_file(tree, (tree_out_dir + "/keep_cur").c_str());
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
            1);
  string tree_fn_cur = mutator->data->tree_fn_cur;

  uint32_t count = grammar_mutator_fuzz_steps(mutator->data);
  ASSERT_GT(count, 1u);
  uint8_t *buf = nullptr;
  size_t   buf_size =
      afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0, 4096);
  ASSERT_NE(buf, nullptr);
  string mutated((const char *)buf, buf_size);
  // The rules stage holds a node of the current tree
  ASSERT_NE(mutator->data->cur_rules_mutation_node, FT_NONE);
  // afl_custom_describe names the stage of this output
  uint8_t described_stage = mutator->data->described_stage;
  ASSERT_NE(described_stage, UINT8_MAX);

  const string fn_new = queue_dir + "/keep_cur_new";
  write_test_case(fn_new, (const uint8_t *)mutated.data(), mutated.size());
  EXPECT_EQ(afl_custom_queue_new_entry(
                mutator->data, (const uint8_t *)fn_new.c_str(), nullptr),
            0);
  EXPECT_EQ(tree_file_text(tree_out_dir + "/keep_cur_new"), mutated);

  // Stop here on a failure. The next steps would read a freed tree.
  ASSERT_STREQ((const char *)mutator->data->filename_cur, fn.c_str());
  ASSERT_EQ(string(mutator->data->tree_fn_cur), tree_fn_cur);
  ASSERT_EQ(mutator->data->described_stage, described_stage);
  for (uint32_t i = 1; i < count; ++i) {

    afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0, 4096);
    EXPECT_NE(buf, nullptr);

  }

  tree_free(tree);

}

// Another AFL++ stage (for example havoc or cmplog) can find a new entry after
// the custom stage. Then the last mutated tree is not the tree of the entry.
TEST_F(CustomMutatorTest, QueueNewEntryFromAnotherStage) {

  if (grammar_tree_count() == 1) GTEST_SKIP() << kOneTree;
  random_set_seed(1234);

  uint8_t *buf = nullptr;
  size_t   buf_size;

  auto tree = gen_init__(20);
  dump_tree_to_test_case(tree, "afl_test_fuzz_out/queue/other_stage");
  write_tree_to_file(tree, "afl_test_fuzz_out/trees/other_stage");
  ASSERT_EQ(afl_custom_queue_get(
                mutator->data,
                (const uint8_t *)"afl_test_fuzz_out/queue/other_stage"),
            1);

  // The last custom fuzz output is not interesting
  ASSERT_GT(grammar_mutator_fuzz_steps(mutator->data), 0u);
  buf_size = afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0, 4096);
  ASSERT_NE(buf, nullptr);
  string mutated((const char *)buf, buf_size);

  // Another stage finds a different valid test case
  string valid = valid_test_case();
  ASSERT_NE(valid, mutated);
  const string fn_new = queue_dir + "/other_stage_new";
  write_test_case(fn_new, (const uint8_t *)valid.data(), valid.size());
  afl_custom_queue_new_entry(
      mutator->data, (const uint8_t *)fn_new.c_str(),
      (const uint8_t *)"afl_test_fuzz_out/queue/other_stage");

  EXPECT_EQ(tree_file_text(tree_out_dir + "/other_stage_new"), valid);

  tree_free(tree);

}

// An output above max_size gives no output. AFL++ then runs no cut prefix, and
// a new entry of another stage gets no tree of it.
TEST_F(CustomMutatorTest, BigOutputIsDropped) {

  random_set_seed(1234);

  auto tree = gen_init__(20);
  tree_to_buf(tree);
  ASSERT_GT(tree->data_len, 2u);
  dump_tree_to_test_case(tree, "afl_test_fuzz_out/queue/big_output");
  write_tree_to_file(tree, "afl_test_fuzz_out/trees/big_output");
  ASSERT_EQ(
      afl_custom_queue_get(
          mutator->data, (const uint8_t *)"afl_test_fuzz_out/queue/big_output"),
      1);

  uint32_t count = grammar_mutator_fuzz_steps(mutator->data);
  ASSERT_GT(count, 0u);
  size_t max_size = 1;
  size_t dropped = 0;
  for (uint32_t i = 0; i < count; ++i) {

    uint8_t  sentinel = 0;
    uint8_t *buf = &sentinel;
    size_t   buf_size =
        afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0, max_size);
    if (buf_size == 0) {

      EXPECT_EQ(buf, nullptr);
      EXPECT_EQ(mutator->data->out_base, nullptr);
      ++dropped;
      continue;

    }

    // An output that AFL++ gets is the whole output, never a cut one
    ASSERT_NE(mutator->data->out_base, nullptr);
    EXPECT_EQ(
        applied_bytes(mutator->data->out_base, &mutator->data->out_edit).size(),
        buf_size);
    EXPECT_LE(buf_size, max_size);

  }

  EXPECT_GT(dropped, 0u);
  tree_free(tree);

}

// No output repeats an earlier output or the entry
TEST_F(CustomMutatorTest, KnownOutputIsDropped) {

  random_set_seed(1234);

  auto tree = gen_init__(100);
  tree_to_buf(tree);
  string entry((const char *)tree->data_buf, tree->data_len);
  dump_tree_to_test_case(tree, "afl_test_fuzz_out/queue/known_output");
  write_tree_to_file(tree, "afl_test_fuzz_out/trees/known_output");
  ASSERT_EQ(afl_custom_queue_get(
                mutator->data,
                (const uint8_t *)"afl_test_fuzz_out/queue/known_output"),
            1);

  uint32_t         count = grammar_mutator_fuzz_steps(mutator->data);
  std::set<string> seen;
  size_t           dropped = 0;
  for (uint32_t i = 0; i < count; ++i) {

    uint8_t *buf = nullptr;
    size_t   buf_size =
        afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0, 1 << 20);
    if (!buf) {

      EXPECT_EQ(buf_size, 0u);
      EXPECT_EQ(mutator->data->out_base, nullptr);
      ++dropped;
      continue;

    }

    string out((const char *)buf, buf_size);
    EXPECT_NE(out, entry);
    EXPECT_TRUE(seen.insert(out).second);

  }

  EXPECT_GT(dropped, 0u);
  tree_free(tree);

}

// With OUTPUT_HASHES=0, each output goes to AFL++, also a repeated one
TEST_F(CustomMutatorTest, OutputHashesZeroKeepsDuplicates) {

  ASSERT_NO_FATAL_FAILURE(restart_without_output_hashes());
  random_set_seed(1234);

  auto tree = gen_init__(100);
  dump_tree_to_test_case(tree, "afl_test_fuzz_out/queue/no_hashes");
  write_tree_to_file(tree, "afl_test_fuzz_out/trees/no_hashes");
  ASSERT_EQ(
      afl_custom_queue_get(
          mutator->data, (const uint8_t *)"afl_test_fuzz_out/queue/no_hashes"),
      1);

  uint32_t         count = grammar_mutator_fuzz_steps(mutator->data);
  std::set<string> seen;
  size_t           repeated = 0;
  for (uint32_t i = 0; i < count; ++i) {

    uint8_t *buf = nullptr;
    size_t   buf_size =
        afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0, 1 << 20);
    ASSERT_NE(buf, nullptr);
    if (!seen.insert(string((const char *)buf, buf_size)).second) ++repeated;

  }

  EXPECT_GT(repeated, 0u);
  tree_free(tree);

}

// The hash of the entry is the hash of the bytes of `tree_cur` at the call of
// `grammar_mutator_fuzz_steps`. After a trim, these are the trimmed bytes.
TEST_F(CustomMutatorTest, EntryHashIsTheCurrentTree) {

  if (grammar_tree_count() == 1) GTEST_SKIP() << kOneTree;
  random_set_seed(1234);

  auto tree = gen_init__(1000);
  tree_to_buf(tree);
  string before((const char *)tree->data_buf, tree->data_len);
  dump_tree_to_test_case(tree, "afl_test_fuzz_out/queue/entry_hash");
  write_tree_to_file(tree, "afl_test_fuzz_out/trees/entry_hash");
  ASSERT_EQ(
      afl_custom_queue_get(
          mutator->data, (const uint8_t *)"afl_test_fuzz_out/queue/entry_hash"),
      1);

  // Swap in another tree, as a successful trim step does. Its bytes are not
  // built yet, so the mutator must build them.
  tree_t *other = random_mutation_tree(mutator->data->tree_cur);
  ASSERT_NE(other, nullptr);
  tree_t *copy = tree_clone(other);
  ASSERT_NE(copy, nullptr);
  tree_to_buf(copy);
  string after((const char *)copy->data_buf, copy->data_len);
  tree_free(copy);
  ASSERT_NE(after, before);
  tree_free(mutator->data->tree_cur);
  mutator->data->tree_cur = other;

  grammar_mutator_fuzz_steps(mutator->data);
  ASSERT_NE(mutator->data->output_hashes, nullptr);
  EXPECT_FALSE(output_hashes_add(
      mutator->data->output_hashes,
      output_hash((const uint8_t *)after.data(), after.size())));
  EXPECT_TRUE(output_hashes_add(
      mutator->data->output_hashes,
      output_hash((const uint8_t *)before.data(), before.size())));

  tree_free(tree);

}

// Write `tree` as the queue entry and the tree file `name`, and pick it.
// Return the path of the entry.
static string pick_tree(my_mutator_t *data, const string &queue_dir,
                        const string &tree_out_dir, tree_t *tree,
                        const string &name) {

  const string fn = queue_dir + "/" + name;
  EXPECT_TRUE(dump_tree_to_test_case(tree, fn.c_str()));
  EXPECT_TRUE(write_tree_to_file(tree, (tree_out_dir + "/" + name).c_str()));
  EXPECT_EQ(afl_custom_queue_get(data, (const uint8_t *)fn.c_str()), 1);
  return fn;

}

// Expect that the bytes and the byte offsets of `tree_cur` are the ones that
// tree_to_buf gives for its nodes now
static void expect_current_bytes(my_mutator_t *data) {

  tree_t *cur = data->tree_cur;
  ASSERT_NE(cur, nullptr);
  ASSERT_TRUE(data->cur_bytes_ok);
  tree_t *copy = tree_clone(cur);
  ASSERT_NE(copy, nullptr);
  ASSERT_TRUE(tree_to_buf(copy));
  EXPECT_EQ(string((const char *)cur->data_buf, cur->data_len),
            string((const char *)copy->data_buf, copy->data_len));
  for (uint32_t i = 0; i < cur->ft.n; ++i)
    EXPECT_EQ(cur->ft.nodes[i].byte_off, copy->ft.nodes[i].byte_off) << i;
  tree_free(copy);

}

// Each fuzz output and each trim output is the bytes of the tree that its edit
// builds. After a successful trim step, the trimmed tree is the current tree,
// and its bytes and byte offsets are valid for the next steps.
TEST_F(CustomMutatorTest, OutputsAreTheBytesOfTheirEditTrees) {

  if (!grammar_is_recursive()) GTEST_SKIP() << kNotRecursive;
  ASSERT_NO_FATAL_FAILURE(restart_without_output_hashes());
  // A tree with recursion edges and enough nodes for several trim successes
  random_set_seed(1234);
  tree_t *tree = nullptr;
  for (int i = 0; i < 100; ++i) {

    tree_free(tree);
    tree = gen_init__(1000);
    if (tree_get_recursion_edges(tree) &&
        tree_recursion_edges_left(tree) >= 2 &&
        tree_get_non_terminal_nodes(tree) &&
        tree_non_terminals_left(tree) >= 20)
      break;

  }

  ASSERT_GE(tree_recursion_edges_left(tree), 2u);
  ASSERT_GE(tree_non_terminals_left(tree), 20u);
  pick_tree(mutator->data, queue_dir, tree_out_dir, tree, "edit_outputs");
  tree_free(tree);

  my_mutator_t *data = mutator->data;
  size_t        outputs = 0, successes = 0;
  for (int round = 0; round < 2; ++round) {

    // Fuzz steps. After a trim, the first call sets up the pick again.
    for (int i = 0; i < 200; ++i) {

      uint8_t *buf = nullptr;
      size_t   len = afl_custom_fuzz(data, nullptr, 0, &buf, nullptr, 0, 4096);
      if (!buf) continue;
      ASSERT_EQ(data->out_base, data->tree_cur);
      EXPECT_FALSE(data->out_is_trim);
      EXPECT_EQ(string((const char *)buf, len),
                applied_bytes(data->out_base, &data->out_edit))
          << round << " " << i;
      ++outputs;

    }

    // Trim steps. Every third step is a success, if it keeps half of the
    // bytes or more. A step that removes more can leave too few nodes for
    // more steps, for example the trim of the only statement of a program.
    int32_t max = afl_custom_init_trim(data, nullptr, 0);
    ASSERT_GT(max, 0);
    int32_t cur = 0;
    for (int step = 0; cur < max; ++step) {

      uint8_t *buf = nullptr;
      size_t   len = afl_custom_trim(data, &buf);
      ASSERT_NE(buf, nullptr);
      EXPECT_EQ(string((const char *)buf, len),
                applied_bytes(data->tree_cur, &data->out_edit))
          << round << " " << step;
      bool success = step % 3 == 2 && 2 * len >= data->tree_cur->data_len;
      cur = afl_custom_post_trim(data, success);
      if (success) {

        ++successes;
        ASSERT_NO_FATAL_FAILURE(expect_current_bytes(data));
        EXPECT_EQ(data->out_base, nullptr);

      } else {

        EXPECT_EQ(data->out_base, data->tree_cur);
        EXPECT_TRUE(data->out_is_trim);

      }

    }

  }

  EXPECT_GT(outputs, 100u);
  EXPECT_GT(successes, 2u);

}

// Pick an entry with unknown rule ids, and fuzz until an output replaces a
// node below the root. A parse of its bytes gives known rule ids, so the tree
// of the edit is not the parse tree. Return the output bytes. The callers
// turn the output hashes off: with a grammar of few trees (for example two),
// the hashes drop each output after the first.
static string output_below_the_root(my_mutator_t *data, const string &queue_dir,
                                    const string &tree_out_dir,
                                    const string &name) {

  random_set_seed(1234);
  tree_t *tree = gen_init__(1000);
  EXPECT_NE(tree, nullptr);
  if (!tree) return "";
  set_unknown_rule_ids(tree);
  pick_tree(data, queue_dir, tree_out_dir, tree, name);
  tree_free(tree);

  for (int i = 0; i < 1000; ++i) {

    uint8_t *buf = nullptr;
    size_t   len = afl_custom_fuzz(data, nullptr, 0, &buf, nullptr, 0, 4096);
    if (buf && data->out_edit.count && data->out_edit.repl[0].node != 0)
      return string((const char *)buf, len);

  }

  ADD_FAILURE() << "no output below the root";
  return "";

}

// AFL++ keeps a fuzz output: the tree file of the new entry is the tree of the
// edit of the output, not a parse tree of its bytes
TEST_F(CustomMutatorTest, QueueNewEntryOfAFuzzOutputWritesItsEditTree) {

  if (grammar_tree_count() == 1) GTEST_SKIP() << kOneTree;
  ASSERT_NO_FATAL_FAILURE(restart_without_output_hashes());
  my_mutator_t *data = mutator->data;
  string out = output_below_the_root(data, queue_dir, tree_out_dir, "kept");
  ASSERT_FALSE(out.empty());
  tree_t *want = tree_edit_apply(data->out_base, &data->out_edit);
  ASSERT_NE(want, nullptr);
  tree_t *parsed = tree_from_buf((const uint8_t *)out.data(), out.size());
  ASSERT_NE(parsed, nullptr);
  EXPECT_FALSE(tree_equal(parsed, want));
  tree_free(parsed);

  const string fn_new = queue_dir + "/kept_new";
  write_test_case(fn_new, (const uint8_t *)out.data(), out.size());
  afl_custom_queue_new_entry(data, (const uint8_t *)fn_new.c_str(), nullptr);
  EXPECT_EQ(data->out_base, nullptr);
  tree_t *saved = read_tree_from_file((tree_out_dir + "/kept_new").c_str());
  ASSERT_NE(saved, nullptr);
  EXPECT_TRUE(tree_equal(saved, want));
  tree_free(saved);
  tree_free(want);
  // The tree file also gives the bytes of the output
  EXPECT_EQ(tree_file_text(tree_out_dir + "/kept_new"), out);

}

// AFL++ keeps the output of a failed trim step: the tree file of the new
// entry is the tree of the edit of the step
TEST_F(CustomMutatorTest, QueueNewEntryOfAFailedTrimStepWritesItsEditTree) {

  random_set_seed(1234);
  tree_t *tree = gen_init__(1000);
  ASSERT_NE(tree, nullptr);
  set_unknown_rule_ids(tree);
  pick_tree(mutator->data, queue_dir, tree_out_dir, tree, "trim_kept");
  tree_free(tree);

  my_mutator_t *data = mutator->data;
  ASSERT_GT(afl_custom_init_trim(data, nullptr, 0), 1);
  // Fail the first steps. The root trim gives the minimal tree, so take a
  // step below the root.
  string   out;
  uint8_t *buf = nullptr;
  for (int step = 0; step < 10 && out.empty(); ++step) {

    size_t len = afl_custom_trim(data, &buf);
    ASSERT_NE(buf, nullptr);
    afl_custom_post_trim(data, 0);
    if (!data->out_edit.count || data->out_edit.repl[0].node != 0)
      out.assign((const char *)buf, len);

  }

  ASSERT_FALSE(out.empty());
  ASSERT_EQ(data->out_base, data->tree_cur);
  EXPECT_TRUE(data->out_is_trim);
  tree_t *want = tree_edit_apply(data->out_base, &data->out_edit);
  ASSERT_NE(want, nullptr);
  tree_t *parsed = tree_from_buf((const uint8_t *)out.data(), out.size());
  ASSERT_NE(parsed, nullptr);
  EXPECT_FALSE(tree_equal(parsed, want));
  tree_free(parsed);

  const string fn_new = queue_dir + "/trim_kept_new";
  write_test_case(fn_new, (const uint8_t *)out.data(), out.size());
  afl_custom_queue_new_entry(data, (const uint8_t *)fn_new.c_str(), nullptr);
  EXPECT_EQ(data->out_base, nullptr);
  tree_t *saved =
      read_tree_from_file((tree_out_dir + "/trim_kept_new").c_str());
  ASSERT_NE(saved, nullptr);
  EXPECT_TRUE(tree_equal(saved, want));
  tree_free(saved);
  tree_free(want);

}

// The pick of the next entry does not lose the last output. A new entry with
// its bytes gets the tree of its edit, and the old current tree is freed after
// that.
TEST_F(CustomMutatorTest, QueueNewEntryAfterTheNextPickUsesTheLastOutput) {

  if (grammar_tree_count() == 1) GTEST_SKIP() << kOneTree;
  ASSERT_NO_FATAL_FAILURE(restart_without_output_hashes());
  my_mutator_t *data = mutator->data;
  string out = output_below_the_root(data, queue_dir, tree_out_dir, "last_a");
  ASSERT_FALSE(out.empty());
  tree_t *want = tree_edit_apply(data->out_base, &data->out_edit);
  ASSERT_NE(want, nullptr);

  tree_t *tree_b = gen_init__(1000);
  ASSERT_NE(tree_b, nullptr);
  pick_tree(data, queue_dir, tree_out_dir, tree_b, "last_b");
  tree_free(tree_b);
  ASSERT_NE(data->out_base, nullptr);
  EXPECT_NE(data->out_base, data->tree_cur);

  const string fn_new = queue_dir + "/last_new";
  write_test_case(fn_new, (const uint8_t *)out.data(), out.size());
  afl_custom_queue_new_entry(data, (const uint8_t *)fn_new.c_str(), nullptr);
  EXPECT_EQ(data->out_base, nullptr);
  tree_t *saved = read_tree_from_file((tree_out_dir + "/last_new").c_str());
  ASSERT_NE(saved, nullptr);
  EXPECT_TRUE(tree_equal(saved, want));
  tree_free(saved);
  tree_free(want);

  // The next entry still fuzzes
  uint8_t *buf = nullptr;
  for (int i = 0; i < 20 && !buf; ++i)
    afl_custom_fuzz(data, nullptr, 0, &buf, nullptr, 0, 4096);
  EXPECT_NE(buf, nullptr);

}

// The floor of the time limit of "data" after the warm-up, in ns. A parse
// speed of 1 ns per token makes the floor the limit of a 1-token parse.
static uint64_t budget_floor_ns(my_mutator_t *data) {

  for (int i = 0; i < PARSE_BUDGET_WARMUP; ++i)
    parse_budget_record(data->budget, 1000, 1000);
  return parse_budget_limit_ns(data->budget, 1);

}

TEST(CustomMutatorEnv, ParseTimeBudgetMs) {

  const char *names[] = {"PARSE_TIME_BUDGET_MS", "PARSE_TIME_BUDGET"};
  string      saved[2];
  bool        had[2];
  for (int i = 0; i < 2; ++i) {

    const char *value = getenv(names[i]);
    had[i] = value != nullptr;
    saved[i] = value ? value : "";

  }

  unsetenv("PARSE_TIME_BUDGET");

  // A NULL value means unset. A floor of 0 means no budget.
  struct Case {

    const char *value;
    uint64_t    floor_ns;

  };

  const Case cases[] = {{"0", 0},
                        {"200", 200000000},
                        {nullptr, 50000000},
                        {"", 50000000},
                        {"abc", 50000000},
                        {"12ms", 50000000},
                        // The largest value, and one more
                        {"18446744073709", 18446744073709000000ull},
                        {"18446744073710", 50000000}};
  for (const Case &c : cases) {

    const char *label = c.value ? c.value : "(unset)";
    if (c.value)
      setenv("PARSE_TIME_BUDGET_MS", c.value, 1);
    else
      unsetenv("PARSE_TIME_BUDGET_MS");
    my_mutator_t *data = afl_custom_init(nullptr, 0);
    ASSERT_NE(data, nullptr) << label;
    if (c.floor_ns == 0) {

      EXPECT_EQ(data->budget, nullptr) << label;

    } else {

      EXPECT_NE(data->budget, nullptr) << label;
      if (data->budget) EXPECT_EQ(budget_floor_ns(data), c.floor_ns) << label;

    }

    afl_custom_deinit(data);

  }

  // The old name has no effect
  unsetenv("PARSE_TIME_BUDGET_MS");
  setenv("PARSE_TIME_BUDGET", "0", 1);
  my_mutator_t *data = afl_custom_init(nullptr, 0);
  ASSERT_NE(data, nullptr);
  EXPECT_NE(data->budget, nullptr);
  afl_custom_deinit(data);

  for (int i = 0; i < 2; ++i) {

    if (had[i])
      setenv(names[i], saved[i].c_str(), 1);
    else
      unsetenv(names[i]);

  }

}

// The largest PARSE_TIME_BUDGET_MS must not stop every parse: the deadline
// saturates and does not wrap around.
TEST(CustomMutatorEnv, LargestParseTimeBudgetKeepsTheParse) {

  const char *old = getenv("PARSE_TIME_BUDGET_MS");
  string      saved = old ? old : "";
  setenv("PARSE_TIME_BUDGET_MS", "18446744073709", 1);  // UINT64_MAX / 1000000

  my_mutator_t *data = afl_custom_init(nullptr, 0);
  ASSERT_NE(data, nullptr);
  ASSERT_NE(data->budget, nullptr);
  for (int i = 0; i < PARSE_BUDGET_WARMUP; ++i)
    parse_budget_record(data->budget, 1000, 1000);

  ASSERT_TRUE(create_directory("largest_budget"));
  ASSERT_TRUE(create_directory("largest_budget/queue"));
  const string fn = "largest_budget/queue/entry";
  string       valid = valid_test_case();
  write_test_case(fn, (const uint8_t *)valid.data(), valid.size());
  EXPECT_EQ(afl_custom_queue_get(data, (const uint8_t *)fn.c_str()), 1);
  EXPECT_NE(data->tree_cur, nullptr);
  afl_custom_deinit(data);
  remove_directory("largest_budget");

  if (old)
    setenv("PARSE_TIME_BUDGET_MS", saved.c_str(), 1);
  else
    unsetenv("PARSE_TIME_BUDGET_MS");

}

// Return rules_mutation_once_from_env() for RULES_MUTATION_ONCE=value, and the
// text on stderr
static bool rules_once_from(const char *value, string *err) {

  setenv("RULES_MUTATION_ONCE", value, 1);
  testing::internal::CaptureStderr();
  bool once = rules_mutation_once_from_env();
  *err = testing::internal::GetCapturedStderr();
  unsetenv("RULES_MUTATION_ONCE");
  return once;

}

TEST(CustomMutatorEnv, RulesMutationOnce) {

  string err;
  unsetenv("RULES_MUTATION_ONCE");
  EXPECT_TRUE(rules_mutation_once_from_env());
  // The mutator starts with the defaults
  unsetenv("RULES_MUTATION_STEPS");
  my_mutator_t *data = afl_custom_init(nullptr, 0);
  ASSERT_NE(data, nullptr);
  EXPECT_EQ(default_rules_mutation_steps, 1000u);
  EXPECT_TRUE(data->rules_mutation_once);
  afl_custom_deinit(data);
  EXPECT_TRUE(rules_once_from("", &err));
  EXPECT_EQ(err, "");
  EXPECT_TRUE(rules_once_from("1", &err));
  EXPECT_EQ(err, "");
  EXPECT_FALSE(rules_once_from("0", &err));
  EXPECT_EQ(err, "");

  const string warning =
      "[grammar mutator] warning: RULES_MUTATION_ONCE must be 0 or 1. The "
      "mutator uses 1.\n";
  for (const char *value : {"2", "yes", " 1", "-1", "01"}) {

    EXPECT_TRUE(rules_once_from(value, &err)) << value;
    EXPECT_EQ(err, warning) << value;

  }

}

// Return fuzz_steps_max_from_env() for FUZZ_STEPS_MAX=value, and the text on
// stderr
static size_t fuzz_steps_max_from(const char *value, string *err) {

  setenv("FUZZ_STEPS_MAX", value, 1);
  testing::internal::CaptureStderr();
  size_t max = fuzz_steps_max_from_env();
  *err = testing::internal::GetCapturedStderr();
  unsetenv("FUZZ_STEPS_MAX");
  return max;

}

// Return regen_size_factor_from_env() for REGEN_SIZE_FACTOR=value, and the
// text on stderr
static size_t regen_factor_from(const char *value, string *err) {

  setenv("REGEN_SIZE_FACTOR", value, 1);
  testing::internal::CaptureStderr();
  size_t factor = regen_size_factor_from_env();
  *err = testing::internal::GetCapturedStderr();
  unsetenv("REGEN_SIZE_FACTOR");
  return factor;

}

TEST(CustomMutatorEnv, FuzzStepsMaxAndRegenSizeFactor) {

  string err;
  {

    SCOPED_TRACE("FUZZ_STEPS_MAX");
    unsetenv("FUZZ_STEPS_MAX");
    EXPECT_EQ(fuzz_steps_max_from_env(), 700u);
    EXPECT_EQ(fuzz_steps_max_from("", &err), 700u);
    EXPECT_EQ(err, "");
    EXPECT_EQ(fuzz_steps_max_from("0", &err), 0u);
    EXPECT_EQ(err, "");
    EXPECT_EQ(fuzz_steps_max_from("700", &err), 700u);
    EXPECT_EQ(err, "");
    EXPECT_EQ(fuzz_steps_max_from("4294967295", &err), 4294967295u);
    EXPECT_EQ(err, "");

    const string warning =
        "[grammar mutator] warning: FUZZ_STEPS_MAX must be a whole number from "
        "0 "
        "to 4294967295. The mutator uses 700.\n";
    EXPECT_EQ(fuzz_steps_max_from("007", &err), 7u);
    EXPECT_EQ(err, "");

    const char *too_long = "1000000000000000000000000";
    for (const char *value :
         {"4294967296", too_long, "-1", "+7", " 7", "7 ", "1e3", "abc"}) {

      EXPECT_EQ(fuzz_steps_max_from(value, &err), 700u) << value;
      EXPECT_EQ(err, warning) << value;

    }

  }

  {

    SCOPED_TRACE("REGEN_SIZE_FACTOR");
    unsetenv("REGEN_SIZE_FACTOR");
    EXPECT_EQ(regen_size_factor_from_env(), 0u);
    EXPECT_EQ(regen_factor_from("", &err), 0u);
    EXPECT_EQ(err, "");
    EXPECT_EQ(regen_factor_from("0", &err), 0u);
    EXPECT_EQ(err, "");
    EXPECT_EQ(regen_factor_from("3", &err), 3u);
    EXPECT_EQ(err, "");
    EXPECT_EQ(regen_factor_from("4294967295", &err), 4294967295u);
    EXPECT_EQ(err, "");

    const string warning =
        "[grammar mutator] warning: REGEN_SIZE_FACTOR must be a whole number "
        "from 0 to 4294967295. The mutator uses 0.\n";
    const char *too_long = "1000000000000000000000000";
    for (const char *value :
         {"4294967296", too_long, "-1", "+7", " 7", "7 ", "1.5", "abc"}) {

      EXPECT_EQ(regen_factor_from(value, &err), 0u) << value;
      EXPECT_EQ(err, warning) << value;

    }

  }

}

// Return pool_first_percent_from_env() for POOL_FIRST_PERCENT=value, and the
// text on stderr
static uint32_t pool_first_from(const char *value, string *err) {

  setenv("POOL_FIRST_PERCENT", value, 1);
  testing::internal::CaptureStderr();
  uint32_t percent = pool_first_percent_from_env();
  *err = testing::internal::GetCapturedStderr();
  unsetenv("POOL_FIRST_PERCENT");
  return percent;

}

TEST(CustomMutatorEnv, PoolFirstPercent) {

  string err;
  unsetenv("POOL_FIRST_PERCENT");
  EXPECT_EQ(pool_first_percent_from_env(), 0u);
  EXPECT_EQ(pool_first_from("", &err), 0u);
  EXPECT_EQ(err, "");
  EXPECT_EQ(pool_first_from("0", &err), 0u);
  EXPECT_EQ(err, "");
  EXPECT_EQ(pool_first_from("50", &err), 50u);
  EXPECT_EQ(err, "");
  EXPECT_EQ(pool_first_from("100", &err), 100u);
  EXPECT_EQ(err, "");
  EXPECT_EQ(pool_first_from("007", &err), 7u);
  EXPECT_EQ(err, "");

  const string warning =
      "[grammar mutator] warning: POOL_FIRST_PERCENT must be a whole number "
      "from 0 to 100. The mutator uses 0.\n";
  const char *too_long = "1000000000000000000000000";
  for (const char *value : {"101", "4294967296", too_long, "-1", "+7", " 7",
                            "7 ", "1.5", "50%", "abc"}) {

    EXPECT_EQ(pool_first_from(value, &err), 0u) << value;
    EXPECT_EQ(err, warning) << value;

  }

}

TEST(CustomMutatorEnv, AlternativeWeights) {

  if (grammar_tree_count() == 1) GTEST_SKIP() << kOneTree;
  uint32_t type = 1;
  while (node_num_rules[type] < 2) {

    ++type;
    ASSERT_LT(type, sizeof(node_num_rules) / sizeof(node_num_rules[0]));

  }

  const char *path = "alt_weights_env.json";
  ASSERT_TRUE(write_text_file(path, one_weight_file(type, 1, "0.5")));
  setenv("ALTERNATIVE_WEIGHTS", path, 1);
  my_mutator_t *data = afl_custom_init(nullptr, 0);
  ASSERT_NE(data, nullptr);
  EXPECT_EQ(alt_weights_get(type, 1), 0.5);
  afl_custom_deinit(data);
  EXPECT_FALSE(alt_weights_active());

  // A bad file gives a warning and no weights. The mutator still starts.
  ASSERT_TRUE(write_text_file(path, "{"));
  testing::internal::CaptureStderr();
  data = afl_custom_init(nullptr, 0);
  string err = testing::internal::GetCapturedStderr();
  ASSERT_NE(data, nullptr);
  EXPECT_FALSE(alt_weights_active());
  EXPECT_NE(err.find("ALTERNATIVE_WEIGHTS"), string::npos) << err;
  afl_custom_deinit(data);

  unsetenv("ALTERNATIVE_WEIGHTS");
  remove(path);

}

// The reason of a skip for a test that needs an entry with 7 rules pairs
static const char *const kNoSevenPairs =
    "no tree of the grammar has 7 rules pairs";

// Set the step counts for a test of the rules stage, and set them back after it
class RulesStageTest : public CustomMutatorTest {

 protected:
  size_t saved[4];

  void SetUp() override {

    CustomMutatorTest::SetUp();
    saved[0] = default_rules_mutation_steps;
    saved[1] = default_random_mutation_steps;
    saved[2] = default_random_recursive_mutation_steps;
    saved[3] = default_splicing_mutation_steps;
    default_rules_mutation_steps = 3;
    default_random_mutation_steps = 1;
    default_random_recursive_mutation_steps = 1;
    default_splicing_mutation_steps = 1;
    mutator->data->rules_mutation_once = true;

  }

  void TearDown() override {

    default_rules_mutation_steps = saved[0];
    default_random_mutation_steps = saved[1];
    default_random_recursive_mutation_steps = saved[2];
    default_splicing_mutation_steps = saved[3];
    CustomMutatorTest::TearDown();

  }

  // Write a generated entry "name" with at least 7 rules pairs, and its tree
  // file. With `recursive`, the tree also has a recursion edge. Return its
  // file name and its number of rules pairs.
  string write_entry(const string &name, size_t *pairs,
                     bool recursive = false) {

    auto fits = [recursive](tree_t *t) {

      return rules_mutation_count(t) >= 7 &&
             (!recursive ||
              (tree_get_recursion_edges(t) && tree_recursion_edges_left(t)));

    };

    tree_t *tree = gen_init__(1000);
    for (int i = 0; i < 100 && !fits(tree); ++i) {

      tree_free(tree);
      tree = gen_init__(1000);

    }

    *pairs = rules_mutation_count(tree);
    string fn = queue_dir + "/" + name;
    dump_tree_to_test_case(tree, fn.c_str());
    write_tree_to_file(tree, (tree_out_dir + "/" + name).c_str());
    tree_free(tree);
    return fn;

  }

  // All pairs of the entry in one pick, with no limit, no saved progress, and
  // only rules steps
  std::vector<std::pair<long, uint32_t>> all_pairs(const string &fn) {

    bool   once = mutator->data->rules_mutation_once;
    size_t steps[4] = {default_rules_mutation_steps,
                       default_random_mutation_steps,
                       default_random_recursive_mutation_steps,
                       default_splicing_mutation_steps};
    mutator->data->rules_mutation_once = false;
    default_rules_mutation_steps = SIZE_MAX;
    default_random_mutation_steps = 0;
    default_random_recursive_mutation_steps = 0;
    default_splicing_mutation_steps = 0;
    auto pairs = rules_pick(fn.c_str());
    mutator->data->rules_mutation_once = once;
    default_rules_mutation_steps = steps[0];
    default_random_mutation_steps = steps[1];
    default_random_recursive_mutation_steps = steps[2];
    default_splicing_mutation_steps = steps[3];
    return pairs;

  }

};

using pairs_t = std::vector<std::pair<long, uint32_t>>;

static pairs_t slice(const pairs_t &pairs, size_t from, size_t to) {

  to = to < pairs.size() ? to : pairs.size();
  return pairs_t(pairs.begin() + from, pairs.begin() + to);

}

TEST_F(RulesStageTest, RulesStageSpreadsOverPicks) {

  if (grammar_max_rules_pairs() < 7) GTEST_SKIP() << kNoSevenPairs;
  random_set_seed(1234);
  size_t pairs = 0;
  string a = write_entry("spread", &pairs);
  ASSERT_GE(pairs, 7u);
  pairs_t all = all_pairs(a);
  ASSERT_EQ(all.size(), pairs);

  pairs_t joined;
  for (size_t pick = 0; pick <= pairs; ++pick) {

    pairs_t got = rules_pick(a.c_str());
    if (got.empty()) break;
    EXPECT_EQ(got, slice(all, joined.size(), joined.size() + 3));
    joined.insert(joined.end(), got.begin(), got.end());

  }

  EXPECT_EQ(joined, all);
  EXPECT_TRUE(rules_pick(a.c_str()).empty());

}

TEST_F(RulesStageTest, RulesOnceOffStartsAgain) {

  if (grammar_max_rules_pairs() < 7) GTEST_SKIP() << kNoSevenPairs;
  random_set_seed(1234);
  size_t pairs = 0;
  string a = write_entry("again", &pairs);
  ASSERT_GE(pairs, 7u);
  pairs_t all = all_pairs(a);
  mutator->data->rules_mutation_once = false;
  EXPECT_EQ(rules_pick(a.c_str()), slice(all, 0, 3));
  EXPECT_EQ(rules_pick(a.c_str()), slice(all, 0, 3));

}

TEST_F(RulesStageTest, RulesOnceKeepsEachEntry) {

  if (grammar_max_rules_pairs() < 7) GTEST_SKIP() << kNoSevenPairs;
  random_set_seed(1234);
  size_t pairs_a = 0, pairs_b = 0;
  string a = write_entry("entry_a", &pairs_a);
  string b = write_entry("entry_b", &pairs_b);
  ASSERT_GE(pairs_a, 7u);
  ASSERT_GE(pairs_b, 7u);
  pairs_t all_a = all_pairs(a);
  pairs_t all_b = all_pairs(b);

  EXPECT_EQ(rules_pick(a.c_str()), slice(all_a, 0, 3));
  EXPECT_EQ(rules_pick(b.c_str()), slice(all_b, 0, 3));
  EXPECT_EQ(rules_pick(a.c_str()), slice(all_a, 3, 6));
  EXPECT_EQ(rules_pick(b.c_str()), slice(all_b, 3, 6));

}

TEST_F(RulesStageTest, RulesOnceStartsAgainAfterTrim) {

  if (grammar_max_rules_pairs() < 7) GTEST_SKIP() << kNoSevenPairs;
  random_set_seed(1234);
  size_t pairs = 0;
  string a = write_entry("trimmed", &pairs);
  ASSERT_GE(pairs, 7u);
  ASSERT_EQ(rules_pick(a.c_str()).size(), 3u);

  // The next pick trims the entry with success at each step
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)a.c_str()), 1);
  tree_to_buf(mutator->data->tree_cur);
  int32_t stage_cur = 0;
  int32_t stage_max =
      afl_custom_init_trim(mutator->data, mutator->data->tree_cur->data_buf,
                           mutator->data->tree_cur->data_len);
  ASSERT_GT(stage_max, 0);
  uint8_t *buf = nullptr;
  while (stage_cur < stage_max) {

    afl_custom_trim(mutator->data, &buf);
    stage_cur = afl_custom_post_trim(mutator->data, 1);

  }

  // The rules stage of the trimmed tree starts at its first pair
  grammar_mutator_fuzz_steps(mutator->data);
  ASSERT_GT(mutator->data->total_rules_mutation_steps, 0u);
  std::pair<long, uint32_t> first = {

      node_index(mutator->data->cur_rules_mutation_node),
      mutator->data->cur_rules_mutation_rule_id};
  pairs_t all = all_pairs(a);  // the tree file holds the trimmed tree
  ASSERT_FALSE(all.empty());
  EXPECT_EQ(first, all[0]);

}

TEST_F(RulesStageTest, RulesDoneAboveThePairsGivesNoRules) {

  if (grammar_max_rules_pairs() < 7) GTEST_SKIP() << kNoSevenPairs;
  random_set_seed(1234);
  size_t pairs = 0;
  string a = write_entry("above", &pairs);
  ASSERT_EQ(rules_pick(a.c_str()).size(), 3u);
  size_t *done = map_get(&mutator->data->rules_done, a.c_str());
  ASSERT_NE(done, nullptr);
  *done = pairs + 5;
  EXPECT_TRUE(rules_pick(a.c_str()).empty());

}

// A rule of weight 0 gets no rules pair. The other pairs keep their order, and
// the pair count of the stage is their number.
TEST_F(RulesStageTest, RulesStageSkipsTheRulesOfWeightZero) {

  if (grammar_tree_count() == 1) GTEST_SKIP() << kOneTree;
  random_set_seed(1234);
  size_t  pairs = 0;
  string  a = write_entry("weight_zero", &pairs);
  pairs_t all = all_pairs(a);
  ASSERT_EQ(all.size(), pairs);
  ASSERT_FALSE(all.empty());

  // The rule of the first pair gets the weight 0 in its node type
  std::vector<uint32_t> types;
  for (const auto &pair : all)
    types.push_back(mutator->data->tree_cur->ft.nodes[pair.first].type);
  const char *path = "afl_test_fuzz_out/weights.json";
  ASSERT_TRUE(
      write_text_file(path, one_weight_file(types[0], all[0].second, "0")));
  ASSERT_TRUE(alt_weights_load(path, nullptr));

  pairs_t expected;
  for (size_t i = 0; i < all.size(); ++i)
    if (alt_weights_get(types[i], all[i].second) > 0)
      expected.push_back(all[i]);
  ASSERT_LT(expected.size(), all.size());
  EXPECT_EQ(all_pairs(a), expected);
  EXPECT_EQ(rules_mutation_count(mutator->data->tree_cur), expected.size());
  alt_weights_clear();

}

// A pick goes on after the last pair of the earlier picks. A rule of weight 0
// that the walk passes over is not a done pair.
TEST_F(RulesStageTest, RulesStageWithWeightsSpreadsOverPicks) {

  if (grammar_max_rules_pairs() < 7) GTEST_SKIP() << kNoSevenPairs;
  random_set_seed(1234);
  size_t  pairs = 0;
  string  a = write_entry("weight_zero_picks", &pairs);
  pairs_t unweighted = all_pairs(a);
  ASSERT_EQ(unweighted.size(), pairs);

  // The rule of the first pair gets the weight 0 in its node type, so each
  // later pick passes over this rule before it goes on
  uint32_t type = mutator->data->tree_cur->ft.nodes[unweighted[0].first].type;
  const char *path = "afl_test_fuzz_out/weights.json";
  ASSERT_TRUE(
      write_text_file(path, one_weight_file(type, unweighted[0].second, "0")));
  ASSERT_TRUE(alt_weights_load(path, nullptr));
  pairs_t all = all_pairs(a);
  ASSERT_LT(all.size(), unweighted.size());
  ASSERT_GE(all.size(), 4u);

  pairs_t joined;
  for (size_t pick = 0; pick <= all.size(); ++pick) {

    pairs_t got = rules_pick(a.c_str());
    if (got.empty()) break;
    EXPECT_EQ(got, slice(all, joined.size(), joined.size() + 3));
    joined.insert(joined.end(), got.begin(), got.end());

  }

  EXPECT_EQ(joined, all);
  alt_weights_clear();

}

// AFL++ uses its own step count (the energy of the entry) only if the library
// has no afl_custom_fuzz_count
TEST(CustomMutatorExports, NoFuzzCount) {

  EXPECT_NE(dlsym(RTLD_DEFAULT, "afl_custom_fuzz"), nullptr);
#ifdef FIXED_FUZZ_COUNT
  // This build gives AFL++ the old step count
  EXPECT_NE(dlsym(RTLD_DEFAULT, "afl_custom_fuzz_count"), nullptr);
#else
  EXPECT_EQ(dlsym(RTLD_DEFAULT, "afl_custom_fuzz_count"), nullptr);
#endif

}

#ifdef FIXED_FUZZ_COUNT
TEST_F(CustomMutatorTest, FixedFuzzCountIsTheOldCount) {

  const string fn = queue_random_tree(queue_dir, tree_out_dir, "fixed_count");
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
            1);
  uint32_t count = afl_custom_fuzz_count(mutator->data, nullptr, 0);
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
            1);
  EXPECT_EQ(count, grammar_mutator_fuzz_steps(mutator->data));

}

#endif

// AFL++ gives no step count, so the first fuzz call of a pick sets it up
TEST_F(CustomMutatorTest, FuzzWithoutSetupCallSetsUpThePick) {

  if (grammar_tree_count() == 1) GTEST_SKIP() << kOneTree;
  random_set_seed(1234);
  const string fn = queue_random_tree(queue_dir, tree_out_dir, "no_setup");
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
            1);
  EXPECT_FALSE(mutator->data->pick_ready);
  size_t outputs = 0;
  for (int i = 0; i < 50; ++i) {

    uint8_t *buf = nullptr;
    afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0, 1 << 20);
    if (buf) ++outputs;
    EXPECT_TRUE(mutator->data->pick_ready);

  }

  EXPECT_GT(outputs, 0u);

}

// Run "n" fuzz calls of the current pick. Return the stage of each call.
static std::vector<int> fuzz_stages(my_mutator_t *data, size_t n) {

  std::vector<int> stages;
  for (size_t i = 0; i < n; ++i) {

    uint8_t *buf = nullptr;
    data->described_stage = UINT8_MAX;
    afl_custom_fuzz(data, nullptr, 0, &buf, nullptr, 0, 1 << 20);
    stages.push_back(
        data->described_stage == UINT8_MAX ? -1 : (int)data->described_stage);

  }

  return stages;

}

TEST_F(RulesStageTest, RulesStepsAreEverySecondStep) {

  random_set_seed(1234);
  size_t pairs = 0;
  string a = write_entry("every_second", &pairs);
  default_rules_mutation_steps = SIZE_MAX;
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)a.c_str()), 1);
  std::vector<int> stages = fuzz_stages(mutator->data, 2 * pairs + 20);
  for (size_t k = 0; k < stages.size(); ++k) {

    if (k < 2 * pairs && k % 2 == 0)
      EXPECT_EQ(stages[k], 0) << k;
    else
      EXPECT_GT(stages[k], 0) << k;

  }

}

TEST_F(RulesStageTest, StageWeights) {

  random_set_seed(1234);
  size_t pairs = 0;
  string a = write_entry("weights", &pairs);
  default_rules_mutation_steps = 0;
  default_random_mutation_steps = 0;
  default_random_recursive_mutation_steps = 0;
  default_splicing_mutation_steps = 5;
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)a.c_str()), 1);
  for (int stage : fuzz_stages(mutator->data, 50))
    EXPECT_EQ(stage, 3);

  default_random_mutation_steps = 5;
  default_splicing_mutation_steps = 0;
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)a.c_str()), 1);
  for (int stage : fuzz_stages(mutator->data, 50))
    EXPECT_EQ(stage, 1);

}

TEST_F(RulesStageTest, HugeWeightsDoNotOverflow) {

  if (!grammar_is_recursive()) GTEST_SKIP() << kNotRecursive;
  random_set_seed(1234);
  size_t pairs = 0;
  string a = write_entry("huge", &pairs, true);
  default_rules_mutation_steps = 0;
  default_random_mutation_steps = SIZE_MAX;
  default_random_recursive_mutation_steps = SIZE_MAX;
  default_splicing_mutation_steps = SIZE_MAX;
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)a.c_str()), 1);
  std::vector<int> stages = fuzz_stages(mutator->data, 300);
  ASSERT_GT(tree_recursion_edges_left(mutator->data->tree_cur), 0u);
  std::set<int> seen(stages.begin(), stages.end());
  EXPECT_TRUE(seen.count(1));
  EXPECT_TRUE(seen.count(2));
  EXPECT_TRUE(seen.count(3));
  EXPECT_FALSE(seen.count(0));

}

TEST_F(RulesStageTest, NoStageGivesNoOutput) {

  random_set_seed(1234);
  size_t pairs = 0;
  string a = write_entry("no_stage", &pairs);
  default_rules_mutation_steps = 0;
  default_random_mutation_steps = 0;
  default_random_recursive_mutation_steps = 0;
  default_splicing_mutation_steps = 0;
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)a.c_str()), 1);
  for (int i = 0; i < 10; ++i) {

    uint8_t *buf = nullptr;
    EXPECT_EQ(
        afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0, 1 << 20),
        0u);
    EXPECT_EQ(buf, nullptr);
    EXPECT_EQ(mutator->data->out_base, nullptr);

  }

}

// After FUZZ_STEPS_MAX steps of a pick, a fuzz call gives no output and no
// stage label. The next pick has the steps again, and goes on after the last
// rules pair that ran.
TEST_F(RulesStageTest, FuzzStepsMaxStopsThePick) {

  if (grammar_max_rules_pairs() < 7) GTEST_SKIP() << kNoSevenPairs;
  random_set_seed(1234);
  size_t pairs = 0;
  string a = write_entry("steps_max", &pairs);
  ASSERT_GE(pairs, 7u);
  default_rules_mutation_steps = 1000;
  pairs_t all = all_pairs(a);
  ASSERT_EQ(all.size(), pairs);
  mutator->data->fuzz_steps_max = 5;
  for (size_t pick = 0; pick < 2; ++pick) {

    ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)a.c_str()),
              1);
    grammar_mutator_fuzz_steps(mutator->data);
    pairs_t got;
    for (size_t i = 0; i < 20; ++i) {

      // The next rules pair, if this call is a rules step
      std::pair<long, uint32_t> next = {

          node_index(mutator->data->cur_rules_mutation_node),
          mutator->data->cur_rules_mutation_rule_id};
      uint8_t *buf = nullptr;
      mutator->data->described_stage = UINT8_MAX;
      size_t len =
          afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0, 1 << 20);
      if (mutator->data->described_stage == 0) got.push_back(next);
      EXPECT_EQ(mutator->data->pick_step, i < 5 ? i + 1 : 5) << i;
      if (i >= 5) {

        EXPECT_EQ(len, 0u) << i;
        EXPECT_EQ(buf, nullptr) << i;
        EXPECT_EQ(mutator->data->out_base, nullptr) << i;
        EXPECT_EQ(mutator->data->described_stage, UINT8_MAX) << i;

      }

    }

    // Steps 0, 2, and 4 of the pick are rules steps
    EXPECT_EQ(got, slice(all, pick * 3, pick * 3 + 3)) << pick;
    ASSERT_NE(mutator->data->rules_done_cur, nullptr);
    EXPECT_EQ(*mutator->data->rules_done_cur, pick * 3 + 3) << pick;

  }

}

// With FUZZ_STEPS_MAX, the old step count (of the FIXED_FUZZ_COUNT build) is at
// most FUZZ_STEPS_MAX
TEST_F(RulesStageTest, FuzzStepsMaxLimitsTheOldCount) {

  // With one tree, a pick has no rules step and no recursive step, so it has
  // only the 2 steps of the random and splicing mutations
  if (grammar_tree_count() == 1) GTEST_SKIP() << kOneTree;
  random_set_seed(1234);
  size_t pairs = 0;
  string a = write_entry("steps_max_count", &pairs);
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)a.c_str()), 1);
  uint32_t count = grammar_mutator_fuzz_steps(mutator->data);
  ASSERT_GT(count, 2u);
  mutator->data->fuzz_steps_max = 2;
  EXPECT_EQ(grammar_mutator_fuzz_steps(mutator->data), 2u);
  mutator->data->fuzz_steps_max = (size_t)count + 1;
  EXPECT_EQ(grammar_mutator_fuzz_steps(mutator->data), count);

}

// The old step count stops at UINT32_MAX
TEST_F(RulesStageTest, FuzzStepsStopAtTheLargestCount) {

  random_set_seed(1234);
  size_t pairs = 0;
  string a = write_entry("largest", &pairs);
  default_random_mutation_steps = SIZE_MAX;
  default_random_recursive_mutation_steps = SIZE_MAX;
  default_splicing_mutation_steps = SIZE_MAX;
  mutator->data->fuzz_steps_max = 0;
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)a.c_str()), 1);
  EXPECT_EQ(grammar_mutator_fuzz_steps(mutator->data), UINT32_MAX);

}

// AFL++ trims an entry after afl_custom_queue_get and before the first fuzz
// call. The setup then uses the trimmed tree.
TEST_F(RulesStageTest, TrimBeforeTheFirstFuzzCall) {

  random_set_seed(1234);
  size_t pairs = 0;
  string a = write_entry("trim_first", &pairs);
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)a.c_str()), 1);
  tree_to_buf(mutator->data->tree_cur);
  int32_t stage_cur = 0;
  int32_t stage_max =
      afl_custom_init_trim(mutator->data, mutator->data->tree_cur->data_buf,
                           mutator->data->tree_cur->data_len);
  ASSERT_GT(stage_max, 0);
  uint8_t *buf = nullptr;
  while (stage_cur < stage_max) {

    afl_custom_trim(mutator->data, &buf);
    stage_cur = afl_custom_post_trim(mutator->data, 1);

  }

  afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0, 1 << 20);
  EXPECT_EQ(mutator->data->rules_pairs_cur,
            rules_mutation_count(mutator->data->tree_cur));

}

// Picks of two entries with no setup call. Each pick sets up its own tree, so
// no step uses a node of the tree of another pick (Valgrind checks this).
TEST_F(RulesStageTest, PicksOfTwoEntriesWithoutSetupCalls) {

  if (grammar_max_rules_pairs() < 7) GTEST_SKIP() << kNoSevenPairs;
  random_set_seed(1234);
  size_t pairs_a = 0, pairs_b = 0;
  string a = write_entry("two_a", &pairs_a);
  string b = write_entry("two_b", &pairs_b);
  for (const string &fn : {a, b, a, b}) {

    ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
              1);
    size_t outputs = 0;
    for (int i = 0; i < 6; ++i) {

      uint8_t *buf = nullptr;
      afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0, 1 << 20);
      if (buf) ++outputs;

    }

    EXPECT_GT(outputs, 0u) << fn;

  }

  // Each pick of 6 calls has 3 rules steps
  EXPECT_EQ(*map_get(&mutator->data->rules_done, a.c_str()), 6u);
  EXPECT_EQ(*map_get(&mutator->data->rules_done, b.c_str()), 6u);

}

// A successful trim changes the tree, so the next fuzz call sets up the pick
// again
TEST_F(RulesStageTest, TrimSetsUpThePickAgain) {

  random_set_seed(1234);
  size_t pairs = 0;
  string a = write_entry("trim_again", &pairs);
  ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)a.c_str()), 1);
  grammar_mutator_fuzz_steps(mutator->data);
  ASSERT_TRUE(mutator->data->pick_ready);
  tree_to_buf(mutator->data->tree_cur);
  ASSERT_GT(
      afl_custom_init_trim(mutator->data, mutator->data->tree_cur->data_buf,
                           mutator->data->tree_cur->data_len),
      0);
  // The trim builds the node list again, so a later fuzz call sets up again
  EXPECT_FALSE(mutator->data->pick_ready);
  // A setup now would take nodes from the list of the trim. A small tree
  // (for example of a grammar with one nonterminal below the root) then has
  // no node left for the trim step. So set the flag as a setup does.
  mutator->data->pick_ready = true;
  uint8_t *buf = nullptr;
  afl_custom_trim(mutator->data, &buf);
  ASSERT_NE(buf, nullptr);
  afl_custom_post_trim(mutator->data, 1);
  EXPECT_FALSE(mutator->data->pick_ready);

}

// The mutator with STAGE_WEIGHTS: the weights of RulesStageTest (1 for each
// mutation) and no rules steps
class StageWeightsMutatorTest : public RulesStageTest {

 protected:
  void SetUp() override {

    RulesStageTest::SetUp();
    default_rules_mutation_steps = 0;

  }

  // Start the mutator again with STAGE_WEIGHTS=mode, and with OUTPUT_HASHES=0
  // if "all_run"
  void restart(const char *mode, bool all_run) {

    afl_custom_deinit(mutator->data);
    setenv("STAGE_WEIGHTS", mode, 1);
    if (all_run) setenv("OUTPUT_HASHES", "0", 1);
    mutator->data = afl_custom_init(afl, 0);
    unsetenv("STAGE_WEIGHTS");
    unsetenv("OUTPUT_HASHES");
    ASSERT_NE(mutator->data, nullptr);

  }

  // Pick a new generated entry "name" with recursion edges
  void pick(const string &name) {

    size_t pairs = 0;
    string fn = write_entry(name, &pairs, true);
    ASSERT_EQ(afl_custom_queue_get(mutator->data, (const uint8_t *)fn.c_str()),
              1);
    // The setup of the pick makes the list of the recursion edges
    ASSERT_GT(grammar_mutator_fuzz_steps(mutator->data), 0u);
    ASSERT_GT(tree_recursion_edges_left(mutator->data->tree_cur), 0u);

  }

  // One fuzz call. Return its output, and put its stage into "stage".
  string fuzz(int *stage) {

    uint8_t *buf = nullptr;
    mutator->data->described_stage = UINT8_MAX;
    size_t n =
        afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0, 1 << 20);
    *stage = mutator->data->described_stage == UINT8_MAX
                 ? -1
                 : (int)mutator->data->described_stage;
    return buf ? string((const char *)buf, n) : string();

  }

  // Find a fuzz output of a mutation (stage 1 to 3) and write it as the new
  // queue file "name". Return the stage, or -1.
  int new_entry_of_output(const string &name) {

    for (int i = 0; i < 50; ++i) {

      int    stage = -1;
      string out = fuzz(&stage);
      if (stage < 1 || out.empty()) continue;
      const string fn = queue_dir + "/" + name;
      write_test_case(fn, (const uint8_t *)out.data(), out.size());
      afl_custom_queue_new_entry(mutator->data, (const uint8_t *)fn.c_str(),
                                 nullptr);
      return stage;

    }

    return -1;

  }

  const stage_weights_t &weights() {

    return mutator->data->stage_weights;

  }

};

// The adaptive mode counts each output for its stage, also a dropped output
// (each output uses a step). The runs come from afl_custom_post_run.
TEST_F(StageWeightsMutatorTest, AdaptiveModeCountsTheOutputsOfEachStage) {

  if (!grammar_is_recursive()) GTEST_SKIP() << kNotRecursive;
  ASSERT_NO_FATAL_FAILURE(restart("adaptive", false));
  random_set_seed(1234);
  ASSERT_NO_FATAL_FAILURE(pick("sw_outputs"));
  uint64_t outputs[STAGE_WEIGHTS_COUNT] = {};
  size_t   total = 0, dropped = 0;
  for (int i = 0; i < 300; ++i) {

    int    stage = -1;
    string out = fuzz(&stage);
    if (stage < 0) continue;
    ASSERT_GE(stage, 1);
    ++total;
    ++outputs[stage - 1];
    if (out.empty()) ++dropped;

  }

  ASSERT_LT(total, (size_t)STAGE_WEIGHTS_PERIOD);
  EXPECT_EQ(weights().period_outputs, total);
  // Dropped outputs, so a count of only the outputs that AFL++ runs fails
  EXPECT_GT(dropped, 0u);
  for (int s = 0; s < STAGE_WEIGHTS_COUNT; ++s) {

    EXPECT_GT(outputs[s], 0u) << s;
    EXPECT_EQ(weights().outputs[s], outputs[s] * STAGE_WEIGHTS_ONE) << s;
    EXPECT_EQ(weights().runs[s], 0u) << s;

  }

  // A fuzz call after FUZZ_STEPS_MAX steps of a pick gives no output, so it
  // does not count for the period
  const uint64_t before = weights().period_outputs;
  mutator->data->fuzz_steps_max = 5;
  ASSERT_NO_FATAL_FAILURE(pick("sw_steps_max"));
  size_t counted = 0;
  for (int i = 0; i < 20; ++i) {

    int stage = -1;
    fuzz(&stage);
    if (stage >= 0) ++counted;

  }

  EXPECT_EQ(counted, 5u);
  EXPECT_EQ(weights().period_outputs, before + 5u);

}

// A new queue entry with the bytes of the last fuzz output is a find of its
// stage. A new entry with other bytes is not.
TEST_F(StageWeightsMutatorTest, AdaptiveModeCountsAFindOfAFuzzOutput) {

  if (!grammar_is_recursive()) GTEST_SKIP() << kNotRecursive;
  ASSERT_NO_FATAL_FAILURE(restart("adaptive", true));
  random_set_seed(1234);
  ASSERT_NO_FATAL_FAILURE(pick("sw_find"));
  int stage = new_entry_of_output("sw_find_new");
  ASSERT_GE(stage, 1);
  for (int s = 0; s < STAGE_WEIGHTS_COUNT; ++s)
    EXPECT_EQ(weights().finds[s], s == stage - 1 ? STAGE_WEIGHTS_ONE : 0u) << s;

  // A find of another AFL++ stage, after an output of the mutator
  int    other = -1;
  string out = fuzz(&other);
  ASSERT_FALSE(out.empty());
  const string fn = queue_dir + "/sw_find_other";
  write_test_case(fn, (const uint8_t *)"x = 1", 5);
  afl_custom_queue_new_entry(mutator->data, (const uint8_t *)fn.c_str(),
                             nullptr);
  uint64_t sum = 0;
  for (int s = 0; s < STAGE_WEIGHTS_COUNT; ++s)
    sum += weights().finds[s];
  EXPECT_EQ(sum, STAGE_WEIGHTS_ONE);

}

// A new queue entry from a failed trim step is not a find of the fuzz stage
TEST_F(StageWeightsMutatorTest, AdaptiveModeCountsNoFindOfATrimOutput) {

  if (!grammar_is_recursive()) GTEST_SKIP() << kNotRecursive;
  ASSERT_NO_FATAL_FAILURE(restart("adaptive", true));
  random_set_seed(1234);
  ASSERT_NO_FATAL_FAILURE(pick("sw_trim"));
  int stage = -1;
  ASSERT_FALSE(fuzz(&stage).empty());
  ASSERT_GE(stage, 1);
  tree_t *cur = mutator->data->tree_cur;
  ASSERT_GT(afl_custom_init_trim(mutator->data, cur->data_buf, cur->data_len),
            0);
  uint8_t *buf = nullptr;
  size_t   n = afl_custom_trim(mutator->data, &buf);
  ASSERT_NE(buf, nullptr);
  string trimmed((const char *)buf, n);
  afl_custom_post_trim(mutator->data, 0);
  const string fn = queue_dir + "/sw_trim_new";
  write_test_case(fn, (const uint8_t *)trimmed.data(), trimmed.size());
  afl_custom_queue_new_entry(mutator->data, (const uint8_t *)fn.c_str(),
                             nullptr);
  for (int s = 0; s < STAGE_WEIGHTS_COUNT; ++s)
    EXPECT_EQ(weights().finds[s], 0u) << s;

}

// The adaptive mode counts each run of a fuzz output for the stage of the
// output, and the runs that the harness reported as OK. The fixed mode
// counts nothing.
TEST_F(StageWeightsMutatorTest, AdaptiveModeCountsTheRunsOfEachStage) {

  for (const char *mode : {"adaptive", "fixed"}) {

    ASSERT_NO_FATAL_FAILURE(restart(mode, false));
    my_mutator_t *data = mutator->data;
    if (!data->status) GTEST_SKIP() << "no shared memory for the status";
    const struct {

      uint8_t  stage;
      bool     pending;
      uint32_t result;

    } runs[] = {

        {3, true, GM_RESULT_OK},        {1, true, GM_RESULT_SYNTAX},
        {2, false, GM_RESULT_OK},       {0, true, GM_RESULT_OK},
        {3, true, GM_RESULT_OK},        {1, true, GM_RESULT_ERROR},
        {2, true, GM_RESULT_OTHER},     {1, true, GM_RESULT_NONE},
        {UINT8_MAX, true, GM_RESULT_OK}};
    for (const auto &run : runs) {

      data->described_stage = run.stage;
      data->status_pending = run.pending;
      data->status->result = run.result;
      afl_custom_post_run(data);

    }

    // Runs of a fuzz output: 3 of the random mutation, 1 of the random
    // recursive mutation, and 2 of the splicing mutation (both OK)
    uint64_t one = string(mode) == "adaptive" ? STAGE_WEIGHTS_ONE : 0;
    EXPECT_EQ(weights().runs[0], 3 * one) << mode;
    EXPECT_EQ(weights().runs[1], one) << mode;
    EXPECT_EQ(weights().runs[2], 2 * one) << mode;
    EXPECT_EQ(weights().ok[0], 0u) << mode;
    EXPECT_EQ(weights().ok[1], 0u) << mode;
    EXPECT_EQ(weights().ok[2], 2 * one) << mode;

  }

}

// The stages of "n" fuzz calls of a new pick of the entry "fn"
static std::vector<int> stages_of_pick(my_mutator_t *data, const string &fn,
                                       size_t n) {

  EXPECT_EQ(afl_custom_queue_get(data, (const uint8_t *)fn.c_str()), 1);
  return fuzz_stages(data, n);

}

// The fixed mode uses the configured weights, not the weights of the
// adaptive mode, and counts nothing
TEST_F(StageWeightsMutatorTest, FixedModeIgnoresTheAdaptiveWeights) {

  if (!grammar_is_recursive()) GTEST_SKIP() << kNotRecursive;
  ASSERT_NO_FATAL_FAILURE(restart("fixed", true));
  random_set_seed(1234);
  size_t pairs = 0;
  string fn = write_entry("sw_fixed", &pairs, true);
  random_set_seed(99);
  std::vector<int> want = stages_of_pick(mutator->data, fn, 300);
  std::set<int>    seen(want.begin(), want.end());
  EXPECT_EQ(seen, std::set<int>({1, 2, 3}));
  for (int s = 0; s < STAGE_WEIGHTS_COUNT; ++s)
    EXPECT_EQ(weights().outputs[s], 0u) << s;

  ASSERT_NO_FATAL_FAILURE(restart("fixed", true));
  stage_weights_t &w = mutator->data->stage_weights;
  w.current[0] = w.draw[0] = 1;
  w.current[1] = w.draw[1] = 1;
  w.current[2] = w.draw[2] = 1000000;
  random_set_seed(99);
  EXPECT_EQ(stages_of_pick(mutator->data, fn, 300), want);

}

// The adaptive mode draws the stages with the draw weights of the module. A
// stage with the weight 0 in the pick stays 0.
TEST_F(StageWeightsMutatorTest, AdaptiveModeUsesTheDrawWeights) {

  if (!grammar_is_recursive()) GTEST_SKIP() << kNotRecursive;
  ASSERT_NO_FATAL_FAILURE(restart("adaptive", true));
  random_set_seed(1234);
  size_t           pairs = 0;
  string           fn = write_entry("sw_current", &pairs, true);
  stage_weights_t &w = mutator->data->stage_weights;
  for (int big = 0; big < STAGE_WEIGHTS_COUNT; ++big) {

    for (int s = 0; s < STAGE_WEIGHTS_COUNT; ++s)
      w.draw[s] = s == big ? 100000 : 1;
    w.period_outputs = 0;  // no update in this test
    size_t count = 0;
    for (int stage : stages_of_pick(mutator->data, fn, 200))
      if (stage == big + 1) ++count;
    EXPECT_GE(count, 190u) << big;

  }

  // The splicing mutation has the weight 0 in the next picks
  default_splicing_mutation_steps = 0;
  w.draw[0] = 1;
  w.draw[1] = 1;
  w.draw[2] = 100000;
  w.period_outputs = 0;
  std::vector<int> stages = stages_of_pick(mutator->data, fn, 200);
  std::set<int>    seen(stages.begin(), stages.end());
  EXPECT_EQ(seen, std::set<int>({1, 2}));

}

// FUZZ_PICK_MS: the time limit of one pick. The tests replace the clock of the
// pick, so the time moves by a fixed step at each read.
static uint64_t test_clock_ns = 0;
static uint64_t test_clock_step_ns = 0;

static uint64_t test_clock(void) {

  uint64_t now = test_clock_ns;
  test_clock_ns += test_clock_step_ns;
  return now;

}

class PickTimeLimit : public RulesStageTest {

 protected:
  string entry;

  void SetUp() override {

    RulesStageTest::SetUp();
    default_rules_mutation_steps = 1000;
    test_clock_ns = 1000;
    test_clock_step_ns = 60 * 1000000ull;

  }

  void TearDown() override {

    grammar_mutator_clock_ns = parse_budget_now_ns;
    unsetenv("FUZZ_PICK_MS");
    unsetenv("FUZZ_STEPS_MAX");
    unsetenv("GRAMMAR_MUTATOR_STATS_SECONDS");
    RulesStageTest::TearDown();

  }

  // Start the mutator again with the setting (NULL for unset), with no output
  // hashes, so that each call gives an output. Make the entry.
  void restart_with(const char *pick_ms) {

    afl_custom_deinit(mutator->data);
    setenv("OUTPUT_HASHES", "0", 1);
    if (pick_ms)
      setenv("FUZZ_PICK_MS", pick_ms, 1);
    else
      unsetenv("FUZZ_PICK_MS");
    mutator->data = afl_custom_init(afl, 0);
    unsetenv("OUTPUT_HASHES");
    ASSERT_NE(mutator->data, nullptr);
    mutator->data->rules_mutation_once = false;
    if (entry.empty()) {

      size_t pairs = 0;
      entry = write_entry("pick_limit", &pairs);

    }

    grammar_mutator_clock_ns = test_clock;

  }

  size_t fuzz_once() {

    uint8_t *buf = nullptr;
    return afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0,
                           1 << 20);

  }

  bool get() {

    return afl_custom_queue_get(mutator->data,
                                (const uint8_t *)entry.c_str()) == 1;

  }

};

TEST_F(PickTimeLimit, OffGivesTheSameOutputs) {

  vector<string> runs[2];
  for (int r = 0; r < 2; ++r) {

    ASSERT_NO_FATAL_FAILURE(restart_with(r ? "0" : nullptr));
    random_set_seed(77);
    ASSERT_TRUE(get());
    for (int i = 0; i < 50; ++i) {

      uint8_t *buf = nullptr;
      size_t   len =
          afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0, 1 << 20);
      runs[r].push_back(string((const char *)buf, buf ? len : 0));

    }

  }

  EXPECT_EQ(runs[0], runs[1]);
  size_t given = 0;
  for (const string &o : runs[0])
    given += !o.empty();
  EXPECT_EQ(given, 50u);

}

TEST_F(PickTimeLimit, StopsThePickAfterTheLimit) {

  ASSERT_NO_FATAL_FAILURE(restart_with("100"));
  ASSERT_TRUE(get());
  EXPECT_GT(fuzz_once(), 0u);
  EXPECT_GT(fuzz_once(), 0u);
  for (int i = 0; i < 5; ++i) {

    uint8_t *buf = nullptr;
    EXPECT_EQ(
        afl_custom_fuzz(mutator->data, nullptr, 0, &buf, nullptr, 0, 1 << 20),
        0u)
        << i;
    EXPECT_EQ(buf, nullptr) << i;

  }

}

TEST_F(PickTimeLimit, TheNextPickStartsNew) {

  ASSERT_NO_FATAL_FAILURE(restart_with("100"));
  ASSERT_TRUE(get());
  for (int i = 0; i < 4; ++i)
    fuzz_once();
  EXPECT_EQ(fuzz_once(), 0u);
  ASSERT_TRUE(get());
  EXPECT_GT(fuzz_once(), 0u);
  EXPECT_GT(fuzz_once(), 0u);
  EXPECT_EQ(fuzz_once(), 0u);

}

TEST_F(PickTimeLimit, MixedModeKeepsTheClockOfThePick) {

  // A later round of the custom stage, with no afl_custom_queue_get, does
  // not start the clock again
  ASSERT_NO_FATAL_FAILURE(restart_with("100"));
  ASSERT_TRUE(get());
  EXPECT_GT(fuzz_once(), 0u);
  EXPECT_GT(fuzz_once(), 0u);
  grammar_mutator_fuzz_steps(mutator->data);  // AFL++ asks for the next round
  EXPECT_EQ(fuzz_once(), 0u);
  EXPECT_EQ(fuzz_once(), 0u);

}

TEST_F(PickTimeLimit, TrimCallsHaveNoLimit) {

  ASSERT_NO_FATAL_FAILURE(restart_with("100"));
  ASSERT_TRUE(get());
  EXPECT_GT(fuzz_once(), 0u);
  EXPECT_GT(fuzz_once(), 0u);
  EXPECT_EQ(fuzz_once(), 0u);  // the time limit ended the pick

  // The trim calls of the same entry still give outputs, and read no clock
  uint64_t before = test_clock_ns;
  ASSERT_GT(afl_custom_init_trim(mutator->data, nullptr, 0), 0);
  uint8_t *buf = nullptr;
  EXPECT_GT(afl_custom_trim(mutator->data, &buf), 0u);
  EXPECT_EQ(test_clock_ns, before);

}

TEST_F(PickTimeLimit, AStepLimitEndsThePickBeforeTheTimeLimit) {

  // FUZZ_STEPS_MAX ends the pick after two steps. The later calls read no
  // clock, so the time limit does not end (and count) this pick.
  setenv("FUZZ_STEPS_MAX", "2", 1);
  ASSERT_NO_FATAL_FAILURE(restart_with("100"));
  ASSERT_TRUE(get());
  EXPECT_GT(fuzz_once(), 0u);
  EXPECT_GT(fuzz_once(), 0u);
  uint64_t before = test_clock_ns;
  for (int i = 0; i < 5; ++i)
    EXPECT_EQ(fuzz_once(), 0u) << i;
  EXPECT_EQ(test_clock_ns, before);
  EXPECT_FALSE(mutator->data->pick_limited);

}

TEST_F(PickTimeLimit, BadValueGivesTheDefault) {

  testing::internal::CaptureStderr();
  ASSERT_NO_FATAL_FAILURE(restart_with("abc"));
  string err = testing::internal::GetCapturedStderr();
  EXPECT_NE(err.find("[grammar mutator] warning: FUZZ_PICK_MS must be a whole "
                     "number from 0 to 3600000. The mutator uses 0.\n"),
            string::npos)
      << err;
  EXPECT_EQ(mutator->data->fuzz_pick_ms, 0u);
  ASSERT_TRUE(get());
  for (int i = 0; i < 10; ++i)
    EXPECT_GT(fuzz_once(), 0u) << i;

  for (const char *value :
       {"3600001", "-1", "1e3", " 5", "99999999999999999"}) {

    setenv("FUZZ_PICK_MS", value, 1);
    testing::internal::CaptureStderr();
    EXPECT_EQ(fuzz_pick_ms_from_env(), 0u) << value;
    EXPECT_NE(testing::internal::GetCapturedStderr(), "") << value;

  }

  setenv("FUZZ_PICK_MS", "3600000", 1);
  EXPECT_EQ(fuzz_pick_ms_from_env(), 3600000u);

}

TEST_F(PickTimeLimit, CountsTheLimitedPicks) {

  setenv("GRAMMAR_MUTATOR_STATS_SECONDS", "3600", 1);
  ASSERT_NO_FATAL_FAILURE(restart_with("100"));
  // The value of the column pick_time_limits in the last line
  auto limited = [&]() {

    ifstream       in(out_dir + "/grammar_mutator_stats");
    vector<string> lines;
    string         line;
    while (getline(in, line))
      lines.push_back(line);
    if (lines.size() < 2) return string();
    auto fields = [](const string &text) {

      vector<string> out;
      size_t         start = 0, end;
      while ((end = text.find(", ", start)) != string::npos) {

        out.push_back(text.substr(start, end - start));
        start = end + 2;

      }

      out.push_back(text.substr(start));
      return out;

    };

    vector<string> header = fields(lines.front());
    vector<string> last = fields(lines.back());
    auto   column = std::find(header.begin(), header.end(), "pick_time_limits");
    size_t index = column - header.begin();
    return index < last.size() ? last[index] : string();

  };

  // Two picks end by the limit, and one pick ends before it
  for (int pick = 0; pick < 3; ++pick) {

    test_clock_step_ns = pick == 2 ? 1 : 60 * 1000000ull;
    ASSERT_TRUE(get());
    for (int i = 0; i < 6; ++i)
      fuzz_once();  // the calls after the limit do not count again

  }

  afl_custom_deinit(mutator->data);
  mutator->data = afl_custom_init(afl, 0);  // the last line is on disk now
  EXPECT_EQ(limited(), "2");

}

int main(int argc, char **argv) {

  ::testing::InitGoogleTest(&argc, argv);
  return RUN_ALL_TESTS();

}
