#ifndef __TREE_FILE_FORMAT_H__
#define __TREE_FILE_FORMAT_H__

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

// The byte level of the tree file format 2. The writers of tree.c and
// flat_tree.c share these items, so that they give the same bytes.

// The mark at the start of a tree file of format 2 and later. A format 1 file
// starts with the type of the root, a small number, so it never has this mark.
static const uint8_t tree_file_mark[4] = {0x89, 'G', 'M', 'T'};

// The number of bytes of an unsigned LEB128 varint
static inline size_t varint_len(uint32_t v) {

  size_t n = 1;
  while (v >= 0x80) {

    v >>= 7;
    ++n;

  }

  return n;

}

static inline uint8_t *put_varint(uint8_t *p, uint32_t v) {

  while (v >= 0x80) {

    *p++ = (uint8_t)(v | 0x80);
    v >>= 7;

  }

  *p++ = (uint8_t)v;
  return p;

}

// Read an unsigned LEB128 varint of at most 5 bytes. Return false at the end of
// the data, and for a 6th byte or a value above 32 bits.
static inline bool get_varint(const uint8_t *buf, size_t len, size_t *pos,
                              uint32_t *out) {

  uint32_t v = 0;
  for (int i = 0; i < 5; ++i) {

    if (*pos >= len) return false;
    uint8_t b = buf[(*pos)++];
    if (i == 4 && b > 0x0F) return false;
    v |= (uint32_t)(b & 0x7F) << (7 * i);
    if (!(b & 0x80)) {

      *out = v;
      return true;

    }

  }

  return false;

}

#endif
