/* The end of nand.c: how an update gets to its place in front of the disk (update.h). Linked with updateapp.c, which alone needs it (link.ld), so nothing else can reach
 * it. Everything that nand.c does to be safe holds here, too: the driver's map says which blocks belong to a place, and forbidden() has the last word. */
#include "update.h"

/* There are as many places as update.h says between the image and the disk of every player known. Where it is not so, nobody knows what else lies there. */
uint32_t nand_places(void)
{
	return nand_writable() && nand_writes == NAND_WRITES && base - START == UPDATE_PLACES * UPDATE_STEP ? base - UPDATE_OURS * UPDATE_STEP : 0;
}

int nand_place(uint32_t sector, uint32_t count, const void *buf)
{
	uint32_t first = nand_places(), most = UPDATE_OURS * UPDATE_STEP;
	if (!first || battery_weak() || sector >= most || count > most - sector)
		return -1;
	return store(first + sector, count, buf);
}
