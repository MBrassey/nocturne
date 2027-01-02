/* Text in every script. Latin letters are part of the system; those with accents are put together from the letter and its marks. All
 * others are read from the firmware image on the player's own storage when they are needed. LETTERS.ART has those of our own for
 * most scripts (tools/mkassets.py). The rest, above all Chinese and Korean, comes from UNICODE.FON, the font of the original system: 33
 * bytes for each character up to 0xffff, 16 rows of one byte or, if it is wider than 8 pixels, of two, and then its width. Without it
 * (the system was started over USB) there are boxes instead.
 *
 * Pictures are numbered: up to 0xbf they are those of the fonts in the system (as far as a font has them, see tools/mkassets.py), and from
 * MORE on those that a font has beside them. All others are characters to be read. */
#include <string.h>
#include "gfx.h"
#include "lang.h"
#include "load.h"
#include "ui.h"
#include "hw.h"
#include "ff.h"

#define BAD 0xfffd /* the sign for what cannot be read or shown */
#define EMOJI 0x1f000 /* from here on */
#define MORE 0xf800

/* ---------- the letters that are read ---------- */

#define RECORD 33
#define LETTER 64 /* bytes of one in our own file: a body and a bold one in turn */
struct shape {
	uint16_t c;
	uint8_t bytes, w;   /* of all this, an even number, | USED since the last round; how far it is to the next letter */
	uint8_t place, box; /* x + 10 | (y + 1) << 4, w | h << 4. Of what is not packed: the first row, and 0 */
	uint8_t row[];      /* packed; or 16 rows of 8 pixels, or 14 of 16 */
};
#define USED 1
/* Those read last: from 0 to `hand`, where the next one goes, and from `older` to `end`, which are the next to give way. */
static EXTRA uint8_t have[54 * 34 + 8] __attribute__((aligned(4))); /* what a list of six Chinese names shows; the unpacker looks ahead */
static EXTRA uint16_t hand, older, end;
static EXTRA uint32_t art, unicode; /* where the files begin; 0 = there is none */

AT_START void glyphs_start(void)
{
	static const char letters[] START_TABLE = "NOCLETTRART", others[] START_TABLE = "UNICODE FON";
	art = image_file(letters, 0);
	unicode = image_file(others, 0x10000 * RECORD); /* there is another, larger one */
}

static EXTRA const struct font *f; /* what is drawn with, where, and how */
static EXTRA int top;
static EXTRA uint16_t color;
static EXTRA const char *after; /* the last letter drawn, with its marks */

/* which of the font's own pictures it is, or BAD */
static uint32_t own(uint32_t c) { return c - ' ' < f->n ? c - ' ' : c - MORE < f->extra ? c - MORE + f->n : BAD; }

/* the same one, if it is in memory, or 0 */
static const struct glyph *kept(uint32_t c)
{
	uint32_t n = own(c);
	return f->gl && n < BAD && f->gl[n].off != GLYPH_READ ? &f->gl[n] : 0;
}

/* Which letter of our own file it is; what we have none for is above them all. First there are a body and a bold one in turn for all scripts.
 * Then come those of the typefaces for reading: of each its own pictures, and then Greek and Cyrillic ones. */
static uint32_t ours(uint32_t c)
{
	uint32_t n = 0;
	if (own(c) < BAD)
		return f->set - f->n - f->extra + own(c);
	for (int i = 0; i < SCRIPTS; n += scripts[i++][1])
		if (c - scripts[i][0] < scripts[i][1]) {
			n += c - scripts[i][0];
			return f->set && n < ART_SET ? f->set + n : 2 * n + f->bold;
		}
	return BAD;
}

static const struct shape *shape(uint32_t c)
{
	static const uint8_t box[RECORD] = { [4] = 0x7e, 0x42, 0x42, 0x42, 0x42, 0x42, 0x42, 0x42, 0x7e, [32] = 8 };
	union { struct shape s; uint8_t b[LETTER + 2]; } new;
	uint32_t n = ours(c), key = n < BAD ? 0xe000 + n : c;
	struct shape *s;
	for (uint32_t at = 0;; at += s->bytes & ~USED) {
		if (at == hand)
			at = older;
		if (at >= end)
			break;
		s = (struct shape *)&have[at];
		if (s->c == key) {
			s->bytes |= USED;
			return s;
		}
	}
	new.s.bytes = 0;
	if (n < BAD && art && !image_read(art + n * LETTER, new.b + 2, LETTER))
		new.s.bytes = 0;
	if (!new.s.bytes) {
		uint8_t r[RECORD];
		if (!unicode || c == BAD || !image_read(unicode + c * RECORD, r, RECORD)) {
			memcpy(r, box, RECORD);
#ifdef SIM
			void sim_box(uint32_t c);
			sim_box(c);
#endif
		}
		int w = r[32] & 31, first = w <= 8 ? 0 : r[30] | r[31] ? 2 : 1; /* no letter has more than 14 rows */
		new.s.bytes = w <= 8 ? 22 : 34;
		new.s.w = (uint8_t)w;
		new.s.place = (uint8_t)first;
		new.s.box = 0;
		memcpy(new.s.row, r + 2 * first, w <= 8 ? 16 : 28);
	}
	/* one that cannot be read keeps its box until it goes: so a storage that fails is not asked again and again */
	new.s.c = (uint16_t)key;
	while (hand + new.s.bytes > (older < end ? older : (int)sizeof(have) - 8)) {
		if (older == end) { /* the next round */
			end = hand;
			older = hand = 0;
		}
		s = (struct shape *)&have[older];
		int bytes = s->bytes & ~USED;
		older += bytes;
		if (s->bytes & USED) { /* it stays, and moves up to the others */
			s->bytes ^= USED;
			memmove(&have[hand], s, (size_t)bytes);
			hand += bytes;
		}
	}
	s = memcpy(&have[hand], &new, new.s.bytes);
	hand += new.s.bytes;
	if (older < hand)
		older = end = hand;
	return s;
}

/* ---------- characters ---------- */

/* What is no character gives one BAD, however long it is; what the end of the text cuts off is left out. */
uint32_t g_next(const char **s)
{
	const uint8_t *p = (const uint8_t *)*s;
	uint32_t c = *p, more = 0x40; /* the bit that tells of another byte */
	p += c != 0;
	if (c >= 0x80) {
		for (; c & more; more <<= 5) {
			if ((*p & 0xc0) != 0x80 || more > 0x10000) {
				*s = (const char *)p;
				return *p ? BAD : 0;
			}
			c = c << 6 | (*p++ & 0x3f);
		}
		c &= more - 1;
		if (c < 0x80 || c < more >> 5 || c - 0xd800 < 0x800 || c > 0x10ffff) /* longer than need be, or half a pair */
			c = BAD;
	}
	*s = (const char *)p;
	return c;
}

#define MARK 0x90  /* our marks: up to.. */
#define CARON 0x9b
#define HORN 0x9c  /* ..this one they stand above the letter, this one after it, and the others below */
#define MARKS 17
#define DOTLESS 0x8e

/* The picture for a character: another one that looks the same, one of our marks, or 0 for what is not to be seen: marks we do not
 * have, the points of Hebrew and Arabic, and all that only controls the way of the text. */
static uint32_t simple(uint32_t c)
{
	static const struct { uint16_t from; uint8_t n, as; } same[] = { /* above 0x80 it is the first of n pictures */
		{ 0xfeff, 1, 0 }, { 0xfe00, 48, 0 }, { 0x20d0, 33, 0 }, { 0x2060, 16, 0 }, { 0x202f, 1, ' ' },
		{ 0x2028, 7, 0 }, { 0x2026, 1, 0x8f }, { 0x201c, 4, '"' }, { 0x2018, 4, '\'' }, { 0x2010, 6, '-' }, { 0x200b, 5, 0 }, { 0x2000, 11, ' ' },
		{ 0x6d6, 24, 0 }, { 0x670, 1, 0 }, { 0x64b, 21, 0 }, { 0x5bf, 9, 0 }, { 0x5be, 1, '-' }, { 0x591, 45, 0 },
		{ 0x326, 3, HORN + 2 }, { 0x323, 1, HORN + 1 }, { 0x31b, 1, HORN }, { 0x306, 7, MARK + 5 }, { 0x300, 5, MARK }, { 0x131, 1, DOTLESS },
		{ 0xdf, 1, DOTLESS - 1 }, { 0xad, 1, 0 }, { 0x7f, 34, ' ' }, { 0, 32, ' ' },
	};
	int i = 0;
	if (c - ' ' < 95 || !c)
		return c;
	for (; i < f->extra; i++)
		if (c == f->more[i])
			return MORE + (uint32_t)i;
	for (i = 0; c < same[i].from; )
		i++;
	uint32_t d = c - same[i].from;
	if (d < same[i].n)
		return same[i].as + (same[i].as > 0x80 ? d : 0);
	if (c - 0x300 < 112 || c >= 0xe0000)
		return 0;
	return c - 0xff01 < 94 ? c - 0xfee0 : c >= EMOJI ? 0x2605 : c > 0xffff || (c - 0xe000 < 0x1900 && c - A_BUTTON >= BUTTONS) ? BAD : c; /* a star */
}

/* An Arabic letter looks different at the end, the beginning and in the middle of a word. Returns the first of its looks * 8 + how
 * many it has (1: it is never joined, 2: only to the one before it, 4), or 0 if it is none. */
static uint32_t looks(uint32_t c)
{
	static const uint8_t from621[] = { /* +0xfe00; where the next one's begin tells how many there are */
		0x80, 0x81, 0x83, 0x85, 0x87, 0x89, 0x8d, 0x8f, 0x93, 0x95, 0x99, 0x9d, 0xa1, 0xa5, 0xa9, 0xab, 0xad, 0xaf, 0xb1, 0xb5, 0xb9, 0xbd,
		0xc1, 0xc5, 0xc9, 0xcd, 0xd1, 0xd1, 0xd1, 0xd1, 0xd1, 0xd1, 0xd1, 0xd5, 0xd9, 0xdd, 0xe1, 0xe5, 0xe9, 0xed, 0xef, 0xf1, 0xf5 };
	static const uint8_t others[][2] = { /* 0x600 and 0xfb00: of Persian and Urdu; an odd number: only two */
		{ 0x7e, 0x56 }, { 0x86, 0x7a }, { 0x98, 0x8b }, { 0xa9, 0x8e }, { 0xaf, 0x92 }, { 0xcc, 0xfc }, { 0x79, 0x66 }, { 0x88, 0x89 },
		{ 0x91, 0x8d }, { 0xba, 0x9f }, { 0xc1, 0xa6 }, { 0xbe, 0xaa }, { 0xd2, 0xaf } };
	uint32_t i = c - 0x621;
	if (i < sizeof(from621) - 1 && from621[i] != from621[i + 1])
		return (0xfe00u + from621[i]) * 8 + from621[i + 1] - from621[i];
	for (i = 0; c - 0x600 < 256 && i < sizeof(others) / 2; i++)
		if (c == 0x600u + others[i][0])
			return (0xfb00u + (others[i][1] & 0xfe)) * 8 + (others[i][1] & 1 ? 2 : 4);
	return 0;
}

/* A letter with all that belongs to it. */
struct letter {
	const char *s;    /* what follows it */
	uint32_t c;       /* its picture, 0 = none */
	uint16_t mark[3]; /* drawn over it */
	uint8_t marks;
	uint8_t tied;     /* Arabic: joined to the next one */
};

static void add(struct letter *l, uint32_t m)
{
	if (m <= CARON && l->c == 'i') /* without its dot */
		l->c = DOTLESS;
	if (m <= CARON && l->c == 0x456)
		l->c = 0x3b9;
	if (m == CARON && ((l->c | 8) == 'l' || l->c == 't' || l->c == 'L'))
		m = '\'';
	if (l->marks < 3)
		l->mark[l->marks++] = (uint16_t)m;
}

/* for a capital letter with accents: which letter it is, and its marks (tools/mkassets.py); else 0 */
static uint32_t accents(uint32_t big)
{
	const uint16_t *list = accented;
	for (int i = 0; i < RANGES; list += capitals[i++][1]) {
		uint32_t n = (big - capitals[i][0]) >> (i >= CLOSE);
		if (n < capitals[i][1])
			return list[n];
	}
	return 0;
}

/* The letter itself. The small ones follow at a distance of 32, or 1 for our own pairs. */
#define PAIRS 27
#define OTHERS 34
static uint32_t bare(uint32_t big, uint32_t e)
{
	e &= 63;
	return e < PAIRS ? 64 + e : e < OTHERS ? 0x7f + (e - PAIRS) * 2 : e - OTHERS + (big < 0x400 ? 0x391 : 0x413);
}

uint32_t g_plain(uint32_t c)
{
	uint32_t big = c < 0x80 ? c - ((c - 'a' < 26) << 5) : ff_wtoupper(c), e = accents(big);
	return e ? bare(big, e) : big;
}

uint32_t g_letter(const char **s)
{
	uint32_t c = (uint8_t)**s;
	if (c - 1 >= 0x7f)
		return g_plain(g_next(s));
	++*s; /* most letters by far, and names are compared by the thousand */
	return c - ((c - 'a' < 26) << 5);
}

static void letter(struct letter *l)
{
	const char *t;
	uint32_t c = simple(g_next(&l->s)), n, m, e, tied = l->tied, apart = 0;
	l->c = c;
	l->marks = l->tied = 0;
	if (c - 0xc0 < 0x3a0 || c >> 8 == 0x1e) { /* one with accents? */
		uint32_t big = ff_wtoupper(c);
		if ((e = accents(big))) {
			l->c = bare(big, e) + (big == c ? 0 : (e & 63) - PAIRS < OTHERS - PAIRS ? 1 : 32);
			for (e >>= 6; e; e >>= 5)
				add(l, MARK - 1 + (e & 31));
		} else if (big == 0x407) { /* the small one of this is elsewhere */
			l->c--;
			add(l, MARK + 7);
		}
	}
	for (;; l->s = t) {
		t = l->s;
		n = g_next(&t);
		m = simple(n);
		c = l->c;
		if (m - MARK < MARKS)
			add(l, m);
		else if (n - 0xe31 < 30 && 0x3fc003f9 >> (n - 0xe31) & 1) /* Thai */
			add(l, n);
		else if (c - 0x1100 < 19 && n - 0x1161 < 21) /* Korean in pieces */
			l->c = 0xac00 + ((c - 0x1100) * 21 + n - 0x1161) * 28;
		else if (c - 0xac00 < 0x2ba4 && n - 0x11a8 < 27)
			l->c += n - 0x11a7;
		else if (c - 0x3040 < 0xc0 && n - 0x3099 < 2) /* Japanese: voiced */
			l->c += c == 0x3046 || c == 0x30a6 ? 0x4e : n - 0x3098;
		else if (m || !n)
			break;
		apart |= n == 0x200c;
	}
	if (n == 0xe33) /* Thai: the first half of it stands over the letter before */
		add(l, 0xe4d);
	if (c == 0xe33)
		l->c = 0xe32;
	l->tied = (c == 0x640) > apart;
	e = looks(c);
	if (c == 0x644 && !apart && n - 0x622 < 6 && 0x2b >> (n - 0x622) & 1) { /* lam and alef are one */
		l->s = t;
		e = (0xfef5 + ((n - 0x621) & 6)) * 8 + 2;
	}
	if (e) {
		l->tied = e & 4 && !apart && (n == 0x640 || looks(n) & 6);
		l->c = (e >> 3) + (e & 1 ? 0 : tied) + 2 * l->tied;
	}
}

/* ---------- drawing ---------- */

#define BASE 12 /* rows of a line above the one that the letters stand on, in the body font; in the bold one it is one more */

/* Chinese and Korean letters are all 14 wide, Japanese ones 12: that is known without reading them. */
static int square(uint32_t c) { return c - 0x3041 >= 0xd7a4 - 0x3041 ? 0 : c < 0x3100 ? 12 : 14; }

static int wide(uint32_t c)
{
	const struct glyph *g = kept(c);
	int w = square(c);
	if (!c || g)
		return c ? g->adv + f->plus : 0;
	if (c - A_BUTTON < BUTTONS)
		return 17;
	if (!w) {
		const struct shape *s = shape(c);
		w = s->w;
		if (s->box)
			return w;
	}
	return w + f->bold;
}

/* one of a letter's pictures, `up` rows higher; returns the first row of it */
static int picture(uint32_t c, int x, int up)
{
	const struct glyph *g = kept(c);
	int y = top - up;
	if (g) {
		g_glyph(f, g, x, y, color);
		return g->yo;
	}
	if (c - A_BUTTON < BUTTONS) {
		static const struct icon *const sign[BUTTONS] = { &k_back, &k_play, &k_next, &k_menu, &k_vol };
		return ui_button(x, y - 1, sign[c - A_BUTTON], 0);
	}
	const struct shape *s = shape(c);
	int first = s->place, plus = 0;
	if (s->c - (0xe000u + ART_SETS) < ART_READING) /* of this typeface */
		plus = f->plus;
	else
		y += f->base - BASE - f->bold; /* on the same base line */
	if (s->box) {
		first = (first >> 4) - 1;
		g_packed(s->row, x + (s->place & 15) - 10, y + first, (s->box & 15) + plus, (s->box >> 4) + plus, color);
		return first;
	}
	if (square(c))
		x += (square(c) - s->w) / 2;
	return first + g_shape(s->row, s->w > 8, x, y + first + f->bold - 1, f->bold, color);
}

/* Draws the letters from s to end, to the right from x on or (go < 0) to the left; or (0) only measures them. Returns their width. */
static int letters(const char *s, const char *end, int x, int go)
{
	struct letter l = { .s = s };
	int all = 0;
	while (l.s < end) {
		letter(&l);
		int w = wide(l.c), at = go < 0 ? x - all - w : x + all, high = f->height - 14, above = 0, r;
		int over = l.marks ? 8 : 2; /* so far it may reach over the letters beside it */
		all += w;
		if (!go || !w || at - over >= g_right || at + w + over <= g_left)
			continue;
		if (go < 0 && (l.c == '(' || l.c == ')'))
			l.c ^= '(' ^ ')';
		if (go < 0 && (l.c == '[' || l.c == ']'))
			l.c ^= '[' ^ ']';
		r = picture(l.c, at, 0);
		for (int i = 0; i < l.marks; i++) {
			uint32_t m = l.mark[i];
			int mx = at + (w - 1) / 2, up = r < 5 && m <= HORN ? high : 0;
			if (m >= 0xe00) {
				mx = at + w - wide(m);
				up = 0;
			} else if (m == '\'') {
				mx = at + w - (l.c == 'L' ? 3 : 1);
				up = 0;
			} else if (m == HORN) {
				mx = at + w;
			} else if (m < HORN && above++) { /* the second one: over the first, or beside it */
				mx += up ? 4 : 0;
				up = high;
			}
			picture(m, mx, up);
		}
	}
	after = l.s;
	return all;
}

/* ---------- the way of a text ---------- */

#define NUMBER 2 /* goes to the right in every script */

/* 1 and -1: a letter that goes this way; 0: it goes as those around it */
__attribute__((noinline)) static int way_of(uint32_t c)
{
	static const uint16_t to[] = { '0', '9' + 1, 'A', 'Z' + 1, 'a', 'z' + 1, 0xc0, 0x590, 0x660, 0x66a, 0x6f0, 0x6fa, 0x900, 0x2000, 0x2c00,
		A_BUTTON, A_BUTTON + BUTTONS, 0xfb1d, 0xfe00, 0xfe70, 0xfefd };
	static const int8_t way[] = { 0, NUMBER, 0, 1, 0, 1, 0, 1, -1, NUMBER, -1, NUMBER, -1, 1, 0, 1, 0, 1, -1, 0, -1, 0 };
	unsigned i = 0;
	while (i < sizeof(way) - 1 && c >= to[i])
		i++;
	return way[i];
}

int g_leftward(const char *s)
{
	int w = 0;
	while (*s && !(w & 1)) /* the first letter decides */
		w = way_of(g_next(&s));
	return w < 0;
}

/* Draws the text from s to end, which begins at x: that is its right end if it is written to the left as a whole (-1). A part that
 * goes the other way is a text of its own in it, and may hold a number that goes the other way again. */
static int parts(const char *s, const char *end, int x, int whole)
{
	while (s < end) {
		const char *t = s, *to = s, *before = s;
		int go = 0, open = 0;
		while (t < end) {
			uint32_t c = g_next(&t);
			int w = way_of(c), closes = c == ')' || c == ']';
			if (!go)
				go = !w ? whole : w == NUMBER && whole > 0 ? 1 : w;
			if ((c == '(' || c == '[') && !open++)
				before = to;
			open -= closes;
			if (w && w != go && !(w == NUMBER && (go == 1 || whole > 0))) {
				if (go != whole && open > 0) /* brackets around letters of both ways belong to the whole */
					to = before;
				break;
			}
			if (go != whole && (open < 0 || (go == NUMBER && (open || c == ' '))))
				break;
			if (w || closes || go == whole) /* other signs at the end of a part belong to the whole */
				to = t;
		}
		x += whole * letters(s, to, x, go == whole ? go : 0);
		if (go != whole)
			parts(s, to, x, go < 0 ? -1 : 1);
		s = after;
	}
	return x;
}

int g_part(const struct font *font, const char *s, const char *end)
{
	f = font;
	return letters(s, end, 0, 0);
}

/* The same few texts are measured for each piece of each picture: the last ones are remembered, by a number made of the text. */
int g_width(const struct font *font, const char *s)
{
	static EXTRA struct { uint32_t text[16]; uint16_t width[16], next; } known;
	const char *end = s = tr(s);
	uint32_t h = (uint32_t)(font->set + font->height) << 8; /* where no letter can make up for it */
	while (*end)
		h = (h ^ (uint8_t)*end++) * 0x01000193;
	for (int i = 0; i < 16; i++)
		if (known.text[i] == h)
			return known.width[i];
	int i = known.next++ & 15;
	known.text[i] = h;
	return known.width[i] = (uint16_t)g_part(font, s, end);
}

int g_text(const struct font *font, int x, int y, const char *s, uint16_t c)
{
	int way = 1, end = x;
	if (!g_hit(y - 3, font->height + 6))
		return x;
	s = tr(s);
	if (g_leftward(s)) {
		way = -1;
		x = end += g_width(font, s);
	}
	f = font;
	top = y;
	color = c;
	x = parts(s, s + strlen(s), x, way);
	return way < 0 ? end : x;
}
