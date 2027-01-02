/* The microphone (input 4, one channel), set up as the original system does it. */
#include "adc.h"
#include "adc_hw.h"

static int running, pending;

int adc_open(uint32_t hz, uint32_t analog, uint32_t digital)
{
	if (adc_power(hz))
		return -1;
	/* the microphone */
	ADC(ADC_ANALOG) |= 0x4000000;
	ADC(ADC_ANALOG) |= 0x2a;
	/* to the left channel */
	RATE_IN |= 0x1000;
	ADC(ADC_LEFT) = (ADC(ADC_LEFT) & ~0x7fu) | 1u << 20 | 1u << 19 |
		(digital > 59 ? 59 : digital);
	ADC(ADC_INPUTS) = 4;
	ADC(ADC_CTL) |= 1;
	ADC(ADC_REG48) |= 0x8411a293;
	ADC(ADC_REG4C) |= 0x5f5;
	ADC(ADC_REG04) = 0;
	RATE_IN &= ~0xc00u;
	/* the FIFO: one channel, read by DMA */
	ADC(ADC_FIFO_CTL) = 0x13;
	/* the microphone's amplifier and its gain */
	ADC(ADC_MICROPHONE) = (ADC(ADC_MICROPHONE) & 0xfffffec0u) | 0x100 | 0x10 | 0xc;
	ADC(ADC_ANALOG) = (ADC(ADC_ANALOG) & 0xfff8803fu) | (analog & 0xf) << 8 | 0x70080;
	/* from the FIFO to memory, and on with the next buffer by itself. Bit 20 stays 0: with it one channel never ends. */
	DMA_WORD(DMA_HEARD, CH_GO) &= ~1u;
	DMA_WORD(DMA_HEARD, CH_KIND) = 0x40000 | 0x8b;
	DMA_WORD(DMA_HEARD, CH_FROM) = ADC_BASE + ADC_FIFO;
	DMA_WORD(DMA_HEARD, CH_FROM_2) = 0;
	DMA_WORD(DMA_HEARD, CH_TO) = 0;
	DMA_WORD(DMA_HEARD, CH_BYTES) = 0;
	running = pending = 0;
	return 0;
}

static int wait_complete(void)
{
	/* The ADC bring-up path must never hard-freeze the UI. A 4 KB recorder DMA
	 * buffer should finish in tens of ms at 24 kHz; this is intentionally very
	 * generous and reports failure instead of spinning forever if the FIFO/DMA
	 * setup is wrong for a rate or gain setting. */
	for (uint32_t i = 0; !(CHANNELS_DONE & (1u << DMA_HEARD)); i++) {
		if (i > 12000000u)
			return -1;
		if ((i & 0xfff) == 0)
			wdt_feed();
	}
	CHANNELS_DONE = 1u << DMA_HEARD;
	return 0;
}

int adc_done(void) { return running && pending && CHANNELS_DONE >> DMA_HEARD & 1; }

int adc_queue(void *buf, uint32_t bytes)
{
	if (running && pending && wait_complete())
		return -1;
	DMA_WORD(DMA_HEARD, CH_TO) = (uint32_t)buf;
	DMA_WORD(DMA_HEARD, CH_TO_2) = 0;
	DMA_WORD(DMA_HEARD, CH_BYTES) = bytes;
	if (!running) {
		CHANNELS_DONE = 1u << DMA_HEARD;
		DMA_WORD(DMA_HEARD, CH_GO) |= 1;
		delay(2); /* the channel has taken this over before the next one is written there */
		running = 1;
		pending = 0;
		return 0;
	}
	pending = 1;
	return 0;
}

void adc_close(void)
{
	DMA_WORD(DMA_HEARD, CH_GO) &= ~1u;
	CHANNELS_DONE = 1u << DMA_HEARD;
	running = pending = 0;
	ADC(ADC_CTL) &= ~3u;
}
