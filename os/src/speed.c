/* How fast the processor runs: what it has to do is measured, and the speed follows, whatever kind of song or picture that is.
 * 96 MHz are usual. 144 take the same voltage: the same work costs as much and is done in two thirds of the time. 192 take a
 * higher one, so they are only for sound that could not be decoded in time otherwise. Waiting costs next to nothing (clock.c). */
#include "hw.h"
#include "crash.h"
#include "usbdev.h"

/* At 96 MHz, and once the display is set up: that counts on it, and until now nothing changes, nor does USB go on.
 * A player that has stopped working at a high speed gets on without one, until it has been switched off in the usual way. */
AT_START void speed_start(void)
{
	effort.from = cycles();
	effort.time[RESTING] = 0;
	effort.least = effort.speed = MHZ_96;
	effort.most = (LAST->how == RAN || LAST->how == FAULT) && LAST->speed > MHZ_96 ? MHZ_96 : MHZ_192;
}

/* Is this work too much for a speed s? limit: 7 * s for 3/4 of the time. If it runs faster now, a little less is too much already: so it
 * does not go to and fro. */
static int too_much(uint32_t work, uint32_t time, int limit)
{
	return (work >> 8) * 8 * effort.speed > (time >> 8) * (uint32_t)(limit - effort.speed);
}

#define THREE (78 * CYCLES_PER_MS) /* pieces of the sound, 26 ms each at 44.1 kHz */

/* The speed that the sound alone has needed since the last look. Three pieces count together: where frames are longer than those, two in a
 * row may have twice the usual work. But what is already too much for three is certain before they are complete. */
static int needed(void)
{
	int to = effort.least, complete = effort.sound > THREE - 18 * CYCLES_PER_MS;
	while (to < effort.most && too_much(effort.time[DECODING], complete ? effort.sound : THREE, 7 * to))
		to++;
	if (complete)
		effort.time[DECODING] = effort.sound = 0;
	if (to > effort.need)
		effort.need = (uint8_t)to;
	return effort.need;
}

/* Then the queue of the sound is not filled any further: that would never end, and nobody would come to look. */
int speed_too_low(void)
{
	return needed() > effort.speed;
}

/* Not while a picture or data of the card are on their way, over the processor's bus, or one of the storages has its clock from the same PLL:
 * who asks for USB comes from wdt_feed(), so perhaps from the middle of that, and asks again soon.
 * USB goes off before: it can only be on if the sound needs more than 144 MHz now. Never for nothing: a computer that is just greeting the
 * player finds nobody, and needs 20 s until it asks again. */
static void go(int to)
{
	if (to == effort.speed || DMA_RUNS(DMA_DISPLAY) || DMA_RUNS(DMA_CARD) || (STORAGE_CLOCK | CARD_CLOCK) & 0x300)
		return;
	usb_off();
	effort.speed = (uint8_t)cpu_speed(to);
	if (effort.speed < to)
		effort.most = effort.speed; /* it does not get that voltage */
}

/* For moving pictures at the start, without waiting until it is seen that they need it. Later it goes down by itself. */
AT_LIGHT void speed_hurry(void)
{
	if (effort.most > MHZ_96)
		go(MHZ_144);
}

/* Often. If the sound needs a higher speed it gets that at once. If all work together
 * takes more than 0.69 of the time it gets 144 MHz after a quarter of a second: pictures that wait for the sound leave no more than that
 * free (shell/main.c). Down it goes when less would have done for 3 s, or from 192 for 10 s: USB does not come and go between two songs. But if
 * the player is to be a drive there is no music, and it goes down at once. */
void speed_look(void)
{
	uint32_t now = cycles(), all = now - effort.from, work = all - effort.time[RESTING];
	int to = needed();
	if (!effort.speed || (to <= effort.speed && all < 250 * CYCLES_PER_MS))
		return;
	if (to == MHZ_96 && to < effort.most && too_much(work, all, 13))
		to++;
	effort.work[effort.speed - MHZ_96] += work >> 12;
	effort.from = now;
	effort.time[RESTING] = effort.need = 0;
	effort.time[DECODING] /= 2; /* a higher speed does the same work in less, and a song may have ended before three pieces were complete */
	if (to < effort.speed && !usb_drive && ++effort.calm < (effort.speed > MHZ_144 ? 40 : 12))
		return;
	effort.calm = 0;
	if (to != effort.speed)
		go(to);
}

/* USB asks before it goes on, and once more without the cable: the speed has to stay while it is on. So it is 144 MHz then. That takes the
 * usual voltage, and is enough for all but very few songs. While one of these plays, a computer does not see the player.
 * If nobody has looked for 10 s it copies many files, or is caught in something. Then it goes to that speed here, as a computer may be the
 * only way out.
 * A player that only looks switched off has nothing to do: it stays at 96 (power.c). */
int speed_for_usb(int in)
{
	effort.least = !in ? MHZ_96 : effort.most < MHZ_144 ? effort.most : MHZ_144;
	if (!in || REC->how != RAN)
		return in;
	if (effort.speed && effort.speed != effort.least && cycles() - effort.from > 10000 * CYCLES_PER_MS) {
		effort.time[DECODING] = effort.need = 0; /* whatever has played is over */
		go(effort.least);
	}
	return effort.speed && effort.speed == effort.least;
}
