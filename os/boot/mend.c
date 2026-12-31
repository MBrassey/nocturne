/* Reads single pages of the built-in storage when the maker's own driver does not start any more: tools/mend.py, docs/dev/mend.md.
 * Loaded into the place of that driver once it has switched the storage chips on, and called with a time limit (watch.c).
 *
 * It knows nothing of the tables in there: the computer says which pages it wants, and decides everything. Here is only how the
 * chips are asked. That is done in the order in which the maker's driver does it, but every wait has an end, and the answer says which
 * one it was. */
#include "hw.h"

#define FLASH(o) REG(0xc0150000 + (o)) /* the controller of the storage chips */
#define CTL      FLASH(0x00) /* bits 3-6: one for each chip; 8: whole kilobytes come and go. Off for single bytes */
#define STATE    FLASH(0x04) /* bit 31: busy; 1, 3: the chip is ready; 4: a byte has gone; 8-11: under 5 if the page is empty; 16-21: see LOST */
#define MODE     FLASH(0x08) /* bits 4-6: 2 with a page, 0 with something else */
#define BYTES    FLASH(0x0c)
#define BYTE     FLASH(0x10)
#define COLUMN   FLASH(0x14) /* where in the page: in the lower half for the data, in the upper one for what corrects them */
#define ROW      FLASH(0x18) /* the page, counted through all blocks of a chip */
#define FIRST    FLASH(0x20) /* what the chip is told, .. */
#define SECOND   FLASH(0x28)
#define HOW(it)  (*(&(it) + 1)) /* ..and what the controller sends and waits for with that */
#define GO       FLASH(0x38) /* bit 0: go; 1: something goes to the chip; 8-11: kilobytes less one */
#define FIXED    ((volatile uint8_t *)0xc015003c) /* how many bits of each kilobyte were wrong */
#define BESIDE   (&FLASH(0x4c)) /* the eight bytes that a page has beside its data: what it is */
#define DMA      (&REG(0xc0070400)) /* 0 how, 1 go, 2 from, 4 to, 6 bytes */
#define CLOCK    REG(0xc0001010) /* of the controller. bits 9:8: 0 = crystal, 2 = PLL; bits 1:0: divided by 1, 2, 4 or 8 */
#define CRYSTAL  0x10u

enum {
	KB = 1024, LEAST = 2, MOST = 16, /* kilobytes at a time: the eight bytes come with the first two */
	PER_PAGE = MOST * KB,
	MENDS = 74, /* so many bytes behind the data belong to each of them, to correct it. The first four are of those eight */
	LOST = 63, /* in the place of how many bits were wrong: more than can be corrected */
	LEVELS = 7, /* so many more tries, each with other levels in the chip */
	LONG = 1000000, /* turns of a wait: a fifth of a second at least. The longest that a chip needs is a tenth of that */
	SOON = 20000,
};
enum { LOOK = 1 };
enum { NOTHING, BUSY, NOT_READY, NO_BYTE, NO_END, NO_ORDER }; /* why it has given up: tools/mend.py has the words */
enum { GOOD, EMPTY, BROKEN };

extern const volatile struct {
	uint32_t what, chip, row, step, count; /* so many pages, from this one on, each so much further */
	uint32_t data;                         /* and so many kilobytes of each, from its beginning */
	uint8_t wire[4];                       /* the pad that selects each chip */
} order;
struct seen { uint8_t state, tries, fixed, none; uint32_t beside[2]; };
extern struct { char name[4]; uint32_t why, done, row; uint8_t pages[32 * KB - 16]; } answer;
extern uint32_t page[PER_PAGE / 4];

static const uint8_t wires[] = { 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 16 }; /* the display uses most of them, too */
static uint32_t was[sizeof(wires) + 1], ctl;

static void until(volatile uint32_t *r, uint32_t mask, uint32_t value, uint32_t why)
{
	for (uint32_t n = LONG; n && !answer.why; n--)
		if ((*r & mask) == value)
			return;
	if (!answer.why)
		answer.why = why;
}

static void idle(void)
{
	until(&STATE, 1u << 31, 0, BUSY);
}

/* The first sign may have come and gone before anybody looked, so after a while the second one counts, too. */
static void ready(void)
{
	idle();
	for (uint32_t n = 0; n < LONG && !answer.why; n++) {
		uint32_t s = STATE;
		if (s & 2 || (n > SOON && s & 8))
			return;
	}
	if (!answer.why)
		answer.why = NOT_READY;
}

static volatile uint32_t *pad(unsigned i)
{
	return &PAD_CFG(i < sizeof(wires) ? wires[i] : order.wire[order.chip]);
}

/* The maker's driver takes a faster clock at the end of its start, as fast as the chips allow. Not here: it takes this one, too, when it tries a page
 * once more. It finds its own again as soon as it is started again. */
static void take(void)
{
	idle();
	CLOCK = CRYSTAL;
	for (unsigned i = 0; i <= sizeof(wires); i++) {
		was[i] = *pad(i);
		*pad(i) = (was[i] & ~0x1fu) | 1 | (i == sizeof(wires) - 1 ? 0x100 : 0);
	}
	ctl = CTL;
	CTL = (ctl & ~0x78u) | 8u << order.chip;
}

static void give_back(void)
{
	CTL = ctl;
	for (unsigned i = 0; i <= sizeof(wires); i++)
		*pad(i) = was[i];
}

static void feature(uint32_t which, uint32_t value)
{
	uint32_t go = GO;
	GO = go & ~0x1fu;
	CTL &= ~0x100u;
	MODE &= ~0x70u;
	ROW = which;
	BYTES = 4;
	FIRST = 0xef;
	HOW(FIRST) = 0x6b;
	GO |= 3;
	until(&STATE, 0x10, 0x10, NO_BYTE);
	BYTE = value;
	ready();
	CTL |= 0x100;
	BYTES = 0x400;
	GO = go;
}

/* Another level for telling ones from zeros. 0: as it is after switching on. The chip keeps it, whoever asks next. */
static void level(uint32_t n)
{
	if (n == 0 || n == 4)
		feature(0x93, n / 4);
	feature(0x89, n & 3);
}

/* The chip gets a page ready, .. */
static void turn(uint32_t row)
{
	idle();
	MODE = (MODE & ~0x70u) | 0x20;
	ROW = row;
	COLUMN = 0;
	FIRST = 0x3000;
	HOW(FIRST) = 0x626c;
	GO &= ~2u;
	GO |= 1;
	ready();
}

/* ..and some kilobytes of it come. Returns the state after that. */
static uint32_t fetch(uint32_t first, uint32_t size)
{
	GO &= ~0xf03u;
	GO |= (size - 1) << 8;
	COLUMN = (PER_PAGE + first * MENDS) << 16 | first * KB;
	SECOND = 0xe005e005;
	HOW(SECOND) = 0x71746164;
	GO |= 1;
	DMA[0] = 0x98;
	DMA[2] = (uint32_t)&BYTE;
	DMA[4] = (uint32_t)page + first * KB;
	DMA[6] = size * KB;
	DMA[1] = 1;
	idle();
	until(&DMA[1], 1, 0, NO_END);
	return STATE;
}

/* What the chip cannot tell for sure it gets asked again, each kilobyte by itself: that is how the maker's driver does it. */
static void look(uint32_t row, struct seen *p)
{
	uint32_t n = 0, bad = 0, size = order.data > LEAST ? order.data : LEAST;
	turn(row);
	uint32_t s = fetch(0, size);
	p->state = (s >> 8 & 15) < 5 ? EMPTY : GOOD;
	p->fixed = p->none = 0;
	p->beside[0] = BESIDE[0];
	p->beside[1] = BESIDE[1];
	for (uint32_t i = 0; i < size; i++)
		if (FIXED[i] == LOST)
			bad |= 1u << i;
		else if (FIXED[i] > p->fixed)
			p->fixed = FIXED[i];
	if (p->state == EMPTY || (s >> 16 & 63) != LOST)
		bad = 0;
	while (bad && n < LEVELS && !answer.why) {
		level(++n);
		turn(row);
		for (uint32_t i = 0; i < size; i++) {
			if (!(bad >> i & 1) || (fetch(i, 1) >> 16 & 63) == LOST)
				continue;
			bad &= ~(1u << i);
			if (i < LEAST)
				p->beside[i] = BESIDE[0];
			if (FIXED[0] > p->fixed)
				p->fixed = FIXED[0];
		}
	}
	if (bad)
		p->state = BROKEN;
	p->tries = (uint8_t)n;
	if (n)
		level(0);
}

__attribute__((section(".entry"), used)) const void *mend(void)
{
	static struct { const void *at; uint32_t size; } result;
	uint32_t at = 0, one = sizeof(struct seen) + order.data * KB;
	*(uint32_t *)(void *)answer.name = 0x444e454d; /* "MEND" */
	answer.why = answer.done = 0;
	answer.row = order.row;
	if (order.what != LOOK || order.chip > 3 || order.data > MOST) {
		answer.why = NO_ORDER;
	} else {
		take();
		level(0); /* whoever was here before may have been ended in the middle of it */
		for (uint32_t i = 0; i < order.count && at + one <= sizeof(answer.pages); i++) {
			answer.row = order.row + i * order.step;
			look(answer.row, (struct seen *)(void *)(answer.pages + at));
			if (answer.why)
				break;
			for (uint32_t k = sizeof(struct seen); k < one; k += 4)
				*(uint32_t *)(void *)(answer.pages + at + k) = page[k / 4 - sizeof(struct seen) / 4];
			at += one;
			answer.done++;
		}
		give_back();
	}
	result.at = &answer;
	result.size = 16 + at;
	return &result;
}
