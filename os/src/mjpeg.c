/* See mjpeg.h.
 *
 * Turning and mirroring cost nothing. A block of 8x8 coefficients put together with its rows and columns exchanged gives a turned
 * block, and one with every second coefficient negated a mirrored one. The table that says where a coefficient goes and what it is
 * multiplied with (put[]) does both.
 *
 * The rest works on two or four numbers at a time, with the DSP instructions of the processor. On a computer plain C does the
 * same, to the bit. */
#include <string.h>
#include "mjpeg.h"
#include "codec.h"
#include "gfx.h"
#include "jpeg_usual.h"

#define FAST __attribute__((optimize("O2"), noinline)) /* each with all the registers for itself */
#define INLINE static inline __attribute__((always_inline))
typedef uint32_t __attribute__((aligned(1), may_alias)) word;
typedef uint16_t __attribute__((aligned(1), may_alias)) half;

/* ---- two numbers of 16 bits, or four of 8, in a word ---- */
#ifdef __arm__
#include <arm_acle.h>
#define TWO(name, code) \
	INLINE uint32_t name(uint32_t a, uint32_t b) { uint32_t r; __asm__(code : "=r"(r) : "r"(a), "r"(b)); return r; }
TWO(times_low, "smulwb %0, %1, %2")
TWO(times_high, "smulwt %0, %1, %2")
TWO(shifted, "lsl.w %0, %1, %2")
TWO(count, "uxtah %0, %1, %2")
TWO(low2, "pkhbt %0, %1, %2, lsl #16")
TWO(high2, "pkhtb %0, %2, %1, asr #16")
TWO(product, "smultt %0, %1, %2")
INLINE uint32_t add2(uint32_t a, uint32_t b) { return (uint32_t)__qadd16((int32_t)a, (int32_t)b); }
INLINE uint32_t sub2(uint32_t a, uint32_t b) { return (uint32_t)__qsub16((int32_t)a, (int32_t)b); }
INLINE uint32_t mean2(uint32_t a, uint32_t b) { return (uint32_t)__shadd16((int32_t)a, (int32_t)b); }
INLINE uint32_t add4(uint32_t a, uint32_t b) { return (uint32_t)__qadd8((int32_t)a, (int32_t)b); }
INLINE uint32_t within2(uint32_t a) { return (uint32_t)__ssat16((int32_t)a, 14); }
INLINE uint32_t masked(uint32_t a, uint32_t m) { uint32_t r; __asm__("and %0, %1, %2" : "=r"(r) : "r"(a), "I"(m)); return r; } /* no register for it */
INLINE uint32_t swapped(uint32_t a) { return __rev16(a); }
INLINE uint32_t any_ff(uint32_t a) { return __uqsub8(a, 0xfefefefe); }
INLINE int32_t both(uint32_t a, uint32_t b, int32_t sum) { return __smlad((int32_t)a, (int32_t)b, sum); }
#else
INLINE int32_t at_most(int32_t v, int32_t most) { return v > most ? most : v < -most - 1 ? -most - 1 : v; }
INLINE int32_t lo(uint32_t a) { return (int16_t)a; }
INLINE int32_t hi(uint32_t a) { return (int16_t)(a >> 16); }
INLINE uint32_t two(int32_t a, int32_t b) { return (uint16_t)a | (uint32_t)b << 16; }
INLINE uint32_t times_low(uint32_t k, uint32_t a) { return (uint32_t)((int64_t)(int32_t)k * lo(a) >> 16); }
INLINE uint32_t times_high(uint32_t k, uint32_t a) { return (uint32_t)((int64_t)(int32_t)k * hi(a) >> 16); }
INLINE uint32_t shifted(uint32_t a, uint32_t by) { return (uint8_t)by > 31 ? 0 : a << (uint8_t)by; }
INLINE uint32_t count(uint32_t a, uint32_t b) { return a + (uint16_t)b; }
INLINE uint32_t low2(uint32_t a, uint32_t b) { return (uint16_t)a | b << 16; }
INLINE uint32_t high2(uint32_t a, uint32_t b) { return a >> 16 | (b & 0xffff0000); }
INLINE uint32_t add2(uint32_t a, uint32_t b) { return two(at_most(lo(a) + lo(b), 32767), at_most(hi(a) + hi(b), 32767)); }
INLINE uint32_t sub2(uint32_t a, uint32_t b) { return two(at_most(lo(a) - lo(b), 32767), at_most(hi(a) - hi(b), 32767)); }
INLINE uint32_t mean2(uint32_t a, uint32_t b) { return two((lo(a) + lo(b)) >> 1, (hi(a) + hi(b)) >> 1); }
INLINE uint32_t add4(uint32_t a, uint32_t b)
{
	uint32_t r = 0;
	for (int i = 0; i < 32; i += 8)
		r |= (uint32_t)(uint8_t)at_most((int8_t)(a >> i) + (int8_t)(b >> i), 127) << i;
	return r;
}
INLINE uint32_t within2(uint32_t a) { return two(at_most(lo(a), 8191), at_most(hi(a), 8191)); }
INLINE uint32_t product(uint32_t a, uint32_t b) { return (uint32_t)(hi(a) * hi(b)); }
INLINE uint32_t masked(uint32_t a, uint32_t m) { return a & m; }
INLINE uint32_t swapped(uint32_t a) { return (a >> 8 & 0xff) | (a << 8 & 0xff00); }
INLINE uint32_t any_ff(uint32_t a) { return (a & 0xff) == 0xff || (a >> 8 & 0xff) == 0xff; }
INLINE int32_t both(uint32_t a, uint32_t b, int32_t sum) { return (int32_t)((uint32_t)sum + (uint32_t)(lo(a) * lo(b)) + (uint32_t)(hi(a) * hi(b))); }
#endif

/* ---- bits ---- */
struct mjpeg mjpeg;

/* While 8 bits or more are used up. The picture ends at a marker: zeros from there on. */
static void fill(void)
{
	while (mjpeg.used >= 8) {
		uint32_t b = *mjpeg.p;
		if (b != 0xff)
			mjpeg.p++;
		else if (!mjpeg.p[1])
			mjpeg.p += 2;
		else
			b = 0, mjpeg.over++;
		mjpeg.used -= 8;
		mjpeg.bits |= b << mjpeg.used;
	}
}

/* ---- Huffman codes ---- */
struct code {
	uint32_t sum;       /* of what it was made from; 0 = nothing */
	uint32_t below[18]; /* codes of that length, or shorter, are below this (as the first of 16 bits); the last: all are */
	uint16_t from[17];  /* where they stand among the symbols, less the first of them; all by 16 bits */
	uint8_t symbol[162];
};
static struct code codes[4]; /* two for the first coefficient of a block, two for the others */
/* What the next bits mean: value << 16 | (zeros before it + 1) << 8 | how many of them that is. If it takes more bits than are
 * looked up: RARE, and the length of the code in the upper half. */
#define LOOK 10
#define LOOK_FIRST 8
_Static_assert(4 << LOOK <= CODEC_MORE && 4 << LOOK <= sizeof(song_wide), "size");
static uint32_t *const ahead[2] = { codec_more, (uint32_t *)(void *)song_wide };
static uint32_t ahead_first[2][1 << LOOK_FIRST];
#define LAST (64u << 8) /* the rest of the block is empty */
#define RARE (128u << 8)

static int32_t number(uint32_t v, uint32_t bits) { return bits && v < 1u << (bits - 1) ? (int32_t)v + 1 - (1 << bits) : (int32_t)v; }

/* counts: how many codes there are of 1 to 16 bits. 0 = that cannot be */
static int build(int which, const uint8_t *counts, const uint8_t *symbols, uint32_t sum)
{
	struct code *c = &codes[which];
	uint32_t next = 0, n = 0, bits = which < 2 ? LOOK_FIRST : LOOK, *look = which < 2 ? ahead_first[which] : ahead[which & 1];
	if (c->sum == sum)
		return 1;
	c->sum = 0;
	for (uint32_t len = 1; len <= 16; len++) {
		uint32_t step = 0x10000u >> len;
		c->from[len] = (uint16_t)(n - (next >> (16 - len)));
		for (int i = counts[len - 1]; i; i--, next += step) {
			if (n >= sizeof(c->symbol) || next + step > 0x10000)
				return 0;
			uint32_t s = c->symbol[n++] = *symbols++, size = s & 15, left = bits - len;
			for (uint32_t v = 0; len <= bits && v < 1u << left; v++)
				look[(next >> (16 - bits)) + v] = size > left ? RARE | len << 16 :
					(uint32_t)number(v >> (left - size), size) << 16 | (which < 2 ? 0 : s ? ((s >> 4) + 1) << 8 : LAST) | (len + size);
		}
		c->below[len] = next;
		if (len == bits)
			for (uint32_t i = next >> (16 - bits); i < 1u << bits; i++)
				look[i] = RARE | (bits + 1) << 16;
	}
	c->below[17] = ~0u;
	c->sum = sum;
	return 1;
}

/* A code of at least len bits, and the number behind it: as ahead[] has it, but without the length */
static uint32_t rare(const struct code *c, uint32_t len)
{
	uint32_t now = mjpeg.bits >> 16;
	while (now >= c->below[len])
		len++;
	if (len > 16) {
		mjpeg.over += 100;
		return LAST;
	}
	uint32_t s = c->symbol[(uint16_t)((now >> (16 - len)) + c->from[len])], size = s & 15;
	mjpeg.bits <<= len;
	mjpeg.used += len;
	fill();
	now = mjpeg.bits >> 16 >> (16 - size);
	mjpeg.bits <<= size;
	mjpeg.used += size;
	return (uint32_t)number(now, size) << 16 | (s ? ((s >> 4) + 1) << 8 : LAST);
}

/* What pictures without tables of their own use (jpeg_usual.h). all: in place of those there are, too; otherwise only where there are
 * none, as in a damaged picture. */
static void build_usual(int all)
{
	uint8_t s[162];
	for (int t = 0; t < 4; t++) {
		if (codes[t].sum == 1 || (codes[t].sum && !all))
			continue;
		usual_symbols(t, s);
		build(t, usual_counts[t], s, 1);
	}
}

/* ---- the picture ---- */
#define TILE 32 /* pixels in a line of tile[] */

struct part {
	uint8_t id, n[2];  /* blocks of it in a unit, both ways */
	uint8_t q, dc, ac; /* its tables */
	uint8_t keep[2];   /* how many coefficients the pixels take that are wanted, across and down the display */
	uint8_t even;      /* they are as many as the pixels of a block then: 8, 4 or 2 */
	int32_t before;    /* the first coefficient of the block before */
	uint32_t put[64];  /* factor << 16 | place in the block */
};
static struct {
	int parts, every;  /* units between two marks to find the way again; 0 = none */
	int turned;
	int even;          /* all parts are */
	int rows, left;    /* rows of units so far; units until the next mark */
	uint8_t q[4][64];
	struct part part[3];
	int blocks;        /* in a unit, one after the other: their part, where in the unit they are, and where in tile[] */
	struct { uint8_t part, x, y; int16_t at; } block[16];
	/* where in the unit each of its pixels on the display is, and the middle of every two: block << 8 | eighths of a pixel */
	uint16_t place[2][TILE], mid[2][TILE / 2];
} pic;
/* The unit in work as it will lie on the display: the brightness, and below it the two colours side by side. 0 is the middle;
 * 6 bits are behind the point. */
static int16_t tile[TILE + TILE / 2][TILE];

/* Puts together the next block. Returns the number of its last coefficient. */
FAST static int block(struct part *part, int16_t *c)
{
	const uint32_t *look = ahead[part->ac], *put = part->put;
	for (word *w = (word *)c; w < (word *)c + 32; w += 4)
		w[0] = w[1] = w[2] = w[3] = 0;
	uint32_t bits = mjpeg.bits, used = mjpeg.used, e = ahead_first[part->dc][bits >> (32 - LOOK_FIRST)];
	const uint8_t *p = mjpeg.p;
	if (__builtin_expect(e & RARE, 0)) {
		e = rare(&codes[part->dc], e >> 16);
		p = mjpeg.p, bits = mjpeg.bits, used = mjpeg.used;
	} else {
		bits = shifted(bits, e);
		used += (uint8_t)e;
	}
	part->before = (int16_t)(part->before + ((int32_t)e >> 16));
	goto first;
	for (;;) {
		e = look[bits >> (32 - LOOK)];
		bits = shifted(bits, e);
		used = count(used, e); /* above its lowest 8 bits: the number of the coefficient */
first:
		if (used & 16) {
			uint32_t w = *(const half *)p;
			if (__builtin_expect(any_ff(w), 0)) {
				mjpeg.p = p, mjpeg.bits = bits, mjpeg.used = (uint8_t)used;
				fill();
				p = mjpeg.p, bits = mjpeg.bits, used = (used & ~255u) + mjpeg.used;
			} else {
				p += 2;
				used -= 16;
				bits |= shifted(swapped(w), used);
			}
		}
		if (__builtin_expect(used >= 63 << 8, 0)) {
			if (used < RARE)
				break;
			mjpeg.p = p, mjpeg.bits = bits, mjpeg.used = (uint8_t)used;
			e = rare(&codes[2 + part->ac], e >> 16);
			p = mjpeg.p, bits = mjpeg.bits, used = ((used - RARE) & ~255u) + (e & 0xff00) + mjpeg.used;
			goto first;
		}
		uint32_t to = put[used >> 8];
		*(int16_t *)(void *)((char *)c + (uint16_t)to) = (int16_t)((int32_t)product(e, to) >> 3);
	}
	mjpeg.p = p, mjpeg.bits = bits, mjpeg.used = (uint8_t)used;
	c[0] = (int16_t)((part->before * ((int32_t)put[0] >> 16) >> 3) + 32);
	if (used >= 64 << 8)
		return (int)(used >> 8) - 64;
	*(int16_t *)(void *)((char *)c + (uint16_t)put[63]) = (int16_t)((int32_t)product(e, put[63]) >> 3);
	return 63;
}

INLINE uint32_t times2(uint32_t a, uint32_t k) { return low2(times_low(k, a), times_high(k, a)); }

/* The cosine transform of n numbers four words apart, for two columns at once; put[] holds the rest of its factors. For eight that
 * is the way of Arai, Agui and Nakajima, in an order that the registers are enough for. Four and two are for a picture of half and
 * of a quarter of the size: more coefficients than that cannot be seen there. */
INLINE void transform(int n, const word *a, word *r, int step)
{
	uint32_t p = a[0], q = a[4], s = a[8], t = a[12];
	if (n == 2) {
		r[0] = add2(p, q), r[step] = sub2(p, q);
		return;
	}
	if (n == 4) {
		uint32_t e0 = add2(p, s), e1 = sub2(p, s), o0 = add2(q, times2(t, 27146)), o1 = sub2(times2(q, 27146), t);
		r[0] = add2(e0, o0), r[3 * step] = sub2(e0, o0), r[step] = add2(e1, o1), r[2 * step] = sub2(e1, o1);
		return;
	}
	uint32_t u = a[16], v = a[24];
	uint32_t d = sub2(p, u), e = add2(p, u);
	u = sub2(s, v), v = add2(s, v);
	u = sub2(times2(u, 92682), v);
	uint32_t e0 = add2(e, v), e3 = sub2(e, v), e1 = add2(d, u), e2 = sub2(d, u);
	s = a[20], v = a[28];
	uint32_t x = add2(s, t), y = add2(q, v);
	s = sub2(s, t), q = sub2(q, v);
	uint32_t o0 = add2(y, x);
	y = times2(sub2(y, x), 92682);
	t = times2(add2(s, q), 121095);
	uint32_t o1 = sub2(sub2(t, times2(s, 171254)), o0), o2 = sub2(y, o1), o3 = add2(sub2(times2(q, 70936), t), o2);
	r[0] = add2(e0, o0), r[7 * step] = sub2(e0, o0), r[step] = add2(e1, o1), r[6 * step] = sub2(e1, o1);
	r[2 * step] = add2(e2, o2), r[5 * step] = sub2(e2, o2), r[4 * step] = add2(e3, o3), r[3 * step] = sub2(e3, o3);
}

/* Coefficients to a block of pixels, 8, 4 or 2 each way. The coefficients lie column by column. */
INLINE void pixels(const int16_t *c, int last, int16_t *to, int wide, int high)
{
	word r[8], half_way[32], *m = half_way;
	const word *from = (const word *)c;
	if (!last) {
		uint32_t v = low2(from[0], from[0]);
		for (; high; high--, to += TILE)
			for (int x = 0; x < wide; x += 2)
				*(word *)(to + x) = v;
		return;
	}
	for (int y = 0; y < high; y += 2, from++, m += 8) {
		if ((y == 2 && last < 3) || (y == 4 && last < 10) || (y == 6 && last < 21)) { /* nothing from here on */
			memset(m, 0, (size_t)(half_way + 4 * high - m) * 4);
			break;
		}
		transform(wide, from, r, 1);
		m[0] = low2(r[0], r[1]), m[4] = high2(r[0], r[1]);
		if (wide > 2)
			m[1] = low2(r[2], r[3]), m[5] = high2(r[2], r[3]);
		if (wide > 4) {
			m[2] = low2(r[4], r[5]), m[6] = high2(r[4], r[5]);
			m[3] = low2(r[6], r[7]), m[7] = high2(r[6], r[7]);
		}
	}
	for (int x = 0; x < wide / 2; x++)
		transform(high, half_way + x, (word *)(to + 2 * x), TILE / 2);
}
FAST static void all_pixels(const int16_t *c, int last, int16_t *to) { pixels(c, last, to, 8, 8); }
FAST static void fewer_pixels(const int16_t *c, int last, int16_t *to, int wide, int high) { pixels(c, last, to, wide, high); }

/* For pictures in any other size: the wave of each coefficient, at every eighth of a pixel */
static int16_t wave[65][8];

static void make_waves(void)
{
	float c[128];
	c[0] = 1, c[1] = 0.998795456f;
	for (int i = 2; i < 128; i++)
		c[i] = 2 * c[1] * c[i - 1] - c[i - 2];
	for (int i = 0; i < 65; i++)
		for (int k = 0; k < 8; k++)
			wave[i][k] = (int16_t)(k ? 4096 * c[i * k & 127] / c[4 * k] : 4096);
}

/* Coefficients to those pixels that are wanted: more than the file has, or fewer. Of the unit's w x h places it fills in those that
 * are in block x, y of the part. */
FAST static void sample(const struct part *part, const int16_t *c, int last, const uint16_t *across, int w, int x, const uint16_t *down, int h, int y, int16_t *to)
{
	int most = last < 3 ? 2 : last < 10 ? 4 : 8, m = part->keep[0] < most ? part->keep[0] : most, n = part->keep[1] < most ? part->keep[1] : most;
	uint32_t row[4];
	while (w && *across >> 8 != x)
		w--, across++, to++;
	while (w && across[w - 1] >> 8 != x)
		w--;
	for (; h; h--, down++, to += TILE) {
		if (*down >> 8 != y)
			continue;
		const word *v = (const word *)wave[*down & 255], *from = (const word *)c;
		for (int k = 0; k < m; k += 2) {
			int32_t s[2];
			for (int i = 0; i < 2; i++, from += 4) {
				s[i] = both(from[0], v[0], 2048);
				if (n > 2)
					s[i] = both(from[1], v[1], s[i]);
				if (n > 4)
					s[i] = both(from[2], v[2], both(from[3], v[3], s[i]));
			}
			row[k / 2] = low2((uint32_t)(s[0] >> 12), (uint32_t)(s[1] >> 12));
		}
		for (int i = 0; i < w; i++) {
			v = (const word *)wave[across[i] & 255];
			int32_t s = both(row[0], v[0], 2048);
			if (m > 2)
				s = both(row[1], v[1], s);
			if (m > 4)
				s = both(row[2], v[2], both(row[3], v[3], s));
			to[i] = (int16_t)(s >> 12);
		}
	}
}

/* Four pixels, two and two, of the same colour: to the display's 16 bits. Between the steps that it can show, some of the four are
 * brighter. (Red and blue begin lower: their brightest step is number 31, not 32.) */
INLINE void four(const word *y, uint32_t b, uint32_t r, uint32_t g, uint16_t *to, int line)
{
	uint32_t v = within2(y[0]), w = within2(y[TILE / 2]);
	v = masked(v >> 6, 0x00ff00ff) | masked(w >> 6, 0x00ff00ff) << 8;
	g = add4(add4(v, 0x01030200), g);
	v = add4(v, 0x000402fe);
	b = add4(add4(v, b), b), r = add4(add4(v, r), r);
	v = (masked(r, 0x00f800f8) << 5 | masked(g, 0x00fc00fc)) << 3 | masked(b, 0x00f800f8) >> 3;
	w = masked(r, 0xf800f800) | masked(g, 0xfc00fc00) >> 5 | masked(b, 0xf800f800) >> 11;
	*(word *)to = v ^ 0x84108410;
	*(word *)(to + line) = w ^ 0x84108410;
}

/* Brightness and colour to pixels: two lines */
FAST static void colour(const word *y, const word *tint, uint16_t *to, int line, int w)
{
	for (; w > 0; w -= 4, y += 2, tint++, to += 4) {
		uint32_t b = tint[0], r = tint[TILE / 4], g = within2(sub2(sub2(0, mean2(mean2(mean2(b, 0), b), 0)), r));
		b = masked(within2(b) >> 6, 0x00ff00ff), r = masked(within2(r) >> 6, 0x00ff00ff), g = masked(g >> 6, 0x00ff00ff);
		b |= b << 8, r |= r << 8, g |= g << 8;
		four(y, low2(b, b), low2(r, r), low2(g, g), to, line);
		if (w > 2)
			four(y + 1, high2(b, b), high2(r, r), high2(g, g), to + 2, line);
	}
}

/* The first pixel of unit u on the way */
static int edge(const struct way *w, int u)
{
	int at = (u * w->unit * w->to + w->of - 1) / (2 * w->of) * 2;
	return at < w->to ? at : w->to;
}

/* blocks: how many there are; v: eighths of a pixel. What is a little outside is a mirror image of the inside. */
static uint16_t place(int v, int blocks)
{
	int b = v < 0 ? 0 : v >> 6 < blocks ? v >> 6 : blocks - 1;
	v -= b * 64;
	v = v < 0 ? -v : v > 64 ? 128 - v : v;
	return (uint16_t)(b << 8 | (v < 0 ? 0 : v > 64 ? 64 : v));
}

/* Goes to unit u. which: 0 along the lines, 1 down */
static void aim(int which, int u)
{
	struct way *w = &mjpeg.way[which];
	int from = edge(w, u), end = edge(w, u + 1), blocks = pic.part[1].n[which], zero = u * w->unit * 8;
	w->n = end - from;
	w->pos = w->at + (w->back ? w->to - end : from);
	w->skip = w->back && pic.part[0].even ? pic.part[0].n[which] * pic.part[0].keep[which ^ pic.turned] - w->n : 0;
	for (int i = 0; i < w->n && !pic.even; i++) {
		int t = w->back ? end - 1 - i : from + i;
		pic.place[which][i] = place((2 * t + 1) * 4 * w->of / w->to - zero, w->unit / 8);
		if (!(i & 1))
			pic.mid[which][i / 2] = place((((t & ~1) + 1) * 8 * w->of / w->to - zero) * blocks * 8 / w->unit, blocks);
	}
}

/* The next unit, to the display's pixels at `to`, which has lines of so many */
FAST static void unit(uint16_t *to, int line)
{
	int16_t c[64] __attribute__((aligned(4)));
	int turned = pic.turned;
	const struct way *across = &mjpeg.way[turned], *down = &mjpeg.way[!turned];
	for (int i = 0; i < pic.blocks; i++) {
		int tint = pic.block[i].part > 0;
		struct part *part = &pic.part[pic.block[i].part];
		int16_t *at = tile[0] + pic.block[i].at;
		if (mjpeg.p > mjpeg.safe)
			film_more();
		int last = block(part, c);
		if (part->even && part->keep[0] == 8 && part->keep[1] == 8)
			all_pixels(c, last, at);
		else if (part->even)
			fewer_pixels(c, last, at, part->keep[0], part->keep[1]);
		else if (tint)
			sample(part, c, last, pic.mid[turned], across->n / 2, pic.block[i].x, pic.mid[!turned], down->n / 2, pic.block[i].y, at);
		else
			sample(part, c, last, pic.place[turned], across->n, pic.block[i].x, pic.place[!turned], down->n, pic.block[i].y, at);
	}
#ifdef SIM /* it takes the player's time, too: about what was counted there, if each instruction takes two cycles */
	void sim_work(unsigned us);
	for (int i = 0; i < pic.blocks; i++) {
		const struct part *part = &pic.part[pic.block[i].part];
		sim_work(part->even ? 9u : 6u + part->keep[0] * part->keep[1] * 3u / 4);
	}
	sim_work((unsigned)(across->n * down->n / 2));
#endif
	const int16_t *y = tile[down->skip] + across->skip, *tint = pic.even ? tile[TILE + down->skip / 2] + across->skip / 2 : tile[TILE];
	for (int i = 0; i < down->n; i += 2, y += 2 * TILE, tint += TILE, to += 2 * line)
		colour((const word *)y, (const word *)tint, to, line, across->n);
}

/* The bits begin anew here, and with them what is only told as a difference. */
static void restart(void)
{
	mjpeg.bits = 0, mjpeg.used = 32, mjpeg.over = 0;
	pic.left = pic.every;
	for (int i = 0; i < pic.parts; i++)
		pic.part[i].before = 0;
	if (mjpeg.p > mjpeg.safe)
		film_more();
	fill();
}

/* A mark to find the way again: what came before does not matter from here on. */
static void mark(void)
{
	const uint8_t *p = mjpeg.p;
	for (int i = 0; i < BLOCK_MOST - 1; i++, p++)
		if (p[0] == 0xff && p[1] >= 0xd0 && p[1] < 0xd8) {
			mjpeg.p = p + 2;
			break;
		}
	restart();
}

int mjpeg_row(void)
{
	struct way *x = &mjpeg.way[0], *y = &mjpeg.way[1];
	int units = (x->of + x->unit - 1) / x->unit, turned = pic.turned;
	if (pic.rows * y->unit >= y->of)
		return 0;
	aim(1, pic.rows++);
	/* as many at a time as go into the strip */
	int wide = (x->unit * x->to + 2 * x->of - 1) / (2 * x->of) * 2, high = (y->unit * y->to + 2 * y->of - 1) / (2 * y->of) * 2;
	for (int u = 0, end; u < units; u = end) {
		end = u + STRIP_H * LCD_W / (wide * high);
		if (end > units)
			end = units;
		int from = edge(x, u), length = edge(x, end) - from, at = x->at + (x->back ? x->to - from - length : from);
		int line = turned ? y->n : length;
		for (; u < end; u++) {
			if (pic.every && !pic.left--)
				mark(), pic.left--;
			aim(0, u);
			unit(strip + (x->pos - at) * (turned ? line : 1), line);
			if (mjpeg.over > 8)
				return 0;
			if (!(u & 15))
				wdt_feed();
		}
		if (y->n && length)
			film_send(turned ? y->pos : at, turned ? at : y->pos, turned ? y->n : length, turned ? length : y->n);
	}
	return 1;
}

void mjpeg_begin(const uint8_t *p, const uint8_t *safe)
{
	mjpeg.p = p, mjpeg.safe = safe;
	pic.rows = 0;
	restart();
}

void mjpeg_open(void)
{
	memset(&mjpeg, 0, sizeof(mjpeg));
	memset(&pic, 0, sizeof(pic));
	for (int i = 0; i < 4; i++)
		codes[i].sum = 0;
}

static const uint8_t zigzag[64] = { 0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28,
	35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63 };

/* Works out put[] and the rest */
void mjpeg_fit(int turned, int back_x, int back_y)
{
	static const float scale[14] = { 1, 1, 1, 1.306562965f, 1, 1.306562965f, /* for two, for four, for eight */
		1, 1.387039845f, 1.306562965f, 1.175875602f, 1, 0.785694958f, 0.541196100f, 0.275899379f };
	struct way *way = mjpeg.way;
	int n = 0;
	pic.turned = turned;
	way[0].back = back_x, way[1].back = back_y;
	pic.even = 1;
	for (int i = 0; i < pic.parts; i++) {
		struct part *part = &pic.part[i];
		int cut[2], first = i ? TILE * TILE + (i - 1) * TILE / 2 : 0;
		part->even = 1;
		for (int k = 0; k < 2; k++) { /* for fewer pixels, only the coefficients that they can show */
			int of = way[k].of * part->n[k], to = way[k].to * pic.part[0].n[k] / (i ? 2 : 1);
			cut[k] = to < of ? (8 * to + of - 1) / of : 8;
			part->keep[k ^ turned] = (uint8_t)cut[k];
			part->even &= cut[k] * of == 8 * to && (cut[k] == 8 || cut[k] == 4 || cut[k] == 2);
		}
		pic.even &= part->even;
		const float *across = scale + (part->even ? cut[0] : 8) - 2, *down = scale + (part->even ? cut[1] : 8) - 2;
		for (int k = 0; k < 64; k++) {
			int u = zigzag[k] & 7, v = zigzag[k] >> 3;
			float f = (float)pic.q[part->q][k] * (i == 0 ? 64 : i == 1 ? 64 * 1.772f / 2 : 64 * 1.402f / 2);
			int32_t factor = u < cut[0] && v < cut[1] ? (int32_t)(f * across[u] * down[v] + 0.5f) : 0;
			if (part->even && ((u & back_x) ^ (v & back_y)) & 1)
				factor = -factor;
			part->put[k] = (uint32_t)factor << 16 | (uint32_t)(turned ? v * 8 + u : u * 8 + v) * 2;
		}
		for (int k = 0; k < part->n[0] * part->n[1]; k++, n++) {
			int x = k % part->n[0], y = k / part->n[0];
			pic.block[n].part = (uint8_t)i;
			pic.block[n].x = (uint8_t)(turned ? y : x), pic.block[n].y = (uint8_t)(turned ? x : y);
			if (back_x)
				x = part->n[0] - 1 - x;
			if (back_y)
				y = part->n[1] - 1 - y;
			pic.block[n].at = (int16_t)(first + (part->even ? (turned ? x : y) * part->keep[1] * TILE + (turned ? y : x) * part->keep[0] : 0));
		}
	}
	pic.blocks = n;
	if (!pic.even)
		make_waves();
	mjpeg.stale = 0;
	memset(tile, 0, sizeof(tile)); /* no colours, if the picture has none */
}

/* The size of a picture and how its parts are put together. 0 = not in a way that is known here */
static int shape(int w, int h, int parts)
{
	struct part *a = pic.part, *b = a + 1;
	if (w < 1 || h < 1 || w > 4096 || h > 4096)
		return 0;
	pic.parts = parts;
	if (parts == 1)
		b->n[0] = b->n[1] = 1;
	else if (b->n[0] != a[2].n[0] || b->n[1] != a[2].n[1])
		return 0;
	if (!b->n[0] || !b->n[1] || b->n[0] > a->n[0] || b->n[1] > a->n[1] || a->n[0] > 4 || a->n[1] > 4 ||
		a->n[0] * a->n[1] + 2 * b->n[0] * b->n[1] > (int)(sizeof(pic.block) / sizeof(pic.block[0])))
		return 0;
	for (int k = 0; k < 2; k++) {
		struct way *way = &mjpeg.way[k];
		int of = k ? h : w, unit = a->n[k] * 8;
		mjpeg.stale |= way->of != of || way->unit != unit;
		way->of = of, way->unit = unit;
	}
	return 1;
}

/* Tables: what the coefficients are multiplied with. 0 = damaged */
static int factors(const uint8_t *p, const uint8_t *end)
{
	for (; end - p >= 65; p += 65) {
		if (*p > 3)
			return 0;
		if (memcmp(pic.q[*p], p + 1, 64))
			memcpy(pic.q[*p], p + 1, 64), mjpeg.stale = 1;
	}
	return 1;
}

/* The same for codes */
static int code_tables(const uint8_t *p, const uint8_t *end)
{
	for (int n; end - p >= 17; p += 17 + n) {
		uint32_t sum = 2166136261u;
		n = 0;
		for (int i = 1; i < 17; i++)
			n += p[i];
		if ((*p & ~0x11) || end - p < 17 + n)
			return 0;
		for (int i = 1; i < 17 + n; i++)
			sum = (sum ^ p[i]) * 16777619u;
		if (!build(*p >> 3 | (*p & 1), p + 1, p + 17, sum | 2))
			return 0;
	}
	return 1;
}

const uint8_t *mjpeg_head(const uint8_t *p, const uint8_t *end)
{
	int w = 0, h = 0, parts = 0, tables = 0;
	pic.every = 0;
	if (end - p < 4 || p[0] != 0xff || p[1] != 0xd8)
		return 0;
	for (p += 2; end - p >= 4;) {
		int kind = p[1];
		if (*p != 0xff)
			return 0;
		if (kind == 0xff) {
			p++;
			continue;
		}
		const uint8_t *next = p + 2 + (p[2] << 8 | p[3]);
		p += 4;
		if (next < p || next > end)
			return 0;
		if (kind == 0xdb) {
			if (!factors(p, next))
				return 0;
		} else if (kind == 0xc4) {
			if (!code_tables(p, next))
				return 0;
			tables = 1;
		} else if (kind == 0xdd && next - p >= 2) {
			pic.every = p[0] << 8 | p[1];
		} else if (kind == 0xc0 || kind == 0xc1) { /* size and parts */
			if (next - p < 6 || p[0] != 8 || (p[5] != 1 && p[5] != 3) || next - p < 6 + 3 * p[5])
				return 0;
			h = p[1] << 8 | p[2], w = p[3] << 8 | p[4], parts = p[5];
			p += 6;
			for (struct part *part = pic.part; part < pic.part + parts; part++, p += 3) {
				int packed = parts > 1 ? p[1] : 0x11, across = packed >> 4, down = packed & 15, q = p[2] & 3; /* one alone: whatever it says */
				mjpeg.stale |= part->n[0] != across || part->n[1] != down || part->q != q;
				part->id = p[0], part->n[0] = (uint8_t)across, part->n[1] = (uint8_t)down, part->q = (uint8_t)q;
			}
		} else if (kind == 0xda) { /* the picture itself */
			if (next - p < 1 + 2 * parts || !parts || *p != parts)
				return 0;
			p++;
			for (struct part *part = pic.part; part < pic.part + parts; part++, p += 2) {
				if (part->id != p[0] || (p[1] & ~0x11))
					return 0;
				part->dc = p[1] >> 4, part->ac = p[1] & 15;
			}
			build_usual(!tables);
			return shape(w, h, parts) ? next : 0;
		} else if (kind > 0xc1 && kind < 0xd0) { /* put together in another way */
			return 0;
		}
		p = next;
	}
	return 0;
}

/* Their tables are always the same. */
void mjpeg_bare(int w, int h)
{
	factors(usual_q, usual_q + sizeof(usual_q));
	for (int i = 0; i < 3; i++) {
		struct part *part = &pic.part[i];
		part->n[0] = part->n[1] = i ? 1 : 2;
		part->q = part->dc = part->ac = i > 0;
	}
	pic.every = 0;
	build_usual(1);
	shape(w, h, 3);
}
