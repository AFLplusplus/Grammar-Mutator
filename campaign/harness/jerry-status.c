/*
   A sample harness for JerryScript v3.0.0 that reports the run status to the
   grammar mutator (see "Harness Status" in the README of the mutator).

   Usage: jerry-status FILE...

   The harness runs the files in order, as the `jerry` shell does, with the
   same global functions (assert, gc, print, sourceName, createRealm) and the
   same handler for rejected promises. It reports on the last file:

   - a parse exception of the last file: GM_RESULT_SYNTAX;
   - an exception of the run of the last file, or of a job after it:
     GM_RESULT_ERROR;
   - an exception of an earlier file: GM_RESULT_OTHER;
   - else GM_RESULT_OK.

   `error` is the jerry_error_t value of the exception (JERRY_ERROR_NONE for a
   thrown value that is not an error object). `stop` is a byte offset in the
   last file: the location in the message of a parse error, or the location of
   the last throw in the last file. JerryScript keeps few locations for the
   run, so the location of a throw can be in an earlier statement on the same
   line (in top-level code, it can be on an earlier line). The exit
   code is that of `jerry`: 1 for an unhandled exception, else 0.

   Build JerryScript with --line-info=on --vm-throw=on --error-messages=on,
   and link libjerry-core, libjerry-ext, libjerry-port, and libm.

 */

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "jerryscript.h"
#include "jerryscript-ext/handlers.h"
#include "jerryscript-ext/print.h"
#include "jerryscript-ext/properties.h"

#include "grammar_mutator_status.h"

// The bytes of the file that runs now
static const uint8_t *cur_src;
static size_t         cur_len;
static const char    *cur_name;

// The location of the last throw in the file that runs now, 0 if none
static uint32_t throw_line, throw_column;

// Read a whole file. Return NULL if it cannot be read.
static uint8_t *read_file(const char *path, size_t *len) {

  FILE *f = fopen(path, "rb");
  if (!f) return NULL;
  size_t   cap = 4096, n = 0;
  uint8_t *buf = malloc(cap);
  while (buf) {

    n += fread(buf + n, 1, cap - n, f);
    if (n < cap) break;
    uint8_t *more = realloc(buf, cap * 2);
    if (!more) {

      free(buf);
      buf = NULL;
      break;

    }

    buf = more;
    cap *= 2;

  }

  if (buf && ferror(f)) {

    free(buf);
    buf = NULL;

  }

  fclose(f);
  *len = n;
  return buf;

}

// The length of a line end at `p`, or 0 if there is none: LF, CR, CR LF,
// U+2028, and U+2029
static size_t line_end(const uint8_t *p, const uint8_t *end) {

  if (*p == '\n') return 1;
  if (*p == '\r') return (p + 1 < end && p[1] == '\n') ? 2 : 1;
  if (end - p >= 3 && p[0] == 0xE2 && p[1] == 0x80 &&
      (p[2] == 0xA8 || p[2] == 0xA9))
    return 3;
  return 0;

}

// Change a line and a column (from 1) of JerryScript to a byte offset in
// `src`, as the lexer counts them: a tab goes to the next column 8n + 1, and
// each other character (a UTF-8 code point) is one column. The result is at
// most `len`. GM_STOP_NONE if `line` is 0.
static uint32_t offset_of(const uint8_t *src, size_t len, uint32_t line,
                          uint32_t column) {

  if (!line) return GM_STOP_NONE;
  const uint8_t *p = src, *end = src + len;
  for (uint32_t l = 1; l < line && p < end;) {

    size_t e = line_end(p, end);
    if (e) {

      p += e;
      ++l;

    } else {

      ++p;

    }

  }

  uint32_t c = 1;
  while (p < end && c < column && !line_end(p, end)) {

    if (*p == '\t') {

      c = ((c + 7u) & ~7u) + 1u;
      ++p;
      continue;

    }

    ++c;
    ++p;
    while (p < end && (*p & 0xC0) == 0x80)  // the rest of a code point
      ++p;

  }

  size_t off = (size_t)(p - src);
  return off > UINT32_MAX - 1 ? UINT32_MAX - 1 : (uint32_t)off;

}

// True if the JerryScript string `name` is the C string `want`
static bool name_is(jerry_value_t name, const char *want) {

  if (!jerry_value_is_string(name)) return false;
  size_t     want_len = strlen(want);
  jerry_size_t size = jerry_string_size(name, JERRY_ENCODING_UTF8);
  if (size != want_len) return false;
  char *buf = malloc(size + 1);
  if (!buf) return false;
  jerry_string_to_buffer(name, JERRY_ENCODING_UTF8, (jerry_char_t *)buf, size);
  bool same = memcmp(buf, want, size) == 0;
  free(buf);
  return same;

}

// Keep the location of the first frame in the file that runs now
static bool frame_cb(jerry_frame_t *frame, void *user) {

  (void)user;
  const jerry_frame_location_t *loc = jerry_frame_location(frame);
  if (!loc || !cur_name || !name_is(loc->source_name, cur_name)) return true;
  throw_line = loc->line;
  throw_column = loc->column;
  return false;

}

static void on_throw(const jerry_value_t value, void *user) {

  (void)value;
  (void)user;
  jerry_backtrace_capture(frame_cb, NULL);

}

// The error class of an exception
static uint32_t error_class(jerry_value_t exception) {

  jerry_value_t value = jerry_exception_value(exception, false);
  uint32_t      e = (uint32_t)jerry_error_type(value);
  jerry_value_free(value);
  return e;

}

// The location "[name:line:column]" at the end of the message of a parse
// error. GM_STOP_NONE if the message has none.
static uint32_t parse_error_offset(jerry_value_t exception) {

  jerry_value_t value = jerry_exception_value(exception, false);
  jerry_value_t text = jerry_value_to_string(value);
  jerry_value_free(value);
  uint32_t stop = GM_STOP_NONE;
  if (jerry_value_is_string(text)) {

    jerry_size_t size = jerry_string_size(text, JERRY_ENCODING_UTF8);
    char        *buf = malloc(size + 1);
    if (buf) {

      jerry_string_to_buffer(text, JERRY_ENCODING_UTF8, (jerry_char_t *)buf,
                             size);
      buf[size] = '\0';
      // The last "[" starts the location; the name can hold ":"
      char    *open = strrchr(buf, '[');
      char    *close = open ? strchr(open, ']') : NULL;
      unsigned line = 0, column = 0;
      if (close) {

        *close = '\0';
        char *c2 = strrchr(open, ':');
        if (c2) {

          *c2 = '\0';
          char *c1 = strrchr(open, ':');
          if (c1 && sscanf(c1 + 1, "%u", &line) == 1 &&
              sscanf(c2 + 1, "%u", &column) == 1)
            stop = offset_of(cur_src, cur_len, line, column);

        }

      }

      free(buf);

    }

  }

  jerry_value_free(text);
  return stop;

}

int main(int argc, char **argv) {

  if (argc < 2) {

    fprintf(stderr, "Usage: %s FILE...\n", argv[0]);
    return 1;

  }

  gm_status_t *status = gm_status_attach();

  // As main_init_random_seed of the jerry shell
  union {

    double   d;
    unsigned u;

  } now = {.d = jerry_port_current_time()};

  srand(now.u);

  jerry_init(JERRY_INIT_EMPTY);
  jerry_promise_on_event(JERRY_PROMISE_EVENT_FILTER_ERROR,
                         jerryx_handler_promise_reject, NULL);
  jerryx_register_global("assert", jerryx_handler_assert);
  jerryx_register_global("gc", jerryx_handler_gc);
  jerryx_register_global("print", jerryx_handler_print);
  jerryx_register_global("sourceName", jerryx_handler_source_name);
  jerryx_register_global("createRealm", jerryx_handler_create_realm);
  jerry_on_throw(on_throw, NULL);

  uint32_t result = GM_RESULT_OK, error = 0, stop = GM_STOP_NONE;
  int      code = 1;
  uint8_t *src = NULL;

  for (int i = 1; i < argc; ++i) {

    bool   last = i == argc - 1;
    size_t len = 0;
    free(src);
    src = read_file(argv[i], &len);
    if (!src) {

      fprintf(stderr, "%s: cannot read %s\n", argv[0], argv[i]);
      result = GM_RESULT_OTHER;
      goto exit;

    }

    cur_src = src;
    cur_len = len;
    cur_name = argv[i];
    throw_line = throw_column = 0;

    jerry_parse_options_t options = {.options = JERRY_PARSE_HAS_SOURCE_NAME};
    options.source_name = jerry_string_sz(argv[i]);
    jerry_value_t parsed = jerry_parse(src, len, &options);
    jerry_value_free(options.source_name);

    if (jerry_value_is_exception(parsed)) {

      result = last ? GM_RESULT_SYNTAX : GM_RESULT_OTHER;
      error = error_class(parsed);
      stop = last ? parse_error_offset(parsed) : GM_STOP_NONE;
      jerryx_print_unhandled_exception(parsed);
      goto exit;

    }

    jerry_value_t ran = jerry_run(parsed);
    jerry_value_free(parsed);
    if (jerry_value_is_exception(ran)) {

      result = last ? GM_RESULT_ERROR : GM_RESULT_OTHER;
      error = error_class(ran);
      stop = last ? offset_of(src, len, throw_line, throw_column)
                  : GM_STOP_NONE;
      jerryx_print_unhandled_exception(ran);
      goto exit;

    }

    jerry_value_free(ran);

  }

  // The jobs run after the last file, so their throws are in the last file
  // or in an earlier one
  jerry_value_t jobs = jerry_run_jobs();
  if (jerry_value_is_exception(jobs)) {

    result = GM_RESULT_ERROR;
    error = error_class(jobs);
    stop = offset_of(cur_src, cur_len, throw_line, throw_column);
    jerryx_print_unhandled_exception(jobs);
    goto exit;

  }

  jerry_value_free(jobs);
  stop = cur_len > UINT32_MAX - 1 ? UINT32_MAX - 1 : (uint32_t)cur_len;
  code = 0;

exit:
  gm_status_report(status, result, error, stop);
  jerry_cleanup();
  free(src);
  return code;

}
