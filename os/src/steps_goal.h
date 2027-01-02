/* What can be chosen, for stepsapp.c, and the recording of the motion itself. */

#define INCHES(cm) (((uint32_t)(cm) * 200 / 254 + 1) / 2)

/* After the result of the very first walk, once: the height, as large as the goal in its ring. Its marks are none of the figures: 5'11" */
ALSO(GOAL) static void scene_height(void)
{
	const int mid = 68; /* of the figures, in the middle between the title and the last line */
	char s[TR_ROOM], *to = s;
	uint32_t cm = steps.wish.height, h = INCHES(cm);
	ui_status(OWN(GOAL, "Your height"), T->dim);
	if (steps.wish.bits & MILES) {
		int two = h % 12 > 9, x = 64 - (48 + 19 * two) / 2;
		for (int i = 0; i < 3; i++) {
			int at = x + (i ? 35 + 19 * two + 5 * i : 17);
			g_lit(at, mid - 15, 3, 8, 1, T->accent, 1);
			g_rrect(at, mid - 15, 3, 8, 1, T->text);
		}
		num_str(s, h / 12);
		neon_figures(s, x + 7, mid, 28, 99, T->text, 5);
		num_str(s, h % 12);
		neon_figures(s, x + 30 + 9 * two, mid, 28, 99, T->text, 5);
	} else {
		num_str(s, cm);
		neon_figures(s, 64, mid, 34, 99, T->text, 5);
		for (const char *p = tr(OWN(GOAL, "_ cm")); *p; p++) /* the unit alone */
			if (*p != '_' && *p != ' ')
				*to++ = *p;
		*to = 0;
		text(64, mid + 24, s, T->dim);
	}
	ui_button(5, mid - 8, &k_menu, 0);
	ui_button(106, mid - 8, &k_vol, 0);
	for (int k = 0; k < 4; k++) { /* up and down */
		g_rect(13 - k, mid - 16 + k, 2 * k + 1, 1, T->accent);
		g_rect(114 - k, mid + 16 - k, 2 * k + 1, 1, T->accent);
	}
	ui_button(0, KEY_Y, &k_play, "Done");
}

PART(GOAL) static void scene_goal(void)
{
	HERE(GOAL);
	if (edit == ASKED) {
		scene_height();
		return;
	}
	static const char rows[][9] CONST(GOAL) = { "Goal", "Height", "Weight", "Units", "Counting" };
	char s[TR_ROOM], num[16];
	int miles = steps.wish.bits & MILES, off = steps.wish.bits & OFF;
	uint32_t h = INCHES(steps.wish.height);
	ui_status(rows[0], T->dim);
	ui_mark(ROW_Y0 + row * ROW_H - glide);
	for (int i = 0; i < ROWS_ALL; i++) {
		int y = ROW_Y0 + i * ROW_H, sel = i == row;
		const char *value = s;
		if (i == COUNTING)
			value = off ? OWN(GOAL, "Off") : OWN(GOAL, "On");
		else if (i == AIM)
			count_str(s, steps.wish.goal >> 8);
		else if (i == HEIGHT && miles)
			strcpy(put_num(strcpy(put_num(s, h / 12), "'") + 1, h % 12), "\"");
		else if (i == HEIGHT)
			tr_num(s, OWN(GOAL, "_ cm"), steps.wish.height);
		else if (i == WEIGHT)
			tr_num(s, miles ? OWN(GOAL, "_ lb") : OWN(GOAL, "_ kg"), miles ? (steps.wish.weight * 2205u + 500) / 1000 : steps.wish.weight);
		else
			value = unit();
		ui_row(y, 0, rows[i], sel && edit ? "" : value, sel);
		if (sel && edit) {
			ui_ways = 2;
			g_text(&f_body, 111 - g_width(&f_body, value), y + 2, value, T->sel_text);
			for (int k = 0; k < 3; k++) { /* up and down */
				g_rect(116 - k, y + 6 + k, 2 * k + 1, 1, T->sel_text);
				g_rect(116 - k, y + 15 - k, 2 * k + 1, 1, T->sel_text);
			}
		}
	}
	const char *what = s;
	if (row == COUNTING)
		what = off ? OWN(GOAL, "Nothing is counted") : OWN(GOAL, "All day, in a pocket");
	else if (row == AIM && habit.usual)
		tr_put(s, OWN(GOAL, "You walk _ a day"), count_str(num, habit.usual));
	else if (row == AIM)
		what = OWN(GOAL, "steps every day");
	else if (row == HEIGHT)
		tr_num(s, miles ? OWN(GOAL, "A step: _ inches") : OWN(GOAL, "A step: _ cm"), (uint32_t)(steps.wish.height * 0.415f / (miles ? 2.54f : 1) + 0.5f));
	else if (row == WEIGHT)
		what = OWN(GOAL, "for the kcal");
	else
		what = miles ? OWN(GOAL, "Miles, feet, pounds") : OWN(GOAL, "km, cm and kg");
	text(64, KEY_Y + 1, what, T->dim);
}

static uint8_t within(int v, int least, int most) { return (uint8_t)(v < least ? least : v > most ? most : v); }

PART(GOAL) static int list_key(int k)
{
	HERE(GOAL);
	int up = k == KEY_MENU ? 1 : -1;
	struct wish *w = &steps.wish;
	if (k == KEY_BACK && !edit)
		return 0;
	if (!edit && (k == KEY_NEXT || k == KEY_PREV))
		return NOT_MINE;
	w->bits |= CHOSEN;
	if (k == KEY_PLAY || k == KEY_BACK) { /* the value is right */
		int asked = edit == ASKED;
		if (row == COUNTING)
			w->bits ^= OFF;
		else if (row == UNITS)
			w->bits ^= MILES;
		else if (row != AIM)
			edit = !edit;
		else
			was_goal = w->goal, setting = 1, back = 0, to = TODAY;
		if (!edit)
			unsaved |= CHOICE;
		if (!edit && row == HEIGHT) { /* the walk that is still to be seen gets another distance by that */
			w->bits |= TALL;
			unsaved |= w->bits & WALK_OVER ? WALKED : 0;
		}
		if (asked)
			row = AIM, to = WALK;
	} else if (!edit && (k == KEY_MENU || k == KEY_DOWN)) {
		int was = row;
		row = (uint8_t)((row + ROWS_ALL - up) % ROWS_ALL);
		glide = (row - was) * 15;
		glide = glide < -15 || glide > 15 ? 0 : glide;
	} else if (row == HEIGHT) {
		up = k == KEY_MENU || k == KEY_NEXT ? 1 : -1;
		w->height = within(w->bits & MILES ? ((int)INCHES(w->height) + up) * 254 / 100 : w->height + up, CM_LEAST, CM_MOST);
	} else {
		up = k == KEY_MENU || k == KEY_NEXT ? 1 : -1;
		w->weight = within(w->weight + up, KG_LEAST, KG_MOST);
	}
	seal();
	return 1;
}

PART(GOAL) static void goal_moves(int gone)
{
	HERE(GOAL);
	if (!glide)
		return;
	int y = ROW_Y0 + row * ROW_H - (glide > 0 ? glide : 0);
	glide = glide * 14 / (gone + 14);
	app_draw(y - GLOW, ROW_H + 15 + 2 * GLOW);
}

/* ---------- the motion itself, for whoever improves the counting ---------- */

/* What the counter sees whenever it looks: x, y, z, and when. That begins with KEY_FWD, which no button gives here but a list of them
 * does (trial.h), and goes on for two minutes. tools/player.py finds it in memory afterwards, by its name. It lies in what is left of the
 * room for variables, and where the player's own sounds are made. They are silent after such a list; if something sounds all the same, it
 * begins again. So nothing that lies there may say where the next look is written. */
#define FIRST ((SHARED_BUF - 32) / sizeof(struct look))
#define ALL   (FIRST + MORE)
struct tape {
	char name[16];
	uint32_t n, first; /* so many there are (in_it), and so many of them here at most.. */
	uint32_t steps;    /* 256ths, counted meanwhile */
	uint32_t more;     /* ..the others there */
	struct look at[FIRST];
};
#define TAPE ((struct tape *)(void *)shared_buf)
#define PLACE_IS_FREE (!playing && radio_state == RADIO_OFF && chime_n < 0) /* a song that is paused has its sound there, too */
static uint32_t taken; /* the last look that is in it: pace.next then */
static uint32_t in_it; /* so many are */

ALSO(GOAL) static int sounded_over(void) { return strcmp(TAPE->name, OWN(GOAL, "Nocturne motion")); }

PART(GOAL) static void take(void)
{
	if (pace.next == taken || in_it == ALL || !PLACE_IS_FREE || sounded_over())
		return;
	taken = pace.next;
	*(in_it < FIRST ? &TAPE->at[in_it] : &big.more[in_it - FIRST]) = (struct look){ pace.raw[0], pace.raw[1], pace.raw[2], (uint16_t)clock_ms() };
	TAPE->n = ++in_it;
	TAPE->steps = steps.today.steps - now.steps;
}

PART(GOAL) static void record(void)
{
	HERE(GOAL);
	memset(TAPE, 0, sizeof(*TAPE));
	strcpy(TAPE->name, OWN(GOAL, "Nocturne motion"));
	TAPE->first = FIRST;
	TAPE->more = (uint32_t)(uintptr_t)big.more;
	in_it = 0;
	page = RECORD;
	look(); /* and not again until it ends */
	taken = pace.next;
	feed_also = take;
}

PART(GOAL) static void scene_record(void)
{
	HERE(GOAL);
	char s[24];
	ui_status(OWN(GOAL, "Motion"), T->dim);
	time_str(s, in_it / 25);
	neon_figures(s, 64, 60, 34, 116, T->text, 5);
	text(64, 100, in_it < ALL ? OWN(GOAL, "Walk with me") : OWN(GOAL, "Plug me in"), T->text);
}

PART(GOAL) static void record_moves(int gone)
{
	HERE(GOAL);
	(void)gone;
	app_awake();
	app_draw(HDR_H, LCD_H - HDR_H);
	if (sounded_over() && PLACE_IS_FREE)
		record();
	else if (in_it == ALL && usb_powered())
		power_leave(1);
}

/* ---------- a player without the sensor, or with one that does not answer ---------- */

static int runs_by; /* a headline that is too wide moves */

PART(GOAL) static void scene_none(void)
{
	HERE(GOAL);
	ui_status(OWN(GOAL, "Steps"), T->dim);
	runs_by = ui_page(60, &i_steps, OWN(GOAL, "No sensor"), OWN(GOAL, "This player can't count steps"));
}

PART(GOAL) static void none_moves(int gone)
{
	HERE(GOAL);
	(void)gone;
	if (runs_by)
		app_draw(74, 24);
}
