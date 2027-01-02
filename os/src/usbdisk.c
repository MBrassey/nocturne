/* The player as two drives at a computer: its own storage and the card. "Bulk only" mass storage, with the commands that Windows,
 * macOS, Linux, Android and televisions really send.
 *
 * Nothing here waits for anything but a storage. Transfers over the cable queue up (pipes(), which every wdt_feed() calls): while one page
 * is read from a storage or written to it, the one before or behind it is on its way. Pages have 16 KB, as in the flash. The few that are
 * in memory are also a small cache: pieces that belong together are written in one go, and what the computer will probably read next is
 * there already.
 *
 * A write is answered when its data have come, not when they are in the storage. That is a moment later, also if the cable is pulled out
 * meanwhile, as the player has a battery. If it goes wrong, nothing more is taken: Linux repeats a command after a write error, and as if it
 * were one of its own, so an error that is told only once would reach nobody. */
#include <string.h>
#include "hw.h"
#include "bits.h"
#include "codec.h"
#include "lcd.h"
#include "library.h"
#include "nand.h"
#include "player.h"
#include "sd.h"
#include "ui.h"
#include "usbdev.h"
#include "usbdisk.h"
#include "usbreg.h"

/* Whoever waits for a storage lets usbdev.c go on meanwhile, and that switches USB off when the cable comes out. Then nobody may touch these
 * registers any more: the bus could stand still, and the player with it. */
static uint32_t get(uint32_t i) { return usb_answer.on ? rd(4 * i) : 0; }
static void put(uint32_t i, uint32_t v)
{
	if (usb_answer.on)
		wr(4 * i, v);
}
#undef rd
#undef wr
#define rd(o) get((o) / 4) /* a small number takes less room */
#define wr(o, v) put((o) / 4, v)

#define PAGE  32u /* sectors */
#define SLOTS 4
#define DEEP  8   /* transfers that may queue up in one direction: those of one command are never more than its pages and two others */
#define NONE  255
#define CARD_MS 1500 /* between two looks whether the card is there */
#define LONGER_MS 6000 /* longer than a computer waits for an answer */
#define GONE_MS 30000  /* none goes to sleep in the middle of a command and still wants its answer after that */
#define LEND_MS  5000  /* for so long an alarm waits if nothing moves: usb_lend() */
#define KEPT_MS 1000   /* nothing new for the built-in storage for so long: it puts away what it has, also if no computer asks for that */
#define STILL_MS 40    /* if nothing of a transfer has moved for so long, the computer has something else to do, */
#define STANDS_MS 5000 /* or something is wrong. That is shown; */
#define BREAK_MS 70000 /* and later than any computer would have begun again, the player does so by itself */

/* song_in lies behind more_buf (link.ld) */
#ifdef SIM
uint8_t usb_more[PAGE * 512];
#define MORE usb_more
#else
#define MORE more_buf
#endif
_Static_assert(MORE_BUF + INBUF >= PAGE * 512 && SHARED_BUF >= PAGE * 512 && CODEC_MEM >= PAGE * 512, "room for a page of the flash");

struct drive drives[DRIVES];
struct traffic traffic;

/* A page in memory. page: its number, the drive in the lowest bit. A bit for each sector: is it here, is it still to be written? */
static struct slot {
	uint8_t *at;
	uint32_t page, here, fresh;
	uint32_t turn, since; /* when it was used last; the ms since which something is to be written */
	uint8_t way;          /* transfers with parts of it */
} slot[SLOTS];

/* What goes over the cable: pipe 0 to the computer, pipe 1 from it. sector: the first one, in the page */
struct piece { uint8_t *at; uint16_t n; uint8_t slot, sector; };
struct pipe {
	struct piece q[DEEP];
	uint8_t first, all, on; /* on: the first one is under way */
};

/* Behind the first page in memory: what goes over the cable without one, and the last events, for whoever looks for a mistake (happened()
 * in tools/usb.py). None of it can be among the variables: the controller reads those, but what it writes there is lost, and it does not
 * say so (tools/usbtest.py reach). */
#define EVENTS 48
#define MARK 0x4e4f4345
static struct room {
	uint32_t mark, rows;       /* how many rows there were */
	uint32_t freed, refused;   /* so often the DMA had to be freed of a request, and so often the computer was told to begin again */
	uint32_t row[EVENTS][16];  /* for what is in one see note() */
	uint32_t wrapper[128], small[16], csw[4]; /* a command; a short answer; the status */
} *const room = (struct room *)(void *)(codec_place + PAGE * 512);
_Static_assert(CODEC_PLACE >= PAGE * 512 + sizeof(struct room), "room behind the first page");
static struct {
	uint32_t sign, tag, want;
	uint8_t flags, unit, length, c[16];
} cbw;

/* What is under way. It lies together so that one address is enough for all of it: each more would take four bytes wherever it is needed. */
enum { READY, GIVE, TAKE };
static struct {
	struct {                 /* the command that is being carried out */
		uint8_t phase, unit, status;
		uint8_t halt, late;  /* the computer is to be told that less comes than it expects; the status follows when it has understood */
		uint8_t sure;        /* a write that is answered when it is in the storage, not before */
		uint32_t at, n;      /* the sectors still to be moved, */
		uint32_t waste;      /* bytes behind them that nobody wants, */
		uint32_t moved;      /* and bytes that were moved */
	} job;
	uint8_t lent;            /* the third place, or it is wanted: that counts as if something were on its way, so no other page comes there. usb_lend() */
	uint8_t sure;            /* what has come is what the computer has sent: see pipes() */
	uint8_t wedged;          /* nonsense came: nothing is heard until the computer has reset the drive */
	uint8_t epoch;           /* counted up when all that is under way is void */
	uint8_t stands;          /* the card takes seconds and then fails, while the computer waits for an answer: it is not asked again for this one */
	uint8_t asks;            /* counted up with each question on the control pipe */
	uint8_t spoken;          /* a computer has reset the player since USB was switched on: it may be waiting for an answer. A charger never does */
	uint32_t came, came_t;   /* the length of the wrapper that has come, or 0; when the last transfer from the computer was over (cycles()) */
	uint32_t last_t, rests;  /* when something moved over the cable last, and how much was still to come then */
	uint32_t look_t, gap;    /* the last watch(), and the time between that and the one before */
	uint32_t card_t, turns;  /* the last look at the card; counted up with each use of a page */
	uint32_t own_t;          /* when something went to the built-in storage that a power cut could still take, or 0 */
	struct { uint32_t at; uint8_t unit, times; } reader; /* it reads on from here, and has done so before */
	struct pipe pipe[2];
} u;

static uint32_t least(uint32_t a, uint32_t b) { return a < b ? a : b; }
static uint32_t run(uint32_t i, uint32_t n) { return ~0u >> (PAGE - n) << i; } /* n sectors from i on, at least one */

/* ---- the pipes */
#define CHANNEL(w) (DMA + 8 + 16 * (uint32_t)(w)) /* pipe 0 has the FIFOs 0 and 1 together, pipe 1 the FIFO 2 */
#define FLAGS(w)   (0x20002u << 2 * (w))          /* it is over, or has failed */

/* When, what, more of it, and the registers at that moment, or a command as it came */
enum { ASKED = 'a', AWAY = 'b', CAME = 'c', FREED = 'f', REFUSED = 'n', SET_UP = 'u', STOPPED = 'x', STATUS = 's',
	STARTS = '0', IS_OVER = '2' }; /* these two: plus the pipe */
static void note(uint32_t what, uint32_t more)
{
	static const uint16_t at[] = { DMA_DONE, CHANNEL(0), CHANNEL(1), FIFO_COUNT, FIFO_COUNT + 4, FIFO_COUNT + 8, WHAT1, CX, EP_IN, EP_OUT,
		DMA, WHAT0, WHAT2, CTL, ADDR, TEST, LINE, EP_FIFO, EP_FIFO2, FIFO_EP, FIFO_HOW, LPM, DMA_ON };
	uint32_t *e = room->row[room->rows++ % EVENTS];
	*e++ = cycles();
	*e++ = what;
	*e++ = more;
	for (int i = 0; i < 13; i++)
		*e++ = what == CAME ? room->wrapper[i] : rd(at[what == SET_UP ? i + 10 : i]);
}

/* The DMA has come to a stop for good, or the controller does not hear anything: only switching USB off and on helps, and the computer finds
 * the player anew. If it is waiting for an answer it goes on doing so for five seconds, although nobody is there any more; and if the player is
 * back before that, it does not hear it for most of a minute (Linux). So the player stays away for longer. */
static void away(uint32_t ms)
{
	note(AWAY, ms);
	traffic.back_t = (clock_ms() + ms) | 1;
}

/* Nobody knows what the computer wants, or what has become of it. It has to reset the drive, and says everything once more. */
static void refuse(void)
{
	note(REFUSED, ++room->refused);
	u.wedged = 1;
	wr(EP_IN, rd(EP_IN) | STALL);
	wr(EP_OUT, rd(EP_OUT) | STALL);
}

/* What waits in a pipe is not going to happen. Of a sector that should have come nobody knows what is in memory now, so it has to be read
 * again, unless what was there before is still to be written: then this is all there is of it. */
static void drop(int w)
{
	struct pipe *p = &u.pipe[w];
	for (; p->all; p->all--, p->first = (uint8_t)((p->first + 1) % DEEP)) {
		const struct piece *q = &p->q[p->first];
		if (q->slot == NONE)
			continue;
		slot[q->slot].way--;
		if (w)
			slot[q->slot].here &= ~run(q->sector, q->n / 512) | slot[q->slot].fresh;
	}
	p->on = 0;
}

/* The first piece of a pipe has gone or come, but for `rest` bytes. */
static void over(int w, uint32_t rest)
{
	struct pipe *p = &u.pipe[w];
	struct piece *q = &p->q[p->first];
	uint32_t n = q->n - rest;
	p->on = 0;
	p->all--;
	p->first = (uint8_t)((p->first + 1) % DEEP);
	if (q->slot != NONE)
		slot[q->slot].way--;
	if (!w)
		return;
	u.came_t = cycles();
	u.sure = 0;
	if (u.job.phase == READY) {
		u.came = n;
		return;
	}
	if (q->slot == NONE) {
		u.job.waste -= n;
	} else if (n >= 512) {
		struct slot *s = &slot[q->slot];
		s->here |= run(q->sector, n / 512);
		if (!s->fresh)
			s->since = clock_ms();
		s->fresh |= run(q->sector, n / 512);
		u.job.moved += n;
	}
	if (rest) { /* the computer has less than it had announced */
		drop(w);
		u.job.n = u.job.waste = 0;
		u.job.status = 2;
	}
}

static void forget(void)
{
	drop(0);
	drop(1);
	traffic.torn |= u.job.phase == TAKE;
	memset(&u.job, 0, sizeof(u.job));
	u.came = 0;
	u.wedged = 0;
	u.epoch++;
}

static void stop(void);

/* Something is coming, or has come, that may be something else than what the computer has sent: see pipes(). */
static int open_to_doubt(void)
{
	return u.came || u.pipe[1].all || rd(FIFO_COUNT + 8) & 0x7ff || (!u.sure && (u.job.phase != READY || u.pipe[0].all | u.job.halt | u.job.late));
}

/* What is over makes room for what waits. The DMA does one thing at a time: a request of the computer waits until a transfer is over, and none
 * begins while a request waits. For if the computer gives up on a request just when its answer is to go into the FIFO, only usb_free() helps,
 * and whatever else is under way at that moment gets lost. So nothing else is under way, but for a transfer that the computer does not take any
 * notice of: that cannot be waited for.
 *
 * There is worse. If the computer gives up on a request, or the DMA is freed, while a packet from it comes, the controller may say that this is
 * there, and still has what was there before. A real player carried out the command before once more, one time in fourteen, and it got a command
 * in place of the first sector that was to be written. Nothing tells which packet it is. So all that was coming at such a moment is void, and
 * the computer has to say it once more. For the same reason nothing is carried out or confirmed at once, but a moment after it has come: if the
 * computer has not given up on anything until then, it is what was sent. From then on nothing of this disturbs the answer, however long it is. */
static void pipes(void)
{
	usb_answer.later = 0;
	if (!usb_answer.on || !traffic.there) {
		if (traffic.there) /* the cable is out, or usbdev.c has switched it off */
			forget();
		traffic.there = 0;
		usb_answer.doubt = 0;
		return;
	}
	int torn = room->freed != usb_answer.freed && u.pipe[0].on;
	if (room->freed != usb_answer.freed)
		note(FREED, room->freed = usb_answer.freed);
	if (usb_answer.doubt) {
		if (torn || open_to_doubt()) {
			stop();
			refuse();
		} else if (cycles() - usb_answer.doubt > CYCLES_PER_MS / 20) {
			usb_answer.doubt = 0;
		}
	}
	u.sure |= cycles() - u.came_t > CYCLES_PER_MS / 50 && !(rd(WHAT0) & 0x20);
	uint32_t quiet = rd(WHAT2) & 6;
	if (quiet) {
		wr(WHAT2, quiet);
		traffic.asleep = quiet == 2;
		u.last_t = clock_ms(); /* what stands still while it sleeps does not count */
	}
	int asked = usb_answer.doubt || rd(WHAT0) & 0x21 || (usb_answer.left && rd(CX) & EMPTY); /* usbdev.c looks after that next */
	for (int w = 0; w < 2; w++) {
		struct pipe *p = &u.pipe[w];
		uint32_t c = CHANNEL(w), d = rd(DMA_DONE) & FLAGS(w);
		if (p->on && d) {
			note(IS_OVER + (uint32_t)w, p->q[p->first].n);
			wr(DMA_DONE, d);
			over(w, rd(c) >> 8 & 0x1ffff);
		}
		if (p->on || !p->all || asked || (!w && !u.sure))
			continue;
		const struct piece *q = &p->q[p->first];
		wr(DMA_DONE, FLAGS(w));
		wr(c, (uint32_t)q->n << 8 | (w ? 0 : 2));
		wr(c + 4, AT(1 + 2 * w, q->at, q->n));
		wr(DMA_ON, 1);
		wr(c, rd(c) | 1);
		p->on = 1;
		u.rests = ~0u;
		note(STARTS + (uint32_t)w, (uint32_t)(uintptr_t)q->at);
	}
	uint32_t left = rd(CHANNEL(0)) + rd(CHANNEL(1));
	if (left != u.rests) {
		u.rests = left;
		u.last_t = clock_ms();
		traffic.stands = 0;
	}
	if (u.pipe[0].on | u.pipe[1].on)
		usb_answer.later = clock_ms() - u.last_t < STILL_MS;
	/* Not before the computer has fetched the rest: what lies in the FIFO when it meets the halt is lost. */
	if (u.job.halt && !u.pipe[0].all && rd(CX) >> 8 & 1) {
		u.job.halt = 0;
		u.job.late = 1;
		wr(EP_IN, rd(EP_IN) | STALL);
	}
}

static void push(int w, void *at, uint32_t n, uint32_t s, uint32_t sector)
{
	struct pipe *p = &u.pipe[w];
	struct piece *q = &p->q[(p->first + p->all) % DEEP];
	q->at = at;
	q->n = (uint16_t)n;
	q->slot = (uint8_t)s;
	q->sector = (uint8_t)sector;
	if (s != NONE)
		slot[s].way++;
	p->all++;
	pipes();
}

/* Nothing is under way any more. The start bit of a channel cannot be taken away while it is at work: written there, a 0 only gives it no
 * length, and it goes on, moves four bytes, and hangs with all others. What ends it is the switch of the whole DMA, also in the middle of a
 * packet. Then the FIFOs are emptied, each half of the double one for itself: what is left in the second goes out in front of a later packet,
 * which is then longer than the computer allows (all of it found on a real player: tools/usbtest.py stop). A packet that the computer is just
 * fetching stays until it is there: some ten microseconds. */
static void stop(void)
{
	usb_free();
	wr(DMA_DONE, FLAGS(0) | FLAGS(1));
	uint32_t t = cycles();
	do
		for (uint32_t f = 0; f < 4; f++)
			wr(FIFO_COUNT + 4 * f, TOGGLE);
	while ((rd(CX) & 0x300) != 0x300 && cycles() - t < CYCLES_PER_MS);
	usb_answer.doubt = 0; /* nothing is left of what came */
	note(STOPPED, 0);
	forget();
	if ((rd(CHANNEL(0)) | rd(CHANNEL(1))) & 1 || (rd(CX) & 0x300) != 0x300) /* it has not worked */
		away(LONGER_MS);
}

/* The next command. It stays in the FIFO until all of it is there, somebody has time for it, and the last answer has gone: a computer that does
 * not fetch what it asks for cannot fill the queues. What was in memory before goes first: whatever happens to the new one, the old one is not
 * carried out again. (A computer may give all of them the same number, so that tells nothing.) */
static void fetch(void)
{
	uint32_t n = least(rd(FIFO_COUNT + 8) & 0x7ff, sizeof(room->wrapper));
	memset(room->wrapper, 0, 32);
	if (n)
		push(1, room->wrapper, n, NONE, 0);
}

static uint32_t packet(void) { return rd(CTL) & HIGH ? 512 : 64; } /* the most that goes in one */

/* The endpoints, as they are after the computer has chosen a configuration, or none */
ASKS static void endpoints(int on)
{
	uint32_t size = packet();
	stop();
	for (uint32_t o = EP_IN; o < EP_FIFO; o += 4) {
		wr(o, TOGGLE);
		wr(o, 0);
	}
	wr(EP_FIFO, 0x33333333);
	wr(EP_FIFO2, 0x33333333);
	wr(FIFO_EP, 0x0f0f0f0f);
	wr(FIFO_HOW, 0);
	wr(ADDR, rd(ADDR) & ~(uint32_t)CONFIGURED);
	traffic.there = (uint8_t)on;
	traffic.asleep = 0;
	if (!on)
		return;
	wr(EP_IN, size);
	wr(EP_OUT, size);
	wr(EP_FIFO, 0x33332330);
	wr(FIFO_EP, 0x0f020f11);
	wr(FIFO_HOW, 0x220626); /* bulk; the first two together */
	wr(ADDR, rd(ADDR) | CONFIGURED);
	note(SET_UP, size);
}

/* wdt_feed() calls it, right before usbdev.c looks whether there is something new. */
static void watch(void)
{
	uint32_t now = clock_ms();
	int in = usb_powered();
	u.gap = now - u.look_t;
	u.look_t = now;
	if (traffic.back_t) {
		usb_off();
		if ((int32_t)(now - traffic.back_t) >= 0)
			traffic.back_t = 0;
	} else if (in && !usb_answer.on && u.spoken) { /* usbdev.c has switched it off: nothing gets through */
		away(LONGER_MS);
	} else if ((u.pipe[0].on | u.pipe[1].on) && now - u.last_t > STANDS_MS && (!traffic.asleep || u.pipe[0].on || u.job.phase != READY)) {
		traffic.stands = 1;
		if (now - u.last_t > (traffic.asleep ? GONE_MS : BREAK_MS)) {
			traffic.failed |= u.job.phase == TAKE;
			away(LONGER_MS);
		}
	}
	if (!in || !usb_answer.on)
		u.spoken = 0;
	pipes();
}

/* The computer begins afresh: that has happened since the last look. The controller has forgotten its address by itself, but a transfer that
 * waited goes on. */
ASKS static void afresh(void)
{
	endpoints(0);
	u.spoken = 1;
	drives[OWN_DRIVE].held = drives[CARD_DRIVE].held = 0;
	if (traffic.back_t && u.gap < 15) /* this still goes on, so it has not asked anything yet: a new start at once */
		away(0);
}

/* ---- the control pipe, as far as it differs from usbdev.c */
static uint8_t told[36], serial[16];

ASKS static uint32_t describe(uint32_t kind, uint32_t which)
{
	ASKS_CONST static const uint8_t config[32] = { 9, 2, 32, 0, 1, 1, 0, 0xc0, 250, 9, 4, 0, 0, 2, 8, 6, 0x50, 0, 7, 5, 0x81, 2, 0, 2, 0, 7, 5, 2, 2, 0, 2, 0 };
	int high = packet() == 512;
	const uint8_t *s = which == 2 ? (const uint8_t *)"Player" : serial;
	switch (kind) {
	case 1:
		memcpy(told, usb_said, 18);
		told[4] = 0; /* what it is, the interface says */
		told[14] = 1;
		told[15] = 2;
		told[16] = 3;
		return 18;
	case 6: /* the same at the other speed */
		memcpy(told, usb_said, 8);
		told[0] = 10;
		told[1] = 6;
		told[4] = 0;
		told[8] = 1;
		told[9] = 0;
		return 10;
	case 7:
		high = !high;
		__attribute__((fallthrough));
	case 2:
		memcpy(told, config, 32);
		told[1] = (uint8_t)kind;
		if (!high) {
			told[22] = told[29] = 64;
			told[23] = told[30] = 0;
		}
		return 32;
	case 3:
		if (which < 2 || which > 3) /* the language and the first name are the same */
			return 0;
		for (which = which == 2 ? 6 : 16, kind = 0; kind < which; kind++) {
			told[2 + 2 * kind] = s[kind];
			told[3 + 2 * kind] = 0;
		}
		told[1] = 3;
		return told[0] = (uint8_t)(2 + 2 * which);
	}
	return 0;
}

/* See usbdev.h. */
ASKS static int request(const uint32_t *ask)
{
	if (!ask) {
		afresh();
		return 0;
	}
	u.asks++;
	uint32_t value = ask[0] >> 16, index = ask[1] & 0xffff, n = 0, r = index == 0x81 ? EP_IN : index == 2 ? EP_OUT : 0;
	if ((ask[0] & 0xffff) != USB_READ || value == ((uintptr_t)room & 0xffff)) /* whoever reads the record sees the registers of now, too */
		note(ASKED, ask[0]);
	switch (ask[0] & 0xffff) {
	case 0x0680:
		if (!(n = describe(value >> 8, value & 255)))
			return 0;
		break;
	case 0x0900: /* the configuration, */
	case 0x0b01: /* or its interface */
		if (value > (ask[0] & 1 ? 0 : 1) || index || (ask[0] & 1 && !traffic.there))
			return 0;
		endpoints(ask[0] & 1 || value);
		break;
	case 0xfea1: /* the number of the last drive */
		told[0] = DRIVES - 1;
		n = 1;
		break;
	case 0xff21: /* the drive's own reset. A halt stays until the computer clears it */
		if (!traffic.there)
			return 0;
		stop();
		break;
	case 0x0082:
		told[0] = r && rd(r) & STALL;
		told[1] = 0;
		n = 2;
		break;
	case 0x0302: case 0x0102: /* halted, or not any more: the packets count from 0 again */
		if (!r || value)
			return 0;
		if (ask[0] & 0x200) {
			wr(r, rd(r) | STALL);
		} else if (!u.wedged) {
			wr(r, rd(r) | TOGGLE);
			wr(r, rd(r) & ~(uint32_t)(STALL | TOGGLE));
			if (r == EP_IN && u.job.late) {
				u.job.late = 0;
				push(0, room->csw, 13, NONE, 0);
			}
		}
		break;
	default:
		return 0;
	}
	usb_answer.at = told;
	usb_answer.left = least(n, ask[1] >> 16);
	return 1;
}

/* ---- pages between memory and the storages */
static uint32_t first_of(uint32_t page) { return (page >> 1) * PAGE - drives[page & 1].shift; }

/* Which of its sectors are there: the storage may begin or end in the middle of a page. */
static uint32_t whole(uint32_t page)
{
	uint32_t after = drives[page & 1].all - first_of(page), bits = after < PAGE ? run(0, after) : ~0u;
	return page < 2 ? bits >> drives[page].shift << drives[page].shift : bits;
}

/* The first sectors of `bits` that belong together: moved with a storage. 0 = done, and they are out of `bits` */
static int some(struct slot *s, uint32_t *bits, int write)
{
	uint32_t i = (uint32_t)__builtin_ctz(*bits), n = 1, at = first_of(s->page) + i;
	uint8_t *p = s->at + i * 512;
	while (i + n < PAGE && *bits >> (i + n) & 1)
		n++;
	*bits &= ~run(i, n);
	uint32_t t = clock_ms();
	int card = s->page & 1, r = card ? u.stands || sd_flow(at, n, p, write) : write ? nand_write(at, n, p) : nand_read(at, n, p);
	if (!r && !write)
		s->here |= run(i, n);
	if (write && !card)
		u.own_t = clock_ms() | 1;
	if (r && card) { /* is it still there? */
		u.card_t = clock_ms() - CARD_MS;
		u.stands |= clock_ms() - t > 2000;
	}
	return r;
}

/* These sectors are to be in memory. 0 = they cannot be read */
static int have(struct slot *s, uint32_t bits)
{
	for (bits &= whole(s->page) & ~s->here; bits;)
		if (some(s, &bits, 0))
			return 0;
	return 1;
}

/* The drive has gone, or cannot be written any more: what was meant for it is lost. */
static void lose(int unit)
{
	for (struct slot *s = slot; s < slot + SLOTS; s++)
		if ((s->page & 1) == (uint32_t)unit) {
			if (s->fresh)
				drives[unit].lost = traffic.failed = 1;
			s->here = s->fresh = 0;
			s->page = ~0u;
		}
}

/* The first sector of the player's storage, when the cable goes in and whenever a computer writes it. If that gives the disk another layout,
 * nothing has a twin any more where it had one (library.h). */
static void laid_out(const uint8_t *b)
{
	FATFS *fs = &store_fs[OWN];
	if (fs->ssize != (b[12] << 8 | b[11]) || fs->fatbase != (LBA_t)(b[15] << 8 | b[14]) || fs->n_fats != b[16] || fs->fsize != le32(b + 36))
		fs->n_fats = disk_copy = 0;
}

/* What is new in it goes to its storage. The flash takes a page as a whole, so the rest of it comes along. */
static void save(struct slot *s)
{
	uint32_t bits = s->fresh;
	int unit = s->page & 1, bad = 0;
	if (!s->page && bits >> drives[OWN_DRIVE].shift & 1)
		laid_out(s->at + drives[OWN_DRIVE].shift * 512);
	if (unit == OWN_DRIVE && have(s, ~0u))
		bits = whole(s->page);
	while (bits)
		bad |= some(s, &bits, 1);
	if (bad) {
		drives[unit].lost = traffic.failed = 1;
		drives[unit].locked |= unit == OWN_DRIVE && !nand_writable();
		s->here = 0; /* what is there instead, the computer shall see for itself */
	}
	s->fresh = 0;
}

/* Memory for a page: where it is already, or else the place of the one that is needed least. 0 = all are on their way */
static struct slot *place(uint32_t page)
{
	struct slot *best = 0;
	uint32_t least_of = ~0u;
	for (struct slot *s = slot; s < slot + SLOTS; s++) {
		uint32_t rank = (!s->fresh ? 0 : s->fresh == whole(s->page) ? 1u : 2u) << 30 | (s->turn & 0x3fffffff);
		if (s->page == page) {
			best = s;
			break;
		}
		if (!s->way && rank < least_of) {
			least_of = rank;
			best = s;
		}
	}
	if (!best)
		return 0;
	if (best->page != page) {
		if (best->fresh)
			save(best);
		best->page = page;
		best->here = 0;
	}
	best->turn = ++u.turns;
	return best;
}

/* The storage has everything, for good, or says now that it could not keep it. */
static void settle(uint32_t unit)
{
	struct drive *d = &drives[unit];
	if (unit == OWN_DRIVE) {
		uint32_t t = u.own_t;
		u.own_t = 0;
		if (!t || !nand_flush())
			return;
		d->locked |= !nand_writable();
	} else if (!sd_end()) {
		return;
	}
	d->lost = traffic.failed = 1;
	for (struct slot *s = slot; s < slot + SLOTS; s++) /* nobody knows what of it is there: the computer has to see that, also when it comes back */
		if ((s->page & 1) == unit && !s->way)
			s->here = s->fresh;
}

static void flush(void)
{
	for (struct slot *s = slot; s < slot + SLOTS; s++)
		if (s->fresh && s->way == (s == &slot[2] ? u.lent : 0)) /* also if somebody waits for the place */
			save(s);
	settle(OWN_DRIVE);
	settle(CARD_DRIVE);
}

int usb_lend(int on)
{
	struct slot *s = &slot[2];
	s->way = (uint8_t)(s->way + on - u.lent);
	u.lent = (uint8_t)on;
	if (s->way > on) {
		if (clock_ms() - u.last_t > LEND_MS) { /* the computer sleeps, or does not fetch it for some other reason: it has to ask for it again */
			stop();
			refuse();
		}
		return 0;
	}
	if (s->fresh)
		save(s);
	s->page = ~0u;
	s->here = 0;
	return 1;
}

/* ---- commands */
static void put32(uint8_t *b, uint32_t v)
{
	v = __builtin_bswap32(v);
	memcpy(b, &v, 4);
}

#define NO(key, why) (-((why) << 8 | (key))) /* refused: what the computer gets to hear when it asks */

/* The command that is being carried out has not worked. */
static void failed(int no)
{
	u.job.status = 1;
	u.job.n = 0;
	drives[u.job.unit].wrong = (uint16_t)-no;
}

/* Can these sectors be read, and is what was written there in the storage? Windows asks that of a whole drive when it formats it, or looks for bad
 * places. */
static int verify(struct drive *d, uint32_t at, uint32_t n)
{
	uint8_t e = u.epoch;
	flush();
	if (d->lost)
		return NO(3, 0x0c);
	for (at += d->shift; n && e == u.epoch;) {
		uint32_t i = at % PAGE, k = least(PAGE - i, n);
		struct slot *s = place(at / PAGE << 1 | u.job.unit);
		if (!s)
			return NO(2, 4);
		s->here = 0; /* not what is in memory */
		if (!have(s, run(i, k)))
			return NO(3, 0x11);
		at += k;
		n -= k;
	}
	return 0;
}

/* What was wrong with the command before this one? */
static int tell_wrong(struct drive *d, uint8_t *b)
{
	b[0] = 0x70;
	b[2] = (uint8_t)d->wrong;
	b[7] = 10;
	b[12] = (uint8_t)(d->wrong >> 8);
	d->wrong = 0;
	return 18;
}

static int tell_name(const struct drive *d, uint8_t *b)
{
	memcpy(b, "\0\x80\x02\x02\x1f\0\0\0Nocturne", 16);
	memcpy(b + 16, d == drives ? "Player          " : "Card            ", 16);
	memcpy(b + 32, VERSION, 4);
	if (b[35] == '.')
		b[35] = ' ';
	return 36;
}

/* Out with it, or in again? macOS never sends a 0x35, and does not look at the answer to "allow removal": what has been lost is said here or
 * nowhere. */
static int eject(struct drive *d, int out, int also)
{
	int lost = 0;
	if (out) {
		flush();
		lost = d->lost;
	}
	if (also) {
		d->out = out;
		d->held = d->open = 0;
		d->lost &= !out; /* that has been said now; but not to somebody who only takes in what is there */
	}
	return lost ? NO(3, 0x0c) : 0;
}

/* Can it be written, and does it say so before everything is in the storage? Only who hears that ever sends a 0x35. The long form of this
 * command has a head of 8 bytes, the short one of 4. */
static int tell_mode(const struct drive *d, const uint8_t *c, uint8_t *b)
{
	int longer = c[0] == 0x5a, n = longer ? 8 : 4, page = c[2] & 0x3f;
	if (page == 8 || page == 0x3f) { /* the page about that, or all there are */
		b[n] = 8;
		b[n + 1] = 10;
		b[n + 2] = c[2] >> 6 == 1 || d->locked ? 0 : 4; /* 1: what of it could be changed? */
		n += 12;
	}
	b[longer] = (uint8_t)(n - 1 - longer);
	b[2 + longer] = d->locked ? 0x80 : 0;
	return n;
}

/* Sectors are to be read, written or looked at: does the drive have them, and may that be done? */
static int move(struct drive *d, const uint8_t *c, uint32_t at, uint32_t n)
{
	uint32_t all = d->all >> d->twice;
	int take = c[0] & 2;
	if (at >= all || n > all - at)
		return NO(5, 0x21);
	at <<= d->twice;
	n <<= d->twice;
	if (c[0] == 0x2f) /* the bit asks for a comparison with something that comes along */
		return c[1] & 2 ? NO(5, 0x24) : verify(d, at, n);
	if (take && d->locked)
		return NO(7, 0x27);
	if (take && d->lost)
		return NO(3, 0x0c);
	u.job.phase = take ? TAKE : GIVE;
	u.job.sure = take && c[1] & 8;
	u.job.at = at;
	u.job.n = n;
	return 0;
}

/* Returns how many bytes of b answer the command, or u.job has the sectors that are to be moved. */
static int carry_out(struct drive *d, const uint8_t *c, uint8_t *b)
{
	switch (c[0]) { /* these have an answer without a drive, too */
	case 0x03: return tell_wrong(d, b);
	case 0x12: return c[1] & 1 ? NO(5, 0x24) : tell_name(d, b);
	case 0x1b: return eject(d, !(c[4] & 1), c[4] & 2);
	}
	if (!(d->all >> d->twice) || d->out)
		return NO(2, 0x3a);
	if (d->news) {
		d->news = d->lost = 0; /* that was on the one before */
		return NO(6, 0x28);
	}
	switch (c[0]) {
	case 0x1e: /* it is in use, and shall not be taken away */
		d->held = c[4] & 1;
		if (d->held)
			return 0;
		d->open = 0;
		__attribute__((fallthrough));
	case 0x35: /* everything is to be in the storage */
		flush();
		return d->lost ? NO(3, 0x0c) : 0;
	case 0x00: return 0;
	case 0x1a: case 0x5a: return tell_mode(d, c, b);
	case 0x23: /* how large is it? */
		b[3] = 8;
		put32(b + 4, d->all >> d->twice);
		b[8] = 2;
		b[10] = (uint8_t)(2 << d->twice);
		return 12;
	case 0x25:
		put32(b, (d->all >> d->twice) - 1);
		b[6] = (uint8_t)(2 << d->twice);
		return 8;
	case 0x28: case 0x2a: case 0x2f: case 0xa8: case 0xaa: /* the last two can ask for more at once */
		return move(d, c, be32(c + 2), c[0] & 0x80 ? be32(c + 6) : (uint32_t)c[7] << 8 | c[8]);
	}
	return NO(5, 0x20);
}

/* A wrapper has come: what does the computer want, and does it expect what the command does? If not, no more is moved than both have in
 * mind, and the status tells it that they do not agree. */
static void command(void)
{
	note(CAME, u.came);
	memcpy(&cbw, room->wrapper, 31);
	const uint8_t *c = cbw.c;
	int in = cbw.flags >> 7, r;
	uint32_t want = cbw.want, n;
	int right = u.came == 31 && cbw.sign == 0x43425355 && cbw.unit < DRIVES && cbw.length - 1u < 16;
	u.came = 0;
	if (!right) {
		refuse();
		return;
	}
	struct drive *d = &drives[cbw.unit];
	traffic.torn = 0; /* it goes on */
	memset(&u.job, 0, sizeof(u.job));
	memset(room->small, 0, sizeof(room->small));
	u.job.unit = cbw.unit;
	u.stands = 0;
	uint8_t e = u.epoch;
	r = carry_out(d, c, (uint8_t *)room->small);
	if (e != u.epoch) /* while something was written the computer has begun afresh */
		return;
	if (r < 0)
		failed(r);
	if (r > 0) {
		n = c[0] == 0x25 ? 8 : c[0] < 0x20 ? (uint32_t)c[3] << 8 | c[4] : (uint32_t)c[7] << 8 | c[8]; /* it may ask for less */
		n = least(least((uint32_t)r, n), want);
		if (want && !in)
			u.job.status = 2;
		else if (n)
			push(0, room->small, u.job.moved = n, NONE, 0);
	} else if (u.job.n) {
		int gives = u.job.phase == GIVE;
		n = least(u.job.n, want / 512);
		if (n < u.job.n || in != gives)
			u.job.status = 2;
		u.job.n = in == gives ? n : 0;
		if (gives) {
			u.reader.times = u.reader.at == u.job.at && u.reader.unit == u.job.unit ? (uint8_t)least(u.reader.times + 1u, 9) : 0;
			u.reader.unit = u.job.unit;
			u.reader.at = u.job.at + u.job.n;
		}
	}
	u.job.phase = in || !want ? GIVE : TAKE;
	u.job.waste = in ? 0 : want - u.job.n * 512;
}

/* All of it is done: the status. If the computer expects more than it got, it has to be told so first, unless a packet that is not full
 * has done that. */
static void finish(void)
{
	struct drive *d = &drives[u.job.unit];
	uint8_t e = u.epoch;
	if (u.job.sure)
		flush();
	if (e != u.epoch)
		return;
	if (u.job.phase == TAKE && !u.job.status && d->lost) /* what is known by now, this write says already: there may be none after it */
		failed(d->locked ? NO(7, 0x27) : NO(3, 0x0c));
	uint32_t *csw = room->csw;
	csw[0] = 0x53425355;
	csw[1] = cbw.tag;
	csw[2] = cbw.want - u.job.moved;
	csw[3] = u.job.status;
	note(STATUS, u.job.status | (uint32_t)d->wrong << 8);
	int less = csw[2] && cbw.flags & 0x80 && !(u.job.moved % packet());
	u.job.phase = READY;
	if (less)
		u.job.halt = 1;
	else
		push(0, csw, 13, NONE, 0);
}

/* The next page of what the computer reads or writes. 0 = there is no room for it yet */
static int next_page(void)
{
	struct drive *d = &drives[u.job.unit];
	uint32_t at = u.job.at + d->shift, i = at % PAGE, n = least(PAGE - i, u.job.n), all;
	uint8_t e = u.epoch;
	int gives = u.job.phase == GIVE;
	struct slot *s = place(at / PAGE << 1 | u.job.unit);
	if (!s || e != u.epoch)
		return e != u.epoch;
	if (!gives && s->fresh & run(i, n) && !s->way && packet() < 512) { /* in pieces of 64 bytes: if they end in the middle of a sector, nothing is left */
		save(s);                                                       /* of what was confirmed there before. So that goes first */
		if (e != u.epoch)
			return 1;
	}
	if (gives) {
		all = u.reader.times ? ~0u << i : run(i, n); /* who reads on needs the rest of the page as well */
		if (!have(s, all) && !have(s, run(i, n)) && e == u.epoch)
			failed(NO(3, 0x11));
		if (e != u.epoch || !u.job.n)
			return 1;
		u.job.moved += n * 512;
		traffic.given += n;
	} else {
		traffic.taken += n;
		traffic.taken_t = clock_ms();
		d->open = 1;
	}
	traffic.t = clock_ms();
	u.job.at += n;
	u.job.n -= n;
	push(!gives, s->at + i * 512, n * 512, (uint32_t)(s - slot), i);
	return 1;
}

/* ---- what is done while the computer does not wait for it */

static int waits(void)
{
	for (struct slot *s = slot; s < slot + SLOTS; s++)
		if (s->fresh)
			return 1;
	return u.own_t != 0;
}

/* Pages that are complete are written at once, in the order in which they came: a card is twice as fast then. Others are when it is quiet, or
 * when too many of them wait. 1 = one was written */
static int write_some(int quiet)
{
	struct slot *old[2] = { 0, 0 };
	int n = 0;
	for (struct slot *s = slot; s < slot + SLOTS; s++) {
		if (!s->fresh || s->way)
			continue;
		int part = s->fresh != whole(s->page);
		n += part;
		if (!old[part] || s->turn < old[part]->turn)
			old[part] = s;
	}
	if (!old[0]) {
		if (!old[1] || !(quiet || n > SLOTS - 2 || clock_ms() - old[1]->since > 1500))
			return 0;
		old[0] = old[1];
	}
	save(old[0]);
	return 1;
}

/* Somebody who reads on gets the next pages from memory. 1 = one was read */
static int read_ahead(void)
{
	uint32_t at = u.reader.at + drives[u.reader.unit].shift;
	if (u.reader.times < 2)
		return 0;
	for (uint32_t k = 0; k < SLOTS - 2; k++, at += PAGE) {
		uint32_t page = at / PAGE << 1 | u.reader.unit;
		if (first_of(page) + PAGE > drives[u.reader.unit].all)
			return 0;
		struct slot *s = place(page);
		if (!s)
			return 0;
		if (!(whole(page) & ~s->here))
			continue;
		if (!have(s, ~0u))
			u.reader.times = 0;
		return 1;
	}
	return 0;
}

static void look_at_card(void)
{
	struct drive *d = &drives[CARD_DRIVE];
	if (clock_ms() - u.card_t < CARD_MS)
		return;
	settle(CARD_DRIVE);
	if (d->all) {
		if (!sd_here()) {
			lose(CARD_DRIVE);
			d->all = 0;
			d->out = d->held = d->open = 0;
		}
	} else if (!sd_init()) {
		d->all = sd_sectors;
		d->locked = sd_locked;
		d->news = 1;
	}
	u.card_t = clock_ms();
}

int usb_work(void)
{
	wdt_feed();
	if (!usb_powered() && !usb_answer.on) /* what was ejected is there again for the next computer, and takes something again */
		drives[OWN_DRIVE].out = drives[CARD_DRIVE].out = drives[OWN_DRIVE].lost = drives[CARD_DRIVE].lost = 0;
	if (usb_answer.doubt)
		pipes();
	if (u.came) {
		if (u.sure)
			command();
		return 1;
	}
	if (u.job.phase != READY) {
		if (u.job.n && next_page())
			return 1;
		if (!u.job.n && !u.pipe[1].all) {
			if (u.job.waste)
				push(1, room->wrapper, least(u.job.waste, sizeof(room->wrapper)), NONE, 0);
			else
				finish();
			return 1;
		}
	} else if (traffic.there && !u.wedged && !(u.pipe[0].all | u.pipe[1].all) && rd(WHAT1) & 0x30) {
		fetch();
		return 1;
	}
	u.stands &= u.job.phase != READY;
	int quiet = !usb_powered() || !traffic.there || traffic.asleep || clock_ms() - u.last_t > 60;
	if (write_some(quiet))
		return traffic.busy = 1;
	if (quiet)
		settle(CARD_DRIVE);
	if (u.own_t && (int32_t)(clock_ms() - u.own_t) > KEPT_MS) /* the flash has to write a little more for that: not in every short pause */
		settle(OWN_DRIVE);
	traffic.busy = u.job.phase != READY || waits();
	if (u.job.phase != READY)
		return 1;
	if (read_ahead())
		return 1;
	look_at_card();
	return traffic.there && clock_ms() - u.last_t < 3; /* it will hardly take longer until the next one comes */
}

BEGINS void usb_begin(void)
{
	BEGINS_CONST static uint8_t *const place[SLOTS] = { codec_place, (uint8_t *)codec_mem, shared_buf, MORE };
	BEGINS_CONST static const char digit[] = "0123456789ABCDEF";
	struct drive *d = drives;
	memset(drives, 0, sizeof(drives));
	memset(&traffic, 0, sizeof(traffic));
	memset(slot, 0, sizeof(slot));
	forget();
	codec_lend();
	room->mark = MARK;
	room->rows = room->freed = room->refused = usb_answer.freed = 0;
	for (int i = 0; i < SLOTS; i++) {
		slot[i].at = place[i];
		slot[i].page = ~0u;
	}
	d->all = nand_sectors; /* also if it has closed: it can still be read */
	d->locked = !nand_writable();
	d->shift = (uint8_t)(-nand_block(0) % PAGE);
	const uint8_t *b = slot[0].at;
	uint32_t id = 0;
	if (d->all && !nand_read(0, 1, slot[0].at)) {
		d->twice = b[11] == 0 && b[12] == 4;
		id = le32(b + 67); /* the number that its file system got when it was made */
		laid_out(b);
	}
	for (int i = 0; i < 16; i++)
		serial[i] = (uint8_t)digit[(i < 8 ? id : d->all) >> (28 - 4 * (i & 7)) & 15];
	u.card_t = clock_ms() - CARD_MS;
	look_at_card();
	drives[CARD_DRIVE].news = 0;
	usb_off(); /* the computer has to look anew */
	u.spoken = 0;
	usb_drive = request;
	usb_alone(0);
}

static void serve(void)
{
	static uint8_t inside; /* a storage calls wdt_feed(), too */
	watch();
	if (inside || lcd_sends)
		return;
	inside = 1;
	usb_work();
	inside = 0;
}

void usb_alone(int on) { feed_also = on ? serve : watch; }

/* Linux asks for the number of the drives a second after it has found them. If they go just then it waits for the answer for ten seconds, and does not
 * see meanwhile that the player is there again. So what it asks is answered first; but a program that asks all the time does not keep the player. */
void usb_end(void)
{
	uint8_t was = u.asks, most = 20;
	for (uint32_t t = cycles(), t0 = t; usb_answer.on && cycles() - t < CYCLES_PER_MS;) {
		pipes();
		usb_poll();
		if (u.asks != was && most) { /* answered. But the computer still has to fetch that, and to say that it has it */
			was = u.asks;
			most--;
			t = cycles();
		} else if (rd(WHAT0) & 1 && cycles() - t0 < STILL_MS * 2 * CYCLES_PER_MS) { /* it waits for a transfer: pipes() */
			t = cycles();
		}
	}
	usb_off();
	pipes(); /* nothing is under way any more */
	usb_drive = 0;
	feed_also = 0;
	usb_lend(0);
	flush();
	lose(OWN_DRIVE);
	lose(CARD_DRIVE);
}
