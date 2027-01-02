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
/* An encoder adds silence, as it works in whole frames, and its filters and those here are late by some samples: 529 of them here, which
 * is so with any decoder. If the file says how much it is, that is left out, and the song joins the one before and the next. */
#define OURS 529
static uint32_t early, late; /* how much before the first sample of the song, and behind its last one */
static uint32_t skip;        /* so many of these still come */

/* No frame is like this one: what comes next is the first, and nothing of the sound before goes on. */
static void afresh(void) { dec->header[1] = skip = 0; }

/* What the encoder has added to a song of so many samples: 12 bits for the beginning, 12 for the end */
ONCE static void added(uint32_t both, uint32_t samples)
{
	uint32_t begin = both >> 12, end = both & 4095;
	if (!both || samples <= begin + end + 2 * OURS) /* it says nothing, or nonsense */
		return;
	early = begin + OURS;
	late = end > OURS ? end - OURS : 0;
}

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
	song.hz = (uint32_t)info.hz; /* whether it may join the one before is asked before its first frame is decoded */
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
			x += 100;
		}
		x += flags >> 1 & 4; /* how good it is */
		if (end - x >= 24 && *x >= 'A') /* the encoder's name, and what else it wanted to say: two numbers with 12 bits */
			added(be32(x + 20) & 0xffffff, frames * (uint32_t)spf);
	} else if (!memcmp(h + 36, "VBRI", 4)) {
		bytes = be32(h + 46);
		frames = be32(h + 50);
	} else {
		return 0;
	}
	*start += (uint32_t)info.frame_bytes;
	uint64_t samples = (uint64_t)frames * (uint32_t)spf - early - late;
	if (bytes > left) { /* cut short */
		samples = samples * left / bytes;
		have_toc = 0;
		late = 0;
	}
	/* not believable: 640 kbit/s at most; or the length of the first of several songs joined in one file */
	if (samples / song.hz > 360000 || (uint64_t)left * song.hz > 80000 * samples || (bytes && bytes < left / 2))
		return have_toc = 0, early = late = 0;
	player_total_secs = (uint32_t)(samples / song.hz);
	return 1;
}

ONCE static int mp3_open(void)
{
	have_toc = 0;
	early = late = 0;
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

/* How many samples of what the encoder has added at the end are in the frame before song.at, if all that follows it is here already */
static uint32_t too_late(void)
{
	const uint8_t *h = song_in + song.at, *end = h + song.fill;
	uint32_t n = 0, k;
	if (!late || song.pos < song.end)
		return 0;
	for (; end - h >= 4 && hdr_compare(dec->header, h); h += k) {
		k = (uint32_t)(hdr_frame_bytes(h, dec->free_format_bytes) + hdr_padding(h));
		if (!k)
			break;
		n += hdr_frame_samples(h);
	}
	return h == end && n < late ? late - n : 0;
}

static int mp3_frame(int16_t *to)
{
	mp3dec_frame_info_t info;
	if (song.pos - song.fill == song.start)
		skip = early;
	uint32_t n = (uint32_t)mp3dec_decode_frame(dec, song_in + song.at, (int)song.fill, to, &info), less, rest;
	song_used((uint32_t)info.frame_bytes);
	if (!n)
		return 0;
	song.hz = (uint32_t)info.hz;
	song.channels = (uint32_t)info.channels;
	song.kbps = (uint32_t)info.bitrate_kbps;
	rest = too_late();
	if (rest) { /* what comes behind it is no music either */
		n -= rest < n ? rest : n;
		song_used(song.fill);
	}
	less = skip < n ? skip : n;
	skip -= less;
	n -= less;
	memmove(to, to + less * song.channels, n * song.channels * sizeof(*to));
	return (int)n;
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
static int mp3_spare(struct spare *s)
{
	s[0] = (struct spare){ (uint8_t *)(dec + 1), CODEC_MEM - sizeof(*dec) };
	s[1] = (struct spare){ (uint8_t *)codec_more, CODEC_MORE };
	s[2] = (struct spare)BEHIND(mp3_end, 3500);
	return 3;
}

const struct codec codec_mp3 = { 17400, mp3_open, mp3_whole, mp3_frame, mp3_find, 0, 0, mp3_spare };
