/* Books: text files of any size, a page at a time. See app.h; docs/dev/books.md tells more.
 *
 * A place in a book is an offset in its file. In every SEG bytes there is one place, a paragraph, where a page begins in any
 * case; from there one page follows the other. So a page is the same from wherever one comes to it, and only the text around it
 * has to be looked at. */
#include <stddef.h>
#include <string.h>
#include "app.h"
#include "books.h"
#include "ui.h"
#include "keys.h"
#include "library.h"
#include "settings.h"
#include "player.h"
#include "codec.h"
#include "fed.h"
#include "nand.h"
#include "load.h"
#include "hw.h"
#include "ff.h"
#include "fs.h"

enum { MEDIUM, LARGE, SMALL };
_Static_assert(SMALL == TYPES - 1, "books.h");
enum { READ, GOTO, MENU, CHAPS, SAVED };
enum { OPENED = 1, FLYING, NOWHERE }; /* the panel over the page: which button leads to the menu; how far one is; that nothing can be kept */
#define APART __attribute__((noinline)) /* the whole is smaller than with this in the functions that call it */
#define WITHIN inline __attribute__((always_inline)) /* the other way round */
#ifdef SIM
#define LOADED APART
#define LOADED_CONST
#else
#define LOADED __attribute__((noinline, section(".books_open"))) /* only there when it is needed: apart() */
#define LOADED_CONST __attribute__((section(".books_open_const")))
#endif

/* What is known of the book, and what is on show. In one piece, and the small things first: so the code to reach them is
 * shorter by a twentieth, and there is little room. */
static struct {
	uint8_t code, unit;      /* unit: bytes of the smallest piece */
	uint8_t failed;          /* something could not be read: what was made of the text since is worth nothing */
	uint8_t wrap;            /* its lines were broken by hand, at this length. 0 = only paragraphs end */
	uint8_t spaced;          /* an empty line stands between all paragraphs, and means nothing more */
	uint8_t marks;           /* its headings are marked with # */
	uint8_t over;            /* set_line(): this was the end of the paragraph */
	uint8_t gather, coarse;  /* chapter() */
	uint8_t less;            /* set_page(): so many lines that would have room are left to the next page; */
	uint8_t room;            /* for so many more there was room when the text ended */
	uint8_t begins;          /* a chapter does, at the top of the page */
	uint8_t all;             /* the whole book has been looked through */
	uint8_t mode;
	uint8_t items;           /* of the menu, for as long as it is open: the last one is Delete */
	uint8_t broken;          /* there is no page to show: it could not be read */
	uint8_t unsaved, homeless; /* homeless: what is remembered is in no file */
	uint8_t filed;           /* there is a file for it */
	uint8_t light;           /* the brightness has been changed */
	uint8_t panel;           /* what is shown over the page for a while */
	uint8_t gone;            /* how much of the page's time, in pixels */
	uint32_t size;           /* of the file */
	uint32_t t0, t1;         /* the text in it */
	uint32_t got_at, got;    /* what of it is in buf */
	uint32_t lim;            /* what is being set ends here in any case */
	uint32_t from, to;       /* the page on show */
	uint32_t in_segment, in_page;
	uint32_t origin;         /* where Go to began */
	uint32_t awake;          /* the page on which a key was last pressed */
	uint32_t counted;        /* so many segments have been looked through */
	uint32_t next, next_kept; /* the records to be written next */
	uint32_t rev;            /* of the storages, when these were looked for */
	uint32_t hand_t, hold_t, page_t, glide_t, tick_t, save_t;
	int chaps, percent, sel, top, menu_sel, glide, scrolled, run, last_k, seen;
} b;

/* ---------- the file ---------- */

static FIL file;
static uint8_t buf[4096] __attribute__((aligned(4)));

/* opens the file, or deletes it */
static int file_do(int away)
{
	char path[sizeof(file_dir) + sizeof(file_name)];
	path_join(path, file_dir, file_name);
	return (away ? f_unlink(path) : f_open(&file, path, FA_READ)) == FR_OK;
}

/* Brings what is around o to memory, also some of what comes before: lines are looked at from their end, too. */
static int fetch(uint32_t o)
{
	UINT n;
	b.got = 0;
	b.got_at = o < 1024 ? 0 : (o - 512) & ~511u;
	uint32_t want = b.size - b.got_at < sizeof(buf) ? b.size - b.got_at : sizeof(buf);
	for (int tries = 4; !b.failed; tries--) {
		/* far into a file is a long way on a card with small clusters: the music gets its turn in between */
		uint32_t to = f_tell(&file) < b.got_at ? (uint32_t)f_tell(&file) : 0;
		do {
			player_fill();
			to = b.got_at - to > 1u << 21 ? to + (1u << 21) : b.got_at;
		} while (f_lseek(&file, to) == FR_OK && to < b.got_at);
		if (f_read(&file, buf, sizeof(buf), &n) == FR_OK && n == want) {
			player_fill();
			b.got = want;
			return 1;
		}
		if (!tries || (file_do(0) && f_size(&file) != b.size)) /* after any failure files have to be opened again */
			b.failed = 1;
	}
	return 0;
}

static int at(uint32_t o) { return o < b.t1 && (o - b.got_at < b.got || fetch(o)) ? buf[o - b.got_at] : -1; }

#include "booktext.h"

static APART uint32_t peek(uint32_t o) { return next(&o); }

/* ---------- what kind of text it is ---------- */

#define COUNTED 768 /* segments: 12 MB. In longer books pages have no numbers */
static uint16_t pages[COUNTED]; /* how many pages each has. Before that: study() */
#define SAMPLES 8

static WITHIN int wide(uint32_t c) { return (c >= 0x2e80 && (c < 0xfb00 || c > 0xff00)) || c - 0xe01 < 90; }
static int dense(uint32_t c) { return wide(c) && c - 0xac00 >= 0x2c00; } /* its script has no spaces between words. That of Korea has */

/* The line at *o, which moves on to the next one: how many letters it has after *in spaces, *word of them in its first word */
static int line(uint32_t *o, int *in, int *word)
{
	uint32_t c;
	int n = 0;
	*in = *word = 0;
	for (; n < SAMPLE && (c = next(o)) && c != '\n'; n++)
		if (c == ' ')
			*in += *in == n;
		else
			*word += *in + *word == n && (n == *in || !dense(c));
	return n - *in;
}

/* Looks at a few places. known: the text says itself how its letters are written. 0 = it is no text. */
static LOADED int study(int known)
{
	int16_t *full = (int16_t *)pages; /* how many lines more, or less, may have been broken at this length */
	uint32_t apart = (b.t1 - b.t0) / SAMPLES & ~1u, from, o;
	int n, gaps = 0, lines = 0, sum = 0, best = 0;
	if (apart < 4096)
		apart = 4096;
	if (!text_code(known, apart, SAMPLES))
		return 0;
	from = b.t0;
	for (int i = 0; i < SAMPLES; i++, from += apart) {
		int was = i ? -1 : 0, was_in = 0, empty = 0, in, word;
		for (o = from; o < from + SAMPLE && o < b.t1 && !b.failed; ) {
			n = line(&o, &in, &word);
			if (was < 0) { /* the first one began before */
				was = 0;
			} else if (!n) {
				empty = 1;
			} else {
				gaps += empty;
				if (was && !empty) {
					lines++;
					if (was < 160 && in <= was_in) { /* the next word had no room any more */
						full[was]++;
						full[was + word < 160 ? was + word + 1 : 160]--;
					}
				}
				was = n + in;
				was_in = in;
				empty = 0;
			}
		}
	}
	for (int i = 0; i < 160; i++)
		if ((sum += full[i]) > best) {
			best = sum;
			b.wrap = (uint8_t)i;
		}
	if (lines < 3 || b.wrap < 30 || best * 5 < lines * 3)
		b.wrap = 0;
	b.spaced = b.wrap || gaps > lines;
	return 1;
}

/* Was the line that ends at o only full, so that its paragraph goes on in the next? One that is much longer was not broken by hand. */
static int joins(uint32_t o)
{
	int n = 0, in, next_in, word, u;
	uint32_t p = o;
	while (p > b.t0 && ++n < 400 && ((u = raw(p - b.unit)) > '\r' || u == '\t'))
		p -= b.unit;
	n = line(&p, &in, &word) + in;
	o = p;
	int more = line(&p, &next_in, &word);
	u = raw(o + (uint32_t)next_in * b.unit);
	return more && next_in <= in && n + 1 + word > b.wrap - b.wrap / 6 && n < b.wrap + b.wrap / 4 && !(word == 1 && (u == '*' || u == '-'));
}

/* ---------- a line ---------- */

#define LINE 120 /* bytes, with its end */
#define LEFT 5
#define WIDE (LCD_W - 2 * LEFT)
#define DASH '\x1f' /* in a line: a piece of a dash, as wide as a space. The fonts have no beautiful one, so scene() draws it */

struct cut { uint32_t o; uint16_t w; uint8_t n, dash; }; /* a line may end here: in the file; its width and length; with a "-"? */

static int letter(uint32_t c)
{
	return (c | 32) - 'a' < 26 || (c >= 0xc0 && c < 0x590 && c != 0xd7 && c != 0xf7) || c - 0x1e00 < 512;
}

static int vowel(uint32_t c)
{
	c |= 32;
	return c < 0x80 ? strchr("aeiouy", (int)c) != 0 : c - 0xe0 < 32 && c != 0xe7 && c != 0xf0 && c != 0xf1 && c != 0xfe;
}

/* Scripts that put no space between words: a line may end after any sign, but for these. 1 = never begins a line, -1 = never ends one. */
static int holds(uint32_t c)
{
	if (c - 0x3008 < 14)
		return c & 1 ? 1 : -1;
	if (c - 0xe2f < 32) /* Thai: vowels are written after or before the letter that they follow */
		return c - 0xe40 < 5 ? -1 : 1;
	return c == 0xff08 ? -1 : c - 0x3001 < 5 || c == 0x30fc || c - 0xff01 < 15 || c - 0xff1a < 6;
}

/* Adds a character to a line and returns its new end. */
static APART char *put(char *s, uint32_t c, int lines)
{
	/* in these letters of ours they are more beautiful; the end is as long as the longest */
	static const char signs[] = "ĲIJĳij′'″\"ﬀffﬁfiﬂflﬃffiﬄfflﬅstﬆst\0\0";
	char *e = s;
	if (lines && c - 0x2012 < 4) {
		e = memset(s, DASH, 3);
		e += 2 + (c > 0x2013);
	} else if (c < 0x80) {
		*e++ = (char)c;
	} else {
		int more = c >= 0x10000 ? 3 : c >= 0x800 ? 2 : 1;
		*e++ = (char)(0x7f80 >> more | c >> 6 * more);
		while (more--)
			*e++ = (char)(0x80 | (c >> 6 * more & 63));
	}
	for (const char *p = signs; *p && (c - 0x132 < 2 || c - 0x2032 < 2 || c - 0xfb00 < 7); p++)
		if (!memcmp(p, s, (size_t)(e - s))) {
			for (p += e - s, e = s; *p > 0 && *p < 0x7f; )
				*e++ = *p++;
			break;
		}
	*e = 0;
	return e;
}

/* Does what follows a space belong to the word before it: a dash, or a sign as the French set it? */
static int clings(uint32_t o)
{
	uint32_t c;
	while ((c = next(&o)) == ' ' && o < b.lim)
		;
	return peek(o) < '0' && (c == 0xbb || c - 0x2013 < 2 || (c && c < 0x80 && strchr("!?:;-", (int)c)));
}

/* Sets one line of the text from *o, at most `room` wide; *o moves to where the next one begins. A heading is one line of the
 * file. Nothing but the text from *o on plays a part. Two bytes that nobody sees stand before the line: they tell g_text() to
 * write it in the direction of most of its letters. */
static void set_line(char *s, uint32_t *o, int room, const struct font *f, int heading)
{
	/* here: before the character that is being looked at; now: after it. good: after a word. part: a syllable. any: a letter.
	 * sound: before the last one */
	struct cut now = { *o, 0, 0, 0 }, good = { 0 }, part = good, any = good, sound = good, here;
	uint32_t c, last = ' ';
	int word = 0, left = 0, dash = f->gl['-' - 32].adv;
	s += 2;
	for (;;) {
		here = now;
		c = next(&now.o);
		if (c == '\n' && b.wrap && !heading && joins(here.o))
			c = last == '-' || dense(last) ? 0x200b : ' ';
		b.over = !c || c == '\n' || here.o >= b.lim;
		if (b.over || (c == 0x2028 && here.n)) { /* the second: a new line, but no paragraph */
			if (last != ' ' || good.n != here.n - 1) /* a space at the end does not count */
				good = here;
			good.o = b.over ? here.o : now.o;
			break;
		}
		if (c == NOTHING || c == 0x2028)
			continue;
		if (c == 0xad || c == 0x200b) { /* here a word may be broken, says the text */
			if (last != ' ' && (c != 0xad || now.w + dash <= room)) {
				good = now;
				good.dash = c == 0xad;
			}
			continue;
		}
		uint32_t then = peek(now.o);
		if (c == '_' && last != '_' && then != '_' && (!letter(last) || !letter(then))) /* _so_ was meant to be emphasized */
			continue;
		int n = (int)(put(s + here.n, c, room <= WIDE) - s), w = f->gl['a' - 32].adv;
		if (c < 0x80) {
			w = f->gl[c - 32].adv;
		} else { /* an accent takes no room over a letter, but it does alone */
			char *a = s + here.n - 1, was = *a;
			*a = 'a';
			w = g_width(f, a) - w;
			*a = was;
		}
		int within = (c == 'h' && strchr("cstp", (int)last)) || (c == 'c' && last == 's'); /* "sch" is one sound */
		if (c == ' ') {
			if (last != ' ' && last != 0xab && !clings(now.o))
				good = here;
			if (good.n == here.n - (last == ' ')) /* the next line begins after all of them */
				good.o = now.o;
			if (last == ' ')
				continue;
		} else if (last != ' ' && w && !within) {
			int both = letter(c) && letter(last);
			if ((wide(c) || wide(last)) && holds(c) < 1 && holds(last) >= 0)
				good = here;
			if (!both || now.w + dash <= room) {
				any = here;
				any.dash = (uint8_t)both;
			}
			if (both && word > 3 && vowel(c) && !vowel(last) && sound.w + dash <= room) {
				part = sound;
				part.dash = 1;
			}
		}
		now.n = (uint8_t)n;
		now.w += (uint16_t)w;
		if (c != ' ' && (now.w > room || n > LINE - 8)) {
			if (good.n ? !heading && good.w * 5 < room * 2 && part.n > good.n : part.w * 2 > room)
				good = part;
			else if (!good.n)
				good = any.n ? any : here;
			break;
		}
		if (!w)
			continue;
		left += c - 0x590 < 0x370 || c - 0xfb1d < 0x3e0 ? 1 : -letter(c);
		if ((c - 0x2013 < 2 || c == 0x2026 ? last != ' ' : (c == '-' || c == '/') && (last >= '0' || last == '-')) && then != c)
			good = now;
		word = letter(c) ? word + 1 : 0;
		if (!within)
			sound = here;
		last = c;
	}
	*o = good.o;
	s[good.n] = '-';
	s[good.n + good.dash] = 0;
	memcpy(s - 2, left > 0 ? "\u0591" : "\u034f", 2);
}

/* ---------- a page ---------- */

/* Kinds of paragraphs: 1 to 6 are headings, up to 2 those of chapters. QUIET: all but the first on a title page. PART, RULE and
 * QUIET (k & 3 is 3) need no text below them. */
enum { TEXT, CHAPTER, SECTION, PART, AUTHOR, RULE = 7, QUIET = 11 };

#define TOP 1
#define BOTTOM 157 /* below is the line that shows how far one has read */
#define SHORT 60 /* a page that ends above this, after three lines, looks empty */
#define MOST 13 /* lines, and one that says that there are no more: its y is 0 */
#define CHAPTERS 512
#define FINER 0x80000000u

struct row { char s[LINE]; uint8_t in, y, kind; }; /* in: indented so far */
static struct row page[MOST], draft[MOST]; /* what is on show; what is set only to know where it ends */
static uint32_t chap[CHAPTERS]; /* where chapters begin. FINER: a section */

enum { TYPE, LOOK, SPEED }; /* like[] */
_Static_assert(SPEED == TASTES - 1, "books.h");
static struct book_record book;

static const uint8_t pitch[TYPES] = { 15, 19, 14 };

/* From the end of a line, or the beginning of the text, to the first letter of the next paragraph. *lines: how many lines end
 * in between; *in: how far it is indented. */
static uint32_t skip(uint32_t o, int *lines, int *in)
{
	uint32_t p = o, c;
	*lines = *in = 0;
	while (o < b.lim && ((c = next(&p)) == '\n' || c == ' ' || c == NOTHING)) {
		*in += c == ' ';
		if (c == '\n') {
			++*lines;
			*in = 0;
		}
		o = p;
	}
	return o;
}

/* What kind of paragraph begins at *o. A heading has # before it (tools/book.py writes them so), and *o moves on to its first
 * letter. In a text without those it is a short line, or two, with nothing beside it: capitals or a number after some empty
 * lines, or it begins with a word like "Chapter"; and what comes right after it (after), for often that is the name. Chinese
 * and Japanese ones need nothing beside them: "\u7b2c" and a number and "\u7ae0" are enough. */
static APART int kind(uint32_t *o, int lines, int after)
{
	uint32_t p = *o, c, last = 0, end, first = peek(p);
	int n = 0, level = 0, big = 0, low = 0, sign = 1, sentence = 0, numbered = 0, in, word;
	char head[4] = "";
	while ((c = next(&p)) == '#' && level < 7)
		level++;
	if (c == ' ' && level && level < 7) {
		end = p;
		n = line(&p, &in, &word);
		if (!n || n > 99)
			return TEXT;
		*o = end;
		return level;
	}
	for (p = end = *o; (c = next(&p)) && c != '\n'; n++) {
		int capital = letter(c) && ff_wtoupper(c) == c;
		sign &= c == 0xb7 || c == 0x2022 || (c < 0x80 && strchr(" *-_=~#.", (int)c));
		if (n > (sign ? 999 : 63) || (!sign && (b.marks || (lines < 2 && !after && first != 0x7b2c))))
			return TEXT;
		numbered |= n < 9 && (c == 0x7ae0 || c == 0x56de || c == 0x5377 || c == 0x8282);
		big |= capital || c - '0' < 10;
		low |= letter(c) && !capital;
		if (last == ' ' && !sentence)
			sentence = c - 'a' < 26 ? 1 : -1; /* "Part of it" is no heading */
		if (n < 4)
			head[n] = (char)g_plain(c);
		last = c;
		end = p;
	}
	if (sign) {
		*o = end;
		return RULE;
	}
	if (first == 0x7b2c && numbered && holds(last) < 1)
		return CHAPTER;
	int more = line(&p, &in, &word);
	if (lines > 1 && (!more || (more < 64 && !line(&p, &in, &word)))) {
		for (int i = 0; words[i]; i += 4)
			if (!memcmp(words + i, head, 4) && (i < CHAPTER_WORDS || sentence < 1))
				return CHAPTER;
		if (big && !low && lines > 2)
			return n < 9 ? CHAPTER : SECTION;
	}
	return after && !more && (lines < 2 || !(last < 0x80 && strchr(".,;:!?", (int)last))) ? PART : TEXT;
}

static void chapter(uint32_t o, int level)
{
	if (b.chaps && o <= (chap[b.chaps - 1] & ~FINER)) /* known from the last time, when the letters had another size */
		return;
	if (b.chaps == CHAPTERS) { /* too many: only the greater ones, and then every second */
		b.chaps = 0;
		for (int i = 0; i < CHAPTERS; i++)
			if (b.coarse ? i & 1 : !(chap[i] & FINER))
				chap[b.chaps++] = chap[i];
		b.coarse = 1;
	}
	if (b.chaps < CHAPTERS && (level == 1 || !b.coarse))
		chap[b.chaps++] = o | (level > 1 ? FINER : 0);
}

/* Sets the page that begins at o, and returns where the next one does. What comes before it plays no part, or a page would not
 * be the same each time. */
static uint32_t set_page(uint32_t o, struct row *r)
{
	struct row *first = r;
	int type = book.h.like[TYPE], y = type == MEDIUM ? TOP + 2 : TOP, after = 0;
	int text = 0; /* lines of it since the last heading, and one more if there are some before that */
	int title = o == b.t0, down = 0; /* 2: what is on the title page is set again, this far down */
	uint32_t end = 0; /* of the title page */
	b.room = b.begins = 0;
again:
	while (o < b.lim) {
		const struct font *f = type == LARGE ? &f_bold : &f_body;
		uint32_t p = o;
		int k = TEXT, step = pitch[type], gap = 0, indent = 0, below = 0, lines, in;
		if (o == b.t0 || next(&p) == '\n') {
			p = skip(o, &lines, &in);
			if (p >= b.lim)
				break;
			k = kind(&p, o == b.t0 ? 9 : lines, (after + 1) & 2); /* the last: right after a chapter */
			int empty = lines > 1 + b.spaced, last = b.t1 - p < 40; /* "The End" */
			/* A few lines before the first chapter are a page of their own; and so are title and author if what follows has no
			 * room below them. */
			if (title > 1) {
				if (o == end)
					goto full;
				if (k != RULE)
					k = o == b.t0 ? CHAPTER : QUIET;
			} else if (title && o != b.t0 && (k ? k < PART && text < 5 && !last : after == AUTHOR && !text)) {
				end = o;
				down = (BOTTOM - y) * 3 / 8;
				if (k)
					goto full;
			}
			if (k || empty)
				gap = step / 2;
			else if (after)
				gap = 7;
			else if ((in || lines > 1 || !b.spaced) && peek(p) != 0x2022) /* but the points of a list are all alike */
				indent = 10;
			if (k) {
				f = &f_body;
				step = 15;
				text = text > 0;
				if ((k & 3) != 3 && !last)
					below = 45;
				/* A chapter begins on a page of its own, a little lower. But no page has only the last lines of another on it, or
				 * "The End". */
				if (k < PART) {
					int ends = text && after % RULE == 0; /* the one before; else there is another heading in between */
					if (!last && y > SHORT && (ends || (!text && !b.marks && lines > 2)))
						goto full;
					if (ends)
						gap = 16;
					if (y <= TOP + 2) {
						y += 12;
						gap = 0;
						b.begins = (uint8_t)!last;
					}
					f = &f_bold;
					step = 18;
					if (b.gather && (b.marks || !after))
						chapter(p, k);
				}
			}
		} else {
			p = o;
		}
		do {
			if (y <= TOP + 2)
				gap = 0;
			if (y + gap + f->height + below > BOTTOM - (text > 1 ? b.less * pitch[type] : 0))
				goto full;
			set_line(r->s, &p, WIDE - indent, f, k);
			if (k == RULE)
				strcpy(r->s, "* * *");
			y += gap;
			r->in = (uint8_t)indent;
			r->y = (uint8_t)y;
			r->kind = (uint8_t)k;
			r++;
			text += !k;
			y += step;
			gap = indent = below = 0;
			o = p;
		} while (!b.over);
		after = k;
	}
	o = b.lim;
	b.room = (uint8_t)((BOTTOM - y) / pitch[type]);
	title = 0;
full:
	if (title == 1 && end) {
		title = 2;
		y = down;
		r = first;
		o = b.t0;
		after = text = 0;
		goto again;
	}
	r->y = 0;
	wdt_feed();
	return o;
}

/* ---------- finding pages ---------- */

#define SEG 16384u
#define STARTS 128
/* The pages of a segment from its first one on: how many are known, where the last of them began (a ring), where the next does. begun:
 * the last one that begins with a chapter. Those from `first` on leave `less` lines each to the next, up to `stop`, the last one. */
static struct segment { uint32_t from, to, last, count, begun, first, stop, less; uint16_t at[STARTS]; } seg, scan;
#define AHEAD 8 /* so many pages may change yet when the end of a segment is reached */

/* Where segment k begins: at the end of the first paragraph that has 250 letters before it, since the mark and since the last heading (an
 * empty line may be one): that is more than a page, so none is nearly empty. If there is none for a long time, where there are most of them,
 * as in a poem with an empty line after each; in a line without an end at a word. */
static uint32_t anchor(uint32_t k)
{
	uint32_t o = b.t0 + k * SEG, p, c = 0, place;
	int n = -250, most = -251;
	if (!k || o + 6144 > b.t1) /* a short rest belongs to the segment before */
		return k ? b.t1 : b.t0;
	for (int i = 0; i < 3 && b.code == UTF8 && (at(o) & 0xc0) == 0x80; i++)
		o++;
	for (p = place = o; p < o + 4096; ) {
		uint32_t was = p, last = c;
		if (!(c = next(&p)))
			return b.t1;
		if (c == '\n' && n > most && !(b.wrap && joins(was))) {
			most = n;
			place = was;
			if (n > 0)
				break;
		}
		if (c == ' ' && n > 0 && most < -200)
			most = -200, place = p;
		if (c == '#' || c == 0x7b2c || (c == '\n' && last == c)) /* the second: what Chinese headings begin with */
			n = -250;
		n += c != ' ' && c != '\n' && c != NOTHING;
	}
	return place;
}

static void segment(struct segment *s, uint32_t k)
{
	s->last = s->from = anchor(k);
	s->to = anchor(k + 1);
	if (b.failed) /* they may be somewhere else: once more the next time */
		s->to = 0;
	s->count = s->begun = s->first = s->stop = s->less = 0;
}

/* where page n begins, and what it leaves to the next */
static APART uint32_t page_from(const struct segment *s, uint32_t n)
{
	b.less = (uint8_t)(n - s->first < s->stop - s->first ? s->less : 0);
	return s->from + s->at[n % STARTS];
}

/* One page more. If there is much room on the last one, some before it are made anew, each a line shorter, or by more where a chapter
 * has just begun and there are not enough of them. If it is still nearly empty then, they leave more; or fewer of them do, if they
 * need a page more now, because a heading had no room any more. */
static void extend(struct segment *s)
{
	b.lim = s->to;
	s->at[s->count % STARTS] = (uint16_t)(s->last - s->from);
	s->last = set_page(page_from(s, s->count), draft);
	if (b.begins)
		s->begun = s->count;
	uint32_t n = s->count++, room = b.room, others = n - s->begun, first = s->first;
	if (b.failed) {
		s->to = s->last = 0;
		return;
	}
	if (!s->less && others && room > 2) {
		if (others > room - 2)
			others = room - 2;
		s->less = room / (others + 1);
		s->stop = n;
		s->first = first = n - others;
	} else if (first == s->stop || room < 5) {
		return;
	} else if (n > s->stop) {
		s->first++;
	} else if (s->less < 4) { /* else three lines would be left on one with large letters */
		s->less++;
	} else {
		return;
	}
	s->count = first;
	s->last = page_from(s, first);
}

/* Where the page begins that has the text at p. Its segment is the limit then, for set_page(). */
static uint32_t page_at(uint32_t p)
{
	struct segment *s = &seg;
	if (p >= b.t1)
		p = b.t1 - 1;
	if (p < b.t0)
		p = b.t0;
	if (p < s->from || p >= s->to || (s->count > STARTS && p < page_from(s, s->count))) {
		b.in_segment = (p - b.t0) / SEG;
		segment(s, b.in_segment);
		if (p < s->from)
			segment(s, --b.in_segment);
	}
	while (!b.failed && s->last < s->to && (s->less || s->count < AHEAD || page_from(s, s->count - AHEAD) <= p))
		extend(s);
	b.lim = s->to;
	uint32_t i = s->count;
	if (b.failed || !i) /* the second: there is no text */
		return s->from;
	while (--i && page_from(s, i) > p)
		;
	b.in_page = i;
	return page_from(s, i);
}

/* ---------- the whole book: its pages and chapters ---------- */

static uint32_t before(uint32_t k) /* pages before this segment */
{
	uint32_t n = 0;
	while (k--)
		n += pages[k];
	return n;
}

/* the number of the page on show; 0: not known yet, or the book is too long for that */
static uint32_t page_number(void) { return b.counted >= b.in_segment && b.counted <= COUNTED ? before(b.in_segment) + b.in_page + 1 : 0; }

/* It is saved when nothing more has changed for a moment. */
static void changed(void)
{
	b.unsaved = 1;
	b.save_t = clock_ms();
}

/* All have been counted. The list of books tells it, so it is remembered; but it is only written if it is news, and somebody reads the book. */
static void counted(void)
{
	uint32_t was = book.pages;
	book.pages = before(b.counted) * TYPES + book.h.like[TYPE];
	if (book.h.place && (book.pages != was || !book.page))
		changed();
}

/* one page more */
static void look_through(void)
{
	if (scan.last >= scan.to)
		segment(&scan, b.counted);
	b.gather = 1;
	extend(&scan);
	b.gather = 0;
	if (b.failed || scan.last < scan.to)
		return;
	if (b.counted < COUNTED)
		pages[b.counted] = (uint16_t)scan.count;
	b.counted++;
	b.all = scan.to >= b.t1;
	if (b.all && b.counted <= COUNTED)
		counted();
}

static int part_of(uint32_t o) { return o <= b.t0 ? 0 : o >= b.t1 ? 100 : (int)((float)(o - b.t0) * 100 / (float)(b.t1 - b.t0) + .5f); }

/* ---------- what is remembered ---------- */

static FIL places;

#ifdef SIM
#define LASTING __attribute__((section("lasting")))
#else
#define LASTING EXTRA
#endif
LASTING struct books_kept books_kept;

static APART uint32_t sum(const struct book_record *r) { return record_sum(r); }

/* Looks through all records, in the file or in memory. Returns where the next one of this book goes; fresh: it is taken over */
static uint32_t look_up(uint32_t filed, int fresh)
{
	uint32_t least = ~0u, own = 0, pair = 0, sector = 0;
	UINT n = 0;
	for (uint32_t i = 0; i < (filed ? RECORDS : KEPT); i++) {
		const struct book_record *on_disk = (const void *)buf;
		const struct head *r = filed ? &on_disk[i % 8].h : &books_kept.book[i].h;
		if (filed && i % 8 == 0) {
			b.got = 0;
			player_fill();
			f_lseek(&places, i * 512);
			f_read(&places, buf, sizeof(buf), &n);
		}
		uint32_t turn = !filed || (n == sizeof(buf) && on_disk[i % 8].sum == sum(&on_disk[i % 8])) ? r->turn : 0;
		if (turn > book.h.turn) {
			book.h.turn = turn;
			if (filed && fresh)
				memcpy(book.h.like, r->like, TASTES);
		}
		if (turn > own && r->name == book.h.name && (r->dir == book.h.dir || r->size == book.h.size)) {
			own = turn;
			sector = i ^ filed;
			if (fresh) {
				memcpy(&book.h.place, &r->place, (filed ? sizeof(book) : sizeof(struct few)) - offsetof(struct head, place));
				book.h.n = r->n > MARKS ? 0 : r->n;
				if (r->size != book.h.size) { /* the file has been changed: about the same places */
					book.pages = 0;
					for (uint32_t *o = &book.h.place; o < book.mark + book.h.n; o++)
						*o = (uint32_t)((float)*o * ((float)book.h.size / (float)r->size));
				}
			}
		}
		if (!(i & filed))
			pair = 0;
		if (turn > pair)
			pair = turn;
		if ((i & 1) >= filed && pair < least && !own) {
			least = pair;
			sector = i;
		}
	}
	return sector;
}

/* 1 = the file is there and open. A new one gets its full size at once, so nothing but its records changes later. That is written in many
 * places, and for all together some cards need longer than the sound in memory lasts. */
static int places_open(const char *path, int make)
{
	player_fill();
	if (!path || f_open(&places, path, make ? FA_READ | FA_WRITE | FA_OPEN_ALWAYS : can_write(store_of(path)) ? FA_READ | FA_WRITE : FA_READ) != FR_OK)
		return 0;
	if (f_size(&places) >= RECORDS * 512)
		return 1;
	if (make) {
		FATFS *fs = places.obj.fs;
		f_unload(fs); /* else the song would have to write it first when it reads on */
		player_fill();
		if (fs->last_clst < fs->n_fatent - 256)
			fs->last_clst |= 127; /* so all its clusters are in one sector of the table: FatFs writes that anew whenever it goes on to another */
		if (f_lseek(&places, RECORDS * 512) == FR_OK && f_tell(&places) == RECORDS * 512 && f_unload(fs) == FR_OK) {
			player_fill();
			if (f_sync(&places) == FR_OK) {
				player_fill();
				return 1;
			}
		}
	}
	f_close(&places);
	if (make) /* there is no room for it */
		f_unlink(path);
	return 0;
}

/* A new file takes a while. So there is none before the first save, which waits for a good moment. */
static void recall(int fresh)
{
	const char *path = own_file(PLACES);
	b.filed = places_open(path, !fresh) || (path && *path == '1' && HAS(CARD) && places_open(PLACES, !fresh));
	b.rev = store_rev - (uint32_t)(fresh && !b.filed);
	if (b.filed)
		b.next = look_up(1, fresh);
	b.next_kept = look_up(0, fresh); /* what is found here is newer */
}

/* The file is not closed afterwards: then its entry in the folder would be written, too, though nothing in it has changed. But
 * where two records share a sector it would stay in memory. */
static int written(void)
{
	UINT done;
	return f_lseek(&places, b.next * 512) == FR_OK && f_write(&places, &book, 512, &done) == FR_OK && done == 512 && f_unload(places.obj.fs) == FR_OK;
}

static void save(void)
{
	if (!b.unsaved)
		return;
	b.unsaved = 0;
	memcpy(books_kept.like, book.h.like, TASTES);
	if (b.rev != store_rev)
		recall(0);
	b.homeless = 0;
	book.page = page_number();
	book.percent = (uint32_t)part_of(b.to);
	for (int tries = 2; tries && b.filed; tries--) {
		book.h.turn++;
		book.sum = sum(&book);
		player_fill();
		if (written()) {
			b.next ^= 1;
			memset(&books_kept.book[b.next_kept], 0, sizeof(struct few));
			return;
		}
		recall(0); /* after any failure files have to be opened again */
	}
	uint8_t n = book.h.n;
	book.h.turn++;
	if (n > FEW)
		book.h.n = FEW;
	memcpy(&books_kept.book[b.next_kept], &book, sizeof(struct few));
	book.h.n = n;
	b.homeless = 1;
}

/* ---------- on the screen ---------- */

/* Backgrounds to choose from, besides the colours of the system: all others lie between the paper and the ink. */
#define TINT(p, q, k) ((p) + ((q) - (p)) * (k) / 16)
#define BLEND(k, r, g, b, r1, g1, b1) RGB(TINT(r, r1, k), TINT(g, g1, k), TINT(b, b1, k))
#define COLOURS(name, paper, ink, accent) { name, BLEND(0, paper, ink), BLEND(2, paper, ink), BLEND(16, paper, ink), BLEND(12, paper, ink), accent, accent, \
	BLEND(0, paper, ink), BLEND(4, paper, ink), accent, BLEND(0, paper, ink), accent }
#define RGB3(...) __VA_ARGS__
static const struct theme looks[] = {
	COLOURS("Night", RGB3(0x00, 0x00, 0x00), RGB3(0xb8, 0xb0, 0xa4), RGB(0xc8, 0x90, 0x48)),
	COLOURS("Dusk", RGB3(0x1c, 0x22, 0x30), RGB3(0xc8, 0xcc, 0xd6), RGB(0x7e, 0xa6, 0xe0)),
	COLOURS("Paper", RGB3(0xf6, 0xf2, 0xea), RGB3(0x1f, 0x1b, 0x16), RGB(0xb8, 0x43, 0x0a)),
	COLOURS("Sepia", RGB3(0xec, 0xdc, 0xbc), RGB3(0x44, 0x30, 0x1c), RGB(0x96, 0x48, 0x1c)),
	COLOURS("Mint", RGB3(0xcf, 0xe3, 0xc8), RGB3(0x1f, 0x33, 0x22), RGB(0x24, 0x6c, 0x30)),
};
static const uint8_t secs[] = { 0, 6, 8, 10, 12, 15, 20, 30 }; /* for a full page */
static const uint8_t many[TASTES] = { TYPES, 1 + sizeof(looks) / sizeof(looks[0]), sizeof(secs) }; /* what there is to choose from */

enum { M_GOTO, M_CHAPTERS, M_MARKS, M_SIZE, M_LOOK, M_TURN, M_LIGHT, M_DELETE, M_ALL };
static const struct icon drawn_here = { 0, 0, 0 }; /* scene_list() */
static const struct { const struct icon *icon; char name[12]; } menu[M_ALL] = { { &s_find, "Go to" }, { &s_book, "Chapters" }, { &drawn_here, "Bookmarks" },
	{ &drawn_here, "Size" }, { &s_theme, "Colors" }, { &s_clock, "Auto turn" }, { &s_sun, "Brightness" }, { &s_bin, "Delete" } };
static struct item { char name[2 * LINE], meta[8]; } item[ROWS]; /* the rows of a list in sight */

static const struct theme *theme(void) { return book.h.like[LOOK] ? &looks[book.h.like[LOOK] - 1] : ui_theme(theme_idx); }

static int marked(void) /* which bookmark is on this page; -1: none */
{
	int i = book.h.n;
	while (--i >= 0 && !(book.mark[i] >= b.from && book.mark[i] < b.to))
		;
	return i;
}

static int entries(void)
{
	return b.mode == MENU ? b.items : b.mode == CHAPS ? b.chaps : 1 + book.h.n + (book.h.back != 0);
}

/* where entry i of a list leads to */
static WITHIN uint32_t leads(int i)
{
	return b.mode == CHAPS ? chap[i] & ~FINER : i <= book.h.n ? book.mark[i - 1] : book.h.back;
}

static void put_num(char *s, int v, const char *unit)
{
	num_str(s, (uint32_t)v);
	strcpy(strchr(s, 0), unit);
}

/* What only this needs is a file of its own, for the program is as large as it may be. It is read to where all pictures are made: nothing is
 * drawn meanwhile. */
static int apart(int (*what)(void))
{
#ifdef SIM
	void sim_must(int ok, const char *what);
	memset(strip, 0x5a, sizeof(strip));
	int ok = what(), same = 1;
	for (size_t i = 0; i < sizeof(strip) / 2; i++)
		same &= strip[i] == 0x5a5a;
	sim_must(same, "something is drawn where a part of Books is");
	return ok;
#else
	return load("NOCBOOK0APP", strip, sizeof(strip)) && what();
#endif
}

/* The number at *s, also a Roman one; *s moves on to what follows it. 0: there is none */
static LOADED int number(const char **s)
{
	static const char roman[] LOADED_CONST = "IVXLCDM";
	const char *p = *s, *at, *after;
	int n = 0, last = 0;
	uint32_t c;
	for (; *p && (at = strchr(roman, *p)); p++) {
		int worth = 1;
		for (long i = at - roman; i; i--)
			worth *= i & 1 ? 5 : 2;
		n += worth > last ? worth - 2 * last : worth; /* a smaller one before it is taken away */
		last = worth;
	}
	while (!last && *p >= '0' && *p <= '9' && n < 10000)
		n = n * 10 + *p++ - '0';
	for (at = after = p; (c = g_next(&after)) && (c - 0x2013 < 2 || (c < 0x80 && strchr(" .:)-", (int)c))); p = after)
		;
	if ((p == at && *p) || (last && n > 199)) /* only the beginning of a word, or one like MILD */
		return 0;
	*s = p;
	return n;
}

/* The name of a chapter for a list, which has room for two lines. Its number comes first, "1 Down the Rabbit-Hole": no more than the
 * beginning of it is always in sight. */
static LOADED void chapter_name(char *s, uint32_t o, int finer)
{
	char head[4], digits[12] = "";
	const char *t = s + 2, *w; /* behind what tells the direction */
	int lines, in, n, own = 0;
	uint32_t p = o;
	set_line(s, &p, 400, &f_body, 1);
	p = skip(p, &lines, &in);
	int part = (b.marks || !finer) && kind(&p, lines, 1) == PART; /* its name is in a line below */
	n = number(&t);
	w = t;
	for (int i = 0; i < 4; i++)
		head[i] = (char)g_plain(g_next(&w));
	for (int i = 0; i < CHAPTER_WORDS; i += 4)
		own |= !memcmp(words + i, head, 4);
	if (own) { /* "Chapter 1", and "1. Kapitel", too */
		while (*t && *t++ != ' ')
			;
		if (!n)
			n = number(&t);
	}
	if (n && (*t ? own : part)) {
		put_num(digits, n, " ");
		size_t k = strlen(digits);
		memmove(s + k, t, strlen(t) + 1);
		memcpy(s, digits, k);
		if (!s[k])
			set_line(s + k, &p, 400, &f_body, 1);
	} else if (part && o != skip(b.t0, &lines, &in)) { /* not the title */
		set_line(s, &p, 400, &f_body, 1);
		char *end = s + strlen(s);
		strcpy(end, " \u00b7 ");
		set_line(end + 4, &o, 400, &f_body, 1);
	}
}

/* Puts the rows in sight together, and reads what they need from the book. */
static LOADED int rows(void)
{
	static const char types[TYPES][7] LOADED_CONST = { "Medium", "Large", "Small" };
	for (int i = 0; i < ROWS; i++) {
		struct item *t = &item[i];
		int e = b.top + i;
		t->name[0] = t->meta[0] = 0;
		if (e >= entries())
			break;
		if (b.mode == MENU) {
			strcpy(t->name, menu[e].name);
			if (e == M_GOTO)
				put_num(t->meta, part_of(b.to), "%");
			else if (e == M_CHAPTERS || e == M_MARKS || e == M_LIGHT)
				put_num(t->meta, e == M_CHAPTERS ? b.chaps : e == M_MARKS ? book.h.n : set.backlight, "");
			else if (e == M_TURN && book.h.like[SPEED])
				put_num(t->meta, secs[book.h.like[SPEED]], " s");
			else if (e != M_DELETE)
				strcpy(t->meta, e == M_SIZE ? types[book.h.like[TYPE]] : e == M_TURN ? "Off" : book.h.like[LOOK] ? T->name : "Player");
			continue;
		}
		if (b.mode == SAVED && !e) {
			strcpy(t->name, marked() < 0 ? "Mark this page" : "Delete this mark");
			continue;
		}
		int lines, in, k = CHAPTER, finer = b.mode == CHAPS && chap[e] & FINER;
		uint32_t o = leads(e);
		b.lim = o + sizeof(buf);
		o = skip(o, &lines, &in);
		if (b.mode == SAVED) {
			put_num(t->meta, part_of(o), "%");
			k = kind(&o, lines, 0);
			finer = k == SECTION;
			if (k == RULE)
				o = skip(o, &lines, &in);
		}
		if (e > book.h.n && b.mode == SAVED)
			strcpy(t->name, "Back to");
		else if (k == CHAPTER || k == SECTION)
			chapter_name(t->name, o, finer);
		else
			set_line(t->name, &o, 400, &f_body, 0);
	}
	return 1;
}

/* draws everything anew */
static void redraw(void)
{
	T = theme();
	b.failed = 0;
	if (b.mode >= MENU)
		apart(rows);
	app_draw(0, LCD_H);
}

static void say(int y, const char *s) { ui_center(y, &f_body, s, T->text); }

static void scene_list(void)
{
	static const uint8_t star[28] = { 2, 0, 2, 0, 7, 0, 7, 0, 0xff, 0xf8, 0x7f, 0xf0, 0x3f, 0xe0, 0x1f, 0xc0, 0x1f, 0xc0, 0x3d, 0xe0, 0x30, 0x60, 0x40, 0x10 };
	char title[128];
	int was = ui_scroll, y = ROW_Y0 + (b.sel - b.top) * ROW_H - b.glide;
	if (g_hit(0, HDR_H)) {
		pretty_name(title, sizeof(title), file_name);
		ui_status(b.mode == MENU ? title : menu[b.menu_sel].name, T->dim);
	}
	if (!entries())
		say(60, b.all ? "This book has none." : "Searching");
	ui_scroll = b.scrolled;
	for (int s = 0; s < 2 && entries(); s++) { /* the highlight on its way changes the colour of just what it covers */
		if (s) {
			ui_mark(y);
			g_only(0, y, LCD_W, 21);
		}
		uint16_t c = s ? T->sel_text : T->accent;
		for (int i = 0; i < ROWS && item[i].name[0]; i++) {
			int e = b.mode == MENU ? b.top + i : M_ALL, row = ROW_Y0 + i * ROW_H;
			ui_row(row, e < M_ALL ? menu[e].icon : 0, item[i].name, item[i].meta, s);
			if (e == M_MARKS)
				g_shape(star, 1, 11, row + 4, 0, c);
			if (e == M_SIZE)
				g_text(&f_bold, 12, row + 2, "A", c);
		}
	}
	g_only(0, 0, LCD_W, LCD_H);
	ui_scroll = was;
	scroll_bar(b.top, ROWS, entries());
	if (b.mode == SAVED)
		ui_below(entries(), &i_book, "You find your marked pages here", 0, 0);
}

/* The panel begins below 7 lines of the page, or 6 where the signs of two buttons are under it. */
#define PANEL 110
#define GOTO_PANEL 94
#define MENU_Y (KEY_Y - 2) /* the sign of a button; right below it is the line that shows how far one has read */
static void scene_panel(int y)
{
	char s[40];
	int n = (int)page_number();
	if (b.panel == NOWHERE) { /* it must not look like the text of the book */
		g_rect(14, y + 1, 100, 1, T->line);
		ui_center(y + 2, &f_body, HAS(CARD) ? "Card can't save it." : "There is no card.", T->accent);
		ui_center(y + 17, &f_body, "Your page is kept", T->accent);
		ui_center(y + 32, &f_body, "until you switch off.", T->accent);
		return;
	}
	if (b.mode == GOTO) {
		ui_button(3, KEY_Y, &k_back, "Cancel");
		ui_button(-3, KEY_Y, &k_play, "Read");
	}
	put_num(s, b.percent, "%");
	ui_center(y + 2, &f_bold, s, T->text);
	if (n) {
		strcpy(s, "Page ");
		put_num(s + 5, n, b.all ? " of " : "");
		if (b.all)
			num_str(strchr(s, 0), before(b.counted));
		say(y + 18, s);
	}
	g_rrect(14, y + 38, 100, 4, 2, T->line);
	g_rrect(14, y + 38, b.percent, 4, 2, T->accent);
}

static void scene_row(struct row *r, int y, const struct font *f)
{
	int w = g_width(f, r->s), left = g_leftward(r->s), x = r->kind ? (LCD_W - w) / 2 : left ? LCD_W - LEFT - r->in - w : LEFT + r->in;
	uint16_t c = r->kind == TEXT && b.mode == READ ? T->text : r->kind % RULE == 0 || r->kind == QUIET ? T->dim : T->accent;
	g_text(f, x, y, r->s, c);
	for (char *p = r->s; (p = strchr(p, DASH)); *p++ = DASH) {
		*p = 0;
		int at = g_width(f, r->s), space = f->gl[0].adv;
		g_rect(left ? x + w - at - space : x + at, y + 8, space, 1 + (f == &f_bold), c); /* like the hyphens */
	}
}

static void scene(void)
{
	if (b.mode >= MENU) {
		scene_list();
		return;
	}
	if (b.broken || !page[0].y) {
		say(62, b.broken ? "Can't read the book." : "This page is empty.");
		if (b.broken)
			say(80, "Try the next page");
	}
	int low = b.mode == GOTO ? GOTO_PANEL : b.panel > OPENED ? PANEL : b.panel ? MENU_Y - 4 : BOTTOM, up = 0;
	struct row *r = page;
	if (b.mode == GOTO && r->y > TOP + 14) { /* a title page has the middle of what is left */
		while (r[1].y && r[1].y - page->y < low - f_bold.height)
			r++;
		up = (page->y + r->y + f_bold.height - low) / 2;
	}
	for (r = page; r->y && !b.broken; r++) {
		const struct font *f = (r->kind == TEXT ? book.h.like[TYPE] == LARGE : r->kind < PART) ? &f_bold : &f_body;
		int y = r->y - up;
		if (y + f->height <= low && g_hit(y - 3, f->height + 6))
			scene_row(r, y, f);
	}
	if (marked() >= 0)
		for (int i = 0; i < 5; i++) /* a ribbon, in the margin */
			g_rect(123 + i, 0, 1, i == 2 ? 10 : i & 1 ? 11 : 12, T->accent);
	if (low < MENU_Y - 4)
		scene_panel(low);
	else if (b.panel || (r > page && page->y > TOP + 14 && r[-1].y < MENU_Y - 22)) /* a title page has room for it at any time */
		ui_button(0, MENU_Y, &k_play, "Menu");
	if (b.mode == GOTO)
		return;
	g_rect(0, 158, LCD_W, 2, T->line);
	g_rect(0, 158, part_of(b.to) * LCD_W / 100, 2, g_mix(T->line, T->accent, 11));
	if (b.gone)
		g_rect(0, 157, b.gone, 1, T->accent);
}

/* ---------- keys ---------- */

/* Sets the page with the text at p. What was on show stays known if it cannot be read. */
static void find(uint32_t p)
{
	b.failed = 0;
	uint32_t o = page_at(p), to = set_page(o, page);
	b.broken = b.failed;
	if (!b.failed) {
		b.from = o;
		b.to = to;
	}
	b.page_t = clock_ms();
	b.gone = 0;
}

static void settle(void)
{
	if (!b.broken) {
		book.h.place = b.from;
		changed();
	}
	redraw();
}

/* n pages on or back */
static void turn(int d, int n)
{
	for (; n; n--) {
		if (!b.broken && (d > 0 ? b.to >= b.t1 : b.from <= b.t0)) {
			app_say(d > 0 ? "The end" : "The beginning");
			break;
		}
		find(b.broken ? book.h.place : d > 0 ? b.to : b.from - 1);
	}
	b.percent = part_of(b.to);
	settle();
}

static void go(int m, int row)
{
	b.mode = (uint8_t)m;
	b.items = M_ALL - !can_write(store_of(file_dir));
	b.sel = row -= m == MENU && row == b.items; /* Delete was the last one that was chosen, and is no longer there */
	b.top = row < ROWS ? 0 : row > entries() - ROWS ? entries() - ROWS : row;
	b.glide = b.scrolled = ui_scroll = b.panel = b.gone = 0;
	b.page_t = clock_ms(); /* the time of a page begins anew when it is seen again */
	redraw();
}

static void list_move(int d)
{
	int n = entries(), old = b.sel, was = b.top;
	if (!n)
		return;
	b.sel += d;
	if (b.sel < 0 || b.sel >= n)
		b.sel = d < 0 ? n - 1 : 0;
	if (b.sel < b.top)
		b.top = b.sel;
	if (b.sel >= b.top + ROWS)
		b.top = b.sel - ROWS + 1;
	b.scrolled = ui_scroll = b.glide = 0;
	if (b.top == was && b.sel - old == d)
		b.glide = d * 39; /* tick() draws it on its way */
	else
		redraw();
}

/* The answer was yes: the mark on this page goes, or the whole book. 0 = the program ends */
static int gone(void)
{
	int i = marked();
	if (b.mode == SAVED) {
		memmove(book.mark + i, book.mark + i + 1, sizeof(book.mark[0]) * (size_t)(--book.h.n - i));
		changed();
		go(READ, 0);
		return 1;
	}
	f_close(&file);
	i = file_do(1);
	app_say(i ? "Deleted" : "Can't delete it");
	return !i;
}

static void choose(void)
{
	int i = b.sel;
	if (b.mode == MENU) {
		b.menu_sel = i;
		switch (i) {
		case M_GOTO:
			b.origin = b.from;
			b.percent = part_of(b.to);
			go(GOTO, 0);
			break;
		case M_CHAPTERS:
			for (i = b.chaps; i > 1 && (chap[i - 1] & ~FINER) >= b.to; i--)
				;
			go(CHAPS, i ? i - 1 : 0);
			break;
		case M_MARKS:
			go(SAVED, 0);
			break;
		case M_SIZE:
		case M_LOOK:
		case M_TURN:
			i -= M_SIZE;
			book.h.like[i] = next_value(book.h.like[i], many[i]);
			if (i == TYPE) {
				seg.to = scan.to = scan.last = b.counted = b.all = 0;
				find(book.h.place);
			}
			break;
		case M_LIGHT:
			light_step();
			b.light = 1;
			break;
		case M_DELETE:
			app_ask(&i_book, 0, 0, 0);
			return; /* the page may have colours of its own */
		}
		changed();
		redraw();
	} else if (b.mode == SAVED && !i) {
		if (marked() >= 0) {
			app_ask(&i_book, "Bookmark", 0, 0);
			return;
		}
		if (book.h.n >= (b.homeless ? FEW : MARKS)) {
			app_say("The list is full");
		} else {
			for (i = book.h.n++; i && book.mark[i - 1] > b.from; i--)
				book.mark[i] = book.mark[i - 1];
			book.mark[i] = b.from;
		}
		changed();
		go(READ, 0);
	} else if (entries()) {
		uint32_t to = leads(i);
		book.h.back = b.from;
		b.mode = READ;
		find(to);
		settle();
	}
}

static int key(int k)
{
	uint32_t now = clock_ms();
	if (k == KEY_YES)
		return gone();
	int small = k == KEY_MENU || k == KEY_DOWN, d = k == KEY_NEXT || k == KEY_DOWN || k == KEY_FWD ? 1 : k == KEY_PREV || k == KEY_MENU || k == KEY_RWD ? -1 : 0;
	b.run = d && now - b.hand_t < 350 && (k == b.last_k || k >= KEY_FWD) ? b.run + 1 : 0;
	b.last_k = k;
	b.hand_t = now;
	if (d && !small && b.mode < MENU) /* in a list it is one press, however long, and what it leads to does not begin to move */
		b.hold_t = k < KEY_FWD ? now + 430 : now;
	b.panel = 0;
	if (b.mode == READ) {
		if (d) {
			if (b.run > 7)
				b.panel = FLYING;
			turn(d, b.run < 8 ? 1 : b.run < 24 ? 3 : 10);
			return 1;
		}
		if (k == KEY_PLAY)
			go(MENU, b.menu_sel);
		return k != KEY_BACK;
	}
	if (b.mode == GOTO) {
		if (small) {
			b.percent += d;
			b.percent = b.percent < 0 ? 0 : b.percent > 100 ? 100 : b.percent;
			find(b.t0 + (b.t1 - b.t0) / 100 * (uint32_t)b.percent + (b.t1 - b.t0) % 100 * (uint32_t)b.percent / 100);
			settle();
		} else if (d) {
			turn(d, b.run < 4 ? 1 : 10);
		} else {
			if (k == KEY_BACK)
				find(b.origin);
			else
				book.h.back = b.origin;
			b.mode = READ;
			settle();
		}
		return 1;
	}
	if (small) {
		list_move(d);
	} else if (k == KEY_PLAY || k == KEY_NEXT || (k == KEY_PREV && b.mode == MENU && b.sel >= M_SIZE && b.sel <= M_LIGHT)) {
		choose();
	} else if (b.mode != MENU) {
		go(MENU, b.menu_sel);
	} else {
		if (b.light)
			settings_save();
		b.light = 0;
		go(READ, 0);
	}
	return 1;
}

/* ---------- time ---------- */

#define AWAKE 75000    /* nobody needs longer for a page */
#define ASLEEP 1200000 /* pages turn by themselves, but nobody has touched the player for so long */

static void tick(void)
{
	uint32_t now = clock_ms(), speed = secs[book.h.like[SPEED]];
	/* A page turns at once when Next or Prev is pressed. Whether it is held is told only if one asks for that (keys.c). */
	keys_seek = now - b.hold_t < 300;
	if (now - b.tick_t > 1000) /* the screen was dark */
		b.page_t = now;
	b.tick_t = now;
	if (T != theme())
		redraw();
	if (now - b.hand_t < (speed ? ASLEEP : AWAKE)) {
		app_awake();
		if (now - b.hand_t < 1000)
			b.awake = b.from;
	} else if (speed && b.awake != b.from && b.awake != book.h.back) { /* somebody fell asleep, but when? "Back to" leads to where the pages began to turn */
		book.h.back = b.awake;
		changed();
	}
	if (b.glide && now - b.glide_t >= 10) {
		int y = ROW_Y0 + (b.sel - b.top) * ROW_H; /* and the row it comes from, or further: the last step may still have been on its way */
		if (b.glide > 0)
			y -= 39;
		b.glide_t = now;
		b.glide /= 3;
		app_draw(y - GLOW, 60 + 2 * GLOW);
	}
	if (b.mode >= CHAPS && b.scrolled != ui_scroll && b.sel < entries()) {
		b.scrolled = ui_scroll;
		if (g_width(&f_body, item[b.sel - b.top].name) > 60)
			app_draw(ROW_Y0 + (b.sel - b.top) * ROW_H, 21);
	}
	if (b.unsaved && now - b.save_t > 1500 && well_fed()) {
		b.save_t = now;
		if (!sounding() || !(b.filed ? nand_due() : save_later())) /* else it may take two seconds, or a new file longer than a large song has in memory */
			save();
	}
	if (b.mode == READ && b.homeless && !books_kept.told) {
		books_kept.told = 1;
		b.panel = NOWHERE;
		b.page_t = now;
		app_draw(PANEL - 20, 70);
	}
	if (b.panel && now - b.page_t > (b.panel == FLYING ? 800 : b.panel == OPENED ? 2000 : 6000)) {
		b.panel = 0;
		app_draw(PANEL - 20, 70);
	}
	if (b.mode == READ && speed && !b.broken && !b.panel && b.to < b.t1 && now - b.hand_t < ASLEEP) {
		int n = 0;
		while (page[n].y)
			n++;
		int gone = (int)((now - b.page_t) * LCD_W / (speed * 100 * (uint32_t)(n < 4 ? 4 : n)));
		if (gone >= LCD_W) {
			turn(1, 1);
		} else if (gone > b.gone + 1) {
			b.gone = (uint8_t)gone;
			app_draw(157, 1);
		}
	}
	/* not while a list is on show that would have to be thinned out: it would become another one */
	while (!b.failed && !b.all && b.t1 > b.t0 && (b.mode != CHAPS || b.chaps < CHAPTERS - MOST) && clock_ms() - now < 8)
		look_through();
	int seen = b.chaps + b.all + (b.counted >= b.in_segment); /* "Go to" tells the page, and of how many, as soon as that is known */
	if ((unsigned)(b.mode - GOTO) < 3 && b.seen != seen) {
		b.seen = seen;
		redraw();
	}
}

static LOADED int prepare(void)
{
	b.hand_t = b.tick_t = clock_ms();
	b.hold_t = b.hand_t - 1000;
	if (!file_do(0))
		return 0;
	b.size = b.t1 = f_size(&file) > 0x7fffffff ? 0x7fffffff : (uint32_t)f_size(&file);
	if (!study(text_begins()) || b.failed)
		return 0;
	book.h.name = name_sum(file_name, 32);
	book.h.dir = name_sum(file_dir, 32);
	book.h.size = b.size;
	recall(1);
	if (books_kept.told) /* something is known since the player was switched on */
		memcpy(book.h.like, books_kept.like, TASTES);
	for (int i = 0; i < TASTES; i++)
		if (book.h.like[i] >= many[i])
			book.h.like[i] = 0;
	int lines, in;
	b.lim = b.t0 + sizeof(buf); /* not through a file of empty lines */
	b.marks = peek(skip(b.t0, &lines, &in)) == '#';
	find(book.h.place);
	b.panel = OPENED;
	T = theme();
	return !b.broken;
}

static int open(void) { return apart(prepare); }

static void close(void)
{
	for (int i = 0; b.unsaved && i < 100 && !well_fed(); i++)
		delay(1);
	save();
	T = ui_theme(theme_idx);
	f_close(&file);
	ui_scroll = 12; /* in the list its name begins at the beginning, and the page is told at once (coverbook.c) */
}

APP_HEAD app_books = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 0 };
