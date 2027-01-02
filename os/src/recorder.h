/* Recorder: from the microphone to a 16-bit WAV file, on the card or in the player's own storage.
 * UI-agnostic: the caller pumps rec_pump() and draws rec_secs() and rec_level().
 *
 * rec_start()/rec_pump()/rec_pause()/rec_resume() return 0 on success or one of the
 * faults below; rec_error() reports the first one of the current session (sticky until
 * the next rec_start()), so the UI can tell the user the truth instead of guessing.
 *
 * rec_finalized() is 1 only when the last finalize() rewrote the sizes, synced and
 * closed successfully, so a caller can claim SAVED honestly. A recording cut short by a
 * full card (or the size cap) is still finalized and therefore playable, and one that ended
 * without that can be played as far as rec_kept_secs(). */
#ifndef A02_RECORDER_H
#define A02_RECORDER_H
#include "hw.h"

enum {
	REC_NOT_NOW = -1,     /* nothing is recorded, or it is paused already; or there is no such quality */
	REC_NO_FILE = -2,     /* the file cannot be created: no card, a bad folder */
	REC_NOT_TAKEN = -3,   /* the storage did not take what was written */
	REC_NO_MIC = -4,      /* the microphone does not begin.. */
	REC_MIC_LOST = -5,    /* ..or has stopped to give anything */
	REC_FULL = -6,        /* at the beginning or later */
	REC_NOT_CLOSED = -7,  /* the header, the length or the folder could not be written at the end */
	REC_TOO_LONG = -8,    /* REC_MAX_BYTES */
	REC_TRY_AGAIN = -9,   /* the microphone does not begin after a pause: that goes on */
	REC_IS_THERE = -10,   /* there is such a file already: nothing is ever written over */
};

#define REC_RATE   24000
#define REC_AGAIN  10    /* mic analog gain 0..15 (10 in the original system) */
#define REC_DGAIN  20    /* ADC digital gain 0..59; 40 clipped speech on device */

#define REC_HEAD 16384u /* the header fills a page of the player's own storage, so all goes there in whole pages */

/* Largest data-chunk size that keeps a file with its header below the 4 GB of FAT32 and of the 32-bit RIFF field;
 * the recorded file stops shortly before it with REC_TOO_LONG. A test may set a tiny one. */
#ifndef REC_MAX_BYTES
#define REC_MAX_BYTES 0xFFFF0000u
#endif

/* How the microphone is recorded: kbit/s of MP3, 0 = WAV; and the bytes a second. (The radio: tapes.c) */
#define REC_KBPS (((set.record & REC_QUALITY) == REC_BEST) ? 0 : ((set.record & REC_QUALITY) == REC_SMALL) ? 48 : 96)
#define REC_BYTES(kbps) ((kbps) ? (uint32_t)(kbps) * 125 : REC_RATE * 2)
/* What happens only when a recording begins is a part of its own (NOCRECO0APP): the program is as large as it may be. recapp.c reads it to where
 * all pictures are made, so nothing may be drawn while it is at work. */
#define REC_BEGINS __attribute__((noinline, section(".rec_once")))
/* Makes the file and begins. kbps: of MP3 (mp3enc.h, to be loaded before), 0 = WAV; clean: without noise (quiet.h, the same). It ends with REC_FULL after
 * `room` bytes; begin: place_find() */
int  rec_start(const char *path, int kbps, int clean, uint32_t room, uint32_t begin);
int  rec_pump(void);                           /* call often; 1 there is more to show, and time for it; 0 not yet; <0 a fault */
int  rec_pause(void (*shows)(void));           /* suspend capture, keep the file open; nothing of it can get lost any more. shows: draws that, before the rest
                                                * is written, which may take a slow card seconds */
int  rec_resume(void);                         /* continue the same file */
void rec_tidy(void);                           /* now and then during a pause: a step, up to two seconds, of what would be in the way later on */
void rec_stop(void);                           /* finalize the header and close */
int  rec_mark(const char *line);               /* a line for the text file beside it; 0 = no room for it just now */

int      rec_active(void);
int      rec_paused(void);
int      rec_error(void);
int      rec_finalized(void); /* 1 if the last finalize completed (sizes+sync+close) */
int      rec_marks_lost(void); /* 1 if some of the lines could not be written */
int      rec_missing(void);   /* 1 if the storage was too slow: parts were not heard */
uint32_t rec_bytes(void);     /* written, without the header */
uint32_t rec_secs(void);      /* heard so far, or written once it has ended */
uint32_t rec_kept_secs(void); /* that much is there even if the power goes away now */
uint32_t rec_heard(void);     /* pieces of 64 ms so far */
uint8_t  rec_level(uint32_t n, int all); /* how loud piece n was at most, 0..255; all: with the noise that the filter takes away. It knows the last 64 */

#endif
