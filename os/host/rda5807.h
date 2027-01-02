/* A model of the radio chip for tests: its registers, the stations of some places, and what they send along. It is no kinder than the
 * real one. A strong station is seen beside its place, too; how strong it is shows only after a while; a weak one comes and goes, and
 * half of what it sends is damaged, now and then without anybody noticing; and after a dip of the voltage it still answers, but
 * has forgotten everything. Needs clock_ms(). */
#include <stdint.h>
#include <string.h>

struct fm_station { int khz, strength; const char *name, *text; }; /* a name of 16: it changes between two */
#define FM_TEXT "\xe1" "rhus now, always there for you, all through the night until dawn" /* \xe1: a letter with something above it */
static const struct fm_station fm_home[] = {
	{ 88300, 34, "WAVE 88 ", "Jazz at night: Blue Hour Trio - Lantern" }, { 91500, 26, "", "" },
	{ 101900, 52, "NIGHT FM", "Now: Zo\x82 Lune - Nuit claire" }, { 107100, 41, "  107.1 ", FM_TEXT }, { 0 } };
static const struct fm_station fm_city[] = {
	{ 87600, 44, "RADIO 1 ", "" }, { 88000, 61, "SUNRISE ", "Good morning" }, { 89200, 38, "KULTUR  ", FM_TEXT }, { 90100, 57, "NOW PLAYJAZZ FM ", "" },
	{ 91400, 24, "CAMPUS  ", "" }, { 92000, 49, "NEWS 24 ", "Traffic" }, { 93300, 66, "CITY    ", "" }, { 94000, 35, "KLASSIK ", "Schubert: D 960" },
	{ 95100, 30, "", "" }, { 96000, 45, "GOLD    ", "On top of the player's own clock" }, { 96800, 53, "ROCK FM ", "" }, { 97700, 40, "WELLE   ", "" }, { 98500, 62, "ENERGY  ", FM_TEXT },
	{ 99200, 40, "NORD    ", "" }, { 99400, 47, "S\xd9""D     ", "" }, { 100600, 51, "HIT 100 ", "" }, { 101300, 29, "UNI     ", "" }, { 102500, 58, "DANCE   ", "" },
	{ 103700, 36, "OLDIES  ", "" }, { 104600, 55, "PLANET  ", "" }, { 105500, 42, "BERG    ", "" }, { 106400, 60, "METRO   ", "" }, { 108000, 48, "LAST ONE", "" }, { 0 } };
static const struct fm_station fm_america[] = {
	{ 87900, 40, "", "" }, { 88500, 47, "WNYC    ", "" }, { 92300, 59, "NOW PLAY SONG 1 ", "" }, { 95900, 38, "WPLJ    ", "" }, { 97100, 61, "HOT 97  ", FM_TEXT }, { 100300, 55, "Z100    ", "" },
	{ 104300, 50, "Q104.3  ", "" }, { 107900, 33, "", "" }, { 0 } };
static const struct fm_station fm_japan[] = {
	{ 76100, 44, "", "" }, { 80000, 60, "", "" }, { 81300, 57, "", "" }, { 90500, 39, "", "" }, { 94900, 31, "", "" }, { 0 } };
static const struct fm_station fm_far[] = { { 89700, 13, "FAR AWAY", "Hello out there" }, { 103200, 17, "ISLAND  ", "" }, { 0 } };
static const struct fm_station *fm_place = fm_home;

static int fm_antenna = 1, fm_gone; /* antenna: 0 = no headphones in; gone: the chip does not answer */
static int fm_fading;               /* the stations come and go, as in a pocket */
static int fm_text;                 /* 1 = the stations sent another text */
static uint16_t fm_reg[16];
static uint32_t fm_since, fm_woke, fm_done; /* tuned; switched on; when it will be done */

static int fm_khz(void) /* where it is tuned to */
{
	static const int base[4] = { 87000, 76000, 76000, 65000 }, step[4] = { 100, 200, 50, 25 };
	return base[fm_reg[3] >> 2 & 3] + (fm_reg[3] >> 6) * step[fm_reg[3] & 3];
}

static uint32_t fm_luck(uint32_t of)
{
	uint32_t h = of * 2654435769u;
	h = (h ^ h >> 15) * 2246822519u;
	return h ^ h >> 13;
}
static uint32_t fm_dice(uint32_t what) { return fm_luck(clock_ms() / 30 * 31 + what); } /* the same within 30 ms */

/* how strong it is there, and whose */
static int fm_level(int khz, const struct fm_station **who)
{
	static const uint8_t beside[3] = { 0, 9, 28 };
	int most = 4 + (int)(fm_dice((uint32_t)khz) % 3);
	*who = 0;
	if (khz >= 95900 && khz <= 96100) /* the player's own clock */
		most = khz == 96000 ? 14 : 12;
	for (const struct fm_station *s = fm_place; fm_antenna && s->khz; s++) {
		int d = khz < s->khz ? s->khz - khz : khz - s->khz, n = s->strength;
		if (fm_fading)
			n -= (int)(clock_ms() / 100 % 60 < 30 ? clock_ms() / 100 % 30 : 30 - clock_ms() / 100 % 30) * 2 / 3;
		if (d <= 200 && n - beside[d / 100] > most) {
			most = n - beside[d / 100];
			*who = d ? 0 : s;
		}
	}
	return most;
}

static int fm_sounds(void) { return (fm_reg[2] & 0xc001) == 0xc001 && (fm_reg[5] & 15) && !fm_done; }
static const struct fm_station *fm_now(void) { const struct fm_station *s; fm_level(fm_khz(), &s); return s; }

static void fm_step(void)
{
	uint32_t now = clock_ms();
	const struct fm_station *s;
	if (!(fm_reg[2] & 1)) /* asleep */
		return;
	if (fm_done && (int32_t)(now - fm_done) >= 0) {
		fm_done = 0;
		fm_reg[3] &= 0xffef;
		fm_reg[10] = (uint16_t)(0x4000 | fm_reg[3] >> 6);
	}
	int gone = (int)(now - fm_since), n = gone / 88, level = fm_level(fm_khz(), &s), there;
	there = !fm_done && gone > 30 && level >= 6 + (fm_reg[5] >> 8 & 15) && (level > 17 || fm_dice(1) % 8);
	fm_reg[10] &= 0x7bff;
	fm_reg[11] = (uint16_t)((level * (gone > 100 ? 100 : gone) / 100) << 9 | (there ? 0x180 : 0x80));
	if (fm_done || !s || gone < 300)
		return;
	if (level > 28 ? s->name[0] != 0 : (int)(fm_dice(2) % 2))
		fm_reg[10] |= 0x0400;
	if (!s->name[0] || gone % 88 > 40 || !(fm_reg[2] & 8))
		return;
	const char *text = fm_text ? "Another song now" : s->text, *name = strlen(s->name) > 8 && gone / 5000 % 2 ? s->name + 8 : s->name;
	uint32_t luck = fm_luck((fm_since + (uint32_t)n) * 4096 + (uint32_t)s->khz / 100);
	fm_reg[10] |= 0x8000;
	fm_reg[12] = (uint16_t)(0x1000 + s->khz / 100 * 7);
	int k = n - n / 7;
	if (n % 7 == 6) { /* something else, the time: else one who looks in a steady rhythm could miss the same piece for ever */
		fm_reg[13] = 0x4401;
		fm_reg[14] = 0x5a5a;
		fm_reg[15] = 0x4142;
	} else if (k % 3 || !text[0]) { /* two characters of the name */
		int at = k / 3 * 2 + k % 3 - 1;
		at = at < 0 ? 3 : at % 4;
		fm_reg[13] = (uint16_t)(0x0400 | at);
		fm_reg[14] = 0xe0cd;
		fm_reg[15] = (uint16_t)((uint8_t)name[at * 2] << 8 | (uint8_t)name[at * 2 + 1]);
	} else { /* four of the text */
		int len = (int)strlen(text), at = k / 3 % (len / 4 + (len < 64));
		uint8_t c[4];
		for (int i = 0; i < 4; i++)
			c[i] = (uint8_t)(at * 4 + i < len ? text[at * 4 + i] : at * 4 + i == len ? '\r' : ' ');
		fm_reg[13] = (uint16_t)(0x2400 | fm_text << 4 | at);
		fm_reg[14] = (uint16_t)(c[0] << 8 | c[1]);
		fm_reg[15] = (uint16_t)(c[2] << 8 | c[3]);
	}
	if (luck % 100 < (level < 20 ? 45u : level < 30 ? 20 : 8)) { /* damaged beyond repair, and known to be */
		fm_reg[11] |= luck & 0x1000 ? 3 : 12;
		fm_reg[12 + (luck >> 16) % 4] ^= (uint16_t)(luck >> 13 | 1);
	} else if ((luck >> 8) % 100 < (level < 20 ? 20u : level < 30 ? 8 : 3)) { /* or not known: of the letters the chip says nothing */
		fm_reg[14 + (luck >> 16 & 1)] ^= (uint16_t)((1 | (luck >> 17 & 6)) << (luck >> 20 & 15));
	}
}

/* the voltage was too low for a moment */
static void fm_dip(void) { memset(fm_reg, 0, sizeof(fm_reg)); }

static int fm_write(const uint8_t *p, int n)
{
	uint32_t now = clock_ms();
	if (fm_gone)
		return 0;
	fm_step();
	for (int i = 0; i + 1 < n; i += 2) {
		int r = 2 + i / 2, was = fm_reg[r];
		fm_reg[r] = (uint16_t)(p[i] << 8 | p[i + 1]);
		if (r == 2 && fm_reg[2] & 2)
			fm_dip();
		else if (r == 2 && fm_reg[2] & 1 && !(was & 1))
			fm_woke = now;
		else if (r == 3 && fm_reg[3] & 0x10 && fm_reg[2] & 1) {
			fm_since = now;
			fm_reg[10] &= 0x3ff;
			fm_done = (now - fm_woke < 500 ? fm_woke + 500 : now) + 16;
		}
	}
	return 1;
}

static int fm_read(uint8_t *p, int n)
{
	if (fm_gone)
		return 0;
	fm_step();
	for (int i = 0; i < n; i++)
		p[i] = (uint8_t)(fm_reg[10 + i / 2] >> (i & 1 ? 0 : 8));
	return 1;
}

/* fm:WHAT of the simulator */
static int fm_do(const char *what)
{
	static const struct { const char *name; const struct fm_station *place; } places[] = { { "home", fm_home }, { "city", fm_city },
		{ "america", fm_america }, { "japan", fm_japan }, { "far", fm_far } };
	for (int i = 0; i < 5; i++)
		if (!strcmp(what, places[i].name)) {
			fm_place = places[i].place;
			return 1;
		}
	if (!strcmp(what, "dip"))
		fm_dip();
	else if (!strcmp(what, "text"))
		fm_text = 1;
	else if (!strcmp(what, "fading"))
		fm_fading = !fm_fading;
	else if (!strcmp(what, "gone") || !strcmp(what, "back"))
		fm_gone = !strcmp(what, "gone");
	else
		return 0;
	return 1;
}
