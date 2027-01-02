/* The startup picture comes alive with its sound (chime.c). While the tone slides up, a ring of light runs outward from the heart of its wave and
 * leaves the picture calm behind it, and there the line of the wave ignites, from the middle to both edges. With every fourth note after that another ring
 * follows, and behind the last one Home is there. Its own pixels get brighter, bright ones more than dark ones: so it works with any picture and in all
 * colours. What the first ring has not reached stays as the maker's program has left it, which may be in the colours of another theme.
 *
 * One thing is drawn over it, if it is ours: its two triangles turn in from the depth as lines of light, each its own way and with a trail, and lock into
 * their places with the third ring.
 *
 * The sound is made where the picture lies (style.c), so that is moved first (hold_picture()): nothing plays yet. */
#include "shell.h"
#include "audio.h"
#include "chime.h"
#include "codec.h"
#include "lcd.h"

#define FAR      108 /* pixels from the heart to a corner, and one more */
#define TAIL     28  /* so many has the light of a ring behind it */
#define HALF     (LCD_W / 2 + 1)
#define A_PIECE  48u /* ms */
#define A_RING   27  /* pixels in 64 ms.. */
#define THE_LAST 46  /* ..and the last one, which brings Home */
#define TRAIL    3   /* so often a triangle is drawn: where it is, and fainter where it was.. */
#define APART    32  /* ..so many ms before */
#define EYE      170 /* pixels from whoever looks to the picture */
#define DEEP_IN  425 /* and from there to where the triangles come from */
#define TURNS    330 /* by so much of a turn they are not in their places then: 65536 = 256 of these are one */
/* in pieces: when the line is lit, and when the rings begin; the second one for the sound after an installation */
static const struct { uint8_t line, ring[4]; } score[] LIGHT_TABLE = { { 8, { 8, 12, 16, 20 } }, { 5, { 5, 8, 11, 14 } } };

struct light {
	uint32_t at[FAR];   /* so far from the heart.. */
	uint8_t line[HALF]; /* ..and what the line has more, so far from the middle: 0 to 64 */
	int16_t to;         /* no farther is anything to be drawn */
	int16_t trail;      /* so many pairs of triangles are to be seen.. */
	int corner[6 * TRAIL][3]; /* ..and where, as solid_line() wants it */
	uint32_t ramp[33];  /* the colours of their light: solid.h */
};
/* What there is at a place: the light that falls on it, 0 to 64; how much of its own the picture has, 0 to 32; and how much there is of the picture, 0 to 16,
 * the rest is Home. All in one number, as this is done for 20,000 pixels, 60 times a second. */
#define AT(s, calm, left) ((uint32_t)(s) | (uint32_t)(calm) << 8 | (uint32_t)(left) << 16)
#define UNTOUCHED AT(0, 32, 16)
#define THE_LIGHT ((struct light *)(void *)((uint8_t *)codec_more + HELD_MORE)) /* behind the picture */
_Static_assert(HELD_MORE + sizeof(struct light) <= CODEC_MORE, "there is room for the picture and its light");

/* What a line of the triangles adds to a pixel: nothing behind the name, and nothing where Home is already */
static inline void light_dot(uint16_t *p, int x, int y, int k);
#define SOLID_AT AT_LIGHT
#define SOLID_DOT(x, y, k) light_dot(p, x, y, k)
#define solid_ramp (THE_LIGHT->ramp)
#include "solid.h"
static inline void light_dot(uint16_t *p, int x, int y, int k)
{
	int off = __builtin_abs(y - 72) - 8, dx = x - HEART_X, dy = y - HEART_Y, left = 16;
	if (k <= 0 || off <= 0)
		return;
	if (THE_LIGHT->at[0] >> 16 < 16)
		left = (int)(THE_LIGHT->at[(int)g_root((float)(dx * dx + dy * dy))] >> 16);
	solid_add(p, k * left * (off < 8 ? off : 8) >> 7);
}

/* s more light falls on what has `calm` already */
AT_LIGHT static uint32_t more_light(uint32_t was, uint32_t s)
{
	uint32_t calm = was >> 8 & 255, all = (was & 255) + s;
	return AT(all > 64 ? 64 : all, calm + ((32 - calm) * s >> 6), was >> 16);
}

/* so far from the heart, up or down */
AT_LIGHT static int rows_off(int y, int h) { return y > HEART_Y ? y - HEART_Y : y + h <= HEART_Y ? HEART_Y + 1 - y - h : 0; }

AT_LIGHT static void scene_light(void)
{
	const struct light *light = THE_LIGHT;
	int x0 = g_x0, x1 = g_x1, y0 = g_y0, y1 = g_y1, d = rows_off(y0, y1 - y0), end = d;
	while (end < FAR && light->at[end] >> 16 < 16)
		end++;
	if (end > d) { /* Home, as far as the last ring is */
		int half = (int)g_root((float)(end * end - d * d));
		g_strip(HEART_X - half > x0 ? HEART_X - half : x0, HEART_X + half < x1 ? HEART_X + half : x1, y0, y1 - y0);
		scene();
		g_strip(x0, x1, y0, y1 - y0);
	}
	for (int y = y0; y < y1; y++) {
		uint16_t *to = g_line(y);
		const uint16_t *from = held_row(y);
		uint32_t row[HALF], something = 0; /* else the row is Home's already */
		int off = 3 * (y > HEART_Y ? y - HEART_Y : HEART_Y - y);
		d = rows_off(y, 1);
		for (int dx = 0, sum = d * d, next = sum + 2 * d + 1; dx < HALF; sum += 2 * dx++ + 1) {
			if (sum >= next)
				next += 2 * ++d + 1;
			row[dx] = light->at[d];
			if (light->line[dx] > off) /* the brighter it is, the wider: so it has no corners */
				row[dx] = more_light(row[dx], (uint32_t)(light->line[dx] - off));
			something |= row[dx] & AT(255, 0, 31);
		}
		const uint32_t *here = &row[x0 < HEART_X ? HEART_X - x0 : x0 - HEART_X];
		for (int x = x0; something && x < x1; here += x++ < HEART_X ? -1 : 1) {
			uint32_t c = from[x], w = *here;
			if (w != UNTOUCHED) {
				uint32_t s = w & 255, calm = w >> 8 & 255, left = w >> 16;
				c = (((c | c << 16) & 0x07e0f81f) * calm >> 5) & 0x07e0f81f;
				c = (c | c >> 16) & 0xffff;
				if (left < 16)
					c = g_mix(to[x], (uint16_t)c, (int)left);
				if (s)
					c = brighter(c, s);
			}
			to[x] = (uint16_t)c;
		}
	}
	for (int i = 0; i < 6 * light->trail; i++)
		solid_line(light->corner[i], light->corner[i % 3 == 2 ? i - 2 : i + 1]);
}

/* The triangles, t ms after the first note. They come in as the tone slides up, turn ever slower, and are as bright as they get when they are there */
AT_LIGHT static void light_turn(struct light *light, int t, int installed)
{
	/* the corners in the picture, from the heart */
	static const int8_t at[6][2] LIGHT_TABLE = { { 0, -64 }, { 45, 23 }, { -45, 23 }, { 0, 50 }, { -15, 23 }, { 15, 23 } };
	int from = (score[installed].ring[0] - 5) * (int)A_PIECE, all = score[installed].ring[2] * (int)A_PIECE - from;
	light->trail = 0;
	for (int n = 0; n < TRAIL; n++) {
		int p = (t - from - n * APART) * 256 / all, after = p - 256, to_go = after > 0 ? 0 : after * after >> 8;
		if (p <= 0 || (n && after > 0))
			break;
		int glow = (after < 0 ? 40 + p * p / 410 : after < 60 ? 380 - after * 3 : 200) >> n;
		for (int i = 0; i < 6; i++) {
			int turn = to_go * (i < 3 ? TURNS : -TURNS), z = at[i][0] * sine(turn) >> 14, far = EYE - z + to_go * DEEP_IN / 256, *c = light->corner[6 * n + i];
			c[0] = HEART_X * 16 + 8 + (at[i][0] * sine(turn + 16384) >> 10) * EYE / far;
			c[1] = HEART_Y * 16 + 8 + at[i][1] * 16 * EYE / far;
			c[2] = glow * (EYE + 2 * z) / EYE;
		}
		light->trail++;
	}
}

/* t ms after its first note */
AT_LIGHT static void light_at(uint32_t t, int installed)
{
	struct light *light = THE_LIGHT;
	uint32_t slide = score[installed].line * A_PIECE;
	int first = (int)((FAR + 36) * t / slide), head = (int)((LCD_W / 2 + 10) * t / slide), last = (int)(t - score[installed].ring[3] * A_PIECE) * THE_LAST / 64;
	light->to = (int16_t)(first + 4);
	for (int d = 0; d < FAR; d++) {
		int in = first - d, left = last - d; /* so far behind it */
		light->at[d] = AT(0, in < 0 ? 32 : in < 40 ? 32 - in / 4 : 22, left < 0 ? 16 : left < 16 ? 16 - left : 0);
		uint32_t most = 0;
		for (int i = -1; i < 4; i++) {
			int r = i < 0 ? first : i == 3 ? last : (int)(t - score[installed].ring[i] * A_PIECE) * A_RING / 64;
			in = r - d;
			if (r < 0 || in < -3 || in >= TAIL)
				continue;
			uint32_t s = (uint32_t)(in < 1 ? (in + 4) * 16 : 64 - in * 64 / TAIL) * (uint32_t)(i == 3 ? 16 : i < 0 ? 9 : 16 - r / 12) / 16;
			most = s > most ? s : most;
		}
		light->at[d] = more_light(light->at[d], most);
	}
	for (int dx = 0; dx < HALF; dx++) {
		int in = head - dx;
		light->line[dx] = (uint8_t)((uint32_t)(in < 0 ? 0 : in < 4 ? 16 + in * 12 : in < 44 ? 68 - in : 24) * (light->at[dx] >> 16) / 16);
	}
}

/* Round, as long as the first ring is on its way */
AT_LIGHT static void light_draw(void)
{
	int to = THE_LIGHT->to, rows = to < FAR ? 4 : LCD_H;
	for (int y = 0; y < LCD_H; y += rows) {
		int off = rows_off(y, rows), in = to * to - off * off, half = rows > 4 ? LCD_W / 2 : in < 0 ? 0 : (int)g_root((float)in);
		gfx_box(scene_light, HEART_X - half, y, 2 * half, rows);
	}
}

/* From the picture to Home, 1.1 s: it is there when `until` comes at the latest, as the light goes faster then, or not at all. A button ends it, and
 * does at Home what it does. */
AT_LIGHT void light_score(int installed, uint32_t until, int level, int ours)
{
	speed_hurry();
	for (int i = 0; i <= 32; i++) {
		uint32_t c = i < 16 ? g_mix(0, T->accent, i) : g_mix(T->accent, 0xffff, i - 16);
		solid_ramp[i] = (c | c << 16) & 0x07e0f81f;
	}
	THE_LIGHT->trail = 0;
	uint32_t all = score[installed].ring[3] * A_PIECE + (FAR + TAIL) * 64 / THE_LAST, t = 0, last = clock_ms(), over = last + all + 100;
	int room = (int)(until - last), k = KEY_NONE;
	uint32_t fast = room < (int)all ? all * 256 / (uint32_t)(room < 300 ? 300 : room) : 256;
	if (room < (int)all)
		over = until;
	if (room >= 300) do {
		uint32_t now = clock_ms();
		t += (now - last < 40 ? now - last : 40) * fast / 256; /* a picture that takes long makes the light rest: it never jumps */
		last = now;
		light_at(t, installed);
		if (ours)
			light_turn(THE_LIGHT, (int)t, installed);
		if (level != set.backlight)
			backlight_level((uint8_t)(level + (set.backlight - level) * (int)(t < all ? t : all) / (int)all));
		light_draw();
		chime_tick();
		delay(1);
		k = keys_poll();
	} while (t < all && k == KEY_NONE && (int32_t)(clock_ms() - over) < 0);
	if (k != KEY_NONE)
		key_inject = (uint32_t)k;
}
