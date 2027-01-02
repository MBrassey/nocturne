/* The player as two drives at a computer, its own storage and the card (usbdisk.c), for the program that shows it (usbapp.c). */
#ifndef A02_USBDISK_H
#define A02_USBDISK_H
#include <stdint.h>

enum { OWN_DRIVE, CARD_DRIVE, DRIVES };
extern struct drive {
	uint32_t all;     /* its sectors, of 512 bytes; 0 = there is nothing */
	uint16_t wrong;   /* what was with the last command, for the computer to ask: NO() in usbdisk.c */
	uint8_t twice;    /* the computer sees blocks of 1024 bytes */
	uint8_t shift;    /* the first page of the flash begins so many sectors before it */
	uint8_t locked;   /* it can only be read */
	uint8_t news;     /* it is another one than the computer knows */
	uint8_t lost;     /* something could not be written that the computer believes to be there */
	uint8_t held;     /* the computer has it in use: not all of them say so */
	uint8_t out;      /* the computer has ejected it */
	uint8_t open;     /* the computer has written to it, and has not let go of it since: it may have more */
} drives[DRIVES];

extern struct traffic {
	uint32_t given, taken; /* sectors to and from the computer since the start */
	uint32_t t, taken_t;   /* when the last of them went, and the last of those that it writes (clock_ms()) */
	uint32_t back_t;       /* until then the player stays away from the computer, though the cable is in: see away() in usbdisk.c. Or 0 */
	uint8_t there;         /* a computer uses the player as a drive */
	uint8_t asleep;        /* ..and is asleep, or has let go of it */
	uint8_t busy;          /* it waits for an answer, or something is still to be written */
	uint8_t stands;        /* it is awake, but in the middle of something nothing has moved for some seconds */
	uint8_t torn;          /* something that the computer wrote was broken off, and it has not said a word since */
	uint8_t failed;        /* something could not be written that the computer believed to be there. Who shows it takes it away */
} traffic;

/* What happens only when it begins and when it ends is a file of its own (NOCCOPY0APP): the program is nearly as large as it may be. usbapp.c reads it
 * to where all pictures are made, so nothing of it may draw. What answers the questions of the computer (ASKS) and what rings meanwhile
 * (usbalarm.c) are another one (NOCCOPY1APP). It has the memory behind the last page of the drives, where a song would be, from before usb_begin()
 * until after usb_end(). */
#ifdef SIM
#define BEGINS
#define BEGINS_CONST
#define ASKS
#define ASKS_CONST
#else
#define ASKS         __attribute__((section(".usb_asks")))
#define ASKS_CONST   __attribute__((section(".usb_asks_const")))
#define BEGINS       __attribute__((noinline, section(".usb_once")))
#define BEGINS_CONST __attribute__((section(".usb_once_const")))
#endif
void usb_begin(void); /* a part of that. Nothing else may use the storages from now on */
int usb_work(void);   /* some of what the computer wants, for a few ms. 1 = go on at once */
void usb_alone(int on); /* while usb_work() is not called, wdt_feed() does all of it: the power menu is on show */
int usb_lend(int on); /* the sound of an alarm gets shared_buf, the place of one page of four, or gives it back. 0 = not yet, but soon */
void usb_end(void);   /* they are free again, after disk_forget() (library.h) */

#endif
