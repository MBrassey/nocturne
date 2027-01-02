/* The picture of clipapp.c: some hundred points of light. Each voice has a sign that they gather to, and that moves with what is heard; while it is being
 * saved they are a ring, and light up one after the other. Part of clipapp.c. */
#define TOP 20
#define TALL 92 /* rows of it */
#define MID_X 64
#define MID_Y 65
#define POINTS 200
#define GATHER 380 /* ms to another sign. Not all of them leave at once: */
#define LAG 140

/* A sign is made of strokes, one after the other, with POINTS in all. How each goes: */
enum { RING, LOBES, EGG, SLANT, BOX, LINE, CLOUD, HOLES, ARCH };
struct stroke {
	uint8_t how, n;       /* so many points */
	int8_t x, y, rx, ry;  /* from the middle of the picture to its own, and how far it goes from there */
	uint8_t from, turn;   /* of a ring, where it begins and how far it goes round, in 256ths: 0 = right, 64 = below; turn 0 = all round */
	int8_t more;          /* LOBES: how many; EGG: so much narrower below, and SLANT: lower on the right, in 64ths; HOLES: the radius of one of ten */
	uint8_t moves, light; /* so many pixels it goes with the wave; how bright it is, and above that (* 16) it hears everything so much later */
};
#define LATER(n) ((n) << 4)

static const struct stroke signs[] = {
	/* as it was: the sound itself */
	{ RING, 200, 0, 0, 30, 30, 192, 0, 0, 13, 9 },
	/* deep */
	{ LOBES, 130, 0, 0, 35, 35, 192, 0, 3, 7, 11 }, { LOBES, 70, 0, 0, 21, 21, 192, 0, 3, 5, 7 | LATER(1) },
	/* high */
	{ LOBES, 120, 0, 0, 22, 22, 192, 0, 12, 9, 11 }, { RING, 80, 0, 0, 12, 12, 192, 0, 0, 5, 8 },
	/* giant */
	{ RING, 84, 0, 0, 41, 41, 192, 0, 0, 5, 14 }, { RING, 70, 0, 0, 35, 35, 192, 0, 0, 6, 14 }, { RING, 46, 0, 0, 22, 22, 192, 0, 0, 12, 12 },
	/* robot: its head, eyes, mouth, ears and aerial */
	{ BOX, 92, 0, 5, 31, 26, 192, 0, 0, 0, 10 }, { BOX, 18, -13, -3, 6, 5, 0, 0, 0, 0, 14 }, { BOX, 18, 13, -3, 6, 5, 0, 0, 0, 0, 14 },
	{ LINE, 32, 0, 17, 17, 0, 0, 0, 0, 9, 13 }, { LINE, 8, -37, 4, 0, 7, 0, 0, 0, 0, 12 }, { LINE, 8, 37, 4, 0, 7, 0, 0, 0, 0, 12 },
	{ LINE, 8, 0, -27, 0, 5, 0, 0, 0, 0, 10 }, { RING, 16, 0, -37, 4, 4, 192, 0, 0, 3, 14 },
	/* whisper */
	{ CLOUD, 200, 0, 0, 46, 32, 0, 0, 0, 6, 7 },
	/* alien: its head, eyes, mouth and feelers */
	{ EGG, 88, 0, 6, 27, 31, 192, 0, 20, 2, 10 }, { SLANT, 28, -11, 3, 8, 5, 0, 0, 34, 0, 14 }, { SLANT, 28, 11, 3, 8, 5, 0, 0, -34, 0, 14 },
	{ LINE, 14, 0, 26, 6, 0, 0, 0, 0, 5, 12 }, { RING, 13, -25, -24, 14, 14, 200, 52, 0, 0, 9 }, { RING, 13, 25, -24, 14, 14, 132, 52, 0, 0, 9 },
	{ RING, 8, -25, -39, 2, 2, 0, 0, 0, 3, 14 }, { RING, 8, 25, -39, 2, 2, 0, 0, 0, 3, 14 },
	/* telephone: its dial */
	{ RING, 64, 0, 0, 43, 43, 192, 0, 0, 0, 8 }, { HOLES, 110, 0, 0, 31, 31, 216, 212, 6, 0, 11 }, { RING, 26, 0, 0, 15, 15, 192, 0, 0, 8, 10 },
	/* echo */
	{ RING, 20, 0, 0, 6, 6, 192, 0, 0, 7, 15 }, { RING, 30, 0, 0, 15, 15, 192, 0, 0, 7, 13 | LATER(1) },
	{ RING, 42, 0, 0, 24, 24, 192, 0, 0, 6, 11 | LATER(2) }, { RING, 50, 0, 0, 33, 33, 192, 0, 0, 5, 9 | LATER(3) },
	{ RING, 58, 0, 0, 42, 42, 192, 0, 0, 4, 7 | LATER(4) },
	/* hall */
	{ ARCH, 36, 0, 30, 10, 16, 0, 0, 0, 3, 14 }, { ARCH, 46, 0, 34, 20, 25, 0, 0, 0, 3, 11 | LATER(1) }, { ARCH, 54, 0, 38, 31, 34, 0, 0, 0, 3, 9 | LATER(2) },
	{ ARCH, 64, 0, 43, 43, 43, 0, 0, 0, 3, 7 | LATER(3) },
};

#define WAVE 32 /* half of a ring has so many steps of it, and the other half the same from behind: so it closes */
static int8_t wave[WAVE + 2]; /* the last one is only there for what lies between it and the one before */
static uint8_t levels[6];            /* how loud it is, 0 to 15, and was 80 ms ago and so on */
static uint8_t shown;                /* which sign: that of a voice (voice.h) */
static int8_t was[POINTS][2];        /* where the points were when it was another one, from the middle */
static uint32_t gather_t, picture_t; /* that was then; and the time that is on show */
static uint32_t warm[33];            /* light from none over the accent's color to that of words, as spread() */
static uint8_t inked;                /* dark on light: it colors the page */

#define CHANNELS 0x07e0f81fu /* green, red and blue with room between them, to count with all at once */
#define HALF 0x01004008u /* half a step of each: what is cut off would be missing in all three, and a little light on paper would be gray */
static inline uint32_t spread(uint16_t c) { return (c | (uint32_t)c << 16) & CHANNELS; }

static void mix_colors(void)
{
	uint16_t c = T->accent;
	inked = (uint8_t)on_paper();
	if (!inked && (c >> 11) + (c >> 5 & 63) + (c & 31) > 100) /* nearly white: it would not look like a glow */
		c = g_mix(0, c, 9);
	for (int i = 0; i <= 16; i++) {
		warm[i] = spread(g_mix(0, c, i));
		warm[16 + i] = spread(g_mix(c, T->text, i));
	}
}

static void light_up(uint16_t *p, unsigned k)
{
	uint32_t v = spread(*p), full = 0x08010020;
	if (inked) { /* at 16 it has the accent's color, as on a dark page */
		k = k > 16 ? 16 : k;
		v = (v * (16 - k) + warm[16] * k + HALF) >> 4;
	} else {
		v += warm[k];
		full &= v | v >> 1; /* a channel that runs over becomes full */
		if (full)
			v |= full - (full >> 5);
	}
	v &= CHANNELS;
	*p = (uint16_t)(v | v >> 16);
}

/* A point of light, its middle at x, y */
static void shine(float x, float y, float light)
{
	for (int j = (int)y - 2; j < (int)y + 4; j++) {
		uint16_t *p = g_line(j);
		for (int i = (int)x - 2; p && i < (int)x + 4; i++) {
			float dx = (float)i - x, dy = (float)j - y, f = 1 - (dx * dx + dy * dy) * .104f;
			if (f <= 0 || i < g_x0 || i >= g_x1)
				continue;
			f *= f;
			int k = (int)(light * f * f);
			if (k)
				light_up(&p[i], k > 32 ? 32 : (unsigned)k);
		}
	}
}

static float sine(float x) { return voice_sine(x); }
static float within(float v, float most) { return v > most ? most : v < -most ? -most : v; }

/* The first stroke of a sign */
static const struct stroke *sign(int which)
{
	const struct stroke *s = signs;
	for (int n = which * POINTS; n; s++)
		n -= s->n;
	return s;
}

/* One half of a column, the arch, and the other half: u from 0 to 1 */
static void along_arch(const struct stroke *s, float u, float push, float *x, float *y)
{
	float round = 1.5708f * (float)s->rx, way = u * 2 * ((float)s->ry + round) - (float)s->ry - round, side = way < 0 ? -1 : 1;
	way *= side;
	if (way > round) {
		*x = side * ((float)s->rx + push);
		*y = way - round - (float)s->ry;
	} else {
		*x = sine(side * way / round / 4) * ((float)s->rx + push);
		*y = -(float)s->ry - sine(.25f - way / round / 4) * ((float)s->rx + push);
	}
}

/* Where point k of a stroke is, from the middle of the picture */
static void place_point(const struct stroke *s, int k, float *x, float *y)
{
	float u = ((float)k + .5f) / (float)s->n, t = (float)(picture_t & 0xfffff) / 1000, a = ((float)s->from + u * (float)(s->turn ? s->turn : 256)) / 256;
	float half = u < .5f ? 2 * u : 2 - 2 * u, r = 1;
	int at = (int)(half * (WAVE * 16)), i = at >> 4; /* between two steps of the wave it goes straight on: else the line would have steps */
	float v = (float)((wave[i] * 16 + (wave[i + 1] - wave[i]) * (at & 15)) * s->moves) / (127 * 16);
	if (s->how == CLOUD) {
		a = (float)k * .381966f + .03f * t;
		r = g_root(u) + .05f * sine(.3f * t + (float)k * .37f);
	}
	float c = sine(a + .25f), d = sine(a);
	switch (s->how) {
	case LOBES: r += (s->more > 9 ? .09f : .15f) * sine((float)s->more * (a + .25f) + (s->more > 9 ? .8f : .16f) * t); break;
	case EGG: c *= 1 - d * (float)s->more / 64; break;
	case SLANT: d += c * (float)s->more / 64; break;
	case BOX: c = within(1.2f * c, 1), d = within(1.2f * d, 1); break;
	case LINE: /* the wave is largest in its middle */
		*x = (float)s->x + (2 * u - 1) * (float)s->rx;
		*y = (float)s->y + (2 * u - 1) * (float)s->ry + v * half;
		return;
	case HOLES:
		a = ((float)s->from + (float)(k / 11) * (float)s->turn / 9) / 256;
		c = sine(a + .25f) + sine((float)(k % 11) / 11) * (float)s->more / (float)s->rx;
		d = sine(a) + sine((float)(k % 11) / 11 + .25f) * (float)s->more / (float)s->rx;
		break;
	case ARCH:
		along_arch(s, u, v, x, y);
		*x += (float)s->x;
		*y += (float)s->y;
		return;
	}
	*x = (float)s->x + c * ((float)s->rx * r + v);
	*y = (float)s->y + d * ((float)s->ry * r + v);
}

/* ..and where it is now, on its way there */
static void find_point(const struct stroke *s, int k, int i, float *x, float *y)
{
	float way = ((float)(int32_t)(picture_t - gather_t) - (float)i * LAG / POINTS) / (GATHER - LAG);
	place_point(s, k, x, y);
	if (way >= 1)
		return;
	way = way < 0 ? 0 : way * way * (3 - 2 * way);
	*x = (float)was[i][0] + (*x - (float)was[i][0]) * way;
	*y = (float)was[i][1] + (*y - (float)was[i][1]) * way;
}

/* Another sign is to be seen: from where they are now, the points go there */
static void gather(int to)
{
	const struct stroke *s = sign(shown);
	float x, y;
	for (int i = 0, k = 0; i < POINTS; i++, k++) {
		if (k == s->n)
			s++, k = 0;
		find_point(s, k, i, &x, &y);
		was[i][0] = (int8_t)x;
		was[i][1] = (int8_t)y;
	}
	shown = (uint8_t)to;
	gather_t = picture_t = clock_ms();
}

/* All of them, as far as they are in the strip that is drawn. lit: so many, as they are a ring; -1 = it is a sign */
static void points(int lit)
{
	const struct stroke *s = sign(shown);
	float x, y;
	for (int i = 0, k = 0; i < POINTS; i++, k++) {
		if (k == s->n)
			s++, k = 0;
		find_point(s, k, i, &x, &y);
		y += MID_Y;
		if (!g_hit((int)y - 3, 8))
			continue;
		float light = (float)(s->light & 15) * (1 + (float)levels[s->light >> 4] / 12);
		shine(MID_X + x, y, lit < 0 ? light : i < lit ? 20 : 3);
	}
}

/* What is heard just now: its wave, and how loud it is */
static void listen(const int16_t *p, int n, uint32_t rate)
{
	static uint32_t heard_t;
	static int high;
	int step = (int)(rate / 6000) + 1, peak = 0, at = 0;
	for (int i = 0; i < n; i++)
		peak = __builtin_abs(p[2 * i]) > peak ? __builtin_abs(p[2 * i]) : peak;
	high = peak > high ? peak : high - (high - peak) / 32;
	while (at < n / 3 && !(p[2 * at] < 0 && p[2 * at + 2] >= 0)) /* it stands still if it begins where the sound goes up */
		at++;
	for (int i = 0; i <= WAVE; i++) {
		int v = at + i * step < n ? p[2 * (at + i * step)] * 127 / (high + 700) : 0;
		wave[i] = (int8_t)((wave[i] + 2 * v) / 3);
	}
	wave[0] = wave[1]; /* there both halves of a ring meet: else it would have a dent above and one below */
	wave[WAVE] = wave[WAVE - 1];
	if (clock_ms() - heard_t > 80) {
		heard_t = clock_ms();
		memmove(levels + 1, levels, sizeof(levels) - 1);
	}
	levels[0] = (uint8_t)(peak * 15 / (high + 700));
}
