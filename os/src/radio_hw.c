/* What the radio's chip is told and asked, and the way of its sound: the input's DMA writes it into a ring, the output's DMA plays
 * the ring half a turn later. Both run from the same clock, so they stay half a turn apart. */
#include <string.h>
#include "radio.h"
#include "wires.h"
#include "player.h"
#include "audio.h"
#include "adc_hw.h"

#define ADDRESS 0x20 /* reads from the 10th register on, writes from the 2nd */

int chip_write(const uint8_t *p, int n) { return wires(ADDRESS, p, n, 0, 0); }
int chip_read(uint8_t *p, int n) { return wires(ADDRESS, 0, 0, p, n); }

void chip_off(void)
{
	const uint8_t off[2] = { 0, 0 };
	for (int tries = 3; tries && !chip_write(off, sizeof(off)); tries--) /* or it stays on, unnoticed */
		;
}

/* A restart leaves the chip on, and nothing else of this file is in memory at the start: this one has a copy of what it needs (flatten). */
AT_START __attribute__((flatten)) void chip_off_start(void) { chip_off(); }

/* ---------- the sound ---------- */

_Static_assert(SHARED_BUF == 4 * RING_PIECE, "ring");

/* Both channels at 48 kHz fill the ring over and over. From a reset on, as a recording leaves its own settings. The gain makes an
 * empty channel's noise half as loud as the loudest there can be, which leaves room for strong stations. */
void sound_open(void)
{
	audio_drop();
	memset(shared_buf, 0, SHARED_BUF);
	SOUND_RESET &= ~1u;
	delay(1);
	adc_power(48000);
	ADC(ADC_ANALOG) |= 0x4000000;
	ADC(ADC_ANALOG) |= 0x3f;
	RATE_IN |= 0x1000;
	ADC(ADC_LEFT) = (ADC(ADC_LEFT) & ~0x7fu) | 1u << 20 | 1u << 19 | 8;
	ADC(ADC_RIGHT) = (ADC(ADC_RIGHT) & ~0x7fu) | 1u << 20 | 1u << 19 | 8;
	ADC(ADC_INPUTS) = 4 | 5 << 4;
	ADC(ADC_CTL) |= 3;
	ADC(ADC_REG48) |= 0x8411a293;
	ADC(ADC_REG4C) |= 0x5f5;
	ADC(ADC_REG04) = 0;
	RATE_IN &= ~0xc00u;
	ADC(ADC_FIFO_CTL) = 0x93; /* both channels in one word, as the output takes them */
	ADC(ADC_REG38) = (ADC(ADC_REG38) & ~0xff00u) | 0xfb00;
	ADC(ADC_ANALOG) = (ADC(ADC_ANALOG) & 0xfff8803fu) | 0x770c0;
	DMA_WORD(DMA_HEARD, CH_GO) &= ~1u;
	DMA_WORD(DMA_HEARD, CH_KIND) = 1u << 20 | 0x40000 | 0x8b;
	DMA_WORD(DMA_HEARD, CH_FROM) = ADC_BASE + ADC_FIFO;
	DMA_WORD(DMA_HEARD, CH_FROM_2) = 0;
	DMA_WORD(DMA_HEARD, CH_TO) = (uint32_t)shared_buf;
	DMA_WORD(DMA_HEARD, CH_TO_2) = 0;
	DMA_WORD(DMA_HEARD, CH_BYTES) = SHARED_BUF;
	DMA_WORD(DMA_HEARD, CH_GO) |= 1;
}

static uint32_t in_left(void) { return DMA_WORD(DMA_HEARD, CH_LEFT); } /* bytes until its end */

void sound_play(void)
{
	uint32_t written = SHARED_BUF - in_left();
	audio_ring(shared_buf, SHARED_BUF, (written + SHARED_BUF / 2) % SHARED_BUF & ~511u);
}

void sound_close(void)
{
	audio_drop();
	DMA_WORD(DMA_HEARD, CH_GO) &= ~1u;
	CHANNELS_DONE = 1u << DMA_HEARD;
	ADC(ADC_CTL) = ADC(ADC_FIFO_CTL) = ADC(ADC_LEFT) = ADC(ADC_RIGHT) = 0;
	ADC(ADC_REG38) &= ~0xff00u;
	ADC(ADC_ANALOG) &= 0xfff88000u;
}

int sound_in(void) { return (int)(SHARED_BUF - in_left()); }

int sound_at(void)
{
	uint32_t in = in_left(), out = audio_left();
	if (in > SHARED_BUF || out > SHARED_BUF)
		return -1;
	uint32_t apart = (out - in + SHARED_BUF) % SHARED_BUF; /* what waits between them */
	if (apart < SHARED_BUF / 8 || apart > SHARED_BUF / 8 * 7)
		return -1;
	return (int)((SHARED_BUF - out) % SHARED_BUF);
}
