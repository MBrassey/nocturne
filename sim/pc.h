#ifndef PC_H
#define PC_H
#include <stdint.h>
extern int pc_there;       /* there is one at the other end of the cable */
extern unsigned pc_done;   /* how many requests the player has answered */
void pc_wants(uint32_t what, uint32_t more); /* the next one, by its eight bytes; until the player takes it */
void pc_power(uint32_t resets, uint32_t clocks);
int pc_wish(uint32_t ask[2]);    /* what it still wants; 0 = nothing */
void pc_granted(void);

/* pcdisk.c: the same computer, when the player shows its storages as drives */
void pcdisk_begin(void);
void pcdisk_run(void);           /* it does what it can until it is as late there as here */
void pcdisk_end(void);
void pcdisk_lost(void);          /* the card has come out: what the player had not written to it yet is gone */
int pcdisk_does(const char *what); /* pc:WHAT of a script; 0 = that is not for the drives */
int pcdisk_jobs(void);           /* how many of these are not done yet */
int pcdisk_seen(void);           /* how many drives have something in them */
#endif
