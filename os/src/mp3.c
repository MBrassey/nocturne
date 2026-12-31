/* MP3, decoded by minimp3 */
#include <string.h>
#include "codec.h"
#include "mpeg.h"
#include "bits.h"
#include "player.h"

#define MINIMP3_IMPLEMENTATION
#define MINIMP3_NO_SIMD
#define MINIMP3_ROUND rounded
#define MINIMP3_ONLY_MP3
#include "minimp3.h"

static mp3dec_t *const dec = (mp3dec_t *)codec_mem;
_Static_assert(sizeof(mp3dec_t) <= CODEC_MEM && MINIMP3_MAX_SAMPLES_PER_FRAME == 2 * PIECE, "sizes");
static uint8_t toc[100]; /* the file's own table for finding a time */
static int have_toc;

/* No frame is like this one: what comes next is the first, and nothing of the sound before goes on. */
static void afresh(void) { dec->header[1] = 0; }

/* Song length from the Xing / Info / VBRI header in the first frame, which is then skipped: it is
 * silent. toc = the Xing seek table (file part in 1/256 for each percent of the time). */
ONCE static int length(uint32_t *start, uint32_t total)
{
	mp3dec_frame_info_t info = { 0 };
	UINT br;
	if (f_lseek(&song_file, *start) != FR_OK || f_read(&song_file, song_in, INBUF, &br) != FR_OK)
		return 0;
	int spf = mp3dec_decode_frame(dec, song_in, (int)br, 0, &info);
	const uint8_t *h = song_in + info.frame_offset, *end = song_in + info.frame_bytes, *x;
	if (spf <= 0 || end - h < 160)
		return 0;
	uint32_t frames = 0, bytes = 0, left = total - *start;
	x = h + 4 + (h[1] & 8 ? (info.channels == 1 ? 17 : 32) : (info.channels == 1 ? 9 : 17));
	if (!memcmp(x, "Xing", 4) || !memcmp(x, "Info", 4)) {
		uint32_t flags = be32(x + 4);
		x += 8;
		if (flags & 1) {
			frames = be32(x);
			x += 4;
		}
		if (flags & 2) {
			bytes = be32(x);
			x += 4;
		}
		if (flags & 4 && end - x >= 100) {
			memcpy(toc, x, 100);
			have_toc = 1;
			for (int i = 1; i < 100; i++)
				have_toc &= toc[i] >= toc[i - 1];
		}
	} else if (!memcmp(h + 36, "VBRI", 4)) {
		bytes = be32(h + 46);
		frames = be32(h + 50);
	} else {
		return 0;
	}
	*start += (uint32_t)info.frame_bytes;
	uint64_t secs = (uint64_t)frames * (uint32_t)spf / (uint32_t)info.hz;
	if (bytes > left) { /* cut short */
		secs = secs * left / bytes;
		have_toc = 0;
	}
	/* not believable: 640 kbit/s at most; or the length of the first of several songs joined in one file */
	if (!secs || secs > 360000 || left / secs > 80000 || (bytes && bytes < left / 2))
		return have_toc = 0;
	player_total_secs = (uint32_t)secs;
	return 1;
}

ONCE static int mp3_open(void)
{
	have_toc = 0;
	between_tags();
	afresh();
	song.exact = length(&song.start, song.end);
	afresh();
	return 1;
}

/* It has to follow on from the last one and have the next behind it, or end the file, be it torn off there. Anything else needs a closer look. */
static int mp3_whole(void)
{
	const uint8_t *h = song_in + song.at;
	if (song.fill < 4 || !hdr_compare(dec->header, h))
		return 0;
	uint32_t n = (uint32_t)(hdr_frame_bytes(h, dec->free_format_bytes) + hdr_padding(h));
	return (song.pos >= song.end && song.fill <= n) || (n && song.fill >= n + 4 && hdr_compare(h, h + n));
}

static int mp3_frame(int16_t *to)
{
	mp3dec_frame_info_t info;
	int n = mp3dec_decode_frame(dec, song_in + song.at, (int)song.fill, to, &info);
	song_used((uint32_t)info.frame_bytes);
	if (n > 0) {
		song.hz = (uint32_t)info.hz;
		song.channels = (uint32_t)info.channels;
		song.kbps = (uint32_t)info.bitrate_kbps;
	}
	return n;
}

static uint32_t mp3_find(uint32_t t)
{
	uint32_t len = song.end - song.start, pc = t * 100 / player_total_secs;
	afresh();
	if (!have_toc || pc >= 100)
		return song.start + (uint32_t)((uint64_t)len * t / player_total_secs);
	/* between two entries of the table */
	uint32_t lo = toc[pc], hi = pc < 99 ? toc[pc + 1] : 256, rest = t * 100 - pc * player_total_secs;
	return song.start + (uint32_t)((uint64_t)len * (lo * player_total_secs + (hi - lo) * rest) / (256ull * player_total_secs));
}

/* what mp3_frame() and all below it need: 16.6 KB by gcc -fcallgraph-info=su */
const struct codec codec_mp3 = { 17400, mp3_open, mp3_whole, mp3_frame, mp3_find, 0, 0 };
