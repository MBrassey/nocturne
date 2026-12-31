/* The installer's part on the player: pictures on its screen, the maker's programs called with a time limit, and the
 * registers, which the computer cannot reach by itself (tools/screen.py). Loaded next to the maker's USB loader and storage driver, where neither of them has anything
 * (panel.ld), and called between two pieces of the transfer, never during one.
 *
 * The screen and the storage chip share the data wires (pads 0-7, 8, 10, 11). So the pads are handed
 * back exactly as they were, the processor clock is left alone, and nothing else is touched that the
 * driver uses. */
#include "lcd.h"
#include "watch.h"

enum { DRAW, SCREEN_ON, GUARD_ON, GUARD_OFF, CALL, RESTART, PEEK, POKE };
extern const struct job {
	uint32_t what;                     /* SCREEN_ON: draw as well, on a screen that is switched on first */
	union {
		struct { uint16_t x, y, w, h; }; /* w = 0: only the light */
		struct { uint32_t program, hundredths; };
		struct { uint32_t address, value; };
	};
} job;
extern const uint8_t pixels[]; /* big-endian RGB565 */

/* Nothing is known of the clocks here but that the processor has at least 48 MHz: 1.17 ms each then. */
void delay(uint32_t units)
{
	for (uint32_t u = 0; u < units; u++) {
		wdt_feed();
		for (volatile uint32_t i = 0; i < 0x1400; i++)
			;
	}
}

static const uint8_t pads[] = { 0, 1, 2, 3, 4, 5, 6, 7, PIN_LCD_RS, PIN_LCD_RD, PIN_LCD_WR };

/* The loader reads the bytes that `at` leads to. */
static uint8_t answer[16] __attribute__((aligned(4))) = "panel"; /* [5]: the watchdog was as asked already; [8]: what PEEK found */
static const struct { const void *at; uint32_t size; } result = { answer, sizeof(answer) };

static void send(void)
{
	const uint8_t *p = pixels;
	lcd_lock();
	lcd_window(job.x, job.y, job.x + job.w - 1, job.y + job.h - 1);
	LCDC_CTL = (LCDC_CTL & 0xe7cfff37u) | 0x40;
	for (int n = job.w * job.h; n; n--, p += 2) {
		LCDC_FIFO = px((uint16_t)(p[0] << 8 | p[1]));
		for (int i = 0; i < 10; i++) /* time for the pixel to leave, as the clock is not slowed */
			(void)LCDC_CTL;
	}
	lcd_unlock();
}

/* Nocturne goes to USB recovery with its picture on the screen, and the light on. A restart switches both off. */
static int screen_on(void)
{
	return (PAD_CFG(PIN_LCD_CE) & 0x1f) == 2 && (PAD_CFG(PIN_BACKLIGHT) & 0x1f) == 0x10;
}

/* After a restart nothing holds the wire that tells the screen whether the shared ones are meant for it. */
static void unselect(void)
{
	if (screen_on())
		return;
	GPIO_OUT(PIN_LCD_CE) |= GPIO_BIT(PIN_LCD_CE);
	PAD_CFG(PIN_LCD_CE) = (PAD_CFG(PIN_LCD_CE) & ~0x1fu) | 0x40;
}

/* The watchdog: the loader feeds it, a program that hangs does not. The loader does that by reading the register,
 * changing it and writing it back, and one call in five comes in the middle of that: then the old setting is back right
 * afterwards. So the answer says whether it was as asked already, and tools/screen.py asks until it was. */
static void guard(int on)
{
	uint32_t was = WD_CTL;
	if (on)
		wdt_arm();
	else
		WD_CTL = 0; /* as the maker's chip check leaves it */
	answer[5] = !((was ^ WD_CTL) >> 1); /* the lowest bit is the feeding */
}

/* Never comes back, so nobody feeds the watchdog or changes it any more. The computer sees at once that USB is gone. */
static void __attribute__((noreturn)) restart(void)
{
	RMU_CTL &= ~0x10000u;
	RMU_CTL &= ~0x8000u;
	WD_CTL = (WD_CTL & ~0x2eu) | 0x11; /* the shortest time, as in power_restart() */
	for (;;)
		;
}

__attribute__((section(".entry"), used)) const void *panel(void)
{
	uint32_t was[sizeof(pads)];
	switch (job.what) {
	case GUARD_ON:
		guard(1);
		watch_ready();
		unselect();
		return &result;
	case GUARD_OFF:
		guard(0);
		return &result;
	case CALL:
		return watch_call(job.program, job.hundredths);
	case RESTART:
		restart();
	case POKE:
		REG(job.address) = job.value;
		return &result;
	case PEEK:
		*(uint32_t *)(void *)(answer + 8) = REG(job.address);
		return &result;
	}
	for (unsigned i = 0; i < sizeof(pads); i++)
		was[i] = PAD_CFG(pads[i]);
	if (job.what == SCREEN_ON && !screen_on()) {
		PAD_CFG(PIN_LCD_CE) &= ~0x40u;
		lcd_init();
		delay(150); /* the processor may run faster here than those waits were made for */
	}
	for (unsigned i = 0; i < sizeof(pads); i++)
		PAD_CFG(pads[i]) = (was[i] & ~0x1fu) + 2;
	if (job.w)
		send();
	else
		backlight_on(7);
	for (unsigned i = 0; i < sizeof(pads); i++)
		PAD_CFG(pads[i]) = was[i];
	return &result;
}
