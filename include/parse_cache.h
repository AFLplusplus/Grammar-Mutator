#ifndef __PARSE_CACHE_H__
#define __PARSE_CACHE_H__

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {

#endif

// The default state limit. The JavaScript cache then holds about 1 GB.
#define PARSE_CACHE_DEFAULT_STATES 25000

// Read PARSE_CACHE_STATES. Unset or empty gives the default, and 0 turns the
// limit off. A value that is not a whole number up to 4294967295 gives a
// warning and the default.
uint32_t parse_cache_states_from_env(void);

// Clear the parse cache if it holds more than "max_states" parser and lexer
// states (0: no limit). Return true after a clear. Call it only between parses.
bool parse_cache_check(uint32_t max_states);

#ifdef __cplusplus

}

#endif

#endif
