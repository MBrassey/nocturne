/* Photos: all that is around a photo and over it: its light, the bars with its name, its number and the signs of two buttons, the page about one
 * that cannot be shown. And what the buttons do: how it lies, and the way to the next one. */

/* ---------- the light ---------- */

/* A photo lights the dark around it. This is what its edges look like (glow): 64 fields, once around it: the upper edge from left to right,
 * the right one downwards, then the lower one and the left one back again; each the average of the outer half of a block. It stays as it is if it
 * would hardly change. */
PART(VIEW) static void take_light(const struct copy *c)
{
	uint8_t found[64][3];
	int wide = across(c), high = c->n / wide, differs = !lit;
	HERE(VIEW);
	for (int f = 0; f < 64; f++) {
		int edge = f >> 4, tall = edge & 1, far = edge % 3, v[3], at = c->at;
		int i = (2 * (edge < 2 ? f & 15 : ~f & 15) + 1) * (tall ? high : wide) >> 5; /* the block at the middle of the field */
		for (int n = tall ? i * wide + (far ? wide - 1 : 0) : i + (far ? (high - 1) * wide : 0); n--;)
			at = behind(at);
		in_at = (uint32_t)at * 8 + 8;
		for (int k = 0; k < 3; k++) {
			int16_t co[64];
			unpack(co, c->level);
			int slope = co[tall ? 1 : 8] * 5 >> 2;
			v[k] = (co[0] + (far ? -slope : slope)) >> 4;
		}
		v[0] += 128;
		found[f][0] = (uint8_t)clamp(v[0] + (359 * v[2] >> 8), 255);
		found[f][1] = (uint8_t)clamp(v[0] - ((88 * v[1] + 183 * v[2]) >> 8), 255);
		found[f][2] = (uint8_t)clamp(v[0] + (454 * v[1] >> 8), 255);
		for (int k = 0; k < 3; k++)
			differs |= (unsigned)(found[f][k] - glow[f][k] + 12) > 24;
	}
	if (differs)
		memcpy(glow, found, sizeof(glow));
	lit = 1;
}

/* The light from one edge, d pixels away from it: a row or column of pixels, from its beginning to its end and as far beyond them.
 * deep: the room beside the photo and above it */
ALSO(VIEW) static void ray(int16_t (*ring)[3], const int *deep, int edge, int d)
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
ALSO(VIEW) static void rays(void)
{
	int16_t ring[64][3]; /* 6 bits behind the point */
	int most = 0, deep[2], soft[2];
	for (int i = 0; i < 64 * 3; i++)
		ring[i / 3][i % 3] = (int16_t)(glow[i / 3][i % 3] << 6);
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

/* ---------- the bars ---------- */

/* What a photo is called: the day it was taken, or its name if that is not known. The grid needs that as well. */
static ALWAYS void called(char *b, int when, const char (*month)[4], const char *gap)
{
	if (!when) {
		pretty_name(b, NAME, file_name);
		return;
	}
	num_str(b, when & 31);
	strcpy(b + strlen(b), gap);
	strcpy(b + strlen(b), month[((when >> 5 & 15) - 1) % 12u]);
	strcpy(b + strlen(b), gap);
	num_str(b + strlen(b), (uint32_t)(1980 + (when >> 9)));
}

ALSO(VIEW) static void title(char *b)
{
	static const char month[12][4] CONST(VIEW) = { "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec" };
	static const char gap[] CONST(VIEW) = " ";
	*b = 0;
	if (it.w) /* else it is not known yet */
		called(b, it.day, month, gap);
}

/* What is not the photo itself. The caller has drawn that, and the ground. */
PART(VIEW) static void around(void)
{
	static const char of[][5] CONST(VIEW) = { " of ", "/", "x" }, whole[] CONST(VIEW) = "Whole";
	char b[NAME];
	HERE(VIEW);
	if (lit && view.w)
		rays();
	if (!bars)
		return;
	for (int y = 0, high = it.anim ? beside_gif : SHADE; y < high; y++) {
		g_alpha = high - y < 13 ? high - y : 13;
		g_rect(0, y, LCD_W, 1, 0);
		g_rect(0, LCD_H - 1 - y, LCD_W, 1, 0);
	}
	g_alpha = 16;
	title(b);
	ui_status(b, T->text);
	num_str(b, nearer ? 1u << nearer : (uint32_t)nth);
	strcpy(b + strlen(b), of[nearer ? 2 : photos > 999]);
	if (nearer) {
		ui_button(-6, KEY_Y, &k_back, whole);
	} else {
		num_str(b + strlen(b), (uint32_t)photos);
		if (photos < 1 || !nth)
			*b = 0;
		ui_button(80, KEY_Y, slides ? &k_pause : &k_play, 0);
		ui_button(106, KEY_Y, &k_menu, 0);
	}
	g_text(&f_body, 6, KEY_Y + 1, b, T->text);
}

/* The light of the photo is a new one. */
PART(VIEW) static void show_around(void)
{
	HERE(VIEW);
	set_area(0, 0, view.w, view.h);
	int x0 = area.x0, x1 = area.x1, y0 = area.y0, y1 = area.y1;
	app_draw(0, y0 || !(x0 || x1 < LCD_W) ? y0 : HDR_H); /* the title line belongs to the system, too */
	app_draw(y1, LCD_H - y1);
	y0 = y0 < HDR_H ? HDR_H : y0;
	gfx_box(scene, 0, y0, x0, y1 - y0);
	gfx_box(scene, x1, y0, LCD_W - x1, y1 - y0);
}

/* ---------- how it lies ---------- */

ALSO(VIEW) static void fit(void)
{
	int o = it.held;
	for (int i = turns[o & 4 ? it.h > it.w : it.w > it.h]; i--;) /* a quarter to the right */
		o = (~o & 4) | (~o >> 1 & 1) | (o & 1) << 1;
	int high = it.anim ? LCD_H - 2 * HDR_H : LCD_H; /* these leave the rows of the bars free */
	int across = o & 4 ? high : LCD_W, down = o & 4 ? LCD_W : high, w = it.w, h = it.h;
	int odd = o >> 2 & 1; /* on the display every other column begins a piece that can be sent: the photo does, too */
	if (w * down > h * across ? w > across : 0) {
		h = ((h * across + w / 2) / w + odd) & ~odd;
		w = across;
	} else if (h > down) {
		odd ^= 1;
		w = ((w * down + h / 2) / h + odd) & ~odd;
		h = down;
	}
	view.tw = (uint16_t)((w + !w) << nearer);
	view.th = (uint16_t)((h + !h) << nearer);
	view.w = (uint8_t)(view.tw < across ? view.tw : across);
	view.h = (uint8_t)(view.th < down ? view.th : down);
	view.x = (int16_t)clamp((int)(mid[0] * view.tw >> 16) - view.w / 2, view.tw - view.w);
	view.y = (int16_t)clamp((int)(mid[1] * view.th >> 16) - view.h / 2, view.th - view.h);
	w = o & 4 ? view.h : view.w;
	h = o & 4 ? view.w : view.h;
	beside_gif = (uint8_t)(LCD_H - h < 2 * SHADE ? (LCD_H - h) / 2 : SHADE);
	int dx = o & 1 ? -1 : 1, dy = o & 2 ? -LCD_W : LCD_W;
	spot[0] = (LCD_H - h) / 2 * LCD_W + ((LCD_W - w) / 2 & ~1) + (o & 1 ? w - 1 : 0) + (o & 2 ? (h - 1) * LCD_W : 0);
	spot[1] = o & 4 ? dy : dx;
	spot[2] = o & 4 ? dx : dy;
}

/* It is known what the file has: that decides how the photo lies. */
ALSO(VIEW) static void meet(void)
{
	news |= bars && (!it.w || it.day != day);
	it = (struct about){ full_w, full_h, day, exif_o, (uint8_t)is_gif() };
	if (it.anim) {
		drop_all();
		memset(noted, 0, sizeof(noted));
	}
	fit();
	stage = READY;
}

/* ---------- on to another one ---------- */

/* The one in the heap goes to the others: something is to be read. */
ALSO(VIEW) static void move_own(void)
{
	for (struct small *s = kept; s < kept + BESIDE; s++)
		if (s->nth && s->end > POOL) {
			kept_at = (uint16_t)(kept_at - (s->end - s->at));
			memmove(pool + kept_at, pool + s->at, (size_t)(s->end - s->at));
			s->end = (uint16_t)(kept_at + s->end - s->at);
			s->at = kept_at;
		}
}

/* Photo number n of the folder is on show from now on. What there is of it is on the display at once; or later (quiet), and the one before stays
 * there. */
ALSO(VIEW) static void go(int n, int quiet)
{
	come_back();
	nth = n;
	now.n = was.n = view.w = cut.n = cut.by = 0;
	memset(&it, 0, sizeof(it));
	why = nearer = lit = tries = settled = news = left = 0;
	load_t = clock_ms();
	struct small *s;
	for (s = kept; s < kept + BESIDE; s++) /* there is room for two: this one, and the one before it */
		if (s->nth && s->nth != n && s->nth != beside(2))
			drop(s);
	move_own();
	s = find(n);
	if (s && s->end > s->at) {
		it = s->about;
		was = copy_of(s);
		fit();
		take_light(&was);
		if (kept_at < SMALL_ONES) /* those of larger fields: this one is of use until the photo itself needs the room */
			drop_all();
	}
	pass.on &= stage == FOLDER && !mix; /* what goes on there leads to this one, too */
	mix = 0;
	if (n > first && n <= first + places) {
		*file_name = 0;
		open_file();
		start_over();
		pass.on = 0;
	} else { /* where it is will be known when the folder has been looked through once more */
		stage = FOLDER;
		then = GO;
	}
	shown = !quiet;
	if (!quiet) {
		bars = 1;
		bars_t = shown_t = slide_t = load_t;
		news = 2;
	}
}

/* What comes next has to do with the display. */
PART(VIEW) static void next_view(void)
{
	HERE(VIEW);
	if (stage == MEET)
		meet();
	else
		go(nth, !shown);
}

/* ---------- buttons ---------- */

/* It lies or moves differently: what there is of it does so at once, the rest is read when nothing more follows. */
ALSO(VIEW) static void new_view(void)
{
	news = 2;
	if (it.w && !why) {
		int gone = away;
		come_back();
		if (nearer)
			drop_all();
		settled = 0;
		fit();
		if (stage == FOLDER) {
			then = then == GO ? GO : HEAD;
		} else if (gone) {
			open_file();
			start_over();
		} else if (stage < HEAD || (stage > LIST && stage < OTHER)) {
			stage = READY;
		}
		load_t = view_t = clock_ms();
	}
}

/* While it is enlarged: a third of the display to one side */
ALSO(VIEW) static void move(int k)
{
	int d = k == KEY_NEXT || k == KEY_FWD ? 1 : k == KEY_PREV || k == KEY_RWD ? -1 : k == KEY_DOWN ? LCD_W : -LCD_W; /* as spot */
	int x = clamp(view.x + 48 * ((d == spot[1]) - (d == -spot[1])), view.tw - view.w) + view.w / 2;
	int y = clamp(view.y + 48 * ((d == spot[2]) - (d == -spot[2])), view.th - view.h) + view.h / 2;
	mid[0] = ((uint32_t)x << 16 | 32768) / view.tw;
	mid[1] = ((uint32_t)y << 16 | 32768) / view.th;
}

/* One of the options (ACTION + CLOSER, TURN or SLIDES), or what a button stands for; or the one chosen in the grid is opened (SHOW) */
PART(VIEW) static int do_it(int what)
{
	HERE(VIEW);
	int wide = it.held & 4 ? it.h > it.w : it.w > it.h;
	what -= ACTION;
	if (what == SHOW) {
		struct small *s, *to = kept;
		way = 1;
		come_back();
		for (s = kept; s < kept + KEPT; s++) { /* those of the ones beside it stay, for the next key */
			struct small one = *s;
			if (one.nth == nth || (one.nth && (one.nth == beside(1) || one.nth == beside(2)))) {
				s->nth = 0;
				*to++ = one;
			} else if (one.nth) {
				drop(s);
			}
		}
		many = 0;
		go(nth, 0);
	} else if (what == SLIDES) {
		slides = fresh_round = !slides;
		shown_t = slide_t = bars_t = clock_ms();
		shown = bars = 1;
		news = 2;
	} else if (what == TURN) {
		turns[wide] = (turns[wide] + 1) & 3;
		bars = 0;
		new_view();
	} else {
		if (!nearer)
			mid[0] = mid[1] = 32768;
		nearer += it.w && view.tw <= it.w && nearer < 7;
		bars = 1;
		bars_t = clock_ms();
		new_view();
	}
	return 1;
}

/* 0 = the program ends */
PART(VIEW) static int photo_key(int k)
{
	HERE(VIEW);
	int d = k == KEY_NEXT || k == KEY_FWD ? 1 : k == KEY_PREV || k == KEY_RWD ? -1 : 0;
	if (nearer) {
		if (k == KEY_PLAY)
			return do_it(ACTION + CLOSER);
		if (k == KEY_BACK)
			nearer = 0;
		else
			move(k);
		bars = 0;
		new_view();
	} else if (k == KEY_BACK) {
		if (slides)
			return do_it(ACTION + SLIDES);
		if (app_next || photos < 2)
			return 0;
		come_back(); /* to all of them */
		move_own();
		many = shown = 1;
		memset(kept + BESIDE, 0, sizeof(kept) - BESIDE * sizeof(*kept));
		now.n = was.n = why = bars = news = 0;
		pass.on = 0;
		stage = LAY;
		laid = 0xffff; /* everything is to be drawn */
	} else if (k == KEY_PLAY) {
		return do_it(ACTION + SLIDES);
	} else if (k == KEY_DOWN) {
		return do_it(ACTION + TURN);
	} else if (k == KEY_MENU) {
		slides = chosen = 0;
		shown = menu = 1;
		news = 2;
	} else if (d) {
		way = d;
		bars = 1;
		bars_t = clock_ms();
		if (!shown && d > 0) { /* a slideshow has it ready */
			news = 2;
		} else if (photos > 1) {
			go((nth - 1 + d - (!shown && !mix) + photos) % photos + 1, 0);
		} else {
			news |= 1;
			moves = (int8_t)(moves + (photos ? 0 : d)); /* they are still being counted */
		}
	}
	return 1;
}
