/* The two wires that the radio's chip shares with the motion sensor. */
#ifndef A02_WIRES_H
#define A02_WIRES_H
#include <stdint.h>

/* Writes n bytes to a chip, then reads m from it; 0 = no answer. Half a millisecond; nothing else can come in between. */
int wires(int chip, const uint8_t *out, int n, uint8_t *in, int m);

void wires_free(void); /* at the start, before anything else: a chip may still hold one of them */

#endif
