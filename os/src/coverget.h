/* How the parts for covers read a picture that lies in the middle of a song. */
#include "covertask.h"

#ifdef SIM
void sim_work(unsigned us); /* what takes the player time takes the simulator's clock some, too */
#define SPENT(cycles) sim_work((unsigned)(cycles) / 96)
#else
#define SPENT(cycles) (void)0
#endif
#define ALWAYS inline __attribute__((always_inline))
#define ALSO(which)
#define CONST(which)
#define PART(which)
#define HERE(which) (void)0

/* Between two drawings nobody needs the drawing buffer. What the parts keep there is only a copy of something in the file, and can be read
 * again: whoever draws, or reads something else into it, begins with its first pixels, and then `mark` is not the same any more. */
#define MINE 0x2b7e1516u
struct __attribute__((may_alias)) lent {
	uint32_t mark;
	uint8_t tables[1020];     /* coverjpeg.c */
	uint8_t data[4096];       /* of the file: one piece, or four from different places */
};
_Static_assert(sizeof(struct lent) <= sizeof(strip), "drawing buffer");
#define LENT ((struct lent *)(void *)strip)

#define OURS SHARED
#ifndef CHUNK
#define CHUNK 256
#endif
#define SCANS 6
#include "jpeg.h"
static ALWAYS int remembers(const struct comp *c) { return !c; } /* corrections of numbers need to know which are not 0: there is no room for that */
#define ORIGIN art.is.base
#define failed art.failed

/* 1 = somebody has drawn: all that was in LENT has to be read again. */
static int drawn(void)
{
	if (LENT->mark == MINE)
		return 0;
	LENT->mark = MINE;
	memset(art.piece, 0, sizeof(art.piece));
	return 1;
}

#ifndef PIECE_OF
#define PIECE_OF(number) 0 /* where the piece of this number goes */
#define PLACE_OF(at) 0     /* and in which place it is remembered where this byte of the picture was (art.stop) */
#endif

static uint16_t pieces_read;

/* n bytes of the file, or fewer at its end. It is read in pieces of 4 KB, or 1 KB if there are several places to go on at. */
static UINT file_get(uint32_t at, void *to, UINT n)
{
	uint32_t size = sizeof(LENT->data) / art.pieces, all = (uint32_t)f_size(&art.file);
	UINT got = 0, k, br;
	drawn();
	for (; got < n && at < all; got += k, at += k) {
		uint32_t number = at / size, from = at % size, i = PIECE_OF(number);
		uint8_t *d = LENT->data + i * size;
		if (art.piece[i] != number + 1) {
			art.piece[i] = 0;
			pieces_read++;
			if (f_lseek(&art.file, number * size) != FR_OK || f_read(&art.file, d, size, &br) != FR_OK) {
				failed = 1;
				break;
			}
			art.piece[i] = number + 1;
			player_fill();
		}
		k = size - from < n - got ? size - from : n - got;
		k = k < all - at ? k : all - at;
		memcpy((uint8_t *)to + got, d + from, k);
	}
	return got;
}

/* The next bytes at s, up to 64, and s moves behind them: of a tag, without the zeros that were put in.. */
static UINT zeros(struct stop *s, uint8_t *b)
{
	uint32_t left = art.is.base + art.is.size - s->pos;
	UINT k = file_get(s->pos, b, left < 64 ? left : 64), n = 0;
	if (k > 1 && b[k - 1] == 0xff) /* what is behind it has to be seen, too */
		k--;
	for (UINT i = 0; i < k; i++)
		if (b[i] || !i || b[i - 1] != 0xff)
			b[n++] = b[i];
	s->pos += k;
	s->at = k ? s->at + n : art.is.size;
	return n;
}

/* ..or of the pages of Ogg. Their heads are only passed over, and so is all before `at`. */
static UINT page(struct stop *s, uint8_t *b, uint32_t at)
{
	uint32_t n = art.is.size - s->at, skip = at - s->at;
	UINT k = 0;
	n = s->left < n ? s->left : n; /* the page may go on behind the end of the picture */
	if (n && s->at < at) {
		skip = skip < n ? skip : n;
		s->at += skip;
		s->pos += skip;
		s->left -= skip;
		return 0;
	}
	if (n) {
		k = file_get(s->pos, b, n < 64 ? n : 64);
		s->at += k;
		s->pos += k;
		s->left = k ? s->left - k : 0; /* the file may end within the page */
	} else if (file_get(s->pos, b, 27) == 27) {
		s->pos += 27;
		for (int parts = b[26]; parts--; s->left += *b)
			file_get(s->pos++, b, 1);
	}
	if (!k && !s->left) /* the end; pages with nothing in them are not written */
		s->at = art.is.size;
	return k;
}

/* The same as file_get() for one that is not plain; for Ogg these are its letters. If the way is too long, it is taken for the end. */
static UINT other_get(uint32_t at, uint8_t *to, UINT n, struct stop *mine)
{
	struct stop s = { 0, art.is.base, 0 };
	uint32_t step = art.is.size / SPREAD + 1;
	uint16_t before = pieces_read;
	uint8_t b[64];
	UINT got = 0;
	for (struct stop *p = art.stop; p < art.stop + STOPS; p++)
		if (p->pos && p->at <= at && p->at >= s.at)
			s = *p;
	while (got < n && s.at < art.is.size && (uint16_t)(pieces_read - before) < 64) {
		if (s.at + 4 <= at + n) /* reading goes on there, or up to four letters before it */
			*mine = s;
		uint32_t from = s.at;
		UINT k = art.is.how == ZEROS ? zeros(&s, b) : page(&s, b, at);
		for (UINT i = at + got > from ? at + got - from : 0; i < k && got < n; i++)
			to[got++] = b[i];
		if (!art.stop[STOPS - SPREAD + s.at / step].pos) /* s.at is art.is.size at most */
			art.stop[STOPS - SPREAD + s.at / step] = s;
	}
	return got;
}

/* n bytes of the picture; fewer if it ends there */
static UINT get(uint32_t at, void *to, UINT n)
{
	if (art.is.how == PLAIN) {
		if (at >= art.is.size)
			return 0;
		return file_get(art.is.base + at, to, n < art.is.size - at ? n : art.is.size - at);
	}
	struct stop *mine = &art.stop[PLACE_OF(at)];
	if (art.is.how < LETTERS)
		return other_get(art.is.begin + at, to, n, mine);
	uint8_t c[64], *p = to;
	at += art.is.begin;
	while (n) {
		uint32_t before = at % 3, bits = 0, k = (before + n + 2) / 3 * 4;
		k = other_get(art.is.skip + at / 3 * 4, c, k < sizeof(c) ? k : sizeof(c), mine) / 4;
		if (!k)
			break;
		at += k * 3 - before;
		for (uint32_t i = 0, left = 0; i < k * 4; i++) { /* four letters are three bytes */
			int v = c[i];
			bits = bits << 6 | (uint32_t)(v >= 'a' ? v - 'a' + 26 : v >= 'A' ? v - 'A' : v >= '0' ? v - '0' + 52 : v == '+' ? 62 : 63);
			left = (left + 6) % 8; /* so many of them belong to the next byte */
			if (left == 6)
				continue;
			if (before)
				before--;
			else if (n && n--)
				*p++ = (uint8_t)(bits >> left);
		}
	}
	return (UINT)(p - (uint8_t *)to);
}
