/* The buttons, during work that lasts longer than a short press and does not look at them: such a press would not be seen (keys.c). For a
 * program that includes this: glance_begins(), then glance() in feed_also, which wdt_feed() calls. That only reads two registers. To wait
 * until a contact is at rest, as keys_poll() does, would change the processor's clock in the middle of a transfer. What was pressed and let
 * go meanwhile comes with the next keys_poll(); that sees everything else by itself. */
#ifndef A02_GLANCE_H
#define A02_GLANCE_H
#include "keys.h"
#include "lcd.h" /* clock_ms() */

static uint8_t glance_down;  /* the button that is down; 255 = the work has just begun */
static uint8_t glance_was;   /* the one that was down for long enough. On the way from and to it the wire passes through others */
static uint32_t glance_t;    /* since when; 0 = since before the work */

static void glance(void)
{
	uint32_t v = REG(PMU_BASE + 0x64) & 0x3ff, now = clock_ms();
	uint8_t k = REG(PMU_BASE + 0x2c) & 2 ? KEY_PLAY : v < 50 ? KEY_NEXT : v < 256 ? KEY_PREV : v < 336 ? KEY_MENU : v < 512 ? KEY_DOWN : v < 624 ? KEY_BACK : KEY_NONE;
	if (k == glance_down)
		return;
	if (glance_t && now - glance_t > 20)
		glance_was = glance_down;
	glance_t = glance_down == 255 ? 0 : now | 1;
	glance_down = k;
	if (k || !glance_was)
		return;
	if (!key_inject)
		key_inject = keys_lock ? KEY_LOCKED : glance_was;
	glance_was = 0;
}

/* 0 = a button is down just now. Work of seconds should wait for it: keys_poll() would take the press for a long one */
static int glance_begins(void)
{
	glance_down = 255;
	glance_t = glance_was = 0;
	glance();
	return !glance_down;
}

#endif
