/* What the player remembers. */
#ifndef A02_SETTINGS_H
#define A02_SETTINGS_H
#include <stdint.h>

#define VOLMAX 30
#define NSCROFF 4
#define NIDLE 4

/* theme_idx, jack_guard, bt_mark, play_dir and play_name (ui.h, route.h, bt.h, library.h) are saved with these. All start with 0
 * when nothing is known, and are kept without a card as well, with just as many bits as these limits need (settings.c). */
struct settings {
	uint8_t vol;        /* 0 to VOLMAX; headphones with a volume of their own keep that themselves */
	uint8_t backlight;  /* 2 to 10 */
	uint8_t screen_off; /* 0 = never, to NSCROFF - 1 */
	uint8_t idle_off;   /* 0 = after half an hour, to NIDLE - 1 */
	uint8_t shuffle, repeat;
	uint8_t bt_auto;    /* 1 = Bluetooth headphones are in use, or awaited (main.c): the next start looks for them */
	uint8_t chime_off;
	uint8_t tone;       /* eq.h; to 15 */
	uint8_t bands[5];   /* the listener's own tone; to 15 each */
	uint8_t limit;      /* of the volume; to 3 */
	uint8_t speed;      /* of songs; to 15 */
	uint8_t region;     /* of the radio (radio.h); to 3 */
	uint8_t photos;     /* whatever Photos (to 7) and the Clock (to 3) want to know next time */
	uint8_t clock;
	uint8_t radio;      /* the station, in steps of 100 kHz: 1 = the lowest of its region; 0 = none yet */
	uint32_t pos, secs; /* where the last song stopped, in its file; pos 0: only the time is known */
};
extern struct settings set;

/* For what does not go through apply_volume() (main.c), the player's own sounds and the alarm in headphones: they need more
 * than only the lowest limit allows. */
static inline uint32_t in_limit(uint32_t dac) { return set.limit == 3 && dac > 0x9f ? 0x9f : dac; }

int settings_load(void);      /* once, from the first place that has some; 1 = that was now */
void settings_save(void);     /* where something changed: at once in the player itself, and in the file.. */
int save_later(void);         /* ..unless that would be heard (main.c) */
void settings_reset(void);    /* as on a new player, but for .pos, .secs and what is played: not saved, not yet heard or seen */
uint32_t sum_until(const void *from, unsigned n); /* a check of n bytes, for this file and others */
void settings_last(int how);  /* the player is about to stop: also the health record (crash.h) */

#endif
