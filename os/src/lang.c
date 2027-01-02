/* See lang.h.
 *
 * The file has the list of its blocks, and the blocks. Each language has one with its codes and the texts that may be on the screen at any
 * time, one with those of the menus, one for each program, one for the pages of the power menu, and one for the sentences of help.c.
 * Only the texts in use are in memory: those of the menus, of a program and of the power menu have the same place, as they are never on the
 * screen together. A text is found by a number made of the English one; tools/mklang.py sees to it that no two have the same. So that it all
 * fits, a text is written in codes: the lower ones stand for a letter each, the next for a page of 255 letters, and the byte behind such a
 * code says which one it is; each of the others stands for two codes that often follow each other, or for a page and its byte. */
#include <string.h>
#include "lang.h"
#include "app.h"
#include "codec.h"
#include "hw.h"
#include "load.h"
#include "settings.h"
#include "ui.h"

struct block { uint16_t at, bytes; uint32_t sum; }; /* at: in steps of 16 */
enum { BOOK, MENUS, POWER = MENUS + 1 + PROGRAMS, BLOCKS = LANG_HELP + 1 }; /* the blocks of a language: between MENUS and POWER are the programs */
_Static_assert(LANG_HELP == POWER + 1, "the blocks of a language");
/* The texts of the language in use, all in one piece. At first the startup picture lies there */
static AFTER_PICTURE struct {
	/* The first block: where the texts in it begin; which 128 letters the language needs most besides those up to 127; how many codes are a letter, and
	 * how many a letter or a page; a byte for each of these, and two codes for every other one; the texts. Behind it, from the next multiple of 4 on,
	 * come the menus, the open program or the power menu. */
	union { uint16_t texts; uint8_t is[TEXTS_ROOM]; } book;
	char text[TEXT_MOST]; /* the one said last */
} our;
static uint32_t file; /* where it begins in the image; 0 = there is none, or nobody has looked yet */
static const uint8_t *page; /* what is behind the first block; 0 = all is English */
static uint16_t bytes; /* of the first block; 0 = it is not there */
static uint8_t program; /* the open one, + 1 */
static uint8_t free_now; /* the place above */

/* The texts of a block: a factor that makes all their numbers different, where those begin whose number starts with the same bits, and
 * then for each text 8 more bits of its number, its codes, and 0. */
struct texts { uint32_t key; uint16_t shift, part[]; } __attribute__((packed, aligned(2)));

static uint32_t number(const void *s, uint32_t n)
{
	uint32_t h = 2166136261u; /* FNV-1a */
	for (const uint8_t *p = s; n--; p++)
		h = (h ^ *p) * 16777619u;
	return h;
}

AT_START void lang_file(void)
{
	static const char name[] START_TABLE = "NOCLANG BIN";
	file = image_file(name, 0);
}

AT_START void lang_start(void)
{
	if (free_now)
		return;
	free_now = 1;
	speak();
}

uint32_t lang_block(uint32_t language, int which, uint8_t *to, uint32_t room)
{
	struct block b;
	for (int tries = 0; file && tries < 3; tries++)
		if (image_read(file + (language * BLOCKS + (uint32_t)which) * sizeof(b), &b, sizeof(b)) &&
		    b.bytes <= room && image_read(file + b.at * 16u, to, b.bytes) && number(to, b.bytes) == b.sum)
			return b.bytes;
	return 0;
}

static void turn_to(int which)
{
	uint8_t *to = our.book.is + bytes;
	page = bytes && lang_block(set.language, which, to, sizeof(our.book) - bytes) ? to : 0;
}

void lang_load(void)
{
	bytes = 0;
	if (set.language && free_now)
		bytes = (uint16_t)lang_block(set.language, BOOK, our.book.is, sizeof(our.book));
	lang_app(program - 1);
}

void lang_app(int which)
{
	program = (uint8_t)(which + 1);
	turn_to(MENUS + program);
}

void lang_power(int on) { turn_to(on ? POWER : MENUS + program); }

/* a constant? */
#ifdef SIM
extern const char __executable_start, __data_start, __start_loaded_const[] __attribute__((weak)), __stop_loaded_const[] __attribute__((weak));
void sim_text(const char *s, const char *now);
static int own(const char *s) /* but not those that are there only for a moment: who copies them asks tr_copy() */
{
	return s > &__executable_start && s < &__data_start && !(s >= __start_loaded_const && s < __stop_loaded_const);
}
#else
extern uint8_t art_wall[], __app_most[], __lists_end[], libapp_words[], bigapp_words[], app_words[]; /* link.ld */
_Static_assert(APP_ALARMS == APP_CLOCK + 1, "those that have app_words");
static int own(const char *s)
{
	uint32_t a = (uint32_t)s;
	if (a < 0x120000)
		return a - (uint32_t)art_wall < (uint32_t)__app_most;
	if (a - 0x158000 >= 0x8000)
		return 1;
	/* four programs have theirs behind their variables */
	return a < (uint32_t)__lists_end && ((program == APP_LIBRARY + 1 && a >= (uint32_t)libapp_words) || (program == APP_LARGE + 1 && a >= (uint32_t)bigapp_words) ||
		(program - APP_CLOCK - 1u < 2 && a >= (uint32_t)app_words));
}
#endif

static const uint8_t *find(const uint8_t *in, uint32_t h)
{
	const struct texts *t = (const void *)in;
	h *= t->key;
	const uint16_t *part = t->part + (h >> t->shift);
	const uint8_t *p = in + part[0], *end = in + part[1];
	for (; p < end; p += strlen((const char *)p + 1) + 2)
		if (*p == (uint8_t)(h >> (t->shift - 8)))
			return p + 1;
	return 0;
}

static char *spell(char *to, const uint8_t *p, const uint8_t *end)
{
	while (p < end) {
		uint32_t code = *p++;
		const uint8_t *of = our.book.is + 3, *is = of + 1 + code; /* of: how many are a letter, and a letter or a page */
		if (code > of[1]) {
			is += code - of[1] - 1;
			to = spell(to, is, is + 2);
		} else
			to += put_utf8(to, 0, 9, code > of[0] ? *is * 255u + *p++ : *is < 128 ? *is : of[-1] * 128u + *is);
	}
	return to;
}

const char *lang_find(const uint8_t *in, const char *s, char *line)
{
	const uint8_t *p = 0;
	if (in && bytes) {
		uint32_t h = number(s, strlen(s));
		p = find(in, h); /* the word of a program for something comes first */
		if (!p)
			p = find(our.book.is + our.book.texts, h);
	}
	if (p)
		*spell(line, p, p + strlen((const char *)p)) = 0;
#ifdef SIM
	sim_text(s, p ? line : 0);
#endif
	return p ? line : s;
}

const char *tr_copy(const char *s) { return lang_find(page, s, our.text); }

const char *tr(const char *s) { return own(s) ? tr_copy(s) : s; }

char *tr_put(char *to, const char *text, const char *with)
{
#ifdef SIM
	int sim_source(const char *s), from = sim_source(text);
#endif
	const char *s = tr(text);
	if (s != to)
		strcpy(to, s);
	char *hole = strchr(to, '_');
	if (hole) {
		with = tr(with);
		size_t n = strlen(with);
		memmove(hole + n, hole + 1, strlen(hole));
		memcpy(hole, with, n);
	}
#ifdef SIM
	sim_made(to, from);
#endif
	return to + strlen(to);
}

char *tr_num(char *to, const char *text, uint32_t n)
{
	char b[12];
	num_str(b, n);
	return tr_put(to, text, b);
}
