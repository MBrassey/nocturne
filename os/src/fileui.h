/* What the programs of Files draw with. Each is linked with its own copy of the functions it uses. */
#ifndef A02_FILEUI_H
#define A02_FILEUI_H
#include <string.h>
#include "app.h"
#include "keys.h"
#include "ui.h"
#include "hw.h"
#include "library.h"

static inline char *append(char *s, const char *more)
{
	strcpy(s + strlen(s), more);
	return s;
}

static inline void count_text(char *s, uint32_t n)
{
	num_str(s, n);
	append(s, n == 1 ? " file" : " files");
}

/* 1.4 GB, 59 GB, 820 MB */
static inline void amount(char *s, uint64_t n)
{
	static const char unit[][4] = { " B", " KB", " MB", " GB", " TB" };
	uint32_t u = 0, rest = 0;
	for (; n >= 1000; u++) {
		rest = (uint32_t)(n % 1000);
		n /= 1000;
	}
	int fine = n < 10 && rest >= 50 && rest < 950; /* one figure behind the point says enough */
	num_str(s, (uint32_t)n + (!fine && rest >= 500));
	s += strlen(s);
	if (fine) {
		*s++ = '.';
		*s++ = (char)('0' + (rest + 50) / 100);
	}
	strcpy(s, unit[u]);
}

/* sine and cosine of a part of a full turn, 0 to 1 */
static inline float swing(float t)
{
	t -= t < .5f ? 0 : 1;
	float y = 8 * t - 16 * t * (t < 0 ? -t : t);
	return y + .225f * (y * (y < 0 ? -y : y) - y);
}

/* A ring around the middle of pixel (cx, cy), from its outer radius r inwards w thick. `part` of 4096 of it, clockwise from the
 * top, is drawn in a, which turns into b towards the bottom, with round ends; the rest in `none`. */
static inline void ring(int cx, int cy, int r, int w, int part, uint16_t none, uint16_t a, uint16_t b)
{
	float thick = (float)w / 2, mid = (float)r - thick, t = (float)part / 4096;
	float ex = swing(t), ey = -swing(t + (t < .75f ? .25f : -.75f)); /* where it ends */
	if (!g_hit(cy - r, 2 * r + 1))
		return;
	for (int y = cy - r; y <= cy + r; y++) {
		uint16_t *p = g_line(y);
		if (!p)
			continue;
		for (int x = cx - r; x <= cx + r; x++) {
			float dx = (float)(x - cx), dy = (float)(y - cy), off = g_root(dx * dx + dy * dy) - mid;
			int k = (int)((thick + .5f - (off < 0 ? -off : off)) * 16), on;
			if (k <= 0 || x < g_x0 || x >= g_x1)
				continue;
			k = k > 16 ? 16 : k;
			if (part >= 4096) {
				on = 16;
			} else if (part <= 0) {
				on = 0;
			} else {
				float past = dx * ey - dy * ex; /* above 0: before the end, less than half a turn */
				on = t <= .5f ? dx >= 0 && past >= 0 : dx >= 0 || past >= 0;
				if (!on) { /* the round ends */
					float d1 = dx * dx + (dy + mid) * (dy + mid), d2 = (dx - ex * mid) * (dx - ex * mid) + (dy - ey * mid) * (dy - ey * mid);
					on = (int)((thick + .5f - g_root(d1 < d2 ? d1 : d2)) * 16);
					on = on < 0 ? 0 : on > 16 ? 16 : on;
				} else {
					on = 16;
				}
			}
			uint16_t c = g_mix(none, g_mix(a, b, (y - cy + r) * 16 / (2 * r)), on);
			p[x] = g_mix(p[x], c, k);
		}
	}
}

/* 37 */
static inline void percent(char *s, int part)
{
	num_str(s, (uint32_t)(part * 100 + (part < 2048 ? 4095 : 0)) >> 12); /* never 0 with something in it, nor 100 with room */
	append(s, "%");
}

/* How far it is */
static inline void progress(int part)
{
	char s[8];
	part = part > 4095 ? 4095 : part;
	ring(63, 58, 33, 7, part, T->line, T->accent, T->glow);
	percent(s, part);
	g_text(&f_bold, 64 - g_width(&f_bold, s) / 2, 50, s, T->text);
}

/* How it ended: a tick that grows, or an exclamation mark, in red if something is really wrong */
enum { WELL, SO_SO, ALARM };
static inline void outcome(int cy, int r, uint32_t since, int bad)
{
	int n = (int)(clock_ms() - since) / 10, all = r * 4 / 5, down = (all + 2) / 3, dot = r > 25 ? 4 : 3;
	ring(63, cy, r, r / 5 + (r > 25), 4096, 0, bad == ALARM ? T->rec : T->accent, bad == ALARM ? T->rec : T->glow);
	if (bad) {
		g_rrect(62, cy - r / 2, dot, r * 5 / 8, 1, T->text);
		g_rrect(62, cy + r / 3, dot, dot, 1, T->text);
	}
	for (int i = 0; i < all && i < n && !bad; i++)
		g_rrect(62 - all / 2 + i, cy - r / 16 + (i < down ? i : 2 * down - 1 - i), dot, dot, dot / 2, T->text);
}

static inline void centred(int y, const char *s, uint16_t c)
{
	int w = g_width(&f_body, s);
	ui_text(&f_body, w > LCD_W - 12 ? 6 : (LCD_W - w) / 2, y, LCD_W - 12, s, c, 1);
}

/* Small signs that the system's pictures do not have: rectangles of 12 by 12, the ones after a 99 in the colour behind */
enum { SIGN_SONG, SIGN_PAGE, SIGN_COPY, SIGNS };
static inline void own_icon(int which, int x, int y, uint16_t c, uint16_t behind)
{
	static const uint8_t art[][5] = { /* x, y, wide, high, round */
		{ 3, 0, 9, 3, 1 }, { 3, 1, 2, 9, 0 }, { 10, 1, 2, 7, 0 }, { 0, 8, 5, 4, 2 }, { 7, 6, 5, 4, 2 }, { 0 },
		{ 1, 0, 10, 12, 2 }, { 99 }, { 3, 3, 6, 1, 0 }, { 3, 5, 6, 1, 0 }, { 3, 7, 4, 1, 0 }, { 0 },
		{ 0, 0, 8, 9, 2 }, { 99 }, { 3, 2, 9, 10, 3 }, { 99 }, { 4, 3, 8, 9, 2 }, { 0 } };
	const uint8_t (*a)[5] = art;
	for (; which; a++)
		which -= !(*a)[2] && !(*a)[0];
	for (; (*a)[0] | (*a)[2]; a++) {
		if ((*a)[0] == 99) {
			uint16_t was = c;
			c = behind;
			behind = was;
		} else {
			g_rrect(x + (*a)[0], y + (*a)[1], (*a)[2], (*a)[3], (*a)[4], c);
		}
	}
}

/* Text in the middle between x0 and x1, over as many lines as it takes, but at most n; what does not fit fades out: that may
 * happen to a name, but not to a sentence. Returns the y below. */
#ifdef SIM
void sim_must(int ok, const char *what);
#endif
static inline int lines(const struct font *f, int x0, int x1, int y, int n, const char *s, uint16_t c)
{
	while (*s && n--) {
		char b[72];
		int w = 0, i = 0, cut = 0;
		while (s[i] && i < 64) {
			int k = i;
			do
				b[k] = s[k];
			while ((s[++k] & 0xc0) == 0x80 && k < 68);
			b[k] = 0;
			if (w > x1 - x0 || ((w = g_width(f, b)) > x1 - x0 && n))
				break;
			if (strchr(" -_/", s[i]) || (uint8_t)s[i] >= 0xe3) /* Chinese, Japanese and Korean have no spaces */
				cut = k;
			i = k;
		}
		if (s[i] && n && cut)
			i = cut;
		b[i && s[i - 1] == ' ' ? i - 1 : i] = 0;
		w = g_width(f, b);
#ifdef SIM
		sim_must(f != &f_body || w <= x1 - x0, b);
#endif
		ui_text(f, w > x1 - x0 ? x0 : (x0 + x1 - w) / 2, y, x1 - x0, b, c, 0);
		y += f->height;
		s += i;
	}
	return y;
}

/* Answers to choose from, at the bottom of the screen: 2 or more rows. One of them leads back: the last, unless the program says another. */
static int sel, rows, glide; /* the highlight is still that far from its row */
static int safe = -1;
static inline int row_y(int i) { return ROW_Y0 + (ROWS - rows + i) * ROW_H; }

static inline void scene_answers(const char *const *s)
{
	ui_mark(row_y(sel) - glide);
	for (int i = 0; i < rows; i++) {
		int y = row_y(i), on = i == sel;
		uint16_t c = on ? T->sel_text : T->accent;
		if (!g_hit(y, 21))
			continue;
		g_icon(i == (safe < 0 ? rows - 1 : safe) ? &s_back : &s_check, 11, y + 4, c);
		ui_text(&f_body, 27, y + 2, 91, s[i], on ? T->sel_text : T->text, 0);
	}
}

/* The row chosen; -1 = not yet, -2 = back */
static inline int answer_key(int k)
{
	int was = sel;
	if (k == KEY_BACK || k == KEY_PREV)
		return -2;
	if (k == KEY_PLAY || k == KEY_NEXT)
		return sel;
	if (k == KEY_MENU || k == KEY_DOWN) {
		sel = (sel + (k == KEY_MENU ? rows - 1 : 1)) % rows;
		glide = sel - was == 1 || was - sel == 1 ? (sel - was) * 15 : 0;
		app_draw(row_y(0) - GLOW, LCD_H);
	}
	return -1;
}

static inline void answer_tick(void)
{
	static uint32_t t;
	if (glide && clock_ms() - t >= 10) {
		t = clock_ms();
		glide /= 2;
		app_draw(row_y(0) - GLOW, LCD_H);
	}
}

/* ---------- whole pages: 128 by 160 is not much, so nothing of it stays empty ---------- */

/* The large sign of a file or folder, 32 by 32; 0 = a page */
static inline const struct icon *sign_of(int folder, const char *name)
{
	static const struct icon *const sign[KINDS] = { &i_music, &i_photo, &i_video, &i_book };
	for (int k = MUSIC; k < KINDS && !folder; k++)
		if (is_kind(k, name))
			return sign[k];
	return folder ? &i_folder : 0;
}

/* In the middle */
static inline void big_sign(int y, const struct icon *is)
{
	if (is) {
		g_sign(is, (LCD_W - is->w) / 2, y + (32 - is->h) / 2, T->accent);
		return;
	}
	g_lit(52, y + 1, 24, 30, 4, T->accent, 0); /* a page with some lines on it */
	for (int i = 0; i < 4; i++)
		g_rect(57, y + 8 + i * 5, i < 3 ? 14 : 8, 2, T->bg);
}

/* How many rows a name and the text below it take */
static inline int height_of(const char *name, int most, const char *s)
{
	int y = lines(&f_bold, 6, LCD_W - 6, LCD_H, most, name, 0); /* below the display: nothing is drawn */
	return lines(&f_body, 6, LCD_W - 6, y, 5, s, 0) - LCD_H;
}

/* What it is about and what there is to say, in the middle between two rows, with the large sign if there is room for it */
static inline void tell(int from, int to, const struct icon *is, const char *name, const char *s)
{
	int h = height_of(name, 1, s), sign = to - from - h >= 36;
	int y = from + (to - from - h - (sign ? 34 : 0)) / 2;
	if (sign) {
		big_sign(y, is);
		y += 34;
	}
	lines(&f_body, 6, LCD_W - 6, lines(&f_bold, 6, LCD_W - 6, y, 1, name, T->text), 5, s, T->text);
}

/* How it ended: the sign for that is as large as the words leave room for it. */
static inline void ended(int to, uint32_t since, int bad, const char *head, const char *s)
{
	int h = height_of(head, 1, s), r = (to - 26 - h) / 2;
	r = r > 33 ? 33 : r;
	int y = 21 + (to - 21 - h - 2 * r - 5) / 2;
	outcome(y + r, r, since, bad);
	lines(&f_body, 6, LCD_W - 6, lines(&f_bold, 6, LCD_W - 6, y + 2 * r + 5, 1, head, T->text), 5, s, T->text);
}

/* What it is on the left, and how much, or which, on the right */
static inline void fact(int y, const char *what, const char *s, uint16_t c)
{
	int x = 18 + g_width(&f_body, what), w = g_width(&f_body, s), most = LCD_W - 10 - x;
	g_text(&f_body, 10, y, what, T->dim);
	ui_text(&f_body, w < most ? LCD_W - 10 - w : x, y, most, s, c, 0);
}

/* 1 Sep 2025. d: as FatFs has it */
static inline char *date_text(char *s, uint32_t d)
{
	static const char month[][4] = { "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec" };
	uint32_t m = (d >> 5 & 15) - 1;
	s[0] = 0;
	if (m < 12) {
		num_str(s, d & 31);
		append(append(append(s, " "), month[m]), " ");
		num_str(s + strlen(s), 1980 + (d >> 9));
	}
	return s;
}

/* How long it will take, as soon as that can be told: not from the first bit alone. 0 = not yet */
static inline int time_left(char *s, uint32_t since, uint32_t done, uint32_t all)
{
	float gone = (float)(clock_ms() - since);
	if (gone <= (done > all / 32 ? 3000 : 20000) || !done || done >= all)
		return 0;
	uint32_t left = (uint32_t)(gone / (float)done * (float)(all - done) / 1000) + 1;
	num_str(s, left > 90 ? (left + 30) / 60 : (left + 9) / 10 * 10);
	append(s, left > 90 ? " min left" : " s left");
	return 1;
}

#endif
