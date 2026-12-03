#ifndef __PARSE_CACHE_H__
#define __PARSE_CACHE_H__

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {

#endif

// The default largest number of prediction states in the parse cache (the
// parser states and the lexer states). At this number, the JavaScript cache
// holds about 1 GB.
#define PARSE_CACHE_DEFAULT_STATES 25000

// Return the limit from PARSE_CACHE_STATES. Unset and empty give
// PARSE_CACHE_DEFAULT_STATES. "0" turns the limit off. Any value other than a
// whole number from 0 to 4294967295 prints a warning and gives
// PARSE_CACHE_DEFAULT_STATES.
uint32_t parse_cache_states_from_env(void);

// Clear the parse cache if "max_states" is not 0 and the cache has more than
// "max_states" states. Return true if the cache was cleared. Call it only
// between two parses.
bool parse_cache_check(uint32_t max_states);

#ifdef __cplusplus

}

#endif

#endif
