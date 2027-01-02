/* Photos: what a PNG file has, and where there is memory to unpack it (photo_png.h). A photo on show has none left over: all of that is borrowed, for
 * one pass, from the decoder of the song. A song that plays leaves some of its own free (spare() in codec.h), and in silence there is plenty.
 * Whatever begins to sound takes it back without asking: then png_work() comes here once more. For the few photos that do not fit beside a song,
 * Play lets that wait. This part also has what is needed only once, or rarely: the beginning, and the page about a photo that cannot be shown. */

/* ---------- what the file has ---------- */

/* One piece of it. The first one says how large the picture is, and behind the last one it begins. */
ALSO(ROOM) static void chunk(void)
{
	WITH_PNG
	int first = !png.data, r = png_piece((uint32_t)f_size(&file));
	if (failed)
		return;
	if (r < 0) {
		fail(r == -1 ? DAMAGED : UNKNOWN);
	} else if (r) {
		stage = READY;
	} else if (first) {
		full_w = (uint16_t)png.wide;
		full_h = (uint16_t)png.high;
		if (png.wide > 32767 || png.high > 65535 || 0x18000000 / png.high < (png.wide * png.bits + 7) / 8 + 1) /* 400 MB take almost a minute */
			fail(LARGE);
	}
}

/* ---------- where there is memory ---------- */

/* So many bytes in a row, from the smallest piece that has them; 0 = there is none. The list ends with one that is nowhere. */
ALSO(ROOM) static void *piece_of(struct spare *s, uint32_t n)
{
	struct spare *best = 0;
	for (; s->at; s++)
		if (s->bytes >= n && (!best || s->bytes < best->bytes))
			best = s;
	if (!best)
		return 0;
	best->at += n;
	best->bytes -= n;
	return best->at - n;
}

/* So many slabs are left */
ALSO(ROOM) static uint32_t slabs(const struct spare *s)
{
	uint32_t n = 0;
	for (; s->at; s++)
		n += s->bytes / SLAB;
	return n;
}

/* Memory for a pass over the file, which begins then. The largest things first, and all that is left keeps what has been unpacked. */
ALSO(ROOM) static void plan(void)
{
	WITH_PNG
	struct spare s[SPARE_MOST + 3];
	uint32_t line, all, need, n;
	if ((hushed && song_file.obj.fs && clock_ms() - load_t < 3000) || chime_n >= 0) /* in a moment there will be silence */
		return;
	all_spare(s)->at = 0;
	for (struct spare *p = s; p->at; p++) {
		uint32_t odd = -(uint32_t)(size_t)p->at & 3;
		p->at += odd;
		p->bytes = p->bytes > odd + 4 ? (p->bytes - odd - 4) & ~3u : 0; /* unfilter() reads up to 3 bytes behind a slab */
	}
	all = png_measure();
	line = png.raw >> png.half;
	need = all < WINDOW ? all : WINDOW;
	png.row = piece_of(s, line + 12);
	png.fast = piece_of(s, 2 << NEAR);
	ours.sum = piece_of(s, now.w * 12u);
	png.colour = png_numbers() ? piece_of(s, 1024) : 0;
	png.t = (struct tables *)(void *)heap;
	png.way.in = in;
	png.way.length = heap + sizeof(struct tables);
	png.ahead.length = png.way.length + LENGTHS;
	png.thin = slabs(s) * SLAB < need;
	ours.rows = 0;
	if (png.thin) {
		png.mark = piece_of(s, MARKS * 4);
		png.ahead.in = piece_of(s, SLAB);
	}
	if (png.thin ? ours.begun > 1 : slabs(s) * SLAB >= need + now.w * 32u + SLAB) /* else the strip has to do */
		ours.rows = piece_of(s, now.w * 32u);
	n = slabs(s);
	n = n < SLABS ? n : SLABS;
	if (!png.row || !png.fast || !ours.sum || (png_numbers() && !png.colour) || (png.thin && (!png.mark || !png.ahead.in || n * SLAB <= ours.full))) {
		fail((song_file.obj.fs || tape_on) && line < CODEC_PLACE - 40 ? SONG : LARGE); /* a longer row never has room */
		return;
	}
	png.store = n * SLAB;
	for (struct spare *p = s; n; p++)
		for (; n && p->bytes >= SLAB; p->bytes -= SLAB, p->at += SLAB)
			png.slab[--n] = p->at;
	uint16_t c = g_mix(T->bg2, T->surface, 8);
	ours.ground = (uint32_t)(c >> 11) * 255 / 31 | (uint32_t)(c >> 5 & 63) * 255 / 63 << 8 | (uint32_t)(c & 31) * 255 / 31 << 16;
	png_colours(ours.ground);
	png.row += 4;
	png_rows();
	memset(ours.sum, 0, now.w * 12u);
	ours.step = (png.across << 16) / now.tw;
	ours.top = 0;
	ours.with = around_it();
	song.failed = SIGN;
	unit += unit < 0;
	fresh = 1;
	lost = again = 0;
	stage = WORK;
}

PART(ROOM) static void room_work(void)
{
	HERE(ROOM);
	if (cut.by)
		trim();
	else if (stage == CHUNKS)
		chunk();
	else
		plan();
}

/* The storage did not answer: what was being made of the file begins again. */
PART(ROOM) static void once_more(void)
{
	HERE(ROOM);
	if (!stage || stage > CHUNKS) { /* a button was quicker: that file is not wanted any more */
		failed = 0;
		return;
	}
	again = lost = 1;
	if (stage != WORK && stage != SKIP) /* it was in the middle of something: nothing of that counts */
		start_over();
	open_file();
}

/* ---------- once, or rarely ---------- */

#define PHOTO_OPEN 0x54 /* app_page: an alarm came while a photo was on show, and it is there again. Files (files.h) has no such page */

/* From Files it is one photo, and app_next says that Files follows. Otherwise it is all that there are in the folder on show, or, at the top, in
 * all places for photos. */
PART(ROOM) static void first_of_all(void)
{
	HERE(ROOM);
	kept_at = POOL;
	bars = shown = 1;
	bars_t = clock_ms();
	seen = store_rev;
	stage = FOLDER;
	then = GO;
	lie = (uint8_t)turned_begin(UPRIGHT, 0);
	if (!app_next) {
		merged = !*cwd;
		many = app_page != PHOTO_OPEN;
		app_page = 0;
	}
}

/* Play, on the page about a photo that does not fit beside the song: that waits, as for a film, and goes on when another photo is on show. */
PART(ROOM) static int song_waits(void)
{
	HERE(ROOM);
	if (!tape_on) {
		cut_song = np_paused;
		hushed = still = 1;
		app_song(0);
		why = tries = 0;
		news = 2;
		bars = 1;
		bars_t = load_t = clock_ms();
		come_back(); /* the one beside it was being made meanwhile */
		now.n = 0;
		start_over();
		open_file();
	}
	return 1;
}

/* The photo that needed its memory is not on show any more. */
PART(ROOM) static void song_back(void)
{
	HERE(ROOM);
	if (cut_song || ringing) /* it stood still, or there is an alarm: whoever likes to goes on with it at Home (app.h) */
		cut_song = 1;
	else if (!song_file.obj.fs)
		app_song(1);
	if (hushed > 1)
		key_inject = KEY_BACK;
	hushed = 0;
}

/* The program ends. */
PART(ROOM) static void the_end(void)
{
	HERE(ROOM);
	close();
	turned_end();
	if (hushed)
		song_back();
	if (ringing && !many && !app_next)
		app_page = PHOTO_OPEN;
}

/* It cannot be shown. */
PART(ROOM) static void why_scene(void)
{
	static const char page[][2][18] CONST(ROOM) = { { "Damaged photo", "Copy it once more" }, { "Unusual JPEG", "Save it once more" },
		{ "For printing", "Save it as RGB" }, { "Rare kind of file", "Save it as JPEG" }, { "Can't read it", "Open it once more" },
		{ "Too large", "Save it smaller" } };
	static const char no_room[] CONST(ROOM) = "No room for it", song_has_it[] CONST(ROOM) = "The song has to wait while you look at it",
		tape_has_it[] CONST(ROOM) = "Not while something is recorded", open_it[] CONST(ROOM) = "Open", of[][7] CONST(ROOM) = { "_ of _", "_/_" };
	char b[NAME];
	HERE(ROOM);
	pretty_name(b, sizeof(b), file_name);
	ui_status(b, T->text);
	if (why == SONG) {
		ui_page(50, &i_photo, no_room, tape_on ? tape_has_it : song_has_it);
		if (!tape_on)
			ui_button(0, KEY_Y, &k_play, open_it);
		return;
	}
	ui_page(50, &i_photo, page[(why - 1) % REASONS][0], page[(why - 1) % REASONS][1]);
	if (photos > 0) {
		tr_num(b, of[photos > 999], (uint32_t)nth);
		tr_num(b, b, (uint32_t)photos);
		FIT(&f_body, b, 72);
		g_text(&f_body, 6, KEY_Y + 1, b, T->text);
	}
	ui_button(80, KEY_Y, slides ? &k_pause : &k_play, 0);
	ui_button(106, KEY_Y, &k_menu, 0);
}
