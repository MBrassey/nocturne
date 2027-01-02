/* See load.h. */
#include <string.h>
#include "load.h"
#include "hw.h"
#include "nand.h"
#include "player.h"
#include "power.h"
#include "update.h"

struct entry { char name[16]; uint32_t sector, bytes, zero, sum; }; /* of the list, from the image's second sector on */
#define LIST 16 /* what comes behind it */

#ifndef SIM /* sim.c has its own: there all parts are always in memory, and the wallpaper lies elsewhere */
/* In the image our files are one, NOCTURNE.BIN, and that is built like an update: its own list, and sectors counted from its beginning. Else the maker's
 * list, which has 15 sectors for all files, would be full. Only what the boot loader reads is in there as well (tools/image.py). */
static uint32_t our_file; /* its first sector */
uint32_t load_wall;
static struct entry rare; /* the file with what is AT_RARE: where it is, if the list could be read at the start */
static const char seldom[] = "NOCRARE COD";

int load_sectors(uint32_t sector, uint32_t count, void *to)
{
	uint32_t from = update_from();
	return from ? nand_mapped(from + sector, count, to, 1) : nand_system(our_file + sector, count, to);
}

/* 1 = this file is there, and its sum is right */
static int whole(const struct entry *is, void *to)
{
	uint32_t sum = is->sum;
	if (!is->bytes || load_sectors(is->sector, is->bytes / 512, to))
		return 0;
	for (uint32_t i = 0; i < is->bytes / 4; i++)
		sum -= ((const uint32_t *)to)[i];
	__asm__ volatile("dsb\n isb"); /* it may be code */
	return !sum;
}

uint32_t load(const char *name, void *to, uint32_t room)
{
	const struct entry *e = to;
	for (int tries = 0; tries < 3; tries++) {
		struct entry is = { .bytes = 0 };
		for (uint32_t at = 1, n; !is.bytes && at < LIST; at += n) {
			n = room / 512 < LIST - at ? room / 512 : LIST - at;
			if (load_sectors(at, n, to))
				break;
			for (uint32_t i = 0; i < n * 512 / sizeof(*e); i++)
				if (!memcmp(e[i].name, name, 11))
					is = e[i];
		}
		if (!(is.bytes % 512) && is.bytes <= room && whole(&is, to)) {
			memset((uint8_t *)to + is.bytes, 0, room - is.bytes);
			return is.bytes;
		}
	}
	return 0;
}

int load_rare(void *to)
{
	int tries = 3, was = player_within;
	player_within = 1; /* a song that read on would be in the middle of another file */
	if (rare.bytes)
		while (tries && !whole(&rare, to))
			tries--;
	else
		tries = load(seldom, to, RARE_BYTES) != 0;
	player_within = (uint8_t)was;
	return tries;
}
#endif

/* The maker's files are in the installed version alone. Ours come from the one that runs, which may be an update with other texts and letters */
#define THEIRS 0x80000000u
static const char ours[] START_TABLE = "NOC";
#define OF(name) (memcmp(name, ours, 3) ? THEIRS : 0)
static int sectors(uint32_t at, uint32_t sector, void *to)
{
#ifndef SIM /* where there is only one version */
	if (!(at & THEIRS))
		return load_sectors(sector, 1, to);
#endif
	(void)at;
	return nand_system(sector, 1, to);
}

AT_START static int find(const char *name, uint32_t bytes, struct entry *is)
{
	uint8_t b[512] __attribute__((aligned(4)));
	const struct entry *e = (const void *)b;
	for (uint32_t at = 1, tries = 3; at < LIST && tries;) {
		if (sectors(OF(name), at, b)) {
			tries--;
			continue;
		}
		for (uint32_t i = 0; i < sizeof(b) / sizeof(*e); i++)
			if (!memcmp(e[i].name, name, 11) && (!bytes || e[i].bytes == bytes)) {
				*is = e[i];
				return 1;
			}
		at++;
	}
	return 0;
}

AT_START uint32_t image_file(const char *name, uint32_t bytes)
{
	struct entry is;
	return find(name, bytes, &is) ? is.sector * 512 | OF(name) : 0;
}

#ifndef SIM
extern uint8_t __fifth_start[], __fifth_end[]; /* link.ld */

AT_START void load_begins(void)
{
	static const char all[] START_TABLE = "NOCTURNEBIN", wall[] START_TABLE = "NOCWALL ART", fifth[] START_TABLE = "NOCFIFTHCOD";
	uint32_t from = update_from();
	if (!from)
		from = our_file = image_file(all, 0) / 512;
	load_wall = image_file(wall, 0) / 512;
	find(seldom, 0, &rare);
	if (load_by_strip(fifth, __fifth_start, (uint32_t)(__fifth_end - __fifth_start)) || !from)
		return; /* !from: started over USB, or the storage does not answer. Then load() will find nothing else either */
	/* Whatever load() brings needs that. So this start has failed, as if it were one of the parts that the boot loader reads: that counts it, has a look at
	 * every byte of an update now, and after the third one goes on with another version or the original system */
	uint32_t v = STARTS[0] | START_WHOLE;
	STARTS[0] = v;
	STARTS[1] = ~v ^ STARTS_MARK;
	power_restart();
}
#endif

int image_read(uint32_t at, void *to, uint32_t n)
{
	uint8_t b[512] __attribute__((aligned(4)));
	while (n) {
		uint32_t from = at % 512, some = 512 - from < n ? 512 - from : n;
		if (sectors(at, (at & ~THEIRS) / 512, b))
			return 0;
		memcpy(to, b + from, some);
		to = (uint8_t *)to + some;
		at += some;
		n -= some;
	}
	return 1;
}
