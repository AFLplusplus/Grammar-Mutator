/* The ASan probe of the 32-bit JerryScript build with the system allocator
   (campaign/triage/Dockerfile). It makes an object, frees it, and reads it.
   ASan must report a heap-use-after-free. If the engine keeps the freed block
   for itself (its heap or its pools), ASan gives no report. */
#include <stdint.h>
#include <stdio.h>

#include "jerryscript.h"

int main(void) {
  jerry_init(JERRY_INIT_EMPTY);
  jerry_value_t obj = jerry_object();
  /* In a 32-bit build, the value of an object is the address of the object,
     with the type of the value in the low 3 bits */
  volatile const char *p = (const char *)(uintptr_t)(obj & ~(jerry_value_t)0x7);
  jerry_value_free(obj);
  /* The object has no reference now: the garbage collection frees it. Low
     pressure is the pressure of the usual collections. */
  jerry_heap_gc(JERRY_GC_PRESSURE_LOW);
  char c = p[0];
  printf("no report (%d)\n", c);
  jerry_cleanup();
  return 0;
}
