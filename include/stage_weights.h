#ifndef __STAGE_WEIGHTS_H__
#define __STAGE_WEIGHTS_H__

// The weights of the random, random recursive, and splicing mutations
// (STAGE_WEIGHTS). See doc/mutations.md, "Adaptive Weights".

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {

#endif

// The number of weighted stages. Index i is the fuzz stage i + 1: 0 is the
// random mutation, 1 the random recursive mutation, and 2 the splicing
// mutation. The rules stage has no weight.
#define STAGE_WEIGHTS_COUNT 3

// The largest weight of a stage in a draw. A larger weight counts as this
// value, so that the sum of the three weights fits random_below.
#define STAGE_WEIGHT_MAX (UINT32_MAX / 4)

// The adaptive weights change after this many fuzz outputs
#define STAGE_WEIGHTS_PERIOD 1000

// One event in a count, and one step variable in a current weight (fixed
// point with 16 fraction bits)
#define STAGE_WEIGHTS_ONE (1ull << 16)

// At each update, the counts lose this part: 1/32
#define STAGE_WEIGHTS_DECAY_SHIFT 5

typedef enum {

  STAGE_WEIGHTS_FIXED,    // the configured weights (the default)
  STAGE_WEIGHTS_ADAPTIVE  // weights from the finds and the valid outputs

} stage_weights_mode_t;

// Read STAGE_WEIGHTS: "fixed" (also unset or empty) or "adaptive". Any other
// value gives a warning and "fixed".
stage_weights_mode_t stage_weights_mode_from_env(void);

typedef struct {

  // The configured weights, at most STAGE_WEIGHT_MAX
  uint64_t configured[STAGE_WEIGHTS_COUNT];
  // The weights now, in units of 1 / STAGE_WEIGHTS_ONE step variable. The
  // fraction bits let a small configured weight adapt.
  uint64_t current[STAGE_WEIGHTS_COUNT];
  // The weights of the draw: the current weights, all shifted right by the
  // same number of bits, so that each is at most STAGE_WEIGHT_MAX. A weight
  // above 0 stays above 0.
  uint64_t draw[STAGE_WEIGHTS_COUNT];
  // The counts of each stage, in units of STAGE_WEIGHTS_ONE. They start at
  // 0 and decay at each update. The counts are the outputs (also the dropped
  // outputs) and the new queue entries from them. They are also the runs of
  // the outputs and the runs that the harness reported as OK.
  uint64_t outputs[STAGE_WEIGHTS_COUNT];
  uint64_t finds[STAGE_WEIGHTS_COUNT];
  uint64_t runs[STAGE_WEIGHTS_COUNT];
  uint64_t ok[STAGE_WEIGHTS_COUNT];
  // The fuzz outputs since the last update, of all stages
  uint32_t period_outputs;

} stage_weights_t;

// Set the configured weights, in the order random, random recursive,
// splicing. The current weights are the configured weights, and all counts
// are 0.
void stage_weights_init(stage_weights_t *w,
                        const size_t     configured[STAGE_WEIGHTS_COUNT]);

// Put into "out" the weights for the statistics file: the current weights in
// step variables, rounded to the nearest whole number. A stage with a
// configured weight above 0 shows at least 1. Before the first update, these
// are the configured weights, which the fixed mode draws with.
void stage_weights_shown(const stage_weights_t *w,
                         uint64_t               out[STAGE_WEIGHTS_COUNT]);

// The functions below take the fuzz stage of an output: 0 rules, 1 random,
// 2 random recursive, 3 splicing. They ignore the rules stage and any other
// value.

// Count one fuzz output of "stage", also a dropped output. After each
// STAGE_WEIGHTS_PERIOD outputs of all stages, update the weights and return
// true.
bool stage_weights_count_output(stage_weights_t *w, uint8_t stage);

// Count a new queue entry from the last output, of "stage"
void stage_weights_count_find(stage_weights_t *w, uint8_t stage);

// Count a run of an output of "stage", and if "ok", a run that the harness
// reported as OK
void stage_weights_count_run(stage_weights_t *w, uint8_t stage, bool ok);

// Compute the current and the draw weights from the counts, then decay the
// counts
void stage_weights_update(stage_weights_t *w);

#ifdef __cplusplus

}

#endif

#endif
