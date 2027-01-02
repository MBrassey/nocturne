/* From samples to MP3: MPEG-1 and MPEG-2, Layer III, always the same number of bytes a second. No heap and no library: the memory is the
 * caller's. See docs/dev/mp3enc.md. */
#ifndef A02_MP3ENC_H
#define A02_MP3ENC_H
#include <stdint.h>

#define ENC_LINES 576   /* samples of a channel that go in at once, and the lines that become of them */
#define ENC_OUT 1536    /* bytes that are not ready yet: four frames of 128 kbit/s, or two of 224 */
#define ENC_BANDS 36    /* at most: 12 in each of three short blocks. A long one has 21 */

struct enc_side { /* what the decoder is told about the lines of a channel */
	uint16_t bits, big, press;
	uint8_t gain, type, scale, quads, table[3], region[2];
};

struct enc_channel {
	struct enc_side side[2];
	int over;                /* so much coarser than wanted the last ones were rounded: there the search begins */
	float calm;              /* how much the sound changed just now: an onset stands out from that */
	float asks;              /* so many bits would make the noise unheard */
	float hid[21];           /* the noise that the last lines would have hidden */
	float mask[ENC_BANDS];   /* and these */
	float top[ENC_BANDS];    /* the largest number in each band */
	uint8_t factor[ENC_BANDS];
	int16_t past[480];
	float lines[2][ENC_LINES];
};

struct enc {
	int hz, channels, granules, rate;
	int frame, head;         /* bytes of a frame, and of its header with what the decoder is told */
	int most;                /* so many bytes may be borrowed from the frames before */
	int saved, begin;        /* bits that those have left over; bytes, when this frame began */
	int some;                /* lines that were not rounded to 0 the last time */
	float usual;             /* bits that are asked for on the average */
	uint8_t type, odd, second, middle;
	uint16_t edge[ENC_BANDS + 1];
	int at;                  /* in out[]: the frame that is being made */
	struct { uint8_t *to, *stop; uint32_t word; int have; } bits;
	int16_t work[480 + ENC_LINES];
	uint8_t out[ENC_OUT];
	struct enc_channel of[]; /* one or two */
};
#define ENC_BYTES(channels) (sizeof(struct enc) + (channels) * sizeof(struct enc_channel)) /* the memory for it, at a multiple of 4 */

int enc_open(struct enc *e, int hz, int channels, int kbps); /* 24000 or 48000. 0: there is no such rate */
int enc_add(struct enc *e, const int16_t *pcm);              /* 576 samples of each channel, in turn; 0 = silence. Returns how many bytes of out[] are ready */
void enc_taken(struct enc *e, int bytes);                    /* these have been taken away */
/* The frames that wait for what comes next stay as they are, and all of out[] is ready, as with enc_add(). The last sound is in them after two
 * frames of silence. It may go on afterwards. Only with a complete frame: after an even number of enc_add() at 48000 */
int enc_rest(struct enc *e);
int enc_info(const struct enc *e, uint8_t *to, uint32_t frames, uint32_t bytes); /* the first frame of a file: how long it is */
#endif
