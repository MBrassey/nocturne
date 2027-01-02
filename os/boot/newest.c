/* Which update is to be started? See newest.h, and os/src/update.h for what one looks like.
 *
 * BREC reads what lies between the image and the disk through its map of the storage, as it reads the disk itself: the newest copy of
 * each page, wherever that is. The image has sector numbers and a function of its own. */
#include "newest.h"

/* BREC internals (brecf651), as in os/src/nand.c */
#define R8(a)      (*(volatile uint8_t *)(a))
#define DRIVER     0x113900u                  /* its functions for the storage.. */
#define DRIVER_LEN 0x2ac8u
#define DRIVER_CRC 0x75a42b83u                /* ..in the one version known */
#define START      REG(0x203780)              /* the first sector behind the image.. */
#define DISK       (REG(0x203638) >> 9)       /* ..and the first one of the disk */
#define MAPPED_READ 0x113ac9u                 /* read(sector, buf, count) for all that lies behind the image */
#define PLACES     8                          /* there are never more */
#define LIST       16                         /* the sector behind the list of files */
#define IMAGE      0x0ff0aa55u                /* the image's first word; the last halfword of that sector is the sum of the others */

/* free while BREC runs (tools/test_update.py) */
#define TABLE      ((uint32_t *)0x10a000)
#define PAGE       ((uint32_t *)0x10a800)
#define PAGE_MOST  32u                        /* sectors */

#define ATTEMPTS   3                          /* a single read may go wrong */

struct found { uint32_t version, at, sectors, crc, list; };

/* A table or a page in memory waits to be written. Reading could do that now, but it is up to the system: it restarts the player once
 * in that case (shell/storages.c), and then nothing waits any more. */
static int unsettled(void)
{
	return ((R8(0x203688) | R8(0x203690) | R8(0x203790) | R8(0x20379c) | R8(0x2037a8)) & 8) || R8(0x203693);
}

static void make_table(void)
{
	for (uint32_t i = 0; i < 256; i++) {
		uint32_t c = i;
		for (int bit = 0; bit < 8; bit++)
			c = c & 1 ? c >> 1 ^ 0xedb88320u : c >> 1;
		TABLE[i] = c;
	}
}

/* CRC-32, going on from c: it begins with ~0, and the complement of the last one is what counts */
static uint32_t crc(uint32_t c, const void *from, uint32_t bytes)
{
	const uint8_t *p = from;
	while (bytes--)
		c = TABLE[(uint8_t)(c ^ *p++)] ^ c >> 8;
	return c;
}

/* into PAGE */
static void read(reader how, uint32_t sector, uint32_t count)
{
	PAGE[0] = 0;
	wd_feed();
	how(sector, PAGE, count, 0);
}

/* The sum of the list of files in the image, by which an update knows its installation. 0 = it cannot be read */
static uint32_t installation(const struct loader *l)
{
	for (int i = 0; i < ATTEMPTS; i++) {
		const uint16_t *h = (const uint16_t *)PAGE;
		uint16_t sum = 0;
		read(l->read, l->base, 1);
		for (int n = 0; n < 255; n++)
			sum += h[n];
		if (PAGE[0] == IMAGE && sum == h[255])
			return PAGE[4];
	}
	return 0;
}

/* 1 = at this place begins an update for this installation */
static int head(uint32_t at, uint32_t installed, struct found *f)
{
	const struct update *u = (const struct update *)PAGE;
	for (int i = 0; i < ATTEMPTS; i++) {
		read(theirs(MAPPED_READ), at, 1);
		if (PAGE[0] != ('N' | 'O' << 8 | 'C' << 16 | 'T' << 24) || PAGE[1] != ('U' | 'R' << 8 | 'N' << 16 | 'E' << 24) ||
		    ~crc(~0u, u, sizeof(*u) - 4) != u->check)
			continue;
		*f = (struct found){ u->version, at, u->sectors, u->crc, u->list };
		return u->format == UPDATE_FORMAT && u->installed == installed && u->version > VERSION_NUMBER && !(u->version >> 24) &&
			u->sectors > LIST && u->sectors <= DISK - at;
	}
	return 0;
}

/* 1 = of the update at this place everything behind the head is as it was made, up to this sector */
static int right(uint32_t at, uint32_t sectors, uint32_t sum)
{
	for (int i = 0; i < ATTEMPTS; i++) {
		uint32_t c = ~0u;
		for (uint32_t s = 1, n; s < sectors; s += n) {
			n = PAGE_MOST - s % PAGE_MOST;
			if (n > sectors - s)
				n = sectors - s;
			read(theirs(MAPPED_READ), at + s, n);
			c = crc(c, PAGE, n * 512);
		}
		if (~c == sum)
			return 1;
	}
	return 0;
}

uint32_t newest(struct loader *l, uint32_t past)
{
	uint32_t below = past >> STARTS_BELOW, most = below ? below << 3 : ~0u; /* the same version may be there twice: then its place decides */
	make_table();
	if (~crc(~0u, (const void *)DRIVER, DRIVER_LEN) != DRIVER_CRC)
		return l->told.looked = LOOK_UNKNOWN, 0;
	if (unsettled())
		return l->told.looked = LOOK_UNSETTLED, 0;
	uint32_t installed = installation(l);
	if (!installed)
		return l->told.looked = LOOK_UNKNOWN, 0;
	for (;;) {
		struct found best = { 0 }, f;
		uint32_t rank = 0, i = 0;
		for (uint32_t at = START; i < PLACES && at < DISK; i++, at += UPDATE_STEP)
			if (head(at, installed, &f) && (f.version << 3 | i) > rank && (f.version << 3 | i) < most) {
				rank = f.version << 3 | i;
				best = f;
			}
		l->told.looked = i;
		if (!rank)
			return 0;
		if (right(best.at, LIST, best.list) && (!(past & ~START_LAST) || right(best.at, best.sectors, best.crc))) {
			l->base = l->told.from = best.at;
			l->told.not_from = ~best.at;
			l->read = theirs(MAPPED_READ);
			return best.version;
		}
		if (l->told.given_up < best.version)
			l->told.given_up = best.version;
		past = START_WHOLE; /* where one is damaged the others may be, too */
		most = rank;
	}
}
