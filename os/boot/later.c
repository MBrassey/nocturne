/* A second half of the boot loader (loader.h) as a version may have it that comes in some years. It is on no player, only in tools/test_update.py: first
 * halves of any age have to start such a version, so what they promise has to be enough for one in which nothing else is as it is now. Here the
 * version has a list of its parts that is its own, with another sum. The system is larger than today's may be, and at another address. One part is
 * packed, two belong where the boot record's variables and the first half are, and one lies in the storage outside of the update. */
#include "loader.h"

#define VECTORS REG(0xe000ed08)
#define LIST    ((const uint32_t *)0x10a000)  /* today's list of files, as long as it is needed. Then pieces of parts */
#define PIECE   16u                           /* sectors */
#define PARTS   ((const struct part *)0x10c000)
#define PACKED  0x300000u                     /* where that one goes */
struct part { uint32_t sector, sectors, waits, to, bytes, sum; }; /* sector: from the update's first one on. waits: until nobody else needs `to` */

static void copy(uint32_t to, uint32_t from, uint32_t bytes)
{
	for (uint32_t i = 0; i < bytes; i += 4)
		REG(to + i) = REG(from + i);
}

static int read_part(const struct loader *l, const struct part *p)
{
	uint32_t out = p->waits, end = p->waits + p->bytes, sum = 2166136261u;
	for (uint32_t s = 0, n; s < p->sectors; s += n) {
		n = p->sectors - s < PIECE ? p->sectors - s : PIECE;
		wd_feed();
		l->read(l->base + p->sector + s, (void *)LIST, n, 0);
		if (p->to != PACKED) {
			copy(out, (uint32_t)LIST, n * 512);
			out += n * 512;
			continue;
		}
		for (const uint16_t *w = (const uint16_t *)LIST; w < (const uint16_t *)LIST + n * 256; w += 2) /* a word that is there w[0] times: w[1] is its half */
			for (uint32_t i = 0; i < w[0] && out < end; i++, out += 4)
				REG(out) = w[1] * 0x10001u;
	}
	for (uint32_t a = p->waits; a < end; a += 4)
		sum = (sum ^ REG(a)) * 16777619u;
	return out >= end && sum == p->sum;
}

void start_parts(const struct loader *l)
{
	const struct part *p = PARTS;
	l->read(l->base + 1, (void *)LIST, 15, 0);
	l->read(l->base + LIST[8 + 4], (void *)PARTS, 1, 0); /* the second file */
	for (; p->bytes; p++)
		if (!read_part(l, p)) {
			for (uint32_t a = 0x300000; a < 0x308000; a += 4)
				REG(a) = FILL;
			return;
		}
	__asm__ volatile("cpsid i");
	VECTORS = 0;
	for (p = PARTS; p->bytes; p++)
		if (p->to != p->waits)
			copy(p->to, p->waits, p->bytes);
	((void (*)(uint32_t))(PARTS->to | 1))(l->told.from);
}
