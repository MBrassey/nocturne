/* The month of the day on show, for stepsapp.c. One goes about in it as among tiles, and opens a day. */

struct place { int x, y, high; };
ALSO(MONTH) static struct place month_place(uint32_t date) /* where a day of its month is */
{
	uint32_t first = date - DATE_DAY(date) + 1, before = (clock_days(first) + 7 - WEEK_BEGINS) % 7;
	int all = (int)(before + (uint32_t)days_in(DATE_MONTH(date), date >> 16) + 6) / 7, at = (int)(before + DATE_DAY(date)) - 1, high = 77 / all;
	high = high > 17 ? 17 : high;
	return (struct place){ 13 + at % 7 * 17, 63 + high / 2 + at / 7 * high, high };
}

PART(MONTH) static void scene_month(void)
{
	HERE(MONTH);
	char s[TR_ROOM], num[16];
	struct sum at = shown_day();
	struct place p = month_place(at.date);
	uint32_t days = (uint32_t)days_in(DATE_MONTH(at.date), at.date >> 16), first = at.date - DATE_DAY(at.date);
	put_date(s, OWN(MONTH, "N Y"), at.date);
	for (char *p = s; g_width(&f_body, s) > (tape_on ? 81 : 93) && *p; p++) /* the radio's red point needs some, too */
		if (*p == '2' && p[1] == '0') { /* '26: a long name needs the room */
			*p = '\'';
			memmove(p + 1, p + 2, strlen(p + 1));
		}
	ui_status(s, T->dim);
	put_date(s, OWN(MONTH, "W D"), at.date);
	g_text(&f_bold, 5, 19, s, T->text);
	int room = 109 - g_width(&f_bold, s);
	tr_put(s, steps.wish.bits & MILES ? OWN(MONTH, "_ miles") : OWN(MONTH, "_ km"), part_str(num, far(way(&at))));
	g_text(&f_body, 5, 34, s, T->dim);
	grouped(s, at.steps >> 8, 0);
	int digits = (int)strlen(s), wide = (digits > 4 ? digits * 43 - 40 : digits * 43 - 11) * 17 / 64;
	wide = wide > room ? room : wide;
	neon_figures(s, 121 - wide / 2, 34, 17, wide + 1, T->text, 4);
	for (int i = 0; i < 7; i++)
		text(13 + i * 17, 48, put_initial(s, (i + WEEK_BEGINS) % 7), T->dim);
	ui_light(p.x - 9 + slide_x, p.y - p.high / 2 - 1 + slide_y, 18, p.high + 1);
	for (uint32_t i = 1; i <= days; i++) {
		struct sum d = day_at(first + i);
		p = month_place(first + i);
		if (d.date <= now.date)
			bead(p.x, p.y, p.high > 14 ? 6 : 5, &d, d.date == at.date);
		else
			g_rrect(p.x - 2, p.y - 2, 4, 4, 2, T->surface);
	}
	ui_button(0, KEY_Y, &k_play, OWN(MONTH, "Open"));
}

PART(MONTH) static int month_key(int k)
{
	HERE(MONTH);
	if (k == KEY_BACK)
		back = was_back;
	if (k == KEY_PLAY || k == KEY_BACK) {
		to = TODAY;
		return 1;
	}
	uint32_t from = date_of(back);
	struct place a = month_place(from);
	go(k == KEY_NEXT ? 1 : k == KEY_PREV ? -1 : k == KEY_DOWN ? 7 : -7);
	uint32_t date = date_of(back);
	struct place b = month_place(date);
	int same = date >> 8 == from >> 8;
	slide_x = same ? a.x - b.x : 0;
	slide_y = same ? a.y - b.y : 0;
	return 1;
}

PART(MONTH) static void month_moves(int gone)
{
	HERE(MONTH);
	static uint32_t said;
	if (now.steps != said && date_of(back) >> 8 == now.date >> 8) /* somebody walks */
		app_draw(0, LCD_H);
	said = now.steps;
	if (slide_x | slide_y) { /* the light goes to the day that was chosen */
		struct place p = month_place(date_of(back));
		int top = p.y - p.high / 2 - 1 + (slide_y < 0 ? slide_y : 0), end = p.y + p.high / 2 + 1 + (slide_y > 0 ? slide_y : 0);
		slide_x = slide_x * 24 / (gone + 24);
		slide_y = slide_y * 24 / (gone + 24);
		app_draw(top - GLOW, end - top + 2 * GLOW);
	}
	if (lies_anew())
		app_draw(60, 80);
}
