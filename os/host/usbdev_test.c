/* The player as a computer at its cable sees it (usbdev.c), with the clock's own code (clock.c, speed.c), on a model of the controller: found
 * as Linux, Windows and macOS do it, at both speeds, however late somebody looks after it; requests that break off, resets, sleep,
 * nonsense, a cable that is pulled at any moment, a charger, a DMA that hangs. Nothing but the one right request may lead to USB
 * recovery, nothing but memory may be read, and the processor's clock must never change while the controller is on: so that goes on at
 * 144 MHz only, or where the speed does not change any more. A song that needs more takes USB away for a while. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "hw.h"
#include "crash.h"
#include "keys.h"
#include "usbdev.h"
#include "usbhw.h"

static int fails, step;
#define CHECK(c, m) do { if (!(c) && fails++ < 20) printf("FAIL %s:%d %s (%d)\n", __FILE__, __LINE__, m, step), fflush(stdout); } while (0)

static void pass(double n);
#define reaches(p, n) 0 /* only the control pipe is used, from and to the stack */
#include "usbchip.h"
static int busy, recovered;
int far_key, trial_on, nand_writes;

static void pass(double n)
{
	for (double left = n; left > 0; left -= 1000) {
		int ms = (int)(us / 1000);
		us += left < 1000 ? left : 1000;
		for (; ms < (int)(us / 1000); ms++)
			uh_frame();
	}
}

void power_recovery(void) { recovered++; usb_wish = USB_CONTENT; }
void wdt_feed(void) { usb_poll(); }

/* The player's work: somebody looks after USB all the time, or only every 20 ms, and between two looks the clock is changed as
 * delay() and the others do. */
static void life(void)
{
	pass(busy ? rand() % 20000 : rand() % 300);
	if (rand() % 8 == 0)
		clock_back(on_crystal());
	if (rmu & 0x18000 && rand() % 64 == 0)
		cpu_speed(rand() % 2 ? MHZ_96 : MHZ_144);
	if (rand() % 4 == 0)
		delay(1);
	else
		wdt_feed();
	changes();
}
static void live(double ms) { for (double end = us + ms * 1000; us < end;) life(); }

/* ---- the computer */
static int address;
enum { LATE = -10 };
static uint8_t next[8];     /* a request that comes before one of the player's next steps, whatever that is.. */
static int soon, has_come; /* ..before which one */
static void meanwhile(void)
{
	if (soon && !--soon)
		has_come = uh_setup(address, next) != UH_NONE;
}

/* A request as a computer's own controller carries it out. cut: it gives up after so many packets. How many bytes came, or UH_* */
static int ask(int type, int number, int value, int index, int length, uint8_t *to, int cut)
{
	uint8_t p[8] = { (uint8_t)type, (uint8_t)number, (uint8_t)value, (uint8_t)(value >> 8), (uint8_t)index, (uint8_t)(index >> 8), (uint8_t)length,
		(uint8_t)(length >> 8) }, b[64];
	int got = 0, one = 1, in = type & 0x80 && length, r;
	double end = us + 500000;
	if (!type && number == 5 && to) /* a new address by accident: this computer would not know it */
		return 0;
	changes();
	if (!has_come && uh_setup(address, p) == UH_NONE)
		return UH_NONE;
	has_come = 0;
	while (in) {
		if (!cut--)
			return got;
		for (; (r = uh_in(address, 0, &one, b)) == UH_NAK; life())
			if (us > end)
				return LATE;
		if (r < 0)
			return r;
		CHECK(got + r <= length, "more than was asked for");
		if (got + r <= length && to)
			memcpy(to + got, b, (size_t)r);
		got += r;
		if (r < 64 || got >= length)
			break;
	}
	for (; (r = in ? uh_out(address, 0, &one, b, 0) : uh_in(address, 0, &one, b)) == UH_NAK; life())
		if (us > end)
			return LATE;
	return r < 0 ? r : got;
}

static int plugged(double ms)
{
	for (double end = us + ms * 1000; us < end && !uh_plugged();)
		life();
	return uh_plugged();
}

static void reset(int high)
{
	changes();
	uh_reset(high);
	live(12); /* a computer waits for ten, at least */
	address = 0;
}

static const uint8_t device[18] = { 18, 1, 0, 2, 0xff, 0, 0, 64, 0xd6, 0x10, 0x01, 0x11, 12, 0x3a, 0, 1, 0, 1 }; /* version 3.10.12 */
static const uint8_t config[18] = { 9, 2, 18, 0, 1, 1, 0, 0xc0, 250, 9, 4, 0, 0, 0, 0xff, 0, 0, 0 };
static const uint8_t name[18] = { 18, 3, 'N', 0, 'o', 0, 'c', 0, 't', 0, 'u', 0, 'r', 0, 'n', 0, 'e', 0 };

static void told(int kind, int language, int length, const uint8_t *right, int size)
{
	uint8_t b[600];
	int n = ask(0x80, 6, kind, language, length, b, -1);
	size = length < size ? length : size;
	CHECK(right ? n == size && !memcmp(b, right, (size_t)size) : n == UH_STALL, "a description");
}

enum { LINUX, WINDOWS, MAC, SYSTEMS };
static void find(int system, int high)
{
	static const uint8_t languages[4] = { 4, 3, 9, 4 };
	uint8_t b[64];
	CHECK(plugged(1000), "it appears");
	reset(high);
	told(0x100, 0, system == MAC ? 8 : 64, device, 18);
	if (system != MAC)
		reset(high);
	int to = 1 + rand() % 126;
	CHECK(ask(0, 5, to, 0, 0, 0, -1) == 0, "its number");
	address = to;
	live(3);
	CHECK(ask(0x80, 8, 0, 0, 1, b, -1) == 1 && !b[0], "not configured");
	told(0x100, 0, 18, device, 18);
	if (system == WINDOWS) {
		told(0x200, 0, 255, config, 18);
		told(0x3ee, 0, 18, 0, 0); /* has it something to say to Windows? */
		told(0x600, 0, 10, 0, 0); /* what is it at the other speed? */
	} else {
		told(0x200, 0, system == MAC ? 4 : 9, config, 18);
		told(0x200, 0, 18, config, 18);
	}
	told(0x300, 0, system == MAC ? 2 : 255, languages, 4);
	if (system == MAC)
		told(0x301, 0x409, 2, name, 18);
	told(0x301, 0x409, system == MAC ? 18 : 255, name, 18);
	told(0x302, 0x409, 255, 0, 0);
	told(0xf00, 0, 5, 0, 0);
	CHECK(ask(0, 9, 1, 0, 0, 0, -1) == 0, "configured");
	CHECK(ask(0x80, 8, 0, 0, 1, b, -1) == 1 && b[0] == 1, "and says so");
	CHECK(ask(0x80, 0, 0, 0, 2, b, -1) == 2 && b[0] == 1 && !b[1], "its state: it has a supply of its own");
	CHECK(ask(0x81, 0, 0, 0, 2, b, -1) == 2 && !b[0] && !b[1], "that of the interface");
	CHECK(uh_high() == high, "the speed");
}

static int pick(uint32_t *at)
{
	int i = rand() % 4, n = 1 + rand() % 512;
	uint32_t most = room[i].size - (uint32_t)n;
	*at = room[i].at + (rand() % 4 ? (uint32_t)rand() % (most + 1) : rand() % 2 ? most : 0); /* also up to its end */
	return n;
}
static int look_at(uint32_t at, int n, uint8_t *b) { return ask(0xc0, 0x52, at & 0xffff, at >> 16, n, b, -1); }

static void reads(int times)
{
	uint8_t b[600];
	uint32_t at;
	while (times--) {
		int n = pick(&at), r = look_at(at, n, b);
		CHECK(r == n && !memcmp(b, at_player(at), (size_t)n), "its memory");
	}
	static const uint32_t not[] = { 0, 0x1000, 0xfffff, 0x138000, 0x150000, 0x157fff, 0x160000, 0x1fffff, 0x208000, 0x2fffff, 0x308000, 0xc0020000, 0xc0140100,
		0xe000ed08, 0xffffffff, 0x137fff, 0x15ffff, 0x207fff, 0x307fff };
	for (unsigned i = 0; i < sizeof(not) / sizeof(not[0]); i++) /* the last four end behind it */
		CHECK(look_at(not[i], 2 + rand() % 500, b) == UH_STALL, "no memory");
	CHECK(look_at(0x102000, 513, b) == UH_STALL, "too much");
	CHECK(look_at(0x102000, 0, b) == 0, "nothing");
}

static int go(int value, int index, int length) { return ask(0x40, 0x47, value, index, length, 0, -1); }

static void wishes(void)
{
	for (int bit = 0; bit < 48; bit++) { /* one wrong bit */
		if (bit == 32)
			continue;
		uint64_t w = (0x5452ull << 32 | 0x4f4e4740) ^ 1ull << bit;
		int r = ask((int)(w & 255), (int)(w >> 8 & 255), (int)(w >> 16 & 0xffff), (int)(w >> 32 & 0xffff), 0, 0, -1);
		CHECK(r == UH_STALL && !usb_wish, "not by accident");
	}
	CHECK(go(0x4f4e, 0x5452, 0) == 0 && usb_wish == USB_ASKS, "asks");
	usb_wish = USB_REFUSED;
	CHECK(go(0x4f4e, 0x5453, 0) == 0 && usb_wish == USB_INSISTS, "insists");
	live(29000);
	CHECK(!recovered && usb_wish == USB_INSISTS, "the player has time to go by itself");
	live(1500);
	CHECK(recovered == 1, "but not for ever");
	recovered = 0;
	trial_on = 1;
	for (nand_writes = 2; nand_writes >= 0; nand_writes -= 2) {
		CHECK(go(0x4f4e, 0x5453, 0) == 0 && usb_wish == USB_INSISTS, "insists while the storage is tried");
		live(300000);
		CHECK(recovered == !nand_writes, "nothing is cut off in the middle of what it writes. If it only reads, it goes");
		usb_wish = USB_CONTENT;
		recovered = 0;
	}
	trial_on = nand_writes = 0;
}

static void keys(void)
{
	far_key = 0;
	for (int k = 0; k < 20; k++) {
		int r = ask(0x40, 0x4b, k, 0, 0, 0, -1);
		CHECK(k >= KEY_NEXT && k < KEY_LOCKED ? r == 0 && far_key == k : r == UH_STALL && !far_key, "a button");
		if (far_key)
			CHECK(ask(0x40, 0x4b, k, 0, 0, 0, -1) == UH_STALL && far_key == k, "one after the other");
		far_key = 0;
	}
}

static void away(double ms)
{
	cable = 0;
	live(ms);
	CHECK(!(rmu & 0x18000), "off without the cable");
	cable = 1;
	address = 0; /* it has to be found anew */
}

/* It gives up on a long answer, or on a request that the player is just about to read, and has asked for something else before any of the
 * player's steps: that is what it gets, at once */
static void cut_short(int times)
{
	static const uint8_t what[8] = { 0x80, 6, 0, 1, 0, 0, 18, 0 };
	uint8_t b[600];
	find(LINUX, 1);
	double since = on_since;
	memcpy(next, what, 8);
	uh_meanwhile = meanwhile;
	while (times--) {
		int none = rand() & 1;
		CHECK(ask(0xc0, 0x52, 0, 0x12, 512, b, none ? 0 : rand() % 8) >= 0, "the first part of its memory");
		soon = 1 + rand() % (none ? 14 : 40);
		while (soon)
			life();
		CHECK(has_come && ask(0x80, 6, 0x100, 0, 18, b, -1) == 18 && !memcmp(b, device, 18), "an answer to something else");
	}
	uh_meanwhile = 0;
	CHECK(on_since == since, "USB went off and on");
	CHECK(uh_between[0] > 9 && uh_between[1] > 9 && uh_between[2] > 9, "just while the one before is read, too");
}

/* Nobody gives the player a number: it goes and comes back, each time after a longer while, and is there for good as soon as somebody does. */
static void unheard(void)
{
	double since;
	for (int why = 0; why < 3; why++) { /* a charger; a line part that is dead until it has been switched on again so many times; a computer that begins afresh and then says nothing */
		step = why;
		away(200);
		if (why == 1)
			uh_dead = 3;
		live(100);
		if (why == 2) {
			find(LINUX, 1);
			reset(1);
		}
		for (int i = 0; i < (why == 1 ? 2 : 7); i++) {
			since = on_since;
			live(((4000 << (i < 4 ? i : 4)) - 100) - (us - since) / 1000);
			CHECK(on_since == since && rmu & 0x8000, "it waits for a computer, each time longer");
			live(700);
			CHECK(on_since > since && us - on_since < 600e3 && on_since - off_since > 300e3 && on_since - off_since < 400e3, "then it goes, for long enough");
		}
		CHECK(!uh_dead, "its line part works again");
		find(why % SYSTEMS, 1);
		since = on_since;
		live(200000);
		CHECK(on_since == since, "found, and it stays");
		uh_sleep(1);
		live(200000);
		uh_sleep(0);
		CHECK(on_since == since && ask(0x80, 6, 0x100, 0, 18, 0, -1) == 18, "a computer that sleeps is not woken");
		reset(1); /* and from now on it waits for as long as at first */
		live(4500);
		CHECK(on_since > since, "it begins afresh soon");
		address = 0;
	}
}

/* In the middle of a long answer the cable comes out, or the DMA hangs. The rest of it is forgotten: nobody waits for it any more, and
 * whoever wants to send something without a request waits for ever. */
static void half_an_answer(void)
{
	uint8_t b[600];
	for (step = 0; step < 20; step++) {
		find(step % SYSTEMS, 1);
		ask(0xc0, 0x52, 0, 0x12, 512, b, rand() % 7);
		uh_hung = step & 1;
		if (step & 1) { /* a request that does not come through is refused. If that goes on, USB has to begin afresh */
			double before = on_since;
			for (int i = 0; i < 4 && uh_plugged(); i++) {
				CHECK(on_since == before, "it does not leave at once");
				CHECK(ask(0x80, 6, 0x100, 0, 18, b, -1) < 0, "nothing gets through");
				live(2);
			}
			CHECK(!uh_plugged(), "but at last it leaves");
		} else {
			away(150);
		}
		CHECK(plugged(400), "it comes back");
		double since = on_since;
		live(500);
		CHECK(on_since == since && uh_plugged(), "and stays");
		address = 0;
	}
}

/* Anything, at any moment. Afterwards it must be there again as if nothing had happened. */
static void nonsense(int times)
{
	uint8_t b[70000];
	if (!address)
		find(LINUX, 1);
	while (times--) {
		uint32_t at;
		int n = pick(&at);
		busy = rand() % 6 == 0;
		step = step / 100 * 100 + 100 + rand() % 12;
		switch (step % 100) {
		case 0: ask(rand() & 255, rand() & 255, rand() & 0xffff, rand() & 0xffff, rand() % 3 ? 0 : rand() & 0xffff, b, -1); break;
		case 1: ask(rand() % 2 ? 0x80 : 0, rand() % 13, rand() % 4 << 8 | rand() % 4, rand() % 3, rand() % 300, b, -1); break;
		case 2: ask(0xc0, 0x52, at & 0xffff, at >> 16, n, b, rand() % 9); break; /* it gives up half way */
		case 3: ask(0xc0, 0x52, at & 0xffff, at >> 16, n, b, rand() % 2); live(rand() % 30); break;
		case 4: uh_reset(rand() % 2); address = 0; break;
		case 5: uh_sleep(1); live(rand() % 40); uh_sleep(0); break;
		case 6: if (rand() % 20 == 0) away(130 + rand() % 200); break;
		case 7: cable = 0; live(rand() % 90); cable = 1; break; /* a bad contact */
		case 8: uh_hung = rand() % 30 == 0; break;
		default: reads(1);
		}
		if (usb_wish || far_key)
			CHECK(0, "something has happened by accident");
		if (!uh_plugged() || !address) {
			find(rand() % SYSTEMS, rand() % 2);
		} else if (ask(0x80, 6, 0x100, 0, 18, b, -1) != 18 || memcmp(b, device, 18)) {
			live(5);
			for (int i = 0; i < 4 && uh_hung && uh_plugged(); i++, live(2)) /* some requests that do not come through, and it begins afresh */
				ask(0x80, 6, 0x100, 0, 18, b, -1);
			if (!uh_plugged())
				find(rand() % SYSTEMS, rand() % 2);
			else
				CHECK(ask(0x80, 6, 0x100, 0, 18, b, -1) == 18 && !memcmp(b, device, 18), "it still answers");
		}
	}
	busy = 0;
}

/* A song whose decoding takes so many MHz, three pieces ahead */
static void song(double need, double seconds)
{
	for (double end = us + seconds * 1e6, until = us; us < end; changes()) {
		if (until - us > 78000) {
			delay(1);
			continue;
		}
		stopwatch(DECODING);
		pass(26122 * need / ((pll & 0x7f) * 6));
		stopwatch(DECODING);
		effort.sound += 26122 * 96;
		until = (until < us ? us : until) + 26122;
		speed_look();
		wdt_feed();
	}
}

static int not_mine(const uint32_t *what) { (void)what; return 0; }

/* Nearly every song leaves USB as it is. For the others it goes off, but not at every song, and never for good. */
static void songs(void)
{
	find(LINUX, 1);
	double since = on_since;
	song(100, 20);
	live(12000);
	song(30, 5);
	CHECK(on_since == since && uh_plugged(), "it stays for songs like these");
	for (int i = 0; i < 5; i++) {
		song(120 + 10 * i, 5);
		CHECK(!uh_plugged() && (pll & 0x7f) == 32, "it makes way");
		live(rand() % 9000);
		CHECK(!uh_plugged(), "and does not come and go between two songs");
	}
	live(11000);
	find(LINUX, 1); /* it is there again */
	song(150, 5);
	usb_drive = not_mine;
	live(500);
	CHECK(uh_plugged(), "a drive is there at once");
	address = 0;
	find(LINUX, 1);
	since = on_since;
	live(60000);
	CHECK(on_since == since, "and stays");
	usb_drive = 0;
	usb_off();
	live(1);
	/* the computer has asked for USB recovery, and just then such a song begins */
	find(LINUX, 1);
	CHECK(go(0x4f4e, 0x5452, 0) == 0 && usb_wish == USB_ASKS, "asks");
	song(150, 29);
	CHECK(!uh_plugged() && !recovered, "the player has time to go by itself");
	song(150, 2);
	CHECK(recovered == 1, "but not for ever, also if USB is off");
	recovered = 0;
	live(11000);
	find(LINUX, 1);
	CHECK(go(0x4f4e, 0x5452, 0) == 0, "asks once more");
	cable = 0;
	song(150, 60);
	CHECK(!recovered, "there is no recovery without a computer");
	usb_wish = USB_CONTENT;
	cable = 1;
	/* it is caught in something that only feeds the watchdog */
	for (int i = 0; i < 9000; i++)
		pass(1000), wdt_feed();
	CHECK(!uh_plugged(), "a song could still need it");
	for (int i = 0; i < 1200; i++)
		pass(1000), wdt_feed();
	find(LINUX, 1);
	reads(5);
	away(200);
	address = 0;
}

int main(int argc, char **argv)
{
	int times = argc > 1 ? atoi(argv[1]) : 3000;
	srand(argc > 2 ? (unsigned)atoi(argv[2]) : 1);
	for (int i = 0; i < 4; i++)
		for (uint32_t k = 0; k < room[i].size; k++)
			memory[i][k] = (uint8_t)rand();
	cable = 1;
	clock_start();
	live(200);
	cpu_speed(MHZ_96);
	live(200);
	CHECK(!(rmu & 0x18000), "not before the system has begun");
	usb_off();
	cable = 0;
	sim_last.how = FAULT;
	sim_last.speed = MHZ_192;
	cpu_speed(MHZ_96);
	speed_start();
	usual = cable = 1;
	CHECK(plugged(100), "a player that has crashed at a high speed does not wait for one");
	cable = 0;
	live(300);
	sim_last.how = OFF;
	cpu_speed(MHZ_96);
	speed_start();
	sim_record.how = OFF; /* it only looks switched off, and nobody looks at the speed */
	cable = 1;
	for (int i = 0; i < 100; i++)
		pass(1000), usb_poll();
	CHECK(uh_plugged(), "nor one that is switched off");
	sim_record.how = RAN;
	usb_off();
	cable = 0;
	live(300);
	usual = 0;
	CHECK(!(rmu & 0x18000) && (cmu & 3) == 3, "nothing without a cable");
	cable = 1;
	CHECK(plugged(100), "within a tenth of a second");
	live(3900);
	CHECK(uh_plugged() && !usb_wish, "a charger");
	away(150);
	for (int i = 0; i < 60; i++) {
		busy = i % 5 == 4;
		find(i % SYSTEMS, i % 2);
		reads(20);
		keys();
		if (i % 20 == 7)
			wishes();
		if (i % 7 == 3)
			away(200);
	}
	busy = 0;
	songs();
	cut_short(500);
	half_an_answer();
	unheard();
	nonsense(times);
	usb_off();
	uint32_t was = on_crystal();
	CHECK((cmu & 3) == 1, "the clock is free again");
	clock_back(was);
	CHECK(plugged(400), "and it comes back by itself");
	CHECK(!uh_complaints, uh_complaint);
	printf("%.0f s, %u packets away from memory; %u, %u and %u requests came when nothing, half and all of the one before was read\n%s: USB\n", us / 1e6,
		uh_astray, uh_between[0], uh_between[1], uh_between[2], fails ? "FAILED" : "all passed");
	return fails != 0;
}
