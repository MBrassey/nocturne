/* How much room there is for recordings, and where one is to begin in the player's own storage: with a block of the flash, for what
 * is written from there on, page after page, is never copied (nand.h). For the programs that record: each has this for itself, as
 * only one of them is in memory. */
#ifndef A02_PLACE_H
#define A02_PLACE_H
#include "ff.h"
#include "diskio.h"
#include "library.h"
#include "nand.h"

#define PLACE_BUF 4096
#define PLACE_LEAST 16 /* MB: a whole block is in it, wherever it lies */
#define PLACE_MOST 256 /* that is enough: an hour and a half, or half of that in stereo */
#define PLACE_SPARE (8 << 20) /* bytes. The own storage is not filled to the brim: the system keeps its lists and settings in it */

/* Bytes for recordings, or -1 if a card does not know: to count them there would take half a minute */
static int64_t place_room(const char *dir)
{
	DIR d;
	DWORD n;
	if (f_opendir(&d, dir) != FR_OK)
		return -1;
	FATFS *fs = d.obj.fs;
	int own = fs->pdrv == OWN;
	f_closedir(&d);
	if ((!own && fs->fs_type == FS_FAT32 && fs->free_clst > fs->n_fatent - 2) || f_getfree(own ? "1:" : "", &n, &fs) != FR_OK)
		return -1;
	int64_t room = (int64_t)n * fs->csize * fs->ssize;
	return !own ? room : room > PLACE_SPARE ? room - PLACE_SPARE : 0;
}

/* Goes through the table of the file system once, from where FatFs would look next to the first free place that is large enough, or
 * else for the largest one: up to a few seconds. The answer is for chain_begin(). 0 = any. buf: PLACE_BUF bytes in reach of the DMA. */
static DWORD place_find(const char *dir, uint32_t *buf)
{
	DIR d;
	if (store_of(dir) != OWN || f_opendir(&d, dir) != FR_OK)
		return 0;
	const FATFS *fs = d.obj.fs;
	uint32_t twice = fs->ssize / 512, mb = 2048 / (fs->csize * twice), best = 0, row = 0, have = ~0u;
	DWORD c = fs->last_clst, at = 0;
	f_closedir(&d);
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
