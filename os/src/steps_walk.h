/* A walk of its own, for stepsapp.c: the way ahead is a road of light. Each step moves it, and what turns above its end is the next kilometer, or mile:
 * it comes nearer, and one goes through it. Afterwards it stands for the walk: the longer the way, the richer the body. */

enum { TIME_Y = 37, TIME_HIGH = 28, HIGHEST = 52, HORIZON = 63, GROUND = 105 }; /* rows: the time is above the others */

static int hurry;             /* ms from one step to the next, as smooth as the pace is to be.. */
static int hurries;           /* ..and that is on show. As the steps, it changes only when all of it is drawn */
static uint32_t passed;       /* when a kilometer was full */

/* The longer the way, the richer the body that stands for it. */
ALSO(WALK) static int trophy(int full)
{
	static const uint8_t from[] CONST(WALK) = { 1, 2, 3, 5, 8, 12 };
	int i = 0;
	while (i < 6 && full >= from[i])
		i++;
	return i;
}

ALSO(WALK) static void road(int far, int left) /* far: where one is in a step, 256 = its end; left: to the next km, 1024ths of one */
{
	for (int y = HORIZON; y < GROUND; y++) {
		uint16_t *p = g_line(y);
		if (!p)
			continue;
		int near = y - HORIZON + 1, deep = (GROUND - HORIZON) * 256 / near;     /* so far away, 256 at the front */
		int half = 5 * 16 + near * 58 * 16 / (GROUND - HORIZON);                /* the width of the road, from its middle */
		int along = (deep * 6 + far * 8) & 2047, bar = along < 1024 ? along : 2048 - along; /* two steps to each bar */
		int light = near * 16 / (GROUND - HORIZON), sharp = 40 + deep / 3, glow = bar < sharp ? (sharp - bar) * 14 / sharp : 0;
		for (int x = 0; x < LCD_W; x++) {
			int d = __builtin_abs(x * 16 + 8 - 1024) - half, e = __builtin_abs(d), k = e < 48 ? (48 - e) * (4 + light) / 48 : 0; /* its edges */
			if (d < 0)
				k += glow * (3 + light) / 20;
			if (k)
				mix(&p[x], T->accent, k > 16 ? 16 : k);
			if (e < 10)
				mix(&p[x], T->text, (10 - e) * light / 16);
		}
	}
	int size = 72 + 236 * 110 / (110 + left), t = passed ? (int)(moment - passed) : 9999;
	int light = 7 + size / 34; /* it stands on the road: the nearer, the lower */
	if (t < 700) { /* through the one that was there */
		size = 308 + t;
		light = (700 - t) / 44;
	} else if (t < 1400) {
		size = size * (t - 700) / 700;
	}
	solid(trophy(t < 700 ? full_ones : full_ones + 1), 1024, HORIZON * 16 + (size - 72) * 5 / 8, size, (int)(moment * 5) & 65535, 2600, 0, light);
}

/* minutes and seconds for a km, or mile, if each step takes so long */
ALSO(WALK) static const char *each_str(char *s, const struct sum *w)
{
	float km = far(way(w));
	uint32_t each = km > 0.02f ? (uint32_t)(MINUTES(w->time) * 60 / km) : 0;
	if (each && each < 6000)
		time_str(s, each);
	else
		strcpy(s, OWN(WALK, "0:00"));
	return s;
}

ALSO(WALK) static void value(int x, const char *s, const char *what)
{
	neon_figures(s, x, 116, 17, 54, T->text, 0);
	text(x, 125, what, T->dim);
}

ALSO(WALK) static const char *per_unit(void) { return steps.wish.bits & MILES ? OWN(WALK, "per mile") : OWN(WALK, "per km"); }

/* ---------- walks that are over ---------- */

ALSO(WALK) static uint32_t last_walk(void) { return walks + !(steps.wish.bits & WALK_OVER); } /* the number of what is on show with `ago` 0 */

ALSO(WALK) static const struct past *past_walk(void)
{
	uint32_t n = last_walk() - (uint32_t)ago;
	return n && n <= walks && past[n % WALKS].number == n ? &past[n % WALKS] : 0;
}

ALSO(WALK) static uint32_t date_in(uint32_t seconds) /* since 2000; 0 = nobody knows */
{
	uint32_t ago = (clock_days(now.date) * 86400 + 86399 - seconds) / 86400; /* right also when the seconds begin anew, in 2036 */
	return now.date && ago < 400 ? date_of((int)ago) : 0;
}

/* The longest one, or the fastest that is longer than half a kilometer? */
ALSO(WALK) static const char *record_of(const struct past *w)
{
	int longest = w->meters > 500, fastest = longest, all = 0;
	for (int i = 0; i < WALKS; i++) {
		const struct past *o = &past[i];
		if (!o->number || o == w || o->number > w->number)
			continue;
		all++;
		longest &= o->meters < w->meters;
		fastest &= o->meters <= 500 || (uint64_t)o->time * w->meters > (uint64_t)w->time * o->meters;
	}
	return !all ? 0 : longest ? OWN(WALK, "Longest so far") : fastest ? OWN(WALK, "Fastest so far") : 0;
}

/* Three figures side by side, each above its word, and what is left of the line between them in equal parts */
ALSO(WALK) static void columns(char (*value)[12], const char *const *what)
{
	int wide[3], x = 0, left = LCD_W;
	for (int i = 0; i < 3; i++) {
		int a = g_width(&f_body, value[i]), b = g_width(&f_body, what[i]);
		wide[i] = a > b ? a : b;
		left -= wide[i];
	}
	for (int i = 0; i < 3; x += wide[i++]) {
		int at = x + left * (i + 1) / 4 + wide[i] / 2;
		text(at, 110, value[i], T->text);
		text(at, 123, what[i], T->dim);
	}
}

ALSO(WALK) static void scene_past(const struct past *w)
{
	char s[TR_ROOM], value[3][12];
	struct sum sum = { .steps = w->steps, .time = w->time };
	float length = far((float)w->meters);
	uint32_t date = date_in(w->began);
	const char *best = record_of(w), *what = unit();
	int t = (int)(moment - since), r = 22 * ease(t, 0, 900) >> 6;
	ui_status(!date ? "Walk" : date == now.date ? "Today" : date == date_of(1) ? "Yesterday" : put_date(s, "W, S D", date), T->dim);
	solid(trophy((int)length), 1024, 43 * 16, r, (int)(moment * 5) & 65535, SOLID_LEANS, 0, 16);
	neon_figures(part_str(s, length), 64, 80, 22, 80, T->text, 5);
	if (best && t / 3000 % 2)
		what = best;
	text(64, 94, what, best == what ? T->accent : T->dim);
	time_str(value[0], (uint32_t)(MINUTES(w->time) * 60));
	each_str(value[1], &sum);
	count_str(value[2], w->steps >> 8);
	columns(value, (const char *[]){ OWN(WALK, "time"), per_unit(), OWN(WALK, "steps") });
}

/* ---------- the walk that goes on, or can begin ---------- */

PART(WALK) static void scene_walk(void)
{
	HERE(WALK);
	char s[24], length[12], each[12];
	uint32_t bits = steps.wish.bits;
	const struct past *old = past_walk();
	if (old) {
		scene_past(old);
	} else {
		int runs = bits & WALK_RUNS, none = !(bits & (WALK_RUNS | WALK_HELD)), stands = runs && !WALKING;
		float km = none ? 0 : far(way(&walk));
		ui_status(none ? "Walk" : runs ? stands ? OWN(WALK, "Waiting for you") : "Walk" : OWN(WALK, "Pause"), T->dim);
		time_str(s, none ? 0 : on_way / 1000);
		neon_figures(s, 64, TIME_Y, TIME_HIGH, 104, runs && !stands ? T->text : T->dim, runs && !stands ? 5 : 0);
		road(none ? 0 : went & 255, 1024 - (int)(km * 1024) % 1024);
		struct sum tempo = { 0 };
		if (WALKING && runs && hurries) /* as fast as now */
			tempo = (struct sum){ .steps = 1000 << 8, .time = (uint32_t)hurries * 1000 / STEPS_TIME };
		else if (!none)
			tempo = walk;
		each_str(each, &tempo);
		value(32, part_str(length, km), unit());
		value(96, each, per_unit());
	}
	int all = !(bits & WALK_OVER); /* and which one of them all it is */
	for (int i = 0; i < WALKS; i++)
		all += !!past[i].number;
	scroll_bar(all - 1 - ago, 1, all);
	if (ago || !(bits & (WALK_RUNS | WALK_HELD))) {
		if (!ago || !(bits & (WALK_RUNS | WALK_HELD)))
			ui_button(3, KEY_Y, &k_play, OWN(WALK, "Start"));
		ui_button(-5, KEY_Y, &k_next, OWN(WALK, "Goal"));
	} else if (bits & WALK_HELD) {
		ui_button(3, KEY_Y, &k_menu, OWN(WALK, "End"));
		ui_button(-5, KEY_Y, &k_play, OWN(WALK, "Go on"));
	} else {
		ui_button(0, KEY_Y, &k_pause, OWN(WALK, "Pause"));
	}
}

/* Play begins it, stops it, and lets it go on. It is over only after a pause: a button that is pressed in a pocket does no harm. */
PART(WALK) static int walk_key(int k)
{
	HERE(WALK);
	struct wish *w = &steps.wish;
	int held = w->bits & WALK_HELD, runs = w->bits & WALK_RUNS;
	if ((k == KEY_BACK || k == KEY_PLAY) && !ago && walks == 1 && (w->bits & (WALK_OVER | TALL)) == WALK_OVER && w->height == CM_GUESS) {
		row = HEIGHT; /* the result of the very first walk has been seen: once, if nobody has told it yet, the player asks what makes it right */
		edit = ASKED;
		to = GOAL;
		w->bits |= TALL;
		unsaved |= CHOICE;
	} else if (k == KEY_BACK && ago) {
		ago = 0;
		since = clock_ms();
	} else if (k == KEY_MENU && held && !ago) {
		w->bits ^= WALK_HELD | WALK_OVER;
		unsaved |= CHOICE | WALKED;
		since = clock_ms();
	} else if (k == KEY_MENU && !ago && keys_again) {
		/* it has just ended this walk, and is still down */
	} else if (k == KEY_MENU || k == KEY_DOWN) {
		int was = ago;
		ago += k == KEY_MENU ? 1 : -1;
		if (ago < 0 || (ago && !past_walk()))
			ago = was;
		if (ago != was)
			since = clock_ms();
	} else if (k == KEY_PLAY && ago && (held || runs)) { /* back to the one that goes on */
		ago = 0;
	} else if (k == KEY_PLAY) {
		if (runs) {
			w->held_steps = steps.today.walk_steps;
			w->held_time = steps.today.walk_time;
			w->held = seconds();
			w->bits ^= WALK_RUNS | WALK_HELD;
		} else {
			steps.today.walk_steps = held ? walk.steps : 0;
			steps.today.walk_time = held ? walk.time : 0;
			w->began = seconds() - (held ? secs : 0);
			w->held = seconds() - clock_ms() / 1000;
			w->bits = (uint8_t)((w->bits & ~WALK_BITS & ~OFF) | WALK_RUNS); /* nobody wants a walk that does not count */
			if (!held)
				went = (int)(on_way = 0), full_ones = 0, passed = 0;
		}
		ago = 0;
		unsaved |= CHOICE;
	} else {
		return k == KEY_BACK ? 0 : NOT_MINE;
	}
	seal();
	return 1;
}

PART(WALK) static void walk_moves(int gone)
{
	HERE(WALK);
	static uint32_t said, second;
	int runs = steps.wish.bits & WALK_RUNS;
	if (past_walk()) {
		app_draw(HDR_H, 90);
		return;
	}
	uint32_t is = walk.time * STEPS_TIME;
	int late = (int)(walk.steps - (uint32_t)went), behind = (int)(is - on_way);
	if (runs && WALKING) {
		int each = pace.period * 40 / PERIOD;
		hurry += hurry ? (each - hurry) * gone / 6000 : each;
		if (late > -400) /* they come in portions; but who stands still is not to walk on */
			went += gone * 256 / each;
		if (behind > -1000)
			on_way += (uint32_t)gone;
		late -= late < 256 * 12 && late > -256 * 4 ? late * 15 / 16 : 0;
		behind -= behind < 6000 && behind > -2000 ? behind * 63 / 64 : 0;
	} else if (behind < 0 && behind > -2000) {
		behind = 0; /* time never runs backwards */
	}
	went += late > 0 && late < 16 ? 1 : late / 4;
	on_way += (uint32_t)behind;
	int done = (int)far(way(&walk));
	if (done != full_ones && runs) {
		passed = done == full_ones + 1 ? moment : 0;
		full_ones = done;
	}
	uint32_t says = walk.steps + (uint32_t)WALKING;
	if (says != said || (passed && moment - passed < 1000)) {
		hurries = hurry;
		app_draw(0, LCD_H);
	} else {
		if (on_way / 1000 != second)
			app_draw(TIME_Y - TIME_HIGH / 2 - 5, TIME_HIGH / 2 + 5 + HIGHEST - TIME_Y); /* they shine, too */
		app_draw(HIGHEST, GROUND - HIGHEST);
	}
	said = says;
	second = on_way / 1000;
}
