/* The ASan probe of a QuickJS build (campaign/triage/Dockerfile): free a
   small object, then read it. ASan must report a heap-use-after-free. A
   QuickJS that keeps small blocks in an arena of its own allocator gives
   ASan no report, and the probe exits with code 0. */
#include <stdio.h>

#include "quickjs.h"

int main(void) {
  JSRuntime *rt = JS_NewRuntime();
  JSContext *ctx = JS_NewContext(rt);
  JSValue obj = JS_NewObject(ctx);
  volatile const char *p = JS_VALUE_GET_PTR(obj);
  /* The last reference: QuickJS frees the object now */
  JS_FreeValue(ctx, obj);
  char c = p[0];
  printf("no report (%d)\n", c);
  return 0;
}
