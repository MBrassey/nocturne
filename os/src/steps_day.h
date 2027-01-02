/* A day, first of all today, for stepsapp.c.
 *
 * The ring of a day is a tube of glass, and the light in it flows like a liquid. So much of the ring is full as there is of the goal; what is missing
 * is a bubble, and that is always on top, however the player is held. Each step sends a wave through the light, from its middle to both ends. */

enum { RING_Y = 64, RING_TOP = RING_Y - REACH, SHADES = 32 };
enum { SAY = 108, WEEK_Y = 132, EACH_SAYS = 4000 /* ms */ };

static int turned, runs;      /* where the middle of the light is, clockwise from the top, 65536 = once round; and how fast it runs, so much in a second */
static int light;             /* the same as it is drawn: it follows in steps of a sixth of a degree */
static int full;              /* so much of the ring is light: 1024 = all of it */
static uint32_t waves[4];     /* when they began */
static uint32_t party;        /* when it began that the goal is celebrated; 0 = it is not */
static uint32_t was_goal;     /* before somebody began to set it */

/* ---------- the ring ---------- */

/* So many ms later. A short drop swings like a pendulum; the more there is, the slower it is, but a bubble always finds its way up. */
ALSO(DAY) static void flow(int ms)
{
	int half = full * 32, less = half < 4096 ? 16384 : sine(half) * 1304 / (half >> 3), off = turned - angle(pull_x, pull_y); /* 10430 is a turn by 2 pi */
	int g = root(pull_x * pull_x + pull_y * pull_y);
	less = less < 6000 ? 6000 : less;
	runs -= ((sine(off & 65535) * less >> 14) * g >> 13) * ms / 25;
	runs -= runs * ms / 520;
	turned = (turned + runs * ms / 1000) & 65535;
}

ALSO(DAY) static void wave(void)
{
	static uint8_t next;
	waves[next++ % 4] = moment;
}

ALSO(DAY) static __attribute__((noinline)) void ring(void)
{
	uint16_t shade[SHADES];
	uint8_t lit[129], swell[129]; /* how bright it is, and how much wider the tube, so far from the middle of the light: 256 are a turn */
	int half = full * 32, ex[2], ey[2];
	for (int i = 0; i < SHADES; i++)
		shade[i] = i < 18 ? g_mix(g_mix(T->bg2, T->accent, 7), T->accent, i * 16 / 18) : g_mix(T->accent, T->text, i - 18);
	for (int i = 0; i <= 128; i++) {
		int end = half - i * 256, k = end < 0 ? 14 : 14 - end / 1100, w = 0;
		k = k < 1 ? 1 : k;
		for (int j = 0; j < 4; j++) {
			int age = (int)(moment - waves[j]), d = __builtin_abs(i * 256 - age * 48);
			if (waves[j] && age < 900 && d < 2600) {
				int up = (2600 - d) * (900 - age) / 900;
				k += up * 11 / 2600;
				w += up * 22 / 2600;
			}
		}
		lit[i] = (uint8_t)(k > SHADES - 9 ? SHADES - 9 : k);
		swell[i] = (uint8_t)w;
	}
	for (int i = 0; i < 2; i++) { /* its two ends */
		int e = light + (i ? half : -half);
		ex[i] = right(AWAY, e & 65535);
		ey[i] = down(AWAY, e & 65535);
	}
	for (int y = -REACH, left = 0; y < REACH; y += left, left ^= 1) { /* the right and the left half of each row, from its end to the middle */
		int at_ends = full < 1024, v = y * 16 + 8, more = left ? 1 : -1;
		uint16_t *to = g_line(RING_Y + y);
		const uint16_t *known = big.ring[y < 0 ? ~y : y] + REACH - 1;
		if (!to)
			continue;
		to += left ? 64 - REACH : 63 + REACH;
		int u = left ? 8 - REACH * 16 : REACH * 16 - 8, from0 = (y < 0 ? 0 : 32768) - light, turn = left == (y < 0) ? -128 : 128;
		while (!*known)
			known--, to += more, u += more * 16;
		for (int k; known >= big.ring[y < 0 ? ~y : y] && (k = *known); known--, to += more, u += more * 16) {
			int across = (k & 511) - 160, d = __builtin_abs(across) - BAND, e = d;
			int from = (int16_t)(from0 + (k >> 9) * turn + (turn >> 1)), at = __builtin_abs(from); /* how far from the middle of the light */
			if (at_ends && at > half) { /* there it is not: how far from the nearer end? */
				int a = u - ex[from > 0], b = v - ey[from > 0];
				e = at - half < 10000 ? root(a * a + b * b) - BAND : 999;
				at = half;
			}
			at >>= 8;
			e -= swell[at];
			if (e >= HALO && d >= 8)
				continue;
			int side = across + ((u + v) * 5 >> 7), round = 16 - (__builtin_abs(side) >> 2); /* a tube, with light from the upper left */
			round = round < 0 ? 0 : round;
			if (e <= -8 && full) {
				*to = shade[lit[at] + (round >> 1)];
				continue;
			}
			if (d < 8) {
				mix(to, T->surface, d < -8 ? 16 : 8 - d);
				if (d < -6 && round > 11)
					mix(to, T->accent, (round - 11) >> 1);
			}
			if (!full || e >= HALO)
				continue;
			if (!paper) {
				int f = HALO - (e < 0 ? 0 : e);
				mix(to, T->accent, f * f * 5 >> 11);
			}
			if (e < 8)
				mix(to, shade[lit[at] + (round >> 1)], 8 - e);
		}
	}
}

/* ---------- the figures in it ---------- */

/* It takes seven ms to make them, and the light that flows around them is not to wait for that each time. So they are kept, in steps of half a byte: up to 6
 * the light around them, from 7 on how much of a pixel is theirs. */
static uint32_t kept; /* which they are */

PART(DAY) static void keep_light(int x, int y, int d)
{
	int k = d < -8 ? 15 : d < 8 ? 7 + (8 - d) / 2 : (HALO + 8 - d) * (HALO + 8 - d) / 1100;
	uint8_t *to = &big.kept[y - KEPT_Y][(x - KEPT_X) / 2];
	int at = (x - KEPT_X) % 2 * 4;
	if (k > (*to >> at & 15))
		*to = (uint8_t)((*to & 240 >> at) | k << at);
}

ALSO(DAY) static __attribute__((noinline)) void number(uint32_t n, int y, uint16_t c, int shine)
{
	char s[16];
	grouped(s, n, 0);
	if (kept != n * 128 + (uint32_t)y) {
		kept = n * 128 + (uint32_t)y;
		memset(big.kept, 0, sizeof(big.kept));
		keeps_them = keep_light;
		neon_figures(s, 64, y, 25, 60, 0, 0);
		keeps_them = 0;
	}
#ifdef SIM
	sim_note(s);
#endif
	shine >>= paper;
	for (y = 0; y < KEPT_H; y++) {
		uint16_t *p = g_line(KEPT_Y + y), body = shine ? g_mix(c, T->glow, y * 12 / KEPT_H) : c;
		for (int x = 0; p && x < KEPT_W; x++) {
			int k = big.kept[y][x / 2] >> x % 2 * 4 & 15;
			if (k && shine)
				mix(&p[KEPT_X + x], T->accent, (k > 6 ? 11 : 2 * k - 1) * shine >> 2);
			if (k > 7)
				mix(&p[KEPT_X + x], body, 2 * k - 14);
		}
	}
}

/* ---------- days ---------- */

/* The seven days up to today, or those before them. The one on show lies in light. While a goal is being set they show what it would make of them. */
ALSO(DAY) static void week(void)
{
	int from = back / 7 * 7;
	if (!setting)
		ui_light(5 + (6 + from - back) * 17 + slide_x, WEEK_Y - 8, 16, 16);
	for (int i = 0; i < 7; i++) {
		struct sum d = day_at(date_of(from + i));
		if (setting)
			d.goal = steps.wish.goal;
		bead(115 - i * 17, WEEK_Y, 6, &d, !setting && from + i == back);
	}
}

/* ---------- one line that thinks along ---------- */

/* Energy in kcal: 100 steps a minute take three times what resting does, and each ten more once more as much. */
ALSO(DAY) static uint32_t energy(const struct sum *s)
{
	float t = MINUTES(s->time), met = (float)(s->steps >> 8) / 10 - 7 * t;
	return (uint32_t)((met < 2.3f * t ? 2.3f * t : met) * steps.wish.weight / 60);
}

/* What is true and useful now, one thing at a time. n: the how manieth of them; 0 = there are not so many */
ALSO(DAY) static const char *thought(char *s, int n)
{
	struct sum d = shown_day();
	uint32_t goal = goal_of(&d), left = d.steps < goal ? (goal - d.steps + 255) >> 8 : 0, count = d.steps >> 8;
	uint32_t row = habit.row + !left, fit = back ? 0 : habit.fit;
	char num[16], part[TR_ROOM];
	const char *why = back ? 0 : no_days();
	if (!back && pace.there == ASLEEP)
		return n ? 0 : "Counting is off";
	if (!back && !d.date && !n--)
		return "No day is kept yet";
	if (why && !n--)
		return why;
	if (!back && WALKING && left && d.date && !n--) {
		if (!habit.due) /* it is another one with each step, so it stays for as long as its line does */
			habit.due = (clock_now() + (int)(left * (uint32_t)pace.period / (60000 / 40 * PERIOD)) + 1) % 1440 + 1;
		clock_full(num, habit.due - 1);
		tr_put(s, "Done at _", num);
		return s;
	}
	if (!back && !habit.days && count < 100 && !n--)
		return "Take me for a walk";
	if (!left && !n--)
		return "Goal reached";
	if (!back && left < 100u * habit.beat && left && !n--) {
		tr_put(part, "_ to go, _ min", count_str(num, left));
		tr_num(s, part, left / habit.beat + 1);
		return s;
	}
	if (count > (back ? 0 : 300) && !n--) {
		tr_put(part, steps.wish.bits & MILES ? "_ miles, _ min" : "_ km, _ min", part_str(num, far(way(&d))));
		tr_num(s, part, (uint32_t)MINUTES(d.time));
		return s;
	}
	if (!back && row > 1 && !n--) {
		tr_num(s, "_ days in a row", row);
		return s;
	}
	if (habit.days > 6 && d.steps >= habit.best && count && !n--)
		return "The best day so far";
	if (!back && !left && d.steps < habit.best && habit.best - d.steps < 3000 << 8 && !n--) {
		tr_put(s, "_ to your best day", count_str(num, (habit.best - d.steps + 255) >> 8));
		return s;
	}
	if (count > 1000 && !n--) {
		tr_num(s, "_ kcal", energy(&d));
		return s;
	}
	if (fit && !n--) {
		tr_put(s, "\ue005 Goal: _?", count_str(num, fit));
		return s;
	}
	if (!back && !(steps.wish.bits & CHOSEN) && count > 1000 && !n--)
		return "\ue005 How tall are you?";
	return 0;
}

ALSO(DAY) static const char *thoughts(char *s)
{
	int n = 0, i = (int)((moment - since) / EACH_SAYS);
	while (thought(s, n))
		n++;
	return n ? thought(s, i % n) : "";
}

/* ---------- today, or any other day ---------- */

/* How a goal is celebrated: the figures fade, and only then the body of this day of the week opens out of the ring; at last it goes to its place above
 * them. There it stays as the sign of that day. In ms */
enum { FADES = 350, OPENS = 1500, STAYS = 3100, RISES = 3800, OVER = 4300 };

PART(DAY) static void scene_day(void)
{
	HERE(DAY);
	char s[TR_ROOM], num[16];
	struct sum d = shown_day();
	uint32_t goal = goal_of(&d);
	int off = !back && pace.there == ASLEEP, done = d.steps >= goal && shown >= goal >> 8 && !setting, t = party ? (int)(moment - party) : OVER;
	int there = t < RISES ? 16 - ease(t, 0, FADES) / 64 : ease(t, RISES, OVER) / 64, open = ease(t, FADES, OPENS), away = 1024 - ease(t, STAYS, RISES);
	ui_status(setting ? "Goal" : t < OVER ? "Goal reached" : !back ? "Today" : back == 1 ? "Yesterday" : put_date(s, "W, S D", d.date),
		t < OVER ? T->text : T->dim);
	ring();
	if (there) {
		int y = done || setting ? 64 : 62;
		number(setting ? goal >> 8 : shown, y, g_mix(T->bg2, off ? T->dim : T->text, there), off ? 0 : there / 4);
		if (setting) {
			ui_ways = 2;
			arrow(41, 1);
			arrow(87, -1);
		} else {
			tr_put(s, "of _", count_str(num, goal >> 8));
			if (g_width(&f_body, s) > 52) { /* it would lie on the ring */
				s[0] = '/';
				s[1] = ' ';
				strcpy(s + 2, num);
			}
			text(64, y + 14, s, g_mix(T->bg2, T->dim, there));
		}
	}
	if (done) /* a small one is thinner */
		solid(d.date ? (int)(clock_days(d.date) % 7) : TESSERACT, 64 * 16, 40 * 16 + (int)(3 * away >> 3),
			(9 * 16 + (21 * away >> 6)) * open >> 10, (int)(moment * 7 + (uint32_t)open * 40) & 65535, SOLID_LEANS, 0, 12 + (away >> 8));
	else if (!setting)
		g_icon(&s_steps, 64 - s_steps.w / 2, 32, T->dim);
	week();
	if (setting) {
		if (habit.usual)
			tr_put(s, "You walk _ a day", count_str(num, habit.usual));
		text(64, SAY, habit.usual ? s : "steps every day", T->text);
		ui_button(3, KEY_Y, &k_back, "Cancel");
		ui_button(-3, KEY_Y, &k_play, "Done");
		return;
	}
	if (t < OVER && habit.row)
		tr_num(s, "_ days in a row", habit.row + 1u);
	else if (t < OVER)
		tr_put(s, "_ steps", count_str(num, d.steps >> 8));
	const char *say = t < OVER ? s : thoughts(s);
	FIT(&f_body, say, LCD_W);
	text(64, SAY, say, T->text);
	ui_button(3, KEY_Y, &k_play, off ? "Turn on" : !back && !d.date ? "Set clock" : "Month");
	ui_button(-3, KEY_Y, &k_next, "Walk");
}

/* ---------- its buttons ---------- */

ALSO(DAY) static void set_goal(uint32_t goal, int why)
{
	was_goal = steps.wish.goal;
	steps.wish.goal = goal;
	setting = (uint8_t)why;
	back = 0;
	seal();
}

ALSO(DAY) static void goal_key(int k)
{
	struct wish *w = &steps.wish;
	if (k == KEY_DOWN && setting == 2 && keys_again) {
		/* it has led here, and is still down */
	} else if (k == KEY_MENU || k == KEY_DOWN) {
		setting |= setting >> 1; /* 2 becomes 3 */
		int n = (int)(w->goal / (EACH << 8)) + (k == KEY_MENU ? 1 : -1);
		w->goal = (uint32_t)(n < GOAL_LEAST / EACH ? GOAL_LEAST / EACH : n > GOAL_MOST / EACH ? GOAL_MOST / EACH : n) * (EACH << 8);
	} else if (k == KEY_PLAY || k == KEY_BACK) { /* either way somebody has thought about it: that is enough for two weeks */
		if (k == KEY_BACK)
			w->goal = was_goal;
		if (now.date)
			steps.today.told = clock_days(now.date) << 16 | (steps.today.told & 0xffff);
		habit.fit = 0;
		if (setting == 1)
			to = GOAL;
		setting = 0;
		unsaved |= CHOICE;
	}
	seal();
}

PART(DAY) static int day_key(int k)
{
	HERE(DAY);
	if (setting) {
		goal_key(k);
	} else if (k == KEY_PLAY && !back && pace.there == ASLEEP) {
		steps.wish.bits ^= OFF;
		unsaved |= CHOICE;
	} else if (k == KEY_PLAY && !now.date) {
		app_next = NEXT_APPS(APP_CLOCK, APP_STEPS);
		return 0;
	} else if (k == KEY_PLAY) {
		was_back = back;
		to = MONTH;
	} else if (k == KEY_DOWN && !back) {
		if (habit.fit)
			set_goal(habit.fit << 8, 2);
		else if (!(steps.wish.bits & CHOSEN) && now.steps > 1000 << 8)
			row = HEIGHT, to = GOAL;
	} else if (k == KEY_MENU || k == KEY_DOWN) {
		int was = back;
		go(k == KEY_MENU ? -1 : 1);
		slide_x = back / 7 == was / 7 ? (back - was) * 17 : 0;
	} else {
		return NOT_MINE;
	}
	return 1;
}

/* ---------- as time goes on ---------- */

/* Has a step been felt since the last time? The counter itself finds them later, and for sure. */
ALSO(DAY) static int felt_step(void)
{
	static uint32_t next, last;
	int n = (int)(pace.next - next) / 40, found = 0;
	next = pace.next;
	for (n = n > 6 ? 6 : n; n > 0; n--) {
		const int8_t *v = pace.v + sizeof(pace.v) - n;
		found |= v[-2] < v[-1] && v[-1] >= v[0] && v[-1] > 6;
	}
	found = found && WALKING && (int)(moment - last) * PERIOD / 40 > pace.period * 5 / 8;
	last = found ? moment : last;
	return found;
}

PART(DAY) static void day_moves(int gone)
{
	HERE(DAY);
	static uint32_t drawn, said;
	static int waved; /* also once more when they are over */
	struct sum d = shown_day();
	int over = waved;
	waved = 0;
	for (int i = 0; i < 4; i++)
		waved |= moment - waves[i] < 900;
	if (slide_x) { /* the light goes to the day that was chosen */
		slide_x = slide_x * 24 / (gone + 24);
		app_draw(WEEK_Y - 9 - GLOW, 18 + 2 * GLOW);
	}
	if (lies_anew()) /* so do the days */
		app_draw(WEEK_Y - 12, 22);
	uint32_t goal = goal_of(&d), count = d.steps >> 8;
	int want = setting ? (int)((habit.usual << 18) / goal) : d.steps >= goal ? 1024 : (int)((d.steps >> 8) * 1024 / (goal >> 8)), apart = (int)(count - shown);
	want = want > 1024 ? 1024 : want;
	if (felt_step() && !back && !setting) {
		wave();
		waved = 1;
		if (apart > 0)
			shown++, apart--;
	}
	if (apart > 4 || apart < 0 || !WALKING || back)
		shown += (uint32_t)(apart / 3 + (apart > 0) - (apart < 0));
	uint32_t days = clock_days(now.date) & 0xffff;
	if (!back && !setting && now.date && d.steps >= goal && (steps.today.told & 0xffff) != days) {
		if (shown + 9 > goal >> 8) { /* the feet are ahead of the figure, and the bell rings now */
			steps.today.told = (steps.today.told & ~0xffffu) | days; /* once a day, whenever somebody sees it */
			seal();
			unsaved |= CHOICE;
			shown = count;
			party = (moment - 1) | 1; /* never 0, and never later than now */
			wave();
		}
	}
	if (party && (back || moment - party > OVER)) {
		party = 0;
		since = moment - EACH_SAYS; /* "Goal reached" has just been there */
		app_draw(0, LCD_H);
	}
	full += (want - full) * gone / (gone + 160) + (want > full) - (want < full);
	flow(gone);
	if ((uint16_t)(turned - light + 31) > 62)
		light = turned;
	uint32_t looks = (uint32_t)light ^ (uint32_t)full << 16 ^ shown << 27, says = since + (moment - since) / EACH_SAYS * 2 + WALKING + (now.steps >> 8) * 4096;
	if (party && moment - party < 120) {
		app_draw(0, LCD_H);
	} else if (looks != drawn || waved | over || party) {
		app_draw(RING_TOP, 2 * REACH);
	} else if (d.steps >= goal && !setting) { /* its body turns */
		app_draw(28, 24);
	}
	if (says != said) { /* today is one of the days below it */
		habit.due = 0;
		app_draw(SAY - 2, WEEK_Y + 12 - SAY + 2);
	}
	drawn = looks;
	said = says;
}
