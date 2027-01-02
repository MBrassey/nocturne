/* A computer that is cut off in the middle of writing, because the cable comes out, has put down names, files and the table of what is taken in any order.
 * So a name may lead to a cluster that is still free for the table. The next file made here would get the same one, and whoever deletes the damaged file
 * later frees it: then a recording that has nothing to do with it is soon written over. Before anything else is written here, all that names lead to is
 * therefore claimed for them. A cluster that is free becomes the end of its chain, or on exFAT it is taken in the map. What is taken already stays as it is.
 *
 * On FAT one that a folder has may hold old data, as nothing has arrived there yet. That is emptied first: no computer may take it for names later, and be led
 * into the files of others by them. It is all that is ever written outside the tables, and only where nobody has anything: clean().
 *
 * The table is read once, in large pieces and from its end on. That gives a bit for each group of clusters: is one of them free? Links to a free one are
 * noticed on the way. Then all folders are read, each to its end before those in it, so hardly anything is read twice. Whatever leads into a group where
 * something is free is looked up, many at a time and in the order of the table. 10,000 songs take about three seconds like that.
 *
 * fs.c has it for usbapp.c, which has it in memory only for this (the file NOCCOPY2APP). If anything cannot be read or written it ends without a word, and
 * what has been claimed by then is no harm. */
#define CLAIMS __attribute__((noinline, section(".usb_claim")))
#define GLANCE_CODE CLAIMS
#define GLANCE_DATA __attribute__((section(".usb_claim_data")))
#include "glance.h"

struct folder {
	DWORD at;   /* its first cluster; 0 = the main folder */
	DWORD is;   /* its size in whole 256 bytes, and below that how deep it lies (<< 3) and FFOBJID.stat, as FatFs wants it on exFAT. On FAT 1 = `strange` */
	DWORD from; /* 0 = it has not been read yet; the place where it goes on | 1; or: */
};
#define READ_ALL 0xffffffffu
/* So many clusters in a row; or only one, and then n says more about it. FAT: a folder has it, which is in this one (~), or this is not its first (LATER).
 * exFAT: they are a file in one PIECE, which has no links; or one of them goes on behind these by its link (GOES_ON); or somebody needs no more than up to this
 * one (ENDS) */
struct run { DWORD at, n; };
#define LATER   1 /* there is no such cluster */
#define GOES_ON 0x80000000u
#define WAITS   0x40000000u /* see struct doubt: these are not claimed yet, and their links stay */
#define PIECE   0x20000000u
#define COUNT   0x1fffffffu
#define ENDS    0xffffffffu
#define MAIN    0xffffffffu /* so long is the main folder: no name says it */
/* exFAT: a file of n clusters from `at` on, in one piece or with `links`. Some are free, and then comes `taken`, which is not, with the last `left` of them.
 * That may all be its own: then the map has arrived in part. But if another file has one of these, too, one of the two is old: it was deleted, and the new one
 * came to the same place. Nobody can say which, and if all were claimed, whoever deletes the old one would free what the new one has. As it is, the player's
 * deleting ends at the first that is free. So what `two` have stays as it is, look_again(), and the last one before `taken` is claimed for nobody else: it
 * `stays` free */
struct doubt {
	DWORD at, n, taken, left, stays;
	UINT links, two;
};
enum {
	FOLDERS = CLAIM_ROOM / 4 / sizeof(struct folder), /* that wait, and those around them */
	DOUBTS = 32,
	RUNS = (CLAIM_ROOM - FOLDERS * sizeof(struct folder) - DOUBTS * sizeof(struct doubt)) / sizeof(struct run),
	DEEP = 31,      /* folders in each other */
	GROWN = 32,     /* clusters, by which the main folder may have become longer on exFAT */
	/* Somebody stands there with the cable in the hand, and a damaged storage may lead in circles, or to the same again and again. In ms: */
	FOUND = 4000,   /* only what has been found by then is claimed */
	CLEAN = 4500,   /* nothing more is cleaned */
	MOST = 5000     /* nothing more */
};
struct claim {
	FATFS *fs;
	BYTE *gaps;            /* a bit for 1 << few clusters: one of them is free */
	BYTE *piece;           /* of the table, or the map */
	struct folder *folder;
	struct run *run;       /* to be looked up */
	struct doubt *doubt;
	DWORD behind;          /* all that had to wait. What is made next gets its place there, so that it does not fill what stays free in between */
	UINT few, runs, doubts;
	UINT batch, again;     /* so often the list was looked up; all names are read once more */
	UINT part, failed;     /* of the map: this part is in `piece`, or NO_PART; it could not be read */
	DWORD free, taken;     /* so many were free, and so many of them are not any more */
	int counted;           /* `free` is right */
	uint32_t since;        /* when it began */
	LBA_t sector;          /* of a folder on FAT, and whether all in it may be names */
	int names;
	int strange;           /* not all of this folder can be names, so what its links lead to may be another's */
	FFOBJID it;            /* what the last name leads to */
};
#define NO_PART 0xffffffffu

static inline int exists(const FATFS *fs, DWORD cluster) { return cluster - 2 < fs->n_fatent - 2; }
static inline int gap(const struct claim *c, DWORD group) { return c->gaps[group / 8] >> group % 8 & 1; }

/* A button that is pressed meanwhile counts afterwards. keys_poll() is not asked: it may switch the player off, and the page for that is drawn where this lies.
 * As nobody has called it, the light goes on that says so. */
CLAIMS static void breathe(void)
{
	wdt_feed();
	glance();
	turn();
}

static inline void now_and_then(DWORD i) { if (!(i % 1024)) breathe(); }

/* Whatever may take long asks this again and again */
CLAIMS static int late(const struct claim *c, uint32_t ms)
{
	breathe();
	return clock_ms() - c->since > ms;
}

/* FR_OK = it was free; FR_INT_ERR = it was not, and nothing has changed */
CLAIMS static FRESULT take(struct claim *c, DWORD cluster)
{
	FATFS *fs = c->fs;
	FRESULT r;
	if (fs->fs_type == FS_EXFAT) {
		r = change_bitmap(fs, cluster, 1, 1);
	} else {
		DWORD is = get_fat(&c->it, cluster);
		r = is == 0xFFFFFFFF ? FR_DISK_ERR : is ? FR_INT_ERR : put_fat(fs, cluster, 0xFFFFFFFF);
	}
	if (r == FR_OK) {
		c->taken++;
		fs->last_clst = cluster; /* as with every new one: the next search begins behind it */
	}
	return r;
}

/* In the order of the table: so each sector of it is read once. Of those with the same place ENDS is the last */
CLAIMS static void sort(struct run *run, UINT n)
{
	for (UINT far = n / 2; far; far /= 2)
		for (UINT i = far; i < n; i++) {
			struct run it = run[i];
			UINT k = i;
			for (; k >= far && (run[k - far].at > it.at || (run[k - far].at == it.at && run[k - far].n > it.n)); k -= far)
				run[k] = run[k - far];
			run[k] = it;
		}
}

/* FAT: may these 32 bytes belong to a folder, as a name, a piece of a long one, what was one, or nothing? After that there is nothing more: `ended` */
CLAIMS static int may_be(const BYTE *e, int ended)
{
	UINT i = 0;
	if (ended) {
		while (i < SZDIRE && !e[i])
			i++;
		return i == SZDIRE;
	}
	if (e[DIR_Attr] == AM_LFN)
		return !e[LDIR_Type] && !ld_16(e + LDIR_FstClusLO) && (*e == DDEM || (*e & ~LLEF) - 1u < 20);
	for (i = *e == RDDEM; i < 11 && e[i] >= ' '; i++)
		;
	return i == 11 && !(e[DIR_Attr] & ~AM_MASK);
}

/* FAT: so many bytes of this may belong to a folder, in whole sectors: what has arrived is at least one. Single entries of old data look like a name now and
 * then, but never all of a sector */
CLAIMS static UINT names_in(const FATFS *fs, const BYTE *b, UINT n, int *ended)
{
	UINT i = 0;
	while (i < n && may_be(b + i, *ended |= !b[i]))
		i += SZDIRE;
	return i - i % SS(fs);
}

/* On FAT a folder says at its beginning that it is one, and where: "." is itself, ".." the one around it */
CLAIMS static int begins(const FATFS *fs, const BYTE *b, DWORD at)
{
	for (UINT i = 0; i < 11; i++)
		if (b[i] != (i < 1 ? '.' : ' ') || b[SZDIRE + i] != (i < 2 ? '.' : ' '))
			return 0;
	return b[DIR_Attr] & AM_DIR && ld_clust((FATFS *)fs, b) == at;
}

/* FAT: only a folder has this cluster, `up` is the one around it, or LATER. If it is free, what may not belong to a folder is old data, with all behind it */
CLAIMS static FRESULT clean(struct claim *c, DWORD cluster, DWORD up)
{
	FATFS *fs = c->fs;
	BYTE *b = c->piece;
	DWORD is = get_fat(&c->it, cluster);
	LBA_t at = clst2sect(fs, cluster);
	int ended = 0, old = 0;
	if (is)
		return is == 0xFFFFFFFF ? FR_DISK_ERR : FR_OK;
	for (UINT left = fs->csize, n, i; left; left -= n, at += n, up = LATER) {
		breathe();
		n = left < CLAIM_ROOM / SS(fs) ? left : CLAIM_ROOM / SS(fs);
		i = 0;
		if (!old) {
			if (disk_read(fs->pdrv, b, at, n) != RES_OK)
				return FR_DISK_ERR;
			if (up == LATER || begins(fs, b, cluster))
				i = names_in(fs, b, n * SS(fs), &ended);
			old = i < n * SS(fs);
			if (!old)
				continue;
		}
		memset(b + i, 0, n * SS(fs) - i);
		if (up != LATER && !i) { /* an empty one, as mkdir_now() makes it */
			memset(b, ' ', 11);
			*b = '.';
			b[DIR_Attr] = AM_DIR;
			st_32(b + DIR_ModTime, GET_FATTIME());
			st_clust(fs, b, cluster);
			memcpy(b + SZDIRE, b, SZDIRE);
			b[SZDIRE + 1] = '.';
			st_clust(fs, b + SZDIRE, up);
		}
		i /= SS(fs);
		if (disk_write(fs->pdrv, b + i * SS(fs), at + i, n - i) != RES_OK)
			return FR_DISK_ERR;
	}
	return FR_OK;
}

/* On exFAT: in the map. If that cannot be read it says no, and `failed` */
CLAIMS static int is_free(struct claim *c, DWORD cluster)
{
	FATFS *fs = c->fs;
	DWORD byte = (cluster - 2) / 8, part = byte / CLAIM_ROOM;
	if (!exists(fs, cluster) || !gap(c, cluster >> c->few) || c->failed)
		return 0;
	if (c->part != part) {
		c->failed = sync_window(fs) != FR_OK || disk_read(fs->pdrv, c->piece, fs->bitbase + part * (CLAIM_ROOM / SS(fs)), CLAIM_ROOM / SS(fs)) != RES_OK;
		c->part = part;
	}
	return !c->failed && !(c->piece[byte % CLAIM_ROOM] >> (cluster - 2) % 8 & 1);
}

/* Is this the one where deleting a file has to end? */
CLAIMS static int stays(const struct claim *c, DWORD cluster)
{
	for (const struct doubt *d = c->doubt; d < c->doubt + c->doubts; d++)
		if (d->stays == cluster && (d->two || !c->again))
			return 1;
	return 0;
}

CLAIMS static UINT put_aside(struct claim *c, const struct doubt *d)
{
	if (c->doubts < DOUBTS) /* else it stays as it is */
		c->doubt[c->doubts++] = *d;
	return WAITS;
}

/* exFAT: n clusters for a file in one piece */
CLAIMS static UINT waits(struct claim *c, DWORD at, DWORD n)
{
	int some = 0;
	for (DWORD i = 0; i < n; i++) {
		now_and_then(i + 1);
		if (is_free(c, at + i))
			some = 1;
		else if (some)
			return put_aside(c, &(struct doubt){ at, n, at + i, n - i, at + i - 1, 0, 0 });
	}
	return 0;
}

/* Claims what is in the list and free. All is clean before that begins: if the power goes in between, nothing has changed. */
CLAIMS static FRESULT look_up(struct claim *c)
{
	FATFS *fs = c->fs;
	int map = fs->fs_type == FS_EXFAT;
	struct run *is, *next, *end = c->run + c->runs;
	DWORD linked = 0, kept = 0; /* up to here somebody needs the links, or one that waits */
	sort(c->run, c->runs);
	for (is = c->run; is < end && map; is++) {
		if (late(c, CLEAN)) { /* nothing is taken that may still go on to what is another's: who deletes it would free that, too */
			c->runs = 0;
			return FR_OK;
		}
		if (is->n == ENDS) {
			if (is->at >= linked && put_fat(fs, is->at, 0xFFFFFFFF) != FR_OK)
				return FR_DISK_ERR;
			if (is->at < kept) /* it has no end, so it must not be claimed */
				put_aside(c, &(struct doubt){ 0, 0, 0, 0, is->at, 0, c->again });
		} else if (is->n & PIECE) {
			if (!c->again)
				is->n |= waits(c, is->at, is->n & COUNT);
			if (c->failed)
				return FR_DISK_ERR;
		} else {
			DWORD to = is->at + (is->n & COUNT) - !(is->n & GOES_ON);
			if (linked < to)
				linked = to;
			if (is->n & WAITS && kept < to)
				kept = to;
		}
	}
	for (is = c->run; is < end && !map; is = next) {
		DWORD up = 0;
		UINT folders = 0;
		for (next = is; next < end && next->at == is->at; next++)
			if (~next->n < fs->n_fatent)
				up = ~next->n, folders++;
		if (folders != 1 || next - is != 1 + (up == LATER)) /* a link leads to a later one; nobody else may have it */
			continue;
		if (late(c, CLEAN)) {
			while (is < next)
				is++->at = 0; /* these stay as they are */
		} else if (clean(c, is->at, up) != FR_OK) {
			return FR_DISK_ERR;
		}
	}
	for (is = c->run; is < end; is++) {
		DWORD n = is->n & COUNT, later = 0;
		if (~is->n < fs->n_fatent)
			n = 1;
		else if (is->n & WAITS)
			later = is->at + n;
		if (c->behind < later)
			c->behind = later;
		for (DWORD i = 0; i < n && !later && !late(c, MOST); i++)
			if (!stays(c, is->at + i) && take(c, is->at + i) == FR_DISK_ERR)
				return FR_DISK_ERR;
	}
	c->runs = 0;
	c->batch++;
	c->part = NO_PART;
	return FR_OK;
}

/* One of these may be free. */
CLAIMS static FRESULT maybe(struct claim *c, DWORD cluster, DWORD n)
{
	c->run[c->runs++] = (struct run){ cluster, n };
	return c->runs < RUNS ? FR_OK : look_up(c);
}

/* What is free? Most links lead forward: from the end on it is known by then what is there. */
CLAIMS static FRESULT find_gaps(struct claim *c)
{
	FATFS *fs = c->fs;
	FRESULT r = FR_OK;
	UINT map = fs->fs_type == FS_EXFAT, bits = map ? 1 : fs->fs_type == FS_FAT32 ? 32 : fs->fs_type == FS_FAT16 ? 16 : 12, per = CLAIM_ROOM * 8 / bits;
	DWORD n = fs->n_fatent - 1, behind = 1; /* a cluster, and what the table says of the one behind it */
	while (n >= 2 && r == FR_OK && !late(c, FOUND)) {
		DWORD i = map ? n - 2 : n;
		LBA_t from = (map ? fs->bitbase : fs->fatbase) + i / per * (CLAIM_ROOM / SS(fs));
		i %= per;
		if (disk_read(fs->pdrv, c->piece, from, (i * bits / 8 + !map) / SS(fs) + 1) != RES_OK)
			return FR_DISK_ERR;
		for (i++; i-- && n >= 2 && r == FR_OK; n--) {
			const BYTE *p = c->piece + i * bits / 8;
			DWORD is = map ? *p >> i % 8 & 1 : bits == 32 ? ld_32(p) & 0x0FFFFFFF : bits == 16 ? ld_16(p) : ld_16(p) >> i % 2 * 4 & 0xFFF, group = n >> c->few;
			now_and_then(i);
			if (!is) {
				c->free++;
				c->gaps[group / 8] |= (BYTE)(1 << group % 8);
			} else if (exists(fs, is) && (is == n + 1 ? !behind : is < n || gap(c, is >> c->few))) {
				r = maybe(c, is, 1);
			}
			behind = is;
		}
	}
	c->counted = n < 2 && !c->taken; /* or there were so many links that some have been looked up already */
	return r;
}

/* exFAT: a cluster may be taken for an old file that is not there any more, and then a new one has it. A later one of a folder begins with names.. */
CLAIMS static int has_names(struct claim *c, DWORD cluster)
{
	FATFS *fs = c->fs;
	int ended = 0;
	if (!exists(fs, cluster))
		return 0;
	c->failed = move_window(fs, clst2sect(fs, cluster)) != FR_OK;
	for (UINT i = 0; i < SS(fs); i += SZDIRE) { /* a file, its size, its name, or what was one of them; or from there on nothing more */
		BYTE is = fs->win[i] & 0x7F;
		if (is && (ended || (is != (ET_FILEDIR & 0x7F) && is != (ET_STREAM & 0x7F) && is != (ET_FILENAME & 0x7F))))
			return 0;
		ended |= !is;
	}
	return fs->win[0] & 0x7F;
}

/* ..and a file ends after exactly as many as it still needs */
CLAIMS static int ends_in(struct claim *c, DWORD at, DWORD n)
{
	for (DWORD i = 0; i < n && exists(c->fs, at) && !c->failed && (i % 64 || !late(c, FOUND)); i++) {
		at = get_fat(&c->it, at);
		if (i == n - 1)
			return at >= c->fs->n_fatent && at != 0xFFFFFFFF;
		c->failed = at == 0xFFFFFFFF;
	}
	return 0;
}

/* A file of n clusters on exFAT that does not lie in one piece, or the MAIN folder: its links are in the table, and what is taken is in the map. So the link of
 * one that is free may be as new as the file, or be left of an older one and lead anywhere. It counts as far as the file is long, if it leads to another free
 * one, or if what comes then is its own all the same. If not, it ends there: look_up() writes that, unless somebody else who has this one goes on by it. So
 * whoever deletes the file later frees nothing that is another's. */
CLAIMS static FRESULT follow(struct claim *c, DWORD at, DWORD n, int is_folder, UINT later)
{
	FATFS *fs = c->fs;
	DWORD rows = 0, seen = 0; /* it has been there */
	const DWORD first = at, all = n;
	const UINT from_run = c->runs, batch = c->batch;
	int is_main = n == MAIN;
	while (n && exists(fs, at) && at != seen && !late(c, FOUND)) {
		DWORD row = 0, from = 0, to, next;
		do { /* so many lie side by side, and then it goes on somewhere else */
			next = get_fat(&c->it, at + row++);
		} while (next == at + row && row < n && (row % 64 || !late(c, FOUND)));
		if (next == 0xFFFFFFFF)
			return FR_DISK_ERR;
		while (from < row && !is_free(c, at + from))
			now_and_then(from++);
		to = from;
		if (from < row) {
			DWORD last;
			if (n == MAIN)
				n = from + GROWN;
			while (to < row && to < n && is_free(c, at + to))
				now_and_then(to++);
			last = at + to - 1;
			if (to < row)
				next = last + 1;
			int goes_on = to < n, into = goes_on && !is_free(c, next);
			if (into)
				goes_on = !c->failed && (is_folder ? has_names(c, next) : ends_in(c, next, n - to));
			if (c->failed || late(c, FOUND)) /* or there was no time to see where it ends: then it stays as it is */
				return c->failed ? FR_DISK_ERR : FR_OK;
			if (into && goes_on && !later && !is_main && !c->again) {
				if (c->batch != batch) /* what comes before is claimed by now. Whoever deletes it gets no further than to here */
					return FR_OK;
				later = put_aside(c, &(struct doubt){ first, all, next, n - to, last, is_folder ? 3 : 1, 0 });
				for (UINT i = from_run; i < c->runs; i++)
					c->run[i].n |= later;
			}
			FRESULT r = FR_OK;
			if (!goes_on && next < fs->n_fatent && !later) /* first this, as the list may be full then. In the main folder at once: it is read until it ends */
				r = is_main ? put_fat(fs, last, 0xFFFFFFFF) : maybe(c, last, ENDS);
			if (r == FR_OK)
				r = maybe(c, at + from, (to - from) | later | (goes_on ? GOES_ON : 0));
			if (r != FR_OK || !goes_on)
				return r;
		} else if (c->failed) {
			return FR_DISK_ERR;
		}
		if (!(rows & (rows + 1))) /* after 1, 2, 4, 8.. rows: so it notices any circle */
			seen = at;
		rows++;
		at = next;
		n -= n == MAIN ? 0 : to;
	}
	return FR_OK;
}

/* exFAT: n clusters of the file that begins at `first`, from this one on. They are noted as what doubt number `of` is about, or compared with all that was
 * noted (DOUBTS) */
CLAIMS static FRESULT walk(struct claim *c, DWORD at, DWORD n, int links, DWORD first, UINT of)
{
	while (n && exists(c->fs, at) && !late(c, FOUND)) {
		DWORD row = 0, next;
		do {
			next = links ? get_fat(&c->it, at + row) : at + n;
			row = links ? row + 1 : n;
		} while (next == at + row && row < n && (row % 64 || !late(c, FOUND)));
		if (next == 0xFFFFFFFF)
			return FR_DISK_ERR;
		if (of < DOUBTS && c->runs < RUNS)
			c->run[c->runs++] = (struct run){ at, of << 27 | row };
		else if (of < DOUBTS)
			c->doubt[of].two = 1;
		for (UINT i = 0; i < c->runs && of == DOUBTS; i++) {
			struct doubt *d = &c->doubt[c->run[i].n >> 27];
			if (d->at != first && at < c->run[i].at + (c->run[i].n & 0x7ffffff) && c->run[i].at < at + row)
				d->two = 1;
		}
		n -= row;
		at = next;
	}
	return FR_OK;
}

/* What does the name lead to at which d is? It is in the folder `up`. */
CLAIMS static FRESULT leads(struct claim *c, const DIR *d, DWORD up)
{
	FATFS *fs = c->fs;
	DWORD n = 1;
	if (fs->fs_type == FS_EXFAT) {
		init_alloc_info(&c->it, 0);
		if (c->it.objsize)
			n = (DWORD)((c->it.objsize - 1) / SS(fs) / fs->csize) + 1;
		if (c->again)
			return walk(c, c->it.sclust, n, !c->it.stat, c->it.sclust, DOUBTS);
		if (!c->it.stat)
			return follow(c, c->it.sclust, n, d->obj.attr & AM_DIR, 0);
	} else {
		c->it.sclust = ld_clust(fs, d->dir);
	}
	if (!exists(fs, c->it.sclust) || n > fs->n_fatent - c->it.sclust) /* an empty file; or a damaged one, as no computer leaves it */
		return FR_OK;
	for (DWORD group = c->it.sclust >> c->few; group <= (c->it.sclust + n - 1) >> c->few; group++)
		if (gap(c, group))
			return maybe(c, c->it.sclust, fs->fs_type == FS_EXFAT ? n | PIECE : d->obj.attr & AM_DIR ? ~up : n);
	return FR_OK;
}

/* It is none of those around it, as on a damaged storage. And on FAT it begins as one. If not, its beginning has not arrived. Where it is free that is old
 * data, and emptied. Where the table knows it already everybody sees what may be a name further on, and somebody may delete that: so it counts */
CLAIMS static FRESULT is_folder(struct claim *c, const struct folder *f, const DIR *d)
{
	FATFS *fs = c->fs;
	for (const struct folder *o = c->folder; o < f; o++)
		if (o->from && o->at == f->at)
			return FR_INT_ERR;
	if (!f->at || fs->fs_type == FS_EXFAT) /* there each name has a sum */
		return FR_OK;
	if (move_window(fs, d->sect) != FR_OK)
		return FR_DISK_ERR;
	c->strange = !begins(fs, fs->win, f->at);
	DWORD is = c->strange ? get_fat(&c->it, f->at) : 1;
	return is == 0xFFFFFFFF ? FR_DISK_ERR : is ? FR_OK : FR_INT_ERR;
}

/* Goes on to the next name, as dir_read(), but passes over a sector of old data. On exFAT each name has a sum: there that is not needed. */
CLAIMS static FRESULT read_on(struct claim *c, DIR *d)
{
	FATFS *fs = c->fs;
	int map = fs->fs_type == FS_EXFAT;
	FRESULT r = FR_OK;
	for (; r == FR_OK; r = dir_next(d, 0)) {
		int anew = d->sect != c->sector, ended = 0;
		if (anew) {
			if (late(c, FOUND))
				return FR_NO_FILE;
			if (!map && d->clust != d->obj.sclust && !(d->dptr / SS(fs) & (fs->csize - 1u))) { /* a later cluster of this folder */
				DWORD is = d->clust ? get_fat(&c->it, d->clust) : 1;
				if (is == 0xFFFFFFFF || (!is && !c->strange && maybe(c, d->clust, ~(DWORD)LATER) != FR_OK))
					return FR_DISK_ERR;
			}
		}
		if (move_window(fs, d->sect) != FR_OK)
			return FR_DISK_ERR;
		if (anew) {
			c->sector = d->sect;
			c->names = map || names_in(fs, fs->win, SS(fs), &ended) == SS(fs);
			c->strange |= !c->names;
		}
		if (!*d->dir)
			return FR_NO_FILE;
		if (!c->names)
			continue;
		d->blk_ofs = d->dptr;
		d->obj.attr = d->dir[DIR_Attr];
		if (!map && *d->dir != DDEM && *d->dir != '.' && !(d->obj.attr & AM_VOL))
			return FR_OK;
		if (map && *d->dir == ET_FILEDIR) {
			r = load_xdir(d);
			d->obj.attr = fs->dirbuf[XDIR_Attr];
			if (r != FR_INT_ERR)
				return r;
			r = dir_sdi(d, d->blk_ofs); /* only a part of it has arrived */
			if (r != FR_OK)
				return r;
		}
	}
	return r;
}

CLAIMS static FRESULT all_names(struct claim *c)
{
	FATFS *fs = c->fs;
	UINT n = 1, map = fs->fs_type == FS_EXFAT;
	FRESULT r = !map ? FR_OK : c->again ? walk(c, (DWORD)fs->dirbase, MAIN, 1, 0, DOUBTS) : follow(c, (DWORD)fs->dirbase, MAIN, 1, 0);
	DIR d;
	memset(&d, 0, sizeof(d));
	d.obj.fs = fs;
	c->folder[0] = (struct folder){ 0, 0, 0 };
	while (n && r != FR_DISK_ERR && !late(c, FOUND)) {
		struct folder *f = &c->folder[n - 1];
		UINT deep = f->is >> 3 & 31;
		r = FR_NO_FILE;
		if (f->from != READ_ALL) {
			c->strange = !map && f->is & 1;
			d.obj.sclust = f->at;
			d.obj.objsize = f->is & 0xFFFFFF00;
			d.obj.stat = f->is & 3;
			r = dir_sdi(&d, f->from & ~1u);
			if (r == FR_OK && !f->from)
				r = is_folder(c, f, &d);
		}
		if (r != FR_OK) { /* all in it has been read; or there is nothing */
			n--;
			continue;
		}
		f->from = READ_ALL;
		for (; r == FR_OK; r = dir_next(&d, 0)) {
			r = read_on(c, &d);
			if (r == FR_OK)
				r = leads(c, &d, f->at);
			if (r != FR_OK)
				break;
			if (!(d.obj.attr & AM_DIR) || !exists(fs, c->it.sclust) || deep == DEEP)
				continue;
			if (n == FOLDERS - DEEP + deep) { /* when these are through it goes on here. Further in there is always room for one more */
				f->from = d.blk_ofs | 1;
				f->is |= (UINT)c->strange;
				break;
			}
			c->folder[n++] = (struct folder){ c->it.sclust, ((DWORD)c->it.objsize & 0xFFFFFF00) | (deep + 1) << 3 | c->it.stat, 0 };
		}
	}
	return r;
}

/* Reads all names once more, and claims what was put aside, but for what another file has, too */
CLAIMS static FRESULT look_again(struct claim *c)
{
	FATFS *fs = c->fs;
	struct doubt *d, *end = c->doubt + c->doubts;
	FRESULT r = FR_OK;
	c->again = 1;
	c->it.stat = 0; /* for get_fat(): what the table says */
	for (d = c->doubt; d < end && r == FR_OK; d++)
		r = walk(c, d->taken, d->left, d->links, 0, (UINT)(d - c->doubt));
	if (r == FR_OK)
		r = all_names(c);
	c->runs = 0;
	c->it.stat = 0;
	for (d = c->doubt; d < end && r != FR_DISK_ERR; d++) {
		d->two |= (UINT)late(c, FOUND); /* not all names were read */
		if (d->links)
			r = follow(c, d->at, d->n, d->links & 2, d->two ? WAITS : 0);
		else if (!d->two)
			r = maybe(c, d->at, d->n | PIECE);
	}
	if (r != FR_DISK_ERR)
		r = look_up(c);
	if (fs->last_clst + 1 <= c->behind) /* or it is 0xffffffff: nobody knows */
		fs->last_clst = c->behind;
	return r;
}

CLAIMS void f_claim(int drive, BYTE *piece, BYTE *gaps, void *lists)
{
	FATFS *fs = FatFs[drive];
	struct claim c = { .fs = fs, .gaps = gaps, .piece = piece, .part = NO_PART, .folder = lists, .it.fs = fs, .since = clock_ms() };
	c.run = (struct run *)(c.folder + FOLDERS);
	c.doubt = (struct doubt *)(c.run + RUNS);
	if (!can_write(drive))
		return;
	glance_begins();
	while ((fs->n_fatent - 1) >> c.few >= CLAIM_ROOM * 8)
		c.few++;
	memset(gaps, 0, CLAIM_ROOM);
	FRESULT r = find_gaps(&c);
	if (r != FR_DISK_ERR)
		r = all_names(&c);
	if (r != FR_DISK_ERR)
		r = look_up(&c);
	if (r == FR_OK && c.doubts)
		r = look_again(&c);
	if (r == FR_OK && c.taken) {
		fs->free_clst = c.counted ? c.free - c.taken : 0xFFFFFFFF;
		fs->fsi_flag |= 1;
		sync_fs(fs);
	}
}
