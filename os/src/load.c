/* See load.h. */
#include <string.h>
#include "load.h"
#include "nand.h"

struct entry { char name[16]; uint32_t sector, bytes, zero, sum; }; /* of the list, from the image's second sector on */
#define LIST 16 /* what comes behind it */
uint32_t load_wall;

uint32_t load(const char *name, void *to, uint32_t room)
{
	const struct entry *e = to;
	for (int tries = 0; tries < 3; tries++) {
		uint32_t bytes = 0, from = 0, sum = 0, n;
		for (uint32_t at = 1; !bytes && at < LIST; at += n) {
			n = room / 512 < LIST - at ? room / 512 : LIST - at;
			if (nand_system(at, n, to))
				break;
			for (uint32_t i = 0; i < n * 512 / sizeof(*e); i++) {
				if (!memcmp(e[i].name, "NOCWALL ART", 11))
					load_wall = e[i].sector;
				if (!memcmp(e[i].name, name, 11)) {
					bytes = e[i].bytes;
					from = e[i].sector;
					sum = e[i].sum;
				}
			}
		}
		if (!bytes || bytes % 512 || bytes > room || nand_system(from, bytes / 512, to))
			continue;
		for (uint32_t i = 0; i < bytes / 4; i++)
			sum -= ((const uint32_t *)to)[i];
		if (!sum) {
			__asm__ volatile("dsb\n isb"); /* it may be code */
			return bytes;
		}
	}
	return 0;
}
