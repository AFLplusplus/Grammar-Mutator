/*
   A sample harness for mruby 4.0.0 that reports the run status to the
   grammar mutator (see doc/harness-status.md of the mutator).

   Usage: mruby-status FILE...

   Built with an AFL++ compiler (afl-clang-fast, afl-clang-lto, or
   afl-gcc-fast), the fork server starts late. It starts after the engine
   start and after the run of all files but the last. Each run then reads and
   runs only the last file, in a copy of that state.

   An error of an earlier file gives its exit code and no report. It happens
   before the fork server starts, so afl-fuzz stops at its start. In a build
   with no deferred start (for example gcc in QEMU mode), the error happens
   in each run. The statistics file then counts each run in `status_none` and
   `<stage>_none`.

   The harness runs one file as the `mruby` command runs its program file:
   ARGV is empty, $0 is the file name, and $DEBUG is false. A compiled mruby
   file (RITE) runs as compiled code. More files run in order in the same
   state, each with its own top-level local variables, as the -r option of
   `mruby` loads them. The harness reports on the last file:

   - a parse error or a code generation error of the last file:
     GM_RESULT_SYNTAX. On mruby 4.1 and later, code that mruby cannot read
     again is a bug of the code generator: the harness calls abort() (see
     CODEGEN_CHECK);
   - an exception of the run of the last file: GM_RESULT_ERROR;
   - an error or a call of `exit` in an earlier file: no report (the run
     stops there);
   - else GM_RESULT_OK. A call of `exit` in the last file also gives
     GM_RESULT_OK.

   `exit` needs the mruby-exit gem. The default build of mruby 4.0.0 (the
   campaign image) does not have it. There, `exit` is an undefined method, so
   it gives GM_RESULT_ERROR.

   The harness removes the methods that make a child process or send a
   signal (process_methods below), so a call of one gives NoMethodError. It
   ignores SIGPIPE, so a write to a pipe with no reader raises an error.

   `error` is the number of the exception class in error_classes below (the
   most specific class that matches), or 0 if there is no exception. `stop`
   is a byte offset in the last file:

   - for a parse error, the last byte that the lexer read when it found the
     first error (mruby counts the column in bytes). For a single-byte token,
     this is the bad token;
   - for a run error and for a call of `exit`, the start of the line of the
     innermost frame of the last file in the backtrace (mruby keeps no
     columns);
   - for a run with no error, the length of the last file;
   - else GM_STOP_NONE (for example, for a code generation error).

   The exit code is that of `mruby`: 1 for an error, the status of `exit`,
   else 0.

   Build it with the flags of `mruby-config --cflags`, and link it with the
   flags of `mruby-config --ldflags --libs`.

 */

#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <mruby.h>
#include <mruby/array.h>
#include <mruby/class.h>
#include <mruby/compile.h>
#include <mruby/dump.h>
#include <mruby/error.h>
#include <mruby/internal.h>
#include <mruby/irep.h>
#include <mruby/presym.h>
#include <mruby/proc.h>
#include <mruby/string.h>
#include <mruby/variable.h>

#include "grammar_mutator_status.h"
#include "harness-common.h"

// The exception classes of `error`: the value is the index plus 1. A class
// comes before its superclasses, so the first class that matches is the most
// specific.
static const char *const error_classes[] = {

    "SyntaxError",
    "NotImplementedError",
    "ScriptError",
    "NoMethodError",
    "NameError",
    "FrozenError",
    "RuntimeError",
    "KeyError",
    "StopIteration",
    "IndexError",
    "FloatDomainError",
    "RangeError",
    "ZeroDivisionError",
    "ArgumentError",
    "TypeError",
    "LocalJumpError",
    "FiberError",
    "IOError",
    "StandardError",
    "SystemStackError",
    "NoMemoryError",
    "Exception"

};

#define ERROR_CLASS_COUNT (sizeof(error_classes) / sizeof(error_classes[0]))

// The classes of error_classes, NULL for a class that mruby does not have.
// The harness gets them before it runs a file, so the input cannot change
// them.
static struct RClass *error_class_ptr[ERROR_CLASS_COUNT];

// The values of `error` for a parse error and for a ScriptError
#define ERROR_SYNTAX 1
#define ERROR_SCRIPT 3

// mruby 4.1 compiles with a new code generator. It writes the code, reads it
// again, and the reader checks each instruction. There, only a failed write
// or read gives the ScriptError "codegen error" of mrb_load_exec after a
// parse with no error: the code generator reports its own errors in the
// parse step. So this error is a bug of the code generator, and the harness
// makes a crash of it. mruby 4.0.0 gives the same error for a normal code
// generation error (for example "too many formal arguments").
#if MRUBY_RELEASE_MAJOR > 4 || \
    (MRUBY_RELEASE_MAJOR == 4 && MRUBY_RELEASE_MINOR >= 1)
  #define CODEGEN_CHECK 1
#else
  #define CODEGEN_CHECK 0
#endif

// How a file ended. RAN_OTHER: the parser could not start (no memory).
enum { RAN_OK, RAN_SYNTAX, RAN_ERROR, RAN_OTHER };

static void find_error_classes(mrb_state *mrb) {

  for (size_t i = 0; i < ERROR_CLASS_COUNT; ++i) {

    if (!mrb_class_defined(mrb, error_classes[i])) continue;
    error_class_ptr[i] = mrb_class_get(mrb, error_classes[i]);
    // The input can remove the constant (NoMethodError = 2). The harness
    // keeps its own reference, so that the garbage collection does not free
    // the class while error_class can still read it.
    mrb_gc_register(mrb, mrb_obj_value(error_class_ptr[i]));

  }

}

// The methods that make a child process or send a signal to a process, as
// {class or module, name}. afl-fuzz stops only its own child at a time
// limit, so a child process of a run stays, and the child of IO.popen("-")
// or fork runs the rest of the input. Process.kill can stop the fork server
// or afl-fuzz. mruby-io has popen and the backquotes in each build.
// mruby-process (in the default build of the mruby head, not of 4.0.0) has
// fork, exec, and kill, and mruby-process-spawn has spawn, system, and
// __spawn.
static const char *const process_methods[][2] = {

    {"Kernel", "`"},        {"Kernel", "fork"},     {"Kernel", "exec"},
    {"Kernel", "spawn"},    {"Kernel", "system"},   {"IO", "popen"},
    {"IO", "_popen"},       {"Process", "fork"},    {"Process", "__fork"},
    {"Process", "exec"},    {"Process", "spawn"},   {"Process", "__spawn"},
    {"Process", "kill"}

};

// Remove a method if instances of the class have it, so that a call gives
// NoMethodError. mrb_undef_method_id raises for a method that is not there.
static void remove_method(mrb_state *mrb, struct RClass *c, mrb_sym name) {

  if (mrb_obj_respond_to(mrb, c, name)) mrb_undef_method_id(mrb, c, name);

}

static void remove_process_methods(mrb_state *mrb) {

  mrb_value top = mrb_obj_value(mrb->object_class);
  for (size_t i = 0; i < sizeof(process_methods) / sizeof(process_methods[0]);
       ++i) {

    mrb_sym owner = mrb_intern_cstr(mrb, process_methods[i][0]);
    if (!mrb_const_defined(mrb, top, owner)) continue;
    mrb_value v = mrb_const_get(mrb, top, owner);
    if (mrb_type(v) != MRB_TT_CLASS && mrb_type(v) != MRB_TT_MODULE) continue;
    mrb_sym name = mrb_intern_cstr(mrb, process_methods[i][1]);
    // A module function is also a private instance method of the module. A
    // program can reach it with "include Process", or as a method of each
    // object for Kernel.
    if (mrb_type(v) == MRB_TT_MODULE) remove_method(mrb, mrb_class_ptr(v), name);
    remove_method(mrb, mrb_class_ptr(mrb_singleton_class(mrb, v)), name);

  }

}

// The error class of an exception
static uint32_t error_class(mrb_state *mrb, struct RObject *exc) {

  for (size_t i = 0; i < ERROR_CLASS_COUNT; ++i)
    if (error_class_ptr[i] &&
        mrb_obj_is_kind_of(mrb, mrb_obj_value(exc), error_class_ptr[i]))
      return (uint32_t)(i + 1);
  return 0;

}

// True if the exception is the ScriptError "codegen error" of mrb_load_exec
// (see CODEGEN_CHECK)
static bool is_codegen_error(mrb_state *mrb, struct RObject *exc) {

  static const char message[] = "codegen error";
  if (error_class(mrb, exc) != ERROR_SCRIPT) return false;
  mrb_value text = mrb_exc_mesg_get(mrb, (struct RException *)exc);
  return mrb_string_p(text) && RSTRING_LEN(text) == sizeof(message) - 1 &&
         memcmp(RSTRING_PTR(text), message, sizeof(message) - 1) == 0;

}

// The byte offset of the start of a line (from 1). mruby ends a line only at
// LF; a CR before it is a byte of the line. The result is at most `len`.
static size_t line_start(const uint8_t *src, size_t len, uint32_t line) {

  size_t off = 0;
  for (uint32_t l = 1; l < line && off < len; ++off)
    if (src[off] == '\n') ++l;
  return off;

}

// The start of the line of the innermost frame of the file `name` in the
// backtrace of the exception, or GM_STOP_NONE. A frame is "name:line" or
// "name:line:in method".
static uint32_t backtrace_offset(mrb_state *mrb, struct RObject *exc,
                                 const char *name, const uint8_t *src,
                                 size_t len) {

  mrb_value trace = mrb_exc_backtrace(mrb, mrb_obj_value(exc));
  if (!mrb_array_p(trace)) return GM_STOP_NONE;
  size_t name_len = strlen(name);
  for (mrb_int i = 0; i < RARRAY_LEN(trace); ++i) {

    mrb_value frame = RARRAY_PTR(trace)[i];
    if (!mrb_string_p(frame)) continue;
    const char *text = RSTRING_PTR(frame);
    size_t      size = (size_t)RSTRING_LEN(frame);
    if (size <= name_len + 1 || memcmp(text, name, name_len) ||
        text[name_len] != ':')
      continue;
    uint32_t line = 0;
    size_t   at = name_len + 1;
    while (at < size && text[at] >= '0' && text[at] <= '9' &&
           line < UINT32_MAX / 10)
      line = line * 10 + (uint32_t)(text[at++] - '0');
    if (at == name_len + 1 || (at < size && text[at] != ':') || !line) continue;
    return stop_at(line_start(src, len, line));

  }

  return GM_STOP_NONE;

}

// True if mruby runs the bytes as a compiled file, as
// mrb_load_detect_file_cxt decides it
static bool is_compiled(const uint8_t *src, size_t len) {

  size_t head = len < 64 ? len : 64;
  return len >= sizeof(struct rite_binary_header) &&
         memcmp(src, RITE_BINARY_IDENT, sizeof(RITE_BINARY_IDENT) - 1) == 0 &&
         memchr(src, '\0', head) != NULL;

}

// Parse and run one file. For a parse error, set `stop` from the location of
// the first error. The parser keeps the errors (capture_errors), and the
// harness prints them as `mruby` prints them.
static int run_file(mrb_state *mrb, mrb_ccontext *c, const char *name,
                    const uint8_t *src, size_t len, uint32_t *stop) {

  *stop = GM_STOP_NONE;
  if (is_compiled(src, len)) {

    mrb_load_irep_buf_cxt(mrb, src, len, c);
    return mrb->exc ? RAN_ERROR : RAN_OK;

  }

  c->capture_errors = TRUE;
  struct mrb_parser_state *p =
      mrb_parse_nstring(mrb, (const char *)src, len, c);
  if (!p) return RAN_OTHER;
  if (!p->tree || p->nerr) {

    size_t kept = sizeof(p->error_buffer) / sizeof(p->error_buffer[0]);
    for (size_t i = 0; i < p->nerr && i < kept; ++i)
      fprintf(stderr, "%s:%d:%d: %s\n", name, p->error_buffer[i].lineno,
              p->error_buffer[i].column, p->error_buffer[i].message);
    if (p->nerr) {

      // The column is the count of bytes that the lexer read on the line, so
      // the last byte that it read is at column - 1
      int    column = p->error_buffer[0].column;
      size_t off = line_start(src, len, p->error_buffer[0].lineno) +
                   (column > 0 ? (size_t)column - 1 : 0);
      *stop = stop_at(off < len ? off : len);

    }

    mrb_parser_free(p);
    return RAN_SYNTAX;

  }

  // mrb_load_exec frees the parser. It gives undef if the code generation
  // failed, and then the code did not run.
  mrb_value v = mrb_load_exec(mrb, p, c);
  if (!mrb->exc) return RAN_OK;
  if (mrb_undef_p(v)) {

    if (CODEGEN_CHECK && is_codegen_error(mrb, mrb->exc)) {

      fprintf(stderr, "%s: mruby cannot read the code of its code generator\n",
              name);
      abort();

    }

    return RAN_SYNTAX;

  }

  return RAN_ERROR;

}

int main(int argc, char **argv) {

  if (argc < 2) {

    fprintf(stderr, "Usage: %s FILE...\n", argv[0]);
    return 1;

  }

  // A write to a pipe with no reader gives EPIPE, so mruby raises an error,
  // as CRuby does. The default action of SIGPIPE ends the process, and
  // afl-fuzz counts that as a crash.
  signal(SIGPIPE, SIG_IGN);

  gm_status_t *status = gm_status_attach();
  mrb_state   *mrb = mrb_open();
  if (MRB_OPEN_FAILURE(mrb)) {

    mrb_print_error(mrb);
    mrb_close(mrb);
    return 1;

  }

  find_error_classes(mrb);
  // Before the fork server starts, so that each run gets the change
  remove_process_methods(mrb);

  // As the mruby command sets them
  int ai = mrb_gc_arena_save(mrb);
  mrb_define_global_const(mrb, "ARGV", mrb_ary_new(mrb));
  mrb_gv_set(mrb, mrb_intern_lit(mrb, "$DEBUG"), mrb_false_value());
  mrb_gv_set(mrb, mrb_intern_lit(mrb, "$0"),
             mrb_str_new_cstr(mrb, argv[argc - 1]));
  mrb_ccontext *c = mrb_ccontext_new(mrb);

  uint32_t result = GM_RESULT_OK, error = 0, stop = GM_STOP_NONE;
  int      code = 0;
  bool     started = false;  // true when a run reports on its own file
  uint8_t *src = NULL;

  for (int i = 1; i < argc; ++i) {

    bool   last = i == argc - 1;
    size_t len = 0;
    if (last) {

      harness_start();
      started = true;

    }

    free(src);
    src = read_file(argv[i], &len);
    if (!src) {

      fprintf(stderr, "%s: cannot read %s\n", argv[0], argv[i]);
      result = GM_RESULT_OTHER;
      code = 1;
      break;

    }

    mrb_ccontext_filename(mrb, c, argv[i]);
    // As mruby: the program file needs no return value
    c->no_return_value = last;
    int ran = run_file(mrb, c, argv[i], src, len, &stop);
    if (ran == RAN_OK) {

      if (last) stop = stop_at(len);
      // As mruby after each file of -r: a new top-level scope
      mrb_vm_ci_env_clear(mrb, mrb->c->cibase);
      mrb_ccontext_cleanup_local_variables(c);
      continue;

    }

    struct RObject *exc = mrb->exc;
    if (exc && MRB_EXC_EXIT_P(exc)) {

      // A call of exit ends the run with its status, as in mruby. In an
      // earlier file, the last file does not run.
      code = MRB_EXC_EXIT_STATUS(mrb, exc);
      if (last) stop = backtrace_offset(mrb, exc, argv[i], src, len);
      break;

    }

    code = 1;
    // mruby prints a run error. The parser and the code generator print
    // their errors.
    if (ran == RAN_ERROR) mrb_print_error(mrb);
    if (!last) break;  // an earlier file gives no report
    error = exc ? error_class(mrb, exc) : ran == RAN_SYNTAX ? ERROR_SYNTAX : 0;
    if (ran == RAN_OTHER) {

      result = GM_RESULT_OTHER;
      stop = GM_STOP_NONE;

    } else if (ran == RAN_SYNTAX) {

      result = GM_RESULT_SYNTAX;

    } else {

      result = GM_RESULT_ERROR;
      stop = backtrace_offset(mrb, exc, argv[i], src, len);

    }

    break;

  }

  if (started) gm_status_report(status, result, error, stop);
  mrb_gc_arena_restore(mrb, ai);
  mrb_ccontext_free(mrb, c);
  mrb_close(mrb);
  free(src);
  return code;

}
