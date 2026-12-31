#ifndef A02_WATCH_H
#define A02_WATCH_H
#include <stdint.h>

/* Calling a program that may never end, or crash, from inside the loader's USB interrupt (watch.c). */
void watch_ready(void);                                         /* once, one interrupt earlier */
const void *watch_call(uint32_t program, uint32_t hundredths);  /* what it returned, or a struct { at, size } of the report */

/* Where the program was when its time was over; tools/flash.py keeps it in a file. */
extern struct report {
	char what[8];              /* "HUNG" */
	uint32_t ticks, exc, sp;   /* hundredths of a second it had; how it was interrupted; its stack pointer */
	uint32_t fault[4];         /* 3 = it crashed, 15 = time over; then the processor's own notes on a crash */
	uint32_t saved[8];         /* r0-r3, r12, lr, pc, psr */
	uint32_t kept[8];          /* r4-r11 */
	uint32_t storage[24];      /* registers of the storage controller */
	uint32_t dma[8];           /* its DMA channel */
	uint32_t pads[48], pins[2]; /* what every pin is set to; the levels */
	uint32_t clocks[16];
	uint32_t stack[128];
} report;

#endif
