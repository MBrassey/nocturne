/* What the radio's program (radioapp.c) has from the shell, which plays the radio on when the program is gone. */
#ifndef A02_AIR_H
#define A02_AIR_H
#include <stdint.h>

extern int on_air;              /* it is in use, whatever is on show, and also while it is paused: so its code stays in the decoders' place. radio_state is RADIO_OFF then */
extern int air_paused;          /* silent for now */
extern int open_air;            /* it is to be opened, and to play */
int  air_key(int k);            /* Play, Next and Previous, also those of headphones; 0 = another */
/* A recording of the radio goes on wherever one is, and none of the player's buttons ends it without this question. 1 = it is on show now;
 * after a yes Play is pressed once more where it was asked. */
int  ask_tape(void);
void air_view(int own);         /* on show from now on: 1 = its own screen; 0 = one of its lists */
const char *khz_str(char *b, uint32_t khz); /* "101.9 MHz" */
int  have_vol(void);            /* the player has volume buttons, so M and Down are free */
void volume_step(int d);
const char *sleep_word(char *b); /* "15 min" */
void sleep_step(void);          /* the next setting of the sleep timer */

#endif
