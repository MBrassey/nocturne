/* The boot loader's two halves. The first (stub.c, newest.c) belongs to the installed version, and stays on the player for as long as
 * that does: it looks at the buttons, chooses a version and checks it. The second (parts.c) knows which parts a version of the system
 * has, and where they belong in the memory. The installed one's is built into the first half; an update brings its own, as
 * NOCLOAD.BIN, and so may be made in another way than the versions before it.
 * There will be players with first halves of any age. So nothing that one half tells the other here may ever change: docs/dev/start.md,
 * "What stays for ever". */
#ifndef A02_LOADER_H
#define A02_LOADER_H
#include <stdint.h>
#include "update.h"

#define REG(a)     (*(volatile uint32_t *)(a))
#define WD_CTL     REG(0xc003001c)

/* Reads sectors of the storage, at most 32 at a time. They go into the main memory (0x100000 to 0x137fff), to an address that can be divided by 4,
 * and not over 0x104000: the boot record takes this one for something else. What it returns means nothing: a page that cannot be read arrives
 * as rubbish. */
typedef int (*reader)(uint32_t sector, void *to, uint32_t count, uint32_t unused);

/* The second half is called at SECOND with this, as a function, while the player's boot record is still in the memory. No interrupt is on,
 * and the watchdog restarts the player after 5 seconds if nobody feeds it. If the version cannot be started the second half returns, and has
 * then changed nothing that somebody else still needs:
 *   0x100000-0x101fff  the stack (1 KB is free), and what the original system finds above it
 *   0x108000-0x109fff  the first half
 *   0x10e900-0x11df7f, 0x200000-0x207fff  the boot record, its variables, and the original system's kernel
 *   0x137da0-0x137fff  what outlives a restart
 *   0x300000-0x307fff  is full of FILL
 * Until it reads nothing more it needs the boot record itself; from then on all memory is its own but what outlives a restart. If it hangs or
 * crashes, the player restarts, and that was one of the version's three starts. */
struct loader {
	uint32_t kind;      /* 1. A first half that has more to say has a higher one */
	uint32_t base;      /* the version's list of files is in the 15 sectors behind this one, and counts from it */
	reader read;
	struct booted told; /* for the system */
};
#define SECOND     0x102000u
#define SECOND_MAX 0x2000u
#define FILL       0xaaaaaaaau

/* 0 = the file is at `to`, and its sum is right */
int load_file(const struct loader *l, const char *name, uint32_t to, uint32_t most);
/* The second half: starts the system. Returns if that is not possible. */
void start_parts(const struct loader *l);

/* A function of the boot record. The address is hidden from the compiler: GCC treats a call to a constant address that it has
 * carried into another function as unreachable and removes everything after it. */
static inline reader theirs(uint32_t at)
{
	__asm__("" : "+r"(at));
	return (reader)at;
}

/* The boot ROM leaves the watchdog running (seen in USB recovery: an unfed 2 s test reset
 * the player), so every wait loop feeds it. Feeding a stopped watchdog is harmless. */
static inline void wd_feed(void) { WD_CTL |= 1; }

#endif
