/* The buttons, during work that lasts longer than a short press and does not look at them: such a press would not be seen (keys.c). For a
 * program that includes this: glance_begins(), then glance() in feed_also, which wdt_feed() calls, and at last glance_ends(). That only reads two
 * registers. To wait until a contact is at rest, as keys_poll() does, would change the processor's clock in the middle of a transfer. What was
 * pressed and let go meanwhile comes with the next keys_poll().
 * Who is in memory only for a while says before where all of this lies: GLANCE_CODE and GLANCE_DATA. */
#ifndef A02_GLANCE_H
#define A02_GLANCE_H
#include "keys.h"
#include "lcd.h" /* clock_ms() */
#ifndef GLANCE_CODE
#define GLANCE_CODE
#define GLANCE_DATA
#endif

GLANCE_DATA static uint8_t glance_down;  /* the button that is down; 255 = the work has just begun */
GLANCE_DATA static uint8_t glance_was;   /* the one that was down for long enough. On the way from and to it the wire passes through others */
GLANCE_DATA static uint32_t glance_t;    /* since when; 0 = since before the work */

GLANCE_CODE static void glance(void)
{
	uint8_t k = (uint8_t)(REG(PMU_BASE + 0x2c) & 2 ? KEY_PLAY : ladder_key());
	if (k == glance_down)
		return;
	uint32_t now = clock_ms();
	if (glance_t && now - glance_t > 20)
		glance_was = glance_down;
	glance_t = glance_down == 255 ? 0 : not_0(now);
	glance_down = k;
	if (k || !glance_was)
		return;
	if (!key_inject) {
		key_inject = keys_lock ? KEY_LOCKED : glance_was;
		keys_again = 0;
	}
	glance_was = 0;
}

/* 0 = a button is down just now. Work of seconds should wait for it: keys_poll() would take the press for a long one */
GLANCE_CODE static int glance_begins(void)
{
	glance_down = 255;
	glance_t = glance_was = 0;
	glance();
	return !glance_down;
}

/* What is still down now has to be seen by keys_poll() before it is let go: until the next time, a picture may be drawn */
static inline void glance_ends(void)
{
	if (!key_inject)
		key_inject = (uint32_t)keys_poll();
	glance(); /* let go while that waited for the contact to be at rest */
}

#endif
