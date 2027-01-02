/* The copying functions of src/libc.c on an emulated Cortex-M4: for every length and every address the same as byte by byte, and nothing beside it. */
#include <string.h>
#include "arm.h"

enum { MOST = 100, ROOM = 640 };
static uint8_t from[ROOM] __attribute__((aligned(4))), got[ROOM] __attribute__((aligned(4))), want[ROOM] __attribute__((aligned(4)));

static uint32_t any(void)
{
	static uint32_t r = 1;
	r ^= r << 13;
	r ^= r >> 17;
	r ^= r << 5;
	return r;
}

static void noise(uint8_t *p)
{
	for (int i = 0; i < ROOM; i++)
		p[i] = (uint8_t)any();
}

static int same(void)
{
	for (int i = 0; i < ROOM; i++)
		if (got[i] != want[i])
			return 0;
	return 1;
}

static void both(void)
{
	noise(got);
	for (int i = 0; i < ROOM; i++)
		want[i] = got[i];
}

static int copies(uint32_t n)
{
	int ok = 1;
	for (uint32_t way = 0; way < 16; way++) {
		uint8_t *to = got + 32 + way % 4, *s = from + 32 + way / 4;
		both();
		for (uint32_t i = 0; i < n; i++)
			want[32 + way % 4 + i] = s[i];
		ok &= memcpy(to, s, n) == to && same();
	}
	return ok;
}

/* Within one piece of memory, up and down, by so many bytes */
static int moves(uint32_t n, uint32_t by)
{
	int ok = 1;
	for (uint32_t way = 0; way < 8; way++) {
		uint32_t low = 64 + way % 4, to = way < 4 ? low : low + by, s = way < 4 ? low + by : low;
		both();
		for (uint32_t i = 0; i < n; i++)
			want[to + i] = got[s + i];
		ok &= memmove(got + to, got + s, n) == got + to && same();
	}
	return ok;
}

static int fills(uint32_t n)
{
	int ok = 1;
	for (uint32_t at = 0; at < 4; at++) {
		both();
		for (uint32_t i = 0; i < n; i++)
			want[32 + at + i] = 0xa7;
		ok &= memset(got + 32 + at, 0x7a7, n) == got + 32 + at && same();
	}
	return ok;
}

/* How many instructions a sector takes: one of them is 32 ns of the emulator's time (ARMRUN), and the timer goes at 25 MHz. */
static uint32_t takes(uint32_t off)
{
	enum { TIMES = 64 };
	REG(0xe000e014) = 0xffffff;
	REG(0xe000e018) = 0;
	REG(0xe000e010) = 5;
	while (!REG(0xe000e018))
		;
	uint32_t t = REG(0xe000e018);
	for (int i = 0; i < TIMES; i++)
		memcpy(got, from + off, 512);
	t -= REG(0xe000e018);
	REG(0xe000e010) = 0;
	return t * 40 / 32 / TIMES;
}

void main(void)
{
	int copy = 1, move = 1, fill = 1;
	noise(from);
	for (uint32_t n = 0; n <= MOST; n++) {
		copy &= copies(n);
		fill &= fills(n);
		for (uint32_t by = 0; by < 40; by += n % 3 + 1)
			move &= moves(n, by);
	}
	check(copy && copies(512) && copies(513), "copied: every length at every address, and nothing beside it");
	check(move && moves(400, 4) && moves(400, 36), "moved within one piece of memory, up and down");
	check(fill && fills(512), "filled");
	uint32_t all = takes(0), odd = takes(1);
	check(all < 120 && odd < 800, "a sector takes less than 120 instructions, from an odd address less than 800");
	end("copying");
}
