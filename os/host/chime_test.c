/* Host test of the player's own sounds (chime.c): one ends by itself, and also when the output is stuck. */
#include "dma.h"
#include "chime.h"
#include "player.h"
#include "settings.h"
#include "../../sim/limit.h"

struct settings set;
int trial_on;
uint8_t shared_buf[SHARED_BUF];
static int speaker, made;
uint32_t clock_ms(void) { return (uint32_t)(t / CYCLES_PER_MS); }
void guard_user_play(void) { speaker = 1; }
void guard_off(void) { speaker = 0; }
void guard_poll(void) { made = chime_n > made ? chime_n : made; }

static uint32_t plays(int which)
{
	uint64_t t0 = t;
	heard = 0;
	made = 0;
	nout = 0;
	limit(60, SIG_DFL);
	chime_play(which);
	limit(0, SIG_DFL);
	CHECK(chime_n < 0 && !speaker, "it is not over");
	while (nout && !out[nout - 1])
		nout--;
	CHECK(!nout || abs((int16_t)out[nout - 1]) < 20, "it ends with a click");
	return (uint32_t)((t - t0) / CYCLES_PER_MS);
}

int main(void)
{
	step = 40;
	sample = 6000; /* 16 kHz */
	out = malloc(4 << 20);
	set.vol = 12;
	chiming = (uint32_t)(uintptr_t)shared_buf;
	for (int which = SND_START; which <= SND_INSTALLED; which++) {
		uint32_t ms = plays(which);
		CHECK(ms >= 300 && ms <= 3000, "its length");
		CHECK(!audio_underruns, "a gap in it");
		CHECK(made > 10 && heard == (uint32_t)made, "its end was cut off");
	}
	set.chime_off = 1;
	CHECK(plays(SND_START) < 5, "switched off");
	set.chime_off = 0;
	trial_on = 1;
	CHECK(plays(SND_START) < 5, "nobody is there");
	trial_on = 0;
	hung = 1;
	CHECK(plays(SND_RECOVERY) < 3700, "the output is stuck");
	printf(fails ? "chime_test: %d FAILED\n" : "chime_test: all passed\n", fails);
	return fails != 0;
}
