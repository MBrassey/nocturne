/* What the two programs that find music have in common: the small one (libapp.c), with its tables in memory, and the one for large collections
 * (bigapp.c), with tables on the card. Their pages look the same: a title, up to five rows, what the last line says, and the letters of Search.
 *
 * Whoever includes this has `my` with the page that is on show (seen), its rows, what is typed and the letters that may come next, and says
 * with FINDING, still() and FULL what is still missing. */

/* rows of our own */
static const struct own { const struct icon *icon; char label[12]; } ours[] = { { &s_person, "Artists" }, { &s_disc, "Albums" }, { &s_tag, "Genres" },
	{ &s_note, "Songs" }, { &s_find, "Search" }, { 0, "Find music" }, { &s_play, "Play all" }, { &s_shuffle, "Shuffle" } };

/* A name of the song just read, for the screen. One that is not known is so in English there, whatever language is in use. */
static __attribute__((noinline)) void tell(char *to, int f, uint32_t room)
{
	const char *s = name(f);
	strncpy(to, tr(strcmp(s, unknown) ? s : unknown), room);
}

static __attribute__((noinline)) struct row *row(int i) { return &my.row[(uint32_t)i % LINES]; }

/* The row a list has to begin with, so that sel is in sight */
static int first_row(int top, int sel, int total)
{
	if (top <= sel - LINES)
		top = sel - LINES + 1;
	if (top > sel)
		top = sel;
	if (top > total - LINES)
		top = total - LINES;
	return top < 0 ? 0 : top;
}

/* a letter of folded[] */
static uint32_t far(uint32_t c) { return c < 0x5b ? c : c + 0x390 - 0x5b; }
static const char *shown(uint32_t c)
{
	static char s[4];
	s[put_utf8(s, 0, sizeof(s), far(c))] = 0;
	return s;
}

static int may(uint32_t c) { return my.can[c / 8] >> c % 8 & 1; }

/* the k-th letter that leads to something; 0 = there are not so many */
static uint32_t nth(int k)
{
	for (uint32_t c = '0'; c < 0xfb; c++)
		if (may(c) && !k--)
			return c;
	return 0;
}

/* how many come before this one */
ALSO(PAGE) static int rank(uint32_t letter)
{
	int k = 0;
	for (uint32_t c = '0'; c < letter; c++)
		k += may(c);
	return k;
}

/* For the last line: who made the song or album whose names have just been read. If the title line says that already, what else there is. */
static const char *besides(int kind)
{
	int n = tag.at[BAND] && (kind == TITLE) != tag.number[VARIOUS] ? BAND : ARTIST;
	for (; kind & 1 && n != TITLE; n = n == BAND ? ARTIST : n + 1) { /* an artist and a genre have nothing beside them */
		const char *s = name(n);
		if (strcmp(s, my.title) && strcmp(s, name(kind)) && strcmp(s, "Unknown"))
			return s;
	}
	return "";
}

/* ---------- drawing ---------- */

/* The letters to choose from: bold ones down to `low` as long as nothing else is on the page, then small ones above what was found. Returns
 * where they end. */
#define COLS (my.ntyped ? 8 : 7)
PART(PAGE) static int letters(int low)
{
	int large = !my.ntyped, all = rank(0xfb), lines = (all + COLS - 1) / COLS, most = large ? 6 : 4, up = rank(my.cur) / COLS - most + 1;
	HERE(PAGE);
	lines = lines > most ? most : lines;
	up = up < 0 ? 0 : up * COLS;
	ui_runs = 0;
	int wide = large ? 17 : 15, high = large ? (low - ROW_Y0) / (lines + !lines) : 17;
	for (int shine = 2; shine >= 0; shine--) /* the light falls on others, but not on their letters */
		for (int i = up; i < all && i < up + lines * COLS; i++) {
			uint32_t c = nth(i);
			int x = 4 + i % COLS * wide, y = ROW_Y0 + (i - up) / COLS * high + (large ? (high - 17) / 2 : 0), on = c == my.cur;
			const struct font *f = large ? &f_bold : &f_body;
			const char *s = shown(c);
			if (!shine)
				g_text(f, x + (wide - g_width(f, s)) / 2, y + large, s, on ? T->sel_text : T->text);
			else if (on)
				g_lit(x - 1 - large, y - large, wide + 2 + 2 * large, 17 + 4 * large, 11, T->sel, shine - 1);
		}
	return large ? LCD_H : ROW_Y0 + lines * high + 2;
}

/* A record in the room between a list of a few rows and the last line, if there is one */
PART(PAGE) static void record(int y, int end)
{
	/* from the edge inwards, in 96ths of it: how bright the grooves and the label are */
	static const uint8_t ring[][2] WORDS(PAGE) = { { 0, 3 }, { 9, 5 }, { 10, 3 }, { 19, 5 }, { 20, 3 }, { 30, 16 }, { 45, 3 } };
	int room = end - y, size = room > 99 ? 96 : room - 3;
	HERE(PAGE);
	for (uint32_t i = 0; i < sizeof(ring) / 2; i++) {
		int in = ring[i][0] * size / 96, d = size - 2 * in;
		g_lit((LCD_W - d) / 2, y + (room - size) / 2 + in, d, d, d, g_mix(T->bg, T->accent, ring[i][1]), 0);
	}
}

#define LAST_Y KEY_Y
static void scene(void)
{
	const struct view *v = my.seen;
	const struct row *r = row(v->sel);
	int y = ROW_Y0, lines = LINES, more = special() && part_in == PAGE + 1, own = -2 - r->is, busy = my.slow >= SLOW || FINDING;
	char b[TR_ROOM];
	style_waves();
	(v->kind == FIND || INSIDE(v) ? ui_names : ui_status)(my.title, v->kind == FIND ? T->text : T->dim);
	if (v->sel < 0) {
		y = more ? letters(busy || FULL ? LAST_Y - 2 : LCD_H - 3) : LCD_H;
		lines = (LCD_H - y) / ROW_H;
	} else if (my.total) {
		ui_mark(y + (v->sel - v->top) * ROW_H - my.glide);
	}
	for (int i = v->top; i < my.total && i < v->top + lines; i++, y += ROW_H) {
		const struct row *is = row(i);
		b[0] = 0;
		if (is->count)
			num_str(b, (uint32_t)is->count);
		ui_row(y, is->icon, is->label, b, i == v->sel);
	}
	my.runs = 0;
	if (v->sel < 0 && my.total)
		return;
	scroll_bar(v->top, LINES, my.total);
	/* What is missing is said where one would look for it: at both ends. So is how to get through a long list. */
	int end = v->sel <= own_rows(v) || v->sel == my.total - 1, far = end && my.total > 4 * LINES && !INSIDE(v);
	const char *info = busy ? still(b) : FULL && end ? "Too many to show" : v->sel < 0 ? 0
		: own == TITLE && INSIDE(v) ? "Album by album" : own >= 0 || far || !*r->more ? 0 : r->more;
	/* Of a chapter, an artist or a genre the last line has nothing to say, so a record may reach down to the edge. In the other lists it has for some
	 * of the rows: there its room is kept for all of them, or the record would jump */
	int alone = v->kind == MAIN || (!INSIDE(v) && (v->kind == ARTIST || v->kind == GENRE));
	if (more && v->sel >= 0)
		record(y, alone && !info ? LCD_H : LAST_Y);
	if (info)
		my.runs = (uint8_t)ui_middle(LAST_Y, &f_body, info, T->dim, 1);
	else if (far) {
		FIT(&f_body, "letter by letter", 92);
		ui_button(12, KEY_Y, &k_next, "letter by letter");
	}
}

/* A button while a letter is chosen: 1 = there is one more, or less, 0 = to what was found, -1 = it is about the letters on show */
PART(PAGE) static int type(int k)
{
	int all = rank(0xfb), at = rank(my.cur), to = at + (k == KEY_NEXT ? 1 : k == KEY_PREV ? -1 : k == KEY_DOWN ? COLS : -COLS);
	HERE(PAGE);
	if (k == KEY_BACK) {
		my.ntyped--;
		return 1;
	}
	if (k == KEY_PLAY) {
		if (my.ntyped < sizeof(my.typed) && my.cur)
			my.typed[my.ntyped++] = (uint8_t)my.cur;
		return 1;
	}
	if (k == KEY_DOWN && to >= all) {
		if (at / COLS == (all - 1) / COLS) /* no gliding to the rows: it would begin in the title line, which is not drawn with them */
			return my.v->sel = my.total ? 0 : -1;
		to = all - 1; /* the last row is shorter */
	}
	if (nth(to))
		my.cur = nth(to);
	return -1;
}
