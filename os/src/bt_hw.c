/* UART0 + power pin of the Bluetooth module (settings of the original system). */
#include "bt.h"
#include "hw.h"
#include "lcd.h"

#define UART(o)   REG(0xc00e0000 + (o))  /* 0 control, 4 rx, 8 tx, c status, 10 divider */
#define RXDMA(o)  REG(0xc0070900 + (o))
#define TXDMA(o)  REG(0xc0070a00 + (o))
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
	UART(0x10) = 0xd000d0; /* 24 MHz / 208 = 115200 */
	UART(0x00) = 0xf5038a03;
	UART(0x0c) |= 0x1f;
	/* receive into a ring for as long as the module is on (bit 18: restart by itself) */
	RXDMA(4) &= ~1u;
	RXDMA(0x00) = 0x240082;
	RXDMA(0x08) = 0xc00e0004;
	RXDMA(0x10) = (uint32_t)ring;
	RXDMA(0x18) = RING;
	tail = 0;
	RXDMA(4) |= 1;
	PAD_CFG(PIN_BT_WAKE) = (PAD_CFG(PIN_BT_WAKE) & ~0x80u) | 0x40;
	GPIO_OUT(PIN_BT_WAKE) &= ~GPIO_BIT(PIN_BT_WAKE);
	PAD_CFG(PIN_BT_PWR) |= 0x40;
	GPIO_OUT(PIN_BT_PWR) |= GPIO_BIT(PIN_BT_PWR);
}

void bt_hw_off(void)
{
	for (int i = 0; i < 40; i++) { /* let the power-off command take effect */
		uint32_t t = clock_ms();
		while (clock_ms() == t)
			;
		wdt_feed();
	}
	RXDMA(4) &= ~1u;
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
	UART(0x0c) |= 8;
	TXDMA(0x00) = 0x228200;
	TXDMA(0x10) = 0xc00e0008;
	TXDMA(0x08) = (uint32_t)txb;
	TXDMA(0x18) = (uint32_t)n;
	TXDMA(4) |= 1;
	while (((TXDMA(4) & 1) || (UART(0x0c) & 0x200000)) && clock_ms() - t < 5)
		;
	UART(0x0c) |= 8;
}

static unsigned dma_head(void)
{
	unsigned left = RXDMA(0x1c);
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
		if (UART(0x0c) & 0x20)
			return -1;
		UART(0x00) &= ~(1u << 24);
		irest = nrest = 0;
		if (tail == dma_head()) /* else a burst slipped in: those bytes come first */
			while (!(UART(0x0c) & 0x20) && nrest < sizeof(rest))
				rest[nrest++] = (uint8_t)UART(0x04);
		UART(0x0c) |= 0x14;
		UART(0x00) |= 1u << 24;
		if (nrest)
			return rest[irest++];
		if (tail == dma_head())
			return -1;
	}
	int c = ring[tail];
	tail = (tail + 1) % RING;
	return c;
}
