/* What the files of MP3 and MP2 have in common: they begin with the first piece of sound, unless there are tags before it. Each of the two
 * decoders has its own copy of this, for only one of them is in memory. */
#ifndef A02_MPEG_H
#define A02_MPEG_H
#include <string.h>
#include "codec.h"
#include "bits.h"

/* Finds out where the sound is. Tags behind it may hold a picture larger than all of it. */
ONCE static void between_tags(void)
{
	const uint8_t *id3 = song_in + 32, *ape = song_in + 128; /* where they would be in the last 160 bytes */
	UINT br;
	song.end = (uint32_t)f_size(&song_file);
	tag_id3();
	song.start = (uint32_t)f_tell(&song_file);
	for (int i = 0; i < 3 && song.end - song.start > 160; i++) {
		if (f_lseek(&song_file, song.end - 160) != FR_OK || f_read(&song_file, song_in, 160, &br) != FR_OK)
			return;
		uint32_t len = !memcmp(ape, "APETAGEX", 8) ? le32(ape + 12) + (ape[23] & 0x80 ? 32 : 0) : !memcmp(id3, "TAG", 3) ? 128 : 0;
		if (!len || len > song.end - song.start)
			return;
		song.end -= len;
	}
}

#endif
