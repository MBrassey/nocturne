/* FLAC: lossless, up to 24 bits a sample, one or two channels. A block holds one channel after the other, up to 4608 samples of
 * each (9216 from 88.2 kHz on), and there is no room for both. So the first is unpacked and kept, and the second is
 * unpacked together with what is played, a piece at a time. Nor need a block be in memory as a whole: it may be larger than
 * song_in. The work stops where that ends, and goes on from there once there is more. */
#include <string.h>
#include "codec.h"
#include "bits.h"
#include "halve.h"
#include "player.h"
#include "audio.h"

#define BLOCK 9216 /* samples, at most */
#define PAST 32    /* samples the next one is foretold from, at most */
#define STEP 64    /* samples unpacked at a time */
#define HEAD 16    /* bytes of a block's header, at most */
#define LONGEST 32768 /* bits of a number: more must be damage. Half of song_in, so it does not depend on how full that is */

struct flac {
	int16_t first[BLOCK];   /* the first channel of the block, its upper 16 bits */
	int32_t x[PAST + STEP]; /* the channel being unpacked: its past, then the `had` samples just made, of which `taken` are used up */
	int32_t coef[PAST];
	uint32_t total, bps, max; /* of the song: samples, bits a sample, samples a block at most */
	uint32_t made;            /* samples in the piece that is being filled */
	uint32_t bit;             /* bits of song_in from song.at on that are used up, 0 to 7 between two calls */
	uint32_t size, mode, ch, done; /* the block: samples (0 = none open), how the channels are combined, the one it is at, samples of that used up */
	uint32_t part, left;      /* samples in a group with a parameter of its own, and until the next group */
	uint32_t sought, place;   /* the second that flac_find() was asked for last, and where that is; 0 = nowhere yet */
	int open, had, taken, order, shift, wasted, param, plain; /* the channel; plain = `param` bits for each number, not Rice's code */
};
static struct flac *const f = (struct flac *)codec_mem;
_Static_assert(sizeof(struct flac) <= CODEC_MEM, "size");
static uint8_t more[BLOCK]; /* what f->first has no room for, with more than 16 bits: the next 8. Behind the decoder's code (link.ld) */

/* ---------- reading bits ---------- */

/* For headers. Behind the end of song_in there are only zeros; the caller sees by f->bit that it went too far. */
static uint32_t get(int n)
{
	if (f->bit + 32 <= song.fill * 8)
		return take(song_in + song.at, &f->bit, n);
	uint32_t v = 0;
	for (; n--; f->bit++)
		v = v << 1 | (f->bit < song.fill * 8 ? song_in[song.at + (f->bit >> 3)] >> (~f->bit & 7) & 1 : 0);
	return v;
}

/* ---------- a block ---------- */

struct head { uint32_t size, mode, at; /* its first sample */ };

/* Length of the header at p, 0 = that is none. Everything it says twice has to be right. */
static int head(const uint8_t *p, struct head *h)
{
	static const uint16_t rate[12] = { 0, 3528, 7056, 7680, 320, 640, 882, 960, 1280, 1764, 1920, 3840 }; /* 25 Hz */
	static const uint8_t bits[8] = { 0, 8, 12, 0xff, 16, 20, 24, 32 };
	uint32_t size = p[2] >> 4, hz = p[2] & 15, b = bits[p[3] >> 1 & 7], v = p[4], sum = 0;
	int n = 5, ones = __builtin_clz(~(v << 24));
	h->mode = p[3] >> 4;
	if (p[0] != 0xff || (p[1] & 0xfe) != 0xf8 || p[3] & 1 || !size || hz == 15 || h->mode > 10 || ones == 1 || ones > 7)
		return 0;
	if ((h->mode < 8 ? h->mode + 1 : 2) != song.channels || (b && b != f->bps) || (hz && hz < 12 && rate[hz] * 25u != FILE_HZ))
		return 0;
	for (v &= 0x7fu >> ones; ones > 1; ones--, n++) {
		if ((p[n] & 0xc0) != 0x80)
			return 0;
		v = v << 6 | (p[n] & 63);
	}
	h->size = size == 1 ? 192 : size < 6 ? 576u << (size - 2) : 256u << (size & 7);
	if (size == 6 || size == 7) {
		h->size = p[n++];
		if (size == 7)
			h->size = h->size << 8 | p[n++];
		h->size++;
	}
	n += hz < 12 ? 0 : hz == 12 ? 1 : 2;
	for (int i = 0; i < n; i++) {
		sum ^= p[i];
		for (int k = 0; k < 8; k++)
			sum = sum << 1 ^ (sum & 0x80 ? 0x107 : 0);
	}
	if (sum != p[n] || h->size > f->max)
		return 0;
	h->at = p[1] & 1 ? v : v * f->max; /* the block's number, if all have the same size */
	return n + 1;
}

/* Goes to the next block, wherever it begins. 0 = not in what is there */
static int block_open(void)
{
	struct head h;
	int n;
	if (f->bit)
		song_used(1);
	f->bit = 0;
	for (;; song_used(1)) {
		if (song.fill < HEAD && (song.pos < song.end || !song.fill))
			return 0;
		if (song_in[song.at] == 0xff && (n = head(song_in + song.at, &h)) && (uint32_t)n <= song.fill)
			break;
	}
	song_used((uint32_t)n);
	f->size = h.size;
	f->mode = h.mode;
	f->ch = f->done = 0;
	f->open = 0;
	song.base = 0;
	song.played = (h.at >> song.halved) - f->made; /* the time is always exact */
	return 1;
}

static void group(void) /* the parameter of the next one */
{
	int wide = f->open == 2;
	f->param = (int)get(4 + wide);
	f->plain = f->param == (wide ? 31 : 15);
	if (f->plain)
		f->param = (int)get(5);
}

/* How the next channel is packed. 0 = damaged */
static int channel_read(void)
{
	static const int8_t fixed[5][4] = { { 0 }, { 1 }, { -1, 2 }, { 1, -3, 3 }, { -1, 4, -6, 4 } };
	int bits = (int)f->bps + (f->mode == 9 ? !f->ch : f->mode > 7 && f->ch), bad = (int)get(1), type = (int)get(6), i;
	f->wasted = (int)get(1);
	while (f->wasted && f->wasted < bits && !get(1))
		f->wasted++;
	bits -= f->wasted;
	f->order = type < 2 ? !type : type < 32 ? type - 8 : type - 31;
	if (bad || bits < 1 || f->wasted >= (int)f->bps || (type > 1 && type < 8) || (type > 12 && type < 32) || (uint32_t)f->order > f->size)
		return 0;
	for (i = 0; i < f->order; i++)
		f->x[PAST + i] = extend(get(bits), bits);
	f->had = f->order;
	f->taken = f->shift = 0;
	f->open = 1;
	if (type < 2) { /* always the same, or not packed at all */
		f->coef[0] = 1;
		f->param = type ? bits : 0;
		f->plain = 1;
		f->left = f->size - (uint32_t)f->order;
		return 1;
	}
	if (type < 32) {
		for (i = 0; i < f->order; i++)
			f->coef[i] = fixed[f->order][i];
	} else {
		int wide = (int)get(4) + 1;
		f->shift = extend(get(5), 5);
		if (wide == 16 || f->shift < 0)
			return 0;
		for (i = f->order; i--;) /* in the order of the past */
			f->coef[i] = extend(get(wide), wide);
	}
	uint32_t way = get(2), n = get(4);
	f->part = f->size >> n;
	if (way > 1 || f->part << n != f->size || f->part < (uint32_t)f->order)
		return 0;
	f->open = (int)way + 1;
	group();
	f->left = f->part - (uint32_t)f->order;
	return 1;
}

/* 1 = done, 0 = not all there yet, -1 = damaged */
static int channel_open(void)
{
	uint32_t from = f->bit;
	int good = channel_read();
	if (f->bit <= song.fill * 8)
		return good ? 1 : -1;
	f->bit = from;
	f->open = 0;
	return 0;
}

/* What the samples of the past let expect, each with its weight */
static inline int64_t expected(const int32_t *weight, const int32_t *past, int n)
{
	int64_t sum = 0;
	for (; n >= 4; n -= 4, weight += 4, past += 4) {
		sum += (int64_t)weight[0] * past[0];
		sum += (int64_t)weight[1] * past[1];
		sum += (int64_t)weight[2] * past[2];
		sum += (int64_t)weight[3] * past[3];
	}
	for (; n; n--)
		sum += (int64_t)*weight++ * *past++;
	return sum;
}

/* Makes up to n samples of one group at x, with their past before them: how many are there. f->bit goes on behind the last one. *damaged: what comes next makes
 * no sense. Not inlined, so this loop has all registers for itself: 5 % less work for the whole decoder */
__attribute__((noinline)) static uint32_t samples(int32_t *x, uint32_t n, uint32_t end, int *damaged)
{
	const uint8_t *in = song_in + song.at;
	const int32_t *coef = f->coef;
	int order = f->order, shift = f->shift, top = (int)f->bps - f->wasted; /* the sign, with the one bit more of a difference */
	int k = f->param, plain = f->plain;
	uint32_t at = f->bit, i = 0;
	int bad = 0;
	for (; i < n; i++) {
		uint32_t p = at, w, q = 0;
		int32_t v;
		if (plain) {
			v = extend(take(in, &p, k), k);
		} else { /* Rice: as many zeros as the number's upper part says, a 1, and its lower k bits */
			while (!(w = peek(in, p)) && p < end) {
				q += 32 - (p & 7);
				p += 32 - (p & 7);
			}
			bad = q > LONGEST;
			if (!w || bad)
				break;
			int zeros = __builtin_clz(w);
			p += (uint32_t)zeros + 1;
			q = (q + (uint32_t)zeros) << k;
			if (zeros + k < 25) { /* all of it is in this word */
				q |= w << zeros << 1 >> 1 >> (31 - k);
				p += (uint32_t)k;
			} else {
				q |= take(in, &p, k);
			}
			v = (int32_t)(q >> 1) ^ -(int32_t)(q & 1);
		}
		if (p > end) /* what was read behind it does not matter */
			break;
		v = (int32_t)((uint32_t)v + (uint32_t)(expected(coef, x - order, order) >> shift));
		bad = v >> top != v >> 31; /* louder than loud: rather nothing than noise */
		if (bad)
			break;
		*x++ = v;
		at = p;
	}
	f->bit = at;
	*damaged = bad;
	return i;
}

/* Makes the channel's next samples, up to STEP: how many. 0 = nothing without more of the file, -1 = damaged */
static int unpack(void)
{
	uint32_t end = song.fill * 8, want = f->size - f->done, n = 0;
	int bad = 0;
	memmove(f->x, f->x + f->had, PAST * sizeof(f->x[0]));
	f->had = f->taken = 0;
	if (want > STEP)
		want = STEP;
	while (n < want) {
		if (!f->left) {
			uint32_t from = f->bit;
			group();
			if (f->bit > end) { /* again, when there is more of the file */
				f->bit = from;
				break;
			}
			f->left = f->part;
		}
		uint32_t m = want - n < f->left ? want - n : f->left, i = samples(f->x + PAST + n, m, end, &bad);
		n += i;
		f->left -= i;
		if (i < m)
			break;
	}
	song_used(f->bit >> 3);
	f->bit &= 7;
	f->had = (int)n;
	return bad && !n ? -1 : f->had;
}

/* ---------- to 16 bits ---------- */

static inline int16_t to16(uint32_t v) { return (int16_t)((int32_t)v > 0x7fff7fff ? 0x7fff : (int32_t)(v + 0x8000) >> 16); }

/* The next n samples of the channel: kept, or combined with the ones kept and put into the piece. A number fills 32 bits from
 * the top here, however many the song has. A difference between the channels needs one more: what is lost at the top returns
 * as the sum is cut off there too. So all of it is exact, and only what comes out is rounded. */
__attribute__((noinline)) static void use(int16_t *to, uint32_t n) /* noinline: quicker, with all registers for it */
{
	const int32_t *x = f->x + PAST + f->taken, *end = x + n;
	int16_t *kept = f->first + f->done;
	uint8_t *rest = more + f->done;
	int mode = (int)f->mode, up = 32 - (int)f->bps + f->wasted, fine = f->bps > 16;
	if (f->ch + 1 < song.channels) {
		while (x < end) {
			uint32_t v = (uint32_t)*x++ << up;
			*kept++ = (int16_t)(v >> 16);
			if (fine)
				*rest++ = (uint8_t)(v >> 8);
		}
		return;
	}
	to += f->made * song.channels;
	up -= mode == 10;
	uint32_t odd = 1u << (31 - f->bps);
	while (x < end) {
		uint32_t b = (uint32_t)*x++ << up;
		if (song.channels == 2) {
			uint32_t a = (uint32_t)*kept++ << 16 | (fine ? (uint32_t)*rest++ << 8 : 0), l = a;
			if (mode == 8) { /* left and difference, */
				b = a - b;
			} else if (mode == 9) { /* difference and right, */
				l = a + b;
			} else if (mode == 10) { /* average, cut off where it was not whole, and half the difference */
				a += b & odd;
				l = a + b;
				b = a - b;
			}
			*to++ = to16(l);
		}
		*to++ = to16(b);
	}
}

static int flac_whole(void) { return song.fill >= 1024 || song.pos >= song.end; }

static int flac_frame(int16_t *to)
{
	for (uint32_t work = 0; work < 2 * PIECE;) {
		int ok = f->size || block_open();
		if (ok && !f->open)
			ok = channel_open();
		if (ok > 0 && f->taken == f->had)
			ok = unpack();
		if (ok < 0) { /* damaged: on with the next block */
			f->size = 0;
			f->bit = song.fill != 0;
			continue;
		}
		if (!ok) {
			uint32_t n = song.pos >= song.end ? f->made : 0; /* the end of the song */
			if (n)
				f->made = 0;
			return (int)n;
		}
		int last = f->ch + 1 == song.channels;
		uint32_t n = (uint32_t)(f->had - f->taken);
		if (last && n > PIECE - f->made)
			n = PIECE - f->made;
		use(to, n);
		f->taken += (int)n;
		f->done += n;
		work += n;
		if (f->done == f->size) {
			f->done = 0;
			f->open = f->had = f->taken = 0;
			f->ch++;
			if (last)
				f->size = 0;
		}
		if (last && (f->made += halve(to + f->made * song.channels, n)) == PIECE) {
			f->made = 0;
			return PIECE;
		}
	}
	return -1;
}

/* ---------- the file ---------- */

/* "NAME=text": the text, 0 = another name */
ONCE static const uint8_t *named(const uint8_t *p, uint32_t len, const char *name)
{
	for (; *name; name++, p++, len--)
		if (!len || (*p & ~(*p >= 'a' && *p <= 'z' ? 32 : 0)) != *name)
			return 0;
	return p;
}

ONCE static void comments(uint32_t len)
{
	const uint8_t *p = song_in, *t;
	UINT br;
	if (f_read(&song_file, song_in, len < INBUF ? len : INBUF, &br) != FR_OK || br < 8 || le32(p) > br - 8)
		return;
	uint32_t at = 4 + le32(p), n = le32(p + at), l;
	for (at += 4; n && at + 4 <= br; at += l, n--) {
		l = le32(p + at);
		at += 4;
		if (l > br - at)
			break;
		if ((t = named(p + at, l, "TITLE=")) && !player_title[0])
			tag_text(player_title, sizeof(player_title), t, l - 6);
		else if ((t = named(p + at, l, "ARTIST=")) && !player_artist[0])
			tag_text(player_artist, sizeof(player_artist), t, l - 7);
	}
}

/* The first block from *at on, up to `end`, that begins after sample `from` and before `to`, or with `last` the last of them before
 * one that does not: 1 = found, at *at. With song_in. No block is longer than 128 KB: without one the file is damaged there. */
ONCE static int block_from(uint32_t *at, uint32_t end, uint32_t from, uint32_t to, struct head *h, int last)
{
	struct head b;
	int found = 0;
	for (uint32_t p = *at, n = 0; p < end && n < 16; p += INBUF - HEAD, n++) {
		UINT br;
		if (f_lseek(&song_file, p) != FR_OK || f_read(&song_file, song_in, INBUF, &br) != FR_OK)
			break;
		for (uint32_t k = 0; k + HEAD <= br; k++)
			if (song_in[k] == 0xff && head(song_in + k, &b) && b.at > from) {
				if (b.at < to) {
					*h = b;
					*at = p + k;
					from = b.at;
					found = 1;
				}
				if (found && (!last || b.at >= to))
					return 1;
			}
	}
	return found;
}

ONCE static int flac_open(void)
{
	uint8_t h[34];
	UINT br;
	memset(f, 0, sizeof(*f));
	tag_id3();
	uint32_t at = (uint32_t)f_tell(&song_file) + 4;
	song.end = (uint32_t)f_size(&song_file);
	if (f_read(&song_file, h, 4, &br) != FR_OK || br != 4 || memcmp(h, "fLaC", 4))
		return 0;
	for (int last = 0, n = 0; !last; n++) {
		if (n > 100 || f_lseek(&song_file, at) != FR_OK || f_read(&song_file, h, 4, &br) != FR_OK || br != 4)
			return 0;
		uint32_t len = (uint32_t)h[1] << 16 | h[2] << 8 | h[3];
		last = h[0] >> 7;
		at += 4;
		if (at >= song.end || len >= song.end - at)
			return 0;
		if ((h[0] & 0x7f) == 0) {
			if (len < 34 || f_read(&song_file, h, 34, &br) != FR_OK || br != 34)
				return 0;
			f->max = (uint32_t)h[2] << 8 | h[3];
			song.hz = (uint32_t)h[10] << 12 | h[11] << 4 | h[12] >> 4;
			song.channels = (h[12] >> 1 & 7) + 1u;
			f->bps = ((h[12] & 1u) << 4 | h[13] >> 4) + 1;
			f->total = h[13] & 15 ? 0 : (uint32_t)h[14] << 24 | h[15] << 16 | h[16] << 8 | h[17];
		} else if ((h[0] & 0x7f) == 4) {
			comments(len);
		}
		at += len;
	}
	if (!f->max || f->max > BLOCK || song.channels > 2 || f->bps < 4 || f->bps > 24 || !audio_divider(song.hz))
		return 0;
	halve_open();
	song.start = at;
	if (!f->total) { /* it was not known yet when the file was begun: from the last block, then */
		struct head b;
		if (song.end - at > 8 * INBUF)
			at = song.end - 8 * INBUF;
		if (!block_from(&at, song.end, 0, 0xffff0000, &b, 1)) /* the sum stays below 2^32 */
			return 0;
		f->total = b.at + b.size;
	}
	song.exact = 1;
	player_total_secs = f->total / FILE_HZ;
	song.kbps = (uint32_t)((uint64_t)(song.end - song.start) * FILE_HZ / f->total / 125);
	return 1;
}

/* The place of the block with that time in it, or of one a quarter of a second before at most. How far into the file that is can
 * only be guessed: looks what time it is there, and guesses again. */
ONCE static uint32_t flac_find(uint32_t t)
{
	struct head h;
	uint32_t lo = song.start, hi = song.end, from = 0, want = t * FILE_HZ, to = f->total, at;
	f->size = f->made = f->bit = 0;
	halve_afresh();
	f->open = f->had = f->taken = 0;
	if (f->place && f->sought == t) /* a part that repeats: there is no time to look for it each time */
		return f->place;
	for (int i = 1; i < 40 && hi - lo > 3 * INBUF && want - from >= FILE_HZ / 4 && to > want; i++) {
		at = lo + (i & 1 ? (uint32_t)((uint64_t)(hi - lo) * (want - from) / (to - from)) : (hi - lo) / 2);
		uint32_t guess = at = at > lo + INBUF ? at - INBUF : lo + 1; /* rather a little too early */
		if (!block_from(&at, hi, from, to, &h, 0)) {
			hi = guess;
		} else if (h.at <= want) {
			lo = at;
			from = h.at;
		} else {
			hi = guess;
			to = h.at;
		}
	}
	at = lo + 1;
	if (hi - lo <= 3 * INBUF && block_from(&at, song.end, from, want + 1, &h, 1)) /* close: one after the other */
		lo = at;
	if (!f_error(&song_file)) {
		f->sought = t;
		f->place = lo;
	}
	return lo;
}

static int flac_spare(struct spare *s)
{
	uint32_t used = (f->max + 1) & ~1u; /* no block of this song is longer */
	s[0] = (struct spare){ (uint8_t *)(f->first + used), (BLOCK - used) * 2 };
	s[1] = (struct spare){ (uint8_t *)codec_more, CODEC_MORE };
	s[2] = (struct spare)BEHIND(flac_end, 7300);
	return 3;
}

const struct codec codec_flac = { 700, flac_open, flac_whole, flac_frame, flac_find, 1, 0, flac_spare };
