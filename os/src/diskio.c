/* FatFs disk glue: drive 0 = microSD. */
#include "ff.h"
#include "diskio.h"
#include "sd.h"
#include <string.h>

static int sd_ok;

DSTATUS disk_status(BYTE pdrv)
{
	return (pdrv == 0 && sd_ok) ? 0 : STA_NOINIT;
}

DSTATUS disk_initialize(BYTE pdrv)
{
	static uint32_t dbg[8];
	if (pdrv != 0)
		return STA_NOINIT;
	if (!sd_ok)
		sd_ok = sd_init(dbg) == 0;
	return sd_ok ? 0 : STA_NOINIT;
}

void disk_forget(void) { sd_ok = 0; } /* card may have been changed: next mount re-inits it */

/* A failed transfer may mean another card: with sd_ok off, the next file operation starts the card
 * and reads its file system again, and files that were open report an error. */
static DRESULT transfer(BYTE pdrv, BYTE *buff, LBA_t sector, UINT count, int write)
{
	static uint32_t bounce[128]; /* DMA needs word-aligned memory */
	int odd = (uintptr_t)buff & 3, err = 0;
	if (pdrv != 0 || !sd_ok)
		return RES_NOTRDY;
	if (!odd)
		err = write ? sd_write((uint32_t)sector, count, buff) : sd_read((uint32_t)sector, count, buff);
	for (UINT i = 0; odd && i < count && !err; i++) {
		if (write) {
			memcpy(bounce, buff + i * 512, 512);
			err = sd_write((uint32_t)sector + i, 1, bounce);
		} else {
			err = sd_read((uint32_t)sector + i, 1, bounce);
			memcpy(buff + i * 512, bounce, 512);
		}
	}
	if (err)
		sd_ok = 0;
	return err ? RES_ERROR : RES_OK;
}

DRESULT disk_read(BYTE pdrv, BYTE *buff, LBA_t sector, UINT count)
{
	return transfer(pdrv, buff, sector, count, 0);
}

DRESULT disk_write(BYTE pdrv, const BYTE *buff, LBA_t sector, UINT count)
{
	return transfer(pdrv, (BYTE *)buff, sector, count, 1);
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
