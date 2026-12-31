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

#define N 200 /* sectors */
static int fails;
#define CHECK(c, m) do { if (!(c)) { printf("FAIL %s:%d %s\n", __FILE__, __LINE__, m); fails++; } } while (0)

static uint8_t card[2][N][512], flash[N][512], bad[N];
static int no_flash, closed; /* the driver refused it at the start; it has stopped since: 1 = only for writing, 3 = altogether */
uint32_t nand_sectors;
static int in, slot, up; /* a card is in; which; started since it was put in */
static int mounted; /* the card whose file system FatFs knows */
static int starting;
#define BEGIN 40
static uint32_t base(int s) { return s ? BEGIN : 0; }
static uint32_t now, commands;
uint32_t sd_sectors, sd_id;
uint8_t sd_locked;
int stores = 3;
FATFS store_fs[STORES]; /* none is known: then nobody looks whether Files was cut short there */

void player_fill(void) { }
uint32_t clock_ms(void) { return now; }

int sd_init(void)
{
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
	if (!in || !up || lba + n > N)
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
	CHECK(d == OWN && closed == 1, "what waits in memory is dropped for no reason");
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
	starting = 1;
	int is = !(disk_initialize((BYTE)d) & STA_NOINIT);
	starting = 0;
	if (d == CARD && is)
		mounted = slot;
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
		closed = rand() % 3 ? 1 : 3 * (rand() % 2);
		return -1;
	}
	memcpy(flash[lba], b, n * 512);
	return 0;
}

static int synced;
int nand_flush(void) { synced++; return 0; }

int main(void)
{
	static uint8_t mem[9 * 1024 + 4] __attribute__((aligned(4)));
	uint32_t at[2] = { 0, 0 }, good[2] = { 0, 0 }, written[2] = { 0, 0 };
	WORD size = 0;
	LBA_t all_of_it;
	int closed_for = 0;
	for (int i = 0; i < 2 * N * 512; i++)
		card[i / 512 / N][i / 512 % N][i % 512] = (uint8_t)rand();
	for (int i = 0; i < N * 512; i++)
		flash[i / 512][i % 512] = (uint8_t)rand();
	table();
	in = 1;
	nand_sectors = N;
	for (int i = 0; i < 3000000 && !fails; i++) {
		int r = rand() % 1000, d = rand() % 2;
		if (r < 2) { /* pulled, and put back or exchanged: nobody does it in under half a second */
			in = up = 0;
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
			closed = !no_flash && rand() % 8 == 0 ? 1 + rand() % 2 * 2 : 0;
			nand_sectors = no_flash ? 0 : N;
			int is = start(d);
			CHECK(is == (d == OWN ? !no_flash && closed < 2 : in), "ready without reason, or not ready");
			if (d == OWN && is) { /* formatted in sectors of 512 or 1024 bytes */
				flash[0][11] = 0;
				flash[0][12] = rand() % 2 ? 2 : 4;
				CHECK(!disk_ioctl(OWN, GET_SECTOR_SIZE, &size) && (size == flash[0][12] * 256 || odd_error), "size of its sectors");
				odd_error = 0;
			}
		} else if (r < 9) {
			CHECK(!disk_card() == !in, "a card seen or not seen");
		} else if (r < 40) {
			now += (uint32_t)rand() % 400;
		} else {
			uint32_t two = d == OWN && size == 1024 ? 2 : 1, n = rand() % 4 ? 1 : 1 + (uint32_t)rand() % 9;
			int odd = rand() % 5 ? 0 : 1 + rand() % 3, write = rand() % 12 == 0, spoiled = 0;
			if (disk_status((BYTE)d) & STA_NOINIT && !start(d)) {
				CHECK(d == OWN ? no_flash || closed > 1 : !in, "a good one did not start");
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
			CHECK(!e || d == OWN || !in || !up || spoiled, "failed for no reason");
			CHECK(e || in || d == OWN, "answered without a card");
			CHECK(d == CARD || closed != 1 || !(disk_status(OWN) & STA_NOINIT), "a song from there would be cut off");
			closed_for += e && write && d == OWN && closed == 1;
			if (!e) {
				CHECK(!memcmp(mem + odd, d == OWN ? flash[first] : card[slot][first], bytes), write ? "wrong data written" : "stale or wrong data");
				good[d]++;
				written[d] += (uint32_t)write;
			}
		}
	}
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
	printf(fails ? "disk_test: %d FAILED\n" : "disk_test: all passed\n", fails);
	return fails != 0;
}
