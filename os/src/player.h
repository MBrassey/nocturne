#ifndef A02_PLAYER_H
#define A02_PLAYER_H
#include <stdint.h>

enum { PLAYER_DONE, PLAYER_NEXT, PLAYER_PREV, PLAYER_BACK, PLAYER_ERROR, PLAYER_CONTINUE };

struct player_ui {
	void (*on_start)(uint32_t hz, uint32_t channels, uint32_t kbps);
	void (*on_progress)(uint32_t pos, uint32_t total);
	void (*on_pause)(int paused);
	void (*on_key)(int key); /* MENU / DOWN while playing */
	void (*on_levels)(const uint8_t *lv, int n); /* NBANDS levels 0..255, every decoded frame */
	void (*on_tick)(void); /* called ~every ms while paused (UI timers); may be NULL */
	int (*on_wake)(int key); /* sees every poll; 1 = swallow the key, 2 = stop playing. Required */
};

/* Sound buffers of the player. The recorder and its level preview borrow them: nothing plays while
 * the microphone is open. */
/* Not cleared at startup: the startup picture is loaded here and shown before anything plays. */
#ifdef SIM
#define NOINIT
#else
#define NOINIT __attribute__((section(".noinit")))
#endif
#define SHARED_BUF 18432
extern uint8_t shared_buf[SHARED_BUF];

#define NBANDS 24
extern char player_title[64], player_artist[40];
extern uint32_t player_resume_pos, player_resume_secs; /* start the next track here (file offset) */
extern uint32_t player_pos;  /* file offset being played */
extern uint32_t player_secs, player_total_secs;

/* The music goes on during any other work that calls wdt_feed() at least every 20 ms (the DMA
 * knows only one piece ahead, 24 ms at 48 kHz, and repeats it otherwise): player_pump() (audio.h)
 * decodes what is in memory. Card work calls player_fill() too, between file operations. */
void player_fill(void);
void player_end(void);
int player_supported(const char *name);
void player_seek(int secs); /* forward or back from here; from any player callback */
int player_play(const char *path, struct player_ui *ui); /* returns PLAYER_* */

#endif
