/* Sound output: switched on as the original system does it, with a slow start against the click, then a queue of 16-bit
 * stereo pieces that the DMA sends to the DAC. */
#include <string.h>
#include "audio.h"
#include "player.h"
#include "crash.h"

#define DAC_BASE   0xc0180000
#define DAC(o)     REG(DAC_BASE + (o))
enum {
	DAC_CTL = 0x00,
	DAC_FIFO_CTL = 0x04,
	DAC_FIFO_HAS = 0x08, /* bit 7: room for one more; written back, it is cleared */
	DAC_FIFO = 0x0c,
	DAC_LEFT = 0x14,     /* [7:0]: how loud */
	DAC_RIGHT = 0x18,
	DAC_ANALOG = 0x28,   /* these two switch on, one thing after the other, what would click if it came at once */
	DAC_ANALOG_2 = 0x2c,
	DAC_REG30 = 0x30
};

AT_START static void fifo_put(int32_t s)
{
	for (int i = 0; i < 20000 && !(DAC(DAC_FIFO_HAS) & 0x80); i++) /* a sample takes 20 us */
		;
	DAC(DAC_FIFO) = (uint32_t)s;
	DAC(DAC_FIFO_HAS) = 0x80;
}

static void audio_rate(uint32_t hz)
{
	static const uint8_t divs[7] = { 1, 2, 3, 4, 6, 8, 12 };
	uint32_t fam44 = (hz % 11025) == 0, d = audio_divider(hz), half = d >= 16, i = 0;
	if (!d)
		return;
	while (divs[i] != d >> half)
		i++;
	RATE_OUT = (RATE_OUT & 0xffffffa8u) | fam44 << 6 | half << 4 | i;
}

static void audio_power(void)
{
	SOUND_SUPPLY = (SOUND_SUPPLY & ~0x20u) | 0x40;
	for (volatile int i = 0; i < 0x14; i++)
		;
	SOUND_RESET = (SOUND_RESET & ~4u) | 4;
	SOUND_PLL = (SOUND_PLL & ~0x1fu) | 0x1c;
	SOUND_PLL_2 = (SOUND_PLL_2 & ~0x1fu) | 0x14;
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
	DAC(DAC_ANALOG) |= 0x80;
	DAC(DAC_ANALOG) &= ~0x300u;
	DAC(DAC_ANALOG_2) |= 0x808;
	DAC(DAC_ANALOG) |= 3;
	DAC(DAC_ANALOG) |= 0x14;
	DAC(DAC_CTL) |= 1;
	DAC(DAC_CTL) |= 0x100;
	DAC(DAC_CTL) |= 0x10;
	DAC(DAC_FIFO_CTL) = (DAC(DAC_FIFO_CTL) & 0xffffffc9u) | 1;
	for (int i = 0; i < 0xc0; i++)
		fifo_put(v << 12);
	DAC(DAC_ANALOG_2) |= 0x101;
	DAC(DAC_ANALOG_2) |= 0x202;
	for (unsigned s = 0; s < sizeof(seg) / sizeof(seg[0]); s++) {
		for (; n > seg[s].until; n--) {
			fifo_put(v << 12);
			v -= seg[s].step;
		}
		wdt_feed();
	}
	for (int i = 0; i < 0x960; i++)
		fifo_put(v << 12);
	DAC(DAC_ANALOG) |= 8;
	DAC(DAC_ANALOG) |= 0x20;
	for (int i = 0; i < 0xc0; i++)
		fifo_put(v << 12);
	DAC(DAC_ANALOG_2) &= 0xfffffefeu;
	DAC(DAC_ANALOG_2) &= 0xfffffdfdu;
	for (int i = 0; i < 0x60; i++)
		fifo_put(0);
	SOUND_CLOCKS |= 0x800;
	DAC(DAC_ANALOG) &= 0xfffcffffu;
	DAC(DAC_ANALOG) |= 0x10000;
	DAC(DAC_ANALOG) |= 0x40000;
	DAC(DAC_ANALOG) |= 0x300;
	DAC(DAC_FIFO_CTL) &= ~1u;
}

void audio_volume(uint32_t vol)
{
	DAC(DAC_LEFT) = (DAC(DAC_LEFT) & 0xfff00f00u) | 0x33700 | (vol & 0xff);
	DAC(DAC_RIGHT) = (DAC(DAC_RIGHT) & 0xfff00f00u) | 0x33700 | (vol & 0xff);
}

AT_START void audio_init(void)
{
	audio_power();
	SOUND_CLOCKS |= 4;
	SOUND_CLOCKS |= 0x800;
	RATE_OUT |= 0x400;
	DAC(DAC_ANALOG) = (DAC(DAC_ANALOG) & 0xfffc8fffu) | 0x8000080 | 1u << 10;
	pa_ramp_ac();
	DAC(DAC_ANALOG) |= 7u << 12;
	DAC(DAC_ANALOG_2) |= 0x808;
	audio_volume(0xa0);
}

/* The sound queue. In reload mode the channel restarts from its registers as soon as a transfer
 * completes (CHANNELS_DONE), so whatever comes next must be in the registers before then.
 * q[0] is playing, q[1] is in the registers, the rest wait; audio_pump(), run by every wait loop,
 * moves them up, and has the queue filled again. When nothing waits, silence goes in the registers: running late is a short gap,
 * not the last piece over and over.
 * If nobody comes for as long as a piece lasts, the channel has begun with it once more. It may do so at this very moment, so the
 * flag is cleared when the registers are right: then this list can be one step behind the channel and a piece come twice, but
 * none is lost. And the piece just finished is left alone for one more turn (audio_most). */
static struct { const uint32_t *pcm; uint32_t bytes; } q[AUDIO_BUFS];
int audio_n;
static int running, quiet;
static int ringing; /* q[0] is a ring that plays by itself, and there is no queue */
static int soft; /* what begins next is the middle of a sound */
static uint32_t pumped, per_frame; /* cycles */
NOINIT static uint32_t silence[256];
static int (*wait_hook)(void);
int audio_most, audio_ending;

uint32_t audio_underruns, audio_timeouts, audio_idle;

#define DONE() (CHANNELS_DONE & (1u << DMA_SOUND))

static void dma_set(const void *pcm, uint32_t bytes)
{
	DMA_WORD(DMA_SOUND, CH_FROM) = (uint32_t)pcm;
	DMA_WORD(DMA_SOUND, CH_FROM_2) = 0;
	DMA_WORD(DMA_SOUND, CH_BYTES) = bytes;
}

/* The channel begins with this. A moment later it has taken it over, and the registers are free for what comes next. */
static void go(const void *pcm, uint32_t bytes)
{
	dma_set(pcm, bytes);
	DMA_WORD(DMA_SOUND, CH_GO) |= 1;
	uint32_t t = cycles();
	do
		CHANNELS_DONE = 1u << DMA_SOUND; /* if it is over already, it plays once more */
	while (cycles() - t < CYCLES_PER_MS);
}

static void set_next(void)
{
	int i = !quiet;
	if (audio_n > i)
		dma_set(q[i].pcm, q[i].bytes);
	else
		dma_set(silence, sizeof(silence));
}

static void leave(void) /* the first */
{
	audio_n--;
	for (int i = 0; i < audio_n; i++)
		q[i] = q[i + 1];
}

static void move_up(void)
{
	uint32_t late = cycles() - pumped;
	pumped += late;
	if (!DONE())
		return;
	if (!quiet) {
		leave();
		if (audio_n ? late > q[0].bytes / 4 * per_frame : !audio_ending) /* may have played twice; or there is none */
			REC->underruns = ++audio_underruns;
	}
	quiet = !audio_n;
	set_next();
	CHANNELS_DONE = 1u << DMA_SOUND;
}

void audio_pump(void)
{
	do {
		if (!running)
			return;
		move_up();
	} while (audio_n < (audio_ending ? 2 : audio_most) && ((player_pump && player_pump()) || (chime_pump && chime_pump())));
}

/* A sound that is cut off, or begins in the middle, clicks. So it goes down to silence first, or comes up from it. */
#define SELDOM __attribute__((noinline, section(".more.fade")))
#define EDGE  128 /* samples for that: 3 ms */
#define AHEAD 32  /* the channel may have read so many more than it says */
_Static_assert(sizeof(silence) / 4 >= 4 * 2 * AHEAD, "a piece that is late has to wait for most of the silence"); /* audio_queue() */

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
	while (audio_n && q[0].bytes < EDGE * 4) /* too short to begin with */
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
	DMA_WORD(DMA_SOUND, CH_GO) &= ~1u;
	CHANNELS_DONE = 1u << DMA_SOUND;
	running = ringing = 0;
}

void audio_drop(void)
{
	audio_halt();
	audio_n = audio_ending = 0;
}

void audio_last(void)
{
	audio_ending = 1;
	if (audio_n > 1)
		slope(q[audio_n - 1].pcm + q[audio_n - 1].bytes / 4 - EDGE, EDGE, 1);
}

/* the DAC, fed by DMA */
static void setup(uint32_t hz)
{
	audio_halt();
	SOUND_CLOCKS |= 4;
	audio_rate(hz);
	per_frame = CYCLES_PER_MS * 1000 / (hz ? hz : 48000);
	RATE_OUT |= 0x400;
	DAC(DAC_CTL) = (DAC(DAC_CTL) & ~0xcu) | 0x100 | 2u << 2 | 3;
	DAC(DAC_REG30) = (DAC(DAC_REG30) & 0xf8ff8fffu) | 0x6004000;
	DAC(DAC_FIFO_CTL) &= ~0x11u;
	DAC(DAC_FIFO_CTL) |= 1;
	DAC(DAC_CTL) |= 0x10;
	DAC(DAC_FIFO) = 0;
	DAC(DAC_FIFO_CTL) |= 0x12;
	DAC(DAC_FIFO_CTL) |= 1u << 7;
	DMA_WORD(DMA_SOUND, CH_KIND) = 1u << 20 | 0x40000 | 0x8b00;
	DMA_WORD(DMA_SOUND, CH_TO) = DAC_BASE + DAC_FIFO;
	DMA_WORD(DMA_SOUND, CH_FROM) = 0;
	DMA_WORD(DMA_SOUND, CH_FROM_2) = 0;
}

void audio_start(uint32_t hz, int middle)
{
	audio_drop();
	memset(silence, 0, sizeof(silence));
	setup(hz);
	soft = middle;
	audio_most = AUDIO_BUFS - 2;
}

/* Full set-up, as for a new track: a channel halted mid-buffer is not guaranteed to restart from
 * just a new source address (it froze the player). */
void audio_resume(uint32_t hz)
{
	setup(hz);
	soft = 1;
	if (audio_n)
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

uint32_t audio_left(void) { return DMA_WORD(DMA_SOUND, CH_LEFT); }

void audio_set_wait_hook(int (*hook)(void))
{
	wait_hook = hook;
}

const void *audio_playing(uint32_t *bytes)
{
	int i = running && !quiet ? 0 : audio_n - 1;
	*bytes = audio_n ? q[i].bytes : 0;
	return audio_n ? q[i].pcm : silence;
}

/* Waits until at most `left` pieces are queued, polling ~1 ms apart (the spin also sets the
 * jack-guard sample spacing). -1: the hook halted the output. -2: the channel is stuck, a piece
 * lasts 144 ms at most. */
#define STUCK 10
static int wait_for(int left)
{
	static int stuck; /* times in a row */
	uint32_t t0 = cycles(), t = t0;
	int was = audio_n;
	for (;;) {
		wdt_feed();
		if (audio_n <= left)
			break;
		if (wait_hook && wait_hook()) {
			audio_halt();
			return -1;
		}
		if (audio_n != was) {
			was = audio_n;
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
	audio_idle += cycles() - t0;
	return 0;
}

int audio_queue(const void *pcm, uint32_t bytes)
{
	int e = running ? wait_for(audio_most - 1) : 0;
	if (e || !bytes)
		return e;
	effort.sound += bytes / 4 * per_frame;
	audio_pump();
	if (running && audio_n == !quiet) { /* It is late, and goes into the registers at once. If the piece before ended meanwhile, this one would
	                                * be lost: the channel had taken what was there until then. So an end that is near comes first. */
		uint32_t t = cycles();
		while (!DONE() && audio_left() < 2 * AHEAD * 4 && cycles() - t < 2 * AHEAD * per_frame)
			;
		move_up();
	}
	q[audio_n].pcm = pcm;
	q[audio_n].bytes = bytes;
	audio_n++;
	if (!running) {
		if (audio_n >= 2) /* a head start before the sound begins */
			begin();
	} else if (audio_n - 1 == !quiet) {
		set_next();
	}
	return 0;
}

/* Lets the queued audio finish (end of track), then stops the channel. */
void audio_stop(void)
{
	if (audio_n && !running)
		begin();
	audio_ending = 1;
	if (running)
		wait_for(0);
	audio_ending = 0;
	audio_drop();
}
