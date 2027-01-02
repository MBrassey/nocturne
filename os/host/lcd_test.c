/* The display's driver on a model of its controller, the DMA channel and the panel: every picture must arrive as it was,
 * complete and in its place, while the sound is looked after. What the DMA cannot take, pieces with an odd number of pixels, at odd
 * addresses or in the upper memories, comes from the processor, in any order with the others. After a transfer that does not end the
 * processor must send that picture and all others; but other work that takes long meanwhile is no reason for it. In the dark the panel
 * sleeps, and whoever puts the light on finds it awake for long enough. All that at every speed of the processor. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include "lcd.h"
#include "crash.h"

struct record sim_record;

static int fails;
#define CHECK(c, m) do { if (!(c) && fails++ < 20) printf("FAIL %s:%d %s\n", __FILE__, __LINE__, m); } while (0)

#define US 96ull
#define NEVER ~0ull
#define NONE 0x80000000u
static uint64_t t, ends = NEVER, out, ctl_at, last, byte_at; /* out: when the processor's last pixel is; last: when that was written; ctl_at: the last access to ctl; byte_at: the last byte */
static uint32_t steps = 2; /* of 48 MHz */
static uint32_t ctl, ctl_was, regs[16], fifo = NONE, done, dma[8], lcdclk, pads[64], flags, rmu, cmu = 3, devices, pwm;
static int stuck, silent, awaited, feeds, fed_locked, pictures, resets, late, paced;
static int pixels, dma_blits, own_pixels; /* sent by the processor; what is expected of the DMA and of the processor */

static struct {
	uint16_t memory[LCD_H][LCD_W];
	int command, n, x0, x1, y0, y1, on, awake, naps, settings; /* all commands but those of a picture */
	uint64_t since; /* when it was woken or sent to sleep */
} panel;
static uint32_t light;

/* The player's memories at their own addresses. The DMA reaches the first one only. */
#define MAIN     0x100000u
#define MAIN_END 0x138000u
static const uint32_t upper[] = { 0x158000, 0x200000, 0x300000 }; /* 32 KB each */
#define PIXELS(a) ((uint16_t *)(uintptr_t)(a))
static uint16_t want[LCD_H][LCD_W];

static uint32_t mhz(void) { return (lcdclk & 0x300 ? 96u : 24u) / ((lcdclk & 15) + 1); }

/* One byte on the bus */
static void byte(uint32_t v)
{
	CHECK(!(ctl & 0x10000000) && (ctl & 1), "the bus is not the display's");
	for (int i = 0; i < 12; i++)
		CHECK((pads[i == 9 ? 43 : i] & 31) == 2 || i == 9, "the wires are not the display's");
	CHECK(ends == NEVER, "in the middle of a picture");
	if ((ctl & 0x001000c0) == 0x40) { /* a pixel from the processor */
		int w = panel.x1 - panel.x0 + 1, at = panel.n++;
		CHECK(panel.command == 0x2c && at < w * (panel.y1 - panel.y0 + 1), "its place");
		CHECK((cmu & 0x33) == (rmu & 0x18000 ? 3 : 1) && paced, "the clock for pixels");
		CHECK(t - last >= 3 * US / 2 - (cmu & 2 ? 12 : 48), "too fast for the FIFO"); /* it is seen at the next access: a little late */
		last = t;
		CHECK(!(ctl & 0x08200f88) && !(v & ~0xf8fcf8u), "the controller's settings for a pixel"); /* 1 << 21: two in a word, for the DMA */
		if (at < w * LCD_H)
			panel.memory[panel.y0 + at / w][panel.x0 + at % w] = (uint16_t)(v >> 19 << 11 | (v >> 10 & 63) << 5 | (v >> 3 & 31));
		pixels++;
		paced = 0;
		out = t + 4 * 96 / mhz(); /* two bytes, two clocks each */
		if (at == w * (panel.y1 - panel.y0 + 1) - 1)
			done |= 1u << 31; /* perhaps; the next transfer must not take it for its own */
		return;
	}
	CHECK(v < 256, "a byte");
	CHECK(t - byte_at >= 2 * 96 / mhz(), "the byte before is still on its way");
	byte_at = t;
	out = t + 3 * US; /* the shortest wait that the display is known to be content with, before the bus switches */
	if (!(ctl & 0xc0)) {
		CHECK(!(ctl & 0x08000000), "a command to the DMA's address");
		panel.command = (int)v;
		panel.n = 0;
		CHECK(!panel.since || t - panel.since > 5000 * US, "too soon after a change");
		if (v == 0x11 || v == 0x10) {
			CHECK(!panel.since || t - panel.since > 120000 * US, "too soon after the change before");
			CHECK(!light, "in the light");
			panel.naps += v == 0x10 && panel.awake;
			panel.awake = v == 0x11;
			panel.since = t;
		}
		panel.on |= v == 0x29;
		panel.settings += v < 0x2a || v > 0x2c;
		return;
	}
	CHECK((ctl & 0xc0) == 0x40 && (ctl & 0x100000), "data of 8 bits");
	int *to[] = { &panel.x0, &panel.x1, &panel.y0, &panel.y1 };
	if ((panel.command == 0x2a || panel.command == 0x2b) && panel.n < 4 && panel.n++ % 2)
		*to[(panel.command - 0x2a) * 2 + panel.n / 2 - 1] = (int)v;
}

static void picture(void)
{
	int w = panel.x1 - panel.x0 + 1, h = panel.y1 - panel.y0 + 1;
	for (int i = 0; i < w * h; i++)
		panel.memory[panel.y0 + i / w][panel.x0 + i % w] = PIXELS(dma[2])[i];
	pictures++;
}

static void go_on(void)
{
	if (!(rmu & 0x2000) && ctl) { /* in reset */
		ctl = ctl_was = done = 0;
		awaited = 0;
		ends = NEVER;
		resets++;
	}
	CHECK(ctl == ctl_was || ctl_at >= out, "the last pixel is cut off");
	ctl_was = ctl;
	if (fifo != NONE) {
		uint32_t v = fifo;
		fifo = NONE;
		byte(v);
	}
	if (ctl & 1u << 24) { /* go */
		ctl &= ~(1u << 24);
		int w = panel.x1 - panel.x0 + 1, h = panel.y1 - panel.y0 + 1;
		CHECK((ctl & 0x183c07c1) == 0x08200081, "the controller's settings for a picture");
		CHECK(panel.command == 0x2c && panel.x1 < LCD_W && panel.y1 < LCD_H, "its place");
		CHECK((dma[1] & 1) && dma[0] == 0x9600 && dma[4] == 0xc01a0014, "the channel");
		CHECK(!(dma[2] & 3) && dma[2] >= MAIN && dma[2] + dma[6] <= MAIN_END, "what the DMA cannot take");
		CHECK(dma[6] == (uint32_t)(w * h * 2) && !(dma[6] & 3), "its size");
		CHECK(!(done >> 31) && !(flags & 0x20002), "the end of the last one is still noted");
		awaited = 1;
		CHECK(!sim_record.by_hand, "the DMA once more");
		ends = stuck == 1 ? NEVER : t + (uint64_t)(w * h) * 4 * 96 / mhz(); /* two bytes, two clocks each */
	}
	if (t >= ends) {
		picture();
		ends = NEVER;
		done |= stuck == 2 ? 0 : 1u << 31;
		flags |= 0x20002;
		dma[1] &= stuck == 3 ? ~0u : ~1u;
	}
}

/* What the driver writes counts from its next access on. Bits that are cleared by writing a 1: while the end of a picture is
 * awaited the display's are only read, and otherwise written. */
volatile uint32_t *sim_reg(uint32_t a)
{
	static uint32_t other[4], ack = NONE;
	static int i;
	flags &= ack == NONE ? ~0u : ~ack;
	ack = NONE;
	t += cmu & 2 ? (4 + (uint32_t)rand() % 8) * 2 / steps : (4 + (uint32_t)rand() % 8) * 4;
	go_on();
	if (a == 0xc01a0000) {
		ctl_at = t;
		paced = 1;
		return &ctl;
	}
	if (a == 0xc01a0014)
		return &fifo;
	if (a == 0xc01a0024) {
		if (awaited && done)
			awaited = 0;
		else if (!awaited)
			done = 0;
		uint32_t *r = &other[i++ & 3];
		*r = done;
		return r;
	}
	if (a >= 0xc01a0000 && a < 0xc01a0040)
		return &regs[(a - 0xc01a0000) / 4];
	if (a == 0xc0070000)
		return &ack;
	if (a >= 0xc0070200 && a < 0xc0070220)
		return &dma[(a - 0xc0070200) / 4];
	if (a == 0xc0190418)
		return &light;
	if (a == 0xc0190400)
		return &pwm;
	if (a == 0xc0001008)
		return &devices;
	if (a == 0xc0001034)
		return &lcdclk;
	if (a == 0xc0001000)
		return &cmu;
	if (a == 0xc0000000)
		return &rmu;
	if (a >= 0xc01c0004 && a < 0xc01c0104)
		return &pads[(a - 0xc01c0004) / 4];
	return &other[i++ & 3];
}

uint32_t cycles(void)
{
	t += 40 / steps;
	go_on();
	return (uint32_t)t;
}
uint32_t clock_ms(void) { return (uint32_t)(t / 96000); }
uint32_t on_crystal(void)
{
	uint32_t was = cmu;
	if (!(rmu & 0x18000)) /* USB */
		cmu = (cmu & ~0x33u) | 1;
	return was;
}
void clock_back(uint32_t was) { cmu = was; }
void delay(uint32_t u) { t += u * 585 * US; }
static int fills;
void player_fill(void) { fills++; }
void wdt_feed(void)
{
	feeds++;
	fed_locked += !(ctl & 0x10000000);
	int r = silent ? 1 : rand() % 2000;
	t += !r ? 80000 * US : r % 40 ? 200 : 3000 * US; /* or a piece of sound is decoded: 3 ms; or something takes very long */
	late += !r && !(ctl & 0x10000000);
	go_on();
}

static void show(int i);

/* As the maker's boot program leaves it all: with a picture, in the light. That stays, and the light with it, and pictures go on over it at full speed */
static void taken_over(void)
{
	CHECK(!lcd_lit(), "nobody has put the light on yet");
	panel.on = panel.awake = 1;
	light = 7, pwm = 0x1c, lcdclk = 3, ctl = ctl_was = 0x10000041;
	rmu |= 0x2002603, devices |= 0xa003e03;
	for (int i = 0; i < 12; i++)
		pads[i == 9 ? 43 : i] = i == 8 ? 0x1002 : 0x2002;
	pads[21] = 0x40, pads[22] = 0x10;
	CHECK(lcd_lit(), "it is on");
	light = 0;
	CHECK(!lcd_lit(), "a panel in the dark may be anything");
	light = 7;
	lcd_take();
	CHECK(mhz() >= 24 && light == 7 && pads[22] == 0x10, "at full speed, and the light stays on");
	for (int i = 0; i < 100; i++)
		show(i);
	CHECK(!panel.settings && !resets && light == 7, "nothing but pictures");
	for (uint32_t i = 8; i <= 10; i++) {
		uint64_t t0 = t;
		backlight_level((uint8_t)i);
		CHECK(light == i && t - t0 < 100 * US, "brighter, without a wait");
	}
	dma_blits = own_pixels = pictures = pixels = 0;
	memset(&panel, 0, sizeof(panel));
	memset(want, 0, sizeof(want));
	light = 0;
}

/* A piece of any size, from any place: whole rows, parts of rows, columns, single pixels */
static uint16_t next;
static void show(int i)
{
	steps = 2 + (uint32_t)rand() % 3;
	int w = i % 3 ? LCD_W : 1 + rand() % (i % 2 ? 9 : LCD_W), h = 1 + rand() % (i % 50 ? i % 5 ? 20 : 2 : LCD_H), n = w * h;
	int x = rand() % (LCD_W - w + 1), y = rand() % (LCD_H - h + 1);
	uint32_t room = (MAIN_END - MAIN) / 2 - (uint32_t)n, at = MAIN + (rand() % 9 ? (uint32_t)rand() % (room + 1) * 2 : room * 2); /* or up to its end */
	if (rand() % 4)
		at &= ~3u;
	else if (n <= 16384 && rand() % 2)
		at = upper[rand() % 3] + (rand() % 9 ? (uint32_t)rand() % (16385 - (uint32_t)n) * 2 : 0);
	for (int k = 0; k < n; k++) {
		uint16_t c = next = (uint16_t)(next * 25173u + 13849u + (uint32_t)rand() % 3);
		PIXELS(at)[k] = c;
		want[y + k / w][x + k % w] = c;
	}
	rmu = rand() % 20 ? rmu : rmu ^ 0x18000; /* a computer at the cable, or not */
	int f = feeds, by_dma = !sim_record.by_hand && !(n % 2) && !(at % 4) && at < MAIN_END;
	dma_blits += by_dma;
	own_pixels += by_dma ? 0 : n;
	fed_locked = 0;
	lcd_blit(x, y, w, h, PIXELS(at));
	CHECK(feeds > f && (fed_locked || n < 100 || !by_dma), "the sound is looked after meanwhile");
	CHECK(ctl & 0x10000000, "the bus is given back");
	CHECK((cmu & 0x33) == 3, "the processor has its clock again");
	CHECK(!memcmp(panel.memory, want, sizeof(want)), "another picture");
}

static double whole(void)
{
	silent = 1;
	uint64_t t0 = t;
	for (int y = 0; y < LCD_H; y += 20)
		lcd_blit(0, y, LCD_W, 20, PIXELS(MAIN) + y * LCD_W);
	silent = 0;
	memcpy(want, PIXELS(MAIN), sizeof(want));
	CHECK(!memcmp(panel.memory, want, sizeof(want)), "a whole picture");
	return (double)(t - t0) / 96000;
}

int main(void)
{
	if (mmap(PIXELS(MAIN), 0x208000, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0) != PIXELS(MAIN))
		return printf("FAILED: no memory at the player's addresses\n"), 1;
	taken_over();
	lcd_init();
	CHECK(panel.on && panel.awake, "on");
	CHECK(mhz() >= 24, "at full speed");
	t += 200000 * US;
	done = 1u << 31, flags = 0x20002; /* may be left from the pictures of the boot program */
	for (int i = 0; i < 4000; i++)
		show(i);
	CHECK(pictures == dma_blits && pixels == own_pixels && dma_blits > 2000 && 4000 - dma_blits > 500, "what can go by DMA does, and nothing else");
	CHECK(!resets && !sim_record.by_hand && late > 5, "in spite of long work in between");
	printf("%d pieces by DMA, %d by the processor\n", dma_blits, 4000 - dma_blits);
	/* the light goes out and comes back, soon or late, with pictures meanwhile, with and without a call in time */
	for (int i = 0; i < 400; i++) {
		int to = panel.naps, dark = rand() % 3, was = panel.awake, f = fills;
		uint64_t t0 = t, since = t - panel.since;
		backlight_on((uint8_t)(1 + rand() % 10));
		CHECK(t - t0 < (was ? since < 125000 * US ? 135000 * US - since : 10000 * US : 260000 * US), "it waits only as long as the panel needs");
		CHECK(light && panel.awake && t - panel.since > 125000 * US, "light, and no picture yet");
		CHECK(was || fills - f > 100, "a song reads on until then");
		show(i);
		backlight_on(0);
		if (dark)
			lcd_sleep(1);
		CHECK(!light && panel.awake == !dark && panel.naps == to + (dark > 0), "asleep in the dark, when somebody says so");
		lcd_sleep(dark > 0);
		for (int k = rand() % 4; k; k--) {
			delay((uint32_t)rand() % 200);
			show(i + k); /* it takes pictures asleep, too */
		}
		CHECK(panel.awake == !dark, "a picture is no reason to wake up");
		if (rand() % 2) {
			t0 = t;
			since = t - panel.since;
			lcd_sleep(0);
			CHECK(panel.awake && (!dark || since < 125000 * US || t - t0 < 10000 * US), "awake, and whoever has woken it can go on");
			show(i); /* in the time it needs */
			delay((uint32_t)rand() % 300);
		}
	}
	backlight_on(5);
	uint64_t t0 = t;
	for (int i = 0; i < 100; i++)
		backlight_on((uint8_t)(i % 10));
	CHECK(t - t0 < 100 * 8000 * US, "a light that changes need not wait");
	printf("a whole picture in %.1f ms\n", whole());
	for (stuck = 1; stuck <= 3; stuck++) { /* nothing ends; or the display does not say so; or the channel does not */
		uint64_t t0 = t;
		int sent = pictures, before = resets;
		silent = 1;
		for (int n = dma_blits; n == dma_blits;) { /* the first one that goes by DMA */
			t0 = t;
			show(1);
		}
		silent = 0;
		CHECK(t - t0 < 60000 * US, "and the player goes on");
		CHECK(sim_record.by_hand && resets == before + 1, "noted, and the controller afresh");
		for (int i = 0; i < 300; i++)
			show(i);
		CHECK(pictures == sent + (stuck > 1) && resets == before + 1, "once and for all");
		sim_record.by_hand = 0; /* the next start */
		dma[1] = light = 0;
		lcd_init();
		t += 200000 * US;
	}
	printf("%s: display\n", fails ? "FAILED" : "all passed");
	return fails != 0;
}
