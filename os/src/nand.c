/* Built-in storage and the firmware image beside it.
 *
 * The player's own boot program holds the driver for its flash chip, including the table of which
 * block holds what. It has mounted the storage by the time it starts us, and leaves the tables in
 * the 0x200000 memory. start.s copies the read functions out of the way of our stack; here the copy
 * is checked against the one version known, adjusted to its new address, and called. None of it is
 * part of this project, and without it (started over USB, another version) there is no storage.
 *
 * Writing. The flash takes whole pages (16 KB), one after the other, and is emptied in blocks (8 MB). So a
 * changed page goes to the next free one of a log block, tables say where the newest copy of each is, and
 * when a log is full or a new one is needed, it is copied together with the old block into an empty one
 * (merging: up to ten seconds). The tables cannot be changed in one step: they are marked as being changed first.
 * If the power goes away then, the boot program looks at the first two pages of every block at the next start and
 * makes the tables anew. One of those pages that was not finished can make a block look like a bad one, and one
 * good block less may make the whole disk smaller, with everything that lies behind. So, unlike the driver:
 *   - While the tables are marked, nothing is written but tables, and nothing is emptied. New logs, copies and
 *     everything else come first, into blocks the tables call empty, and the marks when all of it is there.
 *   - What a merge has replaced is emptied only when the tables without it are in the flash.
 *   - A copy never looks newer than the log it is made from.
 *   - At every start the blocks the tables call empty are looked at, and emptied if they are not: repair().
 * Every page is complete, with its tables, before the next one begins.
 *
 * Worn blocks. The driver never asks whether the flash took what it was given, and the chip is not to be believed: it says that all is well even of a
 * page that nobody can read. So this file reads everything again at once, and compares: every page, and both ends of a block that was emptied
 * (write_out(), clear_for()). The first time that something is not as it should be, it stops: nothing is written any more until the next start.
 * The save is refused, as if the power had gone away with it, and what was there before can still be read. What is left of it is put in order
 * before the player restarts or is switched off (nand_aside()), or by the next start, in the same way as after a cut, and a block that takes nothing any
 * more is put aside (retire()). It is not marked as bad, as one might expect: that too would be one good block less. If it is one of the blocks with
 * the lists, nothing stops: the list is in memory, and goes to another block at once (put_list()).
 * With a weak battery a good chip refuses things as well. Then no block is put aside, and until the battery is charged the storage is only read.
 *
 * The boot program has a flaw of its own. A log whose pages are all in order becomes the block itself when it is full,
 * and is not copied. If the power goes away when only one page or none is missing, the boot program does that at the
 * next start, but does not note it down anywhere, and 8 MB are gone. So no log gets that far: with eight pages to go it
 * takes the old block's place, and what follows is written into the block (the tail, below). Until then those pages are
 * still in the old block, and are taken from there if nothing follows, or after a cut.
 *
 * More of this, and what the tests do to it: docs/dev/store.md */
#include <string.h>
#include "nand.h"
#include "player.h"
#include "audio.h"
#include "hw.h"
#include "crash.h"
#include "trial.h"
#include "ui.h" /* battery_weak() */

#define FROM  0x113900u
#define COPY  0x205000u /* as in start.s */
#define BYTES 0x2ad0u
#define SCRATCH 0x207b00u /* 1 KB */
#define MOVED (COPY - FROM)
#define NOTES 8 /* at the end: what the driver notes down when a page needs a second try */
#define H(a)  (*(volatile uint16_t *)((a) + MOVED))
#define W(a)  (*(volatile uint32_t *)((a) + MOVED))
#define R8(a)  (*(volatile uint8_t *)(a))
#define R16(a) (*(volatile uint16_t *)(a))
#define R32(a) (*(volatile uint32_t *)(a))

/* the boot program's tables */
#define ZONES     R8(0x203778)
#define PER_PAGE  R8(0x20377c)
#define PER_BLOCK R16(0x203786) /* pages */
#define START     R32(0x203780) /* sector number of the first one the driver translates */
#define BLOCKS    R16(0x20378a) /* of one chip */
#define BOOT      5u /* the first blocks hold the boot program; it never looks at them */
#define IMAGE_BLOCKS R16(0x20377e) /* of both copies */
#define IMAGE_LIST 0x203800u
#define USER_END  R32(0x203628) /* sectors */
#define USER_FROM R32(0x203638) /* bytes */
#define IMAGE     R32(0x20361c) /* bytes: where the firmware image starts */
#define CACHE     R32(0x2036a8) /* the page that is being put together */
#define WAITING   0x203692u     /* what it is: zone, 1 = still to be written, block, page */
#define LIST_THERE(to) ((to) - 0x203000u < 0x1600u) /* one of the driver's lists is read to there */
#define NOTHING   0xffff00ffu
#define IN_PAGE(lba) (((lba) - START) % PER_PAGE) /* lba: one of the driver's */
#define ZONE(z)   (0x203720u + 20 * (z)) /* block and page of its directory, of its logs, ... */
#define LOG_TABLE 0x203688u     /* bit 3: still to be written; which log; where it is */
#define TABLE     ((uint16_t *)0x203a00) /* for each page of the block: where in the log, 0xffff not there. The driver has a pointer to it, as to LOGS and MAP: see adjust() */
#define PART(i)   (0x203790u + 12 * (i)) /* the parts of the map in memory: the same; which; block, page; where */
#define MAP(i)    ((uint16_t *)(0x204000u + 512 * (i)))
#define PARTS(z)  R8(ZONE(z) + 14)
#define LOGS      0x203e00u /* of the zone in memory: 14 times block, its log, last page, age; 40 empty blocks */
#define LOGS_OF   R8(0x203690)  /* that zone, and bit 3 */
#define LAST_BLOCK R16(0x20369a) /* the last one of the image that had to be read from its second copy */

extern uint32_t __stack_bottom[];
#define NEAR __attribute__((no_reorder)) /* the variables that are used most lie in front, where short instructions reach them */
#define PLACE(zone, at) ((uint32_t)(zone) << 28 | (at)) /* at: block and page << 16. 0 = none: that is the boot program */
#define SAME_BLOCK(a, b) !(((a) ^ (b)) & 0xf000ffffu)
#define DOUBT 0x08000000u        /* with a place: the battery was so weak that this says nothing about the block, only about the page */
NEAR static uint8_t ours, bad;       /* ours: the copy is checked and adjusted; bad: what was just read could not be corrected, 2 = and it was the table of a log */
NEAR static uint8_t writing, failed; /* failed: this save is over, and from there on nothing was changed */
NEAR static int8_t closed;           /* what nand_closed() says */
NEAR static uint8_t moving;          /* the next page of a list goes to another block: 1 = its own is as good as others, 2 = and has refused something. See put_list() */
NEAR static uint8_t only;            /* nothing is written: see look_only() */
NEAR static uint32_t worn;           /* what was refused */
NEAR static uint8_t low;             /* ..with a weak battery */
NEAR static uint32_t spot;           /* the last place that was to be changed, or could not be read, or that a table names and that does not exist */
NEAR static uint32_t source;         /* the page that was read last, if it could be, and not only looked at */
NEAR static uint32_t refused;        /* what was refused before the start: until that is put in order, and as long as nothing is written */
NEAR uint32_t nand_sectors;
NEAR static uint32_t base;
static uint32_t weak;                /* a block with a page that cannot be read: to be used again as the last one */
static uint32_t fresh;               /* one that nothing was ever written to, and that is still to say what it is */
static uint8_t spent;                /* too many blocks are worn: from now on it is only read */
static int8_t tells;                 /* what nand_closed() says when it has closed while the player ran: 1, or NAND_IN_VAIN. See stop() */
static uint8_t strange;              /* another system has written the list of this chip, and nobody has looked at what it calls empty: see sign() */
#define PATCHES 4
static struct { uint32_t at; uint16_t is[4]; } patch[PATCHES]; /* logs that belong into a list, and are not there. at: the page of that list, 0 = none. See stray_logs() */
static uint8_t patch_log[PATCHES];   /* at which place of the list */
static uint32_t stale;               /* lists of this chip that another system has written, or the boot program after a cut: behind a page that may be damaged, and nobody can see it. See renew() */
static uint32_t dead;                /* the block that has refused something before this start, if there was nothing wrong with the battery */
static uint32_t places[20];          /* the driver's notes of each chip, as they were when the lists in the flash were right the last time: where those are */
uint8_t nand_writes;
static uint8_t net;                  /* is there one? nand_try() */
struct nand_notes nand_notes __attribute__((section(".bss.notes")));

#define SELDOM __attribute__((section(".more")))
#define ONCE AT_START
#define AGAIN AT_AGAIN
#define THEIRS(at) ((at) + MOVED + 1)
#define read_sectors(l, p, n)  ((int (*)(uint32_t, void *, uint32_t))THEIRS(0x113ac8))(l, p, n)
#define write_sectors(l, p, n) ((int (*)(uint32_t, const void *, uint32_t))THEIRS(0x114004))(l, p, n)
#define write_tables()         ((int (*)(uint32_t))THEIRS(0x114080))(0) /* and the page still in memory */
#define write_page()           ((int (*)(void))THEIRS(0x113ee2))() /* only that */
#define write_table()          ((int (*)(uint32_t))THEIRS(0x115586))(LOG_TABLE) /* of the log in memory */
#define find(request, l)       ((int (*)(uint32_t *, uint32_t))THEIRS(0x113a5e))(request, l) /* zone, block and page of a sector */
#define logs_change(zone)      ((int (*)(uint32_t, uint32_t, uint32_t))THEIRS(0x1159d4))(zone, 0, 1) /* marks them as being changed */
#define in_order(zone, log)    ((int (*)(uint32_t, uint32_t, uint32_t))THEIRS(0x116016))(ZONE(zone) + 15, 2, log) /* needs no table */
#define not_in_order(zone, log) ((int (*)(uint32_t, uint32_t, uint32_t))THEIRS(0x115fee))(ZONE(zone) + 15, 2, log)
#define now_in_order(zone, log) ((int (*)(uint32_t, uint32_t, uint32_t))THEIRS(0x115fc6))(ZONE(zone) + 15, 2, log)
#define least_used()           ((uint32_t (*)(uint32_t))THEIRS(0x1159b4))(LOGS) /* which of the empty blocks */
#define count(p, step, n)      ((int (*)(uint32_t, uint32_t, uint32_t))THEIRS(0x116210))(p, step, n) /* entries that are not 0xffff */
#define load_part(zone, part)  ((uint32_t (*)(uint32_t, uint32_t))THEIRS(0x115914))(zone, part)
#define load_table(zone, log)  ((int (*)(uint32_t, uint32_t))THEIRS(0x11567a))(zone, log)
#define merge_log(zone, log)   ((int (*)(uint32_t, uint32_t, uint32_t, uint32_t))THEIRS(0x114424))(zone, log, LOG_TABLE, 1)
#define done_well()            ((int (*)(void))THEIRS(0x1151e6))() /* waits for the last program or erase */
#define choose(chip)           ((void (*)(uint32_t))THEIRS(0x1150e8))(chip) /* the parts of done_well(). 255 = none */
#define wait()                 ((void (*)(void))THEIRS(0x115e1e))()
#define status()               ((uint32_t (*)(void))THEIRS(0x115122))() /* bit 0: it failed */
#define check_sum(p, n)        ((uint16_t (*)(const void *, uint32_t))THEIRS(0x1160c8))(p, n)
#define part_changes(i)        ((int (*)(uint32_t, uint32_t))THEIRS(0x11579e))(PART(i), 1)
#define write_part(i)          ((int (*)(uint32_t, uint32_t))THEIRS(0x11579e))(PART(i), 0)
#define write_logs(zone)       ((int (*)(uint32_t, uint32_t, uint32_t))THEIRS(0x1159d4))(zone, 0, 0)
#define end_of_log(log, block, times) ((void (*)(uint32_t, uint32_t, uint32_t, uint32_t))THEIRS(0x115b22))(LOGS, log, block, times) /* its block is an empty one */
#define last_page(zone, block) ((uint32_t (*)(uint32_t, uint32_t, uint32_t, uint32_t))THEIRS(0x116232))(zone, block, 0x203770, THEIRS(0x114af6)) /* 0xffff: it is empty */

/* The empty blocks of the zone in memory, and how often each was emptied. OLD: not yet, only not in use any more. */
#define LOGS_MOST 14
#define EMPTY     40
#define empty     ((uint16_t *)LOGS + 64)
#define emptied   ((uint16_t *)LOGS + 64 + EMPTY)
#define OLD       0x8000u
#define NEVER     0x7fffu /* worn: only when there is no other */
#define SPENT     0x7ffeu /* and with it the whole storage: from now on it is only read */
#define SPARE     0x7ffdu /* kept for the driver's lists */
#define DEAD      0xfffcu /* was the block of a list, or was to become it, and has refused something: still to be emptied. With OLD in it; without, and the next start puts it aside */
#define TIRED     0xfffbu /* the same with a weak battery, or only with too many wrong bits: the next start takes it for one like others */
#define TIMES     0xfffu  /* a number of times never reaches those, whatever an unfinished page says; from 0x1001 on the driver would
                           * move its lists to where the boot program does not find them */
#define FEWEST    (LOGS_MOST + 3) /* logs and empty blocks that are not worn: with all logs, the spare and two others */
#define WEAK      0xffeu  /* the last one of those that are not worn */
#define TRIES     4       /* so many worn blocks one after the other */
#define FRONT     (64u + BLOCKS / 256u) /* so many blocks of a zone the boot program searches for its lists */
#define ASIDE     0x7000u /* a worn block says of itself that it is this one of the disk, and its own number more. The boot program keeps
                           * such a one: it counts as good and in use, but as the disk ends long before, it is in no table. It has memory for less than
                           * 0x7f00 of them. Three bits tell it from any block of the disk, if this goes over something else */
#define IS_ASIDE(of) ((of) - 0x800u < 0x7000u)
#define PUT_ASIDE(zone, extra) ((extra)[0] == OF_BLOCK(zone) && IS_ASIDE((extra)[1])) /* in a list the second number is its sum, which may be anything */
#define LIST      3u  /* which of the lists: that of the logs; below it the parts of the map in memory.. */
#define DIRECTORY 4u  /* ..and this one */
#define NOTE(zone, n) ((n) < LIST ? PART(n) + 4 : ZONE(zone) + ((n) == LIST ? 4 : 0)) /* where the driver has noted down its block and last page */
#define THERE     (count(LOGS, 8, 16) + count(LOGS + 128, 2, EMPTY)) /* logs and empty blocks */
#define ENOUGH    26      /* so many of those: with fewer the boot program makes its tables anew, and the disk smaller */

/* The end of a block that was a log until now. next: the first page it still lacks, or 0. It becomes the block while it lacks some more than the last two: when the power
 * goes away while the boot program writes the table of a log, it leaves a page there, and the next start one more. With the last page but one the
 * boot program ends the log, and that goes wrong. */
#define TAIL (PER_BLOCK - 8u)
NEAR static struct {
	uint32_t lba; /* the driver's sector number of the next one */
	uint16_t zone, of, block, old, next; /* of: the number under which the block is known, also while any log is merged */
} tail;
#define OF_BLOCK(zone) (uint16_t)(0x48ff | (zone) << 8) /* the extra bytes of a page of data begin with this, then come its block and page */

/* The driver's functions for one page or block. Those further down took the place of their first four bytes: here
 * those are, and the way to the rest. */
__attribute__((naked, noinline)) static int read_it(const uint32_t *what)
{
	(void)what;
	__asm__("push.w {r4-r10, lr}\n ldr r3, =%c0\n bx r3\n .ltorg" :: "i"(THEIRS(0x114afa)));
}

SELDOM __attribute__((naked, noinline)) static int program_page(uint32_t *what)
{
	(void)what;
	__asm__("push {r4-r6, lr}\n ldr r5, =0x203770\n ldr r3, =%c0\n bx r3\n .ltorg" :: "i"(THEIRS(0x114c48)));
}

SELDOM __attribute__((naked, noinline)) static int erase_block(uint32_t zone, uint32_t block)
{
	(void)zone, (void)block;
	__asm__("push {r4-r7, lr}\n sub sp, #28\n ldr r3, =%c0\n bx r3\n .ltorg" :: "i"(THEIRS(0x11469c)));
}

#define CORRECTED(i) (*(volatile uint8_t *)(0xc015003c + (i))) /* bits in each KB of what was read last, 63 = too many; at -3 how many KB, less one */
#define MANY 24 /* of the 40 that can be corrected: from here on a page is a weak one. Up to 22 are usual right after writing */
#define HARD 32 /* ..and from here on what is in it is saved once more when there is time for it: nand_tidy() */
#define LOST 41
/* The worst KB of what was read last */
static uint32_t corrected(void)
{
	uint32_t most = 0;
	for (uint32_t k = 0; k <= (CORRECTED(-3) & 15u); k++)
		if (CORRECTED(k) > most)
			most = CORRECTED(k);
	return most;
}

/* By the crystal's clock: the controller has another one only inside read_page(). For who wants to know how good a page is */
static int read_slowly(const uint32_t *what) { return read_it(what); }

/* All others read with this, page by page. The boot program leaves the controller with the crystal's clock, 24 MHz. From the PLL the driver can
 * give it the highest one that its table allows for this chip: that is 3.6 times as fast at 96 MHz, and 2.8 times at 144. But a chip may be old, cold or hot.
 * So a page gets one try with that, and it only counts if it is right, and not a weak one. All others are read as always, from the beginning: whoever looks at
 * corrected() afterwards sees MANY or more only if the crystal's clock says so. If that does much better in more than one page of 17, or in eight in a row, the
 * player goes on without the higher clock until the next start. A few bits more or less say nothing: they differ with every reading, and in a block that was written to months ago many pages have
 * about MANY. And a page that is read again and again counts once.
 * What a page says of itself is asked by the crystal's clock at once, as most pages are empty that a start looks at. It goes to SCRATCH.
 * In between the clock is the crystal's: all that belongs to writing goes by it, which has always ended here (went()), and the speed of the processor may
 * change (speed.c). */
#define take_fastest() ((void (*)(void))THEIRS(0x1153f2))()
#define SECOND_TRIES R8(0x20369c) /* 0: none, the driver gives up at once */
static uint8_t shifted; /* the page needed other levels: next_try() */
static uint32_t blamed, faint; /* places: the page for which the clock was blamed last; and one that is to be saved once more, or 1: there was one since the start */
static int read_page(const uint32_t *what)
{
	uint32_t again = REC->again, bits = 0, at = PLACE((uint8_t)what[3], what[2]); /* how many, and above that sixteen for each of them, less one for each good page */
	int fast = what[0] != SCRATCH && again < 0x8000;
	shifted = 0;
	if (fast) {
		uint8_t tries = SECOND_TRIES;
		take_fastest();
		SECOND_TRIES = 0;
		int r = read_it(what);
		SECOND_TRIES = tries;
		STORAGE_CLOCK = BY_CRYSTAL;
		bits = r == 1 ? corrected() : LOST;
		if (bits < MANY) {
			if (again > 0xff)
				REC->again = (uint16_t)(again - 0x100);
			return r;
		}
	}
	int r = read_slowly(what);
	uint32_t now = r == 1 && !shifted ? corrected() : LOST;
	if (now + 8 <= bits && at != blamed) { /* else it is the page, and not the clock */
		blamed = at;
		REC->again = (uint16_t)(again + 0x1001);
	}
	if (r == 1 && now >= HARD && what[0] < 0x200000u && !faint) /* not for the driver itself: a page of the disk */
		faint = at;
	return r;
}

/* Something is not as it should be, and from here on nothing is changed. The first reason stays in the notes, with the last step. While something is only read, that is an error
 * of this one request, and no more: everything else goes on, and a new start would change nothing. If something was to be written, one helps. But if the same place then fails once more for
 * the same reason, it did not: the place and the reason go from start to start (crash.h). */
enum { FORBIDDEN = 1, NOT_EMPTY, LIST_REFUSED, PAGE_REFUSED, UNUSED, UNUSED_TOO, NOT_EMPTIED, NO_TABLE, NO_MARK, DAMAGED, NOT_KEPT, NO_NET, OTHER_PAGE, COPY_GONE };
static void stop(uint8_t why)
{
	failed = 1;
	if (!writing) {
		bad |= 1;
		return;
	}
	if (!nand_notes.why)
		nand_notes.why = why;
	if (!closed) {
		if (REC->fault[2] == spot && REC->fault[3] == why)
			tells = NAND_IN_VAIN;
		REC->fault[2] = spot;
		REC->fault[3] = why;
	}
	closed |= 1;
}

/* A damaged table: the driver would wait there forever, or look for a page that does not exist. After something was refused, what is in memory is wrong
 * anyway, and goes: forget(). */
static void damaged(void)
{
	bad |= 1;
	if (!failed)
		stop(DAMAGED);
}

/* Putting something in order can take seconds, and may be ended by a button: then this is not 0, and the copy is dropped */
int (*nand_hurry)(void);
void (*nand_progress)(uint32_t done, uint32_t all);
NEAR static uint8_t can_wait;
NEAR static uint32_t halfway; /* block, and the page that is not written any more */
SELDOM static int hurried(void) { return can_wait && nand_hurry && nand_hurry(); }

/* In a trial it is asked what a page seems to hold; before a step, if it is to be left out; and after it, if it went well (trial(), far below).
 * Otherwise 0. what: the request for the driver, r: its answer, or that of the chip */
enum { BEGIN, READ, BEFORE, AFTER, END };
static uint32_t (*watch)(int when, const uint32_t *what, uint32_t r);

/* When a page that cannot be read is copied with its block, the copy gets a right sum, and from then on nobody would know. So each sector of it that is lost
 * begins with this, wherever it is copied to and by whom, until it is saved anew: it stays an error. In the file system's table these are clusters that nobody can use, also for the original system. */
/* A version of this system has it, too, and lies in such sectors itself, as a file and when it is installed: so it may never be where one of them begins. Here that is 8 bytes behind 32 * n */
static const struct { uint32_t _before[2], mark[4], _behind[2]; } lost_mark __attribute__((aligned(32))) = { .mark = { 0xcffffff7, 0x3ffffff7, 0x5ffffff7, 0xaffffff7 } };
#define lost_here lost_mark.mark

/* what: all of a page, which was read just now. The driver reads the parts that are lost again, one by one, and in the end the chip knows only of the last of them.
 * So each KB is asked for by itself. That may take two seconds, but only for a page that is copied. */
SELDOM static void mark(const uint32_t *what)
{
	uint32_t at = what[0];
	for (uint32_t s = 0; s < PER_PAGE; s += 2, at += 1024) {
		uint32_t one[4] = { SCRATCH, 0, what[2], (uint8_t)what[3] | s << 8 | 0x20000 };
		wdt_feed();
		if (read_page(one) == 1)
			memcpy((void *)at, (void *)SCRATCH, 1024);
		else
			memcpy(memcpy((uint8_t *)at + 512, lost_here, 16) - 512, lost_here, 16);
	}
}

static int marked(const uint32_t *what)
{
	uint32_t at = what[0];
	for (uint32_t n = (uint8_t)(what[3] >> 16); n--; at += 512)
		if (!memcmp((void *)at, lost_here, 16))
			return 1;
	return 0;
}

static int reading(const uint32_t *what)
{
	if ((uint8_t)what[3] >= ZONES || (uint16_t)what[2] >= BLOCKS) { /* for a chip that does not exist the driver would select none, or several */
		spot = PLACE(what[3], (uint16_t)what[2]);
		damaged();
		return 0;
	}
	if (what[2] >> 16 >= PER_BLOCK) { /* so says a log's table that could not be read */
		bad |= 1;
		return 0;
	}
	int r = read_page(what);
	if (!r && writing && (uint8_t)(what[3] >> 16) == PER_PAGE)
		mark(what);
	return watch ? (int)watch(READ, what, (uint32_t)r) : r;
}

/* What a page, `at`: block and page, says of itself, if `extra` is not 0. 255 = nothing: it is empty, 0 = it cannot be read */
static int says(uint32_t zone, uint32_t at, uint16_t *extra)
{
	uint32_t what[4] = { SCRATCH, (uint32_t)extra, at, zone | 0x20000 };
	return reading(what);
}
#define look(zone, at) says(zone, at, 0)
#define LAST_OF(block) ((block) | (PER_BLOCK - 1u) << 16) /* page */

/* The same with all that is in it */
SELDOM static int whole(uint32_t zone, uint32_t at, uint16_t *extra, uint32_t *page)
{
	uint32_t what[4] = { (uint32_t)page, (uint32_t)extra, at, zone | (uint32_t)PER_PAGE << 16 };
	int r = reading(what);
	if (r == 255) /* what the chip gives for an empty page is not said anywhere */
		memset(page, 0xff, PER_PAGE * 512u);
	return r;
}

/* What is about to be written or emptied */
SELDOM static void note(uint8_t what, uint32_t zone, uint32_t at, const uint16_t *extra, uint32_t caller)
{
	struct nand_step *step = &nand_notes.last;
	spot = PLACE(zone, at);
	if (nand_notes.why)
		return;
	*step = (struct nand_step){ .what = what, .zone = (uint16_t)zone, .block = (uint16_t)at, .page = (uint16_t)(at >> 16), .caller = caller };
	if (extra)
		memcpy(step->extra, extra, sizeof(step->extra));
}

/* The list of a chip. 0 = it cannot be read. What is in memory then is anything, such as the list of another chip: nobody may take it for this one, and
 * whoever writes goes no further, as a wrong list would get a right sum with the next page */
SELDOM __attribute__((noinline)) static int load_logs(uint32_t zone)
{
	uint8_t before = bad;
	int there;
	bad = 0;
	((int (*)(uint32_t))THEIRS(0x115ae6))(zone);
	there = !bad;
	if (!there) {
		LOGS_OF |= 7;
		if (writing)
			stop(DAMAGED);
	}
	bad |= before;
	return there;
}

/* The boot program, both copies of the firmware and the list of their blocks are in the same flash. Whatever else goes wrong: never those. */
SELDOM static int forbidden(uint32_t zone, uint32_t block)
{
	const uint16_t *image = (uint16_t *)IMAGE_LIST;
	int no = !writing || zone >= ZONES || block >= BLOCKS || (!zone && (block < BOOT || block == R16(PART(3) + 4)));
	for (uint32_t i = 0; i < IMAGE_BLOCKS && !zone; i++)
		no |= image[i] == block;
	if (no)
		stop(FORBIDDEN);
	return no;
}

/* Did the chip take it? */
SELDOM static int went(const uint32_t *what)
{
	int r = done_well();
	return watch ? (int)watch(AFTER, what, (uint32_t)r) : r;
}

/* The driver keeps interrupts off while it writes, and the sound needs its turn after each page. */
SELDOM static void breathe(void)
{
	uint32_t off;
	__asm__ volatile("mrs %0, primask\n cpsie i\n isb" : "=r"(off));
	if (off)
		__asm__ volatile("cpsid i");
	wdt_feed();
}

/* The same for something that takes long and only reads. Only the sound has its turn then, as others might want to read the flash. */
SELDOM static void read_on(void)
{
	uint32_t off;
	__asm__ volatile("mrs %0, primask\n cpsie i\n isb" : "=r"(off));
	WD_CTL |= 1;
	audio_pump();
	if (off)
		__asm__ volatile("cpsid i");
}

SELDOM static void refuses(uint32_t zone, uint32_t at)
{
	worn = PLACE(zone, at);
	low |= (uint8_t)battery_weak();
}

/* Empties a block. How often that was done until now, or 0: it does not work any more. */
SELDOM static uint32_t clear_for(uint32_t zone, uint32_t block, uint32_t caller)
{
	uint32_t what[4] = { 0, 0, block, zone }, times;
	note(2, zone, block, 0, caller);
	if (forbidden(zone, block))
		return 0;
	if (watch && (times = watch(BEFORE, what, 0)))
		return times;
	times = (uint32_t)erase_block(zone, block) & TIMES;
	if (went(what) && look(zone, block) == 255 && look(zone, LAST_OF(block)) == 255) {
		breathe();
		return times | !times;
	}
	refuses(zone, block);
	return 0;
}
SELDOM __attribute__((noinline)) static uint32_t clear(uint32_t zone, uint32_t block)
{
	return clear_for(zone, block, (uint32_t)__builtin_return_address(0));
}

static uint32_t sum_on(uint32_t sum, const uint32_t *p, uint32_t words)
{
	while (words--) {
		sum ^= *p++;
		sum = (sum << 13 | sum >> 19) * 5 + 0xe6546b64;
	}
	return sum;
}
static uint32_t sum_of(const uint32_t *page) { return sum_on(0, page, PER_PAGE * 128u); }

/* The last page of a block gets weaker with time if its number can be divided by four, until there is another one behind it: with up to 40 wrong bits, and more. Measured on the chips of a player, which are
 * healthy; no other page was like that, and right after writing it is a good one, too. So nothing that is there to stay ends with such a page: no list, see put_list(), and no log, see rest().
 * The chip keeps two bits in a cell: one that has blocks of 16 pages does not, and is not like that. */
#define WEAK_ENDS (PER_BLOCK > 16)
#define CHANGE (begins < 6 ? 2u : 4u) /* so many pages takes a change of a list */
/* Two pages share their cells, up to six apart, and when the power goes away with one of them the other one may be damaged, now or when it is written. From page 10 on both numbers are even, or both odd. So
 * what happens to an odd page of a list, where nothing counts, never touches one that does. The first pages of a block, where it is not like that, are written in one go, and the last ones not at all. */
static uint8_t begins; /* so many behind the first one: adjust() */
static uint16_t ends;  /* the last one of a list */
/* A page that was written just now has 2 to 4 wrong bits, and never more than 13, if the chip is healthy and it is not one of the weak ones. With more something went wrong there before, and it is written once
 * more, or elsewhere. That only chooses between places. A chip that has seen a lot has more of them everywhere and goes on working, as 40 can be put right: so what the best of its lists has at the start is
 * usual there, see missing(), and when no place is left it rises, see put_list(). Only one that is HARD to read counts as refused */
#define HEALTHY 16u
#define WORST (HARD - 1u - HEALTHY)
static uint8_t usual[4]; /* so many more than that are nothing special in this chip: 0 to WORST */
SELDOM static int poor(uint32_t zone) { return corrected() > HEALTHY + usual[zone]; }

/* The last step of all, and is it there? A page of data comes back to where it was; of the driver's lists only the first KB counts, and what follows
 * them in memory are its variables. The sum is as good as a comparison: there is no memory for the page twice.
 * 0 = no: the chip says so, or something else is there; 1 = yes; 2 = it comes out of the driver's variables, a list or a table, and cannot be read, or not as well as it should */
SELDOM static int write_out(uint32_t *what)
{
	uint16_t there[4];
	const uint32_t *from = (uint32_t *)what[0], *to = (uint32_t *)SCRATCH;
	uint32_t data = !LIST_THERE((uint32_t)from), sum = data ? sum_of(from) : 0;
	if (watch && watch(BEFORE, what, 0))
		return 1;
	program_page(what);
	int good = went(what), r = 1;
	breathe();
	if (good && (!watch || good > 1)) {
		for (int i = data ? 0 : 2; r && i >= 0; i -= 2) { /* one extra word comes with each sector, and there are four */
			uint32_t back[4] = { data ? what[0] : SCRATCH, (uint32_t)(there + i), what[2], (uint8_t)what[3] | (uint32_t)i << 8 | (data ? PER_PAGE : 2u) << 16 };
			r = read_page(back);
		}
		breathe();
		for (uint32_t i = 0; !data && i < 256; i++)
			sum |= from[i] ^ to[i];
		good = !r || (!data && what[2] >> 16 & 3 && poor((uint8_t)what[3])) ? 2 : r == 1 && !memcmp(there, (void *)what[1], 8) && sum == (data ? sum_of(from) : 0);
	}
	if (good == 1 || (good && !data))
		return good;
	refuses((uint8_t)what[3], what[2]);
	return 0;
}

/* Writes a page. 0 = it is not there. What was in `page` is lost then. */
SELDOM __attribute__((noinline)) static int save(uint32_t zone, uint32_t at, uint16_t *extra, uint32_t *page)
{
	uint32_t what[4] = { (uint32_t)page, (uint32_t)extra, at, zone | (uint32_t)PER_PAGE << 16 };
	note(1, zone, at, extra, (uint32_t)__builtin_return_address(0));
	return !forbidden(zone, (uint16_t)at) && write_out(what);
}

/* A page that cannot be read, with nothing after it, in a block that is no log: the power went away while something
 * was written there for the first time. There is nothing in it to be missed. */
static int unfinished(const uint32_t *what)
{
	const uint16_t *logs = (uint16_t *)LOGS;
	uint32_t zone = (uint8_t)what[3];
	if (LIST_THERE(what[0]) || (what[2] >> 16) + 1 >= PER_BLOCK) /* no page after it */
		return 0;
	for (int i = 0; i < LOGS_MOST; i++)
		if ((LOGS_OF & 7) == zone && logs[4 * i + 1] == (uint16_t)what[2])
			return 0;
	return look(zone, what[2] + 0x10000) == 255;
}

/* A piece of the disk that was never written before is only in its log. Its block holds nothing but two marks, which say which piece it is: without them the boot program takes the log for the block itself when
 * it makes its tables anew, and all that is in it stands in other places. If the power goes away with the second mark, nobody else ever finds out.
 * 1 = one of the two is missing, or can hardly be read. A block with any page behind them is not one of these. */
SELDOM static int poor_marks(uint32_t zone, uint32_t block)
{
	uint32_t last = last_page(zone, block);
	if (last > 1 && last < PER_BLOCK)
		return 0;
	for (uint32_t at = 0; at < 2; at++) {
		uint16_t extra[4];
		if (says(zone, block | at << 16, extra) != 1 || extra[0] != OF_BLOCK(zone) || shifted || poor(zone))
			return 1;
	}
	return 0;
}

/* Both marks for this piece of the disk, in a block that holds nothing else. Two, as the first one alone would be a weak page. What is in `page` does not matter */
SELDOM static void put_marks(uint32_t zone, uint32_t block, uint32_t of, uint32_t *page)
{
	uint16_t extra[4] = { OF_BLOCK(zone), (uint16_t)of, 0xf000 }; /* the log's number is one more, and begins with 0 */
	int good = clear(zone, block);
	for (uint32_t at = 0; at < 2 && good; at++, extra[2]++)
		good = save(zone, block | at << 16, extra, page);
	if (!good)
		stop(NO_MARK);
}

/* Before a new log begins, the driver looks at the first page of the old block: if that is empty, it puts a mark there. Empty is also one that was not emptied completely, as neither of
 * the first two pages says that it is one of the disk, and one that has only poor marks: log_page() gives it new ones. */
SELDOM static int first_page(uint32_t zone, uint32_t block, uint16_t *extra)
{
	uint16_t second[4] = { 0 };
	uint32_t what[4] = { SCRATCH, (uint32_t)(extra + 2), block, zone | 0x20200 };
	reading(what); /* two of the extra bytes come with each sector: the last four */
	int r = says(zone, block, extra), next = says(zone, block | 0x10000, second);
	int known = ((r || next != 255) && extra[0] == OF_BLOCK(zone)) || (next == 1 && second[0] == OF_BLOCK(zone));
	if (r == 255 || (known && !poor_marks(zone, block)))
		return r;
	clear(zone, block); /* if that fails, it does not take the mark either */
	return 255;
}

/* One of the lists that the chip cannot read any more, or only now and then, as after a write with a weak battery. The boot program has gone by its sum. So does a system that only reads:
 * else a whole chip could not be read until the player is charged. One that writes has it made anew. */
SELDOM static int sum_is_right(const uint32_t *what)
{
	uint16_t extra[2] = { 0 };
	uint32_t n = what[3] >> 16;
	if (!only || !LIST_THERE(what[0]))
		return 0;
	says((uint8_t)what[3], what[2], extra); /* of the list of logs the driver reads only the first half, and the sum is of both */
	return (extra[0] & 0xff) == 0xff && (extra[0] >> 12) - 9u < 4 && extra[1] == check_sum((void *)SCRATCH, 1024) &&
	       !memcmp((void *)what[0], (void *)SCRATCH, (n > 2 ? 2 : n) * 512);
}

/* Every page the driver reads. what: memory, its eight extra bytes, block and page, zone and the part of the page.
 * 255: it is empty. The driver ignores pages it could not correct. To see only whether a page was written it reads all
 * of it to an address past the end of the memory: the first 1 KB tells as much, and goes to a real one. */
static int page(uint32_t *what)
{
	uint32_t at = what[2];
	if (what[0] == 0x148000) {
		uint8_t *sectors = (uint8_t *)what + 14;
		what[0] = SCRATCH;
		if (*sectors > 2 && what[1])
			return first_page((uint8_t)what[3], (uint16_t)what[2], (uint16_t *)what[1]);
		*sectors = 2;
	}
	if (writing && failed && what[0] == CACHE) /* a copy that nobody wants any more */
		return 1;
	if (tail.next && (uint16_t)at == tail.block && (uint8_t)what[3] == tail.zone && at >> 16 >= tail.next) /* not there yet */
		what[2] = tail.old | (at & 0xffff0000);
	int r = reading(what);
	if (what[1] && what[0] != SCRATCH)
		source = r == 1 ? PLACE((uint8_t)what[3], what[2]) : 0;
	if (LIST_THERE(what[0]) && r == 255) /* the boot program has written it, and does not look whether the chip has taken it */
		r = 0;
	if (what[0] != SCRATCH) {
		uint32_t zone = (uint8_t)what[3];
		for (int i = 0; i < PATCHES; i++)
			if (patch[i].at == PLACE(zone, at))
				memcpy((uint16_t *)what[0] + 4 * patch_log[i], patch[i].is, sizeof(patch[i].is));
		if (r == 1)
			bad |= (uint8_t)marked(what);
		else if (!r) {
			if (unfinished(what))
				r = 255;
			else if (!sum_is_right(what)) {
				bad |= 1;
				spot = PLACE(zone, what[2]);
			}
		}
	}
	what[2] = at;
	return r;
}

/* The table of a log? The boot program writes one in many a start and never looks whether the page was taken, and the driver takes anything for a table.
 * Without a look at it the old contents would pass for the newest. */
static int is_table(int r, const uint16_t *extra, const uint32_t *table)
{
	return r == 1 && extra[0] >> 12 == 13 && extra[1] == check_sum(table, 1024);
}

/* 1 = all of a page can be read. It needs no memory for one, but longer than whole(). Two of the extra bytes come with each sector. */
SELDOM static int entire(uint32_t zone, uint32_t at, uint16_t *extra)
{
	read_on();
	int r = says(zone, at, extra);
	for (uint32_t i = 2; i < PER_PAGE && r == 1; i += 2) {
		uint32_t what[4] = { SCRATCH, i == 2 ? (uint32_t)(extra + 2) : 0, at, zone | i << 8 | 0x20000 };
		r = reading(what);
	}
	return r == 1;
}

/* Is this page of the log a table? Then it is where the driver wants it. */
SELDOM static int older_table(const uint32_t *what, uint32_t page)
{
	uint16_t extra[4] = { 0 };
	uint32_t there[4] = { what[0], (uint32_t)extra, (uint16_t)what[2] | page << 16, (uint8_t)what[3] | 0x20000 };
	read_on();
	return is_table(reading(there), extra, (uint32_t *)what[0]);
}

/* What a log goes by if its last page is no table: another page that is one, and the pages of data behind that. The numbers of both are one too high, 0 = none, and
 * with IN_ORDER each page of data is where it belongs.
 * Finding that out takes a while, and the driver has only one table in memory, so it is kept until something is written. */
static struct { uint32_t last; uint16_t table, end; } instead[4];
static uint8_t instead_next;
#define IN_ORDER 0xffffu

SELDOM static int put_together(const uint32_t *what, uint32_t table, uint32_t end)
{
	uint16_t extra[4], *to = (uint16_t *)what[0];
	memset(to, 0xff, 1024);
	for (uint32_t at = 0; table == IN_ORDER && at < end; at++)
		to[at] = (uint16_t)at;
	if (table && table != IN_ORDER && !older_table(what, table - 1))
		return 0;
	for (uint32_t at = table; at < end; at++) {
		if (!entire((uint8_t)what[3], (uint16_t)what[2] | at << 16, extra)) /* an older one than the table that is lost: that one knew what it was */
			return 0;
		if (extra[0] >> 12 == 4 && (extra[2] & 0xfff) < PER_BLOCK)
			to[extra[2] & 0xfff] = (uint16_t)at;
	}
	return 1;
}

/* All that was in a table is in the pages of the log as well. So if the power went away with it, or the chip did not take it, or it cannot be read any
 * more, it is made again in memory. The pages at the end that cannot be read were never finished, or are the table itself. What counts goes up to the last page of
 * data before them, and a table in between may name one of them. silent: that page has just been asked in vain, and is not asked again: one that can hardly be read says something now and
 * then, and with every other answer it would be another table. 0 = it cannot be made */
SELDOM static int table_again(const uint32_t *what, int ordered, int silent)
{
	uint16_t extra[4];
	uint32_t zone = (uint8_t)what[3], block = (uint16_t)what[2], table = 0, end = (what[2] >> 16) + !silent;
	for (; end; end--) {
		int r = says(zone, block | (end - 1) << 16, extra), data = r == 1 && extra[0] >> 12 == 4;
		if (data && refused != PLACE(zone, block | (end - 1) << 16) && entire(zone, block | (end - 1) << 16, extra))
			break;
		if (data || r != 1)
			table = 0;
		else if (!table && older_table(what, end - 1))
			table = end;
	}
	if (ordered)
		table = IN_ORDER;
	for (uint32_t at = end; at && !table; at--)
		if (older_table(what, at - 1))
			table = at;
	if (!put_together(what, table, end))
		return 0;
	uint32_t same = 0;
	while (same < end && ((uint16_t *)what[0])[same] == same)
		same++;
	if (same == end) /* as when a song is copied: then no page has to be read again for it, and there may be 500 */
		table = IN_ORDER;
	if (!writing) {
		instead[instead_next].last = PLACE(zone, what[2]);
		instead[instead_next].table = (uint16_t)table;
		instead[instead_next].end = (uint16_t)end;
		instead_next = (instead_next + 1) % 4;
	}
	return 1;
}

static int table_page(uint32_t *what)
{
	uint8_t before = bad;
	for (int i = 0; i < 4 && !writing; i++)
		if (instead[i].last == PLACE((uint8_t)what[3], what[2]) && put_together(what, instead[i].table, instead[i].end))
			return 1;
	int r = page(what);
	if (nand_writes != NAND_TRIES && (!is_table(r, (uint16_t *)what[1], (uint32_t *)what[0]) || SAME_BLOCK(refused, PLACE((uint8_t)what[3], what[2]))))
		bad = table_again(what, 0, !r) ? before : 2;
	return r;
}

/* The same for the image: every block of it is there twice, and only the last try counts. Nothing is ever written there,
 * so a page that is hard to read must not take the place of one of the disk: save_faint() */
static int image_page(uint32_t *what)
{
	uint32_t before = faint;
	int r = read_page(what);
	faint = before;
	bad = !r;
	return r;
}

/* A page with too many wrong bits is read again with other levels: Intel's chips up to 7 times, others more, each up to 12 ms. The sound
 * cannot wait for all of that, so it has its turn before each; only the sound, as others might want to read the flash. */
SELDOM static void next_try(uint32_t n, const uint32_t *what)
{
	shifted = 1;
	audio_pump();
	((void (*)(uint32_t, const uint32_t *))THEIRS(0x116344))(n, what);
}

/* There is room for 14 logs in a list, and for two more that nobody uses. In the first of these is a number that comes from all others: which blocks are logs, which are empty, and how often each
 * was emptied. So this system has written it. The boot program leaves it as it is when it notes that a log has got its table. Any other change, by the original system or because the boot program
 * has lost a log, makes it wrong: see was_ours(). One bit of it is turned round until the start has looked at the empty blocks. 0 = it is signed, 1 = and with that bit */
#define SIGN(list) (((list)[57] | (uint32_t)(list)[58] << 16) ^ sign_of(list))
SELDOM static uint32_t sign_of(const uint16_t *list)
{
	uint32_t sum = 0;
	for (uint32_t i = 0; i < 64 + 2 * EMPTY; i++)
		if (i >= 64 || (i < 4 * LOGS_MOST && !(i & 2)))
			sum = (sum ^ list[i]) * 0x01000193u + 1;
	return sum;
}
SELDOM static void sign(uint16_t *list)
{
	uint32_t sum = sign_of(list) ^ strange;
	list[57] = (uint16_t)sum;
	list[58] = (uint16_t)(sum >> 16);
}

#define CALLED_AT (uint32_t)__builtin_return_address(0) - MOVED - 5

/* Does a page of a block that can be read say that it is this one? An empty one that the original system has copied does not know its block. And if the boot program has written a table behind the
 * last page of a log that was in order, and the original system has gone on from there, or the table was the last page, that is a page of the block now */
SELDOM static int says_it(uint32_t zone, const uint16_t *extra, uint32_t of, uint32_t page)
{
	return extra[0] == OF_BLOCK(zone) ? extra[1] == 0xffff || (extra[1] == of && (extra[2] & 0xfff) == page) : extra[0] >> 12 == 13;
}

/* A page for a copy: is it the one that was asked for? That it has no wrong bits does not tell, only what it says of itself. If it says that it is another one, or if nothing has arrived, it is read
 * again, until two answers in a row are the same: then that is what the flash holds, and what everybody reads there. The original system leaves such pages: a table, or pages of any other place,
 * in a log that it goes on calling in order. In a trial each page is read again, as nobody has seen yet what this chip does. In between it is asked for the page beside it, and the first word is
 * changed, so that something has to arrive. 0 = no two answers were the same: the copy is given up */
SELDOM static int the_one(uint32_t zone, uint16_t *extra, uint32_t page, uint32_t *memory)
{
	if (!source || (!trial_on && says_it(zone, extra, tail.of, page) && (extra[0] >> 12 != 13 || (uint16_t)source == tail.old)))
		return 1;
	uint32_t at = source & 0xfffffff, sum = sum_of(memory);
	for (int tries = 0; tries < 4; tries++) {
		uint32_t before = sum;
		look(zone, at ^ 0x10000);
		memory[0]++;
		int r = whole(zone, at, extra, memory);
		sum = sum_of(memory);
		if (r == 1 && sum == before)
			return 1;
	}
	spot = source;
	stop(OTHER_PAGE);
	return 0;
}

/* One page of the driver, if there is nothing yet. As write_out() */
SELDOM static int write_there(uint32_t *what, uint32_t caller)
{
	note(1, (uint8_t)what[3], what[2], (uint16_t *)what[1], caller);
	int there = look((uint8_t)what[3], what[2]);
	nand_notes.last.there = (uint8_t)there;
	if (there == 255)
		return write_out(what);
	stop(NOT_EMPTY); /* the lists are wrong */
	return 1;
}

/* A page of one of the driver's lists in this block, 1 = it is there. What counts is the last page of a block, and only if its number is even: an odd one says that the next one is coming, whatever is in it.
 * And it must not be one that gets weak: the same once more then. If a healthy chip does not keep one, the same goes on behind it, eight pages at most, but not if it still looks empty: the boot program
 * looks for the last page by halving, and may take such a hole for the end. An empty block gets more of them in one go, and the first two tell the boot program what it is: nothing that is written there
 * later can damage those.
 * odd: what such a page says; caller: as in write_there(). -1 = it takes them, but they have too many wrong bits */
SELDOM static int takes(uint32_t zone, uint32_t *what, uint32_t odd, uint32_t caller)
{
	uint32_t page = what[2] >> 16, new = !page, least = new ? begins + odd : page, most = least + 6;
	uint16_t first[4];
	for (;; page++, what[2] += 0x10000) {
		int r = write_there(what, caller);
		if (failed)
			return 1;
		if (!r && ((new && page < 2) || look(zone, what[2]) == 255))
			return 0;
		if (page < least || (page ^ odd) & 1)
			continue;
		if (odd || (r == 1 && (page & 3 || !WEAK_ENDS)))
			break;
		if (page >= most || page + 2 >= PER_BLOCK)
			return r && corrected() < HARD ? -1 : 0;
	}
	for (uint32_t at = 2; new && at--;) {
		if (says(zone, (uint16_t)what[2] | at << 16, first) != 1 || first[0] != *(uint16_t *)what[1] || corrected() >= HARD)
			return 0;
		if (poor(zone))
			return -1;
	}
	return 1;
}

/* Does the boot program take this list (n: as in renew()) if it is in that block? A directory that names block 0 for a part of the map it does not, and for the other lists it looks only in the front. Else it makes
 * all tables of the chip anew with every start */
#define TAKES_IT(n, block) ((n) < LIST ? (block) != 0 : (block) < FRONT)

/* Which of the empty blocks is the one that is furthest in front? At the start the others may hold something that nobody has looked at yet: is_empty(). EMPTY = none */
static int (*really)(uint32_t zone, uint32_t block);
SELDOM static uint32_t in_front(uint32_t zone, uint32_t n)
{
	uint32_t first = EMPTY;
	for (uint32_t i = 0; i < EMPTY; i++)
		if ((emptied[i] <= TIMES || emptied[i] == SPARE) && TAKES_IT(n, empty[i]) && (first == EMPTY || empty[i] < empty[first]) && (!really || really(zone, empty[i])))
			first = i;
	return first;
}

/* All that are left in front have too many wrong bits. So it is like that everywhere in this chip: from now on that is usual there, and the blocks that were given up for it have to do, but not the one with the
 * newest list. some: there is one more of them. 0 = there was none, or with more than that a page cannot be read */
SELDOM static int has_to_do(uint32_t zone, uint32_t newest, int some)
{
	if (usual[zone] >= WORST)
		return 0;
	for (uint32_t i = 0; i < EMPTY; i++)
		if ((emptied[i] | OLD) == TIRED && empty[i] != newest) {
			emptied[i] = clear(zone, empty[i]) ? SPARE : DEAD;
			some = 1;
		}
	if (some)
		usual[zone] = usual[zone] < WORST / 2 ? WORST / 2 : WORST;
	return some;
}

/* The directory of a chip in memory: for each list the block. Whenever a block is emptied, the driver reads something else to there */
#define NAMES 0x203200u
#define NAMES_MOST 36
#define new_name(n) ((int (*)(uint32_t))THEIRS(0x1156c4))(PART(n)) /* writes it, with the block of this part */

/* A page of one of the driver's lists: the directory, a part of the map or the list of logs. If its block does not take it, or is to be given up anyway (moving), all of the list goes to another one. Nothing
 * has to be closed for that, as it is in memory. That is the empty block which is furthest in front, where the boot program looks first: of two that look right it takes the one that it finds first. Only when it
 * is there the old one goes, and the next list finds a place there: that of the logs at once, and one that has refused something, as an older list there may still look right. Any other one when there is
 * a list of logs that calls it empty.
 * With a part of the map the directory changes as well; the list of logs is marked by then, and written by whoever has called this. */
SELDOM static void put_list(uint32_t zone, uint32_t *what, uint32_t caller)
{
	uint16_t *extra = (uint16_t *)what[1], names[NAMES_MOST];
	uint32_t kind = extra[0] >> 12, n = kind == 12 ? LIST : kind == 9 ? DIRECTORY : (what[0] - (uint32_t)MAP(0)) / 512;
	uint32_t odd = what[2] >> 16 & 1, to = NOTE(zone, n), before = worn, newest = (uint16_t)what[2], i;
	int here = !moving, moved = 0, r;
	if (n == DIRECTORY && bad) { /* the driver has just read it */
		stop(DAMAGED);
		return;
	}
	memcpy(names, (void *)NAMES, sizeof(names));
	for (;; here = what[2] >> 16 || clear(zone, what[2])) {
		if (n == LIST)
			sign((uint16_t *)what[0]);
		else if (n == DIRECTORY)
			memcpy(memset((void *)NAMES, 0xff, 1024), names, sizeof(names)); /* one that names block 0 is none to the boot program */
		extra[1] = (uint16_t)(check_sum((void *)what[0], 1024) ^ (odd ? 0xffff : 0));
		if ((r = here ? takes(zone, what, odd, caller) : 0) > 0)
			break;
		int other = (uint16_t)what[2] != newest;
		i = in_front(zone, n);
		if ((i == EMPTY || moved > TRIES) && !watch && !low && has_to_do(zone, newest, r < 0)) {
			moved = 1;
			i = r < 0 && other ? EMPTY : in_front(zone, n);
			if (r < 0 && i == EMPTY && (other || (what[2] >> 16) + 8 < PER_BLOCK)) { /* once more here, and behind the newest list if that is the block */
				what[2] = other ? (uint16_t)what[2] : what[2] + 0x10000;
				continue;
			}
		}
		/* Nothing else in the front: then what another list has just left, and was only full. The very last is the one with the newest list of this kind: if the power goes away now, the boot program makes all
		 * tables from the pieces themselves. With a weak battery that one stays as it is, the next block would not take anything either */
		for (uint32_t k = 0; k < 2 * EMPTY && i == EMPTY; k++)
			if (emptied[k % EMPTY] == (SPARE | OLD) && TAKES_IT(n, empty[k % EMPTY]) && (empty[k % EMPTY] != newest || (k >= EMPTY && !low)))
				i = k % EMPTY;
		if ((watch && !moving) || moved++ > TRIES || i == EMPTY) {
			stop(LIST_REFUSED);
			return;
		}
		uint16_t block = empty[i];
		empty[i] = (uint16_t)what[2];
		emptied[i] = moving == 1 ? SPARE | OLD : low || r < 0 ? TIRED : DEAD;
		moving = 0;
		what[2] = block;
	}
	R32(to) = what[2]; /* the driver has to know where it is now */
	if (failed)
		return;
	if (moved) {
		worn = before;
		if (n < LIST) {
			bad = 0;
			new_name(n);
		}
	}
	for (i = n < LIST || (odd && (n != LIST || !moved)) ? EMPTY : 0; i < EMPTY; i++)
		if ((uint16_t)(emptied[i] - TIRED) < (n == LIST ? 3 : 2)) {
			R32((uint32_t)places + to - ZONE(0)) = what[2]; /* from now on that one counts */
			if (!clear(zone, empty[i])) { /* zeros over its last page, and the list there does not count any more. The next start does the rest: harmless() */
				uint32_t none[2] = { 0xffff0000 }, last = empty[i] | last_page(zone, empty[i]) << 16; /* no zeros as the sum: that would be a list that looks right */
				uint16_t still[4];
				if (last >> 16 < PER_BLOCK)
					save(zone, last, (uint16_t *)none, memset((void *)CACHE, 0, PER_PAGE * 512u));
				if (n >= LIST && empty[i] < (uint16_t)what[2] && !(last >> 16 & 1) && says(zone, last, still) == 1 && still[0] == extra[0]) {
					stop(LIST_REFUSED); /* the next start would find that one first, and nothing that is saved from now on */
					return;
				}
				emptied[i] = low ? TIRED : DEAD;
				worn = before;
			}
			emptied[i] &= (uint16_t)~OLD;
		}
}

/* Every page the driver writes. what: memory, its eight extra bytes, block and page, zone. The driver never asks how it went, so it is told that all is
 * well: what it notes down in memory after a page that was refused is dropped at the end, by forget(). */
SELDOM static int program(uint32_t *what)
{
	uint16_t block = (uint16_t)what[2], page = (uint16_t)(what[2] >> 16), *extra = (uint16_t *)what[1];
	uint32_t at = CALLED_AT, zone = (uint8_t)what[3];
	int merging = at == 0x114250 || at == 0x11440a;
	if (failed)
		return 1;
	note(1, zone, what[2], extra, at);
	if (forbidden(zone, block))
		return 1;
	if (at == 0x113d6a) { /* a mark in a block that nothing was ever written to: only when its log is there, see log_page() */
		fresh = PLACE(zone, block);
		return 1;
	}
	if (at == 0x11440a && page >= TAIL) {
		if (!tail.next) {
			tail.zone = (uint16_t)zone;
			tail.block = block;
			tail.next = page;
		}
		return 1;
	}
	/* What the old page says of itself may be as damaged as the page, and for an empty one the driver forgets the block. The number
	 * that tells a log (one more) from its old block: the driver gives the copy that of the log, and after a cut nobody
	 * knows which is which. With that of the old block, the log is the newer one as long as it is there. */
	if (merging) {
		if (!the_one(zone, extra, page, (uint32_t *)what[0]))
			return 1;
		extra[0] = OF_BLOCK(zone);
		extra[1] = tail.of;
		extra[2] = (uint16_t)((extra[2] & 0xf000) | page);
		if (at == 0x114250 && !page)
			extra[2] -= 0x1000;
		if ((page & 3) != 1 && hurried()) { /* not where the last page would be a weak one */
			halfway = what[2];
			failed = 1;
			return 1;
		}
	}
	int kind = extra[0] >> 12;
	if (bad && kind == 4 && !merging) { /* the rest of the page cannot be read: better no change than a wrong one that looks right */
		if (bad > 1)
			stop(NO_TABLE);
		failed = 1;
		return 1;
	}
	if (kind >= 9 && kind <= 12)
		put_list(zone, what, at);
	else if (!page && !clear(zone, block)) /* now, and not some time before: if the power went away while it was emptied, it looks empty and keeps nothing */
		stop(NOT_EMPTIED);
	else {
		int left = 3, r; /* the table of a log that cannot be read is as good on the next page */
		while ((r = write_there(what, at)) > 1 && !failed && left--)
			what[2] += 0x10000;
		if (r != 1 && !failed && (!r || corrected() >= HARD)) {
			refuses(zone, what[2]);
			stop(PAGE_REFUSED);
		}
	}
	return 1;
}

/* A log's table: here the driver keeps the page number in a register. */
SELDOM __attribute__((naked)) static void program_table(void)
{
	__asm__("push {r3, lr}\n bl %c0\n ldrh r6, [sp, #18]\n pop {r3, pc}" :: "i"(program));
}

SELDOM static int erase(uint32_t zone, uint32_t block)
{
	uint32_t at = CALLED_AT;
	uint16_t times[4] = { 0 }; /* it was emptied; at the end of the extra bytes of a block's first page */
	if (failed || forbidden(zone, block))
		return 0;
	if (at == 0x1145c8)
		tail.old = (uint16_t)block;
	if (at == 0x114264 || at == 0x114596 || at == 0x1145c8) { /* merged: the old block, the log */
		uint32_t what[4] = { 0x148000, (uint32_t)times, block, zone | 0x10300 };
		return (int)(PLACE(zone, block) == weak ? WEAK | OLD : page(what) == 255 ? 1 | OLD : ((times[0] & TIMES) + 1u) | OLD);
	}
	int count = (int)clear_for(zone, block, at);
	if (!count)
		stop(NOT_EMPTIED);
	return count;
}

ONCE static void go(uint32_t at, uint32_t fn, uint32_t how)
{
	uint32_t d = (fn & ~1u) - (at + MOVED + 4);
	uint32_t s = d >> 31, j1 = !((d >> 23 & 1) ^ s), j2 = !((d >> 22 & 1) ^ s);
	H(at) = 0xf000 | s << 10 | (d >> 12 & 0x3ff);
	H(at + 2) = how | j1 << 13 | j2 << 11 | (d >> 1 & 0x7ff);
}

/* 0 = the copy is the version known, and ready to be called */
ONCE static int adjust(void)
{
	static const uint16_t addresses[] START_TABLE = { 0x61f8, 0x63bc, 0x63c0 };
	static const uint16_t other[][2] START_TABLE = {
		{ 0x3cfc, 0xbf00 }, { 0x3cfe, 0xbf00 }, { 0x3ec0, 0xbf00 }, { 0x3ec2, 0xbf00 }, { 0x44c6, 0xbf00 }, { 0x44c8, 0xbf00 }, { 0x451e, 0xbf00 },
		{ 0x4520, 0xbf00 }, { 0x45b0, 0xbf00 }, { 0x45b2, 0xbf00 }, /* marks that come too early: a new log, a page in a log, merging */
		{ 0x44ee, 0x2021 }, { 0x44f0, 0xbf00 }, /* "more than 32 pages in the log": never only a new log from the old one, which looks like it */
		{ 0x5216, 0x4770 }, /* messages */
		{ 0x5b7a, 0xbd70 }, /* a block number that cannot be: go on instead of repeating the message */
		{ 0x4ad0, 0x4691 }, /* a page that stays wrong in one KB, while another one can be read at last with other levels: that does not make it a good one */
		{ 0x5cd6, 0xe004 }, /* on, after damaged() */
	};
	static const struct {
		uint16_t at, how; /* a jump, or a call */
		uint32_t to;
	} ways[] START_TABLE = {
		{ 0x4c44, 0x9000, (uint32_t)program }, { 0x4698, 0x9000, (uint32_t)erase }, { 0x4af6, 0x9000, (uint32_t)page },
		{ 0x563a, 0xd000, (uint32_t)program_table }, { 0x557c, 0xd000, (uint32_t)table_page }, { 0x4768, 0xd000, (uint32_t)image_page },
		{ 0x47ce, 0xd000, (uint32_t)image_page }, { 0x5cd2, 0xd000, (uint32_t)damaged },
	};
	uint32_t sum = 0;
	if (W(FROM) != 0x7a024991)
		return 1;
	for (uint32_t a = FROM; a < FROM + BYTES - NOTES; a += 4)
		sum = (sum << 5 | sum >> 27) ^ W(a);
	if (sum != 0x4080a9f7u)
		return 20;
	if (!PER_PAGE || PER_PAGE > 64 || BLOCKS > 8192) /* a byte for each block has to fit into 16 KB, and something beside it: uses() */
		return 30;
	if (R32(0x203684) != LOGS || R32(LOG_TABLE + 4) != (uint32_t)TABLE || R32(PART(2) + 8) != (uint32_t)MAP(2) || R32(0x2037bc) != IMAGE_LIST)
		return 34;
	for (uint32_t p = 0x203710; p <= 0x203718; p += 4)
		if (R32(p) - FROM >= BYTES)
			return 5;
	for (uint32_t p = 0x203710; p <= 0x203718; p += 4)
		R32(p) += MOVED;
	if (R32(0x203718) == THEIRS(0x116344))
		R32(0x203718) = (uint32_t)next_try;
	R32(0x20370c) = 0; /* a hook into the part that is gone */
	for (int i = 0; i < 3; i++)
		W(0x110000 + addresses[i]) += MOVED;
	for (uint32_t i = 0; i < sizeof(other) / sizeof(other[0]); i++)
		H(0x110000 + other[i][0]) = other[i][1];
	W(0x115d18) = (uint32_t)page;
	for (uint32_t i = 0; i < sizeof(ways) / sizeof(ways[0]); i++)
		go(0x110000 + ways[i].at, ways[i].to, ways[i].how);
	__asm__ volatile("dsb\n isb");
	begins = PER_BLOCK > 32 ? 14 : WEAK_ENDS ? 6 : 2;
	ends = (uint16_t)(PER_BLOCK - (PER_BLOCK > 32 ? 10u : 1u));
	ours = 1;
	return 0;
}

/* A recording comes in pieces of a few KB. Each would take a page of its own, so they wait in memory lent for that until a page
 * is complete, or until what waits is to be kept for sure. */
NEAR static uint8_t *lent;
NEAR static uint32_t next, held; /* where the next piece belongs, and how many sectors before it wait */

SELDOM static void forget(void);
SELDOM static void remember(void);

/* One flash page at a time: interrupts are off inside, and the sound needs its turn. */
int nand_mapped(uint32_t lba, uint32_t count, void *buf, int part)
{
	uint8_t *p = buf;
	if (!nand_sectors)
		return -1;
	while (count) {
		uint32_t n = PER_PAGE - IN_PAGE(lba);
		if (n > count)
			n = count;
		if (part)
			player_fill();
		bad = 0;
		if (read_sectors(lba, p, n) || bad) {
			forget(); /* a part of the map that could not be read would pass for the one that was in its place */
			return -1;
		}
		for (uint32_t s = next - held; s != next; s++) /* what waits is newer */
			if (s - lba < n)
				memcpy(p + (s - lba) * 512, lent + IN_PAGE(s) * 512, 512);
		wdt_feed();
		lba += n;
		p += n * 512;
		count -= n;
	}
	return 0;
}

int nand_read(uint32_t lba, uint32_t count, void *buf)
{
	return lba >= nand_sectors || count > nand_sectors - lba ? -1 : nand_mapped(base + lba, count, buf, 0);
}

/* Every block of the image is there twice, and a page that needs all tries for both may take so long that a song has nothing left to
 * play. So it reads on before each: nobody is in the middle of a file when he needs a part of the system. */
int nand_system(uint32_t sector, uint32_t count, void *buf)
{
	uint8_t *p = buf;
	if (!ours || IMAGE & 511)
		return -1;
	sector += IMAGE >> 9;
	while (count) {
		uint32_t n = PER_PAGE - sector % PER_PAGE;
		if (n > count)
			n = count;
		player_fill();
		bad = 1;
		LAST_BLOCK = 0; /* for the first one, 0xffff, the driver calls a part of itself that is gone */
		((int (*)(uint32_t, void *, uint32_t, uint32_t))(0x11485e + MOVED + 1))(sector, p, n, 0);
		if (bad)
			return -1;
		wdt_feed();
		sector += n;
		p += n * 512;
		count -= n;
	}
	return 0;
}

/* Looks at the blocks put aside in the zone in memory. */
ONCE static void how_worn(void)
{
	int good = THERE;
	for (int i = 0; i < EMPTY; i++)
		if (empty[i] != 0xffff && !(emptied[i] & OLD) && emptied[i] > TIMES && emptied[i] != SPARE) {
			good--;
			spent |= emptied[i] == SPENT;
		}
	spent |= good < FEWEST;
}

/* When the boot program makes its tables anew it counts the good blocks: how large would the disk be without this one? 1 = as large
 * as it is. */
ONCE static int enough_without(uint32_t zone, uint32_t block)
{
	uint32_t good = 0, size;
	for (uint32_t at = 0; at < BLOCKS; at++) {
		uint16_t first[4] = { 0xff }, second[4] = { 0xff };
		says(zone, at, first);
		says(zone, at | 0x10000, second);
		good += at != block && (first[0] & second[0] & 0xff) == 0xff;
		wdt_feed();
	}
	size = (good - good / 256 - 29) & ~15u;
	if (!zone)
		size = (size - R8(0x203618) - IMAGE_BLOCKS) & ~15u;
	return size >= R16(ZONE(zone) + 12);
}

/* The lists wear out like everything else. For a new block the boot program takes the first empty one, or if that is not in the
 * front, it moves the first block with data out of there: that may be the very one that was put aside. So one stays empty.
 * 1 = there is one, 2 = since now, and the list in the flash does not say so yet */
ONCE static int keep_spare(void)
{
	int found = EMPTY;
	for (int i = 0, one = 0; i < EMPTY; i++) /* what a list has left behind is one, too: see put_list() */
		if (emptied[i] == SPARE && (one || empty[i] >= FRONT))
			emptied[i] = WEAK;
		else
			one |= emptied[i] == SPARE;
	for (int i = 0; i < EMPTY; i++) {
		if (emptied[i] == SPARE)
			return 1;
		if (empty[i] < FRONT && emptied[i] < (found < EMPTY ? emptied[found] : SPARE))
			found = i;
	}
	if (found == EMPTY)
		return 0;
	emptied[found] = SPARE;
	return 2;
}

/* What the tries before this one have put aside: the list in the flash does not say so yet, and all else is taken from there again (repair()) */
static uint32_t gone[TRIES] __attribute__((section(".start.data"))) = { 0 };
ONCE static int still_gone(uint32_t zone)
{
	int some = 0;
	for (int k = 0; k < TRIES && gone[k]; k++)
		for (int i = 0; i < EMPTY; i++)
			if (SAME_BLOCK(gone[k], PLACE(zone, empty[i]))) {
				emptied[i] = (uint16_t)(gone[k] >> 16 & 1 ? SPENT : NEVER);
				some = 1;
			}
	return some;
}

/* Whatever is in this block: from now on it is none of the disk, and none of the lists. When the boot program makes its tables anew it goes by the extra bytes
 * of the first two pages, as they come, also if the pages cannot be read. What was in there before would count again, and of two that hold the same piece it may take the old one.
 * So the block is emptied, and says that it was put aside (ASIDE). If it does not get empty, or does not keep these few bytes, or has to be out of the way of the lists (bad_one), it is marked
 * as bad: only if the disk stays as large as it is. Else a block that stays full gets its first page once more. A bit that was the same before stays then, any other one may come out either
 * way: so nothing changes but a few high bits, which are 0 in the number of every piece, and it can only become this very piece or none. A list is left alone, it could become another one.
 * One that gets empty but keeps nothing stays empty: half a page could look like a bad block. 1 = nothing in it counts any more */
ONCE static int harmless(uint32_t zone, uint32_t block, int bad_one, uint32_t *page)
{
	int enough = 2; /* nobody knows: that takes seconds */
	for (int tries = 0; tries < 3 * TRIES; tries++) {
		uint16_t extra[4] = { OF_BLOCK(zone), (uint16_t)(ASIDE + block), 0, NEVER };
		int full = !clear(zone, block), mark = full || bad_one || tries >= TRIES;
		if (low)
			break;
		if (mark && enough > 1)
			enough = enough_without(zone, block);
		mark &= enough;
		if (mark)
			extra[0] = 0;
		else if (full && says(zone, block, extra) != 255) {
			if (extra[0] != OF_BLOCK(zone))
				break;
			if (!IS_ASIDE(extra[1]))
				extra[1] |= tries & 1 ? 0x1000 : 0x6800; /* not ASIDE: no two of them may say the same */
		}
		save(zone, block, extra, page); /* it may say no and still know what it is */
		extra[0] = 0xffff;
		says(zone, block, extra);
		if (mark ? (uint8_t)extra[0] != 0xff : PUT_ASIDE(zone, extra))
			return 1;
	}
	return !low && clear(zone, block);
}

/* Puts the worn block aside. It stays in the list of the empty ones, as the last to be used. If it takes nothing at all, what is in it may come back one day, and the storage is not
 * written any more: then the boot program neither looks into the blocks nor counts them. With a weak battery it may be as good as any other, and is at most emptied.
 * 1 = the list of the empty ones has changed, in memory. worn: a block with a list that has refused something meanwhile */
ONCE static int retire(uint32_t *page)
{
	uint32_t zone = worn >> 28, block = (uint16_t)worn, mine = EMPTY;
	for (uint32_t i = 0; (LOGS_OF & 7) == zone && i < EMPTY; i++)
		if (empty[i] == block)
			mine = i;
	worn = 0;
	if (low || mine == EMPTY || forbidden(zone, block)) /* in use: what has been refused there is found, and copied, before it is one of these */
		return 0;
	int lost_for_good = !harmless(zone, block, 0, page);
	worn = 0;
	if (low)
		return 0;
	emptied[mine] = lost_for_good ? SPENT : NEVER;
	for (int k = 0; k < TRIES; k++)
		if (!gone[k]) {
			gone[k] = PLACE(zone, block | (uint32_t)lost_for_good << 16);
			break;
		}
	return 1;
}

/* One of the lists needs another block: the old one has refused something, or it cannot be read. At the next start the boot program makes all of them anew,
 * each in the block that says of itself that it holds this one, be it right or wrong. If there is none it takes the first empty one: that could be the old
 * block again, and if that takes nothing any more, for ever. So another block says that it holds this list, with a wrong sum.
 * is: what the list says of itself, see not_there(). aside: the chip has refused something there; else the power may have gone away with it, and the
 * block becomes an empty one like others. If there is no empty block in the front, the boot program moves the first one with data out of there, and that could
 * be the one put aside: so then it is better marked as bad.
 * worn: another list that has refused its page meanwhile. It needs a new block as well */
ONCE static int no_list(uint32_t zone, uint32_t at, uint16_t *extra, uint32_t *page)
{
	memset(page, 0xff, 1024);
	sign((uint16_t *)page);
	extra[1] = (uint16_t)~check_sum(page, 1024); /* wrong */
	return save(zone, at, extra, page);
}
ONCE static void replace(uint32_t zone, uint32_t block, uint32_t is, int aside, uint32_t *page)
{
	uint16_t extra[4];
	uint32_t other = 0, part = FRONT;
	int found = 0;
	/* One page more that is wrong is enough, and no list counts any more. If its block is full, that page is the first one of the block again: each list keeps
	 * its own. The map has to go as well: the blocks that it names are not empty for the boot program, also if nothing was ever written to them. */
	for (uint32_t at = 0; at < FRONT; at++) {
		uint32_t last = at;
		if (at == block || says(zone, at, extra) != 1 || (at != R16(ZONE(zone)) && extra[0] >> 12 != 11))
			continue;
		do
			last += 0x10000;
		while (last >> 16 < PER_BLOCK && look(zone, last) != 255);
		if ((last >> 16 >= PER_BLOCK && !clear(zone, last = at)) || !no_list(zone, last, extra, page)) {
			other = worn;
			if (at != R16(ZONE(zone)))
				part = at;
		}
	}
	/* A part of the map that has refused that still counts if the power goes away now, and it may name the very block that this list gets, as nothing was ever written to that one */
	if (part < FRONT && !low)
		harmless(zone, part, 0, page);
	extra[3] = 0;
	/* The boot program goes on behind that page, never looks whether the chip has taken it, and waits for ever if not. So the block has to show first that it takes more
	 * than one: it may have refused one before, and the power went away before that was noted. Up to an even number, as an odd one says that the next one is coming. */
	for (uint32_t at = 0; at < FRONT && !found; at++)
		if (at != block && look(zone, at) == 255 && clear(zone, at)) { /* one whose emptying the power broke off looks empty, and keeps nothing */
			extra[0] = (uint16_t)(0xff | (is | zone) << 8);
			extra[2] = (uint16_t)(is >> 16);
			for (uint32_t last = 0; last < 3 && (found = no_list(zone, at | last << 16, extra, page)); last++)
				;
			if (!found) /* half a page could look like a bad block, and an empty one like a good one */
				harmless(zone, at, 1, page);
		}
	R16(PART(3) + 4) = 0xffff; /* the block with the list of the image is forbidden else */
	if (!low && (!found || aside || !clear(zone, block)))
		harmless(zone, block, !found, page);
	worn = low ? 0 : other; /* a weak battery says nothing about the block */
}

/* What the driver has in memory is not to be relied on: it takes everything from the flash again, as it was when the lists were right the last time.
 * If they have been marked since, the map cannot be read; but nothing wrong is read. */
SELDOM static void read_anew(void) /* the lists, whatever of them is in memory now: also what could not be read counts as read there */
{
	LOGS_OF = (LOGS_OF | 7) & ~8;
	R8(LOG_TABLE) &= ~8;
	R8(LOG_TABLE + 1) = 0xff;
	R32(WAITING) = NOTHING;
	for (int i = 0; i < 3; i++) {
		R8(PART(i)) &= ~8;
		R8(PART(i) + 1) = 0xff;
	}
}
SELDOM static void forget(void)
{
	memcpy((void *)ZONE(0), places, sizeof(places));
	read_anew();
}

/* The page that is being put together is on the stack, the only free memory of that size in reach of the flash. Below
 * it there has to be enough for the driver and an interrupt. */
#define ROOM_FOR(page) ((uint32_t)(page) > (uint32_t)__stack_bottom + 2000) /* for one of 16 KB: with larger ones nothing is written, see mounted() */

/* Everything that writes begins and ends with these. */
SELDOM static void begin(uint32_t *page)
{
	if (watch)
		watch(BEGIN, 0, 0);
	CACHE = (uint32_t)page;
	only = 0;
	writing = 1;
	failed = 0;
	memset(instead, 0, sizeof(instead));
}

/* 0 = all of it was written */
SELDOM static int end(void)
{
	int r = failed ? -1 : 0;
	writing = 0;
	if (failed)
		forget();
	if (watch)
		watch(END, 0, 0);
	return r;
}

/* The lists in the flash are right: from here on what they name counts */
SELDOM static void remember(void)
{
	if (!failed)
		memcpy(places, (void *)ZONE(0), sizeof(places));
}

/* The driver empties a block of its lists when it is full, and goes on there. Meanwhile no list is valid, and if the power goes away with one of the first two pages, the block may look bad. So
 * before that the list moves. So does one that has only its first pages, or is stale, or has refused something, or is behind the front, where the boot program does not find it, or a part of the map in block 0; it
 * makes all tables anew with every start then. Only as long as nothing has changed: a list and the map that do not belong together are worse than none. For a part of the map the list of logs is marked, as the directory changes with it.
 * n: a part of the map in memory, LIST or DIRECTORY; least: there has to be room for so many changes. A merge has two, the end of a tail one, and the start after a cut, which comes to this only when it has
 * emptied what is to be emptied, one more. */
SELDOM static void settle(uint32_t zone);
SELDOM static void write_lists(uint32_t zone);
#define STALE(n) (1u << ((n) < LIST ? R8(PART(n) + 1) & 31 : 27 + (n)))
SELDOM static void renew(uint32_t zone, uint32_t n, uint32_t least)
{
	uint32_t to = NOTE(zone, n), at = R32(to), page = at >> 16, its = STALE(n), i;
	int refused_it = SAME_BLOCK(dead, PLACE(zone, at));
	if (failed || !(refused_it || !TAKES_IT(n, (uint16_t)at) || page < begins || page + least * CHANGE > ends || stale & its) || (i = in_front(zone, n)) == EMPTY || (!refused_it && empty[i] >= FRONT))
		return;
	if (n < LIST)
		logs_change(zone);
	moving = (uint8_t)(1 + refused_it);
	if (n == DIRECTORY) {
		bad = 0;
		new_name(load_part(zone, 0)); /* as it is */
	} else {
		R16(to + 2) = 0xffff; /* the next page is an even one then */
		if (n == LIST)
			write_logs(zone);
		else
			write_part(n);
	}
	moving = 0;
	if (n != LIST) {
		write_lists(zone);
		settle(zone);
	} else
		remember();
	if (!failed)
		stale &= ~its;
}

/* Before the map is changed in this part of it: room in the lists. The one for the logs comes first, as the part takes two pages of it. least: as in renew(). 1 = go on */
SELDOM static int room_for(uint32_t zone, uint32_t part, uint32_t least)
{
	renew(zone, LIST, 5);
	renew(zone, DIRECTORY, 2); /* it changes when a part moves. At the end of its block the driver would empty that of the part */
	renew(zone, part, least);
	return !failed;
}

/* All tables that have changed, and the list of logs */
SELDOM static void write_lists(uint32_t zone)
{
	logs_change(zone);
	write_tables();
	remember();
}

/* The same, with the part of the map that this piece of the disk is in. The list of logs is marked first: if its block does not take that, nothing has changed yet */
SELDOM static __attribute__((noinline)) void write_map(uint32_t zone, uint32_t of)
{
	uint32_t part = load_part(zone, of >> 8);
	logs_change(zone);
	part_changes(part);
	write_lists(zone);
}

#define NO_BLOCK 0xfffeu /* stands for an empty one: see after_anew() */
/* Where the map says which block has this piece of the disk */
ONCE static __attribute__((noinline)) uint16_t *in_map(uint32_t zone, uint32_t of) { return MAP(load_part(zone, of >> 8)) + (of & 255); }
/* What the last page of a block says of itself, as look() */
ONCE static __attribute__((noinline)) int look_last(uint32_t zone, uint32_t block, uint16_t *extra) { return says(zone, LAST_OF(block), extra); }

ONCE static int is_used(uint8_t *used, uint32_t block)
{
	return block < BLOCKS && used[block]++ ? 2 : 0;
}

ONCE static int uses(uint32_t zone, uint8_t *used) /* in how many tables is each block of this chip? 1 = the list of the empty ones was wrong, 2 = one is in two others, 4 = one does not exist */
{
	const uint16_t *logs = (uint16_t *)LOGS, *image = (uint16_t *)IMAGE_LIST;
	int news = 0;
	memset(used, 0, BLOCKS);
	is_used(used, R16(ZONE(zone)));
	is_used(used, R16(ZONE(zone) + 4));
	if (!zone) {
		memset(used, 1, BOOT);
		is_used(used, R16(PART(3) + 4));
		for (uint32_t i = 0; i < IMAGE_BLOCKS; i++) /* one of them may be there twice */
			if (image[i] < BLOCKS)
				used[image[i]] = 1;
	}
	for (uint32_t i = 0; i < LOGS_MOST; i++)
		if (logs[4 * i] != 0xffff)
			news |= logs[4 * i + 1] >= BLOCKS ? 4 : is_used(used, logs[4 * i + 1]);
	for (uint32_t n = 0; n < PARTS(zone) * 256u; n++) {
		uint32_t at = load_part(zone, n >> 8), block = MAP(at)[n & 255];
		if (!(n & 255))
			news |= is_used(used, R16(PART(at) + 4));
		news |= block < BLOCKS ? is_used(used, block) : block != 0xffff || n < R16(ZONE(zone) + 12) ? 4 : 0; /* behind the end of the disk there is none */
	}
	for (uint32_t i = 0; i < EMPTY; i++)
		if (is_used(used, empty[i])) {
			used[empty[i]]--;
			empty[i] = emptied[i] = 0xffff;
			news |= 1;
		}
	return news;
}

/* Which piece of the disk a block says it holds: by its first page, or by the second if that one cannot be read */
#define NO_PIECE 0xffffu
ONCE static uint32_t piece_of(uint32_t zone, uint32_t block, uint16_t *extra)
{
	wdt_feed(); /* whoever asks goes over all blocks */
	return (says(zone, block, extra) == 1 || says(zone, block | 0x10000, extra) == 1) && extra[0] == OF_BLOCK(zone) ? extra[1] : NO_PIECE;
}

/* The number of the log that this piece of the disk has, or LOGS_MOST, and in which block that is, or NO_BLOCK */
ONCE static uint32_t log_of(const uint16_t *logs, uint32_t of, uint32_t *block)
{
	uint32_t i = 0;
	while (i < LOGS_MOST && logs[4 * i] != of)
		i++;
	*block = i < LOGS_MOST ? logs[4 * i + 1] : NO_BLOCK;
	return i;
}

/* Of the blocks in no table that say this piece of the disk, the one that the original system had last: it can lose a second one before anybody notices, and then an older page of the
 * list still says which one was the last. If none does, it is the first one, or BLOCKS */
ONCE static uint32_t lost_one(uint32_t zone, uint32_t of, const uint8_t *used)
{
	uint16_t extra[4];
	uint32_t block;
	for (uint32_t at = R32(ZONE(zone) + 4) + 0x10000; at >> 16;) {
		at -= 0x10000;
		wdt_feed();
		if (says(zone, at, extra) != 1 || extra[0] >> 12 != 12)
			continue;
		log_of((uint16_t *)SCRATCH, of, &block);
		if (block < BLOCKS && !used[block] && piece_of(zone, block, extra) == of)
			return block;
	}
	for (block = 0; block < BLOCKS && (used[block] || piece_of(zone, block, extra) != of);)
		block++;
	return block;
}

ONCE static int was_ours(uint32_t zone);

/* The other half of what a page says of itself: its number in the block, and above that the count */
ONCE static uint32_t its_number(uint32_t zone, uint32_t at)
{
	uint16_t extra[2] = { 0xffff };
	uint32_t what[4] = { SCRATCH, (uint32_t)extra, at, zone | 0x20200 };
	reading(what);
	return extra[0];
}

/* A log that is in no table any more. When the boot program ends one at the start, it empties the old block, but the map in the flash goes on naming that one, and
 * nothing names the new one (docs/dev/store.md). So a block in no table is one of those if the map names a block for its piece of the disk that has nothing in
 * it, but for a mark; or if that one cannot be read, as it did not get empty; or if it is there for something else as well, as the emptied one was taken for that.
 * But if the original system has gone on, and the map names a block that has this piece, that is what everybody has read since, and what is new is in there. The same with one that has another
 * log. The count does not tell, as it began anew with the emptied block. extra: gets what its first page says
 * ours: only this system has written there. The boot program loses a log of that when it makes its tables anew and the second page of it is one the power went away with, as it takes the block for a
 * bad one: its own half table, for example. Then the count tells, as a log is newer by one than its block. That may have all of its pages */
ONCE static int is_stray(uint32_t zone, uint32_t block, const uint8_t *used, uint16_t *extra, int ours)
{
	uint16_t other[4];
	uint32_t of = piece_of(zone, block, extra), old, log, is, r;
	if (of >> 8 >= PARTS(zone))
		return 0;
	old = *in_map(zone, of);
	log_of((uint16_t *)LOGS, of, &log);
	if (old >= BLOCKS || log != NO_BLOCK)
		return 0;
	is = piece_of(zone, old, other);
	if (is != of && (is != NO_PIECE || used[old] > 1))
		return used[old] > 1;
	if (ours && is == of)
		return (uint16_t)(its_number(zone, block) - its_number(zone, old)) >> 12 == 1;
	if (!(r = (uint32_t)look(zone, old | 0x10000))) /* the power went away with it */
		r = (uint32_t)look(zone, old | 0x20000);
	return r != 1 && look_last(zone, old, 0) != 1 && lost_one(zone, of, used) == block;
}

/* Another block for this number of the map: the i-th of the empty ones, which that one takes the place of. The part of the map is still to be marked. */
ONCE static void exchange(uint32_t zone, uint32_t number, uint32_t i, uint32_t times)
{
	uint16_t *map = in_map(zone, number), block = *map;
	*map = empty[i];
	empty[i] = block;
	emptied[i] = (uint16_t)times;
}

/* They are logs, but in memory alone: as many as fit into patch. The first list that is written after that has them */
ONCE static void stray_logs(uint32_t zone, uint32_t *page)
{
	uint16_t extra[4], *mine = (uint16_t *)LOGS;
	uint32_t log = 0, n = 0;
	int ours = was_ours(zone);
	bad = 0;
	uses(zone, (uint8_t *)page);
	for (uint32_t block = 0; block < BLOCKS && !bad; block++) { /* without the whole map nobody knows what is a stray */
		if (((uint8_t *)page)[block] || !is_stray(zone, block, (uint8_t *)page, extra, ours) || bad)
			continue;
		for (; log < LOGS_MOST && *mine != 0xffff; mine += 4)
			log++;
		while (n < PATCHES && patch[n].at)
			n++;
		if (log == LOGS_MOST || n == PATCHES)
			break;
		mine[0] = extra[1];
		mine[1] = (uint16_t)block;
		mine[3] = 0;
		mine[2] = (uint16_t)last_page(zone, block);
		not_in_order(zone, log);
		uint32_t good = 0;
		while (good < PER_BLOCK && says(zone, block | good << 16, extra) == 1 && extra[0] >> 12 == 4 && (its_number(zone, block | good << 16) & 0xfff) == good)
			good++;
		if (good > mine[2] || (good == mine[2] && (look(zone, block | good << 16) != 1 || extra[0] >> 12 == 13))) { /* all of them, but for its table or an unfinished one */
			mine[2] = (uint16_t)(good - 1);
			now_in_order(zone, log);
		}
		patch[n].at = PLACE(zone, R32(ZONE(zone) + 4));
		patch_log[n] = (uint8_t)log;
		memcpy(patch[n].is, mine, sizeof(patch[n].is));
		wdt_feed();
	}
	LOGS_OF |= 7; /* from now on it is always read with these */
	for (int i = 0; i < 3 && bad; i++) /* a part of the map that could not be read is in memory all the same, with what was there before */
		R8(PART(i) + 1) = 0xff;
}

/* What is each block there for? It has to be in one table, and only in one. When the boot program makes its tables anew it writes the map before it marks
 * the old list of logs as wrong. If the power goes away in between, for the second time, the two do not belong together: a block of the map may be among the
 * empty ones as well, and others are in no table. And it forgets some each time: those in the front that it kept for lists which it then found.
 * A block in no table must not keep what is in it: when the tables are made anew it would count again, and an older one can win. What another system has lost there is not
 * touched: see in_doubt(). Nor is a log of our own that the boot program has lost: that is in the list again by now.
 * The list has room for 40 and no more: each log's block comes back to it, and the driver does not look whether there is a place.
 * 1 = the list has changed */
ONCE static int account(uint32_t zone, uint32_t *page)
{
	uint8_t *used = (uint8_t *)page;
	uint32_t slot = 0;
	uint16_t first[4], second[4];
	int news = uses(zone, used) & 1;
	for (uint32_t block = 0; block < BLOCKS && !failed; block++) {
		if (used[block])
			continue;
		int hopeless = 0, one = says(zone, block, first), two = says(zone, block | 0x10000, second), r = one & two;
		wdt_feed();
		/* What was in use before is not bad, even if it looks like it, as when the power went away with its second page: the first one knows better. But
		 * not one that was put aside, and never that of the kind 10, the list of the image's blocks. And one can be as good as empty. In a part of the map
		 * the bit that tells data from the image is only there if it is the last part. If the boot program has needed the place of one that was put aside, for a list, it
		 * has copied it like any other: a block that says so of another one than itself is as good as new. And if neither of the two can be read the power went away while it was emptied. */
		uint32_t what = first[0] >> 12 == 11 ? first[0] | 0x800u : first[0];
		int was_used = (what & 0xfff) == (OF_BLOCK(zone) & 0xfff) && 0x3a10 >> (what >> 12) & 1 && (!PUT_ASIDE(zone, first) || (first[1] - ASIDE < FRONT && first[1] - ASIDE != block));
		while (slot < EMPTY && empty[slot] < NO_BLOCK)
			slot++;
		int torn = !one && !two && (uint8_t)first[0] == 0xff;
		if ((r != 255 || look_last(zone, block, 0) != 255) && (was_used || torn || (first[0] == 0xffff && (second[0] & 0xff) == 0xff))) {
			if (!torn && is_stray(zone, block, used, second, 1)) { /* one more than there is room for: see stray_logs() */
				failed = 1;
				break;
			}
			r = clear(zone, block) ? 255 : 0;
			if (!r) {
				hopeless = !harmless(zone, block, 0, page) && !low;
				uses(zone, used); /* that was in the same memory */
			}
		}
		spent |= (uint8_t)hopeless; /* what is in it may come back one day, as in retire() */
		if ((r != 255 && !hopeless) || slot == EMPTY || (empty[slot] != NO_BLOCK && THERE >= EMPTY))
			continue;
		empty[slot] = (uint16_t)block;
		emptied[slot] = hopeless ? SPENT : TIMES - 1; /* the others first: the list in the flash does not name it yet */
		news = 1;
	}
	return news;
}

/* After the boot program has made its tables anew: with too few empty blocks in its list it would make them anew again at every start. So something else stands for them. */
ONCE static void after_anew(void)
{
	for (int i = 0; i < EMPTY && THERE < ENOUGH; i++)
		if (empty[i] == 0xffff) {
			empty[i] = NO_BLOCK;
			emptied[i] = NEVER;
		}
}

/* Empties what merges have replaced. That needs tables in the flash that are valid and call these blocks empty: they are written before. But the next
 * marks come only after it. The boot program looks for a block that is one newer than another one with the same number and has its last page, and
 * merges those two while it makes its tables anew, when it does not know yet where to write that down: it would write to any page. With a log
 * that has become the block it is like that from its last page on until the old one is empty. 1 = there were some, and the lists have changed */
SELDOM static int sweep(uint32_t zone)
{
	int some = 0;
	for (int i = 0; i < EMPTY && !failed; i++) {
		if (empty[i] == 0xffff || !(emptied[i] & OLD) || (tail.next && empty[i] == tail.old))
			continue;
		if (!clear(zone, empty[i])) {
			stop(NOT_EMPTIED);
			break;
		}
		emptied[i] &= (uint16_t)~OLD; /* that this is one time more was already counted */
		some = 1;
	}
	return some;
}

SELDOM static void settle(uint32_t zone)
{
	if (sweep(zone) && !failed)
		write_lists(zone);
}

SELDOM static uint32_t sector_of(uint32_t zone, uint32_t block, uint32_t page)
{
	uint32_t sector = START;
	while (zone--)
		sector += R32(ZONE(zone) + 8);
	return sector + (block * PER_BLOCK + page) * PER_PAGE;
}

/* The table of a log, for one in order as well: with its pages up to `last`. */
SELDOM static void need_table(uint32_t zone, uint32_t log, uint32_t last)
{
	load_table(zone, log);
	if (!in_order(zone, log))
		return;
	not_in_order(zone, log);
	for (uint32_t i = 0; i <= last; i++)
		TABLE[i] = (uint16_t)i;
}

/* The table of a log, for one in order as well, goes behind its last page. If that could not be read until now, and is one of the disk, it counts as well. The list is still to be written */
SELDOM static void table_behind(uint32_t zone, uint32_t log)
{
	uint16_t extra[4], *logs = (uint16_t *)LOGS + 4 * log;
	uint32_t last = logs[2], at = logs[1] | last << 16;
	int there = look(zone, at);
	bad = 0;
	need_table(zone, log, last);
	while (!bad && !failed) {
		R8(LOG_TABLE) |= 8;
		write_table();
		if (there || !entire(zone, at, extra) || extra[0] != OF_BLOCK(zone) || extra[1] != logs[0])
			return;
		TABLE[extra[2] % PER_BLOCK] = (uint16_t)last;
		there = 1;
	}
	R8(LOG_TABLE + 1) = 0xff; /* nobody knows where its pages belong: that is for the next start */
}

/* No log is left as it is while its last page may be a weak one: at the next start it could pass for one that the power went away with. */
SELDOM static void rest(uint32_t zone)
{
	const uint16_t *logs = (uint16_t *)LOGS;
	int some = 0;
	for (uint32_t log = 0; log < LOGS_MOST && !failed && WEAK_ENDS; log++, logs += 4)
		if (logs[0] != 0xffff && logs[2] < TAIL && !(logs[2] & 3)) {
			table_behind(zone, log);
			some = 1;
		}
	if (some)
		write_lists(zone);
}

/* At a start with valid tables the boot program writes nothing, unless the last log in the list of a chip is in order: then it writes a table behind it, and the list.
 * If the power goes away with that, it makes all tables anew. This must not happen while a block has its last pages and the old one is still there, see sweep().
 * So before a log becomes the block, that other one gets its table. */
SELDOM static void quiet_start(uint32_t zone, uint32_t but)
{
	const uint16_t *logs = (uint16_t *)LOGS;
	uint32_t log = LOGS_MOST - 1;
	while (log && (log == but || logs[4 * log] == 0xffff))
		log--;
	if (log == but || logs[4 * log] == 0xffff || logs[4 * log + 2] >= TAIL || !in_order(zone, log))
		return;
	table_behind(zone, log);
	write_lists(zone);
}

/* Copies the log together with its old block, and with that ends it. Unlike inside of the driver's own functions for
 * writing, interrupts stay on. If it was in order, the tail is still to be written.
 * alone: no table may be marked as long as the log is there, or the old block. With the copy complete both are emptied while the tables in the flash
 * still name them, the old one first. If the power goes away meanwhile, look_at_empty() finds the copy, and a block that lacks its last page.
 * 2: and there is no room for the tables to be moved, as they are different from those in the flash already: take_back() */
SELDOM static void merge_with(uint32_t zone, uint32_t log, int alone)
{
	const uint16_t *logs = (uint16_t *)LOGS + 4 * log;
	uint32_t block = logs[1], part;
	if (failed)
		return;
	if (!alone && in_order(zone, log))
		quiet_start(zone, log);
	tail.of = logs[0];
	if (alone < 2 && !room_for(zone, load_part(zone, tail.of >> 8u), alone ? 1 : 4)) /* to move the part would mark the tables. There is room for two more pages: log_page() has seen to that */
		return;
	part = load_part(zone, tail.of >> 8u);
	uint32_t old = tail.old = MAP(part)[tail.of & 255];
	bad = 0;
	if (!in_order(zone, log))
		load_table(zone, log);
	if (bad) {
		stop(NO_TABLE);
		return;
	}
	merge_log(zone, log);
	if (tail.next)
		tail.lba = sector_of(zone, tail.of, tail.next);
	if (alone && !failed) { /* if one cannot be emptied, settle() finds that */
		clear(zone, old);
		clear(zone, block);
	}
	if (!failed)
		write_map(zone, tail.of); /* all of it is there: only now the marks */
	if (!failed)
		settle(zone);
}
SELDOM static void merge(uint32_t zone, uint32_t log) { merge_with(zone, log, 0); }

/* The chip keeps two bits in a cell, and they belong to two pages. When the power goes away while the second one is written, up to six pages behind the first, that one is damaged as well,
 * however long ago it was saved. Nobody can bring it back. What was there before counts again: a folder, or a part of the file system's table, that is a moment old is worth more than
 * an error, and of a page that is an error no part could be saved any more. But it is noted, for the report: how often that was, and the first sector of the last one */
#define FAR 6u
ONCE static void gone_with(uint32_t zone, uint32_t of, uint32_t page)
{
	REC->fault[4] = sector_of(zone, of, page) - (USER_FROM >> 9);
	REC->fault[5]++;
}

/* The block does not hold one of its last pages: it becomes the log of the old one again, and both are copied into another. In the flash the tables
 * still call the old one empty and this one the block, and they may not be marked as long as both are there: see sweep(). */
ONCE static void take_back(void)
{
	uint32_t zone = tail.zone, log = 0;
	uint16_t extra[4];
	load_logs(zone);
	uint16_t *logs = (uint16_t *)LOGS;
	for (int i = 0; i < EMPTY; i++)
		if (empty[i] == tail.old)
			empty[i] = emptied[i] = 0xffff;
	while (logs[4 * log] != 0xffff && log < LOGS_MOST - 1) /* one is free: it was this one's */
		log++;
	logs += 4 * log;
	logs[0] = tail.of;
	logs[1] = tail.block;
	logs[2] = tail.next - 1;
	logs[3] = 0;
	now_in_order(zone, log);
	*in_map(zone, tail.of) = tail.old;
	R8(LOG_TABLE + 1) = 0xff;
	need_table(zone, log, tail.next - 1u);
	for (uint32_t at = tail.next > FAR ? tail.next - FAR : 0; at < tail.next; at++)
		if (entire(zone, tail.block | at << 16, extra) != 1) {
			TABLE[at] = 0xffff;
			gone_with(zone, tail.of, at);
		}
	weak = PLACE(zone, tail.block);
	tail.next = 0;
	merge_with(zone, log, 2);
}

/* Writes a page, or a part of it, to a log, and all tables. What was in `page` is gone then. */
SELDOM static void log_page(uint32_t lba, uint32_t n, const void *p, uint32_t *page)
{
	uint32_t where[4];
	if (failed)
		return;
	find(where, lba);
	uint32_t zone = (uint8_t)where[2], of = (uint16_t)where[1];
	load_logs(zone);
	if (!room_for(zone, load_part(zone, of >> 8), 4))
		return;
	bad = 0;
	fresh = 0;
	if (write_sectors(lba, p, n))
		failed = 1;
	write_page();
	/* `fresh` is the block of this log, and nothing was ever written to it: see poor_marks(). Only now, when the log is there; and with the log's table the driver marks the list as
	 * being changed: no first page is written after that. */
	if (fresh && !failed)
		put_marks(zone, (uint16_t)fresh, of, page);
	if (!failed && R8(LOG_TABLE) & 8)
		write_table();
	if (failed)
		return;
	write_lists(zone);
	settle(zone);
}

/* The next page of the tail, from `page`. After the last one the old block is not needed any more. */
SELDOM static void put(uint32_t *page)
{
	uint16_t extra[4] = { OF_BLOCK(tail.zone), tail.of, tail.next };
	if (!save(tail.zone, tail.block | (uint32_t)tail.next << 16, extra, page)) {
		stop(PAGE_REFUSED);
		return;
	}
	tail.lba += PER_PAGE;
	if (++tail.next < PER_BLOCK)
		return;
	tail.next = 0;
	load_logs(tail.zone);
	settle(tail.zone);
}

/* Nothing follows: the rest comes from the old block */
SELDOM static void finish(uint32_t *page)
{
	uint16_t extra[4];
	while (tail.next && !failed) {
		uint32_t at = tail.old | (uint32_t)tail.next << 16;
		source = whole(tail.zone, at, extra, page) == 1 ? PLACE(tail.zone, at) : 0;
		if (the_one(tail.zone, extra, tail.next, page))
			put(page);
	}
}

/* The first page that a block lacks at its end, or PER_BLOCK: the one behind the last that is there. But if that is no good, it is this one, and 0x10000 more. From the end, as an
 * earlier one that cannot be read was there: see gone_with() */
ONCE static int lacks(uint32_t zone, uint32_t block)
{
	uint32_t at = PER_BLOCK;
	int r = 1;
	while (at > TAIL && (r = look(zone, block | (at - 1u) << 16)) == 255)
		at--;
	return (int)(at == TAIL || (r == 1 && refused != PLACE(zone, block | (at - 1u) << 16)) ? at : (at - 1u) | 0x10000);
}

/* Is there really nothing in it? The boot program looks at the first two pages, and what was copied there begins with the last one */
ONCE static int is_empty(uint32_t zone, uint32_t block)
{
	return look(zone, block) == 255 && look(zone, block | 0x10000) == 255 && look(zone, LAST_OF(block)) == 255;
}

/* Blocks the tables call empty, and that are not. First those that were only begun, a log or a copy, or put aside just before the
 * power went away: they are emptied. If it is a new log, the block it belongs to may have a mark that was not finished; then that block changes places with
 * another one, as it may not take one at all. But a copy with all its pages takes the place of a block that does not have them, and of its log:
 * see merge_with(). Then those a merge has replaced, with all the others in order: the block in its place may lack its last pages, and gets
 * them now. No list is written before all of them are empty: see sweep(). 1 = the list has changed, in memory: a log may still have to go first. */
ONCE static int look_at_empty(uint32_t zone, uint32_t *page)
{
	int news = 0;
	uint32_t with = EMPTY, number = 0xffff, copy = 0;
	for (uint32_t n = 0; n < 2 * EMPTY && !failed; n++) {
		uint32_t i = n % EMPTY, block = empty[i], old = emptied[i] & OLD, of;
		uint16_t extra[4], *map = 0;
		int r;
		if (block == 0xffff || emptied[i] == NEVER || emptied[i] == SPENT || !old != (n < EMPTY))
			continue;
		if ((r = says(zone, block, extra)) == 255 && (old || is_empty(zone, block))) { /* a copy goes into a block as it is */
			/* The original system can empty the block of a list, and go on writing in the middle of it */
			if (strange && !old && block < FRONT && !clear(zone, block))
				stop(NOT_EMPTIED);
			continue;
		}
		of = r && extra[0] == OF_BLOCK(zone) ? extra[1] : 0xffff;
		if (IS_ASIDE(of)) { /* with a page that cannot be read it could be bad the next time: the power may have gone away with it */
			emptied[i] = NEVER;
			news = 1;
			continue;
		}
		if (of >> 8 < PARTS(zone))
			map = in_map(zone, of);
		if (map && *map != 0xffff && !(copy && of == number)) {
			if (*map == block) /* no: that would be the only copy */
				continue;
			if (!old && look_last(zone, block, 0) == 1 && look_last(zone, *map, 0) != 1) {
				copy = 1;
				with = i;
				number = of;
				continue;
			}
			tail.zone = (uint16_t)zone;
			tail.of = (uint16_t)of;
			tail.block = *map;
			tail.old = (uint16_t)block;
			if (!old && !copy) {
				int no = refused == PLACE(zone, *map) && look(zone, *map | 0x10000) == 255; /* its mark, whatever it says */
				if (no)
					clear(zone, *map);
				if (no || (look(zone, *map) != 255 && first_page(zone, *map, extra) == 255))
					number = of;
			}
			if (old) {
				int torn = lacks(zone, tail.block);
				tail.next = (uint16_t)((uint32_t)(torn & 0xffff) % PER_BLOCK);
				if (torn >> 16)
					take_back();
			}
			finish(page);
		}
		if (!old && !failed) {
			uint32_t last = last_page(zone, block);
			int torn = last >= PER_BLOCK || look(zone, block | last << 16) != 1; /* by the power, or because it does not take it */
			if (!clear(zone, block))
				stop(NOT_EMPTIED);
			else if (torn)
				emptied[i] = WEAK;
			news |= torn;
		}
	}
	if (failed)
		return 0;
	if (!copy && number != 0xffff && emptied[with = least_used()] >= WEAK)
		number = 0xffff;
	if (number != 0xffff) {
		exchange(zone, number, with, copy ? emptied[with] | OLD : WEAK);
		for (uint32_t log = 0; copy && log < LOGS_MOST; log++) {
			const uint16_t *logs = (uint16_t *)LOGS + 4 * log;
			if (logs[0] == number) {
				end_of_log(log, logs[1], 1 | OLD);
				now_in_order(zone, log);
			}
		}
	}
	for (int i = 0; copy && i < EMPTY && !failed; i++) /* one that cannot be emptied must not wait for the next try: the tables of that would name it again */
		if (empty[i] != 0xffff && emptied[i] & OLD) {
			if (clear(zone, empty[i]))
				emptied[i] &= (uint16_t)~OLD;
			else if (!retire(page))
				stop(NOT_EMPTIED);
		}
	news |= sweep(zone);
	if (failed || number == 0xffff)
		return news;
	write_map(zone, number);
	if (worn) /* the block that has no mark yet cannot be emptied. It is one of the empty ones now, so the next try puts it aside */
		stop(NOT_EMPTIED);
	return 0;
}

/* Which log has to go before a page of this block can be written, or LOGS_MOST: the oldest if there is no room for another
 * one. The driver would do that itself, but in one go with beginning the new log, and in between there would be one
 * more than the boot program can deal with. Or its own if that is nearly full: with no room for its tables the boot
 * program would merge it, after a cut, without any of the care taken here. */
#define NEARLY 10 /* pages */
SELDOM static uint32_t in_the_way(uint32_t zone, uint32_t block, uint32_t at)
{
	const uint16_t *logs = (uint16_t *)LOGS; /* block, log, last page, how long ago */
	uint32_t oldest = 0, room = 0;
	for (uint32_t i = 0; i < LOGS_MOST; i++) {
		uint32_t last = logs[4 * i + 2];
		if (logs[4 * i] == block)
			return last == 0xffff || last + NEARLY < PER_BLOCK || (in_order(zone, i) && at == last + 1 && at < TAIL) ? LOGS_MOST : i;
		if (logs[4 * i] == 0xffff)
			room = 1;
		if (logs[4 * i + 3] > logs[4 * oldest + 3])
			oldest = i;
	}
	return room ? LOGS_MOST : oldest;
}

/* The boot program finds the last page of each log, but does not always write down what it has found. And a log whose pages are in
 * order needs no table, but it may write one all the same, behind its last page, and keeps calling the log in order: the table
 * would be taken for the next page of the block. */
ONCE static int look_at_logs(uint32_t zone)
{
	uint16_t *logs = (uint16_t *)LOGS;
	int news = 0;
	for (uint32_t log = 0; log < LOGS_MOST; log++, logs += 4) {
		uint16_t extra[4];
		if (logs[0] == 0xffff)
			continue;
		while ((uint16_t)(logs[2] + 1) < PER_BLOCK && look(zone, logs[1] | (uint32_t)(uint16_t)(logs[2] + 1) << 16) != 255) {
			logs[2]++;
			news = 1;
		}
		if (logs[2] != 0xffff && in_order(zone, log) && (says(zone, logs[1] | (uint32_t)logs[2] << 16, extra) == 255 || extra[0] >> 12 == 13))
			not_in_order(zone, log);
	}
	return news;
}

/* The power went away before a new block had its last pages: they are still in the old one, which the tables call empty by now. At most one is like that. */
ONCE static void open_end(uint32_t zone)
{
	uint16_t extra[4];
	for (uint32_t i = 0; i < EMPTY && !tail.next; i++) {
		uint32_t old = empty[i], block;
		if (old >= BLOCKS || !(emptied[i] & OLD) || says(zone, old, extra) != 1 || extra[0] != OF_BLOCK(zone) || extra[1] >> 8 >= PARTS(zone))
			continue;
		block = *in_map(zone, extra[1]);
		if (block >= BLOCKS || block == old)
			continue;
		tail.zone = (uint16_t)zone;
		tail.block = (uint16_t)block;
		tail.old = (uint16_t)old;
		tail.next = (uint16_t)((uint32_t)(lacks(zone, block) & 0xffff) % PER_BLOCK);
	}
}

/* Only for a system that reads. The boot program believes what a page says of itself even if the rest of it was never finished, and writes a table that names it.
 * undo() does not, but that is only there if something may be written. If it is the last page of data in its log, nobody has been told that it was
 * saved, and what was there before counts: from now on it does */
ONCE static void without(uint32_t zone, uint32_t log, uint32_t page)
{
	const uint16_t *logs = (uint16_t *)LOGS + 4 * log;
	uint32_t what[4] = { (uint32_t)TABLE, 0, logs[1] | (uint32_t)logs[2] << 16, zone }, last = instead_next;
	if (table_again(what, in_order(zone, log), 0) && instead[last].end <= page)
		not_in_order(zone, log);
}

/* When nothing is put in order: nothing is written, but what is read has to be right */
ONCE static void look_only(uint32_t *page) /* room for a page, or 0 */
{
	remember();
	forget(); /* the boot program has loaded what is there, also if that is nothing */
	memset(patch, 0, sizeof(patch));
	only = 1;
	for (uint32_t zone = 0; zone < ZONES; zone++)
		if (load_logs(zone)) {
			uint16_t extra[4];
			const uint16_t *logs = (uint16_t *)LOGS;
			look_at_logs(zone);
			open_end(zone);
			for (uint32_t log = 0; log < LOGS_MOST; log++, logs += 4) {
				uint32_t at = logs[2];
				if (logs[0] == 0xffff || at == 0xffff)
					continue;
				while (at && says(zone, logs[1] | at << 16, extra) == 1 && extra[0] >> 12 == 13)
					at--;
				if (refused == PLACE(zone, logs[1] | at << 16) || !entire(zone, logs[1] | at << 16, extra))
					without(zone, log, at);
			}
			if (page)
				stray_logs(zone, page);
		}
	failed = 0; /* a chip whose tables name what does not exist: what was found of the others counts all the same, also after the next forget() */
	remember();
}

/* One of the first two pages cannot be read, or hardly, or says what a bad block says: the boot program would leave this one out when it makes its tables anew */
ONCE static int looks_bad(uint32_t zone, uint32_t block)
{
	uint16_t extra[4];
	for (uint32_t at = 0; at < 2; at++)
		if (!says(zone, block | at << 16, extra) || (uint8_t)extra[0] != 0xff || shifted || corrected() >= HARD)
			return 1;
	return 0;
}

/* The pages the power went away with, or that a worn block did not take. The boot program goes by the extra bytes of the pages, and
 * believes them even if the rest was never finished; and a table it writes itself may not have been taken either. With such a page of
 * the block, or as the last one, the log is not used any more: what counts are the pages that can be read, but not one that was refused.
 * An earlier page may have gone with it: gone_with(). A table behind that one says which page of the disk it was, and without one each is in its place.
 * 1 = it has to be merged; 2 = and it can look like a bad block, so no table may be marked before it is gone */
ONCE static int undo(uint32_t zone, uint32_t log, uint32_t *memory)
{
	const uint16_t *logs = (uint16_t *)LOGS + 4 * log;
	uint16_t extra[4] = { 0xffff };
	uint32_t last = logs[2], mine = PLACE(zone, logs[1]), undone = !SAME_BLOCK(mine, refused) ? 0 : (refused >> 16 & 0xfff) < 2 ? 2 : 1;
	uint32_t cut = undone ? refused >> 16 & 0xfff : PER_BLOCK, table = 0, n = 0;
	uint16_t lost[4]; /* one with each cut, until a start comes so far */
	if (logs[0] == 0xffff || last == 0xffff)
		return 0;
	if (looks_bad(zone, logs[1])) /* also if the log has gone on behind that */
		undone |= 2;
	for (uint32_t at = last; at < PER_BLOCK; at--) {
		int r = whole(zone, logs[1] | at << 16, extra, memory);
		if (r && extra[0] >> 12 == 4)
			break;
		if (!r) { /* also if it says nothing of itself: the table that the boot program has written behind it does not name all that is gone */
			undone |= at < 2 ? 2 : 1;
			if (cut == PER_BLOCK || at + 1 == cut)
				cut = at;
		} else if (at == last) {
			undone |= !is_table(r, extra, memory);
		}
	}
	if (!undone)
		return 0;
	weak = mine;
	need_table(zone, log, last);
	memset(TABLE, 0xff, 1024);
	for (uint32_t at = 0; at <= last; at++) {
		int r = refused == (mine | at << 16) ? 0 : whole(zone, logs[1] | at << 16, extra, memory);
		if (r == 1 && extra[0] >> 12 == 4 && extra[1] == logs[0] && (extra[2] & 0xfff) < PER_BLOCK)
			TABLE[extra[2] & 0xfff] = (uint16_t)at;
		else if (at < cut && is_table(r, extra, memory))
			table = at;
		else if (at < cut && !r && n < 4)
			lost[n++] = (uint16_t)at;
		wdt_feed();
	}
	while (n--) {
		uint32_t at = lost[n], of = at;
		if (table > at) {
			whole(zone, logs[1] | table << 16, extra, memory);
			for (of = 0; of < PER_BLOCK && ((uint16_t *)memory)[of] != at; of++)
				;
		}
		if (of < PER_BLOCK && (TABLE[of] == 0xffff || TABLE[of] < at)) /* else it was saved once more, or it was only a table */
			gone_with(zone, logs[0], of);
	}
	return undone & 2 ? 2 : 1;
}

SELDOM static void store_page(uint32_t lba, uint32_t n, const uint8_t *p, uint32_t *page);
/* A page of the disk is saved once more, as it is. If a log has to go for that, it goes first: a merge needs the memory of the page */
ONCE static void once_more(uint32_t zone, uint32_t of, uint32_t at, uint32_t *page)
{
	uint32_t lba = sector_of(zone, of, at), log;
	load_logs(zone);
	if ((log = in_the_way(zone, of, at)) < LOGS_MOST)
		merge(zone, log);
	finish(page);
	bad = 0;
	if (!failed && !read_sectors(lba, page, PER_PAGE) && !bad)
		store_page(lba, PER_PAGE, (uint8_t *)page, page);
}

/* If no block of the front is empty, one that nothing was ever written to changes places with an empty one. If there is none, one
 * with data is copied elsewhere: its first page is saved once more, and the log merged. One that has no log yet, as that has less to do. */
ONCE static void find_spare(uint32_t zone, uint32_t *page)
{
	uint32_t with = least_used(), number = 0xffff, log, r;
	if ((r = (uint32_t)keep_spare()) || emptied[with] >= SPARE) {
		if (r > 1) /* else the next list of another chip that is read would take that away */
			write_lists(zone);
		return;
	}
	for (uint32_t i = 0; i < PARTS(zone) * 256u; i++) {
		uint32_t block = *in_map(zone, i);
		if (block >= FRONT || !(r = (uint32_t)look(zone, block)))
			continue;
		if (r != 255) {
			if (log_of((uint16_t *)LOGS, i, &log) == LOGS_MOST)
				number = i;
			continue;
		}
		exchange(zone, i, with, SPARE);
		write_map(zone, i);
		return;
	}
	if (number == 0xffff)
		return;
	once_more(zone, number, 0, page);
	if (!failed && (r = log_of((uint16_t *)LOGS, number, &log)) < LOGS_MOST)
		merge(zone, r);
	finish(page);
}

/* ..and how good are they? See HEALTHY */
ONCE static uint32_t missing(uint32_t zone, uint32_t *block, int *in_0)
{
	uint16_t extra[4];
	uint32_t best = HARD - 8;
	*in_0 = 0;
	for (uint32_t i = 0; i < 3u + PARTS(zone); i++) { /* the directory, which names the others, the list of logs, in the first chip that of the image's blocks, and the map */
		uint32_t list = i < 2 ? ZONE(zone) + 4 * i : PART(3) + 4, kind = 0xac9u >> 4 * i & 15;
		if (i == 2 && zone)
			continue;
		if (i > 2) {
			bad = 0;
			list = PART(load_part(zone, i - 3)) + 4;
			*in_0 |= !R16(list);
		}
		*block = R16(list);
		if (i > 2 && bad)
			return 0xb0 | (i - 3) << 16;
		if (i < 3 && (says(zone, R32(list), extra) != 1 || extra[0] >> 12 != kind || (i == 1 && !load_logs(zone))))
			return kind << 4 | 8;
		if (corrected() < best)
			best = corrected();
	}
	usual[zone] = (uint8_t)(best + 7 > HEALTHY ? best + 7 - HEALTHY : 0); /* their last pages differ by so much */
	return 0;
}

/* Which of the driver's lists of this chip cannot be read? What a page of it says of itself, and its block. 0 = none. in_0: a part of the map is in block 0.
 * For that all of them are given up, so a page that can be read only now and then is asked for three times */
ONCE static uint32_t not_there(uint32_t zone, uint32_t *block, int *in_0)
{
	uint32_t is = 1;
	for (int i = 0; i < 3 && is; i++) {
		read_anew();
		is = missing(zone, block, in_0);
	}
	return is;
}

/* Was any of the empty blocks in this list ever emptied? In one that the boot program has made anew none was. */
ONCE static uint32_t any_emptied(const uint16_t *list)
{
	uint32_t times = 0;
	for (uint32_t i = 64; i < 64 + EMPTY; i++)
		if (list[i] != 0xffff)
			times |= list[EMPTY + i];
	return times;
}

/* One of the driver's lists cannot be read: nothing at all is known of this chip. 1 = the boot program has to make all of them anew, after another start.
 * The boot program does not look at what it has just written. The chip may not have taken it, and then an old page is there, or none at all. And a
 * block can seem empty to it that was being written, or emptied, when the power went away, and then keeps nothing.
 * new: they are made anew, and nobody has looked at them yet; in_0: a part of the map is in block 0 */
ONCE static int lost(uint32_t zone, uint32_t *page, int *new, int *in_0)
{
	uint32_t block, is = not_there(zone, &block, in_0);
	*new = !is && !any_emptied((uint16_t *)LOGS);
	failed = closed = 0;
	if (is)
		replace(zone, block, is, 0, page);
	return is != 0;
}

/* Who was there last, by what is in this block of a list, from this page down? 1 = this system: it has signed a list, or a page that is there to say that none counts (replace()). 0 = another one, that has emptied blocks. -1 = nobody knows: that says nothing which the boot program makes anew, nor what cannot be read */
ONCE static int whose(uint32_t zone, uint32_t at, uint32_t most)
{
	const uint16_t *list = (uint16_t *)SCRATCH;
	uint16_t extra[4];
	for (; most--; at -= 0x10000) {
		wdt_feed();
		if (says(zone, at, extra) == 1) {
			if (SIGN(list) < 2 || PUT_ASIDE(zone, extra))
				return 1;
			if (extra[0] >> 12 == 12 && any_emptied(list))
				return 0;
		}
		if (!(at >> 16))
			break;
	}
	return -1;
}

/* Has this system written the last list of logs of this chip? If it has, whatever is there comes from that, wherever the power went away, and everything can be put in order.
 * If nothing of it can be read, the old block may still be there, as it had just moved. Or its block has died: then nothing is left of it, but the other lists know. Behind what they say is
 * what the boot program has made anew, two or three pages for each time the power went away since. More than a few of them do not count: such a list gets few pages, and what was there long ago
 * says nothing about who has written since. */
ONCE static int was_ours(uint32_t zone)
{
	uint32_t list = R32(ZONE(zone) + 4), since = clock_ms();
	uint16_t extra[4];
	if (!says(zone, R32(ZONE(zone)), extra) && clock_ms() - since > 99) /* the chip does not answer at all: each page would take 200 ms, and this is about hundreds */
		return 0;
	int r = whose(zone, list, PER_BLOCK);
	for (uint32_t kind = 12; kind > 8 && r < 0; kind--)
		for (uint32_t block = 0; block < FRONT && r < 0; block++)
			if (block != (uint16_t)list && says(zone, block, extra) == 1 && extra[0] >> 12 == kind)
				r = whose(zone, block | last_page(zone, block) << 16, 16);
	return r > 0;
}

/* Does this block, which is in no table, hold a piece of the disk? A log that the boot program has lost does. It is full, so if its first pages cannot be read, the last one tells that can be. If there is none at all,
 * the power went away while the block was emptied, and nothing in it is anything any more.
 * What was put aside, and a bad block, says nothing: the boot program goes by that, and nobody ever touches these. But it says the same of a log whose first page went away with the power:
 * then there are others behind that. */
ONCE static int holds_a_piece(uint32_t zone, uint32_t block)
{
	uint16_t extra[4];
	uint32_t n = 0;
	int r = says(zone, block, extra), marked = (uint8_t)extra[0] != 0xff;
	if (PUT_ASIDE(zone, extra) || (r && marked))
		return 0;
	if (!marked && piece_of(zone, block, extra) >> 8 < PARTS(zone))
		return 1;
	r = 0;
	for (uint32_t at = marked ? 7 : PER_BLOCK - 2u; at && (marked || !r); at--) {
		wdt_feed();
		r = says(zone, block | at << 16, extra);
		n += r == 1 && (extra[0] >> 12 == 13 || (extra[0] == OF_BLOCK(zone) && extra[1] >> 8 < PARTS(zone)));
	}
	return n > (marked ? 2u : 0);
}

/* Does this page of a block of the map say that it is another one than its place tells? -1 = it says nothing, it is empty. Which page it is stands in its second KB */
ONCE static int astray(uint32_t zone, uint32_t block, uint32_t page)
{
	uint16_t extra[4];
	uint32_t at = block | page << 16, what[4] = { SCRATCH, (uint32_t)extra, at, zone | 0x20200 };
	int r = reading(what);
	if (r != 1 || (extra[0] & 0xfff) == page)
		return r == 255 ? -1 : 0;
	if (says(zone, at, extra) != 1)
		return 0;
	for (uint32_t i = 0; extra[0] >> 12 == 13 && i < page && page == PER_BLOCK - 1u; i++) /* a log that was full: its table tells */
		if (((uint16_t *)SCRATCH)[i] != i)
			return 1;
	return extra[0] == OF_BLOCK(zone);
}

/* Is each page of this block of the map in its place? If the power goes away while the boot program makes the tables anew, a block that says no more than which piece it is may be gone. The next start takes
 * the log beside it for the block itself, and then each page of the log reads as another one. In a block that is complete the last page tells. first: how many of the first two are there */
ONCE static int in_place(uint32_t zone, uint32_t block, uint32_t first)
{
	int r = first == 2 ? astray(zone, block, PER_BLOCK - 1u) : 0;
	first = first < 2 || r >= 0 ? 1 : PER_BLOCK - 1u;
	for (uint32_t i = 0; i < first && r < 1; i++) {
		r = astray(zone, block, i);
		if (r < 0 && i)
			break;
		if (!(i & 63))
			wdt_feed();
	}
	return r < 1;
}

/* What another system has left is only written to if it is in order: a log that the boot program has lost (docs/dev/store.md) would be emptied here, and a block that is there for two pieces
 * would be changed for both. All chips are looked at before the first of them is changed. 0 = go on; else why not, see nand_closed() */
ONCE static int in_doubt(uint32_t zone, uint32_t *page)
{
	uint8_t *used = (uint8_t *)page;
	uint16_t extra[4];
	uint32_t block, silent = 0;
	int known = was_ours(zone), any;
	failed = 0;
	if (not_there(zone, &block, &any) || failed)
		return known ? 0 : NAND_NO_TABLE;
	int in_tables = uses(zone, used);
	if (in_tables > 1)
		return in_tables & 4 ? NAND_NO_TABLE : NAND_TWICE;
	for (block = 0; block < BLOCKS && !known; block++)
		if (!used[block] && holds_a_piece(zone, block))
			return NAND_LOST_LOG;
	for (uint32_t of = 0; of < PARTS(zone) * 256u && !known; of++) {
		uint32_t in[2] = { *in_map(zone, of) }, pages = 0;
		log_of((uint16_t *)LOGS, of, in + 1);
		for (uint32_t i = 0; i < 4; i++) { /* its first page and the second one: the boot program goes by these. A log that has none was emptied by mistake */
			int r = in[i / 2] < BLOCKS ? says(zone, in[i / 2] | (i & 1) << 16, extra) : 255 * (i != 2);
			if (r == 1 ? extra[0] == OF_BLOCK(zone) && extra[1] != of && !(i == 1 && extra[1] == 0xffff) : r && i == 2) /* an empty page that the original system has copied says 0xffff */
				return NAND_OTHER_PIECE;
			if (i < 2 && r != 255)
				pages = i + 1;
			if (!r && in[i / 2] < BLOCKS && ++silent > 16) /* a chip like that is not to be written, and each of them takes time */
				return NAND_NO_TABLE;
		}
		if (pages && !in_place(zone, in[0], pages))
			return NAND_OTHER_PIECE;
		wdt_feed();
	}
	return failed ? NAND_NO_TABLE : 0;
}

/* The list in this block, as for renew(); more than DIRECTORY = there is none */
ONCE static uint32_t list_in(uint32_t zone, uint32_t block)
{
	uint32_t n = block == R16(ZONE(zone)) ? DIRECTORY : block == R16(ZONE(zone) + 4) ? LIST : DIRECTORY + 1;
	for (uint32_t i = 0; i < PARTS(zone) && n > DIRECTORY; i++)
		if (block == R16(PART(load_part(zone, i)) + 4))
			n = load_part(zone, i);
	return n;
}

/* Nothing is written any more, and what the lists in the flash say is what counts. If the last page of a log is not the last one they name, the
 * driver may have noted something else of the log: that its pages are in order, or not. With the last one they name it is easy to tell. */
ONCE static void only_read(uint32_t *page)
{
	uint16_t extra[4];
	memset(patch, 0, sizeof(patch)); /* and each is found again: whether its pages are in order is forgotten, too */
	forget();
	only = 1;
	for (uint32_t zone = 0; zone < ZONES; zone++) {
		if (!load_logs(zone))
			continue;
		open_end(zone);
		for (uint32_t log = 0; log < LOGS_MOST; log++) {
			const uint16_t *logs = (uint16_t *)LOGS + 4 * log;
			if (logs[0] == 0xffff || logs[2] == 0xffff || says(zone, logs[1] | (uint32_t)logs[2] << 16, extra) != 1)
				continue;
			if (extra[0] >> 12 == 13)
				not_in_order(zone, log);
			else
				now_in_order(zone, log);
		}
		stray_logs(zone, page);
	}
	failed = closed = 0;
	remember();
	spent = 1;
}

/* With every start the boot program copies a log that is full into the block that it would use next, whatever that holds by then. So what a merge has begun must not lie there:
 * the block that would come last changes places with that one, in memory. */
ONCE static void take_the_last(void)
{
	uint32_t next = least_used(), last = next;
	uint16_t block = empty[next];
	for (uint32_t i = 0; i < EMPTY; i++)
		if (empty[i] >= FRONT && emptied[i] < WEAK && emptied[i] >= emptied[last])
			last = i;
	empty[next] = empty[last];
	empty[last] = block;
}

/* The marks of every piece that is only in its log, see poor_marks(). This comes before any list is marked, as the boot program goes by them after the next cut. A block that has refused them is exchanged, and so is one in which new ones are no better */
ONCE static void look_at_marks(uint32_t zone, uint32_t *page)
{
	const uint16_t *log = (uint16_t *)LOGS;
	uint32_t other = 0xffff; /* the piece that has got another block */
	for (uint32_t i = 0; i < LOGS_MOST && !failed; i++, log += 4) {
		uint32_t of = log[0];
		wdt_feed();
		for (int again = 0; of != 0xffff && again < 2 && !failed && poor_marks(zone, *in_map(zone, of)); again++) {
			if (again || SAME_BLOCK(refused, PLACE(zone, *in_map(zone, of)))) {
				exchange(zone, of, least_used(), again ? TIRED : DEAD);
				other = of;
			}
			put_marks(zone, *in_map(zone, of), of, page);
		}
	}
	if (other != 0xffff && !failed)
		write_map(zone, other);
}

/* After a cut in its own start the boot program may have put a part of the map into block 0. It does not take a directory that names that one, and with the next start it would make all tables of the chip anew once
 * more. So this part goes elsewhere as soon as there is an empty block in front, before the directory does, if that still has room for the change */
ONCE static void leave_0(uint32_t zone)
{
	for (uint32_t i = 0; i < PARTS(zone); i++) {
		uint32_t part = load_part(zone, i);
		if (!R16(NOTE(zone, part)) && R16(ZONE(zone) + 2) + 2 * CHANGE <= ends)
			renew(zone, part, 1);
	}
}

/* Everything the power going away can have left behind, in one chip, and what was refused; as often as another block refuses something meanwhile.
 * 1 = the boot program has to make its lists anew */
ONCE static int put_right(uint32_t zone, uint32_t *page)
{
	int new, news, in_0;
	memset(patch, 0, sizeof(patch)); /* as in only_read() */
	if (lost(zone, page, &new, &in_0))
		return 1;
	stray_logs(zone, page); /* before anything is written: what is in no table is emptied */
	bad = 0;
	for (int i = 0; i < PATCHES; i++)
		new |= patch[i].at == PLACE(zone, R32(ZONE(zone) + 4));
	if (!load_logs(zone))
		return 0;
	strange = new || SIGN((uint16_t *)LOGS) != 0;
	if (strange)
		stale = ~0u;
	refused = worn & ~DOUBT;
	dead = worn & DOUBT ? 0 : worn;
	news = (uses(zone, (uint8_t *)page) & 1) | still_gone(zone);
	if (dead && list_in(zone, (uint16_t)dead) > DIRECTORY)
		news |= retire(page);
	for (int i = 0; i < EMPTY && !failed; i++) /* what was the block of a list */
		if ((emptied[i] | OLD) == DEAD) {
			worn = PLACE(zone, empty[i]);
			news |= retire(page);
		} else if ((emptied[i] | OLD) == TIRED)
			emptied[i] = WEAK;
	worn = 0;
	if (new)
		after_anew();
	news |= keep_spare() > 1;
	look_at_marks(zone, page);
	/* Before anything marks the list of logs, and that in a fresh block if this one has refused something, or it is stale. If there is none, it must not be made anew with every start for all that */
	renew(zone, LIST, 5);
	if (new && !failed && stale & STALE(LIST))
		write_lists(zone);
	if (in_0)
		leave_0(zone);
	if (!failed)
		news |= look_at_empty(zone, page);
	if (failed)
		return 0;
	news |= account(zone, page);
	renew(zone, LIST, 5);
	if (in_0)
		leave_0(zone);
	renew(zone, DIRECTORY, 1);
	news |= look_at_logs(zone);
	how_worn();
	/* First those that the original system has left with no room for a table: when one of them becomes the last of the list, the boot program loses it. Then the ones that look like a bad
	 * block, before any table is marked for another one. Then the page the power went away with, which cannot wait; but one that says nothing may be a weak one, and what comes behind it helps: rest() */
	for (uint32_t i = 0; i < 3 * LOGS_MOST && !failed; i++) {
		uint32_t log = i % LOGS_MOST, turn = i / LOGS_MOST;
		const uint16_t *logs = (uint16_t *)LOGS + 4 * log;
		if (!load_logs(zone))
			break;
		if (i == 2 * LOGS_MOST)
			rest(zone);
		int there = logs[0] != 0xffff && logs[2] != 0xffff, full = there && logs[2] >= (turn ? TAIL : PER_BLOCK - 2u) && turn != 1;
		int bad_one = there && turn == 1 && logs[2] && looks_bad(zone, logs[1]);
		int r = full || bad_one || turn == 2 ? undo(zone, log, page) : 0;
		if (full && !turn)
			take_the_last();
		if (r || (full && turn != 2))
			merge_with(zone, log, r > 1);
		finish(page);
		wdt_feed();
	}
	for (uint32_t i = 0; i < PARTS(zone) && (stale | dead); i++)
		renew(zone, load_part(zone, i), 1);
	/* The boot program ends its list with any even number, and for months it may be a weak page */
	if (!failed && (news | strange || (!(R8(ZONE(zone) + 6) & 3) && WEAK_ENDS))) {
		strange = 0;
		write_lists(zone);
	}
	if (!failed)
		find_spare(zone, page);
	renew(zone, LIST, 5);
	if (in_0)
		leave_0(zone);
	renew(zone, DIRECTORY, 1);
	if (!failed && nand_writes == NAND_TRIES) /* and the next save in this chip */
		store_page(zone ? sector_of(zone, 0, 0) : USER_FROM >> 9, 1, (uint8_t *)SCRATCH, page);
	return 0;
}

/* At every start. 1 = with so many worn blocks it could not be put right: another start may do better, and until then it can be read; 2 = not even
 * that: the boot program has to make its lists anew. With a weak battery another start does not help: 0, and nand_closed() */
ONCE static __attribute__((noinline)) int repair(uint32_t known) /* what the player has restarted for */
{
	uint32_t page[32 * 128], later = 0;
	int again = 0, room = ROOM_FOR(page) && PER_PAGE * 512u <= sizeof(page), can = nand_writes && room, doubt = 0;
	tells = 1;
	low = 0;
	memset(patch, 0, sizeof(patch));
	for (uint32_t zone = 0; can && zone < ZONES && !doubt; zone++)
		doubt = in_doubt(zone, page);
	if (doubt || !can || battery_weak()) { /* then it is only read, or has to be charged first */
		failed = closed = 0;
		refused = known & ~DOUBT;
		look_only(room ? page : 0);
		REC->fault[0] = known;
		closed = (int8_t)(doubt ? doubt : closed | can);
		return 0;
	}
	uint32_t full = 0; /* chips with a log that the boot program would end at the next start, the way it does: those come before anything is written to another one */
	for (uint32_t zone = 0; zone < ZONES; zone++)
		for (uint32_t log = 0; log < LOGS_MOST && load_logs(zone); log++) {
			const uint16_t *logs = (uint16_t *)LOGS + 4 * log;
			full |= (uint32_t)(logs[0] != 0xffff && logs[2] != 0xffff && logs[2] >= PER_BLOCK - 2u) << zone;
		}
	begin(page);
	remember();
	really = is_empty;
	for (uint32_t n = 0; n < 2 * ZONES && !failed; n++) {
		uint32_t zone = n % ZONES;
		if ((full >> zone & 1) == n / ZONES)
			continue;
		worn = known >> 28 == zone ? known : 0;
		strange = stale = 0;
		memset(gone, 0, sizeof(gone));
		for (int tries = 0; tries <= TRIES; tries++) {
			forget(); /* what is in memory may be newer than in the flash */
			failed = closed = tail.next = 0;
			int lists = put_right(zone, page);
			if (lists && worn) /* a list that has refused its page meanwhile: that one moves at the next start */
				later = worn;
			failed &= !lists;
			again |= lists;
			if (!failed || low || watch) /* in a trial nothing is written after that */
				break;
		}
		remember();
	}
	refused = 0;
	really = 0;
	if (!failed)
		memset(patch, 0, sizeof(patch)); /* the lists in the flash have them */
	REC->fault[0] = later ? later : low && worn ? worn | DOUBT : worn;
	int r = again ? 2 : failed && !low, shut = failed && low;
	if (failed)
		only_read(page);
	writing = 0;
	tells = 1;
	closed = (int8_t)shut;
	return r;
}

/* The page that was hard to read, if it is one of the disk, is saved once more. Only one after each start, as a chip in which all are like that would not be helped */
AGAIN static void save_faint(void)
{
	uint32_t page[32 * 128], zone = faint >> 28;
	uint16_t extra[4];
	if (!ROOM_FOR(page))
		return;
	begin(page);
	int r = whole(zone, faint & 0xfffffff, extra, page);
	faint = 1;
	/* It may have been the last page then, and is not any more. With other levels only few bits are wrong, but it cannot be read without them */
	if (r == 1 && (shifted || corrected() >= HARD) && extra[0] == OF_BLOCK(zone) && extra[1] >> 8 < PARTS(zone)) {
		once_more(zone, extra[1], extra[2] & 0xfff, page);
		rest(zone);
	}
	end();
}

SELDOM int nand_ails(void) { return closed || faint > 1; }

/* Everything is put in order here and now, as another system may come next: see docs/dev/store.md */
AGAIN void nand_aside(void)
{
	if (low && worn)
		worn |= DOUBT;
	if (closed == 1 && !watch) {
		if (repair(worn)) /* that needs another start */
			closed = 3;
		return;
	}
	REC->fault[0] = worn;
	worn = 0;
	if (nand_writable() && faint > 1)
		save_faint();
}

ONCE static int mounted(void)
{
	static const uint8_t waiting[] = { 66, 69, 72, 2, 0 }; /* PART(0) to PART(2), LOGS_OF, LOG_TABLE */
	int r;
	if (nand_sectors)
		return closed > 0 ? closed : 0;
	for (int i = 2; i < 6 && LAST->how != FAULT; i++)
		REC->fault[i] = LAST->fault[i];
	if (!ours && (r = adjust()))
		return r;
	/* tables as a finished mount leaves them, and nothing waiting to be written */
	if (!ZONES || ZONES > 4)
		return 33;
	if (USER_FROM & 511 || USER_FROM >> 9 < START)
		return 31;
	if (USER_END <= USER_FROM >> 9)
		return 32;
	for (int i = 0; i < 5; i++)
		if (R8(LOG_TABLE + 4 * waiting[i]) & 8)
			return 40 + i;
	remember();
	r = repair(LAST->how == REPAIRED ? LAST->fault[0] : 0);
	nand_notes.repaired = (uint8_t)r;
	base = USER_FROM >> 9;
	if (watch && closed >= 0)
		r = (int)watch(END, 0, (uint32_t)r);
	if (!closed && (spent || PER_PAGE > 32))
		closed = NAND_WORN;
	if (r < 2)
		nand_sectors = USER_END - base;
	return r ? NAND_LOST : 0;
}

ONCE int nand_init(void)
{
	int r = mounted();
	nand_notes.magic = 0x444e414e; /* NAND */
	nand_notes.writes = nand_writes;
	nand_notes.state = (uint8_t)r;
	return r;
}

SELDOM int nand_writable(void) { return nand_writes && nand_sectors && !closed; }
SELDOM int nand_closed(void) { return !nand_sectors ? 0 : closed > 0 ? tells : closed; }

/* 1 = that was the page the tail is waiting for. Whatever else comes, the tail is finished first. */
SELDOM static int follows(uint32_t lba, uint32_t count, const uint8_t *p, uint32_t *page)
{
	if (!tail.next || lba != tail.lba || count != PER_PAGE) {
		finish(page);
		return 0;
	}
	memcpy(page, p, PER_PAGE * 512u);
	put(page);
	return 1;
}

/* A page, or a part of it: as log_page(), after making room and again with some to spare. */
SELDOM static void store_page(uint32_t lba, uint32_t n, const uint8_t *p, uint32_t *page)
{
	uint32_t where[4];
	if (follows(lba, n, p, page) || failed)
		return;
	find(where, lba);
	uint32_t zone = (uint8_t)where[2], block = (uint16_t)where[1], at = where[1] >> 16;
	load_logs(zone);
	uint32_t log = in_the_way(zone, block, at);
	if (log < LOGS_MOST) {
		merge(zone, log);
		if (failed || follows(lba, n, p, page))
			return;
	}
	log_page(lba, n, p, page);
	if (!failed && (log = in_the_way(zone, block, at + 1)) < LOGS_MOST)
		merge(zone, log);
}

/* When it returns, everything is in the flash. lba is one of the driver's here. */
SELDOM static int store(uint32_t lba, uint32_t count, const uint8_t *p)
{
	uint32_t page[32 * 128];
	if (!nand_writable() || !ROOM_FOR(page))
		return -1;
	begin(page);
	while (count && !failed) {
		uint32_t n = PER_PAGE - IN_PAGE(lba);
		if (n > count)
			n = count;
		store_page(lba, n, p, page);
		lba += n;
		p += n * 512;
		count -= n;
	}
	return end();
}

SELDOM static int finish_now(void)
{
	uint32_t page[32 * 128];
	if (!tail.next)
		return 0;
	if (!nand_writable() || !ROOM_FOR(page))
		return -1;
	begin(page);
	finish(page);
	return end();
}

/* The boot program would write the same table at the next start, and its driver goes on calling the log in order: until the start after that it takes the table for the next page of the
 * disk. This system knows better, the original one does not. */
SELDOM void nand_leave(void)
{
	uint32_t page[32 * 128];
	if (!nand_writable() || !ROOM_FOR(page))
		return;
	begin(page);
	finish(page);
	for (uint32_t zone = 0; zone < ZONES && !failed; zone++)
		if (load_logs(zone)) {
			quiet_start(zone, LOGS_MOST);
			rest(zone);
		}
	end();
}

SELDOM int nand_flush(void)
{
	uint32_t n = held;
	held = 0;
	return n ? store(next - n, n, lent + IN_PAGE(next - n) * 512) : 0;
}

SELDOM int nand_lend(void *page)
{
	int r = nand_flush() | finish_now();
	lent = PER_PAGE <= 32 ? page : 0;
	next = 0;
	return r;
}

SELDOM uint32_t nand_room(void) { return held ? (PER_PAGE - IN_PAGE(next)) * 512 : tail.next ? PER_PAGE * 512 : 0; }

SELDOM uint32_t nand_block(uint32_t lba)
{
	uint32_t all = PER_PAGE * PER_BLOCK, at = lba + base - START + all - 1;
	return at - at % all + START - base;
}

SELDOM int nand_write(uint32_t lba, uint32_t count, const void *buf)
{
	const uint8_t *p = buf;
	if (!nand_sectors || lba >= nand_sectors || count > nand_sectors - lba)
		return -1;
	lba += base;
	/* While memory is lent, what follows the last piece is the next one. What comes alone belongs to a folder or a table and goes
	 * its own way: a piece is longer. */
	if (!lent || (lba != next && count <= 2))
		return (held && lba < next && lba + count > next - held && nand_flush()) || store(lba, count, p) ? -1 : 0;
	if (lba != next && nand_flush())
		return -1;
	while (count) {
		uint32_t at = IN_PAGE(lba), n = PER_PAGE - at;
		if (n > count)
			n = count;
		memcpy(lent + at * 512, p, n * 512);
		held += n;
		next = lba += n;
		if (at + n == PER_PAGE && nand_flush())
			return -1;
		p += n * 512;
		count -= n;
	}
	return 0;
}

/* A log to be ended before it is in the way of a save: one with this many pages, or else the oldest if fewer than `free` are
 * left in its part of the flash. One in order is about to become the block itself, so it can stay; but not if it lacks only a few pages: a recording that has ended there is
 * followed by the next one a little later, and with the first pages of that (two each, as there is a table now) the whole block would have to be copied in the middle of it. LOGS_MOST = none. */
SELDOM static uint32_t ripe(uint32_t zone, uint32_t pages, uint32_t free)
{
	const uint16_t *logs = (uint16_t *)LOGS;
	uint32_t oldest = 0;
	load_logs(zone);
	for (uint32_t i = 0; i < LOGS_MOST; i++) {
		if (logs[4 * i] == 0xffff) {
			free -= free > 0;
			continue;
		}
		uint32_t last = logs[4 * i + 2];
		if (last != 0xffff && last >= pages && (!in_order(zone, i) || (last + 2 * NEARLY >= PER_BLOCK && last >= PER_BLOCK / 2u)))
			return i;
		if (logs[4 * oldest] == 0xffff || logs[4 * i + 3] > logs[4 * oldest + 3])
			oldest = i;
	}
	return free ? oldest : LOGS_MOST;
}

/* 1 = one of the next few saves may take as long as nand_tidy() does. Each takes two pages: the last one is for the table. */
#define DUE (PER_BLOCK - PER_BLOCK / 10 - NEARLY - 1)
SELDOM int nand_due(void)
{
	for (uint32_t zone = 0; nand_writable() && zone < ZONES; zone++)
		if (ripe(zone, DUE, 3) < LOGS_MOST)
			return 1;
	return 0;
}

/* The copy was not to be waited for. A log in order keeps the pages it has got, any other one everything it had */
SELDOM static void drop(uint32_t zone, uint32_t log)
{
	uint16_t *logs = (uint16_t *)LOGS + 4 * log;
	forget();
	failed = 0;
	if (!load_logs(zone))
		;
	else if (logs[1] == (uint16_t)halfway) {
		logs[2] = (uint16_t)((halfway >> 16) - 1);
		write_lists(zone);
	} else if (!clear(zone, (uint16_t)halfway))
		stop(NOT_EMPTIED);
	halfway = 0;
}

/* For quiet moments, so that saving something later takes no longer than the few pages of it. 1 = one log was ended, and
 * there may be more */
SELDOM int nand_tidy(int for_long)
{
	uint32_t page[32 * 128];
	if (!nand_writable() || !ROOM_FOR(page))
		return 0;
	begin(page);
	int more = 0;
	finish(page);
	for (uint32_t zone = 0; zone < ZONES && !more && !failed; zone++) {
		uint32_t log = ripe(zone, DUE / 4u * (for_long ? 1 : 3), 6);
		if (log == LOGS_MOST) {
			if (!for_long)
				rest(zone);
			continue;
		}
		can_wait = !for_long;
		merge(zone, log);
		can_wait = 0;
		if (halfway) {
			drop(zone, log);
			break;
		}
		finish(page);
		more = !watch; /* else it may be the same one again */
	}
	end();
	return more;
}

/* From here on: the trials (trial.h). Their code lies with that of the start (hw.h), so it is there only as long as no song needs its decoder:
 * player_start_code() brings it back. What comes after all else has a place of its own (AT_TRIAL). */
#define TRYING 0x59525441u /* ATRY */
#define LOOKED 0x4b4f4f4cu /* LOOK */
#define LATE   0x4554414cu /* LATE */
#define WRONG  0x474e5257u /* WRNG */

/* What a page would hold after the steps so far. r: what it does hold */
ONCE static uint32_t as_tried(const uint32_t *what, uint32_t r)
{
	const struct nand_look *all = NAND_LOOK;
	uint16_t *extra = (uint16_t *)what[1];
	uint32_t page = what[2] >> 16, from = what[3] >> 8 & 255, count = what[3] >> 16;
	for (uint32_t i = all->first; i < all->steps && i < NAND_STEPS; i++) {
		const struct nand_step *step = all->step + i;
		if (step->zone != (uint8_t)what[3] || step->block != (uint16_t)what[2])
			continue;
		if (step->what == 2)
			r = 255;
		else if (page - step->page <= step->more) {
			r = 1;
			for (uint32_t k = 0; extra && k < count && from + k < 4; k++) /* one with each sector */
				extra[k] = step->extra[from + k];
		}
	}
	return r;
}

/* Reads a part of a page and compares it with what should be there; data 0: nothing. 0 = it is different, or cannot be read; 255 = the same, but it
 * seems empty: a KB with nothing but 0xff in it may. The notes are ready for the first case. */
ONCE static int same(uint32_t zone, uint32_t at, uint32_t from, uint32_t sectors, uint8_t *to, const uint8_t *data, const uint16_t *extra)
{
	struct nand_wrong *wrong = NAND_WRONG;
	uint32_t what[4] = { (uint32_t)to, (uint32_t)wrong->there, at, zone | from << 8 | sectors << 16 };
	uint32_t i = 0, n = sectors * 512, near, t;
	memset(wrong, 0xff, sizeof(*wrong));
	t = cycles();
	int r = read_slowly(what), other = 0;
	wrong->us = (uint16_t)((cycles() - t) / 96);
	wrong->result = (uint8_t)r;
	wrong->bits = (uint8_t)corrected();
	wrong->zone = (uint16_t)zone;
	wrong->block = (uint16_t)at;
	wrong->page = (uint16_t)(at >> 16);
	wrong->from = (uint8_t)from;
	wrong->sectors = (uint16_t)sectors;
	if (data) {
		data += from * 512;
		memcpy(wrong->extra, extra, sizeof(wrong->extra));
		while (i < n && *(uint32_t *)(to + i) == *(const uint32_t *)(data + i)) /* only words can be written */
			i += 4;
		while (i < n && to[i] == data[i])
			i++;
		for (uint32_t k = 0; k < sectors && from + k < 4; k++) /* one with each sector */
			other |= wrong->there[k] != extra[from + k];
	}
	wrong->byte = (uint16_t)i;
	near = i < n ? i & ~7u : 0;
	memcpy(wrong->found, to + near, 8);
	if (!data)
		return r == 255;
	memcpy(wrong->wanted, data + near, 8);
	return i < n || other ? 0 : r;
}

/* Until the look at the end the place of its pages has a sum of each page of data that was written, in the order of the steps; then how many these are, and for how many of them, and which block of
 * the disk, still_there() has looked last */
#define KEPT ((uint32_t *)NAND_LOOK->page)
enum { KEPT_MOST = sizeof(((struct nand_look *)0)->page) / 4 - 2 };

/* Before a block is emptied: is all of its copy still there, and right? Each page was compared when it was written (look_back()), but those after it might have changed it */
ONCE static void still_there(const struct nand_look *all, uint32_t zone, uint32_t block)
{
	uint16_t extra[4];
	uint32_t n = 0, of = piece_of(zone, block, extra), key = KEPT[KEPT_MOST] << 16 | zone << 12 | of;
	if (of == NO_PIECE || all->steps > NAND_STEPS || key == KEPT[KEPT_MOST + 1])
		return;
	KEPT[KEPT_MOST + 1] = key;
	for (const struct nand_step *end = all->step + all->steps, *step = all->step, *later; step < end; step++) {
		if (step->what != 1 || step->extra[0] >> 12 != 4)
			continue;
		for (later = step; later < end && (later->what != 2 || later->zone != zone || later->block != step->block); later++) {}
		int there = step->zone == zone && step->extra[1] == of && step->block != block && later == end;
		for (uint32_t k = 0, at = step->block | (uint32_t)step->page << 16; k <= step->more && n < KEPT_MOST; k++, at += 0x10000, n++) {
			uint32_t sum = 0;
			for (uint32_t from = 0; there && from < PER_PAGE; from += 2) {
				uint32_t what[4] = { SCRATCH, 0, at, zone | from << 8 | 0x20000 };
				sum = read_page(what) == 1 ? sum_on(sum, (uint32_t *)SCRATCH, 256) : ~sum;
			}
			wdt_feed();
			if (!there || sum == KEPT[n])
				continue;
			same(zone, at, 0, 2, (uint8_t *)SCRATCH, 0, 0);
			NAND_WRONG->magic = WRONG;
			stop(COPY_GONE);
			return;
		}
	}
}

/* Before a step: it is noted together with what is there now. Not 0 = it is left out: this is only a trial, or something was not kept before, and
 * then nothing is written any more. For a block to be emptied that is how often it would have been. */
ONCE static uint32_t before(const uint32_t *what)
{
	struct nand_look *all = NAND_LOOK;
	struct nand_step *step = &nand_notes.last, *last = all->step + all->steps - 1;
	uint16_t end[2] = { 0 };
	uint32_t zone = (uint8_t)what[3], out;
	if (!what[1] && nand_writes != NAND_TRIES && all->magic == TRYING && !nand_notes.why)
		still_there(all, zone, (uint16_t)what[2]);
	out = nand_writes == NAND_TRIES || nand_notes.why;
	uint32_t first[4] = { SCRATCH, (uint32_t)end, (uint16_t)what[2], zone | 0x20200 }, now[4] = { SCRATCH, (uint32_t)step->now, what[2], zone | 0x20000 };
	if (out && !what[1] && as_tried(first, (uint32_t)read_page(first)) != 255)
		out = ((end[1] + 1u) & TIMES) + !((end[1] + 1u) & TIMES);
	if (nand_notes.why || all->magic != TRYING)
		return out;
	wdt_feed();
	step->there = (uint8_t)read_page(now);
	step->turn = all->turn;
	if (all->steps > all->first && all->steps <= NAND_STEPS && last->caller == step->caller && last->what == step->what && last->zone == step->zone &&
			last->block == step->block && last->page + last->more + 1 == step->page && last->there == step->there)
		last->more++;
	else if (++all->steps <= NAND_STEPS)
		last[1] = *step;
	return out;
}

/* After a step: the page, or the block, as it should be now. Of the driver's tables only the first KB counts: what follows are its variables. The first one that is not kept ends all of it, and nothing is to be
 * tried instead: 1. 2 = write_out() is to look itself */
ONCE static int look_back(const uint32_t *what, int said)
{
	const uint16_t *extra = (uint16_t *)what[1];
	const uint8_t *data = (uint8_t *)what[0];
	int good = said, table = data && extra[0] >> 12 > 4;
	uint32_t n = table ? 4 : data ? PER_PAGE : 2u * PER_PAGE; /* the first page of an empty block, and the last one */
	for (uint32_t i = 0; i < n && (good || !i); i += 2) {
		uint8_t *to = (uint8_t *)SCRATCH;
		if (table && i)
			data = to - 1024; /* only the extra bytes */
		int r = same((uint8_t)what[3], i < PER_PAGE ? what[2] : what[2] | (PER_BLOCK - 1u) << 16, i % PER_PAGE, 2, to, data, extra);
		good &= i ? r != 0 : r == 1;
	}
	if (!good && said && data && !NAND_WRONG->result) /* it cannot be read: write_out() says what that means */
		good = 2;
	if (good) {
		if (data && !table && KEPT[KEPT_MOST] < KEPT_MOST)
			KEPT[KEPT[KEPT_MOST]++] = sum_of((const uint32_t *)what[0]);
		return good;
	}
	NAND_WRONG->magic = WRONG;
	NAND_WRONG->said = (uint8_t)said;
	stop(NOT_KEPT);
	return 1;
}

/* What `watch` is in a trial. Afterwards the driver is to know what is in the flash, and not what would be: no table is in memory any more. */
ONCE static uint32_t trial(int when, const uint32_t *what, uint32_t r)
{
	struct nand_look *all = NAND_LOOK;
	int only = nand_writes == NAND_TRIES;
	if (when == READ)
		return only ? as_tried(what, r) : r;
	if (when == BEFORE)
		return before(what);
	if (when == AFTER)
		return (uint32_t)look_back(what, (int)r);
	if (when == BEGIN) {
		if (all->magic != TRYING) { /* the first one, or a song has used the memory */
			memset(all, 0, sizeof(*all));
			all->magic = TRYING;
		}
		memcpy(all->zones, (void *)ZONE(0), sizeof(all->zones));
		return 0;
	}
	all->turn++;
	all->first = all->steps;
	if (!only)
		return nand_notes.why ? 0 : r; /* it does not start anew for what is written down there */
	memcpy(places, all->zones, sizeof(places));
	forget();
	tail.next = failed = closed = spent = 0;
	look_only(0);
	return 0;
}

/* The safety net leads to USB recovery if the boot program waits for ever, which some damage can bring about that nothing here prevents: see
 * docs/dev/store.md. Without it nothing is ever written. The boot program has only just started this system, and all of it is still in memory: the net begins
 * with its name and a number, that is negative for one that is only being tried. That one looks after a start only if a computer has left a number in
 * memory before (COUNT in os/boot/net.h), and when all went well it leaves none: 0, and the same with every bit turned round. For a trial this is enough, as
 * tools/player.py leaves a number before each of its starts. For every day it is not. The first to ask is the start, before anything else is loaded there. */
#define NET   ((const char *)0x110700)
#define COUNT ((const uint32_t *)0x137da0)
/* For a trial: how many pages of the disk say that they are another one than they are read as? All that the map and the logs name are looked at, as songs are read, until that time comes. page: memory.
 * found: so many were looked at, and so many are others; 0; chip, block and page of the first of these, and what that says; 0; so many cannot be read, and the first of those: after a cut in the
 * power that is the one which shares its cells with the last page */
AT_TRIAL void nand_strays(uint32_t *page, uint32_t until, uint32_t *found)
{
	uint32_t block;
	uint16_t extra[4] = { 0 };
	memset(found, 0, 8 * 4);
	for (uint32_t zone = 0; nand_sectors && zone < ZONES; zone++) {
		load_logs(zone);
		for (uint32_t i = 0; i < 2 * PARTS(zone) * 256u; i++) {
			log_of((uint16_t *)LOGS, i / 2, &block);
			if (!(i & 1))
				block = *in_map(zone, i / 2);
			for (uint32_t at = 0; block < BLOCKS && at < PER_BLOCK; at++, found[0]++) {
				uint32_t what[4] = { (uint32_t)page, (uint32_t)extra, block | at << 16, zone | 0x40000 };
				int r = reading(what);
				if (!(at & 15))
					wdt_feed();
				if ((int32_t)(clock_ms() - until) > 0)
					return;
				if (r == 255)
					break;
				if (!r && !found[6]++)
					found[7] = PLACE(zone, what[2]);
				if (r != 1 || (i & 1 && extra[0] >> 12 == 13) || says_it(zone, extra, i / 2, i & 1 ? extra[2] & 0xfff : at) || found[1]++)
					continue;
				found[3] = PLACE(zone, what[2]);
				found[4] = extra[0] | (uint32_t)extra[1] << 16;
			}
		}
	}
}

/* The first sector of the disk in this chip; 0 if it is the first one, or not there */
AT_TRIAL uint32_t nand_chip(uint32_t zone)
{
	return zone && zone < ZONES ? sector_of(zone, 0, 0) - base : 0;
}

ONCE void nand_try(int how)
{
	static const char told[] START_TABLE = "Nocturne net"; /* boot/net_entry.S */
	if (!net)
		net = memcmp(NET, told, 12) || (NET[15] & 0x80 && (!trial_on || COUNT[0] || ~COUNT[1])) ? NO_NET : 1;
	if (net > 1 && how != NAND_READS && how != NAND_TRIES) {
		nand_notes.why = net;
		how = NAND_READS;
	}
	nand_writes = (uint8_t)how;
	watch = how < NAND_TRIES ? 0 : trial;
}

AT_TRIAL void nand_tried(void)
{
	const struct nand_step *last = &nand_notes.last;
	uint32_t kind = last->extra[0] >> 12;
	if (nand_notes.why != NOT_KEPT || last->what != 1 || (kind != 9 && kind != 11 && kind != 12))
		return;
	worn = PLACE(last->zone, last->block);
	watch = 0;
	closed = 1;
	nand_aside();
}

/* What the first page of a block says, if that is not what the map says of it: number, or none */
AT_TRIAL static void look_at(uint32_t zone, uint32_t block, uint32_t number)
{
	struct nand_look *all = NAND_LOOK;
	uint16_t extra[4] = { 0 }, *to = all->page[all->pages];
	uint32_t what[4] = { SCRATCH, (uint32_t)(extra + 2), block, zone | 0x20200 };
	int r = says(zone, block, extra);
	wdt_feed();
	if (r == 255 && number != 0xffff)
		all->blank[zone][block / 32] |= 1u << block % 32;
	else if ((r != 1 || number == 0xffff || extra[0] != OF_BLOCK(zone) || extra[1] != number) && ++all->pages <= NAND_PAGES) {
		read_page(what);
		to[0] = (uint16_t)(zone << 12 | block);
		to[1] = (uint16_t)r;
		memcpy(to + 2, extra, sizeof(extra));
	}
}

AT_TRIAL static int too_late(uint32_t until, uint32_t at)
{
	struct nand_look *all = NAND_LOOK;
	if ((int32_t)(clock_ms() - until) <= 0)
		return 0;
	forget();
	all->first = (uint16_t)at;
	all->magic = LATE;
	return 1;
}

AT_TRIAL void nand_look(uint32_t most)
{
	struct nand_look *all = NAND_LOOK;
	uint32_t known[64], used[2048 / 4], until = clock_ms() + most;
	if (!nand_sectors || BLOCKS > 2048 || PER_PAGE < 4)
		return;
	if (all->magic != TRYING)
		all->steps = 0;
	all->magic = 0;
	all->runs = all->pages = all->patched = 0;
	for (int i = 0; i < PATCHES; i++)
		all->patched += patch[i].at > 0;
	all->doubt = closed < 0 ? closed : all->patched ? NAND_LOST_LOG : 0;
	memset(all->blank, 0, sizeof(all->blank));
	memcpy(all->tables, (void *)0x203600, sizeof(all->tables));
	for (uint32_t zone = 0; zone < ZONES; zone++) {
		uint32_t before = 0;
		if (!all->doubt)
			all->doubt = (int8_t)in_doubt(zone, used);
		if (!load_logs(zone)) /* else it would be shown the one of another chip */
			memset((void *)LOGS, 0, sizeof(all->lists[zone]));
		if (all->patched) /* the block that is to get it may still be called empty */
			uses(zone, (uint8_t *)used);
		memcpy(all->lists[zone], (void *)LOGS, sizeof(all->lists[zone]));
		memset(known, 0, sizeof(known));
		for (uint32_t n = 0; n < PARTS(zone) * 256u; n++) {
			if (too_late(until, zone << 12 | n))
				return;
			uint32_t block = *in_map(zone, n);
			if ((!n || block != (before == 0xffff ? before : before + 1)) && ++all->runs <= NAND_RUNS) {
				all->run[all->runs - 1][0] = (uint16_t)(zone << 12 | n);
				all->run[all->runs - 1][1] = (uint16_t)block;
			}
			before = block;
			if (block < BLOCKS) {
				known[block / 32] |= 1u << block % 32;
				look_at(zone, block, n);
			}
		}
		for (uint32_t block = 0; block < BLOCKS; block++)
			if (!(known[block / 32] >> block % 32 & 1)) {
				if (too_late(until, zone << 12 | 0x800 | block))
					return;
				look_at(zone, block, 0xffff);
			}
	}
	forget();
	all->magic = LOOKED;
}

#include "nandplace.h"
