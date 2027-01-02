/* Photos: the line of light that brings the next photo of a slideshow, with a beat of the music if some plays; and a photo as the wallpaper. */

#define RAYS ALSO(LIGHT)
#define ray light_ray
#define rays light_rays
#include "photo_rays.h"
#undef RAYS
#undef ray
#undef rays

/* ---------- the line of light ---------- */

/* It runs over the display and leaves the next photo behind it. What lies before it is the photo that was there: that is not in memory any more. So
 * nothing there is touched, and each row is drawn up to the line, no pixel further. */
#define LEANS  56   /* it leans: so many pixels from its upper end to its lower one */
#define SHINES 26   /* so far its light goes back over the new photo */
#define CROSSES 560 /* ms, for all of its way */
static struct { int from, to, mean; uint32_t t; } beam DATA(LIGHT);

/* Where it is in row y, when its upper end is at x: the first pixel that is still the photo before. An even number, as pixels are sent in pairs */
ALSO(LIGHT) static int line_at(int x, int y) { return (x - y * LEANS / LCD_H) & ~1; }

ALSO(LIGHT) static int up_to(int y)
{
	int x = line_at(beam.to, y);
	return x > LCD_W ? LCD_W : x;
}

/* The photo that is complete, up to the line, and its light */
ALSO(LIGHT) static void line_scene(void)
{
	find_sight();
	g_rect(0, 0, LCD_W, LCD_H, g_mix(T->bg2, T->surface, 8));
	show(&was);
	if (!aside)
		show(&now);
	if (view.w < LCD_W || view.h < LCD_W || view.w + view.h < LCD_W + LCD_H)
		light_rays();
	for (int y = g_y0; y < g_y1; y++) {
		uint16_t *to = g_line(y);
		int edge = beam.to * 8 - y * LEANS * 8 / LCD_H; /* finer than the line itself: so its light has no steps */
		for (int x = line_at(beam.to, y) - 1, d; (d = edge - x * 8) < SHINES * 8 && x >= 0; x--)
			if (x < LCD_W) { /* white at its edge, then its color, and less and less of that */
				int k = (SHINES * 8 - d) * (SHINES * 8 - d) * 18 / (SHINES * SHINES * 64), white = (56 - d) / 2;
				to[x] = g_mix(g_mix(to[x], T->accent, k > 16 ? 16 : k), 0xffff, white < 0 ? 0 : white > 15 ? 15 : white);
			}
	}
}

/* Waits so long, or until there is nothing left to do, or until a button is pressed: it goes to key() then. */
ALSO(LIGHT) static int passes(uint32_t ms, int (*work)(void))
{
	uint32_t t = clock_ms();
	int k;
	do {
		delay(!work);
		wdt_feed();
		player_fill();
		k = keys_poll();
		if (k != KEY_NONE && k != KEY_LOCKED) {
			key_inject = (uint32_t)k;
			return 0;
		}
	} while (clock_ms() - t < ms && (!work || work()));
	return 1;
}

/* The next photo waits for a beat: the deep notes are much louder than they were a moment ago. This is asked again and again, as they are only heard
 * between two rounds. Without a song it is always the right moment */
ALSO(LIGHT) static int beat(void)
{
	uint32_t t = clock_ms();
	int bass = np_bar[1] + np_bar[2] + np_bar[3] + np_bar[4], is = !sounding() || (beam.t && bass > beam.mean + 100 && bass > 360);
	if (!beam.t)
		beam.mean = 4 * 255; /* it comes down first */
	if (t - beam.t > 24) {
		beam.mean += (bass - beam.mean) / 5;
		beam.t = t;
	}
	return is;
}

/* 0 = all of the display is still to be drawn: somebody has pressed a button, or there is something over the title */
ALSO(LIGHT) static int cross(void)
{
	int end = LCD_W + LEANS + SHINES + 2, goes_on = 1;
	uint32_t t0 = clock_ms();
	redraw = news = 0;
	shown = 1;
	for (beam.to = 0; beam.to < end && goes_on; goes_on = passes(0, 0)) {
		int t = (int)(clock_ms() - t0);
		beam.from = beam.to;
		beam.to = t < CROSSES ? end * t / CROSSES : end;
		for (int y = 0; y < LCD_H; y += STRIP_H) {
			int x = line_at(beam.from, y + STRIP_H - 1) - SHINES;
			x = x < 0 ? 0 : x & ~1;
			if (x >= up_to(y))
				continue;
			g_strip(x, up_to(y), y, STRIP_H);
			line_scene();
			for (int j = 0, n; j < STRIP_H; j += n) { /* rows that end at the same place go together */
				int w = up_to(y + j) - x;
				if (w <= 0)
					break;
				for (n = 0; j + n < STRIP_H && up_to(y + j + n) - x == w; n++)
					memmove(strip + n * w, strip + (j + n) * LCD_W + x, (size_t)w * 2);
				lcd_blit(x, y + j, w, n, strip);
			}
			player_fill();
		}
	}
	lost = 1;
	if (it.anim) /* its images begin now */
		again = 1, stage = stage == DONE ? WORK : stage;
	shown_t = slide_t = clock_ms();
	return goes_on && !ui_told();
}

/* ---------- the slideshow ---------- */

/* On to the next photo, if there is one; it is made while the one before is still on the display. */
ALSO(LIGHT) static void next_slide(uint32_t time)
{
	if (photos == 1 && !once) { /* the only one just stays */
		slide_t = shown_t = clock_ms() + 1000;
	} else if (!photos || (once && nth >= photos)) {
		slides = 0;
		news = 2;
		bars = 1;
		bars_t = clock_ms();
	} else {
		shown = news = 0; /* what there was to say about one that is left out is not said */
		slide_t = shown_t + time - (sounding() ? 1000 : 0); /* it waits for a beat then */
		then = GO;
		mix = set.photos & 4;
		stage = mix ? FOLDER : GO;
		pass.on = 0;
		nth = mix ? nth : nth % photos + 1;
	}
}

/* Something may be due: the photo on show is complete, or there is none, or it takes very long. slide_t is the time to ask again. */
PART(LIGHT) static void slide(void)
{
	uint32_t time = seconds() * 1000, t = clock_ms();
	HERE(LIGHT);
	if (kind == PNG && !shown && !why && !is_complete()) /* perhaps it turns out that there is no room for it beside the song: nobody sees any of it then */
		return;
	if (shown) {
		uint32_t due = shown_t + (it.anim ? time : time - 3000);
		if (bars && (int32_t)(t + 50 - due) > 0) /* the title goes first */
			due = t + 50;
		if ((int32_t)(t - due) < 0)
			slide_t = due;
		else if (!is_complete())
			slide_t = t + 300;
		else
			next_slide(time);
		skipped = 0;
	} else if (why && skipped < 200 && skipped < photos) {
		skipped++;
		next_slide(time);
	} else if (why || !(is_complete() || it.anim) || ((beat() || t - slide_t > 2000) && !cross())) {
		news = 2;
	}
}

/* ---------- the wallpaper ---------- */

/* What style.c shows behind Home, More and Settings: a BMP file as large as the display. Somebody may have put one there from a computer. That is kept,
 * and is back when the photo is not wanted there any more */
static const char wall_new[] CONST(LIGHT) = WALL_NEW;
static char wall_dir[] DATA(LIGHT) = "1:/Style";

/* This photo is to cover all of the display, and is read once more for that. It stands upright, as Home does, however the player is held: only if
 * somebody has turned it by hand it lies like that */
ALSO(LIGHT) static void cover_all(void)
{
	if (!(by_hand & 1))
		lies_as(it.held);
	int wide = spot[1] == 1 || spot[1] == -1, most[2] = { wide ? LCD_W : LCD_H, wide ? LCD_H : LCD_W }, size[2];
	int k = it.w * most[1] > it.h * most[0]; /* it fills this side exactly, and is cut off at the other one */
	size[k] = most[k];
	size[!k] = (k ? it.w : it.h) * most[k] / (k ? it.h : it.w);
	come_back();
	drop_all();
	if (!is_whole(&now) || !is_full(&now)) /* it was still being made: that begins anew, too */
		now.n = was.n = cut.n = cut.by = 0;
	for (nearer = 1; (size[0] | size[1]) >> nearer > ACROSS; nearer++)
		;
	spot[0] = 0;
	for (int i = 0; i < 2; i++) {
		view.all[i] = (uint16_t)size[i];
		view.size[i] = (uint8_t)most[i];
		view.begin[i] = (int16_t)((size[i] - most[i]) / 2);
		if (spot[1 + i] < 0)
			spot[0] -= spot[1 + i] * (most[i] - 1);
	}
	settled = bars = 0;
	news = 2;
	open_file();
	start_over();
}

/* How much light it may keep, of 256, so that words can be read on it: two thirds, and less if a sixteenth of it would still be brighter than a middle
 * gray then. A theme of the listener's own may have dark words: light and dark change places for that (flip) */
ALSO(LIGHT) static int light_left(int flip)
{
	uint16_t bright[32] = { 0 };
	int some = 0, most = 31, at = now.at, k;
	for (int i = 0; i < now.n; i++, at = behind(at)) {
		int16_t co[64];
		in_at = (uint32_t)at * 8 + 8;
		unpack(co, now.level);
		bright[clamp((co[0] >> 7) + 16, 31) ^ (flip & 31)]++; /* its mean */
		wdt_feed();
	}
	while (most && (some += bright[most]) * 16 < now.n)
		most--;
	k = 256 * 11 / (most + 1);
	return k < 166 ? k : 166;
}

/* It is written as it gets darker on the display. As such a file begins with the lowest row, that goes from the bottom to the top. The strip has room
 * for eight rows, and for the same in the file: six sectors. 1 = it is there */
ALSO(LIGHT) static int write_wall(FIL *f)
{
	static const uint8_t file_head[54] CONST(LIGHT) = { 'B', 'M', 0, 0xf2, [11] = 2, [14] = 40, [18] = LCD_W, [22] = LCD_H, [26] = 1, [28] = 24, [35] = 0xf0 };
	static const uint8_t dither[4][4] CONST(LIGHT) = { /* see dotted() */
		{ 8, 136, 40, 168 }, { 200, 72, 232, 104 }, { 56, 184, 24, 152 }, { 248, 120, 216, 88 }
	};
	int flip = on_paper() ? 0xffff : 0, k = light_left(flip);
	uint8_t *from = (uint8_t *)strip;
	uint32_t id = wall_of();
	UINT size = 512, n;
	memset(strip, 0, size);
	memcpy(from, file_head, sizeof(file_head));
	memcpy(from + 6, &id, 4); /* nobody else uses these: so the options know which photo it is */
	for (int y = LCD_H;;) {
		if (f_write(f, from, size, &n) != FR_OK || n < size)
			return 0;
		player_fill();
		if (!y)
			return 1;
		y -= 8;
		g_strip(0, LCD_W, y, 8);
		find_sight();
		show(&now);
		from = (uint8_t *)(strip + 8 * LCD_W);
		size = 8 * 3 * LCD_W;
		uint8_t *to = from;
		for (int i = 0; i < 8 * LCD_W; i++) {
			uint16_t *p = &strip[(7 - i / LCD_W) * LCD_W + i % LCD_W], c = (uint16_t)(*p ^ flip);
			int d = dither[~(i / LCD_W) & 3][i & 3], red = ((c >> 11) * k + d) >> 8, green = ((c >> 5 & 63) * k + d) >> 8, blue = ((c & 31) * k + d) >> 8;
			c = (uint16_t)((red << 11 | green << 5 | blue) ^ flip);
			*p = c;
			*to++ = (uint8_t)(c << 3);
			*to++ = (uint8_t)(c >> 5 << 2);
			*to++ = (uint8_t)(c >> 11 << 3);
		}
		lcd_blit(0, y, LCD_W, 8, strip);
	}
}

/* The photo that covers all of the display is complete: it goes to a file of its own, and that becomes the wallpaper. Or it is not to be that any more */
ALSO(LIGHT) static void change_wall(void)
{
	FIL f;
	int store = can_write(CARD) ? CARD : OWN, whole = 0;
	have_wall = 0; /* nobody reads the file that goes */
	if (!walls) {
		f_mkdir(wall_dir + PATH_ON(store)); /* it may be there */
		player_fill();
		if (f_open(&f, wall_new + PATH_ON(store), FA_WRITE | FA_CREATE_ALWAYS) == FR_OK) {
			whole = write_wall(&f);
			whole &= f_close(&f) == FR_OK;
		}
		player_fill();
		if (!whole)
			f_unlink(wall_new + PATH_ON(store));
	}
	walled = walls ? 0 : 2;
	if ((walls || whole) && settings_code()) { /* which comes to where the last rows were made */
		if (walls)
			style_drop_wall(store);
		else if (style_take_wall(store))
			walled = 1;
		sim_strip("NOCKEEPSCOD");
	}
	player_fill();
	style_own_wall();
	lost = menu = 1;
	news = walls = 2; /* the options are there again, and beneath them the photo as it was */
	nearer = 0;
	stage = GO;
}

/* Option "Wallpaper": the photo covers the display first, and once it is complete (ahead() in photo_menu.h) it goes to the file */
PART(LIGHT) static void light_work(void)
{
	HERE(LIGHT);
	if (stage == FILL && walls == 1)
		cover_all();
	else
		change_wall();
}
