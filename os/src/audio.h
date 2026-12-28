#ifndef A02_AUDIO_H
#define A02_AUDIO_H
#include "hw.h"

/* Memory that is free once the system runs (link.ld); not cleared at startup. */
#ifdef SIM
#define LOWBSS
#else
#define LOWBSS __attribute__((section(".lowbss")))
#endif

#define AUDIO_BUFS  6    /* buffers the caller must rotate */
#define AUDIO_BYTES 4608 /* largest buffer */

/* Clock divider for a sample rate, 0 = the DAC cannot play it */
static inline uint32_t audio_divider(uint32_t hz)
{
	uint32_t base = hz % 11025 ? 192000 : 176400, d = hz ? base / hz : 0;
	return d < 25 && d * hz == base && 0x101115cu >> d & 1 ? d : 0 /* 2 3 4 6 8 12 16 24 */;
}

void delay(uint32_t units);
void audio_init(void);
void audio_start(uint32_t hz);  /* new track: empties the queue */
void audio_resume(uint32_t hz); /* after audio_halt(): goes on with what was queued */
void audio_volume(uint32_t vol);
/* 16-bit LE stereo interleaved. 0 = queued. Otherwise the output is halted and the buffer was not
 * taken: -1 by the wait hook, -2 because the DMA stopped. */
int audio_queue(const void *pcm, uint32_t bytes);
const void *audio_playing(uint32_t *bytes); /* what is heard now */
void audio_halt(void); /* stop DMA output now, keep the queue */
void audio_drop(void); /* stop DMA output now, empty the queue */
void audio_stop(void); /* play what is queued, then stop */
void audio_set_wait_hook(int (*hook)(void));
extern uint32_t audio_idle; /* cycles the last wait for a free buffer took: spare time */
extern uint32_t audio_underruns, audio_timeouts; /* timeouts: DMA never completed (halted) */

#endif
