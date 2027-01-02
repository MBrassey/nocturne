/* Something goes into a socket, or comes out: rings of light run from there over the page that is on show, or back into it, and the page under them is bent,
 * as by a wave in water. Whatever is drawn meanwhile, by whomever, gets them as well (g_over in gfx.h): so they lie over a program, too.
 *
 * All but two functions is read when it is needed (AT_RIPPLE in hw.h). On a page whose own picture needs the same memory the two take turns, strip by
 * strip. So nothing is kept there, only in `swell`; and as a storage that is read may bring something else to that place, none of these functions draws
 * the page itself: they say which rows of it, and plugs_tick() does it. */
#include "shell.h"
#include "audio.h"
#include "chime.h"
#include "tapes.h"
#include "tilt.h"
#include "trial.h"
#include "usbdev.h"

enum { USB = 1 };            /* what is plugged in, in bits. Above it is what route.h says of the jack: 0 as long as nobody knows */
enum { BELOW = 10 };         /* so far under the edge of the display is the middle of the rings */
_Static_assert(SOCKET_Y == LCD_H && JACK_Y == LCD_H, "the rings know only the lower edge");
enum { HALVES = 2, APART = 18 * HALVES, SEEN = 3, DEPTH = SEEN * APART }; /* how far one is behind the other. All that is counted in halves of a pixel */
enum { IN_MS = 630, OUT_MS = 480 }; /* so long it takes */
enum { NEAR_BY = 30, FAR = 200, BACK = 170 }; /* where they begin, as the first picture is to have one; how far they go from there; where they come back from */

static struct {
	uint8_t was, on, runs; /* what was plugged in, as far as that has been shown; there is something to show; that is on its way */
	uint8_t high, hole;    /* so many rows from the lower edge up have been touched by the last picture, but nothing that is nearer to the socket than that */
	uint8_t rows, low;     /* so many rows from the lower edge up are to be drawn now, the lowest ones only.. */
	uint8_t left, wide;    /* ..in these columns */
	uint8_t x, out, light; /* where the socket is; back into it; the light of the first ring, to 255 */
	int front;             /* so many pixels from the middle is its edge */
	uint32_t t;            /* until then nothing was new */
	uint32_t from, next;   /* it began then, and its next picture is due */
} swell EXTRA;

SHARED uint32_t lit_t EXTRA;

static void over(void);

/* ---------- Read when they are needed ---------- */

struct ring { uint16_t push; uint8_t light, core; };

/* A button ends it: what that draws is clean already */
AT_RIPPLE static int pressed(void) { return (int32_t)(pressed_t - swell.from) > 0; }

/* What there is at each distance from the edge of the outermost ring, which is so `far` from the socket: light in the color of the theme, in the first of
 * them a narrow line as bright as words, and how far the page is pushed away from the socket, 65536 = by all the way from there. That begins and ends
 * softly, or letters would split. They go out one after the other, the first one last */
AT_RIPPLE static void rings(struct ring *to, int far)
{
	enum { HALF = APART / 2 };
	int wide = 12 + (255 - swell.light) / 42;
	for (int i = 0; i < DEPTH; i++) {
		int nth = i / APART, off = i % APART - HALF, at = off * off, soft = HALF * HALF - at, place = swell.out ? DEPTH - 1 - i : i;
		int lit = at < wide * wide ? 256 - at * 256 / (wide * wide) : 0, shine = (swell.light - 32 * nth) * 5 / (5 + 4 * nth);
		if (shine < 0 || place >= far)
			shine = 0;
		to[place].light = (uint8_t)((lit * lit >> 8) * shine * 7 >> 11);
		to[place].core = (uint8_t)(!nth && at < 9 ? (9 - at) * shine / 10 : 0);
		to[place].push = (uint16_t)(shine ? soft * soft / 64 * shine / (far - place) : 0);
	}
}

/* One row, to the left of the socket (side -1) or to the right of it, from `reach` on. `up` is how far it lies above the middle of the rings, `room` how many
 * of the rows below it are there. What a pixel shows comes from nearer to the socket: so it goes from the outside in */
AT_RIPPLE static void bend_row(const struct ring *ring, int far, uint16_t *row, int side, int reach, int up, int room)
{
	int end = side < 0 ? swell.x - g_sx0 : g_sx1 - 1 - swell.x, least = side < 0 ? swell.x - g_sx1 + 1 : g_sx0 - swell.x;
	int aside = reach < end ? reach : end, away = (aside * aside + up * up) * HALVES * HALVES, i = far - (int)g_root((float)away) - 1;
	uint16_t accent = T->accent, white = T->text;
	least = least > (side > 0) ? least : side > 0;
	for (i = i < 0 ? 0 : i; aside >= least; aside--) { /* away: the square of how far it is from the middle */
		while (away <= (far - i - 1) * (far - i - 1))
			i++;
		if (i >= DEPTH)
			return;
		if (ring[i].push) {
			int x = swell.x + side * aside, y = LCD_H + BELOW - up;
			int from = aside - ((ring[i].push * aside + 0x8000) >> 16), down = (ring[i].push * up + 0x8000) >> 16;
			from = from < least ? least : from;
			down = down < room ? down : room;
			uint16_t c = g_fine(row[down * LCD_W + side * from], accent, ring[i].light, x, y);
			row[side * aside] = ring[i].core ? g_fine(c, white, ring[i].core, x, y) : c;
		}
		away -= (2 * aside - 1) * HALVES * HALVES;
	}
}

/* Over the piece of the page in `strip`: from above, as what is further down is still to be read as it was. A strip has nothing of what lies below it: there
 * the page is pushed only as far as it reaches, and as little at its upper edge */
AT_RIPPLE static void bend(void)
{
	struct ring ring[DEPTH];
	int far = swell.front * HALVES + (swell.out ? DEPTH : 0);
	if (pressed())
		return;
	rings(ring, far);
	for (int j = 0; j < g_sh; j++) {
		int y = g_sy + j, up = LCD_H + BELOW - y, reach = far * far / (HALVES * HALVES) - up * up, room = j < g_sh - 1 - j ? j : g_sh - 1 - j;
		if (reach <= 0)
			continue;
		reach = (int)g_root((float)reach);
		for (int side = -1; side < 2; side += 2)
			bend_row(ring, far, &strip[j * LCD_W + swell.x], side, reach, up, room);
	}
}

/* What has to be drawn: where the rings are in this picture or were in the last one. That is at most `high` rows from the edge of the display up, and on no side
 * nearer to the socket than `hole`. So the lowest rows are drawn only beyond that: as many as make the largest saving, if nothing is left on the short side */
AT_RIPPLE static void touch(int high, int hole)
{
	int was = swell.high, before = swell.hole, right = swell.x < LCD_W / 2, side = right ? LCD_W - swell.x : swell.x + 1, most = 0;
	swell.high = (uint8_t)(high < 0 ? 0 : high > LCD_H ? LCD_H : high);
	swell.hole = (uint8_t)(hole < 0 ? 0 : hole);
	swell.rows = swell.high > was ? swell.high : (uint8_t)was;
	hole = swell.hole < before ? swell.hole : before;
	swell.low = 0;
	for (int rows = 10; rows <= swell.rows; rows += 10) {
		int up = rows + BELOW, free = hole > up ? (int)g_root((float)(hole * hole - up * up)) : 0;
		if (free > LCD_W - side && (free < side ? free : side) * rows > most) {
			free = free < side ? free : side;
			most = free * rows;
			swell.low = (uint8_t)rows;
			swell.wide = (uint8_t)(side - free);
		}
	}
	swell.left = (uint8_t)(right ? LCD_W - swell.wide : 0);
}

/* Where the rings are after so many ms. It slows down on its way out, and hurries on its way back */
AT_RIPPLE static void move(uint32_t gone)
{
	int all = swell.out ? OUT_MS : IN_MS, p = (int)gone * 256 / all, q = 256 - p;
	swell.front = swell.out ? BACK * (65536 - p * p) >> 16 : NEAR_BY + (FAR * p * (768 - p) >> 17);
	swell.light = (uint8_t)(swell.out ? 60 + p * 3 / 4 : q > 255 ? 255 : q);
	int far = swell.front + (swell.out ? DEPTH / HALVES : 0);
	touch(far - BELOW, far - DEPTH / HALVES);
}

/* Not over what moves by itself on the whole display, or is not to be disturbed: a program that sends its picture itself, a recording, an alarm, a computer
 * that has the drives, files that are written */
AT_RIPPLE static int allowed(void)
{
	return !(app_shows() && app_full) && screen != S_REC && !ringing && !open_app && !tape_on && usb_wish < USB_SERVES && app_busy < 2 && !trial_on;
}

/* A soft drop, unless something else sounds or waits. As loud as a song would be, and no louder than the other sounds. Who has just pulled out headphones in
 * which he heard something does not want it out loud */
AT_RIPPLE static void drop(int jack)
{
	uint32_t as_set = 0x40u + set.vol * (0xffu - 0x40u) / VOLMAX, most = in_limit(0xa8);
	if (set.chime_off || !set.vol || playing || on_air || chime_n >= 0 || APP_ALONE || bt_state != BT_OFF || ticking.state & BEDSIDE)
		return;
	if (jack && swell.out && clock_ms() - used_t < 10000)
		return;
	audio_volume(as_set < most ? as_set : most);
	guard_free = 1; /* or the speaker stays off until somebody presses Play, once the headphones went */
	chime_start(swell.out ? SND_OUT : SND_IN);
	guard_free = 0;
}

/* In the dark the next turn of the loop lights the display first, as for a message. But a bad contact in a pocket does not do that again and again, and the
 * Clock beside a bed stays as dim as it is, or as dark */
AT_RIPPLE static void begin(int is, uint32_t now)
{
	int jack = (swell.was ^ is) > USB, loose = jack && now - swell.from < 10000;
	if ((dark || dim_to >= 0) && !loose && !(ticking.state & BEDSIDE)) {
		lamp = 1;
		lit_t = now;
		return;
	}
	swell.from = swell.next = now;
	swell.was = (uint8_t)(jack ? (swell.was & USB) | (is & ~USB) : is);
	if (dark)
		return;
	swell.x = jack ? JACK_X : SOCKET_X;
	swell.out = jack ? is >> 1 == JACK_EMPTY : !(is & USB);
	swell.runs = 1;
	swell.hole = 255;
	g_over = over;
	drop(jack);
}

/* One step, as long as something is new or on its way. USB is given 50 ms to be sure of it; the jack has had them (route.c). A contact that bounces has one
 * wave, as the next begins a second after that at the earliest. What was so before the player began to look, or while it was busy with something else for a
 * second, is no news */
AT_RIPPLE static void ripple(int is)
{
	uint32_t now = clock_ms();
	swell.rows = 0;
	swell.on = 1;
	if (!swell.runs) {
		if (swell.was <= USB || now - swell.t > 1000 || !allowed())
			swell.was = (uint8_t)is;
		else if (now - swell.from >= 1000 && swell.was != is && ((swell.was ^ is) > USB || now - swell.t >= 50))
			begin(is, now);
	}
	if (swell.runs && (!g_over || now - swell.from >= (swell.out ? OUT_MS : IN_MS) || dark || !allowed() || pressed())) {
		g_over = 0;
		swell.t = now;
		swell.runs = 0;
		touch(0, 255);
		if (app_shows() && app_full)
			swell.rows = 0;
	}
	if (swell.runs && (int32_t)(now - swell.next) >= 0) {
		swell.next = now + 16;
		move(now - swell.from);
	}
	if (!swell.runs && swell.was == is) {
		swell.on = 0;
		ripple_gone();
	}
}

/* ---------- Always there ---------- */

static void over(void)
{
	if (ripple_code())
		bend();
	else
		g_over = 0;
}

int plugs_new(void) { return swell.on || (swell.was & USB) != usb_powered(); }

void plugs_tick(void)
{
	int is = usb_powered() | guard_jack() << 1;
	if (is == swell.was && !swell.on) {
		swell.t = clock_ms();
		return;
	}
	if (ripple_code()) {
		ripple(is);
	} else { /* it cannot be read: there is none, or no more, and what it has touched is drawn anew */
		swell.was = (uint8_t)is;
		swell.rows = swell.high;
		swell.low = swell.on = swell.runs = swell.high = 0;
	}
	if (!swell.rows)
		return;
	bt_list();
	if (swell.rows > swell.low)
		draw_box(0, LCD_H - swell.rows, LCD_W, swell.rows - swell.low);
	if (swell.low && swell.wide)
		draw_box(swell.left, LCD_H - swell.low, swell.wide, swell.low);
}
