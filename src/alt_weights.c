/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

 */

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "alt_weights.h"
#include "f1_c_fuzz.h"
#include "helpers.h"
#include "utils.h"

#define NUM_TYPES (sizeof(node_num_rules) / sizeof(node_num_rules[0]))

// The most warnings for keys that match nothing. One more line gives the
// number of the other keys.
#define UNKNOWN_WARNINGS_MAX 10

#define WARNING "[grammar mutator] warning: ALTERNATIVE_WEIGHTS: "

// The weights of the rules of each node type, or NULL for a node type without
// weights. `weights` is NULL if no node type has weights.
static double **weights = NULL;
// The number of rules of each node type with a weight above 0
static size_t *rules_on = NULL;

void alt_weights_clear(void) {

  if (weights) {

    for (size_t type = 0; type < NUM_TYPES; ++type)
      free(weights[type]);
    free(weights);

  }

  free(rules_on);
  weights = NULL;
  rules_on = NULL;

}

bool alt_weights_active(void) {

  return weights != NULL;

}

double alt_weights_get(uint32_t type, uint32_t rule) {

  if (likely(!weights) || type >= NUM_TYPES || !weights[type] ||
      rule >= node_num_rules[type])
    return 1.0;
  return weights[type][rule];

}

size_t alt_weights_rules_on(uint32_t type) {

  if (type >= NUM_TYPES) return 0;
  if (likely(!weights) || !weights[type]) return node_num_rules[type];
  return rules_on[type];

}

// A random number in [0, 1)
static double random_unit(void) {

#ifdef WORD_SIZE_64
  return (double)(random_next() >> 11) * 0x1.0p-53;
#else
  return (double)random_next() * 0x1.0p-32;
#endif

}

int alt_weights_pick(uint32_t type, int n) {

  const double *w =
      likely(!weights) || type >= NUM_TYPES ? NULL : weights[type];
  if (likely(!w) || n <= 1) return (int)random_below((uint32_t)n);

  double sum = 0;
  for (int i = 0; i < n; ++i)
    sum += w[i];
  if (!(sum > 0)) return (int)random_below((uint32_t)n);

  // A rule of weight 0 never takes the draw. The last rule above 0 takes the
  // draw if rounding leaves a rest.
  double r = random_unit() * sum;
  int    last = 0;
  for (int i = 0; i < n; ++i) {

    if (!(w[i] > 0)) continue;
    if (r < w[i]) return i;
    r -= w[i];
    last = i;

  }

  return last;

}

/* The JSON reader. It reads only the shape of a weight file: an object of
  objects of numbers. It decodes each string in place, into the bytes of the
  file buffer, because the decoded text is never longer than its source. */

typedef struct {

  char       *buf;  // the file, with a NUL byte after its end
  const char *p;    // the read position
  const char *end;
  const char *error;  // the first error, or NULL

} reader_t;

// One weight of the file: a nonterminal, the text of an alternative, and the
// weight. The texts point into the file buffer.
typedef struct {

  const char *name;
  size_t      name_len;
  const char *text;
  size_t      text_len;
  double      weight;

} entry_t;

static bool fail(reader_t *r, const char *error) {

  if (!r->error) r->error = error;
  return false;

}

static void skip_space(reader_t *r) {

  while (r->p < r->end &&
         (*r->p == ' ' || *r->p == '\t' || *r->p == '\n' || *r->p == '\r'))
    ++r->p;

}

static bool expect(reader_t *r, char c) {

  skip_space(r);
  if (r->p >= r->end || *r->p != c) return false;
  ++r->p;
  return true;

}

// Read four hex digits
static bool read_hex4(reader_t *r, uint32_t *out) {

  if (r->end - r->p < 4) return false;
  uint32_t v = 0;
  for (int i = 0; i < 4; ++i) {

    char c = r->p[i];
    v <<= 4;
    if (c >= '0' && c <= '9')
      v |= (uint32_t)(c - '0');
    else if (c >= 'a' && c <= 'f')
      v |= (uint32_t)(c - 'a' + 10);
    else if (c >= 'A' && c <= 'F')
      v |= (uint32_t)(c - 'A' + 10);
    else
      return false;

  }

  r->p += 4;
  *out = v;
  return true;

}

// Write a code point as UTF-8. A lone surrogate gets its three bytes, as
// Python writes it with "surrogatepass".
static char *put_utf8(char *w, uint32_t c) {

  if (c < 0x80) {

    *w++ = (char)c;

  } else if (c < 0x800) {

    *w++ = (char)(0xC0 | (c >> 6));
    *w++ = (char)(0x80 | (c & 0x3F));

  } else if (c < 0x10000) {

    *w++ = (char)(0xE0 | (c >> 12));
    *w++ = (char)(0x80 | ((c >> 6) & 0x3F));
    *w++ = (char)(0x80 | (c & 0x3F));

  } else {

    *w++ = (char)(0xF0 | (c >> 18));
    *w++ = (char)(0x80 | ((c >> 12) & 0x3F));
    *w++ = (char)(0x80 | ((c >> 6) & 0x3F));
    *w++ = (char)(0x80 | (c & 0x3F));

  }

  return w;

}

// Read a JSON string and decode it in place. On success, `*out` points to the
// decoded bytes and `*len` gets their number.
static bool read_string(reader_t *r, const char **out, size_t *len) {

  if (!expect(r, '"')) return fail(r, "a string must follow");
  char *start = r->buf + (r->p - r->buf) - 1;  // the decoded bytes go here
  char *w = start;
  while (true) {

    if (r->p >= r->end) return fail(r, "a string has no end");
    unsigned char c = (unsigned char)*r->p++;
    if (c == '"') break;
    if (c < 0x20) return fail(r, "a string has a control character");
    if (c != '\\') {

      *w++ = (char)c;
      continue;

    }

    if (r->p >= r->end) return fail(r, "a string has no end");
    char     e = *r->p++;
    uint32_t code;
    switch (e) {

      case '"':
      case '\\':
      case '/':
        *w++ = e;
        break;
      case 'b':
        *w++ = '\b';
        break;
      case 'f':
        *w++ = '\f';
        break;
      case 'n':
        *w++ = '\n';
        break;
      case 'r':
        *w++ = '\r';
        break;
      case 't':
        *w++ = '\t';
        break;
      case 'u':
        if (!read_hex4(r, &code)) return fail(r, "a \\u escape is not valid");
        // A high surrogate and a low surrogate give one code point
        if (code >= 0xD800 && code < 0xDC00 && r->end - r->p >= 6 &&
            r->p[0] == '\\' && r->p[1] == 'u') {

          const char *save = r->p;
          uint32_t    low;
          r->p += 2;
          if (read_hex4(r, &low) && low >= 0xDC00 && low < 0xE000)
            code = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00);
          else
            r->p = save;

        }

        w = put_utf8(w, code);
        break;
      default:
        return fail(r, "a string has an escape that is not valid");

    }

  }

  *out = start;
  *len = (size_t)(w - start);
  return true;

}

// Read a JSON number that is a weight from 0 to ALT_WEIGHT_MAX
static bool read_weight(reader_t *r, double *out) {

  skip_space(r);
  const char *s = r->p, *q = r->p;
  if (q < r->end && *q == '-') ++q;
  if (q >= r->end || *q < '0' || *q > '9')
    return fail(r, "a weight is not a number");
  if (*q == '0')
    ++q;
  else
    while (q < r->end && *q >= '0' && *q <= '9')
      ++q;
  if (q < r->end && *q == '.') {

    ++q;
    if (q >= r->end || *q < '0' || *q > '9')
      return fail(r, "a weight is not a number");
    while (q < r->end && *q >= '0' && *q <= '9')
      ++q;

  }

  if (q < r->end && (*q == 'e' || *q == 'E')) {

    ++q;
    if (q < r->end && (*q == '+' || *q == '-')) ++q;
    if (q >= r->end || *q < '0' || *q > '9')
      return fail(r, "a weight is not a number");
    while (q < r->end && *q >= '0' && *q <= '9')
      ++q;

  }

  // The file buffer ends with a NUL byte, so strtod stops in the buffer
  char  *stop = NULL;
  double v = strtod(s, &stop);
  if (stop != q) return fail(r, "a weight is not a number");
  if (!isfinite(v) || v < 0 || v > ALT_WEIGHT_MAX)
    return fail(r, "a weight is not a number from 0 to 1e9");
  r->p = q;
  *out = v;
  return true;

}

static bool add_entry(entry_t **entries, size_t *n, size_t *cap,
                      const entry_t *e) {

  if (*n == *cap) {

    size_t   new_cap = *cap ? *cap * 2 : 16;
    entry_t *p = realloc(*entries, new_cap * sizeof(entry_t));
    if (!p) return false;
    *entries = p;
    *cap = new_cap;

  }

  (*entries)[(*n)++] = *e;
  return true;

}

// Read the weight file in `r` into a list of entries
static bool read_file(reader_t *r, entry_t **entries, size_t *n) {

  size_t cap = 0;
  if (!expect(r, '{')) return fail(r, "the file is not a JSON object");
  if (!expect(r, '}')) {

    do {

      entry_t e;
      if (!read_string(r, &e.name, &e.name_len)) return false;
      if (!expect(r, ':')) return fail(r, "a colon must follow a key");
      if (!expect(r, '{'))
        return fail(r, "the value of a nonterminal is not a JSON object");
      if (expect(r, '}')) continue;
      do {

        if (!read_string(r, &e.text, &e.text_len)) return false;
        if (!expect(r, ':')) return fail(r, "a colon must follow a key");
        if (!read_weight(r, &e.weight)) return false;
        if (!add_entry(entries, n, &cap, &e)) return fail(r, "out of memory");

      } while (expect(r, ','));

      if (!expect(r, '}')) return fail(r, "a comma or a brace must follow");

    } while (expect(r, ','));

    if (!expect(r, '}')) return fail(r, "a comma or a brace must follow");

  }

  skip_space(r);
  if (r->p != r->end) return fail(r, "text follows the JSON object");
  return true;

}

// Read a whole file into a buffer with a NUL byte after its end
static char *read_whole_file(const char *path, size_t *len) {

  FILE *f = fopen(path, "rb");
  if (!f) return NULL;
  char  *buf = NULL;
  size_t size = 0, cap = 0;
  while (true) {

    if (cap - size < 4096) {

      cap = cap ? cap * 2 : 65536;
      char *p = realloc(buf, cap + 1);
      if (!p) {

        free(buf);
        fclose(f);
        return NULL;

      }

      buf = p;

    }

    size_t got = fread(buf + size, 1, cap - size, f);
    size += got;
    if (got == 0) break;

  }

  bool error = ferror(f);
  fclose(f);
  if (error) {

    free(buf);
    return NULL;

  }

  buf[size] = '\0';
  *len = size;
  return buf;

}

// Print a key in quotes, with an escape for each control character
static void print_key(const char *s, size_t len) {

  fputc('"', stderr);
  for (size_t i = 0; i < len; ++i) {

    unsigned char c = (unsigned char)s[i];
    if (c == '"' || c == '\\')
      fprintf(stderr, "\\%c", c);
    else if (c < 0x20 || c == 0x7F)
      fprintf(stderr, "\\u%04x", c);
    else
      fputc(c, stderr);

  }

  fputc('"', stderr);

}

static bool key_equal(const alt_text_t *key, const char *s, size_t len) {

  return key->len == len && memcmp(key->text, s, len) == 0;

}

// Find the node type of a nonterminal name. Return 0 if there is none.
static uint32_t find_type(const char *name, size_t len) {

  for (uint32_t type = 1; type < NUM_TYPES; ++type)
    if (key_equal(&node_type_keys[type], name, len)) return type;
  return 0;

}

// Give the weight of an entry to each rule with its text. Return false if no
// rule has the text, or if memory runs out (`*oom`).
static bool apply_entry(double **w, const entry_t *e, uint32_t type,
                        bool *oom) {

  bool found = false;
  for (uint32_t rule = 0; rule < node_num_rules[type]; ++rule) {

    if (!key_equal(&node_rule_texts[type][rule], e->text, e->text_len))
      continue;
    if (!w[type]) {

      w[type] = malloc(node_num_rules[type] * sizeof(double));
      if (!w[type]) {

        *oom = true;
        return true;

      }

      for (uint32_t i = 0; i < node_num_rules[type]; ++i)
        w[type][i] = 1.0;

    }

    w[type][rule] = e->weight;
    found = true;

  }

  return found;

}

// Warn about an entry that matches nothing. `type` is 0 if its nonterminal is
// not in the grammar.
static void warn_unknown(const entry_t *e, uint32_t type, size_t count) {

  if (count > UNKNOWN_WARNINGS_MAX) return;
  fprintf(stderr, WARNING);
  if (type) {

    fprintf(stderr, "the nonterminal ");
    print_key(e->name, e->name_len);
    fprintf(stderr, " has no alternative ");
    print_key(e->text, e->text_len);

  } else {

    fprintf(stderr, "the grammar has no nonterminal ");
    print_key(e->name, e->name_len);

  }

  fprintf(stderr, ". The mutator ignores this weight.\n");

}

bool alt_weights_load(const char *path, size_t *unknown) {

  alt_weights_clear();
  if (unknown) *unknown = 0;

  size_t len = 0;
  char  *buf = read_whole_file(path, &len);
  if (!buf) {

    fprintf(stderr, WARNING "cannot read %s. The mutator uses no weights.\n",
            path);
    return false;

  }

  reader_t r = {buf, buf, buf + len, NULL};
  entry_t *entries = NULL;
  size_t   n = 0;
  if (!read_file(&r, &entries, &n)) {

    fprintf(stderr,
            WARNING
            "%s is not a good weight file: %s (byte %zu). The mutator "
            "uses no weights.\n",
            path, r.error ? r.error : "unknown error", (size_t)(r.p - buf));
    free(entries);
    free(buf);
    return false;

  }

  double **w = calloc(NUM_TYPES, sizeof(double *));
  size_t  *on = calloc(NUM_TYPES, sizeof(size_t));
  bool     oom = !w || !on;
  size_t   misses = 0;
  for (size_t i = 0; i < n && !oom; ++i) {

    uint32_t type = find_type(entries[i].name, entries[i].name_len);
    if (type && apply_entry(w, &entries[i], type, &oom)) continue;
    warn_unknown(&entries[i], type, ++misses);

  }

  if (misses > UNKNOWN_WARNINGS_MAX)
    fprintf(stderr, WARNING "%zu more keys match nothing.\n",
            misses - UNKNOWN_WARNINGS_MAX);
  free(entries);
  free(buf);
  if (unknown) *unknown = misses;

  if (oom) {

    if (w)
      for (size_t type = 0; type < NUM_TYPES; ++type)
        free(w[type]);
    free(w);
    free(on);
    fprintf(stderr, WARNING "out of memory. The mutator uses no weights.\n");
    return false;

  }

  bool any = false;
  for (size_t type = 0; type < NUM_TYPES; ++type) {

    if (!w[type]) continue;
    any = true;
    for (size_t rule = 0; rule < node_num_rules[type]; ++rule)
      if (w[type][rule] > 0) ++on[type];

  }

  if (!any) {

    free(w);
    free(on);
    return true;

  }

  weights = w;
  rules_on = on;
  return true;

}

bool alt_weights_load_from_env(void) {

  alt_weights_clear();
  const char *path = getenv("ALTERNATIVE_WEIGHTS");
  if (!path || !*path) return true;
  return alt_weights_load(path, NULL);

}
