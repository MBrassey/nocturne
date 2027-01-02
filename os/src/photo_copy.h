/* Photos: pictures as they are on the display, kept in memory (a plain copy of one would need 40 KB).
 *
 * They lie as in their files; view says how one is turned and where it goes. Blocks of 8x8 pixels go through the transform known
 * from JPEG. Their numbers are written bit by bit, the heavy bits of all of them first, so a block can be cut short later.
 * When the memory is full, the whole picture gets a little coarser, and nothing has to be read again. Before each block stands how
 * many bytes it has, so a copy can be moved as it is.
 *
 * `now` is being made, from the first row on. `was` is seen where that has nothing yet: a small picture made before, or what was seen
 * before the photo was turned or enlarged. The small pictures lie at the end of the memory, one behind the other (kept). While one of them
 * is made (aside), it is `now`, and the photo on show is `was`. */

#define POOL   8872
#define BLOCKS 320  /* 160x128 */
#define FINE   20   /* the level to begin with: finer than the display can show */
#define ACROSS 160

struct copy {
	union { struct { uint16_t tw, th; }; uint16_t all[2]; }; /* the whole picture at this size */
	union { struct { int16_t x, y; }; int16_t begin[2]; };   /* the part of it that is here: where it begins, */
	union { struct { uint8_t w, h; }; uint8_t size[2]; };    /* and its size: up to 160x128 or 128x160 */
	uint8_t from;     /* the first row of blocks that is there, */
	uint8_t level;    /* how coarse: the lowest bit kept, times 8, and how many eighths of the numbers do without that one */
	uint16_t n;       /* how many blocks are there, */
	uint16_t at, end; /* and where in pool */
};
static struct copy now, was, view; /* view: what is to be seen */

#define NOTES 12   /* so many of the grid's soft pictures (photo_grid.h) lie behind them, of so many bytes each; */
#define NOTE  32
#define HEAP  1808 /* and then the tables of a file */
#define LAST  (POOL + NOTES * NOTE)
static union {
	struct { uint8_t copies[LAST], heap[HEAP]; };
	uint8_t pool[LAST + HEAP];
	uint32_t whole[(LAST + HEAP) / 4]; /* photo_gif.h needs no copy, but all of it */
} mem;
#define pool mem.pool
#define heap mem.heap

/* What a file says about its photo. day: as folders have it (FAT), held: see exif_o; anim: it is a GIF. 0 = not known */
struct about { uint16_t w, h, day; uint8_t held, anim; };
static struct about it; /* the photo on show */

/* Small pictures of those beside it: there is something to see at once when one goes on. They lie at the end of pool. The one of the photo on show
 * is the last to be made and lies in the heap: nothing is read by then. Of these there are three; the grid has more of them, and no light. */
#define KEPT 13
#define BESIDE 3
#define SMALL_MOST 1536 /* bytes. Only one with many details needs them */
#define SMALL_ONES (POOL - 2 * SMALL_MOST) /* none of them begins before that: the rest belongs to the photo */
static union {
	struct small { uint16_t nth, at, end; uint8_t tw, th, level; struct about about; } all[KEPT]; /* nth: 0 = none, at = end: it has no picture;
		* level says why then, see fail() */
	struct { struct small beside[BESIDE]; uint8_t light[64][3]; };
} few;
#define kept few.all
#define glow few.light          /* of the photo on show (photo_view.h) */
static uint16_t kept_at; /* where they begin in pool */
static uint16_t upto;   /* `now` can grow up to there */
static uint16_t aside;   /* the number of the one that is being made; or 0 */
static uint16_t noted[NOTES]; /* whose soft pictures there are; or 0 */

/* `now` becomes coarser by so many levels. That takes a while, so it goes on 16 blocks at a time, one step() after the other:
 * n of them are done and end at `to`, the others begin at `from`. */
static struct cut { uint16_t n, to, from, by; } cut;

/* How pixels lie: a pixel p, q of the view is on the display in row n / LCD_W, column n % LCD_W, with n = spot[0] + p * spot[1] + q * spot[2]. */
static int spot[3];
static int sight[2][2]; /* the strip that is being drawn, as part of the view: its columns, then its rows; see find_sight() */
static uint8_t lost;    /* see below */
static uint8_t fresh, was_ff, mix; /* and these: jpeg.h, photo_menu.h */
static uint8_t chosen;  /* the row of the options */
static int unit;

#ifndef SIM
/* The compiler lays the variables out as the first function names them, and the processor has short instructions only for what is close to the
 * beginning: 32 bytes, 32 halves of a word, 32 words. So those used most often are named here. Nobody calls this, and the linker leaves it out. */
#define NAMED(v) __asm__ volatile("" :: "m"(v))
__attribute__((noinline, section(".order"))) static void in_order(void)
{
	NAMED(now); NAMED(stage); NAMED(news); NAMED(many); NAMED(bars); NAMED(shown); NAMED(nearer); NAMED(nx); NAMED(lost); NAMED(failed); NAMED(then);
	NAMED(settled); NAMED(kind); NAMED(why); NAMED(menu); NAMED(ny); NAMED(slides); NAMED(tries); NAMED(fresh); NAMED(was_ff); NAMED(small);
	NAMED(exif_o); NAMED(mix); NAMED(again); NAMED(redraw); NAMED(left); NAMED(lit); NAMED(is_open); NAMED(away); NAMED(listed); NAMED(merged);
	NAMED(aside); NAMED(kept_at); NAMED(full_h); NAMED(full_w); NAMED(places); NAMED(first); NAMED(day); NAMED(upto); NAMED(cut);
	NAMED(unit); NAMED(spot); NAMED(sight); NAMED(top); NAMED(nth); NAMED(photos); NAMED(bars_t); NAMED(slide_t); NAMED(shown_t); NAMED(load_t);
}
__attribute__((used, section(".order"))) static void in_order_(void) { in_order(); }
#endif

static int across(const struct copy *c) { return (c->w + 7) >> 3; }
SHARED static int is_full(const struct copy *c) { return c->n == across(c) * ((c->h + 7) >> 3); }

/* The rows being made lie in the strip of gfx.h, which is free between two drawings. Whoever draws destroys them, and whoever reads a text (lists.h):
 * then step() makes them once more. */
#define UNIT_ROWS 8
#define ACC ((uint32_t *)(void *)strip)
#define AHEAD 0
#define OWN_PIXELS SHARED
#include "jpeg_rows.h"
enum { LOST = 1, WAITS }; /* lost: they have to be made once more; or they are complete, and wait for room in the copy */

/* ---------- the transform ---------- */

/* What the waves of a block are worth at the middle of each of its pixels: cosines, 14 bits behind the point. Those of the second half are like
 * these backwards, but that all odd ones have the other sign. */
static const int16_t wave[4][8] = {
	{ 11585, 16069, 15137, 13623, 11585, 9102, 6270, 3196 }, { 11585, 13623, 6270, -3196, -11585, -16069, -15137, -9102 },
	{ 11585, 9102, -6270, -16069, -11585, 3196, 15137, 13623 }, { 11585, 3196, -15137, -9102, 11585, 13623, -6270, -16069 }
};

/* Adds the products of two pairs of numbers to *s, and to *z with the other sign for the second one */
static ALWAYS void both(const int16_t *a, const int16_t *b, int *s, int *z)
{
	uint32_t x, y;
	__builtin_memcpy(&x, a, 4);
	__builtin_memcpy(&y, b, 4);
#ifdef SIM
	uint32_t even = (uint32_t)((int16_t)x * (int16_t)y), odd = (uint32_t)((int16_t)(x >> 16) * (int16_t)(y >> 16));
	*s = (int)((uint32_t)*s + even + odd); /* those of damaged files may be too large */
	*z = (int)((uint32_t)*z + even - odd);
#else
	__asm__("smlad %0, %1, %2, %0" : "+r"(*s) : "r"(x), "r"(y));
	__asm__("smlsd %0, %1, %2, %0" : "+r"(*z) : "r"(x), "r"(y));
#endif
}

/* From the numbers of a block (1 bit behind the point) to its pixels (3 bits): its rows, and then its columns. any: the places of the numbers that
 * count, or'ed together. The second half of a wave is like the first one read backwards, but that all odd ones have the other sign: so each
 * pair of numbers counts for two pixels. */
__attribute__((noinline)) static void transform(int16_t *a, int any, int down)
{
	int16_t t[64] = { 0 }, *to = t;
	const int16_t *from = a;
	int lines = any / 8 + 1; /* the others have only zeros */
	for (int bits = 14;; bits = down) {
		do {
			for (int n = 0; n < 4; n++) {
				const int16_t *w = wave[n];
				int s = 1 << bits >> 1, z = s;
				both(from, w, &s, &z);
				both(from + 2, w + 2, &s, &z);
				both(from + 4, w + 4, &s, &z);
				both(from + 6, w + 6, &s, &z);
				to[n * 8] = (int16_t)(s >> bits);
				to[56 - n * 8] = (int16_t)(z >> bits);
			}
			from += 8;
			to++;
		} while (--lines);
		if (from - 64 == t)
			return;
		from = t;
		to = a;
		lines = 8;
	}
}

/* The other way round */
static void to_numbers(int16_t *a)
{
	int16_t t[64], *from = a, *to = t;
	for (int down = 14; down <= 18; down += 4, from = t, to = a)
		for (int i = 0; i < 64; i++) {
			int s = 1 << down >> 1;
			const int16_t *f = from + (i & 56), *w = &wave[0][i & 7];
			for (int k = 7; k > 0; k -= 2, f++, w += 8)
				s += (i & 1 ? f[0] - f[k] : f[0] + f[k]) * *w;
			to[(i & 7) * 8 + i / 8] = (int16_t)(s >> down);
		}
}

/* What a file has: 13 instead of 14 if its numbers have no bit behind the point */
static ALWAYS void to_pixels(int16_t *a, int down) { transform(a, 63, down); }

/* ---------- the coder ---------- */

static uint8_t *out;            /* where bits go, */
static uint32_t out_at, in_at;  /* the next one, and the next one to be read from pool */

static ALWAYS int behind(int at) { return at + 1 + pool[at]; } /* the block that follows the one at `at` */

/* Up to 25 of them. What follows there stays as it is. */
static void put(uint32_t v, int n)
{
	uint8_t *p = &out[out_at >> 3];
	uint32_t w = peek(p, 0), up = 32 - (out_at & 7) - (uint32_t)n;
	w ^= ((w >> up ^ v) & ((1u << n) - 1)) << up;
	w = __builtin_bswap32(w);
	__builtin_memcpy(p, &w, 4);
	out_at += (uint32_t)n;
}

/* One colour of a block. For each bit, from the highest one down: that bit of all numbers up to the last one that is not 0 yet; then how far it is
 * to the next that begins with this bit. Behind the first bit of each comes its sign. */
static void pack(const int16_t *co, int level)
{
	uint16_t size[64];
	unsigned all = 0, w = 0; /* w: bits on their way, `held` of them */
	int cut = level >> 3, n = 0, last = 0, held = 4;
	for (int i = 0; i < 64; i++) {
		int v = co[nat[i]];
		size[i] = (uint16_t)(v < 0 ? -v : v);
		if (size[i] >> cut)
			last = i + 1;
		all |= size[i];
	}
	int p = last ? 32 - __builtin_clz(all) : 0;
	for (w = (unsigned)p; p-- > cut;) {
		int end = p == cut ? 64 - (level & 7) * 8 : 64, known = n;
		for (int i = 0; i < end && i < last; i++) {
			unsigned v = size[i] >> p;
			if (held > 9) { /* put() takes 25, and a number has up to 15 */
				put(w, held);
				held = 0;
			}
			if (i < known) {
				w = w << 1 | (v & 1);
				held++;
			} else if (v) {
				unsigned far = (unsigned)(i + 1 - n), z = 31 - (unsigned)__builtin_clz(far);
				w = w << (2 * z + 2) | 2u << 2 * z | far;
				held += (int)(2 * z + 2);
				n = i + 1;
			}
			if (v == 1) {
				w = w << 1 | (unsigned)co[nat[i]] >> 31;
				held++;
			}
		}
		if (n < end) {
			w <<= 1;
			held++;
		}
	}
	put(w, held);
}

/* The way back, with the numbers in their places. Returns the places of those that are not 0, all or'ed together. */
__attribute__((noinline)) static int unpack(int16_t *co, int level)
{
	int cut = level >> 3, most = 64 - (level & 7) * 8, n = 0, any = 0, p = (int)(peek(pool, in_at) >> 28);
	uint32_t at = in_at + 4;
	memset(co, 0, 128);
	while (p-- > cut) {
		int end = p == cut ? most : 64, v = 1 << p, i = 0, known = n < end ? n : end;
		while (i < known) { /* a bit for each of these; and where it is the first one of a number, its sign */
			uint32_t w = peek(pool, at);
			int z = __builtin_clz(w | 1 << 8);
			i += z;
			at += (uint32_t)z;
			if (i >= known) {
				at -= (uint32_t)(i - known);
				i = known;
			} else if (w << z >> 31) {
				int16_t *c = &co[nat[i++]];
				at += 1 + !*c;
				*c = (int16_t)(*c ? *c < 0 ? *c - v : *c + v : (int32_t)(w << z << 1) < 0 ? -v : v);
			}
		}
		while (i < end) {
			uint32_t w = peek(pool, at++);
			if ((int32_t)w >= 0)
				break;
			w <<= 1;
			int z = __builtin_clz(w | 1 << 25);
			i += (int)(w << z >> (31 - z)) - 1;
			if (i >= end) /* never, but nothing may be written beyond it */
				break;
			w <<= 2 * z + 1;
			at += (uint32_t)(2 * z + 2);
			co[nat[i++]] = (int16_t)((int32_t)w < 0 ? -v : v);
			n = i;
		}
	}
	in_at = at;
	for (int i = 0; i < n; i++) { /* what has been cut off: a little less than half on average */
		int to = nat[i], v = co[to], h = 3 << (cut + (i >= most)) >> 3;
		if (!v)
			continue;
		any |= to;
		co[to] = (int16_t)(v > 0 ? v + h : v - h);
	}
	return any;
}

static ALWAYS void trim(void)
{
	if (!cut.n)
		cut.to = cut.from = now.at;
	while (cut.n < now.n) {
		int16_t co[64];
		in_at = cut.from * 8u + 8;
		cut.from = (uint16_t)behind(cut.from);
		out = pool + cut.to + 1;
		out_at = 0;
		for (int k = 0; k < 3; k++) {
			unpack(co, now.level);
			pack(co, now.level + cut.by);
		}
		pool[cut.to] = (uint8_t)((out_at + 7) >> 3);
		cut.to = (uint16_t)behind(cut.to);
		SPENT(40000);
		if (!(++cut.n & 15))
			return;
	}
	now.end = cut.to;
	now.level = (uint8_t)(now.level + cut.by);
	cut = (struct cut){ 0, 0, 0, 0 };
}

/* The first row of `was` is not seen any more. While the picture is enlarged it stays: it shows what comes next. */
static void forget_row(void)
{
	for (int i = across(&was); i-- && was.n; was.n--)
		was.at = (uint16_t)behind(was.at);
	was.from++;
}

/* The photo on show (i = 0), the one after it in the direction in which one goes on, and the one before */
SHARED static int beside(int i)
{
	int n = nth + (i > 1 ? -way : i * way);
	return photos < 2 ? nth : n < 1 ? photos : n > photos ? 1 : n;
}

SHARED static int keeps(void) { return many ? KEPT : BESIDE; }

SHARED static struct small *find(int n)
{
	struct small *s = kept;
	for (int i = keeps(); i--; s++)
		if (s->nth == n)
			return s;
	return 0;
}

static ALWAYS void copy_of(struct copy *c, const struct small *s)
{
	memset(c, 0, sizeof(*c));
	c->tw = c->w = s->tw;
	c->th = c->h = s->th;
	c->level = s->level;
	c->at = s->at;
	c->end = s->end;
	c->n = (uint16_t)(across(c) * ((c->h + 7) >> 3));
}

/* It is not needed any more. */
SHARED static void drop(struct small *s)
{
	uint16_t at = s->at, n = (uint16_t)(s->end - at);
	s->nth = 0;
	if (!n || s->end > POOL) /* a note that there is none has no place, and may name one that is long gone; or it is in the heap */
		return;
	memmove(pool + kept_at + n, pool + kept_at, (size_t)(at - kept_at));
	for (struct small *o = kept; o < kept + keeps(); o++)
		if (o->at < at) {
			o->at = (uint16_t)(o->at + n);
			o->end = (uint16_t)(o->end + n);
		}
	kept_at = (uint16_t)(kept_at + n);
}

static ALWAYS void drop_all(void) /* what `was` shows of them stays */
{
	memset(kept, 0, (size_t)keeps() * sizeof(*kept));
	kept_at = POOL;
}

/* The heap is needed for something else. */
static ALWAYS void clear_heap(void)
{
	for (struct small *s = kept; s < kept + keeps(); s++)
		s->nth = s->end > POOL ? 0 : s->nth;
}

/* The one that is being made is not wanted any more, or it is complete: the photo on show is `now` again. */
SHARED static void come_back(void)
{
	if (!aside)
		return;
	now = was;
	was.n = aside = 0;
	cut = (struct cut){ 0, 0, 0, 0 };
}

static int room(void) { return was.n && was.at >= now.at && was.at < upto ? was.at : upto; }

/* The rows are complete: they become blocks of the copy. 0 = there is no room for the next one: trim() has to make some first. */
static int seal(void)
{
	int wide = across(&now), row = now.n / wide, rows = now.h - row * 8;
	for (int b = now.n % wide; b < wide; b++) {
		int16_t px[3][64];
		uint8_t bits[280];
		int n;
		for (int k = 0; k < 3; k++) {
			for (int i = 0; i < 64; i++) { /* beyond the edge its last pixels go on */
				int r = i >> 3, c = b * 8 + (i & 7);
				px[k][i] = (int16_t)(clamp(row_part(ACC[(r < rows ? r : rows - 1) * ACROSS + (c < now.w ? c : now.w - 1)], k), 2040) - 1024);
			}
			to_numbers(px[k]);
		}
		for (;;) {
			out = bits + 1;
			out_at = 0;
			for (int k = 0; k < 3; k++)
				pack(px[k], now.level);
			out = pool; /* bits is gone in a moment */
			bits[0] = (uint8_t)((out_at + 7) >> 3);
			n = 1 + bits[0];
			if (now.end + n <= room())
				break;
#ifdef SIM
			sim_must(!aside || now.level < 90, "a small picture has no room");
#endif
			if (now.level < 90 || aside) { /* the more is still to come, the more room it will need: most of that at once */
				cut.by = (uint16_t)(1 + rows * rows * 16 / (now.h * now.h));
				lost = WAITS;
				return 0;
			}
			was.n = 0;
		}
		memcpy(pool + now.end, bits, (size_t)n);
		now.end = (uint16_t)(now.end + n);
		now.n++;
		SPENT(50000);
		wdt_feed();
	}
	while (!nearer && !aside && was.n && (was.from * 8 + 9) * now.th <= (row * 8 + 8) * was.th) /* one pixel more: it is part of those before it */
		forget_row();
	return 1;
}

/* ---------- the way to the display ---------- */

static inline int place(int p, int q) { return spot[0] + p * spot[1] + q * spot[2]; }

/* The rectangle on the display for a part of the view */
static struct { int x0, y0, x1, y1; } area;
static void set_area(int p0, int q0, int p1, int q1)
{
	int a = place(p0, q0), b = place(p1 - 1, q1 - 1), x0 = a % LCD_W, x1 = b % LCD_W;
	area.x0 = x0 < x1 ? x0 : x1;
	area.x1 = (x0 < x1 ? x1 : x0) + 1;
	area.y0 = (a < b ? a : b) / LCD_W;
	area.y1 = (a < b ? b : a) / LCD_W + 1;
}

/* The strip that is being drawn, as part of the view. What is below 0 or beyond the last one lies beside the photo. */
static ALWAYS void find_sight(void)
{
	for (int i = 0; i < 2; i++) {
		int step = spot[1 + i], flat = step == 1 || step == -1, at = flat ? spot[0] % LCD_W : spot[0] / LCD_W;
		int a = (flat ? g_x0 : g_y0) - at, b = (flat ? g_x1 : g_y1) - at;
		sight[i][0] = step > 0 ? a : 1 - b;
		sight[i][1] = step > 0 ? b : 1 - a;
	}
}

/* How the pixels of a copy lie in the view, 16 bits behind the point: from one pixel of the view to the next, the size of the copy; where the view
 * begins, and the part of it that is in the strip. Columns and rows */
static struct axis { uint32_t step; int end, from, lim[2]; } axis[2];
static void measure(const struct copy *c)
{
	for (int i = 0; i < 2; i++) {
		struct axis *a = &axis[i];
		a->step = ((uint32_t)c->all[i] << 16) / view.all[i];
		a->end = c->all[i] << 16;
		a->from = view.begin[i];
		a->lim[0] = clamp(sight[i][0], view.size[i]);
		a->lim[1] = clamp(sight[i][1], view.size[i]);
	}
}

/* The first pixel of the view that lies behind the middle of the one before pixel v of the copy: v = 0 is its beginning, and what is not before its
 * last pixel belongs to that */
__attribute__((noinline)) static int edge(int i, int v)
{
	const struct axis *a = &axis[i];
	int at = v < 1 ? 0 : v >= a->end ? a->lim[1] : (v - 32768 - (int)a->step / 2) / (int)a->step + 1 - a->from;
	return at < a->lim[0] ? a->lim[0] : at > a->lim[1] ? a->lim[1] : at;
}

/* Where pixel p of the view is, counted from the middle of the one before pixel v of the copy; 5 bits behind the point */
__attribute__((noinline)) static int beyond(int i, int p, int v)
{
	const struct axis *a = &axis[i];
	int at = (int)(a->step * (uint32_t)(p + a->from) + a->step / 2) + 32768;
	return ((at < a->end ? at : a->end) - (v << 16) + 2047) >> 11;
}

/* On the way to the display a pixel is two words: red and blue, 64 for each step of the display (blue in the upper half), and green, 32 for each.
 * This is a mixture of two of them, 32 times as large: a counts f of 32. */
static ALWAYS uint32_t mixed(uint32_t a, uint32_t b, uint32_t f) { return a * f + b * (32 - f); }

/* And this is what the display gets of that. It depends on n, the place there (see place()), so skies show no bands and nothing crawls. */
static ALWAYS uint16_t dotted(uint32_t rb, uint32_t g, uint32_t n)
{
	static const uint8_t bayer[4][4] = { { 2, 34, 10, 42 }, { 50, 18, 58, 26 }, { 14, 46, 6, 38 }, { 62, 30, 54, 22 } }; /* of 64 */
	uint32_t d = bayer[n / LCD_W & 3][n & 3];
	rb += d * 0x200020;
	return (uint16_t)((rb & 0xf800) | ((g + 1024 - d * 16) >> 5 & 0x7e0) | rb >> 27);
}

/* The same for three colours with 3 bits behind the point */
static ALWAYS uint16_t color(int red, int green, int blue, int n)
{
	return dotted((uint32_t)(red * 249 >> 3) | (uint32_t)(blue * 249 >> 3) << 16, (uint32_t)(green * 506 >> 4), (uint32_t)n);
}

/* A block as it goes to the display, two words for each pixel (see mixed()), behind the last column and row of those before it */
struct pixels { uint32_t rb[9][9]; uint16_t g[9][9]; };
struct last_row { uint32_t rb[ACROSS]; uint16_t g[ACROSS]; }; /* of the blocks above */

/* The next block, at (u, v) of the copy, m pixels from its left edge. What lies before its first column or row is like that. */
static ALWAYS void unpack_block(struct pixels *px, struct last_row *above, int m, int u, int v, int level)
{
	int16_t co[3][64];
	for (int k = 0; k < 3; k++)
		transform(co[k], unpack(co[k], level), 14);
	for (int r = 0; r < 9; r++) {
		px->rb[r][0] = px->rb[r][8];
		px->g[r][0] = px->g[r][8];
	}
	memcpy(px->rb[0] + 1, above->rb + m, 32);
	memcpy(px->g[0] + 1, above->g + m, 16);
	for (int n = 0; n < 64; n++) {
		int l = co[0][n] + 1024, blue = co[1][n], red = co[2][n];
		px->rb[n / 8 + 1][n % 8 + 1] = (uint32_t)(clamp((l * 249 + 349 * red) >> 8, 1984) | clamp((l * 249 + 442 * blue) >> 8, 1984) << 16);
		px->g[n / 8 + 1][n % 8 + 1] = (uint16_t)clamp((l * 253 - 87 * blue - 181 * red) >> 8, 2016);
	}
	memcpy(above->rb + m, px->rb[8] + 1, 32);
	memcpy(above->g + m, px->g[8] + 1, 16);
	if (!v) {
		memcpy(px->rb[0], px->rb[1], 36);
		memcpy(px->g[0], px->g[1], 18);
	}
	for (int r = 0; r < 9 && !u; r++) {
		px->rb[r][0] = px->rb[r][1];
		px->g[r][0] = px->g[r][1];
	}
}

/* Columns p0 to p1 and rows q0 to q1 of the view lie in this block. */
static ALWAYS void draw_block(const struct pixels *px, int u, int v, int p0, int p1, int q0, int q1)
{
	uint16_t *to = g_line(g_y0) - g_y0 * LCD_W;
	int16_t down[LCD_W];
	for (int q = q0; q < q1; q++)
		down[q - q0] = (int16_t)beyond(1, q, v);
	for (int p = p0; p < p1; p++) {
		uint32_t mix[9][2]; /* a column of the view, */
		int x = beyond(0, p, u), a = (x - 1) >> 5, n = place(p, q0);
		for (int r = 0; r < 9; r++) {
			mix[r][0] = mixed(px->rb[r][a], px->rb[r][a + 1], -(uint32_t)x & 31) >> 5 & 0x7ff07ff;
			mix[r][1] = mixed(px->g[r][a], px->g[r][a + 1], -(uint32_t)x & 31) >> 5;
		}
		for (const int16_t *d = down, *end = down + (q1 - q0); d < end; n += spot[2]) { /* and its pixels */
			int y = *d++;
			const uint32_t *m = mix[(y - 1) >> 5];
			to[n] = dotted(mixed(m[0], m[2], -(uint32_t)y & 31), mixed(m[1], m[3], -(uint32_t)y & 31), (uint32_t)n);
		}
	}
}

/* Draws what a copy has of the view into the strip, but for a row that is not complete. The view may have any size. Between the middles of two
 * pixels one colour flows into the other, so a small copy becomes soft, not coarse. */
__attribute__((optimize("O2", "tree-loop-im"))) static void show(const struct copy *c)
{
	int wide = across(c), next = c->at, q0 = 0, q1 = 0, q2 = 0;
	struct pixels px;
	struct last_row above;
	if (!c->n || !view.w)
		return;
	measure(c);
	for (int i = 0; i < c->n; i++) {
		int m = i % wide * 8, u = c->x + m, v = c->y + (c->from + i / wide) * 8, busy = c == &now && cut.n; /* trim() is at work: up to block cut.n */
		int at = busy && i == cut.n ? cut.from : next, level = c->level + (busy && i < cut.n ? cut.by : 0);
		next = behind(at);
		if (!m) {
			if (c->n - i < wide)
				return;
			q0 = edge(1, v << 16);
			q1 = edge(1, (v + 8) << 16);
			q2 = edge(1, ((v + 9) << 16) - 1); /* those before that need its last row */
		}
		int p0 = edge(0, u << 16), p1 = edge(0, (u + 8) << 16);
		if (q0 >= q2 || p0 >= edge(0, ((u + 9) << 16) - 1))
			continue;
		SPENT(25000 + 150 * (p1 - p0) * (q1 - q0));
		wdt_feed(); /* 50 of these can be in a strip */
		in_at = (uint32_t)at * 8 + 8;
		unpack_block(&px, &above, m, u, v, level);
		draw_block(&px, u, v, p0, p1, q0, q1);
	}
}
