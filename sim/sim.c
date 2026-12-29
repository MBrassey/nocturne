/* PC simulator: the real UI, player, FatFs and key code on a fake panel, card image and clock.
 *   sim IMAGE "key,key,wait:MS,shot:FILE.ppm,..."     sim IMAGE put HOSTFILE /card/path ...
 * Stress: rand:N = N random keys and card events (SEED=n; CARD=0: keys only; KEYS=1,2: only these;
 * EVENTS=1: also Bluetooth, battery, USB power and held buttons; switching off starts it again), cardout, cardin,
 * readonly:1 = the card refuses every write,
 * err:N = every Nth card transfer fails (0 = none), cmd:HEX = command over USB (50a1 = endurance test),
 * ladder:N = reading of the button wire (837 none, 40 Next held, 560 Back held), playflag:MS = Play down for so long. UPTIME=MS starts the clock there.
 * The clock runs through drawing, decoding and card work at about the player's speed: DRAW, DECODE, SECTOR and WRITE
 * (microseconds for a strip, a piece of sound, a card command, a sector written) make it slower. gaps:N = stop if the
 * sound ran out more than N times. PCM=FILE takes down all that is played, SONGS=1 lists the titles, WLOG=FILE takes
 * down every sector written (number, contents). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <sys/stat.h>
#include <unistd.h>
#include "lcd.h"
#include "keys.h"
#include "sd.h"
#include "ff.h"
#include "audio.h"
#include "crash.h"
#include "player.h"
static uint16_t fb[LCD_H][LCD_W];
static uint64_t now_us;
static char *script;
static FILE *img;
static char *img_name;
static uint32_t wait_until;
struct record sim_record = { .magic = REC_MAGIC }, sim_last;
static int card_in = 1, read_only, err_every, rand_n;
uint32_t sd_sectors, sd_retries, sd_errors, audio_underruns, audio_timeouts, audio_idle = 1000000;
/* BUILTIN=image: the built-in storage; its real driver is covered by tools/test_nand.py */
uint32_t nand_sectors;
static FILE *nand_img;
int nand_init(void)
{
	if (!nand_img && getenv("BUILTIN") && (nand_img = fopen(getenv("BUILTIN"), "rb")))
		fseeko(nand_img, 0, SEEK_END), nand_sectors = (uint32_t)(ftello(nand_img) / 512);
	if (getenv("UPDATED")) sim_last.how = UPDATED;
	return getenv("CHANGED") ? 43 : !nand_img;
}
int nand_read(uint32_t lba, uint32_t count, void *buf) { fseeko(nand_img, (off_t)lba * 512, SEEK_SET); return fread(buf, 512, count, nand_img) != count; }
static unsigned long blits, queued;
static int bl = -1;
static unsigned gaps;
static unsigned cost(const char *name, unsigned us) { const char *e = getenv(name); return e ? (unsigned)atoi(e) : us; }
/* A wait, for the card or a delay: decoding from wdt_feed() goes on meanwhile and does not add to it. */
static void spend(unsigned us)
{
	uint64_t end = now_us + us;
	while (now_us < end) { now_us += end - now_us > 200 ? 200 : end - now_us; wdt_feed(); }
}

static uint64_t play_down; /* playflag:MS = the Play button itself is down for so long */
static uint32_t let_go; /* when a button held by event() is released */
volatile uint32_t *sim_reg(uint32_t a)
{
	static struct { uint32_t a, v; } r[512];
	unsigned i = 0;
	if (a == 0xc001002c && now_us < play_down) { static uint32_t down; down = 2; return &down; }
	for (; i < 512 && r[i].a && r[i].a != a; i++) ;
	if (i == 512) abort();
	if (!r[i].a) {
		r[i].a = a;
		r[i].v = a == 0xc0010064 ? 837 : a == 0xc01c0234 ? 0xffffffff : a == 0xc001003c ? 790 : 0;
	}
	if (a == 0xc0010064 && let_go && (int32_t)(clock_ms() - let_go) >= 0) {
		let_go = 0;
		r[i].v = 837;
	}
	return &r[i].v;
}
int sim_bt(char *t);
void sim_bt_key(int c);
/* where the music is heard: the speaker needs its amplifier pin, the headphones a live connection */
extern int bt_state, bt_away, bt_retry, bt_ndev;
extern volatile uint32_t tele[];
static uint32_t heard_spk, heard_bt, heard;
static int spk_ok, linked, tests, stress_n;
static uint32_t stress_end;
static int speaker(void) { return *sim_reg(0xc01c0200) >> 23 & 1; }
static void fail(const char *what)
{
	printf("FAILED at %u ms: %s (screen %u, bt state %d away %d retry %d, linked %d, speaker %d, sound %u ms ago)\n", clock_ms(), what,
		tele[6], bt_state, bt_away, bt_retry, linked, speaker(), clock_ms() - heard);
	exit(3);
}
static int recent(uint32_t t) { return t && clock_ms() - t < 150; }
/* all that was written on the screen since the last key: text=BEGINNING, notext=BEGINNING, a $ marks the end */
#include "gfx.h"
static char texts[8192];
int __real_g_text(const struct font *f, int x, int y, const char *s, uint16_t c);
int __wrap_g_text(const struct font *f, int x, int y, const char *s, uint16_t c)
{
	size_t n = strlen(texts);
	char t[300];
	snprintf(t, sizeof t, "\n%s\n", s);
	if (!strstr(texts, t) && n + strlen(t) < sizeof texts) strcpy(texts + n, t);
	return __real_g_text(f, x, y, s, c);
}
static int written(const char *s) { char t[300]; snprintf(t, sizeof t, strchr(s, '$') ? "\n%.*s\n" : "\n%.*s", (int)strcspn(s, "$"), s); return strstr(texts, t) != 0; }
/* expect:WHAT stops with an error unless it is so now */
static void expect(const char *w)
{
	int n = atoi(strchr(w, '=') ? strchr(w, '=') + 1 : "0"), ok = !strcmp(w, "quiet") ? !recent(heard) : !strcmp(w, "speaker") ? recent(heard_spk)
		: !strcmp(w, "headphones") ? recent(heard_bt) : !strcmp(w, "dark") ? bl == 0 : !strcmp(w, "light") ? bl > 0
		: !strncmp(w, "bt=", 3) ? bt_state == n : !strncmp(w, "away=", 5) ? bt_away == n : !strncmp(w, "retry=", 6) ? bt_retry == n
		: !strncmp(w, "screen=", 7) ? (int)tele[6] == n : !strncmp(w, "sel=", 4) ? (int)tele[7] == n : !strncmp(w, "nent=", 5) ? (int)tele[8] == n
		: !strncmp(w, "devices=", 8) ? bt_ndev == n : !strncmp(w, "text=", 5) ? written(w + 5) : !strncmp(w, "notext=", 7) ? !written(w + 7) : -1;
	if (ok < 0) { fprintf(stderr, "bad check %s\n", w); exit(2); }
	if (!ok) fail(w);
	tests++;
}
/* A Play or Next pressed by the user may start the speaker, except while headphones are awaited, where only the choice screen (7) may. */
static void press(unsigned k)
{
	if ((k == 6 || k == 1) && (!bt_away || tele[6] == 7 || tele[6] == 4)) spk_ok = 1;
	key_inject = k;
	texts[0] = 0;
}
static void sounded(void)
{
	extern int chime_n, chime_which;
	if (chime_n >= 0 && (clock_ms() < 4000 || chime_which == 1)) return; /* the startup sound, only then, and the one before USB recovery */
	heard = clock_ms();
	if (speaker()) {
		heard_spk = heard;
		if (!spk_ok) fail("music from the speaker without being asked");
		if (bt_state == 5) fail("speaker on while connected");
	} else if (linked) heard_bt = heard;
}
static void stress(void);
static void shot(const char *f)
{
	FILE *o = fopen(f, "wb");
	fprintf(o, "P6\n%d %d\n255\n", LCD_W, LCD_H);
	for (int y = 0; y < LCD_H; y++)
		for (int x = 0; x < LCD_W; x++) {
			uint16_t c = fb[y][x];
			fputc((c >> 11) * 255 / 31, o); fputc((c >> 5 & 63) * 255 / 63, o); fputc((c & 31) * 255 / 31, o);
		}
	fclose(o);
}
/* EVENTS=1: things that happen beside the keys during rand:N */
static void event(void)
{
	static const char *const bt[] = { "drop", "call", "reset", "away:1", "away:0", "away:0" };
	static const uint16_t bat[] = { 650, 720, 755, 770, 790, 850 }, held[] = { 290, 400 };
	char s[8];
	wait_until = clock_ms() + (uint32_t)rand() % 3000;
	int what = rand() % 5;
	if (what == 2 || what == 3) wait_until += 1100; /* looked at once a second */
	switch (what) {
	case 0: case 1: sim_bt(strcpy(s, bt[rand() % 6])); break;
	case 2: *sim_reg(0xc001003c) = bat[rand() % 6]; break;
	case 3: *sim_reg(0xc01c0304) ^= 0x10000; break; /* USB power */
	default: /* M or VOL held; let go by the clock, as a slow list may leave no other moment */
		*sim_reg(0xc0010064) = held[rand() % 2];
		let_go = wait_until;
	}
}
static void step(void)
{
	static const char *const kn[] = { "", "next", "prev", "m", "down", "back", "play", "power", "volup", "voldn", "fwd", "rwd" };
	if (key_inject || (int32_t)(clock_ms() - wait_until) < 0)
		return;
	if (rand_n) {
		static uint32_t beat;
		if (rand_n > 1 && getenv("EVENTS") && rand() % 25 == 0) { event(); return; }
		int r = rand() % 1000, card = !getenv("CARD");
		if (!--rand_n)
			card_in = 1, err_every = 0;
		else if (card && r < 4)
			card_in = 0;
		else if (r < 12)
			card_in = 1;
		else if (card && r < 16)
			err_every = rand() % 3 ? 0 : 2 + rand() % 60;
		else if (r < 20)
			sim_bt("drop");
		else {
			const char *ks = getenv("KEYS");
			int k = 1 + rand() % 11, n = 1 + rand() % 16;
			for (; ks && n--; ks = strchr(ks, ',') ? strchr(ks, ',') + 1 : getenv("KEYS")) k = atoi(ks);
			press((unsigned)k);
		}
		if (clock_ms() - beat > 600000) { beat = clock_ms(); fprintf(stderr, "."); }
		wait_until = clock_ms() + (rand() % 8 ? (uint32_t)rand() % 80 : (uint32_t)rand() % 6000);
		return;
	}
	if (stress_end) { stress(); return; }
	char *t = strsep(&script, ",");
	if (!t) {
		printf("done: %u ms simulated, %lu blits, %lu audio buffers, %u gaps, backlight %d, %d checks\n", clock_ms(), blits, queued, gaps, bl, tests);
		exit(0);
	}
	wait_until = clock_ms() + 60;
	if (!strncmp(t, "wait:", 5)) { wait_until = clock_ms() + (uint32_t)atoi(t + 5); return; }
	if (!strncmp(t, "shot:", 5)) { shot(t + 5); return; }
	if (!strncmp(t, "rand:", 5)) { rand_n = atoi(t + 5) + 1; return; }
	if (!strncmp(t, "err:", 4)) { err_every = atoi(t + 4); return; }
	if (!strncmp(t, "cmd:", 4)) { extern volatile uint32_t tele[]; tele[2] = (uint32_t)strtoul(t + 4, 0, 16); return; }
	if (!strncmp(t, "gaps:", 5)) { wait_until = clock_ms(); if (gaps > (unsigned)atoi(t + 5)) fail("the sound ran out"); tests++; return; }
	if (!strncmp(t, "ladder:", 7)) { *sim_reg(0xc0010064) = (uint32_t)atoi(t + 7); return; }
	if (!strncmp(t, "playflag:", 9)) { play_down = now_us + (uint64_t)atoi(t + 9) * 1000; return; }
	if (!strncmp(t, "battery:", 8)) { *sim_reg(0xc001003c) = (uint32_t)atoi(t + 8); return; }
	if (!strcmp(t, "last")) { printf("last: how %u up %u battery %u card %u\n", sim_last.how, sim_last.up_ms / 1000, sim_last.battery, sim_last.from_card); return; }
	if (!strcmp(t, "cardout")) { card_in = 0; return; }
	if (!strcmp(t, "cardin")) { card_in = 1; return; }
	if (!strncmp(t, "readonly:", 9)) { read_only = atoi(t + 9); return; }
	if (!strcmp(t, "state")) { printf("%u ms: %s %u of %u s, %s, %s\n", clock_ms(), player_title, player_secs, player_total_secs, card_in ? "card in" : "card out", sim_record.phase == PH_UI ? "stopped" : "playing"); return; }
	if (!strncmp(t, "expect:", 7)) { wait_until = clock_ms(); expect(t + 7); return; }
	if (!strncmp(t, "stress:", 7)) { stress_end = clock_ms() + (uint32_t)atoi(t + 7) * 1000; srand(strchr(t + 7, ':') ? (unsigned)atoi(strchr(t + 7, ':') + 1) : 1); return; }
	if (!strncmp(t, "btkey:", 6)) { sim_bt_key((int)strtol(t + 6, 0, 16)); return; }
	if (!strncmp(t, "bt", 2) && sim_bt(t + 2)) return;
	for (unsigned i = 1; i < 12; i++)
		if (!strcmp(t, kn[i])) { press(i); return; }
	fprintf(stderr, "bad step %s\n", t);
	exit(2);
}
uint32_t cycles(void) { return (uint32_t)(now_us * 96); }
uint32_t clock_ms(void) { sim_record.up_ms = (uint32_t)(now_us / 1000); sim_record.battery = *sim_reg(0xc001003c); return (uint32_t)(now_us / 1000); }
void delay(uint32_t u) { while (u--) { now_us += 1170; wdt_feed(); } step(); }
void lcd_init(void) {}
void backlight_on(uint8_t l) { bl = l; }
static int still; /* drawing for sim_settled(): takes no time */
void lcd_blit(int x, int y, int w, int h, const uint16_t *p)
{
	if (x < 0 || y < 0 || x + w > LCD_W || y + h > LCD_H) { fprintf(stderr, "blit out of range %d %d %d %d\n", x, y, w, h); abort(); }
	for (int j = 0; j < h; j++) memcpy(&fb[y + j][x], p + j * w, (size_t)w * 2);
	if (still) return;
	blits++;
	wdt_feed();
	now_us += (unsigned)(w * h) * 6 / 10 + cost("DRAW", 9000) * (unsigned)h / 20; /* sending; working it out */
}
void lcd_rect(int x, int y, int w, int h, uint16_t c)
{
	if (w <= 0 || h <= 0) return;
	if (x < 0 || y < 0 || x + w > LCD_W || y + h > LCD_H) { fprintf(stderr, "rect out of range %d %d %d %d\n", x, y, w, h); abort(); }
	for (int j = 0; j < h; j++) for (int i = 0; i < w; i++) fb[y + j][x + i] = c;
}
/* REDRAW=1: parts are drawn one by one; what stays on the screen for a second and a half must be what a full redraw gives */
void sim_settled(void (*redraw)(void), int player) /* player: its picture always moves and is left out */
{
	static uint16_t was[LCD_H][LCD_W];
	static uint8_t wrong[LCD_H][LCD_W];
	static uint32_t t, every = 120;
	int bad = 0, x1 = 0, y1 = 0;
	if (!getenv("REDRAW") || clock_ms() - t < every) return;
	every = 90 + every * 7 % 61; /* not in step with anything that moves */
	if (clock_ms() - t > 400) memset(wrong, 0, sizeof(wrong));
	t = clock_ms();
	memcpy(was, fb, sizeof(fb));
	still = 1; redraw(); still = 0;
	if (player) memcpy(fb[19], was[19], 110 * sizeof(fb[0]));
	for (int y = 0; y < LCD_H; y++) for (int x = 0; x < LCD_W; x++) {
		wrong[y][x] = fb[y][x] == was[y][x] ? 0 : (uint8_t)(wrong[y][x] + 1);
		if (wrong[y][x] > 14 && !bad++) x1 = x, y1 = y;
	}
	if (bad && getenv("BAD")) { char n[300]; snprintf(n, sizeof(n), "%s.want.ppm", getenv("BAD")); shot(n); }
	memcpy(fb, was, sizeof(fb));
	tests++;
	if (bad) { if (getenv("BAD")) shot(getenv("BAD")); printf("%d pixels from %d,%d on; ", bad, x1, y1); fail("the screen is out of date"); }
}
void sim_must(int ok, const char *what) { if (!ok) fail(what); }
int sd_init(void)
{
	spend(60000); /* the driver waits with delay() */
	if (!img || !card_in) return 6;
	fseeko(img, 0, SEEK_END);
	uint64_t s = (uint64_t)ftello(img) / 512;
	sd_sectors = s > 0xffffffff ? 0xffffffff : (uint32_t)s;
	return 0;
}
static int card_ok(uint32_t n)
{
	static int c;
	spend(cost("SECTOR", 1000) + n * 60);
	if (card_in && !(err_every && ++c % err_every == 0)) return 1;
	spend(200000);
	sd_errors++;
	return 0;
}
int sd_read(uint32_t l, uint32_t n, void *b) { if (!card_ok(n)) return 1; fseeko(img, (off_t)l * 512, SEEK_SET); return fread(b, 512, n, img) != n; }
int sd_write(uint32_t l, uint32_t n, const void *b)
{
	static FILE *o;
	if (!card_ok(n) || read_only) return 1;
	spend(n * cost("WRITE", 4000));
	if (getenv("WLOG") && (o || (o = fopen(getenv("WLOG"), "wb")))) {
		for (uint32_t i = 0; i < n; i++) { uint32_t at = l + i; fwrite(&at, 4, 1, o); fwrite((const char *)b + i * 512, 512, 1, o); }
		fflush(o);
	}
	 fseeko(img, (off_t)l * 512, SEEK_SET);
	return fwrite(b, 512, n, img) != n;
}
static uint32_t rate = 44100;
static int (*hook)(void);
void audio_init(void) {}
/* The queue of audio.c, played by the clock. */
static struct { const void *p; uint32_t n; } q[AUDIO_BUFS];
static int qn, running, draining;
static uint64_t ends; /* when q[0] is over */
static uint64_t len(uint32_t n) { return (uint64_t)n / 4 * 1000000 / rate; }
/* The channel holds one piece in reserve: come later than that and it plays it again. */
static void late(void)
{
	if (running && qn > 1 && now_us >= ends + len(q[1].n)) {
		gaps++;
		if (getenv("GAPLOG")) fprintf(stderr, "piece repeated at %u ms: no pump for %u us after the end of one, screen %u, phase %u\n", clock_ms(), (unsigned)(now_us - ends), tele[6], sim_record.phase);
		ends = now_us - len(q[1].n);
	}
}
void audio_pump(void)
{
	late();
	while (running && qn && now_us >= ends) {
		memmove(q, q + 1, sizeof q - sizeof *q);
		if (--qn) ends += len(q[0].n);
		else if (!draining) { gaps++; if (getenv("GAPLOG")) fprintf(stderr, "gap at %u ms, screen %u, phase %u\n", clock_ms(), tele[6], sim_record.phase); }
	}

	if (running && qn < AUDIO_BUFS - 2) player_pump();
}
static void begin(void) { running = 1; ends = now_us + len(q[0].n); }
void audio_halt(void) { late(); running = 0; }
void audio_drop(void) { audio_halt(); qn = 0; }
void audio_start(uint32_t hz)
{
	if (!audio_divider(hz)) abort();
	rate = hz; audio_drop();
	extern int chime_n;
	if (getenv("SONGS") && chime_n < 0) printf("song %s\n", player_title);
}
void audio_resume(uint32_t hz) { (void)hz; if (qn) begin(); }
void audio_volume(uint32_t v) { (void)v; }
int audio_queue(const void *p, uint32_t n)
{
	if (n > AUDIO_BYTES || !n || n & 3) abort();
	now_us += cost("DECODE", 6000);
	uint64_t t0 = now_us;
	for (wdt_feed(); running && qn > AUDIO_BUFS - 3; now_us += 200, wdt_feed())
		if (hook && hook()) { audio_halt(); return -1; }
	audio_idle = (uint32_t)(now_us - t0) * 96;
	if (hook && hook()) { audio_halt(); return -1; }
	for (int i = 0; i < qn; i++) if (q[i].p == p) fail("a buffer was filled while it was queued");
	int fresh = running && !qn;
	q[qn].p = p; q[qn++].n = n; queued++; sounded();
	if (getenv("PCM")) { static FILE *o; if (!o) o = fopen(getenv("PCM"), "wb"); fwrite(p, 1, n, o); fflush(o); }
	if (fresh || (!running && qn >= 2)) begin();
	step();
	return 0;
}
const void *audio_playing(uint32_t *n) { static const uint8_t none[AUDIO_BYTES]; *n = qn ? q[0].n : 0; return qn ? q[0].p : none; }
void audio_stop(void) { draining = 1; if (qn && !running) begin(); while (running && qn) { now_us += 200; wdt_feed(); } draining = 0; audio_drop(); }
void audio_set_wait_hook(int (*h)(void)) { hook = h; }
int adc_open(uint32_t a, uint32_t b, uint32_t c) { (void)a; (void)b; (void)c; return 0; }
int adc_queue(void *b, uint32_t n) { for (uint32_t i = 0; i < n / 4; i++) ((uint32_t *)b)[i] = (uint32_t)((rand() % 9000) - 4500) << 16; now_us += n / 4 * 1000000ull / 24000; step(); return 0; }
int adc_wait_one(void) { return 0; }
void adc_close(void) {}
static void ended(const char *how);
void power_restart(void) { ended("RESTART"); exit(0); }
static void ended(const char *how)
{
	if (rand_n > 1) { /* go on as a new start */
		fprintf(stderr, "[%s at %u ms, %lu buffers]\n", how, clock_ms(), queued);
		static char a[99], seed[20];
		snprintf(a, sizeof a, "wait:3500,rand:%d,%s", rand_n - 1, script ? script : "state");
		snprintf(seed, sizeof seed, "%d", rand());
		setenv("SEED", seed, 1);
		if (img) fclose(img);
		execl("/proc/self/exe", "sim", img_name, a, (char *)0);
	}
	printf("%s\n", how);
	exit(stress_end ? 4 : 0);
}
void power_off(void) { ended("POWER OFF"); }
void power_reboot_adfu(void) { ended("REBOOT ADFU"); exit(0); }
void power_reboot_stock(void) { ended("REBOOT STOCK"); exit(0); }
/* libc.c helpers without its mem/str functions */
const char *strrchr_last(const char *path) { const char *l = path; for (const char *p = path; *p; p++) if (*p == '/' && p[1]) l = p + 1; return l == path ? "SD CARD" : l; }
char *strrchr_last_slash(char *p) { return strrchr(p, '/'); }
/* sim IMAGE get /card/path: the file to standard output.
 * sim IMAGE ls: every folder and file on the card, with size and checksum; ends with 1 if one cannot be read */
static int list(char *path)
{
	DIR d; FILINFO i; FIL f; UINT n; static uint8_t b[65536];
	int bad = 0; size_t l = strlen(path);
	FRESULT e = f_opendir(&d, path);
	if (e) { printf("%s: error %d\n", path, e); return 1; }
	while (!(e = f_readdir(&d, &i)) && i.fname[0]) {
		snprintf(path + l, 4000 - l, "/%s", i.fname);
		if (i.fattrib & AM_DIR) { printf("%s/\n", path); bad |= list(path); continue; }
		uint32_t h = 2166136261u; FRESULT r = f_open(&f, path, FA_READ); uint64_t size = 0;
		while (!r && !(r = f_read(&f, b, sizeof b, &n)) && n) { size += n; for (UINT k = 0; k < n; k++) h = (h ^ b[k]) * 16777619u; }
		if (r || size != i.fsize) { printf("%s: error %d at %llu of %llu\n", path, r, (unsigned long long)size, (unsigned long long)i.fsize); bad = 1; }
		else printf("%s %llu %08x\n", path, (unsigned long long)size, h);
	}
	path[l] = 0;
	if (e) { printf("%s: error %d while listing\n", path, e); bad = 1; }
	return bad;
}
void *os_main(void);
int main(int c, char **v)
{
	img_name = v[1];
	img = strcmp(v[1], "none") ? fopen(v[1], "r+b") : 0;
	if (c > 3 && !strcmp(v[2], "put")) {
		static FATFS fs; static FIL f; static char b[65536]; UINT w; size_t n;
		int e = f_mount(&fs, "", 1);
		if (e) { printf("mount error %d\n", e); return 1; }
		printf("type %d (1=FAT12 2=FAT16 3=FAT32 4=exFAT) cluster %u KB\n", fs.fs_type, fs.csize / 2);
		for (int i = 3; i + 1 < c; i += 2) {
			char *q = v[i + 1];
			for (char *s = strchr(q + 1, '/'); s; s = strchr(s + 1, '/')) { *s = 0; f_mkdir(q); *s = '/'; }
			FILE *h = fopen(v[i], "rb");
			if ((e = f_open(&f, q, FA_WRITE | FA_CREATE_ALWAYS))) { printf("open %s: %d\n", q, e); return 1; }
			while ((n = fread(b, 1, sizeof b, h)) > 0) if (f_write(&f, b, (UINT)n, &w) || w != n) { printf("write failed\n"); return 1; }
			fclose(h); f_close(&f);
		}
		f_mount(0, "", 0);
		return 0;
	}
	if (!strcmp(v[2], "ls") || (c > 3 && !strcmp(v[2], "get"))) {
		static FATFS fs; static FIL f; static char path[4096], b[65536]; UINT n;
		int e = f_mount(&fs, "", 1);
		if (e) printf("mount error %d\n", e);
		if (e || c < 4) return e || list(path);
		if (f_open(&f, v[3], FA_READ)) return 1;
		while (!(e = f_read(&f, b, sizeof b, &n)) && n) fwrite(b, 1, n, stdout);
		return e;
	}
	script = strdup(v[2]);
	if (getenv("UPTIME")) { now_us = strtoull(getenv("UPTIME"), 0, 10) * 1000; wait_until = clock_ms(); }
	srand(getenv("SEED") ? (unsigned)atoi(getenv("SEED")) : 1);
	os_main();
}
/* ---- stand-in Bluetooth module: answers the real driver byte for byte ---- */
static uint8_t rq[4096];
static unsigned rh, rt_;
static struct { uint64_t at; uint8_t op, n, d[48]; } ev[64];
static const uint8_t A1[6] = { 0x11, 0x22, 0x33, 0x44, 0x55, 0x66 }, A2[6] = { 0xaa, 0xaa, 1, 2, 3, 4 }, A3[6] = { 9, 8, 7, 6, 5, 4 };
static const uint8_t *const all[3] = { A1, A2, A3 };
static const char *const all_name[3] = { "WH-1000XM5", "JBL Flip 6 Kitchen Speaker", "Someone's phone" };
static int bt_on, searching, joining, known[3], known_set;
static int away, mute, loss, noise, cur; /* headphones out of reach; module silent; messages lost / damaged in percent */
static void later(int ms, int op, const void *d, int n)
{
	for (int i = 0; i < 64; i++)
		if (!ev[i].at) { ev[i].at = now_us + (uint64_t)ms * 1000 + 1; ev[i].op = (uint8_t)op; ev[i].n = (uint8_t)n; memcpy(ev[i].d, d, (size_t)n); return; }
	if (!stress_end && !getenv("EVENTS")) abort();
}
static void forget_op(int op) { for (int i = 0; i < 64; i++) if (ev[i].at && ev[i].op == op) ev[i].at = 0; }
static void found(int ms, const uint8_t *a, int major, const char *name)
{
	uint8_t d[48] = { 0 };
	memcpy(d, a, 6); d[6] = 0xc0; d[7] = 0x24; d[8] = (uint8_t)major; d[9] = 4;
	memcpy(d + 10, name, strlen(name));
	later(ms, 3, d, 10 + (int)strlen(name));
}
static void lnk(int ms, int s, const uint8_t *a) { uint8_t d[8] = { (uint8_t)s, 0 }; memcpy(d + 2, a, 6); later(ms, 2, d, 8); }
static void ready(void) { linked = searching = joining = 0; memset(ev, 0, sizeof ev); if (!mute) later(300, 0x23, "", 0); }
void bt_hw_on(void) { bt_on = 1; if (getenv("BTDEAD")) mute = 1; ready(); }
void bt_hw_off(void) { bt_on = 0; linked = 0; memset(ev, 0, sizeof ev); rh = rt_; for (int i = 0; i < 40; i++) spend(1000); }
static int which(const uint8_t *a) { for (int i = 0; i < 3; i++) if (!memcmp(a, all[i], 6)) return i; return 0; }
static void up(int ms, int i) { cur = i; joining = 1; lnk(ms, 0, all[i]); lnk(ms + 200, 2, all[i]); }
static void down(int asked)
{
	if (!linked) return;
	if (bt_state == 5) spk_ok = 0; /* the player knew of the connection */
	linked = 0;
	forget_op(2);
	lnk(asked ? 100 : 1, 1, all[cur]); lnk(asked ? 113 : 14, 3, all[cur]);
}
void bt_hw_tx(const uint8_t *p, int n)
{
	uint8_t s = 0, op = p[3];
	for (int i = 1; i < n; i++) s = (uint8_t)(s + p[i]);
	if (p[0] != 0xaa || (p[1] << 8 | p[2]) + 4 != n || s) { fprintf(stderr, "bad bt frame\n"); abort(); }
	if (getenv("BTLOG")) { fprintf(stderr, "%u bt cmd %02x:", clock_ms(), op); for (int i = 4; i < n - 1; i++) fprintf(stderr, " %02x", p[i]); fprintf(stderr, "\n"); }
	if (!bt_on || mute || rand() % 100 < loss) return;
	if (!known_set) { known_set = 1; if (getenv("BTPAIRED")) { known[0] = 1; known[1] = atoi(getenv("BTPAIRED")) > 1; } }
	later(5, 0, &op, 1);
	switch (op) {
	case 0x00:
		if (linked || joining) { if (!stress_end && !getenv("EVENTS")) fail("search while the module is busy"); break; }
		searching = 1;
		found(400, A3, 2, all_name[2]);
		if (!away) { found(700, A1, 4, all_name[0]); found(1100, A2, 4, all_name[1]); }
		later(9000, 4, "", 0); break;
	case 0x01: if (searching) { searching = 0; forget_op(3); forget_op(4); later(30, 4, "", 0); later(31, 4, "", 0); } break;
	case 0x03:
		if (linked || joining || searching) { if (!stress_end && !getenv("EVENTS")) fail("connect while the module is busy"); break; }
		lnk(100, 5, p + 4);
		if (away || getenv("BTFAIL")) { joining = 1; lnk(5000, 4, p + 4); }
		else up(1500, which(p + 4));
		break;
	case 0x04: down(1); break;
	case 0x25: later(5, 0x25, getenv("BTNOABS") || !linked ? "\x81" : "\x40", 1); break;
	case 0x29: if (joining) { joining = 0; forget_op(2); later(50, 0x29, "\0", 1); } break;
	case 0x2b: known[which(p + 4)] = 0; break;
	case 0x2a:
		for (int i = 0; i < 2; i++) if (known[i]) { uint8_t d[48] = { 1, 0 }; memcpy(d + 2, all[i], 6); memcpy(d + 8, all_name[i], strlen(all_name[i])); later(20 + i, 0x2a, d, 8 + (int)strlen(all_name[i])); }
		break;
	}
}
int bt_hw_rx(void)
{
	for (;;) {
		int b = -1;
		for (int i = 0; i < 64; i++) if (ev[i].at && ev[i].at <= now_us && (b < 0 || ev[i].at < ev[b].at)) b = i;
		if (b < 0) break;
		uint8_t s = 0, f[64] = { 0xaa, 0, (uint8_t)(ev[b].n + 1), ev[b].op };
		int n = 4 + ev[b].n;
		memcpy(f + 4, ev[b].d, ev[b].n);
		ev[b].at = 0;
		if (f[3] == 2 && f[4] == 0) { linked = 1; joining = 0; known[cur] = 1; }
		if (f[3] == 2 && f[4] == 4) joining = 0;
		if (f[3] == 4) searching = 0;
		if (mute || rand() % 100 < loss) continue;
		if (getenv("BTLOG")) fprintf(stderr, "%u bt says %02x %02x\n", clock_ms(), f[3], f[4]);
		for (int i = 1; i < n; i++) s = (uint8_t)(s + f[i]);
		f[n++] = (uint8_t)-s;
		if (rand() % 100 < noise) f[rand() % n] ^= (uint8_t)(1 << rand() % 8);
		if (rand() % 3 == 0) rq[rh++ % sizeof rq] = 0xaa; /* line noise */
		if (rand() % 100 < noise) { static const uint8_t junk[3] = { 0xaa, 0, 0x40 }; for (int i = 0; i < 3; i++) rq[rh++ % sizeof rq] = junk[i]; } /* looks like a long message */
		for (int i = 0; i < n; i++) rq[rh++ % sizeof rq] = f[i];
	}
	return rt_ == rh ? -1 : rq[rt_++ % sizeof rq];
}
void sim_bt_key(int c) { uint8_t b = (uint8_t)c; if (linked) later(1, 1, &b, 1); }
/* btdrop, btkeydrop, btaway:0/1 (out of reach), btcall (headphones connect by themselves), btreset, btlink:STATE (one link message), btmute:0/1, btloss:PERCENT, btnoise:PERCENT, btvol:N */
int sim_bt(char *t)
{
	int n = strchr(t, ':') ? atoi(strchr(t, ':') + 1) : 0;
	if (!strcmp(t, "drop")) down(0);
	else if (!strcmp(t, "keydrop")) { uint8_t b = 0x46; down(0); later(0, 1, &b, 1); } /* pause key and loss in the same moment */
	else if (!strncmp(t, "away:", 5)) { away = n; if (n) down(0); }
	else if (!strcmp(t, "call")) { if (bt_on && !linked && !joining && !searching) { lnk(1, 5, A1); up(400, 0); } }
	else if (!strcmp(t, "reset")) { if (bt_state == 5) spk_ok = 0; if (bt_on) ready(); }
	else if (!strncmp(t, "link:", 5)) lnk(1, n, A1);
	else if (!strncmp(t, "mute:", 5)) mute = n;
	else if (!strncmp(t, "loss:", 5)) loss = n;
	else if (!strncmp(t, "noise:", 6)) noise = n;
	else if (!strncmp(t, "vol:", 4)) { uint8_t v = (uint8_t)n; later(1, 0x26, &v, 1); }
	else return 0;
	return 1;
}
/* Random keys and faults. Afterwards everything works again, and so must the player. */
#include "bt.h"
static void stress(void)
{
	static char s[24];
	static const uint8_t codes[] = { 0x44, 0x45, 0x46, 0x4b, 0x4c, 0x99 };
	static uint32_t healed;
	int k = rand() % 100;
	wait_until = clock_ms() + 60 + (uint32_t)(rand() % 8 ? rand() % 400 : rand() % 9000);
	stress_n++;
	if (healed) {
		if (bt_state == BT_CONNECTED && linked) { printf("stress: %d actions survived, connected again after %u ms\n", stress_n, clock_ms() - healed); stress_end = 0; wait_until = clock_ms() + 60; }
		else if (clock_ms() - healed > 15000) fail("no connection after the faults ended");
		return;
	}
	if ((int32_t)(clock_ms() - stress_end) >= 0) {
		away = mute = loss = noise = 0;
		memcpy(bt_last, A1, 6); known[0] = 1;
		if (bt_state != BT_OFF && bt_state != BT_ERROR) bt_power(0);
		bt_power(1);
		healed = clock_ms();
		return;
	}
	if (k < 62) { /* nothing that would switch off and end the run */
		static const uint8_t keys[] = { 1, 2, 3, 4, 5, 6, 6, 6, 8, 9, 5 };
		unsigned key = keys[rand() % sizeof keys];
		if (getenv("BTLOG")) fprintf(stderr, "%u key %u on screen %u, bt %d away %d linked %d\n", clock_ms(), key, tele[6], bt_state, bt_away, linked);
		if ((key == 6 || key == 1) && ((tele[6] == 0 && tele[7] == 6) || ((tele[6] == 6 || tele[6] == 8) && tele[7] == 2) || (tele[6] == 9 && tele[7] == 1))) return; /* power off, sleep timer, leaving */
		press(key);
		return;
	}
	if (k < 72) { sim_bt_key(codes[rand() % sizeof codes]); return; }
	if (k < 80) strcpy(s, "drop");
	else if (k < 84) sprintf(s, "away:%d", rand() % 2);
	else if (k < 88) strcpy(s, "call");
	else if (k < 90) strcpy(s, "reset");
	else if (k < 92) sprintf(s, "mute:%d", rand() % 3 == 0);
	else if (k < 95) sprintf(s, "loss:%d", rand() % 2 * (rand() % 60));
	else if (k < 98) sprintf(s, "noise:%d", rand() % 2 * (rand() % 60));
	else sprintf(s, "vol:%d", rand() % 256);
	if (getenv("BTLOG")) fprintf(stderr, "%u bt%s\n", clock_ms(), s);
	sim_bt(s);
}

struct { uint8_t b[8 + 1024 + 128 * 160]; } art_boot __attribute__((aligned(4)));
struct { uint8_t b[8 + 64 + 64 * 160]; } art_wall __attribute__((aligned(4)));
__attribute__((constructor)) static void load_art(void)
{
	if (getenv("NOART")) return;
	FILE *a = fopen(ARTDIR "/boot.art", "rb"), *b = fopen(ARTDIR "/wallpaper.art", "rb");
	if (a) { if (fread(&art_boot, 1, sizeof art_boot, a) != sizeof art_boot) abort(); fclose(a); }
	if (b) { if (fread(&art_wall, 1, sizeof art_wall, b) != sizeof art_wall) abort(); fclose(b); }
}
