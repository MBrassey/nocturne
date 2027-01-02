/* Parts of the system that are in memory only while they are needed: programs (app.h), decoders (codec.h) and the wallpaper.
 * They are files of the firmware image (tools/image.py), or of an update (update.h), like the system itself, and read the way the boot
 * loader reads that. */
#ifndef A02_LOAD_H
#define A02_LOAD_H
#include <stdint.h>
#include <string.h>
#include "gfx.h" /* strip */

/* The file is at `to`, and its checksum is right: returns its length. The list of files is read there first, as much
 * at a time as there is room (a sector at least). 0 = it is not there or damaged, or the system was started over USB.
 * What is left of the room is zeros then. The variables of a part lie there (link.ld), and begin like all others. So nothing else may be in it. */
uint32_t load(const char *name, void *to, uint32_t room); /* name: 8 + 3 letters, without the dot */
#ifndef SIM
/* load() for places that the storage does not reach, behind the variables of programs (link.ld), or that are no whole number of its blocks of 512 bytes:
 * by way of the first 2 KB of strip, which are free while nothing is drawn. 1 = it is there */
static inline int load_by_strip(const char *name, void *to, uint32_t most)
{
	if (!load(name, strip, 2048))
		return 0;
	memcpy(to, strip, most);
	__asm__ volatile("dsb\n isb"); /* it may be code */
	return 1;
}
extern uint8_t app_words[], __app_words_most[]; /* the constants of the Clock, and of Alarms, all their texts among them */
#define sim_strip(name) ((void)0)
#else
void sim_strip(const char *name); /* this part has run in strip: has it been there to the end? */
#endif
/* Sectors of the version that runs, the installed one or an update, counted as in its list of files. 0 = read. Nobody but load.c uses
 * nand_system(): the maker's letters are in the image alone. */
int load_sectors(uint32_t sector, uint32_t count, void *to);
extern uint32_t load_wall; /* the first one of the wallpaper, or 0 if nothing can be read.. */
#define WALL_SECTORS 21    /* ..and behind so many of them the short messages of the shell begin (show_toast(), tools/image.py) */
int load_rare(void *to); /* what is AT_RARE (hw.h); 1 = it is there. It is read so often that nobody looks for it each time */
#define RARE_BYTES 3072 /* so many at the most; image.py and link.ld know that, too */
/* Finds out where all that is, once the storage answers, and reads the fifth part of the system: functions that are there from then on, and that only what
 * load() brings calls (link.ld). Nothing is loaded before that, and without that part the system does not go on, unless nothing can be loaded at all. */
void load_begins(void);

/* For files of which only a part is needed at a time. Where one begins, for image_read(): one of ours in the version that runs, one of the
 * maker's in the installed one. 0 = it is not there, or not `bytes` long (0 = however long it is). Only while the system starts (AT_START). */
uint32_t image_file(const char *name, uint32_t bytes);
int image_read(uint32_t at, void *to, uint32_t n); /* from byte `at` of it on, to any place in memory; 1 = done */

#endif
