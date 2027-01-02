/* Photos: the rows of PNG files. png_data.h unpacks them, one after the other; here each is added up to those of the copy, and what one can see
 * through gets the ground of the pages. This part is larger than the others: what those have in common is not there while it is at work. */

#include "png.h"
struct __attribute__((may_alias)) png_here {
	uint32_t *sum;       /* the row of the copy that is being made: red, green and blue of each pixel; 23 bits behind the point */
	uint32_t *rows;      /* the complete ones of this unit, if there is room for them outside the strip, */
	uint32_t made;       /* so many */
	uint32_t top;        /* the row of the file begins there in the copy, or what is left of it. 16 bits behind the point, as these: */
	uint32_t step;       /* from one pixel of the copy to the next in the file */
	uint32_t ground;
	uint32_t with;       /* what the memory depends on, see around_it() */
	struct png_file file;
	uint32_t full;       /* a store of so many bytes was not enough */
	uint8_t begun;       /* so often the pass had to begin again because somebody had drawn over the strip */
};
static ALWAYS struct png_here *my_own(void)
{
	struct png_here *p = (struct png_here *)(void *)&j;
#ifndef SIM
	__asm__("" : "+r"(p)); /* The compiler is not to know where that is, but to keep the address: short instructions reach the most important from there */
#endif
	return p;
}
#define WITH_PNG struct png_here *const my = my_own();
#define ours (*my)
#define png ours.file
_Static_assert(sizeof(struct png_here) <= sizeof(j), "size");

/* Where row y of the file begins in the copy */
static ALWAYS uint32_t row_at(uint32_t y)
{
	WITH_PNG
	uint32_t at = y * now.th;
	return at / png.rows << 16 | (at % png.rows << 16) / png.rows;
}

/* Two sums each: red and blue, and green and how much is covered */
#ifdef __arm__
#define ADD_COLOURS(rb, ga, v) __asm__("uxtab16 %0, %0, %2\n uxtab16 %1, %1, %2, ror #8" : "+r"(rb), "+r"(ga) : "r"(v))
#else
#define ADD_COLOURS(rb, ga, v) (rb += (v) & 0xff00ff, ga += (v) >> 8 & 0xff00ff)
#endif

#define HEAD_PART ALSO(ROOM)
#define HEAD_CONST CONST(ROOM)
#include "png_head.h"
#define IN_PART ALSO(PNG)
#define IN_PART_CONST CONST(PNG)
#define LOOKS
IN_PART static int row_ends(void);
#include "png_data.h"

/* What the row shows is added to the one being made, of which it is that much. Each pixel of the copy has some of the one at which it begins, all of
 * the next ones, and some of the one at which it ends: that is where the next one begins. */
IN_PART static __attribute__((noinline)) void add_row(uint32_t share)
{
	WITH_PNG
	uint32_t to = (uint32_t)org_x * ours.step, x = (to >> 16) - 1, v = 0, *sum = ours.sum - 3, *const last = ours.sum + now.w * 3u;
	SPENT(png.across * 6 + now.w * 80u);
	for (uint32_t from = to - 65536; sum < last; from = to, to += ours.step) {
		const uint32_t first = v, all = (to >> 8) - (from >> 8), step = png.step;
		uint32_t of[4], rb = 0, ga = 0, end = to >> 16;
		const uint8_t *p = png.row + (int)(x * step), *const stop = png.row + end * step;
		/* Most have three or four bytes, and nothing shines through. Two colours are added at once. */
		int plain = step > 2 && png.key == ~0u;
		if (plain)
			for (; p != stop; v = word_at(p += step))
				ADD_COLOURS(rb, ga, v);
		while (1) {
			if (!plain)
				for (rb = ga = 0; x != end; v = on_ground(pixel(++x), ours.ground))
					ADD_COLOURS(rb, ga, v);
			of[0] = rb & 0xffff;
			of[1] = ga & 0xffff;
			of[2] = rb >> 16;
			of[3] = ga >> 16;
			for (int i = 0; i < 4; i++)
				of[i] = of[i] * 256 - (first >> 8 * i & 255) * (from >> 8 & 255) + (v >> 8 * i & 255) * (to >> 8 & 255);
			if (!plain || step == 3 || of[3] == all * 255)
				break;
			plain = 0;
			v = on_ground(first, ours.ground);
		}
		x = end;
		for (int i = 0; i < 3; i++, sum++)
			if (sum >= ours.sum)
				*sum += of[i] * 128 / all * share;
	}
}

/* A row of the copy is complete, and goes to the others of its unit. */
IN_PART static void row_made(void)
{
	WITH_PNG
	uint32_t *to = ours.rows ? ours.rows + ours.made * now.w : ACC + ours.made * ACROSS;
	for (int i = 0; i < now.w; i++) {
		int r = (int)(ours.sum[3 * i] >> 20), g = (int)(ours.sum[3 * i + 1] >> 20), b = (int)(ours.sum[3 * i + 2] >> 20); /* 3 bits behind the point */
		int l = 77 * r + 150 * g + 29 * b, cb = (256 * b - l) * 9 + 8192, cr = (256 * r - l) * 365 + (1 << 19); /* .564 and .713 of these */
		to[i] = (uint32_t)(((l + 512) >> 10) + 768) << 21 | (uint32_t)((cb >> 14) + 1024) << 10 | (uint32_t)((cr >> 20) + 512);
	}
	memset(ours.sum, 0, now.w * 12u);
	ours.made++;
	fresh = 0;
}

/* 1 = the unit is complete, and what is left of this row belongs to the next one */
IN_PART static int row_ends(void)
{
	WITH_PNG
	uint32_t end = row_at(png.y + 1);
	while (ours.top < end) {
		uint32_t to = (ours.top | 65535) + 1, below = (ours.top >> 16) - (uint32_t)(org_y + unit * 8); /* so many rows below the first one of the unit */
		to = to < end ? to : end;
		if (below < 8) {
			add_row(to - ours.top);
			if (!(to & 65535))
				row_made();
		}
		ours.top = to;
		if (!(to & 65535) && (below == 7 || below + 1 + (uint32_t)unit * 8 == now.h))
			return 1;
	}
	return 0;
}

/* As jpeg_work(). If its memory is gone, that has to be found once more: it begins at the start of the file then, but the units that are complete
 * stay. */
PART(PNG) static int png_work(uint32_t t0)
{
	HERE(PNG);
	WITH_PNG
	int r;
	uint32_t rows_in = now.h - (uint32_t)unit * 8;
	if (rows_in > 8)
		rows_in = 8;
	if (lost && !fresh && !ours.rows)
		again = ++ours.begun;
	if (again || song.failed != SIGN || ours.with != around_it()) {
		stage = PLAN;
		return 0;
	}
	if (fresh)
		ours.made = 0;
	lost = 0;
	while (ours.made < rows_in) {
		r = png_on();
		if (failed)
			return 0;
		if (r == -2) {
			ours.full = png.store;
			again = 1;
			return 0;
		}
		if (r < 0 || r == END) { /* what is missing stays empty */
			if (!unit && !ours.made)
				return -1;
			for (int i = now.w * 3; i--;)
				ours.sum[i] = (ours.ground >> i % 3 * 8 & 255) << 23;
			row_made();
		}
		if (cycles() - t0 > SLICE)
			return 0;
	}
	for (int i = 0; ours.rows && i < 8; i++)
		memcpy(ACC + i * ACROSS, ours.rows + i * now.w, now.w * 4u);
	return 1;
}
