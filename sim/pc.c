/* A computer at the simulated player's cable: the other side of os/src/usbdev.c, on the model of the controller (os/host/usbhw.c). It
 * finds the player as every system does, then reads its state ASK times a second, and does what a script says (pc: in sim.c). One
 * packet goes over the wire each time the player looks. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "codec.h"
#include "hw.h"
#include "player.h"
#include "ui.h"
#include "usbdev.h"
#include "usbhw.h"
#include "pc.h"

extern volatile uint32_t tele[];
void sim_must(int ok, const char *what);
void sim_work(unsigned us);

int pc_there;
unsigned pc_done;
static struct { uint32_t what, more, from; int waits; } wish; /* not before `from` */
static enum { NOTHING, NAMELESS, KNOWN, ADDRESSED, READY, DRIVES } stage;
static enum { NONE, DATA, END } phase;
static int address, one, got;
static uint32_t ask[2], since;
static uint8_t data[512];

void pc_wants(uint32_t what, uint32_t more)
{
	wish.what = what;
	wish.more = more;
	wish.waits = 1;
	wish.from = clock_ms();
}

int pc_wish(uint32_t w[2])
{
	w[0] = wish.what;
	w[1] = wish.more;
	return wish.waits && (int32_t)(clock_ms() - wish.from) >= 0;
}

void pc_granted(void)
{
	pc_done++;
	wish.waits = 0;
}

/* It does not see the player (any more). */
static int alone(void)
{
	if (pc_there && usb_powered() && uh_plugged())
		return 0;
	if (stage == DRIVES)
		pcdisk_end();
	stage = NOTHING;
	phase = NONE;
	since = clock_ms();
	return 1;
}

/* The controller's reset lines and its clock, as they are before something changes them. Between two looks at the wire it may have
 * been off and on again. */
void pc_power(uint32_t resets, uint32_t clocks)
{
	uh_power((resets & 0x18000) == 0x18000 && clocks & 0x8000);
	alone();
}

static void begin(uint32_t what, uint32_t more)
{
	ask[0] = what;
	ask[1] = more;
	one = 1;
	got = 0;
	phase = uh_setup(address, (const uint8_t *)ask) < 0 ? NONE : what & 0x80 ? DATA : END;
}

static void again(int from)
{
	uh_reset(1);
	address = 0;
	phase = NONE;
	stage = from;
	since = clock_ms();
}

/* A request is through */
static void done(void)
{
	pc_done++;
	since = clock_ms();
	if (ask[0] == wish.what && ask[1] == wish.more)
		wish.waits = 0;
	if (ask[0] == 0x200052c0u)
		sim_must(got == 128 && (!memcmp(data, "\0\0\0", 4) || !memcmp(data, (const void *)tele, 4)), "the computer reads something else than the player's state");
	switch (stage) {
	case NAMELESS:
		sim_must(got == 18 && (data[4] == 0xff || !data[4]) && data[10] == 1 && data[11] == 0x11, "the computer does not know the player");
		again(data[4] ? KNOWN : DRIVES);
		if (!data[4])
			pcdisk_begin();
		break;
	case KNOWN:
		address = 5;
		stage = ADDRESSED;
		break;
	case ADDRESSED:
		stage = READY;
	default:;
	}
}

static void next(void)
{
	static double every;
	uint32_t t = clock_ms() - since;
	if (!every)
		every = getenv("ASK") ? 1000 / atof(getenv("ASK")) : 1e9;
	if (stage == NAMELESS && t > 10)
		begin(0x01000680, 64 << 16);
	else if (stage == KNOWN && t > 10)
		begin(0x00050500, 0);
	else if (stage == ADDRESSED && t > 2)
		begin(0x00010900, 0);
	else if (stage == READY && wish.waits && (int32_t)(clock_ms() - wish.from) >= 0)
		begin(wish.what, wish.more);
	else if (stage == READY && t + 1 > every)
		begin(0x200052c0, 0x10 | 128 << 16); /* the first words of struct tele */
}

static void wire(void)
{
	static uint32_t ms;
	uint8_t b[64];
	int r, in = ask[0] & 0x80;
	for (; (int32_t)(clock_ms() - ms) > 0; ms++) /* sim_settled() turns the clock back for a moment */
		uh_frame();
	if (alone())
		return;
	if (stage == DRIVES) {
		pcdisk_run();
	} else if (stage == NOTHING) {
		if (clock_ms() - since > 100)
			again(NAMELESS);
	} else if (phase == NONE) {
		next();
	} else {
		r = phase == DATA ? uh_in(address, 0, &one, b) : in ? uh_out(address, 0, &one, b, 0) : uh_in(address, 0, &one, b);
		if (r == UH_NAK)
			return;
		sim_must(r != UH_NONE, "no answer to the computer");
		if (r < 0) { /* refused: a button is tried again */
			since = clock_ms();
			wish.from = since + 5;
			phase = NONE;
		} else if (phase == DATA) {
			sim_must(got + r <= (int)(ask[1] >> 16), "the computer gets more than it has asked for");
			memcpy(data + got, b, (size_t)r);
			got += r;
			if (r < 64 || got >= (int)(ask[1] >> 16))
				phase = END;
		} else {
			phase = NONE;
			done();
		}
	}
}

uint32_t sim_usb(uint32_t o)
{
	if (usb_drive || o == 0x328)
		sim_work(1); /* the drives look again and again, without any other wait; and the end of a packet is awaited by the clock */
	pc_power(RMU_CTL, CMU_DEVCLKEN);
	if (o == 0x144)
		wire();
	return uh_read(o);
}

void sim_usb_set(uint32_t o, uint32_t v)
{
	pc_power(RMU_CTL, CMU_DEVCLKEN);
	uh_write(o, v);
	if (o == 0x300 && v & 1)
		sim_work(3); /* a packet between the memory and the controller */
	sim_must(!uh_complaints, uh_complaint);
}

/* On the player these lie in main memory. Variables of programs do not, and the controller does not get at them. */
static int reaches(const void *p, uint32_t n)
{
	extern uint8_t usb_more[16384];
	const struct { const void *at; size_t size; } main_memory[] = { { codec_place, CODEC_PLACE }, { codec_mem, CODEC_MEM }, { shared_buf, SHARED_BUF },
		{ usb_more, sizeof(usb_more) } };
	for (int i = 0; i < 4; i++)
		if ((uintptr_t)p - (uintptr_t)main_memory[i].at + n <= main_memory[i].size)
			return 1;
	return 0;
}

uint32_t sim_at(int channel, const void *p, uint32_t n)
{
	uint32_t at = 0x100000 + 0x20000 * (uint32_t)channel;
	sim_must(!channel || reaches(p, n), "the USB controller does not reach a variable");
	uh_ram(at, n, (void *)(uintptr_t)p);
	return at;
}

/* What the computer reads: the state; of everything else there is nothing here */
const void *sim_memory(uint32_t at)
{
	static const uint8_t other[512];
	return at - 0x102000 < 256 ? (const uint8_t *)tele + (at - 0x102000) : other;
}
