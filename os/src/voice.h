/* Says a recording in another voice, or in another room, while it plays. It needs nothing of the player, only memory: voice.c has the voices, room.c echo and
 * hall. See docs/dev/voice.md. */
#ifndef A02_VOICE_H
#define A02_VOICE_H
#include <stdint.h>

enum { VOICE_SAME, VOICE_DEEP, VOICE_HIGH, VOICE_GIANT, VOICE_ROBOT, VOICE_WHISPER, VOICE_ALIEN, VOICE_PHONE, VOICE_ECHO, VOICE_HALL, VOICES };

struct voice;
void voice_open(struct voice *, uint32_t hz);         /* up to 48,000 samples a second. At first it is as it was, and comes up in 5 ms, as after every change */
void voice_choose(struct voice *, int which);         /* from the next piece on */
void voice_piece(struct voice *, int16_t *pcm, int n); /* so many samples, stereo; the result in their place */
int voice_late(const struct voice *);                 /* what goes in comes out so many samples later */
int voice_rings(const struct voice *);                /* and after the last one there is something to hear for so many more */

/* ---------- what follows is for voice.c and room.c ---------- */

#define VOICE_STEP 240        /* 10 ms of a voice: inside it has 24,000 samples a second at the most, and of more every other one */
#define VOICE_PAST 1200       /* so much of the past it can go back to */
#define VOICE_TUBES 32        /* the mouth: so many pieces of a tube, each with its own width */
#define VOICE_HALVES 6        /* the filter for every other sample: so many neighbors on each side */
#define VOICE_OLDER (4 * VOICE_HALVES - 2) /* what it needs of the samples before.. */
#define VOICE_OLD (2 * VOICE_HALVES - 1)   /* ..and on the way back */
#define VOICE_ROOM 80         /* samples at a time for echo and hall */
#define VOICE_LINE 5600       /* what these hold, 12,000 samples a second.. */
#define VOICE_LINES 12        /* ..in so many pieces */

struct filter { float in, twice, a, b, z0, z1; };
struct mouth { float k[VOICE_TUBES], loud; };

/* for what is changed in the throat, and on a wire */
struct throat {
	int16_t out[2 * VOICE_STEP];
	int16_t speech[VOICE_PAST + 3 * VOICE_STEP / 2 + 1]; /* as it came */
	int16_t rest[VOICE_PAST];     /* without the mouth: the buzz of the folds, and air */
	int16_t old[VOICE_OLD];
	int16_t read[17][8];          /* what is between two samples, for every 16th of the way */
	int16_t fading, beat;
	struct mouth hears, heard;    /* the one that speaks, 10 ms ago and before that */
	struct mouth says[6];         /* the one that is wanted, for the last 50 ms */
	float speaks[VOICE_TUBES], emph;
	float lag[VOICE_TUBES + 1][9], narrow[VOICE_TUBES + 1];
	float at, was_at, same, when[4];
	float was, is, gain;          /* how loud it was before and is now, and what makes up for it */
	struct filter edges[5];
	float pass[6];
	float made[VOICE_STEP];       /* the step that is being made, */
	int16_t slow[VOICE_STEP];     /* and if that is at half the rate, what is still to be doubled */
	int16_t thin[VOICE_STEP * 4 / 5 + 2]; /* every third sample of a part of the speech, for a rough look (a_turn()) */
};

struct room {
	int16_t out[2][VOICE_ROOM];
	int16_t in[VOICE_OLDER + VOICE_ROOM], old[2][VOICE_OLD], older[2][VOICE_OLD];
	int16_t line[VOICE_LINE];
	uint16_t from[VOICE_LINES], spot[VOICE_LINES]; /* where a piece begins, and its oldest sample */
	float low[4], turn;
};

struct voice {
	uint32_t hz, noise;
	uint8_t which, next, half, tubes;  /* next: the one that is wanted; half: it has every other sample only */
	int16_t n, step, fill, gate;       /* samples at a time, and the same outside; so many of these are there. gate: how far it is open, in samples */
	int16_t in[VOICE_OLDER + 2 * VOICE_STEP];
	float less;                        /* what is taken away for now so that nothing is too loud; 1 = all */
	union { struct throat t; struct room r; };
};

void room_begin(struct voice *);
void room_step(struct voice *, const int16_t *in);
void voice_halved(const int16_t *x, int16_t *to, int n);  /* n samples out of twice as many; VOICE_OLDER more lie in front of them */
void voice_doubled(int16_t *old, const int16_t *from, int16_t *to, int n); /* and back: twice as many out of n. old: VOICE_OLD of them that came before */

/* the sine of x turns */
static inline float voice_sine(float x)
{
	x -= (float)(int)(x + (x < 0 ? -.5f : .5f));
	x = x > .25f ? .5f - x : x < -.25f ? -.5f - x : x;
	float y = x * x;
	return x * (6.2831853f - y * (41.341702f - y * (81.605249f - y * (76.705860f - y * 42.058700f))));
}

static inline int16_t voice_fits(int x) { return (int16_t)(x > 32767 ? 32767 : x < -32768 ? -32768 : x); }

/* Towards 0: so what rings out comes to an end */
static inline int16_t voice_whole(float x) { return voice_fits((int)x); }

#endif
