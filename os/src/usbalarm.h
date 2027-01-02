/* What rings on the page of Copy files while a computer has the storages (usbalarm.c). It is there from before usb_begin() until after usb_end(), and no
 * longer: NOCCOPY1APP in usbdisk.h. */
#ifndef A02_USBALARM_H
#define A02_USBALARM_H
#include <stdint.h>

extern uint8_t alarm_rings; /* RINGS_NOW, or RINGS_OUT: the sound ends, or the button is still down. Every key belongs to it until it is 0 */
enum { RINGS_NOW = 1, RINGS_OUT };
extern uint8_t alarm_rang;  /* one has: the file of the alarms does not know that yet */
/* What is to ring meanwhile. usbapp.c works that out before the computer has the storages, and tells the file afterwards what has become of it.
 * The first of these is the one that was put off. The others are all that ring within a week, up to seven for each alarm: what has rung is there
 * again a week later, however long the computer has the storages. */
#define A_WEEK (7 * 1440u)
#define AHEAD  (1 + 24 * 7)
struct ahead {
	uint32_t at;                                    /* the moment (alarms.h); ~0: none */
	uint8_t number, vol, rise, rest, tune, days;    /* which alarm, and what is known of it */
};
extern struct ahead ahead[AHEAD];
extern uint8_t alarm_missed; /* the number of the last one that nobody has heard, + 1 */
int alarm_tick(void);       /* often. 1 = the page has to be drawn anew */
void alarm_scene(void);     /* its title, the time, and what the buttons do */
int alarm_key(void);        /* any button: 1 = that was for it */
void alarm_close(void);     /* silence. If nobody has answered, the Clock goes on with it */

#endif
