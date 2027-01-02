/* From the blocks of a picture to its rows of pixels at another size. Shared by those who show pictures (photos.c,
 * coverjpeg.c). They define before: ACC, where the rows are made, ACROSS words each, UNIT_ROWS of them at a time; now.w, how many
 * pixels of them count; AHEAD, so many rows behind them are made as well, for the next unit (0 if there is no room for them); ROWS_PART, if the code is to
 * go to a place of its own. */
#ifndef ROWS_PART
#define ROWS_PART
#endif

static int clamp(int v, int most) { return v < 0 ? 0 : v > most ? most : v; }

/* The order in which the numbers of a block count */
static const uint8_t nat[64] = { 0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28,
	35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63 };

#ifndef OWN_PIXELS /* Photos has another one, and says here where the two functions below go */
/* The first and last pixels of a wave: its even part and its odd one. (Those of damaged files may be too large for an int.) */
#define PAIR(n, even, odd) \
	to[n] = (int16_t)((int)((uint32_t)(even) + (uint32_t)(odd)) >> s), to[56 - (n)] = (int16_t)((int)((uint32_t)(even) - (uint32_t)(odd)) >> s)

/* The way back, for numbers with 1 bit behind the point (down = 14) or none (13) */
ROWS_PART __attribute__((optimize("O2"), unused)) static void to_pixels(int16_t *a, int down)
{
	int16_t t[64], *from = a, *to = t;
	for (int s = 14, pass = 0; pass < 2; pass++, s = down, from = t, to = a)
		for (int i = 0; i < 8; i++, from += 8, to++) {
			int x = from[0], y = from[4], u = (x + y) * 11585 + (1 << s >> 1), v = (x - y) * 11585 + (1 << s >> 1);
			x = from[2], y = from[6];
			int p = x * 15137 + y * 6270, q = x * 6270 - y * 15137, e0 = u + p, e1 = v + q, e2 = v - q, e3 = u - p;
			int b = from[1], c = from[3], d = from[5], e = from[7];
			int o0 = b * 16069 + c * 13623 + d * 9102 + e * 3196, o1 = b * 13623 - c * 3196 - d * 16069 - e * 9102;
			int o2 = b * 9102 - c * 16069 + d * 3196 + e * 13623, o3 = b * 3196 - c * 9102 + d * 13623 - e * 16069;
			PAIR(0, e0, o0);
			PAIR(8, e1, o1);
			PAIR(16, e2, o2);
			PAIR(24, e3, o3);
		}
}
#endif

/* ---------- the rows being made ---------- */

/* UNIT_ROWS rows of pixels are added up in ACC: brightness, blue and red of a pixel in one word, with 1, 1 and 0 bits behind the
 * point. When something else has been there (lost), they are made once more. In files that were made very small they end far
 * below 0 or above 255: there is room for 384 more at both ends. */
static const uint8_t acc_up[3] = { 21, 10, 0 }, acc_bits[3] = { 1, 1, 0 };
static int32_t rest[3]; /* what rounding has left of each colour, for the next pixel */
static uint8_t lost;

#ifdef OWN_PIXELS
OWN_PIXELS
#endif
ROWS_PART __attribute__((unused)) static void acc_clear(int from, int bright, int color)
{
	uint32_t v = (uint32_t)(384 + bright) << 22 | (uint32_t)(384 + color) << 11 | (uint32_t)(384 + color);
	for (int i = from * ACROSS; i < (UNIT_ROWS + AHEAD) * ACROSS; i++)
		ACC[i] = v;
	memset(rest, 0, sizeof(rest));
	lost = 0;
}

/* Colour k of a pixel, 3 bits behind the point. Shifted up like this the last one has 1 bit there, too, which is 0. */
static inline int row_part(uint32_t v, int k) { return ((int)(v << 11 * k >> 21) - 768) * 4; }

/* Adds nx x ny pixels of colour k, 3 bits behind the point, rows 8 apart. x and y: their edges in 256ths of a pixel of the
 * copy; y begins with the first row being made. Each counts for as much of a pixel there as it covers. */
#ifdef OWN_PIXELS
OWN_PIXELS
#else /* there is not enough room for that in Photos */
__attribute__((optimize("O2")))
#endif
ROWS_PART __attribute__((unused)) static void add(int k, const int *x, int nx, const int *y, int ny, const int16_t *px)
{
	int down = 19 - acc_bits[k], up = acc_up[k], w = now.w * 256, left = rest[k];
	for (; ny--; y++, px += 8)
		for (int a = y[0] < 0 ? 0 : y[0], b; a < y[1] && a < (UNIT_ROWS + AHEAD) * 256; a = b) {
			uint32_t *line = ACC + (a >> 8) * ACROSS;
			b = (a | 255) + 1;
			int high = (b < y[1] ? b : y[1]) - a;
			for (int i = 0; i < nx; i++)
				for (int c = x[i] < 0 ? 0 : x[i], end = x[i + 1] < w ? x[i + 1] : w, d; c < end; c = d) {
					d = (c | 255) + 1;
					left += px[i] * high * ((d < end ? d : end) - c);
					line[c >> 8] += (uint32_t)(left >> down) << up;
					left &= (1 << down) - 1;
				}
		}
	rest[k] = left;
}
