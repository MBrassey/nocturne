/* Playlists: M3U, M3U8 and PLS files, wherever they lie, and Favorites, which is one of them. library.c shows and plays them like
 * folders. */
#ifndef A02_LISTS_H
#define A02_LISTS_H
#include <stdint.h>
#include <string.h>
#include "ff.h"
#include "gfx.h"

/* A text of any length, line by line: UTF-8, UTF-16 or Windows-1252. One at a time, and never while something is drawn: what is
 * needed of it lies in the drawing buffer. */
struct work {
	uint8_t in[516];  /* a part of the file */
	char line[1024];  /* what text_line() has read, as UTF-8; of a line that is too long the end */
	char written[1024]; /* an entry as it is in the list: in `line`, "%20" and the like have become letters */
	char path[1280];  /* the folder that list_find() has found */
};
#define WORK ((struct work *)(void *)strip)
void text_begin(FIL *f, const char *path); /* path: where to find it again when the card fails; or 0 */
int text_line(void);  /* the next line that is not empty: its length; 0 = that was all */
extern struct reader {
	FIL *file;
	const char *path;
	uint32_t at, end; /* of what is in WORK->in */
	int wide;      /* two bytes for a character: the first byte of the mark that says so. 0xff = the lower one comes first */
	uint32_t line; /* where in the file the line begins */
} reader;

/* The list that is being read. */
uint32_t list_open(const char *path); /* its length in bytes + 1; 0 = it cannot be read. The path has to stay where it is */
int list_next(void);   /* the next entry: how many that makes; 0 = that was the last */
#define MOST_ENDS 12   /* of a path from another computer that many ends are tried, the longest first, and the whole */
int list_take(int n);  /* reads up to entry n, from 0 on; 1 = and list_find() */
char *list_name(void); /* the entry's name: that of its song */
static inline int list_is_pls(const char *path) { return (path[strlen(path) - 1] | 32) == 's'; } /* in the others "File1=" is part of a name */
int list_letters(char *path); /* some programs write all paths like web addresses. Puts in the letters for "%20" and the like; 1 = there were some */
int list_plays(void);  /* it could be the song that plays, by its name */
int list_find(void);   /* looks for its song: 1 = there, in the folder WORK->path */

/* The one that plays; "" = none, but the songs of a folder. np_idx is the song's place in it. A program that wants songs from
 * anywhere to be played writes a list of them, one path a line, and calls play_from() (app.h). */
extern char play_list[256];
#define QUEUE "/.queue.m3u8" /* that is what this name is for, with own_file(): it is not on show */

/* Where nothing can be written, they are kept here until the player is switched off, but only as sums (song_sum()): for each one that is to
 * play, the folders are looked through. */
#define IN_MEMORY "*" /* in place of the path of that list */
#define MOST_WAITING 256
extern struct waiting { uint32_t n, song[MOST_WAITING]; } waiting; /* song k is in song[(uint8_t)k] */

/* Favorites: a list like any other, in the player itself (own_file()) unless there is one on the card already. */
void fav_look(void);   /* finds out whether the song that plays is */
extern int favourite;  /* one of them, or will be; -1 = not known yet */
extern int fav_due;    /* 1 = it has to be put in, or taken out. settings_save() does it, or the end of the song, by */
void fav_save(void);

#endif
