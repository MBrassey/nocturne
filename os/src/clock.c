/* The time, and the processor's speed. */
#include "hw.h"
#include "crash.h"

struct effort effort;

/* The chip's fourth timer counts the crystal's 24 MHz down, whatever the processor does. The original system uses the first two. */
#define TIMER(o) REG(0xc0030160 + (o)) /* +0 bit 5: on, bit 2: once more after 0; +4 where it begins; +8 now */

/* USB is off from here on: a computer that has started this left it on, and the bus hangs if the processor's clock changes while
 * it runs. */
AT_START void clock_start(void)
{
	RMU_CTL = (RMU_CTL & ~0x18000u) | 1u << 24;
	CMU_DEVCLKEN |= 1u << 24;
	TIMER(4) = ~0u;
	TIMER(0) = 0x24;
}

__attribute__((noinline)) uint32_t cycles(void) { return ~TIMER(8) << 2; } /* a copy of it in each function here would be longer */

/* The time it has shown before is not lost: in between it is what the time was then, less that. */
void stopwatch(int which)
{
	effort.time[which] = cycles() - effort.time[which];
}

/* Must be called at least every 40 s. */
uint32_t clock_ms(void)
{
	static uint32_t before, rest, ms;
	uint32_t now = cycles();
	rest += now - before;
	before = now;
	ms += rest / CYCLES_PER_MS;
	rest %= CYCLES_PER_MS;
	return ms;
}

/* CMU_CTL: [1:0] where the processor's clock comes from, 1 the crystal, 2 DEVPLL, 3 COREPLL; [5:4] divides it by 1, 2, 4 or 8.
 * A change while USB is on stops the player for good, until its cable is out. With the cable there is no need to save power. */
uint32_t on_crystal(void)
{
	uint32_t was = CMU_CTL;
	stopwatch(RESTING);
	if (!USB_IS_ON)
		CMU_CTL = (was & ~0x33u) | 1;
	return was;
}

void clock_back(uint32_t was)
{
	if (CMU_CTL != was)
		CMU_CTL = was;
	stopwatch(RESTING);
}

__attribute__((always_inline)) static inline void settle(void) /* a part of cpu_speed(), wherever that lies */
{
	for (int i = 0; i < 2500; i++) /* 0.5 ms from the crystal */
		(void)CMU_CTL;
}

/* The original goes up to 144 MHz at the core voltage it starts with, and needs a higher one from there on: that goes up before the speed
 * does, and down after it. It waits 0.15 ms for the voltage and 0.1 for the PLL.
 * Never while a page of the built-in storage is read: that has its clock from the same PLL then. All else has the crystal's, or a PLL of
 * its own.
 * It calls nothing else: USB recovery comes here, too, when the rest of the system may be gone (link.ld).
 * Returns the speed it has then. If the power unit has not taken the higher voltage that is 144 MHz. */
int cpu_speed(int steps)
{
	if (USB_IS_ON)
		return REC->speed;
	REC->speed = (uint8_t)steps; /* before that: if it stops there it is because of this speed */
	uint32_t clock = CMU_CTL & ~0x33u, volts = CORE_VOLTAGE & ~0x1fu;
	CMU_CTL = clock | 1;
	if (steps > MHZ_144)
		CORE_VOLTAGE = volts | 0x10;
	settle();
	if (!(CORE_VOLTAGE & 0x10) && steps > MHZ_144)
		REC->speed = (uint8_t)(steps = MHZ_144);
	COREPLL = (COREPLL & ~0x7fu) | 0x80 | (uint32_t)steps * 8;
	settle();
	CMU_CTL = clock | 3;
	if (steps <= MHZ_144)
		CORE_VOLTAGE = volts | 0x0c;
	return steps;
}

/* One unit is 0.6 ms. There is nothing to do but to look at the time, so the processor runs from the crystal until then: that
 * saves most of what it takes. Everything else on the chip has a clock of its own, and the sound goes on. */
void delay(uint32_t units)
{
	for (uint32_t t = cycles(); units; units--) {
		wdt_feed();
		speed_look();
		t += 56000;
		uint32_t was = on_crystal();
		while ((int32_t)(t - cycles()) > 0)
			;
		clock_back(was);
	}
}
