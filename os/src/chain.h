/* A long recording in the player's own storage, as one file without a break.
 *
 * What is recorded goes there page after page, for which nothing has to be copied. But a block of 8 MB in which anything else
 * changes is copied after about 250 changes (nand.h), for one or two seconds, and no recording can wait so long. FatFs links the
 * clusters of a file one by one, and writes to its table six times every 8 MB for that: after an hour or two it would be so far.
 * So here they are linked in advance, in one go for as much again as the recording has by now, up to 128 MB: six writes, too.
 * What is left of that at the end is given back; after a cut it belongs to the file until that is deleted.
 * Meanwhile the storage says that nobody knows how much is free, and not a number that would be wrong for ever after a cut.
 *
 * On a card all this is as with FatFs alone. For the two that record, tapes.c and recorder.c: each has this for itself, as only one
 * of them is in memory. */
#ifndef A02_CHAIN_H
#define A02_CHAIN_H
#include "ff.h"
#include "diskio.h"
#include "library.h" /* OWN */
#include "nand.h"

#define CHAIN_PAGE 16384u
#define CHAIN_ENDS 0x0fffffffu /* in the table, where otherwise the next cluster is; 0 = free */
#define CHAIN_NEAR 100         /* clusters: at least three pages, however small they are, for not every moment is good */
_Static_assert(CHAIN_NEAR < FF_MIN_SS / 4, "the end is in the last sector there was before, or chain_end() would miss some");

static struct {
	uint32_t *page;     /* free whenever a page has just been completed */
	DWORD begin;        /* the first cluster is to be looked for behind this one, or 0 */
	DWORD last;         /* so far they are linked, or 0 */
	int on;             /* 0 = from now on FatFs does it alone */
} chain;

/* The length of a file up to its last whole frame of sound, for those that have some. A program that includes this may say how */
#ifndef CHAIN_WHOLE
#define CHAIN_WHOLE(length) (length)
#endif

/* f_sync() for a file that grows: should the power go away later, it ends with a whole frame, and no player stumbles over a piece of one */
static FRESULT chain_sync(FIL *f)
{
	FSIZE_t length = f_size(f);
	f->obj.objsize = CHAIN_WHOLE(length);
	FRESULT r = f_sync(f);
	f->obj.objsize = length;
	return r;
}

/* So many sectors of the table, in both copies, from `at` on. What leads to the new ones comes last (ahead = 3), or goes first (0): a cut in
 * between only loses them. */
static void chain_put(const FATFS *fs, uint32_t at, uint32_t sectors, uint32_t ahead)
{
	for (uint32_t k = 0; k < 4; k++) {
		uint32_t rest = (k ^ ahead) / 2, copy = (k ^ ahead) % 2;
		if (copy < fs->n_fats)
			disk_write(fs->pdrv, (const BYTE *)chain.page + rest * fs->ssize, at + rest + copy * fs->fsize, rest ? sectors - 1 : 1);
	}
}

/* Behind cluster c everything free is linked up to `to`, if it goes on without a gap (ahead = 3), or becomes free again (0): as far
 * as it is in the 16 KB of the table that begin with the sector of c, and in whole sectors of it. */
static void chain_change(FIL *f, uint32_t c, uint32_t to, uint32_t ahead)
{
	FATFS *fs = f->obj.fs;
	uint32_t *table = chain.page;
	uint32_t per = fs->ssize / 4, i = c % per, n = i + 1, first = c - i, at = fs->fatbase + first / per;
	DWORD spare = fs->free_clst;
	if (fs->fsi_flag < 2) /* FatFs keeps a count of what is free there, which will be wrong from now on: it is not known, says the storage */
		fs->free_clst = 0xffffffff, fs->fsi_flag = 1;
	FRESULT r = chain_sync(f); /* and nothing of the table waits in FatFs any more */
	fs->free_clst = spare;
	if (r != FR_OK)
		return;
	fs->fsi_flag |= 2; /* that stays there, until chain_end() */
	nand_lend(0);
	if (disk_read(fs->pdrv, (BYTE *)table, at, CHAIN_PAGE / fs->ssize) == RES_OK && table[i] == (ahead ? CHAIN_ENDS : c + 1)) {
		while (n < CHAIN_PAGE / 4 && first + n <= to && !(ahead && table[n]))
			n++;
		n = n / per * per;
		if (n > i + 1) {
			chain.last = first + n - 1;
			if (fs->free_clst < fs->n_fatent) /* else nobody knows */
				fs->free_clst += ahead ? c - chain.last : chain.last - c;
			for (uint32_t k = i; k < n; k++)
				table[k] = ahead ? first + k + 1 : 0;
			table[ahead ? n - 1 : i] = CHAIN_ENDS;
			chain_put(fs, at, n / per, ahead);
			fs->winsect = (LBA_t)0 - 1; /* FatFs may have one of these sectors in memory, as it was */
		}
	}
	nand_lend(table);
}

/* A new file. page: 16 KB, for the own storage lent to that until nand_lend(0). at: place_find() */
static void chain_begin(FIL *f, void *page, DWORD at)
{
	FATFS *fs = f->obj.fs;
	chain.on = chain.last = 0;
	if (fs->pdrv != OWN)
		return;
	chain.on = fs->fs_type == FS_FAT32;
	chain.begin = at;
	nand_lend(chain.page = page);
}

/* f_write() for what is recorded. f_sync() only while nand_room() is 0 */
static FRESULT chain_write(FIL *f, const void *from, UINT bytes, UINT *done)
{
	FATFS *fs = f->obj.fs;
	uint32_t missing = nand_room(), cluster = fs->csize * fs->ssize;
	DWORD others = fs->last_clst; /* they go on looking for a place there, not behind the recording */
	if (fs->pdrv != OWN)
		return f_write(f, from, bytes, done);
	if (chain.begin)
		fs->last_clst = chain.begin;
	chain.begin = page_waits = 0;
	FRESULT r = f_write(f, from, bytes, done);
	fs->last_clst = others;
	if (missing && nand_room() == missing) /* it goes on elsewhere, with a short piece: nothing would ever complete that page */
		nand_flush();
	/* A page is complete, and FatFs will not cut off 1 KB for the end of a cluster next: that much alone would go past the memory
	 * just lent, and the page be written twice. */
	if (r == FR_OK && chain.on && f->clust + CHAIN_NEAR > chain.last && !nand_room() && (f->fptr + 1024) % cluster) {
		uint32_t was = chain.last, c = was ? was : f->clust, to = c + f->fptr / cluster + 512;
		chain_change(f, c, to < fs->n_fatent ? to : fs->n_fatent - 1, 3);
		chain.on = chain.last != was;
	}
	page_waits = 1;
	return r;
}

/* Behind the last piece, or after an error; the file is still open then */
static void chain_end(FIL *f)
{
	page_waits = 0;
	nand_flush(); /* the last piece comes before the length that includes it */
	if (f->clust < chain.last)
		chain_change(f, f->clust, chain.last, 0);
	f->obj.fs->fsi_flag = (f->obj.fs->fsi_flag & 0x80) | 1; /* the count is written again, and right */
}

#endif
