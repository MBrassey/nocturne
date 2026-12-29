/* Power off / reboot. Register sequences are copied from the stock apps (Ghidra):
 *  - ADFU reboot:  udisk.ap resident text 0x108ee0 (file 0x2ee0)
 *  - plain reboot: setting.ap file 0x7c5c / fwupdate.AP file 0x3b68
 *  - power off:    config.ap bank vaddr 0x1804134c (file 0x4350), shows end.sty first
 * The stock delays between power-off writes are sys_udelay(500) (syscall 0x1e = UDELAY). */
#include "power.h"
#include "ui.h"
#include "crash.h"
#include "hold.h"
#include "hw.h"

#define PMU(o)       REG(0xc0010000 + (o))
#define PAD_MISC     REG(0xc01c0304) /* see usb_powered() */
#define ADFU_MAGIC   REG(0x130000)   /* checked by the boot ROM after a watchdog reset */
#define LADDER       REG(0xc0010064)

static void udelay_approx(uint32_t us)
{
	/* ~0x1400 spins = 1.17 ms at 48 MHz (delay()); generous at 96 MHz */
	for (volatile uint32_t i = 0; i < us * 10; i++)
		;
}

/* The boot loader counts starts here (os/boot/stub.c). After three that did not last a minute it
 * starts the original system instead. */
#define TRIES ((volatile uint32_t *)0x137ff0)
#define GOOD_S 60

static void start_was_good(void)
{
	static uint32_t mark, secs;
	if (secs >= GOOD_S)
		return;
	uint32_t now = cycles();
	if (now - mark < 96000000u)
		return;
	mark = now;
	if (++secs == GOOD_S)
		TRIES[0] = TRIES[1] = 0;
}

static void quiesce(int how)
{
	__asm__ volatile("cpsid i");
	REC->how = (uint32_t)how;
	PAD_CFG(23) |= 0x40;        /* speaker gate low (GPIO23) */
	REG(0xc01c0200) &= ~(1u << 23);
	REG(0xc0070300 + 4) &= ~1u; /* DAC DMA channel 2 off (0xc0070100 + 2 * 0x100) */
}

static void __attribute__((noreturn)) reset(uint32_t wd)
{
	__asm__ volatile("dsb");
	WD_CTL = wd;
	for (;;)
		;
}

void power_reboot_adfu(void)
{
	quiesce(RECOVERY);
	ADFU_MAGIC = 0xadf0adf0u;
	reset(0x5f);
}

void power_restart(void)
{
	quiesce((int)REC->how);
	reset((WD_CTL & ~0x2eu) | 0x11);
}

/* The note asks the boot loader (os/boot/stub.c) for the original system, once. */
void power_reboot_stock(void)
{
	quiesce(ORIGINAL);
	REG(0x137ff8) = 0x57c0b007u;
	REG(0x137ffc) = ~0x57c0b007u;
	reset((WD_CTL & ~0x2eu) | 0x11);
}

/* On USB power the board cannot switch off, and would stay half on: it then only looks switched off,
 * and charges, until Play starts it afresh or the cable is pulled out. */
void power_off(void)
{
	quiesce(OFF);
	TRIES[0] = TRIES[1] = 0;
	for (int out = 0, up = 0; out < 50;) { /* 10 ms each */
		wdt_feed();
		udelay_approx(10000);
		out = usb_powered() ? 0 : out + 1;
		if (!(PMU(0x2c) & 2))
			up++;
		else if (up > 20)
			power_restart();
		else
			up = 0; /* still held from choosing this, or bouncing */
	}
	PMU(0x2c) = (PMU(0x2c) & 0xfffffe3fu) | 0x80;
	udelay_approx(500);
	PAD_MISC = (PAD_MISC & 0xff1fffffu) | 0x600000; /* the original leaves the 6 out on USB power */
	PMU(0x24) = 0x815;
	udelay_approx(500);
	PMU(0x28) = 0x01f00e1fu;
	udelay_approx(500);
	PMU(0x20) &= ~2u;
	udelay_approx(500);
	WD_CTL &= ~0x10u; /* no restart in the middle of it */
	PMU(0x20) &= ~1u; /* power enable off: on battery the board dies here */
	udelay_approx(1000000); /* for the rails to collapse */
}

/* ---- emergency escape ----
 * Polled from wdt_feed(), which every wait loop calls, so it works in most freezes; the watchdog
 * covers the rest. Back held ~8 s: the screen goes dark, and letting go restarts the player. (Back
 * still down while it starts would select the original system.) USB recovery is never entered from
 * here: it is a blank screen. It stays in the power menu and on Play held while switching on. */
static int back_down(void)
{
	uint32_t v = LADDER & 0x3ff;
	return v >= 512 && v < 624;
}

static void __attribute__((noreturn)) escape(void)
{
	uint32_t t0 = cycles(), up = t0;
	quiesce(HELD_BACK);
	PWM_DUTY &= 0xffff0000u;
	while (cycles() - up < 100 * CYCLES_PER_MS && cycles() - t0 < 20000 * CYCLES_PER_MS) {
		WD_CTL |= 1;
		if (back_down())
			up = cycles();
	}
	power_restart();
}

void wdt_poll(void)
{
	static struct hold back;
	uint32_t now = cycles();
	start_was_good();
	REC->fed_by = (uint32_t)__builtin_return_address(0);
	record_sample(now, LADDER & 0x3ff, PMU(0x3c) & 0x3ff);
	if (held_for(&back, back_down(), now, 8000 * CYCLES_PER_MS))
		escape();
}
