/* A model of the sound output for host tests of audio.c: the reload-mode DMA channel. Time passes with every register
 * access, so transfers complete at any point in between. */
#include <stdio.h>
#include <stdlib.h>
#include "audio.h"
#include "crash.h"
#include "player.h"

struct record sim_record;
static int fails;
#define CHECK(c, m) do { if (!(c)) { printf("FAIL %s:%d %s\n", __FILE__, __LINE__, m); fails++; } } while (0)

static uint64_t t;
static uint32_t regs[64], src, dst_len, pend, on;
static uint64_t ends;
static int hung, odd; /* odd: its count of what is left stands still, 1 at nothing, 2 at everything */
static uint32_t chiming, heard; /* chime_test.c: where its pieces are, and how many were played to their end */
static uint32_t buf[AUDIO_BUFS][AUDIO_BYTES / 4], serial[AUDIO_BUFS]; /* serial: the number of the piece that is in there */
static uint32_t want = 1, late_silence, repeats;
static uint32_t cur_id, step, sample = 2000; /* sample: how long one takes, 48 kHz at 96 MHz */
static uint32_t transfers, latest[AUDIO_BUFS]; /* so far; the number of the latest one of each buffer */
static uint32_t ring[18432 / 4]; /* played by itself */
static uint32_t ring_from, turns;
static int ringing;
static uint32_t *out, nout, taken; /* what the converter gets, if anybody wants to know; so many are of the present piece */

#define MARK 0x40000000u /* told apart from what the driver writes */

static int which(uint32_t a)
{
	uint32_t at = a - (uint32_t)(uintptr_t)buf;
	return at < sizeof(buf) ? (int)(at / AUDIO_BYTES) : -1;
}

/* what the channel's address means here, where there are more than 32 bits of it */
static const uint32_t *memory(uint32_t a) { return (const uint32_t *)((uintptr_t)buf + (uintptr_t)(int32_t)(a - (uint32_t)(uintptr_t)buf)); }

/* A sample is read when its time has come, not before. */
static void listen(void)
{
	uint32_t n = t < ends ? (uint32_t)((ends - t + sample - 1) / sample) : 0;
	for (n = dst_len / 4 - n; out && taken < n; taken++)
		out[nout++] = memory(src)[taken];
}

static void latch(void)
{
	src = regs[2];
	dst_len = regs[6];
	ends = t + (uint64_t)dst_len / 4 * sample;
	taken = 0;
	if (chiming) { /* from its buffer, up to the end of that, and from one other place: the silence */
		static uint32_t other;
		uint32_t in = src - chiming;
		CHECK(in < SHARED_BUF ? in + dst_len <= SHARED_BUF : !other || other == src, "the sound comes from somewhere else");
		other = in < SHARED_BUF ? other : src;
		return;
	}
	if (ringing) {
		CHECK(src == (uint32_t)(uintptr_t)ring + (turns ? 0 : ring_from) && dst_len == sizeof(ring) - (turns ? 0 : ring_from), "ring");
		turns++;
		return;
	}
	int b = which(src);
	transfers++;
	if (b >= 0)
		latest[b] = transfers;
	cur_id = b < 0 ? 0 : serial[b];
	if (out) /* then the samples tell */
		return;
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
	if (on)
		listen();
	if (!(regs[1] & 1))
		on = 0;
	while (on && !hung && t >= ends) {
		int b = which(src);
		heard += chiming && src - chiming < SHARED_BUF;
		CHECK(b < 0 || serial[b] == cur_id, "a piece was overwritten while it played");
		pend = 1;
		uint64_t now = t;
		t = ends;
		latch();
		t = now;
		listen();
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
	regs[7] = !on || odd == 1 ? 0 : odd ? dst_len : (uint32_t)((ends - t + sample - 1) / sample * 4);
	if (a >= 0xc0070300 && a < 0xc0070320)
		return &regs[(a - 0xc0070300) / 4];
	dummy[i = (i + 1) & 3] = 0;
	return &dummy[i];
}

uint32_t cycles(void) { t += 20; return (uint32_t)t; }
uint32_t on_crystal(void) { return 0; }
void clock_back(uint32_t was) { (void)was; }
struct effort effort;
void delay(uint32_t u)
{
	while (u--) {
		if (chiming)
			wdt_feed(); /* as the real one does; the other tests feed it by themselves */
		t += 100000;
	}
}
