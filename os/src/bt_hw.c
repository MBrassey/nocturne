/* UART0 + power pin of the Bluetooth module (settings of the original system). */
#include "bt.h"
#include "player.h"
#include "hw.h"
#include "lcd.h"

#define UART_BASE 0xc00e0000
#define UART(o)   REG(UART_BASE + (o))
enum { UART_CTL = 0x00, UART_HEARD = 0x04, UART_TELL = 0x08, UART_STATE = 0x0c, UART_DIVIDER = 0x10 };
#define PIN_BT_PWR 20
#define PIN_BT_DATA 38 /* and 39 */
#define PIN_BT_WAKE 31

#define RING 256
static volatile uint8_t ring[RING] __attribute__((aligned(4)));
static uint8_t txb[16] __attribute__((aligned(4)));
static unsigned tail;

void bt_hw_on(void)
{
	RMU_CTL &= ~(1u << 21);
	RMU_CTL |= 1u << 21;
	PAD_CFG(PIN_BT_DATA) = 0x302a;
	PAD_CFG(PIN_BT_DATA + 1) = 0x312a;
	CMU_DEVCLKEN |= 1u << 21;
	UART(UART_DIVIDER) = 0xd000d0; /* 24 MHz / 208 = 115200 */
	UART(UART_CTL) = 0xf5038a03;
	UART(UART_STATE) |= 0x1f;
	/* receive into a ring for as long as the module is on (bit 18: restart by itself) */
	DMA_WORD(DMA_BT_IN, CH_GO) &= ~1u;
	DMA_WORD(DMA_BT_IN, CH_KIND) = 0x240082;
	DMA_WORD(DMA_BT_IN, CH_FROM) = UART_BASE + UART_HEARD;
	DMA_WORD(DMA_BT_IN, CH_TO) = (uint32_t)ring;
	DMA_WORD(DMA_BT_IN, CH_BYTES) = RING;
	tail = 0;
	DMA_WORD(DMA_BT_IN, CH_GO) |= 1;
	PAD_CFG(PIN_BT_WAKE) = (PAD_CFG(PIN_BT_WAKE) & ~0x80u) | 0x40;
	GPIO_OUT(PIN_BT_WAKE) &= ~GPIO_BIT(PIN_BT_WAKE);
	PAD_CFG(PIN_BT_PWR) |= 0x40;
	GPIO_OUT(PIN_BT_PWR) |= GPIO_BIT(PIN_BT_PWR);
}

void bt_hw_off(void)
{
	for (uint32_t t = clock_ms(); clock_ms() - t <= 40;) { /* let the power-off command take effect */
		wdt_feed();
		player_fill();
	}
	DMA_WORD(DMA_BT_IN, CH_GO) &= ~1u;
	GPIO_OUT(PIN_BT_PWR) &= ~GPIO_BIT(PIN_BT_PWR);
	GPIO_OUT(PIN_BT_DATA) &= ~(3 * GPIO_BIT(PIN_BT_DATA)); /* low: they would feed the module */
	for (int p = PIN_BT_DATA; p <= PIN_BT_DATA + 1; p++)
		PAD_CFG(p) = (PAD_CFG(p) & ~0x1fu) | 0x40;
}

void bt_hw_tx(const uint8_t *p, int n)
{
	uint32_t t = clock_ms();
	for (int i = 0; i < n; i++)
		txb[i] = p[i];
	UART(UART_STATE) |= 8;
	DMA_WORD(DMA_BT_OUT, CH_KIND) = 0x228200;
	DMA_WORD(DMA_BT_OUT, CH_TO) = UART_BASE + UART_TELL;
	DMA_WORD(DMA_BT_OUT, CH_FROM) = (uint32_t)txb;
	DMA_WORD(DMA_BT_OUT, CH_BYTES) = (uint32_t)n;
	DMA_WORD(DMA_BT_OUT, CH_GO) |= 1;
	while (((DMA_WORD(DMA_BT_OUT, CH_GO) & 1) || (UART(UART_STATE) & 0x200000)) && clock_ms() - t < 5)
		;
	UART(UART_STATE) |= 8;
}

static unsigned dma_head(void)
{
	unsigned left = DMA_WORD(DMA_BT_IN, CH_LEFT);
	return (RING - (left > RING ? RING : left)) % RING;
}

/* The DMA moves 8 bytes at a time, so the end of a message stays in the UART. Fetch it by hand once
 * the ring is empty, with DMA requests (control bit 24) paused. Status bit 5 = nothing waiting. */
int bt_hw_rx(void)
{
	static uint8_t rest[32];
	static uint8_t nrest, irest;
	if (irest < nrest)
		return rest[irest++];
	if (tail == dma_head()) {
		if (UART(UART_STATE) & 0x20)
			return -1;
		UART(UART_CTL) &= ~(1u << 24);
		irest = nrest = 0;
		if (tail == dma_head()) /* else a burst slipped in: those bytes come first */
			while (!(UART(UART_STATE) & 0x20) && nrest < sizeof(rest))
				rest[nrest++] = (uint8_t)UART(UART_HEARD);
		UART(UART_STATE) |= 0x14;
		UART(UART_CTL) |= 1u << 24;
		if (nrest)
			return rest[irest++];
		if (tail == dma_head())
			return -1;
	}
	int c = ring[tail];
	tail = (tail + 1) % RING;
	return c;
}
