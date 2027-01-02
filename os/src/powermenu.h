#ifndef A02_POWERMENU_H
#define A02_POWERMENU_H
#include <stdint.h>

/* Modal POWER screen (hold Back ~2 s), or the question whether a computer may take over (usb_wish in usbdev.h). Returns 0 on
 * cancel: the caller must redraw. Power off does not return (on USB power it waits for the cable). */
int powermenu(void);
/* The row that somebody chooses in the power menu (P_OFF), or when a computer has come to the other end of the cable (P_COPY): the first
 * is 0. -1 = nobody has, for so long, or something else comes first. */
enum { P_OFF, P_LOCK, P_STAY, P_ROWS, P_COPY = P_ROWS, P_CHARGE, P_ALL };
int power_choose(int first);
void power_sleep(int quiet); /* switch off without asking; quiet: without lighting up a dark screen */
void store_rests(void);      /* the last thing before any restart: the built-in storage is in order */
void power_repair(int unseen); /* a new start for the sake of the built-in storage (nand.h). unseen: nobody is looking, and it stays dark */
int power_leave(int usb);    /* 1 = USB recovery, 0 = the original system. Returns only if it was called off (0) */

#endif
