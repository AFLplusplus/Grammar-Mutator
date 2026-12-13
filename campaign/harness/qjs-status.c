/*
   A sample harness for QuickJS (version 2021-03-27, commit 2788d71e) that
   reports the run status to the grammar mutator (see doc/harness-status.md
   of the mutator).

   Usage: qjs-status FILE...

   The harness runs the files in order, in one global context, as
   `qjs --script -I FILE ... LAST_FILE` does. Each file is a script, also if
   it starts with `import` or `export`. The global functions of qjs (print,
   console.log, and scriptArgs) are there, and a script can load the std and
   os modules with import(). After the last file, the harness runs the jobs
   and the timers, as qjs does. It reports on the last file:

   - an exception of the compile step of the last file: GM_RESULT_SYNTAX;
   - an exception of the run of the last file: GM_RESULT_ERROR;
   - an exception of an earlier file: GM_RESULT_OTHER;
   - else GM_RESULT_OK.

   The compile step throws only SyntaxError (also for code that is nested too
   deep), unless the memory is full. A SyntaxError of the run, for example
   from eval or JSON.parse, gives GM_RESULT_ERROR, as in jerry-status.

   `error` is the class of the exception. The numbers are those of
   jerry_error_t of JerryScript, and 9 for InternalError of QuickJS:

     0  no error object, for example `throw 5`
     1  Error           2  EvalError       3  RangeError
     4  ReferenceError  5  SyntaxError     6  TypeError
     7  URIError        8  AggregateError  9  InternalError (a full stack,
                                              or full memory)

   The class is the first prototype of these constructors in the prototype
   chain of the error object. The harness gets the prototypes before the
   first file runs, so a change of the `name` property does not change the
   class. An error object without one of these prototypes in its chain is
   class 1.

   `stop` is the length of the last file for GM_RESULT_OK, else
   GM_STOP_NONE. QuickJS gives the line of an error, but not the column, so
   the harness cannot give a byte offset.

   The exit code is that of qjs: 1 for an unhandled exception or for a file
   that cannot be read, else 0. An exception of a job or of a timer after the
   last file prints a message. As in qjs, it does not change the result or
   the exit code. A job that calls std.exit() ends the process before the
   report.

   Build QuickJS with `make CONFIG_LTO= qjs libquickjs.a`, and link
   libquickjs.a, libm, libdl, and libpthread.

 */

#include <stdint.h>
#include <stdio.h>

#include "quickjs-libc.h"

#include "grammar_mutator_status.h"

// The error constructors, in the order of their class numbers from 1
static const char *const error_names[] = {

    "Error",     "EvalError", "RangeError",     "ReferenceError", "SyntaxError",
    "TypeError", "URIError",  "AggregateError", "InternalError"

};

#define ERROR_CLASSES (sizeof(error_names) / sizeof(error_names[0]))

// The class of a value that is not an error object
#define CLASS_NONE 0

// The class of an error object without a known prototype in its chain
#define CLASS_ERROR 1

// The largest number of prototypes that error_class() reads
#define CHAIN_LIMIT 64

// The prototypes of the error constructors, from before the first file
static JSValue error_protos[ERROR_CLASSES];

// As JS_NewCustomContext of qjs: a context with the std and os modules
static JSContext *new_context(JSRuntime *rt) {

  JSContext *ctx = JS_NewContext(rt);
  if (!ctx) return NULL;
  js_init_module_std(ctx, "std");
  js_init_module_os(ctx, "os");
  return ctx;

}

static void get_error_protos(JSContext *ctx) {

  JSValue global = JS_GetGlobalObject(ctx);
  for (size_t i = 0; i < ERROR_CLASSES; ++i) {

    JSValue ctor = JS_GetPropertyStr(ctx, global, error_names[i]);
    error_protos[i] = JS_GetPropertyStr(ctx, ctor, "prototype");
    JS_FreeValue(ctx, ctor);

  }

  JS_FreeValue(ctx, global);

}

static void free_error_protos(JSContext *ctx) {

  for (size_t i = 0; i < ERROR_CLASSES; ++i)
    JS_FreeValue(ctx, error_protos[i]);

}

// The error class of an exception. The read of a prototype can run the trap
// of a proxy. An exception of the trap ends the search.
static uint32_t error_class(JSContext *ctx, JSValueConst exception) {

  if (!JS_IsError(ctx, exception)) return CLASS_NONE;
  uint32_t cls = CLASS_ERROR;
  JSValue  proto = JS_GetPrototype(ctx, exception);
  for (int n = 0; n < CHAIN_LIMIT && JS_IsObject(proto); ++n) {

    for (size_t i = 0; i < ERROR_CLASSES; ++i) {

      if (JS_IsObject(error_protos[i]) &&
          JS_VALUE_GET_PTR(proto) == JS_VALUE_GET_PTR(error_protos[i])) {

        cls = (uint32_t)i + 1;
        goto found;

      }

    }

    JSValue next = JS_GetPrototype(ctx, proto);
    JS_FreeValue(ctx, proto);
    proto = next;

  }

found:
  if (JS_IsException(proto)) JS_FreeValue(ctx, JS_GetException(ctx));
  JS_FreeValue(ctx, proto);
  return cls;

}

// Get the class of the exception of `ctx`, and print the exception as qjs
// does
static uint32_t take_exception(JSContext *ctx) {

  JSValue  exception = JS_GetException(ctx);
  uint32_t cls = error_class(ctx, exception);
  JS_Throw(ctx, exception);
  js_std_dump_error(ctx);
  return cls;

}

int main(int argc, char **argv) {

  if (argc < 2) {

    fprintf(stderr, "Usage: %s FILE...\n", argv[0]);
    return 1;

  }

  gm_status_t *status = gm_status_attach();

  // As qjs, without its options
  JSRuntime *rt = JS_NewRuntime();
  if (!rt) {

    fprintf(stderr, "%s: cannot allocate JS runtime\n", argv[0]);
    return 2;

  }

  js_std_set_worker_new_context_func(new_context);
  js_std_init_handlers(rt);
  JSContext *ctx = new_context(rt);
  if (!ctx) {

    fprintf(stderr, "%s: cannot allocate JS context\n", argv[0]);
    return 2;

  }

#ifdef QJS_STATUS_IMPORT_ATTRIBUTES
  // Newer QuickJS: the module loader takes the import attributes, as in
  // qjs.c (the upstream build of campaign/triage/Dockerfile)
  JS_SetModuleLoaderFunc2(rt, NULL, js_module_loader, js_module_check_attributes,
                          NULL);
#else
  JS_SetModuleLoaderFunc(rt, NULL, js_module_loader, NULL);
#endif
  get_error_protos(ctx);
  // scriptArgs holds the main file of qjs, which is the last file
  js_std_add_helpers(ctx, 1, argv + argc - 1);

  uint32_t result = GM_RESULT_OK, error = 0, stop = GM_STOP_NONE;
  int      code = 1;

  for (int i = 1; i < argc; ++i) {

    int      last = i == argc - 1;
    size_t   len = 0;
    uint8_t *src = js_load_file(ctx, &len, argv[i]);
    if (!src) {

      perror(argv[i]);
      result = GM_RESULT_OTHER;
      goto exit;

    }

    // JS_Eval compiles and runs a script in one call. The two steps are
    // apart here, so that the harness knows the step of an exception.
    JSValue fn = JS_Eval(ctx, (const char *)src, len, argv[i],
                         JS_EVAL_TYPE_GLOBAL | JS_EVAL_FLAG_COMPILE_ONLY);
    if (JS_IsException(fn)) {

      js_free(ctx, src);
      result = last ? GM_RESULT_SYNTAX : GM_RESULT_OTHER;
      error = take_exception(ctx);
      goto exit;

    }

    JSValue ran = JS_EvalFunction(ctx, fn);
    js_free(ctx, src);
    if (JS_IsException(ran)) {

      result = last ? GM_RESULT_ERROR : GM_RESULT_OTHER;
      error = take_exception(ctx);
      goto exit;

    }

    JS_FreeValue(ctx, ran);
    if (last) stop = len > UINT32_MAX - 1 ? UINT32_MAX - 1 : (uint32_t)len;

  }

  js_std_loop(ctx);
  code = 0;

exit:
  gm_status_report(status, result, error, stop);
  free_error_protos(ctx);
  js_std_free_handlers(rt);
  JS_FreeContext(ctx);
  JS_FreeRuntime(rt);
  return code;

}
