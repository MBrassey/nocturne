/* Books: text files of any size, a page at a time. See app.h; docs/dev/books.md tells more.
 *
 * A place in a book is an offset in its file. In every SEG bytes there is one place, a paragraph, where a page begins in any
 * case; from there one page follows the other. So a page is the same from wherever one comes to it, and only the text around it
 * has to be looked at. */
#include <stddef.h>
#include <string.h>
#include "app.h"
#include "books.h"
#include "epub.h"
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
#include "style.h"
#include "typeface.h"

enum { MEDIUM, LARGE, SMALL };
_Static_assert(SMALL == TYPES - 1, "books.h");
enum { READ, GOTO, MENU, CHAPS, SAVED };
enum { FLYING = 1, NOWHERE }; /* the panel over the page: how far one is; that nothing can be kept */
#define APART __attribute__((noinline)) /* the whole is smaller than with this in the functions that call it */
#define WITHIN inline __attribute__((always_inline)) /* the other way round */
enum { AT_OPENING, IN_LISTS }; /* two parts that are only there when they are needed: apart() */
#ifdef SIM
#define LOADED APART
#define LOADED_CONST __attribute__((section("loaded_const"))) /* lang.c */
#define LATER LOADED
#define LATER_CONST LOADED_CONST
#else
#define LOADED __attribute__((noinline, section(".books_open"))) /* what opens a book, and knows its place */
#define LOADED_CONST __attribute__((section(".books_open_const")))
#define LATER __attribute__((noinline, section(".books_lists"))) /* the menu, and its lists */
#define LATER_CONST __attribute__((section(".books_lists_const")))
#endif
#ifdef SIM
static int part_runs; /* a test that cuts the power in the middle of one forgets that, too */
#endif

/* What is needed only now and then is a file of its own, for the program is as large as it may be. It is read to where all pictures are made: nothing is
 * drawn meanwhile. */
static int apart(int which, int (*what)(void))
{
#ifdef SIM
	void sim_must(int ok, const char *what);
	(void)which;
	sim_must(!part_runs++, "a part of Books is read where another one is at work");
	memset(strip, 0x5a, sizeof(strip));
	int ok = what(), same = 1;
	part_runs = 0;
	for (size_t i = 0; i < sizeof(strip) / 2; i++)
		same &= strip[i] == 0x5a5a;
	sim_must(same, "something is drawn where a part of Books is");
	return ok;
#else
	return load(which == IN_LISTS ? "NOCBOOK1APP" : "NOCBOOK0APP", strip, sizeof(strip)) ? what() : 0;
#endif
}
#define WORD(s) ({ static const char w_[] LATER_CONST = s; w_; }) /* a text that is only there as long as the lists are */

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
	uint8_t torn;            /* set_line(): the line ends within a word */
	uint8_t odd;             /* the page on show lies on the right of the open book */
	uint8_t known;           /* its number is on it. If that becomes known while one reads, it is on the next one: nothing moves on a page */
	int8_t leaf;             /* a leaf is being turned: 1 = on, -1 = back. 0 = all of the page is there */
	uint8_t all;             /* the whole book has been looked through */
	uint8_t mode;
	uint8_t items;           /* of the menu, for as long as it is open: the last one is Delete */
	uint8_t broken;          /* there is no page to show: it could not be read */
	uint8_t unsaved, homeless; /* homeless: what is remembered is in no file */
	uint8_t filed;           /* there is a file for it */
	uint8_t light;           /* the brightness has been changed */
	uint8_t panel;           /* what is shown over the page for a while */
	uint8_t gone;            /* how much of the page's time, in pixels */
	uint8_t which;           /* the file itself is read, or the text that was made of it (epub.h) */
	uint8_t calm;            /* save(): 0, or SEEK */
	uint8_t serif;           /* the letters made for reading are there */
	/* Short instructions reach the first 128 bytes: here is what is used most, */
	uint32_t size;           /* of the file */
	uint32_t t0, t1;         /* the text in it */
	uint32_t got_at, got;    /* what of it is in buf */
	uint32_t lim;            /* what is being set ends here in any case */
	uint32_t from, to;       /* the page on show */
	uint32_t in_segment;
	uint32_t origin;         /* where Go to began */
	uint32_t awake;          /* the page on which a key was last pressed */
	uint32_t counted;        /* so many segments have been looked through */
	uint32_t hand_t, page_t, save_t;
	int chaps, percent, sel, top, menu_sel, glide, scrolled, run;
	int leaf_x;              /* so far it still has to go, */
	uint32_t leaf_t;         /* and then it began */
	/* and here what is used least */
	const char *dir;         /* the folder in which the file is */
	uint32_t in_page;
	uint32_t next, next_kept; /* the records to be written next */
	uint32_t rev;            /* of the storages, when these were looked for */
	uint32_t hold_t, glide_t, tick_t;
	int last_k, seen;
} b;

/* ---------- the file ---------- */

static FIL file;
static uint8_t buf[2048] __attribute__((aligned(4)));

/* opens the file, or deletes it */
static int file_do(int away)
{
	char path[BOOK_PATH];
	path_join(path, b.dir, file_name);
	if (b.which)
		TEXT_NAME(path);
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

static int letter(uint32_t c)
{
	return (c | 32) - 'a' < 26 || (c >= 0xc0 && c < 0x590 && c != 0xd7 && c != 0xf7) || c - 0x1e00 < 512;
}

/* One of the letters that there are large and small, and it is large */
static WITHIN int capital(uint32_t c) { return letter(c) && ff_wtoupper(c) == c && c != 0xdf && c - 0x250 > 0x11f; }

/* ---------- what kind of text it is ---------- */

#define COUNTED 512 /* segments: 8 MB. In longer books pages have no numbers */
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

#define WIDEST 160 /* letters: no line that somebody has broken is as long as that */
static LOADED int up_to(int n) { return n < WIDEST ? n : WIDEST; }

/* Did the player make it, or tools/book.py? They write each paragraph as one line, and below the title it goes on at once. Others leave a line empty there. */
static LOADED int made(void)
{
	uint32_t o = b.t0;
	int in, word;
	return b.which || (at(o) == '#' && line(&o, &in, &word) && line(&o, &in, &word));
}

/* Does this line begin as verses do: with a capital letter, perhaps behind quotation marks? Not if the next one is one, too: then all of them may be */
static LOADED int verse(uint32_t o, int in)
{
	uint32_t c;
	while (!letter(c = next(&o)) && in-- > -3)
		;
	return capital(c) && !capital(next(&o));
}

/* Looks at a few places. known: the text says itself how its letters are written. 0 = it is no text. */
static LOADED int study(int known)
{
	int16_t *full = (int16_t *)pages; /* how many lines more, or less, may have been broken at this length */
	uint32_t apart = (b.t1 - b.t0) / SAMPLES & ~1u, from;
	int gaps = 0, lines = 0, verses = 0, sum = 0, best = 0;
	if (apart < 4096)
		apart = 4096;
	if (!text_code(known, apart, SAMPLES))
		return 0;
	from = b.t0;
	for (int i = 0; i < SAMPLES; i++, from += apart) {
		int was = i ? -1 : 0, was_in = 0, empty = 0, in, word; /* -1: the first line began before */
		for (uint32_t o = from; o < from + SAMPLE && o < b.t1 && !b.failed; ) {
			uint32_t begins = o;
			int n = line(&o, &in, &word);
			if (was < 0) {
				was = 0;
				continue;
			}
			if (!n) {
				empty = 1;
				continue;
			}
			gaps += empty;
			if (was && !empty && in <= was_in) { /* one that is further in begins a paragraph, whatever the one before is like */
				lines++;
				verses += verse(begins, in);
				full[up_to(was)]++; /* the next word had no room any more */
				full[up_to(was + word + 1)]--;
			}
			was = n + in;
			was_in = in;
			empty = 0;
		}
	}
	for (int i = 0; i < WIDEST; i++)
		if ((sum += full[i]) > best) {
			best = sum;
			b.wrap = (uint8_t)i;
		}
	/* Verses begin with a capital letter, however alike they are in length. Of lines that somebody has broken one in ten does, in German four */
	if (lines < 3 || b.wrap < 30 || best * 5 < lines * 3 || verses * 5 > lines * 4 || made())
		b.wrap = 0;
	b.spaced = b.wrap || gaps > lines;
	return 1;
}

/* Where the line begins in which o is, or so many letters before that */
static APART uint32_t back(uint32_t o, int most)
{
	int u;
	while (o > b.t0 && most-- && ((u = raw(o - b.unit)) > '\r' || u == '\t'))
		o -= b.unit;
	return o;
}

/* Was the line that ends at o only full, so that its paragraph goes on in the next? One that is much longer was not broken by hand. */
static int joins(uint32_t o)
{
	int in, next_in, word, u;
	uint32_t p = back(o, 400);
	int n = line(&p, &in, &word) + in;
	o = p;
	int more = line(&p, &next_in, &word);
	u = raw(o + (uint32_t)next_in * b.unit);
	return more && next_in <= in && n + 1 + word > b.wrap - b.wrap / 6 && n < b.wrap + b.wrap / 4 && !(word == 1 && (u == '*' || u == '-'));
}

/* ---------- a line ---------- */

#define LINE 120 /* bytes, with its end */
#define LEFT 7
#define WIDE (LCD_W - 2 * LEFT)
#define HEADING (WIDE + 4) /* that is in the middle */

struct cut { uint32_t o; uint16_t w; uint8_t n, dash; }; /* a line may end here: in the file; its width and length; with a "-"? */

static int vowel(uint32_t c)
{
	c |= 32;
	return c < 0x80 ? 0x2208222 >> (c & 31) & 1 /* a, e, i, o, u, y */ : c - 0xe0 < 32 && c != 0xe7 && c != 0xf0 && c != 0xf1 && c != 0xfe;
}

/* Two letters that are one sound, or begin a syllable together: no line ends between them */
static int together(uint32_t last, uint32_t c)
{
	static const char pairs[] = "chshthphwhscckknwrbrcrdrfrgrkrprtrclpl";
	const char *p = pairs;
	while (*p && (p[0] != (char)(last | 32) || p[1] != (char)(c | 32)))
		p += 2;
	return *p && (c | last) < 0x80;
}

/* Scripts that put no space between words, and Korean: a line may end after any sign, but for these. 1 = never begins a line, -1 = never ends one. Our own
 * signs count as the wide ones do: Korean and Thai are written with them */
static int holds(uint32_t c)
{
	if (c - 0x3008 < 14 || c - 0x2018 < 6)
		return c & 1 ? 1 : -1;
	if (c - 0xe2f < 32) /* Thai: vowels are written after or before the letter that they follow */
		return c - 0xe40 < 5 ? -1 : 1;
	if (c > 0xff00)
		c -= 0xfee0;
	return c == '(' ? -1 : c - 0x3001 < 5 || c == 0x30fc || c - '!' < 15 || c - ':' < 6;
}

/* Adds a character to a line and returns its new end. */
static APART char *put(char *s, uint32_t c)
{
	/* in these letters of ours they are more beautiful; the end is as long as the longest */
	static const char signs[] = "ĲIJĳij′'″\"ﬀffﬁfiﬂflﬃffiﬄfflﬅstﬆst\0\0";
	size_t n = 0;
	if (c < 0x80) {
		s[n++] = (char)c;
	} else {
		int more = c >= 0x10000 ? 3 : c >= 0x800 ? 2 : 1;
		s[n++] = (char)(0x7f80 >> more | c >> 6 * more);
		while (more--)
			s[n++] = (char)(0x80 | (c >> 6 * more & 63));
	}
	for (const char *p = signs; *p && (c - 0x132 < 2 || c - 0x2032 < 2 || c - 0xfb00 < 7); p++)
		if (!memcmp(p, s, n)) {
			for (p += n, n = 0; *p > 0 && *p < 0x7f; )
				s[n++] = *p++;
			break;
		}
	s[n] = 0;
	return s + n;
}

/* Does what follows a space belong to the word before it: a dash, or a sign as the French set it? */
static int clings(uint32_t o)
{
	uint32_t c;
	while ((c = next(&o)) == ' ' && o < b.lim)
		;
	return peek(o) < '0' && (c == 0xbb || c - 0x2013 < 2 || c == '!' || c == '-' || c == '?' || c - ':' < 2);
}

/* A line that is being set: where it may end, and what stands there so far */
struct ends {
	struct cut good, part, any; /* after a word; a syllable; a letter */
	struct cut sound;           /* before the last one of the word */
	uint32_t last;              /* the character before */
	int word, alone;            /* letters of the word so far; characters since the space before it */
	int single;                 /* the word before was one letter, and goes with this one */
	int dash, room;
};

/* So wide is the character c at s, the end of a line. An accent takes no room over a letter, but it does alone. The last ones are remembered */
static APART int measured_at(char *s, uint32_t c, const struct font *f)
{
	static uint32_t known[32]; /* characters, each above its width, */
	static int font;           /* in this one */
	uint32_t *is = &known[c % 32];
	if (font != f->set + f->height)
		memset(known, 0, sizeof(known));
	font = f->set + f->height;
	if (*is >> 8 != c) {
		char was = *--s;
		*s = 'a';
		*is = c << 8 | (uint32_t)(g_width(f, s) - g_width(f, "a"));
		*s = was;
	}
	return *is & 255;
}

static WITHIN int width_at(char *s, uint32_t c, const struct font *f) { return c < 0x80 && f->gl ? f->gl[c - 32].adv + f->plus : measured_at(s, c, f); }

/* A space: the line may end before it, and the next one begins after all of them. But "a" and "I" go with what they belong to (s p a c e d words end
 * anywhere), and so does what clings to the word before */
static WITHIN void at_space(struct ends *e, struct cut here, uint32_t after)
{
	if (e->last != ' ') {
		e->single = !e->single && e->alone == 1 && e->good.n && e->word;
		if (e->last != 0xab && !clings(after) && !e->single)
			e->good = here;
	}
	e->alone = 0;
	if (e->good.n == here.n - (e->last == ' '))
		e->good.o = after;
}

/* The character c goes on with a word, and `then` comes next: may the line end before it? Between two letters that needs a dash. A syllable has three
 * letters at least, or the word is better left whole */
static WITHIN void in_word(struct ends *e, uint32_t c, uint32_t then, struct cut here)
{
	int both = letter(c) && letter(e->last);
	if ((wide(c) || wide(e->last)) && holds(c) < 1 && holds(e->last) >= 0)
		e->good = here;
	if (!both || here.w + e->dash <= e->room) {
		e->any = here;
		e->any.dash = (uint8_t)both;
	}
	if (both && e->word > 3 && letter(then) && vowel(c) && !vowel(e->last) && e->sound.w + e->dash <= e->room) {
		e->part = e->sound;
		e->part.dash = 1;
	}
}

/* Between two words without a space a line may also end: behind a dash, three points, and the signs in "up-to-date" and "and/or". But what closes a word may
 * not begin the next line, "1914/18" and "e-mail" stay whole, and a dash that begins a word stays with it */
static WITHIN int ends_behind(uint32_t c, uint32_t then, int before)
{
	return before > 1 && (c - 0x2013 < 2 || c == 0x2026 || c == '-' || c == '/') && ((then | 32) - 'a' < 26 || then - 0xc0 < 0x1f40);
}

/* The line is full. It ends after a word; or after a syllable, if it would be nearly empty else; or anywhere */
static WITHIN struct cut full_at(const struct ends *e, struct cut here, int heading)
{
	if (e->good.n ? !heading && e->good.w * 5 < e->room * 2 && e->part.n > e->good.n : e->part.w * 2 > e->room)
		return e->part;
	return e->good.n ? e->good : e->any.n ? e->any : here;
}

/* Sets one line of the text from *o, at most `room` wide; *o moves to where the next one begins. A heading is one line of the
 * file. Nothing but the text from *o on plays a part. Two bytes that nobody sees stand before the line: they tell g_text() to
 * write it in the direction of most of its letters. */
static void set_line(char *s, uint32_t *o, int room, const struct font *f, int heading)
{
	struct ends e = { .last = ' ', .dash = g_width(f, "-"), .room = room };
	struct cut now = { .o = *o }, here, word = now; /* after the character that is being looked at, before it, and where its word begins */
	int left = 0;
	b.torn = 0;
	s += 2;
	for (;;) {
		here = now;
		uint32_t c = next(&now.o);
		if (c == '\n' && b.wrap && !heading && joins(here.o))
			c = e.last == '-' || dense(e.last) ? 0x200b : ' ';
		b.over = !c || c == '\n' || here.o >= b.lim;
		if (b.over || (c == 0x2028 && here.n)) { /* the second: a new line, but no paragraph */
			e.good = here;
			e.good.n -= here.n && s[here.n - 1] == ' '; /* a space at the end does not count */
			e.good.o = b.over ? here.o : now.o;
			break;
		}
		if (c == NOTHING || c == 0x2028)
			continue;
		if (c == 0xad || c == 0x200b) { /* here a word may be broken, says the text */
			if (e.last != ' ' && (c != 0xad || now.w + e.dash <= room)) {
				e.good = now;
				e.good.dash = c == 0xad;
			}
			continue;
		}
		if (c == ' ') {
			at_space(&e, here, now.o);
			if (e.last == ' ')
				continue;
		}
		uint32_t o = now.o, then = next(&o);
		if (c == '_' && e.last != '_' && then != '_' && (!e.word || !letter(then))) /* _so_ was meant to be emphasized */
			continue;
		int n = (int)(put(s + here.n, c) - s), w = width_at(s + here.n, c, f);
		int within = together(e.last, c);
		if (c != ' ' && e.last != ' ' && w && !within) /* a last "ed" or "es" is no syllable in English: "explai-ned" would be read as something else */
			in_word(&e, c, c == 'e' && (then == 'd' || then == 's') && !letter(peek(o)) ? 0 : then, here);
		now.n = (uint8_t)n, now.w += (uint16_t)w;
		if (c == ' ')
			word = now;
		else if (c - 0x620 < 0xe0) /* Arabic letters look different at the beginning, in the middle and at the end: the word is measured as a whole */
			now.w = (uint16_t)(word.w + g_part(f, s + word.n, s + n));
		if (c != ' ' && (now.w > room || n > LINE - 8)) {
			e.good = full_at(&e, here, heading);
			b.torn = e.good.dash;
			break;
		}
		if (!w)
			continue;
		if (ends_behind(c, then, e.alone))
			e.good = now;
		int is = letter(c);
		left += c - 0x590 < 0x370 || c - 0xfb1d < 0x3e0 ? 1 : -is;
		e.alone += c != ' ';
		e.word = is ? e.word + 1 : 0;
		if (!within)
			e.sound = here;
		e.last = c;
	}
	*o = e.good.o;
	s[e.good.n] = '-';
	s[e.good.n + e.good.dash] = 0;
	s[-2] = (char)(left > 0 ? 0xd6 : 0xcd); /* U+0591 or U+034F */
	s[-1] = (char)(left > 0 ? 0x91 : 0x8f);
}

/* ---------- a page ---------- */

/* Kinds of paragraphs: 1 to 6 are headings, up to 2 those of chapters. QUIET: all but the first on a title page. PART, RULE and
 * QUIET (k & 3 is 3) need no text below them. NUMBER: "Chapter 1", as the name of the chapter is below it. */
enum { TEXT, CHAPTER, SECTION, PART, AUTHOR, RULE = 7, QUIET = 11, NUMBER };

#define TOP 2
#define BOTTOM 146 /* below is the foot, with the number of the page */
#define SHORT 65 /* a page that ends above this, after three lines, looks empty */
#define MOST 11 /* lines, and one that says that there are no more: its y is 0 */
#define CHAPTERS 512
#define FINER 0x80000000u

struct row { uint8_t in, y, kind, set; uint16_t first; }; /* in: indented so far; set: in this font; first: beside this letter, two lines high */
static struct row page[MOST], draft[MOST]; /* what is on show; what is set only to know where it ends, */
static char texts[MOST - 1][LINE], none[LINE]; /* so its words are of no use */
static uint32_t chap[CHAPTERS]; /* where chapters begin. FINER: a section */

enum { TYPE, LOOK, SPEED }; /* like[] */
_Static_assert(SPEED == TASTES - 1, "books.h");
static struct book_record book;

/* ---------- its letters ---------- */

/* What a page is set in: three fonts in one file, as large as the reader likes it, and what belongs to them: from line to line, the large first letters */
static union { struct typefaces has; uint8_t file[TYPEFACE_MOST]; } face;
static struct font fonts[FACES];
static int line_of(int set) { return face.has.is[set].line; }

static int size(void) { return book.h.like[TYPE] % TYPES; }
static int serif(void) { return book.h.like[TYPE] < TYPES; } /* else it is in the letters of the player */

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
	if (first == 0x7b2c && numbered && last - 0x3001 > 1) /* not at the end of a sentence */
		return CHAPTER;
	int more = line(&p, &in, &word);
	if (lines > 1 && (!more || (more < 64 && !line(&p, &in, &word)))) {
		for (int i = 0; chapter_words[i]; i += 4)
			if (!memcmp(chapter_words + i, head, 4) && (i < CHAPTER_WORDS || sentence < 1))
				return CHAPTER;
		if (big && !low && lines > 2)
			return n < 9 ? CHAPTER : SECTION;
	}
	return after && !more && (lines < 2 || !(last < 0x80 && strchr(".,;:!?", (int)last))) ? PART : TEXT;
}

/* Too many: only the greater ones, and then every second */
static LATER int thin_out(void)
{
	b.chaps = 0;
	for (int i = 0; i < CHAPTERS; i++)
		if (b.coarse ? i & 1 : !(chap[i] & FINER))
			chap[b.chaps++] = chap[i];
	return b.coarse = 1;
}

static void chapter(uint32_t o, int level)
{
	if (b.chaps && o <= (chap[b.chaps - 1] & ~FINER)) /* known from the last time, when the letters had another size */
		return;
	if (b.chaps == CHAPTERS)
		apart(IN_LISTS, thin_out);
	if (b.chaps < CHAPTERS && (level == 1 || !b.coarse))
		chap[b.chaps++] = o | (level > 1 ? FINER : 0);
}

/* So many lines a heading takes in a field so wide. Many, if one of them would end within a word */
static APART int takes(uint32_t o, int room, int set)
{
	int n = 0;
	do {
		set_line(none, &o, room, &fonts[set], 1);
		n += b.torn ? 9 : 1;
	} while (!b.over && n < 9);
	return n;
}

/* The page that is being set, */
struct sheet {
	struct row *first, *next; /* its lines, and where the next one goes */
	uint32_t o;               /* in the text: what comes next */
	uint32_t end;             /* of the title page; 0 = this is none */
	int y;
	int after;                /* the kind of the paragraph before */
	int text;                 /* lines of it since the last heading, and one more if there are some before that */
	struct row *number;       /* where the last heading begins, or the number that belongs to it, */
	uint32_t number_at;       /* also in the text */
	int title, down;          /* it may be one; SURE: what is on it is set again, this far down */
};
enum { MAYBE = 1, SURE };

/* and a paragraph of it, or what the page before had no room for */
struct paragraph {
	uint32_t p;               /* in the text: its next line */
	int set;                  /* its font */
	int kind, as;             /* what it is, and what scene() is to take it for */
	int lines, last;          /* so many line feeds were before it; it is all there is, as "The End" */
	int step, gap;            /* from line to line; above the first */
	int room, indent, beside; /* how wide its lines are; by how much less so many of them */
	uint32_t large;           /* its first letter, if that is a large one */
};

/* A few lines before the first chapter are a page of their own; and so are title and author if what follows has no room below them.
 * Returns 0 if the page ends here. */
static int front(struct sheet *s, struct paragraph *q)
{
	if (s->title == SURE) {
		if (s->o == s->end)
			return 0;
		if (q->kind != RULE)
			q->kind = s->o == b.t0 ? CHAPTER : QUIET;
	} else if (s->title && s->o != b.t0 && (q->kind ? q->kind < PART && s->text < 5 && !q->last : s->after == AUTHOR && !s->text)) {
		s->end = s->o;
		s->down = (BOTTOM - s->y) * 3 / 8;
		return !q->kind;
	}
	return 1;
}

/* A chapter begins on a page of its own, a little lower; and so does what is smaller, if the page before is not nearly empty then. But no page has only
 * "The End" on it. Returns 0 if it has to be the next one */
static int chapter_begins(struct sheet *s, struct paragraph *q)
{
	int ends = s->text && s->after % RULE == 0; /* the one before; else there is another heading in between */
	if (!q->last && (s->y > SHORT || (ends && q->kind == CHAPTER)) && (ends || (!s->text && !b.marks && q->lines > 2)))
		return 0;
	if (ends)
		q->gap = 16;
	if (s->y <= TOP) {
		s->y += s->title ? 6 : 12; /* a long title needs the room, for the author belongs to it */
		q->gap = 0;
		b.begins = !q->last && s->title != SURE;
	}
	if (b.gather && (b.marks || !s->after))
		chapter(q->p, q->kind);
	return 1;
}

/* The name of the chapter is what counts, and not the number above it: that is as small as the text, and needs less room than large letters did. If it is so
 * long that it got smaller letters, it keeps them: in others its lines would have no room */
static void chapter_named(struct sheet *s, struct paragraph *q)
{
	int set = s->next[-1].set & FACE_LONG; /* else FACE_TEXT */
	s->y += line_of(set) - line_of(s->next[-1].set);
	for (struct row *r = s->number; r < s->next; r++)
		r->kind = NUMBER, r->set = (uint8_t)set;
	q->as = CHAPTER;
	q->gap = 0;
}

/* All its lines are on one page, and two lines of text below them: if it has no room here, it goes to the next page, and its number with it. But if there is
 * nothing above it, it is longer than a page */
static int heading(struct sheet *s, struct paragraph *q)
{
	int named = q->kind == PART && s->after && s->after < PART, n = 1;
	int below = (q->kind & 3) == 3 || q->last || (s->title && q->kind == AUTHOR) ? 0 : 45; /* on a title page nothing has to follow him */
	q->as = q->kind;
	s->text = s->text > 0;
	if (q->kind < PART && !chapter_begins(s, q))
		return 0;
	if (named) {
		chapter_named(s, q);
	} else {
		s->number = s->next;
		s->number_at = s->o;
	}
	q->set = q->kind < PART || named ? FACE_HEADING : FACE_TEXT;
	if (q->kind != RULE) { /* its lines are of one length, nearly, and not a long one and a word */
		n = takes(q->p, q->room = HEADING, q->set);
		if (q->set == FACE_HEADING && n > (s->o == b.t0 ? 4 : 6)) { /* a long title, or more than a page, or a word that has no room in a line */
			q->set = FACE_LONG;
			n = takes(q->p, q->room, q->set);
		}
		while (n > 1 && n < 9 && takes(q->p, q->room - 5, q->set) == n)
			q->room -= 5;
	}
	q->step = line_of(q->set);
	if (s->number == s->first || s->y + q->gap + (n - 1) * q->step + fonts[q->set].height + below <= BOTTOM)
		return 1;
	s->next = s->number;
	s->o = s->number_at;
	return 0;
}

/* What the page before had no room for: if that is a heading, the rest of it looks like one, too */
#define LONGEST 200 /* bytes */
static WITHIN void goes_on(struct paragraph *q)
{
	uint32_t p = back(q->p, LONGEST);
	if (!b.marks || q->p - p >= LONGEST || peek(p) != '#' || !(q->kind = kind(&p, 0, 0)))
		return;
	q->as = q->kind == PART ? CHAPTER : q->kind; /* the name of one */
	q->set = q->as < PART ? FACE_LONG : FACE_TEXT;
	q->step = line_of(q->set);
	q->room = HEADING;
}

/* The chapter itself begins as in print, with a letter two lines high; if that is a capital one, and there are three lines. Fewer may be the first one
 * of a list, as that of the chapters */
static void opening(struct paragraph *q)
{
	uint32_t p = q->p, c = next(&p), end_of = p;
	int indent = typeface_beside(&face, c);
	if (!indent)
		return;
	indent += peek(p) == ' ' ? 3 : 0;
	for (int i = 0; i < 2; i++) {
		set_line(none, &end_of, WIDE - indent, &fonts[q->set], 0);
		if (b.over)
			return;
	}
	q->large = c;
	q->p = p;
	q->indent = indent;
	q->beside = 2;
}

/* What the paragraph at q->p is, `in` spaces behind its margin, and how it stands on the page. Returns 0 if it does not stand on this one */
static int paragraph_begins(struct sheet *s, struct paragraph *q, int in)
{
	q->kind = kind(&q->p, s->o == b.t0 ? 9 : q->lines, (s->after + 1) & 2); /* the last: right after a chapter */
	q->last = b.t1 - q->p < 40;
	if (!front(s, q))
		return 0;
	if (q->kind || q->lines > 1 + b.spaced)
		q->gap = q->step / 2;
	else if (s->after)
		q->gap = s->after == SECTION ? 2 : 7; /* a number in a chapter belongs to what it begins, and not to the name above it */
	else if ((in || q->lines > 1 || !b.spaced) && peek(q->p) != 0x2022) /* but the points of a list are all alike */
		q->indent = 10;
	if (q->kind)
		return heading(s, q);
	if (b.begins && !s->text && s->y + q->gap + q->step + fonts[q->set].height <= BOTTOM)
		opening(q);
	return 1;
}

/* Puts its lines on the page. Returns 0 if that has no room for all of them */
static int set_lines(struct sheet *s, struct paragraph *q)
{
	do {
		if (s->y <= TOP)
			q->gap = 0;
		if (s->y + q->gap + fonts[q->set].height > BOTTOM - (s->text > 1 ? b.less * line_of(FACE_TEXT) : 0))
			return 0;
		char *words = s->first == page ? texts[s->next - page] : none;
		set_line(words, &q->p, q->room - q->indent, &fonts[q->set], q->kind);
		if (q->kind == RULE)
			strcpy(words, "* * *");
		s->y += q->gap;
		*s->next++ = (struct row){ (uint8_t)q->indent, (uint8_t)s->y, (uint8_t)q->as, (uint8_t)q->set, (uint16_t)q->large };
		s->y += q->step;
		s->text += !q->kind;
		s->o = q->p;
		q->gap = 0;
		q->large = 0;
		if (--q->beside < 1)
			q->indent = 0;
	} while (!b.over);
	return 1;
}

/* One paragraph after the other, from s->o on and from this row of the display. Returns 0 if there was no room for all of them */
static int fill(struct sheet *s, uint32_t o, int y)
{
	s->next = s->number = s->first; /* the page may begin with the rest of one */
	s->o = o;
	s->y = y;
	s->after = s->text = b.begins = 0;
	while (s->o < b.lim) {
		struct paragraph q = { .p = s->o, .step = line_of(FACE_TEXT), .room = WIDE };
		uint32_t p = s->o;
		if (p == b.t0 || next(&p) == '\n') {
			int in;
			q.p = skip(s->o, &q.lines, &in);
			if (q.p >= b.lim)
				break;
			if (!paragraph_begins(s, &q, in))
				return 0;
		} else {
			goes_on(&q);
		}
		if (!set_lines(s, &q))
			return 0;
		s->after = q.kind;
	}
	return 1;
}

/* Sets the page that begins at o, and returns where the next one does. What comes before it plays no part, or a page would not
 * be the same each time. */
static uint32_t set_page(uint32_t o, struct row *r)
{
	struct sheet s = { .first = r, .title = o == b.t0 };
	int all = fill(&s, o, TOP);
	if (!all && s.end) {
		s.title = SURE;
		all = fill(&s, o, s.down);
	}
	b.room = all ? (uint8_t)((BOTTOM - s.y) / line_of(FACE_TEXT)) : 0;
	s.next->y = 0;
	wdt_feed();
	return all ? b.lim : s.o;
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
	uint32_t n = s->count++, room = b.room, others = n - s->begun, first = s->first, empty = (uint32_t)((BOTTOM - SHORT) / line_of(FACE_TEXT));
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
	} else if (first == s->stop || room < empty) {
		return;
	} else if (n > s->stop) {
		s->first++;
	} else if (s->less + 1 < empty) { /* else one of those that leave some would be nearly empty itself */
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
	book.pages = before(b.counted) * TYPES + (uint32_t)size();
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

static uint8_t unread; /* the storage has failed: something in the list of places is not known */

/* What a record knows of the book is taken over; one in memory (!filed) is shorter. If the file has been changed since, its places are about the same */
static LOADED void take_over(const struct head *r, uint32_t filed)
{
	memcpy(&book.h.place, &r->place, (filed ? sizeof(book) : sizeof(struct few)) - offsetof(struct head, place));
	book.h.n = r->n > MARKS ? 0 : r->n;
	if (r->size == book.h.size)
		return;
	book.pages = 0;
	for (uint32_t *o = &book.h.place; o < book.mark + book.h.n; o++)
		*o = (uint32_t)((float)*o * ((float)book.h.size / (float)r->size));
}

#define AT_ONCE (sizeof(buf) / sizeof(struct book_record))

/* Looks through all records, in the file or in memory. Returns where the next one of this book goes; fresh: it is taken over; again: if the storage fails, all
 * of it is read once more, so nobody waits for the rest */
static LOADED uint32_t look_up(uint32_t filed, int fresh, int again)
{
	uint32_t least = ~0u, own = 0, pair = 0, sector = 0, pace = 0;
	UINT n = 0;
	for (uint32_t i = 0; i < (filed ? RECORDS : KEPT); i++) {
		const struct book_record *on_disk = (const void *)buf;
		const struct head *r = filed ? &on_disk[i % AT_ONCE].h : &books_kept.book[i].h;
		if (filed && i % AT_ONCE == 0) {
			b.got = 0;
			player_fill();
			f_lseek(&places, i * 512);
			unread |= f_read(&places, buf, sizeof(buf), &n) != FR_OK;
			if (unread && again)
				break;
		}
		uint32_t turn = !filed || (n == sizeof(buf) && on_disk[i % AT_ONCE].sum == sum(&on_disk[i % AT_ONCE])) ? r->turn : 0;
		if (turn > book.h.turn) {
			book.h.turn = turn;
			if (filed && fresh) {
				memcpy(book.h.like, r->like, TASTES);
				pace = on_disk[i % AT_ONCE].pace;
			}
		}
		if (turn > own && r->name == book.h.name && (r->dir == book.h.dir || r->size == book.h.size)) {
			own = turn;
			sector = i ^ filed;
			if (fresh)
				take_over(r, filed);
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
	if (!book.pace) /* a book that is new: as the last one */
		book.pace = pace;
	return sector;
}

/* 1 = the file is there and open. A new one gets its full size at once, so nothing but its records changes later. That is written in many
 * places, and for all together some cards need longer than the sound in memory lasts. */
static LOADED int places_open(const char *path, int make)
{
	player_fill();
	FRESULT r = f_open(&places, path, make ? FA_READ | FA_WRITE | FA_OPEN_ALWAYS : can_write(store_of(path)) ? FA_READ | FA_WRITE : FA_READ);
	unread = r == FR_DISK_ERR || r == FR_NOT_READY;
	if (r != FR_OK)
		return 0;
	if (f_size(&places) >= RECORDS * 512)
		return 1;
	if (make) {
		FATFS *fs = places.obj.fs;
		song_first(fs);
		if (fs->last_clst < fs->n_fatent - 256)
			fs->last_clst |= 127; /* so all its clusters are in one sector of the table: FatFs writes that anew whenever it goes on to another */
		if (f_lseek(&places, RECORDS * 512) == FR_OK && f_tell(&places) == RECORDS * 512) {
			song_first(fs);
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

/* What this file knows of the book. If the storage has failed, all of it once more, or the place would be lost; and after any failure files have to be
 * opened again. 0 = it is not there */
static LOADED int known_by(const char *path, int make, int fresh)
{
	char from[sizeof("1:" BOOK_PLACES)];
	int is, tries = 3;
	if (!path || !HAS(store_of(path)))
		return 0;
	strcpy(from, path); /* own_file() may be asked for another one meanwhile */
	do {
		is = places_open(from, make);
		if (is)
			b.next = look_up(1, fresh, tries > 1);
	} while (unread && --tries);
	return is;
}

/* A new file takes a while. So there is none before the first save, which waits for a good moment. If the player has no room for it, a card may have.
 * fresh: 1 = the book has just been opened; SEEK = it has not, but only a file that is there already will do */
#define SEEK 2
static LOADED void recall(int fresh)
{
	b.filed = known_by(own_file(BOOK_PLACES), !fresh, fresh & 1) || (can_write(OWN) && known_by(BOOK_PLACES, !fresh, fresh & 1));
	b.rev = store_rev - (uint32_t)(fresh && !b.filed);
	b.next_kept = look_up(0, fresh & 1, 0); /* what is found here is newer */
}

/* The file is not closed afterwards: then its entry in the folder would be written, too, though nothing in it has changed. But
 * where two records share a sector it would stay in memory. */
static LOADED int written(void)
{
	UINT done;
	return f_lseek(&places, b.next * 512) == FR_OK && f_write(&places, &book, 512, &done) == FR_OK && done == 512 && f_unload(places.obj.fs) == FR_OK;
}

static LOADED int saves(void)
{
	int large = b.calm;
	for (int i = 0; i < 100 && !well_fed(); i++) /* the book is closed: there will be no better moment */
		delay(1);
	b.unsaved = 0;
	memcpy(books_kept.like, book.h.like, TASTES);
	if (b.rev != store_rev)
		recall(large);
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
			return 1;
		}
		recall(large); /* after any failure files have to be opened again */
	}
	uint8_t n = book.h.n;
	book.h.turn++;
	if (n > FEW)
		book.h.n = FEW;
	memcpy(&books_kept.book[b.next_kept], &book, sizeof(struct few));
	book.h.n = n;
	b.unsaved = b.rev != store_rev;
	b.homeless = !b.unsaved;
	return 1;
}

/* ---------- on the screen ---------- */

/* What a page looks like: as if it was printed, on paper or on something darker, or in the colors of the player. All between the paper and the ink is mixed
 * of both. shade: paper on which a shadow lies, for what is chosen in a list; red: what was red in the books of old, the first letter and the ribbon. */
#define TINT(p, q, k) ((p) + ((q) - (p)) * (k) / 16)
#define BLEND(k, r, g, b, r1, g1, b1) RGB(TINT(r, r1, k), TINT(g, g1, k), TINT(b, b1, k))
#define COLOURS(name, paper, ink, shade, red) { name, BLEND(0, paper, ink), BLEND(2, paper, ink), BLEND(16, paper, ink), BLEND(12, paper, ink), \
	BLEND(16, paper, ink), shade, BLEND(16, paper, ink), BLEND(4, paper, ink), red, BLEND(0, paper, ink), red }
#define RGB3(...) __VA_ARGS__
enum { PAPER, PLAYER = 6 }; /* like[LOOK]: the first one, and that of the player. What somebody has chosen once stays what it is */
static const struct theme looks[PLAYER] LATER_CONST = {
	COLOURS("Paper", RGB3(0xf5, 0xee, 0xdf), RGB3(0x23, 0x1d, 0x18), RGB(0xe6, 0xd9, 0xbf), RGB(0x80, 0x22, 0x1c)),
	COLOURS("Night", RGB3(0x00, 0x00, 0x00), RGB3(0xb8, 0xb0, 0xa4), RGB(0x2a, 0x23, 0x1c), RGB(0xc8, 0x90, 0x48)),
	COLOURS("Dusk", RGB3(0x1c, 0x22, 0x30), RGB3(0xc8, 0xcc, 0xd6), RGB(0x2e, 0x38, 0x4e), RGB(0x7e, 0xa6, 0xe0)),
	COLOURS("White", RGB3(0xff, 0xff, 0xff), RGB3(0x10, 0x10, 0x14), RGB(0xe0, 0xe0, 0xe6), RGB(0x98, 0x1c, 0x1c)),
	COLOURS("Sepia", RGB3(0xec, 0xdc, 0xbc), RGB3(0x44, 0x30, 0x1c), RGB(0xd8, 0xc4, 0x9c), RGB(0x96, 0x38, 0x14)),
	COLOURS("Mint", RGB3(0xcf, 0xe3, 0xc8), RGB3(0x1f, 0x33, 0x22), RGB(0xb4, 0xd0, 0xac), RGB(0x24, 0x6c, 0x30)),
};
static const uint8_t secs[] = { 0, 6, 8, 10, 12, 15, 20, 30 }; /* for a full page */
static const uint8_t many[TASTES] = { TYPES * FONTS, PLAYER + 1, sizeof(secs) }; /* what there is to choose from */

static struct theme look;                                          /* the one of these that is chosen */
static int printed(void) { return book.h.like[LOOK] < PLAYER; }
static LATER int dress(void)
{
	static char name[8];
	if (printed()) {
		look = looks[book.h.like[LOOK]];
		look.name = strcpy(name, look.name);
	}
	return 1;
}

/* The letters of the pages, and their colours */
static LATER int set_fonts(void)
{
	static const uint8_t lines[TYPES][FACES] LATER_CONST = { { 15, 18, 15 }, { 19, 18, 15 }, { 14, 18, 15 } };
	if (!b.serif)
		memset(&face, 0, sizeof(face));
	for (int i = 0; i < FACES; i++) {
		fonts[i] = b.serif ? typeface(&face, i) : i == FACE_HEADING || (i == FACE_TEXT && size() == LARGE) ? f_bold : f_body;
		if (!b.serif)
			face.has.is[i].line = lines[size()][i];
	}
	return dress();
}

/* Reads the letters, by way of strip, for the storage does not reach the variables of a program. If they cannot be read it takes those of the player.
 * 0 = the part that sets all this cannot be read, either */
static int take_face(void)
{
	static char name[] = "NOCBFNT0FNT";
	name[7] = (char)('0' + size());
	b.serif = serif() && load(name, strip, sizeof(face));
	if (b.serif)
		memcpy(&face, strip, sizeof(face));
	return apart(IN_LISTS, set_fonts);
}

enum { M_GOTO, M_CHAPTERS, M_MARKS, M_FONT, M_SIZE, M_LOOK, M_TURN, M_LIGHT, M_DELETE, M_ALL };
static const struct icon drawn_here = { 0, 0, 0 }; /* scene_list() */
static const struct { const struct icon *icon; char name[12]; } menu[M_ALL] LATER_CONST = {
	{ &s_find, "Go to" }, { &s_book, "Chapters" }, { &drawn_here, "Bookmarks" },
	{ &drawn_here, "Font" }, { &drawn_here, "Size" }, { &s_theme, "Colors" }, { &s_clock, "Auto turn" }, { &s_sun, "Brightness" }, { &s_bin, "Delete" } };
static struct item { const struct icon *icon; char name[96], value[40]; } item[ROWS]; /* the rows of a list in sight; or the lines of a panel over the page */
static char chosen[2 * LINE]; /* of the chosen row all of its name, for that moves along if it has no room, */
static char above[TR_ROOM]; /* and what the list is called */

static const struct theme *theme(void) { return printed() ? &look : ui_theme(theme_idx); }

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

static void put_part(char *s, int percent) { tr_num(s, "_%", (uint32_t)percent); }

/* The number at *s, also a Roman one; *s moves on to what follows it. 0: there is none */
static LATER int number(const char **s)
{
	static const char roman[] LATER_CONST = "IVXLCDM";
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
static LATER void chapter_name(char *s, uint32_t o, int finer)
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
		own |= !memcmp(chapter_words + i, head, 4);
	if (own) { /* "Chapter 1", and "1. Kapitel", too */
		while (*t && *t++ != ' ')
			;
		if (!n)
			n = number(&t);
	}
	if (n && (*t ? own : part)) {
		num_str(digits, (uint32_t)n);
		strcpy(strchr(digits, 0), " ");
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

/* One of our own texts, in the language of the player. Those that are loaded with this are only there as long as it is, and tr() does not know them */
static LATER void put_own(char *to, const char *s) { strcpy(to, tr_copy(s)); }

/* What stands at the right edge of an entry of the menu */
static LATER void menu_value(char *to, int e)
{
	static const char types[TYPES][7] LATER_CONST = { "Medium", "Large", "Small" }, fonts_of[FONTS][6] LATER_CONST = { "Serif", "Sans" };
	if (e == M_GOTO)
		put_part(to, part_of(b.to));
	else if (e == M_CHAPTERS || e == M_MARKS || e == M_LIGHT)
		num_str(to, (uint32_t)(e == M_CHAPTERS ? b.chaps : e == M_MARKS ? book.h.n : set.backlight));
	else if (e == M_TURN && book.h.like[SPEED])
		tr_num(to, "_ s", secs[book.h.like[SPEED]]);
	else if (e != M_DELETE)
		put_own(to, e == M_FONT ? fonts_of[!serif()] : e == M_SIZE ? types[size()] : e == M_TURN ? WORD("Off") : printed() ? T->name : WORD("Player"));
}

/* A chapter or a bookmark: by the words that stand there in the book */
static LATER void place_row(char *name, char *value, int e)
{
	int lines, in, k = CHAPTER, finer = b.mode == CHAPS && chap[e] & FINER;
	uint32_t o = leads(e);
	b.lim = o + sizeof(buf);
	o = skip(o, &lines, &in);
	if (b.mode == SAVED) {
		put_part(value, part_of(o));
		k = kind(&o, lines, 0);
		finer = k == SECTION;
		if (k == RULE)
			o = skip(o, &lines, &in);
	}
	if (e > book.h.n && b.mode == SAVED)
		put_own(name, WORD("Back to"));
	else if (k == CHAPTER || k == SECTION)
		chapter_name(name, o, finer);
	else
		set_line(name, &o, 400, &f_body, 0);
}

/* What is to be read in row e of the list on show: what it does, or what stands there in the book */
static LATER void row_says(struct item *t, int e)
{
	t->icon = 0;
	*chosen = *t->value = 0;
	if (e >= entries())
		return;
	if (b.mode == MENU) {
		put_own(chosen, menu[e].name);
		t->icon = menu[e].icon;
		menu_value(t->value, e);
	} else if (b.mode == SAVED && !e) {
		put_own(chosen, marked() < 0 ? WORD("Mark this page") : WORD("Delete this mark"));
	} else {
		place_row(chosen, t->value, e);
	}
}

static LATER void take_row(int e)
{
	struct item *t = &item[e - b.top];
	row_says(t, e);
	size_t n = strlen(chosen);
	if (n >= sizeof(t->name)) /* more than there is room for on the display */
		for (n = sizeof(t->name) - 1; (chosen[n] & 0xc0) == 0x80; n--)
			;
	memcpy(t->name, chosen, n);
	t->name[n] = 0;
}

/* All rows in sight, the chosen one last */
static LATER void rows(void)
{
	if (b.mode == MENU)
		book_name(above, sizeof(above), file_name);
	else
		put_own(above, menu[b.menu_sel].name);
	for (int i = 1; i <= ROWS; i++)
		take_row(b.top + (b.sel - b.top + i) % ROWS);
}

/* Minutes to the end of the chapter, at this reader's pace. 0: it is not known yet where that is, or this is the title page */
static LATER int minutes(void)
{
	static const uint8_t full[TYPES] LATER_CONST = PAGE_LINES;
	uint32_t end = b.all ? b.t1 : 0;
	for (int i = b.chaps; i-- && (chap[i] & ~FINER) >= b.to; )
		end = chap[i] & ~FINER;
	if (!end || b.counted <= b.in_segment || b.in_segment >= COUNTED || page->y > TOP + 14)
		return 0;
	float n = (float)(end - b.from) * (float)pages[b.in_segment] / (float)(seg.to - seg.from) * (float)(book.pace * full[size()]) / 60000;
	return n < 99 ? (int)n + 1 : 0; /* nobody waits for the end of a longer one */
}

/* The three lines of the panel over a page: that the place can't be written down, or how far one is */
static LATER void panel_lines(void)
{
	char *first = item[0].name, *second = item[1].name, *third = item[2].name;
	uint32_t n = page_number();
	if (b.panel == NOWHERE) {
		put_own(first, no_save(own_file(BOOK_PLACES)));
		put_own(second, WORD("Your page is kept"));
		put_own(third, WORD("until you switch off"));
		return;
	}
	*second = *third = 0;
	put_part(first, b.percent);
	if (n)
		tr_num(second, b.all ? "Page _ of _" : "Page _", n);
	if (n && b.all)
		tr_num(second, second, before(b.counted));
	n = b.mode == GOTO ? (uint32_t)minutes() : 0;
	if (n)
		tr_num(third, "Chapter: _ min left", n);
}

/* All that the screen needs besides the page */
static LATER int words(void)
{
	if (b.mode >= MENU)
		rows();
	else
		panel_lines();
	return 1;
}

static void say(int y, const char *s) { ui_center(y, &f_body, s, T->text); }

/* The sign of a bookmark: in the margin of its page, and in the menu */
static void ribbon(int x, int y, uint16_t c)
{
	for (int i = 0; i < 5; i++)
		g_rect(x + i, y, 1, i == 2 ? 10 : i & 1 ? 11 : 12, c);
}

static void scene_list(void)
{
	int was = ui_scroll, y = ROW_Y0 + (b.sel - b.top) * ROW_H - b.glide;
	if (!printed())
		style_waves();
	ui_status(above, T->dim);
	if (!entries())
		say(60, b.all ? "This book has none" : "Searching");
	ui_scroll = b.scrolled;
	for (int s = 0; s < 2 && entries(); s++) { /* the highlight on its way changes the colour of just what it covers */
		if (s) {
			if (printed()) /* no light on paper */
				g_rrect(3, y, 122, 21, 6, T->sel);
			else
				ui_mark(y);
			g_only(0, y, LCD_W, 21);
		}
		uint16_t c = s ? T->sel_text : T->accent;
		for (int i = 0; i < ROWS && item[i].name[0]; i++) {
			int e = b.mode == MENU ? b.top + i : M_ALL, row = ROW_Y0 + i * ROW_H;
			ui_row(row, item[i].icon, b.top + i == b.sel ? chosen : item[i].name, item[i].value, s);
			if (e == M_MARKS)
				ribbon(15, row + 5, c);
			if (e == M_FONT || e == M_SIZE)
				g_text(e == M_FONT ? &fonts[FACE_HEADING] : &f_bold, 12, row + 2, "A", c);
		}
	}
	g_only(0, 0, LCD_W, LCD_H);
	ui_scroll = was;
	scroll_bar(b.top, ROWS, entries());
	if (b.mode == SAVED && !book.h.n)
		ui_below(entries(), &i_book, "You find your marked pages here", 0, 0);
}

/* The panel begins below 7 lines of the page, or 6 where the signs of two buttons are under it. */
#define PANEL 110
#define GOTO_PANEL 79
#define MENU_Y (KEY_Y - 2)
#define FOOT 156 /* below the figures of its number, */
#define FIGURES 0xe010 /* which are small ones if the typeface could be read */
static void scene_panel(int y)
{
	int told = b.panel == NOWHERE, bar = y + 38;
	if (b.mode == GOTO) {
		FIT_BOTH(&f_body, "Cancel", "Read", 78);
		ui_button(3, KEY_Y, &k_back, "Cancel");
		ui_button(-3, KEY_Y, &k_play, "Read");
		bar += 15;
	}
	for (int i = 0; i < 3; i++)
		ui_center(y + 2 + i * 15 + !!i, i || told ? &f_body : &f_bold, item[i].name, told ? T->accent : i == 2 ? T->dim : T->text);
	if (told) { /* it must not look like the text of the book */
		g_rect(14, y + 1, 100, 1, T->line);
		return;
	}
	g_rrect(14, bar, 100, 4, 2, T->line);
	g_rrect(14, bar, b.percent, 4, 2, T->accent);
}

static void scene_row(const struct row *r, const char *s, int y)
{
	const struct font *f = &fonts[r->set];
	int w = g_width(f, s), x = r->kind ? (LCD_W - w) / 2 : g_leftward(s) ? LCD_W - LEFT - r->in - w : LEFT + r->in;
	g_text(f, x, y, s, r->kind == TEXT && b.mode == READ ? T->text : r->kind % RULE == 0 || r->kind >= QUIET ? T->dim : T->accent);
}

static uint16_t red(void) { return printed() ? T->glow : T->accent; }

/* The letter that a chapter begins with, on the page on show: how large, how high above the line that it stands on, how far from the margin */
static struct { uint8_t w, h, up; int8_t left; uint8_t bits[252]; } initial; /* who unpacks it reads some bytes ahead */

/* Those of each alphabet are in a file, Latin, Greek or Cyrillic: first how many, then for each the letter and where it is */
static void take_large(void)
{
	static char name[] = "NOCBCAP0FNT";
	const struct row *r = page;
	while (r->y && !r->first)
		r++;
	initial.w = 0;
	name[7] = (char)('0' + size() + TYPES * ((r->first >= 0x370) + (r->first >= 0x400)));
	if (!r->y || !load(name, strip, sizeof(strip)))
		return;
	for (int i = strip[0]; i; i--)
		if (strip[2 * i - 1] == r->first)
			memcpy(&initial, (const uint8_t *)strip + strip[2 * i], sizeof(initial));
}

/* y: of the first of its two lines. It stands on the second one */
static void scene_large(const struct row *r, int y)
{
	uint16_t c = b.mode == READ ? red() : T->dim;
	char s[8];
	if (initial.w) {
		g_packed(initial.bits, LEFT + initial.left, y + line_of(FACE_TEXT) + fonts[FACE_TEXT].base - initial.up, initial.w, initial.h, c);
	} else { /* it can't be read: no letter is lost */
		put(s, r->first);
		g_text(&fonts[FACE_HEADING], LEFT, y, s, c);
	}
}

/* At the foot: the number of the page, and a line that shows how far one has read */
static void scene_foot(void)
{
	uint16_t quiet = g_mix(T->bg, T->text, 9);
	if (b.known) {
		char s[36] = "", number[12], *to = s;
		uint32_t zero = face.has.list ? FIGURES : '0';
		num_str(number, page_number());
		for (const char *n = number; *n; n++)
			to = put(to, zero + (uint32_t)*n - '0');
		ui_center(FOOT - fonts[FACE_TEXT].base, &fonts[FACE_TEXT], s, quiet);
	}
	g_rect(LEFT, 158, WIDE, 1, T->line);
	g_rect(LEFT, 158, part_of(b.to) * WIDE / 100, 1, quiet);
	g_rect(LEFT, 157, b.gone, 1, quiet);
}

#include "paper.h"

static void scene(void)
{
	if (b.mode >= MENU) {
		scene_list();
		return;
	}
	int panel = b.mode == GOTO || b.panel, up = 0, low = b.mode == GOTO ? GOTO_PANEL : panel ? PANEL : BOTTOM;
	const struct row *r = page;
	if (printed())
		scene_fold();
	if (b.broken || !r->y) {
		say(62, b.broken ? "Can't read it" : "This page is empty");
		if (b.broken)
			say(80, "Try the next page");
	}
	if (b.mode == GOTO && r->y > TOP + 14) { /* a title page has the middle of what is left */
		while (r[1].y && r[1].y - page->y < low - fonts[FACE_HEADING].height)
			r++;
		up = (page->y + r->y + fonts[FACE_HEADING].height - low) / 2;
	}
	for (r = page; r->y && !b.broken; r++) {
		int y = r->y - up, h = fonts[r->set].height;
		if (y + h <= low && g_hit(y - 3, h + 6))
			scene_row(r, texts[r - page], y);
		if (r->first && r[1].y - up + h <= low)
			scene_large(r, y);
	}
	if (marked() >= 0)
		ribbon(LCD_W - 6, 0, red());
	if (panel)
		scene_panel(low);
	else if (b.from == b.t0 && r > page && r[-1].y < MENU_Y - 22) /* a title page has room for it, and needs no number */
		ui_button(0, MENU_Y, &k_play, "Menu");
	else
		scene_foot();
}

/* Draws everything anew, or begins to turn the leaf */
static void redraw(void)
{
	T = theme();
	b.failed = 0;
	if (b.mode != READ || b.panel)
		apart(IN_LISTS, words);
	take_large();
	if (b.leaf) {
		b.leaf_x = LCD_W;
		b.leaf_t = clock_ms();
		leaf_turns(b.leaf_t);
	} else {
		app_draw(0, LCD_H);
	}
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
	uint32_t n = page_number();
	b.known = n != 0;
	b.odd = (n ? n : b.in_page + 1) & 1;
	b.page_t = clock_ms();
	b.gone = 0;
}

/* This is where one is now. Who only looks around and goes back has changed nothing: then there is nothing to be written, either */
static void settle(void)
{
	if (!b.broken && book.h.place != b.from) {
		book.h.place = b.from;
		changed();
	}
	redraw();
}

static int lines_on_show(void)
{
	int n = 0;
	while (page[n].y)
		n++;
	return n;
}

/* The page on show has been read, and not only passed: so many ms this reader needs for a line, in the mean of the last ones */
static void read_it(void)
{
	int n = lines_on_show();
	if (n < 5) /* a title, or the last words of a chapter: that is no measure */
		return;
	uint32_t t = (clock_ms() - b.page_t) / (uint32_t)n;
	if (t - PACE_LEAST < PACE_MOST - PACE_LEAST)
		book.pace = (book.pace * 7 + t) / 8;
}

/* Which way a button leads: 1 = on, -1 = back. And is it one of the small ones, Menu and Down? */
static int way(int k) { return k == KEY_NEXT || k == KEY_DOWN || k == KEY_FWD ? 1 : k == KEY_PREV || k == KEY_MENU || k == KEY_RWD ? -1 : 0; }
static int small(int k) { return k == KEY_MENU || k == KEY_DOWN; }

/* n pages on or back */
static void turn(int d, int n)
{
	if (b.mode == READ && d > 0 && n == 1 && !b.run && !b.broken)
		read_it();
	for (; n; n--) {
		if (!b.broken && (d > 0 ? b.to >= b.t1 : b.from <= b.t0)) {
			app_say(d > 0 ? "The end" : "The beginning");
			break;
		}
		find(b.broken ? book.h.place : d > 0 ? b.to : b.from - 1);
		if (b.mode == READ && b.run < 2 && !b.broken && printed())
			b.leaf = (int8_t)d;
	}
	b.percent = part_of(b.to);
	settle();
}

/* large: a song plays that would be interrupted by a new file. If it takes one the place waits for the end of the song */
static void save(int large)
{
	b.calm = (uint8_t)large;
	if (b.unsaved)
		apart(AT_OPENING, saves);
}

/* What a button does outside of a page is in the loaded part, and that can neither draw nor load another one: it returns what is left to be done */
enum { ALL_DONE, SHOW, THERE, TURN, LETTERS, ASK, ASK_MARK, FULL, DELETED, STILL_THERE };

/* Another mode, with this row chosen */
static LATER int enter(int m, int row)
{
	b.mode = (uint8_t)m;
	b.items = M_ALL - !can_write(store_of(file_dir));
	b.sel = row -= m == MENU && row == b.items; /* Delete was the last one that was chosen, and is no longer there */
	b.top = row < ROWS ? 0 : row > entries() - ROWS ? entries() - ROWS : row;
	b.glide = b.scrolled = ui_scroll = b.gone = 0;
	b.page_t = clock_ms(); /* the time of a page begins anew when it is seen again */
	return SHOW;
}

static LATER int list_move(int d)
{
	int n = entries(), old = b.sel, was = b.top;
	if (!n)
		return ALL_DONE;
	b.sel = (old + d + n) % n;
	if (b.sel < b.top)
		b.top = b.sel;
	if (b.sel >= b.top + ROWS)
		b.top = b.sel - ROWS + 1;
	b.scrolled = ui_scroll = b.glide = 0;
	if (b.top != was || b.sel - old != d)
		return SHOW;
	b.glide = d * 39; /* tick() draws it on its way */
	take_row(b.sel);
	return ALL_DONE;
}

/* The bookmark on this page goes, or the whole book. Of that the book first: if it can't be deleted, what was made of it stays, too, and is read on */
static LATER int away(void)
{
	int which = b.which, i = marked();
	if (b.mode == SAVED) {
		memmove(book.mark + i, book.mark + i + 1, sizeof(book.mark[0]) * (size_t)(--book.h.n - i));
		changed();
		return enter(READ, 0);
	}
	const char *dir = b.dir;
	f_close(&file);
	b.which = THE_FILE;
	b.dir = file_dir;
	int gone = file_do(1);
	b.which = (uint8_t)which;
	b.dir = dir;
	if (gone && which) {
		file_do(1);
	} else if (gone) {
		char cover[BOOK_PATH];
		path_join(cover, file_dir, file_name);
		strcpy(strrchr(cover, '.'), COVER_END);
		f_unlink(cover);
	}
	return gone ? DELETED : STILL_THERE;
}

/* A mark for this page, among the others in their order */
static LATER int mark_it(void)
{
	int i = book.h.n;
	if (i == MARKS)
		return 0;
	for (; i && book.mark[i - 1] > b.from; i--)
		book.mark[i] = book.mark[i - 1];
	book.mark[i] = b.from;
	book.h.n++;
	changed();
	return 1;
}

/* Play in the menu */
static LATER int choose(int i)
{
	int left = SHOW;
	b.menu_sel = i;
	switch (i) {
	case M_GOTO:
		b.origin = b.from;
		b.percent = part_of(b.to);
		return enter(GOTO, 0);
	case M_CHAPTERS:
		for (i = b.chaps; i > 1 && (chap[i - 1] & ~FINER) >= b.to; i--)
			;
		return enter(CHAPS, i ? i - 1 : 0);
	case M_MARKS:
		return enter(SAVED, 0);
	case M_DELETE:
		return ASK;
	case M_LIGHT:
		light_step();
		b.light = 1;
		break;
	case M_FONT:
	case M_SIZE:
		book.h.like[TYPE] = (uint8_t)(i == M_FONT ? size() + serif() * TYPES : next_value((uint8_t)size(), TYPES) + !serif() * TYPES);
		left = LETTERS;
		break;
	default:
		i -= M_SIZE;
		book.h.like[i] = next_value(book.h.like[i], many[i]);
		dress();
	}
	changed();
	return left;
}

/* Play in a list leads to what is chosen there */
static LATER int follow(void)
{
	if (b.mode == SAVED && !b.sel) {
		if (marked() >= 0)
			return ASK_MARK;
		int ok = mark_it();
		enter(READ, 0);
		return ok ? SHOW : FULL;
	}
	if (!entries())
		return ALL_DONE;
	uint32_t to = leads(b.sel);
	book.h.back = b.from;
	b.mode = READ;
	find(to);
	return THERE;
}

static LATER int in_list(int k)
{
	int menu = b.mode == MENU;
	if (small(k))
		return list_move(way(k));
	if (k == KEY_PLAY || k == KEY_NEXT || (k == KEY_PREV && menu && b.sel >= M_FONT && b.sel <= M_LIGHT))
		return menu ? choose(b.sel) : follow();
	if (!menu)
		return enter(MENU, b.menu_sel);
	return enter(READ, 0);
}

/* "Go to": a hundredth of the book with the small buttons, a page with the large ones. Back leads to where it began, and from Play on that is a place
 * to go back to */
static LATER int in_goto(int k)
{
	if (small(k)) {
		b.percent += way(k);
		b.percent = b.percent < 0 ? 0 : b.percent > 100 ? 100 : b.percent;
		find(b.t0 + (b.t1 - b.t0) / 100 * (uint32_t)b.percent + (b.t1 - b.t0) % 100 * (uint32_t)b.percent / 100);
		return THERE;
	}
	if (way(k))
		return TURN;
	if (k == KEY_BACK) {
		find(b.origin);
	} else if (b.from != b.origin) {
		book.h.back = b.origin;
		changed();
	}
	b.mode = READ;
	return THERE;
}

static LATER int pressed(void)
{
	int k = b.last_k;
	return k == KEY_YES ? away() : b.mode == READ ? enter(MENU, b.menu_sel) : b.mode == GOTO ? in_goto(k) : in_list(k);
}

/* 0 = the program ends */
static int key_apart(void)
{
	int what = apart(IN_LISTS, pressed);
	if (b.light && b.mode != MENU) { /* the brightness is another one; what keeps that is loaded into the same place */
		settings_save();
		b.light = 0;
	}
	if (what == LETTERS) { /* others: so its pages are others, too */
		if (!take_face())
			return 0;
		seg.to = scan.to = scan.last = b.counted = b.all = 0;
		find(book.h.place);
	}
	if (what == THERE)
		settle();
	else if (what == TURN)
		turn(way(b.last_k), b.run < 4 ? 1 : 10);
	else if (what == ASK || what == ASK_MARK) /* the page may have colours of its own */
		app_ask(&i_book, what == ASK ? 0 : "Bookmark", 0, 0);
	else if (what == DELETED || what == STILL_THERE)
		app_say(what == DELETED ? "Deleted" : "Can't delete it");
	else if (what != ALL_DONE)
		redraw();
	if (what == FULL)
		app_say("The list is full");
	return what != DELETED;
}

static int key(int k)
{
	uint32_t now = clock_ms();
	int d = way(k);
	b.run = d && now - b.hand_t < 350 && (k == b.last_k || k >= KEY_FWD) ? b.run + 1 : 0;
	b.last_k = k;
	b.hand_t = now;
	if (d && !small(k) && b.mode < MENU) /* in a list it is one press, however long, and what it leads to does not begin to move */
		b.hold_t = k < KEY_FWD ? now + 430 : now;
	b.panel = 0;
	b.leaf = 0;
	if (b.mode != READ || k == KEY_PLAY || k == KEY_YES)
		return key_apart();
	if (b.run > 7)
		b.panel = FLYING;
	if (d) /* the longer a button is held, the more pages it turns at once */
		turn(d, b.run < 8 ? 1 : b.run < 24 ? 3 : 10);
	return k != KEY_BACK;
}

/* ---------- time ---------- */

#define AWAKE 75000    /* nobody needs longer for a page */
#define ASLEEP 1200000 /* pages turn by themselves, but nobody has touched the player for so long */

/* The player does not switch off while somebody reads. If pages turn by themselves, somebody may have fallen asleep, but when? "Back to" leads to where
 * nobody was there any more */
static void stay_awake(uint32_t now, uint32_t speed)
{
	if (now - b.hand_t < (speed ? ASLEEP : AWAKE)) {
		app_awake();
		if (now - b.hand_t < 1000)
			b.awake = b.from;
	} else if (speed && b.awake != b.from && b.awake != book.h.back) {
		book.h.back = b.awake;
		changed();
	}
}

/* In a list: the highlight on its way, and a name that is longer than its row */
static void move_on(uint32_t now)
{
	int y = ROW_Y0 + (b.sel - b.top) * ROW_H;
	if (b.glide && now - b.glide_t >= 10) {
		int from = b.glide > 0 ? y - 39 : y; /* the row it comes from, or further: the last step may still have been on its way */
		b.glide_t = now;
		b.glide /= 3;
		app_draw(from - GLOW, 60 + 2 * GLOW);
	}
	if (b.mode >= CHAPS && b.scrolled != ui_scroll && b.sel < entries()) {
		b.scrolled = ui_scroll;
		if (g_width(&f_body, chosen) > 60)
			app_draw(y, 21);
	}
}

static void save_soon(uint32_t now)
{
	if (!b.unsaved || now - b.save_t <= 1500 || !well_fed())
		return;
	b.save_t = now;
	int large = sounding() && save_later() ? SEEK : 0; /* a new file would take longer than such a song has in memory, */
	if (!large || (b.filed && !nand_due())) /* and with this it may be two seconds */
		save(large);
}

/* Over the page: that nothing can be kept, until somebody can have read it; and after a while it goes */
static void panels(uint32_t now)
{
	int told = b.panel == NOWHERE, was = b.panel;
	uint32_t for_ms = now - b.page_t;
	if (told)
		books_kept.told |= for_ms > 2000;
	else if (b.mode == READ && b.homeless && !books_kept.told && now - b.hand_t > 1500)
		b.panel = NOWHERE;
	if (was && for_ms > (told ? 6000 : 800))
		b.panel = 0;
	if (b.panel != was) {
		b.page_t = now;
		redraw();
	}
}

/* Pages that turn by themselves: below each a line grows while its time passes. A short page has less time, but never less than four lines */
static void turn_itself(uint32_t now, uint32_t speed)
{
	if (b.mode != READ || !speed || b.broken || b.panel || b.to >= b.t1 || now - b.hand_t >= ASLEEP)
		return;
	int n = lines_on_show(), gone = (int)((now - b.page_t) * WIDE / (speed * 100 * (uint32_t)(n < 4 ? 4 : n)));
	if (gone >= WIDE) {
		turn(1, 1);
	} else if (gone > b.gone + 1) {
		b.gone = (uint8_t)gone;
		app_draw(157, 1);
	}
}

/* Some more pages of the whole book, for 8 ms. Not while a list of chapters is on show that would have to be thinned out: it would become another one */
static void look_ahead(uint32_t now)
{
	while (!b.failed && !b.all && b.t1 > b.t0 && (b.mode != CHAPS || b.chaps < CHAPTERS - MOST) && clock_ms() - now < 8)
		look_through();
	int seen = b.chaps + b.all + (b.counted >= b.in_segment); /* "Go to" tells the page, and of how many, as soon as that is known */
	if ((unsigned)(b.mode - GOTO) < 3 && b.seen != seen) {
		b.seen = seen;
		redraw();
	}
}

static void tick(void)
{
	uint32_t now = clock_ms(), speed = secs[book.h.like[SPEED]];
	/* A page turns at once when Next or Prev is pressed. Whether it is held is told only if one asks for that (keys.c). */
	keys_seek = now - b.hold_t < 300;
	if (now - b.tick_t > 1000) /* the screen was dark */
		b.page_t = now;
	b.tick_t = now;
	stay_awake(now, speed);
	if (b.leaf) {
		leaf_turns(now);
		return;
	}
	if (T != theme())
		redraw();
	move_on(now);
	save_soon(now);
	panels(now);
	turn_itself(now, speed);
	look_ahead(now);
}

/* The other storage may know the book, too, from a time when that was the place for it. What recall() finds then counts more. */
static LOADED void recall_other(void)
{
	if (known_by(other_file(own_file(BOOK_PLACES)), 0, 1)) {
		book.h.turn = 0;
		f_close(&places);
	}
}

/* How long the file is that is open */
static LOADED uint32_t length(void) { return f_size(&file) > 0x7fffffff ? 0x7fffffff : (uint32_t)f_size(&file); }

/* An EPUB is open: the text that was made of it takes its place. 0 = there is none, or it is of another book */
static LOADED int its_text(void)
{
	struct made_from is;
	uint32_t sum = book_sum(&file, buf);
	UINT n;
	while (b.which < TEXT_AWAY) {
		f_close(&file);
		if (++b.which == TEXT_AWAY)
			b.dir = AWAY(file_dir);
		if (!file_do(0))
			continue;
		b.size = length();
		uint32_t end = b.size - sizeof(is); /* before it may be the cover */
		if (f_lseek(&file, end) != FR_OK || f_read(&file, &is, sizeof(is), &n) != FR_OK || n < sizeof(is) || memcmp(is.mark, MADE_MARK, 4))
			continue;
		b.t1 = is.length;
		if (b.t1 && b.t1 <= end && is.size == book.h.size && is.sum == sum)
			return 1;
	}
	return 0;
}

static LOADED int prepare(void)
{
	static const char epub[] LOADED_CONST = ".epub";
	b.hand_t = b.tick_t = clock_ms();
	b.hold_t = b.hand_t - 1000;
	b.dir = file_dir;
	if (!file_do(0))
		return 0;
	book.h.size = b.size = b.t1 = length();
	if (same_name(strrchr(file_name, '.'), epub) && !its_text()) { /* that is made now, and then this is opened again */
		app_next = (uint16_t)(app_next << 8 | (APP_EPUB + 1));
		return -1;
	}
	if (!study(text_begins()) || b.failed)
		return 0;
	book.h.name = name_sum(file_name, 32);
	book.h.dir = name_sum(file_dir, 32);
	recall_other();
	recall(1);
	char way[sizeof(file_dir)];
	strcpy(way, file_dir);
	for (int i = 0; i < BOOK_WAYS; i++) {
		path_up(way);
		book.way[i] = name_sum(way, 32);
	}
	if (books_kept.told) /* something is known since the player was switched on */
		memcpy(book.h.like, books_kept.like, TASTES);
	for (int i = 0; i < TASTES; i++)
		if (book.h.like[i] >= many[i])
			book.h.like[i] = 0;
	if (book.pace - PACE_LEAST >= PACE_MOST - PACE_LEAST)
		book.pace = PACE_USUAL;
	int lines, in;
	b.lim = b.t0 + sizeof(buf); /* not through a file of empty lines */
	b.marks = peek(skip(b.t0, &lines, &in)) == '#';
	return 1;
}

static int open(void)
{
	int ok = apart(AT_OPENING, prepare);
	if (ok == 1 && (ok = take_face())) {
		find(book.h.place);
		ok = !b.broken;
		T = theme();
	}
	return ok;
}

static LOADED int closes(void)
{
	b.calm = 0;
	if (b.unsaved)
		saves();
	if (!b.homeless || books_kept.told)
		return 0;
	books_kept.told = 1; /* now at the latest */
	return 1;
}

static void close(void)
{
	if (apart(AT_OPENING, closes))
		app_say(no_save(own_file(BOOK_PLACES)));
	T = ui_theme(theme_idx);
	f_close(&file);
	ui_scroll = 12; /* in a list its name begins at the beginning */
}

APP_HEAD app_books = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 0 };
