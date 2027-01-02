/* Display and backlight. Commands and small pieces are written by the processor, pictures by a DMA channel, as in the original
 * system: the processor keeps its clock and its interrupts, and meanwhile there is time for the sound. */
#include "lcd.h"
#include "crash.h"
#include "player.h"

uint8_t lcd_sends;
void lcd_lock(void)   { lcd_sends = 1; LCDC_CTL &= ~0x10000000u; }
void lcd_unlock(void) { LCDC_CTL |= 0x10000000u; lcd_sends = 0; }

/* n: in cycles(), however fast the processor runs. A byte takes 0.08 us on the display's bus, and 0.33 with the slow clock. */
static void let_out(uint32_t n)
{
#ifdef ALWAYS_LIT /* ../boot/panel.c has no clock: that much and more at 48 to 144 MHz */
	for (volatile uint32_t i = 0; i < n / 6; i++)
		;
#else
	for (uint32_t t = cycles(); cycles() - t < n;)
		;
#endif
}
#define A_BYTE (CYCLES_PER_MS / 2000) /* 0.5 us: the FIFO has no flow control for the processor that we know of */
#define ALL    (CYCLES_PER_MS / 250)  /* 4 us: everything must be out before the bus switches between commands and data */

static int cmd_slow = 1;

static void lcd_cmd(uint8_t c)
{
	LCDC_CTL = (LCDC_CTL & 0xe7ffff3fu) | 1;
	LCDC_FIFO = c;
	let_out(ALL);
	if (cmd_slow)
		delay(1);
}

static void lcd_data8(const uint8_t *p, int n)
{
	LCDC_CTL = (LCDC_CTL & 0xe7efff3fu) | 0x100040;
	for (int i = 0; i < n; i++) {
		LCDC_REG10 = 0;
		LCDC_FIFO = p[i];
		let_out(A_BYTE);
	}
	let_out(ALL);
}

AT_START static void lcd_pins(void)
{
	static const uint8_t bus[] START_TABLE = { 0, 1, 2, 3, 4, 5, 6, 7, PIN_LCD_RS, PIN_LCD_RD, PIN_LCD_WR };
	for (unsigned i = 0; i < sizeof(bus); i++)
		PAD_CFG(bus[i]) = (PAD_CFG(bus[i]) & ~0x1fu) + 2;
	PAD_CFG(PIN_LCD_CE) = (((PAD_CFG(PIN_LCD_CE) & ~0x1fu) + 2) & 0xffff8fffu) | 0x2000;
}

static void lcd_clocks(void)
{
	CMU_LCDCLK = (CMU_LCDCLK & 0xfffffcf0u) | 3;
	CMU_DEVCLKEN |= 0x2000;
	CMU_DEVCLKEN |= 1;
	RMU_CTL = (RMU_CTL & ~0x2000u) | 0x2000;
	LCDC_REG08 = 0;
	LCDC_REG0C = 0;
	LCDC_CTL = 1;
}

static void lcd_reset(void)
{
	PAD_CFG(PIN_LCD_RST) = (PAD_CFG(PIN_LCD_RST) & 0xffffff60u) | 0x40;
	GPIO_SET(PIN_LCD_RST) |= GPIO_BIT(PIN_LCD_RST);
	delay(10);
	GPIO_CLEAR(PIN_LCD_RST) |= GPIO_BIT(PIN_LCD_RST);
	delay(20);
	GPIO_SET(PIN_LCD_RST) |= GPIO_BIT(PIN_LCD_RST);
	delay(60);
}

/* 0xFD = command, 0xFE = delay, 0xFF = end (the original system's table) */
static const uint8_t init_seq[] START_TABLE = {
	0xfd, 0x11, 0xfe, 0xb4, 0xfd, 0xf0, 0x11, 0xfd, 0xf4, 0xca, 0x78, 0x64,
	0xfd, 0xb1, 0x01, 0x08, 0x05, 0xfd, 0xb2, 0x01, 0x08, 0x05,
	0xfd, 0xb3, 0x01, 0x08, 0x05, 0x01, 0x08, 0x05, 0xfd, 0xb4, 0x03,
	0xfd, 0xc0, 0x28, 0x08, 0x04, 0xfd, 0xc1, 0xc0, 0xfd, 0xc2, 0x0d, 0x00,
	0xfd, 0xc3, 0x8d, 0x2a, 0xfd, 0xc4, 0x8d, 0xee, 0xfd, 0xc5, 0x07, 0xfd, 0x36, 0xc8,
	0xfd, 0xe0, 0x04, 0x22, 0x07, 0x0a, 0x2e, 0x30, 0x25, 0x2a, 0x28, 0x26, 0x2e, 0x3a, 0x00, 0x01, 0x03, 0x13,
	0xfd, 0xe1, 0x04, 0x16, 0x06, 0x0d, 0x2d, 0x26, 0x23, 0x27, 0x27, 0x25, 0x2d, 0x3b, 0x00, 0x01, 0x04, 0x13,
	0xfd, 0x3a, 0x05, 0xfd, 0x29, 0xff,
};

static void lcd_init_panel(void)
{
	lcd_lock();
	for (unsigned i = 0; i < sizeof(init_seq) && init_seq[i] != 0xff; i++) {
		if (init_seq[i] == 0xfd)
			lcd_cmd(init_seq[++i]);
		else if (init_seq[i] == 0xfe)
			delay(init_seq[++i]);
		else
			lcd_data8(&init_seq[i], 1);
	}
	lcd_unlock();
}

void lcd_window(int x0, int y0, int x1, int y1)
{
	uint8_t b[4] = { 0, (uint8_t)x0, 0, (uint8_t)x1 };
	lcd_cmd(0x2a);
	lcd_data8(b, 4);
	b[1] = (uint8_t)y0;
	b[3] = (uint8_t)y1;
	lcd_cmd(0x2b);
	lcd_data8(b, 4);
	lcd_cmd(0x2c);
}

/* RGB565 -> LCDC 16-bit FIFO format (r5<<19 | g6<<10 | b5<<3) */
uint32_t px(uint16_t c)
{
	return ((uint32_t)(c >> 11) << 19) | ((uint32_t)((c >> 5) & 0x3f) << 10) | ((uint32_t)(c & 0x1f) << 3);
}

#define LCDC_DONE REG(0xc01a0024)       /* bit 31: the last pixel is out; written back, it is cleared */

/* The processor is too fast for the FIFO, which nothing holds back: the crystal's clock, as in the original's own code for this, and
 * 1.5 us for each pixel, as with USB the clock stays. The display's clock may be the slow or the fast one. */
static void by_hand(const uint16_t *p, int n)
{
	uint32_t was = on_crystal(), t = cycles();
	LCDC_CTL = (LCDC_CTL & 0xe7cfff37u) | 0x40;
	for (; n; n--) {
		while (cycles() - t < 3 * CYCLES_PER_MS / 2000)
			;
		t = cycles();
		LCDC_FIFO = px(*p++);
		(void)LCDC_CTL;
	}
	while (cycles() - t < 3 * CYCLES_PER_MS / 1000) /* until the last one is out */
		;
	clock_back(was);
}

/* Send a block of RGB565 pixels. The DMA takes two at a time: an even number of them, at an address that can be divided by 4, in the
 * main memory. All others the processor sends, eight times as slow. A strip takes the DMA 0.5 ms; if it has not ended after a hundred
 * times as long, it is not used again until the next start. */
void lcd_blit(int x, int y, int w, int h, const uint16_t *p)
{
	uint32_t at = (uint32_t)p;
	wdt_feed(); /* keeps the sound going through long pictures */
	lcd_lock();
	lcd_window(x, y, x + w - 1, y + h - 1);
	if (REC->by_hand || w * h & 1 || at & 3 || at - 0x100000 >= 0x38000) {
		by_hand(p, w * h);
		lcd_unlock();
		return;
	}
	LCDC_CTL = (LCDC_CTL & 0xefe3f8bfu) | 0x08200081; /* 16 bits a pixel, from the DMA */
	LCDC_DONE |= 1u << 31;
	CHANNELS_DONE = 0x10001u << DMA_DISPLAY;
	DMA_WORD(DMA_DISPLAY, CH_KIND) = 0x9600; /* from the memory to the display's FIFO */
	DMA_WORD(DMA_DISPLAY, CH_FROM) = at;
	DMA_WORD(DMA_DISPLAY, CH_TO) = 0xc01a0014;
	DMA_WORD(DMA_DISPLAY, CH_BYTES) = (uint32_t)(w * h * 2);
	DMA_WORD(DMA_DISPLAY, CH_GO) |= 1;
	LCDC_CTL |= 1u << 24;
	uint32_t t = cycles(), late = 0;
	while ((DMA_WORD(DMA_DISPLAY, CH_GO) & 1 || !(LCDC_DONE >> 31)) && late < 50 * CYCLES_PER_MS) {
		late = cycles() - t; /* before the sound, which may take long itself: the next look counts */
		wdt_feed();
	}
	LCDC_DONE |= 1u << 31;
	DMA_WORD(DMA_DISPLAY, CH_GO) &= ~1u;
	if (late >= 50 * CYCLES_PER_MS) {
		REC->by_hand = clock_ms() | 1;
		RMU_CTL &= ~0x2000u; /* the controller afresh, and with its slow clock */
		lcd_clocks();
		lcd_blit(x, y, w, h, p);
	}
	lcd_unlock();
}

#ifdef ALWAYS_LIT /* the installer's program, ../boot/panel.c */
#define lcd_sleep(asleep) ((void)0)
#define steady() ((void)0)
#else
/* The panel sleeps while it is dark: that takes 15 uA instead of 0.9 mA, says its data sheet. It keeps its picture and takes new ones.
 * After each change it must have 5 ms before the next command, and 120 before the next change, or until it shows a steady picture.
 * Whoever wakes it early has time for something else until the light goes on. */
#define SELDOM __attribute__((noinline, section(".more")))
static uint32_t since;
static SELDOM void steady(void)
{
	while (clock_ms() - since < 125) {
		delay(1);
		player_fill(); /* a song that needs much has hardly more than that in memory */
	}
}

SELDOM void lcd_sleep(int asleep)
{
	static int sleeps;
	if (asleep == sleeps)
		return;
	steady();
	lcd_lock();
	lcd_cmd((uint8_t)(0x11 - asleep)); /* 0x10: sleep; 0x11: wake up */
	lcd_unlock();
	sleeps = asleep;
	since = clock_ms();
	delay(10);
}
#endif

void backlight_on(uint8_t level)
{
	if (level) {
		lcd_sleep(0);
		steady();
	}
	CMU_DEVCLKEN |= 0x2000000;
	RMU_CTL |= 0x2000000;
	CMU_PWMCLK |= 0x200;
	CMU_PWMCLK = (CMU_PWMCLK & 0xfffffe00u) | 0xf;
	PWM_PERIOD = (PWM_PERIOD & 0xffff0000u) | 0x10;
	PWM_DUTY = (PWM_DUTY & 0xffff0000u) | level;
	PWM_CTL = (PWM_CTL & 0xfffffffcu) | 0x1c;
	delay(10);
	PAD_CFG(PIN_BACKLIGHT) = (PAD_CFG(PIN_BACKLIGHT) & 0xffffff20u) | 0x10;
}

AT_START static void fast(void)
{
	cmd_slow = 0;
	CMU_LCDCLK &= ~0x30fu; /* from 6 to 24 MHz, the crystal's own: two for each byte. The original has 30 */
}

AT_START void lcd_init(void)
{
	lcd_clocks();
	lcd_reset();
	lcd_pins();
	lcd_init_panel();
	fast();
}

/* The maker's program has set the panel up just as lcd_init() does, shown the startup picture and put the light on (docs/dev/start.md).
 * Whoever goes on from there needs no reset: no black frame, no light that goes off and on again. */
AT_START int lcd_lit(void)
{
	return (PAD_CFG(PIN_BACKLIGHT) & 0x1f) == 0x10 && PWM_DUTY & 0xffff && PWM_CTL & 0x10 && CMU_DEVCLKEN & 0x2000 && RMU_CTL & 0x2000;
}

AT_START void lcd_take(void)
{
	lcd_pins();
	LCDC_REG08 = 0;
	LCDC_REG0C = 0;
	fast();
}

/* The light while it is on, without a wait; it does not go out in between. */
AT_LIGHT void backlight_level(uint8_t level) { PWM_DUTY = (PWM_DUTY & 0xffff0000u) | level; }
