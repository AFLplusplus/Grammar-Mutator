/*
   The V8 intrinsics of the seeds, for the V8 status harness (v8-status.cc).

   The seed tool writes each V8 intrinsic call `%Name(` of the test suites as
   `__v8native("Name")(` (grammar_mutator.seeds.javascript), so that the
   grammar can parse it and the other engines can run it: shims.js makes
   __v8native a function that does nothing. gm_rewrite_natives gives each
   exact call `__v8native("Name")(` its intrinsic form `%Name(` back, so that
   V8 runs the intrinsic.

   Only the exact form changes: a name of letters, digits, `_`, and `$` that
   does not start with a digit, right after `__v8native("`, and `")(` right
   after the name. `__v8native` must not come after a name character, a
   `.`, a `#` (a private name), or a byte that is not ASCII (a part of a
   name). Other uses (a mutated argument, no call) stay the no-op of
   shims.js.

   The scan does not skip string literals or comments. A call at the start
   of a line after an expression with no `;` changes its meaning: the
   automatic semicolon does not come before `%`, so `a\n%Name(f)` is the
   modulo `a % Name(f)`. The test suites put a `;` there, and a mutated input
   can give a syntax error or another value, as any mutation can.

 */

#ifndef GM_V8_NATIVES_H
#define GM_V8_NATIVES_H

#include <stddef.h>
#include <string.h>

static int gm_native_name_char(char c, int first) {

  if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_' ||
      c == '$')
    return 1;
  return !first && c >= '0' && c <= '9';

}

/* Rewrite the LEN bytes of SRC in place and return the new length (the
   rewrite only makes the text shorter). */
static size_t gm_rewrite_natives(char *src, size_t len) {

  static const char prefix[] = "__v8native(\"";
  const size_t      prefix_len = sizeof(prefix) - 1;
  size_t            in = 0, out = 0;

  while (in < len) {

    if (len - in > prefix_len && memcmp(src + in, prefix, prefix_len) == 0 &&
        (in == 0 || (!gm_native_name_char(src[in - 1], 0) &&
                     src[in - 1] != '.' && src[in - 1] != '#' &&
                     (unsigned char)src[in - 1] < 0x80))) {

      size_t name = in + prefix_len, end = name;
      while (end < len && gm_native_name_char(src[end], end == name))
        ++end;
      if (end > name && len - end >= 3 && memcmp(src + end, "\")(", 3) == 0) {

        src[out++] = '%';
        memmove(src + out, src + name, end - name);
        out += end - name;
        src[out++] = '(';
        in = end + 3;
        continue;

      }

    }

    src[out++] = src[in++];

  }

  return out;

}

#endif
