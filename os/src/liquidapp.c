/* Liquid: a program in More. A luminous liquid that lies as the player is held, splashes when that is shaken, and comes to rest with a few last waves. A
 * beat of the music lifts it a little, and a ring of light runs through it from there. M and VOL: more of it, or less. All other buttons are for the
 * music, as on Now playing. Without an answer from the motion sensor an unseen hand moves it. See app.h; how it works, and what it costs:
 * docs/dev/liquid.md.
 *
 * It is the liquid of the page that comes while the player charges (chargeapp.c): every 32 ms two steps, and then a picture. The sound has its time first, and
 * says how much is left for this (spare): if that is little, there are fewer pictures; below 16 in a second the liquid gets slower, too, but never leaps. */
#include <string.h>
#include "app.h"
#include "hw.h"
#include "keys.h"
#include "lcd.h"
#include "player.h"
#include "settings.h"
#include "ui.h"
#define NX 20 /* cells of 6.4 pixels */
#define NY 25
#define MOST 1200
#include "liquid_light.h"
#define abs __builtin_abs
#define sine wave
static __attribute__((noinline)) int root(int x) { return (int)g_root((float)x); }
static void unseen(uint32_t now, int *x, int *y);
#define HELD_BY unseen
#include "held.h"

#define PIECE_MS 16 /* a step; two of them, and there is a picture */
#define G 148       /* as in chargeapp.c */

static const uint16_t amounts[] = { 180, 420, 680, 940, MOST - 1 };
static uint8_t amount = 2, hints, jobs; /* jobs: before the next picture is there, and that is one of them */
static uint32_t due, then, begun, beat, any;
/* So long this may work now, as cycles(); less than 0: the last job took more than was left. And so long it did beside the last piece */
static int spare, used;
static int average, loud;   /* the bass: how loud it has been lately; and with the last beat */

#ifdef SIM /* as counted while it is shaken and the music beats, at most: docs/dev/liquid.md */
void sim_work(unsigned us);
#define SPENT(cycles) sim_work((unsigned)(cycles) / 96)
#else
#define SPENT(cycles)
#endif

/* in the shell, but here in memory: link.ld */
void liquid_music(int k), liquid_message(void);
int liquid_sound(int *left), liquid_tells(int bit);

/* ---- more, or less ---- */
/* A stream comes from above, and leaves below: a few drops with each step. The first one is a broad one */
static void pour(int first)
{
	int there = amounts[amount], x = NX * ONE / 2 - (low.x * (NX * ONE / 2 - ONE) >> 8), y = NY * ONE / 2 - (low.y * (NY * ONE / 2 - ONE) >> 8);
	for (int i = first ? 9 : 5; i-- && drops < there;) {
		any = any * 1664525u + 1013904223u;
		int a = ((int)(any >> 21) - 1024) * (first ? 3 : 1) / 2, b = (int)(any >> 9 & 2047);
		drop[drops++] = (struct drop){ (uint16_t)least(NX * ONE - EDGE, most(EDGE, x + ((low.y * a + low.x * b) >> 8))),
			(uint16_t)least(NY * ONE - EDGE, most(EDGE, y + ((low.y * b - low.x * a) >> 8))), (int16_t)(low.x * 5), (int16_t)(low.y * 5) };
	}
	x = NX * ONE - x;
	y = NY * ONE - y;
	int n = least(6, drops - there);
	for (int i = 0; i < drops && n > 0; i++)
		if (abs(drop[i].x - x) < 2 * ONE && abs(drop[i].y - y) < 2 * ONE) {
			drop[i--] = drop[--drops];
			n--;
		}
	drops -= most(0, n); /* hardly anything is there while the player is shaken: then some of those that fly about */
}

/* ---- without a sensor ---- */
/* from 0 to 4096 in so many ms, with a soft beginning and a soft end */
static int gently(int t, int ms)
{
	t = most(0, least(4096, t * 4096 / ms));
	return (t * t >> 12) * (3 * 4096 - 2 * t) >> 12;
}

/* Then an unseen hand holds the player, so that there is something to see all the same. In turn it leans it to the right for a while, shakes it, leans it
 * to the left, and turns it right round; after each of these it holds it still */
static uint32_t act_t; /* since then it does this: */
static uint8_t act;
static void unseen(uint32_t now, int *x, int *y)
{
	int t = (int)(now - act_t), angle = 0;
	if (t > 7500) {
		act_t = now;
		act++;
		t = 0;
	}
	if (act & 1)
		angle = (gently(t, 900) - gently(t - 2600, 900)) * (act & 2 ? -5 : 5) / 2;
	else if (act && !(act & 2))
		angle = gently(t, 5500) * (act & 4 ? 16 : -16);
	*x = sine(angle) / 4;
	*y = sine(angle + 16384) / 4;
	if ((act & 3) == 2 && t < 800) {
		*x += sine(t * 330) * 5 / 8;
		*y += sine(t * 410 + 9000) * 5 / 8;
	}
}

/* ---- the music ---- */
/* A beat comes from below, in the middle, as the visualizer finds it (viz.c) */
static void listen(int bass, uint32_t now)
{
	if (bass > average + 100 && bass > 350 && now - beat > 250) {
		int x = NX * ONE / 2 + low.x * (NX * ONE / 512), y = NY * ONE / 2 + low.y * (NY * ONE / 512);
		beat = now;
		loud = least(bass, 900);
		for (struct drop *d = drop, *end = d + drops; d < end; d++) {
			int near = 5 * ONE - abs(d->x - x) - abs(d->y - y) / 2;
			if (near > 0) {
				near = near * loud >> 13;
				d->u = (int16_t)fast(d->u - (low.x * near >> 8));
				d->v = (int16_t)fast(d->v - (low.y * near >> 8));
			}
		}
	}
	average += (bass - average) / 5;
}

/* ---- the picture ---- */
static void picture(uint32_t now)
{
	struct look look;
	struct light l;
	struct body b;
	struct sun sun = { low.x, low.y };
	int ring = (int)(now - beat);
	struct glow glow = { (NX + (low.x * NX >> 8)) / 2, (NY + (low.y * NY >> 8)) / 2, ring / 5, most(0, loud / 16 - ring / 16) };
	colors(&look);
	measure(&l, sun, glow, now);
	wdt_feed();
	melt(&b, &l);
	for (int y = 0; y < LCD_H; y += STRIP_H) {
		wdt_feed();
		g_strip(0, LCD_W, y, STRIP_H);
		paint(&look, &l, &b, y, sun);
		sparks(&l, &b, y, now / 4);
		SPENT(214000);
		if (!y)
			liquid_message();
		lcd_blit(0, y, LCD_W, STRIP_H, strip);
	}
}

/* Two steps. The grid needs the room on the stack that the picture has, too: hence a function of its own */
static __attribute__((noinline)) void steps_(uint32_t now)
{
	struct grid g;
	for (int i = 2; i--;) {
		pour(now - begun < 2000);
		step(&g, pull.x * G >> 12, pull.y * G >> 12);
		sim_drops(amounts[amount]);
		SPENT(150000 + 420 * drops);
		wdt_feed();
	}
}

/* What is next: two steps, or the picture. 0 = nothing yet */
static int job(uint32_t now, int bass)
{
	int late = (int)(now - due);
	if (!jobs) {
		if (late < 0)
			return 0;
		jobs = late < 2 * PIECE_MS ? 2 : 3; /* there was no time for a picture: four steps before the next one */
		due = (jobs < 3 ? due : now) + 2 * PIECE_MS;
		held(now, now - begun > 1000);
		/* The light stays on while the player is moved; but not on a walk, in the pocket, nor for ever */
		if (moved == now && !WALKING && now - hand_t < 600000)
			app_awake();
		listen(most(0, bass), now);
		if (!hints && by_itself)
			hints = 1; /* it cannot be tilted */
		int tells = hints < 2 && now - begun > 1200 ? liquid_tells(8 << hints) : 0;
		if (tells > 0)
			app_say(hints ? "\ue004\u25b4  \ue005\u25be" : "Tilt or shake it");
		hints = (uint8_t)(hints + abs(tells));
	}
	if (--jobs)
		steps_(now);
	else
		picture(now);
	return 1;
}

/* While a song plays this comes once with each piece of the sound, else every millisecond. What it did beside the last piece and what was left then
 * is what it may do beside this one, but for two milliseconds; and one in any case */
static void tick(void)
{
	uint32_t now = clock_ms();
	int left, bass = liquid_sound(&left), there = 1, gone = least((int)(now - then), 60) * (int)CYCLES_PER_MS;
	spare = least((int)(20 * CYCLES_PER_MS), spare + (left < 0 ? gone : most(gone / 26, used + left - (int)(2 * CYCLES_PER_MS))));
	then = now;
	used = 0;
	while (there && spare > 0) {
		uint32_t from = cycles();
		there = job(clock_ms(), bass) && left >= 0;
		int took = (int)(cycles() - from);
		spare -= took;
		used += took;
	}
}

static void scene(void) { }

static int key(int k)
{
	if (k == KEY_BACK)
		return 0;
	if (k > KEY_LOCKED) /* Now playing has been here meanwhile: it goes on where it was */
		return app_full = 1;
	if (k != KEY_MENU && k != KEY_DOWN)
		liquid_music(k);
	else if (!have_vol() && sounding()) /* as on Now playing */
		key_inject = k == KEY_MENU ? KEY_VOLUP : KEY_VOLDN;
	else
		amount = (uint8_t)least(4, most(0, amount + (k == KEY_MENU ? 1 : -1)));
	return 1;
}

static int open(void)
{
	app_full = 1;
	begun = due = then = clock_ms();
	act_t = begun - 4000; /* the first of these when it has come to rest */
	any = begun;
	beat = begun - 1000;
	held_begin(begun);
	return 1;
}

static void close(void) { held_end(); }

APP_HEAD app_liquid = { APP_MAGIC, open, scene, key, tick, close, 0, 1, 1 };
