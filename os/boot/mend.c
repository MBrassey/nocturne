/* Reads single pages of the built-in storage when the maker's own driver does not start any more: tools/mend.py, docs/dev/mend.md.
 * Loaded into the place of that driver once it has switched the storage chips on, and called with a time limit (watch.c).
 *
 * The computer says which pages it wants, and decides everything. Here is only how the chips are asked. That is done in the order in which
 * the maker's driver does it, but every wait has an end, and the answer says which one it was.
 *
 * mend.bin can do nothing but read. With WRITES (mend_write.bin) it also writes a page, empties a block, or copies pages of songs into another one.
 * It looks for itself then: whatever the computer says, it leaves the boot program and the firmware image alone, and no block with songs is emptied
 * before all of them are somewhere else. See forbidden() and is_elsewhere(). And no block gets its first page that was not emptied just before. */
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
#define THIRD    FLASH(0x30)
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
	LONG = 2000000, /* turns of a wait: a twentieth of a second at least, however fast the processor runs. Nothing takes a chip longer than to
	                 * empty a block, and that is a fifth of it */
	SOON = 20000,
	BLOCKS = 2048,
	PAGES = 512, /* in a block */
	WITH_SECOND = 6, /* this page shares its cells with the second one, page 1 */
	BOOT = 5,    /* blocks at the beginning of the first chip that hold the boot program */
	FRONT = 72,  /* so many at the beginning of each chip may hold its tables */
	ASIDE = 0x4000, /* and its own number: that is the piece of the disk that a worn block says it holds */
};
enum { LOOK = 1, WRITE, WIPE, COPY };
/* why it has given up: tools/mend.py has the words */
enum { NOTHING, BUSY, NOT_READY, NO_BYTE, NO_END, NO_ORDER, FORBIDDEN, REFUSED, DIFFERENT, STAYS, DAMAGED };
enum { GOOD, EMPTY, BROKEN };

extern const volatile struct {
	uint32_t what, chip, row, step, count; /* so many pages, from this one on, each so much further */
	uint32_t data;                         /* and so many kilobytes of each, from its beginning. For a copy: also what cannot be read */
	uint8_t wire[4];                       /* the pad that selects each chip */
	uint32_t again;                        /* to write or to empty: the page once more, with every bit turned round, */
	uint32_t beside[2];                    /* what it is to say of itself, */
	uint32_t near[2];                      /* the first pages of one or two other blocks: is_elsewhere() */
	uint32_t none[4], page[PER_PAGE / 4];  /* and what is to be in it. For a copy: which page comes to each place, or NOWHERE */
} order;
struct seen { uint8_t state, tries, fixed, none; uint32_t beside[2]; };
extern struct { char name[4]; uint32_t why, done, row; uint8_t pages[32 * KB - 16]; } answer;
extern uint32_t page[PER_PAGE / 4], kept[PER_PAGE / 4];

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
static void look(uint32_t row, uint32_t size, struct seen *p)
{
	uint32_t n = 0, bad = 0;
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

#ifdef WRITES
/* Whether the last thing went well: the chip says so as soon as it is ready again. */
static void went_well(void)
{
	ready();
	uint32_t go = GO, bytes = BYTES, said = 0;
	GO = go & ~0x1fu;
	CTL &= ~0x100u;
	BYTES = 2;
	for (uint32_t n = 0; !(said & 0x40) && !answer.why; n++) {
		FIRST = 0x70;
		HOW(FIRST) = 0x61;
		GO = (GO & ~3u) | 1;
		idle();
		until(&STATE, 0x10, 0x10, NO_BYTE);
		said = BYTE;
		if (n == LONG / 20 && !answer.why)
			answer.why = NOT_READY;
	}
	BYTES = bytes;
	GO = go;
	CTL |= 0x100;
	if (said & 1 && !answer.why)
		answer.why = REFUSED;
}

static void write(uint32_t row, uint32_t data, uint32_t first, uint32_t second)
{
	BESIDE[0] = first;
	BESIDE[1] = second;
	GO &= ~0xf00u;
	GO |= (MOST - 1) << 8;
	MODE = (MODE & ~0x70u) | 0x20;
	ROW = row;
	COLUMN = PER_PAGE << 16;
	FIRST = 0x80;
	HOW(FIRST) = 0x6c;
	SECOND = 0x8585;
	HOW(SECOND) = 0x7565;
	THIRD = 0x10;
	HOW(THIRD) = 0x60;
	GO |= 3;
	DMA[0] = 0x9800;
	DMA[2] = data;
	DMA[4] = (uint32_t)&BYTE;
	DMA[6] = PER_PAGE;
	DMA[1] = 1;
	until(&DMA[1], 1, 0, NO_END);
	idle();
	went_well();
}

static void wipe(uint32_t row)
{
	MODE = (MODE & ~0x70u) | 0x20;
	ROW = row;
	FIRST = 0xd060;
	HOW(FIRST) = 0x6068;
	GO |= 1;
	idle();
	went_well();
}

/* The directory, a list, a part of the map: what pages of this chip say then in the upper half of their first number */
static int is_table(uint32_t beside)
{
	uint32_t kind = beside >> 12 & 15;
	return (beside & 0xff) == 0xff && kind >= 9 && kind <= 12 && (beside >> 8 & 7) == order.chip;
}

/* The boot program sometimes writes no kind at all into the page that says that a table is being changed. */
static int is_mark(uint32_t beside)
{
	return (beside & 0xffff) == (0xff | order.chip << 8);
}

/* What all pages of a block say. The first one of somebody else is enough. */
enum { OTHERS = 1, TABLES = 2, UNREADABLE = 4 };
static uint32_t inside(uint32_t top)
{
	struct seen p;
	uint32_t found = 0;
	for (uint32_t i = 0; i < PAGES && !(found & OTHERS) && !answer.why; i++) {
		look(top + i, LEAST, &p);
		if (p.state != EMPTY)
			found |= p.state == BROKEN ? UNREADABLE : is_table(p.beside[0]) || is_mark(p.beside[0]) ? TABLES : OTHERS;
	}
	return found;
}

/* Whether this chip can be read at all just now: one of its first blocks has a table */
static int reads_well(void)
{
	struct seen p;
	for (uint32_t block = order.chip ? 0 : BOOT; block < FRONT && !answer.why; block++) {
		look(block * PAGES, LEAST, &p);
		if (p.state == GOOD && is_table(p.beside[0]))
			return 1;
	}
	return 0;
}

/* Whether a block can get its first page, by what is inside() it: it is empty, or nothing in it can be read, and that is not the fault of the chip */
static int is_free(uint32_t in)
{
	return !in || (in == UNREADABLE && reads_well());
}

/* The factory marks bad blocks with zeros */
static int is_marked(const struct seen *p)
{
	return p->state == BROKEN && !(p->beside[0] | p->beside[1]);
}

/* The newest page of each number in a block of songs. In the block of a piece of the disk all are in their places. In one with changes, a log, they
 * come one after the other, and the last one with a number counts. Left out is what cannot be read, and what belongs to no piece: the maker's
 * driver makes such pages of empty ones. Returns 0 if anything else is in the block, but for the table of a log. */
enum { NONE = 0xffff, NOWHERE = 0xffffffff };
static int newest(uint32_t top, uint32_t says, uint16_t *where)
{
	struct seen p;
	for (uint32_t i = 0; i < PAGES; i++)
		where[i] = NONE;
	for (uint32_t i = 0; i < PAGES && !answer.why; i++) {
		look(top + i, LEAST, &p);
		uint32_t n = p.beside[1] & 0xfff;
		if (p.state != GOOD || p.beside[0] == (says | 0xffff0000) || (p.beside[0] & 0xffff) == ((says & 0xffff) ^ 0x9000))
			continue;
		if (p.beside[0] != says || n >= PAGES)
			return 0;
		where[n] = (uint16_t)i;
	}
	return 1;
}

/* Reads this page. Whether it is the first one of a block of songs. Its number also says how old the block is, counted up to 15 and from 0 again:
 * a log is one ahead of the block that it belongs to. */
static int is_first(uint32_t row, struct seen *p)
{
	if (row & (PAGES - 1) || row >= BLOCKS * PAGES || (!order.chip && row < BOOT * PAGES))
		return 0;
	look(row, LEAST, p);
	return p->state == GOOD && (p->beside[0] & 0xffff) == (0x48ff | order.chip << 8) && p->beside[0] >> 16 < ASIDE;
}

static void keep(void)
{
	for (uint32_t i = 0; i < PER_PAGE / 4; i++)
		kept[i] = page[i];
}

/* Whether this page has the same in it as the one that was kept, bit for bit */
static int is_same(uint32_t row, struct seen *p)
{
	uint32_t other = 0;
	look(row, MOST, p);
	for (uint32_t i = 0; i < PER_PAGE / 4; i++)
		other |= page[i] ^ kept[i];
	return p->state == GOOD && !other;
}

/* Whether all that is in this block, songs, can go. One or two other blocks have the same piece of the disk, and each page that this one has must be
 * in one of them as well, bit for bit. Or one of them is the log that belongs to this block and has a newer page, and the other one has that, too.
 * Or there is only that log, with all of its pages in their places: then it is becoming the block itself, and has a newer page for each of this one.
 * So a wrong order loses nothing. */
static int is_elsewhere(uint32_t top)
{
	static uint16_t own[PAGES], there[2][PAGES];
	struct seen p, first[2];
	uint32_t n = order.near[1] == NOWHERE ? 1 : 2, log = 2;
	for (uint32_t i = 0; i < PAGES; i++)
		there[1][i] = NONE;
	for (uint32_t k = 0; k < n; k++)
		if (order.near[k] == top || !is_first(order.near[k], &first[k]) || first[k].beside[0] != first[0].beside[0] ||
		    !newest(order.near[k], first[0].beside[0], there[k]))
			return 0;
	if (!newest(top, first[0].beside[0], own))
		return 0;
	if (is_first(top, &p))
		for (uint32_t k = 0; k < n; k++)
			if (((first[k].beside[1] - p.beside[1]) >> 12 & 15) == 1)
				log = k;
	uint32_t becomes = n == 1 && !log;
	for (uint32_t i = 0; i < PAGES; i++)
		becomes &= there[0][i] == NONE ? own[i] == NONE : there[0][i] == i;
	for (uint32_t i = 0; i < PAGES && !answer.why; i++) {
		uint32_t used = 0, both = there[0][i] != NONE && there[1][i] != NONE, any = there[0][i] != NONE || there[1][i] != NONE;
		if (own[i] == NONE)
			continue;
		if (both && log < 2) {
			look(order.near[log] + there[log][i], MOST, &p);
			keep();
			if (p.state == GOOD && is_same(order.near[!log] + there[!log][i], &p))
				continue;
		}
		if (becomes) {
			look(order.near[0] + i, MOST, &p);
			if (p.state == GOOD)
				continue;
		}
		look(top + own[i], MOST, &p);
		if (p.state != GOOD && any) /* what cannot be read is lost already */
			continue;
		for (uint32_t k = 0; k < PER_PAGE / 4; k++)
			used |= ~page[k];
		if (!used) /* the same as if nothing had ever been written */
			continue;
		keep();
		for (uint32_t k = 0; k < n && used; k++)
			if (there[k][i] != NONE && is_same(order.near[k] + there[k][i], &p))
				used = 0;
		if (used)
			return 0;
	}
	return !answer.why;
}

/* Here and nowhere else is decided what may be written or emptied: returns why not. All pages of the block are looked at first. If a single one of
 * them can be read and is not one of a table, the block is left alone, unless is_elsewhere() has found all of it somewhere else.
 *
 * Emptied: a block with tables, or with nothing that can be read. That is so if the power has gone away while it was emptied, or with its first page,
 * and then some of its pages or all of them can look empty, too. Written: the first page of a block with nothing that can be read, the page behind the
 * last table, always one of the same kind; and what takes a worn block out of the way, a number that no piece of the disk has, or zeros. They only
 * go over the second page as long as the one that shares its cells is empty: a page whose cells are full keeps what it says, and the other one is lost. */
static uint32_t forbidden(uint32_t row)
{
	struct seen first, second, sixth, here, before;
	uint32_t top = row & ~(PAGES - 1u), n = row - top, says = order.beside[0], zeros = !says && !order.beside[1];
	if (order.again != ~row || row >= BLOCKS * PAGES || (!order.chip && row < BOOT * PAGES))
		return FORBIDDEN;
	look(top, LEAST, &first);
	look(top + 1, LEAST, &second);
	look(top + WITH_SECOND, LEAST, &sixth);
	look(row, LEAST, &here);
	uint32_t in = inside(top), well, bad = is_marked(&first) || is_marked(&second);
	if (in & OTHERS) {
		if (n || bad || (order.what == WRITE && !zeros))
			return FORBIDDEN;
		return is_elsewhere(top) ? NOTHING : STAYS;
	}
	if (order.what == WIPE) {
		well = !n && !bad && (in & TABLES || reads_well());
	} else if (zeros) {
		well = (!n || (n == 1 && sixth.state == EMPTY)) && (in != UNREADABLE || reads_well());
	} else if (!n) {
		well = is_free(in) && !bad && (is_table(says) || says == ((ASIDE + top / PAGES) << 16 | 0x48ff | order.chip << 8));
	} else {
		look(row - 1, LEAST, &before);
		well = here.state == EMPTY && before.state != EMPTY && is_table(first.beside[0]) && is_table(says) &&
		       !((says ^ first.beside[0]) >> 12 & 15);
	}
	return well ? NOTHING : FORBIDDEN;
}

/* What is in `kept` becomes this page, and it is read back, all of it. Of the zeros that mark a bad block only that counts by which the boot program
 * knows it: they may go over what was there before, and then nobody can read the page. */
static void put(uint32_t row, uint32_t first, uint32_t second, struct seen *p)
{
	write(row, (uint32_t)kept, first, second);
	if (answer.why)
		return;
	int same = is_same(row, p) && p->beside[0] == first && p->beside[1] == second;
	if (!first && !second)
		same = (p->beside[0] & 0xff) != 0xff;
	if (!same && !answer.why)
		answer.why = DIFFERENT;
}

/* Empties a block, and then reads a page now and then. Before the first page this is always done, however empty the block looks: if the power went away
 * while it was emptied, all of its pages can look as if nothing had ever been written there, and lose what comes there. Nothing tells the one from the
 * other, but emptied once more the block is good. */
static void clean(uint32_t top, struct seen *p)
{
	wipe(top);
	for (uint32_t i = 0; i < PAGES && !answer.why; i += 7) { /* the first one and the last one are among them */
		look(top + i, LEAST, p);
		if (p->state != EMPTY && !answer.why)
			answer.why = DIFFERENT;
	}
}

static void change(uint32_t row, struct seen *p)
{
	uint32_t why = forbidden(row);
	if (!answer.why) /* else the chip has not answered while that was found out */
		answer.why = why;
	if (answer.why)
		return;
	if (order.what == WIPE || (!(row & (PAGES - 1)) && order.beside[0] | order.beside[1])) /* zeros go over what is there */
		clean(row, p);
	if (order.what == WIPE || answer.why)
		return;
	for (uint32_t i = 0; i < PER_PAGE / 4; i++)
		kept[i] = order.page[i];
	put(row, order.beside[0], order.beside[1], p);
}

/* Pages of songs, one after the other, into an empty block or behind those that are there already. All of them belong to one piece of the disk, and
 * each comes to its own place. Before the first one the block is emptied once more. Which ones are the newest the computer says, but what a page
 * belongs to it says of itself. One that nothing was ever written to becomes a page with all bits set, as the maker's driver does it, too. */
static void copy(uint32_t row, struct seen *p)
{
	uint32_t top = row & ~(PAGES - 1u), n = row - top, says = order.beside[0], second = order.beside[1];
	if (order.again != ~row || row >= BLOCKS * PAGES || (!order.chip && row < BOOT * PAGES) || !order.count || order.count > PAGES - n ||
	    second & 0xfff || (says & 0xffff) != (0x48ff | order.chip << 8) || says >> 16 >= ASIDE)
		answer.why = FORBIDDEN;
	for (uint32_t i = n - 1; n && i < n + order.count && !answer.why; i++) {
		look(top + i, LEAST, p);
		if (!answer.why && (i >= n ? p->state != EMPTY : p->state != GOOD || p->beside[0] != says || p->beside[1] != (second | i)))
			answer.why = FORBIDDEN;
	}
	if (!n && !answer.why) {
		if (!is_free(inside(top)) && !answer.why)
			answer.why = FORBIDDEN;
		if (!answer.why)
			clean(top, p);
	}
	for (uint32_t i = 0; i < order.count && !answer.why; i++) {
		uint32_t from = order.page[i], is_block = from < BLOCKS * PAGES && (from ^ row) >= PAGES;
		if (is_block)
			look(from, MOST, p);
		if (from != NOWHERE && !answer.why)
			answer.why = !is_block || p->beside[0] != says || (p->beside[1] & 0xfff) != n + i ? FORBIDDEN :
			             p->state != GOOD && !order.data ? DAMAGED : NOTHING;
		for (uint32_t k = 0; k < PER_PAGE / 4; k++)
			kept[k] = from == NOWHERE ? 0xffffffff : page[k];
		answer.row = row + i;
		if (!answer.why)
			put(row + i, says, second | (n + i), p);
		answer.done += !answer.why;
	}
}
#endif

__attribute__((section(".entry"), used)) const void *mend(void)
{
	static struct { const void *at; uint32_t size; } result;
	uint32_t at = 0, one = sizeof(struct seen) + order.data * KB;
	*(uint32_t *)(void *)answer.name = 0x444e454d; /* "MEND" */
	answer.why = answer.done = 0;
	answer.row = order.row;
	if (order.chip > 3 || order.data > MOST) {
		answer.why = NO_ORDER;
#ifdef WRITES
	} else if (order.what == WRITE || order.what == WIPE) {
		take();
		level(0);
		change(order.row, (struct seen *)(void *)answer.pages);
		give_back();
		at = sizeof(struct seen);
		answer.done = !answer.why;
	} else if (order.what == COPY) {
		take();
		level(0);
		copy(order.row, (struct seen *)(void *)answer.pages);
		give_back();
		at = sizeof(struct seen);
#endif
	} else if (order.what != LOOK) {
		answer.why = NO_ORDER;
	} else {
		take();
		level(0); /* whoever was here before may have been ended in the middle of it */
		for (uint32_t i = 0; i < order.count && at + one <= sizeof(answer.pages); i++) {
			answer.row = order.row + i * order.step;
			look(answer.row, order.data > LEAST ? order.data : LEAST, (struct seen *)(void *)(answer.pages + at));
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
