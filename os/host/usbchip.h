/* The chip around the USB controller, for the tests of usbdev.c and usbdisk.c: its clocks, resets and timer, the cable, and what must never
 * happen there. Both have a CHECK() of their own, pass(), which lets the time go on, and reaches(), which knows what lies in main memory
 * on the player, before this. Where more of the chip is needed MORE_REG(a) tells where its register at a is, or 0. */
#ifndef USBCHIP_H
#define USBCHIP_H
#include <string.h>
#include "hw.h"
#include "crash.h"
#include "usbhw.h"

static double us;
struct record sim_record, sim_last;
static uint32_t cmu = 0x1c01, cmu_was = 0x1c01, pll = 0x90, pll_was = 0x90, volts = 0x32e7510c, volts_was = 0x32e7510c, rmu = 0x18000, devclk, line_clock, more_clocks, timer[4];
static int cable, usual, was_on; /* usual: it stays at 96 MHz */
static double on_since, off_since, let_go;
static __attribute__((unused)) int vanished; /* how often USB went off while the cable was in */

static void changes(void)
{
	int on = (rmu & 0x18000) == 0x18000 && devclk & 0x8000;
	CHECK((cmu == cmu_was && pll == pll_was && volts == volts_was) || !(rmu & 0x18000), "the clock changes while USB is on");
	CHECK(!on || ((cmu & 0x33) == 3 && (pll & 0x7f) == (usual ? 16 : 24) && (volts & 0x1f) == 0x0c), "USB at another speed");
	CHECK(!on || line_clock == 0x3055, "its line part has no clock");
	cmu_was = cmu;
	pll_was = pll;
	volts_was = volts;
	if (on != was_on) {
		*(on ? &on_since : &off_since) = us;
		CHECK(!on || cable, "on without a cable");
		CHECK(on || us - let_go > 900, "its line part has no time to let go of the line");
		vanished += !on && cable;
		uh_power(on);
		was_on = on;
	}
}

#ifndef MORE_REG
#define MORE_REG(a) 0
#endif
volatile uint32_t *sim_reg(uint32_t a)
{
	static uint32_t other[4], sign, quiet;
	static int i;
	changes();
	CHECK(!quiet, "only to be read");
	pass(.05);
	uint32_t *more = MORE_REG(a);
	if (more)
		return more;
	switch (a) {
	case 0xc0000000: return &rmu;
	case 0xc0000110: return &pll;
	case 0xc0001000: return &cmu;
	case 0xc0010000: return &volts;
	case 0xc0001008: return &devclk;
	case 0xc0001100: return &line_clock;
	case 0xc0040004: return &more_clocks;
	case 0xc0030160: case 0xc0030164: return &timer[(a & 15) / 4];
	case 0xc0030168: pass(1); timer[2] = (uint32_t)-(int64_t)(us * 24); return &timer[2];
	case 0xc0010028: sign = (uint32_t)cable << 30; return &sign;
	case 0xc0001010: case 0xc0001014: case 0xc0070204: case 0xc0070504: return &quiet; /* both storages run from the crystal, no transfer is under way */
	}
	CHECK(0, "a register that is none of its business");
	return &other[i++ & 3];
}
uint32_t sim_at(int channel, const void *p, uint32_t n)
{
	uint32_t at = 0x100000 + 0x20000 * (uint32_t)channel;
	CHECK(!channel || reaches(p, n), "the controller does not reach a variable");
	uh_ram(at, n, (void *)(uintptr_t)p);
	return at;
}
uint32_t sim_usb(uint32_t o) { changes(); pass(.05); return uh_read(o); }
void sim_usb_set(uint32_t o, uint32_t v)
{
	changes();
	pass(.05);
	if (o == 0x114 && v & 1)
		let_go = us;
	uh_write(o, v);
}

static const struct { uint32_t at, size; } room[] = { { 0x100000, 0x38000 }, { 0x158000, 0x8000 }, { 0x200000, 0x8000 }, { 0x300000, 0x8000 } };
static uint8_t memory[4][0x38000];
static const uint8_t *at_player(uint32_t at)
{
	for (int i = 0; i < 4; i++)
		if (at - room[i].at < room[i].size)
			return &memory[i][at - room[i].at];
	return 0;
}
const void *sim_memory(uint32_t at) { CHECK(at_player(at), "memory that is not there"); return at_player(at); }

int usb_powered(void) { return (REG(0xc0010028) & 1u << 30) != 0; }

#endif
