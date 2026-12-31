/* The microphone (input 4, one channel), set up as the original system does it. */
#include "adc.h"
#include "adc_hw.h"

static int running, pending;

int adc_open(uint32_t hz, uint32_t analog, uint32_t digital)
{
	if (adc_power(hz))
		return -1;
	/* the microphone */
	ADC(0x44) |= 0x4000000;
	ADC(0x44) |= 0x2a;
	/* to the left channel */
	REG(CMU_BASE + 0x80) |= 0x1000;
	ADC(0x24) = (ADC(0x24) & ~0x7fu) | 1u << 20 | 1u << 19 |
		(digital > 59 ? 59 : digital);
	ADC(0x34) = 4;
	ADC(0x00) |= 1;
	ADC(0x48) |= 0x8411a293;
	ADC(0x4c) |= 0x5f5;
	ADC(0x04) = 0;
	REG(CMU_BASE + 0x80) &= ~0xc00u;
	/* the FIFO: one channel, read by DMA */
	ADC(0x08) = 0x13;
	/* the microphone's amplifier and its gain */
	ADC(0x3c) = (ADC(0x3c) & 0xfffffec0u) | 0x100 | 0x10 | 0xc;
	ADC(0x44) = (ADC(0x44) & 0xfff8803fu) | (analog & 0xf) << 8 | 0x70080;
	/* from the FIFO to memory, and on with the next buffer by itself. Bit 20 stays 0: with it one channel never ends. */
	DMAC(4) &= ~1u;
	DMAC(0x00) = 0x40000 | 0x8b;
	DMAC(0x08) = 0xc0181000 + 0x18;
	DMAC(0x0c) = 0;
	DMAC(0x10) = 0;
	DMAC(0x18) = 0;
	running = pending = 0;
	return 0;
}

static int wait_complete(void)
{
	/* The ADC bring-up path must never hard-freeze the UI. A 4 KB recorder DMA
	 * buffer should finish in tens of ms at 24 kHz; this is intentionally very
	 * generous and reports failure instead of spinning forever if the FIFO/DMA
	 * setup is wrong for a rate or gain setting. */
	for (uint32_t i = 0; !(DMA_PEND & (1u << RDMA)); i++) {
		if (i > 12000000u)
			return -1;
		if ((i & 0xfff) == 0)
			wdt_feed();
	}
	DMA_PEND = 1u << RDMA;
	return 0;
}

int adc_done(void) { return running && pending && DMA_PEND >> RDMA & 1; }

int adc_queue(void *buf, uint32_t bytes)
{
	if (running && pending && wait_complete())
		return -1;
	DMAC(0x10) = (uint32_t)buf;
	DMAC(0x14) = 0;
	DMAC(0x18) = bytes;
	if (!running) {
		DMA_PEND = 1u << RDMA;
		DMAC(4) |= 1;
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
	DMAC(4) &= ~1u;
	DMA_PEND = 1u << RDMA;
	running = pending = 0;
	ADC(0x00) &= ~3u;
}
