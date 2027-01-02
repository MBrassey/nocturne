/* Photos: the photos of a folder beside each other, from edge to edge, each cut to fill its field. The chosen one is larger than the others and lies
 * in light. What is not there yet is soft, if it has been there before, or a dark field: the chosen one comes first, then its row, then the
 * others, then a row further on. */

/* Few photos fill the display as well: two lie one above the other, then there are 2 x 2, 2 x 3 and 3 x 3. As long as nobody knows how many
 * there are it is the last one. */
ALSO(GRID) static void layout(void)
{
	nx = photos && photos < 3 ? 1 : photos && photos < 7 ? 2 : 3;
	ny = photos && photos < 5 ? 2 : 3;
}

/* The chosen one comes into sight. middle: with as much above it as below it */
ALSO(GRID) static void follow(int middle)
{
	int row = nth ? (nth - 1) / nx : 0, above = top / nx, most = (photos + nx - 1) / nx - ny;
	if (middle)
		above = row - ny / 2;
	above = row < above ? row : row >= above + ny ? row - ny + 1 : above;
	top = (above < 0 || most < 0 ? 0 : above > most ? most : above) * nx;
}

struct field { uint8_t x, y, w, h; };

/* Where photo number n lies; large: as the chosen one. Its light ends where that of a row in a list does. */
ALSO(GRID) static struct field field_of(int n, int large)
{
	int i = n - 1 - top, w = (LCD_W + 1) / nx - 1, h = 141 / ny - 1, x = i % nx * (LCD_W + 2) / nx, y = 20 + i / nx * 142 / ny;
	if (large) {
		x += w / 2;
		y += h / 2;
		w = w > 106 ? 118 : w + 12;
		h += 12;
		x = 5 + clamp(x - w / 2 - 5, 118 - w);
		y = 21 + clamp(y - h / 2 - 21, 134 - h);
	}
	return (struct field){ (uint8_t)x, (uint8_t)y, (uint8_t)w, (uint8_t)h };
}

ALSO(GRID) static int in_sight(int n) { return n > top && n <= top + nx * ny; }

/* Where the soft picture of photo n lies in the pool; 0 = there is none */
ALSO(GRID) static int soft(int n)
{
	for (int i = 0; i < NOTES; i++)
		if (noted[i] == n)
			return POOL + i * NOTE;
	return 0;
}

/* How far away a photo is: the chosen one is 0, then come its row and the others in sight. Those further on in the direction in which one goes
 * are closer than those behind. */
ALSO(GRID) static int far_off(int n)
{
	int x = (n - 1) % nx - (nth - 1) % nx, d = (n - 1) / nx - (nth - 1) / nx;
	d = 4 * (d < 0 ? -d : d) + (x < 0 ? -x : x);
	return in_sight(n) ? d : d + ((n <= top) == (way < 0) ? 50 : 200);
}

/* ---------- on the display ---------- */

/* What there is of a photo fills a field: what is too much of it is cut off on both sides. */
ALSO(GRID) static void draw_photo(int n, const struct field *f)
{
	const struct small *s = find(n);
	struct copy c;
	int o = 0, w = f->w, h = f->h, tw = w, th = h, at = s ? 0 : soft(n);
	g_only(f->x, f->y, w, h);
	if (g_x0 >= g_x1 || g_y0 >= g_y1)
		return;
	if (s && s->end > s->at) {
		copy_of(&c, s);
		o = s->about.held;
		if (o & 4) {
			w = f->h;
			h = f->w;
		}
		tw = w;
		th = (s->th * w + s->tw - 1) / s->tw;
		if (th < h) {
			th = h;
			tw = (s->tw * h + s->th - 1) / s->th;
		}
	} else if (at) {
		c = (struct copy){ .tw = 8, .th = 8, .w = 8, .h = 8, .n = 1, .at = (uint16_t)at, .level = pool[at] };
	} else {
		g_rect(0, 0, LCD_W, LCD_H, g_mix(T->bg2, T->surface, 8));
		if (s) {
			const struct icon *sign = s->about.anim ? &s_video : &s_photo;
			g_icon(sign, f->x + (w - sign->w) / 2, f->y + (h - sign->h) / 2, T->dim);
		}
		return;
	}
	int dx = o & 1 ? -1 : 1, dy = o & 2 ? -LCD_W : LCD_W;
	view = (struct copy){ .tw = (uint16_t)tw, .th = (uint16_t)th, .x = (int16_t)((tw - w) / 2), .y = (int16_t)((th - h) / 2),
		.w = (uint8_t)w, .h = (uint8_t)h };
	spot[0] = f->y * LCD_W + f->x + (o & 1 ? f->w - 1 : 0) + (o & 2 ? (f->h - 1) * LCD_W : 0);
	spot[1] = o & 4 ? dy : dx;
	spot[2] = o & 4 ? dx : dy;
	find_sight();
	show(&c);
}

/* The chosen one, with round corners: what was there before comes back in them. */
#define ROUND 7
ALSO(GRID) static void draw_chosen(void)
{
	struct field f = field_of(nth, 1);
	uint16_t under[ROUND][2 * ROUND];
	if (!g_hit(f.y - 10, f.h + 20))
		return;
	g_lit(f.x - 4, f.y - 4, f.w + 8, f.h + 8, ROUND + 4, 0, 1);
	g_lit(f.x - 2, f.y - 2, f.w + 4, f.h + 4, ROUND + 2, T->sel, 1);
	g_lit(f.x - 2, f.y - 2, f.w + 4, f.h + 4, ROUND + 2, T->sel, 0);
	for (int back = 0; back < 2; back++) {
		for (int y = g_y0; y < g_y1; y++) {
			int above = y - f.y, dy = f.y + f.h - 1 - y;
			dy = above < dy ? above : dy;
			for (int i = 0; dy >= 0 && dy < ROUND && i < 2 * ROUND; i++) {
				uint16_t *p = g_line(y) + f.x + (i < ROUND ? i : f.w - 2 * ROUND + i);
				if (back)
					*p = g_mix(under[dy][i], *p, g_corner(ROUND, i < ROUND ? i : 2 * ROUND - 1 - i, dy));
				else
					under[dy][i] = *p;
			}
		}
		if (!back)
			draw_photo(nth, &f);
		g_only(0, 0, LCD_W, LCD_H);
	}
}

/* The day or the name of the chosen one, or why it cannot be shown. Until its day is known, which number it has. `it` is about the photo from which
 * one comes back, as long as that is the chosen one. */
ALSO(GRID) static void grid_title(void)
{
	static const char month[12][9] CONST(GRID) = { "Jan _, #", "Feb _, #", "Mar _, #", "Apr _, #", "May _, #", "Jun _, #",
		"Jul _, #", "Aug _, #", "Sep _, #", "Oct _, #", "Nov _, #", "Dec _, #" };
	static const char of[] CONST(GRID) = "_ of _";
	static const char reason[][18] CONST(GRID) = { "Damaged photo", "Unusual JPEG", "For printing", "Rare kind of file", "Can't read it", "No room for it" };
	const struct small *s = find(nth);
	char b[NAME];
	if (!nth) {
		ui_names(folder_name(), T->dim);
		return;
	}
	if (!s && !it.w) {
		tr_num(b, of, (uint32_t)nth);
		tr_num(b, b, (uint32_t)photos);
	} else {
		called(b, s ? s->about.day : it.day, month);
	}
	ui_status(s && s->end == s->at && !s->about.anim ? reason[(s->level - 1u) % REASONS] : b, T->text);
}

PART(GRID) static void grid_scene(void)
{
	HERE(GRID);
	int n = top + nx * ny;
	g_grad(T->bg, T->bg2);
	for (n = n < photos || !photos ? n : photos; n > top; n--)
		if (n != nth) {
			struct field f = field_of(n, 0);
			draw_photo(n, &f);
		}
	g_only(0, 0, LCD_W, LCD_H);
	scroll_bar(top / nx, ny, (photos + nx - 1) / nx);
	if (nth)
		draw_chosen();
	grid_title();
}

/* What has changed is drawn twenty rows at a time (left has a bit for each of them), so that the next key never has to wait: first the title,
 * then what is around the chosen one. */
static uint8_t left_from, left_to; /* the columns of that */

/* Photo number n and all that its light reaches is to be drawn; n = 0: everything */
ALSO(GRID) static void redo(int n)
{
	struct field f = { 0, 0, LCD_W, LCD_H };
	if (n)
		f = field_of(n, 1);
	int from = f.x - 10, to = f.x + f.w + 10;
	if (!left) {
		left_from = LCD_W;
		left_to = 0;
	}
	if (from < left_from)
		left_from = (uint8_t)(from < 0 ? 0 : from);
	if (to > left_to)
		left_to = (uint8_t)(to > LCD_W ? LCD_W : to);
	left |= (uint8_t)(1 | ((2 << (f.y + f.h + 9) / STRIP_H) - (1 << (f.y - 10) / STRIP_H)));
}

ALSO(GRID) static void draw_some(void)
{
	struct field f = field_of(nth, 1);
	int i = 0, middle = (f.y + f.h / 2) / STRIP_H;
	for (int n = 0; (unsigned)i > 7 || !(left >> i & 1); n++)
		i = middle + (n & 1 ? n / 2 + 1 : -n / 2);
	left &= (uint8_t)~(1 << i);
	if (!i)
		app_draw(0, STRIP_H);
	else
		gfx_box(scene, left_from, i * STRIP_H, left_to - left_from, STRIP_H);
}

/* ---------- soft pictures ---------- */

/* Of a photo in sight a single block is kept as well, 8 x 8 pixels for all of its field. They stay while a photo has the whole display, so that
 * all are there at once when one comes back. The first byte says how coarse it is.
 * This makes one of what lies in the strip, so many pixels wide. A function of its own: its tables are not on the stack while that is drawn. */
__attribute__((noinline)) ALSO(GRID) static void soften(uint8_t *to, int wide)
{
	static const int16_t part_of[3][3] CONST(GRID) = { { 315, 304, 120 }, { -178, -171, 526 }, { 526, -217, -86 } }; /* what red, green and blue
		* count for brightness, blue and red; 4 bits behind the point */
	uint8_t bits[280];
	int16_t px[3][64];
	int level = FINE;
	for (int i = 0; i < 64; i++) {
		int red = 0, green = 0, blue = 0, all = 0;
		for (int y = i / 8 * STRIP_H / 8; y < (i / 8 + 1) * STRIP_H / 8; y++)
			for (int x = i % 8 * wide / 8; x < (i % 8 + 1) * wide / 8; x++) {
				int c = strip[y * LCD_W + x];
				red += c >> 11;
				green += c >> 5 & 63;
				blue += c & 31;
				all += 16;
			}
		for (int k = 0; k < 3; k++)
			px[k][i] = (int16_t)((part_of[k][0] * red + part_of[k][1] * green + part_of[k][2] * blue) / all - (k ? 0 : 1024));
	}
	for (int k = 0; k < 3; k++)
		to_numbers(px[k]);
	out = bits;
	do {
		bits[0] = (uint8_t)++level;
		out_at = 8;
		for (int k = 0; k < 3; k++)
			pack(px[k], level);
	} while (out_at > NOTE * 8);
	memcpy(to, bits, NOTE);
	SPENT(700000);
}

ALSO(GRID) static void note(int n)
{
	struct field f = field_of(n, 0);
	int to = 0;
	for (int i = 0; i < NOTES; i++)
		if (noted[to] && (!noted[i] || far_off(noted[i]) > far_off(noted[to])))
			to = i;
	f = (struct field){ 0, 0, f.w * STRIP_H / f.h, STRIP_H };
	lost = 1;
	g_strip(0, LCD_W, 0, STRIP_H);
	draw_photo(n, &f);
	soften(pool + POOL + to * NOTE, f.w);
	noted[to] = (uint16_t)n;
}

/* ---------- what is made next ---------- */

/* It was made for smaller fields, and the file has more. Only one that is very long never gets as large as the field. */
ALSO(GRID) static int is_soft(const struct small *s)
{
	int turned = s->about.held & 4, wide = turned ? s->th : s->tw, high = turned ? s->tw : s->th;
	return s->end > s->at && s->th < s->about.h && s->tw < ACROSS && s->th < ACROSS && (wide < small_wide() || high < small_high());
}

/* The next one to be made, if there is room for it: what is farther away has to go. 0 = that is all */
ALSO(GRID) static int wanted(void)
{
	int most = POOL / (nx * ny), next = 0, best = 99;
	for (int n = top + 1 - nx; n <= top + nx * (ny + 1); n++) {
		const struct small *s = find(n);
		if (n > 0 && n <= photos && far_off(n) < best && (!s || is_soft(s))) {
			next = n;
			best = far_off(n);
		}
	}
	while (next) {
		struct small *s, *free = 0, *last = 0;
		for (s = kept; s < kept + KEPT; s++) {
			int d = far_off(s->nth) + (s->end - s->at > most ? 20 : s->nth == next); /* too large: it was made while a photo had the display */
			if (!s->nth) {
				free = s;
			} else if (d > best) {
				best = d;
				last = s;
			}
		}
		if (free && kept_at >= most)
			break;
		if (!last)
			return 0;
		drop(last);
		best = far_off(next);
	}
	return next;
}

PART(GRID) static void grid_work(void)
{
	HERE(GRID);
	if (left) {
		draw_some();
	} else if (stage == LAY) {
		stage = DONE;
		settled = 0;
		layout();
		follow(!laid);
		if (!entry_of(nth)) { /* once more, from closer by */
			stage = FOLDER;
			then = LAY;
		}
		if (laid != photos)
			redo(0);
		left |= 1;
		laid = (uint16_t)photos;
	} else if (stage == KEEP) {
		struct small *s = find(aside);
		int n = aside;
		if (s)
			drop(s);
		keep(1);
		if (!in_sight(n))
			return;
		struct field f = field_of(n, n == nth);
		if (n == nth)
			app_draw(0, HDR_H);
		gfx_box(scene, f.x, f.y, f.w, f.h);
	} else {
		for (const struct small *s = kept; s < kept + KEPT; s++)
			if (s->nth && s->end > s->at && in_sight(s->nth) && !soft(s->nth)) {
				note(s->nth);
				return;
			}
		int n = wanted();
		settled = !n;
		if (!n)
			return;
		if ((uint32_t)(n - 1 - first) >= places) {
			settled = middle == nth; /* its name is too far away for the memory there is for that */
			stage = settled ? DONE : FOLDER;
			then = LAY;
			return;
		}
		aside = (uint16_t)n;
		now.n = now.w = was.n = 0;
		open_file();
		start_over();
	}
}

/* ---------- buttons ---------- */

/* 0 = the program ends, more than 1 = the chosen one is to be shown */
PART(GRID) static int grid_key(int k)
{
	static uint32_t last_t;
	static int held, last_d;
	int d = k == KEY_NEXT || k == KEY_FWD ? 1 : k == KEY_PREV || k == KEY_RWD ? -1 : k == KEY_DOWN ? 2 : k == KEY_MENU ? -2 : 0, n = nth - 1 + d;
	int old = nth, above = top;
	uint32_t t = clock_ms();
	HERE(GRID);
	if (k == KEY_BACK)
		return 0;
	if (!nth || !photos)
		return 1;
	if (k == KEY_PLAY) {
		struct small *s, *to = kept;
		way = 1;
		come_back();
		for (s = kept; s < kept + KEPT; s++) { /* those of the ones beside it stay, for the next key */
			int n = s->nth;
			if (n && (n == nth || n == beside(1) || n == beside(2))) {
				if (to != s) {
					*to = *s;
					s->nth = 0;
				}
				to++;
			} else if (n) {
				drop(s);
			}
		}
		return ACTION + SHOW;
	}
	if (!d)
		return 1;
	held = d == last_d && t - last_t < 160 ? held + 1 : 0;
	last_d = d;
	last_t = t;
	way = d < 0 ? -1 : 1;
	if (d == way) {
		n = (n + photos) % photos;
	} else { /* a row up or down; held for a second and a half, six of them. It stops at the end before it goes around. */
		int row = (nth - 1) / nx, last = (photos - 1) / nx, to = row + way * (held > 12 ? 6 : 1);
		to = to < 0 ? row ? 0 : last : to > last ? row < last ? last : 0 : to;
		n = to * nx + (nth - 1) % nx;
		n = n < photos ? n : photos - 1;
	}
	nth = n + 1;
	*file_name = 0;
	settled = 0;
	it.w = 0;
	entry_of(nth);
	follow(0);
	if (aside && ((stage == HEAD && !j.pos) || !in_sight(aside) || (!held && !find(nth) && aside != nth && unit * 16 < now.h))) {
		come_back(); /* the chosen one comes first */
		stage = DONE;
	}
	if (top != above) {
		redo(0);
	} else {
		redo(old);
		redo(nth);
	}
	return 1;
}
