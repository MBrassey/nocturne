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
 * more is put aside (retire()). It is not marked as bad, as one might expect: that too would be one good block less. If it was one of the blocks with
 * the lists, the boot program must not run before that: it would wait for such a list forever.
 * With a weak battery a good chip refuses things as well. Then no block is put aside, and until the battery is charged the storage is only read.
 *
 * The boot program has a flaw of its own. A log whose pages are all in order becomes the block itself when it is full,
 * and is not copied. If the power goes away when only one page or none is missing, the boot program does that at the
 * next start, but does not note it down anywhere, and 8 MB are gone. So no log gets that far: with two pages to go it
 * takes the old block's place, and what follows is written into the block (the tail, below). Until then those two are
 * still in the old block, and are taken from there if nothing follows, or after a cut.
 *
 * More of this, and what the tests do to it: docs/dev/store.md */
#include <string.h>
#include "nand.h"
#include "player.h"
#include "audio.h"
#include "hw.h"
#include "crash.h"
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
#define IMAGE_LIST R32(0x2037bc)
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
#define TABLE     ((uint16_t *)R32(LOG_TABLE + 4)) /* for each page of the block: where in the log, 0xffff not there */
#define PART(i)   (0x203790u + 12 * (i)) /* the parts of the map in memory: the same; which; block, page; where */
#define MAP(i)    ((uint16_t *)R32(PART(i) + 8))
#define PARTS(z)  R8(ZONE(z) + 14)
#define LOGS      R32(0x203684) /* of the zone in memory: 14 times block, its log, last page, age; 40 empty blocks */
#define LOGS_OF   R8(0x203690)  /* that zone, and bit 3 */
#define LAST_BLOCK R16(0x20369a) /* the last one of the image that had to be read from its second copy */

extern uint32_t __stack_bottom[];
uint32_t nand_sectors;
static uint32_t base;
static uint8_t ours, bad;      /* ours: the copy is checked and adjusted; bad: what was just read could not be corrected, 2 = and it was the table of a log */
static uint8_t writing, failed; /* failed: this save is over, and from there on nothing was changed */
static uint8_t closed;          /* what nand_closed() says */
#define PLACE(zone, at) ((uint32_t)(zone) << 28 | (at)) /* at: block and page << 16. 0 = none: that is the boot program */
#define SAME_BLOCK(a, b) !(((a) ^ (b)) & 0xf000ffffu)
#define DOUBT 0x08000000u        /* with a place: the battery was so weak that this says nothing about the block, only about the page */
static uint32_t worn;            /* what was refused */
static uint8_t low;              /* ..with a weak battery */
static uint32_t refused;         /* at the start: what was refused before */
static uint32_t unread;          /* the page of data that could not be read just now */
static uint32_t weak;            /* a block with a page that cannot be read: to be used again as the last one */
static uint32_t fresh;           /* one that nothing was ever written to, and that is still to say what it is */
static uint8_t spent;            /* too many blocks are worn: from now on it is only read */
#define PATCHES 12
static struct { uint8_t of, at; uint16_t is; } patch[PATCHES]; /* while it is only read: what a list of logs should say, and does not. See stray_logs(). of: chip + 1 */
static uint8_t moving;           /* one of the lists, to another block. Until all of it is there, the old one counts: see renew() */
static uint32_t places[20];      /* the driver's notes of each chip, as they were when the lists in the flash were right the last time: where those are */
uint8_t nand_writes;
static uint8_t net;              /* is there one? nand_try() */
struct nand_notes nand_notes __attribute__((section(".bss.notes")));

#define SELDOM __attribute__((section(".more")))
#define ONCE AT_START
#define THEIRS(at) ((at) + MOVED + 1)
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
#define in_directory(i)        ((int (*)(uint32_t))THEIRS(0x1156c4))(PART(i)) /* where the part is now */
#define end_of_log(log, block, times) ((void (*)(uint32_t, uint32_t, uint32_t, uint32_t))THEIRS(0x115b22))(LOGS, log, block, times) /* its block is an empty one */
#define last_page(zone, block) ((uint32_t (*)(uint32_t, uint32_t, uint32_t, uint32_t))THEIRS(0x116232))(zone, block, 0x203770, THEIRS(0x114af6)) /* 0xffff: it is empty */

/* The empty blocks of the zone in memory, and how often each was emptied. OLD: not yet, only not in use any more. */
#define LOGS_MOST 14
#define EMPTY     40
#define empty     ((uint16_t *)LOGS + 64)
#define emptied   ((uint16_t *)LOGS + 64 + EMPTY)
#define NOTES_OF_LOGS (64 + 2 * EMPTY)
#define OLD       0x8000u
#define NEVER     0x7fffu /* worn: only when there is no other */
#define SPENT     0x7ffeu /* and with it the whole storage: from now on it is only read */
#define SPARE     0x7ffdu /* kept for the driver's lists */
#define TIMES     0xfffu  /* a number of times never reaches those, whatever an unfinished page says; from 0x1001 on the driver would
                           * move its lists to where the boot program does not find them */
#define FEWEST    (LOGS_MOST + 3) /* logs and empty blocks that are not worn: with all logs, the spare and two others */
#define WEAK      0xffeu  /* the last one of those that are not worn */
#define TRIES     4       /* so many worn blocks one after the other */
#define FRONT     (64u + BLOCKS / 256u) /* so many blocks of a zone the boot program searches for its lists */
#define ASIDE     0x4000u /* a worn block says of itself that it is this one of the disk, and its own number more. The boot program keeps
                           * such a one: it counts as good and in use, but as the disk ends long before, it is in no table */
#define THERE     (count(LOGS, 8, 16) + count(LOGS + 128, 2, EMPTY)) /* logs and empty blocks */
#define ENOUGH    26      /* so many of those: with fewer the boot program makes its tables anew, and the disk smaller */

/* The end of a block that was a log until now. next: the first page it still lacks, or 0. */
#define TAIL (PER_BLOCK - 2u)
static struct {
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
 * corrected() afterwards sees MANY or more only if the crystal's clock says so. If that does better in more than one page of 17, or in eight in a row, the
 * player goes on without the higher clock until the next start.
 * What a page says of itself is asked by the crystal's clock at once, as most pages are empty that a start looks at. It goes to SCRATCH.
 * In between the clock is the crystal's: all that belongs to writing goes by it, which has always ended here (went()), and the speed of the processor may
 * change (speed.c). */
#define take_fastest() ((void (*)(void))THEIRS(0x1153f2))()
#define SECOND_TRIES R8(0x20369c) /* 0: none, the driver gives up at once */
static int read_page(const uint32_t *what)
{
	uint32_t again = REC->again; /* how many, and above that sixteen for each of them, less one for each good page */
	int fast = what[0] != SCRATCH && again < 0x8000;
	if (fast) {
		uint8_t tries = SECOND_TRIES;
		take_fastest();
		SECOND_TRIES = 0;
		int r = read_it(what);
		SECOND_TRIES = tries;
		STORAGE_CLOCK = BY_CRYSTAL;
		if (r == 1 && corrected() < MANY) {
			if (again > 0xff)
				REC->again = (uint16_t)(again - 0x100);
			return r;
		}
	}
	int r = read_slowly(what);
	if (fast && r == 1 && corrected() < MANY) /* else it is the page, and not the clock */
		REC->again = (uint16_t)(again + 0x1001);
	return r;
}

/* Something is not as it should be, and from here on nothing is changed. The first reason stays in the notes, with the last step. */
enum { FORBIDDEN = 1, NOT_EMPTY, LIST_REFUSED, PAGE_REFUSED, DIRECTORY_FULL, OLD_LIST, NOT_EMPTIED, NO_TABLE, NO_MARK, DAMAGED, NOT_KEPT, NO_NET };
static void stop(uint8_t why)
{
	if (!nand_notes.why)
		nand_notes.why = why;
	failed = 1;
	closed |= why == LIST_REFUSED || why == OLD_LIST || why == DAMAGED || why == FORBIDDEN ? 3 : 1;
}

/* A damaged table: the driver would wait there forever, or look for a page that does not exist. After something was refused, what is in memory is wrong
 * anyway, and goes: forget(). */
static void damaged(void)
{
	bad |= 1;
	if (!writing || !failed)
		stop(DAMAGED);
}

/* Putting something in order can take seconds, and may be ended by a button: then this is not 0, and the copy is dropped */
int (*nand_hurry)(void);
static uint8_t can_wait;
static uint32_t halfway; /* block, and the page that is not written any more */
SELDOM static int hurried(void) { return can_wait && nand_hurry && nand_hurry(); }

/* In a trial it is asked what a page seems to hold; before a step, if it is to be left out; and after it, if it went well (trial(), far below).
 * Otherwise 0. what: the request for the driver, r: its answer, or that of the chip */
enum { BEGIN, READ, BEFORE, AFTER, END };
static uint32_t (*watch)(int when, const uint32_t *what, uint32_t r);

static int reading(const uint32_t *what)
{
	if ((uint8_t)what[3] >= ZONES || (uint16_t)what[2] >= BLOCKS) { /* for a chip that does not exist the driver would select none, or several */
		damaged();
		return 0;
	}
	if (what[2] >> 16 >= PER_BLOCK) { /* so says a log's table that could not be read */
		bad |= 1;
		return 0;
	}
	int r = read_page(what);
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
	if (nand_notes.why)
		return;
	*step = (struct nand_step){ .what = what, .zone = (uint16_t)zone, .block = (uint16_t)at, .page = (uint16_t)(at >> 16), .caller = caller };
	if (extra)
		memcpy(step->extra, extra, sizeof(step->extra));
}

/* The list of a chip. 0 = it cannot be read, and nobody may take what is in memory then for it */
SELDOM __attribute__((noinline)) static int load_logs(uint32_t zone)
{
	uint8_t before = bad;
	int there;
	bad = 0;
	((int (*)(uint32_t))THEIRS(0x115ae6))(zone);
	there = !bad;
	if (!there)
		LOGS_OF |= 7;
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

static uint32_t sum_of(const uint32_t *page)
{
	uint32_t sum = 0;
	for (uint32_t i = 0; i < PER_PAGE * 128u; i++) {
		sum ^= page[i];
		sum = (sum << 13 | sum >> 19) * 5 + 0xe6546b64;
	}
	return sum;
}

/* The last step of all, and is it there? A page of data comes back to where it was; of the driver's lists only the first KB counts, and what follows
 * them in memory are its variables. 0 = no. The sum is as good as a comparison: there is no memory for the page twice. */
SELDOM static int write_out(uint32_t *what)
{
	uint16_t there[4];
	const uint32_t *from = (uint32_t *)what[0], *to = (uint32_t *)SCRATCH;
	uint32_t data = (*(uint8_t *)(what[1] + 1) >> 4) < 9, sum = data ? sum_of(from) : 0;
	if (watch && watch(BEFORE, what, 0))
		return 1;
	program_page(what);
	int good = went(what);
	if (watch && good)
		return 1;
	breathe();
	for (int i = data ? 0 : 2; good && i >= 0; i -= 2) { /* one extra word comes with each sector, and there are four */
		uint32_t back[4] = { data ? what[0] : SCRATCH, (uint32_t)(there + i), what[2], (uint8_t)what[3] | (uint32_t)i << 8 | (data ? PER_PAGE : 2u) << 16 };
		int r = read_page(back);
		good &= i ? r != 0 : r == 1;
	}
	breathe();
	for (uint32_t i = 0; !data && i < 256; i++)
		sum |= from[i] ^ to[i];
	if (good && !memcmp(there, (void *)what[1], 8) && sum == (data ? sum_of(from) : 0))
		return 1;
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

/* Before a new log begins, the driver looks at the first page of the old block: if that is empty, it puts a mark there, by
 * which the boot program knows the block. Empty is also one that was not emptied completely, or has only a mark that was not finished: with no
 * page after it there was never anything else in it. */
SELDOM static int first_page(uint32_t zone, uint32_t block, uint16_t *extra)
{
	uint16_t second[4] = { 0 };
	uint32_t what[4] = { SCRATCH, (uint32_t)(extra + 2), block, zone | 0x20200 };
	reading(what); /* two of the extra bytes come with each sector: the last four */
	int r = says(zone, block, extra), next = says(zone, block | 0x10000, second);
	if (r == 255 || ((r || next != 255) && extra[0] == OF_BLOCK(zone)) || (next == 1 && second[0] == OF_BLOCK(zone)))
		return r;
	clear(zone, block); /* if that fails, it does not take the mark either */
	return 255;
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
	if (r == 255 && LIST_THERE(what[0])) /* the boot program has written it, and does not look whether the chip has taken it */
		r = 0;
	for (int i = 0; i < PATCHES; i++)
		if (patch[i].of == (uint8_t)what[3] + 1u && at == R32(ZONE(patch[i].of - 1u) + 4) && what[0] != SCRATCH) /* its list of logs */
			((uint16_t *)what[0])[patch[i].at] = patch[i].is;
	if (!r && what[0] != SCRATCH) {
		if (unfinished(what))
			r = 255;
		else {
			bad |= 1;
			if (!LIST_THERE(what[0]))
				unread = PLACE((uint8_t)what[3], what[2]);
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
 * data before them, and a table in between may name one of them. 0 = it cannot be made */
SELDOM static int table_again(const uint32_t *what, int ordered)
{
	uint16_t extra[4];
	uint32_t zone = (uint8_t)what[3], block = (uint16_t)what[2], table = 0, end = (what[2] >> 16) + 1;
	for (; end; end--) {
		int r = says(zone, block | (end - 1) << 16, extra), data = r == 1 && extra[0] >> 12 == 4;
		if (data && entire(zone, block | (end - 1) << 16, extra))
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
	if (nand_writes != NAND_TRIES && !is_table(r, (uint16_t *)what[1], (uint32_t *)what[0]))
		bad = table_again(what, 0) ? before : 2;
	return r;
}

/* The same for the image: every block of it is there twice, and only the last try counts. */
static int image_page(uint32_t *what)
{
	int r = read_page(what);
	bad = !r;
	return r;
}

/* A page with too many wrong bits is read again with other levels: Intel's chips up to 7 times, others more, each up to 12 ms. The sound
 * cannot wait for all of that, so it has its turn before each; only the sound, as others might want to read the flash. */
SELDOM static void next_try(uint32_t n, const uint32_t *what)
{
	audio_pump();
	((void (*)(uint32_t, const uint32_t *))THEIRS(0x116344))(n, what);
}

/* One of the lists has been refused: none of this chip counts any more, and with the next start the boot program makes them all anew. But in the same blocks,
 * without a look whether these take anything, and for some of the first chip it then waits for ever. nand_aside() sees to that, but if the power goes away
 * before, nobody does. So the block says at once that it is worn, and the directory no longer names it: some 30 ms instead of seconds. */
SELDOM static void at_once(uint32_t zone, uint32_t block)
{
	uint32_t first = worn, directory = R32(ZONE(zone)), *any = (uint32_t *)CACHE;
	uint16_t extra[4] = { OF_BLOCK(zone), (uint16_t)(ASIDE + block), 0, NEVER };
	if (low || watch)
		return;
	if (block != (uint16_t)directory && directory >> 16 < PER_BLOCK - 1u)
		save(zone, directory + 0x10000, extra, any);
	if (clear(zone, block) && !save(zone, block, extra, any))
		clear(zone, block); /* half a page could look like a bad block */
	worn = first;
}

#define CALLED_AT (uint32_t)__builtin_return_address(0) - MOVED - 5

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
		extra[0] = OF_BLOCK(zone);
		extra[1] = tail.of;
		extra[2] = (uint16_t)((extra[2] & 0xf000) | page);
		if (at == 0x114250 && !page)
			extra[2] -= 0x1000;
		note(1, zone, what[2], extra, at);
		if (hurried()) {
			halfway = what[2];
			failed = 1;
			return 1;
		}
	}
	int kind = extra[0] >> 12, there = look(zone, what[2]);
	if (bad && kind == 4 && !merging) { /* the rest of the page cannot be read: better no change than a wrong one that looks right */
		if (bad > 1)
			stop(NO_TABLE);
		failed = 1;
		return 1;
	}
	nand_notes.last.there = (uint8_t)there;
	if (there != 255) /* the lists are wrong */
		stop(NOT_EMPTY);
	else if (!write_out(what)) {
		stop(kind >= 9 && kind <= 12 && !moving ? LIST_REFUSED : PAGE_REFUSED);
		if (closed > 1)
			at_once(zone, block);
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
	if (at == 0x11576a) /* its directory is full: what the driver does then destroys it. renew() does not let it come to that */
		stop(DIRECTORY_FULL);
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
ONCE static void call(uint32_t at, uint32_t fn) { go(at, fn, 0xd000); }

/* 0 = the copy is the version known, and ready to be called */
ONCE static int adjust(void)
{
	static const uint16_t addresses[] START_TABLE = { 0x61f8, 0x63bc, 0x63c0 };
	static const uint16_t marks[] START_TABLE = { 0x3cfc, 0x3ec0, 0x44c6, 0x451e, 0x45b0 }; /* too early: a new log, a page in a log, merging */
	static const uint32_t sums[] START_TABLE = { /* of each 1 KB */
		0x0e625545, 0xc7932e39, 0x63c2033e, 0x81f4ad0d, 0xea62f122, 0xd1f2b1c9,
		0x86232a2b, 0x24977dac, 0x7f197716, 0xb6b9029b, 0xf96da729 };
	uint32_t sum = 0;
	if (W(FROM) != 0x7a024991)
		return 1;
	for (uint32_t a = FROM; a < FROM + BYTES - NOTES;) {
		uint32_t i = (a - FROM) / 1024;
		sum = (sum << 5 | sum >> 27) ^ W(a);
		a += 4;
		if (!((a - FROM) & 1023) || a == FROM + BYTES - NOTES) {
			if (sum != sums[i])
				return 20 + (int)i;
			sum = 0;
		}
	}
	if (!PER_PAGE || PER_PAGE > 64)
		return 30;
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
	for (int i = 0; i < 5; i++) {
		H(0x110000 + marks[i]) = 0xbf00;
		H(0x110002 + marks[i]) = 0xbf00;
	}
	W(0x115d18) = (uint32_t)page;
	go(0x114c44, (uint32_t)program, 0x9000);
	go(0x114698, (uint32_t)erase, 0x9000);
	call(0x11563a, (uint32_t)program_table);
	H(0x1144ee) = 0x2021; /* "more than 32 pages in the log": never only a new log from the old one, which looks like it */
	H(0x1144f0) = 0xbf00;
	H(0x115216) = 0x4770; /* messages */
	H(0x115b7a) = 0xbd70; /* a block number that cannot be: go on instead of repeating the message */
	go(0x114af6, (uint32_t)page, 0x9000);
	H(0x114ad0) = 0x4691; /* a page that stays wrong in one KB, while another one can be read at last with other levels: that does not make it a good one */
	call(0x11557c, (uint32_t)table_page);
	call(0x114768, (uint32_t)image_page);
	call(0x1147ce, (uint32_t)image_page);
	call(0x115cd2, (uint32_t)damaged);
	H(0x115cd6) = 0xe004; /* on */
	__asm__ volatile("dsb\n isb");
	ours = 1;
	return 0;
}

/* A recording comes in pieces of a few KB. Each would take a page of its own, so they wait in memory lent for that until a page
 * is complete, or until what waits is to be kept for sure. */
static uint8_t *lent;
static uint32_t next, held; /* where the next piece belongs, and how many sectors before it wait */

SELDOM static void forget(void);
SELDOM static void remember(void);

/* Only for a system that reads. The boot program believes what a page says of itself even if the rest of it was never finished, and writes a table that names it.
 * undo() does not, but that is only there if something may be written. If it is the last page of data in its log, nobody has been told that it was
 * saved, and what was there before counts. 1 = from now on it does */
SELDOM __attribute__((noinline)) static int without(uint32_t at)
{
	const uint16_t *logs = (uint16_t *)LOGS;
	uint32_t zone = at >> 28, last = instead_next;
	if (!at || nand_writable() || !load_logs(zone))
		return 0;
	for (uint32_t log = 0; log < LOGS_MOST; log++, logs += 4) {
		uint32_t what[4] = { (uint32_t)TABLE, 0, logs[1] | (uint32_t)logs[2] << 16, zone };
		if (logs[0] == 0xffff || logs[1] != (uint16_t)at || logs[2] == 0xffff)
			continue;
		if (!table_again(what, in_order(zone, log)) || instead[last].end > (at >> 16 & 0xfff))
			return 0;
		not_in_order(zone, log);
		remember();
		return 1;
	}
	return 0;
}

/* One flash page at a time: interrupts are off inside, and the sound needs its turn. */
int nand_read(uint32_t lba, uint32_t count, void *buf)
{
	uint8_t *p = buf;
	if (!nand_sectors || lba >= nand_sectors || count > nand_sectors - lba)
		return -1;
	lba += base;
	uint32_t left_out = 0;
	while (count) {
		uint32_t n = PER_PAGE - IN_PAGE(lba);
		if (n > count)
			n = count;
		bad = 0;
		unread = 0;
		if (((int (*)(uint32_t, void *, uint32_t))(0x113ac8 + MOVED + 1))(lba, p, n) || bad) {
			forget(); /* a part of the map that could not be read would pass for the one that was in its place */
			if (unread == left_out || !without(left_out = unread))
				return -1;
			continue;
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
		if (empty[i] != 0xffff && !(emptied[i] & OLD) && emptied[i] >= SPENT) {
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
 * 1 = there is one */
ONCE static int keep_spare(void)
{
	int found = EMPTY;
	for (int i = 0; i < EMPTY; i++) {
		if (emptied[i] == SPARE)
			return 1;
		if (empty[i] < FRONT && emptied[i] < (found < EMPTY ? emptied[found] : SPARE))
			found = i;
	}
	if (found == EMPTY)
		return 0;
	emptied[found] = SPARE;
	return 1;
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

/* Puts the worn block aside, whatever is in it (ASIDE). It stays in the list of the empty ones, as the last to be used. Marked as
 * bad is only one that cannot be emptied, or else what is in it would come back one day, or that does not even keep these few
 * bytes. If the disk would be smaller for that, the block stays as it is, and the storage is not written any more: then the boot program neither
 * looks into the blocks nor counts them. With a weak battery it may be as good as any other, and is at most emptied.
 * 1 = the list of the empty ones has changed, in memory. worn: a block with a list that has refused something meanwhile */
ONCE static int retire(uint32_t *page)
{
	uint32_t zone = worn >> 28, block = (uint16_t)worn, mine = EMPTY;
	uint16_t extra[4];
	int aside = 0, enough = 1;
	for (uint32_t i = 0; (LOGS_OF & 7) == zone && i < EMPTY; i++)
		if (empty[i] == block)
			mine = i;
	worn = 0;
	if (low || mine == EMPTY || forbidden(zone, block)) /* in use: what has been refused there is found, and copied, before it is one of these */
		return 0;
	for (int tries = 0; tries <= TRIES && !aside; tries++) {
		int bad_mark = tries == TRIES || !clear(zone, block);
		if (low || (bad_mark && !(enough = enough_without(zone, block)))) /* that takes seconds */
			break;
		extra[0] = bad_mark ? 0 : OF_BLOCK(zone);
		extra[1] = (uint16_t)(ASIDE + block);
		extra[2] = 0;
		extra[3] = NEVER;
		save(zone, block, extra, page); /* it may say no and still know what it is */
		if (bad_mark)
			break;
		extra[1] = 0;
		aside = says(zone, block, extra) != 255 && extra[0] == OF_BLOCK(zone) && extra[1] == ASIDE + block;
	}
	worn = 0;
	if (low)
		return 0;
	emptied[mine] = enough ? NEVER : SPENT;
	for (int k = 0; k < TRIES; k++)
		if (!gone[k]) {
			gone[k] = PLACE(zone, block | !enough << 16);
			break;
		}
	return 1;
}

/* One of the lists needs another block: the old one has refused something, or it cannot be read. At the next start the boot program makes all of them anew,
 * each in the block that says of itself that it holds this one, be it right or wrong. If there is none it takes the first empty one: that could be the old
 * block again, and if that takes nothing any more, for ever. So another block says that it holds this list, with a wrong sum.
 * is: what the list says of itself, see in_use(). aside: the chip has refused something there; else the power may have gone away with it, and the
 * block becomes an empty one like others. If there is no empty block in the front, the boot program moves the first one with data out of there, and that could
 * be the one put aside: so then it is better marked as bad. */
ONCE static void replace(uint32_t zone, uint32_t block, uint32_t is, int aside, uint32_t *page)
{
	uint16_t extra[4];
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
		extra[1] = (uint16_t)~check_sum(page, 1024);
		if (last >> 16 < PER_BLOCK || clear(zone, last = at))
			save(zone, last, extra, page);
	}
	extra[1] = (uint16_t)~check_sum(page, 1024);
	extra[3] = 0;
	for (uint32_t at = 0; at < FRONT && !found; at++)
		if (at != block && look(zone, at) == 255) {
			extra[0] = (uint16_t)(0xff | (is | zone) << 8);
			extra[2] = (uint16_t)(is >> 16);
			found = save(zone, at, extra, page);
			if (!found) /* half a page could look like a bad block */
				clear(zone, at);
		}
	R16(PART(3) + 4) = 0xffff; /* the block with the list of the image is forbidden else */
	if (low)
		return;
	extra[0] = OF_BLOCK(zone);
	extra[1] = (uint16_t)(ASIDE + block);
	extra[2] = 0;
	if (!clear(zone, block) || (!found && enough_without(zone, block)))
		extra[0] = 0;
	else if (found && !aside)
		return;
	if (!save(zone, block, extra, page) && extra[0])
		clear(zone, block);
}

/* What the driver has in memory is not to be relied on: it takes everything from the flash again, as it was when the lists were right the last time.
 * If they have been marked since, the map cannot be read; but nothing wrong is read. */
SELDOM static void forget(void)
{
	memcpy((void *)ZONE(0), places, sizeof(places));
	LOGS_OF = (LOGS_OF | 7) & ~8;
	R8(LOG_TABLE) &= ~8;
	R8(LOG_TABLE + 1) = 0xff;
	R32(WAITING) = NOTHING;
	for (int i = 0; i < 3; i++) {
		R8(PART(i)) &= ~8;
		R8(PART(i) + 1) = 0xff;
	}
}

/* The page that is being put together is on the stack, the only free memory of that size in reach of the flash. Below
 * it there has to be enough for the driver and an interrupt. */
#define ROOM_FOR(page) ((uint32_t)(page) > (uint32_t)__stack_bottom + 2000 && PER_PAGE * 512u <= sizeof(page))

/* Everything that writes begins and ends with these. */
SELDOM static void begin(uint32_t *page)
{
	if (watch)
		watch(BEGIN, 0, 0);
	CACHE = (uint32_t)page;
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

/* The driver empties a block of its lists when it is full, and goes on there. Meanwhile no list is valid, and if the power goes away
 * with one of the first two pages, the block may look bad. So before that, or when only the first page is there, the list
 * moves to the spare one, past the first pages, while the old one still counts. Only as long as nothing has changed: a list
 * and the map that do not belong together are worse than none. For the same reason the old one is emptied at once: of two that
 * look right, the boot program takes the one it finds first.
 * n: a part of the map in memory, or LIST; least: so many pages have to be left. A merge takes four, the end of a tail two, and two more the
 * start after a cut, which comes to this only when it has emptied what is to be emptied. */
#define LIST 3u
SELDOM static void renew(uint32_t zone, uint32_t n, uint32_t least)
{
	uint32_t at = n < LIST ? PART(n) : ZONE(zone), i = 0;
	while (i < EMPTY && emptied[i] != SPARE)
		i++;
	if (failed || i == EMPTY || (R16(at + 6) && PER_BLOCK - 1u - R16(at + 6) >= least))
		return;
	/* With a part, the directory changes: as long as there is room in its block. That is 64000 merges. */
	if (n < LIST && R16(ZONE(zone) + 2) + 2 >= PER_BLOCK)
		return;
	/* If the power went away right here before, there are two lists, and the boot program may have taken the old one. */
	if (look(zone, empty[i]) != 255 && !clear(zone, empty[i])) {
		stop(NOT_EMPTIED);
		return;
	}
	uint16_t old = R16(at + 4);
	R16(at + 4) = empty[i];
	R16(at + 6) = 0xffff;
	empty[i] = old; /* not yet: but if the power goes away before that, the start looks at it */
	emptied[i] = SPARE;
	moving = 1;
	if (n < LIST) {
		write_part(n);
		part_changes(n);
		write_tables();
		moving = 0;
		logs_change(zone); /* before the directory: it still calls the new block empty */
		in_directory(n);
	} else {
		write_logs(zone);
		logs_change(zone);
	}
	write_tables();
	moving = 0;
	remember();
	if (!failed && !clear(zone, old)) /* that one must not be found by the boot program */
		stop(OLD_LIST);
}

/* Before the map is changed in this part of it: room in the lists. The one for the logs comes first, as the part takes two pages of it. 1 = go on */
SELDOM static int room_for(uint32_t zone, uint32_t part)
{
	renew(zone, LIST, 10);
	renew(zone, part, 8);
	return !failed;
}

/* All tables that have changed, and the list of logs */
SELDOM static void write_lists(uint32_t zone)
{
	logs_change(zone);
	write_tables();
	remember();
}

#define NO_BLOCK 0xfffeu /* stands for an empty one: see after_anew() */
ONCE static void is_used(uint8_t *used, uint32_t block)
{
	if (block < BLOCKS)
		used[block] = 1;
}

ONCE static int uses(uint32_t zone, uint8_t *used) /* 1 for each block of this chip that is in a table. 1 = the list of the empty ones was wrong */
{
	const uint16_t *logs = (uint16_t *)LOGS, *image = (uint16_t *)IMAGE_LIST;
	int news = 0;
	memset(used, 0, BLOCKS);
	is_used(used, R16(ZONE(zone)));
	is_used(used, R16(ZONE(zone) + 4));
	for (uint32_t i = 0; i < LOGS_MOST; i++)
		if (logs[4 * i] != 0xffff)
			is_used(used, logs[4 * i + 1]);
	for (uint32_t n = 0; n < PARTS(zone) * 256u; n++) {
		uint32_t at = load_part(zone, n >> 8);
		is_used(used, R16(PART(at) + 4));
		is_used(used, MAP(at)[n & 255]);
	}
	if (!zone) {
		memset(used, 1, BOOT);
		is_used(used, R16(PART(3) + 4));
		for (uint32_t i = 0; i < IMAGE_BLOCKS; i++)
			is_used(used, image[i]);
	}
	for (uint32_t i = 0; i < EMPTY; i++) {
		if (empty[i] < BLOCKS && used[empty[i]]) {
			empty[i] = emptied[i] = 0xffff;
			news = 1;
		}
		is_used(used, empty[i]);
	}
	return news;
}

/* The other half of what a page says of itself: its number in the block, and in the first one how often that was emptied */
ONCE static int more_of(uint32_t zone, uint32_t at, uint16_t *extra)
{
	uint32_t what[4] = { SCRATCH, (uint32_t)(extra + 2), at, zone | 0x20200 };
	return reading(what);
}

/* A log that is in no table any more. When the boot program ends one at the start, it empties the old block, but the map in the flash goes on naming that one, and
 * nothing names the new one (docs/dev/store.md). So a block in no table is one of those if the map names a block for its piece of the disk that has nothing in
 * it, but for a mark, or the beginning of what come_back() has written there; or if that one cannot be read, as it did not get empty.
 * extra: gets what its first page says, old: the block in the map. 0 = no, there is nothing in it to be missed; UNSURE: nobody knows, better leave it as it is */
enum { STRAY = 1, STRAY_FROM_WORN, BROUGHT_BACK, UNSURE };
#define BACK 0x5354u /* so say pages that come_back() has written, all but the first */
ONCE static int is_stray(uint32_t zone, uint32_t block, uint16_t *extra, uint32_t *old)
{
	const uint16_t *logs = (uint16_t *)LOGS;
	uint16_t other[4];
	if ((says(zone, block, extra) != 1 && says(zone, block | 0x10000, extra) != 1) || extra[0] != OF_BLOCK(zone) || extra[1] >> 8 >= PARTS(zone))
		return 0;
	*old = MAP(load_part(zone, extra[1] >> 8))[extra[1] & 255];
	for (uint32_t i = 0; i < LOGS_MOST; i++)
		if (logs[4 * i] == extra[1])
			*old = 0xffff;
	if (*old >= BLOCKS)
		return 0;
	more_of(zone, block, extra);
	int last = look(zone, LAST_OF(*old)), first = says(zone, *old, other), r = more_of(zone, *old, other), newer = (uint16_t)(extra[2] - other[2]) >> 12;
	int sure = first == 1 && r == 1 && !memcmp(other, extra, 4);
	r = more_of(zone, *old | 0x10000, other);
	if (!r) /* the power went away with it */
		r = more_of(zone, *old | 0x20000, other);
	if (r != 1 && last != 1)
		return r && last ? STRAY : STRAY_FROM_WORN;
	if (r == 1 && other[3] == BACK && sure && (newer == 1 || newer == 4))
		return last == 1 ? BROUGHT_BACK : STRAY;
	return !sure || newer == 1 ? UNSURE : 0;
}

/* The table of a log from what its pages say */
ONCE static void order(uint32_t zone, uint32_t block, uint32_t last, uint32_t *page)
{
	uint16_t extra[4];
	memset(TABLE, 0xff, 1024);
	for (uint32_t at = block; at >> 16 <= last; at += 0x10000) {
		if (refused != PLACE(zone, at) && whole(zone, at, extra, page) == 1 && extra[0] >> 12 == 4 && (extra[2] & 0xfff) < PER_BLOCK)
			TABLE[extra[2] & 0xfff] = (uint16_t)(at >> 16);
		wdt_feed();
	}
}

/* What the table in memory names, one after the other into another block, and the rest from the old one. count: of the block. 1 = all of it is there */
ONCE static int copy(uint32_t zone, uint32_t from, uint32_t old, uint32_t to, uint32_t count, uint16_t *extra, uint32_t *page)
{
	if (!(extra[3] = (uint16_t)clear(zone, to)))
		return 0;
	for (uint32_t i = 0; i < PER_BLOCK; i++) {
		if ((TABLE[i] == 0xffff || whole(zone, from | (uint32_t)TABLE[i] << 16, 0, page) != 1) && (to == old || whole(zone, old | i << 16, 0, page) != 1))
			memset(page, 0xff, PER_PAGE * 512u);
		extra[2] = (uint16_t)((count & 0xf000) | i);
		if (!save(zone, to | i << 16, extra, page))
			return 0;
		extra[3] = BACK;
	}
	return 1;
}

/* Brings strays back, before anything else: with the first mark in a list the boot program would make the tables anew at the next start, and empty them.
 * The map is right as it is, and names an empty block: that one gets the pages, in order, and no table has to be changed. If that block does not take them,
 * another one that the tables call empty does, and look_at_empty() finds it. 1 = the list has changed.
 * The block that gets the pages counts as the old one of the log until account() has emptied that: whatever happens meanwhile, the boot program brings both together.
 * But not if the log has a page of the disk as its last one. Then it would merge the two while it does not know yet where to write to, and the number has to
 * be another one: with the difference of 4 it takes the new block, and empties the log. */
ONCE static int come_back(uint32_t zone, uint32_t *page)
{
	const uint8_t *used = (uint8_t *)page;
	uint16_t extra[4];
	uint32_t old;
	int news = 0, is = 0;
	if (BLOCKS > PER_PAGE * 512u)
		return 0;
	for (uint32_t block = 0; !failed; block++) {
		news |= uses(zone, (uint8_t *)page);
		while (block < BLOCKS && (used[block] || !(is = is_stray(zone, block, extra, &old)) || is >= BROUGHT_BACK)) {
			block++;
			wdt_feed();
		}
		if (block >= BLOCKS)
			break;
		uint16_t end[4];
		uint32_t count = extra[2] - (says(zone, LAST_OF(block), end) == 1 && end[0] >> 12 == 4 ? 0x4000u : 0x1000u);
		order(zone, block, PER_BLOCK - 1u, page);
		R8(LOG_TABLE + 1) = 0xff;
		if ((is != STRAY || !copy(zone, block, old, old, count, extra, page)) &&
		    (low || !copy(zone, block, old, empty[least_used()], count, extra, page)))
			stop(PAGE_REFUSED);
	}
	return news;
}

/* For a system that only reads they are logs, but in memory alone, and nothing else in the list changes */
ONCE static void stray_logs(uint32_t zone, uint32_t *page)
{
	uint16_t *logs = (uint16_t *)LOGS, *was = (uint16_t *)page + BLOCKS / 2, extra[4];
	uint32_t old, log = 0, n = 0, first;
	if (BLOCKS + 1024u > PER_PAGE * 512u)
		return;
	memcpy(was, logs, 2 * NOTES_OF_LOGS);
	bad = 0;
	uses(zone, (uint8_t *)page);
	for (uint32_t block = 0; block < BLOCKS && !bad; block++) { /* without the whole map nobody knows what is a stray */
		int is = ((uint8_t *)page)[block] ? 0 : is_stray(zone, block, extra, &old);
		if (!is || is >= BROUGHT_BACK || bad)
			continue;
		while (log < LOGS_MOST && logs[4 * log] != 0xffff)
			log++;
		if (log == LOGS_MOST)
			break;
		uint16_t *mine = logs + 4 * log;
		mine[0] = extra[1];
		mine[1] = (uint16_t)block;
		mine[3] = 0;
		mine[2] = (uint16_t)last_page(zone, block);
		not_in_order(zone, log);
		for (old = 0; old < PER_BLOCK && says(zone, block | old << 16, extra) == 1 && extra[0] >> 12 == 4 && more_of(zone, block | old << 16, extra) && (extra[2] & 0xfff) == old;)
			old++;
		if (old > mine[2] || (old == mine[2] && (look(zone, block | old << 16) != 1 || extra[0] >> 12 == 13))) { /* all of them, but for its table or an unfinished one */
			mine[2] = (uint16_t)(old - 1);
			now_in_order(zone, log);
		}
		wdt_feed();
	}
	while (n < PATCHES && patch[n].of)
		n++;
	first = n;
	for (uint32_t i = 0; i < NOTES_OF_LOGS; i++)
		if (was[i] != logs[i]) {
			if (n == PATCHES) { /* all or nothing */
				memset(patch + first, 0, (PATCHES - first) * sizeof(patch[0]));
				break;
			}
			patch[n].of = (uint8_t)(zone + 1);
			patch[n].at = (uint8_t)i;
			patch[n++].is = logs[i];
		}
	LOGS_OF |= 7; /* from now on it is always read with these */
	for (int i = 0; i < 3 && bad; i++) /* a part of the map that could not be read is in memory all the same, with what was there before */
		R8(PART(i) + 1) = 0xff;
}

/* What is each block there for? It has to be in one table, and only in one. When the boot program makes its tables anew it writes the map before it marks
 * the old list of logs as wrong. If the power goes away in between, for the second time, the two do not belong together: a block of the map may be among the
 * empty ones as well, and others are in no table. And it forgets some each time: those in the front that it kept for lists which it then found.
 * A block in no table must not keep what is in it: when the tables are made anew it would count again, and an older one can win. But see is_stray().
 * The list has room for 40 and no more: each log's block comes back to it, and the driver does not look whether there is a place.
 * 1 = the list has changed */
ONCE static int account(uint32_t zone, uint32_t *page)
{
	uint8_t *used = (uint8_t *)page;
	uint32_t slot = 0, old;
	uint16_t first[4], second[4];
	if (BLOCKS > PER_PAGE * 512u)
		return 0;
	int news = uses(zone, used);
	for (uint32_t block = 0; block < BLOCKS && !failed; block++) {
		int is = used[block] ? UNSURE : is_stray(zone, block, first, &old);
		if (is && is != BROUGHT_BACK)
			continue;
		int r = says(zone, block, first) & says(zone, block | 0x10000, second);
		wdt_feed();
		/* What was in use before is not bad, even if it looks like it, as when the power went away with its second page: the first one knows better. But
		 * not one that was put aside, and never that of the kind 10, the list of the image's blocks. And one can be as good as empty. In a part of the map
		 * the bit that tells data from the image is only there if it is the last part. */
		uint32_t what = first[0] >> 12 == 11 ? first[0] | 0x800u : first[0];
		int was_used = (what & 0xfff) == (OF_BLOCK(zone) & 0xfff) && 0x3a10 >> (what >> 12) & 1 && first[1] != ASIDE + block;
		while (slot < EMPTY && empty[slot] < NO_BLOCK)
			slot++;
		int full = slot == EMPTY || (empty[slot] != NO_BLOCK && THERE >= EMPTY);
		if (is && !full) /* it is emptied when the list says so: else, if the power goes away with it, it may look like a bad one, and nobody knows better */
			r = 255;
		else if ((r != 255 || look(zone, LAST_OF(block)) != 255) && (was_used || (first[0] == 0xffff && (second[0] & 0xff) == 0xff)))
			r = clear(zone, block) ? 255 : 0;
		if (r != 255 || full)
			continue;
		empty[slot] = (uint16_t)block;
		emptied[slot] = (uint16_t)((TIMES - 1) | (is ? OLD : 0)); /* the others first: the list in the flash does not name it yet */
		news |= is ? 3 : 1;
	}
	return news;
}

/* The first start after the boot program has made its tables anew. With too few empty blocks in its list it would make them anew again at every start:
 * something else stands for them. */
ONCE static void after_anew(uint32_t zone)
{
	for (int i = 0; i < EMPTY && THERE < ENOUGH; i++)
		if (empty[i] == 0xffff) {
			empty[i] = NO_BLOCK;
			emptied[i] = NEVER;
		}
	keep_spare(); /* and with that they are not new any more */
	write_lists(zone);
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
		if (!clear(zone, empty[i]))
			stop(NOT_EMPTIED);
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
ONCE static void need_table(uint32_t zone, uint32_t log, uint32_t last)
{
	load_table(zone, log);
	if (!in_order(zone, log))
		return;
	not_in_order(zone, log);
	for (uint32_t i = 0; i <= last; i++)
		TABLE[i] = (uint16_t)i;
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
	tail.of = logs[0];
	if (alone < 2 && !room_for(zone, load_part(zone, tail.of >> 8u)))
		return;
	part = load_part(zone, tail.of >> 8u);
	uint32_t old = MAP(part)[tail.of & 255];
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
	if (!failed) {
		part_changes(load_part(zone, tail.of >> 8u)); /* all of it is there: only now the marks */
		write_lists(zone);
	}
	if (!failed)
		settle(zone);
}
SELDOM static void merge(uint32_t zone, uint32_t log) { merge_with(zone, log, 0); }

/* The block does not hold one of its last pages: it becomes the log of the old one again, and both are copied into another. In the flash the tables
 * still call the old one empty and this one the block, and they may not be marked as long as both are there: see sweep(). */
ONCE static void take_back(void)
{
	uint32_t zone = tail.zone, log = 0;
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
	MAP(load_part(zone, tail.of >> 8u))[tail.of & 255] = tail.old;
	R8(LOG_TABLE + 1) = 0xff;
	need_table(zone, log, tail.next - 1u);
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
	if (!room_for(zone, load_part(zone, of >> 8)))
		return;
	bad = 0;
	fresh = 0;
	if (write_sectors(lba, p, n))
		failed = 1;
	write_page();
	/* Nothing was ever written to `fresh`, a block of the storage that has a log now. It gets a mark that says which one it is, or else the boot
	 * program would take the log for the block. Only now, when the log is there; and with the log's table the driver marks the list as
	 * being changed: no first page is written after that. */
	if (fresh && !failed) {
		uint16_t extra[4] = { OF_BLOCK(zone), (uint16_t)of, 0xf000 }; /* the log's number is one more, and begins with 0 */
		if (look(zone, (uint16_t)fresh) != 255 || !save(zone, (uint16_t)fresh, extra, page))
			stop(NO_MARK);
	}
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
	while (tail.next && !failed) {
		whole(tail.zone, tail.old | (uint32_t)tail.next << 16, 0, page);
		put(page);
	}
}

/* Another block for this number of the map: the i-th of the empty ones, which that one takes the place of. The part of the map is still to be marked. */
ONCE static void exchange(uint32_t zone, uint32_t number, uint32_t i, uint32_t times)
{
	uint16_t *map = MAP(load_part(zone, number >> 8)) + (number & 255), block = *map;
	*map = empty[i];
	empty[i] = block;
	emptied[i] = (uint16_t)times;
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
		if ((r = says(zone, block, extra)) == 255 && (old || look(zone, LAST_OF(block)) == 255)) /* a copy goes into a block as it is */
			continue;
		of = r && extra[0] == OF_BLOCK(zone) ? extra[1] : 0xffff;
		if (of == ASIDE + block) { /* with a page that cannot be read it could be bad the next time: the power may have gone away with it */
			emptied[i] = NEVER;
			news = 1;
			continue;
		}
		if (of >> 8 < PARTS(zone))
			map = MAP(load_part(zone, of >> 8)) + (of & 255);
		if (map && *map != 0xffff && !(copy && of == number)) {
			if (*map == block) /* no: that would be the only copy */
				continue;
			if (!old && look(zone, LAST_OF(block)) == 1 && look(zone, LAST_OF(*map)) != 1) {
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
			for (uint32_t at = TAIL; old && at < PER_BLOCK; at++) {
				int no = refused == PLACE(zone, tail.block | at << 16);
				r = look(zone, tail.block | at << 16);
				if (r == 1 && !no)
					continue;
				tail.next = (uint16_t)at;
				if (!r || no)
					take_back();
				break;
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
	part_changes(load_part(zone, number >> 8));
	write_lists(zone);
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

/* When nothing is put in order: nothing is written, but what is read has to be right */
ONCE static void look_only(uint32_t *page) /* room for a page, or 0 */
{
	remember();
	forget(); /* the boot program has loaded what is there, also if that is nothing */
	memset(patch, 0, sizeof(patch));
	for (uint32_t zone = 0; zone < ZONES; zone++)
		if (load_logs(zone)) {
			look_at_logs(zone);
			if (page)
				stray_logs(zone, page);
		}
	remember();
}

/* The pages the power went away with, or that a worn block did not take. The boot program goes by the extra bytes of the pages, and
 * believes them even if the rest was never finished; and a table it writes itself may not have been taken either. With such a page of
 * the block, or as the last one, the log is not used any more: what counts are the pages that can be read, but not one that was refused.
 * 1 = it has to be merged; 2 = and it can look like a bad block, so no table may be marked before it is gone */
ONCE static int undo(uint32_t zone, uint32_t log, uint32_t *memory)
{
	const uint16_t *logs = (uint16_t *)LOGS + 4 * log;
	uint16_t extra[4];
	uint32_t last = logs[2], mine = PLACE(zone, logs[1]), undone = !SAME_BLOCK(mine, refused) ? 0 : (refused >> 16 & 0xfff) < 2 ? 2 : 1;
	if (logs[0] == 0xffff || last == 0xffff)
		return 0;
	for (uint32_t at = last; at < PER_BLOCK; at--) {
		int r = whole(zone, logs[1] | at << 16, extra, memory);
		if (r && extra[0] >> 12 == 4)
			break;
		if (!r)
			undone |= at < 2 ? 2 : at == last || extra[0] >> 12 == 4;
		else if (at == last)
			undone |= !is_table(r, extra, memory);
	}
	if (!undone)
		return 0;
	weak = mine;
	need_table(zone, log, last);
	order(zone, logs[1], last, memory);
	return undone & 2 ? 2 : 1;
}

SELDOM static void store_page(uint32_t lba, uint32_t n, const uint8_t *p, uint32_t *page);
/* If no block of the front is empty, one that nothing was ever written to changes places with an empty one. If there is none, one
 * with data is copied elsewhere: its first page is saved once more, and the log merged. */
ONCE static void find_spare(uint32_t zone, uint32_t *page)
{
	uint32_t with = least_used(), number = 0xffff, r;
	if (keep_spare() || emptied[with] >= SPARE)
		return;
	for (uint32_t i = 0; i < PARTS(zone) * 256u; i++) {
		uint32_t at = load_part(zone, i >> 8), block = MAP(at)[i & 255];
		if (block >= FRONT || !(r = look(zone, block)))
			continue;
		if (r != 255) {
			number = i;
			continue;
		}
		exchange(zone, i, with, SPARE);
		part_changes(at);
		write_lists(zone);
		return;
	}
	if (number == 0xffff || !whole(zone, MAP(load_part(zone, number >> 8))[number & 255], 0, page))
		return;
	store_page(sector_of(zone, number, 0), PER_PAGE, (uint8_t *)page, page);
	for (uint32_t log = 0; log < LOGS_MOST && !failed; log++)
		if (((uint16_t *)LOGS)[4 * log] == number)
			merge(zone, log);
	finish(page);
}

/* One of the driver's lists cannot be read: nothing at all is known of this chip. 1 = the boot program has to make all of them anew, after another start.
 * The boot program does not look at what it has just written. The chip may not have taken it, and then an old page is there, or none at all. And a
 * block can seem empty to it that was being written, or emptied, when the power went away, and then keeps nothing.
 * new: they are made anew, and nobody has looked at them yet; behind: a part of the map is behind the front */
ONCE static int lost(uint32_t zone, uint32_t *page, int *new, int *behind)
{
	uint32_t times = 0, block = 0, is = 0;
	uint16_t extra[4];
	for (uint32_t i = 0; i < 3u - !!zone && !is; i++) { /* the directory, which names the others, the list of logs, and in the first chip that of the image's blocks */
		uint32_t list = i < 2 ? ZONE(zone) + 4 * i : PART(3) + 4, kind = 0xac9u >> 4 * i & 15;
		if (says(zone, R32(list), extra) != 1 || extra[0] >> 12 != kind) {
			block = R16(list);
			is = kind << 4 | 8;
		}
	}
	if (!is) {
		load_logs(zone);
		for (int i = 0; i < EMPTY; i++)
			if (empty[i] != 0xffff)
				times |= emptied[i];
	}
	*new = !times; /* none was ever emptied */
	*behind = 0;
	for (uint32_t i = 0; i < PARTS(zone) && !is; i++) {
		bad = 0;
		uint32_t at = load_part(zone, i);
		*behind |= R16(PART(at) + 4) >= FRONT;
		if (bad) {
			block = R16(PART(at) + 4);
			is = 0xb0 | i << 16;
		}
	}
	failed = closed = 0;
	if (!is)
		return 0;
	replace(zone, block, is, 0, page);
	worn = 0;
	return 1;
}

/* The block of a list has refused something: which list is it? What a page of it says of itself: the kind, and from bit 16 on which part of the map.
 * Before the boot program runs again it needs another block. 0 = none, the list was only to move there, and the old one is as good as before */
ONCE static uint32_t in_use(void)
{
	uint32_t zone = worn >> 28, block = (uint16_t)worn, is;
	forget();
	failed = 0;
	load_logs(zone);
	is = block == R16(ZONE(zone)) ? 0x98 : block == R16(ZONE(zone) + 4) ? 0xc8 : 0;
	for (uint32_t i = 0; i < PARTS(zone); i++)
		if (block == R16(PART(load_part(zone, i)) + 4))
			is = 0xb0 | i << 16;
	failed = 0;
	return is;
}

/* One of the lists, and any other that refuses something meanwhile: the boot program would write its new ones into the same blocks, and never look. */
ONCE static void retire_list(uint32_t *page)
{
	for (int tries = 0; worn && tries <= TRIES; tries++) {
		uint32_t is = in_use(), here = worn;
		worn = 0;
		if (is)
			replace(here >> 28, (uint16_t)here, is, 1, page);
	}
	worn = 0;
}

ONCE static __attribute__((noinline)) void put_list_aside(void)
{
	uint32_t page[32 * 128];
	if (!ROOM_FOR(page))
		return;
	begin(page);
	if (in_use())
		retire_list(page);
	else
		retire(page);
	writing = 0;
}

/* Nothing is written any more, and what the lists in the flash say is what counts. If the last page of a log is not the last one they name, the
 * driver may have noted something else of the log: that its pages are in order, or not. With the last one they name it is easy to tell. */
ONCE static void only_read(uint32_t *page)
{
	uint16_t extra[4];
	forget();
	for (uint32_t zone = 0; zone < ZONES; zone++) {
		load_logs(zone);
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

/* The boot program looks for its lists in the front only. But if no block there is empty, as in a chip that nothing was ever written to, it puts a new one behind, does not
 * find it there, and makes all tables anew with every start; and the maker's own program for a computer never gets done with that. It takes no more for it than
 * the power going away with the second page of a list, as the block may look like a bad one then. By now one is empty in the front, and that is where the boot program puts the list
 * after another start. Only once: it can all be read as it is. */
ONCE static int find_it_again(uint32_t zone, int behind)
{
	load_logs(zone);
	behind |= R16(ZONE(zone)) >= FRONT || R16(ZONE(zone) + 4) >= FRONT;
	for (int i = 0; i < EMPTY && behind && LAST->how != REPAIRED; i++)
		if (empty[i] < FRONT && emptied[i] == SPARE)
			return 1;
	return 0;
}

/* Everything the power going away can have left behind, in one chip, and what was refused; as often as another block refuses something meanwhile.
 * 1 = the boot program has to make its lists anew */
ONCE static int put_right(uint32_t zone, uint32_t *page)
{
	int new, news, behind;
	if (lost(zone, page, &new, &behind))
		return 1;
	load_logs(zone);
	refused = worn & ~DOUBT;
	if (worn & DOUBT)
		worn = 0;
	news = still_gone(zone);
	if (worn)
		news |= retire(page);
	news |= come_back(zone, page);
	if (!failed && new && !R16(ZONE(zone) + 6) && keep_spare()) /* before anything marks the list, as that would be its second page: see renew() */
		renew(zone, LIST, 10);
	if (!failed)
		news |= look_at_empty(zone, page);
	if (failed)
		return 0;
	news |= account(zone, page);
	renew(zone, LIST, 10);
	news |= look_at_logs(zone);
	if (news & 2 && !failed) { /* see account() */
		write_lists(zone);
		sweep(zone);
	}
	if (new && !failed)
		after_anew(zone);
	how_worn();
	for (uint32_t i = 0; i < 2 * LOGS_MOST && !failed; i++) { /* once for the page the power went away with, which cannot wait */
		const uint16_t *logs = (uint16_t *)LOGS + 4 * (i % LOGS_MOST);
		load_logs(zone);
		int r = i < LOGS_MOST ? undo(zone, i, page) : logs[0] != 0xffff && logs[2] != 0xffff && logs[2] >= TAIL;
		if (r)
			merge_with(zone, i % LOGS_MOST, r - 1);
		finish(page);
		wdt_feed();
	}
	if (news && !failed)
		write_lists(zone);
	if (!failed)
		find_spare(zone, page);
	if (!failed && nand_writes == NAND_TRIES) /* and the next save in this chip */
		store_page(zone ? sector_of(zone, 0, 0) : USER_FROM >> 9, 1, (uint8_t *)SCRATCH, page);
	return !failed && find_it_again(zone, behind);
}

/* At every start. 1 = with so many worn blocks it could not be put right: another start may do better, and until then it can be read; 2 = not even
 * that: the boot program has to make its lists anew. With a weak battery another start does not help: 0, and nand_closed() */
ONCE static __attribute__((noinline)) int repair(uint32_t known) /* what the player has restarted for */
{
	uint32_t page[32 * 128], later = 0;
	int again = 0, can = nand_writes && ROOM_FOR(page);
	low = 0;
	memset(patch, 0, sizeof(patch));
	if (!can || battery_weak()) { /* then it is only read, or has to be charged first */
		look_only(ROOM_FOR(page) ? page : 0);
		REC->fault[0] = known;
		closed |= (uint8_t)can;
		return 0;
	}
	begin(page);
	remember();
	for (uint32_t zone = 0; zone < ZONES && !failed; zone++) {
		worn = known >> 28 == zone ? known : 0;
		memset(gone, 0, sizeof(gone));
		for (int tries = 0; tries <= TRIES; tries++) {
			forget(); /* what is in memory may be newer than in the flash */
			failed = closed = tail.next = 0;
			int lists = put_right(zone, page), list = !lists && failed && closed > 1 && worn;
			if (lists && worn)
				later = worn;
			if (list && in_use()) {
				retire_list(page);
				lists = 1;
			}
			failed = !lists && (failed || list);
			again |= lists;
			if (!failed || low || watch) /* in a trial nothing is written after that */
				break;
		}
		remember();
	}
	refused = 0;
	REC->fault[0] = later ? later : low && worn ? worn | DOUBT : worn;
	int r = again ? 2 : failed && !low, shut = failed && low;
	if (failed)
		only_read(page);
	writing = 0;
	closed = (uint8_t)shut;
	return r;
}

/* If a list was refused, its block is put aside, and the boot program makes them all anew. Everything else is put in order here and now, as another system
 * may come next: see docs/dev/store.md */
ONCE void nand_aside(void)
{
	if (low && worn)
		worn |= DOUBT;
	if (closed == 1 && !watch) {
		if (repair(worn)) /* that needs another start */
			closed = 3;
		return;
	}
	if (closed > 1 && worn && !low) /* else it is left as if the power had gone away with it */
		put_list_aside();
	REC->fault[0] = worn;
	worn = 0;
}

ONCE static int mounted(void)
{
	static const uint8_t waiting[] = { 0x90, 0x9c, 0xa8 };
	int r;
	if (nand_sectors)
		return closed;
	if (!ours && (r = adjust()))
		return r;
	/* tables as a finished mount leaves them, and nothing waiting to be written */
	if (!ZONES || ZONES > 4)
		return 33;
	if (USER_FROM & 511 || USER_FROM >> 9 < START)
		return 31;
	if (USER_END <= USER_FROM >> 9)
		return 32;
	if (IMAGE_LIST - 0x203000 > 0x1800)
		return 34;
	for (int i = 0; i < 3; i++)
		if (R8(0x203700 + waiting[i]) & 8)
			return 40 + i;
	if (R8(0x203690) & 8)
		return 43;
	if (R8(0x203688) & 8)
		return 44;
	remember();
	r = repair(LAST->how == REPAIRED ? LAST->fault[0] : 0);
	nand_notes.repaired = (uint8_t)r;
	base = USER_FROM >> 9;
	if (watch)
		r = (int)watch(END, 0, (uint32_t)r);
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

SELDOM int nand_writable(void) { return nand_writes && nand_sectors && !closed && !spent && PER_PAGE <= 32; }
SELDOM int nand_closed(void) { return nand_sectors ? closed : 0; }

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
 * left in its part of the flash. LOGS_MOST = none. */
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
		if (logs[4 * i + 2] != 0xffff && logs[4 * i + 2] >= pages && !in_order(zone, i))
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
	load_logs(zone);
	if (logs[1] == (uint16_t)halfway) {
		logs[2] = (uint16_t)((halfway >> 16) - 1);
		write_lists(zone);
	} else if (!clear(zone, (uint16_t)halfway))
		stop(NOT_EMPTIED);
	halfway = 0;
}

/* For quiet moments, so that saving something later takes no longer than the few pages of it. 1 = one log was ended, and
 * there may be more. */
SELDOM int nand_tidy(int for_long)
{
	uint32_t page[32 * 128];
	if (!nand_writable() || !ROOM_FOR(page))
		return 0;
	begin(page);
	int more = 0;
	finish(page);
	for (uint32_t zone = 0; zone < ZONES && !more && !failed; zone++) {
		uint32_t log = ripe(zone, for_long ? DUE / 4 : DUE / 4 * 3, 6);
		if (log == LOGS_MOST)
			continue;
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
 * player_start_code() brings it back. */
#define TRYING 0x59525441u /* ATRY */
#define LOOKED 0x4b4f4f4cu /* LOOK */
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

/* Before a step: it is noted together with what is there now. Not 0 = it is left out: this is only a trial, or something was not kept before, and
 * then nothing is written any more. For a block to be emptied that is how often it would have been. */
ONCE static uint32_t before(const uint32_t *what)
{
	struct nand_look *all = NAND_LOOK;
	struct nand_step *step = &nand_notes.last, *last = all->step + all->steps - 1;
	uint16_t end[2] = { 0 };
	uint32_t zone = (uint8_t)what[3], out = nand_writes == NAND_TRIES || nand_notes.why;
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

/* After a step: the page, or the block, as it should be now. Of the driver's tables only the first KB counts: what follows are its variables. */
ONCE static void look_back(const uint32_t *what, int said)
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
	if (good)
		return;
	NAND_WRONG->magic = WRONG;
	NAND_WRONG->said = (uint8_t)said;
	stop(NOT_KEPT);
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
	if (when == AFTER) { /* the first one that is not kept ends all of it, and nothing is to be tried instead */
		look_back(what, (int)r);
		return 1;
	}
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
 * with its name and a number, that is negative for one that is only being tried. The first to ask is the start, before anything else is loaded there. */
#define NET ((const char *)0x110700)
ONCE void nand_try(int how)
{
	if (!net)
		net = memcmp(NET, "Nocturne net", 12) || NET[15] & 0x80 ? NO_NET : 1;
	if (net > 1 && how != NAND_READS && how != NAND_TRIES) {
		nand_notes.why = net;
		how = NAND_READS;
	}
	nand_writes = (uint8_t)how;
	watch = how < NAND_TRIES ? 0 : trial;
}

ONCE void nand_tried(void)
{
	const struct nand_step *last = &nand_notes.last;
	uint32_t kind = last->extra[0] >> 12;
	if (nand_notes.why != NOT_KEPT || last->what != 1 || (kind != 9 && kind != 11 && kind != 12))
		return;
	worn = PLACE(last->zone, last->block);
	closed = 3;
	nand_aside();
}

/* What the first page of a block says, if that is not what the map says of it: number, or none */
ONCE static void look_at(uint32_t zone, uint32_t block, uint32_t number)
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

ONCE void nand_look(void)
{
	struct nand_look *all = NAND_LOOK;
	uint32_t known[64];
	if (!nand_sectors || BLOCKS > 2048 || PER_PAGE < 4)
		return;
	if (all->magic != TRYING)
		all->steps = 0;
	all->magic = 0;
	all->runs = all->pages = all->patched = 0;
	for (int i = 0; i < PATCHES; i++)
		all->patched += patch[i].of && !(patch[i].at & 3);
	memset(all->blank, 0, sizeof(all->blank));
	memcpy(all->tables, (void *)0x203600, sizeof(all->tables));
	for (uint32_t zone = 0; zone < ZONES; zone++) {
		uint32_t before = 0;
		load_logs(zone);
		memcpy(all->lists[zone], (void *)LOGS, sizeof(all->lists[zone]));
		memset(known, 0, sizeof(known));
		for (uint32_t n = 0; n < PARTS(zone) * 256u; n++) {
			uint32_t block = MAP(load_part(zone, n >> 8))[n & 255];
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
			if (!(known[block / 32] >> block % 32 & 1))
				look_at(zone, block, 0xffff);
	}
	forget();
	all->magic = LOOKED;
}
