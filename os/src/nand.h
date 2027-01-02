#ifndef A02_NAND_H
#define A02_NAND_H
#include <stdint.h>

/* What nand.c may do to the player's built-in storage: only read it, write, or try: everything but the last step, with a note of
 * what would have been written; or write and note that. Writing is tested on a model of the storage, and not yet on a player: so nothing in the system
 * switches it on, only the tests do. A trial can be asked for by the list of buttons a computer leaves (trial.h). */
enum { NAND_READS, NAND_WRITES, NAND_TRIES, NAND_NOTED };
extern uint8_t nand_writes;
void nand_strays(uint32_t *page, uint32_t until, uint32_t *found); /* do all pages say that they are the one they are read as? page: memory; until: clock_ms(); found, 8 of them: so many were looked at, and so
                                                                    * many are others; 0; and which is the first of these, and what it says; 0; so many cannot be read, and the first of those */
uint32_t nand_chip(uint32_t zone); /* the first sector of the disk in this chip, or 0 */
void nand_try(int how); /* sets it, but nothing is ever written on a player without the safety net. Before nand_init(), when nothing has taken the place of the boot
                         * program yet; and for a trial also at the end. As all that is only for trials (nand_look()) it is a part of its
                         * own, which trial.c loads (os/link.ld): not to be called without that */
void nand_tried(void); /* the last thing of all in a trial that writes. If a page of the lists was not kept, that ended the trial; but the boot program might wait
                        * for this list forever, and then nothing starts any more. So the block is put aside all the same, as far as it takes that */

/* Notes for the computer (tools/storage_notes.py), in memory that survives the way into USB recovery. Always there: why nothing is
 * written any more, and the last step before that. */
struct nand_step {
	uint8_t what, there;  /* 1 = write a page, 2 = empty a block. What is there now: 255 = nothing, 1 = something, 0 = it cannot be read; */
	uint16_t zone, block, page, more; /* more: so many pages that follow, in the same way */
	uint16_t extra[4], now[2]; /* what the new page says of itself, and what the present one says */
	uint16_t turn;        /* 0 = the start, then one number for each save */
	uint32_t caller;      /* the driver's code, as it is numbered in the boot program, or our own */
};
struct nand_notes {
	uint32_t magic;
	uint8_t writes, why, state, repaired; /* why: 0 = nothing wrong; state: what nand_init() said, and repair() before it */
	struct nand_step last;
};
extern struct nand_notes nand_notes;

/* Only when the computer asks for it, in the place of the decoders' memory: what was tried, and at the end all that the driver's
 * tables say, with the first page of every block that is not just a block of the disk. From this the case can be rebuilt. */
#define NAND_STEPS 200
#define NAND_RUNS  500
#define NAND_PAGES 400
struct nand_look {
	uint32_t magic;
	uint16_t steps, runs, pages; /* so many of each, even if there was not room for all */
	uint16_t turn, first;         /* of the steps: which turn it is, and where it began. If the look took too long: where it was given up, chip << 12 | 0x800 for a block | the
	                               * number of that, or of the piece of the disk */
	uint8_t patched;              /* so many logs are in no table of the flash (stray_logs()) */
	int8_t doubt;                 /* why a system that writes would not change anything: what nand_closed() would say, or 0 */
	uint32_t zones[20];           /* where the lists were before the present turn */
	struct nand_step step[NAND_STEPS];
	uint8_t tables[0x210];        /* the driver's variables */
	uint16_t lists[4][144];       /* for each chip its logs, the empty blocks, and how often each of those was emptied */
	uint32_t blank[4][64];        /* a bit for each block of the disk that nothing was ever written to */
	uint16_t run[NAND_RUNS][2];   /* the map: from this number (and chip << 12) on, the blocks from this one on */
	uint16_t page[NAND_PAGES][6]; /* block (and chip << 12), how it can be read, what it says of itself */
};
extern uint32_t codec_mem[];
#define NAND_LOOK ((struct nand_look *)codec_mem)
void nand_look(uint32_t most); /* the last thing that is done with the storage. Given up between two blocks if it takes longer than so many ms: each block of a chip that says
                                * nothing takes half a second, and nobody can get at the player meanwhile */

/* NAND_NOTED reads every step back before the next one. The first that is not as it should be is the last one, as if the power had gone
 * away then: a chip that does something else than the model of it costs that step, and not the tables. At the end of the same memory: */
struct nand_wrong {
	uint32_t magic;       /* WRNG */
	uint8_t said, result; /* what the chip said of the step: 1 = done; how this part of the page can be read, as `there` above.. */
	uint8_t bits, from;   /* ..the most bits that were corrected in a KB of it; its first sector.. */
	uint16_t sectors, us; /* ..how many; and how long that took */
	uint16_t zone, block, page, byte; /* the first one that is different. After the last one: only the extra bytes are */
	uint16_t extra[4], there[4]; /* those as they should be, and as they are */
	uint8_t wanted[8], found[8]; /* eight bytes around the first difference */
};
#define NAND_WRONG ((struct nand_wrong *)(codec_mem + 4800) - 1)


/* The player's built-in storage. */
extern uint32_t nand_sectors; /* 0 = not available */
int nand_init(void);          /* 0 = ready; else the check that refused, see nand.c */
#define NAND_CHANGED 40 /* or more: tables with changes not yet written: another start puts them right.. */
#define NAND_STARTS 4   /* so many for the sake of the storage, one after the other: more would not help either */
#define NAND_LOST 45    /* ..as well as this: one of the tables was lost, and has to be made anew by the boot program */
extern int nand_state;
extern void (*nand_progress)(uint32_t done, uint32_t all); /* while nand_init() puts in order what a cut has left, which can take seconds: called after each page. 0 = nobody looks */
#define NAND_PAGE 32 /* so many sectors of 512 bytes lie in a page of the flash, which is read and written as a whole */
int nand_read(uint32_t lba, uint32_t count, void *buf);
int nand_writable(void);
/* 1 = something could not be written, so nothing is written any more until the next start; what was there before can be read, or if one of the driver's tables is damaged, what
 * does not need that one. What cannot be read is never a reason, only an error of nand_read(). Below 0: another start does not help. All can be read
 * as before, but this system changes nothing on any chip. A computer can put that in order (docs/dev/store.md). */
enum {
	NAND_IN_VAIN = -6,     /* the same place has failed again for the same reason, after a new start */
	NAND_WORN = -1,        /* too many blocks are worn, or something could not be put in order */
	NAND_NO_TABLE = -2,    /* a table cannot be read, or names a block that does not exist */
	NAND_TWICE = -3,       /* a block is in two tables */
	NAND_LOST_LOG = -4,    /* a block that no table names holds a piece of the disk: the boot program has lost it */
	NAND_OTHER_PIECE = -5, /* a block holds another piece of the disk than the table says */
};
int nand_closed(void);
/* Before the player is switched off or another system starts: the last log of each chip gets its table, so that the boot program has nothing to write at the next start. */
void nand_leave(void);
/* 1 = nand_aside() has something to do. That puts everything in order, before a new start or any other way out: what has refused something is put aside, which can take a merge or two, and a page of the disk
 * that could hardly be read is saved once more. It lies with the start's code: not to be called without player_start_code() */
int nand_ails(void);
void nand_aside(void);
int nand_write(uint32_t lba, uint32_t count, const void *buf); /* 0 = it is kept, even if the power goes away now */
/* For a recording, in pieces that follow each other: `page` is 16 KB of memory in reach of the DMA, where they wait until a page of
 * the flash is complete. nand_room() = the bytes missing to a good moment for f_sync(): at any other one works too, but it costs
 * a page, or near the end of a block a copy of that. nand_lend(0) ends it. nand_flush() writes what waits; f_sync() and f_close()
 * call it. -1 = it could not be written. */
int nand_lend(void *page);
uint32_t nand_room(void);
int nand_flush(void);
uint32_t nand_block(uint32_t lba); /* The first sector from lba on with which a block of the flash begins. What is written from there on, page after page,
                                    * is never copied; else that takes ten seconds now and then. */
int nand_tidy(int for_long); /* some work in advance, up to ten seconds of it; 1 = there may be more. for_long: before a recording, to its end in any case */
extern int (*nand_hurry)(void); /* asked meanwhile, if it is set. Not 0 = somebody is waiting: what was begun is given up, and what was there stays */
int nand_due(void);  /* 1 = otherwise one of the next saves may take as long: not while something is heard */

/* The system's own part of the same storage: the firmware image, from its first sector (tools/image.py). Not when the
 * system was started over USB. 0 = read. buf: in the main memory. A song reads on meanwhile: not in the middle of a file. */
int nand_system(uint32_t sector, uint32_t count, void *buf);
/* Whatever lies behind the image: an update (update.h), then the disk. sector: as the driver counts them. part: it is one of the system, so a song reads
 * on meanwhile, as above. */
int nand_mapped(uint32_t sector, uint32_t count, void *buf, int part);
/* For updateapp.c alone (nandplace.h): the places of updates that are ours (UPDATE_OURS in update.h), the last ones in front of the disk. nand_places(): the first sector of
 * them, as the driver counts. 0 = nothing can be written there. nand_place(): sector is counted from there on, and all else is as with nand_write(), but that it refuses
 * with a weak battery. */
uint32_t nand_places(void);
int nand_place(uint32_t sector, uint32_t count, const void *buf);

#endif
