/* Covers: the film that is chosen in a list so short that there is room below it. Its small picture is what it shows where it was left; one
 * that was not begun has something from behind its first tenth. If it is dark there, it is what comes after that. This tells how long the
 * film is, too, and from where it goes on.
 *
 * coverfind.c has opened the file. It goes on with the picture, once this has found where that lies, as with the one in a song. Nothing
 * of all this is kept: next time the film may stand somewhere else. See coverart.h. */
#include "coverget.h"
#include "fs.h"
#include "keys.h"
#include "ui.h"
#define WITH_FILM
#include "film_head.h"
#include "jpeg_usual.h"

#define WAY 512              /* so many clusters at a time: FatFs reads a few sectors for that */
#define FAR (1u << 20)       /* there is a picture in so many bytes, or none that is worth looking for */
static uint32_t begun;       /* when this film was */
#define PLAIN (700 + film.w * film.h / 32) /* bytes: a black picture has fewer, and any other with nothing in it */
#define DAWN 25              /* so many pictures later it is light */
static uint32_t at, end;     /* the picture is looked for from here on, and up to there */
static uint32_t best, most;  /* the one that has the most bytes, and how many, in case that all are dark */
static uint32_t wait;        /* so many more are passed over */

static void sound_is(const uint8_t *d) { (void)d; }

/* A file that leads from one place to the next, and nowhere, is no film. */
static const uint8_t *look(int who, uint32_t from, uint32_t n)
{
	static uint8_t b[64];
	(void)who;
	memset(b, 0, sizeof(b));
	if (clock_ms() - begun < 200 && !(key_inject = (uint32_t)keys_poll()))
		get(from, b, n);
	return b;
}

/* coverfind.c has nothing left to try. */
static int none(void)
{
	art.from = 1;
	art.stage = START;
	return FIND;
}

static uint8_t *put(uint8_t *to, const void *what, uint32_t n)
{
	memcpy(to, what, n);
	return to + n;
}

/* A picture of so many bytes begins here. Many have no tables, and those in an AMV file have nothing at all but their data: what they leave
 * out is put before them, and does no harm if it is there. */
static int found(uint32_t from, uint32_t size)
{
	static const uint8_t dht[] = { 0xff, 0xc4, 418 >> 8, 418 & 255 }, dqt[] = { 0xff, 0xdb, 0, 132 }, sof[] = { 0xff, 0xc0, 0, 17, 8 },
		parts[] = { 3, 1, 0x22, 0, 2, 0x11, 1, 3, 0x11, 1 }, sos[] = { 0xff, 0xda, 0, 12, 3, 1, 0, 2, 0x11, 3, 0x11, 0, 63, 0 };
	uint8_t *to = film_tables(), *p = to;
	if (!to)
		return none();
	*p++ = 0xff;
	*p++ = 0xd8;
	if (film.amv) {
		p = put(put(p, dqt, sizeof(dqt)), usual_q, sizeof(usual_q));
		p = put(p, sof, sizeof(sof));
		*p++ = (uint8_t)(film.h >> 8);
		*p++ = (uint8_t)film.h;
		*p++ = (uint8_t)(film.w >> 8);
		*p++ = (uint8_t)film.w;
		p = put(p, parts, sizeof(parts));
	}
	p = put(p, dht, sizeof(dht));
	for (int t = 0; t < 4; t++) {
		*p++ = (uint8_t)((t & 2) << 3 | (t & 1));
		p = put(p, usual_counts[t], 16);
		p += usual_symbols(t, p);
	}
	if (film.amv)
		p = put(p, sos, sizeof(sos));
	uint32_t n = (uint32_t)(p - to);
	art.is = (struct source){ .base = from + 2 - n, .size = size - 2 + n, .skip = n };
	art.turned = film.amv ? 2 : 0; /* those lie upside down */
	art.stage = LOOK;
	return FIND;
}

static void tell(const struct spot *left)
{
	char *to = (char *)covers_line; /* all four */
	uint32_t all = length_at(left ? left : &film.first) / 1000;
	memset(covers.slot + 1, 0, sizeof(covers.slot) - sizeof(covers.slot[0]));
	*to = 0;
	if (left) {
		time_str(to, (picture_ms(left->n[PICTURE]) - LEFT_BACK) / 1000);
		strcpy(to + strlen(to), " of ");
	}
	if (all)
		time_str(to + strlen(to), all);
}

/* The file with the places may lie beside thousands of others. 0 = a button was pressed meanwhile */
static int places_in(const char *folder)
{
	DIR d;
	FIL f;
	if (f_opendir(&d, folder) != FR_OK)
		return 1;
	while (f_readdir(&d, &fno) == FR_OK && fno.fname[0]) {
		wdt_feed();
		player_fill();
		if ((key_inject = (uint32_t)keys_poll()))
			return 0;
		if (same_name(fno.fname, PLACES_FILE + 1)) {
			if (f_found(&d, &f))
				places_add(&f);
			LENT->mark = 0;
			break;
		}
	}
	return 1;
}

/* The file is new: what is it, and where was it left? */
static int first_look(void)
{
	FSIZE_t size = f_size(&art.file);
	begun = clock_ms();
	memset(&film, 0, sizeof(film));
	film.size = size > 0xfffff000 ? 0xfffff000 : (uint32_t)size;
	art.is = (struct source){ .size = film.size };
	art.nth = 0;
	int is_film = film_open();
	const char *own = own_file("/");
	if (!key_inject && is_film && !places.turn && !art.looked)
		art.looked = (!own || *own == '/' || places_in(own)) && places_in("/");
	if (key_inject) { /* which is not kept waiting. This begins again */
		art.begin = 1;
		return GO;
	}
	if (!is_film)
		return none();
	const struct spot *left = left_at(film_id(cover_of[1]));
	at = left ? left->at : film.first.at + (film.size - film.first.at) / 10;
	end = film.size - at < FAR ? film.size : at + FAR;
	most = wait = 0;
	if (nent > 3) /* there is only room for the words */
		at = end = 0;
	tell(left);
	return DRAW + task()->entry - 1;
}

/* A few KB further */
static int search(void)
{
	const FATFS *fs = art.file.obj.fs;
	uint32_t is = (uint32_t)f_tell(&art.file), step = WAY * fs->csize * fs->ssize;
	if (is < at && at - is > step) {
		failed = f_lseek(&art.file, is / step * step + step) != FR_OK;
		return GO;
	}
	for (uint32_t stop = (at | 4095) + 1, i; at < stop; at += i) {
		uint32_t n = at < end ? get(at, in, CHUNK + 10) : 0;
		if (n < 10)
			return failed ? GO : most ? found(best, most) : none();
		for (i = 0; i < CHUNK && i + 10 <= n; i++) {
			uint32_t size = le32(in + i + 4);
			if (!is_picture(in + i, film.stream[PICTURE]) || in[i + 8] != 0xff || in[i + 9] != 0xd8 || size >= film.size - at)
				continue;
			if (size > most)
				best = at + i + 8, most = size;
			if (size < PLAIN)
				wait = DAWN;
			else if (!wait--)
				return found(at + i + 8, size);
			i += 7 + size; /* behind it */
		}
	}
	return GO;
}

static int work(int top)
{
	(void)top;
	if (!covers.job) /* another one is chosen now */
		return FIND;
	int first = art.begin;
	art.begin = failed = 0;
	int r = first ? first_look() : search();
	if (failed) {
		art.stage = LOST;
		r = FIND;
	}
	return r;
}

COVER_HEAD(cover_film) = { COVER_MAGIC, work };
