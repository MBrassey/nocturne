#ifndef A02_AUDIO_H
#define A02_AUDIO_H
#include "hw.h"

#define AUDIO_BUFS  6    /* buffers the caller must rotate */
#define AUDIO_BYTES 4608 /* largest buffer */

/* Clock divider for a sample rate, 0 = the DAC cannot play it */
static inline uint32_t audio_divider(uint32_t hz)
{
	uint32_t base = hz % 11025 ? 192000 : 176400, d = hz ? base / hz : 0;
	return d < 25 && d * hz == base && 0x101115cu >> d & 1 ? d : 0 /* 2 3 4 6 8 12 16 24 */;
}

void delay(uint32_t units);
/* player.c and chime.c: add to the queue during other work. 0 = nothing (more) to add now */
int player_pump(void) __attribute__((weak));
int chime_pump(void) __attribute__((weak));
void audio_init(void);
void audio_start(uint32_t hz, int middle); /* empties the queue. middle: what comes next is the middle of a sound, and rises softly */
void audio_resume(uint32_t hz); /* after audio_halt(): goes on with what was queued */
void audio_volume(uint32_t vol);
/* 16-bit LE stereo interleaved. 0 = queued: a stop may change what is in it. Otherwise the output is halted and the
 * buffer was not taken: -1 by the wait hook, -2 because the DMA stopped. Without bytes it only waits until
 * there is room. */
int audio_queue(const void *pcm, uint32_t bytes);
const void *audio_playing(uint32_t *bytes); /* what is heard now */
void audio_pump(void); /* the next piece moves up, and the queue is filled again. wdt_feed() does that */
void audio_halt(void); /* silence within 10 ms, softly; keep the queue */
void audio_drop(void); /* ..and empty it */
void audio_stop(void); /* play what is queued, then stop */
void audio_last(void); /* nothing more follows: running out is no failure, and the end is soft */
void audio_set_wait_hook(int (*hook)(void));
/* Beside the queue: plays `bytes` at `ring` at 48 kHz over and over, from byte `from` on, until audio_halt(). */
void audio_ring(void *ring, uint32_t bytes, uint32_t from);
uint32_t audio_left(void); /* bytes until its end */
extern int audio_n;        /* so many pieces are in the queue, with the one that is heard */
extern int audio_most;     /* so many pieces wait at most: AUDIO_BUFS - 2 after audio_start(), fewer where a buffer has something else to do */
extern int audio_ending;   /* what comes next may be late: to run out is no failure then, and player_pump() is asked only when nothing waits behind the last */
extern uint32_t audio_idle; /* cycles spent waiting for room, since the shell looked last: spare time */
extern uint32_t audio_underruns, audio_timeouts; /* timeouts: DMA never completed (halted) */

#endif
