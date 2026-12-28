#ifndef A02_KEYS_H
#define A02_KEYS_H
#include "hw.h"

/* KEY_BACK and KEY_PLAY fire on release of a short press (< ~2 s). Holding Back ~2 s fires
 * KEY_POWER once (8 s: restart, power.c); a long Play hold fires nothing.
 * With keys_seek set, Next and Prev fire on release too, and holding them fires KEY_FWD / KEY_RWD. */
enum { KEY_NONE, KEY_NEXT, KEY_PREV, KEY_MENU, KEY_DOWN, KEY_BACK, KEY_PLAY, KEY_POWER, KEY_VOLUP, KEY_VOLDN, KEY_FWD, KEY_RWD };

void delay(uint32_t units);
void keys_init(void);
extern int keys_seek;
extern int keys_have_vol; /* dedicated volume buttons seen working */
extern volatile uint32_t key_inject; /* a KEY_* written here (over USB) acts as a press */
int keys_poll(void); /* returns a key once per press */

#endif
