#ifndef __JSON_READER_H__
#define __JSON_READER_H__

#include <stdbool.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {

#endif

/*
  A small JSON reader for the setting files of the mutator (the weight file of
  ALTERNATIVE_WEIGHTS and the dictionary of TOKEN_DICT). Each file reader
  reads the shape of its file with these functions. The reader decodes each
  string in place, into the bytes of the file buffer, because the decoded text
  is never longer than its source.
*/

typedef struct {

  char       *buf;  // the file, with a NUL byte after its end
  const char *p;    // the read position
  const char *end;
  const char *error;  // the first error, or NULL

} json_reader_t;

// Keep the first error. Return false.
bool json_fail(json_reader_t *r, const char *error);

// Move the read position past the JSON white space
void json_skip_space(json_reader_t *r);

// Skip the white space. Then read the character `c` and return true, or
// return false and do not move.
bool json_expect(json_reader_t *r, char c);

// Read a JSON string and decode it in place. On success, `*out` points to the
// decoded bytes and `*len` gets their number. A lone surrogate gets its three
// UTF-8 bytes, as Python writes it with "surrogatepass".
bool json_read_string(json_reader_t *r, const char **out, size_t *len);

// Make room for one more item in a list of `n` items. Return the list, or
// NULL if memory runs out. The old list then stays.
void *json_grow(void *items, size_t *cap, size_t n, size_t size);

#ifdef __cplusplus

}

#endif

#endif
