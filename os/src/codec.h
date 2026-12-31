#ifndef A02_CODEC_H
#define A02_CODEC_H
/* Between the player (player.c), which reads the song and sees to everything around it, and the kinds of sound:
 * mp3.c, mp2.c, wav.c, flac.c, aac.c, m4a.c, vorbis.c, wma.c and ape.c. One song plays at a time, so they share their memory. */
#include <stdint.h>
#include "ff.h"

#define PIECE 1152 /* samples that come at a time, at most */
#define INBUF 8192 /* bytes of the file in memory */
#define AFTER 48   /* bytes behind them that may be read: they do not matter */

struct codec {
	int stack;                    /* bytes of it that frame() needs, with a reserve */
	int (*open)(void);            /* looks at the beginning of song_file and fills in `song`. 0 = it cannot be played */
	int (*whole)(void);           /* frame() would find what it needs in memory */
	int (*frame)(int16_t *to);    /* The next samples, stereo if song.channels is 2: how many. 0 = none without more of the file, or it
	                               * skipped something; -1 = it is not done yet. Until there are some, `to` stays the same. */
	uint32_t (*find)(uint32_t t); /* frame() is to go on at second t: where that is in the file. It may read it, over song_in too */
	int by_time;                  /* that place is exact, while one in the middle of the file means little */
	int (*more)(void);            /* or 0. Called before the file is read on: may read elsewhere in it, which whole() and frame()
	                               * cannot. 0 = that failed */
};
/* Only the decoder of the song that plays is in memory (link.ld): they may only be used through song.codec. */
extern const struct codec codec_mp3, codec_wav, codec_flac, codec_aac, codec_m4a, codec_vorbis, codec_wma, codec_ape, codec_mp2;

/* The song being played, from start to end in the file. song_in[at..at+fill) is not decoded yet, pos is where the file goes on. */
extern struct song {
	const struct codec *codec;
	const char *path;
	uint32_t start, end, pos, at, fill;
	uint32_t hz, channels, kbps;
	uint32_t base, played;   /* the second at which playing began, and the samples since */
	uint32_t samples, bytes; /* so far, for the average */
	uint32_t failed, tries;  /* where reading failed last, and how often it was tried again there */
	uint32_t jump;           /* not 0: the file goes on there */
	int exact;               /* its length is known, not only estimated */
} song;
extern FIL song_file;
extern uint8_t song_in[INBUF + AFTER];

/* Memory for a decoder. What was in there before it does not know: open() sets it up. A decoder has its own variables behind its
 * code, too, together at most __codec_most bytes (link.ld). */
#define CODEC_MEM 19200
extern uint32_t codec_mem[CODEC_MEM / 4];
#define CODEC_MORE 7176
extern uint32_t codec_more[CODEC_MORE / 4]; /* no controller reaches it: not for reading files into */
extern int16_t song_wide[2 * PIECE] __attribute__((aligned(4))); /* only in use while song.hz is above 64000 */
#define CODEC_PLACE 20480
#ifndef SIM
#define codec_place __codec_start
#endif
extern uint8_t codec_place[]; /* the decoder's own place, for others while no song plays, but only after this: */
void codec_lend(void);        /* the next song brings its decoder again */
#define RADIO_PLACE 6144      /* The radio needs only so much of it (link.ld): what lies behind that is free while it is in use */

/* frame() has used up n bytes */
static inline void song_used(uint32_t n)
{
	song.at += n;
	song.fill -= n;
}

/* Code that runs once for a song goes where there is room for it: the second part of the system (link.ld) */
#define ONCE __attribute__((section(".more.once")))

/* to 16 bits, the nearest number; 0 if it is none */
static inline int16_t rounded(float v)
{
#ifdef __arm__
	int s;
	__asm__("vcvtr.s32.f32 %1, %1\n vmov %0, %1\n ssat %0, #16, %0" : "=r"(s), "+t"(v));
	return (int16_t)s;
#else
	return (int16_t)(v != v ? 0 : v > 32767 ? 32767 : v < -32768 ? -32768 : (int)(v + (v < 0 ? -.5f : .5f)));
#endif
}

/* tags.c. Texts are UTF-8. */
int put_utf8(char *d, int n, int cap, uint32_t c); /* writes c behind the n bytes that are there, if there is room: how many then */
void tag_text(char *dst, int cap, const uint8_t *p, uint32_t len);
void tag_id3(void); /* reads title and artist from the ID3v2 tags a file begins with, and goes to what follows them */

/* The same for any other file, of which a part is in memory */
struct excerpt {
	FIL *file;
	uint8_t *in;         /* there.. */
	uint32_t room;       /* ..as many bytes: whole sectors, 2048 or more */
	uint32_t size;       /* what lies behind this in the file does not count */
	uint32_t from, have; /* what of it is in memory; have = 0: nothing yet */
	int reads;           /* so many more are allowed: with a damaged file it comes to an end */
};
uint8_t *excerpt_at(struct excerpt *f, uint32_t o, uint32_t n); /* n bytes at o, 1024 at most, until the next call; 0 = they are not there */
/* the ID3v2 tag that begins at o, if there is one; returns where it ends. There may be another one */
uint32_t id3_tag(struct excerpt *f, uint32_t o, void (*text)(const uint8_t *id, uint32_t letters, const uint8_t *p, uint32_t n));
void text_of(char *dst, int cap, int how, const uint8_t *p, uint32_t len); /* how: the first byte of an ID3 text */

#endif
