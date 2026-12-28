/* Proves that the watchdog restarts the player: arms it, then spins without feeding it. Interrupts
 * stay on, so if nothing happens the host can still reach the loader over USB. */
#include "hw.h"

void *main(void)
{
	wdt_arm();
	for (;;)
		;
}
