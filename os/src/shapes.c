/* The picture of Pulse: see shapes.h. All of it is made anew 33 times a second, beside the sound: so what runs for each pixel is in whole numbers, and
 * what is the same for a whole line is worked out once. A picture takes 10 to 14 ms at 144 MHz. */
#include <string.h>
#include "shapes.h"
#include "gfx.h"
#include "lcd.h"
#include "ui.h"

/* Light is gathered for one row at a time, as if there were no colours yet: in the lower half of each number how much falls there, in the upper half the
 * same times the number of the shape it comes from. The colours of the shapes go in even steps from the innermost to the outermost: so mix_row() makes
 * all of them out of these two sums at once. */
static uint32_t light[LCD_W];
/* For red, green and blue, 4096 are one step of the display: how the innermost shape differs from the ground, and what each further one adds */
static uint32_t inks[3];
#define LIGHT(shape) (1u | (uint32_t)(shape) << 16)

#define CX 64
#define CY 77
static const uint8_t radius[SHAPES] = { 16, 29, 42, 54 };
#define REACH 7    /* so far a line shines */
static uint8_t shine[REACH * 8 + 16]; /* 8 for each pixel; the last ones are dark */
static struct look {
	uint8_t n, chosen;
	float cx, cy;
	int bright;              /* 256 = as it is when nothing happens */
	int flash;               /* 256 when a corner has just sounded, down to 0 */
	int hit;                 /* which one that was */
	float x[MOST_CORNERS], y[MOST_CORNERS];
} look[SHAPES];
/* A line of light, made ready once for the whole picture */
static struct ray {
	float x, y, ux, uy, len, by_ux, by_uy, top, bottom; /* where it begins and where it goes; 1 / ux and 1 / uy */
	int from, more;          /* how bright it is there, and so much more with each pixel of its length; 65536 = 1 */
	uint32_t key;
} rays[SHAPES * MOST_CORNERS + MOST_CORNERS];
static int all_rays;

void shapes_start(void)
{
	for (int i = 0; i < REACH * 8; i++) {
		int d = i * 32, core = d < 160 ? 255 : d < 352 ? 255 - (d - 160) * 255 / 192 : 0, far = REACH * 256 - d;
		int glow = far * far / (REACH * 256) * 70 / (REACH * 256);
		shine[i] = (uint8_t)(core > glow ? core : glow);
	}
}

uint16_t shape_colour(int s)
{
	uint16_t c = g_mix(T->accent, T->glow, s * 16 / 3);
	return on_paper() ? c : g_mix(c, T->text, 3);
}

static void make_inks(void)
{
	uint16_t in = shape_colour(0), out = shape_colour(SHAPES - 1), bg = T->bg;
	for (int i = 0; i < 3; i++) {
		int at = i ? i == 1 ? 5 : 0 : 11, most = i == 1 ? 63 : 31, a = in >> at & most, b = out >> at & most;
		inks[i] = (uint32_t)((b - a) * 16 / 3) << 16 | (uint16_t)((a - (bg >> at & most)) * 16);
	}
}

static void ray(float x0, float y0, float x1, float y1, int from, int to, uint32_t key)
{
	struct ray *r = &rays[all_rays];
	float dx = x1 - x0, dy = y1 - y0, l2 = dx * dx + dy * dy;
	if (l2 < .01f)
		return;
	float n = 1 / g_root(l2);
	*r = (struct ray){ x0, y0, dx * n, dy * n, l2 * n, 0, 0, (y0 < y1 ? y0 : y1) - REACH, (y0 < y1 ? y1 : y0) + REACH,
		from * 65536, (int)((float)(to - from) * 65536 * n), key };
	r->by_ux = r->ux > .01f || r->ux < -.01f ? 1 / r->ux : 0;
	r->by_uy = r->uy > .01f || r->uy < -.01f ? 1 / r->uy : 0;
	all_rays++;
}

void shapes_look(const struct view *v)
{
	uint32_t bar_ms = v->bar_ms;
	make_inks();
	all_rays = 0;
	for (int s = 0; s < SHAPES; s++) {
		struct look *l = &look[s];
		l->n = v->is->shape[s].corners;
		l->chosen = v->chosen == s;
		l->cx = CX + .5f + (float)(v->side * (s + 1)) * (1.0f / 256);
		l->cy = CY + .5f + (float)(v->up * (s + 1)) * (1.0f / 256);
		uint32_t since = 10000, each = l->n ? bar_ms / l->n : bar_ms, lasts = each < 460 ? each * 7 / 10 : 320; /* calm, also when they come fast */
		uint64_t corners = (uint64_t)v->turn * l->n;
		l->hit = (int)(corners >> 32);
		if (l->n && v->runs)
			since = (uint32_t)((uint64_t)(uint32_t)corners * bar_ms / l->n >> 32); /* since the last one */
		if (v->since[s] < since)
			since = v->since[s];
		l->flash = since < lasts ? (int)((lasts - since) * (lasts - since) * 256 / (lasts * lasts)) : 0;
		if (each < 260)
			l->flash = l->flash * (int)each / 260;
		l->bright = (l->chosen ? 256 : v->chosen != NONE ? 130 : 190) + l->flash / 8;
		float turn = (float)v->turn * (6.2831853f / 4294967296.0f);
		for (int k = 0; k < l->n; k++) {
			float a = turn - (float)k * (6.2831853f / (float)l->n), s1, c1;
			/* sine and cosine, good to 1/1000 */
			a -= 6.2831853f * (float)(int)(a * .15915494f + (a < 0 ? -.5f : .5f));
			float q = a * a;
			s1 = a * (1 - q * (1.0f / 6) * (1 - q * (1.0f / 20) * (1 - q * (1.0f / 42) * (1 - q * (1.0f / 72)))));
			c1 = 1 - q * .5f * (1 - q * (1.0f / 12) * (1 - q * (1.0f / 30) * (1 - q * (1.0f / 56) * (1 - q * (1.0f / 90)))));
			l->x[k] = l->cx + (float)radius[s] * s1;
			l->y[k] = l->cy - (float)radius[s] * c1;
		}
		for (int k = 0; k < (l->n > 2 ? l->n : l->n - 1); k++) { /* light runs out along the two edges of the corner that has just sounded */
			int j = k + 1 < l->n ? k + 1 : 0, more = l->flash * 5 / 4;
			ray(l->x[k], l->y[k], l->x[j], l->y[j], (l->bright + (k == l->hit) * more) * 3 / 4, (l->bright + (j == l->hit) * more) * 3 / 4, LIGHT(s));
		}
	}
}

static void ray_row(float fy, const struct ray *r)
{
	if (fy < r->top || fy > r->bottom)
		return;
	/* from the middle of the first pixel of this row: how far beside the line, and how far along it */
	float dy = fy - r->y, dx = .5f - r->x, beside = dy * r->ux - dx * r->uy, along = dy * r->uy + dx * r->ux, left = 0, right = LCD_W;
	if (r->by_uy != 0) { /* there it is REACH away */
		float a = (beside - REACH) * r->by_uy, b = (beside + REACH) * r->by_uy;
		left = a < b ? a : b;
		right = a < b ? b : a;
	}
	if (r->by_ux != 0) { /* and there are its ends */
		float a = (-.5f - along) * r->by_ux, b = (r->len + .5f - along) * r->by_ux, least = a < b ? a : b, most = a < b ? b : a;
		left = least > left ? least : left;
		right = most < right ? most : right;
	} else if (along < -.5f || along > r->len + .5f) {
		return;
	}
	int x = left > 0 ? (int)left + 1 : 0, end = right < LCD_W ? (int)(right + 1) : LCD_W;
	int d = (int)((beside - (float)x * r->uy) * 65536), dd = (int)(r->uy * 65536);
	int b = r->from + (int)((along + (float)x * r->ux) * (float)r->more), db = (int)(r->ux * (float)r->more);
	uint32_t *to = light + x, *all = light + end, key = r->key;
	const uint8_t *bright = shine; /* it is dark up to a pixel and a half beyond REACH, and further away nobody asks */
	for (; to < all; to++) {
		*to += (uint32_t)(bright[(d < 0 ? -d : d) >> 13] * (b >> 16) >> 8) * key;
		d -= dd;
		b += db;
	}
}

static void dot_row(float fy, float x, float y, float r, int bright, uint32_t key)
{
	float dy = fy - y, o = (r + REACH) * (r + REACH) - dy * dy;
	if (o <= 0)
		return;
	float w = g_root(o), dx;
	int i = (int)(x - w + .5f), end = (int)(x + w + .5f);
	i = i < 0 ? 0 : i;
	end = end > LCD_W ? LCD_W : end;
	for (dx = (float)i + .5f - x; i < end; i++, dx += 1) {
		float d = (g_root(dx * dx + dy * dy) - r) * 8;
		int k = d <= 0 ? 255 : d < REACH * 8 ? shine[(int)d] : 0;
		light[i] += (uint32_t)(k * bright >> 8) * key;
	}
}

/* A thin circle; bright: 0 to 256. tail: it is only there behind this place on it, for a sixth of the way round, and gets thinner and fainter */
static void ring_row(float fy, float cx, float cy, float r, int bright, const float *tail, uint32_t key)
{
	float dy = fy - cy, thick = tail ? 2.4f : 1, o = (r + thick) * (r + thick) - dy * dy;
	if (o <= 0 || bright <= 0)
		return;
	float in = (r - thick) * (r - thick) - dy * dy, w1 = g_root(o), w0 = in > 0 ? g_root(in) : 0;
	for (int side = 0; side < 2; side++) {
		int xa = (int)(side ? cx + w0 : cx - w1), xb = (int)(side ? cx + w1 : cx - w0) + 1;
		xa = xa < 0 ? 0 : xa;
		xb = xb > LCD_W ? LCD_W : xb;
		for (int x = xa; x < xb; x++) {
			float dx = (float)x + .5f - cx, d = g_root(dx * dx + dy * dy) - r;
			float is = 1;
			if (tail) { /* how far behind: the sine of the angle, which only counts on that half of the circle */
				float behind = (dx * tail[1] - dy * tail[0]) / r;
				if (behind < 0 || dx * tail[0] + dy * tail[1] < 0)
					continue;
				is = 1 - behind * 1.15f;
			}
			d = thick * is - (d < 0 ? -d : d);
			if (d > 0)
				light[x] += (uint32_t)((d < 1 ? d : 1) * is * (float)bright) * key;
		}
	}
}

static void shapes_row(int y)
{
	float fy = (float)y + .5f;
	memset(light, 0, sizeof(light));
	for (int i = 0; i < all_rays; i++)
		ray_row(fy, &rays[i]);
	for (int s = 0; s < SHAPES; s++) {
		const struct look *l = &look[s];
		float cx = l->cx, cy = l->cy;
		uint32_t key = LIGHT(s);
		if (l->n || l->chosen) /* the way of its corners */
			ring_row(fy, cx, cy, radius[s], l->chosen ? 70 : l->n == 1 ? 50 : 28, 0, key);
		if (l->n > 2 && l->chosen) { /* what is chosen is full of light */
			float left = 1000, right = -1000;
			for (int k = 0; k < l->n; k++) {
				int j = k + 1 < l->n ? k + 1 : 0;
				float y0 = l->y[k], y1 = l->y[j];
				if ((y0 <= fy) != (y1 <= fy)) {
					float x = l->x[k] + (fy - y0) * (l->x[j] - l->x[k]) / (y1 - y0);
					left = x < left ? x : left;
					right = x > right ? x : right;
				}
			}
			uint32_t much = (uint32_t)(26 + l->flash / 6) * key;
			for (int x = left > 0 ? (int)(left + .5f) : 0; x < (int)(right + .5f) && x < LCD_W; x++)
				light[x] += much;
		}
		if (l->n == 1) {
			float at[2] = { (l->x[0] - cx) / radius[s], (l->y[0] - cy) / radius[s] };
			ring_row(fy, cx, cy, radius[s], l->bright, at, key);
		}
		for (int k = 0; k < l->n; k++)
			if (fy - l->y[k] < REACH + 4 && l->y[k] - fy < REACH + 4)
				dot_row(fy, l->x[k], l->y[k], (l->n == 1 ? 2 : 1.4f) + (l->chosen ? .6f : 0) + (k == l->hit ? (float)l->flash * .005f : 0),
					l->bright + (k == l->hit) * l->flash / 2, key);
		if (l->flash) /* a ring opens around it, and goes along */
			ring_row(fy, l->x[l->hit], l->y[l->hit], 3 + (float)(256 - l->flash) * .035f, l->flash * 5 / 4, 0, key);
	}
}

/* a's lower half times b's lower half, and the same of the upper ones, added to sum */
static inline int both(uint32_t a, uint32_t b, int sum)
{
#ifndef SIM
	__asm__("smlad %0, %1, %2, %0" : "+r"(sum) : "r"(a), "r"(b));
	return sum;
#else
	return sum + (int16_t)a * (int16_t)b + (int)(a >> 16) * (int16_t)(b >> 16);
#endif
}

/* What is in light[] comes onto the row that is being drawn */
static void mix_row(uint16_t *to, int y, int x0, int x1)
{
	static const uint8_t bayer[4][4] = { { 0, 8, 2, 10 }, { 12, 4, 14, 6 }, { 3, 11, 1, 9 }, { 15, 7, 13, 5 } };
	const uint8_t *noise = bayer[y & 3];
	uint32_t red = inks[0], green = inks[1], blue = inks[2];
	for (int x = x0; x < x1; x++) {
		uint32_t much = light[x];
		if (much < 2) /* nobody would see it */
			continue;
		int n = noise[x & 3] << 8, c = to[x], r = (c >> 11) + (both(much, red, n) >> 12), g = (c >> 5 & 63) + (both(much, green, n) >> 12),
			b = (c & 31) + (both(much, blue, n) >> 12);
		r = r < 0 ? 0 : r > 31 ? 31 : r;
		g = g < 0 ? 0 : g > 63 ? 63 : g;
		b = b < 0 ? 0 : b > 31 ? 31 : b;
		to[x] = (uint16_t)(r << 11 | g << 5 | b);
	}
}

void shapes_part(void)
{
	for (int y = ui_told() ? HDR_H : TOP; y < TOP + SHAPES_H; y++) {
		uint16_t *to = g_line(y);
		if (!to)
			continue;
		shapes_row(y);
		mix_row(to, y, g_x0, g_x1);
	}
}

/* One of them alone, small, at the left of the title */
void shapes_small(int who)
{
	const struct look *l = &look[who];
	uint32_t key = LIGHT(who);
	float x[MOST_CORNERS], y[MOST_CORNERS], small = 7.0f / radius[who];
	int was = all_rays;
	for (int k = 0; k < l->n; k++) {
		x[k] = 13 + (l->x[k] - l->cx) * small;
		y[k] = 10 + (l->y[k] - l->cy) * small;
	}
	for (int k = 0; k < l->n; k++)
		ray(x[k], y[k], x[k + 1 < l->n ? k + 1 : 0], y[k + 1 < l->n ? k + 1 : 0], 170, 170, key);
	for (int row = 0; row < HDR_H; row++) {
		uint16_t *to = g_line(row);
		if (!to)
			continue;
		memset(light, 0, sizeof(light));
		for (int k = was; k < all_rays; k++)
			ray_row((float)row + .5f, &rays[k]);
		for (int k = 0; k < l->n; k++)
			dot_row((float)row + .5f, x[k], y[k], .4f, 230, key);
		mix_row(to, row, 0, 24);
	}
	all_rays = was;
}

/* The ground: four pixels of a row, over and over again */
void shapes_ground(void)
{
	int x0 = g_x0, x1 = g_x1;
	g_x0 = 0, g_x1 = 4;
	g_grad(T->bg, T->bg2);
	g_x0 = x0, g_x1 = x1;
	for (int y = g_y0; y < g_y1; y++) {
		uint32_t *to = (uint32_t *)(void *)g_line(y), a = to[0], b = to[1];
		for (int i = 2; i < LCD_W / 2; i += 2)
			to[i] = a, to[i + 1] = b;
	}
}
