/* How covers are kept: of songs and folders (coverart.h), and of books (epub.h). */
#ifndef A02_BLOCKS_H
#define A02_BLOCKS_H
#include <stdint.h>

/* Sixteen pixels, 4 each way: two colours, and for each pixel 3 bits for how much of the second one it has (cover_mix[], of 16),
 * the first pixel in the lowest ones. */
struct block { uint16_t a, b; uint8_t mix[6]; };
static inline uint32_t cover_mix(uint32_t m) { return (m * 147 + 28) >> 6; } /* 0 2 5 7 9 11 14 16 */

#endif
