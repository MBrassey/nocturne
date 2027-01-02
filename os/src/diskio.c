/* FatFs disk glue: drive 0 = the microSD card, drive 1 = the player's own storage. */
#include "fs.h"
#include "diskio.h"
#include "lcd.h" /* clock_ms() */
#include "sd.h"
#include "nand.h"
#include "library.h" /* CARD, OWN */
#include "load.h"
#include "hw.h"
#include "player.h"
#include "bits.h"
#include <string.h>

static int ready[STORES];
static uint32_t mounted; /* sd_id of the card whose file system is in use */
static uint32_t begin; /* the card's sector that is number 0 for the file system: see partition() */
static int twice;   /* the own storage's file system counts in 1024 bytes */
int nand_state = 1; /* what nand_init() said */
uint8_t store_state[STORES];

/* Read-ahead: folders are read one sector at a time, and a card needs milliseconds to find each,
 * so it brings the next ones with it. Nothing here outlives a write, an error, a restart of the
 * card or AHEAD_MS, which is less than it takes to change a card. */
#define AHEAD    8
#define AHEAD_MS 200
uint32_t disk_ahead[AHEAD * 128]; /* words: DMA; also for odd addresses */
#define ahead disk_ahead
static int whose;   /* the drive it is from, or: */
#define LENT -1     /* what somebody else has put there, and `held` says what */
static LBA_t first; /* the sector in ahead[0] */
static UINT held, ahead_n = AHEAD;
static uint32_t held_t;

/* What only takes a storage into use, or makes or deletes a file or folder (AT_RARE in hw.h), is a file of the firmware image, and read whenever somebody asks for
 * it, to behind the first two of these sectors. The read-ahead has just these until the last one is through with it: a song reads on meanwhile. If its card fails
 * just then and has to be started anew, that asks, too. Then the code is there, or the same bytes come to the same place once more. */
#define KEPT 2
_Static_assert(RARE_BYTES == (AHEAD - KEPT) * 512, "load.h says how much there is");
static uint8_t rare_users, rare_there; /* what is there: */
enum { RARE = 1, RIPPLE };

static __attribute__((noinline)) int bring(int what)
{
	uint32_t *to = ahead + KEPT * 128;
	if (rare_there != what) {
		held = 0;
		if (ahead_n > KEPT)
			ahead_n = KEPT;
		if (what == RARE ? load_rare(to) : (int)load("NOCRIPPLCOD", to, RARE_BYTES))
			rare_there = (uint8_t)what;
		else
			ripple_gone();
	}
	return rare_there;
}

int rare_code(void)
{
	rare_users++;
	int there = bring(RARE);
	return there ? there : rare_over(0);
}

int rare_over(int result)
{
	if (!--rare_users)
		ripple_gone();
	return result;
}

/* The rings of light (shell/ripple.c) take the same place, but nobody waits for them: they are read again after whatever was there in between */
int ripple_code(void) { return rare_users ? 0 : bring(RIPPLE); }

void ripple_gone(void)
{
	rare_there = 0;
	if (ahead_n == KEPT)
		ahead_n = AHEAD;
}

void *disk_lend(void)
{
	held = 0;
	rare_there = 0;
	return ahead;
}
int disk_holds(int what)
{
	if (what) {
		whose = LENT;
		held = (UINT)what;
	}
	return whose == LENT ? (int)held : 0;
}
_Static_assert(sizeof(ahead) == DISK_LENT, "library.h says how much there is");

/* Can the controllers' DMA reach it? Not at odd addresses, nor the memory beyond the main one (link.ld). */
static int direct(const void *p)
{
#ifndef SIM
	if ((uintptr_t)p >> 18 != 0x100000 >> 18)
		return 0;
#endif
	return !((uintptr_t)p & 3);
}

/* FatFs knows the usual partition table, but not the newer kind (GPT) that some computers give a card. There the file
 * system gets to see the first partition with something like FAT in it, as if the card began with it. */
static WITH_RARE void partition(void)
{
	static const char newer[] RARE_TABLE = "EFI PART";
	uint8_t *b = (uint8_t *)ahead, *boot = b + 512;
	begin = 0;
	if (sd_read(0, 1, b))
		return;
	whose = CARD;
	first = 0;
	held_t = clock_ms();
	held = b[450] != 0xee; /* FatFs reads the same one next */
	if (held || sd_read(1, 1, b) || memcmp(b, newer, 8))
		return;
	uint32_t at = le32(b + 72), size = le32(b + 84);
	if (size != 128)
		return;
	for (int i = 0; i < 128; i++) {
		const uint8_t *entry = b + i % 4 * 128;
		if (i % 4 == 0 && sd_read(at + (uint32_t)i / 4, 1, b))
			return;
		uint32_t kind = le32(entry), from = le32(entry + 32);
		if (!kind || kind == 0xc12a7328 || le32(entry + 36)) /* none, the computer's own small one, beyond 2 TB */
			continue;
		if (!sd_read(from, 1, boot) && (boot[0] == 0xeb || boot[0] == 0xe9) && boot[510] == 0x55 && boot[511] == 0xaa && le32(boot + 3) != 0x5346544e /* NTFS */) {
			begin = from;
			return;
		}
	}
}

int can_write(int d) { return HAS(d) && store_state[d] < CUT_SHORT && (d == OWN ? nand_writable() : !sd_locked); }

DSTATUS disk_status(BYTE d)
{
	return d >= STORES || !ready[d] ? STA_NOINIT : can_write(d) ? 0 : STA_PROTECT;
}

AT_RARE DSTATUS disk_initialize(BYTE d)
{
	if (d < STORES && !ready[d]) {
		ready[d] = d == OWN ? nand_sectors > 0 : !sd_init();
		store_state[d] = UNSEEN;
		held = 0; /* what a song has read on meanwhile */
		ahead_n = KEPT;
		if (d == CARD) {
			mounted = sd_id;
			if (ready[d])
				partition();
		}
	}
	return disk_status(d);
}

/* It may have been changed: the next mount starts it anew. */
void disk_forget(int d) { ready[d] = 0; }

/* A failed transfer may mean another card: then the next file operation starts the card and reads its
 * file system again, and files that were open report an error. So does a change of the built-in storage that failed: some of it may be in
 * memory only. But if that storage has closed for writing (nand.h), no other change will follow, and the song that plays from there goes on. */
static DRESULT done(int d, int err, int wrote)
{
	if (!err)
		return RES_OK;
	if (d == OWN && nand_closed())
		f_drop(d);
	else if (d == CARD || wrote)
		ready[d] = 0;
	return RES_ERROR;
}

static uint32_t sectors(int d) { return d == OWN ? nand_sectors : sd_sectors > begin ? sd_sectors - begin : 0; }

static int get(int d, uint32_t sector, uint32_t count, void *buf)
{
	return d == OWN ? nand_read(sector, count, buf) : sd_read(begin + sector, count, buf);
}

/* FAT32 keeps two tables of its files, side by side, and whatever changes goes into both (ff.c), as it does with the maker's system and with computers. In front of
 * them the own storage has its first page, without which nothing could be found there, a copy of that in the next one, and then empty ones, up to where the
 * tables begin, somewhere in a page: there the page before is as good. What was known of the storage stays known while a computer has it. */
uint8_t disk_copy;
uint32_t disk_twin(uint32_t sector)
{
	const FATFS *fs = &store_fs[OWN];
	uint32_t one = fs->ssize / 512, tables = (uint32_t)fs->fatbase * one, n = fs->fsize * one, at = sector - tables;
	if (fs->n_fats == 2 && at < 2 * n)
		return at < n ? sector + n : sector - n;
	if (!disk_copy)
		return 0;
	return sector < NAND_PAGE ? sector + NAND_PAGE : sector < tables ? sector - NAND_PAGE : 0; /* the first page also while it is not known yet where they are */
}

/* While a page of a recording waits in memory (chain.h), what is written to other files goes past it, as pieces of 1 KB do (nand.h):
 * longer ones would take its place. */
int page_waits;
static int put(int d, uint32_t sector, uint32_t count, const void *buf)
{
	const uint8_t *p = buf;
	if (d != OWN)
		return sd_write(begin + sector, count, buf);
	for (uint32_t n; count; sector += n, p += n * 512, count -= n) {
		n = page_waits && count > 2 ? 2 : count;
		if (nand_write(sector, n, p))
			return -1;
		wdt_feed(); /* it left no room on the stack to decode: that is made up for before the next one */
	}
	return 0;
}

/* 0 = none. 1 = as it was, even if it failed for a moment. 2 = its file system is to be read first: it is another
 * one, or it was out, and a computer may have changed it meanwhile. */
static int card_is(int given_up)
{
	int here = sd_here(), is = 0;
	if (ready[CARD] && here)
		return 1;
	held = 0;
	ready[CARD] = 0; /* what goes on while it is started (player_fill()) must not use it: a recording waits */
	if (!sd_init())
		is = here && sd_id == mounted ? 1 : 2;
	if (!here)
		mounted = ~sd_id;
	ready[CARD] = is == 1;
	if (given_up && ready[CARD] && store_fs[CARD].wflag)
		f_mount(&store_fs[CARD], "", 1);
	player_fill(); /* the song may find out that the card has failed again */
	return is;
}

/* What the card has refused, FatFs would try once more before it reads anything else, and fail again. So whoever reads next would fail. Here that is
 * given up, and its file system read anew. */
int disk_card(void) { return card_is(1); }

/* The same for a recording: its file stays open, and it tries again itself. */
int disk_again(void) { return card_is(0); }

/* The first who reads or writes after a storage was started, whoever that is, finds out whether something is to be undone there. */
void store_look(int d)
{
	const FATFS *fs = &store_fs[d];
	if (store_state[d] != UNSEEN || !fs->fs_type)
		return;
	held = 0;
	if (!get(d, note_at(fs) * (fs->ssize / 512), 1, ahead))
		store_state[d] = note_open(ahead) ? CUT_SHORT : IN_ORDER;
}

uint32_t disk_mb(int d) { return (d == OWN ? nand_sectors : sd_sectors) / 1000 * 512 / 1000; }

DRESULT disk_read(BYTE d, BYTE *buff, LBA_t sector, UINT count)
{
	int err = 0;
	if (disk_status(d) & STA_NOINIT)
		return RES_NOTRDY;
	UINT one = 1u << (d == OWN && twice);
	store_look(d);
	if (disk_watch && count == 1)
		disk_watch(0, 0);
	sector *= one;
	count *= one;
	if (sector >= sectors(d) || count > sectors(d) - sector) /* a damaged table or file system: not the card's fault */
		return RES_PARERR;
	if (direct(buff) && count > one)
		return done(d, get(d, (uint32_t)sector, count, buff), 0);
	for (; count && !err; count--, sector++, buff += 512) {
		if (whose != d || sector - first >= held || clock_ms() - held_t >= AHEAD_MS) {
			UINT n = sectors(d) - sector < ahead_n ? sectors(d) - sector : ahead_n;
			whose = d;
			first = sector;
			held_t = clock_ms();
			err = get(d, (uint32_t)sector, n, ahead);
			if (err && n > 1) { /* a bad sector nobody asked for must do no harm */
				ahead_n = n = 1;
				err = get(d, (uint32_t)sector, 1, ahead);
			}
			held = err ? 0 : n;
		}
		if (!err)
			memcpy(buff, ahead + (sector - first) * 128, 512);
	}
	return done(d, err, 0);
}

int (*disk_watch)(const void *from, uint32_t sector);

DRESULT disk_write(BYTE d, const BYTE *buff, LBA_t sector, UINT count)
{
	int err = 0;
	if (disk_status(d) & STA_NOINIT)
		return RES_NOTRDY;
	store_look(d);
	if (!can_write(d))
		return done(d, 1, 1); /* read anew: what FatFs has in its window now would be in its way for ever */
	int answer = disk_watch ? disk_watch(buff, (uint32_t)sector) : -1;
	if (answer >= 0)
		return answer;
	UINT one = 1u << (d == OWN && twice);
	sector *= one;
	count *= one;
	if (sector >= sectors(d) || count > sectors(d) - sector)
		return RES_PARERR;
	held = 0;
	if (direct(buff))
		return done(d, put(d, (uint32_t)sector, count, buff), 1);
	while (count && !err) {
		UINT room = rare_there ? KEPT : AHEAD, n = count < room ? count : room;
		memcpy(ahead, buff, n * 512);
		err = put(d, (uint32_t)sector, n, ahead);
		sector += n;
		buff += n * 512;
		count -= n;
	}
	return done(d, err, 1);
}

DRESULT disk_ioctl(BYTE d, BYTE cmd, void *buff)
{
	switch (cmd) {
	case CTRL_SYNC: /* the other file is safe already, and the page would have to be written twice */
		return done(d, d == OWN && !page_waits && nand_flush(), 1);
	case GET_SECTOR_SIZE: /* the own storage: as it was formatted, unless it has partitions */
		if (d == OWN) {
			twice = 0;
			twice = !disk_read(d, (BYTE *)ahead, 0, 1) && ((BYTE *)ahead)[11] == 0 && ((BYTE *)ahead)[12] == 4;
		}
		*(WORD *)buff = d == OWN && twice ? 1024 : 512;
		return RES_OK;
	case GET_SECTOR_COUNT:
		*(LBA_t *)buff = sectors(d) >> (d == OWN && twice);
		return RES_OK;
	case GET_BLOCK_SIZE:
		*(DWORD *)buff = 1;
		return RES_OK;
	}
	return RES_PARERR;
}
