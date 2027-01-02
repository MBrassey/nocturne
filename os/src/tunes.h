/* What an alarm sounds like without a song, played by the synthesizer of the startup sound (chime.c), and how loud. For the programs that ring, or let
 * somebody choose. */
#ifndef A02_TUNES_H
#define A02_TUNES_H
#include "audio.h"
#include "bt.h"
#include "chime.h"
#include "guard.h"
#include "settings.h"

enum { FIRST_LIGHT, NOCTURNE, ORBIT, BELLS, RISING, BEEPS, TUNES, TIME_IS_UP = TUNES };
#define TUNE(w) ((w)->tune < TUNES ? (w)->tune : FIRST_LIGHT) /* that of an alarm. One that is not known here is the first: see RISE_OF() in alarms.h */

/* A note and how many units it lasts; the tune says how long a unit is, in pieces of 48 ms, and what the lowest note may be */
#define N(note, units) ((note) << 3 | ((units) - 1))
static const uint8_t notes[] = {
	/* four chords taken apart, up and down: A, F sharp minor, D and E. From 45 on */
	N(0, 1), N(12, 1), N(19, 1), N(24, 1), N(28, 1), N(24, 1), N(19, 1), N(12, 1), N(9, 1), N(16, 1), N(21, 1), N(24, 1), N(28, 1), N(24, 1), N(21, 1), N(16, 1),
	N(5, 1), N(12, 1), N(17, 1), N(21, 1), N(24, 1), N(21, 1), N(17, 1), N(12, 1), N(7, 1), N(14, 1), N(19, 1), N(23, 1), N(26, 1), N(23, 1), N(19, 1), N(14, 1),
	/* the beginning of Chopin's Nocturne op. 9 no. 2. From 56 on, like all that follow */
	N(2, 1), N(11, 4), N(9, 1), N(11, 1), N(9, 3), N(7, 2), N(2, 1), N(11, 2), N(4, 1), N(16, 2), N(11, 1), N(14, 3),
	N(12, 2), N(11, 1), N(9, 3), N(11, 2), N(6, 1), N(7, 3), N(4, 8),
	/* seven steps round one chord, and round the next */
	N(1, 1), N(13, 1), N(8, 1), N(20, 1), N(13, 1), N(25, 1), N(20, 2), N(1, 1), N(13, 1), N(9, 1), N(21, 1), N(13, 1), N(25, 1), N(21, 2),
	N(3, 1), N(15, 1), N(11, 1), N(20, 1), N(15, 1), N(27, 1), N(20, 2), N(0, 1), N(12, 1), N(8, 1), N(20, 1), N(15, 1), N(24, 1), N(20, 2),
	/* the bells of Westminster at the full hour */
	N(9, 2), N(13, 2), N(11, 2), N(4, 4), N(9, 2), N(11, 2), N(13, 2), N(9, 4), N(13, 2), N(9, 2), N(11, 2), N(4, 4),
	N(4, 2), N(11, 2), N(13, 2), N(9, 8),
	/* fourths and fifths that climb, each a little higher */
	N(1, 1), N(8, 1), N(13, 3), N(3, 1), N(10, 1), N(15, 3), N(5, 1), N(12, 1), N(17, 3), N(8, 1), N(15, 1), N(20, 3), N(13, 1), N(20, 1), N(25, 8),
	N(18, 1), N(18, 1), N(18, 1), N(18, 6), /* a signal */
	N(7, 1), N(11, 1), N(14, 1), N(19, 6) }; /* and the timer's */
static const struct { uint8_t from, unit, lowest; } tunes[] = {
	{ 0, 5, 45 }, { 32, 6, 56 }, { 51, 4, 56 }, { 79, 7, 56 }, { 95, 3, 56 }, { 110, 3, 56 }, { 114, 3, 56 }, { sizeof(notes), 0, 0 } };
_Static_assert(sizeof(notes) == 118 && sizeof(tunes) / sizeof(tunes[0]) == TUNES + 2, "where they begin");

static uint8_t sings; /* this one */
#ifdef LEAD
static uint8_t before; /* and so many pieces of silence come first */
#endif

static unsigned tune(unsigned n)
{
#ifdef LEAD
	if (n < before)
		return 0;
	n -= before;
#endif
	for (unsigned i = tunes[sings].from;; i = i + 1 < tunes[sings + 1].from ? i + 1 : tunes[sings].from) {
		unsigned length = ((notes[i] & 7u) + 1) * tunes[sings].unit;
		if (n < length)
			return n ? 0 : tunes[sings].lowest + (notes[i] >> 3);
		n -= length;
	}
}

static __attribute__((noinline)) void sing(int which)
{
	sings = (uint8_t)which;
	chime_own = tune;
	chime_start(SND_OWN);
#ifdef LEAD
	before = 0;
#endif
}

#ifdef LEAD
static void sing_after(int which, int pieces)
{
	before = (uint8_t)pieces; /* chime_start() makes the first two */
	sing(which);
	before = (uint8_t)pieces;
}
#endif

/* A step of the player's volume for the sound output; t ms after the beginning, if it takes `rise` ms to get there. Nobody can choose 0, which
 * would be an alarm that does not wake; a file made for a trial can have it (tools/silent_alarms.py) */
static uint32_t level(int vol, uint32_t t, uint32_t rise)
{
	uint32_t top = vol ? 0x40 + (uint32_t)vol * (0xff - 0x40) / VOLMAX : 0, from = 0x58;
	return top > from && t < rise ? from + (top - from) * t / rise : top;
}

/* Headphones never get more than this, nor more than the listener's own limit allows. */
static uint32_t for_ears(uint32_t dac)
{
	uint32_t most = guard_jack() == JACK_PHONES || bt_state == BT_CONNECTED ? in_limit(0xb0) : 0xff;
	return dac < most ? dac : most;
}

#endif
