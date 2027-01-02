/* Switching off and restarting; the register sequences are the original system's (docs/dev/start.md).
 * Sound and Bluetooth must be off already: powermenu.c. */
#ifndef A02_POWER_H
#define A02_POWER_H
#include <stdint.h>

#define PMU_WOKEN (PMU_BASE + 0x28) /* what has switched the player on, or would have since. Bits: PMU_WAKERS (power.c); 1 clears */
#define WOKEN_PLAY  3u
#define WOKEN_ALARM 16u

/* The boot ROM's USB recovery, for the installer on a computer. Needs USB power. */
void power_recovery(void) __attribute__((noreturn));
/* Restarts into whatever the player starts by itself. */
void power_restart(void) __attribute__((noreturn));
/* The same, with a note asking for the original system (ORIGINAL), or else for the installed version instead of an update (update.h). how: as in crash.h */
void power_into(int how) __attribute__((noreturn));
void power_init(void); /* first thing at a start */
int last_start(void);  /* 1 = two of the installed version have failed before. If this one does, too, the original system may be next */
void lasting(uint32_t addr, uint32_t v); /* writes to a register that stays powered while the player is off */
void rtc_keep(void);   /* after writing to the clock's: they keep it from now on */
/* Off. With the cable in: dark and charging, until the cable is out or Play starts the player again. */
void power_off(void) __attribute__((noreturn));

/* Run by wdt_feed(): keeps the health record; Back held ~8 s, then let go -> power_restart(). */
void wdt_poll(uint32_t from);

#endif
