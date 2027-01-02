/* Photos: how a photo lights the dark around it. Two parts need that, and only one of them is there at a time. So each has it for itself: it says
 * with RAYS where it belongs, and gives ray() and rays() names of its own. */

/* The light from one edge, d pixels away from it: a row or column of pixels, from its beginning to its end and as far beyond them.
 * deep: the room beside the photo and above it */
RAYS static void ray(int16_t (*ring)[3], const int *deep, int edge, int d)
{
	uint16_t *to = g_line(g_y0) - g_y0 * LCD_W;
	int tall = edge & 1, len = view.size[tall], at = edge % 3 ? view.size[!tall] - 1 + d : -d, back = edge > 1 ? -1 : 1, step = (16 << 16) / view.all[tall];
	int a = sight[tall][0] > tall - d ? sight[tall][0] : tall - d, b = sight[tall][1] < len + d - tall ? sight[tall][1] : len + d - tall;
	if (at < sight[!tall][0] || at >= sight[!tall][1])
		return;
	while (a < b) { /* one field after the other: the brightness is the same all along the edge. Behind the corner one pixel after the other */
		int beyond = a < 0 ? -a : a >= len ? a - len + 1 : 0, end = beyond ? a + 1 : b < len ? b : len, n = tall ? place(at, a) : place(a, at);
		/* the place on the edge, 16 bits behind the point. Behind a corner it stays there, so that the light of both edges is the same */
		int u = a < 0 ? -32768 : beyond ? 31 << 15 : (a + view.begin[tall]) * step + step / 2 - 32768;
		float x = (float)d / (float)deep[!tall], y = (float)beyond / (float)deep[tall], f = 1 - g_root(x * x + y * y);
		int bright = 410 + (f > 0 ? (int)(f * (682 + 1448 * f)) : 0); /* of 4096: .10 + .52 f^1.6 */
		uint32_t rb[2], g[2]; /* see dotted() */
		u = (edge << 20) + (back < 0 ? (15 << 16) - u : u);
		int field = u >> 16;
		for (int k = 0; k < 2; k++) {
			const int16_t *c = ring[(field + k) & 63];
			rb[k] = (uint32_t)(c[0] * bright / 33689 | c[2] * bright / 33689 << 16);
			g[k] = (uint32_t)(c[1] * bright / 33157);
		}
		do {
			to[n] = dotted(mixed(rb[1], rb[0], u >> 11 & 31), mixed(g[1], g[0], u >> 11 & 31), (uint32_t)n);
			n += spot[1 + tall];
			u += step * back;
		} while (++a < end && u >> 16 == field);
	}
}

/* Outwards, one pixel after the other: the farther away, the softer, as the colours flow into each other. */
RAYS static void rays(void)
{
	int16_t ring[64][3], *to = *ring; /* 6 bits behind the point */
	const uint8_t *from = *glow;
	int most = 0, deep[2], soft[2];
	for (int i = 0; i < 64 * 3; i++)
		*to++ = (int16_t)(*from++ << 6);
	for (int i = 0; i < 2; i++) {
		int side = view.size[i], room = ((spot[1 + i] % LCD_W ? LCD_W : LCD_H) - side + 1) / 2;
		deep[i] = room < 32 ? 32 : room; /* it gets darker up to the end of the display, but not too soon */
		most = -sight[i][0] > most ? -sight[i][0] : most;
		most = sight[i][1] - side > most ? sight[i][1] - side : most;
	}
	for (int d = 1; d <= most; d++) {
		for (int i = 0; i < 2; i++) { /* of 65536: (.5625 + .10125 d) / the length of a field squared */
			int all = view.all[i] * view.all[i], s = (9437184 + 1698693 * d) / all;
			soft[i] = s > 16384 ? 16384 : s;
		}
		for (int k = 0; k < 3; k++) {
			int before = ring[63][k], start = ring[0][k], here = start;
			for (int i = 0; i < 64; i++) {
				int next = i < 63 ? ring[i + 1][k] : start;
				ring[i][k] = (int16_t)(here + (((before - 2 * here + next) * soft[i >> 4 & 1] + 32768) >> 16));
				before = here;
				here = next;
			}
		}
		for (int edge = 0; edge < 4; edge++)
			ray(ring, deep, edge, d);
	}
}
