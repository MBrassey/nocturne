/* What names lead to is taken, after a computer was cut off in the middle of writing (os/src/claim.h): on the image of a storage, without the rest of the
 * system. claim_test.py makes the images, and looks by itself at what has become of them.
 *   claim IMAGE [LOG] [NAME=VALUE]...
 * Whatever is written also goes to the file LOG: for each sector its number, in four bytes, and what is in it. At the end a line says how often it read and
 * wrote, how many ms that takes with a card that needs 1 ms to find a place and 60 us for a sector, as in the simulator, how long nobody looks for a button,
 * how often it writes if the same is done once more, and how often it still tried something after the card had failed.
 *   fails=N    the card fails from the Nth time on that it reads or writes
 *   slow=N     all takes N times as long
 *   locked=1   it can only be read */
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "../os/src/fs.c"
#include "limit.h"

const char *__ubsan_default_options(void) { return "halt_on_error=1:print_stacktrace=1"; }
static int image, log_file = -1, locked, mounted, slow = 1;
static uint32_t size, commands, reads, writes, fails = ~0u; /* size: of a sector */
static double us, looked, longest; /* the time; when it has looked for a button last, and how long it has not at the most */
static FATFS fs;
static LBA_t ahead; /* the first of eight sectors that the system has in memory, if somebody reads one (diskio.c) */
static UINT held;

void (*fill_also)(void);
void wdt_feed(void) { }
void wait_sign(void) { }
void player_turn(void) { }
int keys_lock;
uint8_t keys_again;
volatile uint32_t key_inject;
volatile uint32_t *sim_reg(uint32_t a) { static uint32_t r; (void)a; return &r; }
int ladder_key(void)
{
	longest = us - looked > longest ? us - looked : longest;
	looked = us;
	return 0;
}
uint32_t clock_ms(void) { return (uint32_t)((us += 20) / 1000); } /* it is asked again and again: the processor needs about as much in between */
int rare_code(void) { return 1; }
int rare_over(int result) { return result; }
int can_write(int d) { return !d && !locked; }
DWORD get_fattime(void) { return 0x5e216000; } /* 2027-01-01, 12:00 */
DSTATUS disk_status(BYTE d) { return d ? STA_NOINIT : locked ? STA_PROTECT : 0; }
DSTATUS disk_initialize(BYTE d) { return disk_status(d); }

static DRESULT turns(UINT n)
{
	us += (1000 + 60. * n * size / 512) * slow;
	return ++commands < fails || !mounted ? RES_OK : RES_ERROR;
}

DRESULT disk_ioctl(BYTE d, BYTE cmd, void *b)
{
	if (cmd == GET_SECTOR_SIZE)
		*(WORD *)b = (WORD)size;
	return d ? RES_NOTRDY : RES_OK;
}

DRESULT disk_read(BYTE d, BYTE *b, LBA_t at, UINT n)
{
	(void)d;
	if (n > 1 || at - ahead >= held) {
		reads++;
		if (turns(n > 1 ? n : 8 * 512 / size) != RES_OK)
			return RES_ERROR;
		ahead = at;
		held = n > 1 ? 0 : 8 * 512 / size;
	}
	return pread(image, b, n * (size_t)size, (off_t)at * size) == (ssize_t)(n * (size_t)size) ? RES_OK : RES_ERROR;
}

DRESULT disk_write(BYTE d, const BYTE *b, LBA_t at, UINT n)
{
	(void)d;
	writes++;
	held = 0;
	if (turns(n) != RES_OK)
		return RES_ERROR;
	for (UINT i = 0; log_file >= 0 && i < n; i++)
		if (write(log_file, &(uint32_t){ at + i }, 4) != 4 || write(log_file, b + i * size, size) != (ssize_t)size)
			return RES_ERROR;
	return pwrite(image, b, n * (size_t)size, (off_t)at * size) == (ssize_t)(n * (size_t)size) ? RES_OK : RES_ERROR;
}

static void claim(void)
{
	uint8_t *room[3];
	mounted = 0;
	FRESULT r = f_mount(&fs, "", 1);
	if (r != FR_OK) {
		printf("it cannot be mounted: %d\n", r);
		exit(3);
	}
	for (int i = 0; i < 3; i++)
		memset(room[i] = malloc(CLAIM_ROOM), 0xa5, CLAIM_ROOM); /* whatever was there */
	us = looked = longest = commands = reads = writes = held = 0;
	mounted = 1;
	f_claim(0, room[0], room[1], room[2]);
	ladder_key();
	for (int i = 0; i < 3; i++)
		free(room[i]);
}

static void too_long(int s) { (void)s; printf("FAIL: it does not end\n"); fflush(stdout); _exit(1); }

int main(int argc, char **v)
{
	uint8_t boot[512];
	limit(60, too_long);
	if (argc < 2 || (image = open(v[1], O_RDWR)) < 0 || pread(image, boot, 512, 0) != 512)
		return 2;
	size = boot[11] == 0 && boot[12] == 4 ? 1024 : 512;
	for (int i = 2; i < argc; i++) {
		if (!strncmp(v[i], "fails=", 6))
			fails = (uint32_t)atol(v[i] + 6);
		else if (!strncmp(v[i], "slow=", 5))
			slow = atoi(v[i] + 5);
		else if (!strncmp(v[i], "locked=", 7))
			locked = atoi(v[i] + 7);
		else
			log_file = open(v[i], O_WRONLY | O_CREAT | O_TRUNC, 0600);
	}
	claim();
	uint32_t after = commands > fails ? commands - fails : 0;
	printf("ok %u reads, %u writes, %.0f ms, %.0f without a look, goes on behind %u; ", reads, writes, us / 1000, longest / 1000, (unsigned)fs.last_clst);
	log_file = -1;
	writes = 0;
	slow = 1;
	if (commands < fails)
		claim();
	printf("once more %u writes; %u after the first failure\n", commands < fails ? writes : 0, after);
	return 0;
}
