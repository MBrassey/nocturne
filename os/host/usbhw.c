/* See usbhw.h. Written from the public descriptions: the register names of Bouffalo Lab's SDK for its BL616 (usb_v2_reg.h), what
 * Linux's driver for the older form of the controller does with them (fotg210-udc), and the USB 2.0 specification. */
#include "usbhw.h"
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum {
	CTL = 0x100, ADDR = 0x104, TEST = 0x108, FRAME = 0x10c, LINE = 0x114, CX = 0x120, MASK = 0x130, MASK0 = 0x134, MASK1 = 0x138, MASK2 = 0x13c,
	WHAT = 0x140, WHAT0 = 0x144, WHAT1 = 0x148, WHAT2 = 0x14c, EMPTY_GOT = 0x150, EMPTY_SENT = 0x154, EP_IN = 0x160, EP_OUT = 0x180,
	EP_FIFO = 0x1a0, FIFO_EP = 0x1a8, FIFO_HOW = 0x1ac, COUNT = 0x1b0, PORTS = 0x1c0, OLD_DMA = 0x1c8, PORT = 0x1d0, DMA = 0x300, DMA_DONE = 0x328, DMA_MASK = 0x32c, DMA_ON = 0x330,
	LPM_WHAT = 0x338, LPM_MASK = 0x33c, SIZE = 0x340
};
#define REGS(o) reg[(o) / 4]

int uh_quirks, uh_steps, uh_hung, uh_deaf, uh_dead, uh_swallow, uh_old, uh_stale, uh_complaints;
char uh_complaint[120];
unsigned uh_lost, uh_astray, uh_cut, uh_swallowed, uh_olds, uh_between[3];
void (*uh_meanwhile)(void);

static uint32_t reg[SIZE / 4];
static int powered, high, address, new_address, asleep, deaf, frames; /* frames: the computer has begun to send them */
static struct { uint8_t b[1024], before[1024]; int n, at; } block[4][3]; /* before: what lay there before this packet came */
static struct { int first, count, open; } fifo[4]; /* full blocks from `first` on; open: bytes in the one after them (to the computer only) */
static int left_in[4];                /* bytes that stayed in the second half of a double FIFO: see empty_one() */
static int leaving[4];                /* for so many steps a packet that the computer has fetched is still there. Emptying does not help */
static struct {
	uint8_t b[64];
	int n, at;                        /* what lies in its FIFO */
	int setup, busy, in, want, sent, done, stall;
	int late;                         /* a request comes before the last one is over: that is seen first, and after so many steps of the player it is there */
} cx;
static uint8_t toggle_in[9], toggle_out[9];
static uint8_t asking[9], met[9];     /* the computer asks an endpoint again and again; it has met its halt */
static int endless;                   /* a bit for each DMA channel that has lost its length while it was at work.. */
static int given_up;                  /* ..and for each that the program believes to have stopped: see channel_write() */
static int just;                      /* a FIFO has just been emptied, and the DMA has not come to it yet */
static struct { uint32_t at, size; uint8_t *p; int only_read; } ram[8];
static int rams;

static void complain(const char *f, ...)
{
	va_list a;
	va_start(a, f);
	if (!uh_complaints++)
		vsnprintf(uh_complaint, sizeof(uh_complaint), f, a);
	va_end(a);
}

static void has(uint32_t at, uint32_t size, void *p, int only_read)
{
	int i = 0;
	while (i < rams && ram[i].at != at)
		i++;
	if (i == rams && rams < 8)
		rams++;
	if (i == rams)
		return;
	ram[i].at = at;
	ram[i].size = size;
	ram[i].p = p;
	ram[i].only_read = only_read;
}

void uh_ram(uint32_t at, uint32_t size, void *p) { has(at, size, p, 0); }
void uh_ram_read(uint32_t at, uint32_t size, void *p) { has(at, size, p, 1); }

static uint8_t *memory(uint32_t at, uint32_t n, int writes)
{
	for (int i = 0; i < rams; i++)
		if (at >= ram[i].at && at - ram[i].at < ram[i].size && ram[i].size - (at - ram[i].at) >= n && !(writes && ram[i].only_read))
			return ram[i].p + (at - ram[i].at);
	return 0;
}

static int how(int f) { return REGS(FIFO_HOW) >> (8 * f) & 255; }
static int blocks(int f) { return (how(f) >> 2 & 3) + 1; }
static int endpoint(int f) { return REGS(FIFO_EP) >> (8 * f) & 15; }
static int to_computer(int f) { return REGS(FIFO_EP) >> (8 * f + 4) & 1; }
static uint32_t *ep_reg(int f)
{
	int e = endpoint(f);
	return e >= 1 && e <= 8 ? &REGS((to_computer(f) ? EP_IN : EP_OUT) + 4 * (e - 1)) : 0;
}
static int packet(int f) { uint32_t *r = ep_reg(f); return r ? *r & 0x7ff : 0; }

static void empty(int f) { fifo[f].first = fifo[f].count = fifo[f].open = left_in[f] = 0; }

static int is_double(int f) { return f >= 0 && how(f) & 0x20 && blocks(f) == 2; }

static int in_second_half(int f)
{
	if (fifo[f].count > (fifo[f].first ? 0 : 1))
		return block[f][1].n;
	return (fifo[f].first + fifo[f].count) % 2 ? fifo[f].open : 0;
}

/* A trap. The second half of a double FIFO is the memory of the next one, and only the bit of that one empties it. What stays there goes
 * out in front of the next packet that comes into this half: more than a packet can have, and the computer breaks the transfer off. */
static void empty_one(int f)
{
	int stays = is_double(f) ? in_second_half(f) + left_in[f] : 0;
	if (uh_hung) /* what it holds is there again at once */
		return;
	if (is_double(f - 1)) {
		if (in_second_half(f - 1))
			complain("FIFO %d is emptied before FIFO %d, which has its memory", f, f - 1);
		left_in[f - 1] = 0;
	}
	empty(f);
	left_in[f] = stays;
}

static void clean(void)
{
	memset(reg, 0, sizeof(reg));
	memset(&cx, 0, sizeof(cx));
	REGS(LINE) = 1;
	REGS(0xe0) = 0x00012600;
	REGS(0xe4) = 0x1088;
	for (int i = 0; i < 8; i++)
		REGS(EP_IN + 4 * i) = REGS(EP_OUT + 4 * i) = 0x200;
	REGS(EP_FIFO) = REGS(EP_FIFO + 4) = 0x33333333;
	REGS(FIFO_EP) = 0x0f0f0f0f;
	for (int f = 0; f < 4; f++)
		empty(f);
	memset(leaving, 0, sizeof(leaving));
	address = new_address = 0;
	memset(asking, 0, sizeof(asking));
	memset(met, 0, sizeof(met));
}

void uh_power(int on)
{
	if (on == powered)
		return;
	if (!on && !(REGS(LINE) & 1))
		complain("its resets come while a computer sees it");
	if (!on && REGS(DMA_ON) & 1)
		complain("its resets come in the middle of a transfer from memory");
	uh_dead -= on && uh_dead;
	powered = on;
	high = asleep = deaf = frames = endless = given_up = uh_deaf = 0;
	if (!(uh_quirks & UH_STUBBORN))
		uh_hung = 0;
	clean();
}

/* The whole chip begins afresh, as after the watchdog: that asks nobody. */
void uh_restart(void)
{
	REGS(LINE) |= 1;
	REGS(DMA_ON) = 0;
	uh_power(0);
}

/* ---- the DMA */
static void ended(int channel, int bad)
{
	REGS(DMA + 8 * channel) &= ~1u;
	REGS(DMA_DONE) |= 1u << (channel + (bad ? 16 : 0));
}

/* The next n bytes of a channel. Memory that it does not reach is no failure: other contents are sent, and what is written goes nowhere, as
 * on the real player. */
static uint8_t *bytes_of(int c, uint32_t n)
{
	static uint8_t nowhere[1024];
	int writes = !(REGS(DMA + 8 * c) & 2);
	uint8_t *p = memory(REGS(DMA + 8 * c + 4), n, writes);
	if (p)
		return p;
	uh_astray++;
	if (!writes)
		memset(nowhere, 0xe7, sizeof(nowhere));
	return nowhere;
}

static void moved(int c, uint32_t n)
{
	REGS(DMA + 8 * c) -= n << 8;
	REGS(DMA + 8 * c + 4) += n;
}

#define LEFT(c) (REGS(DMA + 8 * (c)) >> 8 & 0x1ffff)
static uint32_t less(uint32_t a, uint32_t b) { return a < b ? a : b; }

static void control_work(void)
{
	if (!(REGS(DMA) & 1))
		return;
	if (endless & 1) { /* see channel_write() */
		uh_hung |= !(REGS(WHAT0) & 0x20);
		return;
	}
	if (REGS(DMA) & 2) {
		if (!cx.busy) /* nothing goes there without a request that is to be answered */
			return;
		while (LEFT(0) && !cx.n && !(uh_quirks & UH_ONE_PACKET && cx.sent)) {
			uint32_t n = less(LEFT(0), 64);
			memcpy(cx.b, bytes_of(0, n), n);
			cx.n = (int)n;
			cx.at = 0;
			cx.sent = 1;
			moved(0, n);
			if (uh_steps)
				break;
		}
		if (!LEFT(0))
			ended(0, 0);
	} else if (cx.n) {
		uint32_t n = less(LEFT(0), (uint32_t)(cx.n - cx.at));
		memcpy(bytes_of(0, n), cx.b + cx.at, n);
		cx.at += (int)n;
		moved(0, n);
		if (cx.at == cx.n) {
			cx.n = 0;
			cx.setup = 0;
			REGS(WHAT0) &= ~13u;
		}
		if (!LEFT(0))
			ended(0, 0);
	}
}

static void in_work(int f)
{
	int size = packet(f), c = f + 1, steps = uh_steps;
	if (endless >> c & 1) {
		if (fifo[f].count < blocks(f)) {
			fifo[f].open = left_in[f] = 4;
			uh_hung = 1;
		}
		return;
	}
	while (LEFT(c) && fifo[f].count < blocks(f)) {
		int b = (fifo[f].first + fifo[f].count) % blocks(f);
		uint32_t n = less(LEFT(c), (uint32_t)(size - fifo[f].open));
		memcpy(block[f][b].b + fifo[f].open, bytes_of(c, n), n);
		fifo[f].open += (int)n;
		moved(c, n);
		if (fifo[f].open == size || !LEFT(c)) {
			block[f][b].n = fifo[f].open;
			block[f][b].at = 0;
			if (b && left_in[f]) {
				block[f][b].n += left_in[f];
				left_in[f] = 0;
			}
			fifo[f].open = 0;
			fifo[f].count++;
		}
		if (steps && !--steps)
			break;
	}
	if (!LEFT(c))
		ended(c, 0);
}

static void out_work(int f)
{
	int size = packet(f), c = f + 1, steps = uh_steps;
	if (endless >> c & 1) {
		if (fifo[f].count) {
			block[f][fifo[f].first].at += 4;
			uh_hung = 1;
		}
		return;
	}
	while (LEFT(c) && fifo[f].count) {
		int b = fifo[f].first;
		uint32_t n = less(LEFT(c), (uint32_t)(block[f][b].n - block[f][b].at));
		if (uh_swallow)
			uh_swallow--;
		else
			memcpy(bytes_of(c, n), block[f][b].b + block[f][b].at, n);
		block[f][b].at += (int)n;
		moved(c, n);
		if (block[f][b].at < block[f][b].n)
			break;
		fifo[f].first = (b + 1) % blocks(f);
		fifo[f].count--;
		if (block[f][b].n < size && !(uh_quirks & UH_NO_SHORT_END)) {
			ended(c, 0);
			return;
		}
		if (steps && !--steps)
			break;
	}
	if (!LEFT(c))
		ended(c, 0);
}

/* A trap. A request comes while the answer to the one before is on its way into the control pipe's FIFO: it lies there now, the answer waits
 * for ever, and the DMA with it. What comes for the other channels stays in their FIFOs until DMA_ON has ended that. */
static int jammed(void) { return cx.setup && (REGS(DMA) & 3) == 3; }

static void work(void)
{
	if (!powered || uh_hung || !(REGS(DMA_ON) & 1))
		return;
	control_work();
	if (jammed())
		return;
	for (int f = 0; f < 4 && !uh_hung; f++) {
		uint32_t c = REGS(DMA + 8 * (f + 1));
		if (!(c & 1) || !(how(f) & 0x20) || !packet(f))
			continue;
		if (!(endless >> (f + 1) & 1) && (c >> 1 & 1) != (uint32_t)to_computer(f)) {
			complain("transfer in the wrong direction for FIFO %d", f);
			ended(f + 1, 1);
		} else if (to_computer(f)) {
			in_work(f);
		} else {
			out_work(f);
		}
	}
}

/* The worst trap. A packet from the computer is counted, but it does not get into its FIFO, and there is still what was there before: if the
 * computer gives up on a request, or if DMA_ON goes off, while it comes. A real player got the command before once more, one time in fourteen
 * that one came at such a moment; and in place of the first sector that was to be written it got the command. */
static void stays_old(void)
{
	for (int f = 0; f < 4; f++) {
		int b = fifo[f].first;
		if (to_computer(f) || !fifo[f].count || block[f][b].at || rand() % 100 >= uh_old)
			continue;
		memcpy(block[f][b].b, block[f][b].before, sizeof(block[f][b].b));
		uh_olds++;
	}
}

/* ---- the registers */
static uint32_t fifo_state(void)
{
	uint32_t v = 0;
	for (int f = 0; f < 4; f++) {
		if (!(how(f) & 0x20))
			continue;
		if (to_computer(f))
			v |= (uint32_t)(fifo[f].count < blocks(f)) << (16 + f);
		else if (fifo[f].count)
			v |= (block[f][fifo[f].first].n < packet(f) ? 2u : 1u) << (2 * f);
	}
	return v;
}

static uint32_t cx_state(void)
{
	int here = cx.late ? 0 : cx.n - cx.at;
	uint32_t v = (here == 64 ? 0x10u : 0) | (here ? 0 : 0x20u) | (uint32_t)here << 24;
	for (int f = 0; f < 4; f++) {
		int n = fifo[f].count + (fifo[f].open != 0) + (leaving[f] > 0);
		if (uh_quirks & UH_ONE_FIFO && blocks(f) > 1 && n)
			n--;
		v |= (uint32_t)!n << (8 + f);
	}
	return v;
}

static uint32_t groups(void)
{
	return (REGS(WHAT0) & ~REGS(MASK0) & 0x3f ? 1u : 0) | (fifo_state() & ~REGS(MASK1) ? 2u : 0) | (REGS(WHAT2) & ~REGS(MASK2) & 0x7ff ? 4u : 0) |
		(REGS(DMA_DONE) & ~REGS(DMA_MASK) && !(uh_quirks & UH_NO_DMA_IRQ) ? 8u : 0) | (REGS(LPM_WHAT) & ~REGS(LPM_MASK) || uh_quirks & UH_NOISE ? 16u : 0);
}

int uh_irq(void)
{
	work();
	return powered && REGS(CTL) & 4 && groups() & ~REGS(MASK);
}

static void is_there(void) { REGS(WHAT0) |= cx.want ? 1 : 9; } /* without data: its end is there at once */
static void step(void) /* the player has done something: so some time has gone by */
{
	if (uh_meanwhile)
		uh_meanwhile();
	if (cx.late && !--cx.late)
		is_there();
	for (int f = 0; f < 4; f++)
		leaving[f] -= leaving[f] > 0;
}

uint32_t uh_read(uint32_t o)
{
	step();
	if (o >= SIZE || o & 3) {
		complain("no register %#x", o);
		return 0;
	}
	if (!powered) {
		complain("register %#x is read while the controller is off", o);
		return 0;
	}
	work();
	switch (o) {
	case CTL: return (REGS(CTL) & ~0x40u) | (high ? 0x40 : 0) | 0xf400; /* nobody describes those */
	case CX: return cx_state();
	case WHAT: return groups();
	case WHAT1: return fifo_state();
	case WHAT0:
		break;
	case PORT: { /* a request, four of its eight bytes at each look */
		uint32_t v = 0xe7e7e7e7;
		if (!(REGS(PORTS) & 0x10) || !cx.setup)
			complain("a request is read where there is none");
		if (!cx.setup || cx.late)
			return v;
		memcpy(&v, cx.b + cx.at, 4);
		if ((cx.at += 4) == cx.n) {
			cx.n = cx.at = cx.setup = 0;
			REGS(WHAT0) &= ~13u;
		}
		return v;
	}
	case COUNT: case COUNT + 4: case COUNT + 8: case COUNT + 12: {
		int f = (int)(o - COUNT) / 4, b = fifo[f].first;
		if (is_double(f - 1)) /* the second half of the one before it */
			return (uint32_t)(in_second_half(f - 1) + left_in[f - 1]);
		if (fifo[f].open) /* else what is just going out, or has come in */
			return (uint32_t)fifo[f].open;
		return fifo[f].count ? (uint32_t)(block[f][b].n - block[f][b].at) : 0;
	}
	}
	return REGS(o);
}

/* A trap. DMA_ON goes off while something from the computer waits for its channel. The channel counts it and says that it is over, but nothing of
 * it gets into memory: there is still what was there before. */
static int swallows(int c)
{
	int f = c - 1;
	if (!c || (REGS(DMA + 8 * c) & 3) != 1 || !fifo[f].count)
		return 0;
	moved(c, less(LEFT(c), (uint32_t)block[f][fifo[f].first].n));
	fifo[f].first = (fifo[f].first + 1) % blocks(f);
	fifo[f].count--;
	ended(c, 0);
	uh_swallowed++;
	return 1;
}

/* A trap. While a channel is at work its start bit cannot be taken away: whoever writes there does not stop it, but only gives it another
 * length. Without a length it goes on, too: as soon as its FIFO has room, or something in it, it moves four bytes and hangs, and with it all
 * others, the control pipe's too. On a real player nothing but the reset of the whole block helps then. What stops a channel: its end, or
 * DMA_ON, which stops them all. */
static void channel_write(int c, uint32_t v)
{
	uint32_t was = REGS(DMA + 8 * c), length = v >> 8 & 0x1ffff;
	int bit = 1 << c;
	if (c && v & 1 && (!(how(c - 1) & 0x20) || !packet(c - 1)))
		complain("transfer for FIFO %d, which is off", c - 1);
	if (v & 1 && !(was & 1) && !length)
		complain("channel %d is started for nothing", c);
	if (v & 1 && !(REGS(DMA_ON) & 1))
		complain("channel %d is started with the DMA off", c);
	if (was & 1) {
		if (!length || v == (was & ~1u))
			given_up |= bit;
		else if (!(given_up & bit))
			complain("channel %d is started while it is at work", c);
		endless = length ? endless & ~bit : endless | bit;
	}
	if (v & 1)
		given_up &= ~bit;
	if (!c && v & 1)
		cx.sent = 0;
	REGS(DMA + 8 * c) = (v | (was & 1)) & 0x1ffff07;
}

void uh_write(uint32_t o, uint32_t v)
{
	step();
	if (o >= SIZE || o & 3) {
		complain("no register %#x", o);
		return;
	}
	if (!powered) {
		complain("register %#x is written while the controller is off", o);
		return;
	}
	if (!(just && o >= COUNT && o < COUNT + 16))
		work();
	just = 0;
	switch (o) {
	case CTL:
		if (v & 0x10) { /* starts afresh, but stays on */
			uint32_t host = REGS(0x3c);
			clean();
			REGS(0x3c) = host;
			v &= 0x20;
		}
		REGS(CTL) = v & ~0x40u;
		break;
	case ADDR:
		new_address = v & 0x7f;
		if (!cx.busy)
			address = new_address;
		REGS(ADDR) = v & 0xff;
		break;
	case TEST:
		if (v & 1)
			for (int f = 0; f < 4; f++)
				empty(f);
		REGS(TEST) = v & ~1u;
		break;
	case CX:
		if (v & 8)
			cx.n = 0;
		if (v & 4) {
			cx.stall = 1;
			if (uh_quirks & UH_DEAF && !cx.in && !(v & 1))
				deaf = 1;
		} else if (v & 1) {
			if (cx.busy && !cx.setup && REGS(DMA) & 1)
				complain("a request is answered before all of it is there");
			cx.done = 1;
		}
		break;
	case WHAT0: REGS(WHAT0) &= ~(v & 0x30); break;
	case PORTS: REGS(o) = v; break;
	case OLD_DMA:
		if (v & 0x18) /* what stops the older form's DMA does nothing to these channels, but it was meant to */
			given_up = 31;
		REGS(o) = v;
		break;
	case DMA_ON:
		uh_cut += REGS(DMA) & ~v & 1;
		if (!(v & 1))
			for (int c = 0; c < 5; c++) {
				if (uh_quirks & UH_HOLDS && (REGS(DMA + 8 * c) & 3) == 3) {
					endless |= 1 << c;
					given_up |= 1 << c;
					continue;
				}
				endless &= ~(1 << c);
				given_up &= ~(1 << c);
				if (swallows(c))
					continue;
				REGS(DMA + 8 * c) = REGS(DMA + 8 * c + 4) = 0;
			}
		if (REGS(o) & ~v & 1)
			stays_old();
		REGS(o) = v;
		break;
	case WHAT2: case EMPTY_GOT: case EMPTY_SENT: case DMA_DONE: case LPM_WHAT: REGS(o) &= ~v; break;
	case WHAT: case WHAT1: case FRAME: break;
	case COUNT: case COUNT + 4: case COUNT + 8: case COUNT + 12:
		if (v & 0x1000) {
			empty_one((int)(o - COUNT) / 4);
			just = 1;
			return;
		}
		break;
	case DMA: /* what goes through the control pipe takes a moment, and the computer may change its mind meanwhile */
		if ((v & 3) == 1 && !(uh_quirks & UH_DARES)) /* it may stand still for good if the computer does so, or come much later into memory that is not its own any more */
			complain("a request is fetched with the DMA");
		channel_write(0, v);
		return;
	case DMA + 8: case DMA + 16: case DMA + 24: case DMA + 32: channel_write((int)(o - DMA) / 8, v); break;
	case FIFO_HOW:
		REGS(o) = v;
		for (int f = 0; f < 4; f++)
			if (how(f) & 0x20 && blocks(f) == 2 && (f == 3 || (how(f + 1) & 0x2f) != (how(f) & 0xf)))
				complain("FIFO %d is to be double, but the next one is not joined to it", f);
		break;
	default:
		if (o >= EP_IN && o < EP_FIFO && v & 0x1000)
			(o < EP_OUT ? toggle_in : toggle_out)[(o & 0x1f) / 4 + 1] = 0;
		if (o >= EP_IN && o < EP_OUT && v & 0x8000 && uh_quirks & UH_NO_EMPTY)
			v &= ~0x8000u;
		if (o >= EP_IN && o < EP_OUT) {
			int e = (int)(o - EP_IN) / 4 + 1;
			if (!(v & 0x800))
				met[e] = 0;
			else if (!(REGS(o) & 0x800) && asking[e])
				met[e] = 1;
		}
		REGS(o) = v;
	}
	work();
}

/* ---- the computer */
int uh_plugged(void) { return powered && REGS(CTL) & 0x20 && !(REGS(LINE) & 1) && !uh_dead; }
int uh_high(void) { return high; }

void uh_reset(int can_do_high)
{
	if (!uh_plugged())
		return;
	high = can_do_high && !(REGS(CTL) & 0x200);
	asleep = deaf = 0;
	frames = 1;
	memset(&cx, 0, sizeof(cx));
	REGS(WHAT0) = 0;
	REGS(WHAT2) |= 1;
	REGS(FRAME) = 0;
	REGS(ADDR) = address = new_address = 0; /* it does that by itself, and empties the FIFOs: a transfer that waits goes on and fills them again */
	for (int f = 0; f < 4; f++)
		empty(f);
}

void uh_frame(void)
{
	if (!uh_plugged())
		frames = 0;
	if (frames && !asleep)
		REGS(FRAME) = (REGS(FRAME) + 1) & 0x7ff;
}

void uh_sleep(int on)
{
	if (uh_plugged() && on != asleep)
		REGS(WHAT2) |= on ? 2 : 4;
	asleep = on;
}

static int hears(int a)
{
	work();
	return uh_plugged() && !asleep && a == address;
}

int uh_setup(int a, const uint8_t p[8])
{
	int unfinished = cx.busy;
	if (!hears(a) || deaf || uh_deaf)
		return UH_NONE;
	REGS(WHAT0) &= ~15u;
	if (unfinished) {
		stays_old();
		REGS(WHAT0) |= 0x20;
		if (REGS(PORTS) & 0x10)
			uh_between[cx.setup ? cx.at / 4 : 2]++;
	}
	if (REGS(DMA) & 1) /* what was to go out for the last one waits for ever */
		endless |= 1;
	memset(&cx, 0, sizeof(cx));
	memcpy(cx.b, p, 8);
	cx.n = 8;
	cx.setup = cx.busy = 1;
	cx.want = p[6] | p[7] << 8;
	cx.in = p[0] >> 7 && cx.want;
	cx.late = unfinished ? rand() % 12 : 0;
	if (!cx.late)
		is_there();
	return 0;
}

static int over(void)
{
	cx.busy = 0;
	address = new_address;
	return 0;
}

static int control_in(uint8_t *to)
{
	int n = cx.n;
	if (cx.setup)
		return UH_NAK;
	if (cx.stall)
		return UH_STALL;
	if (!cx.in)
		return cx.busy && cx.done && !cx.n ? over() : UH_NAK;
	if (!n)
		return UH_NAK;
	memcpy(to, cx.b, (size_t)n);
	cx.n = 0;
	work();
	return n;
}

static int control_out(const uint8_t *from, int n)
{
	if (cx.setup)
		return UH_NAK;
	if (cx.stall) /* even if a packet that came before it still lies there: 600 of 600 on a real player */
		return UH_STALL;
	if (cx.n)
		return UH_NAK;
	if (cx.in)
		return cx.busy && cx.done ? over() : UH_NAK;
	if (!n)
		return UH_NAK;
	memcpy(cx.b, from, (size_t)n);
	cx.n = n;
	cx.at = 0;
	REGS(WHAT0) |= 4;
	work();
	return n;
}

/* The FIFO of an endpoint, or none */
static int joined(int e, int in)
{
	int f = REGS(EP_FIFO + (e > 4 ? 4 : 0)) >> (8 * ((e - 1) & 3) + (in ? 0 : 4)) & 15;
	return REGS(ADDR) & 0x80 && f < 4 && how(f) & 0x20 && endpoint(f) == e && to_computer(f) == in ? f : -1;
}

void uh_enough(int e) { asking[e] = 0; }

int uh_in(int a, int e, int *toggle, uint8_t *to)
{
	int f, n, b, same, asked = asking[e];
	uint32_t *r;
	asking[e] = 0;
	if (!hears(a))
		return UH_NONE;
	if (!e)
		return control_in(to);
	if ((f = joined(e, 1)) < 0)
		return UH_NONE;
	r = ep_reg(f);
	if (*r & 0x800) {
		/* Another trap: what lies in the FIFO when the computer meets the halt is lost. If it was asking all the time it has met it
		 * at once, before the program put anything there. */
		if (!asked || !met[e])
			empty(f);
		return UH_STALL;
	}
	same = toggle_in[e] == *toggle;
	if (*r & 0x8000 && !fifo[f].count && !fifo[f].open) {
		*r &= ~0x8000u;
		REGS(EMPTY_SENT) |= 1u << (e - 1);
		REGS(WHAT2) |= 0x20;
		n = 0;
	} else {
		if (!fifo[f].count) {
			asking[e] = 1;
			return UH_NAK;
		}
		b = fifo[f].first;
		n = block[f][b].n;
		if (n > packet(f))
			return UH_TOO_LONG;
		memcpy(to, block[f][b].b, (size_t)n);
		fifo[f].first = (b + 1) % blocks(f);
		fifo[f].count--;
		leaving[f] = rand() % 12;
	}
	toggle_in[e] ^= 1;
	if (same)
		*toggle ^= 1;
	else
		uh_lost++;
	work();
	return same ? n : UH_AGAIN;
}

int uh_out(int a, int e, int *toggle, const uint8_t *from, int n)
{
	int f, b, same;
	if (!hears(a))
		return UH_NONE;
	if (!e)
		return control_out(from, n);
	if ((f = joined(e, 0)) < 0)
		return UH_NONE;
	if (*ep_reg(f) & 0x800)
		return UH_STALL;
	if (n > packet(f)) {
		complain("a packet of %d bytes for an endpoint with %d", n, packet(f));
		return UH_NONE;
	}
	if (fifo[f].count == blocks(f))
		return UH_NAK;
	same = toggle_out[e] == *toggle;
	*toggle ^= 1;
	if (!same) {
		uh_lost++;
		return n;
	}
	toggle_out[e] ^= 1;
	if (!n) {
		REGS(EMPTY_GOT) |= 1u << (e - 1);
		REGS(WHAT2) |= 0x40;
		return 0;
	}
	b = (fifo[f].first + fifo[f].count++) % blocks(f);
	memcpy(block[f][b].before, block[f][b].b, sizeof(block[f][b].b));
	if (uh_stale)
		uh_stale--;
	else
		memcpy(block[f][b].b, from, (size_t)n);
	block[f][b].n = n;
	block[f][b].at = 0;
	work();
	return n;
}
