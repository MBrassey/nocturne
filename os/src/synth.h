/* The instrument behind Pulse (pulseapp.c): four shapes with corners go round once in a bar, and whenever a corner of one passes the top, that
 * shape's voice sounds. A part of its own that lies where the decoders do, as no song plays meanwhile (link.ld): it has to be loaded first, as NOCSYNTHCOD. */
#ifndef A02_SYNTH_H
#define A02_SYNTH_H
#include <stdint.h>

#define SYNTH_HZ 44100
#define SHAPES 4
#define MOST_CORNERS 9 /* 1 = one beat in a bar, 0 = the shape is not there */

enum { V_KICK, V_SNARE, V_HAT, V_WOOD, V_DROP, V_BASS, V_PLUCK, V_STRING, V_KEYS, V_BELL, V_GLASS, V_PAD, VOICES };
#define TUNES 6
#define HEIGHTS 3  /* an octave lower, as it is, an octave higher */
#define LOUDS 6
#define ECHOES 5
#define MOODS 8
#define TEMPOS_MOST 30
#define TEMPO(i) (60 + 4 * (i)) /* beats a minute, four of them in a bar */

struct shape { uint8_t corners, voice, tune, height, loud, echo; };
struct pattern {
	struct shape shape[SHAPES]; /* the innermost first */
	uint8_t mood, tempo, none[6];
};

extern struct synth {
	uint32_t at, step;  /* where in the bar the next sample is, a bar is 1 << 32; and how far it is from one sample to the next */
	uint32_t bar;       /* so many bars are over */
	uint8_t runs;       /* 0 = no corner sounds, but what has sounded goes on until it is over */
	uint8_t quiet;      /* so many pieces in a row had nothing in them that anybody could hear */
	int16_t open;       /* the filter over all: 0 = as it is meant, -256 = closed, 256 = wide open */
	uint32_t struck[SHAPES]; /* how often each has sounded */
	uint32_t noise;     /* chance */
} synth;

/* a scale of seven steps, the key it begins with, and four chords: so many steps their lowest note is away */
extern const struct mood { uint8_t steps[7], key; int8_t chord[4]; } synth_moods[MOODS];
/* what a shape plays with one corner after the other, in steps above the chord */
extern const struct tune { uint8_t n; int8_t step[8]; } synth_tunes[TUNES];

#define SYNTH_ROOM 1856 /* words: tables that the instrument has in the program's memory, its own has no room for them */
void synth_open(uint32_t *room);               /* makes its tables, 20 ms, and is silent */
void synth_play(const struct pattern *p);      /* from the next piece on. The bar goes on where it is */
void synth_start(void);                        /* from the beginning of a bar */
void synth_strike(int shape);                  /* it sounds once, whether or not they turn */
void synth_piece(int16_t *to, int frames);     /* the next samples, stereo; frames: a multiple of 32 */

#endif
