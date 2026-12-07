/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

 */

#include "stage_weights.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// A rate (a part of the runs) in fixed point with 24 fraction bits
#define RATE_SHIFT 24
// A share (a part of the sum of the rates) in fixed point with 16 fraction
// bits
#define SHARE_SHIFT 16

stage_weights_mode_t stage_weights_mode_from_env(void) {

  const char *ptr = getenv("STAGE_WEIGHTS");
  if (!ptr || !*ptr || strcmp(ptr, "fixed") == 0) return STAGE_WEIGHTS_FIXED;
  if (strcmp(ptr, "adaptive") == 0) return STAGE_WEIGHTS_ADAPTIVE;

  fprintf(stderr,
          "[grammar mutator] warning: STAGE_WEIGHTS must be fixed or adaptive. "
          "The mutator uses fixed.\n");
  return STAGE_WEIGHTS_FIXED;

}

void stage_weights_init(stage_weights_t *w,
                        const size_t     configured[STAGE_WEIGHTS_COUNT]) {

  memset(w, 0, sizeof(*w));
  for (int i = 0; i < STAGE_WEIGHTS_COUNT; ++i) {

    uint64_t c = configured[i];
    if (c > STAGE_WEIGHT_CONFIGURED_MAX) c = STAGE_WEIGHT_CONFIGURED_MAX;
    w->configured[i] = c;
    w->current[i] = c;

  }

}

// The index of a fuzz stage (1 to 3), or -1 for the rules stage and any other
// value
static int stage_index(uint8_t stage) {

  return stage >= 1 && stage <= STAGE_WEIGHTS_COUNT ? stage - 1 : -1;

}

// Add one event to a count. The count stops at the largest value.
static void add_one(uint64_t *count) {

  *count = *count > UINT64_MAX - STAGE_WEIGHTS_ONE ? UINT64_MAX
                                                   : *count + STAGE_WEIGHTS_ONE;

}

bool stage_weights_count_output(stage_weights_t *w, uint8_t stage) {

  int i = stage_index(stage);
  if (i >= 0) add_one(&w->outputs[i]);
  if (++w->period_outputs < STAGE_WEIGHTS_PERIOD) return false;

  w->period_outputs = 0;
  stage_weights_update(w);
  return true;

}

void stage_weights_count_find(stage_weights_t *w, uint8_t stage) {

  int i = stage_index(stage);
  if (i >= 0) add_one(&w->finds[i]);

}

void stage_weights_count_run(stage_weights_t *w, uint8_t stage, bool ok) {

  int i = stage_index(stage);
  if (i < 0) return;
  add_one(&w->runs[i]);
  if (ok) add_one(&w->ok[i]);

}

/* The rate part / all, from 0 to 1 << RATE_SHIFT. A part above "all" counts
  as "all". Both values lose their low bits first, so that the shift cannot
  overflow. */
static uint64_t rate(uint64_t part, uint64_t all) {

  if (!all) return 0;
  if (part > all) part = all;
  while (all >> (63 - RATE_SHIFT)) {

    part >>= 1;
    all >>= 1;

  }

  return (part << RATE_SHIFT) / all;

}

/* Put into "shares" the share of each active stage in the sum of the rates
  parts / alls, from 0 to 1 << SHARE_SHIFT. Return false if the sum is 0. */
static bool rate_shares(const stage_weights_t *w, const uint64_t *parts,
                        const uint64_t *alls,
                        uint64_t        shares[STAGE_WEIGHTS_COUNT]) {

  uint64_t rates[STAGE_WEIGHTS_COUNT] = {0};
  uint64_t sum = 0;
  for (int i = 0; i < STAGE_WEIGHTS_COUNT; ++i) {

    if (w->configured[i]) rates[i] = rate(parts[i], alls[i]);
    sum += rates[i];

  }

  if (!sum) return false;
  for (int i = 0; i < STAGE_WEIGHTS_COUNT; ++i)
    shares[i] = (rates[i] << SHARE_SHIFT) / sum;
  return true;

}

// Remove 1/32 of the count, rounded up, so that a count can reach 0
static void decay(uint64_t *count) {

  uint64_t part = *count >> STAGE_WEIGHTS_DECAY_SHIFT;
  if (*count & ((1ull << STAGE_WEIGHTS_DECAY_SHIFT) - 1)) ++part;
  *count -= part;

}

/* The weight of an active stage is c * n * s, at least c / 10 and at least 1:
  c is the configured weight, n the number of active stages (configured
  weight above 0), and s the score. The score is the mean of the share of the
  stage in the find rates and its share in the OK rates. The find rate is the
  finds over the outputs of the stage, because each output uses a step, also
  a dropped output. The OK rate is the OK runs over the runs, because only a
  run can be valid. Without finds, or without OK reports (no harness), the
  score is the other share. Without both, the weights stay. The scores of
  the active stages add up to 1, so equal scores keep the configured
  weights. */
void stage_weights_update(stage_weights_t *w) {

  uint64_t finds[STAGE_WEIGHTS_COUNT], ok[STAGE_WEIGHTS_COUNT];
  bool     has_finds = rate_shares(w, w->finds, w->outputs, finds);
  bool     has_ok = rate_shares(w, w->ok, w->runs, ok);
  uint64_t active = 0;
  for (int i = 0; i < STAGE_WEIGHTS_COUNT; ++i)
    if (w->configured[i]) ++active;

  if (has_finds || has_ok) {

    for (int i = 0; i < STAGE_WEIGHTS_COUNT; ++i) {

      uint64_t c = w->configured[i];
      if (!c) {

        w->current[i] = 0;
        continue;

      }

      uint64_t score = has_finds && has_ok ? (finds[i] + ok[i]) / 2
                       : has_finds         ? finds[i]
                                           : ok[i];
      // At most 2^30 * 3 * 2^16: no overflow
      uint64_t weight = (c * active * score) >> SHARE_SHIFT;
      uint64_t floor = c / 10 ? c / 10 : 1;
      w->current[i] = weight > floor ? weight : floor;

    }

  }

  for (int i = 0; i < STAGE_WEIGHTS_COUNT; ++i) {

    decay(&w->outputs[i]);
    decay(&w->finds[i]);
    decay(&w->runs[i]);
    decay(&w->ok[i]);

  }

}
