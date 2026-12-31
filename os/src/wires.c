/* See wires.h. The motion sensor is asked all the time, so this is always in memory. */
#include "wires.h"
#include "hw.h"

#define SCL 24
#define SDA 25
enum { DOWN, UP, FREE }; /* FREE: it stays up unless a chip pulls it down */

static void settle(void) /* 1.5 us: 200000 bits a second */
{
	uint32_t t = cycles();
	while (cycles() - t < CYCLES_PER_MS / 640)
		;
}

static void wire(int pin, int how)
{
	GPIO_OUT(pin) = how ? GPIO_OUT(pin) | GPIO_BIT(pin) : GPIO_OUT(pin) & ~GPIO_BIT(pin);
	PAD_CFG(pin) = (PAD_CFG(pin) & ~0x5fu) | (how == FREE ? 0x80 : 0xc0);
	settle();
}

/* A byte and its acknowledgement: nine bits out, and what the wire shows meanwhile. Where `free` has a one the chip answers. */
static int nine(int out, int free)
{
	int in = 0;
	for (int i = 8; i >= 0; i--) {
		wire(SDA, free >> i & 1 ? FREE : out >> i & 1);
		wire(SCL, UP);
		in = in << 1 | ((GPIO_IN(SDA) & GPIO_BIT(SDA)) != 0);
		wire(SCL, DOWN);
	}
	return in;
}

static int send(int v) { return !(nine(v << 1, 1) & 1); }

/* Both wires are up. A start, and which chip is meant; 1 = it is there */
static int call(int chip)
{
	wire(SDA, DOWN);
	wire(SCL, DOWN);
	return send(chip);
}

int wires(int chip, const uint8_t *out, int n, uint8_t *in, int m)
{
	int ok = 1;
	wire(SDA, UP);
	wire(SCL, UP);
	if (n)
		for (ok = call(chip); n && ok; n--)
			ok = send(*out++);
	if (ok && m) {
		wire(SDA, UP); /* once more, without letting go of the wires in between */
		wire(SCL, UP);
		for (ok = call(chip | 1); m && ok; m--)
			*in++ = (uint8_t)(nine(m == 1, 0x1fe) >> 1);
	}
	wire(SDA, DOWN); /* stop */
	wire(SCL, UP);
	wire(SDA, UP);
	return ok;
}

/* If the player started anew in the middle of a transfer, a chip may still hold the data wire. The clock turns until it lets go; no
 * further, or the chip would take that for a byte that it is told. */
AT_START void wires_free(void)
{
	wire(SDA, FREE);
	wire(SCL, UP);
	for (int i = 0; i < 9 && !(GPIO_IN(SDA) & GPIO_BIT(SDA)); i++) {
		wire(SCL, DOWN);
		wire(SCL, UP);
	}
}
