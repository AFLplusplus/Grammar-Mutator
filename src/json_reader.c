/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

 */

#include <stdint.h>
#include <stdlib.h>

#include "json_reader.h"

bool json_fail(json_reader_t *r, const char *error) {

  if (!r->error) r->error = error;
  return false;

}

void json_skip_space(json_reader_t *r) {

  while (r->p < r->end &&
         (*r->p == ' ' || *r->p == '\t' || *r->p == '\n' || *r->p == '\r'))
    ++r->p;

}

bool json_expect(json_reader_t *r, char c) {

  json_skip_space(r);
  if (r->p >= r->end || *r->p != c) return false;
  ++r->p;
  return true;

}

// Read four hex digits
static bool read_hex4(json_reader_t *r, uint32_t *out) {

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

bool json_read_string(json_reader_t *r, const char **out, size_t *len) {

  if (!json_expect(r, '"')) return json_fail(r, "a string must follow");
  char *start = r->buf + (r->p - r->buf) - 1;  // the decoded bytes go here
  char *w = start;
  while (true) {

    if (r->p >= r->end) return json_fail(r, "a string has no end");
    unsigned char c = (unsigned char)*r->p++;
    if (c == '"') break;
    if (c < 0x20) return json_fail(r, "a string has a control character");
    if (c != '\\') {

      *w++ = (char)c;
      continue;

    }

    if (r->p >= r->end) return json_fail(r, "a string has no end");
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
        if (!read_hex4(r, &code))
          return json_fail(r, "a \\u escape is not valid");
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
        return json_fail(r, "a string has an escape that is not valid");

    }

  }

  *out = start;
  *len = (size_t)(w - start);
  return true;

}

void *json_grow(void *items, size_t *cap, size_t n, size_t size) {

  if (n < *cap) return items;
  size_t new_cap = *cap ? *cap * 2 : 16;
  void  *p = realloc(items, new_cap * size);
  if (p) *cap = new_cap;
  return p;

}
