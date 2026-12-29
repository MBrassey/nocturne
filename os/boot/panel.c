/* Pictures on the player's screen while the computer installs (tools/screen.py). Loaded next to the maker's
 * USB loader and storage driver and called between two pieces of the transfer, never during one.
 *
 * The screen and the storage chip share the data wires (pads 0-7, 8, 10, 11). So the pads are handed
 * back exactly as they were, the processor clock is left alone, and nothing else is touched that the
 * driver uses. Its memory ends below 0x130000. */
#include "lcd.h"

#define JOB ((const struct job *)0x132c00)
#define PIXELS ((const uint8_t *)0x133000) /* up to 0x137000; big-endian RGB565 */
struct job { uint32_t start; uint16_t x, y, w, h; }; /* start: 1 = switch the screen on first, 2 = only arm the watchdog, 3 = only switch it off */

static const uint8_t pads[] = { 0, 1, 2, 3, 4, 5, 6, 7, PIN_LCD_RS, PIN_LCD_RD, PIN_LCD_WR };

/* The loader reads the bytes that `at` leads to. */
static const uint8_t done[16] = "panel";
static const struct { const void *at; uint32_t size; } result = { done, sizeof(done) };

static void send(const struct job *j)
{
	const uint8_t *p = PIXELS;
	lcd_lock();
	lcd_window(j->x, j->y, j->x + j->w - 1, j->y + j->h - 1);
	LCDC_CTL = (LCDC_CTL & 0xe7cfff37u) | 0x40;
	for (int n = j->w * j->h; n; n--, p += 2) {
		LCDC_FIFO = px((uint16_t)(p[0] << 8 | p[1]));
		for (int i = 0; i < 10; i++) /* time for the pixel to leave, as the clock is not slowed */
			(void)LCDC_CTL;
	}
	lcd_unlock();
}

__attribute__((section(".entry"), used)) const void *panel(void)
{
	uint32_t was[sizeof(pads)];
	if (JOB->start == 2) { /* the loader feeds it; a program of the maker that hangs does not */
		wdt_arm();
		return &result;
	}
	if (JOB->start == 3) { /* as the maker's chip check leaves it */
		WD_CTL = 0;
		return &result;
	}
	for (unsigned i = 0; i < sizeof(pads); i++)
		was[i] = PAD_CFG(pads[i]);
	if (JOB->start) {
		lcd_init();
		delay(150); /* the processor may run faster here than those waits were made for */
	}
	for (unsigned i = 0; i < sizeof(pads); i++)
		PAD_CFG(pads[i]) = (was[i] & ~0x1fu) + 2;
	if (JOB->w)
		send(JOB);
	else
		backlight_on(7);
	for (unsigned i = 0; i < sizeof(pads); i++)
		PAD_CFG(pads[i]) = was[i];
	return &result;
}
