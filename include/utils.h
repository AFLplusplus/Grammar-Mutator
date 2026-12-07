#ifndef __UTILS_H__
#define __UTILS_H__

#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {

#endif

// File/directory operations
/**
 * This function first checks whether the given directory path exists. It will
 * create the directory, if the given path does not exist.
 * @param  path The directory path
 * @return      True, if the directory exists or is successfully created;
 *              otherwise, False.
 */
bool create_directory(const char *path);

/**
 * Remove the directory and all files and subdirectories under it. A symbolic
 * link under the directory is removed. The function does not enter it, so the
 * files of its target stay.
 * @param  path The directory path
 * @return      True, if everything is successfully removed; otherwise, False.
 */
bool remove_directory(const char *path);

/**
 * Read a whole file.
 * @param  path The file path
 * @param  len  Receives the number of bytes of the file
 * @return      The bytes of the file, with one NUL byte after them, or NULL
 *              with errno set. The caller frees the buffer.
 */
uint8_t *read_whole_file(const char *path, size_t *len);

// String operations
/**
 * This function is the same as `strstr` except it finds the LAST occurance
 * of the \p needle in the \p haystack instead of the FIRST.
 *
 * @param haystack The string in which to find the \p needle
 * @param needle   The substring to be found inside of \p haystack
 * @return         A pointer to the LAST substring location in the \p haystack,
 *                 or NULL if no match was found.
 *
 * @note This function breaks normal const rules and returns "non-const char *"
 * just because that's what strstr() does!
 */
char *strrstr(const char *haystack, const char *needle);

// Random number generators
/* 64bit arch MACRO */
#if (defined(__x86_64__) || defined(__arm64__) || defined(__aarch64__))
  #define WORD_SIZE_64 1
#endif /* (defined(__x86_64__) || defined(__arm64__) || defined(__aarch64__)) \
        */

#ifdef WORD_SIZE_64
  #define RANDOM_RETURN uint64_t
#else
  #define RANDOM_RETURN uint32_t
#endif                                                      /* WORD_SIZE_64 */

/**
 * This function sets the random seed for Romu random number generators
 * @param seed The random seed
 * @refitem    afl-performance.c from AFLplusplus/AFLplusplus
 *             https://github.com/AFLplusplus/AFLplusplus/blob/stable/src/afl-performance.c#L30-L39
 */
void random_set_seed(uint64_t seed);

/**
 * This function is a wrapper of Romu random number generators
 * @return  A random number
 * @refitem "Romu - Fine random number generators"
 *          https://www.romu-random.org
 */
RANDOM_RETURN random_next();

/**
 * This function generates a random number, ranging from [0, limit).
 * @param limit The maximum limit of the generated random number
 * @return      A random number that is smaller than `limit`
 * @refitem     afl-fuzz.h from AFLplusplus/AFLplusplus
 *              https://github.com/AFLplusplus/AFLplusplus/blob/stable/include/afl-fuzz.h#L1157-L1185
 */
uint32_t random_below(uint32_t limit);

// Hash operations

// Return the 64-bit hash (XXH3) of the bytes
uint64_t hash_bytes(const void *buf, size_t len);

// A set of 64-bit hashes, for example to find repeated test cases
typedef struct hash_set hash_set_t;

hash_set_t *hash_set_create(void);

void hash_set_free(hash_set_t *set);

// Add the hash to the set. Return false if the set already has it.
bool hash_set_add(hash_set_t *set, uint64_t hash);

size_t hash_set_size(const hash_set_t *set);

// Memory

// Return the heap in use of the process in KB, or -1 if it is not known. It
// is not known if the platform has no malloc statistics, or under Valgrind.
long heap_in_use_kb(void);

#ifdef __cplusplus

}

#endif

#endif
