/* Host test of the sound queue (audio.c) on a model of the reload-mode DMA channel. Time passes with
 * every register access, so transfers complete at any point in between. Checks that every piece is
 * played once, in order and unchanged, with nothing but silence between late ones. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <signal.h>
#include <unistd.h>
#include <sys/wait.h>
#include "audio.h"
#include "crash.h"

struct record sim_record;
static int fails;
#define CHECK(c, m) do { if (!(c)) { printf("FAIL %s:%d %s\n", __FILE__, __LINE__, m); fails++; } } while (0)

static uint64_t t;
static uint32_t regs[64], src, dst_len, pend, on;
static uint64_t ends;
static int hung;
static uint32_t buf[AUDIO_BUFS][AUDIO_BYTES / 4]; /* word 0 = serial number */
static uint32_t want = 1, late_silence, repeats;
static uint32_t cur_id, step;

#define MARK 0x40000000u /* told apart from what the driver writes */

static int which(uint32_t a)
{
	for (int i = 0; i < AUDIO_BUFS; i++)
		if ((uint32_t)(uintptr_t)buf[i] == a)
			return i;
	return -1;
}

static void latch(void)
{
	int b = which(regs[2]);
	src = regs[2];
	dst_len = regs[6];
	ends = t + (uint64_t)dst_len / 4 * 2000; /* 48 kHz at 96 MHz */
	cur_id = b < 0 ? 0 : buf[b][0];
	if (b < 0) {
		late_silence++;
	} else if (cur_id == want) {
		want++;
	} else {
		CHECK(cur_id + 1 == want, "played out of order");
		repeats++;
	}
}

static void hw(void)
{
	if ((regs[1] & 1) && !on && !hung) {
		on = 1;
		latch();
	}
	if (!(regs[1] & 1))
		on = 0;
	while (on && !hung && t >= ends) {
		int b = which(src);
		CHECK(b < 0 || buf[b][0] == cur_id, "a piece was overwritten while it played");
		pend = 1;
		uint64_t now = t;
		t = ends;
		latch();
		t = now;
	}
}

volatile uint32_t *sim_reg(uint32_t a)
{
	static uint32_t dummy[4], pr;
	static int i;
	t += (uint32_t)rand() % step;
	if (!(pr & MARK) && (pr & 4)) /* written: clears */
		pend = 0;
	pr = MARK;
	hw();
	if (a == 0xc0070000) {
		pr = MARK | (pend ? 4 : 0);
		return &pr;
	}
	pr = MARK;
	if (a >= 0xc0070300 && a < 0xc0070320)
		return &regs[(a - 0xc0070300) / 4];
	dummy[i = (i + 1) & 3] = 0;
	return &dummy[i];
}

uint32_t cycles(void) { t += 20; return (uint32_t)t; }
void delay(uint32_t u) { t += u * 100000; }

static void run(int pieces, uint32_t decode_max, int late_every, int halts, uint32_t st)
{
	step = st;
	int b = 0;
	uint32_t id = want;
	uint32_t u0 = audio_underruns, s0 = late_silence;
	uint32_t r0 = repeats;
	audio_start(48000);
	for (int i = 0; i < pieces && fails < 5; i++) {
		uint32_t len = AUDIO_BYTES;
		if (i == pieces - 1)
			len = 400;
		buf[b][0] = id++;
		t += (uint32_t)rand() % decode_max;
		for (int k = rand() % 8; k; k--) /* wait loops elsewhere */
			wdt_feed();
		if (late_every && rand() % late_every == 0)
			for (int k = rand() % 60; k; k--) { /* a slow card: up to 0.6 s, but its wait loop runs */
				t += (uint32_t)rand() % 1000000;
				wdt_feed();
			}
		if (halts && rand() % 50 == 0) {
			audio_halt();
			t += (uint32_t)rand() % 9000000;
			hw();
			audio_resume(48000);
			hw();
		}
		int e = audio_queue(buf[b], len);
		CHECK(!e, "queue refused");
		b = (b + 1) % AUDIO_BUFS;
	}
	audio_stop();
	hw();
	CHECK(want == id, "pieces were lost at the end");
	if (!halts)
		CHECK(repeats - r0 <= (st > 100 ? 40 : 0), "a piece came twice");
	if (!late_every)
		CHECK(audio_underruns == u0 && late_silence - s0 <= 2, "gap although the decoder kept up");
}

static void given_up(int s) { (void)s; _exit(audio_timeouts == 10 ? 42 : 1); }

/* A channel that stays dead (once already, in main) although it is set up again must end in a loop that feeds no watchdog. */
static int dead_for_good(void)
{
	int st = 0;
	pid_t p = fork();
	if (!p) {
		audio_timeouts = 0;
		signal(SIGALRM, given_up);
		alarm(3);
		audio_start(44100);
		for (int i = 0; i < 1000; i++)
			if (audio_queue(buf[i % AUDIO_BUFS], AUDIO_BYTES))
				audio_resume(44100);
		_exit(2);
	}
	waitpid(p, &st, 0);
	return WIFEXITED(st) && WEXITSTATUS(st) == 42;
}

int main(void)
{
	for (int seed = 0; seed < 4; seed++) {
		srand((unsigned)seed);
		repeats = 0;
		run(600, 1500000, 0, 0, 40);  /* decoding takes 0-16 ms of the 24 ms */
		run(600, 1500000, 20, 0, 40); /* and is late now and then */
		run(600, 1500000, 0, 1, 40);  /* pauses */
		run(6000, 1500000, 20, 0, 900); /* far more chances to meet a completion mid-way */
		run(1, 1000, 0, 0, 40);
		run(2, 1000, 0, 0, 40);
	}
	hung = 1; /* a dead channel must come back as an error, not hang */
	audio_start(44100);
	int e = 0;
	for (int i = 0; i < 9 && !e; i++)
		e = audio_queue(buf[i % AUDIO_BUFS], AUDIO_BYTES);
	CHECK(e == -2, "dead channel not noticed");
	CHECK(dead_for_good(), "no restart with a dead channel");
	for (uint32_t hz = 0; hz < 400000; hz++) {
		uint32_t d = audio_divider(hz);
		CHECK(!d || d * hz == 192000 || d * hz == 176400, "wrong divider");
	}
	static const uint32_t ok[] = { 8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000, 88200, 96000 };
	for (unsigned i = 0; i < sizeof(ok) / sizeof(ok[0]); i++)
		CHECK(audio_divider(ok[i]), "rate missing");
	printf(fails ? "audio_test: %d FAILED\n" : "audio_test: all passed\n", fails);
	return fails != 0;
}
