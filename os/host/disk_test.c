/* Host test of diskio.c: random reads and writes on both drives at once: a card that is pulled, exchanged and has
 * bad sectors, and the built-in storage. Whatever a successful read returns must be what that drive holds.
 * One of the two cards has the newer partition table: its file system begins in the middle. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "ff.h"
#include "diskio.h"
#include "sd.h"
#include "nand.h"
#include "library.h"
#include "load.h"

#define N 200 /* sectors */
static int fails;
#define CHECK(c, m) do { if (!(c)) { printf("FAIL %s:%d %s\n", __FILE__, __LINE__, m); fails++; } } while (0)

static uint8_t card[2][N][512], flash[N][512], bad[N];
static int no_flash, closed; /* the driver refused it at the start; nothing can be written to it: 1 = since a write that failed, below 0 = for good (nand.h) */
uint32_t nand_sectors;
static int in, slot, up; /* a card is in; which; started since it was put in */
static int mounted; /* the card whose file system FatFs knows */
static int away; /* it was out since then */
static int starting;
static int refuses; /* it is worn out, and can only be read */
#define BEGIN 40
static uint32_t base(int s) { return s ? BEGIN : 0; }
static uint32_t now, commands;
uint32_t sd_sectors, sd_id;
uint8_t sd_locked;
int stores = 3;
FATFS store_fs[STORES]; /* none is known: then nobody looks whether Files was cut short there */

static int song; /* one plays from the card, and reads on whenever there is time: but first FatFs writes what it still has */
void player_fill(void)
{
	static uint32_t b[128];
	if (!song || disk_status(CARD) & STA_NOINIT)
		return;
	if (!store_fs[CARD].wflag)
		disk_read(CARD, (BYTE *)b, 1, 1);
	else if (!disk_write(CARD, (BYTE *)b, 1, 1))
		store_fs[CARD].wflag = 0;
}
void wdt_feed(void) { }
uint32_t clock_ms(void) { return now; }

static WORD size = 512; /* of the sectors of the built-in storage */
static uint32_t other[256]; /* while a card is started a song reads on that is there.. */
static int other_at = -1;
static void other_song(int at)
{
	other_at = at < 0 || disk_status(OWN) & STA_NOINIT || disk_read(OWN, (BYTE *)other, (LBA_t)at, 1) ? -1 : at;
}

int sd_init(void)
{
	other_song(rand() % (N / 2));
	up = in;
	sd_sectors = in ? N : 0;
	sd_id = in ? (uint32_t)slot + 1 : sd_id;
	return !in;
}

int sd_here(void) { return in && up; }

static int transfer(uint32_t lba, uint32_t n, uint8_t *b, int write)
{
	commands++;
	now += (uint32_t)rand() % 8;
	CHECK(!((uintptr_t)b & 3), "address not fit for DMA");
	CHECK(n && lba + n <= N, "beyond the end of the card");
	if (!in || !up || lba + n > N || (write && refuses))
		return 1;
	CHECK(mounted == slot || starting, "another card used as if it was the one from before");
	CHECK(!write || lba >= base(slot), "wrote before the partition");
	for (uint32_t i = 0; i < n; i++) {
		if (bad[lba + i] && !write)
			return 1;
		if (write)
			memcpy(card[slot][lba + i], b + i * 512, 512);
		else
			memcpy(b + i * 512, card[slot][lba + i], 512);
	}
	return 0;
}

int sd_read(uint32_t lba, uint32_t n, void *b) { return transfer(lba, n, b, 0); }
int sd_write(uint32_t lba, uint32_t n, const void *b) { return transfer(lba, n, (uint8_t *)b, 1); }

int nand_closed(void) { return closed; }
static int read_only;
int nand_writable(void) { return !read_only && !closed; }
static int dropped;
void f_drop(int d)
{
	dropped++;
	CHECK(d == OWN && closed, "what waits in memory is dropped for no reason");
}

static int anew; /* so often its file system was read once more, as FatFs was left with something that the card had refused */
FRESULT f_mount(FATFS *fs, const TCHAR *path, BYTE now)
{
	CHECK(fs == &store_fs[CARD] && !*path && now && fs->wflag, "the file system is read anew for no reason");
	CHECK(!(disk_status(CARD) & STA_NOINIT) && mounted == slot, "the file system is read anew before the card is there");
	fs->wflag = 0;
	anew++;
	return FR_OK;
}

/* What FatFs brings for itself while it needs it, behind the first sectors of the read-ahead; and the rings of light, which come to the same place */
static uint8_t *part;
static int users, brought, missed, rings, ringed, none; /* none: it cannot be read */
static uint8_t looks[2][RARE_BYTES], picture[DISK_LENT]; /* FatFs' own, and that of the rings; what somebody else has put there */
static int bring_to(void *to, int of_rings)
{
	part = to;
	CHECK(part == (uint8_t *)disk_ahead + DISK_LENT - RARE_BYTES && !users, "brought to another place, or though it is there");
	CHECK(!of_rings || !rings, "the rings are brought though they are there");
	rings = 0;
	if (none || rand() % 20 == 0)
		return missed++, 0;
	rings = of_rings;
	memcpy(part, looks[rings], RARE_BYTES);
	return 1;
}
int load_rare(void *to) { return bring_to(to, 0) && ++brought; }
uint32_t load(const char *name, void *to, uint32_t room)
{
	CHECK(!strcmp(name, "NOCRIPPLCOD") && room == RARE_BYTES, "another part, or too little room");
	int is = bring_to(to, 1);
	ringed += is;
	return (uint32_t)is;
}

static int wanted(void) { int is = rare_code(); users += is; return is; }
static void done_with(void) { users--; CHECK(rare_over(7) == 7, "what it hands on"); }
static void stays_there(void) { CHECK((!users && !rings) || !memcmp(part, looks[rings], RARE_BYTES), "something came over it"); }
static void rings_end(void) { rings = 0; ripple_gone(); }

/* A picture's own code, or sentences: all of that memory, until something else comes there */
#define PICTURE 5
static int lent;
static void lend(void)
{
	rings = 0;
	memcpy(disk_lend(), picture, DISK_LENT);
	CHECK(disk_holds(PICTURE) == PICTURE, "it is not noted whose that is");
}
static void still_lent(void)
{
	int is = disk_holds(0) == PICTURE;
	lent += is;
	CHECK(!is || !memcmp(disk_ahead, picture, DISK_LENT), "something came over what is said to be there");
}

static void put32(uint8_t *p, uint32_t v)
{
	for (int i = 0; i < 4; i++)
		p[i] = (uint8_t)(v >> 8 * i);
}

static void entry(int i, uint32_t kind, uint32_t from)
{
	uint8_t *e = card[1][7 + i / 4] + i % 4 * 128; /* usually from sector 2 on */
	put32(e, kind);
	put32(e + 32, from);
	put32(e + 36, 0);
}

static void table(void)
{
	card[0][0][450] = 0x0c; /* the usual one: FatFs reads it by itself */
	card[1][0][450] = 0xee;
	memcpy(card[1][1], "EFI PART", 8);
	put32(card[1][1] + 72, 7);
	put32(card[1][1] + 84, 128);
	for (int i = 0; i < 128; i++)
		entry(i, 0, 0);
	entry(1, 0xc12a7328, 5);  /* the computer's own */
	entry(3, 0x0fc63daf, 6);  /* a system's: no boot sector there */
	entry(5, 0xebd0a0a2, 1000);
	put32(card[1][7 + 1] + 128 + 36, 1); /* beyond what sectors can be counted */
	entry(70, 0xebd0a0a2, BEGIN);
	card[1][5][0] = 0xeb;
	card[1][5][510] = 0x55;
	card[1][5][511] = 0xaa;
	card[1][6][0] = 0;
}

static int start(int d)
{
	card[1][BEGIN][0] = rand() % 2 ? 0xeb : 0xe9; /* written over by the test */
	card[1][BEGIN][510] = 0x55;
	card[1][BEGIN][511] = 0xaa;
	while (!wanted())
		;
	starting = 1;
	other_at = -1;
	int is = !(disk_initialize((BYTE)d) & STA_NOINIT);
	starting = 0;
	other_song(other_at); /* ..and that still has what is its own */
	CHECK(other_at < 0 || !memcmp(other, flash[other_at * size / 512], size), "a song gets what was read of the card");
	stays_there();
	done_with();
	if (d == CARD && is) {
		mounted = slot;
		away = 0;
		store_fs[CARD].wflag = 0;
	}
	return is;
}

static int odd_error;
int nand_read(uint32_t lba, uint32_t n, void *b)
{
	commands++;
	CHECK(!((uintptr_t)b & 3) && n && lba + n <= N, "built-in: address");
	if (rand() % 500 == 0) {
		odd_error = 1;
		return -1;
	}
	memcpy(b, flash[lba], n * 512);
	return 0;
}

int nand_write(uint32_t lba, uint32_t n, const void *b)
{
	CHECK(!((uintptr_t)b & 3) && n && lba + n <= N, "built-in: address for writing");
	CHECK(!closed, "written though it is closed");
	if (rand() % 500 == 0) {
		closed = rand() % 3 ? 1 : -(rand() % 7);
		return -1;
	}
	memcpy(flash[lba], b, n * 512);
	return 0;
}

static int synced;
int nand_flush(void) { synced++; return 0; }

int main(int argc, char **argv)
{
	srand(argc > 1 ? (unsigned)atoi(argv[1]) : 1);
	static uint8_t mem[9 * 1024 + 4] __attribute__((aligned(4)));
	uint32_t at[2] = { 0, 0 }, good[2] = { 0, 0 }, written[2] = { 0, 0 };
	LBA_t all_of_it;
	int closed_for = 0, stays = 0, met = 0;
	for (int i = 0; i < 2 * N * 512; i++)
		card[i / 512 / N][i / 512 % N][i % 512] = (uint8_t)rand();
	for (int i = 0; i < N * 512; i++)
		flash[i / 512][i % 512] = (uint8_t)rand();
	for (int i = 0; i < DISK_LENT; i++) {
		looks[0][i % RARE_BYTES] = (uint8_t)(i * 7 + i / 256);
		looks[1][i % RARE_BYTES] = (uint8_t)(i * 11 + i / 256);
		picture[i] = (uint8_t)(i * 13 + i / 256);
	}
	table();
	in = 1;
	nand_sectors = N;
	for (int i = 0; i < 3000000 && !fails; i++) {
		int r = rand() % 1000, d = rand() % 2;
		if (r < 2) { /* pulled, and put back or exchanged: nobody does it in under half a second */
			in = up = 0;
			away = 1;
			now += 500 + (uint32_t)rand() % 5000;
		} else if (r < 6 && !in) {
			in = 1;
			slot = rand() % 2;
			memset(bad, 0, sizeof(bad));
			if (rand() % 2)
				bad[BEGIN + 1 + rand() % (N - BEGIN - 1)] = 1;
		} else if (r < 8) { /* started anew */
			disk_forget(d);
			no_flash = rand() % 8 == 0;
			closed = !no_flash && rand() % 8 == 0 ? rand() % 2 ? 1 : -1 - rand() % 6 : 0;
			nand_sectors = no_flash ? 0 : N;
			int is = start(d);
			CHECK(is == (d == OWN ? !no_flash : in), "ready without reason, or not ready");
			if (d == OWN && is) { /* formatted in sectors of 512 or 1024 bytes */
				flash[0][11] = 0;
				flash[0][12] = rand() % 2 ? 2 : 4;
				CHECK(!disk_ioctl(OWN, GET_SECTOR_SIZE, &size) && (size == flash[0][12] * 256 || odd_error), "size of its sectors");
				odd_error = 0;
			}
		} else if (r < 9) {
			int failed = disk_status(CARD) & STA_NOINIT, is = disk_card();
			CHECK(is == (in ? 1 + away : 0), "a card seen or not seen");
			CHECK(!failed || is != 1 || !store_fs[CARD].wflag, "what the card has refused is still in the way");
			refuses = rand() % 4 == 0;
		} else if (r < 15) { /* FatFs is at work, and perhaps a song that has to start its card anew */
			if (rand() % 3 && users < 3)
				wanted();
			else if (users)
				done_with();
		} else if (r < 20) { /* rings of light, whatever else goes on: not while FatFs is at work, and until it needs the place again */
			int is = ripple_code();
			CHECK(!is == (users || !rings), "the rings are there or not");
			stays_there();
			if (is && rand() % 4 == 0)
				rings_end();
		} else if (r < 23) {
			if (!users)
				lend();
		} else if (r < 40) {
			now += (uint32_t)rand() % 400;
		} else {
			uint32_t two = d == OWN && size == 1024 ? 2 : 1, n = rand() % 4 ? 1 : 1 + (uint32_t)rand() % 9;
			int odd = rand() % 5 ? 0 : 1 + rand() % 3, write = rand() % 12 == 0, spoiled = 0;
			if (disk_status((BYTE)d) & STA_NOINIT && !start(d)) {
				CHECK(d == OWN ? no_flash : !in, "a good one did not start");
				continue;
			}
			uint32_t from = d == CARD ? base(mounted) : 0, all = (N - from) / two;
			at[d] = rand() % 6 ? at[d] + 1 : (uint32_t)rand();
			at[d] %= all;
			n = at[d] + n > all ? all - at[d] : n;
			uint32_t first = from + at[d] * two, bytes = n * two * 512;
			for (uint32_t k = 0; d == CARD && k < n; k++)
				spoiled |= bad[first + k];
			if (write)
				for (uint32_t k = 0; k < bytes; k++)
					mem[odd + k] = (uint8_t)rand();
			DRESULT e = write ? disk_write((BYTE)d, mem + odd, at[d], n) : disk_read((BYTE)d, mem + odd, at[d], n);
			CHECK(!e || d == OWN || !in || !up || spoiled || (write && refuses), "failed for no reason");
			CHECK(e || in || d == OWN, "answered without a card");
			CHECK(d == CARD || !closed || !(disk_status(OWN) & STA_NOINIT), "a song from there would be cut off");
			closed_for += e && write && d == OWN && closed;
			if (e && write && d == CARD) { /* it stays in FatFs' memory */
				store_fs[CARD].wflag = 1;
				if (rand() % 4 == 0) { /* but for a file that is being written it has to stay there */
					int writes = rand() % 2;
					song = rand() % 2;
					int is = writes ? disk_again() : disk_card(), failed = disk_status(CARD) & STA_NOINIT;
					CHECK(is == (in ? 1 + away : 0), "it is the same card, whatever the song has met");
					CHECK(is != 1 || song || !failed, "a card that goes on is not ready");
					CHECK(is != 1 || (writes ? song || store_fs[CARD].wflag : !store_fs[CARD].wflag), "what the card has refused");
					stays += is == 1 && writes;
					met += is == 1 && writes && failed;
					song = 0;
				}
			}
			if (!e) {
				CHECK(!memcmp(mem + odd, d == OWN ? flash[first] : card[slot][first], bytes), write ? "wrong data written" : "stale or wrong data");
				good[d]++;
				written[d] += (uint32_t)write;
			}
		}
		stays_there();
		still_lent();
	}
	while (users)
		done_with();
	rings_end();
	/* a folder of 64 sectors in a row */
	disk_forget(CARD);
	in = 1;
	memset(bad, 0, sizeof(bad));
	start(CARD);
	now += 1000;
	commands = 0;
	for (uint32_t i = 0; i < 64; i++)
		CHECK(!disk_read(CARD, mem, 60 + i, 1), "folder read");
	CHECK(commands == 8, "read-ahead does not work");
	while (!wanted())
		;
	commands = 0;
	for (uint32_t i = 0; i < 64; i++)
		CHECK(!disk_read(CARD, mem, 60 + i, 1), "folder read, by what FatFs has brought");
	CHECK(commands == 32, "read-ahead beside what FatFs has brought");
	stays_there();
	done_with();
	while (!ripple_code())
		;
	commands = 0;
	for (uint32_t i = 0; i < 64; i++)
		CHECK(!disk_read(CARD, mem, 60 + i, 1), "folder read, beside the rings");
	CHECK(commands == 32, "read-ahead beside the rings");
	stays_there();
	for (none = 0; none < 2; none++) { /* they are over, or could not be read */
		rings_end();
		CHECK(!none || !ripple_code(), "the rings are there though they cannot be read");
		commands = 0;
		for (uint32_t i = 0; i < 64; i++)
			CHECK(!disk_read(CARD, mem, 60 + i, 1), "folder read, after the rings");
		CHECK(commands == 8, "read-ahead after the rings");
	}
	none = 0;
	CHECK(brought > 1000 && missed > 50 && ringed > 1000 && lent > 1000, "FatFs or the rings hardly ever brought anything");
	/* the file system begins in the middle of a card that says it has no sectors */
	disk_forget(CARD);
	slot = 1;
	start(CARD);
	sd_sectors = commands = 0;
	CHECK(disk_read(CARD, mem, 5, 1) == RES_PARERR && disk_write(CARD, mem, 5, 1) == RES_PARERR && !commands, "beyond the end of a card without a size");
	CHECK(!disk_ioctl(CARD, GET_SECTOR_COUNT, &all_of_it) && !all_of_it, "the size of a card without a size");
	no_flash = closed = 0;
	nand_sectors = N;
	disk_forget(OWN);
	CHECK(start(OWN) && !disk_status(OWN), "the built-in storage can be written");
	read_only = 1; /* so that FatFs refuses to change a file, instead of failing half way */
	CHECK(disk_status(OWN) == STA_PROTECT && !disk_status(CARD) && !disk_read(OWN, mem, 0, 1), "it is protected, and can be read");
	CHECK(!disk_ioctl(CARD, CTRL_SYNC, 0) && !synced && !disk_ioctl(OWN, CTRL_SYNC, 0) && synced == 1, "what waits for the built-in storage is written");
	CHECK(good[CARD] > 100000 && good[OWN] > 100000, "hardly anything was read");
	CHECK(written[CARD] > 10000 && written[OWN] > 10000, "hardly anything was written");
	CHECK(closed_for > 1000 && dropped >= closed_for, "it hardly ever closed");
	CHECK(anew > 1000 && stays > 1000 && met > 300, "the card hardly ever refused anything");
	printf(fails ? "disk_test: %d FAILED\n" : "disk_test: all passed\n", fails);
	return fails != 0;
}
