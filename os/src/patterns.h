/* The patterns Pulse brings along. Each shape, the innermost first: its corners, voice, tune, height, loudness and echo. Behind them the mood and the
 * tempo: 60 and 4 more for each step. The names are names, in every language the same. */
#ifndef A02_PATTERNS_H
#define A02_PATTERNS_H
#include "synth.h"

static const struct { char name[8]; struct pattern is; } patterns[] = {
	{ "Aurora", { { { 2, V_BASS, 0, 1, 6, 1 }, { 3, V_KEYS, 1, 1, 4, 3 }, { 5, V_PLUCK, 4, 1, 4, 3 }, { 7, V_BELL, 5, 1, 1, 4 } }, 0, 5, { 0 } } },
	{ "Orbit", { { { 4, V_KICK, 0, 1, 5, 0 }, { 3, V_BASS, 1, 1, 4, 0 }, { 5, V_KEYS, 3, 1, 3, 3 }, { 8, V_HAT, 0, 1, 4, 1 } }, 4, 11, { 0 } } },
	{ "Vega", { { { 4, V_KICK, 0, 1, 5, 0 }, { 3, V_STRING, 1, 1, 5, 2 }, { 5, V_STRING, 3, 2, 5, 3 }, { 9, V_HAT, 0, 1, 4, 1 } }, 6, 9, { 0 } } },
	{ "Lyra", { { { 1, V_PAD, 0, 1, 5, 2 }, { 4, V_STRING, 3, 1, 4, 3 }, { 6, V_STRING, 5, 2, 5, 3 }, { 5, V_GLASS, 2, 1, 1, 4 } }, 2, 3, { 0 } } },
	{ "Nova", { { { 4, V_KICK, 0, 1, 5, 0 }, { 3, V_SNARE, 0, 1, 5, 1 }, { 5, V_BASS, 3, 1, 4, 0 }, { 7, V_PLUCK, 5, 1, 2, 3 } }, 3, 15, { 0 } } },
	{ "Halo", { { { 1, V_PAD, 0, 1, 4, 3 }, { 2, V_BASS, 0, 1, 5, 0 }, { 5, V_GLASS, 4, 1, 2, 4 }, { 7, V_BELL, 5, 2, 1, 4 } }, 1, 2, { 0 } } },
	{ "Comet", { { { 4, V_KICK, 0, 1, 5, 0 }, { 3, V_BASS, 1, 1, 5, 0 }, { 5, V_WOOD, 2, 1, 4, 2 }, { 7, V_PLUCK, 3, 2, 1, 4 } }, 7, 13, { 0 } } },
	{ "Sakura", { { { 2, V_DROP, 0, 0, 4, 3 }, { 3, V_STRING, 2, 1, 4, 3 }, { 5, V_STRING, 4, 1, 4, 3 }, { 4, V_WOOD, 0, 1, 3, 3 } }, 5, 4, { 0 } } },
	{ "Pulsar", { { { 4, V_KICK, 0, 1, 5, 0 }, { 6, V_BASS, 5, 1, 4, 0 }, { 8, V_HAT, 0, 1, 3, 1 }, { 9, V_KEYS, 5, 1, 2, 3 } }, 3, 17, { 0 } } },
	{ "Zenith", { { { 1, V_PAD, 0, 1, 5, 2 }, { 3, V_KEYS, 1, 1, 5, 2 }, { 4, V_KEYS, 3, 2, 4, 3 }, { 5, V_BELL, 4, 1, 1, 4 } }, 0, 7, { 0 } } },
	{ "Prism", { { { 2, V_KICK, 0, 1, 5, 0 }, { 5, V_PLUCK, 3, 1, 3, 3 }, { 7, V_KEYS, 4, 2, 3, 3 }, { 9, V_DROP, 5, 1, 1, 4 } }, 1, 10, { 0 } } },
	{ "Atlas", { { { 4, V_KICK, 0, 1, 5, 1 }, { 3, V_SNARE, 0, 1, 5, 1 }, { 5, V_WOOD, 0, 1, 4, 2 }, { 7, V_DROP, 3, 1, 3, 2 } }, 3, 14, { 0 } } },
};
#define PATTERNS (sizeof(patterns) / sizeof(patterns[0]))
#endif
