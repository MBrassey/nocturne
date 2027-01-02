/* From rows of red, green and blue, of a picture of any size, to the rows of a smaller one as squeeze.h reads them: each new pixel is the exact mean of what
 * it covers. Shared by those who make covers of pictures that come like that, of songs (coverrows.h) and of books (bookcover_png.h). They define before:
 * ACROSS and DOWN, the pixels of the cover, and MOST_ACROSS, for which there has to be room; `rows`, where the new ones go, six of them behind two that are
 * kept; seal(), which makes blocks of four of them (unit); org_x and org_y, where the cover begins; SPENT(); ADDING, if that is not to be a variable. */

#ifndef SMALL_PART
#define SMALL_PART /* where the code goes */
#endif

/* Red, green and blue of the row that is being made, and of the row of the file that goes into it. Each pixel of the file counts for as
 * much of a new one as it covers, in 256ths each way. */
struct adding { uint32_t sum[MOST_ACROSS][3], line[MOST_ACROSS][3]; };
#ifndef ADDING
static struct adding adding;
#define ADDING (&adding)
#endif
static uint32_t wide, high, y;    /* pixels in the file; the row that comes next */
static uint32_t scale;            /* the new size of one, 16 bits behind the point */

/* n pixels of the file from x on: red is at c[red], green `next` bytes behind it, blue as far again; the next pixel is `step` further. */
SMALL_PART __attribute__((optimize("O2"))) static void dots(uint32_t x, uint32_t n, const uint8_t *c, int step, int red, int next)
{
	const uint8_t *g = c + red + next;
	SPENT(n * 25);
	while (n) {
		int at = (int)(x * scale >> 8) - org_x * 256, end;
		uint32_t i = (uint32_t)(at >> 8), k = ((((uint32_t)org_x + i + 1) << 16) + 255) / scale - x, r = 0, m = 0, b = 0;
		if (at < 0 || i >= (uint32_t)ACROSS) { /* the first and the last may lie partly outside */
			k = 0;
		} else if (k) { /* so many lie entirely in the same new one */
			k = k < n ? k : n;
			for (const uint8_t *to = g + (int)k * step; g != to; g += step) {
				r += g[-next];
				m += *g;
				b += g[next];
			}
			uint32_t part = (uint32_t)((int)((x + k) * scale >> 8) - org_x * 256 - at), *to = ADDING->line[i];
			to[0] += r * part / k;
			to[1] += m * part / k;
			to[2] += b * part / k;
			x += k;
			n -= k;
			continue;
		}
		x++; /* this one covers several, or parts of them */
		n--;
		end = (int)(x * scale >> 8) - org_x * 256;
		for (at = at < 0 ? 0 : at, end = end < ACROSS * 256 ? end : ACROSS * 256; at < end; at = (at | 255) + 1) {
			uint32_t part = (uint32_t)((end < (at | 255) + 1 ? end : (at | 255) + 1) - at), *to = ADDING->line[at >> 8];
			to[0] += g[-next] * part;
			to[1] += *g * part;
			to[2] += g[next] * part;
		}
		g += step;
	}
}

/* The row of the file is complete, and stands for n of them. 1 = the picture is, too */
SMALL_PART static int row_done(uint32_t n)
{
	int a = (int)(y * scale >> 8) - org_y * 256, end = (int)((y + n) * scale >> 8) - org_y * 256, all = DOWN * 256;
	uint32_t *sum = ADDING->sum[0], *line = ADDING->line[0];
	for (a = a < 0 ? 0 : a, end = end < all ? end : all; a < end;) {
		int b = (a | 255) + 1, at = a >> 8;
		uint32_t part = (uint32_t)((b < end ? b : end) - a), *to = rows + (2 + (at + 3) % 4) * ACROSS;
		for (int i = 0; i < ACROSS * 3; i++)
			sum[i] += line[i] * part;
		a = b;
		if (b > end)
			break;
		for (int i = 0; i < ACROSS; i++) { /* a new row, as jpeg_rows.h has them */
			int r = (int)(sum[3 * i] >> 13), g = (int)(sum[3 * i + 1] >> 13), b = (int)(sum[3 * i + 2] >> 13); /* 3 bits behind the point */
			int l = (77 * r + 150 * g + 29 * b + 512) >> 10, cb = (-43 * r - 85 * g + 128 * b + 512) >> 10, cr = (128 * r - 107 * g - 21 * b + 1024) >> 11;
			to[i] = (uint32_t)(l + 768) << 21 | (uint32_t)(cb + 1024) << 10 | (uint32_t)(cr + 512);
		}
		memset(sum, 0, sizeof(ADDING->sum));
		if (at % 4 == 0 || at == DOWN - 1) {
			seal();
			wdt_feed(); /* a very small picture makes them all at once */
		}
	}
	memset(line, 0, sizeof(ADDING->line));
	y += n;
	return unit * 4 == DOWN;
}
