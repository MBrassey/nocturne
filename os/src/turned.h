/* Which way round somebody holds the player, for pages that turn with it (photos.c, videos.c, shelf.c).
 *
 * A page never turns by itself: the player has to be held clearly another way for half a second. One that lies flat, stands on its head or is somewhere
 * in between changes nothing. And two cases are not what the sensor says:
 *
 * - Who lies on their side holds the player as they see it, and for the sensor it is turned. So a page only turns once the player has been held upright
 *   while the page stood upright (UP).
 * - A film that is wider than high begins turned, before anybody has turned the player. So a page only stands up once the player has lain (LAIN). */
#ifndef A02_TURNED_H
#define A02_TURNED_H
#include "steps.h"

enum { RIGHT, LEFTWARD, UPRIGHT }; /* how a page lies: with the buttons to its right, to its left, or below it */

/* A page is opened that would lie as `view`. goes_on: after another one of these, and not after one that always stands upright. Returns how it is to lie */
int turned_begin(int view, int goes_on);
/* How the page is to lie from now on. To be asked often */
int turned(int view);
void turned_end(void);

/* As it is held at this moment. -1 = that is not clear (note_how() in steps.c) */
static inline int lies_now(void) { return (int)(pace.lies & 3) - 1; }
#endif
