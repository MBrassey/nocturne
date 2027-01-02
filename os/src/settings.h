/* What the player remembers. */
#ifndef A02_SETTINGS_H
#define A02_SETTINGS_H
#include <stdint.h>

#define VOLMAX 30
#define NSCROFF 4
#define NIDLE 4

/* theme_idx, jack_guard, bt_mark, play_dir and play_name (ui.h, route.h, bt.h, library.h) are saved with these. All start with 0
 * when nothing is known, and are kept without a card as well, with just as many bits as these limits need (keep.c). */
struct settings {
	uint8_t vol;        /* 0 to VOLMAX; headphones with a volume of their own keep that themselves */
	uint8_t backlight;  /* 2 to 10 */
	uint8_t screen_off; /* 0 = never, to NSCROFF - 1 */
	uint8_t idle_off;   /* 0 = after half an hour, to NIDLE - 1 */
	uint8_t shuffle, repeat;
	uint8_t bt_auto;    /* 1 = Bluetooth headphones are in use, or awaited: the next start looks for them */
	uint8_t chime_off;
	uint8_t charge_dark; /* 1 = no liquid on the display while it charges (chargeapp.c) */
	uint8_t tone;       /* eq.h; to 15 */
	uint8_t bands[5];   /* the listener's own tone; to 15 each */
	uint8_t limit;      /* of the volume; to 3 */
	uint8_t speed;      /* of songs; to 15 */
	uint8_t region;     /* of the radio (radio.h); to 3 */
	uint8_t photos;     /* whatever Photos (to 7) and the Clock (to 3) want to know next time */
	uint8_t clock;
	uint8_t language;   /* lang.h; to 31, 0 = English */
	uint8_t viz;        /* 1 = the second look of Now playing (viz.h) */
	uint8_t radio;      /* the station, in steps of 100 kHz: 1 = the lowest of its region; 0 = none yet */
	uint8_t record;     /* how the Recorder and the radio record, see below */
	uint32_t pos, secs; /* where the last song stopped, in its file; pos 0: only the time is known */
};
extern struct settings set;

/* set.record: how it is to sound, and where it goes */
enum { REC_GOOD, REC_SMALL, REC_BEST, /* MP3, MP3 of half the size, and WAV; for the radio all of them are MP3 */
	REC_QUALITY = 3, /* nobody has chosen any yet: like REC_GOOD, but what a file says counts more */
	REC_PLAYER = 4, /* into the player itself, as long as that takes it, and not on the card */
	REC_FILTER = 8, /* the microphone without its noise (quiet.h) */
	REC_REFUSED = 16 /* this card has just refused one: they go into the player, too, until a card is put in or somebody chooses anew. In no file: that has
		* room for the four bits below this one */ };

/* For what does not go through apply_volume() (shell/loudness.c), the player's own sounds and the alarm in headphones: they need more
 * than only the lowest limit allows. */
static inline uint32_t in_limit(uint32_t dac) { return set.limit == 3 && dac > 0x9f ? 0x9f : dac; }

void settings_save(void);     /* where something changed: at once in the player itself, and in the file.. */
int save_later(void);         /* ..unless that would be heard (shell/playing.c) */
void settings_reset(void);    /* as on a new player, but for .pos, .secs and what is played: not saved, not yet heard or seen */
uint32_t sum_until(const void *from, unsigned n); /* a check of n bytes, for this file and others */
void settings_last(int how);  /* the player is about to stop: also the health record (crash.h) */

/* What reads and writes them (keep.c, and with it style_load() and places_save()) is read itself when it is needed, to where pictures are made: 1 = it
 * is there, until something is drawn. Only then: */
int settings_code(void);
/* once, from the first place that has some; 1 = that was now. find: only the registers know the song that played, by this sum: song_find() */
int settings_load(uint32_t *find);
void settings_write(int later, int always); /* later: the file has to wait; always: it is written even if nothing has changed */

#endif
