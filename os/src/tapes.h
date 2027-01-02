/* Records what the radio plays, as MP3 in stereo, to the card or into the player's own storage. Nothing
 * changes in what is heard. The radio's program (radioapp.c) makes the file; from then on it goes on by itself,
 * whatever is on show. The functions are in memory with the radio (radio.h). */
#ifndef A02_TAPES_H
#define A02_TAPES_H
#include <stdint.h>
#include "ff.h"

#define TAPE_HZ 48000u
#define TAPE_HEAD 16384u       /* What the sound begins behind. It fills a page of the own storage, so all goes there in whole pages (chain.h) */
#define TAPE_MOST 0xfff00000u  /* bytes: a file cannot be longer than 4 GB, two days */
extern FIL tape_file;          /* to be made before.. */
/* ..this, while the radio is on. begin: place_find(). It ends after so many bytes: TAPE_MOST, or less if there is no room for more.
 * If not even the header can be written, the file is closed again. FR_DENIED: it is full; FR_DISK_ERR: perhaps the card is another one now. */
FRESULT tape_start(DWORD begin, uint32_t bytes);
extern int tape_on;
extern char tape_news[24];     /* how the last recording ended, or other news; for whoever tells it, and then empties this */
uint32_t tape_secs(void);
void tape_end(void);           /* the rest is written and the file closed. Without a recording nothing happens */
void tape_stop(void);          /* the same while one runs, and it is said, for somebody is looking */

#endif
