/* Switching off, restarting, and the look at the buttons that works even in a freeze. The sequences are the
 * original system's: its config program switches off, its USB disk program goes to USB recovery. */
#include "power.h"
#include "keys.h"
#include "recovery.h"
#include "update.h"
#include "ui.h"
#include "crash.h"
#include "hold.h"
#include "alarm.h"
#include "steps.h"
#include "wires.h"
#include "usbdev.h"
#include "hw.h"

#define PMU_SUPPLIES (PMU_BASE + 0x0c)
#define PMU_POWER    (PMU_BASE + 0x20) /* bit 0: the board is on */
#define PMU_WAKERS   (PMU_BASE + 0x24) /* what may wake it. Bits: a long press of Play, a short one, reset, alarm (4), WIO1 (11) */
#define WAKERS       0x817u
#define PMU_KEY      (PMU_BASE + 0x2c)
#define PLAY         2u                /* in it: 1 while Play is down; written back, it acknowledges the press */
#define PLAY_DOWN    (REG(PMU_KEY) & PLAY)
#define WIO1         0xc01c0304        /* wake-up pin; bit 16: its level. For a slide switch: low while that is off */
#define ADFU_MAGIC   REG(0x130000)   /* read by the first boot program after a restart, on USB power only */
#define LADDER       REG(0xc0010064)

/* A start that lasts so long was a good one. After three others the boot loader (os/boot/stub.c) goes on with the version before, or
 * the original system. */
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
		STARTS[0] = STARTS[1] = 0;
}

static void pause(uint32_t ms);
/* 1 = if this start fails, too, the original system is next: that comes after the installed version. */
AT_START int last_start(void)
{
	uint32_t v = STARTS[0], most = STARTS_MOST * START_INSTALLED;
	return (v & most) == most && STARTS[1] == (~v ^ STARTS_MARK);
}

/* how: for the health record. Chosen by hand: so this start was a good one. For the sake of the storage: then it does not count, but those
 * before it do. Otherwise there would be no end to a version that leaves a table unfinished whenever it fails. */
static void quiesce(int how)
{
	__asm__ volatile("cpsid i");
	int from_rom = how == CABLE_OUT || how == NO_COMPUTER; /* out of USB recovery: it is the ROM's USB, and another system may lie where ours was */
	if (from_rom)
		usb_answer.on = 0;
	usb_off(); /* first of all: the boot programs change the processor's clock */
	STORAGE_CLOCK = BY_CRYSTAL; /* if that ends in the middle of a page */
	cpu_speed(MHZ_96); /* and they know nothing of higher ones, nor of the voltage */
	REC->how = (uint32_t)how;
	if (how == OFF || how == RECOVERY || how == ORIGINAL)
		STARTS[0] = STARTS[1] = 0;
	else if (how == UPDATED || how == REPAIRED)
		STARTS[1] ^= STARTS_PLANNED;
	PAD_CFG(PIN_SPEAKER) |= 0x40;
	GPIO_OUT(PIN_SPEAKER) &= ~GPIO_BIT(PIN_SPEAKER);
	DMA_WORD(DMA_SOUND, CH_GO) &= ~1u;
	/* The storage chip may still have a page to write, or a block to empty: that takes 7 ms, and the first order of the next start would end it. All orderly
	 * ways out find it idle, but not those that begin anywhere: Back held (escape()), a fault (crash.c), a computer that is not answered (usbdev.c). Out of
	 * USB recovery it has long finished, and pause() may be gone. */
	if (!from_rom)
		pause(10);
}

static void __attribute__((noreturn)) reset(uint32_t wd)
{
	__asm__ volatile("dsb");
	WD_CTL = wd;
	for (;;)
		;
}

void power_recovery(void)
{
	quiesce(RECOVERY);
	if (recovery_known())
		recovery_start();
	ADFU_MAGIC = 0xadf0adf0u;
	reset(0x5f);
}

void power_restart(void)
{
	quiesce((int)REC->how);
	reset((WD_CTL & ~0x2eu) | 0x11);
}

/* The note asks the boot loader (os/boot/stub.c) for another system than it would start by itself, once. */
void power_into(int how)
{
	uint32_t note = how == ORIGINAL ? 0x57c0b007u : 0x57c0b008u;
	quiesce(how);
	REG(0x137ff8) = note;
	REG(0x137ffc) = ~note;
	reset((WD_CTL & ~0x2eu) | 0x11);
}

/* The processor neither sleeps nor slows down meanwhile: on this chip nothing would wake it, not even the watchdog. */
static void pause(uint32_t ms)
{
	uint32_t t = cycles();
	WD_CTL |= 1;
	while (cycles() - t < ms * CYCLES_PER_MS)
		;
}

/* The registers that stay powered while the player is off lose a write that comes one or two processor steps after
 * another one: those of switching off and waking (PMU from 0x20 on, WIO1) and the clock's. So each gets its time. */
void lasting(uint32_t addr, uint32_t v)
{
	REG(addr) = v;
	pause(1);
}

/* The supplies as the original system's kernel sets them at every start: the boot programs leave them as the chip comes up. */
AT_START void power_init(void)
{
	REC->woken = (REG(PMU_WOKEN) & WAKERS) | REG(PMU_WAKERS) << 16;
	lasting(PMU_SUPPLIES, 0x68602992);
	lasting(PMU_WOKEN, 0x01f00e1f);
}

/* The clock's registers keep what is written to them only after this command. */
void rtc_keep(void)
{
	lasting(RTC_BASE + 4, 0xa596);
	for (uint32_t t = cycles(); REG(RTC_BASE + 4) != 0x5a69 && cycles() - t < 10 * CYCLES_PER_MS;)
		;
}

/* What an alarm has left that is not for today is cleared, or it would wake the player at once. */
static void alarm_check(void)
{
	if (alarm_look() & (RING_ALARM | RING_SOON)) {
		REC->how = RUNG;
		power_restart();
	}
}

/* Looks switched off: a look at the button 100 times a second, and Play starts the player again. A computer still sees it. Returns
 * when the cable has been out for half a second. out: how many hundredths of it are over; below 0 it takes longer, unless the cable
 * was in. */
static void rest(int out)
{
	int let_go = 0, down = 0;
	while (out < 50) {
		pause(10);
		alarm_check();
		usb_poll();
		if (usb_wish >= USB_ASKS)
			power_recovery();
		if (usb_wish == USB_DRIVES) /* it asks again when the player is there */
			power_restart();
		out = usb_powered() ? 0 : out + 1;
		if (!PLAY_DOWN) {
			let_go++;
			down = 0;
		} else if (let_go > 20 && ++down > 5) { /* not the press that chose this, and not a bounce */
			power_restart();
		}
	}
}

/* The steps are those of the first boot program, which switches off when the battery is empty. On USB power the board
 * cannot go off, and would stay half on. If the cable goes in meanwhile, or whatever else keeps it on: again later. */
void power_off(void)
{
	quiesce(OFF);
	sensor_on(0); /* it sleeps, whatever stays powered */
	PWM_DUTY &= 0xffff0000u; /* an alarm that is not for today comes here with the startup logo still lit */
	for (int out = usb_powered() ? 0 : 50;; out = -1000) {
		rest(out);
		for (int up = 0, n = 0; up < 20 && n < 500; n++) { /* the button that chose this also wakes the player */
			pause(10);
			up = PLAY_DOWN ? 0 : up + 1;
		}
		lasting(PMU_KEY, (REG(PMU_KEY) & ~0x1c0u) | 0x80 | PLAY); /* a press is long from half a second on */
		uint32_t pin = REG(WIO1) & ~0xe00000u;
		lasting(WIO1, pin & 0x10000 ? pin : pin | 0x600000); /* the slide switch, where there is one, wakes it */
		lasting(PMU_WAKERS, WAKERS);
		alarm_check();
		lasting(PMU_WOKEN, 0x01f00e1f);
		alarm_check(); /* in between, it would have left no reason to wake up */
		if (REG(PMU_WAKERS) != WAKERS || usb_powered()) /* without them only the chip's own reset, Play for 8 seconds, starts it */
			continue;
		uint32_t on = REG(PMU_POWER);
		lasting(PMU_POWER, on & ~2u);
		lasting(PMU_POWER, on & ~3u); /* here the board goes off. If it hangs instead, the watchdog restarts it */
		for (int i = 0; i < 100; i++)
			pause(10);
		lasting(PMU_POWER, on);
	}
}

/* ---- emergency escape ----
 * Polled from wdt_feed(), which every wait loop calls, so it works in most freezes; the watchdog
 * covers the rest. Back held ~8 s: the screen goes dark, and letting go restarts the player. (Back
 * still down while it starts would select the installed version.) */
static int back_down(void) { return ladder_key() == KEY_BACK; }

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

void wdt_poll(uint32_t from)
{
	static struct hold back;
	uint32_t now = cycles();
	start_was_good();
	REC->fed_by = from;
	record_sample(now, LADDER & 0x3ff, REG(PMU_BASE + 0x3c) & 0x3ff);
	if (held_for(&back, back_down(), now, 8000 * CYCLES_PER_MS))
		escape();
}
