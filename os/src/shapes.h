/* The picture of Pulse (pulseapp.c): up to four shapes of light, one in the other, that turn once in a bar. A corner that passes the top flashes:
 * light runs out along its two edges, and a ring opens around it. It lies in the same part of the image as the instrument (synth.c). */
#ifndef A02_SHAPES_H
#define A02_SHAPES_H
#include "synth.h"

/* Their part of the display. It begins in the title line, which is empty in the middle: there a ring opens around the corner that sounds */
#define TOP 11
#define SHAPES_H 126
#define NONE (-1)

struct view {
	const struct pattern *is;
	uint32_t turn, bar_ms;       /* how far they have turned, 32 bits are once round; and how long that takes */
	uint32_t since[SHAPES];      /* so many ms ago each was struck by hand */
	int side, up;                /* how the player is held: the outer ones are further away. -256 to 256 */
	int chosen, runs;            /* the one that lies in light, or NONE; whether they turn */
};
void shapes_start(void);             /* once */
void shapes_look(const struct view *v); /* before each picture */
void shapes_ground(void);            /* in the scene: what lies beneath everything */
void shapes_part(void);              /* and they themselves */
void shapes_small(int who);          /* only one, in the title */
uint16_t shape_colour(int who);

#endif
