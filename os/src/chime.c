/* The player's own sounds, made while they play: a sawtooth synthesizer with two oscillators slightly
 * out of tune, a resonant filter that closes after each note, and an echo. */
#include "chime.h"
#include "lcd.h" /* clock_ms(), delay() */
#include "audio.h"
#include "guard.h"
#include "player.h"
#include "settings.h"
#include "trial.h"

#define RATE   16000
#define FRAMES 768 /* a piece */
#define ECHO   3   /* pieces */

#define HOLD 0           /* the last note goes on */
#define TO(n) (128 | (n)) /* slide there from the last note */

/* One entry a piece of 48 ms; notes are semitones, 57 = 440 Hz. */
static const uint8_t start[] = {
	33, TO(69), HOLD, HOLD, HOLD, HOLD, HOLD, HOLD,
	57, 69, 64, 72, 60, 76, 69, 81, 57, 69, 65, 72, 60, 77, 69, 84,
	45, TO(57), HOLD, HOLD, 88, HOLD, 81, HOLD, HOLD, HOLD, HOLD, HOLD, HOLD, HOLD, HOLD, HOLD, HOLD, HOLD };
static const uint8_t recovery[] = {
	81, 69, 81, 69, 76, 64, 72, TO(33), HOLD, HOLD, HOLD, HOLD, HOLD, HOLD, HOLD, HOLD, HOLD, HOLD, HOLD, HOLD, HOLD };
static const uint8_t installed[] = {
	81, HOLD, 81, HOLD, HOLD, 57, 64, 69, 72, 76, 81, 84, 88, HOLD, 93, HOLD, HOLD, 57, TO(69),
	HOLD, HOLD, HOLD, HOLD, HOLD, HOLD, HOLD, HOLD, HOLD, HOLD, HOLD, HOLD, HOLD };
static const uint8_t goal[] = { 69, 76, 81, HOLD, 88, HOLD, HOLD, HOLD, HOLD, HOLD };
static const uint8_t falls[] = { 69, TO(57), HOLD, HOLD, HOLD, HOLD, HOLD, HOLD }; /* a drop. The one that rises is the end of `installed` */
static const struct { const uint8_t *notes; uint32_t count; } tunes[] = {
	{ start, sizeof(start) }, { recovery, sizeof(recovery) }, { installed, sizeof(installed) },
	{ goal, sizeof(goal) }, { installed + 17, sizeof(falls) }, { falls, sizeof(falls) }, { 0, CHIME_END } };
unsigned (*chime_own)(unsigned n);

static float step, target, loud, level, low, band;
static uint32_t a, b;

static void synth_start(void)
{
	step = target = loud = level = low = band = 0;
	a = b = 0;
}

/* Piece n of a sound into out, stereo; echo: what was made ECHO pieces before, or 0. Returns 0 after the last. */
static int synth(int which, uint32_t n, int16_t *out, const int16_t *echo)
{
	if (n >= tunes[which].count)
		return 0;
	uint32_t note = which == SND_OWN ? chime_own(n) : tunes[which].notes[n];
	if (note) {
		float f = 440.0f / RATE * 4294967296.0f;
		int k = (int)(note & 127) - 57;
		for (; k > 0; k--)
			f *= 1.0594631f;
		for (; k < 0; k++)
			f *= 0.9438743f;
		target = f;
		if (!(note & 128)) {
			step = f;
			loud = 1;
		}
	}
	for (int i = 0; i < FRAMES; i++) {
		step += (target - step) * 0.0006f;
		loud *= 0.99985f;
		level += (loud - level) * 0.02f; /* no click where a note begins */
		a += (uint32_t)step;
		b += (uint32_t)(step * 1.008f);
		float open = 0.08f + 0.75f * level * level;
		low += open * band;
		band += open * ((float)(int32_t)a * 2.2e-6f + (float)(int32_t)b * 2.2e-6f - low - 0.35f * band);
		float s = low * level + (echo ? (float)echo[2 * i] * 0.42f : 0);
		s = s > 30000 ? 30000 : s < -30000 ? -30000 : s;
		out[2 * i] = out[2 * i + 1] = (int16_t)s;
	}
	return 1;
}

/* ---------- */

int chime_n = -1, chime_which;
static int made; /* all of it */

static int16_t *piece(int n) { return (int16_t *)(void *)(shared_buf + n % AUDIO_BUFS * FRAMES * 4); }
_Static_assert(AUDIO_BUFS * FRAMES * 4 <= SHARED_BUF, "variables lie behind it: AFTER_PICTURE in hw.h");

int chime_pump(void)
{
	static int busy; /* the queue has waits of its own */
	if (chime_n < 0 || made || busy)
		return 0;
	busy = 1;
	int16_t *p = piece(chime_n);
	if (synth(chime_which, (uint32_t)chime_n, p, chime_n < ECHO ? 0 : piece(chime_n - ECHO))) {
		audio_queue(p, FRAMES * 4);
		chime_n++;
	} else {
		made = 1;
		audio_last();
	}
	busy = 0;
	return !made;
}

void chime_start(int which)
{
	if ((set.chime_off || !set.vol || trial_on) && which != SND_OWN)
		return;
	synth_start();
	chime_which = which;
	guard_user_play();
	if (which < SND_IN || which == SND_OWN) /* for those two it is set already (shell/ripple.c) */
		audio_volume(in_limit(0xa8));
	chime_n = made = 0;
	audio_start(RATE, 0);
	chime_pump(); /* two pieces, and it begins */
	chime_pump();
}

int chime(int stop)
{
	uint32_t left;
	if (chime_n < 0)
		return 0;
	guard_poll();
	audio_playing(&left);
	if ((!made || left) && !stop)
		return 1;
	audio_drop();
	guard_off();
	chime_n = -1;
	return 0;
}

void chime_play(int which)
{
	uint32_t t0 = clock_ms();
	chime_start(which);
	while (chime(clock_ms() - t0 > 3000)) /* a sound output that is stuck must not hold up what comes next */
		delay(1);
}
