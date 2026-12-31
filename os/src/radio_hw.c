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
	REG(0xc0000004) &= ~1u;
	delay(1);
	adc_power(48000);
	ADC(0x44) |= 0x4000000;
	ADC(0x44) |= 0x3f;
	REG(CMU_BASE + 0x80) |= 0x1000;
	ADC(0x24) = (ADC(0x24) & ~0x7fu) | 1u << 20 | 1u << 19 | 8;
	ADC(0x28) = (ADC(0x28) & ~0x7fu) | 1u << 20 | 1u << 19 | 8;
	ADC(0x34) = 4 | 5 << 4;
	ADC(0x00) |= 3;
	ADC(0x48) |= 0x8411a293;
	ADC(0x4c) |= 0x5f5;
	ADC(0x04) = 0;
	REG(CMU_BASE + 0x80) &= ~0xc00u;
	ADC(0x08) = 0x93; /* both channels in one word, as the output takes them */
	ADC(0x38) = (ADC(0x38) & ~0xff00u) | 0xfb00;
	ADC(0x44) = (ADC(0x44) & 0xfff8803fu) | 0x770c0;
	DMAC(4) &= ~1u;
	DMAC(0x00) = 1u << 20 | 0x40000 | 0x8b;
	DMAC(0x08) = 0xc0181000 + 0x18;
	DMAC(0x0c) = 0;
	DMAC(0x10) = (uint32_t)shared_buf;
	DMAC(0x14) = 0;
	DMAC(0x18) = SHARED_BUF;
	DMAC(4) |= 1;
}

static uint32_t in_left(void) { return DMAC(0x1c); } /* bytes until its end */

void sound_play(void)
{
	uint32_t written = SHARED_BUF - in_left();
	audio_ring(shared_buf, SHARED_BUF, (written + SHARED_BUF / 2) % SHARED_BUF & ~511u);
}

void sound_close(void)
{
	audio_drop();
	DMAC(4) &= ~1u;
	DMA_PEND = 1u << RDMA;
	ADC(0x00) = ADC(0x08) = ADC(0x24) = ADC(0x28) = 0;
	ADC(0x38) &= ~0xff00u;
	ADC(0x44) &= 0xfff88000u;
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
