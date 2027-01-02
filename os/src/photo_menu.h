/* Photos: the options and the page about a photo that cannot be shown; and what is not in a hurry: the folder and which photos are in it, small
 * pictures of those beside the one on show. */

/* ---------- the folder ---------- */

/* It is read once from its beginning to its end. That gives how many photos there are, the number of one of them, and where the
 * entries of those next to it are. Its name is at the beginning of the heap meanwhile (another one may be chosen before all is read), and then
 * come names, each behind its place: that one and those after it in one half, those before it in the other, the closest first. What has no room
 * there is farther away than all the others. */
#define MIDDLE 256
#define HALF   ((HEAP - MIDDLE) / 2)
static struct { uint16_t all, before, used[2], last[2]; uint8_t on, full[2]; int8_t place; } pass; /* on: 2 = it only looks for number `want`;
	* 4 = that is found, and the next one is about those around it; place: which of the places for photos, if there are several */
static uint8_t mix;   /* the next one is to be any other one: */
static int want;      /* it is at this place of the folder, */
static int slot;      /* and the one on show at this one */
static int8_t moves;  /* so many photos further on, as soon as they are counted */

ALSO(MENU) static int item(const char *p) { return (int)strlen(p + 4) + 5; }

/* The entry in fno begins at `at`. side: 0 = it is the middle one or comes after it, 1 = before it */
ALSO(MENU) static void put_name(int side, uint32_t at)
{
	char *list = (char *)heap + MIDDLE + side * HALF;
	int n = (int)strlen(fno.fname) + 5, used = pass.used[side], last = pass.last[side], to = 0, end;
	if (pass.full[side] && (name_cmp(list + last + 4, fno.fname) < 0) != side)
		return;
	for (last = 0; to < used && (name_cmp(list + to + 4, fno.fname) < 0) != side; to += item(list + to))
		last = to;
	end = to;
	if (to + n <= HALF) {
		last = to;
		for (; end < used && end + item(list + end) + n <= HALF; end += item(list + end))
			last = end + n;
		memmove(list + to + n, list + to, (size_t)(end - to));
		memcpy(list + to, &at, 4);
		strcpy(list + to + 4, fno.fname);
		pass.full[side] |= end < used;
		end += n;
	} else {
		pass.full[side] = 1;
	}
	pass.used[side] = (uint16_t)end;
	pass.last[side] = (uint16_t)last;
}

/* A mixed order, as for songs. The file at that place is next. */
__attribute__((flatten)) ALSO(MENU) static int shuffled(void)
{
	static struct round order;
	if (fresh_round)
		order.n = 0;
	fresh_round = 0;
	return (int)round_step(&order, cycles() | 1, (uint32_t)photos, (uint32_t)slot, 1, 1);
}

/* All of it is known. */
ALSO(MENU) static void looked_through(void)
{
	places = 0;
	for (int side = 1; side >= 0; side--) { /* the closest ones: at most so many of them */
		int n = 0, most = side ? WHERE / 2 : WHERE - places;
		for (int at = 0; at < pass.used[side] && n < most; at += item((char *)heap + MIDDLE + side * HALF + at), n++) {
			if (side)
				memmove(where + 1, where, (size_t)n * 4);
			memcpy(side ? where : where + places + n, heap + MIDDLE + side * HALF + at, 4);
		}
		if (side)
			first = (uint16_t)(pass.before - n);
		places = (uint16_t)(places + n);
	}
	photos = pass.all;
	if (!nth) {
		nth = pass.before < photos ? pass.before + 1 : 1;
		news |= bars;
	}
	if (photos < 2 && many) { /* one of them has the whole display at once */
		many = 0;
		bars = 1;
		then = GO;
	}
	if (nth > photos)
		nth = photos;
	middle = (uint16_t)(pass.before + 1);
	if (moves && photos) {
		nth = ((nth - 1 + moves) % photos + photos) % photos + 1;
		then = GO;
	}
	moves = 0;
	if (!photos) {
		fail(SILENT);
	} else if (then == HEAD) { /* the heap has nothing of that file any more */
		open_file();
		start_over();
	} else {
		stage = then;
	}
}

/* Which one is to be in the middle? The one on show, if its name is known. Otherwise what is close to photo number nth: the last name of all, the
 * first, or one that is known. If they all are far away, what is at this place of the folder (2 = that is to be looked for): most files lie there in
 * the order of their names. */
ALSO(MENU) static int aim(void)
{
	static const char last[] CONST(MENU) = "\xf4\x8f\xbf\xbf";
	static int tried;
	int edge = nth <= first ? first + 1 : first + places, far_off = nth < edge ? edge - nth : nth - edge;
	const char *name = file_name;
	if (photos && nth && (nth <= first || nth > first + places)) {
		name = fno.fname;
		if (!places || nth - 1 < far_off || photos - nth < far_off) {
			name = photos - nth < nth - 1 ? last : last + 4;
			far_off = photos - nth < nth - 1 ? photos - nth : nth - 1;
		} else if (!entry_of(edge)) {
			name = last + 4;
		}
		if (far_off > 2 * WHERE && tried != nth) {
			tried = nth;
			want = nth - 1;
			return 2;
		}
	}
	strcpy((char *)heap, name);
	return 1;
}

/* The next place where photos are; 0 = that was the last one */
ALSO(MENU) static int next_place(void)
{
	while (++pass.place < (merged ? SOURCES : 1))
		if (HAS(store_of(dir_of((uint32_t)pass.place))) && f_opendir(&folder, dir_of((uint32_t)pass.place)) == FR_OK)
			return 1;
	return 0;
}

/* The one that was on show last is chosen, if it is one of these. */
ALSO(MENU) static void choose_last(void)
{
	int s = merged ? SOURCES : 1;
	while (s-- && !same_name(merged ? source(PHOTOS, s) : cwd, file_dir))
		;
	if (s < 0) {
		strcpy(file_dir, merged ? source(PHOTOS, 0) : cwd);
		*file_name = 0;
	}
}

/* All of them are to be looked at, from the first one on. */
ALSO(MENU) static void look_begins(void)
{
	int on = 1;
	clear_heap();
	away = 1;
	if (many && !nth)
		choose_last();
	if (!pass.on)
		on = mix ? 2 : aim();
	memset(&pass, 0, sizeof(pass));
	pass.on = (uint8_t)on;
	if (mix)
		want = shuffled();
	pass.place = -1;
	if (!next_place())
		memset(&folder, 0, sizeof(folder));
}

/* Number `want` is found: now those around it */
ALSO(MENU) static void look_around(void)
{
	strcpy((char *)heap, fno.fname);
	if (mix) {
		strcpy(file_name, fno.fname);
		if (merged)
			strcpy(file_dir, dir_of((uint32_t)pass.place));
		nth = mix = 0;
	}
	pass.on = 4;
}

/* Some entries further */
ALSO(MENU) static void look_through(void)
{
	uint32_t t0 = cycles();
	if (!pass.on || pass.on == 4)
		look_begins();
	do {
		uint32_t at = folder.dptr;
		if (!next_entry(&folder, PHOTOS)) {
			int again = disk_status((BYTE)store_of(dir_of((uint32_t)pass.place))) & STA_NOINIT && ++tries < 4; /* that was not the end: it did not answer */
			if (!again && next_place())
				continue;
			if (!again && pass.on == 1)
				looked_through();
			mix &= again;
			pass.on = 0;
			return;
		}
		if (fno.fattrib & AM_DIR)
			continue;
		if (pass.on == 2) {
			if (pass.all++ != want)
				continue;
			look_around();
			return;
		}
		int c = name_cmp(fno.fname, (char *)heap);
		slot = c ? slot : pass.all;
		pass.all++;
		pass.before += c < 0;
		put_name(c < 0, at | (uint32_t)pass.place);
	} while (cycles() - t0 < SLICE);
}

/* A card went in or out while the photos of all places are shown as one folder: which are there now? A photo is complete before that is asked. */
PART(MENU) static void count_again(void)
{
	HERE(MENU);
	seen = store_rev;
	if (!merged)
		return;
	then = many ? LAY : it.anim && !why ? HEAD : DONE; /* a GIF needs the memory for names, and begins again */
	come_back();
	drop_all();
	memset(noted, 0, sizeof(noted));
	stage = FOLDER;
	nth = pass.on = settled = failed = 0;
	laid = 0xffff;
	it.w = many ? 0 : it.w;
}

/* At the start: what is drawn first is right already, if the folder is not very large. */
PART(MENU) static void first_pass(void)
{
	uint32_t t = clock_ms();
	HERE(MENU);
	nx = ny = walled = 3;
	if (many) {
		then = LAY;
		bars = 0;
	}
	while (stage == FOLDER && clock_ms() - t < 80) {
		look_through();
		wdt_feed();
	}
}

/* ---------- small pictures ---------- */

/* The one that was made goes to the others, or a note that there is none to be had. The photo on show is `now` again. grid: there is none */
static ALWAYS void keep(int grid)
{
	struct small *s = kept;
	int n = now.w && is_whole(&now) && is_full(&now) ? now.end - now.at : 0, at = now.at;
	while (s->nth && s < kept + (grid ? KEPT : BESIDE) - 1)
		s++;
	if (grid || at < POOL) {
		at = kept_at - n;
		memmove(pool + at, pool + now.at, (size_t)n);
		kept_at = (uint16_t)at;
	}
	*s = (struct small){ aside, (uint16_t)at, (uint16_t)(at + n), (uint8_t)now.tw, (uint8_t)now.th, now.level,
		aside == nth && !grid ? it : (struct about){ full_w, full_h, day, exif_o, (uint8_t)is_gif() } };
	come_back();
	failed = tries = 0;
	stage = DONE;
}

/* The photo is complete: small pictures are made of the one after it in the direction in which one goes on, of the one before, and of itself, for
 * when one goes on. */
ALSO(MENU) static void ahead(void)
{
	settled = 1;
	if (walls == 1 && nearer && !why && view.w + view.h >= LCD_W + LCD_H) /* it still covers the display: a button may have changed that */
		stage = SAVE;
	else
		by_hand &= 1;
	walls = 0;
	if (it.anim || photos < 2 || nearer)
		return;
	for (int i = 1; i < 4; i++) {
		int n = beside(i % 3);
		uint32_t at = (uint32_t)(n - 1 - first);
		if (find(n) || (i == 3 && !now.n)) /* there, or it cannot be shown */
			continue;
		if (i < 3 && at >= places) {
			if (n != nth + 1 && n != nth - 1) /* at the other end of a large folder */
				continue;
			stage = FOLDER;
			then = settled = 0;
			return;
		}
		for (struct small *s = kept; s < kept + BESIDE; s++) /* the one of the grid stays if there is room: one may go back there soon */
			if (s->nth && s->nth != beside(1) && s->nth != beside(2) && (s->nth != nth || kept_at < SMALL_ONES + SMALL_MOST * 2 / 3))
				drop(s);
		aside = (uint16_t)n;
		was = now;
		now.n = now.w = settled = 0;
		stage = TAKE;
		away = 1;
		if (i < 3) {
			open_file();
			start_over();
		}
		return;
	}
}

PART(MENU) static void later(void)
{
	HERE(MENU);
	if (stage == DONE)
		ahead();
	else if (stage == KEEP)
		keep(0);
	else
		look_through();
}

/* ---------- the options ---------- */

enum { CLOSER, TURN, SLIDES, SECONDS, ORDER, AS_WALL, DELETE, OPTIONS, SHOW = OPTIONS /* one of the grid */, ACTION = 2 };

#define ROWS 6 /* so many are to be seen */
static const char wall_is[] CONST(MENU) = WALL_FILE;

/* The last two are only there if something can be written. A GIF is never the wallpaper, and neither is a photo that is more than a hundred times as long
 * as wide: of its short side there would be less than a pixel (cover_all() in photo_light.h) */
ALSO(MENU) static int for_home(void) { return it.w && it.w <= it.h * 100 && it.h <= it.w * 100 && !it.anim && !why && goes_to(wall_is); }
ALSO(MENU) static int menu_rows(void) { return AS_WALL + for_home() + !!can_write(store_of(file_dir)); }
ALSO(MENU) static int option(int row) { return row + (row >= AS_WALL && !for_home()); }

/* Is it the wallpaper? */
ALSO(MENU) static void look_at_wall(void)
{
	FIL f;
	UINT n;
	uint32_t id = 0;
	const char *at = goes_to(wall_is);
	if (at && f_open(&f, at, FA_READ) == FR_OK) {
		if (f_lseek(&f, 6) != FR_OK || f_read(&f, &id, 4, &n) != FR_OK || n < 4)
			id = 0;
		f_close(&f);
	}
	walled = id == wall_of();
}

PART(MENU) static void menu_scene(void)
{
	static const char label[OPTIONS][12] CONST(MENU) = { "Zoom in", "Turn", "Slideshow", "Each photo", "Order", "Wallpaper", "Delete" };
	static const char order[3][8] CONST(MENU) = { "Repeat", "Once", "Shuffle" };
	static const struct icon *const sign[OPTIONS] CONST(MENU) = { &s_find, &s_repeat, &s_play, &s_clock, &s_order, &s_theme, &s_bin };
	static const char unit_s[] CONST(MENU) = "_ s", on[] CONST(MENU) = "On", not_saved[] CONST(MENU) = "Can't save";
	char b[NAME];
	int n = menu_rows(), from = chosen < ROWS ? 0 : chosen - ROWS + 1;
	HERE(MENU);
	if (walled > 2)
		look_at_wall();
	pretty_name(b, sizeof(b), file_name);
	ui_status(walled > 1 ? not_saved : b, walled > 1 ? T->rec : T->dim);
	ui_mark(ROW_Y0 + (chosen - from) * ROW_H);
	for (int i = from; i < n; i++) {
		int o = option(i);
		const struct icon *pic = sign[o];
		const char *v = "";
		if (o == SECONDS) {
			tr_num(b, unit_s, seconds());
			v = b;
		} else if (o == ORDER) {
			v = order[set.photos & 4 ? 2 : once];
			pic = set.photos & 4 ? &s_shuffle : pic;
		} else if (o == AS_WALL && walled == 1) {
			v = on;
		}
		ui_row(ROW_Y0 + (i - from) * ROW_H, pic, label[o], v, i == chosen);
	}
	scroll_bar(from, ROWS, n);
}

static const char cannot[] CONST(MENU) = "Can't delete it";

/* The photo is there again: a button that is down has done its work, and whether this one is the wallpaper is asked anew the next time */
ALSO(MENU) static void closed(void)
{
	menu = 0;
	walled = 3;
	keys_anew();
}

/* 0 = the program ends, more than 1 = ACTION + what is to be done: another part does it. DELETE: that did not work, cannot[] is to be said */
PART(MENU) static int menu_key(int k)
{
	int n = menu_rows(), d = k == KEY_DOWN ? 1 : k == KEY_MENU ? n - 1 : 0, what = 1;
	HERE(MENU);
	if (k == KEY_BACK || (k == KEY_PREV && chosen != SECONDS && chosen != ORDER)) {
		closed();
	} else if (d) {
		chosen = (uint8_t)((chosen + d) % n);
	} else if (k == KEY_YES) {
		closed();
		close();
		if (f_unlink(path()) != FR_OK) {
			open_file();
			what = ACTION + DELETE;
		} else if (photos < 2) {
			return 0;
		} else { /* the next one is found by the name of this one */
			come_back();
			now.n = was.n = view.w = 0;
			memset(&it, 0, sizeof(it));
			drop_all();
			photos = nth = places = pass.on = 0;
			stage = FOLDER;
			then = GO;
			shown = 1;
		}
	} else if (chosen == SECONDS) {
		set.photos = (uint8_t)((set.photos & 4) | next_value(set.photos & 3, 4));
	} else if (chosen == ORDER) {
		int o = next_value(set.photos & 4 ? 2 : once, 3);
		set.photos = (uint8_t)((set.photos & 3) | (o == 2 ? 4 : 0));
		once = o == 1;
	} else if (option(chosen) == DELETE) {
		app_ask(&i_photo, 0, 0, 0);
	} else if (chosen == AS_WALL) {
		stage = FILL;
		walls = walled == 1 ? 2 : 1;
		by_hand |= 2;
		if (walls == 1)
			closed();
		return 1;
	} else {
		closed();
		settings_save();
		return ACTION + chosen;
	}
	if (!menu) {
		settings_save();
		bars = 1; /* the name and the number again */
		bars_t = clock_ms();
	}
	news = 2;
	return what;
}
