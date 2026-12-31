/* What the folders on show as tiles look like. The covers are looked for and made by parts that are only in memory for that
 * (coverart.h); here are the four in sight. */
#ifndef A02_COVERS_H
#define A02_COVERS_H
#include <stdint.h>

#define COVER 96
#define CSLOTS 4 /* tiles in sight */
#define COVER_SONG 515 /* instead of an entry: the song cover_of, at half size. It has the last of the four places (link.ld).. */
#define COVER_LARGE 516 /* ..or at full size.. */
#define COVER_FILM 520 /* ..or a film, + 4 for each row above it in the list.. */
#define COVER_BOOK 560 /* ..or no cover at all: + entry i of a short list of books, below which something is told of that one */
extern const char *cover_of[2]; /* its folder, its name */
struct box { uint8_t x, y, w, h; };
extern struct box cover_at;     /* and where it is, at which size: 48, 72 or 96 pixels */
#define has_cover(i) (browse == PHOTOS || ent_kind(i) == K_DIR) /* and how much is in it is told: each folder, and the photos beside them */
int cover_there(int i);         /* the picture of entry i can be drawn */
void cover_draw(int i, int x, int y); /* the picture of entry i. A tile has it at half size, unless it is the only one */
void covers_ready(void);        /* sees whether anything is remembered: before, on Home, so that Music opens at once */
void covers_look(int top);      /* before these tiles are drawn: takes what is remembered of them. -1: there are none, and the wallpaper comes back */
int cover_step(int top);        /* looks further, for a while; the entry whose tile is to be drawn again, or -1 */
void cover_tell(int top);       /* below that list, while it is drawn: what is known of that book by now */
void covers_drop(void);         /* their memory, or that of the parts, is needed */
extern uint8_t covers_wait;     /* not all in sight are what they will be */
extern char covers_line[CSLOTS][16]; /* how much is in the folder of entry i, at i % CSLOTS: "24 songs". It is counted on the way to the cover; until then empty.
                                    * Of a film: one text for all that is known of it */
#define BESIDE_W 61             /* the room beside the picture in a wide tile */
extern uint8_t cover_part;      /* this one is where the wallpaper was: that comes from the firmware image meanwhile (style.c) */
#define A_PROGRAM 255           /* ..or a program that works under Now playing (app.c) */

#endif
