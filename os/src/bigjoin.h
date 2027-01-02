/* Songs that are new come into the tables that are there already, and songs that are gone leave them: so these need not be made from all songs
 * again. Part of bigapp.c, and one of its parts that take turns in memory (JOIN).
 *
 * First find_out() compares the old list of songs with the new one. If only a few differ, bigmake.h makes small tables of the new songs, as if there
 * were no others; only the first two tables in that file, which are quickly made, are about all songs. Then the old tables are read from the
 * beginning to the end, each together with the small one, and what comes out goes to the third file: the tables of all songs, the same to the
 * last byte as if they had been made at once.
 *
 * Names come in between, and others have no song any more: so all numbers behind them are others now. Where that happens has room in memory as
 * long as it is not often. Then the new number of a name is found by counting how many before it are gone, and how many are new. */

#define MOST_NEW 600  /* songs */
#define MOST_GONE 200
#define PLACES 1960   /* for all lists together */
#define NAME_X(kind, i) ((uint32_t)(kind) << 30 | (i)) /* the name i of this kind. Those of one kind follow each other */

struct list { uint32_t *x, n; }; /* numbers in order */

static struct join {
	struct head to;               /* the beginning of the file that is made: SPARE */
	struct made at;
	struct head b;                /* and of the small tables: NEW */
	struct made b_at;
	struct excerpt in;            /* there */
	struct out out;
	FIL file, small;
	struct list gone, no_title, no_name; /* what leaves the old tables: notes, titles, names */
	struct list only, before;     /* new names and titles: they come in before these old ones */
	struct list now;              /* for each name in the small tables its number, * 2, + 1 = the old tables have it, too */
	uint32_t step, i[2];          /* what is done, and how far: with the old tables, and with the small ones */
	uint32_t spent;               /* by the notes of the songs that are gone */
	uint8_t have[2];              /* the next record of both: it is there, .. */
	uint8_t bad;
	uint8_t rec[2][128];          /* ..here */
	uint8_t last[16];
	uint8_t was[128];             /* the last record that was written: the next one is never less */
	uint32_t places[PLACES];
} *const j = (void *)pool;
_Static_assert(sizeof(struct join) <= sizeof(pool), "join");
_Static_assert(offsetof(struct join, at) == sizeof(struct head) && offsetof(struct join, b_at) == offsetof(struct join, b) + sizeof(struct head), "join");
enum { WHO, WHO_LEAVES, NEW_NAMES, NEW_TITLES, NUMBERS, TABLE }; /* step */

/* ---------- lists ---------- */

/* So many of them are less than x */
ALSO(JOIN) static uint32_t below(const struct list *l, uint32_t x)
{
	uint32_t lo = 0, hi = l->n;
	while (lo < hi) {
		uint32_t mid = (lo + hi) / 2;
		if (l->x[mid] < x)
			lo = mid + 1;
		else
			hi = mid;
	}
	return lo;
}

ALSO(JOIN) static int is_in(const struct list *l, uint32_t x)
{
	uint32_t i = below(l, x);
	return i < l->n && l->x[i] == x;
}

ALSO(JOIN) static void note_down(struct list *l, uint32_t x) { l->x[l->n++] = x; }

ALSO(JOIN) static void in_order(struct list *l)
{
	for (uint32_t i = 1; i < l->n; i++) {
		uint32_t x = l->x[i], k = i;
		for (; k && l->x[k - 1] > x; k--)
			l->x[k] = l->x[k - 1];
		l->x[k] = x;
	}
}

/* Place i in a list, where that is from a file: if something in it is damaged it may lead anywhere, and these tables are not to be joined */
ALSO(JOIN) static uint32_t in_list(const struct list *l, uint32_t i)
{
	my.anew |= i >= l->n;
	return i < l->n ? l->x[i] : 0;
}

/* The new number of an old name that is still there */
ALSO(JOIN) static uint32_t name_now(int kind, uint32_t i)
{
	uint32_t x = NAME_X(kind, i), from = NAME_X(kind, 0);
	return i - (below(&j->no_name, x) - below(&j->no_name, from)) + below(&j->only, x + 1) - below(&j->only, from);
}

/* ---------- what is read and written ---------- */

/* Entry i of table t, of the old tables or the small ones. Those that are sorted together are read as one */
ALSO(JOIN) static const uint8_t *entry(int small, int t, uint32_t i)
{
	const uint8_t *p = excerpt_at(small ? &j->in : &my.lists, (small ? &j->b : &ix)->t[t].at * 8 + (i << bits_of[t]), 1u << bits_of[t]);
	j->bad |= !p;
	return p ? p : j->rec[0];
}

/* So many are in this table and in those that are sorted together with it */
ALSO(JOIN) static uint32_t entries(int small, int t)
{
	const struct head *h = small ? &j->b : &ix;
	uint32_t n = 0;
	for (int last = t == ARTISTS ? GENRES : t == IN_ARTISTS ? IN_TITLES : t; t <= last; t++)
		n += h->t[t].n;
	return n;
}

/* Where the names of this kind begin among those of the small tables */
ALSO(JOIN) static uint32_t small_names(int kind) { return (j->b.t[ARTISTS + kind].at - j->b.t[ARTISTS].at) >> 4; }

ALSO(JOIN) static void put_down_all(void)
{
	struct out *o = &j->out;
	j->bad |= j->bad || (o->n && !write_much(o->file, o->at, o->to, o->n));
	o->at += o->n;
	o->n = 0;
}

ALSO(JOIN) static void give_out(const void *p, uint32_t n)
{
	struct out *o = &j->out;
	memcpy(o->to + o->n, p, n);
	o->n += n;
	if (!((o->at + o->n) % o->room))
		put_down_all();
}

/* ---------- which numbers change ---------- */

/* The next song of both lists: refs, in order. What only the old one has is gone, and new ones are at the end. 0 = that was all; -1 = too many */
ALSO(JOIN) static int who(void)
{
	uint32_t a = 0, b = 0, *i = j->i;
	if (*i < ix.songs)
		a = big4(entry(0, LIVE, *i));
	if (i[1] < j->b.songs)
		b = big4(entry(1, LIVE, i[1]));
	if (!a) { /* the others are new */
		j->b_at.first = i[1];
		return j->b.songs - i[1] > MOST_NEW || (b && b < ix.notes / 4) ? -1 : 0;
	}
	if (b && b < a)
		return -1;
	if (a == b)
		i[1]++;
	else if (j->gone.n < MOST_GONE)
		note_down(&j->gone, a);
	else
		return -1;
	++*i;
	return 1;
}

/* Such a table is made of the one before it: in it another name begins there */
ALSO(JOIN) static int is_group(int t) { return t > BY_ARTIST && t < IN_ARTISTS && !is_by(t); }

/* The next step, or the next table: what is read, and what is written */
ALSO(JOIN) static void begin_table(void)
{
	int again = j->step == TABLE && is_group((int)j->at.round); /* what was just written is read */
	j->in = (struct excerpt){ .file = again ? &j->file : &j->small, .in = (uint8_t *)strip + 2048, .room = 1024, .size = 0xffffffff, .reads = 1 << 30 };
	j->out = (struct out){ &j->file, j->at.end, 0, 2048, (uint8_t *)strip + 3072 };
	my.notes.have = 0; /* it is in the same place */
	j->i[0] = j->i[1] = 0;
	j->have[0] = j->have[1] = 2;
	memset(j->was, 0, sizeof(j->was));
}

/* It is known how many songs are gone and how many are new: now all lists have their place. 0 = there is not enough room for them */
ALSO(JOIN) static int lay_out(void)
{
	uint32_t names = entries(1, ARTISTS), n = j->gone.n;
	if (5 * n + 2 * names + j->b.songs - j->b_at.first > PLACES || j->b.t[TITLES].n > j->b.songs - j->b_at.first)
		return 0;
	j->no_title.x = j->gone.x + n;
	j->no_name.x = j->no_title.x + n;
	j->only.x = j->no_name.x + 3 * n;
	j->now.x = j->only.x + names;
	j->before.x = j->now.x + names;
	return 1;
}

/* Each of these takes entry i of what it goes through. 0 = there are no more; -1 = the tables are not to be joined */

/* The names and the title of a song that is gone: they may go with it */
ALSO(JOIN) static int may_go(uint32_t i)
{
	uint8_t is[16];
	if (i >= j->gone.n) {
		in_order(&j->no_name);
		in_order(&j->no_title);
		return 0;
	}
	if (!song_entry(is, BY_GENRE, j->gone.x[i], 14))
		return -1;
	j->spent += my.note.bytes & ~3u;
	note_down(&j->no_name, NAME_X(GENRE, big3(is)));
	note_down(&j->no_name, NAME_X(ARTIST, big3(is + 3)));
	note_down(&j->no_name, NAME_X(ALBUM, big3(is + 6)));
	note_down(&j->no_title, big3(is + 11));
	return 1;
}

/* A name of the new songs: the old tables have it, too, or it comes in there */
ALSO(JOIN) static int new_name(uint32_t i)
{
	if (i >= entries(1, ARTISTS))
		return 0;
	const uint8_t *p = entry(1, ARTISTS, i);
	if (*p > GENRE)
		return -1;
	int t = ARTISTS + *p;
	uint32_t k = edge(t, 0, ix.t[t].n, 0, p, NAME_ENTRY, 0);
	int same = !memcmp(at(t, k), p, NAME_ENTRY);
	if (!same)
		note_down(&j->only, NAME_X(*p, k));
	note_down(&j->now, NAME_X(*p, k << 1 | same));
	return 1;
}

ALSO(JOIN) static int new_title(uint32_t i)
{
	if (i >= j->b.t[TITLES].n)
		return 0;
	note_down(&j->before, edge(TITLES, 0, ix.songs, 0, entry(1, TITLES, i), 32, 0));
	return 1;
}

/* The name at this place of those that may go stands there as often as songs of it are gone. 1 = these were all, and no new one has it: it goes, and
 * stays in the list, once. 0 = it has others: it leaves the list */
ALSO(JOIN) static uint32_t goes(uint32_t i)
{
	uint32_t x = j->no_name.x[i], k = x & ~(3u << 30), n = 0, *to = j->no_name.x;
	int t = x >> 30 == ARTIST ? BY_ARTIST + 1 : x >> 30 == ALBUM ? BY_ALBUM + 1 : BY_GENRE + 1;
	while (i + n < j->no_name.n && to[i + n] == x)
		n++;
	uint32_t all = big4(at(t, k + 1) + 4) - big4(at(t, k) + 4) == n && !is_in(&j->now, x + k + 1);
	memmove(to + i + all, to + i + n, (j->no_name.n - i - n) * 4);
	j->no_name.n -= n - all;
	return all;
}

/* The names of the small tables get their numbers in the new ones */
ALSO(JOIN) static void number_names(void)
{
	for (uint32_t new = 0, i = 0; i < j->now.n; i++) {
		uint32_t x = j->now.x[i], kind = x >> 30, k = (x & ~(3u << 30)) >> 1;
		if (x & 1)
			k = name_now((int)kind, k);
		else
			k = name_now((int)kind, k) - below(&j->only, NAME_X(kind, k) + 1) + new++;
		j->now.x[i] = k << 1 | (x & 1);
	}
}

/* The next piece of the lists. 0 = these are not to be joined */
ALSO(JOIN) static int find_out(void)
{
	uint32_t *i = j->i, on = 1;
	int more = 0;
	switch (j->step) {
	case WHO:
		more = who();
		on = 0; /* it has done that itself */
		if (!more && !lay_out())
			return 0;
		break;
	case WHO_LEAVES:
		more = may_go(*i);
		break;
	case NEW_NAMES:
		more = new_name(*i);
		break;
	case NEW_TITLES:
		more = new_title(*i);
		break;
	case NUMBERS:
		more = *i < j->no_name.n;
		if (more)
			on = goes(*i);
		else
			number_names();
	}
	if (more < 0)
		return 0;
	if (more) {
		*i += on;
	} else {
		j->step++;
		begin_table();
	}
	return 1;
}

/* ---------- one table after the other ---------- */

/* What stands in this record is brought up to date. 0 = it has no place in the new table. i: its place in the old one, or in the small one */
ALSO(JOIN) static int stays(int small, int t, uint8_t *p, uint32_t i)
{
	uint32_t x;
	if (t < ARTISTS)
		return 1;
	if (t < TITLES)
		return small ? !(in_list(&j->now, i) & 1) : !is_in(&j->no_name, NAME_X(*p, i - (ix.t[ARTISTS + *p].at - ix.t[ARTISTS].at) / 16));
	if (t == TITLES)
		return small || !is_in(&j->no_title, i);
	if (t < IN_ARTISTS) {
		uint8_t *title = p + 2;
		for (const uint8_t *f = names_in(t); *f != TITLE; f++)
			title += 3;
		x = big3(title);
		if (!small && is_in(&j->no_title, x))
			return 0;
		i = small ? in_list(&j->before, x) : x;
		put3(title, i - below(&j->no_title, i) + (small ? x : below(&j->before, x + 1)));
		for (const uint8_t *f = names_in(t); *f != TITLE; f++) {
			x = big3(p);
			p = put3(p, small ? in_list(&j->now, small_names(*f) + x) >> 1 : name_now(*f, x));
		}
		return 1;
	}
	int kind = *p;
	x = big4(p + 12);
	i = x >> 4;
	if (kind == TITLE)
		return small || !is_in(&j->gone, i);
	if (small) {
		i = in_list(&j->now, small_names(kind) + i);
		if (i & 1)
			return 0;
		i >>= 1;
	} else {
		if (is_in(&j->no_name, NAME_X(kind, i)))
			return 0;
		i = name_now(kind, i);
	}
	put4(p + 12, i << 4 | (x & 15));
	return 1;
}

/* The next record that has a place there. 0 = there is none any more */
ALSO(JOIN) static int next_one(int small, int t)
{
	uint32_t all = small || t > PATHS ? entries(small, t) : 0;
	while (j->i[small] < all && !j->bad && !my.anew) {
		uint32_t i = j->i[small]++;
		memcpy(j->rec[small], entry(small, t, i), 1u << bits_of[t]);
		my.anew = (t == ARTISTS || t == IN_ARTISTS) && *j->rec[small] > TITLE - (t == ARTISTS); /* there is no such kind of name */
		if (!my.anew && stays(small, t, j->rec[small], i))
			return 1;
	}
	return 0;
}

/* The next piece of a table. 0 = all are complete; -1 = something is damaged */
ALSO(JOIN) static int join_table(void)
{
	static const uint8_t nothing[4];
	int t = (int)j->at.round, kind = 0, over = 0;
	if (t == TABLES)
		return 0;
	uint32_t size = 1u << bits_of[t];
	if (is_group(t)) {
		uint8_t one[8];
		int by = t < BY_ALBUM ? BY_ARTIST : t < BY_GENRE ? BY_ALBUM : BY_GENRE, n = 3 * (t - by);
		uint32_t i = j->i[0]++;
		const uint8_t *p = j->last;
		over = i == j->to.songs;
		if (over)
			memset(one, 255, 4);
		else if (!(p = excerpt_at(&j->in, 8 * j->to.t[by].at + (i << bits_of[by]), 1u << bits_of[by])))
			j->bad = 1;
		else if (i && !memcmp(p, j->last, (size_t)n))
			return 1;
		else
			put4(one, big3(memcpy(j->last, p, (size_t)n) + n - 3));
		put4(one + 4, i);
		give_out(one, 8);
		j->to.t[t].n++;
	} else {
		for (int b = 0; b < 2; b++)
			if (j->have[b] == 2)
				j->have[b] = (uint8_t)next_one(b, t);
		if (my.anew)
			return -1;
		over = !j->have[0] && !j->have[1];
		if (!over) {
			int b = !j->have[0] || (j->have[1] && memcmp(j->rec[1], j->rec[0], size) < 0);
			const uint8_t *p = j->rec[b];
			if (memcmp(p, j->was, size) < 0)
				return -1;
			memcpy(j->was, p, size);
			if (t == ARTISTS || t == IN_ARTISTS)
				kind = *p;
			if (t == IN_ARTISTS)
				j->to.can[p[1] / 8] |= (uint8_t)(1 << p[1] % 8);
			give_out(p, size);
			j->to.t[t + kind].n++;
			j->have[b] = 2;
		}
	}
	if (over) {
		j->at.round = (uint32_t)next_table(&j->to, &j->at, t);
		for (; j->at.end % SECTOR; j->at.end += 4)
			give_out(nothing, 4);
		put_down_all();
		j->bad = j->bad || !write_state(&j->file, &j->to);
		begin_table();
	}
	return 1;
}

/* ---------- all of it ---------- */

/* Reads the beginning of a file whose tables are not complete. 0 = it is none of these */
ALSO(JOIN) static int read_state(FIL *f, struct head *to)
{
	UINT n;
	return f_read(f, to, STATE, &n) == FR_OK && n == STATE && to->sign == SIGN && to->check == check(&to->sign, STATE - 4);
}

/* Begins, or goes on with the table where it was left; which numbers change is counted again */
PART(JOIN) static int begin_join(void)
{
	HERE(JOIN);
	memset(j, 0, offsetof(struct join, places));
	if (f_open(&j->small, lists_file(my.lists_in + NEW), FA_READ | FA_WRITE) != FR_OK || !read_state(&j->small, &j->b))
		return 0;
	if (j->b_at.how == TO_JOIN) {
		if (f_open(&j->file, lists_file(my.lists_in + SPARE), FA_READ | FA_WRITE | FA_OPEN_ALWAYS) != FR_OK)
			return 0;
		if (!read_state(&j->file, &j->to) || j->at.old != j->b.check) { /* from the start */
			j->to = j->b;
			memset(j->to.can, 0, sizeof(j->to.can));
			memset(j->to.t, 0, sizeof(j->to.t));
			j->at = (struct made){ .end = SECTOR, .entries = j->b_at.entries, .old = j->b.check };
			if (!write_state(&j->file, &j->to))
				return 0;
		}
	}
	j->gone.x = j->places;
	begin_table();
	return 1;
}

/* The next piece of the work. 0 = it is over, and my.made says how that ended */
PART(JOIN) static int join_on(void)
{
	HERE(JOIN);
	my.lists.have = my.notes.have = j->in.have = 0; /* something may have been drawn */
	my.made = TURNS;
	do
		for (int n = 16; n--;) {
			int more = j->step < TABLE ? find_out() ? 1 : -1 : join_table();
			if (j->bad)
				break;
			if (more < 0) {
				my.anew = 1;
				return 0;
			}
			if (j->step == WHO_LEAVES && j->b_at.how == NOT_KNOWN) { /* only a few differ */
				j->b_at.how = TO_JOIN;
				j->b_at.old = ix.check;
				if (!write_state(&j->small, &j->b))
					my.made = FAILED;
				return 0;
			}
			if (!more) {
				int broken = (int)j->b_at.broken;
				j->to.spent = ix.spent - j->spent + j->b.spent;
				my.made = (uint8_t)write_head(&j->file, &j->to, &j->at);
				f_close(&j->small);
				if (broken)
					f_unlink(walk_file(my.walk));
				return 0;
			}
		}
	while (!j->bad && (early() || j->out.n));
	my.made = FAILED;
	my.percent = PERCENT | (20 + (j->at.end + (j->out.at - j->at.end)) / 1024 * 80 / ((my.lists.size + 8 * j->b.t[IN_TITLES].at) / 1024 + 1));
	return !j->bad;
}
