/* Built-in storage, read only.
 *
 * The player's own boot program holds the driver for its flash chip, including the table of which
 * block holds what. It has mounted the storage by the time it starts us, and leaves the tables in
 * the 0x200000 memory. start.s copies the read functions out of the way of our stack; here the copy
 * is checked against the one version known, adjusted to its new address, and called. None of it is
 * part of this project, and without it (started over USB, another version) there is no storage.
 *
 * Nothing here can change the flash: the functions that program and erase return at once in the
 * copy, and a table with changes still to be written is refused. */
#include "nand.h"
#include "hw.h"

#define FROM  0x113900u
#define COPY  0x205000u /* as in start.s */
#define BYTES 0x2ad0u
#define SCRATCH 0x207b00u /* 1 KB */
#define MOVED (COPY - FROM)
#define NOTES 8 /* at the end: what the driver notes down when a page needs a second try */
#define H(a)  (*(volatile uint16_t *)((a) + MOVED))
#define W(a)  (*(volatile uint32_t *)((a) + MOVED))
#define R8(a)  (*(volatile uint8_t *)(a))
#define R32(a) (*(volatile uint32_t *)(a))

/* the boot program's tables */
#define ZONES     R8(0x203778)
#define PER_PAGE  R8(0x20377c)
#define START     R32(0x203780) /* sector number of the first one the driver translates */
#define USER_END  R32(0x203628) /* sectors */
#define USER_FROM R32(0x203638) /* bytes */

uint32_t nand_sectors;
static uint32_t base;
static uint8_t bad, broken;

/* The driver ignores pages it could not correct, so every page read comes through here. To see only
 * whether a page was written it reads all of it to an address past the end of the memory: the first
 * 1 KB tells as much, and goes to a real one. */
static int page(uint32_t *what)
{
	if (what[0] == 0x148000) {
		what[0] = SCRATCH;
		((uint8_t *)what)[14] = 2;
	}
	int r = ((int (*)(void *))(0x114af6 + MOVED + 1))(what);
	if (!r)
		bad = 1;
	return r;
}

/* A damaged table: the driver would wait here forever. */
static void damaged(void) { bad = broken = 1; }

static void call(uint32_t at, uint32_t fn)
{
	uint32_t d = (fn & ~1u) - (at + MOVED + 4);
	uint32_t s = d >> 31, j1 = !((d >> 23 & 1) ^ s), j2 = !((d >> 22 & 1) ^ s);
	H(at) = 0xf000 | s << 10 | (d >> 12 & 0x3ff);
	H(at + 2) = 0xd000 | j1 << 13 | j2 << 11 | (d >> 1 & 0x7ff);
}

int nand_init(void)
{
	static const uint16_t reads[] = { 0x3a52, 0x557c, 0x5c08, 0x5c70, 0x5cb6 };
	static const uint16_t addresses[] = { 0x61f8, 0x63bc, 0x63c0 };
	static const uint32_t sums[] = { /* of each 1 KB */
		0x0e625545, 0xc7932e39, 0x63c2033e, 0x81f4ad0d, 0xea62f122, 0xd1f2b1c9,
		0x86232a2b, 0x24977dac, 0x7f197716, 0xb6b9029b, 0xf96da729 };
	uint32_t sum = 0;
	if (nand_sectors)
		return broken;
	if (W(FROM) != 0x7a024991)
		return 1;
	for (uint32_t a = FROM; a < FROM + BYTES - NOTES;) {
		uint32_t i = (a - FROM) / 1024;
		sum = (sum << 5 | sum >> 27) ^ W(a);
		a += 4;
		if (!((a - FROM) & 1023) || a == FROM + BYTES - NOTES) {
			if (sum != sums[i])
				return 20 + (int)i;
			sum = 0;
		}
	}
	/* tables as a finished mount leaves them, and nothing waiting to be written */
	if (!ZONES || ZONES > 4 || !PER_PAGE || PER_PAGE > 64)
		return 30;
	if (USER_FROM & 511 || USER_FROM >> 9 < START)
		return 31;
	if (USER_END <= USER_FROM >> 9)
		return 32;
	static const uint8_t waiting[] = { 0x90, 0x9c, 0xa8 };
	for (int i = 0; i < 3; i++)
		if (R8(0x203700 + waiting[i]) & 8)
			return 40 + i;
	if (R8(0x203690) & 8)
		return 43;
	if (R8(0x203688) & 8)
		return 44;
	for (uint32_t p = 0x203710; p <= 0x203718; p += 4)
		if (R32(p) - FROM >= BYTES)
			return 5;
	for (uint32_t p = 0x203710; p <= 0x203718; p += 4)
		R32(p) += MOVED;
	R32(0x20370c) = 0; /* a hook into the part that is gone */
	for (int i = 0; i < 3; i++)
		W(0x110000 + addresses[i]) += MOVED;
	W(0x115d18) = (uint32_t)page;
	W(0x114c44) = 0x47702001; /* program: movs r0, #1; bx lr */
	W(0x114698) = 0x47702001; /* erase */
	H(0x115216) = 0x4770;     /* messages */
	for (int i = 0; i < 5; i++)
		call(0x110000 + reads[i], (uint32_t)page);
	call(0x115cd2, (uint32_t)damaged);
	H(0x115cd6) = 0xe00f; /* on to the function's end */
	__asm__ volatile("dsb\n isb");
	base = USER_FROM >> 9;
	nand_sectors = USER_END - base;
	return 0;
}

/* One flash page at a time: interrupts are off inside, and the sound needs its turn. */
int nand_read(uint32_t lba, uint32_t count, void *buf)
{
	uint8_t *p = buf;
	if (!nand_sectors || broken || lba >= nand_sectors || count > nand_sectors - lba)
		return -1;
	lba += base;
	while (count) {
		uint32_t n = PER_PAGE - (lba - START) % PER_PAGE;
		if (n > count)
			n = count;
		bad = 0;
		if (((int (*)(uint32_t, void *, uint32_t))(0x113ac8 + MOVED + 1))(lba, p, n) || bad)
			return -1;
		wdt_feed();
		lba += n;
		p += n * 512;
		count -= n;
	}
	return 0;
}
