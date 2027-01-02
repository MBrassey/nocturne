/* Where long recordings were left (audiobooks, podcasts, mixes), and how fast they were played: the last 63, in a small file, wherever
 * the player keeps what it has to remember. In memory are only the last four, until they are saved. */
#ifndef A02_PLACES_H
#define A02_PLACES_H

#include <stdint.h>

/* The file (own_file()). It has one sector twice, written one after the other: losing power leaves one of them. */
#define PLACES_OF_SONGS "/A02OS.PLC"
#define PLACES_KEPT 63
struct place {
	uint32_t key; /* 0 = none. The lowest four bits are the speed */
	uint32_t secs : 18, part : 14;
};
struct place_table {
	struct place p[PLACES_KEPT]; /* the latest first */
	uint32_t none, sum;          /* sum_until() of p */
};
_Static_assert(sizeof(struct place_table) == 512, "size");
#define LATEST 4
extern struct place latest[LATEST]; /* those in memory: the file does not have them yet. Also changed by namejob.c */
static inline uint32_t place_key(uint32_t name, uint32_t size, int store) { return (name + size * 2 + (uint32_t)store) << 4; } /* name: name_sum(, 32) */

void place_recall(void);  /* A song has just been opened (player.h). If nobody has said where it is to begin: there */
void place_note(void);    /* It has got to set.secs; that counts after half a minute. 0 = the next time from the beginning */
void places_save(void);   /* What is not in the file yet goes there */

#endif
