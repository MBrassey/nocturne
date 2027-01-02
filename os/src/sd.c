/* microSD cards of every size, with the steps and the timing of the original system. Data goes through DMA channel 4. */
#include "sd.h"
#include "crash.h"
#include "lcd.h" /* delay() */
#include "player.h"

#define SDC(o)      REG(0xc0160000 + (o))
#define SD_CTL      SDC(0x00) /* bit7 enable, bit6 data, [1:0] bus width (1 = 4-bit) */
#define SD_CMDCTL   SDC(0x04) /* [6:0] what goes: enum below, [23:16] timing, bit7 go/busy, 0xbf000000 data xfer */
#define SD_STAT     SDC(0x08) /* errors: bit 15 no data, 4 no answer, 2 the card got wrong data, 1 wrong data came, 0 a wrong answer */
#define SD_ERRORS   0x8017
#define SD_CMD      SDC(0x0c)
#define SD_ARG      SDC(0x10)
#define SD_RSP0     SDC(0x14)
#define SD_RSP1     SDC(0x18)
#define SD_RSP2     SDC(0x1c)
#define SD_RSP3     SDC(0x20)
#define SD_FIFO_ADDR 0xc0160028
#define SD_BLKSZ    SDC(0x2c)
#define SD_BLKCNT   SDC(0x30)

/* where the card hangs. Drive strength: 5 for the clock, 3 for the others */
static const uint8_t pin_clk = 30, pin_cmd = 32, pin_d[4] = { 33, 29, 28, 27 };

/* the card, as sd_init() has found it */
enum { CHANCES = 5, PROVEN };
static struct card {
	uint32_t address;         /* as the commands want it; 0 = it has none yet */
	uint8_t shift;            /* what it calls a sector: its number (0), or its first byte (9). That is for cards up to 2 GB */
	uint8_t timing;           /* how much later data go out, and above that how much later they are taken over */
	uint8_t fast;             /* data at 48 MHz. Commands always go by the crystal: the processor's speed may change meanwhile (speed.c) */
	uint8_t maker;            /* not every one's cards can be told that: is_fast() */
	uint8_t counts;           /* it can be told how many blocks are wanted: transfer_once(). PROVEN = that works; else so often it may still fail */
} card;

/* the open transfer: sd_flow() */
static struct {
	uint32_t next;            /* the sector that it goes on with; 0 = none is open */
	uint8_t writes;
	uint8_t late;             /* one could not keep everything, and nobody knows that yet */
} flow;

static uint32_t silent;       /* since when the card does not answer (cycles(), odd). 0 = the last time it did */
static uint32_t well_t;       /* when it was there last and did what it was asked for (clock_ms()) */
static uint8_t alone;         /* it is started in the middle of a transfer: again() */
uint32_t sd_sectors, sd_id, sd_retries, sd_errors;
uint8_t sd_locked;

/* What goes over the lines: a command with its answer, which has the name that it has in the standard for cards (R1B: a card may be busy after it. 0x40: some
 * more clocks follow, 0x20: there is no checksum); nothing but clocks; or data, with a command or, in an open transfer, without */
enum { NO_ANSWER = 0x60, R1 = 0x41, R1B = 0x43, R2 = 0x42, R3 = 0x61, CLOCKS = 0x68 };
enum { READS = 4, WRITES, READS_ON, WRITES_ON };

/* What the card says that it is at (the standard's tran, data and rcv): it waits for a command, or for the end of a transfer */
enum { READY = 4, SENDS, TAKES };
static uint32_t state_of(uint32_t r) { return r >> 17 & 15; }

/* What went wrong; 0 = nothing. And in tens the step at which, if that was in sd_init() */
enum { BAD_ANSWER = 1, BAD_READ, BAD_WRITE, SILENT, NO_DATA, NEVER_READY, STUCK = 9, CUT_OFF = 11, NOT_KEPT };
enum { STEP_WAKE = 10, STEP_NAME = 20, STEP_ADDRESS = 30, STEP_SIZE = 40, STEP_TIMING = 50, STEP_CHOOSE = 60 };

static int sd_status(void)
{
	uint32_t s = SD_STAT;
	if (!(s & SD_ERRORS))
		return 0;
	return s & 0x8000 ? NO_DATA : s & 0x10 ? SILENT : s & 1 ? BAD_ANSWER : s & 4 ? BAD_WRITE : BAD_READ;
}

/* Longest waits. A card may take 100 ms to find data and 250 to 500 ms to write it. */
#define CMD_MS   500
#define READ_MS  1000
#define WRITE_MS 3000
#define KNOCK_MS 150 /* after a knock the contacts may be away for some ms: so long is a card asked again that does not answer */

/* The controller or its DMA is done with a command or transfer; -1 = not within `ms`. */
static int wait_clear(volatile uint32_t *reg, uint32_t bit, uint32_t ms)
{
	uint32_t t0 = cycles();
	for (uint32_t i = 0; *reg & bit; i++) {
		if ((i & 0xff) == 0) {
			wdt_feed();
			if (cycles() - t0 > ms * CYCLES_PER_MS)
				return -1;
		}
	}
	return 0;
}

/* After an error with data, or if it still waits for something, the controller begins afresh, as the maker's driver for Linux lets it: what a
 * transfer has left in its FIFO must not go out in front of the next one, nor a command come while it waits. */
static void afresh(void)
{
	uint32_t on = SD_CTL;
	RMU_CTL &= ~(1u << 2);
	delay(1);
	RMU_CTL |= 1u << 2;
	SD_CTL = 0x80;
	SD_CTL = on;
}

static int wait_cmd(uint32_t cmd, uint32_t arg, uint32_t type, uint32_t ms)
{
	SD_ARG = arg;
	SD_CMD = cmd;
	SD_CMDCTL = type | (uint32_t)card.timing << 16 | 0x80;
	if (wait_clear(&SD_CMDCTL, 0x80, ms)) {
		afresh();
		return STUCK;
	}
	int err = sd_status();
	silent = err == SILENT ? silent ? silent : cycles() | 1 : 0;
	return err;
}
static int sd_cmd(uint32_t cmd, uint32_t arg, uint32_t type) { return wait_cmd(cmd, arg, type, CMD_MS); }

/* The next command is one of those that have a number of their own behind this */
static int app_cmd(void) { return sd_cmd(55, card.address, R1); }

/* The end of a transfer. If all went well the card may be busy after that for as long as after any write: some are for more than half a second. */
static int stop(uint32_t ms) { return wait_cmd(12, 0, R1B, ms); }

/* a new card wants at least 74 clocks before the first command */
static void sd_init_clocks(void)
{
	SD_CMDCTL = CLOCKS | 0xaf0000 | 0x80;
	for (int i = 0; i < 200 && (SD_CMDCTL & 0x80); i++)
		delay(1);
}

static void sd_hw_init(void)
{
	CMU_DEVCLKEN |= 1u << 2 | 1;
	RMU_CTL &= ~(1u << 2);
	delay(2);
	RMU_CTL |= 1u << 2;
	PAD_CFG(pin_clk) = 0x804 | 5u << 12;
	PAD_CFG(pin_cmd) = 0x804 | 3u << 12;
	for (int i = 0; i < 4; i++)
		PAD_CFG(pin_d[i]) = 0x804 | 3u << 12;
	CARD_CLOCK = 0x41; /* slow identification clock */
	SD_CTL |= 0x80;
	SD_CMDCTL = (SD_CMDCTL & 0xff00ffffu) | 0xaf0000;
	SD_CTL &= 0xfffffeffu; /* controller index 0 */
}

static int ocr_ready(void)
{
	uint32_t r = SD_RSP1;
	if (!(r & 0x80))
		return 0;
	if (r & 0x40)
		card.shift = 0;
	return 1;
}

static uint32_t card_state(void)
{
	return sd_cmd(13, card.address, R1) ? 0xff : state_of(SD_RSP0);
}

/* between the buffer and the controller's FIFO */
static void dma_setup(uint32_t buf, uint32_t len, int write)
{
	DMA_WORD(DMA_CARD, CH_GO) &= ~1u;
	CHANNELS_DONE = 1u << DMA_CARD;
	CHANNELS_DONE = 0x10000u << DMA_CARD;
	CHANNELS_CALL &= ~(1u << DMA_CARD);
	CHANNELS_CALL &= ~(0x10000u << DMA_CARD);
	DMA_WORD(DMA_CARD, CH_KIND) = write ? 0x8500 : 0x85;
	DMA_WORD(DMA_CARD, CH_FROM) = write ? buf : SD_FIFO_ADDR;
	DMA_WORD(DMA_CARD, CH_TO) = write ? SD_FIFO_ADDR : buf;
	DMA_WORD(DMA_CARD, CH_BYTES) = len;
}

/* R1 card status: bit16 = READY_FOR_DATA, [20:17] = CURRENT_STATE. What a card could not keep, though it took it without an
 * error (it is worn out, or protected in part), it says in its next answer and in no other: that may be the last command's.
 * After a knock it hears nothing for a moment. Then it goes on with the transfer it was at (5, 6) until it hears a 12.
 * `mute`: the 12 just before this got no answer. If the card has not heard it, it still waits for data (6), or has taken it for a mistake (bit
 * 22 of what it says). Otherwise it has said something that nobody has heard: that may have been that it could not keep everything.
 * 0 = ready, and all is kept; 1 = not all; -1 = it is not ready within `ms`, or does not answer. */
static int wait_ready(uint32_t ms, int mute)
{
	uint32_t t0 = cycles(), lost = 0;
	for (int asked = 0, err;;) {
		uint32_t r = SD_RSP0, state = state_of(r);
		lost |= (r & 0x38000000) | (SD_RSP1 & 0x64);
		if (asked && mute) {
			lost |= state != TAKES && !(r & 1u << 30);
			mute = 0;
		}
		if (asked && r >> 16 & 1 && state == READY)
			return lost != 0;
		if (asked)
			delay(1);
		if (cycles() - t0 >= ms * CYCLES_PER_MS)
			return -1;
		int ends = asked && (state == SENDS || state == TAKES);
		asked = !ends;
		while ((err = ends ? stop(CMD_MS) : sd_cmd(13, card.address, R1))) {
			if (err != SILENT || cycles() - silent >= KNOCK_MS * CYCLES_PER_MS)
				return -1;
			delay(4);
			mute |= ends;
			ends = 0;
			asked = 1;
		}
	}
}

/* Waits for a started transfer. The channel is always left off: late data must not reach memory
 * that is used for something else by then. */
static int finish(uint32_t ms)
{
	int err = 0;
	if (wait_clear(&SD_CMDCTL, 0x80, ms))
		err = STUCK;
	else if (!(SD_STAT & SD_ERRORS) && wait_clear(&DMA_WORD(DMA_CARD, CH_GO), 1, ms))
		err = CUT_OFF; /* the card stopped */
	DMA_WORD(DMA_CARD, CH_GO) &= ~1u;
	return err ? err : sd_status();
}

/* A command with data, in blocks of `size` bytes; or without a command, what an open transfer goes on with */
static int move(uint32_t cmd, uint32_t arg, uint32_t size, uint32_t count, void *buf, int write)
{
	SD_CTL |= 0x40;
	dma_setup((uint32_t)buf, count * size, write);
	SD_BLKCNT = count;
	SD_BLKSZ = size;
	SD_ARG = arg;
	SD_CMD = cmd;
	/* Without a command: after a fresh one the card would never take the data */
	SD_CMDCTL = ((cmd ? READS : READS_ON) + (uint32_t)write) | (uint32_t)card.timing << 16 | 0xbf000000;
	DMA_WORD(DMA_CARD, CH_GO) |= 1;
	if (card.fast) /* 96, 144 or 192 MHz by 2, 3 or 4. None of them changes until it has the crystal's again */
		CARD_CLOCK = 0x200 | ((COREPLL - 1) & 0x7f) / 8;
	SD_CMDCTL |= 0x80;
	int err = finish(write ? WRITE_MS : READ_MS);
	if (err)
		afresh();
	if (card.fast)
		CARD_CLOCK = 0;
	return err;
}

/* The 12, and what the card says then. 0 = it is ready, and has kept everything */
static int stopped(uint32_t ms)
{
	int bad = stop(ms);
	return (bad && bad != SILENT) || wait_ready(ms, bad);
}

/* The end of an open transfer. Only now the card says whether it could keep all of it: sd_end() hands that on. */
static void end(uint32_t ms)
{
	if (!flow.next)
		return;
	flow.next = 0;
	if (!flow.writes)
		stop(ms);
	else if (stopped(ms)) {
		flow.late = 1;
		REC->card_errors = ++sd_errors;
	}
}

int sd_end(void)
{
	end(WRITE_MS);
	int was = flow.late;
	flow.late = 0;
	return was;
}

/* A transfer of its own; or one that stays open, or goes on; or what has failed once more, as one of its own */
enum { ONCE_MORE = -1, SINGLE, FLOWS };
static int transfer_once(uint32_t lba, uint32_t count, void *buf, int write, int how)
{
	if (how != FLOWS || flow.next != lba || flow.writes != write)
		end(WRITE_MS);
	/* Blocks have no number: if a contact for data is away while one goes by, nobody misses it, and the next one is taken for it. A card that has
	 * been told how many are wanted stops by itself after them, and then one is missing at the end */
	int counted = (how == SINGLE ? card.counts : how == ONCE_MORE && card.counts == PROVEN) && count > 1 && !write && !sd_cmd(23, count, R1);
	int err = move(flow.next ? 0 : (write ? 24 : 17) + (how == FLOWS || count > 1), lba << card.shift, 512, count, buf, write);
	if (how == FLOWS) {
		if (!err || flow.next) /* if the first piece fails nothing else is in it, and that one comes again */
			flow.next = lba + count;
		flow.writes = (uint8_t)write;
		return err;
	}
	if (counted && !err) { /* it can: where one error is the next is not far, so what is read again is counted from now on, too */
		card.counts = PROVEN;
	} else if (err || !write) {
		if (count > 1)
			stop(err ? CMD_MS : WRITE_MS);
	} else if (count > 1 ? stopped(WRITE_MS) : wait_ready(WRITE_MS, 0)) /* wait out internal programming */
		err = NOT_KEPT;
	return err;
}

/* So long may a card still be busy after an error: it may have been nothing but slow. But three seconds are enough for all of it. */
static uint32_t patience(uint32_t t0)
{
	uint32_t ms = (cycles() - t0) / CYCLES_PER_MS;
	return ms < WRITE_MS - CMD_MS ? WRITE_MS - ms : CMD_MS;
}

/* A knock can also take the card's supply away for a moment. Then it has forgotten even its address, and does not answer until it is started anew.
 * That is done here, and nobody else has to know, if all was well less than two seconds before `t`: so quickly nobody takes it to a computer, changes
 * something, and puts it back. What an open transfer had written may be lost: end() has seen to that. 1 = it goes on */
#define AWAY_MS 2000
static int again(uint32_t t)
{
	uint32_t id = sd_id;
	if (!silent || t - well_t > AWAY_MS)
		return 0;
	alone = 1;
	int err = sd_init();
	alone = 0;
	if (sd_id != id) /* whoever asks for it hears that it has gone, and starts the other one. Until then nobody gets anything from that, or into it */
		sd_sectors = 0;
	return !err && sd_sectors;
}

/* After an error, the i-th from 0 on: from the second one on with a slower clock, which stays until the card is started anew. 48 MHz are given up at
 * once: they are for what never fails. And the card ends what it was at. */
static void recover(int i, uint32_t t0)
{
	end(patience(t0));
	card.counts -= card.counts > 0 && (card.counts < PROVEN || i > 1); /* the last try goes without */
	sd_retries++;
	if (card.fast)
		card.fast = 0;
	else if (i)
		CARD_CLOCK = (CARD_CLOCK << 2 | 3) & 15; /* 24, 6, 1.5 MHz */
	stop(CMD_MS);
	wait_ready(patience(t0), 0);
}

/* A marginal card or contact gives the odd CRC error: retry before reporting a failure. Writing the same blocks again is harmless. */
static int transfer(uint32_t lba, uint32_t count, void *buf, int write, int how)
{
	uint32_t t = clock_ms(), phase = REC->phase;
	int err = 1; /* it is not done yet */
	if (!sd_sectors)
		return err;
	PHASE(PH_CARD);
	if (card.counts && !card.fast && !write) /* there has been an error, so there may be more: an open transfer cannot be counted, one of its own can */
		how = SINGLE;
	do {
		uint32_t t0 = cycles();
		/* Three tries with a block that is missing at the end cost a second each, and then there has to be time for the fourth */
		for (int i = 0; err && i < 4 - write && cycles() - t0 < (write ? WRITE_MS : 3 * READ_MS + 500) * CYCLES_PER_MS; i++) {
			err = transfer_once(lba, count, buf, write, how);
			if (err) {
				recover(i, t0);
				how = ONCE_MORE;
			}
		}
	} while (err && again(t));
	if (err)
		REC->card_errors = ++sd_errors;
	else
		well_t = clock_ms();
	PHASE(phase);
	return err;
}

int sd_read(uint32_t lba, uint32_t count, void *buf) { return transfer(lba, count, buf, 0, SINGLE); }
int sd_write(uint32_t lba, uint32_t count, const void *buf) { return transfer(lba, count, (void *)buf, 1, SINGLE); }
int sd_flow(uint32_t lba, uint32_t count, void *buf, int write) { return transfer(lba, count, buf, write, FLOWS); }

/* Only this card answers to the address it was given. But first an open transfer ends: what is wrong with it is said in one answer only. */
int sd_here(void)
{
	uint32_t t = clock_ms();
	end(WRITE_MS);
	if (!sd_sectors || (wait_ready(CMD_MS, 0) < 0 && !again(t)))
		return 0;
	well_t = clock_ms();
	return 1;
}

/* Nearly every card takes up to 50 MHz once it has been asked to, with the steps of the original system: which rules does it know (from 1.10
 * on it can be asked), can it, do it. Its data come earlier after the clock's edge then.
 * And does it know how to count? That it has to show once with its first sector. Two makers are left out, as in Linux: some of their cards hang then. */
static int is_fast(void)
{
	uint8_t b[512] __attribute__((aligned(4)));
	if (app_cmd() || move(51, 0, 8, 1, b, 0) || !(b[0] & 15))
		return 0;
	if (b[3] & 2 && card.maker != 0x09 && card.maker != 0x27) {
		if (!sd_cmd(23, 1, R1) && !move(18, 0, 512, 1, b, 0) && card_state() == READY)
			card.counts = CHANCES;
		else
			stop(CMD_MS);
	}
	if (move(6, 0x00ffff01, 64, 1, b, 0) || !(b[13] & 2) || move(6, 0x80ffff01, 64, 1, b, 0) || (b[16] & 15) != 1)
		return 0;
	card.timing = 0x58;
	return !sd_cmd(13, card.address, R1);
}

/* It hears that there is somebody, and is asked until it is ready: that may take a second */
static int wake(void)
{
	sd_init_clocks();
	sd_cmd(0, 0, NO_ANSWER);
	sd_init_clocks();
	sd_cmd(8, 0x1aa, R1);
	for (int tries = 50; tries; tries--) {
		int err;
		if ((err = app_cmd()) || (err = sd_cmd(41, 0x40ff8000, R3)))
			return STEP_WAKE + err;
		if (ocr_ready())
			return 0;
		delay(40);
		if (!alone) /* a song from the player's own storage goes on meanwhile, but one from the card might ask for this one */
			player_fill();
	}
	return NEVER_READY;
}

/* Who it is, and what address it wants to be called by */
static int meet(void)
{
	int err = sd_cmd(2, 0, R2);
	if (err)
		return STEP_NAME + err;
	uint32_t maker = SD_RSP3;
	card.maker = (uint8_t)(maker >> 24);
	sd_id = SD_RSP0 ^ SD_RSP1 ^ SD_RSP2 ^ maker; /* maker, model, serial number */
	err = sd_cmd(3, 0, R1);
	if (err)
		return STEP_ADDRESS + err;
	card.address = ((SD_RSP0 >> 24) + (SD_RSP1 << 8)) << 16;
	return 0;
}

/* Its description: how many sectors it has, and whether they can be written */
static int measure(void)
{
	int err = sd_cmd(9, card.address, R2);
	if (err)
		return STEP_SIZE + err;
	uint32_t low = SD_RSP1, high = SD_RSP2;
	sd_locked = SD_RSP0 >> 12 & 3;
	if (card.shift) { /* up to 2 GB */
		uint32_t pieces = ((high & 0x3ff) << 2 | low >> 30) + 1, factor = low >> 15 & 7, block = high >> 16 & 15;
		sd_sectors = pieces << (factor + 2 + block - 9);
	} else {
		uint32_t last = (high & 0x3f) << 16 | low >> 16;
		sd_sectors = (last + 1) * 1024 - (last == 0x3fffff); /* 2 TB, but for one sector */
	}
	return 0;
}

/* From now on it is the one that is meant, with four wires for data and the fastest clock it takes */
static int connect(void)
{
	card.timing = 0x68;
	int err = sd_cmd(13, card.address, R1);
	if (err)
		return STEP_TIMING + err;
	CARD_CLOCK = 10; /* 2 MHz */
	if (card_state() != READY) {
		sd_cmd(7, card.address, R1B);
		if (card_state() != READY)
			return STEP_CHOOSE;
	}
	sd_cmd(16, 512, R1);
	if (!app_cmd() && !sd_cmd(6, 2, R1B))
		SD_CTL = (SD_CTL & 0xfffffffcu) | 1;
	CARD_CLOCK = 0; /* the crystal's 24 MHz: every card takes up to 25. Whatever it delivers comes with a checksum */
	card.fast = (uint8_t)is_fast();
	return 0;
}

int sd_init(void)
{
	int err;
	end(WRITE_MS);
	sd_hw_init();
	card = (struct card){ .shift = 9, .timing = 0x6b };
	sd_sectors = 0;
	if ((err = wake()) || (err = meet()) || (err = measure()) || (err = connect()))
		return err;
	well_t = clock_ms();
	return 0;
}
