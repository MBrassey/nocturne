/* The highlight slides to the entry that was chosen last from wherever it is, also from one screen to the next. A scene draws its entries twice: as if
 * there was none, and then as they look when highlighted, but only where it is. */
#include "shell.h"

#define SLIDE_MS 80 /* a quarter of it is over with the first picture */
static struct box from, shown; /* where it set off, and where it was drawn last */
static uint32_t slide_t;
SHARED int left;

/* Before another entry or screen is drawn. in: so much smaller at first, as if it gave way */
MORE void slide(int in)
{
	for (int i = 0; i < 4; i++)
		(&from.x)[i] = (uint8_t)((&shown.x)[i] + (i < 2 ? in : -2 * in));
	slide_t = clock_ms() - SLIDE_MS / 4;
	ui_runs = 0;
}

MORE void under_way(void)
{
	uint32_t t = clock_ms() - slide_t;
	int rest = t < SLIDE_MS && !moving() && screen != S_APP ? (int)(SLIDE_MS - t) : 0; /* there it is left behind */
	left = rest * rest * 64 / (SLIDE_MS * SLIDE_MS);
}

static struct box mark(void) /* where it is now */
{
	struct box b = entry(sel);
	for (int i = 0; i < 4; i++) {
		uint8_t *v = &b.x + i;
		*v = (uint8_t)(*v + ((&from.x)[i] - *v) * left / 64);
	}
	return b;
}

/* The light in which the chosen entry lies: on Home a ring, in lists a bar with round ends */
static void lit(struct box b, uint16_t c) { ui_lit(b.x, b.y, b.w, b.h, b.h > 26 && screen != S_HOME && !disc() ? 12 : LCD_H, c); }

void entries(void (*draw)(int i, struct box b, int s), uint16_t c)
{
	int n = list_count(), end = top + in_sight();
	int under = screen == S_HOME ? 16 : alone() ? LCD_H : 0; /* names are not in the light there, but under it */
	struct box m = shown = mark();
	if (!left)
		lit(m, c);
	for (int s = 0; s < 2; s++) {
		int beside = under && !s ? LCD_W : GLOW; /* so far something of it may lie beside it: a name may be much wider */
		if (s && left) { /* while it moves it lies over them, and glass is all there is to see */
			lit(m, c);
			if (GLASS < 100 && m.h > 26)
				break;
		}
		for (int i = top; i < n && i < end; i++) {
			struct box b = entry(i);
			int in = i == sel && !left; /* it is in the light, but for its name */
			if (s)
				g_only(m.x, m.y, m.w, m.h); /* and only what the light touches is drawn as chosen */
			else if (in)
				g_only(0, m.y + m.h, LCD_W, LCD_H);
			if (!gap(i) && g_hit(b.y, b.h + under) && b.x - beside < g_x1 && b.x + b.w + beside > g_x0 && (s || !in || under))
				draw(i, b, s);
			g_only(0, 0, LCD_W, LCD_H);
		}
	}
}

/* a large sign: in the accent, or in the light, where its own glow would look like dirt */
void sign_at(const struct icon *i, int x, int y, int s)
{
	if (!s) {
		g_sign(i, x, y, T->accent);
		return;
	}
	g_floor = 5;
	g_icon(i, x, y, ui_ink);
	g_floor = 0;
}

void draw_lit(struct box b) { draw_box(b.x - GLOW, b.y - GLOW, b.w + 2 * GLOW, b.h + 2 * GLOW); }

/* The highlight moves on. Where its old place and the new one are close to each other, both are drawn in one piece, or there would be
 * two halves of it for a moment. Otherwise the new one comes first, so that it is in sight at any moment. */
MORE void slide_step(void)
{
	struct box was = shown, is;
#ifdef SIM
	sim_must(!moving() && screen != S_APP, "a highlight moves where there is none");
#endif
	under_way();
	is = mark();
	int x = is.x < was.x ? is.x : was.x, w = (is.x + is.w > was.x + was.w ? is.x + is.w : was.x + was.w) - x;
	int y = is.y < was.y ? is.y : was.y, h = (is.y + is.h > was.y + was.h ? is.y + is.h : was.y + was.h) - y;
	if (w * h < is.w * is.h + was.w * was.h + 2000) {
		draw_lit((struct box){ (uint8_t)x, (uint8_t)y, (uint8_t)w, (uint8_t)h });
	} else {
		draw_lit(is);
		draw_lit(was);
	}
}
