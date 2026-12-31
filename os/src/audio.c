/* Sound output: switched on as the original system does it, with a slow start against the click, then a queue of 16-bit
 * stereo pieces that the DMA sends to the DAC. */
#include <string.h>
#include "audio.h"
#include "player.h"
#include "crash.h"

#define DAC_BASE   0xc0180000
#define DAC(o)     REG(DAC_BASE + (o))
#define PMU_BASE   0xc0010000
#define DMA_PEND   REG(0xc0070000)
#define ADMA       2 /* the DMA channel, as in the original system */
#define DMAC(o)    REG(0xc0070100 + ADMA * 0x100 + (o))

AT_START static void fifo_put(int32_t s)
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
	START_TABLE static const struct { int until, step; } seg[] = {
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

AT_START void audio_init(void)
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
 * moves them up, and has the queue filled again. When nothing waits, silence goes in the registers: running late is a short gap,
 * not the last piece over and over.
 * Writing the registers can, very rarely, race with a completion and leave this list one step ahead
 * of the channel; so the piece just finished is left alone for one more turn (AUDIO_BUFS - 2). */
static struct { const uint32_t *pcm; uint32_t bytes; } q[AUDIO_BUFS];
static int qn, running, quiet, draining;
static int ringing; /* q[0] is a ring that plays by itself, and there is no queue */
static int soft; /* what begins next is the middle of a sound */
static uint32_t pumped, per_frame; /* cycles */
NOINIT static uint32_t silence[896];
static int (*wait_hook)(void);

uint32_t audio_underruns, audio_timeouts, audio_idle;

#define DONE() (DMA_PEND & (1u << ADMA))

static void dma_set(const void *pcm, uint32_t bytes)
{
	DMAC(0x08) = (uint32_t)pcm;
	DMAC(0x0c) = 0;
	DMAC(0x18) = bytes;
}

/* The channel begins with this. A moment later it has taken it over, and the registers are free for what comes next. */
static void go(const void *pcm, uint32_t bytes)
{
	dma_set(pcm, bytes);
	DMAC(4) |= 1;
	uint32_t t = cycles();
	do
		DMA_PEND = 1u << ADMA; /* if it is over already, it plays once more */
	while (cycles() - t < CYCLES_PER_MS);
}

static void set_next(void)
{
	int i = !quiet;
	if (qn > i)
		dma_set(q[i].pcm, q[i].bytes);
	else
		dma_set(silence, sizeof(silence));
}

static void leave(void) /* the first */
{
	qn--;
	for (int i = 0; i < qn; i++)
		q[i] = q[i + 1];
}

static void move_up(void)
{
	uint32_t late = cycles() - pumped;
	pumped += late;
	if (!DONE())
		return;
	DMA_PEND = 1u << ADMA;
	if (!quiet) {
		leave();
		if (qn ? late > q[0].bytes / 4 * per_frame : !draining) /* may have played twice; or there is none */
			REC->underruns = ++audio_underruns;
	}
	quiet = !qn;
	set_next();
}

void audio_pump(void)
{
	do {
		if (!running)
			return;
		move_up();
	} while (qn < AUDIO_BUFS - 2 && ((player_pump && player_pump()) || (chime_pump && chime_pump())));
}

/* A sound that is cut off, or begins in the middle, clicks. So it goes down to silence first, or comes up from it. */
#define SELDOM __attribute__((noinline, section(".more.fade")))
#define EDGE  128 /* samples for that: 3 ms */
#define AHEAD 32  /* the channel may have read so many more than it says */

SELDOM static void slope(const uint32_t *from, uint32_t samples, int down)
{
	int16_t *s = (int16_t *)from;
	for (int i = 0; i < 2 * EDGE && i < 2 * (int)samples; i++, s++) {
		int k = down ? 2 * EDGE - i : i;
		*s = (int16_t)(*s * (k * k * (6 * EDGE - 2 * k) >> 9) >> 15); /* a smooth curve up to 32768 */
	}
}

/* Before the channel stops, a slope and a little silence. If the piece is nearly over, it is the next one that gets them:
 * 10 ms at most, at 44.1 kHz. The queue goes on behind them. */
SELDOM static void fade(void)
{
	uint32_t t = cycles(), left;
	do {
		left = audio_left() / 4;
		if (!ringing && DONE()) { /* that was about the piece before */
			move_up();
			left = 0;
		}
		if (quiet || cycles() - t > 4 * EDGE * per_frame)
			return;
	} while (left < AHEAD + EDGE + EDGE / 2 || left > q[0].bytes / 4);
	left -= AHEAD + EDGE + EDGE / 2;
	const uint32_t *s = q[0].pcm + q[0].bytes / 4 - left;
	slope(s - EDGE / 2 - EDGE, EDGE, 1);
	memset((void *)(s - EDGE / 2), 0, EDGE / 2 * 4);
	while (audio_left() / 4 > left + EDGE / 4 && cycles() - t < 8 * EDGE * per_frame)
		;
	q[0].pcm = s;
	q[0].bytes = left * 4;
	while (qn && q[0].bytes < EDGE * 4) /* too short to begin with */
		leave();
}

static void begin(void)
{
	if (soft)
		slope(q[0].pcm, q[0].bytes / 4, 0);
	soft = 0;
	go(q[0].pcm, q[0].bytes);
	pumped = cycles();
	running = 1;
	quiet = 0;
	set_next();
}

/* What was queued is kept for audio_resume(). */
void audio_halt(void)
{
	if (running || ringing)
		fade();
	DMAC(4) &= ~1u;
	DMA_PEND = 1u << ADMA;
	running = ringing = 0;
}

void audio_drop(void)
{
	audio_halt();
	qn = draining = 0;
}

void audio_last(void)
{
	draining = 1;
	if (qn > 1)
		slope(q[qn - 1].pcm + q[qn - 1].bytes / 4 - EDGE, EDGE, 1);
}

/* the DAC, fed by DMA */
static void setup(uint32_t hz)
{
	audio_halt();
	REG(CMU_BASE + 0x0c) |= 4;
	audio_rate(hz);
	per_frame = CYCLES_PER_MS * 1000 / (hz ? hz : 48000);
	REG(CMU_BASE + 0x88) |= 0x400;
	DAC(0x00) = (DAC(0x00) & ~0xcu) | 0x100 | 2u << 2 | 3;
	DAC(0x30) = (DAC(0x30) & 0xf8ff8fffu) | 0x6004000;
	DAC(0x04) &= ~0x11u;
	DAC(0x04) |= 1;
	DAC(0x00) |= 0x10;
	DAC(0x0c) = 0;
	DAC(0x04) |= 0x12;
	DAC(0x04) |= 1u << 7;
	DMAC(0x00) = 1u << 20 | 0x40000 | 0x8b00;
	DMAC(0x10) = DAC_BASE + 0x0c;
	DMAC(0x08) = 0;
	DMAC(0x0c) = 0;
}

void audio_start(uint32_t hz, int middle)
{
	audio_drop();
	memset(silence, 0, sizeof(silence));
	setup(hz);
	soft = middle;
}

/* Full set-up, as for a new track: a channel halted mid-buffer is not guaranteed to restart from
 * just a new source address (it froze the player). */
void audio_resume(uint32_t hz)
{
	setup(hz);
	soft = 1;
	if (qn)
		begin();
}

void audio_ring(void *ring, uint32_t bytes, uint32_t from)
{
	audio_drop();
	setup(48000);
	go((uint8_t *)ring + from, bytes - from);
	dma_set(ring, bytes); /* this it repeats */
	q[0].pcm = ring;
	q[0].bytes = bytes;
	ringing = 1;
	quiet = 0;
}

uint32_t audio_left(void) { return DMAC(0x1c); }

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
		/* slowly, as in delay(), but no longer than the piece lasts: the next one may be very short */
		uint32_t speed = on_crystal();
		for (uint32_t from = cycles(); !DONE() && cycles() - from < CYCLES_PER_MS / 2;)
			;
		clock_back(speed);
	}
	audio_idle = cycles() - t0;
	return 0;
}

int audio_queue(const void *pcm, uint32_t bytes)
{
	int e = running ? wait_for(AUDIO_BUFS - 3) : 0;
	if (e)
		return e;
	effort.sound += bytes / 4 * per_frame;
	audio_pump();
	if (running && qn == !quiet) { /* It is late, and goes into the registers at once. If the piece before ended meanwhile, this one would
	                                * be lost: the channel had taken what was there until then. So an end that is near comes first. */
		uint32_t t = cycles();
		while (!DONE() && audio_left() < 2 * AHEAD * 4 && cycles() - t < 2 * AHEAD * per_frame)
			;
		move_up();
	}
	q[qn].pcm = pcm;
	q[qn].bytes = bytes;
	qn++;
	if (!running) {
		if (qn >= 2) /* a head start before the sound begins */
			begin();
	} else if (qn - 1 == !quiet) {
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
