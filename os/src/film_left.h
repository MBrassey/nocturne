/* Where films were left: the file of videos.c, for others who change something in it (namejob.c) */
#ifndef A02_FILM_LEFT_H
#define A02_FILM_LEFT_H
#include <stdint.h>

/* A place in the file, and how much lies before it: how many pictures, and bytes of sound (AMV: samples) */
struct spot { uint32_t at, n[2]; };

#define PLACES_FILE "/A02OS.VID" /* where own_file() says; and other_file() may be there, too */
#define FILMS 15
#define SECTOR 512
extern struct places {
	union {
		uint32_t sum;       /* in the file */
		uint32_t unwritten; /* in memory: so many of the first films are in no file yet */
	};
	uint32_t turn;       /* counts how often it was written. The file has the last two, each in a sector of its own */
	uint32_t how;        /* films are watched: LEFT, WHOLE, TURNED (film_head.h) */
	struct { uint32_t film; struct spot at; } of[FILMS]; /* the latest first */
} places;

#ifndef FILM_HERE
#define FILM_HERE /* where a program has room for what is not in the midst of another function anyway */
#endif

FILM_HERE static inline uint32_t places_sum(const struct places *p)
{
	uint32_t sum = 0;
	for (const uint32_t *w = &p->turn; w < (const uint32_t *)(p + 1); w++)
		sum = (sum ^ *w) * 16777619u + 1;
	return sum;
}

static inline uint32_t film_key(uint32_t name, uint32_t size) { return (name ^ size) | 1; } /* what it is known by there. name: name_sum(, 32) */

#endif
