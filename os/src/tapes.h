/* Records what the radio plays, as WAV with 24000 samples a second in stereo, to the card or into the player's own storage. Nothing
 * changes in what is heard. The radio's program (radioapp.c) makes the file; from then on it goes on by itself,
 * whatever is on show. The functions are in memory with the radio (radio.h). */
#ifndef A02_TAPES_H
#define A02_TAPES_H
#include <stdint.h>
#include "ff.h"

#define TAPE_HZ 24000u
#define TAPE_HEAD 16384u       /* The header ends with the size of the samples. It fills a page of the own storage, so all goes there in whole pages (chain.h) */
#define TAPE_MOST 0xfff00000u  /* bytes: a WAV file cannot be longer than 4 GB: 12 hours */
/* What a recording of the station that is on can be called, up to 24 bytes, and the highest number among the files of that name: NAME.WAV,
 * which is the first, NAME (2).WAV, NAME (3).WAV.. of both storages, for they are shown together. Older ones are called NAME 1.WAV, NAME 2.WAV.. */
uint32_t tape_name(char *name);
extern FIL tape_file;          /* to be made before.. */
/* ..this, while the radio is on. begin: place_find(). It ends after so many bytes: TAPE_MOST, or less if there is no room for more.
 * If not even the header can be written, the file is closed again, and FR_DENIED means that it is full. */
FRESULT tape_start(DWORD begin, uint32_t bytes);
extern int tape_on;
extern char tape_news[20];     /* how the last recording ended, or other news; for whoever tells it, and then empties this */
uint32_t tape_secs(void);
void tape_end(void);           /* the rest is written and the file closed. Without a recording nothing happens */

#endif
