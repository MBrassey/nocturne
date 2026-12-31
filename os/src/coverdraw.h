/* From rows of pixels to the cover: 48x48 or 96x96 pixels in blocks (coverart.h). Shared by the parts that make covers.
 *
 * Four new rows at a time are added up in ACC (jpeg_rows.h). Two rows before them are kept, because a pixel is compared with its
 * neighbours: making a picture so much smaller takes some of its sharpness, and this gives it back. So unit u has the rows
 * 4 u + 1 to 4 u + 4 of the picture, and makes row u of the blocks. Two more behind them are begun already. */

static struct { int w; } now;                    /* pixels, each way */
static struct block *to;                         /* the picture */
#define UNIT_ROWS 4
#define AHEAD 2
#define ROWS (2 + UNIT_ROWS + AHEAD)             /* -1 to 6 of the row of blocks */
#ifndef SMALL_ROWS
static uint32_t small_rows[ROWS * SMALL];
#define SMALL_ROWS small_rows
#endif
static uint32_t *rows;
_Static_assert(ROWS * 2 * SMALL * sizeof(*rows) == LARGE_ROWS, "size");
#define ACROSS now.w
#define ACC (rows + 2 * now.w)
#include "jpeg_rows.h"

/* The nearest colour that the display has */
static uint32_t shade(const float *c)
{
	static const uint8_t most[3] = { 31, 63, 31 };
	uint32_t v = 0;
	for (int k = 0; k < 3; k++)
		v = v << (k == 1 ? 6 : 5) | (uint32_t)clamp((int)(c[k] * most[k] * (1 / 255.f) + .5f), most[k]);
	return v;
}

/* Sixteen pixels (red, green, blue) become two colours and what each has of them. The line through all their colours along which
 * they differ most is found first: it is where the sums of their products grow to when they are applied again and again. Then the
 * ends of it move to where they fit best. All that needs only sums over the pixels. */
static void squeeze(const float (*px)[3], struct block *best)
{
	float mean[3], dir[3] = { 1, 1, 1 }, both[3][3], end[2][3], square = 0, low = 0, high = 0, least = 1e9f;
	for (int k = 0; k < 3; k++) {
		mean[k] = 0;
		for (int i = 0; i < 16; i++) {
			mean[k] += px[i][k] * (1 / 16.f);
			square += px[i][k] * px[i][k];
		}
		for (int n = 0; n <= k; n++) {
			float sum = 1e-3f;
			for (int i = 0; i < 16; i++)
				sum += (px[i][k] - mean[k]) * (px[i][n] - mean[n]);
			both[k][n] = both[n][k] = sum;
		}
	}
	for (int turn = 0; turn < 5; turn++) {
		float next[3], most = 0;
		for (int k = 0; k < 3; k++) {
			next[k] = both[k][0] * dir[0] + both[k][1] * dir[1] + both[k][2] * dir[2];
			most = __builtin_fabsf(next[k]) > most ? __builtin_fabsf(next[k]) : most;
		}
		for (int k = 0; k < 3; k++)
			dir[k] = next[k] / most;
	}
	float all = dir[0] * dir[0] + dir[1] * dir[1] + dir[2] * dir[2];
	for (int i = 0; i < 16; i++) {
		float t = 0;
		for (int k = 0; k < 3; k++)
			t += (px[i][k] - mean[k]) * dir[k];
		low = t < low ? t : low;
		high = t > high ? t : high;
	}
	for (int k = 0; k < 3; k++) { /* a little less far than the outermost pixels */
		float in = (high - low) * (1 / 32.f);
		end[0][k] = mean[k] + dir[k] * (low + in) / all;
		end[1][k] = mean[k] + dir[k] * (high - in) / all;
	}
	for (int turn = 0; turn < 3; turn++) {
		uint32_t a = shade(end[0]), b = shade(end[1]);
		float from[3], d[3], dd = 1e-3f, base = .5f, w1 = 0, w2 = 0, sum[3] = { 0, 0, 0 }, wrong = square;
		uint64_t mix = 0;
		for (int k = 0; k < 3; k++) {
			int up = k == 1 ? 5 : k ? 0 : 11, most = k == 1 ? 63 : 31;
			from[k] = (float)(a >> up & (uint32_t)most) * 255.f / (float)most;
			d[k] = (float)(b >> up & (uint32_t)most) * 255.f / (float)most - from[k];
			dd += d[k] * d[k];
		}
		for (int k = 0; k < 3; k++)
			base -= from[k] * d[k] * 7 / dd;
		for (int i = 0; i < 16; i++) {
			float t = base + (px[i][0] * d[0] + px[i][1] * d[1] + px[i][2] * d[2]) * (7 / dd);
			uint32_t m = (uint32_t)clamp((int)t, 7);
			float w = (float)cover_mix(m) * (1 / 16.f);
			mix = mix >> 3 | (uint64_t)m << 45;
			w1 += w;
			w2 += w * w;
			for (int k = 0; k < 3; k++)
				sum[k] += w * px[i][k];
		}
		/* the squares of what is wrong: from the sums of the shares, their squares, and the pixels that have them */
		for (int k = 0; k < 3; k++)
			wrong += from[k] * (16 * from[k] + 2 * (d[k] * w1 - 16 * mean[k])) + d[k] * (d[k] * w2 - 2 * sum[k]);
		if (wrong < least) {
			least = wrong;
			best->a = (uint16_t)a;
			best->b = (uint16_t)b;
			memcpy(best->mix, &mix, 6);
		}
		float det = 16 * w2 - w1 * w1;
		if (det < .02f) /* one colour */
			break;
		for (int k = 0; k < 3; k++) {
			float slope = (16 * sum[k] - 16 * mean[k] * w1) / det;
			end[0][k] = mean[k] - slope * w1 * (1 / 16.f);
			end[1][k] = end[0][k] + slope;
		}
	}
	SPENT(9000);
}

/* The unit is complete: a row of blocks goes to where the camera wants it. */
static void seal(void)
{
	int side = now.w, last = side - 1;
	if (unit >= 0) {
		if (!unit) /* above the picture is what lies at its edge */
			memcpy(rows, rows + side, (size_t)side * 4);
		if (unit * 4 + 4 == side)
			memcpy(rows + 5 * side, rows + 4 * side, (size_t)side * 4);
		for (int b = 0; b < side; b += 4) {
			float px[16][3];
			int x = 0, y = 0;
			for (int i = 0; i < 16; i++) {
				const uint32_t *p = rows + ((i >> 2) + 1) * side + b + (i & 3);
				int at = b + (i & 3), l = row_part(*p, 0), blue = row_part(*p, 1) - 1024, red = row_part(*p, 2) - 1024;
				int near = row_part(p[-side], 0) + row_part(p[side], 0) + row_part(p[at ? -1 : 0], 0) + row_part(p[at < last ? 1 : 0], 0);
				l += (4 * l - near) * 9 >> 7;
				x = turned & 4 ? unit * 4 + (i >> 2) : at;
				y = turned & 4 ? at : unit * 4 + (i >> 2);
				x = turned & 1 ? last - x : x;
				y = turned & 2 ? last - y : y;
				float *c = px[(y & 3) * 4 + (x & 3)];
				c[0] = (float)clamp(l + (359 * red >> 8), 2040) * .125f;
				c[1] = (float)clamp(l - ((88 * blue + 183 * red) >> 8), 2040) * .125f;
				c[2] = (float)clamp(l + (454 * blue >> 8), 2040) * .125f;
			}
			squeeze((const float (*)[3])px, to + (y >> 2) * (side / 4) + (x >> 2));
		}
	}
	memcpy(rows, rows + 4 * side, (size_t)side * 4 * (2 + AHEAD));
	unit++;
	fresh = lost = 1;
}

/* 1 = this is the first call for a new picture, -1 = it is not wanted any more */
static int begun(void)
{
	to = covers.job ? place() : 0;
	if (!to)
		return -1;
	if (!art.begin)
		return 0;
	art.begin = 0;
	now.w = covers.size;
	rows = now.w == SMALL ? SMALL_ROWS : lists_spare(LARGE_ROWS);
	unit = -1;
	fresh = lost = 1;
	return 1;
}

/* That was all: the cover is there (1), this picture is no good (-1), or the storage failed. */
static int over(int how)
{
	if (how < 0)
		art.from = art.nth + 1;
	art.stage = failed ? LOST : how < 0 ? START : MADE;
	return FIND;
}
