/* How much a card really holds. Part of card.c. Whatever reads or writes returns 0 when the card did not do that.
 *
 * Some cards say that they hold more than they do. What is written behind their real end is lost, or lies where something else was: a card that
 * begins anew after 64 GB has its first file there, too. For a while they even give back what they have lost, out of the memory through which
 * everything goes. So marks are written at places twice as far each time, the last one first; then so much else that no such memory still has them;
 * and then they are read. If one is not there, more of them tell where that begins.
 *
 * On a card that is checked they only come where no file is, and what was there comes back, the last one first: if a place is a part of a
 * file after all, as on a card that begins anew, nothing has happened to it. A card that does is found out before anything is written to it,
 * by its sector 0, and by each mark once more. */
enum { TWINS = 19, MARKS = 19, BETWEEN = 13, PIECES = 2048 /* of 16 KB: 32 MB */, MEASURED = MARKS + PIECES + MARKS };
enum { TWIN, MARK, FILL, LOOK, KNOWN }; /* real.step: each has a function below. KNOWN: it has what it says */
#define NEAREST (1u << 14) /* sectors: 8 MB. No card is smaller, and none begins anew before that */
static FATFS *fs;     /* of the card; 0 = it cannot be read here */
static uint32_t seed; /* what is written is something else each time: a card that keeps nothing still has the last */
static struct {
	uint8_t step, again, wrong; /* again: the places in between. wrong: a mark is gone, but one behind it is there */
	int i;                      /* place, or piece */
	uint32_t ends;              /* so many sectors, as it says, or until it begins anew */
	uint32_t good, lost;        /* the last mark that is there, and the first that is not; 0 = there is none */
	uint32_t low, apart;        /* the places in between: from here on, so far from each other */
	uint32_t from, part, t;     /* where to look for room; the part of the table in memory; when the marks were written */
	int n;                      /* so many sectors are free from there on, up to STEP; 0 = not known yet, -1 = there are none: room() */
	uint32_t before;            /* work_done */
	uint32_t at[MARKS];         /* 0 = there is none, or what was there is there again */
	uint8_t old[MARKS][512];    /* by way of buf: the card's controller may not reach the variables of a program */
} real;

/* ---------- where something can be written, and what ---------- */

/* real.from goes on to where no file is, up to `to`. real.n is 0 afterwards if that takes longer: call it again */
static int room(uint32_t to)
{
	uint32_t free = formats ? STEP : 0; /* then it does not matter what is there */
	uint32_t bits = !fs || fs->fs_type == FS_EXFAT ? 1 : fs->fs_type == FS_FAT12 ? 12 : fs->fs_type == FS_FAT16 ? 16 : 32;
	uint32_t sectors = bits == 12 ? 3 : 4, in = sectors * 4096 / bits; /* of its table, 2 KB at a time, and how many clusters that is */
	real.n = 0;
	for (int reads = 0; free < STEP;) {
		uint32_t c = real.from + free > fs->database ? (real.from + free - (uint32_t)fs->database) / fs->csize : 0;
		uint32_t at = (uint32_t)fs->database + c * fs->csize, i = bits == 1 ? c : c + 2;
		if (c + 2 >= fs->n_fatent || at >= to)
			break;
		if (real.part != i / in + 1) {
			if (free)
				break;
			if (reads++ > 15)
				return 1;
			wdt_feed();
			real.part = i / in + 1;
			if (disk_read(CARD, table_part, (bits == 1 ? fs->bitbase : fs->fatbase) + i / in * sectors, sectors) != RES_OK)
				return 0;
		}
		i = i % in * bits;
		if (*(uint32_t *)(void *)(table_part + i / 8) >> i % 8 & (bits == 32 ? 0x0fffffff : (1u << bits) - 1)) { /* a file is there */
			if (free)
				break;
			real.from = at + fs->csize;
			continue;
		}
		if (!free && at > real.from)
			real.from = at;
		free = at + fs->csize - real.from;
	}
	free = free < STEP ? free : STEP;
	real.n = !free || real.from >= to ? -1 : (int)(free < to - real.from ? free : to - real.from);
	return 1;
}

/* So many sectors in buf that are something else everywhere, and each time */
static uint32_t word(uint32_t at, uint32_t k) { return ((at + k / 128) * 2654435761u ^ seed) + k * 40503u; }

static void pattern(uint32_t at, uint32_t n)
{
	for (uint32_t k = 0; k < n * 128; k++)
		((uint32_t *)buf)[k] = word(at, k);
}

static int is_pattern(uint32_t at, uint32_t n)
{
	for (uint32_t k = 0; k < n * 128; k++)
		if (((uint32_t *)buf)[k] != word(at, k))
			return 0;
	return 1;
}

static int put(uint32_t at, uint32_t n, const uint8_t *b) { return formats ? !sd_write(at, n, b) : disk_write(CARD, b, at, n) == RES_OK; }

/* ---------- the marks ---------- */

/* Mark k comes to the first free place from here on, before that of the next one. */
static uint32_t place(int k)
{
	uint64_t at = real.again ? real.low + (uint64_t)real.apart * (uint32_t)(k + 1) :
	              k == MARKS - 1 ? real.ends - real.ends / 64 : (uint64_t)NEAREST << k; /* the last one is near its end */
	return at < real.ends ? (uint32_t)at : real.ends;
}

/* Is the mark of `at` in this sector? -1 = it cannot be read */
static int is_in(uint32_t sector, uint32_t at) { return sd_read(sector, 1, buf) ? -1 : is_pattern(at, 1); }

static int put_back(int k)
{
	uint32_t at = real.at[k];
	real.at[k] = 0;
	memcpy(buf, real.old[k], 512);
	return !at || put(at, 1, buf);
}

/* It was stopped, or something went wrong: nothing of it stays, if the card is still there */
static void all_back(void)
{
	for (int k = 0; k < MARKS; k++)
		if (real.at[k] && sd_id == card.id && disk_card())
			put_back(k);
}

/* Does the mark that was just written to `at` lie nearer to the beginning as well? Then the card begins anew after *anew sectors; else that is 0 */
static int begins_anew(uint32_t at, uint32_t *anew)
{
	uint32_t m = NEAREST, first;
	int is = 0;
	while (m && m <= at && !(is = is_in(at & (m - 1), at)))
		m <<= 1;
	*anew = 0;
	if (is <= 0)
		return !is;
	first = at & (m - 1);
	for (m = NEAREST; !(is = is_in(first + m, at)); m <<= 1) /* and from there on as often as the card does */
		;
	*anew = m;
	return is > 0;
}

static int set_mark(int k, uint32_t at)
{
	uint32_t anew;
	if (sd_read(at, 1, buf))
		return 0;
	memcpy(real.old[k], buf, 512);
	real.at[k] = at;
	pattern(at, 1);
	if (!put(at, 1, buf) || !begins_anew(at, &anew))
		return 0;
	if (!anew)
		return 1;
	real.ends = anew;
	return put_back(k);
}

/* ---------- the steps ---------- */

static void go_on(int step, int i)
{
	real.step = (uint8_t)step;
	real.i = i;
	real.from = 0;
}

/* Is sector 0 there once more, 8 MB, 16 MB or more behind it? Nothing is written yet */
static int twin(void)
{
	static uint32_t first; /* its sum; 0 = there is nothing in it by which it could be known */
	uint32_t at = real.i ? NEAREST << (real.i - 1) : 0;
	if (at < real.ends) {
		if (sd_read(at, 1, buf))
			return 0;
		uint32_t h = sum(buf, 512, 1);
		if (!at)
			first = buf[510] == 0x55 ? h : 0;
		else if (h == first)
			real.ends = at;
	}
	if (++real.i == TWINS) {
		real.before = TWINS;
		go_on(fs && can_write(CARD) ? MARK : LOOK, MARKS - 1); /* without marks this is all that can be known */
	}
	return 1;
}

static int mark(void)
{
	int k = real.i;
	uint32_t at = place(k), to = place(k + 1);
	real.from = real.from ? real.from : at;
	real.n = -1;
	if (at < to && !room(to))
		return 0;
	if (!real.n)
		return 1;
	if (real.n > 0 && !set_mark(k, real.from + (real.n > 9 ? 9 : 0))) /* it may begin anew right there: then this is not the card's first sector */
		return 0;
	real.from = 0;
	if (!real.i--) {
		go_on(FILL, 0);
		real.from = 64;
		real.t = clock_ms();
	}
	return 1;
}

/* 32 MB, or as much as goes in 12 seconds */
static int fill(void)
{
	real.n = -1;
	if (real.i < PIECES && clock_ms() - real.t < 12000 && !room(real.ends))
		return 0;
	if (real.n < 0)
		go_on(LOOK, 0);
	if (real.n <= 0)
		return 1;
	uint32_t n = (uint32_t)real.n;
	for (int k = 0; k < MARKS; k++)
		if (real.at[k] && real.from < real.at[k] + STEP && real.at[k] < real.from + n) {
			real.from = real.at[k] + STEP;
			return 1;
		}
	pattern(real.from, n);
	if (!put(real.from, n, buf))
		return 0;
	real.from += n;
	real.i++;
	return 1;
}

/* All marks were looked at. 0 also if what was found fits no size */
static int conclude(void)
{
	if (!real.lost && real.ends == sd_sectors) {
		go_on(KNOWN, 0);
		return 1;
	}
	if (!real.again && real.t) {
		real.again = 1;
		real.low = real.good;
		real.apart = ((real.lost ? real.lost : real.ends) - real.good) / BETWEEN;
		go_on(MARK, MARKS - 1);
		return 1;
	}
	if (real.wrong || (real.lost && !real.good))
		return 0;
	char b[TR_ROOM];
	amount(b, (uint64_t)(real.lost ? real.good : real.ends) * 512);
	tr_put(text, "It holds only about _ and loses all the rest. Use another card", b);
	result(ALARM, "Fake card", text);
	return 1;
}

static int look(void)
{
	uint32_t at = real.at[real.i];
	if (at) {
		int is = is_in(at, at);
		if (is < 0)
			return 0;
		if (at >= real.ends)
			; /* it was not known yet that it begins anew before */
		else if (!is)
			real.lost = !real.lost || at < real.lost ? at : real.lost;
		else if (real.lost && at > real.lost)
			real.wrong = 1;
		else
			real.good = at;
		if (!put_back(real.i))
			return 0;
	}
	return ++real.i < MARKS || conclude();
}

/* How far it is. The second time there is not much left of the bar, and it goes slower */
static void so_far(void)
{
	uint32_t unit = formats ? STEP : 1, all = MEASURED * unit, i = (uint32_t)real.i;
	uint32_t p = real.step == MARK ? MARKS - 1 - i : real.step == FILL ? MARKS + i : real.step == LOOK ? MARKS + PIECES + i : MEASURED;
	if (real.step == TWIN)
		work_done = i;
	else if (real.t || real.step == MARK)
		work_done = real.before + (!real.again ? p * unit : all + (uint32_t)((uint64_t)(work_all - real.before - all) * p / MEASURED));
}

/* The next piece of it, until real.step is KNOWN: then the card has what it says */
static int measure(void)
{
	int ok = real.step == TWIN ? twin() : real.step == MARK ? mark() : real.step == FILL ? fill() : look();
	so_far();
	return ok;
}
