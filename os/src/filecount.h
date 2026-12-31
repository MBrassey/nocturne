/* How much of a storage is in use, counted a bit at a time: many file systems do not know it themselves, and what a FAT32 card says about
 * itself may be wrong, as other devices delete songs and do not care. For files.c and fileask.c, each has this for itself. */
#ifndef A02_FILECOUNT_H
#define A02_FILECOUNT_H
#include "ff.h"
#include "diskio.h"
#include "gfx.h"

struct count { uint32_t at, end, used, last; }; /* clusters; last: the newest one when it began */

static void count_begin(FATFS *fs, struct count *c)
{
	uint32_t all = fs->n_fatent - 2;
	DWORD n;
	c->at = 0;
	c->last = fs->last_clst;
	c->end = fs->fs_type == FS_EXFAT ? all : fs->n_fatent; /* clusters are counted in the list of them, or in a bit for each */
	c->used = all - c->end; /* the first two of a FAT are always in use, and mean nothing */
	if (fs->fs_type == FS_FAT12) { /* no more than 4 KB: FatFs does it at once */
		c->end = 0;
		f_getfree(fs->pdrv ? "1:" : "", &n, &fs);
	}
}

/* 4 KB of it more. 0 = it cannot be read */
static int count_on(FATFS *fs, struct count *c)
{
	int bits = fs->fs_type == FS_EXFAT ? 1 : fs->fs_type == FS_FAT16 ? 16 : 32;
	uint32_t *w = (uint32_t *)strip, per = fs->ssize * 8u / (uint32_t)bits; /* clusters in a sector */
	uint32_t want = 4096u / fs->ssize, left = c->end - c->at;
	want = want < (left + per - 1) / per ? want : (left + per - 1) / per;
	if (disk_read(fs->pdrv, (BYTE *)w, (bits == 1 ? fs->bitbase : fs->fatbase) + c->at / per, want) != RES_OK)
		return 0;
	want = want * per < left ? want * per : left;
	c->at += want;
	if (bits == 1) {
		for (; want; w++) { /* a word at a time: how many of its bits are set? */
			uint32_t v = want < 32 ? *w & ((1u << want) - 1) : *w;
			want -= want < 32 ? want : 32;
			v -= v >> 1 & 0x55555555;
			v = (v & 0x33333333) + (v >> 2 & 0x33333333);
			c->used += ((v + (v >> 4)) & 0x0f0f0f0f) * 0x01010101 >> 24;
		}
	} else {
		for (uint32_t i = 0; i < want; i++)
			c->used += bits == 16 ? ((uint16_t *)w)[i] != 0 : (w[i] & 0x0fffffff) != 0;
	}
	if (c->at == c->end && c->last == fs->last_clst) { /* else a recording goes on meanwhile: about right, but not exact */
		fs->free_clst = fs->n_fatent - 2 - c->used;
		if (fs->fs_type == FS_FAT32) /* it is to be written there, too, with the next that is */
			fs->fsi_flag |= 1;
	}
	return 1;
}

#endif
