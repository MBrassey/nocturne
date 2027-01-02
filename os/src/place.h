/* How much room there is for recordings, and where one is to begin in the player's own storage: with a block of the flash, for what
 * is written from there on, page after page, is never copied (nand.h). For the programs that record: each has this for itself, as
 * only one of them is in memory. */
#ifndef A02_PLACE_H
#define A02_PLACE_H
#include "ff.h"
#include "diskio.h"
#include "library.h"
#include "nand.h"
#include "settings.h"

#ifndef PLACE_CODE
#define PLACE_CODE
#endif
#define PLACE_BUF 4096
#define PLACE_LEAST 16 /* MB: a whole block is in it, wherever it lies */
#define PLACE_MOST 256 /* that is enough: an hour and a half, or half of that in stereo */
#define PLACE_SPARE (8 << 10) /* KB. The own storage is not filled to the brim: the system keeps its lists and settings in it */
#define PLACE_SCARCE (16 << 10) /* KB: 5 minutes as WAV, 10 of the radio, or one of Pulse. With less the other storage is better, if that has more */

/* KB for recordings where this folder is, or belongs; -1 if nobody knows: to count them on a card would take half a minute. In the player itself it takes a
 * second at most, and only once, when there is less than 32 MB (docs/dev/files.md) */
PLACE_CODE static int place_room(const char *dir)
{
	DIR d;
	DWORD n;
	int own = store_of(dir) == OWN;
	const char *root = own ? "1:/" : "/";
	if (f_opendir(&d, root) != FR_OK)
		return -1;
	FATFS *fs = d.obj.fs;
	if ((!own && fs->fs_type == FS_FAT32 && fs->free_clst > fs->n_fatent - 2) || f_getfree(root, &n, &fs) != FR_OK)
		return -1;
	int room = (int)(n * fs->csize / 2 * (fs->ssize / 512u));
	return !own ? room : room > PLACE_SPARE ? room - PLACE_SPARE : 0;
}

/* The folder for the next one: rec_dir(), but on the other storage if there is hardly any room; 0 = none takes anything. A card that has refused one is only
 * asked again if there is no room at all */
PLACE_CODE static __attribute__((unused, noinline)) const char *place_dir(void)
{
	const char *dir = rec_dir(), *other = other_file(dir);
	if (!dir || !can_write(store_of(other)))
		return dir;
	int here = place_room(dir), there;
	return here >= 0 && here < PLACE_SCARCE && ((there = set.record & REC_REFUSED ? !here : place_room(other)) < 0 || there > here) ? other : dir;
}

/* It has gone wrong in this folder: where the next one goes instead, or 0. (The player's own storage closes by itself then) */
PLACE_CODE static __attribute__((unused)) const char *place_else(const char *dir)
{
	if (store_of(dir) == CARD && place_room(dir)) /* it is not just full */
		set.record |= REC_REFUSED;
	const char *next = place_dir();
	return next != dir ? next : 0;
}

/* What to say when one is saved: `text`, or where it is if that is not where they are to go */
PLACE_CODE static __attribute__((unused)) const char *place_said(int own, const char *text)
{
	return own != !(set.record & REC_PLAYER) || !HAS(!own) ? text : own ? "Saved in the player" : "Saved on the card";
}

/* Goes through the table of the file system once, from where FatFs would look next to the first free place that is large enough, or
 * else for the largest one: up to a few seconds. The answer is for chain_begin(). 0 = any. buf: PLACE_BUF bytes in reach of the DMA. */
PLACE_CODE static __attribute__((unused)) DWORD place_find(const char *dir, uint32_t *buf)
{
	DIR d;
	if (store_of(dir) != OWN || f_opendir(&d, "1:/") != FR_OK)
		return 0;
	const FATFS *fs = d.obj.fs;
	uint32_t twice = fs->ssize / 512, mb = 2048 / (fs->csize * twice), best = 0, row = 0, have = ~0u;
	DWORD c = fs->last_clst, at = 0;
	for (DWORD left = fs->n_fatent; left && best < PLACE_MOST * mb; left--) {
		if (++c >= fs->n_fatent || c < 2) {
			c = 2;
			row = 0;
		}
		if (fs->fs_type != FS_FAT32) { /* only the player's own system is known here: the others get the next block, free or not */
			at = c;
			break;
		}
		if (c / (PLACE_BUF / 4) != have) {
			have = c / (PLACE_BUF / 4);
			if (disk_read(fs->pdrv, (BYTE *)buf, fs->fatbase + have * (PLACE_BUF / fs->ssize), PLACE_BUF / fs->ssize) != RES_OK)
				return 0;
		}
		row = buf[c % (PLACE_BUF / 4)] & 0x0fffffff ? 0 : row + 1;
		if (row > best && row >= PLACE_LEAST * mb) {
			best = row;
			at = c + 1 - row;
		}
	}
	if (!at)
		return 0;
	at += 8; /* for other files meanwhile: chain.h */
	uint32_t lba = (uint32_t)(fs->database + (LBA_t)(at - 2) * fs->csize) * twice;
	return at + (nand_block(lba) - lba) / (fs->csize * twice) - (fs->fs_type != FS_EXFAT);
}

#endif
