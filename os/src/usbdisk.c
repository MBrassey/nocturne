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
#include "nand.h"
#include "player.h"
#include "sd.h"
#include "ui.h"
#include "usbdev.h"
#include "usbdisk.h"
#include "usbreg.h"

#define PAGE  32u /* sectors */
#define SLOTS 4
#define DEEP  8   /* transfers that may queue up in one direction: those of one command are never more than its pages and two others */
#define NONE  255
#define CARD_MS 1500 /* between two looks whether the card is there */
#define SILENT_MS 2000 /* a computer that begins afresh asks something much sooner */
#define APART_MS 300   /* long enough for it to see that the player was away.. */
#define LONGER_MS 6000 /* ..and longer than it waits for an answer */
#define LEND_MS  5000  /* for so long an alarm waits if nothing moves: usb_lend() */
#define STILL_MS 40    /* if nothing of a transfer has moved for so long, the computer has something else to do */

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
static uint32_t turns;

/* What goes over the cable: pipe 0 to the computer, pipe 1 from it. sector: the first one, in the page */
struct piece { uint8_t *at; uint16_t n; uint8_t slot, sector; };
static struct pipe {
	struct piece q[DEEP];
	uint8_t first, all, on; /* on: the first one is under way */
} pipe[2];

/* Behind the first page in memory: what goes over the cable without one, and the last events, for whoever looks for a mistake (happened()
 * in tools/usb.py). None of it can be among the variables: the controller reads those, but what it writes there is lost, and it does not
 * say so (tools/usbtest.py reach). */
#define EVENTS 48
#define MARK 0x4e4f4345
static struct room {
	uint32_t mark, rows;       /* how many rows there were */
	uint32_t freed, refused;   /* so often pipes() had to free the DMA, and so often the computer was told to begin again */
	uint32_t row[EVENTS][16];  /* for what is in one see note() */
	uint32_t wrapper[128], small[16], csw[4]; /* a command; a short answer; the status */
} *const room = (struct room *)(void *)(codec_place + PAGE * 512);
_Static_assert(CODEC_PLACE >= PAGE * 512 + sizeof(struct room), "room behind the first page");
static struct {
	uint32_t sign, tag, want;
	uint8_t flags, unit, length, c[16];
} cbw;

/* The command that is being carried out */
enum { READY, GIVE, TAKE };
static struct {
	uint8_t phase, unit, status;
	uint8_t halt, late;  /* the computer is to be told that less comes than it expects; the status follows when it has understood */
	uint8_t sure;        /* a write that is answered when it is in the storage, not before */
	uint32_t at, n;      /* the sectors still to be moved, */
	uint32_t waste;      /* bytes behind them that nobody wants, */
	uint32_t moved;      /* and bytes that were moved */
} job;
static uint32_t came;    /* the length of the wrapper that has come, or 0 */
static uint8_t wedged;   /* nonsense came: nothing is heard until the computer has reset the drive */
static uint8_t epoch;    /* counted up when all that is under way is void */
static struct { uint32_t at; uint8_t unit, times; } reader; /* it reads on from here, and has done so before */
static uint32_t last_t, card_t;  /* last_t: when something moved over the cable last, */
static uint32_t rests;           /* and how much was still to come then */
static uint32_t silent_t; /* since when a computer that has begun afresh has said nothing, or 0 */
static uint8_t tries;     /* how often USB was switched off and on because of that */
static uint32_t look_t, gap, off_t; /* the last watch(), the time between that and the one before, and when USB was off or the cable out last */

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
		*e++ = what == CAME ? room->wrapper[i] : !USB_IS_ON ? 0 : rd(at[what == SET_UP ? i + 10 : i]);
}

/* The DMA has come to a stop for good, or the controller does not hear anything: only switching USB off and on helps, and the computer finds
 * the player anew. If it is waiting for an answer it goes on doing so for five seconds, although nobody is there any more; and if the player is
 * back before that, it does not hear it for most of a minute (Linux). So the player stays away for longer. */
static void away(uint32_t ms)
{
	note(AWAY, ms);
	traffic.back_t = (clock_ms() + ms) | 1;
	silent_t = 0;
}

/* Nobody knows what the computer wants, or what has become of it. It has to reset the drive, and says everything once more. */
static void refuse(void)
{
	note(REFUSED, ++room->refused);
	wedged = 1;
	wr(EP_IN, rd(EP_IN) | STALL);
	wr(EP_OUT, rd(EP_OUT) | STALL);
}

/* What waits in a pipe is not going to happen. Of a sector that should have come nobody knows what is in memory now, so it has to be read
 * again, unless what was there before is still to be written: then this is all there is of it. */
static void drop(int w)
{
	struct pipe *p = &pipe[w];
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
	struct pipe *p = &pipe[w];
	struct piece *q = &p->q[p->first];
	uint32_t n = q->n - rest;
	p->on = 0;
	p->all--;
	p->first = (uint8_t)((p->first + 1) % DEEP);
	if (q->slot != NONE)
		slot[q->slot].way--;
	if (!w)
		return;
	if (job.phase == READY) {
		came = n;
		return;
	}
	if (q->slot == NONE) {
		job.waste -= n;
	} else if (n >= 512) {
		struct slot *s = &slot[q->slot];
		s->here |= run(q->sector, n / 512);
		if (!s->fresh)
			s->since = clock_ms();
		s->fresh |= run(q->sector, n / 512);
		job.moved += n;
	}
	if (rest) { /* the computer has less than it had announced */
		drop(w);
		job.n = job.waste = 0;
		job.status = 2;
	}
}

static void forget(void)
{
	drop(0);
	drop(1);
	traffic.torn |= job.phase == TAKE;
	memset(&job, 0, sizeof(job));
	came = 0;
	wedged = 0;
	epoch++;
}

static void stop(void);

/* What is over makes room for what waits. The DMA does one thing at a time: a request of the computer waits until a transfer is over, and none
 * begins while a request waits. For if the computer gives up on a request just when its answer is to go into the FIFO, that waits for ever,
 * and the DMA with it. Only the DMA's own switch helps then, and whatever else is under way at that moment gets lost, though the controller
 * says that it is there: a real player carried out the command before once more. So nothing else is under way. Only a transfer that the
 * computer does not take any notice of cannot be waited for. If it comes to that then, nobody can say what has arrived, and all is void. */
static void pipes(void)
{
	usb_answer.later = 0;
	if (!USB_IS_ON || !traffic.there) {
		if (traffic.there) /* the cable is out, or usbdev.c has switched it off */
			forget();
		traffic.there = 0;
		return;
	}
	uint32_t quiet = rd(WHAT2) & 6;
	if (quiet) {
		wr(WHAT2, quiet);
		traffic.asleep = quiet == 2;
	}
	if (rd(DMA) & 1) {
		note(FREED, ++room->freed);
		if (pipe[0].on | pipe[1].on) {
			stop();
			refuse();
		} else {
			wr(DMA_ON, 0);
			wr(DMA_ON, 1);
		}
	}
	int asked = rd(WHAT0) & 1 || (usb_answer.left && rd(CX) & EMPTY); /* usbdev.c looks after that next */
	for (int w = 0; w < 2; w++) {
		struct pipe *p = &pipe[w];
		uint32_t c = CHANNEL(w), d = rd(DMA_DONE) & FLAGS(w);
		if (p->on && d) {
			note(IS_OVER + (uint32_t)w, p->q[p->first].n);
			wr(DMA_DONE, d);
			over(w, rd(c) >> 8 & 0x1ffff);
		}
		if (p->on || !p->all || asked)
			continue;
		const struct piece *q = &p->q[p->first];
		wr(DMA_DONE, FLAGS(w));
		wr(c, (uint32_t)q->n << 8 | (w ? 0 : 2));
		wr(c + 4, AT(1 + 2 * w, q->at, q->n));
		wr(DMA_ON, 1);
		wr(c, rd(c) | 1);
		p->on = 1;
		rests = ~0u;
		note(STARTS + (uint32_t)w, (uint32_t)(uintptr_t)q->at);
	}
	uint32_t left = rd(CHANNEL(0)) + rd(CHANNEL(1));
	if (left != rests) {
		rests = left;
		last_t = clock_ms();
	}
	if (pipe[0].on | pipe[1].on)
		usb_answer.later = clock_ms() - last_t < STILL_MS;
	/* Not before the computer has fetched the rest: what lies in the FIFO when it meets the halt is lost. */
	if (job.halt && !pipe[0].all && rd(CX) >> 8 & 1) {
		job.halt = 0;
		job.late = 1;
		wr(EP_IN, rd(EP_IN) | STALL);
	}
}

static void push(int w, void *at, uint32_t n, uint32_t s, uint32_t sector)
{
	struct pipe *p = &pipe[w];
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
 * which is then longer than the computer allows (all of it found on a real player: tools/usbtest.py stop). */
static void stop(void)
{
	for (uint32_t t = cycles(); rd(CHANNEL(1)) >> 8 & 511 && cycles() - t < CYCLES_PER_MS / 20;)
		; /* a packet is just being fetched: no sector is torn */
	wr(DMA_ON, 0);
	wr(DMA_ON, 1);
	wr(DMA_DONE, FLAGS(0) | FLAGS(1));
	for (uint32_t f = 0; f < 4; f++)
		wr(FIFO_COUNT + 4 * f, TOGGLE);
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
	uint32_t n = rd(FIFO_COUNT + 8) & 0x7ff;
	memset(room->wrapper, 0, 32);
	if (n)
		push(1, room->wrapper, n, NONE, 0);
}

/* The endpoints, as they are after the computer has chosen a configuration, or none */
static void endpoints(int on)
{
	uint32_t size = rd(CTL) & HIGH ? 512 : 64;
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
	gap = now - look_t;
	look_t = now;
	if (!in)
		silent_t = tries = 0;
	if (traffic.back_t) {
		usb_off();
		if ((int32_t)(now - traffic.back_t) >= 0)
			traffic.back_t = 0;
	} else if (in && !USB_IS_ON && now - off_t > 100) { /* usbdev.c has switched it off: the DMA did not bring a request */
		away(LONGER_MS);
	} else if (silent_t && (int32_t)(now - silent_t) > SILENT_MS) {
		silent_t = 0;
		if (USB_IS_ON && !(rd(WHAT2) & 2) && ++tries < 4) /* the computer is awake, but nothing of what it says is heard */
			away(LONGER_MS);
	}
	if (!in || !USB_IS_ON)
		off_t = now;
	pipes();
}

/* The computer begins afresh: that has happened since the last look. The controller has forgotten its address by itself, but a transfer that
 * waited goes on. */
static void afresh(void)
{
	endpoints(0);
	drives[OWN_DRIVE].held = drives[CARD_DRIVE].held = 0;
	silent_t = clock_ms() | 1;
	if (traffic.back_t && gap < 15) /* this still goes on, so it has not asked anything yet: a new start at once */
		away(0);
}

/* ---- the control pipe, as far as it differs from usbdev.c */
static uint8_t told[36], serial[16];

static uint32_t describe(uint32_t kind, uint32_t which)
{
	static const uint8_t config[32] = { 9, 2, 32, 0, 1, 1, 0, 0xc0, 250, 9, 4, 0, 0, 2, 8, 6, 0x50, 0, 7, 5, 0x81, 2, 0, 2, 0, 7, 5, 2, 2, 0, 2, 0 };
	int high = (rd(CTL) & HIGH) != 0;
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
static int request(const uint32_t *ask)
{
	if (!ask) {
		afresh();
		return 0;
	}
	silent_t = tries = 0;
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
		} else if (!wedged) {
			wr(r, rd(r) | TOGGLE);
			wr(r, rd(r) & ~(uint32_t)(STALL | TOGGLE));
			if (r == EP_IN && job.late) {
				job.late = 0;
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
	int card = s->page & 1, r = card ? write ? sd_write(at, n, p) : sd_read(at, n, p) : write ? nand_write(at, n, p) : nand_read(at, n, p);
	if (!r && !write)
		s->here |= run(i, n);
	if (r && card) /* is it still there? */
		card_t = clock_ms() - CARD_MS;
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

/* What is new in it goes to its storage. The flash takes a page as a whole, so the rest of it comes along. */
static void save(struct slot *s)
{
	uint32_t bits = s->fresh;
	int unit = s->page & 1, bad = 0;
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
	best->turn = ++turns;
	return best;
}

static void flush(void)
{
	for (struct slot *s = slot; s < slot + SLOTS; s++)
		if (s->fresh && !s->way)
			save(s);
}

int usb_lend(int on)
{
	static uint8_t lent; /* or wanted: that counts as if something were on its way, so no other page comes to this place */
	struct slot *s = &slot[2];
	s->way = (uint8_t)(s->way + on - lent);
	lent = (uint8_t)on;
	if (s->way > on) {
		if (clock_ms() - last_t > LEND_MS) { /* the computer sleeps, or does not fetch it for some other reason: it has to ask for it again */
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

#define NO(key, why) (-((key) << 8 | (why))) /* refused: what the computer gets to hear when it asks */

/* Returns how many bytes of b answer the command, or job has the sectors that are to be moved. */
static int carry_out(struct drive *d, const uint8_t *c, uint8_t *b)
{
	uint32_t at = be32(c + 2), n = (uint32_t)c[7] << 8 | c[8], all = d->all >> d->twice;
	switch (c[0]) {
	case 0x03: /* what was wrong? */
		b[0] = 0x70;
		b[2] = d->key;
		b[7] = 10;
		b[12] = d->why;
		d->key = d->why = 0;
		return 18;
	case 0x12: /* who is there? */
		if (c[1] & 1)
			return NO(5, 0x24);
		memcpy(b, "\0\x80\x02\x02\x1f\0\0\0Nocturne", 16);
		memcpy(b + 16, d == drives ? "Player          " : "Card            ", 16);
		memcpy(b + 32, VERSION, 4);
		if (b[35] == '.')
			b[35] = ' ';
		return 36;
	case 0x1b: /* eject, or take it in again */
		if (!(c[4] & 1))
			flush();
		if (c[4] & 2) {
			d->out = !(c[4] & 1);
			d->held = d->open = d->lost = 0;
		}
		return 0;
	}
	if (!all || d->out)
		return NO(2, 0x3a);
	if (d->news) {
		d->news = 0;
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
	case 0x00: case 0x2f:
		return 0;
	case 0x1a: /* can it be written? */
		b[0] = 3;
		b[2] = d->locked ? 0x80 : 0;
		return 4;
	case 0x5a:
		b[1] = 6;
		b[3] = d->locked ? 0x80 : 0;
		return 8;
	case 0x23: /* how large is it? */
		b[3] = 8;
		put32(b + 4, all);
		b[8] = 2;
		b[10] = (uint8_t)(2 << d->twice);
		return 12;
	case 0x25:
		put32(b, all - 1);
		b[6] = (uint8_t)(2 << d->twice);
		return 8;
	case 0xa8: case 0xaa:
		n = be32(c + 6);
		__attribute__((fallthrough));
	case 0x28: case 0x2a:
		if (at >= all || n > all - at)
			return NO(5, 0x21);
		if (c[0] & 2 && d->locked)
			return NO(7, 0x27);
		if (c[0] & 2 && d->lost)
			return NO(3, 0x0c);
		job.phase = c[0] & 2 ? TAKE : GIVE;
		job.sure = c[0] & 2 && c[1] & 8;
		job.at = at << d->twice;
		job.n = n << d->twice;
		return 0;
	}
	return NO(5, 0x20);
}

/* A wrapper has come: what does the computer want, and does it expect what the command does? If not, no more is moved than both have in
 * mind, and the status tells it that they do not agree. */
static void command(void)
{
	note(CAME, came);
	memcpy(&cbw, room->wrapper, 31);
	const uint8_t *c = cbw.c;
	int in = cbw.flags >> 7, r;
	uint32_t want = cbw.want, n;
	int right = came == 31 && cbw.sign == 0x43425355 && cbw.unit < DRIVES && cbw.length - 1u < 16;
	came = 0;
	if (!right) {
		refuse();
		return;
	}
	struct drive *d = &drives[cbw.unit];
	traffic.torn = 0; /* it goes on */
	memset(&job, 0, sizeof(job));
	memset(room->small, 0, sizeof(room->small));
	job.unit = cbw.unit;
	uint8_t e = epoch;
	r = carry_out(d, c, (uint8_t *)room->small);
	if (e != epoch) /* while something was written the computer has begun afresh */
		return;
	if (r < 0) {
		job.status = 1;
		job.n = 0;
		d->key = (uint8_t)(-r >> 8);
		d->why = (uint8_t)-r;
	}
	if (r > 0) {
		n = c[0] == 0x25 ? 8 : c[0] < 0x20 ? (uint32_t)c[3] << 8 | c[4] : (uint32_t)c[7] << 8 | c[8]; /* it may ask for less */
		n = least(least((uint32_t)r, n), want);
		if (want && !in)
			job.status = 2;
		else if (n)
			push(0, room->small, job.moved = n, NONE, 0);
	} else if (job.n) {
		int gives = job.phase == GIVE;
		n = least(job.n, want / 512);
		if (n < job.n || in != gives)
			job.status = 2;
		job.n = in == gives ? n : 0;
		if (gives) {
			reader.times = reader.at == job.at && reader.unit == job.unit ? (uint8_t)least(reader.times + 1u, 9) : 0;
			reader.unit = job.unit;
			reader.at = job.at + job.n;
		}
	}
	job.phase = in || !want ? GIVE : TAKE;
	job.waste = in ? 0 : want - job.n * 512;
}

/* All of it is done: the status. If the computer expects more than it got, it has to be told so first, unless a packet that is not full
 * has done that. */
static void finish(void)
{
	struct drive *d = &drives[job.unit];
	uint8_t e = epoch;
	if (job.sure)
		flush();
	if (e != epoch)
		return;
	if (job.sure && d->lost) {
		job.status = 1;
		d->key = 3;
		d->why = 0x0c;
	}
	uint32_t *csw = room->csw;
	csw[0] = 0x53425355;
	csw[1] = cbw.tag;
	csw[2] = cbw.want - job.moved;
	csw[3] = job.status;
	note(STATUS, job.status | (uint32_t)d->key << 8 | (uint32_t)d->why << 16);
	int less = csw[2] && cbw.flags & 0x80 && !(job.moved % (rd(CTL) & HIGH ? 512 : 64));
	job.phase = READY;
	if (less)
		job.halt = 1;
	else
		push(0, csw, 13, NONE, 0);
}

/* The next page of what the computer reads or writes. 0 = there is no room for it yet */
static int next_page(void)
{
	struct drive *d = &drives[job.unit];
	uint32_t at = job.at + d->shift, i = at % PAGE, n = least(PAGE - i, job.n), all;
	uint8_t e = epoch;
	int gives = job.phase == GIVE;
	struct slot *s = place(at / PAGE << 1 | job.unit);
	if (!s || e != epoch)
		return e != epoch;
	if (gives) {
		all = reader.times ? ~0u << i : run(i, n); /* who reads on needs the rest of the page as well */
		if (!have(s, all) && !have(s, run(i, n)) && e == epoch) {
			job.status = 1;
			job.n = 0;
			d->key = 3;
			d->why = 0x11;
		}
		if (e != epoch || !job.n)
			return 1;
		job.moved += n * 512;
		traffic.given += n;
	} else {
		traffic.taken += n;
		traffic.taken_t = clock_ms();
		d->open = 1;
	}
	traffic.t = clock_ms();
	job.at += n;
	job.n -= n;
	push(!gives, s->at + i * 512, n * 512, (uint32_t)(s - slot), i);
	return 1;
}

/* ---- what is done while the computer does not wait for it */

static int waits(void)
{
	for (struct slot *s = slot; s < slot + SLOTS; s++)
		if (s->fresh)
			return 1;
	return 0;
}

/* Pages that are complete are written at once, others when it is quiet, or when too many of them wait. 1 = one was written */
static int write_some(int quiet)
{
	struct slot *old = 0;
	int n = 0;
	for (struct slot *s = slot; s < slot + SLOTS; s++) {
		if (!s->fresh || s->way)
			continue;
		if (s->fresh == whole(s->page)) {
			save(s);
			return 1;
		}
		n++;
		if (!old || s->turn < old->turn)
			old = s;
	}
	if (!old || !(quiet || n > SLOTS - 2 || clock_ms() - old->since > 1500))
		return 0;
	save(old);
	return 1;
}

/* Somebody who reads on gets the next pages from memory. 1 = one was read */
static int read_ahead(void)
{
	uint32_t at = reader.at + drives[reader.unit].shift;
	if (reader.times < 2)
		return 0;
	for (uint32_t k = 0; k < SLOTS - 2; k++, at += PAGE) {
		uint32_t page = at / PAGE << 1 | reader.unit;
		if (first_of(page) + PAGE > drives[reader.unit].all)
			return 0;
		struct slot *s = place(page);
		if (!s)
			return 0;
		if (!(whole(page) & ~s->here))
			continue;
		if (!have(s, ~0u))
			reader.times = 0;
		return 1;
	}
	return 0;
}

static void look_at_card(void)
{
	struct drive *d = &drives[CARD_DRIVE];
	if (clock_ms() - card_t < CARD_MS)
		return;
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
		d->lost = 0; /* that was on the one before */
	}
	card_t = clock_ms();
}

int usb_work(void)
{
	wdt_feed();
	if (!usb_powered()) /* what was ejected is there again for the next computer, and takes something again */
		drives[OWN_DRIVE].out = drives[CARD_DRIVE].out = drives[OWN_DRIVE].lost = drives[CARD_DRIVE].lost = 0;
	if (came) {
		command();
		return 1;
	}
	if (job.phase != READY) {
		if (job.n && next_page())
			return 1;
		if (!job.n && !pipe[1].all) {
			if (job.waste)
				push(1, room->wrapper, least(job.waste, sizeof(room->wrapper)), NONE, 0);
			else
				finish();
			return 1;
		}
	} else if (traffic.there && !wedged && !(pipe[0].all | pipe[1].all) && rd(WHAT1) & 0x30) {
		fetch();
		return 1;
	}
	int quiet = !usb_powered() || !traffic.there || traffic.asleep || clock_ms() - last_t > 60;
	if (write_some(quiet))
		return traffic.busy = 1;
	traffic.busy = job.phase != READY || waits();
	if (job.phase != READY)
		return 1;
	if (read_ahead())
		return 1;
	look_at_card();
	return traffic.there && clock_ms() - last_t < 3; /* it will hardly take longer until the next one comes */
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
	room->rows = room->freed = room->refused = 0;
	for (int i = 0; i < SLOTS; i++) {
		slot[i].at = place[i];
		slot[i].page = ~0u;
	}
	d->all = nand_closed() ? 0 : nand_sectors;
	d->locked = !nand_writable();
	d->shift = (uint8_t)(-nand_block(0) % PAGE);
	const uint8_t *b = slot[0].at;
	uint32_t id = 0;
	if (d->all && !nand_read(0, 1, slot[0].at)) {
		d->twice = b[11] == 0 && b[12] == 4;
		id = le32(b + 67); /* the number that its file system got when it was made */
	}
	for (int i = 0; i < 16; i++)
		serial[i] = (uint8_t)digit[(i < 8 ? id : d->all) >> (28 - 4 * (i & 7)) & 15];
	card_t = clock_ms() - CARD_MS;
	look_at_card();
	drives[CARD_DRIVE].news = 0;
	away(APART_MS); /* the computer has to notice first that something else was there before */
	usb_off();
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

void usb_end(void)
{
	usb_off();
	pipes(); /* nothing is under way any more */
	usb_drive = 0;
	feed_also = 0;
	usb_lend(0);
	flush();
	lose(OWN_DRIVE);
	lose(CARD_DRIVE);
}
