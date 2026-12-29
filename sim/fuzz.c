/* Plays damaged files through the real player (player.c, minimp3) with memory checks on.
 *   fuzz SECONDS SEED FILE...     (fuzz_test.py makes the files)
 * The files are changed at random; the card is slow, fails now and then and lets the sound queue take pieces in the
 * middle of a read; keys pause, wind and leave. Every file must come to an end, and an undamaged one be heard the same
 * with and without pieces taken in between. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <setjmp.h>
#include "ff.h"
static uint8_t *file;
static uint64_t size, broken; /* a place that cannot be read */
static int in, fail_in, pumping, winding, wav;
static unsigned long taken, reads, pieces, files, played, heard_len;
static double secs;
static uint32_t sum, rng = 1, seed0;
static uint32_t rnd(uint32_t n) { rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5; return n ? rng % n : 0; }
#include "../os/src/player.c"
struct record sim_record;
int jack_guard, guard_free;
uint32_t audio_idle;
static uint32_t now;
uint32_t cycles(void) { return now += 100; }
uint32_t clock_ms(void) { return now / 96000; }
void delay(uint32_t u) { (void)u; }
static void bad(const char *s)
{
	FILE *o = fopen("fuzz-bad.bin", "wb");
	fwrite(file, 1, size, o);
	fclose(o);
	printf("FAILED: %s (seed %u, file %lu, %llu bytes %s, kept as fuzz-bad.bin)\n", s, seed0, files, (unsigned long long)size, wav ? "WAV" : "MP3");
	exit(1);
}
static void pump(void)
{
	if (in || !pumping) return;
	in = 1;
	for (uint32_t n = rnd(4); n; n--) { uint32_t was = m.at; player_pump(); taken += m.at != was; }
	in = 0;
}
FRESULT f_open(FIL *f, const char *p, BYTE m) { (void)p; (void)m; memset(f, 0, sizeof *f); f->obj.objsize = size; return FR_OK; }
FRESULT f_close(FIL *f) { (void)f; return FR_OK; }
FRESULT f_lseek(FIL *f, FSIZE_t to) { if (fail_in && !--fail_in) return FR_DISK_ERR; f->fptr = to > size ? size : to; return FR_OK; }
FRESULT f_read(FIL *f, void *b, UINT n, UINT *br)
{
	*br = 0;
	if (++reads > 2000 + size / 100) bad("reads on and on");
	if (fail_in && !--fail_in) return FR_DISK_ERR;
	if (broken && f->fptr <= broken && f->fptr + n > broken) return FR_DISK_ERR;
	uint64_t left = size - f->fptr;
	n = n > left ? (UINT)left : n;
	UINT half = pumping && n ? rnd(n) : 0;
	memcpy(b, file + f->fptr, half);
	pump();
	memcpy((char *)b + half, file + f->fptr + half, n - half);
	pump();
	f->fptr += *br = n;
	return FR_OK;
}
static const void *q[AUDIO_BUFS];
static int qn;
static uint32_t qhz;
void audio_start(uint32_t hz) { if (!audio_divider(hz)) bad("a rate that cannot be played"); qhz = hz; qn = 0; }
void audio_resume(uint32_t hz) { if (qhz && hz != qhz) bad("goes on at another rate"); }
void audio_halt(void) {}
void audio_drop(void) { qn = 0; }
void audio_stop(void) { qn = 0; }
void audio_set_wait_hook(int (*h)(void)) { (void)h; }
int audio_queue(const void *p, uint32_t n)
{
	if (!n || n & 3 || n > AUDIO_BYTES) bad("wrong length of a piece");
	if (winding && !in && !rnd(60)) return -1;
	if (qn > AUDIO_BUFS - 3) { memmove(q, q + 1, sizeof q - sizeof *q); qn--; }
	for (int i = 0; i < qn; i++) if (q[i] == p) bad("a queued piece was written over");
	q[qn++] = p;
	for (uint32_t i = 0; i < n; i++) sum = (sum ^ ((const uint8_t *)p)[i]) * 16777619u;
	heard_len += n;
	secs += n / 4 / (double)qhz;
	pieces++;
	if (pieces > 400 + size * 8) bad("plays on and on");
	return 0;
}
const void *audio_playing(uint32_t *n) { static int16_t some[AUDIO_BYTES / 2]; *n = rnd(2) ? AUDIO_BYTES : rnd(AUDIO_BYTES / 4) * 4; return some; }
int guard_poll(void) { pump(); return 0; }
int guard_settle(void) { return 0; }
int guard_take_event(void) { return 0; }
int guard_must_pause(void) { return 0; }
int guard_user_play(void) { return 1; }
void guard_quiet(void) {}
int powermenu(void) { return 0; }
void viz_wave(const int16_t *s, int n) { (void)s; if (n <= 0 || n > AUDIO_BYTES / 4) bad("picture of a wrong length"); }
int keys_poll(void)
{
	if (!winding) return KEY_NONE;
	uint32_t r = rnd(400);
	return r < 12 ? KEY_PLAY : r < 30 ? KEY_FWD : r < 44 ? KEY_RWD : r == 45 ? KEY_BACK : r == 46 ? KEY_POWER : r == 47 ? KEY_NEXT : KEY_NONE;
}
static void on_start(uint32_t hz, uint32_t ch, uint32_t kbps) { (void)hz; (void)ch; (void)kbps; }
static void on_progress(uint32_t pos, uint32_t total) { player_fill(); if (pos > total) bad("place beyond the end"); if (total != (uint32_t)size && !wav) bad("wrong length"); }
static int on_wake(int k) { (void)k; pump(); return 0; }
static void on_levels(const uint8_t *l, int n) { (void)l; (void)n; pump(); }
static struct player_ui ui = { on_start, on_progress, 0, 0, on_levels, 0, on_wake };

static int play(uint32_t s, int pumps, int wind)
{
	rng = s; pumping = pumps; winding = wind; sum = 2166136261u; reads = pieces = heard_len = 0; secs = 0; qn = 0; qhz = 0;
	return player_play(wav ? "a.wav" : "a.mp3", &ui);
}
static uint64_t load(const char *name, uint8_t **b)
{
	FILE *f = fopen(name, "rb");
	if (!f) { perror(name); exit(2); }
	fseek(f, 0, SEEK_END);
	uint64_t n = (uint64_t)ftell(f);
	rewind(f);
	*b = malloc(n + 1);
	n = fread(*b, 1, n, f);
	fclose(f);
	return n;
}
int main(int c, char **v)
{
	static uint8_t *src[64];
	static uint64_t len[64];
	int n = c - 3;
	time_t end = time(0) + atoi(v[1]);
	seed0 = (uint32_t)atoi(v[2]);
	uint32_t s = seed0 * 2654435761u | 1;
	for (int i = 0; i < n; i++) len[i] = load(v[i + 3], &src[i]);
	for (int k = 0; k < n; k++, files++) { /* first as they are: the length shown must be right in the end */
		file = src[k]; size = len[k]; wav = !strcmp(strrchr(v[k + 3], '.'), ".wav");
		int r = play(1, 1, 0);
		double d = secs - player_total_secs;
		printf("%s: %s, %.1f s, shown %u of %u s\n", v[k + 3], r == PLAYER_DONE ? "played" : "refused", secs, player_secs, player_total_secs);
		if ((d < -1.5 || d > 1.5 || player_secs > player_total_secs + 1) && !strstr(v[k + 3], "mixed")) bad("wrong length of the song");
	}
	for (; time(0) < end; files++) {
		rng = s;
		int k = (int)rnd((uint32_t)n), other = (int)rnd((uint32_t)n);
		const char *ext = strrchr(v[k + 3], '.');
		wav = !strcmp(ext, ".wav") ? rnd(50) != 0 : rnd(50) == 0;
		uint32_t from = rnd(3) ? 0 : rnd((uint32_t)len[k]), cut = rnd(3) ? (uint32_t)len[k] - from : rnd((uint32_t)len[k] - from + 1), add = rnd(4) ? 0 : rnd((uint32_t)len[other]);
		size = (uint64_t)cut + add;
		file = malloc(size + 1); /* right to the end: nothing may be read past it */
		memcpy(file, src[k] + from, cut);
		memcpy(file + cut, src[other] + len[other] - add, add);
		uint32_t damage = rnd(3) ? rnd(12) : 0;
		int whole = !damage && !add;
		for (uint32_t m = damage; m && size; m--) {
			uint32_t at = rnd(2) ? rnd((uint32_t)size) : rnd(size < 300 ? (uint32_t)size : 300), l = 1 + rnd(rnd(8) ? 4 : 3000);
			int how = (int)rnd(4);
			static const uint8_t odd[] = { 0, 0xff, 0x7f, 0x80, 0xfb, 1 };
			for (; l && at < size; l--, at++) file[at] = how == 0 ? (uint8_t)rnd(256) : how == 1 ? odd[rnd(6)] : how == 2 ? file[at] ^ (uint8_t)(1u << rnd(8)) : 0;
		}
		player_resume_pos = player_resume_secs = 0;
		fail_in = 0;
		uint32_t t = rng;
		int a = play(t, 0, 0);
		uint32_t h = sum;
		unsigned long l = heard_len;
		played += l > 0;
		if ((play(t, 1, 0) != a || sum != h || heard_len != l) && (whole || wav)) bad("sounds different when pieces are taken in between");
		rng = t;
		if (!rnd(3)) fail_in = 1 + (int)rnd(60);
		if (!rnd(3)) { player_resume_pos = rnd((uint32_t)size + 100); player_resume_secs = rnd(5000); }
		if (!rnd(6)) broken = rnd((uint32_t)size + 1);
		play(t, 1, 1);
		broken = 0;
		free(file);
		s = s * 69069 + 1;
		s |= 1;
	}
	printf("fuzz: seed %u, %lu files, %lu with sound, %lu pieces taken in between: all came to an end\n", seed0, files, played, taken);
	return 0;
}
