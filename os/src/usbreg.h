/* The USB controller: a Faraday FOTG210 with a DMA channel for each FIFO. Its registers are public: Linux has a driver for the older form
 * (fotg210-udc), and Bouffalo Lab describes the newer one for its BL616 (usb_v2_reg.h). For usbdev.c, which has the control pipe, and
 * usbdisk.c with the two others. */
#ifndef A02_USBREG_H
#define A02_USBREG_H
#include "hw.h"

#ifdef SIM
uint32_t sim_usb(uint32_t o); /* a model of the controller: os/host/usbhw.c */
void sim_usb_set(uint32_t o, uint32_t v);
const void *sim_memory(uint32_t at);
uint32_t sim_at(int channel, const void *p, uint32_t n); /* where the model finds it */
#define rd sim_usb
#define wr sim_usb_set
#define MEMORY(at) sim_memory(at)
#define AT(channel, p, n) sim_at(channel, p, n)
#else
static inline uint32_t rd(uint32_t o) { return REG(0xc0140000u + o); }
static inline void wr(uint32_t o, uint32_t v) { REG(0xc0140000u + o) = v; }
#define MEMORY(at) ((const void *)(at))
#define AT(channel, p, n) ((uint32_t)(p))
#endif

enum { HOST = 0x3c, CTL = 0x100, ADDR = 0x104, TEST = 0x108, LINE = 0x114, CX = 0x120, IDLE = 0x124, WHAT0 = 0x144, WHAT1 = 0x148, WHAT2 = 0x14c,
	EP_IN = 0x160, EP_OUT = 0x184, /* endpoint 1 to the computer, 2 from it */
	EP_FIFO = 0x1a0, EP_FIFO2 = 0x1a4, FIFO_EP = 0x1a8, FIFO_HOW = 0x1ac, FIFO_COUNT = 0x1b0,
	PORTS = 0x1c0, OLD_DMA = 0x1c8, PORT = 0x1d0, DMA = 0x300, DMA_DONE = 0x328, DMA_ON = 0x330, LPM = 0x334, LPM_WHAT = 0x338 };
enum { HIGH = 0x40 };                       /* CTL: the fast one of both speeds */
enum { CONFIGURED = 0x80 };                 /* ADDR */
enum { DONE = 1, REFUSE = 4, CLEAR = 8, EMPTY = 0x20 }; /* CX */
enum { STALL = 0x800, TOGGLE = 0x1000 };    /* EP_IN, EP_OUT; TOGGLE also empties a FIFO (FIFO_COUNT) */

#endif
