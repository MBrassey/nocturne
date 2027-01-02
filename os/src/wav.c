/* WAV: uncompressed, 8 to 32 bits or floating point, one or two channels. The DAC gets the upper 16 bits. */
#include <string.h>
#include "codec.h"
#include "bits.h"
#include "halve.h"
#include "player.h"
#include "audio.h"

static uint32_t wide, size; /* bytes of a number, and of a sample: one for each channel */
static int floating;
static uint32_t made; /* samples in the piece that is being filled: it may need more than song_in holds */

static int wav_open(void)
{
	uint8_t h[40];
	UINT br;
	uint32_t all = (uint32_t)f_size(&song_file), at = 12;
	size = made = 0;
	if (f_read(&song_file, h, 12, &br) != FR_OK || br != 12 || memcmp(h, "RIFF", 4) || memcmp(h + 8, "WAVE", 4))
		return 0;
	for (int n = 0; n < 64; n++) {
		if (f_lseek(&song_file, at) != FR_OK || f_read(&song_file, h, 8, &br) != FR_OK || br != 8)
			return 0;
		uint32_t len = le32(h + 4);
		at += 8;
		if (!memcmp(h, "data", 4)) {
			if (!size)
				return 0;
			song.start = at;
			song.end = len && len < all - at ? at + len : all; /* a recording cut off by a power loss has no length */
			song.exact = 1;
			song.kbps = song.hz * size / 125;
			player_total_secs = (song.end - at) / (song.hz * size);
			halve_open();
			return 1;
		}
		if (!memcmp(h, "fmt ", 4)) {
			if (len < 16 || f_read(&song_file, h, len < 40 ? 16 : 40, &br) != FR_OK || br < 16)
				return 0;
			uint32_t kind = h[0] | h[1] << 8, bits = h[14] | h[15] << 8;
			if (kind == 0xfffe && br == 40)
				kind = h[24] | h[25] << 8;
			song.channels = h[2] | h[3] << 8;
			song.hz = le32(h + 4);
			floating = kind == 3 && bits == 32;
			wide = bits / 8;
			if ((kind != 1 && !floating) || bits % 8 || !wide || wide > 4 || (song.channels != 1 && song.channels != 2) || !audio_divider(song.hz))
				return 0;
			size = wide * song.channels;
		}
		if (len >= all - at)
			return 0;
		at += len + (len & 1);
	}
	return 0;
}

static int wav_whole(void) { return song.fill >= 1024 || song.pos >= song.end; }

static int16_t number(const uint8_t *p)
{
	if (floating) {
		float v;
		__builtin_memcpy(&v, p, 4);
		return rounded(v * 32768);
	}
	return (int16_t)(wide == 1 ? (*p - 128) * 256 : p[wide - 2] | p[wide - 1] << 8);
}

static int wav_frame(int16_t *to)
{
	uint32_t n;
	do {
		int16_t *at = to + made * song.channels;
		const uint8_t *p = song_in + song.at;
		n = song.fill / size < PIECE - made ? song.fill / size : PIECE - made;
		for (uint32_t i = 0; i < n * song.channels; i++, p += wide)
			at[i] = number(p);
		song_used(n * size);
		made += halve(at, n);
	} while (n && made < PIECE);
	if (made < PIECE && song.pos < song.end)
		return 0;
	n = made;
	made = 0;
	return (int)n;
}

static uint32_t wav_find(uint32_t t)
{
	made = 0;
	halve_afresh();
	return song.start + t * FILE_HZ * size;
}

static int wav_spare(struct spare *s)
{
	s[0] = (struct spare){ (uint8_t *)codec_mem, CODEC_MEM };
	s[1] = (struct spare){ (uint8_t *)codec_more, CODEC_MORE };
	s[2] = (struct spare)BEHIND(mp2_end, 13200);
	return 3;
}

const struct codec codec_wav = { 600, wav_open, wav_whole, wav_frame, wav_find, 1, 0, wav_spare };
