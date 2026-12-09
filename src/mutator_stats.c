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

#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "chunk_store.h"
#include "mutator_stats.h"
#include "utils.h"

#define NS_PER_SECOND UINT64_C(1000000000)

struct mutator_stats {

  uint64_t interval_ns;
  uint64_t next_ns;  // the time of the next line
  bool     opened;   // true after the first open call, also if it failed
  FILE    *file;     // NULL if the open failed or did not occur

  uint64_t parses, failed_parses, limit_parses;
  uint64_t pick_parses, new_parses;   // the parses by callback
  uint64_t fuzz_trees, trim_trees;    // the new entries with an own tree
  uint64_t cache_clears;              // the clears of the parse cache
  uint64_t pick_time_limits;          // the picks that FUZZ_PICK_MS ended
  uint64_t fuzz_outputs;              // the outputs of afl_custom_fuzz
  uint64_t dup_outputs, big_outputs;  // the dropped outputs, by reason
  uint64_t status[GM_RESULT_COUNT];   // the harness results, by GM_RESULT_*
  // The outputs and the harness results of each stage
  uint64_t stage_outputs[MUTATOR_STAGE_COUNT];
  uint64_t stage_status[MUTATOR_STAGE_COUNT][GM_RESULT_COUNT];
  // The weights of the random, random recursive, and splicing mutations
  uint64_t weights[STAGE_WEIGHTS_COUNT];
  // The donor files of DONOR_DIR that gave a tree, and that failed
  uint64_t donor_files, donor_failed;

};

uint32_t mutator_stats_seconds_from_env(void) {

  const char *ptr = getenv("GRAMMAR_MUTATOR_STATS_SECONDS");
  if (!ptr || !*ptr) return 0;

  uint32_t seconds = 0;
  for (const char *p = ptr; *p; ++p) {

    if (*p < '0' || *p > '9' ||
        seconds > (MUTATOR_STATS_MAX_SECONDS - (uint32_t)(*p - '0')) / 10) {

      fprintf(stderr,
              "[grammar mutator] warning: GRAMMAR_MUTATOR_STATS_SECONDS must "
              "be a whole number of seconds from 0 to 86400. The mutator "
              "writes no statistics file.\n");
      return 0;

    }

    seconds = seconds * 10 + (uint32_t)(*p - '0');

  }

  return seconds;

}

mutator_stats_t *mutator_stats_create(uint32_t seconds) {

  mutator_stats_t *stats = calloc(1, sizeof(mutator_stats_t));
  if (!stats) return NULL;

  stats->interval_ns = (uint64_t)seconds * NS_PER_SECOND;
  return stats;

}

void mutator_stats_count_parse(mutator_stats_t       *stats,
                               mutator_parse_source_t source, bool got_tree,
                               parse_status_t status) {

  if (!stats) return;

  ++stats->parses;
  if (source == MUTATOR_PARSE_PICK)
    ++stats->pick_parses;
  else
    ++stats->new_parses;
  if (!got_tree) ++stats->failed_parses;
  if (status == PARSE_LIMIT) ++stats->limit_parses;

}

void mutator_stats_count_own_tree(mutator_stats_t      *stats,
                                  mutator_tree_source_t source) {

  if (!stats) return;

  if (source == MUTATOR_TREE_FUZZ)
    ++stats->fuzz_trees;
  else
    ++stats->trim_trees;

}

void mutator_stats_count_cache_clear(mutator_stats_t *stats) {

  if (!stats) return;

  ++stats->cache_clears;

}

void mutator_stats_count_output(mutator_stats_t *stats, uint8_t stage,
                                mutator_output_t result) {

  if (!stats) return;

  ++stats->fuzz_outputs;
  if (stage < MUTATOR_STAGE_COUNT) ++stats->stage_outputs[stage];
  if (result == MUTATOR_OUTPUT_DUP) ++stats->dup_outputs;
  if (result == MUTATOR_OUTPUT_BIG) ++stats->big_outputs;

}

void mutator_stats_set_status(
    mutator_stats_t *stats, const uint64_t counts[GM_RESULT_COUNT],
    const uint64_t stage_counts[MUTATOR_STAGE_COUNT][GM_RESULT_COUNT]) {

  if (!stats) return;
  memcpy(stats->status, counts, sizeof(stats->status));
  memcpy(stats->stage_status, stage_counts, sizeof(stats->stage_status));

}

void mutator_stats_set_weights(mutator_stats_t *stats,
                               const uint64_t   weights[STAGE_WEIGHTS_COUNT]) {

  if (!stats) return;
  memcpy(stats->weights, weights, sizeof(stats->weights));

}

void mutator_stats_count_pick_time_limit(mutator_stats_t *stats) {

  if (stats) ++stats->pick_time_limits;

}

void mutator_stats_set_donors(mutator_stats_t *stats, uint64_t files,
                              uint64_t failed) {

  if (!stats) return;
  stats->donor_files = files;
  stats->donor_failed = failed;

}

// Write the values of one stage: the outputs, then the harness results in the
// order ok, syntax, error, other, none
static void write_stage(mutator_stats_t *stats, int s) {

  const uint64_t *r = stats->stage_status[s];
  fprintf(stats->file, ", %llu, %llu, %llu, %llu, %llu, %llu",
          (unsigned long long)stats->stage_outputs[s],
          (unsigned long long)r[GM_RESULT_OK],
          (unsigned long long)r[GM_RESULT_SYNTAX],
          (unsigned long long)r[GM_RESULT_ERROR],
          (unsigned long long)r[GM_RESULT_OTHER],
          (unsigned long long)r[GM_RESULT_NONE]);

}

// Write one line with the current values
static void write_line(mutator_stats_t *stats) {

  long long parser_states = -1, lexer_states = -1;
  size_t    parser_count = 0, lexer_count = 0;
  if (tree_parser_cache_states(&parser_count, &lexer_count)) {

    parser_states = (long long)parser_count;
    lexer_states = (long long)lexer_count;

  }

  fprintf(stats->file,
          "%lld, %llu, %llu, %llu, %lld, %lld, %ld, %llu, %llu, %llu, %llu, "
          "%llu, %llu, %llu, %llu, %llu, %llu, %llu, %llu, %llu, %llu, %llu, "
          "%llu",
          (long long)time(NULL), (unsigned long long)stats->parses,
          (unsigned long long)stats->failed_parses,
          (unsigned long long)stats->limit_parses, parser_states, lexer_states,
          heap_in_use_kb(), (unsigned long long)stats->pick_parses,
          (unsigned long long)stats->new_parses,
          (unsigned long long)stats->fuzz_trees,
          (unsigned long long)stats->trim_trees,
          (unsigned long long)stats->cache_clears,
          (unsigned long long)stats->fuzz_outputs,
          (unsigned long long)stats->dup_outputs,
          (unsigned long long)stats->big_outputs,
          (unsigned long long)stats->status[1],
          (unsigned long long)stats->status[2],
          (unsigned long long)stats->status[3],
          (unsigned long long)stats->status[4],
          (unsigned long long)stats->status[0],
          (unsigned long long)chunk_store_count(),
          (unsigned long long)(chunk_store_bytes() / 1024),
          (unsigned long long)chunk_store_full_adds());
  // For each of the first four stages: the outputs, then ok, syntax, error,
  // other, none
  for (int s = 0; s < MUTATOR_STAGE_TOKEN; ++s)
    write_stage(stats, s);

  // The stage weights
  for (int i = 0; i < STAGE_WEIGHTS_COUNT; ++i)
    fprintf(stats->file, ", %llu", (unsigned long long)stats->weights[i]);
  fprintf(stats->file, ", %llu", (unsigned long long)stats->pick_time_limits);
  fprintf(stats->file, ", %llu, %llu", (unsigned long long)stats->donor_files,
          (unsigned long long)stats->donor_failed);
  // The token stage is newer than the other columns, so it comes last
  write_stage(stats, MUTATOR_STAGE_TOKEN);
  fputc('\n', stats->file);
  fflush(stats->file);

}

void mutator_stats_open(mutator_stats_t *stats, const char *instance_dir,
                        uint64_t now_ns) {

  if (!stats || stats->opened) return;
  stats->opened = true;

  char path[PATH_MAX];
  int  len = snprintf(path, sizeof(path), "%s/%s", instance_dir,
                      MUTATOR_STATS_FILE_NAME);
  if (len < 0 || (size_t)len >= sizeof(path)) {

    errno = ENAMETOOLONG;

  } else {

    stats->file = fopen(path, "a");

  }

  if (!stats->file) {

    fprintf(stderr,
            "[grammar mutator] warning: cannot open the statistics file "
            "%s/%s (%s). The mutator writes no statistics file.\n",
            instance_dir, MUTATOR_STATS_FILE_NAME, strerror(errno));
    return;

  }

  // AFL++ starts the fuzzed target after this open. Close the file in the
  // target, so that the target cannot write to it.
  int fd = fileno(stats->file);
  int flags = fcntl(fd, F_GETFD);
  if (flags != -1) fcntl(fd, F_SETFD, flags | FD_CLOEXEC);

  // Write the header only into an empty file. A resumed run appends to the
  // file of the old run.
  if (fseek(stats->file, 0, SEEK_END) == 0 && ftell(stats->file) == 0)
    fputs(
        "# unix_time, parses, failed_parses, limit_parses, parser_states, "
        "lexer_states, heap_kb, pick_parses, new_parses, fuzz_trees, "
        "trim_trees, cache_clears, fuzz_outputs, dup_outputs, big_outputs, "
        "status_ok, status_syntax, status_error, status_other, status_none, "
        "chunks, chunk_kb, full_adds, rules_outputs, rules_ok, rules_syntax, "
        "rules_error, rules_other, rules_none, random_outputs, random_ok, "
        "random_syntax, random_error, random_other, random_none, "
        "recursive_outputs, recursive_ok, recursive_syntax, recursive_error, "
        "recursive_other, recursive_none, splice_outputs, splice_ok, "
        "splice_syntax, splice_error, splice_other, splice_none, "
        "random_weight, "
        "recursive_weight, splice_weight, pick_time_limits, donor_files, "
        "donor_failed, token_outputs, token_ok, token_syntax, token_error, "
        "token_other, token_none\n",
        stats->file);
  write_line(stats);
  stats->next_ns = now_ns + stats->interval_ns;

}

void mutator_stats_tick(mutator_stats_t *stats, uint64_t now_ns) {

  if (!stats || !stats->file || now_ns < stats->next_ns) return;
  write_line(stats);
  // Count from this line, so that a late check gives no burst of lines
  stats->next_ns = now_ns + stats->interval_ns;

}

void mutator_stats_free(mutator_stats_t *stats) {

  if (!stats) return;

  if (stats->file) {

    write_line(stats);
    fclose(stats->file);

  }

  free(stats);

}
