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
#include "json_reader.h"
#include "f1_c_fuzz.h"
#include "helpers.h"
#include "utils.h"

#define NUM_TYPES (sizeof(node_num_rules) / sizeof(node_num_rules[0]))

// The most warnings about keys (keys that match nothing, and repeated keys).
// One more line gives the number of the other warnings.
#define KEY_WARNINGS_MAX 10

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

/* The weight file reader. It reads only the shape of a weight file: an object
  of objects of numbers (json_reader.h reads the strings). */

// One weight of the file: the text of an alternative and its weight. The
// text points into the file buffer.
typedef struct {

  const char *text;
  size_t      text_len;
  double      weight;

} entry_t;

// One object of a nonterminal in the file, with its weights (`count` entries
// from `first`). The name points into the file buffer.
typedef struct {

  const char *name;
  size_t      name_len;
  size_t      first;
  size_t      count;

} object_t;

// The objects and the weights of a weight file
typedef struct {

  object_t *objects;
  size_t    n_objects, cap_objects;
  entry_t  *entries;
  size_t    n_entries, cap_entries;

} file_t;

// Read a JSON number that is a weight from 0 to ALT_WEIGHT_MAX
static bool read_weight(json_reader_t *r, double *out) {

  json_skip_space(r);
  const char *s = r->p, *q = r->p;
  if (q < r->end && *q == '-') ++q;
  if (q >= r->end || *q < '0' || *q > '9')
    return json_fail(r, "a weight is not a number");
  if (*q == '0')
    ++q;
  else
    while (q < r->end && *q >= '0' && *q <= '9')
      ++q;
  if (q < r->end && *q == '.') {

    ++q;
    if (q >= r->end || *q < '0' || *q > '9')
      return json_fail(r, "a weight is not a number");
    while (q < r->end && *q >= '0' && *q <= '9')
      ++q;

  }

  if (q < r->end && (*q == 'e' || *q == 'E')) {

    ++q;
    if (q < r->end && (*q == '+' || *q == '-')) ++q;
    if (q >= r->end || *q < '0' || *q > '9')
      return json_fail(r, "a weight is not a number");
    while (q < r->end && *q >= '0' && *q <= '9')
      ++q;

  }

  // The file buffer ends with a NUL byte, so strtod stops in the buffer
  char  *stop = NULL;
  double v = strtod(s, &stop);
  if (stop != q) return json_fail(r, "a weight is not a number");
  if (!isfinite(v) || v < 0 || v > ALT_WEIGHT_MAX)
    return json_fail(r, "a weight is not a number from 0 to 1e9");
  r->p = q;
  *out = v;
  return true;

}

// Read the weight file in `r` into the objects and entries of `f`
static bool read_file(json_reader_t *r, file_t *f) {

  if (!json_expect(r, '{'))
    return json_fail(r, "the file is not a JSON object");
  if (!json_expect(r, '}')) {

    do {

      object_t o;
      if (!json_read_string(r, &o.name, &o.name_len)) return false;
      if (!json_expect(r, ':'))
        return json_fail(r, "a colon must follow a key");
      if (!json_expect(r, '{'))
        return json_fail(r, "the value of a nonterminal is not a JSON object");
      o.first = f->n_entries;
      if (!json_expect(r, '}')) {

        do {

          entry_t e;
          if (!json_read_string(r, &e.text, &e.text_len)) return false;
          if (!json_expect(r, ':'))
            return json_fail(r, "a colon must follow a key");
          if (!read_weight(r, &e.weight)) return false;
          entry_t *entries = json_grow(f->entries, &f->cap_entries,
                                       f->n_entries, sizeof(entry_t));
          if (!entries) return json_fail(r, "out of memory");
          f->entries = entries;
          f->entries[f->n_entries++] = e;

        } while (json_expect(r, ','));

        if (!json_expect(r, '}'))
          return json_fail(r, "a comma or a brace must follow");

      }

      o.count = f->n_entries - o.first;
      object_t *objects = json_grow(f->objects, &f->cap_objects, f->n_objects,
                                    sizeof(object_t));
      if (!objects) return json_fail(r, "out of memory");
      f->objects = objects;
      f->objects[f->n_objects++] = o;

    } while (json_expect(r, ','));

    if (!json_expect(r, '}'))
      return json_fail(r, "a comma or a brace must follow");

  }

  json_skip_space(r);
  if (r->p != r->end) return json_fail(r, "text follows the JSON object");
  return true;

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

static bool bytes_equal(const char *a, size_t a_len, const char *b,
                        size_t b_len) {

  return a_len == b_len && memcmp(a, b, a_len) == 0;

}

static bool key_equal(const alt_text_t *key, const char *s, size_t len) {

  return bytes_equal(key->text, key->len, s, len);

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

// Print the warning number `count` about a key: `before`, the name of the
// object, then `middle` and the text of the entry (if `e` is not NULL), and
// `after`. After KEY_WARNINGS_MAX warnings, print nothing.
static void warn_key(size_t count, const char *before, const object_t *o,
                     const char *middle, const entry_t *e, const char *after) {

  if (count > KEY_WARNINGS_MAX) return;
  fprintf(stderr, WARNING "%s", before);
  print_key(o->name, o->name_len);
  if (e) {

    fprintf(stderr, "%s", middle);
    print_key(e->text, e->text_len);

  }

  fprintf(stderr, "%s\n", after);

}

// Apply the weights of one object to `w`. Warn about a repeated key and about
// a key that matches nothing. Return the number of keys that match nothing.
static size_t apply_object(double **w, const file_t *f, size_t i,
                           size_t *warnings, bool *oom) {

  const object_t *o = &f->objects[i];
  for (size_t j = 0; j < i; ++j) {

    if (!bytes_equal(f->objects[j].name, f->objects[j].name_len, o->name,
                     o->name_len))
      continue;
    warn_key(++*warnings, "the file lists the nonterminal ", o, NULL, NULL,
             " more than once. The mutator reads each of its objects.");
    break;

  }

  uint32_t type = find_type(o->name, o->name_len);
  if (!type) {

    warn_key(++*warnings, "the grammar has no nonterminal ", o, NULL, NULL,
             ". The mutator ignores its weights.");
    return 1;

  }

  size_t misses = 0;
  for (size_t k = o->first; k < o->first + o->count && !*oom; ++k) {

    const entry_t *e = &f->entries[k];
    for (size_t m = o->first; m < k; ++m) {

      if (!bytes_equal(f->entries[m].text, f->entries[m].text_len, e->text,
                       e->text_len))
        continue;
      warn_key(++*warnings, "the nonterminal ", o, " lists the alternative ", e,
               " more than once. The mutator uses the last weight.");
      break;

    }

    if (apply_entry(w, e, type, oom)) continue;
    ++misses;
    warn_key(++*warnings, "the nonterminal ", o, " has no alternative ", e,
             ". The mutator ignores this weight.");

  }

  return misses;

}

bool alt_weights_load(const char *path, size_t *unknown) {

  alt_weights_clear();
  if (unknown) *unknown = 0;

  // The reader puts a NUL byte after the end, which read_weight needs
  size_t len = 0;
  char  *buf = (char *)read_whole_file(path, &len);
  if (!buf) {

    fprintf(stderr, WARNING "cannot read %s. The mutator uses no weights.\n",
            path);
    return false;

  }

  json_reader_t r = {buf, buf, buf + len, NULL};
  file_t        f = {NULL, 0, 0, NULL, 0, 0};
  if (!read_file(&r, &f)) {

    fprintf(stderr,
            WARNING
            "%s is not a good weight file: %s (byte %zu). The mutator "
            "uses no weights.\n",
            path, r.error ? r.error : "unknown error", (size_t)(r.p - buf));
    free(f.objects);
    free(f.entries);
    free(buf);
    return false;

  }

  double **w = calloc(NUM_TYPES, sizeof(double *));
  size_t  *on = calloc(NUM_TYPES, sizeof(size_t));
  bool     oom = !w || !on;
  size_t   misses = 0, warnings = 0;
  for (size_t i = 0; i < f.n_objects && !oom; ++i)
    misses += apply_object(w, &f, i, &warnings, &oom);

  if (warnings > KEY_WARNINGS_MAX)
    fprintf(stderr, WARNING "%zu more keys give a warning.\n",
            warnings - KEY_WARNINGS_MAX);
  free(f.objects);
  free(f.entries);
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
