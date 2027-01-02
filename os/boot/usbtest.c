/* A test of the USB controller on a real player, for developers (tools/usbtest.py). It is loaded into memory and started from
 * USB recovery, and appears as a small drive with made-up contents and a second one, without a card at first. It touches neither
 * storage nor any pin. What happens goes into a list in memory: the computer reads it over USB as long as that works, and again when the
 * player is back in USB recovery. It goes there by itself: when it is told to, when nothing happens any more, after LIMIT, when it
 * crashes, and when it hangs (a timer above everything else, and the watchdog above that).
 *
 * The controller is a Faraday FOTG210 with a DMA channel for each FIFO. Its registers are public: Linux has a driver for the
 * older form (fotg210-udc), and Bouffalo Lab describes the newer one for its BL616 (usb_v2_reg.h). */
#include "hw.h"
#include "power.h"
#include "recovery.h"
#include "ui.h"

#define LIMIT    240000 /* ms for everything */
#define NOBODY   9000   /* for a computer to find it, with each way to start */
#define QUIET    20000  /* without a command */
#define STUCK    4000   /* the main loop does not come round: less than the watchdog's time */
#define PATIENCE 5000   /* for one step of a transfer */
#define MARK     REG(0x130000) /* after a restart, USB recovery */
#define STAY     0xadf0adf0

/* ---- the list. The first lines are kept, and the last. */
enum { VALUE, BUS, SETUP, COMMAND, RESULT, TROUBLE, WAY, PHASE, FAULT, END, LOOK, WRONG, STREAM, FREE, STOPS };
#define HEAD 800
#define TAIL 479
static struct list {
	uint32_t magic, lines;
	uint32_t head, tail;
	struct { uint32_t us; uint16_t what, a; uint32_t b, c; } line[HEAD + TAIL];
} *const list = (void *)0x102000; /* neither the ROM, the boot programs nor the maker's loader write there */
#define LIST_MAGIC 0x54425355u

/* ---- the time: a millisecond of the processor's timer, whose interrupt comes before all others */
#define SYST_CSR REG(0xe000e010)
#define SYST_RVR REG(0xe000e014)
#define SYST_CVR REG(0xe000e018)
#define ICSR     REG(0xe000ed04)
static volatile uint32_t ms, fed;
static uint32_t mhz = 96, rom_clock;

static uint32_t us(void)
{
	uint32_t a, v, late;
	do {
		a = ms;
		v = SYST_CVR;
		late = ICSR >> 26 & 1; /* it has just run out, and its interrupt still waits */
	} while (a != ms);
	if (late)
		v = SYST_CVR;
	return (a + late) * 1000 + (mhz * 1000 - 1 - v) / mhz;
}

/* Without any interrupt, up to together() */
static uint32_t alone(void)
{
	uint32_t mask;
	__asm__ volatile("mrs %0, primask\n cpsid i" : "=r"(mask));
	return mask;
}
static void together(uint32_t mask) { __asm__ volatile("msr primask, %0" : : "r"(mask)); }

static void note(uint32_t what, uint32_t a, uint32_t b, uint32_t c)
{
	uint32_t mask = alone(), n = list->lines++, i = n < HEAD ? n : HEAD + (n - HEAD) % TAIL;
	list->line[i].us = us();
	list->line[i].what = (uint16_t)what;
	list->line[i].a = (uint16_t)a;
	list->line[i].b = b;
	list->line[i].c = c;
	together(mask);
}

static void feed(void)
{
	WD_CTL |= 1;
	fed = ms;
}

static void wait(uint32_t n)
{
	for (uint32_t t = ms; ms - t <= n;)
		feed();
}

/* Only while USB is held in reset: a transfer across that would never end. */
static void speed(uint32_t m)
{
	uint32_t volts = CORE_VOLTAGE;
	if (m == 96)
		cpu_speed(MHZ_96), CORE_VOLTAGE = volts;
	else
		REG(0xc0001000) = rom_clock;
	mhz = m;
	SYST_RVR = m * 1000 - 1;
	SYST_CVR = 0;
}

/* ---- the controller */
enum {
	OTG = 0x80, CTL = 0x100, ADDR = 0x104, TEST = 0x108, FRAME = 0x10c, LINE = 0x114, CX = 0x120, IDLE = 0x124,
	MASK = 0x130, MASK0 = 0x134, MASK1 = 0x138, MASK2 = 0x13c, WHAT = 0x140, WHAT0 = 0x144, WHAT1 = 0x148, WHAT2 = 0x14c,
	EMPTY_GOT = 0x150, EMPTY_SENT = 0x154, EP_IN = 0x160, EP_OUT = 0x184, /* endpoint 1 to the computer, 2 from it */
	EP_FIFO = 0x1a0, EP_FIFO2 = 0x1a4, FIFO_EP = 0x1a8, FIFO_HOW = 0x1ac, FIFO_COUNT = 0x1b0, OLD_DMA = 0x1c8,
	DMA = 0x300, DMA_DONE = 0x328, DMA_MASK = 0x32c, DMA_ON = 0x330, LPM = 0x334, LPM_WHAT = 0x338
};
enum { HALF = 2, INTERRUPTS = 4, SUSPEND = 8, RESET = 0x10, ON = 0x20, HIGH = 0x40, ONLY_FULL = 0x200 }; /* CTL */
enum { STALL = 0x800, TOGGLE = 0x1000, EMPTY = 0x8000 };                                              /* EP_IN, EP_OUT */
enum { TO = 0, FROM = 2 };                                                                             /* the FIFOs */

static uint32_t rd(uint32_t o) { return REG(0xc0140000u + o); }
static void wr(uint32_t o, uint32_t v) { REG(0xc0140000u + o) = v; }

/* What the public descriptions and the original's programs do in different ways, or not at all: chosen by the computer. */
enum { ARMED, FIFOS, HALF_SPEED, REFUSE, TOGGLES, BY_INTERRUPT, HOST_REG, BY_PACKET, ABORT, CURE, SENDS, RESETS, WAYS };
static volatile uint32_t way[WAYS] = {
	0,        /* a transfer waits for each command; 0: it is fetched when its packet has been reported */
	0x220626, /* the FIFOs: 0 and 1 together to the computer, 2 from it */
	0,        /* CTL's bit 1 */
	4,        /* how CX refuses a request: 4 or 5 */
	1,        /* the toggle starts afresh whenever the computer clears a halt */
	0,        /* the end of a transfer comes as an interrupt */
	1,        /* 0x3c, which nobody describes */
	1,        /* transfers from the computer start only when their packet is there; 0: before, and longer than a packet */
	0x3b1,    /* how such a one is stopped while it waits: see give_up() */
	0,        /* the DMA hangs: 1 = try the controller's own reset first, before USB is switched off and on */
	0x43b65,  /* how a transfer to the computer is stopped: see stop_sending() */
	0,        /* what else happens at a bus reset: the bits below, and from bit 8 on how many microseconds late */
};
enum { NEW_START = 1, MUTE = 2 }; /* USB is switched off and on at once; or after two seconds without an answer, and for longer than a computer
	waits for one */
/* If no computer finds it: as the original's disk program starts, that with what the ROM does in its place, and as the ROM, with its
 * clock */
static const struct { uint8_t mhz, half, host; } start[] = { { 96, 0, 1 }, { 96, 1, 0 }, { 48, 1, 0 } };

static volatile uint32_t epoch;      /* the computer has begun afresh: whatever is going on is void */
static volatile uint8_t configured, halted, wedged, wants_end, wants_fresh, only_full;
static volatile uint8_t usb_runs;    /* only then the controller may be touched */
static volatile uint8_t dead;        /* the DMA does not move any more */
static volatile uint8_t mute;        /* requests are not answered */
static volatile uint8_t spoilt;      /* it may still have something of a transfer that was stopped: the ROM shall not begin with that */
static volatile uint8_t medium = 1; /* a bit for each drive: it has a card */
static volatile uint32_t fresh_ms, ended, broke, interrupts, commands;
/* transfers the interrupt starts by itself: at, the place in `data`; n, bytes of the present one; last, it is a short packet */
static volatile struct { uint32_t left, chunk, at, n; uint8_t in, on, last, failed; } chain;
static uint8_t *from_at;             /* where the last transfer from the computer goes to, .. */
static uint32_t from_len, calm;      /* ..and its length; rounds of spin() in a millisecond without any interrupts */
static volatile uint32_t lost_t;     /* since when it is not configured */
static uint32_t dumps;

static uint8_t data[0x10000] __attribute__((section(".data64"), aligned(16)));
static uint8_t small[512] __attribute__((aligned(16))), told[512] __attribute__((aligned(16))), asked[8] __attribute__((aligned(8)));

static void phase(uint32_t n)
{
	uint32_t on = RMU_CTL & 0x8000;
	note(PHASE, n, on ? rd(CTL) : 0, on ? rd(LINE) : 0);
}

static void trouble(uint32_t which, uint32_t b)
{
	note(TROUBLE, which, b, rd(DMA_DONE));
	if (++dumps > 4)
		return;
	static const uint16_t at[] = { OTG, 0xc0, CTL, ADDR, FRAME, CX, WHAT, WHAT0, WHAT1, WHAT2, EMPTY_GOT, EMPTY_SENT, EP_IN, EP_OUT, EP_FIFO, FIFO_EP,
		FIFO_HOW, FIFO_COUNT, FIFO_COUNT + 4, FIFO_COUNT + 8, FIFO_COUNT + 12, DMA, DMA + 8, DMA + 12, DMA + 24, DMA + 28, DMA_ON };
	for (unsigned i = 0; i < sizeof(at) / 2; i++)
		note(VALUE, 1, 0xc0140000u + at[i], rd(at[i]));
}

static void begin(int fifo, const void *buf, uint32_t len, int in)
{
	uint32_t c = DMA + 8 + 8 * (uint32_t)fifo, mask = alone();
	ended &= ~(1u << fifo);
	broke &= ~(1u << fifo);
	if (!in) {
		from_at = (uint8_t *)buf;
		from_len = len;
	}
	if (configured) { /* else its FIFO is off: the computer has just begun afresh */
		wr(DMA_DONE, 0x20002u << fifo);
		wr(c, len << 8 | (in ? 2 : 0));
		wr(c + 4, (uint32_t)buf);
		wr(DMA_ON, 1);
		wr(c, rd(c) | 1);
	}
	together(mask);
}

static uint32_t left(int fifo) { return rd(DMA + 8 + 8 * (uint32_t)fifo) >> 8 & 0x1ffff; }

/* A transfer from the computer waits for something that will not come any more. The start bit of its channel cannot be taken away: stopped in
 * the simplest way, by writing 0 there, it goes on without a length, the next one moves four bytes, and then the DMA hangs for good. Which way
 * is better? The digits of way[ABORT], the lowest first: */
static void give_up(void)
{
	uint32_t c = DMA + 8 + 8 * FROM, t = us();
	spoilt = 1;
	for (uint32_t w = way[ABORT]; w; w >>= 4)
		switch (w & 15) {
		case 1: wr(c, 0); break;
		case 2: wr(c, rd(c) & ~1u); break;
		case 3: wr(FIFO_COUNT + 4 * FROM, TOGGLE); break; /* the same bit empties a FIFO */
		case 4: wr(TEST, rd(TEST) | 1); break;
		case 5: wr(DMA_ON, 0); break;
		case 6: wr(DMA_ON, 1); break;
		case 7: wr(OLD_DMA, rd(OLD_DMA) | 0x18); break;   /* what stops the DMA of the older form, and empties its FIFO */
		case 8: wr(FIFO_HOW, rd(FIFO_HOW) & ~0x200000u); break;
		case 9: wr(FIFO_HOW, way[FIFOS]); break;
		case 10:
			for (t = us(); rd(c) & 1 && us() - t < 200;)
				;
			break;
		case 11: wr(DMA_DONE, 0x80008); break;
		case 12:
			wr(EP_OUT, rd(EP_OUT) | TOGGLE);
			wr(EP_OUT, rd(EP_OUT) & ~(uint32_t)TOGGLE);
			break;
		case 13: wr(c, 1); break;                         /* nothing left to do for it */
		case 14:
			for (t = us(); us() - t < 50;)
				;
			break;
		}                                                  /* 15: it stays, and command() takes what comes next out of it */
}

static int waiting(void) { return rd(DMA + 8 + 8 * FROM) & 1; }

/* A line about channel 1 and its FIFOs. when: 0 = before the stop, 1 = after it. n: the place */
static void look_at(uint32_t when, uint32_t n)
{
	note(STOPS, when | n << 1, rd(DMA + 8), (rd(FIFO_COUNT) & 0x7ff) | (rd(FIFO_COUNT + 4) & 0x7ff) << 11 | (rd(CX) & 0xf00) << 14 |
		(rd(DMA_DONE) & 2) << 25);
}

/* It goes on, and nobody but this loop takes the packets: they are thrown away two by two, whenever both halves of the double FIFO are full. So
 * the DMA comes to its end as if a computer had fetched them. */
static void drain(void)
{
	uint32_t size = rd(EP_IN) & 0x7ff;
	for (uint32_t t = us(); rd(DMA + 8) & 1 && us() - t < 2000;)
		if ((rd(FIFO_COUNT) & 0x7ff) == size && (rd(FIFO_COUNT + 4) & 0x7ff) == size) {
			wr(FIFO_COUNT, TOGGLE);
			wr(FIFO_COUNT + 4, TOGGLE);
		}
}

/* A transfer to the computer: up to two packets wait in the FIFOs 0 and 1, and the DMA has more, or is just bringing it. How is it stopped?
 * The digits of way[SENDS], the lowest first: */
static void stop_sending(void)
{
	uint32_t c = DMA + 8, t, w = rd(c) & 1 ? way[SENDS] : 0x43b; /* else it is over, and only the last packets still lie there */
	for (; w; w >>= 4)
		switch (w & 15) {
		case 1: wr(c, 0); break;
		case 2: wr(c, rd(c) & ~1u); break;
		case 3: wr(FIFO_COUNT, TOGGLE); break;
		case 4: wr(FIFO_COUNT + 4, TOGGLE); break;
		case 5: wr(DMA_ON, 0); break;
		case 6: wr(DMA_ON, 1); break;
		case 7: wr(OLD_DMA, rd(OLD_DMA) | 0x18); break;
		case 8: wr(TEST, rd(TEST) | 1); break;
		case 10:
			for (t = us(); rd(c) & 1 && us() - t < 200;)
				;
			break;
		case 11: wr(DMA_DONE, 0x20002); break;
		case 12: drain(); break;
		}
}

static void stop(int fifo)
{
	if (fifo == TO) {
		stop_sending();
		return;
	}
	if (fifo == FROM && way[BY_PACKET])
		for (uint32_t t = us(); waiting() && us() - t < 200;)
			; /* its packet is there: it ends by itself */
	if (fifo == FROM && waiting()) {
		give_up();
	} else {
		wr(DMA + 8 + 8 * (uint32_t)fifo, 0);
		wr(DMA_DONE, 0x20002u << fifo);
	}
}

/* Nothing but the reset of the whole block helps now. The main loop does that. */
static void die(void)
{
	REG(0xe000e180) = 1u << 12;
	dead = spoilt = 1;
	configured = 0;
	epoch++;
}

static void dma_mask(void) { wr(DMA_MASK, way[BY_INTERRUPT] ? 0x150015 : 0x1f001f); } /* open: FIFO 0 and 2, done and failed */

/* 1 = it is over, -1 = it broke off */
static int over(int fifo)
{
	if (way[BY_INTERRUPT])
		return ended >> fifo & 1 ? 1 : broke >> fifo & 1 ? -1 : 0;
	uint32_t d = rd(DMA_DONE) >> (1 + fifo);
	if (d & 0x10000)
		return -1;
	if (d & 1)
		wr(DMA_DONE, 2u << fifo);
	return d & 1;
}

static int wait_over(int fifo, uint32_t e)
{
	int is_there = fifo == FROM && way[BY_PACKET]; /* everything, so it cannot take long */
	for (uint32_t t = ms;;) {
		int r = epoch != e ? -2 : over(fifo);
		feed();
		if (!r && ms - t < (is_there ? 100 : PATIENCE))
			continue;
		if (r == 1)
			return 0;
		if (!r && is_there) {
			trouble(2, (uint32_t)fifo);
			die();
			return -1;
		}
		if (r != -2) {
			trouble(r ? 1 : 2, (uint32_t)fifo);
			stop(fifo);
			wr(FIFO_COUNT + 4 * (uint32_t)fifo, TOGGLE);
		}
		return -1;
	}
}

/* From the computer: is there a packet? How long is it? How long is a full one? */
static uint32_t there(void) { return rd(WHAT1) >> (2 * FROM) & 3; }
static uint32_t count(void) { return rd(FIFO_COUNT + 4 * FROM) & 0x7ff; }
static uint32_t packet(void) { return rd(EP_OUT) & 0x7ff; }
static uint32_t least(uint32_t a, uint32_t b) { return a < b ? a : b; }

/* From the computer, packet by packet */
static uint32_t take(uint8_t *buf, uint32_t len, uint32_t e)
{
	for (uint32_t t = ms; len && epoch == e;) {
		feed();
		if (!there()) {
			if (ms - t < PATIENCE)
				continue;
			trouble(2, FROM);
			break;
		}
		uint32_t all = count(), n = least(all, len);
		if (n) {
			begin(FROM, buf, n, 0);
			if (wait_over(FROM, e))
				break;
		} else {
			wr(FIFO_COUNT + 4 * FROM, TOGGLE); /* an empty packet */
		}
		buf += n;
		len -= n;
		t = ms;
		if (all < packet())
			break;
	}
	return len;
}

/* Returns what did not get through. */
static uint32_t move(int fifo, uint8_t *buf, uint32_t len, int in, uint32_t e)
{
	if (!in && way[BY_PACKET])
		return take(buf, len, e);
	begin(fifo, buf, len, in);
	return wait_over(fifo, e) ? len : left(fifo);
}

/* Whatever is going on ends. Not with TEST's bit 0, which would empty the control pipe's FIFO as well, and there a request is
 * just being answered. */
static void stop_all(void)
{
	wr(MASK1, 0xf00ff);
	look_at(0, 0xff);
	stop(TO);
	look_at(1, 0xff);
	for (int f = FROM; f < 4; f++) {
		int waits = f == FROM && !way[BY_PACKET] && waiting();
		stop(f);
		if (!waits)
			wr(FIFO_COUNT + 4 * (uint32_t)f, TOGGLE);
	}
	chain.on = 0;
	halted = wedged = 0;
	epoch++;
}

static void no_endpoints(void)
{
	stop_all();
	configured = 0;
	for (uint32_t o = EP_IN; o < EP_FIFO; o += 4) {
		wr(o, TOGGLE);
		wr(o, 0);
	}
	wr(EP_FIFO, 0x33333333);
	wr(EP_FIFO2, 0x33333333);
	wr(FIFO_EP, 0x0f0f0f0f);
	wr(FIFO_HOW, 0);
}

static void endpoints(void)
{
	uint32_t size = rd(CTL) & HIGH ? 512 : 64, two = way[FIFOS] >> 24;
	no_endpoints();
	wr(EP_IN, size);
	wr(EP_OUT, size);
	wr(EP_FIFO, 0x33332330);
	wr(FIFO_EP, two ? 0x02021111 : 0x0f020f11);
	wr(FIFO_HOW, way[FIFOS]);
	wr(ADDR, rd(ADDR) | 0x80);
	configured = 1;
}

/* ---- the control pipe, all of it in the interrupt */
static const uint8_t device[18] = { 18, 1, 0, 2, 0, 0, 0, 64, 0xd6, 0x10, 0x01, 0x11, 0, 7, 1, 2, 3, 1 };
static const uint8_t qualifier[10] = { 10, 6, 0, 2, 0, 0, 0, 64, 1, 0 };
static const uint8_t config[32] = { 9, 2, 32, 0, 1, 1, 0, 0x80, 250, 9, 4, 0, 0, 2, 8, 6, 0x50, 0,
	7, 5, 0x81, 2, 0, 2, 0, 7, 5, 2, 2, 0, 2, 0 };
static const char *const names[] = { "Nocturne", "USB test", "0000000000000001" };

static uint32_t half(const uint8_t *p) { return p[0] | (uint32_t)p[1] << 8; }
static uint32_t word(const uint8_t *p) { return half(p) | half(p + 2) << 16; }
static void copy(uint8_t *to, const void *from, uint32_t n)
{
	for (const uint8_t *p = from; n; n--)
		*to++ = *p++;
}

static int describe(uint32_t kind, uint32_t n)
{
	int high = (rd(CTL) & HIGH) != 0;
	uint32_t i = 2;
	switch (kind) {
	case 1:
		copy(told, device, 18);
		return 18;
	case 6:
		copy(told, qualifier, 10);
		return 10;
	case 7:
		high = !high; /* fall through */
	case 2:
		copy(told, config, 32);
		told[1] = (uint8_t)kind;
		if (!high) {
			told[22] = told[29] = 64;
			told[23] = told[30] = 0;
		}
		return 32;
	case 3:
		if (n > 3)
			return -1;
		if (!n) {
			told[i++] = 9;
			told[i++] = 4;
		} else {
			for (const char *s = names[n - 1]; *s; s++) {
				told[i++] = (uint8_t)*s;
				told[i++] = 0;
			}
		}
		told[0] = (uint8_t)i;
		told[1] = 3;
		return (int)i;
	}
	return -1;
}

static volatile int probing;

/* Reading memory that may not be there: the fault goes on behind the instruction. */
static uint32_t probe(uint32_t at)
{
	uint32_t v = 0xdeadbeef;
	probing = 1;
	__asm__ volatile("dsb\n ldr.n %0, [%1]\n dsb" : "+l"(v) : "l"(at));
	probing = 0;
	return v;
}

static uint32_t halt_reg(uint32_t ep) { return ep == 0x81 ? EP_IN : ep == 2 ? EP_OUT : 0; }

/* What only tools/usbtest.py asks for. How many bytes of `told` answer it, -1 = nobody knows that */
static int asked_by_tool(const uint8_t *s)
{
	static uint32_t value;
	uint32_t v = half(s + 2), i = half(s + 4), n = half(s + 6);
	switch (s[0] << 8 | s[1]) {
	case 0xc050: /* memory and registers */
		if (n > 64)
			return -1;
		for (uint32_t k = 0; k < n; k += 4) {
			uint32_t w = probe((v | i << 16) + k);
			copy(told + k, &w, 4);
		}
		return (int)n;
	case 0x4056:
		value = v | i << 16;
		return 0;
	case 0x4057:
		REG(v | i << 16) = value;
		return 0;
	case 0x4059:
		if (v >= WAYS)
			return -1;
		way[v] = value;
		dma_mask();
		note(WAY, v, value, 0);
		return 0;
	case 0xc044: /* more than one packet: in one transfer, or (index 1) in one for each */
		if (n > sizeof(told))
			return -1;
		for (uint32_t k = 0; k < n; k++)
			told[k] = (uint8_t)(k * 7 + v);
		return (int)n;
	case 0x404d:
		medium = v & 3;
		return 0;
	case 0x404c:
		list->lines = 0;
		dumps = 0;
		return 0;
	case 0x4046:
		only_full = v & 1;
		fresh_ms = i;
		wants_fresh = 1;
		return 0;
	case 0x4045:
		wants_end = 1;
		return 0;
	}
	return -1;
}

/* How many bytes of `told` answer it, -1 = refused */
static int answer(const uint8_t *s)
{
	uint32_t v = half(s + 2), r = halt_reg(half(s + 4));
	switch (s[0] << 8 | s[1]) {
	case 0x8006:
		return describe(v >> 8, v & 255);
	case 0x0005:
		wr(ADDR, v & 0x7f);
		return 0;
	case 0x0009:
		if (v > 1)
			return -1;
		if (v) {
			endpoints();
		} else {
			no_endpoints();
			wr(ADDR, rd(ADDR) & 0x7f);
		}
		return 0;
	case 0x8008:
		told[0] = configured;
		return 1;
	case 0x810a:
		told[0] = 0;
		return 1;
	case 0x010b:
		if (v)
			return -1;
		endpoints();
		return 0;
	case 0x8000: case 0x8100: case 0x8200:
		told[0] = s[0] == 0x82 && r && rd(r) & STALL;
		told[1] = 0;
		return 2;
	case 0x0203:
		if (!r || v)
			return -1;
		wr(r, rd(r) | STALL);
		return 0;
	case 0x0201:
		if (!r || v)
			return -1;
		if (wedged)
			return 0;
		if (way[TOGGLES])
			wr(r, rd(r) | TOGGLE);
		wr(r, rd(r) & ~(uint32_t)(STALL | TOGGLE));
		halted &= (uint8_t)~(r == EP_IN ? 1 : 2);
		return 0;
	case 0xa1fe: /* the number of the last drive */
		told[0] = 1;
		return 1;
	case 0x21ff: /* the drive's own reset */
		stop_all();
		return 0;
	}
	return asked_by_tool(s);
}

/* Between memory and the control pipe's FIFO */
static int cx(void *buf, uint32_t len, int in)
{
	wr(DMA_DONE, 0x10001);
	wr(DMA, len << 8 | (in ? 2 : 0));
	wr(DMA + 4, (uint32_t)buf);
	wr(DMA_ON, 1);
	wr(DMA, rd(DMA) | 1);
	uint32_t t = us(), d, new = 0;
	while (!((d = rd(DMA_DONE)) & 0x10001) && !new && us() - t < 50000)
		new = rd(WHAT2) & 1 || (in && rd(WHAT0) & 0x20); /* the computer has begun afresh, or with another request */
	if (d & 1) {
		wr(DMA_DONE, 1);
		return 1;
	}
	trouble(3, d);
	wr(DMA_ON, 0); /* nothing else ends it, but it ends all others, too */
	wr(DMA_ON, 1);
	wr(DMA_DONE, 0x10001);
	if (!new && !(d & 0x10000))
		die();
	return 0;
}

static void control(void)
{
	uint32_t w = rd(WHAT0);
	if (w & 0x20)
		wr(WHAT0, 0x20);
	if (mute) {
		wr(MASK0, 0x3f);
		return;
	}
	if (!(w & 1) || !cx(asked, 8, 0))
		return;
	int r = answer(asked), n = r;
	if (n > (int)half(asked + 6))
		n = (int)half(asked + 6);
	int step = asked[1] == 0x44 && asked[4] ? 64 : (int)sizeof(told);
	for (int k = 0; k < n; k += step)
		if (!cx(told + k, (uint32_t)(n - k < step ? n - k : step), 1))
			return;
	wr(CX, rd(CX) | (n < 0 ? way[REFUSE] : 1));
	if (asked[0] != 0xc0 || asked[1] != 0x50) /* not each piece of the list that is read */
		note(SETUP, ((uint32_t)n & 0x3ff) | w << 10, word(asked), word(asked + 4));
}

/* The computer begins afresh. The controller has forgotten its address, and emptied the FIFOs, but the DMA goes on and fills them again. */
static void afresh(void)
{
	uint32_t how = way[RESETS], t = us();
	while (us() - t < how >> 8) /* a system that only looks now and then */
		;
	no_endpoints();
	wr(TEST, rd(TEST) | 1);
	wr(ADDR, 0);
	lost_t = ms;
	wr(MASK0, 0x3e);
	mute = how & MUTE;
	way[RESETS] &= ~(uint32_t)(NEW_START | MUTE); /* only this once */
	if (how & NEW_START) {
		fresh_ms = 10;
		wants_fresh = 2; /* no answer has to go out before */
	}
}

static void bus(void)
{
	static uint32_t was, t, same;
	uint32_t w = rd(WHAT2);
	wr(WHAT2, w & 7);
	if (w == was && ms - t < 3) {
		if (++same == 500)
			wr(MASK2, rd(MASK2) | (w & 6)); /* it has been noted often enough that the bus is quiet */
	} else {
		if (same)
			note(BUS, 0x8000 | was, same, t);
		same = 0;
		note(BUS, w, rd(CTL), rd(FRAME) | rd(ADDR) << 16);
	}
	was = w;
	t = ms;
	if (w & 1)
		afresh();
}

/* The next transfer of the chain: to the computer as long as a piece, from it what has come, or (way 0) also a whole piece */
static void go_on(void)
{
	uint32_t n = least(chain.left, chain.chunk - chain.at);
	int f = chain.in ? TO : FROM;
	if (!chain.in && way[BY_PACKET]) {
		if (!there()) {
			wr(MASK1, 0xf00cf); /* the interrupt comes with the packet */
			return;
		}
		wr(MASK1, 0xf00ff);
		chain.last = count() < packet();
		n = least(count(), n);
	}
	chain.n = n;
	if (n) {
		begin(f, data + chain.at, n, chain.in);
	} else {
		wr(FIFO_COUNT + 4 * FROM, TOGGLE); /* an empty packet: that is the end */
		chain.on = 0;
	}
}

static void transfers(void)
{
	uint32_t d = rd(DMA_DONE) & ~rd(DMA_MASK);
	int f = chain.in ? TO : FROM;
	wr(DMA_DONE, d);
	d >>= 1;
	if (chain.on && d >> f & 0x10001) {
		uint32_t rest = left(f);
		chain.failed = d >> f >> 16 & 1;
		chain.left -= chain.n - rest;
		chain.at += chain.n - rest;
		if (chain.at == chain.chunk)
			chain.at = 0;
		if (chain.failed || rest || chain.last || !chain.left)
			chain.on = 0;
		else
			go_on();
		return;
	}
	ended |= d & 15;
	broke |= d >> 16 & 15;
}

static void usb_interrupt(void)
{
	static uint32_t odd, t;
	uint32_t g = rd(WHAT) & ~rd(MASK), known = 0;
	interrupts++;
	if (g & 4 && rd(WHAT2) & 7) {
		bus();
		known = 1;
	}
	if (g & 1 && rd(WHAT0) & 0x21) {
		control();
		known = 1;
	}
	if (g & 8 && rd(DMA_DONE) & ~rd(DMA_MASK)) {
		transfers();
		known = 1;
	}
	if (g & 2 && rd(WHAT1) & ~rd(MASK1) & 0x30 && chain.on) { /* not while a transfer is taking that packet */
		go_on();
		known = 1;
	}
	if (known || t != ms) {
		odd = 0;
		t = ms;
	}
	if (known || ++odd < 20)
		return;
	/* Twenty in one millisecond without a reason that anybody knows: it must not go on, or nothing else happens any more. */
	note(TROUBLE, 4, g | rd(0xc0) << 16, rd(WHAT1));
	odd = 0;
	wr(LPM_WHAT, rd(LPM_WHAT));
	if (g)
		wr(MASK, rd(MASK) | g);
	else
		REG(0xe000e180) = 1u << 12;
}

/* ---- on and off */
/* The computer must not see it any more when the resets come, and they must not come in the middle of a transfer from memory. */
static void let_go(void)
{
	if (!usb_runs)
		return;
	usb_runs = 0;
	wr(LINE, rd(LINE) | 1);
	wr(DMA_ON, 0);
}

static void usb_off(void)
{
	REG(0xe000e180) = 1u << 12;
	configured = 0;
	epoch++;
	let_go();
	wait(5);
	wr(CTL, (rd(CTL) & ~(uint32_t)INTERRUPTS) | SUSPEND);
	wait(5);
	RMU_CTL &= ~0x8000u;
	wait(5);
	RMU_CTL &= ~0x10000u;
	wait(5);
}

static void set_up(int full, int silent)
{
	wr(TEST, rd(TEST) | 1);
	wr(CTL, rd(CTL) | RESET);
	for (uint32_t t = ms; rd(CTL) & RESET;)
		if (ms - t > 100) {
			trouble(5, 0);
			break;
		}
	if (way[HALF_SPEED])
		wr(CTL, rd(CTL) | HALF);
	wr(WHAT0, 0x20);
	wr(WHAT2, 0x7ff);
	wr(MASK, 0);
	wr(MASK0, 0x3e);
	wr(MASK1, 0xf00ff);
	wr(MASK2, 0x7f8);
	wr(DMA_DONE, 0x1f001f);
	dma_mask();
	wr(LPM, 0);
	wr(LPM_WHAT, 1);
	wr(0x3c, way[HOST_REG]);
	wr(OLD_DMA, rd(OLD_DMA) & 0x3ffffffe);
	wr(DMA_ON, 1);
	wr(CTL, full ? rd(CTL) | ONLY_FULL : rd(CTL) & ~(uint32_t)ONLY_FULL);
	if (!silent) {
		wr(CTL, rd(CTL) | INTERRUPTS);
		REG(0xe000e280) = 1u << 12;
		REG(0xe000e100) = 1u << 12;
	}
	dead = 0;
	lost_t = ms;
	wr(LINE, rd(LINE) & ~1u);
}

/* The order of the ROM and of the original's disk program */
static void usb_on(int full, int silent)
{
	CMU_DEVCLKEN |= 0x8001;
	RMU_CTL &= ~0x10000u;
	wait(5);
	RMU_CTL |= 0x10000;
	wait(5);
	REG(0xc0001100) = 0x3055; /* the clock of its line part */
	RMU_CTL &= ~0x8000u;
	wait(5);
	RMU_CTL |= 0x8000;
	wait(10);
	REG(0xc0040004) |= 0x7f;
	usb_runs = 1;
	wr(IDLE, 7);
	wr(CTL, rd(CTL) | ON);
	set_up(full, silent);
}

/* The DMA hangs. Does the controller's own reset help, too, if the computer's address and the endpoints are put back at once? */
static void cure(void)
{
	uint32_t address = rd(ADDR) & 0x7f, was = rd(CTL);
	set_up(only_full, 0);
	wr(ADDR, address);
	endpoints();
	note(LOOK, CTL, rd(CTL), was);
}

/* Is it a computer, or only a charger? Plugged in without answering anything: only a computer resets the player and counts
 * frames. */
static void look(void)
{
	static const uint16_t at[] = { WHAT2, CTL, OTG, WHAT0, FRAME };
	uint32_t was[5], n = 0, seen = 0;
	usb_on(1, 1);
	for (int i = 0; i < 5; i++)
		note(LOOK, at[i], was[i] = rd(at[i]), 0);
	for (uint32_t t = ms; ms - t < 2000 && seen < 5;) {
		feed();
		for (int i = 0; i < 5; i++) {
			uint32_t v = rd(at[i]);
			if (v == was[i])
				continue;
			seen += at[i] == FRAME;
			if (n++ < 60)
				note(LOOK, at[i], v, was[i]);
			was[i] = v;
		}
	}
	usb_off();
}

/* ---- a small drive: 8 MB with FAT16, and in it one file whose sectors carry their own numbers */
#define SECTORS 16384u
#define FAT     32u              /* sectors each of the two takes */
#define ROOT    (1 + 2 * FAT)
#define DATA    (ROOT + 32)
#define FILE    4096u            /* clusters of two sectors */

static void sector(uint32_t n, uint8_t *b, uint8_t unit)
{
	static const uint8_t boot[] = { 0xeb, 0x3c, 0x90, 'N', 'O', 'C', 'T', 'U', 'R', 'N', 'E', 0, 2, 2, 1, 0, 2, 0, 2, 0, 0, 0xf8, FAT, 0, 63, 0, 255, 0,
		0, 0, 0, 0, 0, SECTORS >> 8, 0, 0, 0x80, 0, 0x29, 0x78, 0x56, 0x34, 0x12, 'U', 'S', 'B', ' ', 'T', 'E', 'S', 'T', ' ', ' ', ' ', 'F', 'A', 'T', '1', '6', ' ', ' ', ' ' };
	static const uint8_t entries[] = "USB TEST   \x08\0\0\0\0\0\0\0\0\0\0\0\0\x9d\x5b\0\0\0\0\0\0" "NUMBERS BIN\x01\0\0\0\0\0\0\0\0\0\0\0\0\x9d\x5b\x02\0";
	uint32_t *w = (uint32_t *)b;
	for (int i = 0; i < 128; i++)
		w[i] = 0;
	if (n == 0) {
		copy(b, boot, sizeof(boot));
		b[39] += unit;
		b[510] = 0x55;
		b[511] = 0xaa;
	} else if (n < ROOT) {
		uint32_t c = (n - 1) % FAT * 256;
		for (int i = 0; i < 256; i++, c++) {
			uint32_t v = c == 0 ? 0xfff8 : c == 1 || c == FILE + 1 ? 0xffff : c <= FILE ? c + 1 : 0;
			b[2 * i] = (uint8_t)v;
			b[2 * i + 1] = (uint8_t)(v >> 8);
		}
	} else if (n == ROOT) {
		copy(b, entries, 60);
		w[15] = FILE * 1024;
	} else if (n >= DATA) {
		for (uint32_t i = 0; i < 128; i++)
			w[i] = n * 0x9e3779b1u ^ i * 0x01000193u;
	}
}

/* ---- commands */
static struct {
	uint32_t sign, tag, want;
	uint8_t flags, unit, length, c[16];
} cbw;
static uint32_t csw[4] __attribute__((aligned(16)));
static uint8_t sense[2][2];

static uint32_t big(const uint8_t *p) { return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3]; }

/* Until the computer has fetched everything that lies in the FIFO */
static int drained(uint32_t e)
{
	for (uint32_t t = ms; !(rd(CX) >> 8 & 1); feed())
		if (epoch != e || ms - t > PATIENCE) {
			if (epoch == e)
				trouble(6, 0);
			return 0;
		}
	return epoch == e;
}

static void pause(int32_t n) /* so many cycles, less than a millisecond */
{
	for (uint32_t t = ms, was = SYST_CVR, now; n > 0 && ms - t < 2; n -= (int32_t)(was >= now ? was - now : was + SYST_RVR + 1 - now), was = now)
		now = SYST_CVR;
}

/* 0xf6: a transfer to the computer, which must not fetch anything meanwhile, is stopped at c[3] places: the first c[4..5] cycles after its
 * start, each c[6..7] later than the one before. c[1]: 1 = the registers are looked at before that, too. Returns after how many of them the
 * channel was still at work, or a FIFO not empty. */
static uint32_t places(const uint8_t *c, uint32_t e)
{
	uint32_t at = (uint32_t)c[4] << 8 | c[5], step = (uint32_t)c[6] << 8 | c[7], bad = 0;
	REG(0xe000e180) = 1u << 12; /* nothing gets in between */
	for (uint32_t n = 0; n < c[3] && epoch == e; n++) {
		begin(TO, data, 16384, 1);
		pause((int32_t)(at + n * step));
		if (c[1])
			look_at(0, n);
		stop(TO);
		look_at(1, n);
		bad += rd(DMA + 8) & 1 || (rd(CX) & 0x300) != 0x300;
		feed();
	}
	REG(0xe000e100) = 1u << 12;
	return bad;
}

/* Returns when it has gone out, or after a second. */
static void send_empty(uint32_t e)
{
	if (!drained(e))
		return;
	wr(WHAT2, 0x20);
	wr(EMPTY_SENT, 0xff);
	wr(EP_IN, rd(EP_IN) | EMPTY);
	for (uint32_t t = ms; !(rd(WHAT2) & 0x20) && ms - t < 1000 && epoch == e;)
		feed();
	note(LOOK, WHAT2, rd(WHAT2), 0);
	note(LOOK, EMPTY_SENT, rd(EMPTY_SENT), 0);
	note(LOOK, EP_IN, rd(EP_IN), 0);
	if (epoch == e)
		wr(EP_IN, rd(EP_IN) & ~(uint32_t)EMPTY);
}

static void halt(uint32_t e, int until_cleared)
{
	if (!drained(e))
		return;
	halted |= 1;
	wr(EP_IN, rd(EP_IN) | STALL);
	for (uint32_t t = ms; until_cleared && halted & 1 && epoch == e; feed())
		if (ms - t > PATIENCE) {
			trouble(7, 0);
			return;
		}
}

/* What becomes of a packet that was put in while the endpoint is halted: every change until 5 ms after it has gone, at most for 100 ms.
 * Bits 8 to 11: FIFOs that are empty; 16 to 19: FIFOs that can take something; 27: halted, 28: toggle */
static void watch(uint32_t e)
{
	uint32_t was = 0, n = 0, here = ms;
	for (uint32_t t = ms; ms - t < 100 && ms - here < 5 && epoch == e && n < 30; feed()) {
		uint32_t v = (rd(CX) & 0xf00) | (rd(WHAT1) & 0xf0000) | (rd(EP_IN) & 0x1800) << 16;
		if (v != was) {
			note(LOOK, CX, v, was);
			n++;
		}
		if (!(v & 0x100) || v >> 27 & 1)
			here = ms;
		was = v;
	}
}

static void fill(uint32_t seed)
{
	uint32_t *w = (uint32_t *)data;
	for (uint32_t i = 0; i < sizeof(data) / 4; i++)
		w[i] = (i + seed) * 0x9e3779b1u;
}

/* Words of `data` that are not as fill() makes them. The first ones go into the list. */
static uint32_t wrong(uint32_t seed, uint32_t bytes)
{
	const uint32_t *w = (const uint32_t *)data;
	uint32_t n = 0;
	for (uint32_t i = 0; i < bytes / 4; i++)
		if (w[i] != (i + seed) * 0x9e3779b1u && !n++)
			note(WRONG, i * 4, w[i], (i + seed) * 0x9e3779b1u);
	return n;
}

/* Rounds until the chain has ended or begun (on: as it is now), at most for so many milliseconds. How many there are in a millisecond
 * tells how much time the interrupts leave. */
static uint32_t spin(int on, uint32_t most)
{
	uint32_t n = 0;
	for (uint32_t t = ms; chain.on == on && ms - t < most; n++)
		feed();
	return n;
}

/* 0xf0 and 0xf1. c[1]: 1 = the interrupt goes on by itself; 2 = every piece from the computer is checked, else only the last. c[2]: a
 * piece, as a power of two; all of them have the same contents, which begin with c[4..7]. c[3]: ms before each piece. */
static uint32_t stream(int fifo, uint32_t len, int in, const uint8_t *c, uint32_t e, uint32_t *bad)
{
	uint32_t moved = 0, chunk = 1u << least(c[2], 16), seed = big(c + 4), t0;
	if (in)
		fill(seed);
	t0 = us();
	if (c[1] & 1 && way[BY_INTERRUPT] && len) {
		uint32_t mask = alone(), n = interrupts, rounds;
		if (epoch == e) {
			chain.left = len;
			chain.chunk = chunk;
			chain.at = chain.last = chain.failed = 0;
			chain.in = (uint8_t)in;
			chain.on = 1;
			go_on();
		}
		together(mask);
		rounds = spin(1, PATIENCE + len / 1000);
		n = interrupts - n;
		moved = len - chain.left;
		t0 = us() - t0;
		if (t0 > 2000)
			note(FREE, rounds * 10 / (t0 / 100) * 100 / calm, n, t0);
		t0 = us() - t0;
		if (epoch == e && (chain.on || chain.failed)) {
			trouble(8, moved);
			mask = alone();
			chain.on = 0;
			wr(MASK1, 0xf00ff);
			stop(fifo);
			wr(FIFO_COUNT + 4 * (uint32_t)fifo, TOGGLE);
			together(mask);
		}
	} else {
		while (moved < len && epoch == e) {
			uint32_t n = least(len - moved, chunk);
			if (c[3])
				wait(c[3]);
			uint32_t rest = move(fifo, data, n, in, e);
			moved += n - rest;
			if (rest)
				break;
			if (c[1] & 2 && !in)
				*bad += wrong(seed, n);
		}
	}
	note(STREAM, c[2] | (uint32_t)c[1] << 8, us() - t0, moved);
	if (!in)
		*bad += wrong(seed, least(moved, chunk));
	return moved;
}

/* Sends what there is, or what was asked for if that is less. */
static int32_t reply(const void *from, uint32_t n, uint32_t e)
{
	copy(small, from, n);
	n = least(n, cbw.want);
	return (int32_t)(n - (n ? move(TO, small, n, 1, e) : 0));
}

static int32_t refuse(uint8_t key, uint8_t why)
{
	sense[cbw.unit & 1][0] = key;
	sense[cbw.unit & 1][1] = why;
	return -1;
}

static int32_t read_sectors(uint32_t at, uint32_t n, uint32_t e)
{
	uint32_t done = 0;
	if (at >= SECTORS || n > SECTORS - at || cbw.want < n * 512)
		return refuse(5, 0x21);
	while (n) {
		uint32_t k = least(n, 64);
		for (uint32_t i = 0; i < k; i++)
			sector(at + i, data + i * 512, cbw.unit);
		uint32_t rest = move(TO, data, k * 512, 1, e);
		done += k * 512 - rest;
		if (rest)
			break;
		at += k;
		n -= k;
	}
	return (int32_t)done;
}

/* Is a card in this drive, as the tool has said? The first command behind a new one is refused, so that the computer hears of it */
static int card_in(void)
{
	static uint8_t known = 1;
	uint8_t me = (uint8_t)(1 << cbw.unit);
	if ((medium ^ known) & me) {
		known ^= me;
		if (known & me) {
			refuse(6, 0x28);
			return 0;
		}
	}
	if (!(medium & me))
		refuse(2, 0x3a);
	return medium & me;
}

/* What kind of drive it is, and how large */
static int32_t about_drive(const uint8_t *c, uint32_t e)
{
	switch (c[0]) {
	case 0x12: {
		static const char b[37] = "\0\x80\x02\x02\x1f\0\0\0Nocturne" "USB test        " "0.7 ";
		return c[1] & 1 ? refuse(5, 0x24) : reply(b, 36, e);
	}
	case 0x1a: {
		static const uint8_t b[4] = { 3, 0, 0x80, 0 };
		return reply(b, 4, e);
	}
	case 0x5a: {
		static const uint8_t b[8] = { 0, 6, 0, 0x80 };
		return reply(b, 8, e);
	}
	case 0x23: {
		static const uint8_t b[12] = { 0, 0, 0, 8, 0, 0, SECTORS >> 8, 0, 2, 0, 2, 0 };
		return reply(b, 12, e);
	}
	default: {
		static const uint8_t b[8] = { 0, 0, (SECTORS - 1) >> 8, 0xff, 0, 0, 2, 0 };
		return reply(b, 8, e);
	}
	}
}

/* What only tools/usbtest.py orders */
static int32_t ordered_by_tool(const uint8_t *c, uint32_t e, uint32_t *bad)
{
	uint32_t want = cbw.want, done;
	switch (c[0]) {
	case 0xf0:
		return (int32_t)stream(TO, want, 1, c, e, bad);
	case 0xf1:
		return (int32_t)stream(FROM, want, 0, c, e, bad);
	/* Gives only c[4..7] bytes of what is asked for. c[1]: 1 = then it halts, 2 = and has the status ready (c[3] ms later) before
	 * that is cleared, 4 = an empty packet at the end */
	case 0xf2:
		fill(0);
		done = least(big(c + 4), sizeof(data));
		if (done)
			done -= move(TO, data, done, 1, e);
		if (c[1] & 4)
			send_empty(e);
		if (c[1] & 1)
			halt(e, !(c[1] & 2));
		if (c[3])
			wait(c[3]);
		return (int32_t)done;
	case 0xf3: /* one transfer that could take more than comes: does a short packet end it? */
		done = least(big(c + 4), sizeof(data));
		return (int32_t)(done - move(FROM, data, done, 0, e));
	case 0xf4: /* memory as it is, without a copy: does the DMA reach it? */
	case 0xf5:
		if (!want || want > 0x1ffff || move(c[0] == 0xf4 ? TO : FROM, (uint8_t *)big(c + 4), want, c[0] == 0xf4, e))
			return refuse(4, 0x44);
		return (int32_t)want;
	case 0xf6:
		*bad = places(c, e);
		return 0;
	}
	return refuse(5, 0x20);
}

/* The computer's command in cbw. Returns the bytes that went through; -1 = refused */
static int32_t carry_out(uint32_t e, uint32_t *bad)
{
	const uint8_t *c = cbw.c;
	uint8_t *s = sense[cbw.unit & 1];
	if (c[0] != 0x03 && c[0] != 0x12 && c[0] < 0xc0 && !card_in())
		return -1;
	switch (c[0]) {
	case 0x00: case 0x1b: case 0x1e: case 0x2f: case 0x35:
		return 0;
	case 0x03: {
		static uint8_t b[18] = { 0x70, 0, 0, 0, 0, 0, 0, 10 };
		b[2] = s[0];
		b[12] = s[1];
		s[0] = s[1] = 0;
		return reply(b, 18, e);
	}
	case 0x12: case 0x1a: case 0x5a: case 0x23: case 0x25:
		return about_drive(c, e);
	case 0x28:
		return read_sectors(big(c + 2), (uint32_t)c[7] << 8 | c[8], e);
	case 0x2a:
		return refuse(7, 0x27);
	/* the original's own two: who is there, and to USB recovery */
	case 0xcc:
		return reply("ACTIONSUSBD", 11, e);
	case 0xcb:
		if (c[1] != 0x21)
			break;
		wants_end = 1;
		return reply("\xff\0", 2, e);
	}
	return ordered_by_tool(c, e, bad);
}

static void run(uint32_t e)
{
	static const uint8_t away[16] = { 0, 0, 15 };
	uint32_t t = us(), bad = 0, no;
	const uint8_t *c = cbw.c;
	int loud = list->lines < 600 || c[0] >= 0xf0 || cbw.want > 65536;
	if (loud)
		note(COMMAND, c[0] | (uint32_t)c[1] << 8, big(c + (c[0] >= 0xf0 ? 4 : 2)), cbw.want | (uint32_t)cbw.unit << 28);
	int32_t r = carry_out(e, &bad);
	uint32_t done = r < 0 ? 0 : (uint32_t)r;
	if (r < 0 && cbw.want && cbw.flags & 0x80)
		halt(e, 1);
	else if (r < 0 && cbw.want)
		stream(FROM, cbw.want, 0, away, e, &no); /* taken, and thrown away */
	csw[0] = 0x53425355;
	csw[1] = cbw.tag;
	csw[2] = cbw.want - done;
	csw[3] = r < 0 || bad;
	if (epoch == e)
		move(TO, (uint8_t *)csw, 13, 1, e);
	if (c[0] == 0xf2 && c[1] & 2)
		watch(e);
	if (loud || epoch != e)
		note(RESULT, (r < 0) | (epoch != e) << 1 | (bad != 0) << 2, done, us() - t);
}

/* 1 = there is a new command in cbw */
static int command(uint32_t *e)
{
	static uint32_t mine, t; /* a transfer waits for the next command; since when something is there that does not end it */
	uint32_t w = rd(WHAT1), n, at = 0;
	if (*e != epoch) {
		*e = epoch;
		mine = 0;
	}
	if (way[ARMED] || mine || waiting()) { /* waiting: one that give_up() has left. The command is its last packet. */
		if (!mine) {
			if (!waiting())
				begin(FROM, small, sizeof(small), 0);
			mine = 1;
			t = ms;
		}
		int r = over(FROM);
		if (!r) {
			if (!there())
				t = ms;
			if (ms - t < 200)
				return 0;
			trouble(9, left(FROM)); /* it is there, but the transfer does not end */
			way[ARMED] = 0;
		}
		mine = 0;
		n = from_len - left(FROM);
		if (r < 0)
			trouble(1, FROM);
		if (r <= 0)
			stop(FROM);
		if (n)
			at = (n - 1) / packet() * packet();
		n -= at;
		copy((uint8_t *)&cbw, from_at + at, 31);
	} else {
		if (!there())
			return 0;
		n = count();
		if (n && take(small, n, *e))
			return 0;
		copy((uint8_t *)&cbw, small, 31);
	}
	if (*e != epoch)
		return 0;
	if (!n) { /* an empty packet: nothing at all */
		note(LOOK, WHAT1, rd(WHAT1), w);
		note(LOOK, WHAT2, rd(WHAT2), rd(EMPTY_GOT));
		wr(FIFO_COUNT + 4 * FROM, TOGGLE);
		return 0;
	}
	if (n == 31 && cbw.sign == 0x43425355 && cbw.unit < 2 && cbw.length && cbw.length <= 16)
		return 1;
	/* nonsense: only the drive's own reset ends that */
	note(TROUBLE, 10, n, cbw.sign);
	wedged = 1;
	wr(EP_IN, rd(EP_IN) | STALL);
	wr(EP_OUT, rd(EP_OUT) | STALL);
	return 0;
}

/* ---- the way out */
int usb_powered(void) { return (REG(0xc0010028) & 1u << 30) || (REG(0xc0010040) & 0x3ff) > 512; }

static void __attribute__((noreturn)) restart(uint32_t mark)
{
	__asm__ volatile("cpsid i");
	MARK = mark;
	let_go();
	RMU_CTL &= ~0x18000u;
	__asm__ volatile("dsb");
	WD_CTL = (WD_CTL & ~0x2eu) | 0x11; /* the shortest time, as in power.c */
	for (;;)
		;
}

/* recovery.c calls it when the cable is out or no computer has answered: into the player's own system. */
void power_restart(void) { restart(0); }

static void __attribute__((noreturn)) finish(uint32_t why)
{
	note(END, why, interrupts, commands);
	usb_off();
	if (spoilt || !recovery_known())
		restart(STAY); /* USB recovery, too, but after a complete restart */
	MARK = 0;
	recovery_start();
}

__attribute__((used)) static void fault(uint32_t *f)
{
	uint32_t why;
	__asm__("mrs %0, ipsr" : "=r"(why));
	if (probing) {
		f[6] += 2;
		REG(0xe000ed28) = 0xffffffff;
		REG(0xe000ed2c) = 0xffffffff;
		return;
	}
	note(FAULT, why, f[6], f[5]);
	note(FAULT, 0x100, REG(0xe000ed28), REG(0xe000ed38));
	restart(STAY);
}
__attribute__((naked)) static void fault_entry(void) { __asm__("mov r0, sp\n push {r4, lr}\n bl fault\n pop {r4, pc}"); }

__attribute__((used)) static void tick(uint32_t *f)
{
	ms++;
	if (ms - fed < STUCK && ms < LIMIT + 5000)
		return;
	note(FAULT, 0x200, f[6], f[5]);
	note(FAULT, 0x201, f[7], rd(WHAT));
	restart(STAY);
}
__attribute__((naked)) static void tick_entry(void) { __asm__("mov r0, sp\n push {r4, lr}\n bl tick\n pop {r4, pc}"); }

/* ---- the start */
static void state(void)
{
	static const uint32_t at[] = { 0xc0000000, 0xc0000110, 0xc0000114, 0xc0001000, 0xc0001004, 0xc0001008, 0xc0001010, 0xc0001100, 0xc0010000, 0xc0010004, 0xc001000c,
		0xc0010018, 0xc0010028, 0xc001003c, 0xc0010040, 0xc003001c, 0xc0040000, 0xc0040004, 0xc0040010, 0xc0040014, 0xc0040018, 0xc004001c };
	for (unsigned i = 0; i < sizeof(at) / 4; i++)
		note(VALUE, 0, at[i], REG(at[i]));
}

static void block(void)
{
	for (uint32_t o = 0; o < 0x340; o += 4) {
		uint32_t v = o == 0x1d0 || (o >= 0x200 && o < 0x300) ? 0 : rd(o); /* 0x1d0 takes something out of a FIFO */
		if (v)
			note(VALUE, 1, 0xc0140000u + o, v);
	}
}

static void begin_with(uint32_t n)
{
	speed(start[n].mhz);
	way[HALF_SPEED] = start[n].half;
	way[HOST_REG] = start[n].host;
	phase(2 + n);
	usb_on(0, 0);
}

/* The clock of the processor, interrupts, and how much it gets done when nothing disturbs it */
static void get_ready(void)
{
	if ((REG(0xc0010000) & 31) < 0x18) /* the core's supply for the faster clock: the original's boot program and disk program set it */
		REG(0xc0010000) = (REG(0xc0010000) & ~31u) | 0x18;
	for (volatile int i = 0; i < 5000; i++)
		;
	speed(96);
	SYST_CSR = 7;
	__asm__ volatile("cpsie i");
	wait(5);
	calm = spin(0, 10) / 10;
	state();
	phase(1);
	look();
	wait(300);
}

/* The computer has asked for it, or the controller does nothing any more. If that happens again and again, tools/usbtest.py loads all of this anew */
static void off_and_on(uint32_t was_dead, uint32_t deaths)
{
	if (was_dead && deaths > 3) {
		note(END, 5, interrupts, commands);
		restart(STAY);
	}
	if (!was_dead && wants_fresh == 1)
		wait(20); /* the answer goes out */
	wants_fresh = mute = 0;
	usb_off();
	wait(was_dead ? 200 : fresh_ms);
	phase(9 + was_dead);
	usb_on(only_full, 0);
}

static void __attribute__((noreturn)) work(void)
{
	uint32_t e = 0, quiet = 0, seen = 0, ever = 0, n = 0, out = 0, cable = 0, deaths = 0, cured = 0;
	get_ready();
	begin_with(0);
	for (;;) {
		feed();
		if (configured && !seen) {
			seen = ever = 1;
			deaths = 0;
			phase(8);
			block();
		}
		if (configured && command(&e)) {
			commands++;
			quiet = ms;
			run(e);
		}
		if (mute && ms - lost_t > 2000) {
			fresh_ms = 5500;
			wants_fresh = 1;
		}
		if (dead && way[CURE] && !cured) {
			cured = 1;
			phase(11);
			cure();
		} else if (dead || wants_fresh) {
			deaths += dead;
			seen = cured = 0;
			off_and_on(dead, deaths);
		}
		if (!configured) {
			quiet = ms;
			if ((int32_t)(ms - lost_t) > NOBODY) { /* a reset in between may make it negative */
				if (ever || ++n == sizeof(start) / sizeof(start[0]))
					finish(2);
				usb_off();
				begin_with(n);
			}
		}
		if (wants_end) {
			drained(epoch); /* the computer has the answer */
			finish(0);
		}
		if (ms > LIMIT)
			finish(1);
		if (ms - quiet > QUIET)
			finish(3);
		if (usb_powered()) {
			cable = 1;
			out = ms;
		} else if (cable && ms - out > 1000) {
			finish(4);
		}
	}
}

static uint32_t table[64] __attribute__((aligned(256)));

/* From the ROM or the maker's loader, both of which start a program from inside their own USB interrupt. */
__attribute__((used, noreturn)) static void prepare(uint32_t inside)
{
	extern uint32_t stack_top[];
	uint32_t was = WD_CTL, active = REG(0xe000e300);
	wdt_arm();
	MARK = STAY;
	SYST_CSR = 0;
	ICSR = 1u << 25;
	for (uint32_t i = 0; i < 2; i++) {
		REG(0xe000e180 + 4 * i) = ~0u;
		REG(0xe000e280 + 4 * i) = ~0u;
	}
	for (int i = 0; i < 64; i++)
		table[i] = (uint32_t)fault_entry;
	table[15] = (uint32_t)tick_entry;
	table[16 + 12] = (uint32_t)usb_interrupt;
	REG(0xe000ed08) = (uint32_t)table;
	REG(0xe000ed20) &= 0x00ffffff;                       /* the timer before.. */
	REG(0xe000e40c) = (REG(0xe000e40c) & ~0xffu) | 0x40; /* ..USB */
	__asm__ volatile("dsb\n isb");
	list->magic = LIST_MAGIC;
	list->lines = 0;
	list->head = HEAD;
	list->tail = TAIL;
	SYST_RVR = 95999;
	SYST_CVR = 0;
	SYST_CSR = 5;
	note(PHASE, 0, inside, active);
	note(VALUE, 0, 0xe000ed24, REG(0xe000ed24));
	note(VALUE, 0, 0xc003001c, was);
	state();
	block();
	rom_clock = REG(0xc0001000);
	clock_start(); /* USB is off now */
	if (!inside)
		work();
	REG(0xe000ed14) |= 1; /* out of the interrupt, also if there is another one below it */
	volatile uint32_t *f = (volatile uint32_t *)((uint32_t)stack_top - 32);
	for (int i = 0; i < 6; i++)
		f[i] = 0;
	f[6] = (uint32_t)work & ~1u;
	f[7] = 1u << 24;
	__asm__ volatile("dsb\n msr msp, %0\n bx %1" : : "r"(f), "r"(0xfffffff9u) : "memory"); /* it reads f[] */
	__builtin_unreachable();
}

__asm__(
	".section .entry, \"ax\", %progbits\n .syntax unified\n .thumb\n .global usbtest\n .thumb_func\n .type usbtest, %function\n"
	"usbtest:\n"
	"	cpsid i\n"
	"	movs r1, #0\n"
	"	msr control, r1\n"
	"	isb\n"
	"	msr basepri, r1\n"
	"	ldr r0, =stack_top\n"
	"	mov sp, r0\n"
	"	ldr r2, =clear_from\n"
	"	ldr r3, =clear_to\n"
	"0:	cmp r2, r3\n"
	"	it lo\n"
	"	strlo r1, [r2], #4\n"
	"	blo 0b\n"
	"	mrs r0, ipsr\n"
	"	b prepare\n"
	"	.ltorg\n .previous\n");
