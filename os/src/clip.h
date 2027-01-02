/* What clipapp.c is opened with. See docs/dev/voice.md. */
#ifndef A02_CLIP_H
#define A02_CLIP_H
#include <stdint.h>

/* It stays when an alarm comes in between: then the program is opened again, and goes on with that. part_step() in shell/playing.c fills it in for a part */
extern struct clip {
	uint32_t pos, secs; /* a part of the song play_name in play_dir (library.h): it begins here, in the file and in seconds.. */
	uint32_t to;        /* ..and ends with this second. 0: it is the recording file_name in file_dir, all of it. CLIP_SAVES: it was being saved */
	uint8_t voice;      /* voice.h */
} clip;
#define CLIP_SAVES 0x80000000u

#endif
