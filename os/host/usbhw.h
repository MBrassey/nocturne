/* A model of the player's USB controller, and of the wire to a computer: what each packet does, not how long it takes. It
 * is as strict as the public descriptions of the controller allow (see usbhw.c), has the traps that were found on a real player
 * (tools/usbtest.py), and complains about what a program must not do. */
#ifndef USBHW_H
#define USBHW_H
#include <stdint.h>

/* The player's side */
void uh_power(int on);                            /* its reset lines; off: everything is forgotten */
void uh_restart(void);                            /* off because the whole chip restarts: the rules of an orderly end do not count */
void uh_ram(uint32_t at, uint32_t size, void *p); /* memory that its DMA reaches */
void uh_ram_read(uint32_t at, uint32_t size, void *p); /* memory that it only reads: what it writes there is lost */
uint32_t uh_read(uint32_t offset);
void uh_write(uint32_t offset, uint32_t value);
int uh_irq(void);                                 /* its interrupt line */

/* The computer's side: one packet at a time. A toggle is the computer's own, and is changed as the computer does it. */
enum { UH_NONE = -1, UH_NAK = -2, UH_STALL = -3, UH_AGAIN = -4, UH_TOO_LONG = -5 }; /* no answer; later; refused; a packet that was there
 * before; one that is longer than it may be */
int uh_plugged(void);
int uh_high(void);                                /* the speed after the last reset */
void uh_reset(int can_do_high);
void uh_frame(void);
void uh_sleep(int on);
int uh_setup(int address, const uint8_t p[8]);
int uh_in(int address, int endpoint, int *toggle, uint8_t *to); /* how many bytes */
int uh_out(int address, int endpoint, int *toggle, const uint8_t *from, int n);
void uh_enough(int endpoint);                     /* it does not ask any more, though uh_in() had nothing for it yet */

/* The hardware as it may be, too: nothing public says so for certain. */
enum {
	UH_NO_SHORT_END = 1, /* a short packet does not end a transfer that could take more */
	UH_DEAF = 2,         /* a refused request that sends something needs its end as well, or nothing is heard until the next reset */
	UH_NO_DMA_IRQ = 4,   /* the end of a transfer is no interrupt */
	UH_NO_EMPTY = 8,     /* an endpoint cannot be told to send an empty packet */
	UH_ONE_FIFO = 16,    /* "empty" looks at one of two joined FIFOs only */
	UH_NOISE = 32,       /* a group of interrupts that nobody asked for does not end */
	UH_ONE_PACKET = 64,  /* a transfer to the control pipe does not go on behind its first packet */
	UH_STUBBORN = 128,   /* a DMA that has stopped for good does not come back when the block is switched off and on */
	UH_HOLDS = 256,      /* a transfer to the computer cannot be stopped, not even by the DMA's own switch: the DMA hangs */
	UH_DARES = 512,      /* requests may be fetched with the DMA: tools/usbtest.py tries how that goes */
};
extern int uh_quirks, uh_steps;                   /* uh_steps: packets a DMA channel moves each time somebody looks, 0 = all */
extern void (*uh_meanwhile)(void);                /* what the computer does right before the player's next look at a register; 0 = nothing */
extern int uh_hung;                               /* the DMA has stopped for good: see channel_write() */
extern int uh_deaf;                               /* it hears no request until it is switched off and on */
extern int uh_dead;                               /* its line part is dead: no computer sees it. So often it has to be switched on until that is over */
extern int uh_swallow;                            /* so many of the next packets from the computer are counted, but do not get into memory */
extern int uh_old;                                /* so often in a hundred a packet has the contents of the one before: see stays_old() */
extern int uh_stale;                              /* so have the next ones from the computer, so many, whatever else goes on */
extern unsigned uh_olds;                          /* how often that has happened */
extern unsigned uh_between[3];                    /* requests that came while the player was reading the one before: nothing of that was read, half, all */
extern int uh_complaints;
extern char uh_complaint[120];                    /* the first */
extern unsigned uh_lost;                          /* packets thrown away because of a wrong toggle */
extern unsigned uh_astray;                        /* pieces from or to memory that the DMA does not reach: nothing says so */
extern unsigned uh_cut;                           /* how often the DMA was switched off while the control pipe's channel was at work */
extern unsigned uh_swallowed;                     /* packets from the computer that got lost because of that: the channel says that they are there */
#endif
