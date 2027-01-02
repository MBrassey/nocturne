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
#include "nand.h"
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
enum { AWAY_MS = 300, ALONE_MS = 4000 };
static struct {
	uint32_t t;     /* of the last step; once it runs: when the cable was in */
	uint32_t asked; /* since when there is a wish, in ms */
	uint32_t heard; /* when there was a computer last: it had given the player a number. In ms */
	uint8_t step;
	uint8_t tries;  /* how often it has begun afresh since then */
} u;

/* As the original does it: first the player lets go of the line, as if the cable was pulled, and no transfer from memory goes on. The resets come
 * when that is over. Then it stays away for long enough that every computer notices. If USB is off already nothing outside is called: another system may
 * lie there (recovery.c). */
void usb_off(void)
{
	if (usb_answer.on) {
		uint32_t t = cycles();
		wr(LINE, rd(LINE) | 1);
		wr(DMA_ON, 0);
		while (cycles() - t < CYCLES_PER_MS)
			;
		if (usb_powered())
			u.t = t + AWAY_MS * CYCLES_PER_MS;
	}
	usb_answer.on = 0;
	RMU_CTL &= ~0x8000u;
	RMU_CTL &= ~0x10000u;
	u.step = 0;
	usb_answer.left = 0; /* nobody waits for the rest: sent without a request it would never go out */
}

int usb_host(void) { return usb_answer.on && rd(ADDR) & 0x7f; }

/* Ends what waits for ever. The DMA can only be stopped as a whole, so everything else ends as well: a packet that usbdisk.c is just getting comes
 * first, so that no sector is torn. */
void usb_free(void)
{
	if (!usb_answer.on)
		return;
	for (uint32_t t = cycles(); rd(DMA + 24) >> 8 & 511 && cycles() - t < CYCLES_PER_MS / 20;)
		;
	wr(DMA_ON, 0);
	wr(DMA_ON, 1);
	usb_answer.doubt = cycles() | 1;
}

/* The eight bytes of a request. The processor reads them itself, through a port of the older form of this controller. The DMA would bring them, too.
 * But if the computer gives up on a request just then, that can stand still for good, and then the player hears nothing any more; and one that
 * nobody had waited for any longer came two milliseconds later, into what lay in that memory by then (both seen on a real player).
 *
 * The computer may also give up while they are read, or a moment before. Then its next request comes to the same place, and what has been read is
 * the old one, or the new one already, or half of each: how much of it is left there tells. 0 = it is not there yet; the next look will see */
static int fetch(uint32_t *ask)
{
	for (int times = 0; times < 9; times++) {
		uint32_t n = rd(CX) >> 24 & 0x7f;
		if (n != 8 && n != 4)
			return !n && times;
		wr(PORTS, rd(PORTS) | 0x10);
		ask[0] = n == 4 ? ask[1] : rd(PORT);
		ask[1] = rd(PORT);
		wr(PORTS, rd(PORTS) & ~0x10u);
		if (!(rd(WHAT0) & 0x21))
			return 1;
		wr(WHAT0, 0x20);
		usb_answer.doubt = cycles() | 1;
		for (uint32_t t = cycles(); !(rd(WHAT0) & 1) && cycles() - t < CYCLES_PER_MS / 40;) /* that comes first, then the request */
			;
	}
	return 0;
}

/* The last word about a request. But if the computer has given up on it meanwhile, its next one lies there, and this would be for that one, which
 * would count as done before anybody has read it. */
static void say(uint32_t what)
{
	if (!(rd(WHAT0) & 0x21))
		wr(CX, rd(CX) | what);
}

/* A packet of the answer goes into the FIFO of the control pipe, which has room for one: so it is over at once. But if the computer gives up on this
 * request just now, its next one lies there, and this would wait for ever: the next look goes on with that one. If it hangs without such a sign,
 * all that lies there is thrown away, and the computer hears a no; and if this does not help either, only the reset of the whole controller does,
 * and the computer finds the player anew. */
static int send(uint32_t *buf, uint32_t n)
{
	static uint8_t failed;
	n = n << 8 | 2;
	wr(DMA_DONE, 0x10001);
	wr(DMA, n);
	wr(DMA + 4, AT(0, buf, PACKET));
	wr(DMA, n | 1);
	for (uint32_t t = cycles(); !(rd(DMA_DONE) & 1);) {
		int another = rd(WHAT0) & 0x21;
		if (!another && cycles() - t < CYCLES_PER_MS)
			continue;
		usb_free();
		usb_answer.freed++;
		if (!another) {
			say(CLEAR | REFUSE);
			usb_answer.left = 0;
			if (!(++failed & 3))
				usb_off();
		}
		return 0;
	}
	failed = 0;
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
	if (n && !send(buf, n))
		return;
	usb_answer.at += n;
	usb_answer.left -= n;
	if (!usb_answer.left)
		say(DONE);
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
		usb_answer.on = 1;
		u.heard = clock_ms();
	}
}

/* Once the player runs */
static void look(void)
{
	uint32_t w, ask[2] = { 0 };
	if (rd(WHAT2) & 1) { /* the computer begins afresh */
		wr(WHAT2, 7);
		if (usb_drive)
			usb_drive(0);
		wr(ADDR, 0);
		usb_answer.left = 0;
	}
	w = rd(WHAT0);
	if (w & 0x20) { /* it has given up on the request before */
		wr(WHAT0, 0x20);
		usb_answer.left = 0;
		usb_answer.doubt = cycles() | 1;
	}
	if (usb_answer.later)
		return;
	if (w & 1) {
		if (!fetch(ask))
			return;
		if (request(ask))
			answer();
		else
			say(REFUSE);
	} else if (usb_answer.left && rd(CX) & EMPTY) {
		answer();
	}
}

/* A computer gives the player its number within a second. If none does, it is a charger, or a computer that sleeps or has just been switched on. Or
 * neither hears the other, though the cable is in: on a real player that stayed so for an hour and a half, until the cable was pulled. So then the player
 * goes, comes back, and waits, each time twice as long, up to a minute. */
static int nobody(int in)
{
	uint32_t now = clock_ms();
	if (!in || rd(ADDR) & 0x7f) {
		u.heard = now;
		u.tries = 0;
	}
	if (now - u.heard < (uint32_t)ALONE_MS << u.tries)
		return 0;
	u.tries += u.tries < 4;
	return 1;
}

void usb_poll(void)
{
	uint32_t now = cycles();
	int past = (int)(now - u.t), in = usb_powered();
	if (in && usb_wish >= USB_ASKS && clock_ms() - u.asked > (trial_on && nand_writes ? 1800000u : 30000u)) /* a trial that writes does so for minutes, and then goes there by itself */
		power_recovery(); /* whatever the player is caught in, and also if USB is off for a song (speed.c) */
	if (u.step == 5) {
		if (in)
			u.t = now;
		if ((in || past < (int)(100 * CYCLES_PER_MS)) && !nobody(in))
			look();
		else
			usb_off();
	} else if (past >= (int)(10 * CYCLES_PER_MS)) {
		u.t = now;
		if (speed_for_usb(in)) /* the clock stays from then on */
			step();
		else
			usb_off();
	}
}
