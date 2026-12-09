/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "token_texts.h"
#include "f1_c_fuzz.h"
#include "helpers.h"
#include "json_reader.h"
#include "utils.h"

#define NUM_TYPES (sizeof(node_num_rules) / sizeof(node_num_rules[0]))

#define MESSAGE "[grammar mutator] TOKEN_DICT: "

// The boundary numbers of a token with a text of digits
static const char *const numbers[TOKEN_NUMBERS] = {

    "0",
    "1",
    "127",
    "128",
    "255",
    "256",
    "32767",
    "32768",
    "65535",
    "65536",
    "2147483647",
    "2147483648",
    "4294967295",
    "4294967296",
    "9007199254740991",
    "9007199254740992",
    "18446744073709551615"};

// The dictionary: the texts of all types, in the order of their types and
// bytes, with no repeated text. The texts of the type `t` are the entries
// from dict_first[t] to dict_first[t + 1]. They point into dict_buf. NULL
// arrays mean no dictionary.
static char         *dict_buf = NULL;
static token_text_t *dict_texts = NULL;
static uint32_t     *dict_first = NULL;
// The share of TOKEN_DICT_PERCENT
static uint32_t gen_percent = TOKEN_DICT_PERCENT_DEFAULT;

bool token_keys_exist(void) {

  for (size_t type = 1; type < NUM_TYPES; ++type)
    if (node_type_is_token[type]) return true;
  return false;

}

void token_dict_clear(void) {

  free(dict_buf);
  free(dict_texts);
  free(dict_first);
  dict_buf = NULL;
  dict_texts = NULL;
  dict_first = NULL;

}

uint32_t token_dict_count(uint32_t type) {

  if (likely(!dict_first) || type >= NUM_TYPES) return 0;
  return dict_first[type + 1] - dict_first[type];

}

token_text_t token_dict_text(uint32_t type, uint32_t i) {

  return dict_texts[dict_first[type] + i];

}

void token_dict_set_percent(uint32_t percent) {

  gen_percent = percent < 100 ? percent : 100;

}

// Compare two texts by their bytes; a text before a longer text with the
// same start
static int text_cmp(const uint8_t *a, uint32_t a_len, const uint8_t *b,
                    uint32_t b_len) {

  int c = memcmp(a, b, a_len < b_len ? a_len : b_len);
  if (c) return c;
  return a_len < b_len ? -1 : a_len > b_len;

}

// One text of the file, with the node type of its key
typedef struct {

  uint32_t     type;
  token_text_t text;

} dict_entry_t;

static int dict_entry_cmp(const void *pa, const void *pb) {

  const dict_entry_t *a = pa, *b = pb;
  if (a->type != b->type) return a->type < b->type ? -1 : 1;
  return text_cmp(a->text.text, a->text.len, b->text.text, b->text.len);

}

// Find the token type of a key. Return 0 if no token key has the name.
static uint32_t find_token_type(const char *name, size_t len) {

  for (uint32_t type = 1; type < NUM_TYPES; ++type)
    if (node_type_is_token[type] && node_type_keys[type].len == len &&
        memcmp(node_type_keys[type].text, name, len) == 0)
      return type;
  return 0;

}

// Read the dictionary in `r` into `entries`. On an error, set `*key` and
// `*key_len` to the key of a bad key, or leave them.
static bool read_dict(json_reader_t *r, dict_entry_t **entries, size_t *n,
                      size_t *cap, const char **key, size_t *key_len) {

  if (!json_expect(r, '{'))
    return json_fail(r, "the file is not a JSON object");
  if (!json_expect(r, '}')) {

    do {

      const char *name;
      size_t      name_len;
      if (!json_read_string(r, &name, &name_len)) return false;
      uint32_t type = find_token_type(name, name_len);
      if (!type) {

        *key = name;
        *key_len = name_len;
        return json_fail(r, "the grammar has no token type");

      }

      if (!json_expect(r, ':'))
        return json_fail(r, "a colon must follow a key");
      if (!json_expect(r, '['))
        return json_fail(r, "the value of a token type is not a JSON list");
      if (!json_expect(r, ']')) {

        do {

          dict_entry_t e = {type, {NULL, 0}};
          const char  *text;
          size_t       len;
          if (!json_read_string(r, &text, &len)) return false;
          if (len == 0) return json_fail(r, "a text has 0 bytes");
          if (len > TOKEN_TEXT_MAX)
            return json_fail(r, "a text has more than 256 bytes");
          e.text.text = (const uint8_t *)text;
          e.text.len = (uint32_t)len;
          dict_entry_t *grown =
              json_grow(*entries, cap, *n, sizeof(dict_entry_t));
          if (!grown) return json_fail(r, "out of memory");
          *entries = grown;
          (*entries)[(*n)++] = e;

        } while (json_expect(r, ','));

        if (!json_expect(r, ']'))
          return json_fail(r, "a comma or a bracket must follow");

      }

    } while (json_expect(r, ','));

    if (!json_expect(r, '}'))
      return json_fail(r, "a comma or a brace must follow");

  }

  json_skip_space(r);
  if (r->p != r->end) return json_fail(r, "text follows the JSON object");
  return true;

}

bool token_dict_load(const char *path) {

  token_dict_clear();
  size_t len = 0;
  char  *buf = (char *)read_whole_file(path, &len);
  if (!buf) {

    fprintf(stderr, MESSAGE "cannot read %s. The mutator stops.\n", path);
    return false;

  }

  json_reader_t r = {buf, buf, buf + len, NULL};
  dict_entry_t *entries = NULL;
  size_t        n = 0, cap = 0;
  const char   *key = NULL;
  size_t        key_len = 0;
  if (!read_dict(&r, &entries, &n, &cap, &key, &key_len)) {

    if (key)
      fprintf(stderr,
              MESSAGE
              "%s is not a good dictionary: %s \"%.*s\" (byte %zu). "
              "The mutator stops.\n",
              path, r.error, (int)key_len, key, (size_t)(r.p - buf));
    else
      fprintf(stderr,
              MESSAGE
              "%s is not a good dictionary: %s (byte %zu). The "
              "mutator stops.\n",
              path, r.error ? r.error : "unknown error", (size_t)(r.p - buf));
    free(entries);
    free(buf);
    return false;

  }

  // Sort the texts, and remove the repeated texts
  if (n) qsort(entries, n, sizeof(dict_entry_t), dict_entry_cmp);
  dict_texts = malloc((n ? n : 1) * sizeof(token_text_t));
  dict_first = calloc(NUM_TYPES + 1, sizeof(uint32_t));
  if (!dict_texts || !dict_first) {

    fprintf(stderr, MESSAGE "out of memory. The mutator stops.\n");
    free(entries);
    free(buf);
    token_dict_clear();
    return false;

  }

  uint32_t kept = 0;
  for (size_t i = 0; i < n; ++i) {

    if (i && !dict_entry_cmp(&entries[i - 1], &entries[i])) continue;
    dict_texts[kept++] = entries[i].text;
    ++dict_first[entries[i].type + 1];

  }

  for (size_t type = 1; type <= NUM_TYPES; ++type)
    dict_first[type] += dict_first[type - 1];
  free(entries);
  dict_buf = buf;
  return true;

}

bool token_texts_load_from_env(size_t *steps, uint32_t percent) {

  token_dict_clear();
  const char *path = getenv("TOKEN_DICT");
  if (!token_keys_exist()) {

    const char *share = getenv("TOKEN_DICT_PERCENT");
    const char *count = getenv("TOKEN_MUTATION_STEPS");
    if ((path && *path) || *steps || (share && *share) || (count && *count))
      fprintf(stderr,
              "[grammar mutator] warning: the grammar has no token types. The "
              "mutator ignores TOKEN_DICT, TOKEN_MUTATION_STEPS, and "
              "TOKEN_DICT_PERCENT.\n");
    *steps = 0;
    return true;

  }

  token_dict_set_percent(percent);
  if (!path || !*path) return true;
  return token_dict_load(path);

}

bool token_dict_gen_on(void) {

  return dict_first && dict_first[NUM_TYPES] && gen_percent;

}

uint32_t token_node_add(ftree_t *t, uint32_t parent, uint32_t type,
                        token_text_t text) {

  uint32_t node = ftree_open(t, parent, type, RULE_ID_UNKNOWN);
  if (node == FT_NONE) return FT_NONE;
  if (ftree_leaf(t, node, 0, 0, text.text, text.len) == FT_NONE) return FT_NONE;
  ftree_close(t, node);
  return node;

}

uint32_t token_dict_gen_hook(ftree_t *t, uint32_t parent, uint32_t type,
                             int *consumed) {

  uint32_t n = token_dict_count(type);
  if (!n) return FT_NONE;
  if (gen_percent < 100 && random_below(100) >= gen_percent) return FT_NONE;
  token_text_t text = token_dict_text(type, random_below(n));
  uint32_t     node = token_node_add(t, parent, type, text);
  if (node != FT_NONE) *consumed = (int)text.len;
  return node;

}

void token_list_init(token_list_t *l) {

  memset(l, 0, sizeof(*l));

}

void token_list_free(token_list_t *l) {

  free(l->entries);
  free(l->runs);
  free(l->picks);
  token_list_init(l);

}

// The bytes of the tree for the sort of the entries (qsort has no context)
static const uint8_t *sort_bytes;

static int entry_cmp(const void *pa, const void *pb) {

  const token_entry_t *a = pa, *b = pb;
  if (a->type != b->type) return a->type < b->type ? -1 : 1;
  int c = text_cmp(sort_bytes + a->off, a->len, sort_bytes + b->off, b->len);
  if (c) return c;
  return a->node < b->node ? -1 : a->node > b->node;

}

static token_text_t entry_text(const token_list_t *l, uint32_t e) {

  token_text_t text = {l->bytes + l->entries[e].off, l->entries[e].len};
  return text;

}

static bool is_digits(token_text_t text) {

  if (!text.len) return false;
  for (uint32_t i = 0; i < text.len; ++i)
    if (text.text[i] < '0' || text.text[i] > '9') return false;
  return true;

}

// The index of `text` in the dictionary texts of `type`, or UINT32_MAX
static uint32_t dict_index(uint32_t type, token_text_t text) {

  uint32_t lo = 0, hi = token_dict_count(type);
  while (lo < hi) {

    uint32_t     mid = lo + (hi - lo) / 2;
    token_text_t d = token_dict_text(type, mid);
    int          c = text_cmp(d.text, d.len, text.text, text.len);
    if (!c) return mid;
    if (c < 0)
      lo = mid + 1;
    else
      hi = mid;

  }

  return UINT32_MAX;

}

// The index of `text` in the boundary numbers, or UINT32_MAX
static uint32_t number_index(token_text_t text) {

  for (uint32_t i = 0; i < TOKEN_NUMBERS; ++i)
    if (strlen(numbers[i]) == text.len &&
        memcmp(numbers[i], text.text, text.len) == 0)
      return i;
  return UINT32_MAX;

}

void token_candidate_counts(const token_list_t *l, uint32_t e,
                            uint32_t counts[TOKEN_SOURCES]) {

  const token_entry_t *entry = &l->entries[e];
  token_text_t         text = entry_text(l, e);
  counts[TOKEN_SOURCE_DICT] = token_dict_count(entry->type) -
                              (dict_index(entry->type, text) != UINT32_MAX);
  counts[TOKEN_SOURCE_TREE] = entry->type_runs - 1;
  counts[TOKEN_SOURCE_NUMBER] =
      is_digits(text) ? TOKEN_NUMBERS - (number_index(text) != UINT32_MAX) : 0;

}

token_text_t token_candidate(const token_list_t *l, uint32_t e, int source,
                             uint32_t k) {

  const token_entry_t *entry = &l->entries[e];
  token_text_t         text = entry_text(l, e);
  // Skip the text of the entry: the candidate k is the item k of the source,
  // or the item k + 1 at or after the text of the entry
  if (source == TOKEN_SOURCE_DICT) {

    if (k >= dict_index(entry->type, text)) ++k;
    return token_dict_text(entry->type, k);

  }

  if (source == TOKEN_SOURCE_TREE) {

    if (k >= entry->run - entry->first_run) ++k;
    return entry_text(l, l->runs[entry->first_run + k]);

  }

  if (k >= number_index(text)) ++k;
  token_text_t number = {(const uint8_t *)numbers[k],
                         (uint32_t)strlen(numbers[k])};
  return number;

}

bool token_list_build(token_list_t *l, const tree_t *tree) {

  const ftree_t *t = &tree->ft;
  l->bytes = tree->data_buf;
  l->n = l->n_runs = l->n_picks = 0;
  for (uint32_t i = 0; i < t->n;) {

    const fnode_t *f = &t->nodes[i];
    if (!f->type || !node_type_is_token[f->type]) {

      ++i;
      continue;

    }

    token_entry_t *grown =
        json_grow(l->entries, &l->cap, l->n, sizeof(token_entry_t));
    if (!grown) goto oom;
    l->entries = grown;
    uint32_t end =
        i + f->size < t->n ? t->nodes[i + f->size].byte_off : tree->data_len;
    token_entry_t e = {i, f->type, f->byte_off, end - f->byte_off, 0, 0, 0};
    l->entries[l->n++] = e;
    i += f->size;

  }

  if (l->n) {

    sort_bytes = l->bytes;
    qsort(l->entries, l->n, sizeof(token_entry_t), entry_cmp);

  }

  // The runs, and the runs of the type of each entry
  uint32_t type_start = 0;
  for (uint32_t e = 0; e < l->n; ++e) {

    token_entry_t *entry = &l->entries[e];
    if (e && entry->type != l->entries[e - 1].type) type_start = l->n_runs;
    token_text_t text = entry_text(l, e), last;
    if (e) last = entry_text(l, l->runs[l->n_runs - 1]);
    if (!e || entry->type != l->entries[e - 1].type ||
        text_cmp(text.text, text.len, last.text, last.len)) {

      uint32_t *runs =
          json_grow(l->runs, &l->cap_runs, l->n_runs, sizeof(uint32_t));
      if (!runs) goto oom;
      l->runs = runs;
      l->runs[l->n_runs++] = e;

    }

    entry->run = l->n_runs - 1;
    entry->first_run = type_start;

  }

  // The number of runs of each type: the last entry of a type has the last
  // run of the type
  for (uint32_t e = l->n; e-- > 0;) {

    token_entry_t *entry = &l->entries[e];
    if (e + 1 < l->n && l->entries[e + 1].type == entry->type)
      entry->type_runs = l->entries[e + 1].type_runs;
    else
      entry->type_runs = entry->run - entry->first_run + 1;

  }

  // The entries with a candidate
  for (uint32_t e = 0; e < l->n; ++e) {

    uint32_t counts[TOKEN_SOURCES];
    token_candidate_counts(l, e, counts);
    if (!counts[0] && !counts[1] && !counts[2]) continue;
    uint32_t *picks =
        json_grow(l->picks, &l->cap_picks, l->n_picks, sizeof(uint32_t));
    if (!picks) goto oom;
    l->picks = picks;
    l->picks[l->n_picks++] = e;

  }

  return true;

oom:
  l->n = l->n_runs = l->n_picks = 0;
  return false;

}
