#ifndef A02_TRIAL_H
#define A02_TRIAL_H
#include <stdint.h>

/* Tests on a real player with nobody there. The computer (tools/player.py) leaves a list of buttons in memory while the
 * player is in USB recovery, and restarts it. They are pressed one after the other, once. Then the player goes to USB
 * recovery by itself, where the computer reads how it went. If it crashes or hangs on the way, the next start goes there
 * at once. Without a list none of this does anything. */
#define TRIAL_MAGIC 0x4c414952u
#define TRIAL_STEPS 114
enum { TRIAL_WAITING, TRIAL_DONE, TRIAL_BROKEN };
/* The endurance test, and what is to be done with the built-in storage: all its tables copied to memory at the end; before that the
 * start and a new small file gone through, but only as a trial (nand.h); every file read, and a sum of it noted; the start
 * and a small file really written: without this nothing is. */
enum { TRIAL_SOAK = 1, TRIAL_LOOK = 2, TRIAL_DRY = 4, TRIAL_SUMS = 8, TRIAL_WRITE = 16 };
struct trial {
	uint32_t magic, check;      /* TRIAL_MAGIC and its complement; no magic: nothing (more) to do */
	uint8_t starts, at, what, end; /* starts since the list was left; buttons pressed; TRIAL_SOAK..; how it ended */
	uint16_t step[TRIAL_STEPS]; /* KEY_* | the wait before it, in 20 ms, << 4. The first 0 is the end */
};
_Static_assert(sizeof(struct trial) == 0xf0, "between the health record and the boot loader's notes");
#ifdef SIM
extern struct trial sim_trial;
#define TRIAL (&sim_trial)
#else
#define TRIAL ((volatile struct trial *)0x137f00)
#endif

/* What the computer finds in the decoders' memory: with TRIAL_SUMS the sums; else struct nand_look, and with TRIAL_WRITE this behind it */
#define TRIAL_SUMMED 0x534d5553u /* SUMS */
struct trial_sums {
	uint32_t magic;
	uint16_t files, bad;  /* so many, even if there was not room for all; and so many could not be read */
	uint32_t ms;          /* it took */
	uint32_t file[][3];   /* FNV-1a of its name without the folder, bytes, CRC-32 */
};
#define TRIAL_WROTE 0x544f5257u /* WROT */
struct trial_wrote {
	uint32_t magic;
	uint8_t went[8];      /* each step of small_file(): 0 = well, 255 = not done */
	uint16_t ms[8];
};

int trial_begin(void); /* once at the start. 1: with the endurance test */
extern int trial_on;   /* there is a list. Then the player starts and ends without its own sounds: nobody is there, and it may be night */
int trial_key(void);   /* the next button, when it is time, or.. */
extern int far_key;    /* ..the one that a computer has pressed at the cable (usbdev.c), or the simulator */
int trial_writes(void); /* for nand_writes: to be asked before the storage starts. If it is to write, trial_on is 1 from then on: not again after another start */
void trial_storage(void); /* its last part, when everything else has ended: only after player_start_code() */

#endif
