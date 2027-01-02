/* See settings.h. What reads and writes them is in keep.c. */
#include "settings.h"
#include "alarm.h"
#include "bt.h"
#include "crash.h"
#include "guard.h"
#include "lists.h"
#include "load.h"
#include "nand.h"
#include "ui.h"

#define AS_NEW .vol = 12, .backlight = 7, .screen_off = 2, .clock = CLOCK_12H
struct settings set = { AS_NEW, .record = REC_QUALITY };

void settings_reset(void)
{
	set = (struct settings){ AS_NEW, .pos = set.pos, .secs = set.secs };
	jack_guard = 1;
	if (bt_cur < 0) /* else they are looked for the next time */
		bt_mark = 0;
	ui_set_theme(0);
}

uint32_t sum_until(const void *from, unsigned n)
{
	const uint8_t *p = from;
	uint32_t h = 2166136261u; /* FNV-1a */
	while (n--)
		h = (h ^ *p++) * 16777619u;
	return h;
}

/* To where all pictures are made, as nothing is drawn meanwhile */
int settings_code(void) { return load("NOCKEEPSCOD", strip, sizeof(strip)) != 0; }

static int always; /* write the file in any case: the health record matters */
void settings_save(void)
{
	if (ringing) /* the song that plays is that of an alarm: ringapp.c */
		return;
	/* it could be ten seconds (nand.h), and with such a battery the power may go away meanwhile */
	int later = always ? nand_due() && battery_weak() : save_later();
	if (!later)
		fav_save(); /* first: it works where settings_code() reads to (lists.h) */
	if (!settings_code())
		return;
	settings_write(later, always);
	always = 0;
	sim_strip("NOCKEEPSCOD");
}

void settings_last(int how)
{
	REC->how = (uint32_t)how;
	always = 1;
	settings_save();
}
