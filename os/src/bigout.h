/* What the two that make tables (bigmake.h, bigjoin.h) have in common: the beginning of the file that is made, and how it is written. They are parts
 * that take turns in memory, so each has its own copy of these few functions. */

#define SECTOR 512
#define OF_BOTH static inline __attribute__((always_inline))

/* Behind the head of tables that are not complete yet: how far they are. Both are in the first sector */
struct made {
	uint32_t round;           /* in rounds[]; for bigjoin.h: the table */
	uint32_t run;             /* so many records long are the pieces; 0 = they are still being cut */
	uint32_t all, half;       /* so many records there are, and in this half they lie */
	uint32_t end;             /* of the tables that are complete */
	uint32_t stretches;       /* so many songs in a row were found that have a name in common */
	uint32_t entries, last;   /* so many of the walk are used, and this is the sum of the last one */
	uint32_t sum;             /* of all of them, if that is known */
	uint32_t broken;          /* a note could not be read */
	uint32_t how;             /* what they are to become: */
	uint32_t old;             /* the sum of the tables that were in use then; for bigjoin.h: of the small ones */
	uint32_t first;           /* in the new list of songs: from there on they are new */
};
enum { NOT_KNOWN, ALL_ANEW, TO_JOIN }; /* how: TO_JOIN = they are only about new songs, and come into the old tables */
#define STATE (sizeof(struct head) + sizeof(struct made))
_Static_assert(STATE <= SECTOR, "the beginning of a file");

struct out { FIL *file; uint32_t at, n, room; uint8_t *to; }; /* what is collected before it is written there */

/* As write_well() does it, but eight sectors at once: there is much of it. As long as the card is slow it is one by one, so that a song does not
 * have to wait for all of them. 0 = it could not be written */
OF_BOTH int write_much(FIL *f, uint32_t at, const uint8_t *p, uint32_t n)
{
	UINT done = 0;
	if (f_lseek(f, at) != FR_OK)
		return 0;
	for (; n; p += done, n -= done) {
		uint32_t most = my.singly ? SECTOR : 8 * SECTOR, now = least(n, most - (uint32_t)f_tell(f) % most);
		song_first(f->obj.fs);
		f_ahead(f, song_first);
		uint32_t from = clock_ms();
		if (f_write(f, p, now, &done) != FR_OK || done < now)
			return 0;
		if ((clock_ms() - from) * (8 * SECTOR / now) > 16) /* ms for eight of them */
			my.singly = 100;
		else if (my.singly)
			my.singly--;
	}
	return 1;
}

/* A table, or several that are sorted together, begins where the last one ended. Returns the one behind them */
OF_BOTH int next_table(struct head *to, struct made *is, int t)
{
	int last = t == ARTISTS ? GENRES : t == IN_ARTISTS ? IN_TITLES : t;
	for (; t <= last; t++) {
		to->t[t].at = is->end / 8;
		is->end += to->t[t].n << bits_of[t];
	}
	return t;
}

/* How far it is. Everything else is on the card before that. 0 = it could not be written */
OF_BOTH int write_state(FIL *f, struct head *to)
{
	UINT done;
	to->check = check(&to->sign, STATE - 4);
	return sync_well(f) && f_lseek(f, 0) == FR_OK && write_well(f, to, STATE, &done) == FR_OK && done == STATE && sync_well(f);
}

/* The tables are complete, and from now on the sum is only about the head. 0 = it could not be written */
OF_BOTH int write_head(FIL *f, struct head *to, struct made *is)
{
	UINT done;
	to->whole = my.whole && is->entries == my.songs + my.folders;
	to->notes = my.notes.size;
	to->turn = ix.turn + 1;
	memset(is, 0, sizeof(*is));
	to->check = check(&to->sign, sizeof(*to) - 4);
	return sync_well(f) && f_lseek(f, 0) == FR_OK && write_well(f, to, STATE, &done) == FR_OK && done == STATE && sync_well(f) && f_close(f) == FR_OK;
}
