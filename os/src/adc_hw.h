/* The sound input, as far as the microphone (adc.c) and the radio (radio_hw.c) both need it: its registers, and how it is switched
 * on. Each has this for itself, as only one of them is in memory. */
#ifndef A02_ADC_HW_H
#define A02_ADC_HW_H
#include "hw.h"
#include "lcd.h" /* delay() */

#define ADC(o)     REG(0xc0181000 + (o))
#define DMA_PEND   REG(0xc0070000)
#define RDMA       5 /* 2 = sound out, 3 = built-in storage, 4 = card, 8 and 9 = Bluetooth */
#define DMAC(o)    REG(0xc0070100 + RDMA * 0x100 + (o))

static int adc_rate(uint32_t hz)
{
	static const uint8_t divs[8] = { 1, 2, 3, 4, 6, 8, 12, 0 };
	uint32_t fam44 = (hz % 11025) == 0;
	uint32_t khz = fam44 ? hz / 11025 * 11 : hz / 1000;
	uint32_t d = (fam44 ? 176 : 192) / khz, half = 0, i;
	if (d == 16 || d == 24) {
		d >>= 1;
		half = 1;
	}
	for (i = 0; i < 8 && divs[i] != d; i++)
		;
	if (i == 8)
		return -1;
	uint32_t v = REG(CMU_BASE + 0x80) & 0xfffffc38u;
	REG(CMU_BASE + 0x80) = v | fam44 << 6 | half << 4 | i | 0x33000000;
	return 0;
}

/* Input and output share the analog part, which is off after a start. Without it nothing is ever converted, and the DMA
 * never ends. */
static int adc_power(uint32_t hz)
{
	REG(PMU_BASE + 0x18) = (REG(PMU_BASE + 0x18) & ~0x20u) | 0x40;
	for (volatile int i = 0; i < 0x14; i++)
		;
	REG(0xc0000004) = (REG(0xc0000004) & ~4u) | 4; /* audio block out of reset */
	REG(0xc0000118) = (REG(0xc0000118) & ~0x1fu) | 0x1c; /* AUDIOPLL */
	REG(0xc000011c) = (REG(0xc000011c) & ~0x1fu) | 0x14;
	delay(20);
	REG(0xc0000004) |= 1;          /* ADC out of reset */
	REG(CMU_BASE + 0x0c) |= 1;     /* ADC clock */
	return adc_rate(hz);
}

#endif
