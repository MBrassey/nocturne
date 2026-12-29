/* Power off / reboot (sequences copied from stock firmware; see docs/DEVELOPING.md "Power"). */
#ifndef A02_POWER_H
#define A02_POWER_H

/* Reboot into the boot ROM's USB recovery mode (ADFU, 10d6:10d6), ready for `make run`.
 * Stock udisk.ap adfu_reboot: RAM[0x130000] = 0xADF0ADF0, then WD_CTL = 0x5F. */
void power_reboot_adfu(void) __attribute__((noreturn));
/* Restarts into whatever the player starts by itself. */
void power_restart(void) __attribute__((noreturn));
/* The same, with a note asking for the original system. */
void power_reboot_stock(void) __attribute__((noreturn));
/* Stock config.ap power-off: cuts the PMU enable. Returns only if the board is still
 * running afterwards, i.e. on USB power: it then goes off when USB is unplugged. */
void power_off(void);

/* Run by wdt_feed(): keeps the health record; Back held ~8 s, then let go -> power_restart(). */
void wdt_poll(void);

#endif
