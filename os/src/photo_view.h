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

ALSO(VIEW) static __attribute__((noinline)) void none_kept(void) { drop_all(); } /* once for the three that need it here */

#define RAYS ALSO(VIEW)
#define ray view_ray
#define rays view_rays
#include "photo_rays.h"
#undef RAYS
#undef ray
#undef rays

/* ---------- the bars ---------- */

/* What a photo is called: the day it was taken, or its name if that is not known. The grid needs that as well.
 * month: each with the day and the year in the order of the language */
static ALWAYS void called(char *b, int when, const char (*month)[9])
{
	if (!when) {
		pretty_name(b, NAME, file_name);
		return;
	}
	tr_num(b, month[((when >> 5 & 15) - 1) % 12u], when & 31);
	*strchr(b, '#') = '_'; /* every language has one there: tools/mklang.py */
	tr_num(b, b, (uint32_t)(1980 + (when >> 9)));
}

ALSO(VIEW) static void title(char *b)
{
	static const char month[12][9] CONST(VIEW) = { "Jan _, #", "Feb _, #", "Mar _, #", "Apr _, #", "May _, #", "Jun _, #",
		"Jul _, #", "Aug _, #", "Sep _, #", "Oct _, #", "Nov _, #", "Dec _, #" };
	*b = 0;
	if (it.w) /* else it is not known yet */
		called(b, it.day, month);
}

/* An enlarged photo goes on beyond the edge on that side (d as spot), so much: a small arrow, with a dark line around it */
ALSO(VIEW) static __attribute__((noinline)) void arrow(int more, int d)
{
	int across = d % LCD_W ? LCD_W : 1;
	for (int k = 0; more && k < 6; k++)
		for (int i = -k; i <= k; i++) {
			uint32_t n = (uint32_t)(80 * LCD_W + 64 + d * (61 - k) + i * across);
			uint16_t *line = g_line((int)(n / LCD_W));
			if (line)
				line[n % LCD_W] = k < 5 && i > -k && i < k ? T->text : T->bg;
		}
}

/* What is not the photo itself. The caller has drawn that, and the ground. */
PART(VIEW) static void around(void)
{
	static const char of[][7] CONST(VIEW) = { "_ of _", "_/_" }, times[] CONST(VIEW) = "_x", whole[] CONST(VIEW) = "Whole";
	char b[NAME];
	HERE(VIEW);
	if (lit && view.w)
		view_rays();
	if (!bars)
		return;
	for (int y = 0, high = it.anim ? beside_gif : SHADE; y < high; y++) {
		g_alpha = high - y < 13 ? high - y : 13;
		g_rect(0, y, LCD_W, 1, T->bg);
		g_rect(0, LCD_H - 1 - y, LCD_W, 1, T->bg);
	}
	g_alpha = 16;
	title(b);
	ui_status(b, T->text);
	*b = 0;
	if (nearer) {
		tr_num(b, times, 1u << nearer);
		FIT(&f_body, whole, 64);
		ui_button(-6, KEY_Y, &k_back, whole);
	} else {
		if (photos > 0 && nth) {
			tr_num(b, of[photos > 999], (uint32_t)nth);
			tr_num(b, b, (uint32_t)photos);
		}
		FIT(&f_body, b, 72);
		ui_button(80, KEY_Y, slides ? &k_pause : &k_play, 0);
		ui_button(106, KEY_Y, &k_menu, 0);
	}
	g_text(&f_body, 6, KEY_Y + 1, b, T->text);
	for (int i = 0; nearer && i < 2; i++) {
		arrow(view.begin[i], -spot[1 + i]);
		arrow(view.all[i] - view.size[i] - view.begin[i], spot[1 + i]);
	}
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
	for (int i = *quarters(); i--;) /* to the right */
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
	lies_as(o);
	spot[0] = (LCD_H - h) / 2 * LCD_W + ((LCD_W - w) / 2 & ~1) + (o & 1 ? w - 1 : 0) + (o & 2 ? (h - 1) * LCD_W : 0);
}

/* It is known what the file has: that decides how the photo lies. */
ALSO(VIEW) static void meet(void)
{
	news |= bars && (!it.w || it.day != day);
	it = (struct about){ full_w, full_h, day, exif_o, (uint8_t)is_gif() };
	*quarters() = (*quarters() + turns[2]) & 3;
	turns[2] = 0;
	if (it.anim) {
		none_kept();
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
	why = nearer = lit = tries = settled = news = left = still = turns[2] = 0;
	if (menu) /* beneath the options it is the same one, and they go by what is known of it */
		fit();
	else
		memset(&it, 0, sizeof(it));
	load_t = clock_ms();
	struct small *s;
	for (s = kept; s < kept + BESIDE; s++) /* there is room for two: this one, and the one before it. Not if they are as large as the grid has them */
		if (s->nth && s->nth != n && (s->nth != beside(2) || kept_at < SMALL_ONES))
			drop(s);
	move_own();
	s = find(n);
	if (s && s->end > s->at) {
		it = s->about;
		copy_of(&was, s);
		fit();
		take_light(&was);
		if (kept_at < SMALL_ONES) /* a large one is of use until the photo itself needs the room. It lies at the end */
			none_kept();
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
			none_kept();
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

/* Somebody holds the player another way now: all photos lie like that from here on, wide and tall ones, and the one on show turns at once */
PART(VIEW) static void held(int to)
{
	static const uint8_t quarter[] CONST(VIEW) = { [RIGHT] = 1, [LEFTWARD] = 3, [UPRIGHT] = 0 };
	HERE(VIEW);
	const uint8_t *is = quarters();
	int before = *is;
	turns[0] = turns[1] = quarter[lie = (uint8_t)to];
	if (*is != before && !many && !why) {
		bars = 0;
		new_view();
		redraw = 1;
	}
}

/* While it is enlarged: a third of the display to one side */
ALSO(VIEW) static void move(int d) /* as spot */
{
	for (int i = 0; i < 2; i++) {
		int at = view.begin[i] + 48 * ((d == spot[1 + i]) - (d == -spot[1 + i]));
		mid[i] = ((uint32_t)(clamp(at, view.all[i] - view.size[i]) + view.size[i] / 2) << 16 | 32768) / view.all[i];
	}
}

/* One of the options (ACTION + CLOSER, TURN or SLIDES), or what a button stands for; or the one chosen in the grid is opened (SHOW) */
PART(VIEW) static int do_it(int what)
{
	HERE(VIEW);
	what -= ACTION;
	if (what == SHOW) {
		many = 0;
		go(nth, 0);
	} else if (what == SLIDES) {
		slides = fresh_round = !slides;
		shown_t = slide_t = bars_t = clock_ms();
		shown = bars = 1;
		news = 2;
	} else if (what == TURN) {
		*quarters() = (*quarters() + 1) & 3;
		by_hand = 1;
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
			return ACTION + CLOSER;
		if (k == KEY_BACK)
			nearer = 0;
		else
			move(d ? d : k == KEY_DOWN ? LCD_W : -LCD_W);
		bars = 0;
		new_view();
	} else if (k == KEY_BACK) {
		if (slides)
			return ACTION + SLIDES;
		if (app_next || photos < 2)
			return hushed && (hushed = 3);
		come_back(); /* to all of them */
		move_own();
		many = shown = 1;
		memset(kept + BESIDE, 0, sizeof(kept) - BESIDE * sizeof(*kept));
		now.n = was.n = why = bars = news = still = by_hand = 0;
		pass.on = 0;
		stage = LAY;
		laid = 0xffff; /* everything is to be drawn */
	} else if (k == KEY_PLAY) {
		return ACTION + SLIDES;
	} else if (k == KEY_DOWN) {
		return ACTION + TURN;
	} else if (k == KEY_MENU) {
		slides = chosen = 0;
		shown = menu = 1;
		news = 2;
		keys_anew();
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
