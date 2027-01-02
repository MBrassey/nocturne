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
 * and a small file really written: without this, or the many files of many_files(), or the start alone, nothing is. Far: those go to the other chips and not
 * to the first one. The same by itself: nothing of that, but the card is measured. */
enum { TRIAL_SOAK = 1, TRIAL_LOOK = 2, TRIAL_DRY = 4, TRIAL_SUMS = 8, TRIAL_WRITE = 16, TRIAL_FILES = 32, TRIAL_START = 64, TRIAL_FAR = 128 };
#define TRIAL_CARD TRIAL_FAR
struct trial {
	uint32_t magic, check;      /* TRIAL_MAGIC and its complement; no magic: nothing (more) to do */
	uint8_t starts, at, what, end; /* starts since the list was left; buttons pressed; TRIAL_SOAK..; how it ended */
	uint16_t step[TRIAL_STEPS]; /* KEY_* | the wait before it, in 20 ms, << 4. The first 0 is the end. With TRIAL_CARD the last four say which card is
	                             * meant: sd_id and sd_sectors */
};
_Static_assert(sizeof(struct trial) == 0xf0, "between the health record and the boot loader's notes");
#ifdef SIM
extern struct trial sim_trial;
#define TRIAL (&sim_trial)
#else
#define TRIAL ((volatile struct trial *)0x137f00)
#endif

/* What the computer finds in the decoders' memory: with TRIAL_SUMS the sums; with TRIAL_CARD struct trial_card; else struct nand_look, and with TRIAL_WRITE or
 * TRIAL_FILES this behind it */
#define TRIAL_SUMMED 0x534d5553u /* SUMS */
struct trial_sums {
	uint32_t magic;
	uint16_t files, bad;  /* so many, even if there was not room for all; and so many could not be read */
	uint32_t ms;          /* it took; with the highest bit: too long, and it was given up at the last of those files */
	uint32_t file[][3];   /* FNV-1a of its name without the folder, bytes, CRC-32; and behind the last one 0, the pages of the storage that were looked at, and how many of them say
	                       * that they are another one than they are read as; 0, and the first of these; 0, how many cannot be read, and the first of those: nand_strays() */
};
#define TRIAL_WROTE 0x544f5257u /* WROT */
struct trial_wrote {
	uint32_t magic;
	uint8_t went[8];      /* each step of small_file(): 0 = well, 255 = not done, TOO_LONG = given up before it, NO_NOTES = those of the start are gone: nothing was done */
	uint16_t ms[8];
};

#define TRIAL_FILED 0x444c4946u /* FILD */
struct trial_files {
	uint32_t magic, large; /* bytes in the large file */
	uint8_t again, stages; /* 1: the second run; so many stages have begun */
	uint16_t late;         /* it took too long, and was given up in the last of these stages, before the file with this number less 1; 0 = no */
	struct trial_stage {
		uint16_t files, wrong; /* gone through, and so many that were not as they should be */
		uint8_t first, why;    /* the first one of those, and what FatFs says of it, or.. */
		uint16_t longest;      /* ms, for one piece of a file, or to open or to close it */
		uint32_t ms;
	} stage[4];
};
enum { OTHER_SIZE = 100, OTHER_BYTES, NO_ROOM, TOO_LONG, NO_NOTES }; /* ..one of these */

#define TRIAL_CARDED 0x44524143u /* CARD */
#define CARD_PIECES  50
/* What is done with the card, each with its own time. Nothing of it stays there */
enum { CARD_STARTS, CARD_COUNTS, CARD_STARTS_AGAIN, /* it knows nothing of the card then, as after switching on; */ CARD_OPENS, CARD_WRITES, CARD_CLOSES, /* so
	this is the first file */ CARD_FOLDER, CARD_OPENS_THERE, CARD_PIECE_AFTER_PIECE, CARD_SAVES, CARD_EACH_SAVED, CARD_READS, CARD_DELETES, CARD_LOOKS,
	CARD_COUNTS_AGAIN, CARD_STEPS };
enum { CARD_IS_RIGHT, CARD_IS_ANOTHER, CARD_IS_LOCKED, CARD_IS_CLOSED, CARD_HAS_THAT }; /* why nothing was done */
struct trial_card {
	uint32_t magic;
	uint8_t refused, kind, at, why; /* one of these; its file system, as FatFs says; the first step that failed, and why: as in struct trial_stage */
	uint32_t left;                  /* 0 = the card was started anew after that, and has nothing of it any more */
	uint32_t card, sectors, cluster, clusters; /* sd_id and sd_sectors; bytes in a cluster, and so many it has */
	uint32_t free[2];               /* clusters that are free, before and after; ~0 = not known */
	uint32_t us[CARD_STEPS];
	uint32_t piece[2][CARD_PIECES]; /* of 4 KB: one after the other, as a recording is written; and each of them saved at once, as a note is */
};

int trial_begin(void); /* once at the start. 1: with the endurance test */
extern int trial_on;   /* there is a list. Then the player starts and ends without its own sounds: nobody is there, and it may be night */
int trial_key(void);   /* the next button, when it is time, or.. */
extern int far_key;    /* ..the one that a computer has pressed at the cable (usbdev.c), or the simulator */
int trial_writes(void); /* for nand_writes: to be asked before the storage starts. If it is to write, trial_on is 1 from then on: not again after another start */
void trial_storage(void); /* its last part, when everything else has ended: only after trial_code() in powermenu.c */

#endif
