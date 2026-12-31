/* Reads a part of the picture that is on the display right now out of the display's own memory (tools/shot.py). For USB
 * recovery, where Nocturne's last picture stays on the screen; called between two transfers. The display's controller is
 * held in reset there: it is started, the display itself is not, or the picture would be gone. The wires are shared with
 * the storage chip, so they are handed back exactly as they were, like everything else. */
#include "lcd.h"

#define PIXELS ((uint8_t *)0x121000) /* 3 bytes each: red, green, blue */
#define FREE   0x10000000u           /* in LCDC_CTL: the display is not meant */
extern const struct { uint32_t y, rows; } job;

static const uint8_t pads[] = { 0, 1, 2, 3, 4, 5, 6, 7, PIN_LCD_RS, PIN_LCD_RD, PIN_LCD_WR, PIN_LCD_CE };
static struct { const void *at; uint32_t size; } result; /* what the loader sends to the computer */

/* Nothing is known of the processor's clock here: this is enough at the highest one. */
static void pause(uint32_t n)
{
	for (volatile uint32_t i = 0; i < n; i++)
		;
}

static void command(uint32_t c)
{
	LCDC_CTL = (LCDC_CTL & 0xe7ffff3fu) | 1;
	LCDC_FIFO = c;
	(void)LCDC_CTL;
	pause(200);
}

static void range(uint32_t c, uint32_t first, uint32_t last)
{
	const uint32_t v[] = { 0, first, 0, last };
	command(c);
	LCDC_CTL = (LCDC_CTL & 0xe7efff3fu) | 0x100040;
	for (int i = 0; i < 4; i++) {
		LCDC_REG10 = 0;
		LCDC_FIFO = v[i];
		(void)LCDC_CTL;
		pause(200);
	}
}

__attribute__((section(".entry"), used)) const void *shot(void)
{
	const uint32_t rmu = RMU_CTL, dev = CMU_DEVCLKEN, clk = CMU_LCDCLK, n = LCD_W * job.rows * 3;
	uint32_t was[sizeof(pads)];
	CMU_LCDCLK = (clk & ~0x30fu) | 15; /* the slowest: the display is slower at reading than at writing */
	CMU_DEVCLKEN = dev | 0x2001;
	RMU_CTL = rmu | 0x2000;
	pause(100);
	const uint32_t reg8 = LCDC_REG08, regc = LCDC_REG0C, reg10 = LCDC_REG10, ctl = LCDC_CTL;
	LCDC_REG08 = 0;
	LCDC_REG0C = 0;
	LCDC_CTL = FREE | 1;
	for (unsigned i = 0; i < sizeof(pads); i++) {
		was[i] = PAD_CFG(pads[i]);
		PAD_CFG(pads[i]) = (was[i] & ~0x1fu) + 2;
	}
	PAD_CFG(PIN_LCD_CE) = (PAD_CFG(PIN_LCD_CE) & 0xffff8fffu) | 0x2000;
	pause(200);

	LCDC_CTL &= ~FREE;
	range(0x2a, 0, LCD_W - 1);
	range(0x2b, job.y, job.y + job.rows - 1);
	command(0x2e); /* read */
	pause(400);
	LCDC_CTL = (LCDC_CTL & 0xe7dfff3fu) | 0x40;
	const volatile uint8_t *from = (const volatile uint8_t *)&LCDC_FIFO;
	(void)*from; /* the first one is none of the picture */
	pause(20);
	for (uint32_t i = 0; i < n; i++) {
		PIXELS[i] = *from;
		pause(6);
	}
	LCDC_CTL |= FREE;

	pause(100);
	for (unsigned i = 0; i < sizeof(pads); i++)
		PAD_CFG(pads[i]) = was[i];
	LCDC_REG08 = reg8;
	LCDC_REG0C = regc;
	LCDC_REG10 = reg10;
	LCDC_CTL = ctl;
	RMU_CTL = rmu;
	CMU_DEVCLKEN = dev;
	CMU_LCDCLK = clk;
	result.at = PIXELS;
	result.size = n;
	return &result;
}
