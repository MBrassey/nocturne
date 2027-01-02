#ifndef A02_NEWFILE_H
#define A02_NEWFILE_H
/* Files with a version of the system: how they are found, for updateapp.c, for what is on show while the player charges, and for Files */
#include <string.h>
#include "fs.h"
#include "hw.h"
#include "library.h"
#include "player.h"
#include "update.h"

/* By its name. A Mac puts one with a dot in front beside each file. */
static inline int version_name(const char *name)
{
	uint32_t n = strlen(name);
	return n > 9 && *name != '.' && same_name(name + n - 9, ".nocturne");
}
static inline int is_version(const FILINFO *info) { return !(info->fattrib & AM_DIR) && version_name(info->fname); }

/* All that may be one, one after the other: in the main folder of a storage, or, if it goes deep, in the folders there. Who always copies into Music copies
 * this there, too. */
struct walk {
	DIR top, in;
	FILINFO info;        /* what was found, and where: */
	char path[4 + 2 * sizeof(((FILINFO *)0)->fname)];
	uint16_t main, name; /* so much of that is the storage, and the storage with the folder */
	uint8_t deep, inside;
	uint32_t since, ms;  /* it ends after so long */
};
static inline DIR *walk_dir(struct walk *w) { return w->inside ? &w->in : &w->top; } /* there f_readdir() has just found it */

static inline int walk_begin(struct walk *w, int store, int deep)
{
	strcpy(w->path, store == OWN ? "1:/" : "/");
	w->main = (uint16_t)strlen(w->path);
	w->deep = (uint8_t)deep;
	w->inside = 0;
	return f_opendir(&w->top, w->path) == FR_OK;
}

/* A mail or a phone may have given it another name. Then the way it begins tells. Only what is as long as one can be is looked into: one file in 500. */
static inline int is_renamed(struct walk *w)
{
	uint32_t first[2], sectors = (uint32_t)(w->info.fsize / 512);
	FIL f;
	UINT n;
	return !(w->info.fsize % 512) && sectors > 16 && sectors <= UPDATE_OURS * UPDATE_STEP && *w->info.fname != '.' && f_found(walk_dir(w), &f) &&
		f_read(&f, first, sizeof(first), &n) == FR_OK && n == sizeof(first) && !memcmp(first, UPDATE_MAGIC, sizeof(first));
}

static inline int walk_next(struct walk *w)
{
	while (clock_ms() - w->since < w->ms) {
		FIL f;
		player_fill();
		wdt_feed();
		if (f_readdir(walk_dir(w), &w->info) != FR_OK || !*w->info.fname) {
			if (!w->inside)
				return 0;
			w->inside = 0;
			continue;
		}
		strcpy(w->path + (w->inside ? w->name : w->main), w->info.fname);
		if (!(w->info.fattrib & AM_DIR)) {
			if (w->deep == w->inside && (is_version(&w->info) || is_renamed(w)))
				return 1;
		} else if (w->deep && !w->inside && !(w->info.fattrib & (AM_HID | AM_SYS)) && *w->info.fname != '.' && f_found(&w->top, &f)) {
			w->name = (uint16_t)(strlen(w->path) + 1);
			strcpy(w->path + w->name - 1, "/");
			w->in.obj = f.obj;
			w->inside = f_readdir(&w->in, 0) == FR_OK; /* from its beginning */
		}
	}
	return 0;
}

#endif
