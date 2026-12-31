/* USB beside everything else: a computer at the cable sees that Nocturne runs, whatever it is doing. It can look into the memory,
 * press buttons and send the player to USB recovery, so tests and installations need nobody there (tools/player.py, tools/flash.py).
 * There is nothing else: no endpoint, so no computer looks for a driver or opens a window.
 *
 * The numbers are those of the original system's drive, which computers already let their users talk to; class, name and version tell
 * the two apart. There are no interrupts: wdt_feed() looks after it every few milliseconds, and a computer waits for much longer. A
 * long answer goes packet by packet, one at each look, so the sound never waits for the computer.
 *
 * The bus hangs for good if the processor's clock changes while the controller is on. It is on as long as one of its two reset bits
 * is set: on_crystal() and cpu_speed() look at them (clock.c), and whoever leaves the system calls usb_off() first. */
#include <string.h>
#include "hw.h"
#include "keys.h"
#include "power.h"
#include "trial.h"
#include "ui.h"
#include "usbdev.h"
#include "usbreg.h"

#define PACKET 64

/* The version as a number: 0.9.0 is 0x0900, 0.10.2 is 0x0a02, 0.9.12 is 0x090c */
#define V(i)         (VERSION[i] - '0')
#define PART(i, two) ((two) ? V(i) * 10 + V((i) + 1) : V(i)) /* of one digit or two */
#define TWO          (VERSION[3] != '.')
#define MINOR        PART(2, TWO)
#define PATCH        PART(4 + TWO, VERSION[5 + TWO] != 0)

/* What the computer reads: the player, its one configuration, the language of its name, its name, and a state in two bytes */
enum { DEVICE = 0, CONFIG = 18, LANGUAGE = 36, NAME = 40, ONE = 58, NOUGHT = 60 };
const uint8_t usb_said[] = {
	18, 1, 0, 2, 0xff, 0, 0, PACKET, 0xd6, 0x10, 0x01, 0x11, PATCH, V(0) << 4 | MINOR, 0, 1, 0, 1,
	9, 2, 18, 0, 1, 1, 0, 0xc0, 250, 9, 4, 0, 0, 0, 0xff, 0, 0, 0,
	4, 3, 9, 4,
	18, 3, 'N', 0, 'o', 0, 'c', 0, 't', 0, 'u', 0, 'r', 0, 'n', 0, 'e', 0,
	1, 0,
	0, 0,
};

/* The requests that always get the same answer, by their first four bytes; the last two set the configuration */
static const struct { uint32_t what; uint8_t at, n; } known[] = {
	{ 0x01000680, DEVICE, 18 }, { 0x02000680, CONFIG, 18 }, { 0x03000680, LANGUAGE, 4 }, { 0x03010680, NAME, 18 },
	{ 0x0080, ONE, 2 }, { 0x0081, NOUGHT, 2 }, { 0x0a81, NOUGHT, 1 }, { 0x0900, 0, 0 }, { 0x010900, 0, 0 },
};
#define KNOWN (sizeof(known) / sizeof(known[0]))

uint8_t usb_wish;
int (*usb_drive)(const uint32_t *ask);
struct usb_answer usb_answer;
static struct {
	uint32_t t;     /* of the last step; once it runs: when the cable was in */
	uint32_t asked; /* since when there is a wish, in ms */
	uint8_t step;
} u;

void usb_off(void)
{
	RMU_CTL &= ~0x18000u;
	u.step = 0;
	usb_answer.left = 0; /* nobody waits for the rest: sent without a request it would never go out */
}

int usb_host(void) { return USB_IS_ON && rd(ADDR) & 0x7f; }

/* A packet between buf and the FIFO of the control pipe, which has room for one: so it is over at once. If the DMA hangs, only the
 * reset of the whole controller helps, and the computer finds the player anew. */
static int move(uint32_t *buf, uint32_t how)
{
	wr(DMA_DONE, 0x10001);
	wr(DMA, how);
	wr(DMA + 4, AT(0, buf, PACKET));
	wr(DMA, how | 1);
	for (uint32_t t = cycles(); !(rd(DMA_DONE) & 1);) {
		if (how & 2 && rd(WHAT0) & 0x20) /* the computer has given up just now, and its next request lies there: this waits for ever */
			return 0;
		if (cycles() - t > CYCLES_PER_MS) {
			usb_off();
			return 0;
		}
	}
	wr(DMA_DONE, 1);
	return 1;
}

/* Memory that is there, in pieces of 32 KB. Reading elsewhere could stop the bus, or change something. */
static int readable(uint32_t at)
{
	at >>= 15;
	return at - 0x20 < 7 || at == 0x2b || at == 0x40 || at == 0x60;
}

/* Finds the answer. 0: there is none */
static int request(const uint32_t *ask)
{
	uint32_t what = ask[0], value = what >> 16, index = ask[1] & 0xffff, n = ask[1] >> 16, at = value | index << 16;
	unsigned i = 0;
	usb_answer.left = 0;
	if (usb_drive && usb_drive(ask))
		return 1;
	if ((what & 0xffff) == USB_READ) {
		if (n > 512 || !readable(at) || !readable(at + n - 1))
			return 0;
		usb_answer.at = MEMORY(at);
		usb_answer.left = n;
		return 1;
	}
	if ((what & 0xffff) == USB_KEY) {
		if (far_key || value - 1 >= KEY_LOCKED - 1)
			return 0;
		far_key = (int)value;
		return 1;
	}
	if ((what & 0xfffeffff) == USB_SHOW) {
		usb_wish = value ? USB_DRIVES : usb_drive ? USB_BACK : USB_CONTENT;
		return 1;
	}
	if (what == USB_GO && (ask[1] | 1) == (USB_GO_INDEX | 1)) {
		usb_wish = (uint8_t)(USB_ASKS + (index & 1));
		u.asked = clock_ms();
		return 1;
	}
	if ((what & 0xffff) == 0x0500) {
		wr(ADDR, value);
		return 1;
	}
	if (what == 0x0880) {
		usb_answer.at = usb_said + (rd(ADDR) & CONFIGURED ? ONE : NOUGHT);
		usb_answer.left = n ? 1 : 0;
		return 1;
	}
	for (; known[i].what != what; i++)
		if (i == KNOWN - 1)
			return 0;
	if (!known[i].n)
		wr(ADDR, (rd(ADDR) & 0x7f) | value << 7);
	usb_answer.at = usb_said + known[i].at;
	usb_answer.left = n < known[i].n ? n : known[i].n;
	return 1;
}

/* Through a copy: the controller does not reach every memory. */
static void answer(void)
{
	uint32_t buf[PACKET / 4], n = usb_answer.left < PACKET ? usb_answer.left : PACKET;
	memcpy(buf, usb_answer.at, n);
	if (n && !move(buf, n << 8 | 2))
		return;
	usb_answer.at += n;
	usb_answer.left -= n;
	if (!usb_answer.left)
		wr(CX, rd(CX) | DONE);
}

/* The order is that of the boot ROM and of the original's own drive; each step gets ten milliseconds. */
static void step(void)
{
	switch (u.step++) {
	case 0: /* the plug is still on its way in */
		break;
	case 1:
		CMU_DEVCLKEN |= 0x8001;
		RMU_CTL |= 0x10000;
		break;
	case 2:
		REG(0xc0001100) = 0x3055; /* the clock of its line part */
		RMU_CTL |= 0x8000;
		break;
	case 3:
		REG(0xc0040004) |= 0x7f;
		wr(IDLE, 7);
		wr(CTL, rd(CTL) | 0x20); /* on */
		wr(TEST, rd(TEST) | 1);  /* its FIFOs empty */
		wr(CTL, rd(CTL) | 0x10); /* and afresh */
		break;
	case 4:
		wr(WHAT0, 0x20);
		wr(WHAT2, 0x7ff);
		wr(LPM, 0);
		wr(LPM_WHAT, 1);
		wr(HOST, 1);
		wr(OLD_DMA, rd(OLD_DMA) & 0x3ffffffe);
		wr(DMA_ON, 1);
		wr(LINE, rd(LINE) & ~1u); /* from here on a computer sees the player */
	}
}

/* Once the player runs */
static void look(void)
{
	uint32_t w, ask[2];
	if (rd(WHAT2) & 1) { /* the computer begins afresh */
		wr(WHAT2, 7);
		if (usb_drive)
			usb_drive(0);
		wr(ADDR, 0);
		usb_answer.left = 0;
	}
	if (usb_answer.later)
		return;
	w = rd(WHAT0);
	if (w & 0x20) { /* it has given up on the request before */
		if (rd(DMA) & 1) { /* the answer to that still waits, and only this ends it. No other transfer is under way: pipes() in usbdisk.c */
			wr(DMA_ON, 0);
			wr(DMA_ON, 1);
		}
		wr(WHAT0, 0x20);
		usb_answer.left = 0;
	}
	if (w & 1) {
		if (!move(ask, 8 << 8))
			return;
		if (request(ask))
			answer();
		else
			wr(CX, rd(CX) | REFUSE);
	} else if (usb_answer.left && rd(CX) & EMPTY) {
		answer();
	}
}

void usb_poll(void)
{
	uint32_t now = cycles(), past = now - u.t;
	int in = usb_powered();
	if (in && usb_wish >= USB_ASKS && clock_ms() - u.asked > 30000)
		power_recovery(); /* whatever the player is caught in, and also if USB is off for a song (speed.c) */
	if (u.step == 5) {
		if (in)
			u.t = now;
		if (in || past < 100 * CYCLES_PER_MS)
			look();
		else
			usb_off();
	} else if (past >= 10 * CYCLES_PER_MS) {
		u.t = now;
		if (speed_for_usb(in)) /* the clock stays from then on */
			step();
		else
			usb_off();
	}
}
