/* What goes on whatever the player is waiting for. */
#include "hw.h"

/* Weak: tests without them get a null symbol and skip it. */
void audio_pump(void) __attribute__((weak));    /* audio.c: the sound queue */
void guard_look(void) __attribute__((weak));    /* guard.c: the headphone jack */
void wdt_poll(uint32_t from) __attribute__((weak)); /* power.c: the emergency escape and the health record */
void steps_poll(void) __attribute__((weak));    /* steps.c: the motion sensor */
void usb_poll(void) __attribute__((weak));      /* usbdev.c: a computer at the cable */
void (*feed_also)(void);

void wdt_feed(void)
{
	WD_CTL |= 1;
	if (audio_pump)
		audio_pump();
	if (feed_also)
		feed_also();
	if (guard_look)
		guard_look();
	if (steps_poll)
		steps_poll();
	if (usb_poll)
		usb_poll();
	if (wdt_poll)
		wdt_poll((uint32_t)(uintptr_t)__builtin_return_address(0));
}
