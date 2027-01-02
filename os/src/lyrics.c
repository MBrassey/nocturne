/* See lyrics.h. The file stays open as long as its song plays, and is read again whenever another line is due. So it may be of any
 * length, with its lines in any order, and winding is nothing special. */
#include <string.h>
#include "lyrics.h"
#include "lists.h"
#include "player.h"
#include "codec.h"
#include "hw.h"
#include "ui.h"

EXTRA int lyrics, lyrics_off;
static EXTRA struct {
	int from, until; /* when the line is sung, ms; from = -1: before the first */
	int offset;      /* all come so much earlier */
	int lines;       /* without times: so many share the length of the song. 0 = they have some */
	int now, n, timed;
	const char *p;   /* what is looked at */
	char text[256];
	union { char path[520], lent[2][260]; };
	FIL file;
} l;

char (*const lyrics_lent)[260] = l.lent;

static int now(void)
{
	uint32_t hz = song.hz ? song.hz : 1; /* not known before its first sound */
	int t = (int)(player_secs * 1000 + song.played % hz * 1000 / hz) + l.offset;
	return t < 0 ? 0 : t;
}

static uint32_t number(void)
{
	uint32_t v = 0, d;
	for (; (d = (uint32_t)*l.p - '0') < 10; l.p++)
		v = v * 10 + d;
	return v & 0xfffff;
}

/* "1:23.45]" in ms; -1 = that is no time */
static int time_of(void)
{
	uint32_t t = number() * 60, d;
	if (*l.p != ':')
		return -1;
	l.p++;
	t = (t + number()) * 1000;
	if (*l.p == '.' || *l.p == ':')
		for (uint32_t unit = 100; (d = (uint32_t)*++l.p - '0') < 10; unit /= 10)
			t += d * unit;
	l.timed = 1;
	return (int)t;
}
/* A line begins at time `at`. 1 = of all so far it is the one to be shown now */
static __attribute__((noinline)) int due(int at)
{
	if (at > l.now) {
		if (at < l.until)
			l.until = at;
		return 0;
	}
	if (at <= l.from)
		return 0;
	l.from = at;
	return 1;
}

/* 0 = there are no lines */
static int look(int t)
{
	l.now = t;
	l.from = -1;
	l.until = 0x7fffffff;
	l.n = l.timed = *l.text = 0;
	text_begin(&l.file, l.path);
	while (text_line()) {
		int hit = 0;
		l.p = WORK->line;
		if (*l.p != '[') {
			hit = due(l.lines ? (int)((uint32_t)l.n * (player_total_secs * 1000 / (uint32_t)l.lines)) : -1);
			l.n++;
		}
		while (*l.p == '[') { /* one line may have several times */
			l.p++;
			if (!memcmp(l.p, "offset:", 7)) {
				int minus = l.p[7] == '-';
				l.p += 7 + (l.p[7] < '0');
				l.offset = (int)number();
				if (minus)
					l.offset = -l.offset;
			} else {
				hit |= due(time_of());
			}
			while (*l.p && *l.p++ != ']')
				;
		}
		if (hit) {
			while (*l.p == ' ')
				l.p++;
			tag_text(l.text, sizeof(l.text), (const uint8_t *)l.p, sizeof(WORK->line));
		}
	}
	l.lines = l.timed ? 0 : l.n;
	/* First comes the title of the song, also when it is wound back there, and again when a line is long over. */
	int then = l.from + 10000;
	if (t < 3000)
		then = 3000;
	else if (l.from < 3000)
		l.from = 3000;
	if (t < 3000 || t >= then)
		*l.text = 0;
	if (t >= then)
		l.from = then;
	else if (then < l.until)
		l.until = then;
	return l.timed | l.n;
}
void lyrics_open(const char *path)
{
	strcpy(l.path, path);
	strcpy(strrchr(l.path, '.'), ".lrc");
	l.lines = l.offset = 0;
	lyrics = f_open(&l.file, l.path, FA_READ) == FR_OK && f_size(&l.file) < 1 << 17 && look(0)
		&& look((int)player_resume_secs * 1000 + l.offset); /* by now it is known how many there are: ready for the first picture */
}

int lyrics_tick(void)
{
	int t;
	if (!lyrics || ((t = now()) >= l.from && t < l.until))
		return 0;
	look(t);
	return 1;
}

const char *lyrics_now(void) { return lyrics && !lyrics_off && *l.text ? l.text : 0; }

/* It stands still at first and at last, and in between is about as fast as one sings. */
int lyrics_moved(int most)
{
	int all = (most + 116) * 22, at = now() - l.from;
	if (all > l.until - l.from)
		all = l.until - l.from;
	if ((unsigned)at > (unsigned)all)
		at = all;
	at = most * (6 * at - all) / (4 * all);
	return at < 0 ? 0 : at > most ? most : at;
}
