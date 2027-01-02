/* See mjpeg.h. What does not depend on how a picture lies on the display is in film_jpeg.h.
 *
 * Turning and mirroring cost nothing. A block of 8x8 coefficients put together with its rows and columns exchanged gives a turned
 * block, and one with every second coefficient negated a mirrored one. The table that says where a coefficient goes and what it is
 * multiplied with (put[]) does both. */
#include <string.h>
#include "mjpeg.h"
#include "codec.h"
#include "gfx.h"

struct mjpeg mjpeg;
#define LOOK 10
#define LOOK_FIRST 8
_Static_assert(4 << LOOK <= CODEC_MORE && 4 << LOOK <= sizeof(song_wide), "size");
static uint32_t *const ahead[2] = { codec_more, (uint32_t *)(void *)song_wide };
#define TILE 32
#define TILE_H TILE
#define ALSO(which) /* all of it is in one piece */
#define CONST(which)
#include "film_jpeg.h"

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

void mjpeg_open(void) { forget(); }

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

const uint8_t *mjpeg_head(const uint8_t *p, const uint8_t *end) { return read_head(p, end); }
void mjpeg_bare(int w, int h) { no_head(w, h); }
