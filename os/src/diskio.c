/* FatFs disk glue: drive 0 = the microSD card or, without one, the built-in storage (read only). */
#include "ff.h"
#include "diskio.h"
#include "lcd.h" /* clock_ms() */
#include "sd.h"
#include "nand.h"
#include "audio.h" /* LOWBSS */
#include <string.h>

static int choose = 1; /* which of the two it is, is decided only when asked for: a card pulled out is an error */
static int twice; /* 1: the file system counts in 1024 bytes */
static int sd_ok, builtin; /* sd_ok: ready, whichever it is */
int nand_state;            /* what nand_init() said */

/* Read-ahead: folders are read one sector at a time, and a card needs milliseconds to find each,
 * so it brings the next ones with it. Nothing here outlives a write, an error, a restart of the
 * card or AHEAD_MS, which is less than it takes to change a card. */
#define AHEAD    8
#define AHEAD_MS 200
static uint32_t ahead[AHEAD * 128] LOWBSS __attribute__((aligned(4))); /* words: DMA; also for odd addresses */
static LBA_t first; /* the sector in ahead[0] */
static UINT held, ahead_n = AHEAD;
static uint32_t held_t;

DSTATUS disk_status(BYTE pdrv)
{
	return pdrv != 0 || !sd_ok ? STA_NOINIT : builtin ? STA_PROTECT : 0;
}

DSTATUS disk_initialize(BYTE pdrv)
{
	if (pdrv != 0)
		return STA_NOINIT;
	if (!sd_ok) {
		int stay = builtin && !choose;
		sd_ok = !stay && choose < 2 && sd_init() == 0;
		builtin = !sd_ok && (stay || choose) && (nand_state = nand_init()) == 0;
		sd_ok |= builtin;
		choose = 0;
		held = 0;
		ahead_n = AHEAD;
	}
	return disk_status(0);
}

/* card may have been changed: next mount re-inits it, or passes it over */
void disk_forget(int pass) { sd_ok = 0; choose = 1 + pass; }

/* A failed transfer may mean another card: with sd_ok off, the next file operation starts the card
 * and reads its file system again, and files that were open report an error. */
static DRESULT done(int err)
{
	if (err)
		sd_ok = 0;
	return err ? RES_ERROR : RES_OK;
}

static int is_held(LBA_t sector)
{
	return sector - first < held && clock_ms() - held_t < AHEAD_MS;
}

/* Is there a card now, whichever of the two is in use? Takes a few milliseconds. */
int disk_card(void)
{
	held = 0;
	if (sd_ok && !builtin) {
		if (!sd_read(0, 1, ahead))
			return 1;
		sd_ok = 0;
	}
	return sd_init() == 0;
}

uint32_t disk_builtin(void) { return builtin ? nand_sectors : 0; }

static uint32_t sectors(void) { return builtin ? nand_sectors : sd_sectors; }

static int get(uint32_t sector, uint32_t count, void *buf)
{
	return builtin ? nand_read(sector, count, buf) : sd_read(sector, count, buf);
}

DRESULT disk_read(BYTE pdrv, BYTE *buff, LBA_t sector, UINT count)
{
	int odd = (uintptr_t)buff & 3, err = 0;
	UINT one = 1u << twice;
	sector <<= twice;
	count <<= twice;
	if (pdrv != 0 || !sd_ok)
		return RES_NOTRDY;
	if (!odd && count > one)
		return done(get((uint32_t)sector, count, buff));
	for (; count && !err; count--, sector++, buff += 512) {
		if (!is_held(sector)) {
			UINT n = sectors() - sector < ahead_n ? sectors() - sector : ahead_n;
			first = sector;
			held_t = clock_ms();
			err = get((uint32_t)sector, n, ahead);
			if (err && n > 1) { /* a bad sector nobody asked for must do no harm */
				ahead_n = n = 1;
				err = get((uint32_t)sector, 1, ahead);
			}
			held = err ? 0 : n;
		}
		if (!err)
			memcpy(buff, ahead + (sector - first) * 128, 512);
	}
	return done(err);
}

DRESULT disk_write(BYTE pdrv, const BYTE *buff, LBA_t sector, UINT count)
{
	int err = 0;
	if (pdrv != 0 || !sd_ok)
		return RES_NOTRDY;
	if (builtin)
		return RES_WRPRT;
	held = 0;
	if (!((uintptr_t)buff & 3))
		return done(sd_write((uint32_t)sector, count, buff));
	for (; count && !err; count--, sector++, buff += 512) {
		memcpy(ahead, buff, 512);
		err = sd_write((uint32_t)sector, 1, ahead);
	}
	return done(err);
}

DRESULT disk_ioctl(BYTE pdrv, BYTE cmd, void *buff)
{
	(void)pdrv;
	switch (cmd) {
	case CTRL_SYNC:
		return RES_OK;
	case GET_SECTOR_SIZE: /* as the disk was formatted, unless it has partitions */
		twice = 0;
		if (builtin && !disk_read(0, (BYTE *)ahead, 0, 1))
			twice = ((BYTE *)ahead)[11] == 0 && ((BYTE *)ahead)[12] == 4;
		*(WORD *)buff = (WORD)(512 << twice);
		return RES_OK;
	case GET_SECTOR_COUNT:
		*(LBA_t *)buff = sectors() >> twice;
		return RES_OK;
	case GET_BLOCK_SIZE:
		*(DWORD *)buff = 1;
		return RES_OK;
	}
	return RES_PARERR;
}
