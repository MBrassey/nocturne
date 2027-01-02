#ifndef A02_AAC_H
#define A02_AAC_H
/* The decoder for AAC-LC, for the two kinds of files it comes in: with a header before each block (.aac, aac.c), and packed in
 * MPEG-4 (.m4a, m4a.c). */
#include <stdint.h>

#define AAC_BLOCK 1024 /* samples in each */
#define AAC_MOST 1536  /* bytes of a block, at most */

uint32_t aac_hz(int rate); /* from its number in the file; 0 = none we could play */
void aac_open(void);       /* song.hz is that of the file: from now on that of what comes out (halve.h) */
uint32_t aac_halved(int16_t *to, uint32_t n); /* and with that: what is left of n samples */
void aac_begin(int rate);
void aac_silence(void);    /* what follows does not go on from the last block */
/* Decodes the block at song_in + song.at, which has `bytes` or less, and sets song.channels: its length, 0 = damaged. */
uint32_t aac_block(int16_t *to, uint32_t bytes);
struct spare;
int aac_spare(struct spare *s); /* codec.h */

#endif
