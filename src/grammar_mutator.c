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

#define _LARGEFILE64_SOURCE
#define _FILE_OFFSET_BITS 64

#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/stat.h>

#include "helpers.h"
#include "alt_weights.h"
#include "tree.h"
#include "custom_mutator.h"
#include "f1_c_fuzz.h"
#include "tree_mutation.h"
#include "tree_trimming.h"
#include "chunk_store.h"
#include "parse_cache.h"
#include "token_texts.h"
#include "utils.h"

// default number of mutations of three mutation strategies
// env: RANDOM_MUTATION_STEPS
size_t default_random_mutation_steps = 1000;
// env: RANDOM_RECURSIVE_MUTATION_STEPS
size_t default_random_recursive_mutation_steps = 1000;
// env: SPLICING_MUTATION_STEPS
size_t default_splicing_mutation_steps = 1000;
// The largest number of rules mutations in one pick (default 1000)
// env: RULES_MUTATION_STEPS
size_t default_rules_mutation_steps = 1000;
// Maximum trimming steps per entry (default 30); 0 turns trimming off.
// env: TRIMMING_STEPS
size_t default_trimming_steps = 30;

// The smallest time limit of a parse in ns. 0 turns the limit off.
// env: PARSE_TIME_BUDGET_MS (a whole number of ms, default 50)
static uint64_t parse_time_budget_min_ns = PARSE_BUDGET_MIN_NS;

static void load_env_configs() {

  char *ptr;
  char *env_vars[6] = {

      "RANDOM_MUTATION_STEPS",   "RANDOM_RECURSIVE_MUTATION_STEPS",
      "SPLICING_MUTATION_STEPS", "RULES_MUTATION_STEPS",
      "TRIMMING_STEPS",          NULL};
  size_t *configs[6] = {&default_random_mutation_steps,
                        &default_random_recursive_mutation_steps,
                        &default_splicing_mutation_steps,
                        &default_rules_mutation_steps,
                        &default_trimming_steps,
                        NULL};
  int     i = 0;

  while (env_vars[i] != NULL && configs[i] != NULL) {

    ptr = getenv(env_vars[i]);
    if (ptr && *ptr) { *(configs[i]) = strtol(ptr, NULL, 10); }
    ++i;

  }

  parse_time_budget_min_ns = parse_budget_min_ns_from_env();

}

bool rules_mutation_once_from_env(void) {

  const char *ptr = getenv("RULES_MUTATION_ONCE");
  if (!ptr || !*ptr || strcmp(ptr, "1") == 0) return true;
  if (strcmp(ptr, "0") == 0) return false;

  fprintf(stderr,
          "[grammar mutator] warning: RULES_MUTATION_ONCE must be 0 or 1. The "
          "mutator uses 1.\n");
  return true;

}

uint64_t (*grammar_mutator_clock_ns)(void) = parse_budget_now_ns;

// Read the environment variable `name`: a whole number from 0 to `limit`.
// Unset or empty gives `def`. Any other value gives a warning and `def`.
static size_t whole_number_from_env(const char *name, size_t def,
                                    uint32_t limit) {

  const char *ptr = getenv(name);
  if (!ptr || !*ptr) return def;

  uint64_t max = 0;
  for (const char *p = ptr; *p; ++p) {

    if (*p < '0' || *p > '9' || max > (limit - (uint64_t)(*p - '0')) / 10) {

      fprintf(stderr,
              "[grammar mutator] warning: %s must be a whole number "
              "from 0 to %u. The mutator uses %u.\n",
              name, (unsigned)limit, (unsigned)def);
      return def;

    }

    max = max * 10 + (uint64_t)(*p - '0');

  }

  return (size_t)max;

}

size_t fuzz_steps_max_from_env(void) {

  return whole_number_from_env("FUZZ_STEPS_MAX", FUZZ_STEPS_MAX_DEFAULT,
                               UINT32_MAX);

}

size_t fuzz_pick_ms_from_env(void) {

  return whole_number_from_env("FUZZ_PICK_MS", 0, FUZZ_PICK_MS_MAX);

}

size_t regen_size_factor_from_env(void) {

  return whole_number_from_env("REGEN_SIZE_FACTOR", 0, UINT32_MAX);

}

size_t token_mutation_steps_from_env(void) {

  return whole_number_from_env("TOKEN_MUTATION_STEPS", 0);

}

// Read the environment variable `name`: a whole number from 0 to 100. Unset
// or empty gives `def`. Any other value gives a warning and `def`.
static uint32_t percent_from_env(const char *name, uint32_t def) {

  const char *ptr = getenv(name);
  if (!ptr || !*ptr) return def;

  uint32_t percent = 0;
  for (const char *p = ptr; *p; ++p) {

    if (*p < '0' || *p > '9' || percent * 10 + (uint32_t)(*p - '0') > 100) {

      fprintf(stderr,
              "[grammar mutator] warning: %s must be a whole number from 0 to "
              "100. The mutator uses %u.\n",
              name, (unsigned)def);
      return def;

    }

    percent = percent * 10 + (uint32_t)(*p - '0');

  }

  return percent;

}

uint32_t pool_first_percent_from_env(void) {

  return percent_from_env("POOL_FIRST_PERCENT", 0);

}

uint32_t token_dict_percent_from_env(void) {

  return percent_from_env("TOKEN_DICT_PERCENT", TOKEN_DICT_PERCENT_DEFAULT);

}

const char *donor_dir_from_env(void) {

  const char *ptr = getenv("DONOR_DIR");
  return ptr && *ptr ? ptr : NULL;

}

/* The segments of the status channel that are still open. An exit handler
  removes them if AFL++ exits without afl_custom_deinit. */
#define STATUS_SEGMENTS_MAX 16
static int   status_segments[STATUS_SEGMENTS_MAX];
static int   status_segment_count = 0;
static bool  status_exit_handler_set = false;
static pid_t status_owner = 0;  // the process that made the segments

static void status_remove_open_segments(void) {

  // A child that a host forks and that calls exit() must not remove the
  // segments of its parent
  if (getpid() != status_owner) return;
  for (int i = 0; i < status_segment_count; ++i)
    shmctl(status_segments[i], IPC_RMID, NULL);
  status_segment_count = 0;

}

/* Make the segment of the status channel and put its id in GM_STATUS_ENV, so
  that the target that AFL++ starts later finds it. On a failure, print a
  warning and leave the channel off (data->status stays NULL). */
static void status_open(my_mutator_t *data) {

  data->status = NULL;
  data->status_shm_id = -1;
  if (status_segment_count == STATUS_SEGMENTS_MAX) {

    fprintf(stderr,
            "[grammar mutator] warning: more than %d mutators in one process "
            "use the harness status. This mutator runs without it.\n",
            STATUS_SEGMENTS_MAX);
    return;

  }

  int id = shmget(IPC_PRIVATE, GM_STATUS_SHM_SIZE, IPC_CREAT | IPC_EXCL | 0600);
  if (id < 0) goto fail;

  void *mem = shmat(id, NULL, 0);
  if (mem == (void *)-1) {

    shmctl(id, IPC_RMID, NULL);
    goto fail;

  }

  char text[16];
  snprintf(text, sizeof(text), "%d", id);
  if (setenv(GM_STATUS_ENV, text, 1)) {

    shmdt(mem);
    shmctl(id, IPC_RMID, NULL);
    goto fail;

  }

  gm_status_t *s = (gm_status_t *)mem;
  memset(s, 0, sizeof(*s));
  s->magic = GM_STATUS_MAGIC;
  s->version = GM_STATUS_VERSION;
  s->stop = GM_STOP_NONE;

  status_segments[status_segment_count++] = id;
  status_owner = getpid();
  if (!status_exit_handler_set && !atexit(status_remove_open_segments))
    status_exit_handler_set = true;

  data->status = s;
  data->status_shm_id = id;
  return;

fail:
  fprintf(stderr,
          "[grammar mutator] warning: cannot make the shared memory of the "
          "harness status. The mutator runs without it.\n");

}

/* Detach and remove the segment of the status channel */
static void status_close(my_mutator_t *data) {

  if (!data->status) return;
  shmdt(data->status);
  shmctl(data->status_shm_id, IPC_RMID, NULL);
  for (int i = 0; i < status_segment_count; ++i) {

    if (status_segments[i] != data->status_shm_id) continue;
    status_segments[i] = status_segments[--status_segment_count];
    break;

  }

  data->status = NULL;
  data->status_shm_id = -1;

}

// Give the statistics file the stage weights (see stage_weights_shown)
static void set_stats_weights(my_mutator_t *data) {

  uint64_t weights[STAGE_WEIGHTS_COUNT];
  stage_weights_shown(&data->stage_weights, weights);
  mutator_stats_set_weights(data->stats, weights);

}

my_mutator_t *afl_custom_init(afl_t *afl, unsigned int seed) {

  random_set_seed(seed);

  load_env_configs();

  chunk_store_init();
  chunk_store_set_max_bytes((size_t)chunk_store_max_mb_from_env() << 20);
  chunk_store_set_rare_donors(splice_rare_donors_from_env());
  chunk_store_set_max_nodes(splice_max_nodes_from_env());
  tree_set_regen_factor(regen_size_factor_from_env());
  tree_set_pool_first_percent(pool_first_percent_from_env());
  alt_weights_load_from_env();

  my_mutator_t *data = (my_mutator_t *)calloc(1, sizeof(my_mutator_t));
  if (!data) {

    perror("custom mutator structure allocation error (afl_custom_init)");
    return NULL;

  }

  data->afl = afl;
  data->described_stage = UINT8_MAX;
  tree_edit_init(&data->out_edit);
  data->cur_rules_mutation_node = FT_NONE;
  map_init(&data->rejected);
  map_init(&data->rules_done);

  if (parse_time_budget_min_ns) {

    data->budget = parse_budget_create();
    // Without a budget, the parser runs without a time limit
    if (!data->budget)
      perror("Cannot create the parse budget (afl_custom_init)");
    else
      parse_budget_set_min_ns(data->budget, parse_time_budget_min_ns);

  }

  data->parse_cache_states = parse_cache_states_from_env();
  data->rules_mutation_once = rules_mutation_once_from_env();
  data->fuzz_steps_max = fuzz_steps_max_from_env();
  data->fuzz_pick_ms = fuzz_pick_ms_from_env();

  // A bad dictionary stops the start. A grammar with no token key does not
  // read the values, so that it gives one warning only.
  bool tokens = token_keys_exist();
  data->token_mutation_steps = tokens ? token_mutation_steps_from_env() : 0;
  token_list_init(&data->token_list);
  if (!token_texts_load_from_env(
          &data->token_mutation_steps,
          tokens ? token_dict_percent_from_env() : TOKEN_DICT_PERCENT_DEFAULT))
    exit(EXIT_FAILURE);

  // The configured weights. The fixed mode uses them as before.
  const size_t configured[STAGE_WEIGHTS_COUNT] = {

      default_random_mutation_steps, default_random_recursive_mutation_steps,
      default_splicing_mutation_steps};
  stage_weights_init(&data->stage_weights, configured);
  data->stage_weights_mode = stage_weights_mode_from_env();

  status_open(data);

  data->output_hashes_size = output_hashes_size_from_env();
  if (data->output_hashes_size) {

    data->output_hashes = output_hashes_create(data->output_hashes_size);
    if (!data->output_hashes)
      fprintf(stderr,
              "[grammar mutator] warning: out of memory. The mutator does not "
              "check for duplicate outputs.\n");

  }

  uint32_t stats_seconds = mutator_stats_seconds_from_env();
  if (stats_seconds) {

    data->stats = mutator_stats_create(stats_seconds);
    if (!data->stats)
      fprintf(stderr,
              "[grammar mutator] warning: out of memory. The mutator writes no "
              "statistics file.\n");
    set_stats_weights(data);

  }

  const char *donor_dir = donor_dir_from_env();
  if (donor_dir) grammar_mutator_load_donors(data, donor_dir);

  return data;

}

/* AFL++ calls this after each run of the target. Read the record and clear
  it for the next run, so that a run with no report reads as GM_RESULT_NONE,
  error 0, and GM_STOP_NONE. If the run was of a fuzz output, count its result,
  also for the stage of the output, and keep the record in `last_status`. */
void afl_custom_post_run(my_mutator_t *data) {

  bool pending = data->status_pending;
  data->status_pending = false;
  if (unlikely(!data->status)) return;

  volatile gm_status_t *s = data->status;
  uint32_t              result = s->result, error = s->error, stop = s->stop;
  uint32_t              reports = s->reports;
  s->result = GM_RESULT_NONE;
  s->error = 0;
  s->stop = GM_STOP_NONE;

  if (!pending) return;
  // A value that no version 1 harness writes counts as OTHER
  if (result >= GM_RESULT_COUNT) result = GM_RESULT_OTHER;
  data->last_status.magic = GM_STATUS_MAGIC;
  data->last_status.version = GM_STATUS_VERSION;
  data->last_status.reports = reports;
  data->last_status.result = result;
  data->last_status.error = error;
  data->last_status.stop = stop;
  ++data->status_counts[result];
  // The last output is the output of this run
  if (data->described_stage < MUTATOR_STAGE_COUNT)
    ++data->stage_status_counts[data->described_stage][result];
  if (data->stage_weights_mode == STAGE_WEIGHTS_ADAPTIVE)
    stage_weights_count_run(&data->stage_weights, data->described_stage,
                            result == GM_RESULT_OK);
  if (unlikely(data->stats))
    mutator_stats_set_status(data->stats, data->status_counts,
                             data->stage_status_counts);

}

/* Forget the last output as a possible new entry. Free its base tree if it is
  an old current tree. Keep the scratch trees of the edit for the next output.
  A trim step that waits for `afl_custom_post_trim` stays. */
static void drop_output(my_mutator_t *data) {

  if (data->out_base && data->out_base != data->tree_cur)
    tree_free(data->out_base);
  data->out_base = NULL;
  data->out_is_trim = false;

}

void afl_custom_deinit(my_mutator_t *data) {

  drop_output(data);
  if (data->tree_cur) tree_free(data->tree_cur);
  tree_edit_free(&data->out_edit);

  data->cur_fuzzing_stage = 0;
  data->total_rules_mutation_steps = 0;
  data->total_random_mutation_steps = 0;
  data->total_random_recursive_mutation_steps = 0;
  data->total_splicing_mutation_steps = 0;

  data->cur_rules_mutation_node = FT_NONE;
  data->cur_rules_mutation_rule_id = 0;

  data->cur_trimming_stage = 0;
  data->trim_was_effective = false;
  data->cur_subtree_trimming_step = 0;
  data->finished_subtree_trimming_nodes = 0;
  data->total_subtree_trimming_steps = 0;
  data->cur_recursive_trimming_step = 0;
  data->finished_recursive_trimming_edges = 0;
  data->total_recursive_trimming_steps = 0;

  parse_budget_free(data->budget);
  output_hashes_free(data->output_hashes);
  map_deinit(&data->rejected);
  map_deinit(&data->rules_done);
  mutator_stats_free(data->stats);
  status_close(data);
  token_list_free(&data->token_list);

  free(data->fuzz_buf);
  free(data);

  chunk_store_clear();
  alt_weights_clear();
  token_dict_clear();

}

/* The common step after each parse of a test case or a donor file. "tree"
  and "status" are the result of the load function: NULL with PARSE_OK means
  that the file was not read. After a parse, clear the parse cache if it passed
  its limit. Print each warning of a failed parse once per run. Only a queue
  entry ("entry") gets the warning of the time limit; the donor load counts its
  own. Return "tree". */
static tree_t *parse_done(my_mutator_t *data, tree_t *tree,
                          parse_status_t status, bool entry) {

  // NULL with PARSE_OK means that the file was not read, so no parse occurred
  bool parsed = tree || status != PARSE_OK;
  // Clear the parse cache if it passed the limit. No parse runs here.
  if (parsed && parse_cache_check(data->parse_cache_states))
    mutator_stats_count_cache_clear(data->stats);
  if (tree) return tree;

  // Print each warning once per run, not once per test case.
  static bool warned_thread = false, warned_limit = false;

  if (entry && status == PARSE_LIMIT && !warned_limit) {

    warned_limit = true;
    fprintf(stderr,
            "[grammar mutator] warning: a parse passed the time limit, so the "
            "entry has no tree. Set PARSE_TIME_BUDGET_MS to a larger number of "
            "ms, or to 0 for no limit.\n");

  }

  if (status == PARSE_THREAD_ERROR && !warned_thread) {

    warned_thread = true;
    fprintf(stderr,
            "[grammar mutator] warning: the parse thread cannot start. "
            "The mutator does not parse test cases that have no tree file.\n");

  }

  return NULL;

}

/* Parse the test case file "fn" for the callback "source". Return NULL if the
  parser rejected the entry before, or if the parse fails.

  The load function leaves the status as PARSE_OK when it cannot read the file.
  So NULL with PARSE_OK means "not read". The code does not remember such an
  entry. It does not remember PARSE_THREAD_ERROR either, because a retry can
  work. Any other failure goes into the rejected set for the rest of the run. */
static tree_t *parse_entry(my_mutator_t *data, const char *fn,
                           mutator_parse_source_t source) {

  if (map_get(&data->rejected, fn)) return NULL;

  parse_status_t status = PARSE_OK;
  tree_t        *tree = load_tree_from_test_case_ex(fn, data->budget, &status);
  tree = parse_done(data, tree, status, true);
  if (unlikely(data->stats) && (tree || status != PARSE_OK))
    mutator_stats_count_parse(data->stats, source, tree != NULL, status);
  if (tree) return tree;

  static bool warned_rejected = false;
  if (status != PARSE_OK && status != PARSE_THREAD_ERROR &&
      map_set(&data->rejected, fn, 1) != 0 && !warned_rejected) {

    // The set is out of memory. The entry stays unmarked, so the next call
    // parses it again. This costs time only.
    warned_rejected = true;
    fprintf(stderr,
            "[grammar mutator] warning: out of memory. The mutator parses a "
            "rejected test case again.\n");

  }

  return NULL;

}

// Leave out "." and ".." of a folder
static int not_dot_entry(const struct dirent *entry) {

  return strcmp(entry->d_name, ".") && strcmp(entry->d_name, "..");

}

// Sort the names of a folder by their bytes, so that the order does not
// depend on the file system or the locale
static int compare_names(const struct dirent **a, const struct dirent **b) {

  return strcmp((*a)->d_name, (*b)->d_name);

}

/* Parse the donor file "path", which lstat found as a regular file. Open it
  one time, with no block and no link, and check its type and size on the open
  file. So a file that changes after lstat cannot block the start or pass the
  size limit. Set "*status" to the status of the parse; PARSE_OK with NULL
  means that the file was left out with no parse. */
static tree_t *parse_donor(my_mutator_t *data, const char *path,
                           parse_status_t *status) {

  *status = PARSE_OK;
  int fd = open(path, O_RDONLY | O_NONBLOCK | O_NOFOLLOW);
  if (fd < 0) return NULL;

  struct stat info;
  tree_t     *tree = NULL;
  if (fstat(fd, &info) == 0 && S_ISREG(info.st_mode) && info.st_size > 0 &&
      (uint64_t)info.st_size <= DONOR_MAX_BYTES) {

    tree = load_tree_from_fd_ex(fd, info.st_size, data->budget, status);
    tree = parse_done(data, tree, *status, false);

  }

  close(fd);
  return tree;

}

void grammar_mutator_load_donors(my_mutator_t *data, const char *dir) {

  uint64_t        begin = parse_budget_now_ns();
  struct dirent **names = NULL;
  int             n = scandir(dir, &names, not_dot_entry, compare_names);
  if (n < 0) {

    fprintf(stderr,
            "[grammar mutator] error: cannot read the DONOR_DIR folder %s "
            "(%s).\n",
            dir, strerror(errno));
    exit(EXIT_FAILURE);

  }

  // The failed files that the parser rejected, and those that passed the
  // time limit
  size_t files = 0, failed = 0, rejected = 0, limit = 0;
  bool   stopped = false;
  for (int i = 0; i < n; ++i) {

    char        path[PATH_MAX];
    struct stat info;
    int len = snprintf(path, sizeof(path), "%s/%s", dir, names[i]->d_name);
    free(names[i]);
    if (len < 0 || (size_t)len >= sizeof(path) || lstat(path, &info) != 0) {

      ++failed;
      continue;

    }

    // Leave out a sub-folder, a link, and any other file that is not regular
    if (!S_ISREG(info.st_mode)) continue;

    if (stopped) {

      ++failed;
      continue;

    }

    parse_status_t status;
    tree_t        *tree = parse_donor(data, path, &status);
    if (!tree) {

      ++failed;
      if (status != PARSE_OK) ++rejected;
      if (status == PARSE_LIMIT) ++limit;
      continue;

    }

    chunk_store_add_t added = chunk_store_keep_tree(tree);
    tree_free(tree);
    if (added == CHUNK_STORE_ADDED) {

      ++files;
      continue;

    }

    // Leave out the rest of the files
    ++failed;
    stopped = true;
    fprintf(stderr,
            added == CHUNK_STORE_FULL
                ? "[grammar mutator] warning: the chunk store is full "
                  "(CHUNK_STORE_MAX_MB). The mutator leaves out the rest of "
                  "the donor files.\n"
                : "[grammar mutator] warning: out of memory in the chunk "
                  "store. The mutator leaves out the rest of the donor "
                  "files.\n");

  }

  free(names);
  data->donor_files += files;
  data->donor_failed += failed;
  mutator_stats_set_donors(data->stats, data->donor_files, data->donor_failed);
  if (limit)
    fprintf(stderr,
            "[grammar mutator] warning: donor files that passed the parse "
            "time limit: %zu. They give no subtrees. Set PARSE_TIME_BUDGET_MS "
            "to a larger number of ms, or to 0 for no limit.\n",
            limit);
  fprintf(stderr,
          "[grammar mutator] DONOR_DIR %s: files with a tree %zu, failed "
          "files %zu (parse failures %zu), time %.1f s, chunks %zu, store "
          "%zu KiB.\n",
          dir, files, failed, rejected,
          (double)(parse_budget_now_ns() - begin) / 1e9, chunk_store_count(),
          chunk_store_bytes() / 1024);

}

/* Return true if the file "fn" holds exactly the "len" bytes of "buf" */
static bool file_has_bytes(const char *fn, const uint8_t *buf, size_t len) {

  int fd = open(fn, O_RDONLY);
  if (fd < 0) return false;

  struct stat info;
  bool        same = !fstat(fd, &info) && (uint64_t)info.st_size == len;
  uint8_t     chunk[4096];
  size_t      done = 0;
  while (same && done < len) {

    size_t  want = len - done < sizeof(chunk) ? len - done : sizeof(chunk);
    ssize_t got = read(fd, chunk, want);
    if (got <= 0 || memcmp(chunk, buf + done, (size_t)got))
      same = false;
    else
      done += (size_t)got;

  }

  close(fd);
  return same;

}

/* Return true if the bytes of "tree" are the bytes of the file "fn" */
static bool tree_gives_file(tree_t *tree, const char *fn) {

  return tree_to_buf(tree) &&
         file_has_bytes(fn, tree->data_buf, tree->data_len);

}

/* Set "tree_fn" (a PATH_MAX buffer) to the tree file of the queue entry "fn".
  The tree file is in the "trees" folder next to the "queue" or "_resume"
  folder of the entry. Create the "trees" folder if it does not exist. Set an
  empty name if the entry is in another folder. Return false on an error. */
static bool get_tree_fn(const char *fn, char *tree_fn) {

  tree_fn[0] = '\0';

  // Strip off the file portion of the filename
  const char *slash_basename = strrchr(fn, '/');
  if (unlikely(!slash_basename)) {

    // Should not reach here
    fprintf(stderr, "No folder in filename (get_tree_fn)\n");
    return false;

  }

  // At the initialization stage of afl-fuzz, there will be an "orig:" tag in
  // the filename. If so, we will look for dumped tree files with the same name,
  // as our grammar generator will assign the same name for generated test cases
  // and trees. If there is no "orig:" tag, we will use its full name of the
  // test case
  const char *use_name = strstr(slash_basename, ",orig:");
  if (use_name) {

    // Skip the prefix ",orig:"
    use_name += 6;

  } else {

    // Skip the prefix slash
    use_name = slash_basename + 1;

  }

  char *tree_out_dir = strdup(fn);
  tree_out_dir[slash_basename - fn] = '\0';

  // Get the name of the parent folder
  char *last_dir = strrchr(tree_out_dir, '/');
  if (unlikely(!last_dir)) {

    // Should not reach here
    fprintf(stderr, "No parent folder in filename (get_tree_fn)\n");
    free(tree_out_dir);
    return false;

  }

  // Only read or write trees if we get /queue or /_resume as the last folder!
  if (strcmp(last_dir, "/queue") != 0 && strcmp(last_dir, "/_resume") != 0) {

    free(tree_out_dir);
    return true;

  }

  // Copy "/trees" (including the null) to replace the old folder name
  memcpy(last_dir, "/trees", 7);

  if (!create_directory(tree_out_dir)) {

    perror("Cannot create the output directory (get_tree_fn)");
    free(tree_out_dir);
    return false;

  }

  snprintf(tree_fn, PATH_MAX - 1, "%s/%s", tree_out_dir, use_name);
  free(tree_out_dir);
  return true;

}

/* Open the statistics file in the output folder of the AFL++ instance. The
  tree file "tree_fn" of a queue entry is "<instance folder>/trees/<name>". An
  empty "tree_fn" means that the entry is not in a queue folder. */
static void stats_open_from_tree_fn(my_mutator_t *data, const char *tree_fn) {

  if (likely(!data->stats) || !tree_fn[0]) return;

  char  dir[PATH_MAX];
  char *slash;
  snprintf(dir, sizeof(dir), "%s", tree_fn);
  // Remove "/<name>", and then "/trees"
  if (!(slash = strrchr(dir, '/'))) return;
  *slash = '\0';
  if (!(slash = strrchr(dir, '/'))) return;
  *slash = '\0';
  mutator_stats_open(data->stats, dir, parse_budget_now_ns());

}

/* Get the tree of the queue entry "fn". Read the tree file "tree_fn". With
  "check_bytes", use the tree file only if its tree gives the bytes of the
  entry. Without a usable tree file, parse the entry for the callback "source"
  and write its tree file. An empty "tree_fn" means no tree file. Return NULL
  if the parser rejects the entry. */
static tree_t *load_entry_tree(my_mutator_t *data, const char *fn,
                               const char *tree_fn, bool check_bytes,
                               mutator_parse_source_t source) {

  tree_t *tree = NULL;
  if (tree_fn[0]) tree = read_tree_from_file(tree_fn);
  if (tree && check_bytes && !tree_gives_file(tree, fn)) {

    tree_free(tree);
    tree = NULL;

  }

  if (tree) {

    tree_get_size(tree);
    return tree;

  }

  tree = parse_entry(data, fn, source);
  if (!tree) return NULL;

  tree_get_size(tree);
  if (tree_fn[0]) write_tree_to_file(tree, tree_fn);
  return tree;

}

// For each interesting test case in the queue
uint8_t afl_custom_queue_get(my_mutator_t *data, const uint8_t *filename) {

  const char *fn = (const char *)filename;
  if (unlikely(data->stats))
    mutator_stats_tick(data->stats, parse_budget_now_ns());
  data->filename_cur = filename;
  data->rules_done_cur = NULL;
  data->status_pending = false;
  data->pick_ready = false;
  data->pick_clock_started = false;
  data->pick_limited = false;
  // Free the previous tree. If the last output is an edit of it, keep it for
  // `afl_custom_queue_new_entry` (as `out_base`). drop_output frees it later.
  if (data->tree_cur && data->tree_cur != data->out_base)
    tree_free(data->tree_cur);

  data->tree_cur = NULL;
  data->cur_bytes_ok = false;
  data->trim_step_ready = false;
  data->described_stage = UINT8_MAX;

  if (!get_tree_fn(fn, data->tree_fn_cur)) return 0;
  stats_open_from_tree_fn(data, data->tree_fn_cur);

  // Add the subtrees of the entry to the chunk store. If the parser rejected
  // the entry, keep it in the queue without a tree, so that the other AFL++
  // stages still fuzz it.
  data->tree_cur =
      load_entry_tree(data, fn, data->tree_fn_cur, false, MUTATOR_PARSE_PICK);
  if (data->tree_cur) {

    chunk_store_keep_tree(data->tree_cur);
    // The rules pairs that the earlier picks of the entry did. The file name
    // is valid only during this call, so look it up here.
    if (data->rules_mutation_once) {

      static bool warned = false;
      size_t     *done = map_get(&data->rules_done, fn);
      if (!done && map_set(&data->rules_done, fn, 0) == 0)
        done = map_get(&data->rules_done, fn);
      if (!done && !warned) {

        fprintf(stderr,
                "[grammar mutator] warning: out of memory. The rules stage "
                "of an entry can start again at each pick.\n");
        warned = true;

      }

      data->rules_done_cur = done;

    }

  }

  return 1;

}

// Trimming
int32_t afl_custom_init_trim(my_mutator_t                    *data,
                             __attribute__((unused)) uint8_t *buf,
                             __attribute__((unused)) size_t   buf_size) {

  // The trim runs are not runs of fuzz outputs
  data->status_pending = false;

  /* The last output comes from the previous queue entry, so it is stale now.
    Drop it here. `afl_custom_queue_new_entry` uses an output only if it gives
    the bytes of the new entry, so a stale output never gives a wrong tree. */
  drop_output(data);
  data->trim_step_ready = false;

  // The trim builds the node list of the tree again, which the rules walk of
  // the fuzz stage uses. So a later fuzz call sets up the pick again.
  data->pick_ready = false;
  if (!data->tree_cur || !default_trimming_steps) return 0;

  // Without the full lists, do no trimming
  if (!tree_get_non_terminal_nodes(data->tree_cur) ||
      !tree_get_recursion_edges(data->tree_cur))
    return 0;

  // The trim steps write their outputs from the bytes of the current tree.
  // Without them, do no trimming.
  data->cur_bytes_ok = tree_to_buf(data->tree_cur);
  if (!data->cur_bytes_ok) return 0;

  data->cur_trimming_stage = 0;
  data->trim_was_effective = false;
  data->trimming_steps = 0;

  // Take the step counts from the lists, not from the node sizes. Then each
  // step has a node or an edge, also if the sizes are stale.
  data->cur_subtree_trimming_step = 0;
  data->finished_subtree_trimming_nodes = 0;
  data->total_subtree_trimming_steps = tree_non_terminals_left(data->tree_cur);

  data->cur_recursive_trimming_step = 0;
  data->finished_recursive_trimming_edges = 0;
  data->total_recursive_trimming_steps =
      tree_recursion_edges_left(data->tree_cur);

  return data->total_subtree_trimming_steps +
         data->total_recursive_trimming_steps;

}

size_t afl_custom_trim(my_mutator_t *data, uint8_t **out_buf) {

  tree_t *tree_cur = data->tree_cur;
  bool    ok = false;

  if (unlikely(data->stats))
    mutator_stats_tick(data->stats, parse_budget_now_ns());

  // The output of the previous failed step gave no new entry
  drop_output(data);

  if (unlikely(!tree_cur)) {

    // No tree, so there is nothing to trim
    *out_buf = NULL;
    return 0;

  }

  if (data->cur_trimming_stage == 0) {

    // subtree trimming
    uint32_t node = tree_pop_non_terminal(tree_cur);
    if (unlikely(node == FT_NONE)) {

      // should not reach here: the step count is the list size
      *out_buf = NULL;
      fprintf(stderr, "no node left to trim (afl_custom_trim)\n");
      return 0;

    }

    ok = subtree_trimming(tree_cur, node, &data->out_edit);

  } else if (data->cur_trimming_stage == 1) {

    // recursive trimming
    uint32_t child = tree_pop_recursion_edge(tree_cur);
    if (unlikely(child == FT_NONE)) {

      // should not reach here: the step count is the list size
      *out_buf = NULL;
      fprintf(stderr, "no edge left to trim (afl_custom_trim)\n");
      return 0;

    }

    ok = recursive_trimming(tree_cur, child, &data->out_edit);

  } else {

    // should not reach here
    *out_buf = NULL;
    fprintf(stderr, "wrong trimming stage (afl_custom_trim)\n");
    return 0;

  }

  if (unlikely(!ok)) {

    *out_buf = NULL;
    fprintf(stderr, "trimming error, empty tree (afl_custom_trim)\n");
    return 0;

  }

  // Write the output from the bytes of the current tree and the new subtree.
  // afl_custom_post_trim builds the trimmed tree only on success.
  size_t trimmed_size = 0;
  if (unlikely(!data->cur_bytes_ok ||
               !tree_edit_bytes(tree_cur, &data->out_edit, &data->fuzz_buf,
                                &data->fuzz_size, &trimmed_size))) {

    *out_buf = NULL;
    fprintf(stderr,
            "custom mutator, cannot write the output (afl_custom_trim)\n");
    return 0;            /* afl-fuzz will very likely error out after this. */

  }

  data->trim_step_ready = true;
  *out_buf = data->fuzz_buf;
  return trimmed_size;

}

// Move the read position of the node list `n` nodes on. Stop at the end of the
// list.
static void skip_non_terminals(tree_t *tree, size_t n) {

  size_t left = tree_non_terminals_left(tree);
  tree->nt_pos += (uint32_t)(n < left ? n : left);

}

// Move the read position of the edge list `n` edges on. Stop at the end of the
// list.
static void skip_recursion_edges(tree_t *tree, size_t n) {

  size_t left = tree_recursion_edges_left(tree);
  tree->re_pos += (uint32_t)(n < left ? n : left);

}

// After a successful trim, remove the tried nodes and edges from the new lists
// and set the progress to match the lists
static void skip_tried_trimming_steps(my_mutator_t *data) {

  // The idea here is that the results that we've already tried are always at
  // the start of the node list, because whenever we get a "yes"
  // result the nodes get trimmed out and they are always the last thing we've
  // popped off the list.
  //
  // So to avoid repeating the previous attempts, just pop them out of the
  // list right away:
  tree_t *tree = data->tree_cur;
  skip_non_terminals(tree, data->finished_subtree_trimming_nodes);

  // We are now pointing *at* the node we just replaced.
  // So we want to skip it and its children! afl_custom_trim gave the trimmed
  // tree its counts.
  uint32_t node = tree_pop_non_terminal(tree);
  if (node != FT_NONE) {

    size_t non_term_size = tree->nt_size ? tree->nt_size[node] : 0;

    // Remember to skip these next time as well:
    data->finished_subtree_trimming_nodes += 1 + non_term_size;

    skip_non_terminals(tree, non_term_size);

  }

  size_t new_node_size = tree_non_terminals_left(tree);

  // Set our progress equal to the remaining un-tested nodes in the list. The
  // remaining steps must not be more than the list size.
  data->cur_subtree_trimming_step =
      new_node_size < data->total_subtree_trimming_steps
          ? data->total_subtree_trimming_steps - new_node_size
          : 0;

  // Avoid repeating work by skipping edges that we have already tried.
  skip_recursion_edges(tree, data->finished_recursive_trimming_edges);
  size_t new_edge_size = tree_recursion_edges_left(tree);

  // Set our progress equal to the remaining un-tested edges in the list:
  data->cur_recursive_trimming_step =
      new_edge_size < data->total_recursive_trimming_steps
          ? data->total_recursive_trimming_steps - new_edge_size
          : 0;

}

int32_t afl_custom_post_trim(my_mutator_t *data, int success) {

  if (unlikely(!data->tree_cur)) return 0;

  // The trim step of `out_edit`, if afl_custom_trim gave one
  bool step = data->trim_step_ready;
  data->trim_step_ready = false;

  if (success && step) {

    // Build the trimmed tree and swap it in as our current tree. No output
    // keeps the old current tree.
    drop_output(data);
    tree_t *trimmed = tree_edit_apply(data->tree_cur, &data->out_edit);
    if (unlikely(!trimmed)) {

      /* Out of memory. AFL++ keeps the trimmed bytes, and no tree gives them.
        Drop the tree of the entry and its tree file, and stop the trim. A
        later pick parses the entry again. */
      tree_free(data->tree_cur);
      data->tree_cur = NULL;
      data->cur_bytes_ok = false;
      if (data->rules_done_cur) *data->rules_done_cur = 0;
      data->pick_ready = false;
      if (data->tree_fn_cur[0]) unlink(data->tree_fn_cur);
      data->trim_was_effective = false;
      data->cur_trimming_stage = 2;
      return data->total_subtree_trimming_steps +
             data->total_recursive_trimming_steps;

    }

    // Keep track that we will need to rewrite the tree file later
    data->trim_was_effective = true;

    // skip_tried_trimming_steps reads the counts of the trimmed tree
    tree_get_size(trimmed);
    tree_free(data->tree_cur);
    data->tree_cur = trimmed;

    // The trimmed tree keeps the bytes of the subtree that the trim replaced.
    // Drop them once here, so that the later trim steps and outputs of the
    // entry do not copy them. Without memory, the tree stays as it is.
    (void)ftree_compact(&data->tree_cur->ft);

    // The next trim steps write their outputs from the bytes of the trimmed
    // tree
    data->cur_bytes_ok = tree_to_buf(data->tree_cur);

    // The trimmed tree has other rules pairs. AFL++ can trim an entry again
    // after its fuzz stage (value profiling), so start its rules stage again,
    // and set up the next fuzz step again.
    if (data->rules_done_cur) *data->rules_done_cur = 0;
    data->pick_ready = false;

    // Update the lists. Without the full lists or the bytes, stop the
    // trimming.
    if (data->cur_bytes_ok && tree_get_non_terminal_nodes(data->tree_cur) &&
        tree_get_recursion_edges(data->tree_cur))
      skip_tried_trimming_steps(data);
    else
      data->cur_trimming_stage = 2;

  } else {

    /* AFL++ calls `afl_custom_queue_new_entry` after this call if the step
      found new coverage. A failed step can be such a find, so keep its output
      for that call. The next trim step drops it. */
    drop_output(data);
    if (step) {

      data->out_base = data->tree_cur;
      data->out_is_trim = true;

    }

    // Even if the trim didn't work, still count the progress!
    if (data->cur_trimming_stage == 0) {

      ++data->cur_subtree_trimming_step;
      ++data->finished_subtree_trimming_nodes;

    }

    if (data->cur_trimming_stage == 1) {

      ++data->cur_recursive_trimming_step;
      ++data->finished_recursive_trimming_edges;

    }

  }

  // update trimming stage
  if (data->cur_trimming_stage == 0) {

    if (data->cur_subtree_trimming_step >= data->total_subtree_trimming_steps)
      ++data->cur_trimming_stage;

  }

  if (data->cur_trimming_stage == 1) {

    if (data->cur_recursive_trimming_step >=
        data->total_recursive_trimming_steps)
      ++data->cur_trimming_stage;

  }

  // Stop after TRIMMING_STEPS steps, keeping what the trimming reached
  if (++data->trimming_steps >= default_trimming_steps)
    data->cur_trimming_stage = 2;

  // If we're done and we reduced the tree, then save the tree back to the
  // file and write it to the chunk store for use in future splice mutations:
  if (data->trim_was_effective && data->cur_trimming_stage > 1) {

    // Update the corresponding tree file
    write_tree_to_file(data->tree_cur, data->tree_fn_cur);
    chunk_store_keep_tree(data->tree_cur);

  }

  if (data->cur_trimming_stage > 1)
    return data->total_subtree_trimming_steps +
           data->total_recursive_trimming_steps;

  return data->cur_subtree_trimming_step + data->cur_recursive_trimming_step;

}

/* Move to the next node and rule id of the rules mutation stage, from the
  current rule id on. Return false if the node list has no next pair. The
  caller then ends the stage. */
static bool next_rules_mutation_pair(my_mutator_t *data) {

  const fnode_t *nodes = data->tree_cur->ft.nodes;
  while (true) {

    uint32_t node = data->cur_rules_mutation_node;
    if (node == FT_NONE ||
        data->cur_rules_mutation_rule_id >= node_num_rules[nodes[node].type]) {

      // next node
      node = tree_pop_non_terminal(data->tree_cur);
      if (unlikely(node == FT_NONE)) return false;
      data->cur_rules_mutation_node = node;
      // next rule id
      data->cur_rules_mutation_rule_id = 0;

    }

    // A rule of weight 0 has no pair. The first pairs were done in earlier
    // picks of the entry.
    uint32_t rule = data->cur_rules_mutation_rule_id;
    if (rule != nodes[node].rule &&
        alt_weights_get(nodes[node].type, rule) > 0) {

      if (!data->rules_skip) return true;
      --data->rules_skip;

    }

    // skip the current rule id
    ++data->cur_rules_mutation_rule_id;

  }

}

uint32_t grammar_mutator_fuzz_steps(my_mutator_t *data) {

  // Without a tree or with an incomplete walk, the pick has no step
  data->pick_ready = true;
  data->pick_step = 0;
  data->rules_steps_pick = 0;
  data->total_rules_mutation_steps = 0;
  data->total_random_mutation_steps = 0;
  data->total_random_recursive_mutation_steps = 0;
  data->total_splicing_mutation_steps = 0;
  data->total_token_mutation_steps = 0;
  data->token_steps_pick = 0;
  data->other_steps_pick = 0;
  data->token_list_ready = false;
  if (!data->tree_cur) return 0;

  /* Compute the sizes again: the random and splicing stages pick a node with
    them. A terminal root has no node to mutate. If a walk runs out of memory,
    the sizes or the lists are not complete. In these cases, plan no mutation.
  */
  if (!tree_get_size(data->tree_cur) ||
      !tree_get_non_terminal_nodes(data->tree_cur) ||
      !tree_get_recursion_edges(data->tree_cur))
    return 0;

  // The fuzz steps write their outputs from the bytes of the current tree. An
  // output with the bytes of the entry is a known output. After a trim, these
  // are the bytes of the trimmed tree.
  data->cur_bytes_ok = tree_to_buf(data->tree_cur);
  if (data->output_hashes && data->cur_bytes_ok)
    output_hashes_add(
        data->output_hashes,
        output_hash(data->tree_cur->data_buf, data->tree_cur->data_len));

  // Go on from the pairs that the earlier picks of the entry did. A value at
  // or above the pair count means that the entry is done.
  data->rules_pairs_cur = rules_mutation_count(data->tree_cur);
  size_t done = data->rules_done_cur ? *data->rules_done_cur : 0;
  size_t left = done < data->rules_pairs_cur ? data->rules_pairs_cur - done : 0;
  data->total_rules_mutation_steps =
      left < default_rules_mutation_steps ? left : default_rules_mutation_steps;
  data->rules_skip = left ? done : 0;
  data->total_random_mutation_steps = default_random_mutation_steps;
  if (tree_recursion_edges_left(data->tree_cur) > 0) {

    data->total_random_recursive_mutation_steps =
        default_random_recursive_mutation_steps;

  } else {

    data->total_random_recursive_mutation_steps = 0;

  }

  data->total_splicing_mutation_steps = default_splicing_mutation_steps;
  data->total_token_mutation_steps = data->token_mutation_steps;

  // find `node` and `rule_id`
  data->cur_rules_mutation_node = FT_NONE;
  data->cur_rules_mutation_rule_id = 0;
  if (data->total_rules_mutation_steps > 0 && !next_rules_mutation_pair(data)) {

    data->total_rules_mutation_steps = 0;
    if (data->rules_done_cur) *data->rules_done_cur = data->rules_pairs_cur;

  }

  // The old step count. The sum stops at UINT32_MAX and at FUZZ_STEPS_MAX.
  size_t counts[5] = {

      data->total_rules_mutation_steps, data->total_random_mutation_steps,
      data->total_random_recursive_mutation_steps,
      data->total_splicing_mutation_steps, data->total_token_mutation_steps};
  uint64_t total = 0;
  for (int i = 0; i < 5; ++i)
    total += counts[i] < UINT32_MAX ? counts[i] : UINT32_MAX;
  if (data->fuzz_steps_max && total > data->fuzz_steps_max)
    total = data->fuzz_steps_max;
  return total < UINT32_MAX ? (uint32_t)total : UINT32_MAX;

}

/* Return true if the next step that is not a rules step is a token step. The
  token steps are the share N / W of these steps: N is the token weight of the
  pick, and W is N plus the step variables of the random, random recursive,
  and splicing mutations of the pick. The token steps are spread evenly, and
  the first step is one. The test makes no random draw, and it does not use
  the adaptive weights or the step count of the pick. */
static bool token_step_due(const my_mutator_t *data) {

  uint64_t n = data->total_token_mutation_steps;
  if (!n) return false;
  uint64_t w = n + data->total_random_mutation_steps +
               data->total_random_recursive_mutation_steps +
               data->total_splicing_mutation_steps;
  uint64_t m = data->other_steps_pick;
  return ((m + 1) * n + w - 1) / w > (m * n + w - 1) / w;

}

/* Pick the stage of the next fuzz step. While the pick has rules pairs left,
  every second step is a rules step (0). The other steps pick the random (1),
  random recursive (2), or splicing (3) mutation, with their step counts as
  weights. In the adaptive mode, the draw weight of a stage takes the place of
  a step count that is not 0. A weight above STAGE_WEIGHT_MAX counts as
  STAGE_WEIGHT_MAX, so that the sum fits random_below. A step that is not a
  rules step can be a token step (4, see token_step_due). The token steps do
  not count in the turns of the rules steps. If one side has no
  step, the other side takes the step. Return -1 if neither side has one. */
static int pick_fuzz_stage(my_mutator_t *data) {

  bool     rules = data->rules_steps_pick < data->total_rules_mutation_steps;
  uint64_t weights[3] = {data->total_random_mutation_steps,
                         data->total_random_recursive_mutation_steps,
                         data->total_splicing_mutation_steps};
  uint64_t sum = 0;
  for (int i = 0; i < 3; ++i) {

    if (data->stage_weights_mode == STAGE_WEIGHTS_ADAPTIVE && weights[i])
      weights[i] = data->stage_weights.draw[i];
    if (weights[i] > STAGE_WEIGHT_MAX) weights[i] = STAGE_WEIGHT_MAX;
    sum += weights[i];

  }

  // The turns of the rules steps count only the steps that are not token
  // steps. With no token step, the turn is the step number.
  bool others = sum || data->total_token_mutation_steps;
  if (rules && (!others || (data->pick_step - data->token_steps_pick) % 2 == 0))
    return 0;
  bool token = token_step_due(data);
  ++data->other_steps_pick;
  if (token) return MUTATOR_STAGE_TOKEN;
  if (sum == 0) return -1;

  uint64_t r = random_below((uint32_t)sum);
  for (int i = 0; i < 3; ++i) {

    if (r < weights[i]) return i + 1;
    r -= weights[i];

  }

  return 3;

}

#ifdef FIXED_FUZZ_COUNT
// AFL++ runs this many fuzz steps in the pick, not the energy of the entry
uint32_t afl_custom_fuzz_count(my_mutator_t                          *data,
                               __attribute__((unused)) const uint8_t *buf,
                               __attribute__((unused)) size_t buf_size) {

  return grammar_mutator_fuzz_steps(data);

}

#endif

// AFL++ only checks that this symbol exists. It then does not load a second
// test case (`add_buf`) for each `afl_custom_fuzz` call. The mutator does not
// use `add_buf`, because the splicing mutation reads the chunk store.
void afl_custom_splice_optout(__attribute__((unused)) my_mutator_t *data) {

}

// The labels of the stages 0 to 4 in the file names of the found cases
static const char *const stage_labels[] = {

    "op:gm-rules", "op:gm-random", "op:gm-recursive", "op:gm-splice",
    "op:gm-token"};

// AFL++ adds the result to the name of a case that the last output found, in
// `queue/`, `crashes/`, or `hangs/`. Return NULL if there is no label. AFL++
// then uses its own text.
const char *afl_custom_describe(my_mutator_t *data,
                                size_t        max_description_len) {

  uint8_t stage = data->described_stage;
  if (stage >= sizeof(stage_labels) / sizeof(stage_labels[0]) ||
      max_description_len == 0)
    return NULL;

  size_t size = max_description_len < sizeof(data->description)
                    ? max_description_len
                    : sizeof(data->description);
  snprintf(data->description, size, "%s", stage_labels[stage]);
  return data->description;

}

// Fuzz the given test case several times, which is defined by the
// `custom_mutator_stage` in `afl-fuzz-one.c`
size_t afl_custom_fuzz(my_mutator_t *data, __attribute__((unused)) uint8_t *buf,
                       __attribute__((unused)) size_t   buf_size,
                       uint8_t                        **out_buf,
                       __attribute__((unused)) uint8_t *add_buf,
                       __attribute__((unused)) size_t   add_buf_size,
                       size_t                           max_size) {

  if (unlikely(data->stats))
    mutator_stats_tick(data->stats, parse_budget_now_ns());

  // Only an output that AFL++ runs sets the flag again
  data->status_pending = false;

  /* The last output (of this stage or of a failed trim step) gave no new entry
    (`afl_custom_queue_new_entry` did not take it). Drop it. The new output
    takes the place of a trim step in `out_edit`. */
  drop_output(data);
  data->trim_step_ready = false;

  // AFL++ sets the number of steps of a pick, so the first step of a pick sets
  // up the pick
  if (!data->pick_ready) grammar_mutator_fuzz_steps(data);

  tree_t *tree = data->tree_cur;
  if (unlikely(!tree)) {

    // The entry has no tree, and the mutation stages need one
    *out_buf = NULL;
    return 0;

  }

  // The clock of the pick starts at its first call. A later round of the
  // custom stage (mixed mode) does not start it again. After FUZZ_STEPS_MAX
  // steps, the pick has ended, so the clock is not read.
  bool steps_done =
      data->fuzz_steps_max && data->pick_step >= data->fuzz_steps_max;
  if (data->fuzz_pick_ms && !data->pick_limited && !steps_done) {

    uint64_t now = grammar_mutator_clock_ns();
    if (!data->pick_clock_started) {

      data->pick_clock_started = true;
      data->pick_start_ns = now;

    } else if (now - data->pick_start_ns >=

               (uint64_t)data->fuzz_pick_ms * 1000000u) {

      data->pick_limited = true;
      if (unlikely(data->stats))
        mutator_stats_count_pick_time_limit(data->stats);

    }

  }

  // After FUZZ_STEPS_MAX steps or FUZZ_PICK_MS ms, the pick gives no output
  int stage = data->pick_limited || steps_done ? -1 : pick_fuzz_stage(data);
  if (stage < 0) {

    *out_buf = NULL;
    return 0;

  }

  data->cur_fuzzing_stage = (uint8_t)stage;
  ++data->pick_step;
  tree_edit_t *edit = &data->out_edit;
  bool         ok = false;
  switch (stage) {

    case 0:
      // rules mutation
      ok = rules_mutation(tree, data->cur_rules_mutation_node,
                          data->cur_rules_mutation_rule_id, edit);
      break;
    case 1:
      // random mutation
      ok = random_mutation(tree, edit);
      break;
    case 2: {

      // random recursive mutation
      const unsigned RRM_GROWTH =
          10;  // Allow 2**RRM_GROWTH of bytes of expansion
      int failed_count = 8;
      do {

        if (failed_count-- <= 0) { break; }

        // Make sure that the mutation doesn't grow more than RRM_GROWTH bytes
        // per attempt! This is protecting against random_recursive_mutation's
        // ability to create MASSIVE growth in a short period of time by
        // duplicating big nodes.
        ok = random_recursive_mutation(tree, random_below(RRM_GROWTH + 1),
                                       1 << RRM_GROWTH, edit);

      } while (!ok);

      // If every attempt grew too much, the tree stays as it was.
      if (!ok) {

        tree_edit_clear(edit);
        ok = true;

      }

      break;

    }

    case 3:
      // splicing mutation
      ok = splicing_mutation(tree, edit);
      break;
    case MUTATOR_STAGE_TOKEN:
      // token mutation. The first token step of the pick finds the token
      // nodes. A tree with no candidate text gives no output.
      ++data->token_steps_pick;
      if (!data->token_list_ready)
        data->token_list_ready =
            data->cur_bytes_ok && token_list_build(&data->token_list, tree);
      if (!data->token_list_ready ||
          !token_mutation(tree, &data->token_list, edit)) {

        tree_edit_clear(edit);
        *out_buf = NULL;
        return 0;

      }

      ok = true;
      break;
    default:
      // pick_fuzz_stage gives no other value
      *out_buf = NULL;
      return 0;

  }

  if (!ok) {

    *out_buf = NULL;
    fprintf(stderr, "mutation error, empty tree (afl_custom_fuzz)\n");
    return 0;

  }

  // Keep the stage of this output for `afl_custom_describe`
  data->described_stage = data->cur_fuzzing_stage;

  // After a rules step, the entry has one more pair done. Move to the next
  // pair. Without one, the rules steps of the entry are done.
  if (stage == 0) {

    ++data->rules_steps_pick;
    if (data->rules_done_cur) ++*data->rules_done_cur;
    if (data->rules_steps_pick < data->total_rules_mutation_steps) {

      ++data->cur_rules_mutation_rule_id;
      if (!next_rules_mutation_pair(data)) {

        if (data->rules_done_cur) *data->rules_done_cur = data->rules_pairs_cur;
        data->total_rules_mutation_steps = data->rules_steps_pick;

      }

    }

  }

  // Write the output from byte ranges of the current tree and the new subtree.
  // The tree of the output is built only if AFL++ keeps the output.
  size_t mutated_size = 0;
  if (unlikely(!data->cur_bytes_ok ||
               !tree_edit_bytes(tree, edit, &data->fuzz_buf, &data->fuzz_size,
                                &mutated_size))) {

    *out_buf = NULL;
    fprintf(stderr,
            "custom mutator, cannot write the output (afl_custom_fuzz)\n");
    return 0;            /* afl-fuzz will very likely error out after this. */

  }

  /* Drop an output above `max_size` and an output that AFL++ ran before. For
    a size of 0, AFL++ does no run. */
  mutator_output_t result = MUTATOR_OUTPUT_RUN;
  if (mutated_size > max_size)
    result = MUTATOR_OUTPUT_BIG;
  else if (data->output_hashes &&
           !output_hashes_add(data->output_hashes,
                              output_hash(data->fuzz_buf, mutated_size)))
    result = MUTATOR_OUTPUT_DUP;
  if (unlikely(data->stats))
    mutator_stats_count_output(data->stats, data->described_stage, result);
  // The token outputs do not count for the adaptive weights
  if (data->stage_weights_mode == STAGE_WEIGHTS_ADAPTIVE &&
      data->described_stage != MUTATOR_STAGE_TOKEN &&
      stage_weights_count_output(&data->stage_weights, data->described_stage))
    set_stats_weights(data);
  if (result != MUTATOR_OUTPUT_RUN) {

    *out_buf = NULL;
    return 0;

  }

  // Keep the edit for `afl_custom_queue_new_entry`
  data->out_base = tree;
  data->out_is_trim = false;
  data->status_pending = true;
  *out_buf = data->fuzz_buf;
  return mutated_size;

}

/* Return the tree of the last output if the output gives the bytes of the
  file "fn", else NULL. Another AFL++ stage (for example cmplog or havoc) can
  find the entry, so check the bytes. The base tree did not change after the
  output, so the edit gives the bytes of the output again. */
static tree_t *output_tree_of_file(my_mutator_t *data, const char *fn) {

  uint8_t *bytes = NULL;
  size_t   size = 0, len = 0;
  tree_t  *tree = NULL;
  if (tree_edit_bytes(data->out_base, &data->out_edit, &bytes, &size, &len) &&
      file_has_bytes(fn, bytes, len))
    tree = tree_edit_apply(data->out_base, &data->out_edit);
  free(bytes);
  return tree;

}

// Save interesting mutated test cases
uint8_t afl_custom_queue_new_entry(my_mutator_t  *data,
                                   const uint8_t *filename_new_queue,
                                   __attribute__((unused))
                                   const uint8_t *filename_orig_queue) {

  /* AFL++ gives no original file name for an initial entry, for a find while
    no entry is current, and for a find in an IJON round (AFL++ 5.03c and
    later). So the code does not use it. The code never changes
    `data->tree_cur`, because the fuzz stage or the trim loop can still use it
    (issue #57). It loads the new entry into a separate tree. */
  const char *fn = (const char *)filename_new_queue;
  if (unlikely(data->stats))
    mutator_stats_tick(data->stats, parse_budget_now_ns());

  /* The last output of `afl_custom_fuzz` or of a failed trim step gives the
    tree of the new entry only if it gives the bytes of the queued file. Build
    its tree only then. */
  tree_t               *tree = NULL;
  mutator_tree_source_t source =
      data->out_is_trim ? MUTATOR_TREE_TRIM : MUTATOR_TREE_FUZZ;
  if (data->out_base) tree = output_tree_of_file(data, fn);
  drop_output(data);
  // A find of the last fuzz output counts for the stage of the output
  if (tree && source == MUTATOR_TREE_FUZZ &&
      data->stage_weights_mode == STAGE_WEIGHTS_ADAPTIVE)
    stage_weights_count_find(&data->stage_weights, data->described_stage);

  if (unlikely(!get_tree_fn(fn, data->new_tree_fn))) {

    tree_free(tree);
    return 0;

  }

  stats_open_from_tree_fn(data, data->new_tree_fn);

  if (tree) {

    if (data->new_tree_fn[0]) write_tree_to_file(tree, data->new_tree_fn);
    if (unlikely(data->stats))
      mutator_stats_count_own_tree(data->stats, source);

  } else {

    /* Read the tree file (for example of a seed), or parse the entry. The
      trees folder can hold a file with this name from an old run in the same
      output folder, so check its bytes. */
    tree =
        load_entry_tree(data, fn, data->new_tree_fn, true, MUTATOR_PARSE_NEW);
    if (unlikely(!tree)) return 0;

  }

  // Store all subtrees in the newly added tree
  chunk_store_add_tree(tree);
  tree_free(tree);

  // The queue file is not changed
  return 0;

}
