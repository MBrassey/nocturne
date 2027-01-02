/* The player's own sounds, on its loudspeaker. They are made while they play, in every wait, like a song: the startup
 * one goes on while the cards are read. */
#ifndef A02_CHIME_H
#define A02_CHIME_H

enum { SND_START, SND_RECOVERY, SND_INSTALLED, SND_GOAL, SND_IN, SND_OUT /* of a socket */, SND_OWN };

extern int chime_n, chime_which; /* the next piece of which sound; chime_n < 0: there is none */

extern unsigned (*chime_own)(unsigned n); /* SND_OWN: a program gives its piece n, as in chime.c. It ends when.. */
#define CHIME_END 0x10000                 /* ..chime_n is set to this */

void chime_start(int which); /* unless they are switched off; the volume is then its own */
int chime(int stop);         /* to be called every now and then, with waits in between; 0 = none, or just over */
void chime_play(int which);  /* to its end */

#endif
