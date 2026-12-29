/* FatFs disk glue: drive 0 = microSD. */
#include "ff.h"
#include "diskio.h"
#include "lcd.h" /* clock_ms() */
#include "sd.h"
#include "audio.h" /* LOWBSS */
#include <string.h>

static int sd_ok;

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
	return (pdrv == 0 && sd_ok) ? 0 : STA_NOINIT;
}

DSTATUS disk_initialize(BYTE pdrv)
{
	static uint32_t dbg[8];
	if (pdrv != 0)
		return STA_NOINIT;
	if (!sd_ok) {
		sd_ok = sd_init(dbg) == 0;
		held = 0;
		ahead_n = AHEAD;
	}
	return sd_ok ? 0 : STA_NOINIT;
}

void disk_forget(void) { sd_ok = 0; } /* card may have been changed: next mount re-inits it */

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

DRESULT disk_read(BYTE pdrv, BYTE *buff, LBA_t sector, UINT count)
{
	int odd = (uintptr_t)buff & 3, err = 0;
	if (pdrv != 0 || !sd_ok)
		return RES_NOTRDY;
	if (!odd && count > 1)
		return done(sd_read((uint32_t)sector, count, buff));
	for (; count && !err; count--, sector++, buff += 512) {
		if (!is_held(sector)) {
			UINT n = sd_sectors - sector < ahead_n ? sd_sectors - sector : ahead_n;
			first = sector;
			held_t = clock_ms();
			err = sd_read((uint32_t)sector, n, ahead);
			if (err && n > 1) { /* a bad sector nobody asked for must do no harm */
				ahead_n = n = 1;
				err = sd_read((uint32_t)sector, 1, ahead);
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
	case GET_SECTOR_COUNT:
		*(LBA_t *)buff = sd_sectors;
		return RES_OK;
	case GET_BLOCK_SIZE:
		*(DWORD *)buff = 1;
		return RES_OK;
	}
	return RES_PARERR;
}
