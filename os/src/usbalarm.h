/* What rings on the page of Copy files while a computer has the storages (usbalarm.c). It is a part of its own in the firmware image: whoever has
 * not loaded it calls none of this. */
#ifndef A02_USBALARM_H
#define A02_USBALARM_H
#include <stdint.h>

extern uint8_t alarm_rings; /* RINGS_NOW, or RINGS_OUT: the sound ends, or the button is still down. Every key belongs to it until it is 0 */
enum { RINGS_NOW = 1, RINGS_OUT };
extern uint8_t alarm_rang;  /* the alarm has, and is over: the Clock's file does not know that yet */
int alarm_tick(void);       /* often. 1 = the page has to be drawn anew */
void alarm_scene(void);     /* its title, the time, and what the buttons do */
int alarm_key(void);        /* any button: 1 = that was for it */
void alarm_close(void);     /* silence. If nobody has answered, the Clock goes on with it */

#endif
