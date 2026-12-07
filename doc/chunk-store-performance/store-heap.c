/*
   The heap and the time of the chunk store adds alone.

   Usage: store-heap text|tree ROUNDS FILE...

   `text` parses each FILE as a test case. `tree` reads each FILE as a tree
   file. The program loads all trees first. Then it does ROUNDS rounds: start
   the store, add all trees, read the heap in use, and clear the store. It
   prints the time of each round. At the end, it prints one line:

   - trees: the number of trees
   - chunks: the number of chunks
   - store_bytes: the bytes that the store counts
   - heap_kb: the heap growth of the adds of the last round, in KiB
   - median_ms: the median time of the adds, in ms

   Releases 1.4.0 and 1.5.0 have no chunk_store_count() and no
   chunk_store_bytes(). For these releases, build with -DNO_STORE_COUNTS. The
   program then prints 0 for chunks and store_bytes. See
   doc/chunk-store-performance.md for the build commands.
*/

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "chunk_store.h"
#include "tree.h"
#include "utils.h"

static double now_ms(void) {

  struct timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return ts.tv_sec * 1e3 + ts.tv_nsec / 1e6;

}

static int cmp(const void *a, const void *b) {

  double x = *(const double *)a, y = *(const double *)b;
  return (x > y) - (x < y);

}

int main(int argc, char **argv) {

  if (argc < 4 || (strcmp(argv[1], "text") && strcmp(argv[1], "tree"))) {

    fprintf(stderr, "usage: %s text|tree ROUNDS FILE...\n", argv[0]);
    return 2;

  }

  int text = !strcmp(argv[1], "text");
  int rounds = atoi(argv[2]);
  if (rounds < 1) rounds = 1;

  tree_t **trees = calloc(argc, sizeof(*trees));
  double  *ms = calloc(rounds, sizeof(double));
  if (!trees || !ms) return 1;
  int n = 0;
  for (int a = 3; a < argc; ++a) {

    tree_t *t = text ? load_tree_from_test_case(argv[a])
                     : read_tree_from_file(argv[a]);
    if (t) trees[n++] = t;

  }

  size_t chunks = 0, bytes = 0;
  long   heap_kb = 0;
  for (int r = 0; r < rounds; ++r) {

    long heap0 = heap_in_use_kb();
    chunk_store_init();
    double t0 = now_ms();
    for (int i = 0; i < n; ++i)
      chunk_store_add_tree(trees[i]);
    ms[r] = now_ms() - t0;
#ifndef NO_STORE_COUNTS
    chunks = chunk_store_count();
    bytes = chunk_store_bytes();
#endif
    heap_kb = heap_in_use_kb() - heap0;
    chunk_store_clear();
    printf("round %d: %.1f ms\n", r + 1, ms[r]);

  }

  qsort(ms, rounds, sizeof(double), cmp);
  printf("trees %d chunks %zu store_bytes %zu heap_kb %ld median_ms %.1f\n", n,
         chunks, bytes, heap_kb, ms[rounds / 2]);
  return 0;

}
