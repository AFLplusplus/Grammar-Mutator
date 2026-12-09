#ifndef __CUSTOM_MUTATOR_H__
#define __CUSTOM_MUTATOR_H__

#ifndef _LARGEFILE64_SOURCE
  #define _LARGEFILE64_SOURCE
#endif

#define _FILE_OFFSET_BITS 64

#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <stdbool.h>
#include <time.h>
#include <string.h>
#include <limits.h>

#include "helpers.h"
#include "tree.h"
#include "list.h"
#include "parse_budget.h"
#include "mutator_stats.h"
#include "output_hashes.h"
#include "stage_weights.h"
#include "map.h"
#include "grammar_mutator_status.h"
#include "token_texts.h"

#ifdef __cplusplus
extern "C" {

#endif

// default number of mutations of three mutation strategies
extern size_t default_random_mutation_steps;
extern size_t default_random_recursive_mutation_steps;
extern size_t default_splicing_mutation_steps;
// The largest number of rules mutations in one pick (RULES_MUTATION_STEPS)
extern size_t default_rules_mutation_steps;
// The largest number of trim steps of an entry (TRIMMING_STEPS)
extern size_t default_trimming_steps;

typedef struct afl {

} afl_t;

// The rules pairs done, by entry file name
typedef map_t(size_t) map_size_t;

typedef struct my_mutator {

  afl_t *afl;

  // The parse time budget. NULL if PARSE_TIME_BUDGET_MS=0.
  parse_budget_t *budget;

  // The state limit of the parse cache, 0 for none (PARSE_CACHE_STATES)
  uint32_t parse_cache_states;
  // True if the rules stage of an entry goes on in its next pick
  // (RULES_MUTATION_ONCE)
  bool       rules_mutation_once;
  map_size_t rules_done;
  // False until the fuzz stage of the current pick is set up
  bool   pick_ready;
  size_t pick_step;         // the fuzz steps of this pick so far
  size_t rules_steps_pick;  // the rules steps of this pick so far
  // The largest number of fuzz steps in a pick, 0 for no limit
  // (FUZZ_STEPS_MAX)
  size_t fuzz_steps_max;
  // The longest wall time of one pick in ms, 0 for no limit (FUZZ_PICK_MS)
  size_t fuzz_pick_ms;
  bool   pick_clock_started;  // the first fuzz call of the pick read the clock
  bool   pick_limited;        // the time limit ended this pick
  uint64_t pick_start_ns;     // the time of the first fuzz call of the pick
  // The hashes of the earlier outputs and of the entries. NULL if
  // OUTPUT_HASHES=0 or if the allocation failed.
  output_hashes_t *output_hashes;
  uint32_t         output_hashes_size;  // the OUTPUT_HASHES value
  // The entries that the parser rejected in this run. The keys are the entry
  // file names.
  map_int_t rejected;
  // The statistics file. NULL if GRAMMAR_MUTATOR_STATS_SECONDS does not turn
  // it on, or if the allocation failed.
  mutator_stats_t *stats;

  // The donor files of DONOR_DIR that gave a tree to the chunk store, and the
  // donor files that did not (see grammar_mutator_load_donors)
  size_t donor_files;
  size_t donor_failed;

  // The status channel of the harness (grammar_mutator_status.h). `status` is
  // the attached segment, or NULL if the mutator could not make it.
  gm_status_t *status;
  int          status_shm_id;
  // True from an output of afl_custom_fuzz to the next afl_custom_post_run:
  // the next run of AFL++ is the run of this output
  bool status_pending;
  // The record of the last run of a fuzz output, as afl_custom_post_run read
  // it. `result` is always a GM_RESULT_* value (a bad value is
  // GM_RESULT_OTHER). The other runs do not change it.
  gm_status_t last_status;
  // The results of the runs of the fuzz outputs, by GM_RESULT_* value
  uint64_t status_counts[GM_RESULT_COUNT];
  // The same results for each stage (MUTATOR_STAGE_*): the stage of the
  // output is `described_stage`. A run of an output with no stage counts
  // only in `status_counts`.
  uint64_t stage_status_counts[MUTATOR_STAGE_COUNT][GM_RESULT_COUNT];

  const uint8_t *filename_cur;
  tree_t        *tree_cur;
  // True if `data_buf` and the byte offsets of `tree_cur` are the ones that
  // tree_to_buf gives for its nodes now. The fuzz and trim steps write their
  // outputs from them. afl_custom_queue_get clears the flag. The setup of a
  // fuzz pick (grammar_mutator_fuzz_steps), afl_custom_init_trim, and
  // afl_custom_post_trim call tree_to_buf and set the flag from its result.
  // The byte range check of tree_edit_bytes does not find offsets that
  // tree_to_buf never built. So each call of tree_edit_bytes on `tree_cur`
  // checks the flag first. A call on `out_base` needs no check, because the
  // offsets of `out_base` were valid when its edit was made.
  bool cur_bytes_ok;

  // The last output of `afl_custom_fuzz` or of a trim step, as an edit of
  // `tree_cur` (or of `out_base`). Each output reuses the scratch trees of
  // the edit. The mutator builds the tree of an output only if AFL++ keeps it.
  tree_edit_t out_edit;
  // The base tree of `out_edit` if the output can be a new entry: `tree_cur`,
  // or an old `tree_cur` that `afl_custom_queue_get` kept for the output (this
  // field then owns it). NULL if there is no such output: no output, a dropped
  // output, a trim step before `afl_custom_post_trim`, or an output that
  // `afl_custom_queue_new_entry` took.
  tree_t *out_base;
  // True if `out_edit` is the output of a trim step
  bool out_is_trim;
  // True from `afl_custom_trim` to `afl_custom_post_trim`: `out_edit` is the
  // trim step of `tree_cur`
  bool trim_step_ready;

  // Trimming
  uint8_t cur_trimming_stage;  // 0: subtree trimming
                               // 1: recursive trimming

  bool trim_was_effective;  // Did we change the file *at all* during trim?

  size_t cur_subtree_trimming_step;
  size_t finished_subtree_trimming_nodes;
  size_t total_subtree_trimming_steps;

  size_t cur_recursive_trimming_step;
  size_t finished_recursive_trimming_edges;
  size_t total_recursive_trimming_steps;

  size_t trimming_steps;  // the trimming steps run so far

  // Fuzzing
  // The stage of the current fuzz step: 0 rules, 1 random, 2 random
  // recursive, 3 splicing, 4 token mutation
  uint8_t cur_fuzzing_stage;

  // The stage of the last output, for `afl_custom_describe`. UINT8_MAX if the
  // current entry has no output yet.
  uint8_t described_stage;
  char    description[32];

  // The rules steps of this pick, and the weights of the other stages
  size_t total_rules_mutation_steps;
  size_t total_random_mutation_steps;
  size_t total_random_recursive_mutation_steps;
  size_t total_splicing_mutation_steps;
  // TOKEN_MUTATION_STEPS (0 for a grammar with no token key), and the token
  // weight of this pick
  size_t token_mutation_steps;
  size_t total_token_mutation_steps;
  // The counter of the places of the token steps, for the whole run: each
  // slot adds the token weight, and a slot that reaches the sum of the
  // weights is a token step
  uint64_t token_acc;
  // The token nodes of `tree_cur`. The first token step of a pick finds them
  // (`token_list_ready`).
  token_list_t token_list;
  bool         token_list_ready;

  // STAGE_WEIGHTS. In the adaptive mode, the current weights of
  // `stage_weights` take the place of the three weights of the pick that are
  // not 0. The fixed mode counts nothing and uses the weights of the pick.
  stage_weights_mode_t stage_weights_mode;
  stage_weights_t      stage_weights;

  // Rules mutation: the index of the node in `tree_cur` (FT_NONE for none),
  // and the rule id
  uint32_t cur_rules_mutation_node;
  uint32_t cur_rules_mutation_rule_id;
  // The value of the current entry in `rules_done`. NULL with
  // RULES_MUTATION_ONCE=0, or if the map has no memory.
  size_t *rules_done_cur;
  size_t  rules_pairs_cur;  // the rules pairs of `tree_cur`
  size_t  rules_skip;       // the done pairs that the walk skips

  // Reused buffers:
  BUF_VAR(uint8_t, fuzz);

  // Tree output directory
  char tree_fn_cur[PATH_MAX];
  char new_tree_fn[PATH_MAX];

} my_mutator_t;

// Read RULES_MUTATION_ONCE: 1 (also unset or empty) or 0. Any other value
// gives a warning and 1.
bool rules_mutation_once_from_env(void);

// The default of FUZZ_STEPS_MAX
#define FUZZ_STEPS_MAX_DEFAULT 700

// Read FUZZ_STEPS_MAX: a whole number from 0 to UINT32_MAX (0 for no limit).
// Unset or empty gives the default. Any other value gives a warning and the
// default.
size_t fuzz_steps_max_from_env(void);

// The largest value of FUZZ_PICK_MS (one hour)
#define FUZZ_PICK_MS_MAX 3600000

// Read FUZZ_PICK_MS: a whole number from 0 to FUZZ_PICK_MS_MAX (0 for no
// limit). Unset or empty gives 0. Any other value gives a warning and 0.
size_t fuzz_pick_ms_from_env(void);

// The clock of the time limit of a pick. A test replaces it.
extern uint64_t (*grammar_mutator_clock_ns)(void);

// Read REGEN_SIZE_FACTOR: a whole number from 0 to UINT32_MAX (0 for off).
// Unset or empty gives 0. Any other value gives a warning and 0.
size_t regen_size_factor_from_env(void);

// Read POOL_FIRST_PERCENT: a whole number from 0 to 100 (0 for off). Unset or
// empty gives 0. Any other value gives a warning and 0.
uint32_t pool_first_percent_from_env(void);

// Read TOKEN_MUTATION_STEPS: a whole number from 0 to UINT32_MAX (0 for off).
// Unset or empty gives 0. Any other value gives a warning and 0.
size_t token_mutation_steps_from_env(void);

// Read TOKEN_DICT_PERCENT: a whole number from 0 to 100. Unset or empty gives
// TOKEN_DICT_PERCENT_DEFAULT. Any other value gives a warning and the default.
uint32_t token_dict_percent_from_env(void);

// The largest donor file: 1 MiB, the largest test case of AFL++ (MAX_FILE)
#define DONOR_MAX_BYTES ((size_t)1 << 20)

// Read DONOR_DIR: the folder of the donor files. Unset or empty gives NULL
// (no donor files).
const char *donor_dir_from_env(void);

// Add the subtrees of each regular file of the folder `dir` to the chunk
// store, in the order of the file names. A donor file is not a queue entry.
// Add to `donor_files` the files that gave a tree. Add to `donor_failed` the
// files that are empty, above DONOR_MAX_BYTES, unreadable, or that give no
// tree. When the store is full, the rest of the files counts as failed. If
// the folder cannot be read, print a message and exit the process.
void grammar_mutator_load_donors(my_mutator_t *data, const char *dir);

my_mutator_t *afl_custom_init(afl_t *afl, unsigned int seed);
void          afl_custom_deinit(my_mutator_t *data);
void          afl_custom_post_run(my_mutator_t *data);

uint8_t afl_custom_queue_get(my_mutator_t *data, const uint8_t *filename);

int32_t afl_custom_init_trim(my_mutator_t *data, uint8_t *buf, size_t buf_size);
size_t  afl_custom_trim(my_mutator_t *data, uint8_t **out_buf);
int32_t afl_custom_post_trim(my_mutator_t *data, int success);

// Set up the fuzz stage of the current entry, and return the old step count.
// This count is the rules steps of the pick plus the four step counts (with
// the token steps), at most FUZZ_STEPS_MAX. The first afl_custom_fuzz call of a
// pick calls it.
uint32_t grammar_mutator_fuzz_steps(my_mutator_t *data);
#ifdef FIXED_FUZZ_COUNT
uint32_t afl_custom_fuzz_count(my_mutator_t *data, const uint8_t *buf,
                               size_t buf_size);
#endif
size_t      afl_custom_fuzz(my_mutator_t *data, uint8_t *buf, size_t buf_size,
                            uint8_t **out_buf, uint8_t *add_buf,
                            size_t add_buf_size,  // add_buf can be NULL
                            size_t max_size);
void        afl_custom_splice_optout(my_mutator_t *data);
const char *afl_custom_describe(my_mutator_t *data, size_t max_description_len);
uint8_t     afl_custom_queue_new_entry(my_mutator_t  *data,
                                       const uint8_t *filename_new_queue,
                                       const uint8_t *filename_orig_queue);

#ifdef __cplusplus

}

#endif

#endif
