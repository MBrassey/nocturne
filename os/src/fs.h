#ifndef A02_FS_H
#define A02_FS_H
#include "ff.h"

/* Beside FatFs (fs.c): files and folders by their entry in a folder. f_open() and f_opendir() look for a path from the top each time,
 * and in a folder with a thousand songs that takes longer than reading one of them. */
int f_found(DIR *d, FIL *f);          /* opens what f_readdir(d) has found last, to be read; for a folder f->obj is what a DIR needs. 0 = it is empty */
FRESULT f_goto(DIR *d, DWORD at); /* f_readdir(d) goes on at this d->dptr from before */

/* For Files, which changes them. Two names may differ in nothing but their case, and one may be too long for a path. So a file is known
 * by the place of its entry in the folder, and nothing is said about it by its name. */
static inline DWORD f_place(const DIR *d) { return d->blk_ofs != 0xffffffff ? d->blk_ofs : d->dptr - (d->sect ? 32 : 0); } /* of what f_readdir(d) has found last */
FRESULT f_openat(DIR *d, DWORD place, FIL *f); /* to be read; f_readdir(d) goes on behind it */
/* Takes an entry away and frees what belongs to it, read-only or not. A folder has to be empty. `run` is to work with. FR_TIMEOUT: the
 * beginning of a large file is freed, and it is that much shorter. The next call goes on. */
FRESULT f_remove(DIR *d, DWORD place, DWORD (*run)[2], UINT runs);
FRESULT f_moveat(DIR *d, DWORD place, const char *path); /* to that folder and name on the same drive; FR_EXIST: there is one */
FRESULT f_settle(FATFS *fs); /* writes what is still to be written */
FRESULT f_unload(FATFS *fs); /* only the sector that FatFs has in memory, if it was changed: else that is written when the next one is needed */
FRESULT write_well(FIL *f, const void *from, UINT bytes, UINT *done); /* f_write() beside a song (player.c) */
FRESULT f_where(DIR *d, FIL *f, const char *path, DWORD *place); /* f, which is open, is this one: opens its folder, but not to read it */
void f_name(DIR *d, char *name); /* of what f_readdir(d) has found just now, also if FILINFO has no room for it: up to 765 bytes. Not if it has a short one alone */

/* f_close() for a file that has been written over. If it is as long as before, nothing changes in its folder, and its entry there is left
 * alone: that is one write instead of two or three, and one place less where the power may go away. */
FRESULT f_done(FIL *f, FSIZE_t was);

/* f_lseek() to the end of a file and f_write() failed, and are tried once more with f, a copy of what it was before. By then FatFs had
 * taken clusters that f knows nothing of: they are used now, and not others. */
void f_again(FIL *f, const FIL *tried);

/* While filejob.c changes a storage, the sector before its tables begins with FILES_BUSY. No file system uses that place:
 * what lies there on FAT32 and exFAT is only for the start of the tables to be at a round number, and before the others is the end
 * of the gap behind the list of partitions. Without such a list there is none: 0, the system's own first sector. */
#define FILES_BUSY 0x59535542u /* "BUSY" */
static inline uint32_t note_at(const FATFS *fs)
{
	uint32_t begin = (uint32_t)(fs->fs_type < FS_FAT32 ? fs->volbase : fs->fatbase);
	return begin - (begin > 0);
}
/* Is it to be put in order before anybody else writes there? The rest of a big file can wait. */
enum { NOTE_HALF = 49, NOTE_REST = 2 };
static inline int note_open(const uint32_t *note) { return *note == FILES_BUSY && ((const uint8_t *)note)[NOTE_HALF] != NOTE_REST; }

/* A drive that cannot be written any more: what waits for it in memory is dropped. Else nothing could be read from there either, as it goes first. */
void f_drop(int drive);

#endif
