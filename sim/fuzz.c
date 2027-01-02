/* Plays damaged files through the real player and its decoders with memory checks on.
 *   fuzz AMOUNT SEED FILE...     AMOUNT: seconds, or so many files (3000x); fuzz_test.py and codec_test.py make them
 * PCM=FILE takes down what the first one sounds like, FROM=SECOND on, with TONE=NUMBER (eq.h); ALONE=1 without pieces
 * taken in between; PLACES="SECOND SECOND..." with four pieces from each of these places after the first four, and no more;
 * BEFORE=FILE after this one, which is left after four pieces; BYTES=N as if it were so long, with zeros at the end;
 * SPEED=402 at these speeds (player.h), a new one after every 40 pieces, the last one to the end
 * The files are changed at random; the card is slow, fails now and then and lets the sound queue take pieces in the
 * middle of a read; keys pause, wind and leave, and the speed changes. Every file must come to an end, and an undamaged one be heard
 * the same with and without pieces taken in between. Buttons are to be answered within two seconds, whatever is in the file: turns.h
 * tells the time that the player would take. STEP=MS lists the files where that is longer, and shows where the player is then. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <setjmp.h>
#include <unistd.h>
#include "ff.h"
#include "settings.h"
#include "eq.h"
#include "turns.h"
static uint8_t *file;
const char *__ubsan_default_options(void) { return "halt_on_error=1:print_stacktrace=1"; }
static uint64_t size, real, broken; /* there are only zeros from `real` on; a place that cannot be read */
static int in, fail_in, pumping, winding;
static const char *kind; /* ".mp3" ... */
static FILE *pcm;
static unsigned long taken, reads, pieces, files, played, heard_len;
static double secs;
static uint32_t sum, rng = 1, seed0;
static uint32_t rnd(uint32_t n) { rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5; return n ? rng % n : 0; }
#include "player.h"
#include "viz.h"
#include "codec.h"
#include "audio.h"
#include "keys.h"
#include "crash.h"
#include "limit.h"
#include "load.h"
#include "fs.h"
struct record sim_record;
uint32_t load(const char *name, void *to, uint32_t room) { (void)name; memset(to, 0x5a, room); return room; }
int jack_guard, guard_free;
uint32_t audio_idle;
uint32_t cycles(void) { return (uint32_t)(time_us() * 96); }
uint32_t clock_ms(void) { return (uint32_t)(time_us() / 1000); }
/* The longest time until the player looked at the buttons, in this song and in all, and the same for feeding the watchdog */
static uint64_t asked;
static uint32_t song_ms, slow_ms, unfed_ms, step = 2000;
static unsigned long slow_file, unfed_file;
void wdt_poll(uint32_t from)
{
	(void)from;
	turns_feed();
	if (step && time_us() > asked + step * 1000ull) { /* here it is meanwhile */
		__sanitizer_print_stack_trace();
		step = 0;
	}
}
static void answers(void)
{
	uint32_t ms = (uint32_t)((time_us() - asked) / 1000), quiet = (uint32_t)(turns_unfed / TURNS_PER_MS);
	if (ms > song_ms) song_ms = ms;
	if (ms > slow_ms) slow_ms = ms, slow_file = files;
	if (quiet > unfed_ms) unfed_ms = quiet, unfed_file = files;
	asked = time_us();
}
void delay(uint32_t u) { (void)u; }
int stores = 1;
int store_of(const char *path) { (void)path; return 0; }
int store_again(FRESULT r, const char *path) { (void)path; return r == FR_DISK_ERR; }
void speed_look(void) {}
int speed_too_low(void) { return 0; }
struct effort effort = { .most = MHZ_192 };
void stopwatch(int which) { (void)which; }
int dark;
volatile uint32_t *sim_reg(uint32_t a) { static uint32_t r; (void)a; return &r; }
static void bad(const char *s)
{
	FILE *o = fopen("fuzz-bad.bin", "wb");
	fwrite(file, 1, real, o);
	fclose(o);
	printf("FAILED: %s (seed %u, file %lu, %llu bytes %s, kept as fuzz-bad.bin; speed %d, tone %d, piece %lu%s%s)\n",
		s, seed0, files, (unsigned long long)size, kind, set.speed, set.tone, pieces, pumping ? ", others taken in between" : "", winding ? ", with keys" : "");
	exit(1);
}
static void room(void);
static void pump(void)
{
	if (in || !pumping) return;
	in = 1;
	for (uint32_t n = rnd(4); n; n--) { uint32_t was = song.played; room(); player_pump(); taken += song.played != was; }
	in = 0;
}
FRESULT f_open(FIL *f, const char *p, BYTE m) { (void)p; (void)m; memset(f, 0, sizeof *f); f->obj.objsize = size; return FR_OK; }
FRESULT f_close(FIL *f) { (void)f; return FR_OK; }
FRESULT f_write(FIL *f, const void *b, UINT n, UINT *bw) { (void)f; (void)b; (void)n; *bw = 0; bad("a song writes"); return FR_DENIED; }
FRESULT f_unload(FATFS *fs) { (void)fs; return FR_OK; }
void f_ahead(FIL *f, void (*between)(FATFS *fs)) { (void)f; (void)between; }
/* The way there is counted along the clusters, from the beginning if it goes back: 128 of 32 KB to a sector of the list, and
 * eight of those come at a time. */
FRESULT f_lseek(FIL *f, FSIZE_t to)
{
	if (fail_in && !--fail_in) return FR_DISK_ERR;
	if (to > size) to = size;
	uint64_t from = to < f->fptr ? 0 : f->fptr >> 25;
	waited_us += 1500 * ((to >> 25) - from);
	if (to >> 25 != from) turns_feed();
	f->fptr = to;
	return FR_OK;
}
static void piece(char *to, uint64_t at, UINT n)
{
	UINT there = at >= real ? 0 : real - at < n ? (UINT)(real - at) : n;
	if (there) memcpy(to, file + at, there);
	memset(to + there, 0, n - there);
}
FRESULT f_read(FIL *f, void *b, UINT n, UINT *br)
{
	*br = 0;
	if (++reads > 2000 + size / 25) bad("reads on and on"); /* M4A takes 32 bytes of its tables at a time */
	if (fail_in && !--fail_in) return FR_DISK_ERR;
	if (broken && f->fptr <= broken && f->fptr + n > broken) return FR_DISK_ERR;
	uint64_t left = size - f->fptr;
	n = n > left ? (UINT)left : n;
	turns_read(f->fptr, n);
	UINT half = pumping && n ? rnd(n) : 0;
	piece(b, f->fptr, half);
	pump();
	piece((char *)b + half, f->fptr + half, n - half);
	pump();
	f->fptr += *br = n;
	return FR_OK;
}
#define NOT_COUNTED __attribute__((no_sanitize_coverage)) /* the player would not do that: turns.h */
static struct { const void *p; uint32_t n, sum; } q[AUDIO_BUFS], over; /* over: the last one that was played, which the channel may still have */
int audio_n, audio_most = AUDIO_BUFS - 2, audio_ending;
static NOT_COUNTED uint32_t sum_of(const void *p, uint32_t n) { uint32_t h = 1; for (const uint32_t *w = p; n; n -= 4) h = h * 31 + *w++; return h; }
static uint32_t qhz;
static struct { int16_t s[DIE_AWAY + 1][2]; uint32_t n; } tail; /* the last samples that were heard */
static double lasts(uint32_t n) { return n / (double)qhz * (set.speed < 5 ? 4 + set.speed : 3) / 4; } /* seconds of the song */
/* Time goes by until another piece may be made: the oldest ones are over then. */
static NOT_COUNTED void room(void)
{
	for (; audio_n >= audio_most; audio_n--) {
		if (sum_of(q[0].p, q[0].n) != q[0].sum || (over.p && sum_of(over.p, over.n) != over.sum)) bad("a piece was written over before it was played");
		over = q[0];
		memmove(q, q + 1, sizeof q - sizeof *q);
	}
}
void audio_drop(void) { audio_n = 0; over.p = 0; }
void audio_start(uint32_t hz, int middle) { (void)middle; if (!audio_divider(hz)) bad("a rate that cannot be played"); qhz = hz; audio_drop(); audio_most = AUDIO_BUFS - 2; }
void audio_resume(uint32_t hz) { if (qhz && hz != qhz) bad("goes on at another rate"); }
void audio_halt(void) {}
void audio_stop(void) { audio_drop(); }
void audio_set_wait_hook(int (*h)(void)) { (void)h; }
int audio_queue(const void *p, uint32_t n)
{
	if (n & 3 || n > AUDIO_BYTES) bad("wrong length of a piece");
	if (winding && !in && audio_n >= audio_most && !rnd(60)) return -1; /* the buttons are looked at only while it waits */
	room();
	if (!n) return 0;
	q[audio_n].p = p; q[audio_n].n = n; q[audio_n++].sum = sum_of(p, n);
	if (pcm && fwrite(p, 1, n, pcm) != n) bad("no room for the sound on this computer");
	for (uint32_t i = 0; i < n; i++) sum = (sum ^ ((const uint8_t *)p)[i]) * 16777619u;
	for (uint32_t i = 0; i < n; i += 4) memcpy(tail.s[tail.n++ % (DIE_AWAY + 1)], (const uint8_t *)p + i, 4);
	heard_len += n;
	secs += lasts(n / 4);
	pieces++;
	if (pieces > 400 + size * 8) bad("plays on and on");
	return 0;
}
const void *audio_playing(uint32_t *n) /* 0 = it has run out */
{
	static int16_t some[AUDIO_BYTES / 2];
	uint32_t r = rnd(4);
	*n = !r ? 0 : r == 1 ? rnd(AUDIO_BYTES / 4) * 4 : AUDIO_BYTES;
	return some;
}
int guard_poll(void) { pump(); return 0; }
struct settings set;
int guard_settle(void) { return 0; }
int guard_take_event(void) { return 0; }
int guard_must_pause(void) { return 0; }
void guard_user_play(void) { }
void guard_quiet(void) {}
int powermenu(void) { return 0; }
uint8_t cover_part; /* only the first look of the visualizer */
const struct viz_part cover_viz;
void viz_wave(const int16_t *s, int n) { (void)s; if (n <= 0 || n > AUDIO_BYTES / 4) bad("picture of a wrong length"); }
static const char *speeds = "0"; /* still to come */
void place_recall(void) { set.speed = winding ? (uint8_t)rnd(TEMPOS) : (uint8_t)(*speeds - '0'); }
static void next_speed(void)
{
	static unsigned long at = 40;
	if (winding && !rnd(50)) set.speed = (uint8_t)rnd(TEMPOS);
	if (!winding && speeds[1] && pieces >= at) {
		at += 40;
		set.speed = (uint8_t)(*++speeds - '0');
	}
}
static char *places; /* still to go to */
static unsigned long since; /* the last one: the keys are asked for in silence, too */
volatile uint32_t key_inject;
int keys_poll(void)
{
	answers();
	if (key_inject) { /* put back by the player in the last moment of a song */
		int k = (int)key_inject;
		key_inject = 0;
		return k;
	}
	if (places && pieces >= since + 4) {
		char *next;
		since = pieces;
		long to = strtol(places, &next, 10);
		if (next == places) return KEY_BACK;
		player_seek((int)to - (int)player_secs);
		places = next;
	}
	if (!winding) return KEY_NONE;
	uint32_t r = rnd(400);
	return r < 12 ? KEY_PLAY : r < 30 ? KEY_FWD : r < 44 ? KEY_RWD : r == 45 ? KEY_BACK : r == 46 ? KEY_POWER : r == 47 ? KEY_NEXT : KEY_NONE;
}
static void on_start(void) { }
static void on_progress(uint32_t pos, uint32_t total) { next_speed(); player_fill(); if (pos > total) bad("place beyond the end"); if (total > size) bad("longer than the file"); }
static int on_wake(int k) { (void)k; pump(); return 0; }
static void on_levels(const uint8_t *l, int n) { (void)l; (void)n; pump(); }
static struct player_ui ui = { on_start, on_progress, 0, 0, on_levels, 0, on_wake, 0 };

/* Behind the last song comes silence, always as long, and it begins where the song has ended. It is no part of the song: who counts those never sees it */
static void silence(void)
{
	if (tail.n < DIE_AWAY) bad("no silence behind the song");
	for (uint32_t c = 0; c < 2; c++) {
		int was = tail.n > DIE_AWAY ? tail.s[(tail.n - DIE_AWAY - 1) % (DIE_AWAY + 1)][c] : 0;
		for (uint32_t i = tail.n - DIE_AWAY; i != tail.n && !set.tone; i++) {
			int now = tail.s[i % (DIE_AWAY + 1)][c];
			if (now != (i == tail.n - DIE_AWAY ? was : was * 63 / 64) && (now || i != tail.n - DIE_AWAY)) {
				printf("sample %u of the silence is %d, before it is %d; speed %d\n", i - (tail.n - DIE_AWAY), now, was, set.speed);
				bad("the silence behind the song does not begin where it has ended");
			}
			was = now;
		}
	}
	heard_len -= DIE_AWAY * 4;
	secs -= lasts(DIE_AWAY);
	if (pcm && (fflush(pcm) || ftruncate(fileno(pcm), ftell(pcm) - DIE_AWAY * 4))) bad("the file with the sound cannot be made shorter");
}

static void stuck(int k) { (void)k; bad("no end"); }
static int play(uint32_t s, int pumps, int wind)
{
	limit(30, stuck);
	static uint32_t last; /* Nobody clears the memory: it is as after another song, all numbers large as floating point, too; the next time, as after this one */
	for (uint32_t i = 0; i < CODEC_MEM / 4 && s != last; i++) { rnd(1); codec_mem[i] = rng | 1u << 30; }
	for (uint32_t i = 0; i < CODEC_MORE / 4; i++) { rnd(1); codec_more[i] = rng | 1u << 30; }
	for (int i = 0; i < 2 * PIECE; i++) song_wide[i] = (int16_t)rnd(1 << 16);
	last = s;
	rng = s; pumping = pumps; winding = wind; sum = 2166136261u; reads = pieces = heard_len = since = tail.n = 0; secs = 0; audio_drop(); qhz = 0;
	char name[16] = "a";
	asked = time_us();
	song_ms = 0;
	step = getenv("STEP") ? (uint32_t)atoi(getenv("STEP")) : 2000;
	turns_feed();
	turns_unfed = key_inject = 0; /* what was pressed at the end of the song before is not for this one */
	int r = player_play(strcat(name, kind), &ui);
	winding = 0; /* nothing interrupts the silence */
	player_rest(); /* no other song follows */
	if (r == PLAYER_DONE || (r == PLAYER_ERROR && tail.n == DIE_AWAY)) silence(); /* an error: there is no sound in the file */
	answers();
	if (song_ms > 2000) bad("it does not answer for more than two seconds");
	if (turns_unfed > 1000 * TURNS_PER_MS) bad("the watchdog is not fed for a second");
	if (!step) printf("file %lu, %llu bytes %s, by \"%s\": no answer for %u ms, watchdog %lu ms\n", files, (unsigned long long)size, kind, player_artist, song_ms, turns_unfed / TURNS_PER_MS);
	return r;
}
static uint64_t contents(const char *name, uint8_t **b)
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
	int n = c - 3;
	uint8_t **src = calloc((size_t)c, sizeof(*src));
	uint64_t *len = calloc((size_t)c, sizeof(*len));
	seed0 = (uint32_t)atoi(v[2]);
	if (getenv("TONE")) set.tone = (uint8_t)atoi(getenv("TONE"));
	if (getenv("SPEED")) speeds = getenv("SPEED");
	uint32_t s = seed0 * 2654435761u | 1;
	for (int i = 0; i < n; i++) len[i] = contents(v[i + 3], &src[i]);
	if (getenv("BEFORE")) {
		kind = strrchr(getenv("BEFORE"), '.');
		size = real = contents(getenv("BEFORE"), &file);
		places = "";
		play(1, 0, 0);
	}
	for (int k = 0; k < n; k++, files++) { /* first as they are: the length shown must be right in the end */
		file = src[k]; size = real = len[k]; kind = strrchr(v[k + 3], '.');
		if (getenv("BYTES")) size = strtoull(getenv("BYTES"), 0, 10);
		pcm = !k && getenv("PCM") ? fopen(getenv("PCM"), "wb") : 0;
		if (pcm && getenv("FROM")) player_resume_secs = (uint32_t)atoi(getenv("FROM"));
		places = k ? 0 : getenv("PLACES");
		int r = play(1, !getenv("ALONE") && !places, 0);
		player_resume_secs = 0;
		if (pcm && fclose(pcm)) bad("no room for the sound on this computer");
		pcm = 0;
		double d = secs - player_total_secs;
		if (places) {
			printf("%lu reads\n", reads);
			return 0;
		}
		printf("%s: %s, %.1f s, shown %u of %u s, \"%s\" by \"%s\"\n", v[k + 3], r == PLAYER_DONE ? "played" : "refused", secs, player_secs, player_total_secs, player_title, player_artist);
		if ((d < -1.5 || d > 1.5 || player_secs > player_total_secs + 1) && !strstr(v[k + 3], "mixed") && !getenv("FROM")) bad("wrong length of the song");
	}
	for (unsigned long done = 0; go_on(v[1], done); done++, files++) {
		rng = s;
		int k = (int)rnd((uint32_t)n), other = (int)rnd((uint32_t)n);
		kind = strrchr(v[(rnd(50) ? k : other) + 3], '.'); /* now and then the wrong one */
		uint32_t from = rnd(3) ? 0 : rnd((uint32_t)len[k]), cut = rnd(3) ? (uint32_t)len[k] - from : rnd((uint32_t)len[k] - from + 1), add = rnd(4) ? 0 : rnd((uint32_t)len[other]);
		size = real = (uint64_t)cut + add;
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
		set.tone = (uint8_t)rnd(NTONES);
		speeds = rnd(3) ? "0" : (const char *[]){ "1", "2", "3", "4", "5" }[rnd(5)];
		uint32_t t = rng;
		int a = play(t, 0, 0);
		uint32_t h = sum;
		unsigned long l = heard_len;
		played += l > 0;
		int mpeg = song.codec == &codec_mp3 || song.codec == &codec_mp2; /* where they go on behind damage depends on how much they see */
		if ((play(t, 1, 0) != a || sum != h || heard_len != l) && (whole || !mpeg)) bad("sounds different when pieces are taken in between");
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
	printf("ok    fuzz: seed %u, %lu files, %lu with sound, %lu pieces taken in between: all came to an end; it answers after %u ms at most (file %lu), %u ms without the watchdog (file %lu)\n",
		seed0, files, played, taken, slow_ms, slow_file, unfed_ms, unfed_file);
	return 0;
}
