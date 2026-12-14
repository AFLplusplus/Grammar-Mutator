/*
   A sample harness for V8 that reports the run status to the grammar mutator
   (see doc/harness-status.md of the mutator). The bug lane builds it inside
   the V8 build (campaign/v8/build.sh), so that it gets the defines and the
   toolchain of the V8 build.

   Usage: v8-status FILE...

   The harness runs the files in order, in one global context, as
   `d8 FILE ... LAST_FILE` does. The context has `print`, and `gc` (from
   --expose-gc). After each file, the harness runs the microtasks and the
   tasks of the platform. It reports on the last file:

   - an exception of the compile step of the last file: GM_RESULT_SYNTAX;
   - an exception of the run of the last file: GM_RESULT_ERROR;
   - an exception of an earlier file: GM_RESULT_OTHER;
   - else GM_RESULT_OK.

   `error` is the class of the exception, with the numbers of qjs-status:

     0  no error object, for example `throw 5`
     1  Error           2  EvalError       3  RangeError
     4  ReferenceError  5  SyntaxError     6  TypeError
     7  URIError        8  AggregateError

   The class is the first prototype of these constructors in the prototype
   chain of the error object. The harness gets the prototypes before the
   first file runs, so a change of the `name` property or of a global does
   not change the class.

   `stop` is the length of the last file for GM_RESULT_OK, else GM_STOP_NONE.

   V8 runs with --single-threaded: no thread of the platform runs, so the
   fork server of AFL++ can start after the start of V8 and after the
   earlier files (the shims). With GM_AFL_DEFER, the harness starts the fork
   server itself (__afl_manual_init of afl-compiler-rt.o), just before it
   reads the last file. --no-hard-abort makes a failed CHECK or DCHECK end
   with abort() (SIGABRT), so that a sanitizer prints the stack.

   The other flags are those of the V8 fuzzers (Fuzzilli and ClusterFuzz):
   --fuzzing makes the intrinsics fail silently on invalid use,
   --jit-fuzzing lowers the call counts at which V8 optimizes a function
   (short inputs then reach Maglev and Turbofan), and --js-staging turns on
   the features that are nearly ready to ship. The environment variable
   GM_V8_FLAGS gives more flags after these, for example to check a report
   without a flag (GM_V8_FLAGS=--no-jit-fuzzing).

   --allow-natives-syntax lets the files call V8 intrinsics. The seed tool
   writes each intrinsic call of the test suites as `__v8native("Name")(`,
   and the harness gives it back its form `%Name(` before the compile of
   each file (v8-natives.h). With --fuzzing, V8 runs only the intrinsics of
   its fuzzing list, and another intrinsic gives undefined.

   The exit code is that of d8: 1 for an unhandled exception or for a file
   that cannot be read, else 0.

 */

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#include <memory>

#include "include/libplatform/libplatform.h"
#include "include/v8-context.h"
#include "include/v8-exception.h"
#include "include/v8-function.h"
#include "include/v8-initialization.h"
#include "include/v8-isolate.h"
#include "include/v8-local-handle.h"
#include "include/v8-microtask-queue.h"
#include "include/v8-persistent-handle.h"
#include "include/v8-primitive.h"
#include "include/v8-script.h"
#include "include/v8-template.h"

extern "C" {

#include "grammar_mutator_status.h"

}

#include "v8-natives.h"

#ifdef GM_AFL_DEFER
extern "C" void __afl_manual_init(void);
// afl-fuzz looks for this text in the program. It then starts the fork
// server only when the program calls __afl_manual_init. The store into a
// volatile pointer at run time keeps the text in the program (the pointer
// itself is volatile, so the compiler keeps the store, and the linker keeps
// the text that the code uses).
static const char *volatile gm_defer_signature;
  #define harness_start()                                   \
    do {                                                    \
                                                            \
      gm_defer_signature = "##SIG_AFL_DEFER_FORKSRV##";     \
      __afl_manual_init();                                  \
                                                            \
    } while (0)
#else
  #define harness_start() ((void)0)
#endif

// The flags of V8. They must come before the start of V8.
static const char kFlags[] =
    "--single-threaded --expose-gc --no-hard-abort --fuzzing --jit-fuzzing "
    "--js-staging --allow-natives-syntax";

// The error constructors, in the order of their class numbers from 1
static const char *const kErrorNames[] = {

    "Error",     "EvalError", "RangeError",    "ReferenceError",
    "SyntaxError", "TypeError", "URIError", "AggregateError"

};

#define ERROR_CLASSES (sizeof(kErrorNames) / sizeof(kErrorNames[0]))

// The class of a value that is not an error object
#define CLASS_NONE 0

// The class of an error object without a known prototype in its chain
#define CLASS_ERROR 1

// The largest number of prototypes that ErrorClass() reads
#define CHAIN_LIMIT 64

// The prototypes of the error constructors, from before the first file
static v8::Global<v8::Value> error_protos[ERROR_CLASSES];

// print(...): the arguments, separated by spaces, and a line end
static void Print(const v8::FunctionCallbackInfo<v8::Value> &info) {

  v8::Isolate *isolate = info.GetIsolate();
  for (int i = 0; i < info.Length(); ++i) {

    if (i) fputc(' ', stdout);
    v8::String::Utf8Value text(isolate, info[i]);
    if (*text) fwrite(*text, 1, (size_t)text.length(), stdout);

  }

  fputc('\n', stdout);

}

static void GetErrorProtos(v8::Isolate *isolate, v8::Local<v8::Context> ctx) {

  v8::Local<v8::Object> global = ctx->Global();
  for (size_t i = 0; i < ERROR_CLASSES; ++i) {

    v8::Local<v8::Value> ctor;
    v8::Local<v8::Value> proto;
    if (!global->Get(ctx, v8::String::NewFromUtf8(isolate, kErrorNames[i])
                              .ToLocalChecked())
             .ToLocal(&ctor) ||
        !ctor->IsObject())
      continue;
    if (ctor.As<v8::Object>()
            ->Get(ctx, v8::String::NewFromUtf8Literal(isolate, "prototype"))
            .ToLocal(&proto))
      error_protos[i].Reset(isolate, proto);

  }

}

// The error class of an exception
static uint32_t ErrorClass(v8::Isolate *isolate, v8::Local<v8::Value> value) {

  if (value.IsEmpty() || !value->IsNativeError()) return CLASS_NONE;
  v8::TryCatch          inner(isolate);
  v8::Local<v8::Value>  proto = value.As<v8::Object>()->GetPrototype();
  for (int n = 0; n < CHAIN_LIMIT && !proto.IsEmpty() && proto->IsObject();
       ++n) {

    for (size_t i = 0; i < ERROR_CLASSES; ++i)
      if (!error_protos[i].IsEmpty() && error_protos[i] == proto)
        return (uint32_t)i + 1;
    proto = proto.As<v8::Object>()->GetPrototype();

  }

  return CLASS_ERROR;

}

// Print an unhandled exception as d8 does (only the message), and return
// its class
static uint32_t TakeException(v8::Isolate *isolate, v8::TryCatch &caught) {

  v8::Local<v8::Value> exception = caught.Exception();
  uint32_t             cls = ErrorClass(isolate, exception);
  v8::String::Utf8Value text(isolate, exception);
  fprintf(stderr, "Uncaught %s\n", *text ? *text : "exception");
  return cls;

}

// Read a whole file. Return NULL if it cannot be read.
static char *ReadFile(const char *path, size_t *len) {

  FILE *f = fopen(path, "rb");
  if (!f) return NULL;
  size_t cap = 4096, n = 0;
  char  *buf = (char *)malloc(cap);
  while (buf) {

    n += fread(buf + n, 1, cap - n, f);
    if (n < cap) break;
    char *more = (char *)realloc(buf, cap * 2);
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

// Run the microtasks and the tasks of the platform that wait
static void RunTasks(v8::Platform *platform, v8::Isolate *isolate) {

  isolate->PerformMicrotaskCheckpoint();
  while (v8::platform::PumpMessageLoop(platform, isolate))
    isolate->PerformMicrotaskCheckpoint();

}

int main(int argc, char **argv) {

  if (argc < 2) {

    fprintf(stderr, "Usage: %s FILE...\n", argv[0]);
    return 1;

  }

  gm_status_t *status = gm_status_attach();

  v8::V8::SetFlagsFromString(kFlags);
  const char *more_flags = getenv("GM_V8_FLAGS");
  if (more_flags && *more_flags) v8::V8::SetFlagsFromString(more_flags);
  v8::V8::InitializeICUDefaultLocation(argv[0]);
  v8::V8::InitializeExternalStartupData(argv[0]);
  std::unique_ptr<v8::Platform> platform =
      v8::platform::NewSingleThreadedDefaultPlatform();
  v8::V8::InitializePlatform(platform.get());
  v8::V8::Initialize();

  v8::Isolate::CreateParams params;
  params.array_buffer_allocator =
      v8::ArrayBuffer::Allocator::NewDefaultAllocator();
  v8::Isolate *isolate = v8::Isolate::New(params);

  uint32_t result = GM_RESULT_OK, error = 0, stop = GM_STOP_NONE;
  int      code = 1;
  {

    v8::Isolate::Scope         isolate_scope(isolate);
    v8::HandleScope            handle_scope(isolate);
    v8::Local<v8::ObjectTemplate> global = v8::ObjectTemplate::New(isolate);
    global->Set(isolate, "print", v8::FunctionTemplate::New(isolate, Print));
    v8::Local<v8::Context> ctx = v8::Context::New(isolate, nullptr, global);
    v8::Context::Scope     context_scope(ctx);
    GetErrorProtos(isolate, ctx);

    for (int i = 1; i < argc; ++i) {

      bool last = i == argc - 1;
      if (last) harness_start();
      size_t len = 0;
      char  *src = ReadFile(argv[i], &len);
      if (!src) {

        perror(argv[i]);
        result = GM_RESULT_OTHER;
        goto report;

      }

      // The stop of an ok run stays the length of the file as read
      size_t read_len = len;
      len = gm_rewrite_natives(src, len);

      {

        v8::HandleScope       scope(isolate);
        v8::TryCatch          caught(isolate);
        v8::Local<v8::String> text;
        if (len > (size_t)v8::String::kMaxLength ||
            !v8::String::NewFromUtf8(isolate, src, v8::NewStringType::kNormal,
                                     (int)len)
                 .ToLocal(&text)) {

          free(src);
          result = GM_RESULT_OTHER;
          goto report;

        }

        free(src);
        v8::ScriptOrigin origin(
            v8::String::NewFromUtf8(isolate, argv[i]).ToLocalChecked());
        v8::ScriptCompiler::Source source(text, origin);
        v8::Local<v8::Script>      script;
        if (!v8::ScriptCompiler::Compile(ctx, &source).ToLocal(&script)) {

          result = last ? GM_RESULT_SYNTAX : GM_RESULT_OTHER;
          error = TakeException(isolate, caught);
          goto report;

        }

        v8::Local<v8::Value> ran;
        if (!script->Run(ctx).ToLocal(&ran)) {

          result = last ? GM_RESULT_ERROR : GM_RESULT_OTHER;
          error = TakeException(isolate, caught);
          goto report;

        }

        RunTasks(platform.get(), isolate);
        if (last)
          stop = read_len > UINT32_MAX - 1 ? UINT32_MAX - 1
                                           : (uint32_t)read_len;

      }

    }

    code = 0;

  report:
    gm_status_report(status, result, error, stop);
    for (size_t i = 0; i < ERROR_CLASSES; ++i)
      error_protos[i].Reset();

  }

  // A run of the fork server ends here: no clean-up of V8, as in d8 with
  // --omit-quit, so that the time of a run is the time of the input
  fflush(stdout);
  return code;

}
