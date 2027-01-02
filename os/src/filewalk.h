/* The way through everything that was chosen in Files. fileask.c goes it first, to count, and filejob.c again, to do it. */
#ifndef A02_FILEWALK_H
#define A02_FILEWALK_H
#include "files.h"
#include "player.h"
#include "codec.h"
#include "nand.h"
#include "sd.h"

enum { LEVELS = 32 };
static struct job job;
static uint8_t what;         /* job.what; filejob.c: of the storage that is worked on now, as a move to the other one is copying and deleting */
static DIR level[LEVELS];    /* the folder it is in, and those inside it on the way down */
static uint32_t at[LEVELS];  /* the place of the one it is about, in each */
static uint16_t cut[LEVELS]; /* how much of `path` leads there */
static char path[1024];      /* where that one goes, or is: a folder has less than 256 bytes, and the name of a file in it up to 765 */
static int deep;
static uint8_t begun;        /* 1 = the one chosen, 2 = what goes along with it */
static FATFS *fs;            /* what is written to */
static void music(void);         /* the song reads on: each has its own */
static void whole_name(char *s); /* fno.fname has no room for more than 255 bytes. s: all of it */

/* A damaged folder has names that cannot be written: with signs in them that no system takes, or of nothing but dots. Dots and
 * spaces at the end go, as FatFs has it. */
static int nameless(char *s)
{
	char *begin = s, *end = s;
	while (*s) {
		if ((uint8_t)*s < ' ' || strchr("*:<>|\"?\\/\x7f", *s))
			return 1;
		if (*s != '.' && *s != ' ')
			end = s + 1;
		s++;
	}
	*end = 0;
	return end == begin;
}

enum { OVER, A_FILE, FOLDER, LEFT, WRONG, NAMELESS, TOO_BIG };
/* The next one: fno, at[deep], path. A folder comes twice, before what is in it and (LEFT) after that. NAMELESS, TOO_BIG: it can't be
 * written there, and what is in such a folder does not come. */
static int walk(void)
{
	FRESULT r;
	FIL f;
	if (!deep) {
		uint32_t place = job.place[begun];
		if (place == NONE)
			return OVER;
		r = f_opendir(&level[0], file_dir);
		while (r == FR_OK && (r = f_readdir(&level[0], &fno)) == FR_OK && fno.fname[0] && f_place(&level[0]) != place)
			music();
		if (begun++) { /* it is called like the one chosen, whatever that is called there, and has an ending of its own */
			const char *end = strrchr(fno.fname, '.');
			if (r != FR_OK || !end)
				return WRONG;
			strcpy(strrchr(path, '.'), end);
			at[0] = place;
			return A_FILE;
		}
		if (r == FR_OK && strcmp(fno.fname, file_name))
			return WRONG;
		strcpy(path, what == JOB_DELETE ? file_dir : job.to);
		size_t n = strlen(path);
		cut[0] = (uint16_t)(n - (n && path[n - 1] == '/'));
	} else {
		r = f_readdir(&level[deep], &fno);
		if (r == FR_OK && !fno.fname[0]) {
			deep--;
			return LEFT;
		}
	}
	if (r != FR_OK)
		return WRONG;
	at[deep] = f_place(&level[deep]);
	int folder = fno.fattrib & AM_DIR;
	char *s = path + cut[deep];
	if (cut[deep] < sizeof(file_dir)) { /* what is deleted may be in a longer one */
		*s++ = '/';
		strcpy(s, fno.fname);
	}
	if (what < JOB_DELETE) {
		int within = what == JOB_MOVE && !job.moving; /* then only the one chosen gets a new entry */
		if (!folder || within)
			whole_name(s);
		if (!(within && deep) && nameless(s))
			return NAMELESS;
		if (folder && strlen(path) >= sizeof(file_dir)) /* nobody could open it */
			return within ? WRONG : NAMELESS;
		if (!folder && !within && fs->fs_type != FS_EXFAT && fno.fsize > 0xfffffc00) /* it is written in whole sectors */
			return TOO_BIG;
	}
	if (!folder)
		return A_FILE;
	if (deep == LEVELS - 1 || !f_found(&level[deep], &f))
		return WRONG;
	level[++deep].obj = f.obj;
	cut[deep] = (uint16_t)strlen(path);
	return f_readdir(&level[deep], 0) == FR_OK ? FOLDER : WRONG; /* from its beginning */
}

/* What is there already, where this one goes? 0 = nothing of that name. EMPTY: a file with nothing in it, though this one has
 * something. That is left of a song if the card was pulled out, and a computer wrote to it before it was put in order. */
enum { EMPTY = 100 };
static int there_is(void)
{
	DIR d;
	FIL f;
	if (f_opendir(&d, path) == FR_OK)
		return FOLDER;
	FRESULT r = f_open(&f, path, FA_READ | FA_WRITE);
	return r == FR_DENIED ? A_FILE : r != FR_OK ? 0 : f_size(&f) || !fno.fsize ? A_FILE : EMPTY; /* DENIED: read-only */
}

/* Is the song that is open, or is to go on, the one chosen or inside it? Then what follows in its path, or 0. A list that it was played
 * from may have other capitals. */
static const char *chosen_song(void)
{
	static char other[520];
	path_join(path, file_dir, file_name);
	path_join(other, play_dir, play_name);
	const char *rest = beyond(other, path);
	return rest && play_name[0] && (!*rest || *rest == '/') ? rest : 0;
}

/* Does the music have to stop for it? One write to the player's own storage may take two seconds (1); and a song that is paused is
 * an open file, which cannot be moved or deleted (2). */
static int stops(int what)
{
	if (!song_file.obj.fs)
		return 0;
	if (what != JOB_COPY && chosen_song())
		return 2;
	return store_of(what == JOB_DELETE ? file_dir : job.to) == OWN || (what == JOB_MOVE && store_of(file_dir) == OWN);
}

#endif
