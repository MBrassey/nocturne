/* Memory that nobody needs just now, for programs that work with much of it for a while (Photos, epubapp.c): what the song that plays leaves, or all that is
 * there for songs in silence. BORROWS says where the functions go. */
#ifndef A02_BORROW_H
#define A02_BORROW_H
#include "air.h"
#include "codec.h"
#include "player.h"
#include "settings.h"
#include "tapes.h"

/* Somebody has taken the memory that was borrowed: a song has begun, or a recording; or it goes on at another speed */
#define SIGN 0xfffffffe /* song.failed is never like this, and each song begins with 0 there */
static inline __attribute__((always_inline)) uint32_t around_it(void)
{
	return 1u << 31 | set.speed | (uint32_t)(on_air != 0) << 8 | (uint32_t)(tape_on != 0) << 9;
}

/* Nothing plays: then all that a song needs is free. The radio needs its own part of the decoders' place, also while it is paused: a button of the headphones
 * lets it go on, and a song that is to play ends it. A recording needs everything. */
BORROWS static struct spare *all_spare(struct spare *s)
{
	if (song_file.obj.fs) {
		if (!song.codec || !song.codec->spare)
			return s;
		s += song.codec->spare(s);
		if (!set.speed) /* see codec.h */
			*s++ = (struct spare){ (uint8_t *)song_wide, sizeof(song_wide) };
	} else if (!tape_on) {
		uint32_t radio = on_air ? RADIO_PLACE : 0;
		if (!radio)
			codec_lend();
		*s++ = (struct spare){ (uint8_t *)codec_mem, CODEC_MEM };
		*s++ = (struct spare){ (uint8_t *)codec_more, CODEC_MORE };
		*s++ = (struct spare){ more_buf, MORE_BUF + sizeof(song_wide) };
		*s++ = (struct spare){ song_in, INBUF };
		*s++ = (struct spare){ codec_place + radio, CODEC_PLACE - 16 - radio };
	}
	return s;
}
#endif
