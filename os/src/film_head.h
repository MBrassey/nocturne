/* What a film says at its beginning, and where it was left. Shared by those who look into one: videos.c (with avi.h), and coverfilm.c, for
 * its small picture. They have look(), which gives bytes of the file, up to 64 of them; sound_is(), which is told what its sound is; and
 * WITH_FILM, where what is not needed at every moment has its place. */
#ifndef A02_FILM_HEAD_H
#define A02_FILM_HEAD_H
#include <string.h>
#include "bits.h"
#include "gfx.h"
#include "library.h"

enum { PICTURE, SOUND, HOLDER, OTHER, DAMAGE };

/* A place in the file, and how much lies before it: how many pictures, and bytes of sound (AMV: samples) */
struct spot { uint32_t at, n[2]; };

static struct {
	uint32_t size;           /* of the file */
	struct spot first;       /* where pictures and sound begin */
	uint32_t list, entries;  /* what is where: 16 bytes for each chunk */
	uint32_t base;           /* the places in there count from here */
	uint32_t pictures;       /* how many there are; 0 = not known */
	uint32_t scale, rate;    /* one of them lasts scale / rate ms */
	uint32_t w, h, amv;
	uint32_t stream[2];      /* the number in the names of their chunks; NONE */
	uint32_t whole;          /* the one of second pictures: right behind each of the others, which fill the display, lies the same one
	                          * with nothing cut off. 0 = there are none */
	uint32_t hz, out;        /* samples in a second, and what the output is set to */
	uint32_t channels, bits; /* 4 = ADPCM, 0 = no sound, or none that can be played */
	uint32_t block, samples; /* the bytes that belong together, and what they hold */
	int by;                  /* the kind of chunk that holds more time, PICTURE or SOUND: before one of these, sound and pictures are
	                          * nearly in the same relation everywhere */
	int32_t ahead;           /* ..which is that: so many ms there is more sound. 0 = not measured yet */
} film;
#define NONE 100

static const uint8_t *look(int who, uint32_t at, uint32_t n); /* who: PICTURE or SOUND, for whom it is read */
static void sound_is(const uint8_t *d);

/* a * b / c */
static uint32_t ratio(uint32_t a, uint32_t b, uint32_t c) { return (uint32_t)((uint64_t)a * b / c); }

static int named(const uint8_t *p, const char *name) { return !memcmp(p, name, 4); }

static uint32_t number(const uint8_t *p) { return (uint32_t)((p[0] - '0') * 10 + p[1] - '0'); }
static int is_picture(const uint8_t *p, uint32_t stream) { return number(p) == stream && p[2] == 'd' && (p[3] == 'c' || p[3] == 'b'); }

/* What the name of a chunk says */
static int kind(const uint8_t *p)
{
	if (named(p, "RIFF") || named(p, "LIST"))
		return HOLDER;
	if (is_picture(p, film.stream[PICTURE]))
		return PICTURE;
	if (number(p) == film.stream[SOUND] && p[2] == 'w' && p[3] == 'b')
		return SOUND;
	for (int i = 0; i < 4; i++)
		if (p[i] < ' ' || p[i] > 'z')
			return DAMAGE;
	return OTHER;
}

static uint32_t behind(uint32_t at, uint32_t size) { return at + 8 + size + (size & 1 & !film.amv); }

/* ---- time, in ms ---- */
static uint32_t picture_ms(uint32_t n) { return ratio(n, film.scale, film.rate); }

/* How long it is: if the file does not say, as far as one can tell from what comes before this place */
static uint32_t length_at(const struct spot *s)
{
	uint32_t n = film.pictures;
	if (!n && s->at > film.first.at)
		n = (uint32_t)((float)s->n[PICTURE] * (float)(film.size - film.first.at) / (float)(s->at - film.first.at));
	return picture_ms(n > s->n[PICTURE] ? n : s->n[PICTURE]);
}
static uint32_t le16(const uint8_t *p) { return p[0] | (uint32_t)p[1] << 8; }

/* A picture lasts so many ms * 1000 / rate */
static void lasts(uint32_t scale, uint32_t rate)
{
	for (; scale > 1u << 21; scale >>= 1)
		rate >>= 1;
	film.scale = scale * 1000;
	film.rate = rate;
}

/* Reads the beginning of the file. 0 = it is none of these */
static int film_open(void)
{
	uint32_t streams = 0, at = 12, size;
	const uint8_t *p = look(PICTURE, 0, 12);
	int k = OTHER;
	film.amv = named(p + 8, "AMV ");
	if (!named(p, "RIFF") || (!film.amv && !named(p + 8, "AVI ")))
		return 0;
	film.stream[PICTURE] = film.stream[SOUND] = NONE;
	for (int i = 0;; i++) {
		p = look(PICTURE, at, 64);
		size = le32(p + 4);
		if (i > 200 || at >= film.size || kind(p) == DAMAGE)
			return 0;
		const uint8_t *d = p + 8;
		if (kind(p) == HOLDER) {
			if (named(d, "movi"))
				break;
			at += 12;
			continue;
		}
		if (named(p, "avih") || named(p, "amvh")) {
			lasts(le32(d), 1000000);
			film.pictures = le32(d + 16);
			film.w = le32(d + 32), film.h = le32(d + 36);
			if (film.amv && film.scale)
				film.pictures = ratio((uint32_t)(d[52] + 60 * d[53]) + 3600 * le16(d + 54), film.rate * 1000, film.scale);
		} else if (named(p, "strh")) {
			k = film.amv ? (int)streams : named(d, "vids") ? PICTURE : named(d, "auds") ? SOUND : OTHER;
			if (k == PICTURE && film.stream[k] != NONE && d[8] & 1) /* not to be shown by itself: tools/video.py marks them so */
				film.whole = streams;
			if (k > SOUND || film.stream[k] != NONE)
				k = OTHER;
			else
				film.stream[k] = streams;
			if (k == PICTURE && le32(d + 20) && le32(d + 24)) {
				lasts(le32(d + 20), le32(d + 24));
				film.pictures = le32(d + 32);
			}
			streams++;
		} else if (named(p, "strf") && k == SOUND) {
			sound_is(d);
		}
		at = behind(at, size);
	}
	if (!film.scale || !film.rate || film.scale < film.rate || film.scale / film.rate > 60000) /* it cannot be right */
		lasts(1, 25);
	film.first.at = at + 12;
	return film.stream[PICTURE] != NONE && (!film.amv || (film.w - 1 < 4096 && film.h - 1 < 4096)); /* its pictures don't say how large they are */
}

/* ---- where films were left ---- */
#define FILMS 15
#define SECTOR 512
extern struct places {
	uint32_t sum, turn;  /* turn: counts how often it was written. The file has the last two, each in a sector of its own */
	uint32_t how;        /* films are watched: LEFT, WHOLE */
	struct { uint32_t film; struct spot at; } of[FILMS]; /* the latest first */
} places;
enum { LEFT = 1, WHOLE = 2 }; /* wide ones with the buttons to the left; and none of the picture is cut off, if there is a choice */

static uint32_t places_sum(const struct places *p)
{
	uint32_t sum = 0;
	for (const uint32_t *w = &p->turn; w < (const uint32_t *)(p + 1); w++)
		sum = (sum ^ *w) * 16777619u + 1;
	return sum;
}

#define PLACES_FILE "/A02OS.VID" /* where own_file() says. On a card there may be one from a player that keeps its files there */

/* Adds what this file knows. */
WITH_FILM static void places_add(FIL *f)
{
	UINT n;
	const struct places *p = (const struct places *)(void *)strip, *q = (const struct places *)(void *)(strip + SECTOR / 2);
	memset(strip, 0, 2 * SECTOR);
	if (f_read(f, strip, 2 * SECTOR, &n) != FR_OK)
		return;
	f_close(f);
	if (p->sum != places_sum(p) || (q->sum == places_sum(q) && (int32_t)(q->turn - p->turn) > 0))
		p = q;
	if (p->sum != places_sum(p))
		return;
	if ((int32_t)(p->turn - places.turn) > 0) {
		places.turn = p->turn;
		places.how = p->how;
	}
	for (int i = 0, k = 0; i < FILMS; i++, k = 0) {
		while (k < FILMS && places.of[k].film && places.of[k].film != p->of[i].film)
			k++;
		if (k < FILMS && !places.of[k].film)
			places.of[k] = p->of[i];
	}
}

/* What it is known by there */
static uint32_t film_id(const char *name) { return (name_sum(name, 32) ^ film.size) | 1; }

/* The place where this film was left. It goes on LEFT_BACK before that; 0 = at its beginning, also if that was near, or its end. */
#define LEFT_BACK 3000
static const struct spot *left_at(uint32_t id)
{
	for (int i = 0; i < FILMS; i++) {
		const struct spot *s = &places.of[i].at;
		uint32_t ms = picture_ms(s->n[PICTURE]);
		if (places.of[i].film == id && ms >= 10000 && ms + 5000 < length_at(s) && s->at > film.first.at && s->at < film.size)
			return s;
	}
	return 0;
}
#endif
