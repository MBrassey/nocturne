/* What there is, in 12 KB. Part of libapp.c.
 *
 * Every song has a number (libfind.h). Artists, albums, genres and titles are sorted tables with a few letters of each name; all of
 * a name is read from its song again when it is to be seen. Songs of one artist, album and genre that follow each other share a
 * `run`, which refers to these tables: four bytes for an album. All tables lie one behind the other and move when one grows; the runs
 * come from the other end. When they meet, the table of titles loses its end: LIST holds any other part of it, or of a list of some
 * songs only, and is made anew from the songs. When these two are short, the longest keys lose a letter. */

enum { LIST = BAND, PLACES, FOLDERS = PLACES + 2, TABLES }; /* they come after ARTIST, ALBUM, GENRE and TITLE (libtags.h) */
#define POOL 10480
#define FEW 60       /* as long as TITLE and LIST have more than this the keys keep all of their letters: then few are alike, and it takes
                      * little to put what is on show in its exact order */
#define ALWAYS 20    /* there is always room for so many there */
#define MOST_SONGS 32000
#define DONE 0x8000u /* in an entry's number: it is in its exact place among those with the same letters */

static struct index {
	uint32_t check;           /* of all that follows, in the file (libfile.h) */
	uint32_t sum;             /* of all songs and folders, to see whether they are still the same */
	int stores;               /* which were in (library.h) */
	int songs;                /* as far as is known */
	uint32_t runs;
	int full;                 /* not all songs had room */
	uint8_t size[TABLES + 1]; /* of an entry. In the first five: two bytes for its number, the key, and in three of them.. */
	uint8_t wide;             /* ..one byte more for the number, as long as there is room. It is a sum of the name, and more than one name
	                           * may begin with the same letters */
	uint16_t at[TABLES + 1];  /* where each table begins, and the one before it ends */
	uint16_t out[LIST + 1][2]; /* TITLE and LIST: so many entries had no room, before and behind those that are there */
	uint32_t pool[POOL / 4];
} ix;

static uint8_t *place(int t, int i) { return (uint8_t *)ix.pool + ix.at[t] + i * ix.size[t]; }
static int entries(int t) { return (ix.at[t + 1] - ix.at[t]) / ix.size[t]; }
static uint32_t *run(uint32_t i) { return ix.pool + POOL / 4 - 1 - i; }
static int wide(int t) { return t < TITLE && ix.wide; }
static uint32_t letters_of(int t) { return ix.size[t] - 2u - (uint32_t)wide(t); }
static int number_at(int t, int i)
{
	const uint8_t *p = place(t, i);
	return p[0] | (p[1] & 127) << 8 | (wide(t) ? p[ix.size[t] - 1] << 15 : 0);
}

/* Makes room for n bytes before entry i of table t, or with n < 0 takes bytes out there */
static uint8_t *move(int t, int i, int n)
{
	uint8_t *p = place(t, i), *end = place(TABLES, 0);
	memmove(p + (n > 0 ? n : 0), p - (n < 0 ? n : 0), (size_t)(end - p + (n < 0 ? n : 0)));
	while (++t <= TABLES)
		ix.at[t] = (uint16_t)(ix.at[t] + n);
	return p;
}

static uint8_t *append(int t, int n) { return move(t, entries(t), n); }

/* The first entry of t with this key, or with behind = 1 the first one after those with it */
static int edge(int t, const uint8_t *key, int behind)
{
	int i = 0, hi = entries(t);
	while (i < hi) {
		int mid = (i + hi) / 2;
		if (memcmp(place(t, mid) + 2, key, letters_of(t)) < behind)
			i = mid + 1;
		else
			hi = mid;
	}
	return i;
}

/* The entry of t with this key and number, or -1 */
static int seek(int t, const uint8_t *key, int n)
{
	int i = edge(t, key, 1);
	if (!wide(t))
		n &= ~DONE & 0xffff;
	for (int k = edge(t, key, 0); k < i; k++)
		if (number_at(t, k) == n)
			return k;
	return -1;
}

/* where the highlighted entry is in t, or would be */
static int mine(int t)
{
	int i = seek(t, my.v->pivot, my.v->number);
	return i < 0 ? edge(t, my.v->pivot, 0) : i;
}

/* Takes entries out of TITLE or LIST: the last one, or in LIST the first one if that is farther from the highlighted one; with those that
 * have the same letters, unless that is more than half of the table. So there are no gaps in what stays, and out[] says where in the whole
 * list it begins. */
static void shed(int t)
{
	int n = entries(t), last = t == TITLE || mine(t) <= n / 2, k = edge(t, place(t, last ? n - 1 : 0) + 2, !last);
	if (last)
		k = n - k;
	if (k > n / 2)
		k = 1;
	ix.out[t][last] = (uint16_t)(ix.out[t][last] + k);
	move(t, last ? n - k : 0, -k * ix.size[t]);
}

/* All entries of t lose their last byte, or the one before it */
static void cut(int t, int before)
{
	int s = ix.size[t] - 1, all = entries(t);
	for (int i = 0; i < all; i++) {
		uint8_t *p = place(t, i);
		if (before)
			p[s - 1] = p[s];
		memmove(place(t, 0) + i * s, p, (size_t)s);
	}
	ix.size[t]--;
	move(t, all, -all);
}

/* 1 = there are n bytes left now */
static int room(uint32_t n)
{
	while (ix.at[TABLES] + 4 * ix.runs + n > POOL) {
		int most = ARTIST, sheds = entries(LIST) > entries(TITLE) ? LIST : TITLE;
		for (int i = ARTIST; i < LIST; i++) /* LIST keeps its letters: list_key() */
			if (letters_of(i) > letters_of(most))
				most = i;
		if (entries(sheds) > (letters_of(most) < 2 ? ALWAYS : FEW)) {
			shed(sheds);
		} else if (letters_of(most) > 1) {
			cut(most, wide(most));
		} else if (ix.wide) {
			for (int t = ARTIST; t < TITLE; t++)
				cut(t, 0);
			ix.wide = 0;
		} else {
			return 0;
		}
	}
	return 1;
}

/* ---------- names in order ---------- */

#define FOLDED NAME_KEY
#define FORMAT 3 /* of the library's file. Another number for each change of its structures, of name_key() or of what tags mean: then
                  * files from before are not used */
static uint8_t folded[4 + FOLDED]; /* there may be something else before it: list_key() */

static uint32_t check(const void *p, uint32_t n)
{
	uint32_t h = FORMAT;
	for (const uint8_t *b = p; n--;)
		h = (h ^ *b++) * 16777619u;
	return h;
}

/* A name's key goes into folded[]. Returns 23 bits made of all of it. */
static uint32_t fold(const char *s)
{
	name_key(folded, s);
	return check(folded, FOLDED) >> 9;
}

/* ---------- which songs have what ---------- */

/* a run: how many songs come after its first, up to 15; and the places of their artist, album and genre in the tables */
static uint32_t shift(int t) { return (uint32_t)t * 10 + 4; }
static uint32_t bits(int t) { return 1023u << shift(t); }
static uint32_t part_of(uint32_t r, int t) { return r >> shift(t) & 1023; }

static int put_in(int t, int n);
/* Entry i of table t has moved to place `to` before it, or a new one has come there. The runs have to know, and so do a list that is in
 * the order of this table, and what is highlighted in it: list_key() */
static void renumber(int t, int to, int i)
{
	struct view *v = my.v;
	for (uint32_t k = 0; t < TITLE && k < ix.runs; k++) {
		int n = (int)part_of(*run(k), t);
		if (n >= to && n <= i)
			*run(k) += (uint32_t)(n == i ? to - i : 1) << shift(t);
	}
	if (!v->mask || t != (v->kind == TITLE ? ALBUM : v->kind))
		return;
	for (int k = -1; k < entries(LIST); k++) {
		uint16_t *p = (void *)(k < 0 ? v->pivot : place(LIST, k) + 2);
		int n = __builtin_bswap16(*p);
		if (n < to || n > i)
			continue;
		*p = __builtin_bswap16((uint16_t)(n == i ? to : n + 1));
		if (n == i && k >= 0) { /* these come before others now */
			n = number_at(LIST, k);
			memcpy(folded, p, KEY);
			move(LIST, k, -ix.size[LIST]);
			put_in(LIST, n);
		}
	}
}

/* The entry for folded[] in t with this number: the one that is there, or a new one behind those with the same key. -1 = no room. */
static int put_in(int t, int n)
{
	int i = seek(t, folded, n), all = entries(t);
	if (i >= 0)
		return i;
	i = edge(t, folded, 1);
	int last = i == all, same = i - edge(t, folded, 0);
	if (ix.out[t][last] && (last ? !same || same > all / 2 : !i)) { /* beyond an end where others had no room */
		ix.out[t][last]++;
		return -1;
	}
	if (!room(ix.size[t]))
		return -1;
	if (entries(t) != all) /* others had to go: it has another place now, or none */
		return put_in(t, n);
	uint8_t *p = move(t, i, ix.size[t]);
	*(uint16_t *)(void *)p = (uint16_t)(n & ~DONE);
	p[ix.size[t] - 1] = (uint8_t)(n >> 15);
	memcpy(p + 2, folded, letters_of(t));
	renumber(t, i, 1024);
	return i;
}

/* The first song from number `from` on whose run has `want` in the bits of `mask`; -1 = none. Then my.here is this run, my.last its
 * last song, and my.matched says how many songs match. */
static int scan(uint32_t mask, uint32_t want, int from)
{
	int n = 0, found = -1;
	my.matched = 0;
	for (uint32_t i = 0; i < ix.runs; i++) {
		uint32_t r = *run(i);
		int begin = n;
		n += (int)(r & 15) + 1;
		if ((r & mask) == want) {
			my.matched += n - begin;
			if (found < 0 && n > from) {
				found = begin > from ? begin : from;
				my.here = r;
				my.last = n - 1;
			}
		}
	}
	return found;
}

/* The first song from `from` on that has all of this in common with song n */
static int alike(uint32_t mask, int n, int from)
{
	scan(0, 0, (uint16_t)n);
	return scan(mask, my.here & mask, from);
}

/* The song that stands for entry i of t, the first of an artist, album or genre. my.here is its run. */
static int song_at(int t, int i)
{
	return t < TITLE ? scan(bits(t), (uint32_t)i << shift(t), 0) : scan(0, 0, number_at(t, i));
}
