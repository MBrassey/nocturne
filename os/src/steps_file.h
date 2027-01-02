/* The file, the sensor, and what the start of the player does, for stepsapp.c. What is in the file: steps.h, and docs/dev/steps.md. */

enum { GOAL_LEAST = 1000, GOAL_MOST = 40000, CM_LEAST = 80, CM_MOST = 220, KG_LEAST = 15, KG_MOST = 200, DAY_MOST = 200000,
	WALK_MOST = 1 << 22 /* 745 hours: scene_past() has room for that */ };
enum { CHOICE = 1, WALKED = 2 }; /* unsaved: a choice; a walk that is over, or the height with which its distance is worked out */
#define CM_GUESS 170 /* until somebody tells it */

/* What the last days say about the one who walks: worked out here, where all of them are at hand */
static struct {
	uint32_t best;          /* the most steps of any day before today */
	uint16_t days, row;     /* so many days are known; and so many in a row reached the goal, up to yesterday */
	uint32_t usual;         /* steps a day in the last two weeks; 0 = there are not enough days yet.. */
	uint8_t lately, had;    /* ..of which there were so many, and so many of them reached the goal */
	uint8_t beat;           /* steps in a minute, on the way */
	uint32_t fit;           /* a goal that fits better than the one that is set; 0 = that one is right, or nobody knows yet */
	int due;                /* what "Done at" says just now: that minute, and one more; 0 = it has to be worked out */
} habit;
static const char *says;    /* a message: it waits until the page can be drawn again */

struct kept_walk { uint32_t number, began, secs, steps, time, meters, none, sum; }; /* in the file: a walk that is over */
_Static_assert(sizeof(struct kept_walk) == 32 && offsetof(struct kept_walk, sum) == 28 && sizeof(struct past) == 24, "as a day");
static FIL file;
static uint32_t newest;     /* the wish.news in it */

/* ---------- the sensor ---------- */

#define ID 0x13

/* Awake or asleep, as it is wanted. pace.there says what came of it. */
PART(FILE) static void sensor(void)
{
	static const uint8_t set[][2] CONST(FILE) = { { 0x0f, 0x42 }, { 0x10, 0x06 }, { 0x11, 0x1c }, { 0x11, 0x9e } }; /* 8 g, 62.5 times a second; on; off.. */
	uint8_t id = 0, first = 1;
	int off = steps.wish.bits & OFF;
	HERE(FILE);
	for (int i = 0; i < 3 && id != ID; i++)
		wires(SENSOR, &first, 1, &id, 1);
	for (int i = 0; i < 3 + off && id == ID; i++) /* ..after the others, as sensor_on() says no more than that it is to work */
		wires(SENSOR, set[i], 2, 0, 0);
	if (pace.there != AWAKE) /* it begins anew, with 1 g: otherwise that would look like a jump */
		pace = (struct pace){ .kept = pace.kept, .kept_time = pace.kept_time, .due = clock_ms(), .next = clock_ms(), .slow = 4096 * 16 };
	pace.there = id != ID ? 0 : off ? ASLEEP : AWAKE;
	if (pace.there != AWAKE) /* nobody knows any more, neither whether somebody walks nor how the player is held */
		pace.lies = pace.sure = 0;
}

/* ---------- the file ---------- */

/* Is it one, and has it been chosen here? */
#define MARK 0x53 /* another one when struct wish changes */
ALSO(FILE) static int usable(const struct wish *w)
{
	return w->mark == MARK && w->sum == steps_sum(w) && w->goal >= GOAL_LEAST << 8 && w->goal <= GOAL_MOST << 8
		&& w->height >= CM_LEAST && w->height <= CM_MOST && w->weight >= KG_LEAST && w->weight <= KG_MOST;
}

ALSO(FILE) static void note(const struct day *d)
{
	uint32_t *y = year[STEPS_AT(d->date)], goal = (d->goal >> 8) / EACH;
	y[0] = d->steps >> 8 | (goal > 127 ? 127 : goal) << 18 | d->date >> 16 << 25;
	y[1] = d->time;
}

/* Everything that a file knows. If memory knows nothing since the player was off (cold: of what was chosen, forgotten: of today), it goes on where that
 * was. The first of two is the one that belongs here (own_file()). Of the second one the walks only fill what is missing before those of the first, so that
 * the card of somebody else adds none; and what was chosen counts if the first says nothing about it, or if it is newer and in the player, whose place a card
 * has taken. What comes from here: 1 = what was chosen, 2 = today */
ALSO(FILE) static int load_from(int store, int second, int cold, int forgotten)
{
	union part { struct day day; struct wish wish; struct kept_walk walk; } *part = (void *)big.ring;
	int from = 0, fresh = cold && (steps.wish.news < 2 || store == OWN);
	uint32_t today = clock_now() < 0 ? 0 : REG(CLOCK_DATE), news = 0, end = second && walks ? walks : ~0u;
	UINT n;
	if (f_open(&file, OWN(FILE, "1:" STEPS_FILE) + (store == OWN ? 0 : 2), FA_READ) != FR_OK)
		return 0;
	for (uint32_t i = 0; i < 2 * PLACES; i++) {
		struct day *d = &part[i % 32].day;
		struct wish *w = &part[i % 32].wish;
		struct kept_walk *k = &part[i % 32].walk;
		uint32_t at = i % PLACES;
		if (!(i % 32)) {
			player_fill();
			memset(part, 0, 32 * sizeof(*part));
			if (f_read(&file, part, 32 * sizeof(*part), &n) != FR_OK || !n)
				break;
		}
		if (at == WISHES && w->news > news && usable(w)) {
			news = w->news;
			if (fresh && news > steps.wish.news) {
				steps.wish = *w;
				from |= 1;
			}
		}
		if (at >= DAYS && k->number > past[at - DAYS].number && k->number < end && at - DAYS == k->number % WALKS && k->sum == steps_sum(k)
				&& k->time < WALK_MOST) {
			memcpy(&past[at - DAYS], k, sizeof(*past));
			walks = k->number > walks ? k->number : walks;
		}
		if (at >= DAYS || at != STEPS_AT(d->date) || d->sum != steps_sum(d) || d->steps > DAY_MOST << 8)
			continue;
		uint32_t *y = year[at];
		if (d->date >> 16 > y[0] >> 25 || (d->date >> 16 == y[0] >> 25 && d->steps >> 8 >= (y[0] & 0x3ffff))) /* not last year's */
			note(d);
		if (forgotten && d->date <= today && (d->date > steps.today.date || (d->date == steps.today.date && d->steps > steps.today.steps))) {
			steps.today = *d;
			pace.kept = d->steps; /* these need not be added once more */
			pace.kept_time = d->time;
			from |= 2;
		}
	}
	f_close(&file);
	if (!second)
		newest = news;
	return from;
}

/* What was chosen, and the walk. Without a place for the file it lasts until the player is switched off. */
PART(FILE) static void save(void)
{
	HERE(FILE);
	UINT n;
	steps.wish.news++;
	seal();
	if (steps_open(&file, ~0u)) {
		f_lseek(&file, WISHES * sizeof(steps.wish) + steps.wish.news % 2 * STEPS_HALF);
		f_write(&file, &steps.wish, sizeof(steps.wish), &n);
		player_fill();
		f_close(&file);
	}
	pace.making = 1; /* also if nobody has walked since the last time: the day knows its goal, and whether that was celebrated */
	steps_day(~0u);
	unsaved = 0;
}

/* The walk that is over becomes the last one of those before. It is written twice, one after the other: when the power goes, one of them is whole. */
ALSO(FILE) static void keep_walk(void)
{
	const struct wish *w = &steps.wish;
	struct sum s = { .steps = w->held_steps, .time = w->held_time };
	UINT n;
	int there = walks && past[walks % WALKS].began == w->began && past[walks % WALKS].secs == w->held - w->began;
	if (there && past[walks % WALKS].meters == (uint32_t)way(&s)) /* else somebody has said since then how tall they are */
		return;
	walks += !there;
	struct kept_walk k = { walks, w->began, w->held - w->began, s.steps, s.time, (uint32_t)way(&s), 0, 0 };
	memcpy(&past[walks % WALKS], &k, sizeof(*past));
	k.sum = steps_sum(&k);
	if (steps_open(&file, ~0u)) {
		for (uint32_t i = 0; i < 2; i++) {
			f_lseek(&file, (DAYS + walks % WALKS) * sizeof(k) + i * STEPS_HALF);
			f_write(&file, &k, sizeof(k), &n);
			player_fill();
			f_sync(&file);
			player_fill();
		}
		f_close(&file);
	}
}

/* Where the days are now, and SAVED if they can be saved there. Every card has a number of its own: it may be exchanged while something else is to be seen. */
#define SAVED 1u
static __attribute__((noinline)) uint32_t place(void)
{
	const char *path = own_file(STEPS_FILE);
	return (HAS(CARD) ? (sd_id | 2) & ~SAVED : 0) | (path && can_write(store_of(path)) ? SAVED : 0);
}

/* Why no day can be kept; 0 = they are kept. A card helps only if there is none, and nobody needs one because the player's own storage has closed */
static __attribute__((noinline)) const char *no_days(void)
{
	return place() & SAVED ? 0 : HAS(CARD) ? no_save(own_file(STEPS_FILE)) : or_closed("Days need a card");
}

/* What the last two weeks say about the goal: one that is reached now and then, but not every day. For two weeks after somebody has thought about it
 * nothing is said. */
ALSO(FILE) static uint32_t better_goal(void)
{
	uint32_t goal = steps.wish.goal >> 8, fit = (habit.usual * 11 / 10 + EACH - 1) / EACH * EACH, told = steps.today.told >> 16;
	int fresh = !(steps.wish.bits & CHOSEN), often = habit.had * 6 >= habit.lately * 5, seldom = habit.had * 4 <= habit.lately;
	fit = fit < 2 * GOAL_LEAST ? 2 * GOAL_LEAST : fit > GOAL_MOST / 2 ? GOAL_MOST / 2 : fit;
	if (!now.date || habit.lately < (fresh ? 3 : 7) || (told && clock_days(now.date) - told < 14))
		return 0;
	return (often && fit > goal) || (seldom && fit < goal) ? fit : 0;
}

/* A quarter of the ring, as the others are alike: how far each pixel is from the middle of the tube, + 160, and in which direction, 128 for the quarter. */
ALSO(FILE) static void learn_ring(void)
{
	for (int y = 0; y < REACH; y++) {
		player_fill();
		for (int x = 0; x < REACH; x++) {
			int u = x * 16 + 8, v = y * 16 + 8, across = root(u * u + v * v) - AWAY;
			big.ring[y][x] = (uint16_t)(__builtin_abs(across) < 160 ? (across + 160) | (angle(u, -v) >> 7) << 9 : 0);
		}
	}
}

ALSO(FILE) static void learn(void)
{
	uint32_t date = now.date, sum = 0, time = 0, goes_on = 1;
	memset(&habit, 0, sizeof(habit));
	for (int i = 1; date && i < 366; i++) {
		date = before(date);
		struct sum d = day_at(date);
		int done = d.steps >= goal_of(&d);
		goes_on = goes_on && done;
		habit.row = (uint16_t)(habit.row + goes_on);
		habit.days = (uint16_t)(habit.days + !!d.steps);
		habit.best = d.steps > habit.best ? d.steps : habit.best;
		if (i <= 14 && d.steps > 500 << 8) { /* else it was left at home */
			sum += d.steps >> 8;
			time += d.time;
			habit.lately++;
			habit.had = (uint8_t)(habit.had + done);
		}
	}
	if (habit.lately > 2)
		habit.usual = sum / habit.lately;
	int beat = time ? (int)((float)sum / MINUTES(time)) : 0;
	habit.beat = (uint8_t)(beat < 60 || beat > 180 ? 105 : beat);
	habit.fit = better_goal();
}

/* The one in the player and the one on the card, whichever there is, first the one that belongs here: days that were counted before the player had one count,
 * too, and those in the player are known also when nothing can be written there. */
PART(FILE) static void load_days(void)
{
	HERE(FILE);
	keeps = place();
	const char *path = own_file(STEPS_FILE);
	int first = path ? store_of(path) : OWN, cold = steps.wish.news < 2, forgotten = !steps.today.date && !steps.today.steps, chosen = -1, day = -1;
	newest = walks = 0;
	memset(year, 0, sizeof(year));
	memset(past, 0, sizeof(past));
	for (int i = 0; i < STORES; i++) {
		int from = HAS(first ^ i) ? load_from(first ^ i, i, cold, forgotten) : 0;
		chosen = from & 1 ? i : chosen;
		day = from & 2 ? i : day;
	}
	if (cold && chosen != day) /* a walk that went on there, but its steps are not known here: it is over */
		steps.wish.bits &= (uint8_t)~WALK_RUNS;
	seal();
	if (keeps & SAVED && opened && steps.wish.news > 1 && steps.wish.news != newest) { /* another card, or a new one: what was chosen last counts */
		if (steps.wish.news < newest)
			steps.wish.news = newest;
		save();
	}
	if (pace.there == AWAKE && steps.wish.bits & OFF) /* that says the file */
		sensor();
	if (!opened)
		return;
	if (keeps & SAVED && pace.there) {
		int r = steps_open(&file, 100);
		if (r > 0)
			f_close(&file);
		else if (!r)
			says = no_save(path);
	}
	if (steps.wish.bits & WALK_OVER) /* it may not be in this file yet */
		keep_walk();
	look();
	went = (int)walk.steps;
	on_way = walk.time * STEPS_TIME;
	full_ones = (int)far(way(&walk));
	learn_ring();
	learn();
}

/* ---------- now and then ---------- */

/* A pause: what the walk was until now is put by. */
static void hold(uint32_t t)
{
	struct wish *w = &steps.wish;
	w->held_steps = steps.today.walk_steps;
	w->held_time = steps.today.walk_time;
	w->held = t;
	w->bits ^= WALK_RUNS | WALK_HELD;
}

/* The start of the player: counting begins. */
PART(FILE) static void begin(void)
{
	HERE(FILE);
	if (!usable(&steps.wish))
		steps.wish = (struct wish){ .goal = 8000 << 8, .height = CM_GUESS, .weight = 70, .mark = MARK, .bits = set.region == AMERICA ? MILES : 0 };
	if (steps.today.sum != steps_sum(&steps.today))
		memset(&steps.today, 0, sizeof(steps.today));
	seal();
	sensor();
	if (!pace.there)
		return;
	int cold = !steps.wish.news || !steps.today.date;
	if (cold) {
		load_days();
		if (!steps.wish.news)
			steps.wish.news = 1; /* nobody has chosen anything: those in a file have more */
	}
	pace.kept = steps.today.steps; /* all of that is in the file, or nearly.. */
	pace.kept_time = steps.today.time;
	if (!cold)
		pace.kept -= !!pace.kept; /* ..so that it is written once more */
	if (steps.wish.bits & WALK_RUNS) { /* a walk goes on after a restart, but not while the player is off */
		if (cold)
			hold(steps.wish.began + steps.today.walk_time * STEPS_TIME / 1000);
		else
			steps.wish.held = seconds() - clock_ms() / 1000;
		seal();
	}
	steps_day(0); /* a new file has to wait until the start is over */
}

/* A card has come or gone, a new day has begun, something was chosen: whatever it was, this is where it is dealt with. */
PART(FILE) static void file_tick(int other)
{
	HERE(FILE);
	if (pace.there == (steps.wish.bits & OFF ? AWAKE : ASLEEP))
		sensor();
	if (now.date && now.date != steps.today.date) { /* the last one may have had a few steps more: the file knows */
		struct day d = { .date = now.date, .steps = now.steps, .time = now.time, .goal = now.goal };
		load_days();
		if (day_at(d.date).steps < d.steps)
			note(&d);
		look();
		learn();
	} else if (other) {
		load_days();
	}
	if (unsaved & WALKED)
		keep_walk();
	if (unsaved)
		save();
	learn();
}
