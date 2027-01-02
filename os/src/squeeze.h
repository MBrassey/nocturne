/* From pixels to the blocks in which covers are kept (blocks.h). Shared by those who make covers, of songs (coverdraw.h) and of books (bookcover.c).
 * They include before: jpeg_rows.h, whose rows this reads; and define SPENT().
 *
 * Making a picture so much smaller takes some of its sharpness. To give it back a pixel is compared with its neighbours: so a row of blocks needs one
 * row of pixels more above it and below. */

/* A pixel of these rows as red, green and blue, a little sharper. It is number `at` of a row with so many */
static inline void sharp(const uint32_t *p, int at, int across, float *c)
{
	int l = row_part(*p, 0), blue = row_part(*p, 1) - 1024, red = row_part(*p, 2) - 1024;
	int near = row_part(p[-across], 0) + row_part(p[across], 0) + row_part(p[at ? -1 : 0], 0) + row_part(p[at < across - 1 ? 1 : 0], 0);
	l += (4 * l - near) * 9 >> 7;
	c[0] = (float)clamp(l + (359 * red >> 8), 2040) * .125f;
	c[1] = (float)clamp(l - ((88 * blue + 183 * red) >> 8), 2040) * .125f;
	c[2] = (float)clamp(l + (454 * blue >> 8), 2040) * .125f;
}

/* The nearest colour that the display has */
static uint32_t shade(const float *c)
{
	static const uint8_t most[3] = { 31, 63, 31 };
	uint32_t v = 0;
	for (int k = 0; k < 3; k++)
		v = v << (k == 1 ? 6 : 5) | (uint32_t)clamp((int)(c[k] * most[k] * (1 / 255.f) + .5f), most[k]);
	return v;
}

/* The line through all sixteen colours along which they differ most, as its two ends: a little less far than the outermost pixels. It is where
 * the sums of their products grow to when they are applied again and again, beginning with those of the colour that differs most. (Any other
 * beginning can be across that line, and never comes near it.) */
static void longest_line(const float (*px)[3], const float *mean, float (*end)[3])
{
	float both[3][3], dir[3], all = 0, low = 0, high = 0;
	int widest = 0;
	for (int k = 0; k < 3; k++) {
		for (int n = 0; n <= k; n++) {
			float sum = 1e-3f;
			for (int i = 0; i < 16; i++)
				sum += (px[i][k] - mean[k]) * (px[i][n] - mean[n]);
			both[k][n] = both[n][k] = sum;
		}
		widest = both[k][k] > both[widest][widest] ? k : widest;
	}
	memcpy(dir, both[widest], sizeof(dir));
	for (int turn = 0; turn < 3; turn++) {
		float next[3], most = 0;
		for (int k = 0; k < 3; k++) {
			next[k] = both[k][0] * dir[0] + both[k][1] * dir[1] + both[k][2] * dir[2];
			most = __builtin_fabsf(next[k]) > most ? __builtin_fabsf(next[k]) : most;
		}
		for (int k = 0; k < 3; k++)
			dir[k] = next[k] / most;
	}
	for (int k = 0; k < 3; k++)
		all += dir[k] * dir[k];
	for (int i = 0; i < 16; i++) {
		float t = 0;
		for (int k = 0; k < 3; k++)
			t += (px[i][k] - mean[k]) * dir[k];
		low = t < low ? t : low;
		high = t > high ? t : high;
	}
	float in = (high - low) * (1 / 32.f);
	for (int k = 0; k < 3; k++) {
		end[0][k] = mean[k] + dir[k] * (low + in) / all;
		end[1][k] = mean[k] + dir[k] * (high - in) / all;
	}
}

/* What each pixel has of the second of two colours, and the sums of that from which one sees how well they fit */
struct shares { uint64_t mix; float from[3], d[3], w1, w2, sum[3]; };
static void share(const float (*px)[3], uint32_t a, uint32_t b, struct shares *s)
{
	float dd = 1e-3f, base = .5f;
	memset(s, 0, sizeof(*s));
	for (int k = 0; k < 3; k++) {
		int up = k == 1 ? 5 : k ? 0 : 11, most = k == 1 ? 63 : 31;
		s->from[k] = (float)(a >> up & (uint32_t)most) * 255.f / (float)most;
		s->d[k] = (float)(b >> up & (uint32_t)most) * 255.f / (float)most - s->from[k];
		dd += s->d[k] * s->d[k];
	}
	for (int k = 0; k < 3; k++)
		base -= s->from[k] * s->d[k] * 7 / dd;
	for (int i = 0; i < 16; i++) {
		float t = base + (px[i][0] * s->d[0] + px[i][1] * s->d[1] + px[i][2] * s->d[2]) * (7 / dd);
		uint32_t m = (uint32_t)clamp((int)t, 7);
		float w = (float)cover_mix(m) * (1 / 16.f);
		s->mix = s->mix >> 3 | (uint64_t)m << 45;
		s->w1 += w;
		s->w2 += w * w;
		for (int k = 0; k < 3; k++)
			s->sum[k] += w * px[i][k];
	}
}

/* Sixteen pixels (red, green, blue) become two colours and what each has of them. The ends of the longest line through them move to where they
 * fit best. All that needs only sums over the pixels. */
static void squeeze(const float (*px)[3], struct block *best)
{
	float mean[3] = { 0, 0, 0 }, end[2][3], square = 0, least = 1e9f;
	for (int k = 0; k < 3; k++)
		for (int i = 0; i < 16; i++) {
			mean[k] += px[i][k] * (1 / 16.f);
			square += px[i][k] * px[i][k];
		}
	longest_line(px, mean, end);
	for (int turn = 0; turn < 3; turn++) {
		uint32_t a = shade(end[0]), b = shade(end[1]);
		struct shares s;
		share(px, a, b, &s);
		float wrong = square; /* the squares of that: from the sums of the shares, their squares, and the pixels that have them */
		for (int k = 0; k < 3; k++)
			wrong += s.from[k] * (16 * s.from[k] + 2 * (s.d[k] * s.w1 - 16 * mean[k])) + s.d[k] * (s.d[k] * s.w2 - 2 * s.sum[k]);
		if (wrong < least) {
			least = wrong;
			best->a = (uint16_t)a;
			best->b = (uint16_t)b;
			memcpy(best->mix, &s.mix, 6);
		}
		float det = 16 * s.w2 - s.w1 * s.w1;
		if (det < .02f) /* one colour */
			break;
		for (int k = 0; k < 3; k++) {
			float slope = (16 * s.sum[k] - 16 * mean[k] * s.w1) / det;
			end[0][k] = mean[k] - slope * s.w1 * (1 / 16.f);
			end[1][k] = end[0][k] + slope;
		}
	}
	SPENT(9000);
}
