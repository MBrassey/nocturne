#ifndef A02_PLAYER_H
#define A02_PLAYER_H
#include <stdint.h>

enum { PLAYER_DONE, PLAYER_NEXT, PLAYER_PREV, PLAYER_BACK, PLAYER_ERROR, PLAYER_UNREAD, PLAYER_CONTINUE }; /* UNREAD: not the song, but its decoder (link.ld) */

struct player_ui {
	void (*on_start)(void);
	void (*on_progress)(uint32_t pos, uint32_t total);
	void (*on_pause)(int paused);
	void (*on_key)(int key); /* MENU / DOWN while playing */
	void (*on_levels)(const uint8_t *lv, int n); /* NBANDS levels 0..255, every decoded frame */
	void (*on_tick)(void); /* called ~every ms while paused (UI timers); may be NULL */
	int (*on_wake)(int key); /* sees every poll; 1 = swallow the key, 2 = stop playing. Required */
	void (*on_read)(void); /* once, when nothing of the song has to be read any more: now the card has time for something else; may be NULL */
};
extern int dark; /* the light is out: nobody sees any levels */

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
#define MORE_BUF 9216
extern uint8_t more_buf[]; /* and behind it song_wide (codec.h) */

/* So many samples of silence are played behind the last song, at any speed: in the first ones it dies away, instead of ending with a click */
#define DIE_AWAY 960

#define NBANDS 24
extern char player_title[128], player_artist[40];
extern uint32_t player_resume_pos, player_resume_secs; /* start the next track here (file offset). 0 = where it was left, if that is known (places.h) */
#define FROM_START ~0u /* for player_resume_pos: at its beginning all the same */
extern uint32_t player_pos;  /* file offset being played */
extern uint32_t player_secs, player_total_secs;
uint32_t player_needs(void); /* bytes of its file a second, at another speed two or three times that; 0 = nothing plays */

/* The music goes on during any other work that calls wdt_feed() at least every 20 ms (the DMA
 * knows only one piece ahead, 24 ms at 48 kHz, and repeats it otherwise): player_pump() (audio.h)
 * decodes what is in memory. Drawing and card work call player_fill() too, between file operations. */
void player_fill(void);
extern uint8_t player_within; /* that does nothing now: it is at work already, or FatFs is, and waits for a part of itself (load_rare()) */
void player_turn(void); /* the same for many small steps through a folder, and only now and then */
extern void (*fill_also)(void); /* 0, or one more thing that player_fill() does: a recording of the radio is written */
void player_end(void);
int player_supported(const char *name);
/* While no song is open, something else may take the place of its decoder: the one for the pictures of films (mjpeg.h), or the radio
 * (radio.h, tapes.h), or once more what only the start and trials need (AT_START in hw.h). It stays there until the next song, or the next of these.
 * 0 = it cannot be read. */
int player_film(void);
int player_radio(void);
int player_start_code(void);
int player_light(void); /* AT_LIGHT in hw.h */
/* What the visualizer needs of a piece of sound: how loud each pitch is, 0 to 255, and its wave (viz.c); s = 0: silence.
 * 0 = too short to tell. */
int player_levels(uint8_t lv[NBANDS], const int16_t *s, int frames);
void player_seek(int secs); /* forward or back from here; from any player callback */
void player_go(uint32_t secs); /* to this second; the same */
/* set.speed: 0 = the usual one, 1 to 4 = so many quarters faster, 5 = a quarter slower. It may change at any time. */
#define TEMPOS 6
int player_can(int speed);  /* the processor is fast enough for this one, as far as is known of the song that plays */
#define BELL 65536
extern int player_bell;     /* set to BELL: once, softly, as soon as the song is loud; 0 = it is over */
int player_play(const char *path, struct player_ui *ui); /* returns PLAYER_* */
void player_rest(void); /* After PLAYER_DONE the end of the song is still to be heard, and the next one joins it. If none follows: this waits for the end */

#endif
