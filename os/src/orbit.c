/* What turns in short lists, made of lines of light: a star that runs round the sign of the headphones as long as the player looks for them, or waits, as in
 * the Clock; and bodies instead of the signs of System. And the point of light where a new version waits (NEW_WAITS in app.h). A part of the pictures in short
 * lists (AT_FIGURE in hw.h): the Makefile puts all of this file there */
#include <string.h>
#include "orbit.h"
#include "app.h"
#include "hw.h"
#include "library.h"
#include "nand.h"
#define SOLID_AT AT_FIGURE
#define solid_ramp orbit_ramp
static FIGURE_VAR uint32_t orbit_ramp[33];
#include "solid.h"

#ifdef SIM
void sim_star(void); /* sim.c: it is drawn now. What a full redraw gives is compared with it, and a moment later it is elsewhere */
#endif

AT_FIGURE void orbit_draw(int y)
{
	struct view view = { LCD_W * 8, y * 16, 46 * 16, 2700, -1500, 16 };
	int star[3];
	if (!g_hit(y - 21, 42))
		return;
	solid_ramps();
#ifdef SIM
	sim_star();
#endif
	solid_orbit(&view, (int)(clock_ms() * 24 & 65535), star);
	star[2] = 400;
	solid_point(star, 24);
}

AT_FIGURE int new_there(int x, int y)
{
	int waits = NEW_WAITS;
	if (waits && y)
		ui_point(x, y);
	return waits;
}

/* The globe: circles through its poles, and three round its axis */
static void globe(const struct view *view, int spin)
{
	enum { ROUND = 16, THROUGH = 4 };
	for (int i = 0; i < THROUGH + 3; i++) {
		int last[3], at[3];
		for (int j = 0; j <= ROUND; j++) {
			int t = j * (65536 / ROUND), s = sine(t) >> 1, c = sine(t + 16384) >> 1, turn = i * (32768 / THROUGH) + spin, high = (i - THROUGH - 1) * 4000, u[3];
			if (i < THROUGH) {
				u[0] = c * sine(turn) >> 14;
				u[1] = s;
				u[2] = c * sine(turn + 16384) >> 14;
			} else {
				u[0] = high ? s * 7 >> 3 : s;
				u[1] = high;
				u[2] = high ? c * 7 >> 3 : c;
			}
			solid_seen(u, view, at);
			if (j)
				solid_line(last, at);
			for (int k = 0; k < 3; k++)
				last[k] = at[k];
		}
	}
}

void row_art(int which, int y, int size, int spin)
{
	struct view view = { LCD_W / 2 * 16, y * 16, size * 8, 2600, 0, 16 };
	if (which == ART_GLOBE) {
		solid_ramps();
		globe(&view, spin);
	} else if (which == ART_PLAYER) {
		solid_in(TESSERACT, spin, &view);
	} else {
		int star[3];
		view.r = size * 6;
		view.y -= size;
		solid_in(CUBE, -spin, &view);
		view.r = size * 13;
		view.y += size * 3;
		solid_orbit(&view, spin * 2, star);
	}
}
