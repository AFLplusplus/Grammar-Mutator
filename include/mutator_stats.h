#ifndef __MUTATOR_STATS_H__
#define __MUTATOR_STATS_H__

#include <stdbool.h>
#include <stdint.h>

#include "tree.h"
#include "grammar_mutator_status.h"
#include "stage_weights.h"

#ifdef __cplusplus
extern "C" {

#endif

// The largest value of GRAMMAR_MUTATOR_STATS_SECONDS (one day)
#define MUTATOR_STATS_MAX_SECONDS 86400
// The name of the statistics file in the output folder of an AFL++ instance
#define MUTATOR_STATS_FILE_NAME "grammar_mutator_stats"

// The statistics file of one mutator: the parse counts, the prediction states
// of the parse cache, the heap in use, the new entries that got a tree from
// the mutator, the clears of the parse cache, the fuzz outputs and their
// harness results, in total and for each stage, the stage weights, the picks
// that the time limit ended, and the donor files. All functions accept NULL
// and then do nothing. The functions
// draw no random numbers and change no cache.
typedef struct mutator_stats mutator_stats_t;

// Return the interval in seconds from GRAMMAR_MUTATOR_STATS_SECONDS, or 0 for
// no file. Unset, empty, and "0" give 0. Any value other than a whole number
// from 0 to MUTATOR_STATS_MAX_SECONDS prints a warning and gives 0.
uint32_t mutator_stats_seconds_from_env(void);

// Create the state for a line every "seconds" seconds (1 to
// MUTATOR_STATS_MAX_SECONDS). Return NULL if the allocation fails.
mutator_stats_t *mutator_stats_create(uint32_t seconds);

// The callback that parses a test case
typedef enum {

  MUTATOR_PARSE_PICK,  // afl_custom_queue_get: a picked entry
  MUTATOR_PARSE_NEW    // afl_custom_queue_new_entry: a new entry

} mutator_parse_source_t;

// The output of the mutator that gives a new entry its tree
typedef enum {

  MUTATOR_TREE_FUZZ,  // an output of afl_custom_fuzz
  MUTATOR_TREE_TRIM   // an output of a failed trim step

} mutator_tree_source_t;

// Count one parse attempt that read the test case file
void mutator_stats_count_parse(mutator_stats_t       *stats,
                               mutator_parse_source_t source, bool got_tree,
                               parse_status_t status);

// Count one new entry that got the tree of an output, with no parse
void mutator_stats_count_own_tree(mutator_stats_t      *stats,
                                  mutator_tree_source_t source);

// Count one clear of the parse cache (PARSE_CACHE_STATES)
void mutator_stats_count_cache_clear(mutator_stats_t *stats);

// Count one pick that FUZZ_PICK_MS ended
void mutator_stats_count_pick_time_limit(mutator_stats_t *stats);

// What afl_custom_fuzz did with one output
typedef enum {

  MUTATOR_OUTPUT_RUN,  // gave it to AFL++
  MUTATOR_OUTPUT_DUP,  // dropped it: a known output (OUTPUT_HASHES)
  MUTATOR_OUTPUT_BIG   // dropped it: above max_size

} mutator_output_t;

// The stage of a fuzz output, as afl_custom_describe gives it. The file
// writes the columns of the first four stages in this order, then the stage
// weights, pick_time_limits, and the donor columns. The columns of the token
// stage come last.
typedef enum {

  MUTATOR_STAGE_RULES,      // the rules mutation
  MUTATOR_STAGE_RANDOM,     // the random mutation
  MUTATOR_STAGE_RECURSIVE,  // the random recursive mutation
  MUTATOR_STAGE_SPLICE,     // the splicing mutation
  MUTATOR_STAGE_TOKEN       // the token mutation

} mutator_stage_t;

// The number of stages
#define MUTATOR_STAGE_COUNT 5

// Count one output of afl_custom_fuzz for its stage (MUTATOR_STAGE_*). An
// output of another stage value counts only in the total.
void mutator_stats_count_output(mutator_stats_t *stats, uint8_t stage,
                                mutator_output_t result);

// Set the results of the harness status for the next lines: the runs of the
// fuzz outputs, by GM_RESULT_* value (index 0 is "no report"), in total and
// for each stage. The file writes them in the order ok, syntax, error, other,
// none.
void mutator_stats_set_status(
    mutator_stats_t *stats, const uint64_t counts[GM_RESULT_COUNT],
    const uint64_t stage_counts[MUTATOR_STAGE_COUNT][GM_RESULT_COUNT]);

// Set the weights of the random, random recursive, and splicing mutations
// for the next lines (STAGE_WEIGHTS)
void mutator_stats_set_weights(mutator_stats_t *stats,
                               const uint64_t   weights[STAGE_WEIGHTS_COUNT]);

// Set the donor files of DONOR_DIR for the next lines: the files that gave
// a tree, and the files that failed
void mutator_stats_set_donors(mutator_stats_t *stats, uint64_t files,
                              uint64_t failed);

// Open the file in the folder "instance_dir", write the header if the file is
// empty, and write the first line. "now_ns" is the monotonic time in ns. Only
// the first call does work, also if the open fails.
void mutator_stats_open(mutator_stats_t *stats, const char *instance_dir,
                        uint64_t now_ns);

// Write a line if the file is open and the interval passed since the last
// line. "now_ns" is the monotonic time in ns.
void mutator_stats_tick(mutator_stats_t *stats, uint64_t now_ns);

// Write the last line if the file is open, close the file, and free the state
void mutator_stats_free(mutator_stats_t *stats);

#ifdef __cplusplus

}

#endif

#endif
