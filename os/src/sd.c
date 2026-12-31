/* microSD cards of every size, with the steps and the timing of the original system. Data goes through DMA channel 4. */
#include "sd.h"
#include "crash.h"
#include "player.h"

#define SDC(o)      REG(0xc0160000 + (o))
#define SD_CTL      SDC(0x00) /* bit7 enable, bit6 data, [1:0] bus width (1 = 4-bit) */
#define SD_CMDCTL   SDC(0x04) /* [5:0] type, [23:16] timing, bit7 go/busy, 0xbf000000 data xfer */
#define SD_STAT     SDC(0x08) /* errors: 0x8017 */
#define SD_CMD      SDC(0x0c)
#define SD_ARG      SDC(0x10)
#define SD_RSP0     SDC(0x14)
#define SD_RSP1     SDC(0x18)
#define SD_RSP2     SDC(0x1c)
#define SD_RSP3     SDC(0x20)
#define SD_FIFO_ADDR 0xc0160028
#define SD_BLKSZ    SDC(0x2c)
#define SD_BLKCNT   SDC(0x30)
#define SD_CLKDIV   REG(CMU_BASE + 0x14) /* [3:0] div-1, [9:8] source: 0 the crystal; bit6 much slower */

#define DMA_G0      REG(0xc0070000)
#define DMA_G1      REG(0xc0070004)
#define DMA4(o)     REG(0xc0070100 + 4 * 0x100 + (o))

/* where the card hangs. Drive strength: 5 for the clock, 3 for the others */
static const uint8_t pin_clk = 30, pin_cmd = 32, pin_d[4] = { 33, 29, 28, 27 };

static uint8_t timing = 0x6b;
static uint16_t rca;
static int sdhc;
uint32_t sd_sectors, sd_id;
uint8_t sd_locked;

static int sd_status(void)
{
	uint32_t s = SD_STAT;
	if (!(s & 0x8017))
		return 0;
	if (s & 0x8000) return 5;
	if (s & 0x10) return 4;
	if (s & 1) return 1;
	if (s & 4) return 3;
	return 2;
}

/* Longest waits. A card may take 100 ms to find data and 250 to 500 ms to write it. */
#define CMD_MS   500
#define READ_MS  1000
#define WRITE_MS 3000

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

static int sd_cmd(uint32_t cmd, uint32_t arg, uint32_t type)
{
	if ((type & 0xf) == 0)
		type |= 0x20;
	if ((type & 0xf) != 4 && (type & 0xf) != 6)
		type |= 0x40;
	SD_ARG = arg;
	SD_CMD = cmd;
	SD_CMDCTL = type | (uint32_t)timing << 16 | 0x80;
	if (wait_clear(&SD_CMDCTL, 0x80, CMD_MS))
		return 9;
	return sd_status();
}

/* a new card wants at least 74 clocks before the first command */
static void sd_init_clocks(void)
{
	SD_CMDCTL = 0x00af00e8;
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
	SD_CLKDIV = 0x41; /* slow identification clock */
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
		sdhc = 1;
	return 1;
}

static uint32_t card_state(void)
{
	if (sd_cmd(13, (uint32_t)rca << 16, 1))
		return 0xff;
	return (SD_RSP0 & 0x1fffff) >> 17;
}

/* between the buffer and the controller's FIFO */
static void dma_setup(uint32_t buf, uint32_t len, int write)
{
	DMA4(4) &= ~1u;
	DMA_G0 = 0x10;
	DMA_G0 = 0x100000;
	DMA_G1 &= ~0x10u;
	DMA_G1 &= ~0x100000u;
	DMA4(0x00) = write ? 0x8500 : 0x85;
	DMA4(0x08) = write ? buf : SD_FIFO_ADDR;
	DMA4(0x10) = write ? SD_FIFO_ADDR : buf;
	DMA4(0x18) = len;
}

/* R1 card status: bit16 = READY_FOR_DATA, [20:17] = CURRENT_STATE. What a card could not keep, though it took it without an
 * error (it is worn out, or protected in part), it says in its next answer and in no other: that may be the last command's. */
static int wait_ready(uint32_t ms)
{
	uint32_t t0 = cycles(), lost = 0;
	for (int asked = 0;; asked = 1) {
		uint32_t r = SD_RSP0;
		lost |= (r & 0x38000000) | (SD_RSP1 & 0x64);
		if (asked && (r & 1u << 16) && (r & 0x1fffff) >> 17 == 4)
			return lost != 0;
		if (asked)
			delay(1);
		if (cycles() - t0 >= ms * CYCLES_PER_MS || sd_cmd(13, (uint32_t)rca << 16, 1))
			return -1;
	}
}

/* Waits for a started transfer. The channel is always left off: late data must not reach memory
 * that is used for something else by then. */
static int finish(uint32_t ms)
{
	int err = 0;
	if (wait_clear(&SD_CMDCTL, 0x80, ms))
		err = 9;
	else if (!(SD_STAT & 0x8017) && wait_clear(&DMA4(4), 1, ms))
		err = 11; /* the card stopped */
	DMA4(4) &= ~1u;
	return err ? err : sd_status();
}

static int transfer_once(uint32_t lba, uint32_t count, uint32_t buf, int write)
{
	int err;

	SD_CTL |= 0x40;
	dma_setup(buf, count * 512, write);
	SD_BLKCNT = count;
	SD_BLKSZ = 512;
	SD_ARG = sdhc ? lba : lba << 9;
	SD_CMD = (write ? 24 : 17) + (count > 1);
	/* 4 reads, 5 writes. (7 goes on with an open transfer without a new command: after a fresh CMD25 the card would never
	 * take the data.) */
	SD_CMDCTL = (write ? 5 : 4) | (uint32_t)timing << 16 | 0xbf000000;
	DMA4(4) |= 1;
	SD_CMDCTL |= 0x80;
	err = finish(write ? WRITE_MS : READ_MS);
	if (count > 1)
		sd_cmd(12, 0, 3);
	if (!err && write && wait_ready(WRITE_MS)) /* wait out internal programming */
		err = 12;
	return err;
}

uint32_t sd_retries, sd_errors;

/* A marginal card or contact gives the odd CRC error: retry before reporting a failure, from the second time on with a
 * slower clock, which stays until the card is started anew. Writing the same blocks again is harmless. */
static int transfer(uint32_t lba, uint32_t count, uint32_t buf, int write)
{
	uint32_t t0 = cycles(), phase = REC->phase;
	int err = 1;
	PHASE(PH_CARD);
	for (int i = 0; err && i < 4 - write && cycles() - t0 < (write ? 3000 : 2000) * CYCLES_PER_MS; i++) {
		err = transfer_once(lba, count, buf, write);
		if (err) {
			sd_retries++;
			if (i)
				SD_CLKDIV = (SD_CLKDIV << 2 | 3) & 15; /* 24, 6, 1.5 MHz */
			sd_cmd(12, 0, 3);
			wait_ready(CMD_MS);
		}
	}
	if (err)
		REC->card_errors = ++sd_errors;
	PHASE(phase);
	return err;
}

int sd_read(uint32_t lba, uint32_t count, void *buf) { return transfer(lba, count, (uint32_t)buf, 0); }
int sd_write(uint32_t lba, uint32_t count, const void *buf) { return transfer(lba, count, (uint32_t)buf, 1); }

/* Only this card answers to the address it was given. */
int sd_here(void) { return sd_sectors && !sd_cmd(13, (uint32_t)rca << 16, 1); }

int sd_init(void)
{
	int err, tries;

	sd_hw_init();
	sdhc = 0;
	sd_sectors = 0;
	timing = 0x6b;

	sd_init_clocks();
	sd_cmd(0, 0, 0);
	sd_init_clocks();
	sd_cmd(8, 0x1aa, 1);
	for (tries = 50; tries; tries--) {
		if ((err = sd_cmd(55, 0, 1)) != 0)
			break;
		if ((err = sd_cmd(41, 0x40ff8000, 0x21)) != 0)
			break;
		if (ocr_ready())
			break;
		delay(40);
		player_fill(); /* a card may need a second; a song from the player's own storage goes on meanwhile */
	}
	if (!tries)
		return 6;
	if (err)
		return 10 + err;
	if ((err = sd_cmd(2, 0, 2)) != 0)
		return 20 + err;
	sd_id = SD_RSP0 ^ SD_RSP1 ^ SD_RSP2 ^ SD_RSP3; /* maker, model, serial number */
	if ((err = sd_cmd(3, 0, 1)) != 0)
		return 30 + err;
	rca = (uint16_t)((SD_RSP0 >> 24) + (SD_RSP1 << 8));

	/* its description: the capacity */
	if ((err = sd_cmd(9, (uint32_t)rca << 16, 2)) != 0)
		return 40 + err;
	sd_locked = SD_RSP0 >> 12 & 3;
	if (sdhc)
		sd_sectors = ((SD_RSP1 >> 16 | (SD_RSP2 & 0x3f) << 16) + 1) * 1024;
	else { /* CSD v1 (cards up to 2 GB) */
		uint32_t c_size = (SD_RSP2 & 0x3ff) << 2 | SD_RSP1 >> 30;
		uint32_t mult = (SD_RSP1 >> 15) & 7, bl = (SD_RSP2 >> 16) & 15;
		sd_sectors = (c_size + 1) << (mult + 2 + bl - 9);
	}

	timing = 0x68;
	if ((err = sd_cmd(13, (uint32_t)rca << 16, 1)) != 0)
		return 50 + err;
	/* faster clock, 2 MHz */
	SD_CLKDIV = (SD_CLKDIV & ~0x40u & ~0xfu) | 10;

	/* select card: CMD7 until transfer state (4) */
	if (card_state() != 4) {
		sd_cmd(7, (uint32_t)rca << 16, 3);
		if (card_state() != 4)
			return 60;
	}
	sd_cmd(16, 512, 1);

	/* ACMD6: 4-bit bus */
	if (sd_cmd(55, (uint32_t)rca << 16, 1) == 0 && sd_cmd(6, 2, 3) == 0)
		SD_CTL = (SD_CTL & 0xfffffffcu) | 1;
	SD_CLKDIV = 0; /* the crystal's 24 MHz: every card takes up to 25. Whatever it delivers comes with a checksum */
	return 0;
}
