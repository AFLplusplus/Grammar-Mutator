/* The ASan probe of the 32-bit JerryScript build with the system allocator
   (campaign/triage/Dockerfile): make an object, free it, and read it. ASan
   must report a heap-use-after-free. With the static engine heap, ASan gives
   no report, and the probe exits with code 0. */
#include <stdint.h>
#include <stdio.h>

#include "jerryscript.h"

int main(void) {
  jerry_init(JERRY_INIT_EMPTY);
  jerry_value_t obj = jerry_object();
  /* In a 32-bit build with the system allocator, the value of an object is
     the address of the object, with the type of the value in the low 3 bits */
  volatile const char *p = (const char *)(uintptr_t)(obj & ~(jerry_value_t)0x7);
  jerry_value_free(obj);
  /* The object has no reference now: the garbage collection frees it */
  jerry_heap_gc(JERRY_GC_PRESSURE_HIGH);
  char c = p[0];
  printf("no report (%d)\n", c);
  jerry_cleanup();
  return 0;
}
