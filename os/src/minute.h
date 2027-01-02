/* One minute of Pulse in a file with the recordings: in whole bars, and then it rings out. It is made as fast as that goes, a piece each time that
 * minute_goes() is called, and nobody hears it meanwhile: the instrument (synth.h) works for the file then, and has to begin anew before and after. */
#ifndef A02_MINUTE_H
#define A02_MINUTE_H
const char *minute_begins(const char *name); /* 0, or a message: why not. Uses the first 8 KB of shared_buf until it is over */
const char *minute_goes(void);               /* 0 = there is more to do; or it is over, and this is to be said */
int minute_part(int all);                    /* so much of all is done */
void minute_ends(int whole);                 /* 0: nothing is left of it */
#endif
