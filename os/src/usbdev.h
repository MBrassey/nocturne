/* USB beside everything else: a computer at the cable sees the player, can look into its memory, press its buttons and send it to USB
 * recovery (usbdev.c). */
#ifndef A02_USBDEV_H
#define A02_USBDEV_H
#include <stdint.h>

/* What has become of the computer's last wish: nothing, or it is done; somebody at the player minded; its drives not now, as an alarm rings,
 * something is being recorded, or a program must not be interrupted; its drives are there because it wanted them; they may go again. And what
 * waits until the player sees to it: its drives (usbapp.c); USB recovery; that at once */
enum { USB_CONTENT, USB_REFUSED, USB_RINGS, USB_RECORDS, USB_WORKS, USB_SERVES, USB_BACK, USB_DRIVES, USB_ASKS, USB_INSISTS };
extern uint8_t usb_wish;
#define USB_SERVED (usb_wish == USB_SERVES || usb_wish == USB_BACK) /* the drives are there for a program on the computer, not for a person */

void usb_poll(void); /* wdt_feed() calls it: the cable, and what the computer says */
void usb_off(void);  /* before the player leaves its system: the computer sees it go */
int usb_host(void);  /* there is a computer at the other end of the cable: a charger does not talk to the player */

/* What a program adds, or 0: usbdisk.c makes a drive of the player. It gets every request first, the eight bytes at `ask`; 1 = it has put its
 * answer into usb_answer, 0 = that is left to usbdev.c. ask = 0: the computer begins afresh.
 * Whoever changes this calls usb_off(), as the computer has to look anew. */
extern int (*usb_drive)(const uint32_t *ask);
extern struct usb_answer {
	const uint8_t *at;
	uint32_t left;  /* bytes that have not been sent yet, no more than the computer wants */
	uint32_t later; /* a transfer of that program is under way: the computer's requests have to wait for a moment */
	uint32_t freed; /* how often a packet of a request did not go through, so the DMA had to be stopped */
	uint32_t doubt; /* when that was, or when the computer gave up on a request (cycles() | 1): what comes from it then may be something else */
	uint32_t on;    /* the controller can be asked. While this is 0 nobody may touch its registers */
} usb_answer;
void usb_free(void);
extern const uint8_t usb_said[]; /* begins with what the player is: 18 bytes */

/* The four requests that only this player knows (tools/usb.py); a request's type, and its number in the second byte */
#define USB_READ     0x52c0u     /* up to 512 bytes from the address in value and index */
#define USB_KEY      0x4b40u     /* value: KEY_* */
#define USB_SHOW     0x4440u     /* value: 1 = its drives, 0 = they may go again */
#define USB_GO       0x4f4e4740u /* to USB recovery; with these numbers as value and.. */
#define USB_GO_INDEX 0x5452u     /* ..index nothing gets there by accident. One more: at once */

#endif
