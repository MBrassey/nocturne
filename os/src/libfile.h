/* The library's file, in the player itself (own_file()): everything is there at once next time, whatever card is in, and only songs
 * that are new are read. Part of libapp.c.
 *
 * It begins with the tables as they were (struct index). They are shown at once, and a walk through all folders finds out whether they
 * are still right. If not, they are made anew from what follows them: a note for each song that was ever read, with all of its names
 * (struct tag). Notes of songs that are away just now stay, so a card that comes back costs nothing.
 *
 * Sums tell whether tables and notes are as they were written, so losing the power at any moment costs nothing but time. A write takes a
 * page of the storage, however short it is: so notes are collected in the second part of strip while nothing is drawn, and written
 * in whole blocks. What is left of the last one is filled with zeros. */

#define LIBRARY "/LIBRARY.IDX"
#define BLOCK 1024
#define NOTES ((sizeof(ix) + BLOCK - 1) & ~(BLOCK - 1u)) /* there they begin */
#define MOST_NOTES (3u << 20) /* more than this: most of them must be of songs that are gone */
#define COLLECTED ((char *)strip + 2048)
#define LEAST (sizeof(tag) - sizeof(tag.text))
_Static_assert(sizeof(strip) >= 2048 + 3 * BLOCK, "notes");

/* Is this a good moment to write something nobody waits for? */
static int may_write(void) { return !sounding() || (nand_writable() && !nand_due()); }

/* Finds the note with this mark. Most follow each other as the songs do. Looking through others takes time, which has to be earned by
 * notes that are found: so songs without one take little longer than it takes to read them. */
#define ENOUGH (1 << 18)
static int noted(struct spot *s, uint32_t mark)
{
	uint32_t o = s->note, n, again = 0;
	for (s->credit += BLOCK; s->credit > 0 && !(again && o >= s->note); s->credit -= (int)n) { /* once around */
		const struct tag *p = (const void *)excerpt_at(&my.notes, o, LEAST);
		if (!p && again++)
			return 0;
		if (!p) { /* that was the last one */
			n = 0;
			o = NOTES;
			continue;
		}
		n = p->bytes & ~3u;
		if (n < LEAST || n > sizeof(tag)) { /* the rest of a block, or damaged */
			n = BLOCK - o % BLOCK;
		} else if (p->mark == mark && (p = (const void *)excerpt_at(&my.notes, o, n)) && p->check == check(&p->mark, n - 8)) {
			memcpy(&tag, p, n);
			SPOIL(&tag, n);
			((char *)&tag)[n - 1] = 0;
			for (int f = 0; f < NAMES; f++)
				if (tag.at[f] >= n - LEAST)
					tag.at[f] = 0;
			s->note = o + n;
			s->credit += 8 * BLOCK;
			return 1;
		}
		o += n;
	}
	s->note = o; /* the next one looks on from here */
	return 0;
}

/* Goes to this place in the file. When something on a card cannot be read, a song that plays perhaps, that is started anew, and no file is open any more */
OUTSIDE(index_at) static void index_at(uint32_t at)
{
	FIL *f = &my.index;
	if (f_lseek(f, at) == FR_INVALID_OBJECT && f->flag) {
		f_open(f, own_file(LIBRARY), f->flag & (FA_READ | FA_WRITE));
		f_lseek(f, at);
	}
}

/* Writes what has been collected. If a new file has no room there will be none: others need the last bytes more. */
OUTSIDE(flush) static void flush(void)
{
	FIL *f = my.notes.file; /* shorter than &my.index */
	uint32_t at = my.notes.size;
	UINT n = 0, all = (my.collected + BLOCK - 1) & ~(BLOCK - 1u);
	if (!all)
		return;
	memset(COLLECTED + my.collected, 0, all - my.collected);
	my.collected = 0;
	index_at(at);
	f_write(f, COLLECTED, all, &n);
	my.notes.size = at + n;
	if ((at ^ my.notes.size) >> 16) /* now and then, as the power may go */
		f_sync(f);
	if (n < all && f->flag & FA_WRITE) { /* else it is only read, and goes on to be */
		f_close(f);
		f->flag = 0;
		if (my.fresh)
			f_unlink(own_file(LIBRARY));
	}
}

/* Keeps what is in tag */
static void note(void)
{
	if (my.collected > 3 * BLOCK - sizeof(tag))
		flush();
	if (!may_write())
		return;
	tag.bytes = (tag.bytes + 3) & ~3u;
	tag.check = check(&tag.mark, tag.bytes - 8);
	memcpy(COLLECTED + my.collected, &tag, tag.bytes);
	my.collected += tag.bytes;
}

/* Reads the tables. 0 = there are none, or other storages are in */
ALSO(RARE) static int restore(void)
{
	UINT n = 0;
	const char *path = own_file(LIBRARY);
	walk.note = NOTES;
	walk.credit = ENOUGH;
	int can = path && can_write(store_of(path)), may = can && may_write(), how = FA_READ | (can ? FA_WRITE : 0) | (may ? FA_OPEN_ALWAYS : 0);
	while (f_open(&my.index, path, (BYTE)how) == FR_OK && may && (uint32_t)f_size(&my.index) > MOST_NOTES)
		how = FA_READ | FA_WRITE | FA_CREATE_ALWAYS;
	my.notes.file = &my.index;
	my.notes.in = (uint8_t *)strip;
	my.notes.room = 2048;
	my.notes.size = (uint32_t)f_size(&my.index);
	my.notes.reads = 1 << 30;
	if (my.notes.size < NOTES) { /* a new one: nothing has to be looked for */
		f_sync(&my.index); /* a card that refuses to be written says so now, and not in the middle of the first folder */
		my.fresh = 1;
		walk.credit = -(1 << 30);
		my.notes.size = NOTES;
	}
	f_read(&my.index, &ix, sizeof(ix), &n);
	if (ix.check != check(&ix.sum, sizeof(ix) - 4) || ix.stores != stores)
		return 0;
	SPOIL(&ix, sizeof(ix));
	for (int i = 0; i < TABLES; i++)
		if (ix.at[i] > ix.at[i + 1] || ix.size[i] - (i < FOLDERS ? 2u + (uint32_t)wide(i) : 1u) > KEY)
			return 0;
	return ix.at[TABLES] <= POOL && ix.runs <= (POOL - ix.at[TABLES]) / 4u;
}

PART(RARE) static void save(void)
{
	UINT n;
	HERE(RARE);
	ix.sum = my.now.sum; /* not before: to put all in order, names were read again, and some may have been missing */
	ix.check = check(&ix.sum, sizeof(ix) - 4);
	index_at(0);
	f_write(&my.index, &ix, sizeof(ix), &n);
	f_sync(&my.index);
	my.unsaved = 0;
}
