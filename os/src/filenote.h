/* A card may be pulled out and the battery may be empty at any moment. So whatever is changed in the tables and folders of a storage is noted there
 * first, and either it is all done or filejob.c undoes it at the next start. That and namejob.c have this, each its own: only one of them is there. */
#ifndef A02_FILENOTE_H
#define A02_FILENOTE_H
#include <stddef.h>
#include "files.h"
#include "bits.h"
#include "codec.h"
#include "diskio.h"
#include "gfx.h"
#include "hw.h"
#include "player.h"

/* From one moment at which the file system is in order to the next, the old contents of all sectors that change are kept in
 * front of the tables (note_at()): the first one before this head, the next before that. The head is written before each change
 * and says what the sector holds before and after it. If one of them holds something else at the next start, a computer has
 * worked with the storage meanwhile, and the note is worth nothing any more. */
enum { KEEP = 44 };
static union {
	struct {
		uint32_t magic, sum, self, info; /* its own sector; what a computer changes whenever it writes: of the system's first ones */
		uint32_t free, last;             /* clusters, as FatFs counts them */
		uint32_t folder, spare, place, start; /* a file that is only half there, if `half`: folder, its entry, where it begins */
		uint64_t size;
		uint8_t spare2, half, n, room;   /* half: NOTE_REST = there is nothing else to be done. room: sectors in front of this one, for the
		                                  * old contents and, in the first, for the path of `folder` */
		uint16_t was[KEEP], is[KEEP], next[KEEP];
		uint32_t at[KEEP];
		uint32_t same;                   /* of the system's first sector what a computer does not change: is it still this one? */
	};
	uint8_t sector[1024];
} note;
_Static_assert(offsetof(__typeof__(note), same) == 492 && offsetof(__typeof__(note), half) == NOTE_HALF, "older notes");
static uint8_t old[1024] __attribute__((aligned(4)));
static uint8_t drive, calm; /* it; nothing else is under way: the music may read its file */
static FATFS *fs;       /* what is written to */
static WORD id;         /* its file system's number. A song that cannot read on has the card started anew, and that may be another one */
enum { LATER = 0x40 }; /* in fs->fsi_flag, a bit that FatFs does not know: with it the storage is told only at the end how much is free */
static int slots;       /* how many sectors there is room for; 0 = none, and it has to go without */

static uint16_t short_sum(const uint8_t *p)
{
	uint32_t h = sum(p, fs->ssize, 1);
	return (uint16_t)(h ^ h >> 16);
}

/* Reads one sector (n = 0) or writes n, past the watch below: a song on the same storage must not read on while FatFs is about to write
 * what is in its window. */
static int past(void *p, uint32_t sector, uint32_t n)
{
	int (*was)(const void *, uint32_t) = disk_watch;
	if (fs->id != id)
		return 0;
	disk_watch = 0;
	int ok = (n ? disk_write(drive, p, sector, n) : disk_read(drive, p, sector, 1)) == RES_OK;
	disk_watch = was;
	return ok;
}
static int get(void *p, uint32_t sector) { return past(p, sector, 0); }
static int put(void *p, uint32_t sector, uint32_t n) { return past(p, sector, n); }

static int head(int busy)
{
	if (!slots)
		return 1;
	note.magic = busy ? FILES_BUSY : 0;
	note.sum = 0;
	note.sum = sum(&note, 512, 1);
	return put(note.sector, note.self, 1);
}

static uint32_t info(int same)
{
	uint32_t h = 1;
	for (uint32_t i = 0; i < 2; i++) {
		if (i && (same || fs->fs_type != FS_FAT32)) /* there the second sector says how full it is */
			break;
		get(old, (uint32_t)fs->volbase + i);
		if (same) /* "in use, not clean" of the three systems, and how full it is */
			old[37] = old[65] = old[106] = old[107] = old[112] = 0;
		h = sum(old, fs->ssize, h);
	}
	return h;
}

/* memory that the controllers reach, and that is free between two pictures or two songs */
static uint8_t *room(uint32_t *n)
{
	*n = song_file.obj.fs ? 4096 : 16384;
	return song_file.obj.fs ? (uint8_t *)strip : (uint8_t *)codec_mem;
}

/* Sector s is going to be what FatFs has in its window. The answers are for diskio.c: -1 = go on. */
static int keep(uint32_t s)
{
	uint16_t next = short_sum(fs->win);
	int i = 0;
	while (i < note.n && note.at[i] != s)
		i++;
	if (i == note.n) {
		if (i > slots - 8 && fs->fs_type == FS_EXFAT && s < fs->database)
			return -1; /* nobody asks there what follows a cluster that is marked free elsewhere */
		if (i == slots || !get(old, s) || !put(old, note.self - 1 - (uint32_t)i, 1))
			return RES_ERROR;
		note.at[i] = s;
		note.was[i] = note.is[i] = short_sum(old);
		note.n++;
	} else if (drive == OWN || note.is[i] == next) { /* that storage is slow, and no computer gets hold of it alone */
		return -1;
	}
	note.next[i] = next;
	if (!head(1))
		return RES_ERROR;
	note.is[i] = next;
	return -1;
}

/* The song reads on. */
static void music(void)
{
	wdt_feed();
	player_fill();
}

/* A folder's new cluster has to be wiped, up to half a megabyte. FatFs needs only the beginning for its first entries. The rest is done
 * between its calls, where the song can read on, and before all counts as in order: from this sector on, so many. Two of them, as a folder
 * may grow while another one is made in it. */
static uint32_t bare[2][2];
static int wipe(uint32_t *b)
{
	uint32_t n;
	uint8_t *zero = room(&n);
	memset(zero, 0, n);
	n /= fs->ssize;
	n = n < b[1] ? n : b[1];
	b[0] += n;
	b[1] -= n;
	return put(zero, b[0] - n, n);
}

/* diskio.c asks before anything is written, and tells (from: 0) when a sector is about to be read. */
static int watch(const void *from, uint32_t s)
{
	static uint32_t fed;
	if (!from) { /* looking for free clusters may take long */
		if (calm && clock_ms() - fed > 15) {
			music();
			fed = clock_ms();
		}
		return -1;
	}
	if (fs->id != id)
		return RES_ERROR;
	if (from != fs->win)
		return -1;
	if (fs->wflag)
		return slots ? keep(s) : -1;
	if (s < fs->database) /* the second copy of the table */
		return -1;
	if ((s - (uint32_t)fs->database) % fs->csize == 0) { /* it is wiped sector by sector: large pieces at the first one are much faster */
		uint32_t *b = bare[bare[0][1] > 0];
		b[0] = s;
		b[1] = fs->csize;
		do
			if (!wipe(b))
				return RES_ERROR;
		while (b[1] && !slots); /* nothing would undo it */
	}
	return RES_OK;
}

/* the sectors in front of the tables that nobody uses */
static void find_room(void)
{
	uint32_t low = (uint32_t)fs->volbase + (fs->fs_type == FS_EXFAT ? 24 : 13);
	note.self = note_at(fs);
	slots = 0;
	if (fs->fs_type < FS_FAT32) { /* the gap before the partition, if no other lies there */
		low = 1;
		if (!fs->volbase || !get(old, 0))
			return;
		for (int i = 446 + 8; i < 510; i += 16) {
			uint32_t from = le32(old + i);
			if (from && from < fs->volbase)
				return;
		}
	}
	if (note.self <= low)
		return;
	uint32_t n = note.self - low, i = 0;
	n = n < KEEP ? n : KEEP;
	/* Is it empty, or our own from an earlier time? */
	if (!get(old, note.self))
		return;
	const uint32_t *w = (uint32_t *)old;
	if (w[2] != note.self || (w[0] && w[0] != FILES_BUSY)) {
		memset(note.sector, 0, sizeof(note));
		uint16_t none = short_sum(note.sector);
		note.self = note_at(fs);
		while (i <= n && get(old, note.self - i) && short_sum(old) == none) {
			music();
			i++;
		}
		n = i ? i - 1 : 0;
	} else {
		uint8_t was = old[offsetof(__typeof__(note), room)]; /* 0 = an older note */
		n = was && was < n ? was : n;
	}
	note.room = (uint8_t)n;
	slots = n < (fs->fs_type == FS_EXFAT ? KEEP : 17) ? 0 : (int)n - 1;
}

static int take_over(int s)
{
	DIR d;
	drive = (uint8_t)s;
	disk_watch = 0;
	if (f_opendir(&d, s ? "1:/" : "/") != FR_OK)
		return 0;
	fs = d.obj.fs;
	id = fs->id;
	return 1;
}

/* All is in order on the storage: from here on this is what is gone back to. If d: except for a file at this place of the folder d, which is
 * only half there and goes then. Each program has its own. */
static int commit(DIR *d, uint32_t place);

/* From here on every change is noted. */
static int begin(int s)
{
	DWORD n;
	FATFS *f;
	if (!take_over(s) || f_getfree(s ? "1:" : "", &n, &f) != FR_OK)
		return 0;
	find_room();
	note.info = info(0);
	note.same = info(1);
	note.folder = 1; /* none */
	fs->fsi_flag |= LATER;
	disk_watch = watch;
	music();
	return commit(0, 0);
}

/* The end: the storage says itself again how much is free, and the note is done with, but for the rest. 0 = that could not be written */
static int finish(int half)
{
	disk_watch = 0;
	fs->fsi_flag &= (BYTE)~LATER;
	int ok = f_settle(fs) == FR_OK;
	note.half = (uint8_t)half;
	ok = ok && head(half);
	disk_date = 0;
	store_rev++;
	return ok;
}

#endif
