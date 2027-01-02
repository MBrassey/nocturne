/* What reads and writes the settings (settings.h). They are kept twice: in a file, and, as there may be no place for one, in four registers of
 * the clock, which hold their contents as long as the battery is not quite empty.
 *
 * All of it is a part of the system that is read when it is needed, to where pictures are made (link.ld): it is there after settings_code(),
 * and as long as nothing is drawn. Its variables stay. */
#include <stddef.h>
#include <string.h>
#include "settings.h"
#include "alarm.h"
#include "library.h"
#include "lists.h"
#include "places.h"
#include "player.h"
#include "shuffle.h"
#include "crash.h"
#include "guard.h"
#include "radio.h"
#include "bt.h"
#include "eq.h"
#include "ui.h"
#define STEPS_KEEP __attribute__((noinline))
#include "steps_keep.h"
#include "power.h"
#include "nand.h"
#include "hw.h"
#include "kept.h"
#include "lang.h"
#include "ff.h"
#include "fs.h"

/* ---------- the file /A02OS.CFG ---------- */

#define CFG_PATH "/A02OS.CFG"
#define CFG_MAGIC 0x41303243u /* "C20A" */
#define CFG_VER 6
struct cfg {
	uint32_t magic;
	uint8_t version, theme, vol, backlight, jack_guard, order_tone, screen_idle, bt_auto; /* two in a byte: 4 bits each, the first are the lower ones */
	uint16_t bt_mark, usual, none; /* usual: 0 in a file from before am and pm were */
	uint8_t turn, chime_off;
	uint32_t pos, secs : 24, radio : 8;
	char dir[256], name[256]; /* behind the end of dir: the song's number in the playlist, two bytes, and the list, as far as there is room */
	uint8_t bands[5], speed_region_limit /* 4, 2 and 2 bits */, photos_clock, language; /* 0 in a file from before there were any */
	uint32_t sum;
};
static struct cfg now;
static struct { uint32_t sum; uint8_t there, turn; } saved; /* what the file says: `now` as it was then has this sum; there: 0 = it has to be written */

/* What is a number from 0 on: its place in the file, how many bits it has in the clock's registers, and, if it is one of `set`, its place
 * there and how large it may be. In the order of the registers: another order gets another KEPT_VER (kept.h), and tools/kept.py has the same list. */
#define IN_FILE(field, bit) 8 * offsetof(struct cfg, field) + (bit)
#define IN_SET(field, most) offsetof(struct settings, field), most
#define ELSEWHERE 0, 0
static const struct { uint16_t at : 13, bits : 3; uint8_t to, most; } fields[] = {
	{ IN_FILE(vol, 0), 5, IN_SET(vol, VOLMAX) },
	{ IN_FILE(jack_guard, 0), 1, ELSEWHERE },
	{ IN_FILE(order_tone, 0), 3, ELSEWHERE }, /* order */
	{ IN_FILE(order_tone, 4), 4, IN_SET(tone, NTONES - 1) }, /* tone */
	{ IN_FILE(screen_idle, 0), 2, IN_SET(screen_off, NSCROFF - 1) }, /* scr_off */
	{ IN_FILE(screen_idle, 4), 2, IN_SET(idle_off, NIDLE - 1) }, /* idle */
	{ IN_FILE(bt_auto, 0), 1, IN_SET(bt_auto, 1) },
	{ IN_FILE(chime_off, 0), 1, IN_SET(chime_off, 1) },
	{ IN_FILE(chime_off, 4), 1, IN_SET(charge_dark, 1) }, /* charge_dark */
	{ IN_FILE(bt_mark, 0), 6, ELSEWHERE },
	{ IN_FILE(bt_mark, 6), 6, ELSEWHERE },
	{ IN_FILE(bands[0], 0), 4, IN_SET(bands[0], 15) },
	{ IN_FILE(bands[1], 0), 4, IN_SET(bands[1], 15) },
	{ IN_FILE(bands[2], 0), 4, IN_SET(bands[2], 15) },
	{ IN_FILE(bands[3], 0), 4, IN_SET(bands[3], 15) },
	{ IN_FILE(bands[4], 0), 4, IN_SET(bands[4], 15) },
	{ IN_FILE(speed_region_limit, 6), 2, IN_SET(limit, 3) }, /* limit */
	{ IN_FILE(speed_region_limit, 0), 3, IN_SET(speed, TEMPOS - 1) }, /* speed */
	{ IN_FILE(speed_region_limit, 3), 1, IN_SET(viz, 1) }, /* viz */
	{ IN_FILE(speed_region_limit, 4), 2, IN_SET(region, 3) }, /* region */
	{ IN_FILE(photos_clock, 0), 3, IN_SET(photos, 7) }, /* photos */
	{ IN_FILE(photos_clock, 4), 2, IN_SET(clock, 3) }, /* clock */
	{ IN_FILE(language, 0), 5, IN_SET(language, 31) },
	{ IN_FILE(bt_auto, 4), 4, IN_SET(record, 15) }, /* this one is in the file alone */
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
static uint32_t in_file(struct cfg *c, uint32_t i, int put, uint32_t v) { return bits(c, fields[i].at, fields[i].bits, put, v); }

/* The file holds two copies, written in turn: losing power while writing one leaves the other.
 * After the settings comes the health record of this run and of the one before (crash.h), then zeros. */
#define CFG_SLOT 1024u
#define CFG_REST (CFG_SLOT - sizeof(struct cfg) - 2 * sizeof(struct record))
_Static_assert(sizeof(struct cfg) >= 512 && CFG_REST % 24 == 0, "file_write()");

static uint32_t cfg_sum(const struct cfg *c) { return sum_until(c, offsetof(struct cfg, sum)); }

/* The fifth form had seven other themes: the default one becomes the default of today, the others the colour nearest to them (tools/kept.py has
 * the same list). Up to version 0.6, in the fourth, the file ended before .bands, and had the whole address of the Bluetooth device. And up to 0.9 every
 * player began with 24 hours: am and pm come once, where people are used to them. Whoever wants 24 hours after that keeps them. */
static int understood(struct cfg *c)
{
	uint32_t sum;
	memcpy(&sum, c->bands, 4);
	if (c->version == 4 && sum == sum_until(c, offsetof(struct cfg, bands))) {
		c->bt_mark = c->bt_mark | c->usual | c->none ? bt_sum((const uint8_t *)&c->bt_mark) : 0;
		c->usual = 0;
		memset(c->bands, 0, offsetof(struct cfg, sum) - offsetof(struct cfg, bands));
	} else if (c->version < 5 || c->version > CFG_VER || c->sum != cfg_sum(c)) {
		return 0;
	}
	if (c->version < CFG_VER)
		c->theme = 0x93587510u >> 4 * (c->theme & 7) & 15;
	if (!c->usual)
		c->photos_clock |= (uint8_t)((AM_PM_IN >> (c->language & 31) & CLOCK_12H) << 4);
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
	c->usual = 1;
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

static int cfg_read(FIL *f, uint32_t n)
{
	UINT br;
	return f_lseek(f, n * CFG_SLOT) == FR_OK && f_read(f, &now, sizeof(now), &br) == FR_OK && br == sizeof(now) &&
		now.magic == CFG_MAGIC && understood(&now);
}

/* to `now`; 0 = there is none, or a damaged one */
static int file_read(void)
{
	FIL f;
	UINT br;
	struct record run;
	FRESULT r = own_open(&f, CFG_PATH, FA_READ);
	saved.there = 0; /* what another card had says nothing about this one */
	if (r && (r != FR_NO_FILE || f_open(&f, CFG_PATH, FA_READ) != FR_OK)) /* up to version 0.9.0 it was on the card */
		return 0;
	int good = cfg_read(&f, 0), turn = now.turn, second = cfg_read(&f, 1);
	if (second && good)
		second = (int8_t)(now.turn - turn) > 0;
	if (good && !second)
		good = cfg_read(&f, 0); /* once more: there is memory for only one of them */
	good |= second;
	if (LAST->magic != REC_MAGIC && good && f_lseek(&f, (uint32_t)second * CFG_SLOT + sizeof(now)) == FR_OK
		&& f_read(&f, &run, sizeof(run), &br) == FR_OK && br == sizeof(run) && run.magic == REC_MAGIC) {
		*LAST = run;
		LAST->from_card = 1;
	}
	f_close(&f);
	now.dir[255] = now.name[255] = 0;
	saved.sum = now.sum;
	saved.turn = now.turn;
	saved.there = !r && good; /* else it is written here, too */
	return good;
}

/* After current(): a difference that the sum does not show happens once in four billion times, and is saved with the next one */
static int as_saved(void) { return saved.there && saved.sum == now.sum; }

/* as_saved() says whether that went well */
static void file_write(int always)
{
	FIL f;
	UINT bw, all;
	const uint32_t none[6] = { 0 };
	steps_day(always ? ~0u : 100); /* that has a file of its own */
	if ((!always && as_saved()) || own_open(&f, CFG_PATH, FA_WRITE | FA_OPEN_ALWAYS) != FR_OK)
		return;
	FSIZE_t was = f_size(&f);
	/* A new file begins with the first copy: before the second would lie whatever the storage held there,
	 * even the settings of a file deleted earlier. */
	now.turn = (uint8_t)(now.turn + 1 + (!was && !(now.turn & 1)));
	saved.turn = (uint8_t)(now.turn - 1); /* should this fail, the next try gets the same number: a lower one would count as the older copy */
	saved.there = 0; /* ..and whether it is there after all, nobody knows */
	now.sum = cfg_sum(&now);
	uint32_t at = (now.turn & 1) * CFG_SLOT;
	/* It grows, step by step: else FatFs writes all this at once, or when the song reads on, which has no time for it. What lies in the new room may
	 * be old settings. They never count: should a write fail now, done() of diskio.c closes the file, and it stays as long as it was. */
	if (was < at + CFG_SLOT) {
		song_first(f.obj.fs);
		f_lseek(&f, at + CFG_SLOT); /* takes the room */
		f_unload(f.obj.fs);
	}
	f_lseek(&f, at);
	song_first(f.obj.fs); /* that may take long: the music gets its turn after each sector */
	f_write(&f, &now, 512, &all);
	song_first(f.obj.fs);
	/* The second one FatFs puts together where it has a sector in memory anyway. After a fault it does nothing more with this file; it may also be full */
	f_write(&f, (const uint8_t *)&now + 512, sizeof(now) - 512, &bw);
	all += bw;
	f_write(&f, (const void *)REC, sizeof(*REC), &bw);
	all += bw;
	f_write(&f, (const void *)LAST, sizeof(*LAST), &bw);
	all += bw;
	for (uint32_t i = 0; i < CFG_REST / sizeof(none); i++) {
		f_write(&f, none, sizeof(none), &bw);
		all += bw;
	}
	if (f_unload(f.obj.fs)) /* else it would be written right before the folder. Whatever comes after a fault here does not know of it */
		all = 0;
	song_first(f.obj.fs);
	if (f_done(&f, was) != FR_OK || all < CFG_SLOT)
		return;
	saved.sum = now.sum;
	saved.turn = now.turn;
	saved.there = 1;
}

/* ---------- the clock's registers ---------- */

#define KEPT(i) REG(KEPT_AT(i))
static uint32_t kept[4 + 1]; /* for bits() */
static uint32_t at; /* bit */
static uint32_t known; /* 0 = nobody has looked yet; KEPT_VER: what is set comes from a file, or is in one; KEPT_NEW: it began with the defaults, as there
                        * was no file, or none that could be read */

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

static __attribute__((noinline)) uint32_t kept_sum(uint32_t version) { return kept_check(kept, version); }

/* `now` to the registers or back. alone: these are newer than any file; song: song_sum() */
static void kept_fields(int put, uint32_t *alone, uint32_t *song)
{
	at = CHECK_BITS;
	uint32_t look = field(put, LOOK_BITS, now.theme * LEVELS + now.backlight);
	now.theme = (uint8_t)(look / LEVELS);
	now.backlight = (uint8_t)(look % LEVELS);
	for (uint32_t i = 0; i < FIELDS - 1; i++)
		in_file(&now, i, 1, field(put, fields[i].bits, in_file(&now, i, 0, 0)));
	now.secs = secs_unpack(field(put, 10, secs_pack(now.secs))) & 0xffffff;
	*alone = field(put, 1, *alone);
	*song = field(put, SONG_BITS, *song >> (32 - SONG_BITS)) << (32 - SONG_BITS);
	now.radio = field(put, 8, now.radio) & 0xff;
}

static void kept_write(uint32_t alone)
{
	uint32_t song = play_name[0] && store_of(play_dir) == OWN ? song_sum(play_dir, play_name) : 0; /* the card has its file */
	memset(kept, 0, sizeof(kept));
	kept_fields(1, &alone, &song);
	kept[0] |= kept_sum(known);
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

/* To `now`, and what kept_fields() says beside that; 0 = there is nothing in them, or something damaged */
static int kept_read(uint32_t *alone, uint32_t *song)
{
	for (int i = 0; i < 4; i++)
		kept[i] = KEPT(i);
	memset(&now, 0, sizeof(now));
	now.bt_auto = REC_QUALITY << 4; /* the registers do not have it */
	kept_fields(0, alone, song);
	uint32_t sum = kept[0] & ((1u << CHECK_BITS) - 1);
	known = sum == kept_sum(KEPT_VER) ? KEPT_VER : KEPT_NEW;
	return sum == kept_sum(known);
}

/* The song in the file, its place there, and the list that it came from */
static void song_of_file(void)
{
	strcpy(play_dir, now.dir);
	strcpy(play_name, now.name);
	const char *list = now.dir + strlen(now.dir) + 1;
	uint16_t n;
	memcpy(&n, list, 2);
	np_idx = n;
	strcpy(play_list, list + 2);
	set.pos = now.pos;
	set.secs = now.secs;
}

/* A computer may have moved or deleted it meanwhile. An error says nothing about that */
static int song_is_gone(void)
{
	FIL f;
	if (!HAS(store_of(play_dir)))
		return 0;
	path_join(now.dir, play_dir, play_name); /* that fits: .name is behind it */
	FRESULT r = f_open(&f, now.dir, FA_READ);
	return r == FR_NO_FILE || r == FR_NO_PATH;
}

/* Whenever a card is started. Only the first time the settings: later the player's own state is the newer one, but
 * the place in a song on the card is known to its file alone. What has begun with the defaults gives way to any file. */
int settings_load(uint32_t *find)
{
	uint32_t alone = 1, song = 0;
	int good = !known && kept_read(&alone, &song);
	if (good)
		apply();
	uint32_t secs = now.secs;
	if (known != KEPT_VER)
		alone = 0;
	song *= good;
	set.record &= (uint8_t)~REC_REFUSED;
	int file = file_read();
	if (file && !alone)
		apply();
	else if (file && (set.record & REC_QUALITY) == REC_QUALITY)
		set.record = now.bt_auto >> 4; /* nobody has chosen it since the start */
	if (!play_name[0] && file && !(alone && song)) {
		song_of_file();
	} else if (!play_name[0] && song) { /* it goes on there, if there is such a song */
		*find = song;
		set.pos = 0;
		set.secs = secs;
	}
	if (play_name[0] && song_is_gone())
		play_name[0] = 0;
	if (file)
		known = KEPT_VER;
	return good | file;
}

void settings_write(int later, int always)
{
	if (!later)
		places_save();
	if (!known) /* what reads them could not be read itself (card_start()): then they stay as they are, wherever they are */
		return;
	current(&now);
	if (!later)
		file_write(always);
	int in_file = as_saved();
	if (in_file)
		known = KEPT_VER;
	kept_write(!in_file || nand_closed() < 0); /* then it is on the card, and the older one in the player may count again */
}
