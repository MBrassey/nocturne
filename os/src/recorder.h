/* Recorder: from the microphone to a 16-bit WAV file, on the card or in the player's own storage.
 * UI-agnostic: the caller pumps rec_pump() and draws rec_secs() and rec_level().
 *
 * rec_start()/rec_pump()/rec_pause()/rec_resume() return 0 on success or a negative
 * error code; rec_error() reports the first code of the current session (sticky until
 * the next rec_start()). Persistent error codes are shared so the UI can tell the user
 * the truth instead of guessing:
 *
 *    -1  invalid state (not active, already paused, invalid rate)
 *    -2  cannot create the .WAV (card missing, bad folder)
 *    -3  the storage did not take what was written
 *    -4  ADC would not start at the requested rate
 *    -5  ADC DMA timeout during capture (mic/clock lost)
 *    -6  full, at the start or while streaming PCM
 *    -7  finalize failed: header rewrite, sync or close did not complete
 *    -8  WAV size cap reached (data chunk would overflow the 32-bit RIFF field)
 *    -9  ADC would not reopen on resume (transient; does not poison the session)
 *   -10  file already exists (rec_start uses exclusive creation; never overwrites)
 *
 * rec_finalized() is 1 only when the last finalize() rewrote the sizes, synced and
 * closed successfully, so a caller can claim SAVED honestly. A recording cut short by a
 * full card (or the size cap) is still finalized and therefore playable, and one that ended
 * without that can be played as far as rec_kept_secs(). */
#ifndef A02_RECORDER_H
#define A02_RECORDER_H
#include "hw.h"

#define REC_RATE   24000
#define REC_AGAIN  10    /* mic analog gain 0..15 (10 in the original system) */
#define REC_DGAIN  20    /* ADC digital gain 0..59; 40 clipped speech on device */

#define REC_HEAD 16384u /* the header fills a page of the player's own storage, so all goes there in whole pages */

/* Largest data-chunk size that keeps a file with its header below the 4 GB of FAT32 and of the 32-bit RIFF field;
 * the recorded file stops shortly before it with -8. A test may set a tiny one. */
#ifndef REC_MAX_BYTES
#define REC_MAX_BYTES 0xFFFF0000u
#endif

int  rec_start(const char *path, uint32_t hz, uint32_t room, uint32_t begin); /* 0 ok, <0 error; exclusive create. It ends with -6 after `room` bytes; begin: place_find() */
int  rec_pump(void);                           /* call often; 1 there is more to show, and time for it; 0 not yet; <0 error */
int  rec_pause(void);                          /* suspend capture, keep the file open; nothing of it can get lost any more */
int  rec_resume(void);                         /* continue the same file */
void rec_tidy(void);                           /* now and then during a pause: a step, up to two seconds, of what would be in the way later on */
void rec_stop(void);                           /* finalize the header and close */
int  rec_mark(const char *line);               /* a line for the text file beside it; 0 = no room for it just now */

int      rec_active(void);
int      rec_paused(void);
int      rec_error(void);
int      rec_finalized(void); /* 1 if the last finalize completed (sizes+sync+close) */
int      rec_marks_lost(void); /* 1 if some of the lines could not be written */
uint32_t rec_pcm_bytes(void); /* written */
uint32_t rec_secs(void);      /* heard so far, or written once it has ended */
uint32_t rec_kept_secs(void); /* that much is there even if the power goes away now */
uint32_t rec_heard(void);     /* pieces of 64 ms so far */
uint8_t  rec_level(uint32_t n); /* how loud piece n was at most, 0..255. It knows the last 64 */

#endif
