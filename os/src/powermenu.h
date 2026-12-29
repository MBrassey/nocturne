#ifndef A02_POWERMENU_H
#define A02_POWERMENU_H

/* Modal POWER screen (hold Back ~2 s). Returns 0 on cancel: the caller must redraw.
 * Power off does not return (on USB power it waits for the cable). */
int powermenu(void);
void last_save(int how);     /* main.c: saves the settings and why the player goes off */
enum { SND_START, SND_RECOVERY, SND_INSTALLED };
void chime_start(int which); /* main.c: the player's own sounds */
int chime(void);             /* the next piece of it; 0 = over */
void power_sleep(void);      /* switch off without asking */
void power_leave(int usb);   /* restart: 1 = USB recovery, 0 = the original system */

#endif
