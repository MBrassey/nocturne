/* The boot loader's second half: loads the parts of this version of the system, and starts it. See loader.h. */
#include "loader.h"

#define DEVPLL        REG(0xc0000114)

#define A02OS_ADDR    0x120000u               /* the word at 0x130000 is 0 in the image */
#define A02OS_MAX     0x17c00u                /* what outlives a restart begins in the next sector (0x137d80, update.h) */
#define LIST          0x10a000u               /* the list of files; free until the startup picture gets there */
#define LIST_BYTES    0x1e00u

/* The second part of the system. The storage controller does not reach that memory, so it goes there in pieces.
 * BREC has switched the memory on and filled it with 0xaa; the original system gets it back like that. */
#define MORE_ADDR     0x300000u
#define MORE_MAX      0x8000u
#define VIA           SIDE_WAIT

/* The third part belongs where the original system's data already lies, and the startup picture where BREC runs. So they wait
 * elsewhere until neither is needed any more. BREC's read path and its variables stay clear of both waiting areas
 * (tools/test_boot.py). */
#define SIDE_ADDR     0x200000u
#define SIDE_WAIT     0x104200u               /* past 0x104000: BREC treats that one address specially */
#define SIDE_MAX      0x3000u
#define BOOT_ADDR     0x10a000u
#define BOOT_WAIT     0x11a000u               /* KER_TEXT was here: only used once the system is verified */
#define BOOT_MAX      0x5600u

extern void enter_a02os(void) __attribute__((noreturn));     /* enter.s */

static uint32_t sum32(const uint32_t *p, uint32_t bytes)
{
	uint32_t s = 0;
	for (uint32_t i = 0; i < bytes / 4; i++)
		s += p[i];
	return s;
}

static void copy(uint32_t to, uint32_t from, uint32_t bytes)
{
	volatile uint32_t *d = (volatile uint32_t *)to;
	const uint32_t *s = (const uint32_t *)from;
	for (uint32_t i = 0; i < bytes / 4; i++)
		d[i] = s[i];
}

struct file { char name[16]; uint32_t sector, bytes, zero, sum; }; /* as in load.c; the name has 8 + 3 letters */

static const struct file *find(const char *name)
{
	for (const struct file *f = (const struct file *)LIST; f < (const struct file *)(LIST + LIST_BYTES) && f->name[0]; f++) {
		int n = 0;
		while (n < 11 && f->name[n] == name[n])
			n++;
		if (n == 11)
			return f;
	}
	return 0;
}

int load_file(const struct loader *l, const char *name, uint32_t to, uint32_t most)
{
	l->read(l->base + 1, (void *)LIST, LIST_BYTES >> 9, 0);
	const struct file *f = find(name);
	if (!f || !f->bytes || (f->bytes & 0x1ff) || f->bytes > most)
		return 1;
	for (uint32_t done = 0; done < f->bytes; ) {
		uint32_t n = (f->bytes - done) >> 9, at = to >= MORE_ADDR ? VIA : to + done, room = to >= MORE_ADDR ? SIDE_MAX >> 9 : 32;
		if (n > room)
			n = room;
		wd_feed();
		l->read(l->base + f->sector + (done >> 9), (void *)at, n, 0);
		if (at != to + done)
			copy(to + done, at, n << 9);
		done += n << 9;
	}
	return sum32((const uint32_t *)to, f->bytes) != f->sum;
}

void start_parts(const struct loader *l)
{
	if (load_file(l, "A02OS   BIN", A02OS_ADDR, A02OS_MAX))
		return;
	if (load_file(l, "NOCMORE BIN", MORE_ADDR, MORE_MAX) || load_file(l, "NOCSIDE BIN", SIDE_WAIT, SIDE_MAX)) {
		for (uint32_t a = MORE_ADDR; a < MORE_ADDR + MORE_MAX; a += 4)
			REG(a) = FILL;
		return;
	}
	/* From here on the system starts, with or without its picture (it checks it itself). */
	int art = 0;
	for (int i = 0; i < 3 && !art; i++)             /* a single read may go wrong */
		art = !load_file(l, "NOCBOOT ART", BOOT_WAIT, BOOT_MAX);
	__asm__ volatile("cpsid i");                    /* BREC and its interrupts end here */
	DEVPLL = 0x88;                                  /* 48 MHz and running, as USB recovery leaves it */
	copy(SIDE_ADDR, SIDE_WAIT, SIDE_MAX);
	copy(BOOT_ADDR, BOOT_WAIT, BOOT_MAX);
	if (!art)
		REG(BOOT_ADDR) = 0;
	*BOOTED = l->told;
	enter_a02os();
}
