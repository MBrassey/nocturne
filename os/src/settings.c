/* See settings.h. They are kept twice: in a file, and, as there may be no place for one, in four registers of the
 * clock, which hold their contents as long as the battery is not quite empty. */
#include <stddef.h>
#include <string.h>
#include "settings.h"
#include "library.h"
#include "lists.h"
#include "player.h"
#include "shuffle.h"
#include "crash.h"
#include "guard.h"
#include "radio.h"
#include "bt.h"
#include "eq.h"
#include "ui.h"
#include "steps.h"
#include "power.h"
#include "nand.h"
#include "hw.h"
#include "kept.h"
#include "ff.h"
#include "fs.h"

#define AS_NEW .vol = 12, .backlight = 7, .screen_off = 2
struct settings set = { AS_NEW };

void settings_reset(void)
{
	set = (struct settings){ AS_NEW, .pos = set.pos, .secs = set.secs };
	jack_guard = 1;
	if (bt_cur < 0) /* else they are looked for the next time */
		bt_mark = 0;
	ui_set_theme(0);
}

/* ---------- the file /A02OS.CFG ---------- */

#define CFG_PATH "/A02OS.CFG"
#define CFG_MAGIC 0x41303243u /* "C20A" */
#define CFG_VER 6
struct cfg {
	uint32_t magic;
	uint8_t version, theme, vol, backlight, jack_guard, order_tone, screen_idle, bt_auto; /* two in a byte: 4 bits each, the first are the lower ones */
	uint16_t bt_mark, none[2];
	uint8_t turn, chime_off;
	uint32_t pos, secs : 24, radio : 8;
	char dir[256], name[256]; /* behind the end of dir: the song's number in the playlist, two bytes, and the list, as far as there is room */
	uint8_t bands[5], speed_region_limit /* 4, 2 and 2 bits */, photos_clock, language; /* 0 in a file from before there were any */
	uint32_t sum;
};
static struct cfg saved, now;

/* What is a number from 0 on: its place in the file, how many bits it has in the clock's registers, and, if it is one of `set`, its place
 * there and how large it may be. In the order of the registers: another order gets another KEPT_VER (kept.h), and tools/kept.py has the same list. */
#define IN_FILE(field, bit) 4 * offsetof(struct cfg, field) + (bit) / 2 /* counted by two bits */
#define IN_SET(field, most) offsetof(struct settings, field), most
#define ELSEWHERE 0, 0
static const struct { uint16_t at : 12, bits : 4; uint8_t to, most; } fields[] = {
	{ IN_FILE(vol, 0), 5, IN_SET(vol, VOLMAX) },
	{ IN_FILE(jack_guard, 0), 1, ELSEWHERE },
	{ IN_FILE(order_tone, 0), 3, ELSEWHERE }, /* order */
	{ IN_FILE(order_tone, 4), 4, IN_SET(tone, NTONES - 1) }, /* tone */
	{ IN_FILE(screen_idle, 0), 2, IN_SET(screen_off, NSCROFF - 1) }, /* scr_off */
	{ IN_FILE(screen_idle, 4), 2, IN_SET(idle_off, NIDLE - 1) }, /* idle */
	{ IN_FILE(bt_auto, 0), 1, IN_SET(bt_auto, 1) },
	{ IN_FILE(chime_off, 0), 1, IN_SET(chime_off, 1) },
	{ IN_FILE(bt_mark, 0), 12, ELSEWHERE },
	{ IN_FILE(bands[0], 0), 4, IN_SET(bands[0], 15) },
	{ IN_FILE(bands[1], 0), 4, IN_SET(bands[1], 15) },
	{ IN_FILE(bands[2], 0), 4, IN_SET(bands[2], 15) },
	{ IN_FILE(bands[3], 0), 4, IN_SET(bands[3], 15) },
	{ IN_FILE(bands[4], 0), 4, IN_SET(bands[4], 15) },
	{ IN_FILE(speed_region_limit, 6), 2, IN_SET(limit, 3) }, /* limit */
	{ IN_FILE(speed_region_limit, 0), 4, IN_SET(speed, 15) }, /* speed */
	{ IN_FILE(speed_region_limit, 4), 2, IN_SET(region, 3) }, /* region */
	{ IN_FILE(photos_clock, 0), 3, IN_SET(photos, 7) }, /* photos */
	{ IN_FILE(photos_clock, 4), 2, IN_SET(clock, 3) }, /* clock */
	{ IN_FILE(language, 0), 5, ELSEWHERE },
};
#define FIELDS (sizeof(fields) / sizeof(fields[0]))

/* n bits from the bit `at` on: read, or put there. It touches four bytes, so there have to be some behind the last ones. */
static uint32_t bits(void *of, uint32_t at, uint32_t n, int put, uint32_t v)
{
	uint8_t *p = (uint8_t *)of + at / 8;
	uint32_t w, mask = (1u << n) - 1;
	memcpy(&w, p, 4);
	at %= 8; /* with the bits, 32 at most */
	if (put) {
		w = (w & ~(mask << at)) | (v & mask) << at;
		memcpy(p, &w, 4);
	}
	return w >> at & mask;
}
static uint32_t in_file(struct cfg *c, uint32_t i, int put, uint32_t v) { return bits(c, fields[i].at * 2u, fields[i].bits, put, v); }

/* The file holds two copies, written in turn: losing power while writing one leaves the other.
 * After the settings comes the health record of this run and of the one before (crash.h). */
#define CFG_SLOT 1024u
static union {
	struct { struct cfg cfg; struct record run, before; };
	uint8_t sector[2][512];
} slot;
_Static_assert(sizeof(slot) == CFG_SLOT, "size");

uint32_t sum_until(const void *from, unsigned n)
{
	const uint8_t *p = from;
	uint32_t h = 2166136261u; /* FNV-1a */
	while (n--)
		h = (h ^ *p++) * 16777619u;
	return h;
}
static uint32_t cfg_sum(const struct cfg *c) { return sum_until(c, offsetof(struct cfg, sum)); }

/* The fifth form had seven other themes: the default one becomes the default of today, the others the colour nearest to them (tools/kept.py has
 * the same list). Up to version 0.6, in the fourth, the file ended before .bands, and had the whole address of the Bluetooth device. */
static int understood(struct cfg *c)
{
	uint32_t sum;
	memcpy(&sum, c->bands, 4);
	if (c->version == 4 && sum == sum_until(c, offsetof(struct cfg, bands))) {
		c->bt_mark = c->bt_mark | c->none[0] | c->none[1] ? bt_sum((const uint8_t *)&c->bt_mark) : 0;
		memset(c->bands, 0, offsetof(struct cfg, sum) - offsetof(struct cfg, bands));
	} else if (c->version < 5 || c->version > CFG_VER || c->sum != cfg_sum(c)) {
		return 0;
	}
	if (c->version < CFG_VER)
		c->theme = 0x93587510u >> 4 * (c->theme & 7) & 15;
	c->version = CFG_VER;
	return 1;
}

static void current(struct cfg *c)
{
	memset(c, 0, sizeof(*c));
	strcpy(c->dir, play_dir);
	char *list = c->dir + strlen(c->dir) + 1;
	memcpy(list, &np_idx, 2);
	strcpy(list + 2, play_list); /* what does not fit is lost to the fields behind it */
	strcpy(c->name, play_name);
	c->magic = CFG_MAGIC;
	c->version = CFG_VER;
	c->theme = (uint8_t)(theme_away ? NTHEMES : theme_idx);
	c->backlight = set.backlight;
	c->jack_guard = (uint8_t)jack_guard;
	c->order_tone = order_pack(set.shuffle, set.repeat);
	c->bt_mark = bt_mark;
	c->pos = set.pos;
	c->secs = set.secs & 0xffffff;
	c->radio = set.radio;
	for (uint32_t i = 0; i < FIELDS; i++)
		if (fields[i].most)
			in_file(c, i, 1, ((uint8_t *)&set)[fields[i].to]);
	c->turn = saved.turn;
	c->sum = cfg_sum(c);
}

static int cfg_read(FIL *f, struct cfg *c, uint32_t n)
{
	UINT br;
	return f_lseek(f, n * CFG_SLOT) == FR_OK && f_read(f, c, sizeof(*c), &br) == FR_OK && br == sizeof(*c) &&
		c->magic == CFG_MAGIC && understood(c);
}

/* to `now`; 0 = there is none, or a damaged one */
static int file_read(void)
{
	FIL f;
	UINT br;
	const char *p = own_file(CFG_PATH);
	int here = p && f_open(&f, p, FA_READ) == FR_OK;
	saved.magic = 0; /* what another card had says nothing about this one */
	if (!here && (!HAS(CARD) || f_open(&f, CFG_PATH, FA_READ) != FR_OK)) /* up to version 0.6 it was always there */
		return 0;
	int a = cfg_read(&f, &now, 0), b = cfg_read(&f, &saved, 1);
	int newer = b && (!a || (int8_t)(saved.turn - now.turn) > 0);
	if (LAST->magic != REC_MAGIC && (a || b) && f_lseek(&f, (uint32_t)newer * CFG_SLOT) == FR_OK
		&& f_read(&f, &slot, sizeof(slot), &br) == FR_OK && br == sizeof(slot) && slot.run.magic == REC_MAGIC) {
		*LAST = slot.run;
		LAST->from_card = 1;
	}
	f_close(&f);
	if (newer)
		now = saved;
	now.dir[255] = now.name[255] = 0;
	saved = now;
	if (!here)
		saved.magic = 0; /* so that it is written here, too */
	return a || b;
}

/* 1 = the file says what `now` does */
static int file_write(int always)
{
	FIL f;
	UINT bw;
	steps_day(); /* that has a file of its own */
	const char *p = own_file(CFG_PATH);
	if (!p)
		return 0;
	if (!always && !memcmp(&now, &saved, sizeof(now)))
		return 1;
	if (f_open(&f, p, FA_WRITE | FA_OPEN_ALWAYS) != FR_OK)
		return 0;
	FSIZE_t was = f_size(&f);
	/* A new file begins with the first copy: before the second would lie whatever the storage held there,
	 * even the settings of a file deleted earlier. */
	now.turn = (uint8_t)(now.turn + 1 + (!was && !(now.turn & 1)));
	now.sum = cfg_sum(&now);
	slot.cfg = now;
	slot.run = *REC;
	slot.before = *LAST;
	uint32_t at = (now.turn & 1) * CFG_SLOT;
	if (was < at + CFG_SLOT) { /* it grows, step by step: else FatFs writes all this at once, or when the song reads on, which has no time for it */
		f_unload(f.obj.fs);
		player_fill();
		f_lseek(&f, at + CFG_SLOT); /* takes the room */
		f_unload(f.obj.fs);
	}
	FRESULT r = f_lseek(&f, at);
	for (int i = 0; i < 2 && r == FR_OK; i++) { /* that may take long: the music gets its turn after each sector */
		player_fill();
		r = f_write(&f, slot.sector[i], 512, &bw);
		if (r == FR_OK && bw < 512)
			r = FR_DENIED; /* it is full */
	}
	player_fill();
	if (f_done(&f, was) != FR_OK || r != FR_OK)
		return 0;
	saved = now;
	return 1;
}

/* ---------- the clock's registers ---------- */

#define KEPT(i) REG(KEPT_AT(i))
static uint32_t kept[4 + 1]; /* for bits() */
static uint32_t at; /* bit */

/* the next n bits: written, or with put = 0 read */
static uint32_t field(int put, uint32_t n, uint32_t v)
{
	at += n;
	return bits(kept, at - n, n, put, v);
}

/* A quarter of an hour in steps of 4 seconds, four hours in steps of 32: near enough to go on from. */
#define FINE 2048u
static uint32_t secs_pack(uint32_t s) { return s < FINE ? s / 4 : s < 512 * 32 ? 512 + s / 32 : 1023; }
static uint32_t secs_unpack(uint32_t v) { return v < 512 ? v * 4 : (v - 512) * 32; }

/* `now` to the registers or back. alone: these are newer than any file; song: song_sum() */
static uint32_t kept_fields(int put, uint32_t *alone, uint32_t *song)
{
	at = CHECK_BITS;
	uint32_t look = field(put, LOOK_BITS, now.theme * LEVELS + now.backlight);
	now.theme = (uint8_t)(look / LEVELS);
	now.backlight = (uint8_t)(look % LEVELS);
	for (uint32_t i = 0; i < FIELDS; i++)
		in_file(&now, i, 1, field(put, fields[i].bits, in_file(&now, i, 0, 0)));
	now.secs = secs_unpack(field(put, 10, secs_pack(now.secs))) & 0xffffff;
	*alone = field(put, 1, *alone);
	*song = field(put, SONG_BITS, *song >> (32 - SONG_BITS)) << (32 - SONG_BITS);
	now.radio = field(put, 8, now.radio) & 0xff;
	return kept_check(kept, KEPT_VER);
}

static void kept_write(uint32_t alone)
{
	uint32_t song = play_name[0] && store_of(play_dir) == OWN ? song_sum(play_dir, play_name) : 0; /* the card has its file */
	memset(kept, 0, sizeof(kept));
	kept[0] |= kept_fields(1, &alone, &song);
	int news = 0;
	for (int i = 0; i < 4; i++)
		if (KEPT(i) != kept[i]) {
			lasting(KEPT_AT(i), kept[i]);
			news = 1;
		}
	if (news)
		rtc_keep();
}

/* ---------- */

/* Values are range-checked: neither file nor registers need be from this version. */
static void apply(void)
{
	if (now.theme <= NTHEMES) {
		ui_set_theme(now.theme);
		ui_custom_done();
	}
	for (uint32_t i = 0; i < FIELDS; i++) {
		uint32_t v = in_file(&now, i, 0, 0);
		if (v <= fields[i].most && fields[i].most)
			((uint8_t *)&set)[fields[i].to] = (uint8_t)v;
	}
	if (now.backlight >= 2 && now.backlight <= 10)
		set.backlight = now.backlight;
	if ((now.order_tone & 15) < NORDERS) {
		int s, r;
		order_unpack(now.order_tone & 15, &s, &r);
		set.shuffle = (uint8_t)s;
		set.repeat = (uint8_t)r;
	}
	jack_guard = now.jack_guard != 0;
	if (now.radio <= regions[set.region].high - regions[set.region].low + 1)
		set.radio = now.radio;
	bt_mark = now.bt_mark ? bt_short(now.bt_mark) : 0; /* files up to version 0.7 have two bits more */
}

/* Whenever a card is started. Only the first time the settings: later the player's own state is the newer one, but
 * the place in a song on the card is known to its file alone. */
int settings_load(void)
{
	static int done;
	uint32_t alone = 0, song = 0;
	int good = 0;
	if (!done) {
		for (int i = 0; i < 4; i++)
			kept[i] = KEPT(i);
		memset(&now, 0, sizeof(now));
		good = kept_fields(0, &alone, &song) == (kept[0] & ((1u << CHECK_BITS) - 1));
		if (good)
			apply();
	}
	uint32_t secs = now.secs;
	alone &= good;
	song *= good;
	int file = file_read();
	if (file && !done && !alone)
		apply();
	if (play_name[0]) {
		;
	} else if (file && !(alone && song)) {
		strcpy(play_dir, now.dir);
		strcpy(play_name, now.name);
		const char *list = now.dir + strlen(now.dir) + 1;
		uint16_t n;
		memcpy(&n, list, 2);
		np_idx = n;
		strcpy(play_list, list + 2);
		set.pos = now.pos;
		set.secs = now.secs;
	} else if (song && song_find(song, ~0u << (32 - SONG_BITS), 1500)) { /* the player is starting meanwhile */
		song_take();
		set.pos = 0;
		set.secs = secs;
	}
	done |= good | file;
	return good | file;
}

static int always; /* write the file in any case: the health record matters */
void settings_save(void)
{
	int later = always ? nand_due() && battery_weak() : save_later(); /* it could be ten seconds (nand.h), and with such a battery the power may go away meanwhile */
	if (!later)
		fav_save();
	current(&now);
	int in_file = later ? !memcmp(&now, &saved, sizeof(now)) : file_write(always);
	always = 0;
	kept_write(!in_file || nand_closed()); /* then it is on the card, and after a new start the older one in the player counts */
}

void settings_last(int how)
{
	REC->how = (uint32_t)how;
	always = 1;
	settings_save();
}
