/* The rest of the chip, as far as a program that uses USB needs it: registers that keep what is written, the processor's timer,
 * the interrupt controller and the watchdog; pictures are sent at once, and there is no card. For the programs that run in an
 * emulator: os/boot/usbtest.bin (tools/test_usbtest.py) and the whole system (tools/test_live.py). The clock stands still, and a sound
 * is over at once, unless a test wants to see an alarm: board_clock(). */
#include "usbhw.h"
#include <stdio.h>
#include <string.h>
#pragma GCC diagnostic ignored "-Wunused-function"
#include "rtc.h"

#define USB_AT   0x140000u
#define CLOCK_AT 0x30000u
#define SOUND_AT 0x70300u /* the DMA channel of the sound */
#define SOUND_KHZ 16      /* the player's own ones */

uint32_t board_us;              /* the time */
int board_look;                 /* microseconds that pass whenever the program looks at the time */
int board_tick;                 /* the timer has run out, and its interrupt waits */
uint32_t board_active;          /* interrupts being served */
uint32_t board_fed, board_wd;   /* the watchdog: when it was fed last, and how it is set */
uint32_t board_io[0x200000 / 4], board_sys[0x1000 / 4];
uint32_t board_played;          /* pieces of a sound that were heard to their end */
static uint32_t sound_end;      /* when this one is */
static int clock_runs;

static uint32_t mhz(void) { return (board_sys[0x14 / 4] + 1) / 1000; }
uint32_t board_mhz(void) { return mhz(); }

void board_start(void)
{
	memset(board_io, 0, sizeof(board_io));
	memset(board_sys, 0, sizeof(board_sys));
	board_us = board_fed = board_wd = board_active = 0;
	board_tick = clock_runs = 0;
	uh_restart();
}

/* "2026-12-30 06:59:50 07:00 2": the time, the alarm's, and its bits (rtc.h) */
void board_clock(const char *time)
{
	memset(&rtc, 0, sizeof(rtc));
	for (int i = RTC_FREE; i < RTC_WORDS; i++) /* what the player keeps there */
		rtc.shown[i] = board_io[CLOCK_AT / 4 + (uint32_t)i];
	rtc_set(time, board_us);
	clock_runs = 1;
}

static int of_clock(uint32_t o) { return clock_runs && o >= CLOCK_AT && o < CLOCK_AT + 4 * RTC_WORDS && o != CLOCK_AT + 4 * RTC_WD; }

/* The channel begins with what is in its registers now, or goes on with that. */
static void sound_goes_on(void)
{
	sound_end += board_io[(SOUND_AT + 0x18) / 4] / 4 * 1000 / SOUND_KHZ + 1;
}

/* The time goes on. */
void board_time(uint32_t us)
{
	uint32_t was = board_us / 1000;
	board_us += us;
	for (uint32_t n = board_us / 1000 - was; n; n--)
		uh_frame();
	if (board_us / 1000 != was && (board_sys[0x10 / 4] & 3) == 3)
		board_tick = 1;
	while (clock_runs && board_io[(SOUND_AT + 4) / 4] & 1 && (int32_t)(board_us - sound_end) >= 0) {
		board_io[0x70000 / 4] |= 4;
		board_played++;
		sound_goes_on();
	}
}

/* What has frozen a real player until its cable was pulled, or would damage one */
static void never(const char *what)
{
	if (!uh_complaints++)
		snprintf(uh_complaint, sizeof(uh_complaint), "%s", what);
}

int board_usb(void) { return board_sys[0x100 / 4] >> 12 & 1 && uh_irq(); }

uint64_t board_read(void *uc, uint64_t at, unsigned size, void *user)
{
	uint32_t o = (uint32_t)at;
	(void)uc; (void)size; (void)user;
	if (o >= USB_AT && o < USB_AT + 0x1000)
		return uh_read(o - USB_AT);
	if (o == 0x30168) { /* a timer that counts the crystal's 24 MHz down */
		if (board_look)
			board_time((uint32_t)board_look);
		return board_us * -24u;
	}
	return of_clock(o) ? *rtc_look((int)(o - CLOCK_AT) / 4, board_us) : board_io[o / 4];
}

void board_write(void *uc, uint64_t at, unsigned size, uint64_t value, void *user)
{
	uint32_t o = (uint32_t)at, v = (uint32_t)value;
	(void)uc; (void)size; (void)user;
	if (o >= USB_AT && o < USB_AT + 0x1000) {
		uh_write(o - USB_AT, v);
		return;
	}
	if (o >= 0x20000 && o < 0x20040)
		never("the fuses are written");
	if ((o == 0x1000 || o == 0x110) && v != board_io[o / 4] && board_io[0] & 0x18000)
		never("the processor's clock changes while USB is on");
	if (o == 0x10020 && !(v & 1) && board_io[0] & 0x18000)
		never("the player goes off while USB is on");
	if (o == 0x160004) { /* a command for the card, which does not answer */
		v &= ~0x80u;
		board_io[0x160008 / 4] = 0x10;
	} else if (o >= 0x70100 && o < 0x70900 && (o & 0xff) == 4 && o != 0x70304) { /* a DMA channel, not that of the sound */
		if (v & 1)
			board_io[0x1a0024 / 4] = 1u << 31;
		v &= ~1u;
	} else if (o == 0x1a0024 || (o == 0x70000 && clock_runs)) {
		v = board_io[o / 4] & ~v;
	} else if (o == SOUND_AT + 4 && v & ~board_io[o / 4] & 1) {
		sound_end = board_us;
		sound_goes_on();
	} else if (of_clock(o)) {
		rtc_write((int)(o - CLOCK_AT) / 4, v, board_us);
		if (rtc.wrong)
			never(rtc.wrong);
	}
	board_io[o / 4] = v;
	if (o == 0 || o == 0x1008)
		uh_power((board_io[0] & 0x18000) == 0x18000 && board_io[0x1008 / 4] & 0x8000);
	if (o == 0x3001c) {
		if (v & 1)
			board_fed = board_us;
		board_wd = board_io[o / 4] = v & ~1u;
	}
}

uint64_t board_sys_read(void *uc, uint64_t o, unsigned size, void *user)
{
	(void)uc; (void)size; (void)user;
	switch (o) {
	case 0x18: return board_sys[0x14 / 4] - board_us % 1000 * mhz();
	case 0xd04: return (uint32_t)board_tick << 26;
	case 0x300: return board_active;
	}
	return board_sys[o / 4];
}

void board_sys_write(void *uc, uint64_t o, unsigned size, uint64_t value, void *user)
{
	uint32_t v = (uint32_t)value;
	(void)uc; (void)size; (void)user;
	switch (o) {
	case 0x18: return;
	case 0xd04:
		if (v & 1u << 25)
			board_tick = 0;
		return;
	case 0x100: case 0x104: board_sys[o / 4] |= v; return;
	case 0x180: case 0x184: board_sys[(o - 0x80) / 4] &= ~v; return;
	case 0x280: case 0x284: return;
	}
	board_sys[o / 4] = v;
}
