#ifndef A02_KEYS_H
#define A02_KEYS_H
#include "hw.h"

/* KEY_BACK and KEY_PLAY fire when they are let go. Back held for 2 s fires KEY_POWER instead (8 s: restart, power.c). Play held for 2 s
 * fires KEY_LONG, and KEY_NOW already after 0.7 s if keys_hold has been set for this call; without it that is still a press.
 * With keys_seek set, Next and Prev fire on release too, and holding them fires KEY_FWD / KEY_RWD, four times a second. If it is more than 1,
 * they fire at once, and holding them so many times as fast.
 * With keys_lock set, a press of any button only gives KEY_LOCKED. Holding Back ~2 s ends that: KEY_LOCKED, and keys_lock is 0.
 * The last three are no buttons: app_ask() and app_again() in app.h. */
enum { KEY_NONE, KEY_NEXT, KEY_PREV, KEY_MENU, KEY_DOWN, KEY_BACK, KEY_PLAY, KEY_POWER, KEY_VOLUP, KEY_VOLDN, KEY_FWD, KEY_RWD, KEY_NOW, KEY_LONG, KEY_LOCKED, KEY_YES, KEY_AGAIN, KEY_ANEW };

void delay(uint32_t units);
void keys_init(void);
extern int keys_seek, keys_lock;
extern uint8_t keys_hold;
extern int keys_have_vol; /* dedicated volume buttons seen working */
extern volatile uint32_t key_inject; /* a KEY_* written here acts as a press, also when the buttons are locked */
int keys_poll(void); /* returns a key once per press */
int keys_down(void); /* 1 = a button is down, and was when this was asked before: for work that would keep keys_poll() waiting */

#endif
