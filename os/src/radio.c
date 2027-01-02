/* See radio.h. The registers are those of the chip's data sheet; the text is RDS (IEC 62106). */
#include <string.h>
#include "radio.h"
#include "tapes.h"
#include "settings.h"
#include "guard.h"
#include "player.h"
#include "lcd.h" /* clock_ms() */
#include "hw.h"

int radio_state, radio_bars, radio_stereo, radio_nothing, radio_keen;
uint32_t radio_khz, radio_rev, radio_got, radio_lost;
uint16_t radio_raw[6], radio_mark;
char radio_name[17], radio_text[129];
EXTRA struct station stations[STATIONS];
int nstations, stations_new;

/* In America stations are on odd tenths only, but the chip would count its steps of 200 kHz from 87.0 on: so it always
 * gets those of 100 kHz, and what is no channel is left out here. */
RESIDENT const struct region regions[REGIONS] = { { 875, 1080, 1 }, { 875, 1080, 1 }, { 875, 1079, 2 }, { 760, 950, 1 } };

__attribute__((noinline)) static const struct region *here(void) { return &regions[set.region]; } /* noinline: 40 bytes less */

/* ---------- the chip ---------- */

/* register 2 */
#define SOUND    0x4000 /* not muted */
#define RUN      0x845d /* output on, 24 MHz from the board's crystal, RDS, better demodulator, chip on */
#define RESET    0x0002
/* register 3 */
#define TUNE     0x0010
#define FROM_76  0x0008 /* channels are counted from 76 MHz on, not from 87 */
/* registers 10 and 11 */
#define RDS_NEW  0x8000
#define DONE     0x4000
#define STEREO   0x0400
#define DAMAGED  0x001a /* more than two wrong bits in one of a group's first two words, or a group of another kind */

static uint32_t t0, look_t;  /* the present step began; the chip was last looked at */
static int playing;
static int told;             /* the chip has its settings */
static int unset;            /* no station was ever chosen */
static int wish;             /* a search was asked for before it was known how strong the station is that it begins on */
static int silent;           /* looks in a row without an answer */

static int put(int n, int r2, int r3)
{
	/* 4: treble for 50 us, in America 75 as after a reset; quieter without a station. 5: how much better than noise a station
	 * must be (8 as after a reset, or the 6 of the original system), input from the headphones' cable, full volume.
	 * 6, 7: as after a reset. */
	const int r[6] = { r2, r3, set.region & 1 ? 0x0a00 : 0x0200, radio_keen > 1 ? 0x86af : 0x88af, 0x0000, 0x4202 };
	uint8_t b[12];
	for (int i = 0; i < n; i++) {
		b[2 * i] = (uint8_t)(r[i] >> 8);
		b[2 * i + 1] = (uint8_t)r[i];
	}
	return chip_write(b, 2 * n);
}

/* radio_khz as register 3 has it */
static int place(void)
{
	int n = (int)(radio_khz / FM_STEP);
	return set.region == JAPAN ? (n - 760) << 6 | FROM_76 : (n - 870) << 6;
}

static int look(int n)
{
	uint8_t b[12];
	if (!chip_read(b, 2 * n))
		return 0;
	for (int i = 0; i < n; i++)
		radio_raw[i] = (uint16_t)(b[2 * i] << 8 | b[2 * i + 1]);
	return 1;
}

static void enter(int state)
{
	radio_state = state;
	t0 = look_t = clock_ms();
	radio_rev++;
}

/* ---------- what stations send along ---------- */

static struct {
	uint16_t last[4];  /* the group before this one: it stays readable for a while */
	uint8_t flag;      /* turns when a new text begins */
	uint8_t at, end;   /* where the last piece of the text was, and the last there is */
	uint8_t pieces;    /* of the name, which came since it was last different: a bit for each; 16: all, and now once more */
	/* Reception is never perfect. So a letter counts once it came twice in a row; those of a text at first at once. */
	char name[8], name2[8], text[64], text2[64]; /* 2: as it came last */
} rds;
static int other; /* looks in a row that saw stereo come or go */

/* Latin-1 for the RDS characters from 0x80 on; what it does not have becomes the letter without its accent */
static const char latin[8][17] = {
	"\xe1\xe0\xe9\xe8\xed\xec\xf3\xf2\xfa\xf9\xd1\xc7S\xdf\xa1I", "\xe2\xe4\xea\xeb\xee\xef\xf4\xf6\xfb\xfc\xf1\xe7sgii",
	"\xaa" "a\xa9%GenopE\xa3$<^>v", "\xba\xb9\xb2\xb3\xb1Inu\xb5\xbf\xf7\xb0\xbc\xbd\xbe\xa7",
	"\xc1\xc0\xc9\xc8\xcd\xcc\xd3\xd2\xda\xd9RCSZ\xd0L", "\xc2\xc4\xca\xcb\xce\xcf\xd4\xd6\xdb\xdcrcszdl",
	"\xc3\xc5\xc6Oy\xdd\xd5\xd8\xdeNRCSZT\xf0", "\xe3\xe5\xe6ow\xfd\xf5\xf8\xfenrcszt " };

static char letter(uint8_t c)
{
	char l = c < 0x80 ? (char)c : latin[c >> 4 & 7][c & 15];
	return (uint8_t)l >= 0xa0 || (l >= ' ' && l < 0x7f) || l == '\r' ? l : ' ';
}

void radio_letters(char *to, const char *s, int n)
{
	char *p = to;
	while (n && s[n - 1] == ' ')
		n--;
	for (int i = 0; i < n && s[i]; i++) {
		uint8_t c = (uint8_t)s[i];
		if (c == ' ' && p == to)
			continue;
		if (c >= 0x80)
			*p++ = (char)(0xc0 | c >> 6);
		*p++ = (char)(c < 0x80 ? c : 0x80 | (c & 0x3f));
	}
	*p = 0;
}

static void publish(char *to, const char *s, int n)
{
	char was[129];
	strcpy(was, to);
	radio_letters(to, s, n);
	if (strcmp(was, to))
		radio_rev++;
}

struct station *station_at(uint32_t khz)
{
	for (int i = 0; i < nstations; i++)
		if (STATION_KHZ(&stations[i]) == khz)
			return &stations[i];
	return 0;
}

/* two letters of a name or text */
static void piece(char *sure, char *last, unsigned two, int at_once)
{
	for (int i = 0; i < 2; i++, sure++, last++) {
		char c = letter((uint8_t)(i ? two : two >> 8));
		if (c == *last || (at_once && !*sure))
			*sure = c;
		*last = c;
	}
}

/* how many letters are sure, up to the end */
static int known(const char *sure, const char *last, int n)
{
	int i = 0;
	while (i < n && sure[i] && sure[i] == last[i] && sure[i] != '\r')
		i++;
	return i;
}

/* One group: the station's own number, what it is about, and two pairs of characters. */
static void rds_group(const uint16_t *g)
{
	int kind = g[1] >> 11;
	if (g[0] != radio_mark) { /* another station, or damaged and not noticed */
		radio_mark = g[0];
		return;
	}
	if (kind <= 1) { /* 0A, 0B: two characters of the name */
		int at = g[1] & 3, whole = known(rds.name, rds.name2, 8) == 8;
		piece(rds.name + 2 * at, rds.name2 + 2 * at, g[3], 0);
		int still = known(rds.name, rds.name2, 8) == 8;
		if (whole && !still) /* another name begins: many send a text this way. No mixture of both, please */
			rds.pieces = 0;
		rds.pieces |= (uint8_t)(1 << at);
		if (still && (rds.pieces & 15) == 15) {
			struct station *s = station_at(radio_khz);
			publish(radio_name, rds.name, 8);
			if (s && !s->name[0] && radio_name[0] && rds.pieces & 16) { /* the list keeps it, right or wrong: only what is really sure */
				memcpy(s->name, rds.name, 8);
				stations_new |= 1;
				radio_rev++;
			}
			rds.pieces = 16;
		}
	} else if (kind == 4) { /* 2A: four of the text */
		int at = (g[1] & 15) * 4, flag = 1 + (g[1] >> 4 & 1);
		if (rds.flag != flag) {
			rds.flag = (uint8_t)flag;
			memset(rds.text, 0, sizeof(rds.text) + sizeof(rds.text2));
			rds.at = rds.end = 0;
		}
		piece(rds.text + at, rds.text2 + at, g[2], 1);
		piece(rds.text + at + 2, rds.text2 + at + 2, g[3], 1);
		if (at + 4 > rds.end)
			rds.end = (uint8_t)(at + 4);
		int n = known(rds.text, rds.text2, 64);
		/* complete, and not half of the next: to its end mark, or it begins again */
		if (n == 64 || (rds.text[n] == '\r' && rds.text2[n] == '\r') || (at < rds.at && n == rds.end))
			publish(radio_text, rds.text, n);
		rds.at = (uint8_t)at;
	}
}

/* another station: nothing is known about it yet */
static void forget(void)
{
	radio_bars = radio_stereo = other = radio_mark = 0;
	radio_got = radio_lost = radio_raw[1] = 0;
	memset(&rds, 0, sizeof(rds));
	radio_text[0] = 0;
}

static void listen(void)
{
	static const uint8_t bar_at[4] = { 13, 21, 30, 40 }; /* without an antenna it says 5, for the player's own clock 14 */
	const uint16_t *r = radio_raw;
	int bars = 4, stereo = (r[0] & STEREO) != 0;
	while (bars && RADIO_STRENGTH < bar_at[bars - 1] + (bars > radio_bars ? 1 : -1)) /* not at every flicker, either */
		bars--;
	other = stereo == radio_stereo ? 0 : other + 1;
	if (other > 20)
		radio_stereo = stereo;
	if (bars != radio_bars || other > 20)
		radio_rev++;
	radio_bars = bars;
	if (!(r[0] & RDS_NEW) || !memcmp(rds.last, r + 2, 8))
		return;
	memcpy(rds.last, r + 2, 8);
	if (r[1] & DAMAGED) {
		radio_lost++;
	} else {
		radio_got++;
		rds_group(r + 2);
	}
}

/* ---------- tuning ---------- */

/* on from the other end beyond one, and only to channels of the region */
static uint32_t fit(uint32_t khz)
{
	uint32_t low = here()->low * FM_STEP, high = here()->high * FM_STEP;
	return khz < low ? high : khz > high ? low : khz - (khz - low) % (here()->step * FM_STEP);
}

static void moved(uint32_t khz)
{
	static uint32_t named; /* whose name it is */
	forget();
	radio_khz = fit(khz);
	if (named != radio_khz) /* after a pause it is still called that */
		radio_name[0] = 0;
	named = radio_khz;
	struct station *s = station_at(radio_khz);
	if (s)
		radio_letters(radio_name, s->name, 8);
}

/* nothing: what comes in where there is no station is a loud hiss */
void radio_tune(uint32_t khz, int nothing)
{
	moved(khz);
	radio_nothing = nothing;
	unset &= nothing;
	radio_rev++;
	if (radio_state == RADIO_OFF || radio_state == RADIO_WAKING || radio_state == RADIO_FAILED)
		return; /* that will be the first */
	wish = 0;
	put(4, playing && !nothing ? RUN | SOUND : RUN, place() | TUNE);
	enter(RADIO_TUNING);
}

/* ---------- searching: one channel after the other, as the original system does with this chip ---------- */

/* A strong station is seen beside its place, too: 100 kHz off almost as strong, 200 kHz off a good deal weaker. So the
 * strongest place in a row counts, and what is not clearly better this near to the station it began on is still that one. */
#define SETTLED   40     /* ms: before that the chip does not know yet whether there is a station.. */
#define MEASURED  120    /* ..and before that not how strong it is */
#define SILENCE   6      /* more than that is worth another look: where there is nothing it says 5 */
#define SHADOW    15     /* at 200 kHz: so much weaker, at least */
#define OWN_CLOCK 959    /* the player's own clock, 4 x 24 MHz, comes in there like a station without a sound, 14 strong.. */
#define OWN_CLOCK_MAX 22 /* ..so a real one has to be better */

static uint32_t from;        /* where it began, and it returns to if there is nothing */
static uint32_t end;         /* the last channel to be looked at */
uint32_t radio_found;        /* the best so far.. */
int radio_best;              /* ..and how strong that is */
static int row;              /* so many places in a row, each better than the last */
static int first;            /* how strong the station is that it began on */
static int dir;
static int apart, away;      /* in steps of 100 kHz: from the last channel, and from the first */
static int sure;             /* looks at this channel that saw a station, two for one that did not */

static void step(void)
{
	uint32_t was = radio_khz;
	radio_khz = fit(was + (uint32_t)(dir * here()->step * (int)FM_STEP));
	apart = (radio_khz > was) == (dir > 0) ? here()->step : 9; /* 9: around the end */
	away += apart;
	sure = 0;
	put(4, RUN, place() | TUNE);
	t0 = look_t = clock_ms();
}

static void around(void) /* all channels are to be looked at */
{
	end = radio_khz;
	row = radio_best = away = 0;
	step();
}

void radio_search(int d)
{
	if (radio_state == RADIO_OFF || radio_state == RADIO_FAILED)
		return;
	wish = d;
	if (radio_state != RADIO_SEARCHING && !radio_nothing && radio_khz != radio_found && (radio_state != RADIO_ON || clock_ms() - t0 < MEASURED))
		return; /* radio_poll() does it; what a search has found is measured already */
	wish = 0;
	if (radio_state != RADIO_SEARCHING)
		from = unset ? here()->low * FM_STEP : radio_khz;
	dir = d;
	first = RADIO_STATION ? RADIO_STRENGTH : 0;
	if (radio_khz == radio_found && radio_best > first) /* it was measured a moment ago */
		first = radio_best;
	radio_nothing = radio_name[0] = 0;
	forget();
	enter(RADIO_SEARCHING);
	around();
}

/* The chip has tuned to the next channel. */
static void judge(uint32_t gone)
{
	int n = RADIO_STRENGTH, more = radio_keen ? radio_keen + (n > SILENCE) : 0;
	if (gone < SETTLED)
		return;
	sure += RADIO_STATION ? 2 : -1;
	if (gone < MEASURED && sure > -2 * more) /* the chip sees a weak one only most of the time */
		return;
	if (sure <= 0 || (radio_khz / FM_STEP - OWN_CLOCK < 3 && n < OWN_CLOCK_MAX) || (away < 3 && n <= (away < 2 ? first + 2 : first - SHADOW)))
		n = 0;
	int over = row && (apart > 2 || n < radio_best + (apart == 2 ? SHADOW : row > 1)); /* the last one was the top */
	if (n && !over) {
		radio_best = n;
		radio_found = radio_khz;
		row++;
	}
	if (over || (row && radio_khz == end))
		radio_tune(radio_found, 0);
	else if (radio_khz != end)
		step();
	else if (radio_keen < 2 && guard_jack() == JACK_PHONES) {
		radio_keen = 2;
		around();
	} else {
		radio_tune(from, 1);
	}
}

/* ---------- */

static void quiet(void)
{
	if (radio_state == RADIO_SEARCHING)
		radio_khz = from; /* not where the search had got to: there is only noise */
	if (unset)
		radio_khz = 0;
	if (radio_state != RADIO_OFF)
		sound_close();
	chip_off();
	radio_state = RADIO_OFF;
}

void radio_start(void)
{
	if (radio_state != RADIO_OFF)
		return;
	silent = playing = told = wish = radio_keen = radio_nothing = 0;
	unset = !radio_khz;
	radio_found = 0;
	if (radio_khz)
		moved(radio_khz);
	sound_open();
	put(1, RESET, 0);
	enter(RADIO_WAKING);
}

int radio_keep(void)
{
	uint8_t was = set.radio;
	if (radio_khz && radio_state != RADIO_SEARCHING && !radio_nothing)
		set.radio = (uint8_t)(radio_khz / FM_STEP - here()->low + 1);
	return set.radio != was;
}

void radio_stop(void)
{
	tape_end();
	if (radio_state != RADIO_OFF)
		radio_keep();
	quiet();
	radio_rev++;
}

/* It is told to run, and a while later it hears something. Then it goes to its station, or looks for the first one of all */
static void wakes(uint32_t now, uint32_t gone)
{
	if (!told) {
		if (gone >= 50 && put(6, RUN, 0)) {
			told = 1;
			t0 = now;
		} else if (gone > 3000) {
			tape_end();
			enter(RADIO_FAILED);
		}
	} else if (gone > 600) {
		int d = wish;
		enter(RADIO_ON);
		if (radio_khz) {
			radio_tune(radio_khz, 0);
			wish = d;
		} else {
			radio_khz = fit(0); /* the first step leads to the lowest */
			radio_nothing = 1;
			radio_search(d ? d : 1);
		}
	}
}

void radio_poll(void)
{
	static const uint8_t every[] = { 0, 10, 10, 30, 10, 0 }; /* a group of RDS stays for 40 ms */
	uint32_t now = clock_ms(), gone = now - t0;
	if (!every[radio_state] || now - look_t < every[radio_state])
		return;
	/* A picture may be drawn between two looks. If the next one came too late, for the time since the last, it is waited for. */
	if (radio_state == RADIO_SEARCHING && gone < SETTLED && gone + now - look_t > SETTLED)
		while ((gone = (now = clock_ms()) - t0) < SETTLED)
			delay(1);
	look_t = now;
	if (radio_state == RADIO_WAKING) {
		wakes(now, gone);
		return;
	}
	/* Never ready, or nothing at all there, not even noise: it has lost its settings, as after a dip of the voltage */
	int well = look(radio_state == RADIO_ON ? 6 : 2), done = (radio_raw[0] & DONE) || gone >= 500;
	if (well)
		well = radio_state == RADIO_ON ? radio_raw[1] : radio_state == RADIO_TUNING || gone < 500 || (radio_raw[0] & DONE);
	if (!well) {
		if (++silent > 8) { /* begin again from the start */
			quiet();
			radio_start();
		}
		return;
	}
	silent = 0;
	switch (radio_state) {
	case RADIO_TUNING:
		if (!done)
			break;
		if (!playing)
			sound_play();
		playing = 1;
		put(2, radio_nothing ? RUN : RUN | SOUND, place());
		enter(RADIO_ON);
		break;
	case RADIO_SEARCHING:
		if (done)
			judge(gone);
		break;
	case RADIO_ON:
		listen();
		if (wish)
			radio_search(wish);
		if (playing && sound_at() < 0) {
			sound_close();
			sound_open();
			playing = 0;
			radio_tune(radio_khz, radio_nothing);
		}
	}
}

const int16_t *radio_piece(int *frames, int *last)
{
	int at = playing && radio_state != RADIO_OFF ? sound_at() : -1;
	if (at < 0 || at / RING_PIECE == *last)
		return 0;
	*last = at / RING_PIECE;
	*frames = RING_PIECE / 4;
	return (const int16_t *)(shared_buf + *last * RING_PIECE);
}
