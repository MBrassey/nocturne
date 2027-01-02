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
extern uint8_t keys_again; /* 1 = the M or VOL that keys_poll() has told last was not pressed again, it is still held: for what may happen only once for each press */
extern uint8_t keys_hold;
extern int keys_have_vol; /* dedicated volume buttons seen working */
extern volatile uint32_t key_inject; /* a KEY_* written here acts as a press, also when the buttons are locked. In the next byte there may be one more, for later */
int keys_poll(void); /* returns a key once per press */
extern uint32_t polled_t; /* when somebody looked for a button last */
extern uint32_t pressed_t; /* when the one went down that keys_poll() has told last: Play and Back are told later, when they are let go */
extern uint32_t starter_t; /* the same for the last one that may begin a sound: not the volume, Back, or any while they are locked */
void wait_sign(void);         /* shell/told.c. For whatever may go on for long without that: then there is a sign for it */
extern uint32_t keys_t; /* when that was looked for, and a second earlier if one was pressed: whoever has time only until the next look */
/* Which button is down just now? Not Play, which has a wire for itself (PMU + 0x2c, bit 1): the others share one, and each gives it a voltage of its own */
int ladder_key(void);
/* Another page has come, whoever has brought it, and a button that is down just now has done its work on the one before: until it is let go nothing more comes
 * of it, no press, no repetition, no winding, and no KEY_NOW, which might begin a song anew. Only what comes after two seconds is the same everywhere. The
 * shell says so (page_comes()), and a program for the pages that it has inside. */
void keys_anew(void);
void keys_look(uint32_t now); /* once a millisecond, also while nobody has time for keys_poll(): have two of them been down together? */
extern uint8_t keys_past; /* 1 = it has come since keys_poll() has looked: what that has told was for the one before */
int keys_down(void); /* 1 = a button is down, and was when this was asked before: for work that would keep keys_poll() waiting */

#endif
