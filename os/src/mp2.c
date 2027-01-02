/* MPEG audio, layers 1 and 2: what came before MP3, still in use for radio. Decoded by the parts of minimp3 that mp3.c leaves out,
 * in a decoder of its own, as there is no room for both. What it works with lies in the decoders' memory, not on the stack. */
#include <string.h>
#include "codec.h"
#include "mpeg.h"
#include "player.h"

#define MINIMP3_IMPLEMENTATION
#define MINIMP3_NO_SIMD
#define MINIMP3_ROUND rounded
#define mp3dec_init mp2_not_used_either
#define mp3dec_decode_frame mp2_not_used
#include "minimp3.h"

static struct {
	mp3dec_t dec;
	float lines[18 + 15][2 * 32];
} *const mem = (void *)codec_mem;
#define dec (&mem->dec)
static float *const bands = (float *)codec_more;
#define BANDS (2 * 576 * sizeof(float))
_Static_assert(sizeof(*mem) <= CODEC_MEM && BANDS <= CODEC_MORE && MINIMP3_MAX_SAMPLES_PER_FRAME == 2 * PIECE, "sizes");

/* No frame is like this one: what comes next is the first, and nothing of the sound before goes on. */
static void afresh(void) { dec->header[1] = 0; }

ONCE static int mp2_open(void)
{
	uint8_t h[4];
	UINT br;
	between_tags();
	afresh();
	if (f_lseek(&song_file, song.start) == FR_OK && f_read(&song_file, h, 4, &br) == FR_OK && hdr_valid(h))
		song.hz = hdr_sample_rate_hz(h); /* whether it may join the one before is asked before its first frame is decoded */
	return 1;
}

static uint32_t length(const uint8_t *h) { return (uint32_t)(hdr_frame_bytes(h, dec->free_format_bytes) + hdr_padding(h)); }

/* It has to follow on from the last one and have the next behind it, or end the file, be it torn off there. Anything else needs a closer look. */
static int mp2_whole(void)
{
	const uint8_t *h = song_in + song.at;
	if (song.fill < 4 || !hdr_compare(dec->header, h))
		return 0;
	uint32_t n = length(h);
	return (song.pos >= song.end && song.fill <= n) || (n && song.fill >= n + 4 && hdr_compare(h, h + n));
}

static int mp2_frame(int16_t *to)
{
	const uint8_t *h = song_in + song.at;
	int size = 0;
	if (song.fill > 4 && hdr_compare(dec->header, h) && length(h) <= song.fill && !mp3d_torn(h, (int)length(h), (int)song.fill))
		size = (int)length(h);
	if (!size) {
		dec->free_format_bytes = 0;
		int skip = mp3d_find_frame(h, (int)song.fill, &dec->free_format_bytes, &size);
		h += skip;
		song_used((uint32_t)skip);
	}
	song_used((uint32_t)size);
	if (!size || HDR_GET_LAYER(h) == 1) /* that is layer 3 */
		return 0;
	if (!hdr_compare(dec->header, h)) /* the first, or of another kind. Else the sound goes on from the last, or there would be a click */
		memset(dec->qmf_state, 0, sizeof(dec->qmf_state));
	memcpy(dec->header, h, sizeof(dec->header));
	bs_t bs;
	bs_init(&bs, h + HDR_SIZE, size - HDR_SIZE);
	if (HDR_IS_CRC(h))
		get_bits(&bs, 16);
	L12_scale_info info;
	L12_read_scale_info(h, &bs, &info);
	song.hz = hdr_sample_rate_hz(h);
	song.channels = HDR_IS_MONO(h) ? 1 : 2;
	song.kbps = hdr_bitrate_kbps(h);
	memset(bands, 0, BANDS);
	for (int part = 0, n = 0; part < 3; part++) {
		n += L12_dequantize_granule(bands + n, &bs, &info, HDR_IS_LAYER_1(h) ? 1 : 3);
		if (bs.pos > bs.limit)
			return 0;
		if (n == 12) {
			n = 0;
			L12_apply_scf_384(&info, info.scf + part, bands);
			mp3d_synth_granule(dec->qmf_state, bands, 12, (int)song.channels, to, mem->lines[0]);
			memset(bands, 0, BANDS);
			to += 384 * song.channels;
		}
	}
	return (int)hdr_frame_samples(h);
}

/* The rate never changes in these, so this is where the second begins, or up to 26 ms before it. */
static uint32_t mp2_find(uint32_t t)
{
	uint32_t n = hdr_frame_samples(dec->header), at = (uint32_t)((uint64_t)t * song.hz / n * n * song.kbps * 125 / song.hz);
	afresh();
	return song.start + at - (at > 0);
}

static int mp2_spare(struct spare *s)
{
	s[0] = (struct spare){ (uint8_t *)(mem + 1), CODEC_MEM - sizeof(*mem) };
	s[1] = (struct spare){ (uint8_t *)codec_more + BANDS, CODEC_MORE - BANDS };
	s[2] = (struct spare)BEHIND(mp2_end, 13200);
	return 3;
}

const struct codec codec_mp2 = { 2000, mp2_open, mp2_whole, mp2_frame, mp2_find, 0, 0, mp2_spare };
