/* Audio output for A02-OS: stock-equivalent power-up + anti-pop ramp, then DMA streaming of
 * 16-bit interleaved stereo PCM to the DAC FIFO (settings from stock aud_dev.drv). */
#include <string.h>
#include "audio.h"
#include "player.h"
#include "crash.h"

#define DAC_BASE   0xc0180000
#define DAC(o)     REG(DAC_BASE + (o))
#define PMU_BASE   0xc0010000
#define DMA_PEND   REG(0xc0070000)
#define ADMA       2 /* DMA channel used by stock driver for the DAC */
#define DMAC(o)    REG(0xc0070100 + ADMA * 0x100 + (o))

static void fifo_put(int32_t s)
{
	for (int i = 0; i < 20000 && !(DAC(0x08) & 0x80); i++) /* a sample takes 20 us */
		;
	DAC(0x0c) = (uint32_t)s;
	DAC(0x08) = 0x80;
}

static void audio_rate(uint32_t hz)
{
	static const uint8_t divs[7] = { 1, 2, 3, 4, 6, 8, 12 };
	uint32_t fam44 = (hz % 11025) == 0, d = audio_divider(hz), half = d >= 16, i = 0;
	if (!d)
		return;
	while (divs[i] != d >> half)
		i++;
	REG(CMU_BASE + 0x88) = (REG(CMU_BASE + 0x88) & 0xffffffa8u) | fam44 << 6 | half << 4 | i;
}

static void audio_power(void)
{
	REG(PMU_BASE + 0x18) = (REG(PMU_BASE + 0x18) & ~0x20u) | 0x40;
	for (volatile int i = 0; i < 0x14; i++)
		;
	REG(0xc0000004) = (REG(0xc0000004) & ~4u) | 4;
	REG(0xc0000118) = (REG(0xc0000118) & ~0x1fu) | 0x1c;
	REG(0xc000011c) = (REG(0xc000011c) & ~0x1fu) | 0x14;
	delay(20);
}

static void pa_ramp_ac(void)
{
	int32_t v = 0x7ffff;
	int n = 30000;
	static const struct { int until, step; } seg[] = {
		{ 25000, 50 }, { 20000, 45 }, { 15000, 38 }, { 10000, 30 }, { 7000, 26 }, { 5000, 20 }, { 0, 15 },
	};

	audio_rate(48000);
	DAC(0x28) |= 0x80;
	DAC(0x28) &= ~0x300u;
	DAC(0x2c) |= 0x808;
	DAC(0x28) |= 3;
	DAC(0x28) |= 0x14;
	DAC(0x00) |= 1;
	DAC(0x00) |= 0x100;
	DAC(0x00) |= 0x10;
	DAC(0x04) = (DAC(0x04) & 0xffffffc9u) | 1;
	for (int i = 0; i < 0xc0; i++)
		fifo_put(v << 12);
	DAC(0x2c) |= 0x101;
	DAC(0x2c) |= 0x202;
	for (unsigned s = 0; s < sizeof(seg) / sizeof(seg[0]); s++) {
		for (; n > seg[s].until; n--) {
			fifo_put(v << 12);
			v -= seg[s].step;
		}
		wdt_feed();
	}
	for (int i = 0; i < 0x960; i++)
		fifo_put(v << 12);
	DAC(0x28) |= 8;
	DAC(0x28) |= 0x20;
	for (int i = 0; i < 0xc0; i++)
		fifo_put(v << 12);
	DAC(0x2c) &= 0xfffffefeu;
	DAC(0x2c) &= 0xfffffdfdu;
	for (int i = 0; i < 0x60; i++)
		fifo_put(0);
	REG(CMU_BASE + 0x0c) |= 0x800;
	DAC(0x28) &= 0xfffcffffu;
	DAC(0x28) |= 0x10000;
	DAC(0x28) |= 0x40000;
	DAC(0x28) |= 0x300;
	DAC(0x04) &= ~1u;
}

void audio_volume(uint32_t vol)
{
	DAC(0x14) = (DAC(0x14) & 0xfff00f00u) | 0x33700 | (vol & 0xff);
	DAC(0x18) = (DAC(0x18) & 0xfff00f00u) | 0x33700 | (vol & 0xff);
}

void audio_init(void)
{
	audio_power();
	REG(CMU_BASE + 0x0c) |= 4;
	REG(CMU_BASE + 0x0c) |= 0x800;
	REG(CMU_BASE + 0x88) |= 0x400;
	DAC(0x28) = (DAC(0x28) & 0xfffc8fffu) | 0x8000080 | 1u << 10;
	pa_ramp_ac();
	DAC(0x28) |= 7u << 12;
	DAC(0x2c) |= 0x808;
	audio_volume(0xa0);
}

/* The sound queue. In reload mode the channel restarts from its registers as soon as a transfer
 * completes (flag 0xc0070000 bit ch), so whatever comes next must be in the registers before then.
 * q[0] is playing, q[1] is in the registers, the rest wait; audio_pump(), run by every wait loop,
 * moves them up. When nothing waits, silence goes in the registers: running late is a short gap,
 * not the last piece over and over.
 * Writing the registers can, very rarely, race with a completion and leave this list one step ahead
 * of the channel; so the piece just finished is left alone for one more turn (AUDIO_BUFS - 2). */
static struct { const void *pcm; uint32_t bytes; } q[AUDIO_BUFS];
static int qn, running, quiet, draining;
static int due; /* the registers still hold the first piece */
static uint32_t started, pumped, per_frame; /* cycles */
NOINIT static uint8_t silence[3584] __attribute__((aligned(4)));
static int (*wait_hook)(void);

uint32_t audio_underruns, audio_timeouts, audio_idle;

#define DONE() (DMA_PEND & (1u << ADMA))

static void dma_set(const void *pcm, uint32_t bytes)
{
	DMAC(0x08) = (uint32_t)pcm;
	DMAC(0x0c) = 0;
	DMAC(0x18) = bytes;
}

static void set_next(void)
{
	int i = !quiet;
	due = 0;
	if (qn > i)
		dma_set(q[i].pcm, q[i].bytes);
	else
		dma_set(silence, sizeof(silence));
}

void audio_pump(void)
{
	if (!running)
		return;
	uint32_t late = cycles() - pumped;
	pumped += late;
	if (DONE()) {
		DMA_PEND = 1u << ADMA;
		if (!quiet && late > q[0].bytes / 4 * per_frame) /* what was next may have played twice */
			REC->underruns = ++audio_underruns;
		if (due) { /* it started again before anything followed */
			REC->underruns = ++audio_underruns;
		} else {
			if (!quiet) {
				qn--;
				for (int i = 0; i < qn; i++)
					q[i] = q[i + 1];
				if (!qn && !draining)
					REC->underruns = ++audio_underruns;
			}
			quiet = !qn;
		}
		set_next();
	} else if (due && cycles() - started > CYCLES_PER_MS) {
		set_next();
	}
	if (qn < AUDIO_BUFS - 2 && player_pump)
		player_pump();
}

static void begin(void)
{
	DMA_PEND = 1u << ADMA;
	dma_set(q[0].pcm, q[0].bytes);
	DMAC(4) |= 1;
	started = pumped = cycles();
	running = due = 1;
	quiet = 0;
}

/* Immediate. What was queued is kept for audio_resume(). */
void audio_halt(void)
{
	DMAC(4) &= ~1u;
	DMA_PEND = 1u << ADMA;
	running = 0;
}

void audio_drop(void)
{
	audio_halt();
	qn = 0;
}

/* FUN_0d8007f2(0, rate, ch=2, 1, 0): DAC in DMA mode */
static void setup(uint32_t hz)
{
	audio_halt();
	REG(CMU_BASE + 0x0c) |= 4;
	audio_rate(hz);
	per_frame = CYCLES_PER_MS * 1000 / (hz ? hz : 48000);
	REG(CMU_BASE + 0x88) |= 0x400;
	DAC(0x00) = (DAC(0x00) & ~0xcu) | 0x100 | 2u << 2 | 3;
	DAC(0x30) = (DAC(0x30) & 0xf8ff8fffu) | 0x6004000;
	/* FUN_0d80055c(1) */
	DAC(0x04) &= ~0x11u;
	DAC(0x04) |= 1;
	DAC(0x00) |= 0x10;
	DAC(0x0c) = 0;
	DAC(0x04) |= 0x12;
	DAC(0x04) |= 1u << 7;
	/* FUN_0d80059c(ch, 1, 0) */
	DMAC(0x00) = 1u << 20 | 0x40000 | 0x8b00;
	DMAC(0x10) = DAC_BASE + 0x0c;
	DMAC(0x08) = 0;
	DMAC(0x0c) = 0;
}

void audio_start(uint32_t hz)
{
	audio_drop();
	memset(silence, 0, sizeof(silence));
	setup(hz);
}

/* Full set-up, as for a new track: a channel halted mid-buffer is not guaranteed to restart from
 * just a new source address (it froze the player). */
void audio_resume(uint32_t hz)
{
	setup(hz);
	if (qn)
		begin();
}

void audio_set_wait_hook(int (*hook)(void))
{
	wait_hook = hook;
}

const void *audio_playing(uint32_t *bytes)
{
	int i = running && !quiet ? 0 : qn - 1;
	*bytes = qn ? q[i].bytes : 0;
	return qn ? q[i].pcm : silence;
}

/* Waits until at most `left` pieces are queued, polling ~1 ms apart (the spin also sets the
 * jack-guard sample spacing). -1: the hook halted the output. -2: the channel is stuck, a piece
 * lasts 144 ms at most. */
#define STUCK 10
static int wait_for(int left)
{
	static int stuck; /* times in a row */
	uint32_t t0 = cycles(), t = t0;
	int was = qn;
	for (;;) {
		wdt_feed();
		if (qn <= left)
			break;
		if (wait_hook && wait_hook()) {
			audio_halt();
			return -1;
		}
		if (qn != was) {
			was = qn;
			t = cycles();
			stuck = 0;
		} else if (cycles() - t > 500 * CYCLES_PER_MS) {
			REC->stalls = ++audio_timeouts;
			if (++stuck > STUCK) /* setting it up again does not help: let the watchdog restart the player */
				for (;;)
					;
			audio_halt();
			return -2;
		}
		for (volatile int i = 0; i < 0x2000 && !DONE(); i++)
			;
	}
	audio_idle = cycles() - t0;
	return 0;
}

int audio_queue(const void *pcm, uint32_t bytes)
{
	int e = running ? wait_for(AUDIO_BUFS - 3) : 0;
	if (e)
		return e;
	audio_pump(); /* a completion now, not between the next lines */
	q[qn].pcm = pcm;
	q[qn].bytes = bytes;
	qn++;
	if (!running) {
		if (qn >= 2) /* a head start before the sound begins */
			begin();
	} else if (!due && qn - 1 == !quiet) {
		set_next();
	}
	return 0;
}

/* Lets the queued audio finish (end of track), then stops the channel. */
void audio_stop(void)
{
	if (qn && !running)
		begin();
	draining = 1;
	if (running)
		wait_for(0);
	draining = 0;
	audio_drop();
}
