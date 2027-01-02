/* FM radio (an RDA5807FP chip). Its sound comes in through the sound input and is played from there, without any work
 * for the processor (radio_hw.c). radio_poll() takes the next step, a millisecond at most; only in a search,
 * where nothing is heard, it waits now and then, for less than 20.
 *
 * The functions are in memory only after player_radio() (player.h), until a song or a film needs that place: the shell calls none while the
 * radio is not in use, but for chip_off_start(). The variables, and regions[], are always there. */
#ifndef A02_RADIO_H
#define A02_RADIO_H
#include <stdint.h>

#define FM_STEP 100u /* kHz */

/* Where in the world (set.region): which channels there are, in steps of 100 kHz, and with which treble they are sent.
 * ANYWHERE = nobody has said: all channels of the next two. After a change call radio_tune(). */
enum { ANYWHERE, EUROPE, AMERICA, JAPAN, REGIONS };
struct region { uint16_t low, high, step; };
extern const struct region regions[REGIONS];

enum { RADIO_OFF, RADIO_WAKING, RADIO_TUNING, RADIO_ON, RADIO_SEARCHING, RADIO_FAILED };
extern int radio_state;
extern uint32_t radio_khz;      /* 0 = none chosen yet: switching on looks for the first station */
extern int radio_bars;          /* how strong it comes in, 0 to 4 */
extern int radio_stereo;
extern int radio_nothing;       /* the last search found no station: silent */
extern uint32_t radio_found;    /* the station that a search has found last, 0 = none since switching on.. */
extern int radio_best;          /* ..and how strong it was, as RADIO_STRENGTH */
extern int radio_keen;          /* how searches go about it: 0 quickly, 1 they look at each channel twice, and longer where
                                   something is heard, 2 twice as long, and weaker ones will do: by itself when there is no other */
extern char radio_name[17];     /* sent by the station along with the sound, or known from before; "" = neither */
extern char radio_text[129];
extern uint32_t radio_rev;      /* counted up when anything of this has changed */

/* What the chip said last: its registers 10 to 15. The 11th is 0 until it has been asked again after tuning. */
extern uint16_t radio_raw[6];
#define RADIO_STRENGTH (radio_raw[1] >> 9)          /* 0 to 127; without an antenna 5 */
#define RADIO_STATION  (radio_raw[1] >> 8 & 1)      /* it takes this for a station */
extern uint32_t radio_got, radio_lost; /* groups of RDS since the last change of station: read, and damaged */
extern uint16_t radio_mark;            /* the station's own number in them; 0 = not known */

void radio_start(void);
void radio_stop(void);          /* also when it is off: a restart of the player leaves the chip on. Ends a recording */
int  radio_keep(void);          /* the station into set.radio, for the next time; radio_stop() does it, too. 1 = it is another one */
void radio_tune(uint32_t khz, int nothing); /* beyond either end: on from the other. nothing: only to see what is there, silently */
void radio_search(int dir);     /* the next station up (1) or down (-1); a second time: on from there */
void radio_poll(void);
const int16_t *radio_piece(int *frames, int *last); /* what is heard now; 0 = still the piece `last`, the caller's own */

/* The stations that were found or marked, in no order. The radio's program (radioapp.c) shows them and keeps them in a file;
 * here they give a station its name before it says that itself. */
#define STATIONS 40
struct station {
	uint16_t at;  /* its frequency in 100 kHz, how strong it was (bit 11 to 14), FAVOURITE */
	char name[8]; /* as it is sent (radio_letters()), with spaces behind; all 0 = not known */
};
#define FAVOURITE 0x8000
#define STATION_KHZ(s) (((s)->at & 0x7ffu) * FM_STEP)
extern struct station stations[STATIONS];
extern int nstations, stations_new;             /* new: something is not in the file yet: 1 = a name was learned, 2 = somebody has chosen something */
struct station *station_at(uint32_t khz);       /* 0 = not among them */
void radio_letters(char *to, const char *s, int n); /* letters as they are kept here (Latin-1) to UTF-8, without spaces around */

/* ---------- radio_hw.c ---------- */
/* The chip's registers, two bytes each, high byte first: written from the 2nd on, read from the 10th on. 0 = no answer. */
int chip_write(const uint8_t *p, int n);
int chip_read(uint8_t *p, int n);
void chip_off(void);
void chip_off_start(void);      /* the same, for the start */
void sound_open(void);          /* the input fills a ring in shared_buf from now on.. */
void sound_play(void);          /* ..and this plays it, half a turn behind */
void sound_close(void);
int sound_at(void);             /* byte being played; -1 = input and output have drifted apart, or stopped */
int sound_in(void);             /* byte being filled; anything else, too, when nothing is */
#define RING_PIECE 4608         /* a quarter of the ring */

#endif
