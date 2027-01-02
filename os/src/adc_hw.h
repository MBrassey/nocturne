/* The sound input, as far as the microphone (adc.c) and the radio (radio_hw.c) both need it: its registers, and how it is switched
 * on. Each has this for itself, as only one of them is in memory. */
#ifndef A02_ADC_HW_H
#define A02_ADC_HW_H
#include "hw.h"
#include "lcd.h" /* delay() */

#define ADC_BASE   0xc0181000
#define ADC(o)     REG(ADC_BASE + (o))
enum {
	ADC_CTL = 0x00,      /* bit 0 left, 1 right */
	ADC_REG04 = 0x04,
	ADC_FIFO_CTL = 0x08,
	ADC_FIFO = 0x18,
	ADC_LEFT = 0x24,     /* [6:0]: how much louder */
	ADC_RIGHT = 0x28,
	ADC_INPUTS = 0x34,   /* [3:0] what is heard left, [7:4] right: 4 the microphone, or the radio's left side, 5 its right one */
	ADC_REG38 = 0x38,
	ADC_MICROPHONE = 0x3c,
	ADC_ANALOG = 0x44,   /* [11:8]: how much louder the microphone is, before that */
	ADC_REG48 = 0x48,
	ADC_REG4C = 0x4c
};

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
	uint32_t v = RATE_IN & 0xfffffc38u;
	RATE_IN = v | fam44 << 6 | half << 4 | i | 0x33000000;
	return 0;
}

/* Input and output share the analog part, which is off after a start. Without it nothing is ever converted, and the DMA
 * never ends. */
static int adc_power(uint32_t hz)
{
	SOUND_SUPPLY = (SOUND_SUPPLY & ~0x20u) | 0x40;
	for (volatile int i = 0; i < 0x14; i++)
		;
	SOUND_RESET = (SOUND_RESET & ~4u) | 4; /* audio block out of reset */
	SOUND_PLL = (SOUND_PLL & ~0x1fu) | 0x1c; /* AUDIOPLL */
	SOUND_PLL_2 = (SOUND_PLL_2 & ~0x1fu) | 0x14;
	delay(20);
	SOUND_RESET |= 1;  /* ADC out of reset */
	SOUND_CLOCKS |= 1; /* ADC clock */
	return adc_rate(hz);
}

#endif
