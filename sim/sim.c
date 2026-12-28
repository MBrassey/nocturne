/* PC simulator: the real UI, player, FatFs and key code on a fake panel, card image and clock.
 *   sim IMAGE "key,key,wait:MS,shot:FILE.ppm,..."     sim IMAGE put HOSTFILE /card/path ... */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <sys/stat.h>
#include "lcd.h"
#include "keys.h"
#include "sd.h"
#include "ff.h"
static uint16_t fb[LCD_H][LCD_W];
static uint64_t now_us;
static char *script;
static FILE *img;
static uint32_t wait_until;
uint32_t sd_sectors, sd_last_stat, sd_retries, sd_errors, audio_underruns, audio_timeouts;
static unsigned long blits, queued;
static int bl = -1;

volatile uint32_t *sim_reg(uint32_t a)
{
	static struct { uint32_t a, v; } r[512];
	unsigned i = 0;
	for (; i < 512 && r[i].a && r[i].a != a; i++) ;
	if (i == 512) abort();
	if (!r[i].a) {
		r[i].a = a;
		r[i].v = a == 0xc0010064 ? 837 : a == 0xc01c0234 ? 0xffffffff : a == 0xc001003c ? 790 : 0;
	}
	return &r[i].v;
}
void sim_bt_drop(void);
void sim_bt_key(int c);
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
static void step(void)
{
	static const char *const kn[] = { "", "next", "prev", "m", "down", "back", "play", "power", "volup", "voldn" };
	if (key_inject || (int32_t)(clock_ms() - wait_until) < 0)
		return;
	char *t = strsep(&script, ",");
	if (!t) {
		printf("done: %u ms simulated, %lu blits, %lu audio buffers, backlight %d\n", clock_ms(), blits, queued, bl);
		exit(0);
	}
	wait_until = clock_ms() + 60;
	if (!strncmp(t, "wait:", 5)) { wait_until = clock_ms() + (uint32_t)atoi(t + 5); return; }
	if (!strncmp(t, "shot:", 5)) { shot(t + 5); return; }
	if (!strcmp(t, "btdrop")) { sim_bt_drop(); return; }
	if (!strncmp(t, "btkey:", 6)) { sim_bt_key((int)strtol(t + 6, 0, 16)); return; }
	for (unsigned i = 1; i < 10; i++)
		if (!strcmp(t, kn[i])) { key_inject = i; return; }
	fprintf(stderr, "bad step %s\n", t);
	exit(2);
}
uint32_t cycles(void) { return (uint32_t)(now_us * 96); }
uint32_t clock_ms(void) { return (uint32_t)(now_us / 1000); }
void delay(uint32_t u) { now_us += u * 1170; step(); }
void lcd_init(void) {}
void backlight_on(uint8_t l) { bl = l; }
void lcd_blit(int x, int y, int w, int h, const uint16_t *p)
{
	if (x < 0 || y < 0 || x + w > LCD_W || y + h > LCD_H) { fprintf(stderr, "blit out of range %d %d %d %d\n", x, y, w, h); abort(); }
	for (int j = 0; j < h; j++) memcpy(&fb[y + j][x], p + j * w, (size_t)w * 2);
	blits++;
}
void lcd_rect(int x, int y, int w, int h, uint16_t c)
{
	if (w <= 0 || h <= 0) return;
	if (x < 0 || y < 0 || x + w > LCD_W || y + h > LCD_H) { fprintf(stderr, "rect out of range %d %d %d %d\n", x, y, w, h); abort(); }
	for (int j = 0; j < h; j++) for (int i = 0; i < w; i++) fb[y + j][x + i] = c;
}
int sd_init(uint32_t *d)
{
	(void)d;
	if (!img) return 6;
	fseeko(img, 0, SEEK_END);
	uint64_t s = (uint64_t)ftello(img) / 512;
	sd_sectors = s > 0xffffffff ? 0xffffffff : (uint32_t)s;
	return 0;
}
int sd_read(uint32_t l, uint32_t n, void *b) { fseeko(img, (off_t)l * 512, SEEK_SET); return fread(b, 512, n, img) != n; }
int sd_write(uint32_t l, uint32_t n, const void *b) { fseeko(img, (off_t)l * 512, SEEK_SET); return fwrite(b, 512, n, img) != n; }
static uint32_t rate = 44100;
static int (*hook)(void);
void audio_init(void) {}
void audio_start(uint32_t hz) { rate = hz; }
void audio_volume(uint32_t v) { (void)v; }
int audio_queue(const void *p, uint32_t n) { (void)p; queued++; now_us += (uint64_t)n / 4 * 1000000 / rate; step(); return hook && hook() ? -1 : 0; }
void audio_halt(void) {}
void audio_stop(void) {}
void audio_set_wait_hook(int (*h)(void)) { hook = h; }
int adc_open(uint32_t a, uint32_t b, uint32_t c) { (void)a; (void)b; (void)c; return 0; }
int adc_queue(void *b, uint32_t n) { for (uint32_t i = 0; i < n / 4; i++) ((uint32_t *)b)[i] = (uint32_t)((rand() % 9000) - 4500) << 16; now_us += n / 4 * 1000000ull / 24000; step(); return 0; }
int adc_wait_one(void) { return 0; }
void adc_close(void) {}
void power_off(void) { printf("POWER OFF\n"); exit(0); }
void power_reboot_adfu(void) { printf("REBOOT ADFU\n"); exit(0); }
void power_reboot_stock(void) { printf("REBOOT STOCK\n"); exit(0); }
/* libc.c helpers without its mem/str functions */
const char *strrchr_last(const char *path) { const char *l = path; for (const char *p = path; *p; p++) if (*p == '/' && p[1]) l = p + 1; return l == path ? "SD CARD" : l; }
char *strrchr_last_slash(char *p) { return strrchr(p, '/'); }
void *os_main(void);
int main(int c, char **v)
{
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
	script = strdup(v[2]);
	os_main();
}
/* ---- stand-in Bluetooth module: answers the real driver byte for byte ---- */
#include "bt.h"
static uint8_t rq[4096];
static unsigned rh, rt_;
static struct { uint64_t at; uint8_t op, n, d[48]; } ev[64];
static int bt_on, linked;
static const uint8_t A1[6] = { 0x11, 0x22, 0x33, 0x44, 0x55, 0x66 }, A2[6] = { 0xaa, 0xaa, 1, 2, 3, 4 }, A3[6] = { 9, 8, 7, 6, 5, 4 };
static void later(int ms, int op, const void *d, int n)
{
	for (int i = 0; i < 64; i++)
		if (!ev[i].at) { ev[i].at = now_us + (uint64_t)ms * 1000 + 1; ev[i].op = (uint8_t)op; ev[i].n = (uint8_t)n; memcpy(ev[i].d, d, (size_t)n); return; }
	abort();
}
static void found(int ms, const uint8_t *a, int major, const char *name)
{
	uint8_t d[48] = { 0 };
	memcpy(d, a, 6); d[6] = 0xc0; d[7] = 0x24; d[8] = (uint8_t)major; d[9] = 4;
	memcpy(d + 10, name, strlen(name));
	later(ms, 3, d, 10 + (int)strlen(name));
}
static void lnk(int ms, int s, const uint8_t *a) { uint8_t d[8] = { (uint8_t)s, 0 }; memcpy(d + 2, a, 6); later(ms, 2, d, 8); }
void bt_hw_on(void) { bt_on = 1; if (!getenv("BTDEAD")) later(300, 0x23, "", 0); }
void bt_hw_off(void) { bt_on = 0; linked = 0; memset(ev, 0, sizeof ev); rh = rt_; }
void bt_hw_tx(const uint8_t *p, int n)
{
	uint8_t s = 0, op = p[3];
	for (int i = 1; i < n; i++) s = (uint8_t)(s + p[i]);
	if (p[0] != 0xaa || (p[1] << 8 | p[2]) + 4 != n || s) { fprintf(stderr, "bad bt frame\n"); abort(); }
	if (getenv("BTLOG")) { fprintf(stderr, "%u bt cmd %02x:", clock_ms(), op); for (int i = 4; i < n - 1; i++) fprintf(stderr, " %02x", p[i]); fprintf(stderr, "\n"); }
	if (!bt_on || getenv("BTDEAD")) return;
	later(5, 0, &op, 1);
	switch (op) {
	case 0x00:
		found(400, A3, 2, "Someone's phone"); found(700, A1, 4, "WH-1000XM5"); found(1100, A2, 4, "JBL Flip 6 Kitchen Speaker");
		later(9000, 4, "", 0); break;
	case 0x03:
		lnk(100, 5, p + 4);
		if (getenv("BTFAIL")) lnk(2000, 4, p + 4);
		else { lnk(1500, 0, p + 4); lnk(1700, 2, p + 4); linked = 1; }
		break;
	case 0x04: lnk(100, 1, A1); linked = 0; break;
	case 0x25: later(5, 0x25, getenv("BTNOABS") ? "\x81" : "\x40", 1); break;
	case 0x29: later(50, 0x29, "\0", 1); break;
	case 0x2a: if (getenv("BTPAIRED")) { uint8_t d[8 + 10] = { 1, 0 }; memcpy(d + 2, A1, 6); memcpy(d + 8, "WH-1000XM5", 10); later(20, 0x2a, d, 18); } break;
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
		for (int i = 1; i < n; i++) s = (uint8_t)(s + f[i]);
		f[n++] = (uint8_t)-s;
		if (rand() % 3 == 0) rq[rh++ % sizeof rq] = 0xaa; /* line noise */
		for (int i = 0; i < n; i++) rq[rh++ % sizeof rq] = f[i];
		ev[b].at = 0;
	}
	return rt_ == rh ? -1 : rq[rt_++ % sizeof rq];
}
void sim_bt_drop(void) { lnk(1, 1, A1); }
void sim_bt_key(int c) { uint8_t b = (uint8_t)c; later(1, 1, &b, 1); }

struct { uint8_t b[8 + 1024 + 128 * 160]; } art_boot __attribute__((aligned(4)));
struct { uint8_t b[8 + 64 + 64 * 160]; } art_wall __attribute__((aligned(4)));
__attribute__((constructor)) static void load_art(void)
{
	if (getenv("NOART")) return;
	FILE *a = fopen(ARTDIR "/boot.art", "rb"), *b = fopen(ARTDIR "/wallpaper.art", "rb");
	if (a) { if (fread(&art_boot, 1, sizeof art_boot, a) != sizeof art_boot) abort(); fclose(a); }
	if (b) { if (fread(&art_wall, 1, sizeof art_wall, b) != sizeof art_wall) abort(); fclose(b); }
}
