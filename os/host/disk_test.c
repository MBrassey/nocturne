/* Host test of diskio.c: random reads and writes on a card that is pulled, exchanged and has bad
 * sectors, and on the built-in storage without one. Whatever a successful read returns must be what the card in the
 * slot holds, or the built-in storage if there was none when it was last chosen. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "ff.h"
#include "diskio.h"
#include "sd.h"
#include "nand.h"

#define N 200 /* sectors */
static int fails;
#define CHECK(c, m) do { if (!(c)) { printf("FAIL %s:%d %s\n", __FILE__, __LINE__, m); fails++; } } while (0)

static uint8_t card[2][N][512], flash[N][512], bad[N];
static int no_flash, on_flash; /* on_flash: what must be in use */
uint32_t nand_sectors;
static int in, slot, up; /* a card is in; which; started since it was put in */
static uint32_t now, commands;
uint32_t sd_sectors;
void disk_forget(int pass);

uint32_t clock_ms(void) { return now; }

int sd_init(void)
{
	
	up = in;
	sd_sectors = in ? N : 0;
	return !in;
}

static int transfer(uint32_t lba, uint32_t n, uint8_t *b, int write)
{
	commands++;
	now += (uint32_t)rand() % 8;
	CHECK(!((uintptr_t)b & 3), "address not fit for DMA");
	CHECK(n && lba + n <= N, "beyond the end of the card");
	if (!in || !up || lba + n > N)
		return 1;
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

int nand_init(void)
{
	nand_sectors = no_flash ? 0 : N;
	return no_flash;
}

int nand_read(uint32_t lba, uint32_t n, void *b)
{
	commands++;
	CHECK(!((uintptr_t)b & 3) && n && lba + n <= N, "built-in: address");
	CHECK(on_flash, "changed to the built-in storage by itself");
	if (rand() % 500 == 0)
		return -1;
	memcpy(b, flash[lba], n * 512);
	return 0;
}

int main(void)
{
	static uint8_t mem[9 * 512 + 4] __attribute__((aligned(4)));
	uint32_t at = 0, good = 0, flash_good = 0;
	for (int i = 0; i < 2 * N * 512; i++)
		card[i / 512 / N][i / 512 % N][i % 512] = (uint8_t)rand();
	for (int i = 0; i < N * 512; i++)
		flash[i / 512][i % 512] = (uint8_t)rand();
	in = 1;
	for (int i = 0; i < 3000000 && !fails; i++) {
		int r = rand() % 1000;
		if (r < 2) { /* pulled, and put back or exchanged: nobody does it in under half a second */
			in = up = 0;
			now += 500 + (uint32_t)rand() % 5000;
		} else if (r < 6 && !in) {
			in = 1;
			slot = rand() % 2;
			memset(bad, 0, sizeof(bad));
			if (rand() % 2)
				bad[rand() % N] = 1;
		} else if (r < 8) {
			disk_forget(0);
			no_flash = rand() % 4 == 0;
			on_flash = !in && !no_flash;
			if (disk_initialize(0) & STA_NOINIT)
				CHECK(!in && no_flash, "nothing was chosen");
			CHECK(!disk_builtin() == !on_flash, "the wrong one was chosen");
		} else if (r < 40) {
			now += (uint32_t)rand() % 400;
		} else {
			uint32_t n = rand() % 4 ? 1 : 1 + (uint32_t)rand() % 9;
			int odd = rand() % 5 ? 0 : 1 + rand() % 3, write = rand() % 12 == 0, spoiled = 0;
			at = rand() % 6 ? at + 1 : (uint32_t)rand();
			at %= N;
			n = at + n > N ? N - at : n;
			if (disk_status(0) & STA_NOINIT && disk_initialize(0) & STA_NOINIT) {
				CHECK(!in && !on_flash, "a good card did not start");
				continue;
			}
			for (uint32_t k = 0; k < n; k++)
				spoiled |= bad[at + k];
			if (write)
				for (uint32_t k = 0; k < n * 512; k++)
					mem[odd + k] = (uint8_t)rand();
			DRESULT e = write ? disk_write(0, mem + odd, at, n) : disk_read(0, mem + odd, at, n);
			CHECK(!e || on_flash || !in || !up || spoiled, "failed for no reason");
			CHECK(e || in || on_flash, "answered without a card");
			CHECK(e || !on_flash || !write, "wrote to the built-in storage");
			flash_good += !e && on_flash;
			if (!e) {
				CHECK(!memcmp(mem + odd, on_flash ? flash[at] : card[slot][at], n * 512), write ? "wrong data written" : "stale or wrong data");
				good++;
			}
		}
	}
	/* a folder of 64 sectors in a row */
	disk_forget(0);
	in = 1;
	on_flash = 0;
	memset(bad, 0, sizeof(bad));
	disk_initialize(0);
	commands = 0;
	for (uint32_t i = 0; i < 64; i++)
		CHECK(!disk_read(0, mem, 100 + i, 1), "folder read");
	CHECK(commands == 8, "read-ahead does not work");
	CHECK(good > 100000 && flash_good > 100000, "hardly anything was read");
	printf(fails ? "disk_test: %d FAILED\n" : "disk_test: all passed\n", fails);
	return fails != 0;
}
