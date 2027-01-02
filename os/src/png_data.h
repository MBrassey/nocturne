/* PNG: from the packed data of a file (unpack.h) to its rows of pixels. What kind of picture it is (png_head.h), and where there is memory, has been found
 * out before.
 *
 * Whoever includes it defines what unpack.h wants, or has included that already, and row_ends(), what happens to a row that is complete. */

#ifndef PIECES
#define PIECES 1
#include "unpack.h"
#endif

/* ---------- the rows ---------- */

/* Four bytes at once, each for itself: their sum; the mean, rounded down; and which of a, b and c is the nearest to a + b - c, the first one of those
 * that are equally near */
#ifdef __arm__
static ALWAYS uint32_t add4(uint32_t a, uint32_t b)
{
	__asm__("uadd8 %0, %0, %1" : "+r"(a) : "r"(b) : "cc");
	return a;
}
static ALWAYS uint32_t mean4(uint32_t a, uint32_t b)
{
	__asm__("uhadd8 %0, %0, %1" : "+r"(a) : "r"(b));
	return a;
}
/* pa, pb: how far b and a are from c. If both lie on the same side of it, the one with the smaller of these is nearer than c. Otherwise c is, if twice the
 * smaller one is more than the larger one. */
static ALWAYS uint32_t near4(uint32_t a, uint32_t b, uint32_t c)
{
	uint32_t pa, pb, side, t;
	__asm__("usub8 %[pa], %[c], %[b]\n usub8 %[t], %[b], %[c]\n sel %[pa], %[t], %[pa]\n sel %[side], %[all], %[none]\n"
		"usub8 %[pb], %[c], %[a]\n usub8 %[t], %[a], %[c]\n sel %[pb], %[t], %[pb]\n sel %[t], %[all], %[none]\n"
		"eor %[side], %[side], %[t]\n" /* they lie on different sides */
		"usub8 %[t], %[pb], %[pa]\n sel %[a], %[a], %[b]\n sel %[t], %[pa], %[pb]\n sel %[pb], %[pb], %[pa]\n" /* t: the smaller one, pb: the larger one */
		"usub8 %[pb], %[pb], %[t]\n orn %[pb], %[pb], %[side]\n usub8 %[pb], %[pb], %[t]\n sel %[a], %[a], %[c]\n"
		: [a] "+&r"(a), [pa] "=&r"(pa), [pb] "=&r"(pb), [side] "=&r"(side), [t] "=&r"(t) : [b] "r"(b), [c] "r"(c), [all] "r"(~0u), [none] "r"(0) : "cc");
	return a;
}
#else
static ALWAYS uint32_t add4(uint32_t a, uint32_t b) { return ((a & 0x7f7f7f7f) + (b & 0x7f7f7f7f)) ^ ((a ^ b) & 0x80808080); }
static ALWAYS uint32_t mean4(uint32_t a, uint32_t b) { return (a & b) + ((a ^ b) >> 1 & 0x7f7f7f7f); }
static uint32_t near4(uint32_t a, uint32_t b, uint32_t c)
{
	uint32_t r = 0;
	for (int k = 0; k < 32; k += 8) {
		int x = a >> k & 255, y = b >> k & 255, z = c >> k & 255, pa = y - z, pb = x - z, pc = pa + pb;
		pa = pa < 0 ? -pa : pa;
		pb = pb < 0 ? -pb : pb;
		pc = pc < 0 ? -pc : pc;
		r |= (uint32_t)(pa <= pb && pa <= pc ? x : pb <= pc ? y : z) << k;
	}
	return r;
}
#endif

/* The next n bytes of the row, from number x on. Each is only the difference to what those around it let expect: a is to the left, b above, c above that
 * one. It goes on by whole pixels, or by what there is of one. */
__attribute__((optimize("O2"))) IN_PART static void unfilter(uint32_t x, const uint8_t *f, uint32_t n)
{
	WITH_PNG
	uint8_t *r = png.row + x;
	const uint32_t step = png.step, filter = png.filter;
	uint32_t c = png.corner, part = x % step, b, d;
	if (!filter) {
		memcpy(r, f, n);
		return;
	}
	if (filter == 2)
		for (; n >= 4; n -= 4, r += 4, f += 4)
			if ((d = word_at(f))) { /* most of them are 0 */
				d = add4(d, word_at(r));
				__builtin_memcpy(r, &d, 4);
			}
	while (n) {
		uint32_t k = step - part, times = 1;
		if (k > n)
			k = n;
		if (k == step)
			times = n / step;
		n -= times * k;
		const uint32_t which = ~0u >> (32 - 8 * k), up = part * 8;
		uint32_t a = word_at(r - step), e = c >> up;
		do {
			b = word_at(r);
			d = filter == 1 ? a : filter == 2 ? b : filter == 3 ? mean4(a, b) : !((b ^ e) & which) ? a : !((a ^ e) & which) ? b : near4(a, b, e);
			a = add4(d, word_at(f));
			d = (a & which) | (b & ~which); /* what comes behind it stays */
			__builtin_memcpy(r, &d, 4);
			e = b;
			r += k;
			f += k;
		} while (--times);
		c = (c & ~(which << up)) | (b & which) << up;
		part = part + k < step ? part + k : 0;
	}
	png.corner = c;
}

/* Pixel number i of the row, if it is complete: red, green, blue, and how much it covers */
static ALWAYS uint32_t pixel(uint32_t i)
{
	WITH_PNG
	const uint8_t *c = png.row + i * png.step;
	if (!(png.colours & 2) || png.colours == 3) {
		if (png.depth < 8) {
			c = png.row + (i * png.depth >> 3);
			return png.colour[*c >> (8 - png.depth - (i * png.depth & 7)) & ((1u << png.depth) - 1)];
		}
		return png.colours & 4 ? *c * 0x010101u | (uint32_t)c[1] << 24 : png.colour[*c];
	}
	uint32_t v = word_at(c);
	return png.colours & 4 ? v : (v & 0xffffff) == png.key ? 0 : v | 0xff000000;
}

/* What has been unpacked goes into rows: 0 = that was all of it. Otherwise what row_ends() says of a row that is complete, if that is not 0: the
 * same row waits then, and comes again. END: it was the last one. -1 = the file is damaged */
IN_PART static int rows_of(void)
{
	WITH_PNG
	for (;;) {
		if (png.x == png.raw) {
			int r = row_ends();
			if (r)
				return r;
			png.x = NEW;
			png.y++;
			if (!--png.down)
				return END;
		}
		uint32_t n = png.way.at - png.seen, o = png.seen - png.gap, k = 1;
		if (!n)
			return 0;
		const uint8_t *f = in_store(o);
		if (n > SLAB - o % SLAB)
			n = SLAB - o % SLAB;
		if (png.skip) {
			k = png.skip < n ? png.skip : n;
			png.skip -= k;
		} else if (png.x == NEW) {
			if ((png.filter = *f) > 4)
				return -1;
			png.corner = png.x = 0;
		} else {
			k = png.raw - png.x < n ? png.raw - png.x : n;
			if (png.half) {
				uint8_t upper[64 + 3];
				*upper = 0; /* one byte may come, and be a lower half */
				k = k < 128 ? k : 128;
				for (uint32_t i = png.x & 1, m = i; i < k; i += 2)
					upper[(i - m) / 2] = f[i];
				unfilter((png.x + 1) / 2, upper, (k + !(png.x & 1)) / 2);
			} else {
				unfilter(png.x, f, k);
			}
			png.x += k;
		}
		png.seen += k;
	}
}

/* A little further: as rows_of(). END also if the data are over before the rows are; -2 = the store has not enough room for this file */
IN_PART static int png_on(void)
{
	WITH_PNG
	int r = rows_of();
	struct way *w = &png.way;
	if (r)
		return r;
	if (w->state == END || w->past >= PAST)
		return END;
	if (w->at - png.gap == png.store) {
#ifdef LOOKS
		if (png.thin) {
			r = make_room();
			return r || failed ? 0 : -2;
		}
#endif
		png.whole = png.gap += png.store;
	}
	if (!png_unpack(0, 0))
		w->state = END; /* damaged: the rows before that are there, and none comes behind it */
	return 0;
}
