/* Host test of diskio.c: random reads and writes on a card that is pulled, exchanged and has bad
 * sectors. Whatever a successful read returns must be what the card in the slot holds. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "ff.h"
#include "diskio.h"
#include "sd.h"

#define N 200 /* sectors */
static int fails;
#define CHECK(c, m) do { if (!(c)) { printf("FAIL %s:%d %s\n", __FILE__, __LINE__, m); fails++; } } while (0)

static uint8_t card[2][N][512], bad[N];
static int in, slot, up; /* a card is in; which; started since it was put in */
static uint32_t now, commands;
uint32_t sd_sectors;
void disk_forget(void);

uint32_t clock_ms(void) { return now; }

int sd_init(uint32_t *dbg)
{
	(void)dbg;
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

int main(void)
{
	static uint8_t mem[9 * 512 + 4] __attribute__((aligned(4)));
	uint32_t at = 0, good = 0;
	for (int i = 0; i < 2 * N * 512; i++)
		card[i / 512 / N][i / 512 % N][i % 512] = (uint8_t)rand();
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
			disk_forget();
		} else if (r < 40) {
			now += (uint32_t)rand() % 400;
		} else {
			uint32_t n = rand() % 4 ? 1 : 1 + (uint32_t)rand() % 9;
			int odd = rand() % 5 ? 0 : 1 + rand() % 3, write = rand() % 12 == 0, spoiled = 0;
			at = rand() % 6 ? at + 1 : (uint32_t)rand();
			at %= N;
			n = at + n > N ? N - at : n;
			if (disk_status(0) & STA_NOINIT && disk_initialize(0) & STA_NOINIT) {
				CHECK(!in, "a good card did not start");
				continue;
			}
			for (uint32_t k = 0; k < n; k++)
				spoiled |= bad[at + k];
			if (write)
				for (uint32_t k = 0; k < n * 512; k++)
					mem[odd + k] = (uint8_t)rand();
			DRESULT e = write ? disk_write(0, mem + odd, at, n) : disk_read(0, mem + odd, at, n);
			CHECK(!e || !in || !up || spoiled, "failed for no reason");
			CHECK(e || in, "answered without a card");
			if (!e) {
				CHECK(!memcmp(mem + odd, card[slot][at], n * 512), write ? "wrong data written" : "stale or wrong data");
				good++;
			}
		}
	}
	/* a folder of 64 sectors in a row */
	disk_forget();
	in = 1;
	memset(bad, 0, sizeof(bad));
	disk_initialize(0);
	commands = 0;
	for (uint32_t i = 0; i < 64; i++)
		CHECK(!disk_read(0, mem, 100 + i, 1), "folder read");
	CHECK(commands == 8, "read-ahead does not work");
	CHECK(good > 100000, "hardly anything was read");
	printf(fails ? "disk_test: %d FAILED\n" : "disk_test: all passed\n", fails);
	return fails != 0;
}
