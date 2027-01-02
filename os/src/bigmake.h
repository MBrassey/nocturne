/* Makes the sorted tables of a large collection (bigtabs.h) from the walk and the notes: .lists. Part of bigapp.c, and one of its parts that take
 * turns in memory (MAKE).
 *
 * What is to be sorted is cut into pieces that fit into memory. Each is sorted there and written, and then eight of them at a time become one,
 * until eight or fewer are left: from these the records come in order, and whoever takes them writes a table. There are sixteen rounds of this kind,
 * one after the other (rounds[]), and what one has made others read again. How far it is stands at the beginning of the new file after each pass. So it
 * can be left at any time, and goes on from there; the tables of before are in use until these are complete.
 *
 * What lies between two rounds is in a file of its own: the numbers of names for so many songs in a row as have them in common, and each song as
 * the numbers of its names. Behind that are two halves, between which the pieces go to
 * and fro. */

#define RUNS 8
#define WINDOW 1024 /* no record lies in two of them */
enum { SPREAD = TABLES, JOINED, DONE }; /* rounds that make no table */
static const uint8_t rounds[] WORDS(MAKE) = { LIVE, PATHS, ARTISTS, SPREAD, TITLES, JOINED, BY_ARTIST, BY_ARTIST + 1, BY_ARTIST + 2, BY_ALBUM, BY_ALBUM + 1,
	BY_GENRE, BY_GENRE + 1, BY_GENRE + 2, BY_GENRE + 3, IN_ARTISTS, DONE };

static struct make {
	struct head to;               /* the beginning of the file that is made: NEW */
	struct made at;
	uint32_t i;                   /* how far this pass is in what it reads */
	uint32_t n;                   /* records in the pool */
	uint32_t group;               /* the runs that are merged now */
	int runs;                     /* so many of them are not at their end */
	uint8_t first[RUNS];          /* which ones, the one with the least record first */
	struct run { uint32_t at, end; struct excerpt in; } run[RUNS];
	struct excerpt from;
	struct out out[2];
	uint32_t now[3];              /* the numbers of the names of this song; or for each kind of name, the last record in the pool + 1 */
	uint8_t last[NAME_ENTRY + 1]; /* the name before */
	uint8_t bad;                  /* the card failed, or is full */
	FIL walk, work, file;
	uint8_t pool[RUNS * WINDOW];
} *const m = (void *)pool;
#define CUTS (sizeof(m->pool) >> bits())      /* so many records are sorted at once */
_Static_assert(sizeof(struct make) <= sizeof(pool), "make");
_Static_assert(offsetof(struct make, at) == sizeof(struct head) && SECTOR <= offsetof(struct make, walk), "make");

static void put4(uint8_t *p, uint32_t n)
{
	n = __builtin_bswap32(n);
	memcpy(p, &n, 4);
}

static int now_made(void) { return rounds[m->at.round]; }
/* a record has 1 << this bytes */
ALSO(MAKE) static uint32_t bits(void) { return now_made() < TABLES ? bits_of[now_made()] : 3; }
/* Such a round only looks through a table that is in order already */
ALSO(MAKE) static int only_groups(void) { return now_made() > BY_ARTIST && now_made() < IN_ARTISTS && !is_by(now_made()); }

/* Where something is in the file between the rounds: behind so many times 4 bytes for each entry of the walk, in whole windows */
enum { STRETCHES = 0, SONGS = 6, HALVES = 10 };
ALSO(MAKE) static uint32_t behind(uint32_t n)
{
	uint32_t all = m->at.how == TO_JOIN ? m->to.songs - m->at.first : m->at.entries;
	return 4 * n * ((all + WINDOW / 4) & ~(WINDOW / 4 - 1u));
}
ALSO(MAKE) static uint32_t place_in(uint32_t half, uint32_t record)
{
	return behind(HALVES) + half * (((m->at.all << bits()) + WINDOW - 1) & ~(WINDOW - 1u)) + (record << bits());
}

/* ---------- writing ---------- */

ALSO(MAKE) static void write_out(FIL *f, uint32_t at, const uint8_t *p, uint32_t n) { m->bad = m->bad || !write_much(f, at, p, n); }

ALSO(MAKE) static void flush(struct out *o)
{
	if (o->n)
		write_out(o->file, o->at, o->to, o->n);
	o->at += o->n;
	o->n = 0;
}

ALSO(MAKE) static void give(int o, const void *p, uint32_t n)
{
	struct out *out = &m->out[o];
	memcpy(out->to + out->n, p, n);
	out->n += n;
	if (!((out->at + out->n) % out->room))
		flush(out);
}

/* ---------- where records come from ---------- */

ALSO(MAKE) static const void *read_from(FIL *f, uint32_t at, uint32_t n)
{
	if (m->from.file != f || !m->from.have)
		m->from = (struct excerpt){ .file = f, .in = (uint8_t *)strip, .room = 2048, .size = 0xffffffff, .reads = 1 << 30 };
	const void *p = excerpt_at(&m->from, at, n);
	m->bad |= !p;
	return p ? p : memset(strip, 0, n);
}

/* Song i of those that are asked for here, in the order of the notes: its note is *ref, and its names are in `tag`. 0 = that cannot be read, -1 = there
 * are no more */
ALSO(MAKE) static int next_song(uint32_t i, uint32_t *ref)
{
	i += m->at.first;
	if (i >= m->to.songs)
		return -1;
	*ref = big4(read_from(&m->file, 8 * m->to.t[LIVE].at + 4 * i, 4));
	if (names_of(*ref))
		return 1;
	if (sound(&my.note_file))
		m->at.broken = 1;
	else
		m->bad = 1;
	return *ref ? 0 : -1; /* no song has the number 0: what follows is worth nothing either */
}

/* All words of a name, each with the letters that follow it in the next ones */
ALSO(MAKE) static int words(uint8_t *to, const uint8_t *key, uint32_t is, int kind)
{
	const uint8_t *end = key, *p = key;
	int all = 0;
	while (end < key + NAME_KEY - (kind < TITLE) && *end)
		end++;
	while (p < end) {
		uint8_t *word = to + 16 * all;
		uint32_t n = 0, most = 0;
		memset(word, 0, 16);
		*word = (uint8_t)kind;
		for (const uint8_t *s = p; s < end && n < WORD; s++)
			if (*s >= '0')
				word[++n] = *s;
		for (const uint8_t *before = to; before < word; before += 16) { /* as many letters as it has in common with one of these find that one */
			for (n = 0; n < WORD && before[n + 1] == word[n + 1];)
				n++;
			if (n > most)
				most = n;
		}
		put4(word + 12, is << 4 | most);
		m->to.can[word[1] / 8] |= (uint8_t)(1 << word[1] % 8);
		all++;
		while (p < end && *p++ != ' ')
			;
	}
	return all;
}
#define MOST_WORDS (NAME_KEY / 2)

/* ---------- what each round sorts ---------- */

/* Entry i of what the round reads becomes records, which come to `to`: how many, one where nothing is said. -1 = there are no more entries */

/* A song of the walk, or a folder of it */
ALSO(MAKE) static int of_walk(uint8_t *to, uint32_t i)
{
	if (i == m->at.entries)
		return -1;
	const uint32_t *entry = read_from(&m->walk, 8 * i + 8, 8);
	int t = now_made(), folder = entry[1] >> 31;
	if (t == LIVE) {
		m->to.sum += check(entry, 8);
		++*(folder ? &m->to.folders : &m->to.songs);
	}
	if (folder != (t == PATHS))
		return 0;
	put4(to, entry[!folder]);
	if (folder)
		put4(to + 4, i + 1);
	return 1;
}

/* The names of a song, but for those that the one before has, too */
ALSO(MAKE) static int names_of_song(uint8_t *to, uint32_t i)
{
	uint32_t ref;
	int is = next_song(i, &ref), n = 0;
	if (is <= 0)
		return is;
	m->to.spent += my.note.bytes & ~3u;
	for (int f = ARTIST; f < TITLE; f++) {
		uint32_t *last = &m->now[f];
		memset(to, 0, 128);
		name_entry(to, f);
		if (*last && !memcmp(m->pool + 128 * (*last - 1), to, NAME_ENTRY))
			continue;
		put4(to + NAME_ENTRY, ref);
		*last = (uint32_t)(to - m->pool) / 128 + 1;
		to += 128;
		n++;
	}
	return n;
}

ALSO(MAKE) static int title_of_song(uint8_t *to, uint32_t i)
{
	uint8_t key[NAME_KEY + 1];
	uint32_t ref;
	int is = next_song(i, &ref);
	if (is <= 0)
		return is;
	name_key(key, name(TITLE));
	memcpy(to, key, TITLE_KEY);
	put4(to + TITLE_KEY, ref);
	return 1;
}

/* The words of all names, one kind after the other, and then those of the titles */
ALSO(MAKE) static int words_of_all(uint8_t *to, uint32_t i)
{
	uint8_t key[NAME_KEY + 1];
	uint32_t ref;
	for (int k = ARTISTS; k <= GENRES; k++) {
		uint32_t n = m->to.t[k].n;
		if (i < n)
			return words(to, (const uint8_t *)read_from(&m->file, 8 * m->to.t[k].at + 128 * i, 128) + 1, i, k - ARTISTS);
		i -= n;
	}
	int is = next_song(i, &ref);
	if (is <= 0)
		return is;
	name_key(key, name(TITLE));
	return words(to, key, ref, TITLE);
}

/* A song as numbers, 3 bytes each: of the names by which it is sorted in this table, then the disc and track, and that of its title */
ALSO(MAKE) static void song_in_numbers(uint8_t *to, uint32_t i)
{
	const uint8_t *p = read_from(&m->work, behind(SONGS) + 16 * i, 16);
	memset(to, 0, 1u << bits());
	for (const uint8_t *f = names_in(now_made()); *f != TITLE; f++, to += 3)
		memcpy(to, p + 3 * *f, 3);
	memcpy(to, p + 9, 5);
}

/* Where another name begins in a table that is in order already. 0 = this song has the same as the one before */
ALSO(MAKE) static int next_group(uint8_t *to, uint32_t i)
{
	int t = now_made(), by = t < BY_ALBUM ? BY_ARTIST : t < BY_GENRE ? BY_ALBUM : BY_GENRE;
	uint32_t n = 3u * (uint32_t)(t - by);
	const uint8_t *p = read_from(&m->file, 8 * m->to.t[by].at + (i << bits_of[by]), 1u << bits_of[by]);
	if (i && !memcmp(p, m->last, n))
		return 0;
	memcpy(m->last, p, n);
	put4(to, big3(p + n - 3));
	put4(to + 4, i);
	return 1;
}

/* The next entry becomes records: how many. -1 = there are no more */
ALSO(MAKE) static int more(uint8_t *to)
{
	uint32_t i = m->i++;
	switch (now_made()) {
	case LIVE:
	case PATHS:
		return of_walk(to, i);
	case ARTISTS:
		return names_of_song(to, i);
	case SPREAD:
		if (i == m->at.stretches)
			return -1;
		memcpy(to, read_from(&m->work, behind(STRETCHES) + 8 * i, 8), 8);
		return 1;
	case TITLES:
		return title_of_song(to, i);
	case IN_ARTISTS:
		return words_of_all(to, i);
	}
	/* the others read the songs in the order of their titles */
	if (i == m->to.t[TITLES].n) {
		if (only_groups()) /* where the last one ends */
			put4(to, 0xffffffff), put4(to + 4, i);
		return -1;
	}
	if (only_groups())
		return next_group(to, i);
	if (now_made() == JOINED) {
		memcpy(to, (const uint8_t *)read_from(&m->file, 8 * m->to.t[TITLES].at + 32 * i, 32) + TITLE_KEY, 4);
		put4(to + 4, i);
	} else {
		song_in_numbers(to, i);
	}
	return 1;
}

/* ---------- in order ---------- */

ALSO(MAKE) static int is_before(const uint32_t *a, const uint32_t *b)
{
	for (uint32_t n = 1u << bits() >> 2; --n && *a == *b; a++)
		b++;
	return __builtin_bswap32(*a) < __builtin_bswap32(*b);
}

/* The record comes down to its place among those of the pool, of which each is not before two others */
ALSO(MAKE) static void sift(uint32_t i, uint32_t n)
{
	uint32_t *all = (void *)m->pool, words = 1u << bits() >> 2;
	for (uint32_t k; (k = 2 * i + 1) < n; i = k) {
		if (k + 1 < n && is_before(all + k * words, all + (k + 1) * words))
			k++;
		uint32_t *a = all + i * words, *b = all + k * words;
		if (!is_before(a, b))
			return;
		for (uint32_t j = 0; j < words; j++) {
			uint32_t keep = a[j];
			a[j] = b[j];
			b[j] = keep;
		}
	}
}

ALSO(MAKE) static void sort(uint32_t n)
{
	uint32_t *all = (void *)m->pool, words = 1u << bits() >> 2;
	for (uint32_t i = n / 2; i--;)
		sift(i, n);
	while (n-- > 1) {
		for (uint32_t j = 0; j < words; j++) {
			uint32_t keep = all[j];
			all[j] = all[n * words + j];
			all[n * words + j] = keep;
		}
		sift(0, n);
		if (!(n % 64))
			wdt_feed();
	}
}

/* The record that comes next in a run */
ALSO(MAKE) static const uint32_t *next_in(int k)
{
	struct run *r = &m->run[k];
	const void *p = excerpt_at(&r->in, place_in(m->at.half, r->at), 1u << bits());
	m->bad |= !p;
	return p ? p : r->in.in;
}

/* The run at place i among the first ones comes to its place */
ALSO(MAKE) static void settle(int i)
{
	for (; i + 1 < m->runs && is_before(next_in(m->first[i + 1]), next_in(m->first[i])); i++) {
		uint8_t keep = m->first[i];
		m->first[i] = m->first[i + 1];
		m->first[i + 1] = keep;
	}
}

/* Eight runs begin to become one. 0 = there are no more of them */
ALSO(MAKE) static int gather(void)
{
	uint32_t from = m->group++ * RUNS * m->at.run;
	for (int k = 0; k < RUNS && from < m->at.all; k++, from += m->at.run)
		m->run[m->runs++] = (struct run){ from, least(from + m->at.run, m->at.all), { .file = &m->work, .in = m->pool + k * WINDOW, .room = WINDOW,
			.size = 0xffffffff, .reads = 1 << 30 } };
	for (int k = m->runs; k--;) {
		m->first[k] = (uint8_t)k;
		settle(k);
	}
	return m->runs;
}

/* A record, in order now. One that cannot be, as the file was damaged meanwhile, is left out, and all songs are read again afterwards */
ALSO(MAKE) static void take_in(const uint8_t *p)
{
	int t = now_made();
	if (*(const uint32_t *)(const void *)(p + (1u << bits()) - 4) == 0xffffffff) /* it only filled a piece */
		return;
	if ((t == ARTISTS || t == IN_ARTISTS) && *p > TITLE - (t == ARTISTS)) {
		m->at.broken = 1;
		return;
	}
	if (t == JOINED) { /* a song and the number of its title. What it has in common with others comes in the same order */
		uint32_t ref = big4(p), title = big4(p + 4), is = 0;
		while (m->i < m->at.stretches) {
			const uint8_t *s = read_from(&m->work, behind(STRETCHES) + 8 * m->i, 8);
			if (big4(s) > ref)
				break;
			is = big4(s + 4);
			if (is >> 30 < TITLE)
				m->now[is >> 30] = is & 0xffffff;
			m->i++;
		}
		uint8_t song[16] = { 0 }, *to = song;
		for (int f = ARTIST; f < TITLE; f++)
			to = put3(to, m->now[f]);
		const struct note *note = (const void *)excerpt_at(&my.notes, 4 * ref, NOTE);
		is = note ? note->number : 0;
		*to++ = (uint8_t)(is >> 8);
		*to++ = (uint8_t)is;
		put3(to, title);
		give(0, song, sizeof(song));
		return;
	}
	if (t == ARTISTS) {
		uint32_t ref[2];
		memcpy(ref, p + NAME_ENTRY, 4);
		if (memcmp(m->last, p, NAME_ENTRY)) { /* a name that was not there yet */
			memcpy(m->last, p, NAME_ENTRY);
			m->to.t[ARTISTS + *p].n++;
			give(0, m->last, NAME_ENTRY);
			give(0, "\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0", 128 - NAME_ENTRY);
		}
		put4((uint8_t *)&ref[1], (uint32_t)*p << 30 | (m->to.t[ARTISTS + *p].n - 1));
		give(1, ref, sizeof(ref));
		m->at.stretches++;
		return;
	}
	if (t < TABLES)
		m->to.t[t + (t == IN_ARTISTS ? *p : 0)].n++;
	give(0, p, 1u << bits());
}

/* ---------- one pass after the other ---------- */

/* What is written now goes there. Beside windows into other files there is less room for it */
ALSO(MAKE) static void begin_pass(void)
{
	int t = now_made(), last = m->at.run * RUNS >= m->at.all && m->at.run;
	m->i = m->n = m->group = 0;
	m->runs = 0;
	m->from.have = 0;
	memset(m->now, 0, sizeof(m->now));
	memset(m->last, 255, sizeof(m->last)); /* no name is like that */
	m->out[0] = m->out[1] = (struct out){ &m->work, behind(STRETCHES), 0, 2048, (uint8_t *)strip + 2048 };
	struct out *o = m->out;
	o->to = (uint8_t *)strip;
	if (t == JOINED && last) {
		o->to += 4096;
		o->room = 1024;
	} else if (only_groups()) {
		o->to += 2048;
	} else if (t != ARTISTS) {
		o->room = 4096;
	}
	if (!last && !only_groups()) {
		o->at = place_in(!m->at.half, 0);
	} else if (t < TABLES) {
		o->file = &m->file;
		o->at = m->at.end;
	} else {
		o->at = behind(t == SPREAD ? STRETCHES : SONGS);
	}
}

/* The pool becomes a piece, filled up with records behind all others */
ALSO(MAKE) static void cut(void)
{
	memset(m->pool + (m->n << bits()), 255, (CUTS - m->n) << bits());
	sort(m->n);
	write_out(&m->work, place_in(0, m->at.all), m->pool, sizeof(m->pool));
	m->at.all += CUTS;
	m->n = 0;
	memset(m->now, 0, sizeof(m->now));
}

/* How far it is. Everything else is on the card before that */
ALSO(MAKE) static void keep_state(void)
{
	m->bad = m->bad || !sync_well(&m->work) || !write_state(&m->file, &m->to);
}

ALSO(MAKE) static void end_pass(void)
{
	int t = now_made();
	flush(m->out);
	flush(m->out + 1);
	if (!m->at.run && !only_groups()) { /* cut in pieces */
		m->at.run = CUTS;
	} else if (m->at.run * RUNS < m->at.all) { /* there are fewer of them */
		m->at.run *= RUNS;
		m->at.half ^= 1;
	} else { /* done */
		if (t < TABLES) {
			static const uint8_t nothing[4];
			next_table(&m->to, &m->at, t);
			for (; m->at.end % SECTOR; m->at.end += 4)
				give(0, nothing, 4);
			flush(m->out);
		}
		m->at.round++;
		m->at.run = m->at.all = m->at.half = 0;
	}
	keep_state();
	begin_pass();
}

/* Entry i of the walk, as a sum */
ALSO(MAKE) static uint32_t walked(uint32_t i) { return check(read_from(&m->walk, 8 * i, 8), 8); }

/* Begins, or goes on where it was left. 0 = that is not possible */
PART(MAKE) static int begin_make(void)
{
	UINT n = 0;
	const uint8_t how = FA_READ | FA_WRITE | FA_OPEN_ALWAYS;
	HERE(MAKE);
	memset(m, 0, offsetof(struct make, pool));
	if (!my.songs || f_open(&m->walk, walk_file(my.walk), FA_READ) != FR_OK || f_open(&m->work, lists_file(my.lists_in + SPARE), how) != FR_OK
		|| f_open(&m->file, lists_file(my.lists_in + NEW), how) != FR_OK)
		return 0;
	my.notes.size = (uint32_t)f_size(&my.note_file);
	uint32_t all = my.songs + my.folders;
	if (f_read(&m->file, &m->to, STATE, &n) != FR_OK || n < STATE || m->to.sign != SIGN || m->to.check != check(&m->to.sign, STATE - 4)
		|| !m->at.entries || m->at.entries > all || walked(m->at.entries) != m->at.last || (m->at.entries < all ? my.whole && ix.songs : m->at.sum != my.sum)
		|| (m->at.how == TO_JOIN && (my.anew || m->at.old != ix.check))) {
		memset(m, 0, SECTOR); /* it begins with these two */
		m->to.sign = SIGN;
		m->at.entries = all;
		m->at.last = walked(all);
		m->at.sum = my.sum;
		m->at.end = SECTOR;
		write_out(&m->file, 0, (uint8_t *)&m->to, SECTOR);
		write_out(&m->work, 0, (uint8_t *)&m->to, SECTOR); /* tables from before that lie there are not complete any more, whatever comes */
		m->bad = m->bad || !sync_well(&m->work);
	}
	begin_pass();
	return !m->bad;
}

/* All rounds are done: how that ended */
ALSO(MAKE) static int all_made(void)
{
	int broken = (int)m->at.broken;
	if (m->at.how == TO_JOIN)
		return TURNS;
	if (m->bad || !write_head(&m->file, &m->to, &m->at))
		return FAILED;
	f_close(&m->walk);
	f_close(&m->work);
	if (broken) /* then all of them are read again */
		f_unlink(walk_file(my.walk));
	return MADE;
}

/* For the last line: how much of the work is done. The rounds take this many hundredths of it, and most of them have several passes: one that
 * cuts, and those that make eight pieces one. */
ALSO(MAKE) static uint32_t part_done(void)
{
	static const uint8_t takes[] WORDS(MAKE) = { 3, 1, 21, 2, 16, 8, 6, 0, 0, 5, 0, 6, 0, 1, 1, 30 };
	uint32_t done = 0, all = m->at.all / 256 + 1, now = m->group * RUNS * m->at.run / 256, over = 1, left = 1;
	if (m->at.how == TO_JOIN)
		return 15 + m->at.round / 4;
	for (uint32_t i = 0; i < m->at.round; i++)
		done += takes[i];
	if (!m->at.run)
		return done;
	for (uint32_t run = m->at.run; run > CUTS; run /= RUNS)
		over++;
	for (uint32_t run = m->at.run; run * RUNS < m->at.all; run *= RUNS)
		left++;
	return done + takes[m->at.round] * (over * all + least(now, all)) / ((over + left) * all);
}

/* The next piece of the work. 0 = it is over: my.made says whether there are new tables */
PART(MAKE) static int make_on(void)
{
	uint8_t one[16];
	HERE(MAKE);
	m->from.have = 0; /* something may have been drawn */
	do {
		if (now_made() == ARTISTS && m->at.how == NOT_KNOWN) {
			if (ix.whole && my.whole && !my.anew) { /* perhaps only a few songs are new */
				my.made = TURNS;
				return 0;
			}
			m->at.how = ALL_ANEW;
			begin_pass();
		}
		if (now_made() == DONE) {
			my.made = (uint8_t)all_made();
			return 0;
		}
		for (int i = 16; i--;) {
			if (only_groups()) {
				int is = more(one);
				if (is) {
					m->to.t[now_made()].n++;
					give(0, one, 8);
				}
				if (is < 0) {
					end_pass();
					break;
				}
			} else if (!m->at.run) {
				int is = more(m->pool + (m->n << bits()));
				if (is > 0)
					m->n += (uint32_t)is;
				if (is < 0 ? m->n : m->n + (now_made() == ARTISTS ? 3 : now_made() == IN_ARTISTS ? MOST_WORDS : 1) > CUTS)
					cut();
				if (is < 0) {
					end_pass();
					break;
				}
			} else if (m->runs || gather()) {
				int k = *m->first;
				const void *p = next_in(k);
				if (m->at.run * RUNS < m->at.all)
					give(0, p, 1u << bits());
				else
					take_in(p);
				if (++m->run[k].at < m->run[k].end)
					settle(0);
				else
					memmove(m->first, m->first + 1, (size_t)--m->runs);
			} else {
				end_pass();
				break;
			}
		}
	} while (!m->bad && (early() || (m->out[0].n && now_made() != ARTISTS && !only_groups()))); /* no part of a sector is written that way */
	flush(m->out);
	flush(m->out + 1);
	my.made = 0;
	my.percent = PERCENT | part_done();
	return !m->bad;
}
