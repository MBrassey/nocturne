/* The speaker's switch (pin 23) and the headphone jack. */
#ifndef A02_GUARD_H
#define A02_GUARD_H
#include "route.h"

extern int jack_guard; /* Settings "JACK GUARD": 1 (default) = pause on insert AND removal; 0 = never pause */

void guard_init(void);       /* gate off; call before audio_init() */
void guard_look(void);       /* a look at the jack, once a millisecond at most: also from wdt_feed() (hw.h), during any work */
void guard_poll(void);       /* the same, and at the Bluetooth connection */
int guard_settle(void);      /* waits until it is known what is in the jack; a held button hides it. Returns JACK_* */
void guard_user_play(void);  /* the user pressed Play: the speaker may come on if nothing is in the jack and no lost
                              * Bluetooth headphones are awaited (bt_away); see bt_stop(). If the headphones went after that button had
                              * gone down, it was meant for them: a song opens then, and waits for another Play */
int guard_take_event(void);  /* latched ROUTE_EV_* since the last call (cleared) */
/* Guard ON: 1 = halt now (no audible route, or a jack event is pending). Guard OFF: always 0
 * (the speaker interlock still holds via the gate). */
int guard_must_pause(void);
void guard_quiet(void);      /* gate off, keep the arm (between auto-advanced tracks) */
int guard_lost(void);        /* 1 = silent because the Bluetooth headphones went away, until the next allowed Play */
extern int guard_free;       /* 1 = an explicit Play may use the speaker even while headphones are awaited: an alarm, a timer */
extern int guard_loud;       /* 1 = the speaker is on, whatever is connected: an alarm */
void guard_off(void);        /* gate off and disarm (playback ended) */
int guard_heard(void);       /* 1 = what plays can be heard: in headphones, or the speaker is allowed */
int guard_jack(void);

#endif
