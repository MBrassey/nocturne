/* The safety net (boot/net.c), byte for byte as it goes onto a player, on an emulated Cortex-M4 with real interrupts, faults and restarts.
 *
 * Around it is a made-up player: a boot ROM whose USB recovery begins with the two instructions that the net knows, and a boot program
 * that asks for the startup picture, works with the storage and calls the boot loader, or gets stuck on the way. The player's registers
 * are answered out of a fault (arm.h), so one word of each interrupt table leads through here first. A restart is one of the whole
 * processor, and memory outlives it. What the display shows is only told apart here: tools/test_net.py looks at every point of it.
 *
 * This processor runs at 25 MHz all the time. USB recovery has its own 48 MHz on a player, so everything takes twice as long there.
 * With "long" on the command line only the stories that last for minutes are told, otherwise all others. */
#include <stddef.h>
#include <stdint.h>
void rom_usb(void);
#define USB_INTERRUPT rom_usb
#include "arm.h"
#include "net.h"
#include "startup.h"

#define PLACE     0x110700u    /* boot/net.ld */
#define ROOM      0x3200u
#define TABLE     (PLACE + 0x100)
#define VTOR      REG(0xe000ed08)
#define ICSR      REG(0xe000ed04)
#define CSR       REG(0xe000e010)
#define RVR       REG(0xe000e014)
#define CLOCK     REG(0x40000004) /* the board's own timer: 25 MHz, downwards */
#define BITES     0x40008000      /* and its watchdog. It comes as an interrupt that nothing keeps out */
#define WD_CTL    REG(0xc003001c)
#define REQUEST   REG(0xc0150018)
#define LIGHT     REG(0xc0190418)
#define WISH_WORD REG(0x130000)
#define WISH      0xadf0adf0u
#define COMMAND   ((volatile uint8_t *)0x100ae8)
#define CONNECTED REG(0x100adc)
#define USB       (1u << 12)
#define WD_IS_ON  0x10

typedef void (*reader)(uint8_t *to, uint32_t sector, uint32_t count);
typedef void (*picture_program)(void (*recovery)(void), reader read, void *message);

/* What happens, a letter each:
 *   P the startup picture   k black   w the picture's bytes as they are   a A words after Play was held, without a cable and with one
 *   f F the same after failed starts   L the boot loader's turn   U USB recovery with the net beside it   u the boot ROM's alone
 *   p a program from the computer   r a restart by the net, or by that program   D one by the watchdog   o the player goes off
 *   b it goes off because the battery is empty */
enum { AT_FIRST = 1, EACH_START }; /* it only tells whether there was one at the beginning, or when the last start began. Else it follows */
static const struct story {
	const char *what;
	char kind;                   /* what the boot program does. Not a letter: it works for a second and calls the boot loader */
	int8_t count, wish;          /* in memory at the beginning. -1: anything */
	const char *cable, *play;    /* milliseconds: when it goes in, out, in..; down, up, down.. */
	int secs;                    /* how long to watch */
	const char *want;
	int8_t left;                 /* the count in the end */
	uint8_t quiet, dead, empty;  /* the quiet net; what the first sign of a cable tells; the battery */
} stories[] = {
	{ "an ordinary start after switching on", 0, -1, -1, "", "", 9, "PL", 0, 0, 0, 0 },
	{ "the same with a cable", 0, -1, -1, "0", "", 9, "PL", 0, 0, 0, 0 },
	{ "200 more, each interrupted at other places", '2', 0, 0, "0", "", 900, "PL", 0, 0, 0, 0 },
	{ "Play is down for four seconds: the boot loader waits for that, as today", 0, -1, -1, "0", "0 4000", 9, "PL", 0, 0, 0, 0 },
	{ "Play is held down", 0, -1, -1, "0", "0 7000", 9, "PrAU", 2, 0, 0, 0 },
	{ "Play is held down, and once more in USB recovery", 0, -1, -1, "0", "0 7000 9000 12000", 16, "PrAUrPL", 0, 0, 0, 0 },
	{ "Play is held down, the cable comes later", 0, -1, -1, "9000", "0 7000", 14, "PrarAU", 3, 0, 0, 0 },
	{ "it stands still, and feeds the watchdog", 'h', -1, -1, "0", "", 14, "PrPrPrFU", 4, 0, 0, 0 },
	{ "it stands still, with interrupts kept out", 'm', -1, -1, "0", "", 14, "PrPrPrFU", 4, 0, 0, 0 },
	{ "it stands still before the picture", 'H', -1, -1, "0", "", 14, "rrrFU", 4, 0, 0, 0 },
	{ "an instruction that does not exist", 'x', -1, -1, "0", "", 9, "PrPrPrFU", 4, 0, 0, 0 },
	{ "memory that does not exist", 'e', -1, -1, "", "", 9, "PrPrPrf", 4, 0, 0, 0 },
	{ "a jump to nowhere", 'j', -1, -1, "0", "", 9, "PrPrPrFU", 4, 0, 0, 0 },
	{ "what it takes for the boot loader is something else, and crashes", 'G', -1, -1, "0", "", 14, "PLrPLrPLrFU", 4, 0, 0, 0 },
	{ "it finds no system, and asks for USB recovery", 'g', -1, -1, "0", "", 9, "PrAU", 2, 0, 0, 0 },
	{ "it works on, and never comes to an end", 's', 2, 0, "0", "", 330, "PrFU", 4, 0, 0, 0 },
	{ "the display cannot be used for words", 'q', 3, 0, "0", "", 9, "U", 4, 0, 0, 0 },
	{ "words without a cable, then Play for a second", 0, 3, 0, "", "3000 4500", 9, "frPL", 0, 0, 0, 0 },
	{ "words without a cable, for five minutes", 0, 3, 0, "", "", 330, "fo", 4, 0, 0, 0 },
	{ "the same, but the player does not go off", 'o', 3, 0, "", "", 330, "fof", 4, 0, 0, 0 },
	{ "words with a cable, and no computer for five minutes", 0, 3, 0, "0", "", 620, "FUrPL", 0, 0, 0, 0 },
	{ "words with a cable, and a computer after five seconds", 'c', 3, 0, "0", "", 620, "FU", 4, 0, 0, 0 },
	{ "the computer sends a program, which restarts the player", 'p', 3, 0, "0", "", 14, "FUprPL", 0, 0, 0, 0 },
	{ "the cable goes out and in again: the third time by the boot ROM alone", 0, 3, 0, "0 4000 8000 12000 16000", "", 19, "FUrfrFUrfru", 0, 0, 0, 0 },
	{ "only the voltage tells of the cable", 0, 3, 0, "3000", "", 9, "fFU", 4, 0, AT_FIRST, 0 },
	{ "the same, and it goes in before the words: the player is not switched off", 0, 3, 0, "10", "", 330, "frFU", 5, 0, EACH_START, 0 },
	{ "the same, and the first sign never tells", 0, 3, 0, "10", "", 650, "frfrf", 6, 0, AT_FIRST, 0 },
	{ "somebody asks by the word in memory", 'W', 2, 0, "0", "", 9, "u", 0, 0, 0, 0 },
	{ "the same without a cable", 'W', 2, 0, "", "", 9, "PL", 0, 0, 0, 0 },
	{ "an old wish from before the last way out", 0, 0, 1, "0", "", 9, "PL", 0, 0, 0, 0 },
	{ "the net itself is at fault", 'B', -1, -1, "0", "", 80, "DDDDDDu", 0, 0, 0, 0 },
	{ "its USB recovery is at fault", 'R', 3, 0, "0", "", 24, "FUrFUrFUru", 0, 0, 0, 0 },
	{ "the timer beside USB recovery is dead", 'T', 3, 0, "0", "", 60, "FDFDFDu", 0, 0, 0, 0 },
	{ "the timer is dead, but nothing else is wrong", 't', 0, 0, "0", "", 9, "PL", 0, 0, 0, 0 },
	{ "the timer is dead, and it stands still; the cable comes later", 'd', 0, 0, "75000", "", 99, "PDPDPDfDfDfDfDu", 0, 0, 0, 0 },
	{ "the battery is empty: that start does not count", 0, 2, 0, "", "", 9, "b", 2, 0, 0, 1 },
	{ "the same on the way to the words", 0, 3, 0, "", "", 9, "b", 3, 0, 0, 1 },
	{ "the same when a normal start was wanted", 0, 5, 3, "", "", 9, "b", 5, 0, 0, 1 },
	{ "an empty battery, but there is a cable", 0, 0, 0, "0", "", 9, "PL", 0, 0, 0, 1 },
	{ "the quiet net after switching on", 0, -1, -1, "0", "", 9, "wL", -1, 1, 0, 0 },
	{ "the quiet net after a start that came to its end", 0, 0, 0, "0", "", 9, "wL", 0, 1, 0, 0 },
	{ "the quiet net, it stands still: as today", 'h', -1, -1, "0", "", 9, "w", -1, 1, 0, 0 },
	{ "the quiet net with a number", 0, 1, 0, "0", "", 9, "PL", 0, 1, 0, 0 },
	{ "the quiet net with a number, three starts have failed", 0, 3, 0, "0", "", 9, "FU", 4, 1, 0, 0 },
};
#define STORIES (sizeof(stories) / sizeof(*stories))

#define XTRA __attribute__((section(".xtra"))) /* a restart leaves it alone */
XTRA static struct {
	uint32_t magic, story, failed, all_failed, minutes, log_n, ordinary, rng;
	uint32_t began;              /* when this start did, in milliseconds */
	uint64_t clock;              /* of the board, since this story began */
	uint32_t black, picture, bytes, words[4];
	char log[64];
} s;
XTRA static struct startup startup;
XTRA static uint8_t pixels[128 * 160 * 2];

#define MINUTES 100             /* seconds, that is */
static const struct story *y;
static uint32_t last, wrote_at, page, spy;
static int wrote_slow;
static uint32_t in[46], out[46];
static struct { uint32_t picture, loader; } words;
static volatile uint32_t at_call, from_call;
static uint8_t next[31];

__asm__(".section .rodata\n .balign 4\n"
	"net_from: .incbin \"boot/net.bin\"\n net_to:\n .balign 4\n quiet_from: .incbin \"boot/net_quiet.bin\"\n quiet_to:\n .previous\n");
extern const uint8_t net_from[], net_to[], quiet_from[], quiet_to[];

/* ---- time, and what has happened ---- */
static uint32_t now(void)
{
	uint32_t masked, v;
	__asm__ volatile("mrs %0, primask\n cpsid i" : "=r"(masked));
	v = CLOCK;
	s.clock += last - v;
	last = v;
	v = (uint32_t)(s.clock / 25000);
	__asm__ volatile("msr primask, %0" : : "r"(masked));
	return v;
}

static uint32_t any(void)
{
	return s.rng = s.rng * 1664525u + 1013904223u;
}

/* "4000 8000": on from the first to the second */
static int on(const char *p, uint32_t ms)
{
	int is = 0;
	while (*p) {
		uint32_t t = 0;
		while (*p >= '0' && *p <= '9')
			t = t * 10 + (uint32_t)(*p++ - '0');
		while (*p == ' ')
			p++;
		if (ms < t)
			break;
		is = !is;
	}
	return is;
}

static void restart(void) __attribute__((noreturn));
static void restart(void)
{
	s.failed += failed;
	__asm__ volatile("dsb");
	REG(0xe000ed0c) = 0x05fa0004;
	for (;;)
		;
}

static void happens(char c)
{
	if (s.log_n < sizeof(s.log) - 1 && (c != 'U' || !s.log_n || s.log[s.log_n - 1] != 'U')) /* USB that begins afresh is nothing new */
		s.log[s.log_n++] = c;
}

static void wrong(const char *what)
{
	check(0, what);
}

static void pair(uint32_t at, int v)
{
	uint32_t a = v > 0 ? MARK + (uint32_t)v : 0;
	REG(at) = v < 0 ? any() : a;
	REG(at + 4) = v < 0 ? any() : ~a;
}

static void __attribute__((noreturn)) tell(uint32_t from)
{
	while (from < STORIES && (stories[from].secs > MINUTES && stories[from].kind != '2') != s.minutes)
		from++;
	if (from == STORIES) {
		failed = s.all_failed;
		end("net_test");
	}
	s.story = from;
	y = &stories[from];
	s.failed = s.log_n = s.ordinary = 0;
	for (uint32_t i = 0; i < sizeof(s.log); i++)
		s.log[i] = 0;
	s.clock = 0;
	for (uint32_t i = 0; i < 8; i++)
		REG(COUNT + 4 * i) = any();
	pair(COUNT, y->count);
	pair(COUNT + 8, y->wish);
	WISH_WORD = y->kind == 'W' ? WISH : 0;
	failed = 0;
	restart();
}

/* This story is over: was it as it has to be? */
static void __attribute__((noreturn)) over(void)
{
	uint32_t i = 0, a = REG(COUNT), left = y->left > 0 ? MARK + (uint32_t)y->left : 0;
	while (s.log[i] && s.log[i] == y->want[i])
		i++;
	int ok = !failed && !s.failed && !s.log[i] && !y->want[i] && (y->left < 0 || (a == left && (!left || REG(COUNT + 4) == ~left)));
	if (!ok) {
		say("      what happened: ");
		say(s.log);
		say("\n");
	}
	s.all_failed += !ok;
	check(ok, y->what);
	tell(s.story + 1);
}

/* ---- the player's registers ---- */
static int cable(uint32_t ms) { return on(y->cable, ms); }

static int lasts(uint32_t at) /* stays powered while the player is off */
{
	return (at >= 0xc0010020 && at < 0xc0010030) || at == 0xc0030000 || at == 0xc0030004 || at == 0xc01c0304;
}

static uint32_t patience(uint32_t wd) { return 176u << (wd >> 1 & 7); } /* of the player's watchdog, in milliseconds */

/* Something has been written to the player's watchdog: the board's own is set to the same */
static void watchdog(uint32_t v)
{
	if ((v & 0x5f) == 0x5f) {
		happens('r');
		restart();
	}
	REG(BITES + 0xc00) = 0x1acce551;
	if (v & 1 || !(REG(BITES + 8) & 1)) {
		REG(BITES) = patience(v) * 25000;
		REG(BITES + 0xc) = 1;
	}
	REG(BITES + 8) = v & WD_IS_ON ? 1 : 0;
	FAKE(0xc003001c) = v & ~1u;
}

static void lead(uint32_t table);
static void bites(void)
{
	if (!spy) {
		now();
		happens('D');
		restart();
	}
	/* The timer beside USB recovery is to be dead from the beginning. So this comes all the time while that is being prepared: once its
	 * interrupt table has been written, that is led through here as well, and once it is in use, the timer is switched off. */
	const uint32_t beside = 0x300000;
	spy = VTOR != beside;
	if (spy) {
		if (REG(beside + 14 * 4))
			lead(beside);
		REG(BITES + 0xc) = 1;
	} else {
		CSR = 0;
		ICSR = 1u << 25;
		watchdog(FAKE(0xc003001c) | 1);
	}
}

__attribute__((used)) void io(uint32_t *low, uint32_t *high)
{
	uint32_t at = REG(0xe000ed38) & ~3u, i = *(uint16_t *)low[6], ms = now();
	if ((y->kind == 't' || y->kind == 'd') && (REG(0xe000ed24) & 1u << 11)) /* the timer comes once, and never again */
		CSR = 0;
	int half = (i & 0xf000) == 0x6000 || (i & 0xf600) == 0x5000, store = half ? !(i & 0x800) : !(i & 0x10);
	if (at == 0xc0010028)
		FAKE(at) = (FAKE(at) & ~CABLE) | (cable(y->dead == AT_FIRST ? 0 : y->dead ? s.began : ms) ? CABLE : 0);
	else if (at == 0xc0010040)
		FAKE(at) = cable(ms) ? 700 : 0;
	else if (at == 0xc001002c && !store)
		FAKE(at) = (FAKE(at) & ~2u) | (uint32_t)on(y->play, ms) << 1;
	fault(low, high);
	if (ms > (uint32_t)y->secs * 1000)
		over();
	if (!store)
		return;
	if (lasts(at) || at == 0xc003001c) { /* the first ones lose a write that comes right after another one */
		if (wrote_at && (lasts(at) || wrote_slow) && wrote_at - last < 22500)
			wrong("two writes at the same time, and one of them would be lost");
		wrote_at = last;
		wrote_slow = lasts(at);
	}
	uint32_t v = FAKE(at);
	if (at == 0xc003001c) {
		watchdog(v);
	} else if (at == 0xc0010020 && !(v & 1)) {
		if (cable(ms))
			wrong("switched off with a cable in");
		happens('o');
		if (y->kind != 'o')
			over();
	}
}

/* Every interrupt table is led through here for that. All other faults belong to whoever has made it: as an interrupt of its own (number
 * 14, which leads to the same place there), for in this one the player's registers could not be answered. */
static void __attribute__((naked)) hard(void)
{
	__asm__ volatile(
		"ldr r0, =0xe000ed28\n ldr r1, [r0]\n movw r2, #0x8200\n ands r1, r2\n cmp r1, r2\n bne 1f\n"
		"ldr r1, [r0, #16]\n lsrs r1, r1, #21\n cmp.w r1, #0x600\n bne 1f\n"
		"mrs r0, msp\n push {r4-r11, lr}\n mov r1, sp\n sub sp, #4\n bl io\n add sp, #4\n pop {r4-r11, pc}\n"
		"1: b another\n .ltorg");
}

__attribute__((used)) static void another(void)
{
	if (VTOR) {
		ICSR = 1u << 28;
		return;
	}
	happens('D'); /* the boot ROM stands still then */
	s.clock += (uint64_t)patience(FAKE(0xc003001c)) * 25000;
	restart();
}

static void lead(uint32_t table)
{
	__asm__("" : "+r"(table)); /* address 0 is a place like any other here */
	REG(table + 2 * 4) = (uint32_t)bites;
	REG(table + 3 * 4) = (uint32_t)hard;
}

/* ---- the boot ROM ---- */
__attribute__((used)) void rom_first(void)
{
	if (VTOR)
		lead(VTOR);
}

/* It takes a command and carries it out inside its interrupt */
void rom_usb(void)
{
	for (int i = 0; i < 31; i++)
		COMMAND[i] = next[i];
}

static void send(uint8_t kind, uint8_t sub)
{
	for (int i = 0; i < 31; i++)
		next[i] = i < 4 ? (uint8_t)"USBC"[i] : 0;
	next[15] = kind;
	next[16] = sub;
	REG(0xe000e200) = USB;
	__asm__ volatile("dsb\n isb");
}

__attribute__((used, noreturn)) void rom_rest(uint32_t sp)
{
	uint32_t control, masked, alone = !VTOR, sent = 0;
	__asm__ volatile("mrs %0, control\n mrs %1, primask" : "=r"(control), "=r"(masked));
	happens(alone ? 'u' : 'U');
	if (control || masked || (ICSR & 0x1ff) || (alone ? CSR & 1 : !(CSR & 1) || sp != 0x107f00))
		wrong("USB recovery does not begin as after a restart");
	if (alone)
		over();
	REG(0xe000e100) = USB;
	for (uint32_t began = now();;) {
		uint32_t ms = now();
		WD_CTL |= 1;
		if (y->kind == 'R' && ms - began > 3000) /* by then all that it might have taken for a good sign has come */
			__asm__ volatile("udf #0");
		if ((y->kind == 'c' || y->kind == 'p') && ms > 5000)
			CONNECTED = 0x100;
		if (y->kind == 'p' && ms > 5000 + 20 * sent && sent < 100) {
			send(sent++ % 2 ? 0xcc : 0xcd, 0x13);
			if (!(CSR & 1) || !VTOR)
				wrong("a question of the computer stops the timer");
		} else if (sent == 100) {
			send(0xcd, 0x20);
			if ((CSR & 1) || VTOR || (ICSR & 1u << 26))
				wrong("a program from the computer begins with a timer beside it");
			happens('p');
			WD_CTL = 0x5f;
		}
		__asm__ volatile("wfi");
	}
}
__asm__(
	".section .rom,\"ax\"\n .syntax unified\n .thumb\n"
	".org 0x2c\n ldr r1, =rom_first\n bx r1\n .ltorg\n"     /* 0x112c */
	".org 0x4c\n .word 0xffeef7ff, 0xfcf4f003\n"           /* 0x114c: bl 0x112c; bl 0x4b3c */
	" mov r0, sp\n ldr r1, =rom_rest\n bx r1\n .ltorg\n"
	".org 0x3a3c\n bx lr\n"                                /* 0x4b3c */
	".previous\n");

/* ---- the boot program ---- */
__attribute__((naked)) static void mask(void) { __asm__ volatile("cpsid i\n bx lr"); }

/* With all registers full of numbers, and interrupts in between */
__attribute__((naked, noinline)) static void busy(uint32_t *to, const uint32_t *from, uint32_t turns)
{
	(void)to, (void)from, (void)turns;
	__asm__ volatile(
		"push {r4-r11, lr}\n push {r0, r1}\n vldmia r1, {s0-s31}\n mov r0, r2\n add r1, #128\n ldmia r1, {r1-r12, lr}\n"
		"1: subs r0, #1\n bne 1b\n"
		"ldr r0, [sp]\n vstmia r0, {s0-s31}\n add r0, #128\n stmia r0, {r1-r12, lr}\n pop {r0, r1}\n pop {r4-r11, pc}");
}

static void work(uint32_t ms)
{
	for (uint32_t t = now(); now() - t < ms;) {
		REQUEST = ++page;
		for (int i = 0; i < 46; i++)
			in[i] = any();
		busy(out, in, 1000 + any() % 3000);
		for (int i = 0; i < 45; i++)
			if (in[i] != out[i]) {
				wrong("an interrupt changes a register");
				return;
			}
	}
}

/* what somebody sees who looks at the display */
static char seen(void)
{
	uint32_t h = fnv(FNV_START, (const uint32_t *)pixels, sizeof(pixels) / 4);
	const char *names = "aAfF", *w = y->want + s.log_n;
	if (h == s.black || h == s.picture || h == s.bytes)
		return h == s.black ? 'k' : h == s.picture ? 'P' : 'w';
	for (int i = 0; i < 4; i++)
		if (s.words[i] == h)
			return names[i];
	for (int i = 0; i < 4; i++) /* seen for the first time: then it is what it has to be, and from now on nothing else */
		if (!s.words[i] && *w == names[i]) {
			s.words[i] = h;
			return *w;
		}
	return '?';
}

/* its program for the startup picture */
static void show(void (*recovery)(void), reader read, void *message)
{
	(void)recovery, (void)message;
	if (y->empty && !cable(now())) {
		happens('b');
		over();
	}
	if (y->kind == 'q')
		for (;;)
			WD_CTL |= 1;
	for (uint32_t i = 0; i < sizeof(pixels); i++)
		pixels[i] = 0x55;
	read(pixels, 0, 40);
	read(pixels + 20480, 40, 40);
	happens(seen());
	LIGHT = 7;
	if (y->kind == 'T') {
		spy = 1;
		REG(BITES) = 1000;
	}
}

static void area(uint8_t *to, uint32_t sector, uint32_t count) /* reads the boot area */
{
	for (uint32_t i = 0; i < count * 512; i++) {
		uint32_t at = sector * 512 + i;
		to[i] = at < sizeof(startup) ? ((const uint8_t *)&startup)[at] : 0;
	}
}

__attribute__((naked)) static void call_loader(void)
{
	__asm__ volatile(
		"push {r4-r11, lr}\n ldr r0, =at_call\n str sp, [r0]\n ldr r0, =from_call\n adr r1, 1f\n str r1, [r0]\n"
		"ldr r0, =words\n ldr r12, [r0, #4]\n ldr r0, =in\n ldmia r0, {r0-r11}\n blx r12\n .balign 4\n 1: pop {r4-r11, pc}\n .ltorg");
}

__attribute__((naked)) static void loader(void)
{
	__asm__ volatile("push {r0-r12, lr}\n mov r0, sp\n bl loaded\n .ltorg");
}

static int net_is_there(void) { return !y->quiet || y->count > 0; }

__attribute__((used)) void loaded(const uint32_t *r)
{
	int ok = (uint32_t)(r + 14) == at_call && r[13] >= from_call - 3 && r[13] <= from_call + 1;
	for (int i = 0; i < 12; i++)
		ok &= r[i] == in[i];
	if (!ok)
		wrong("the boot loader finds other registers");
	if (VTOR != (net_is_there() ? TABLE : 0) || CSR != 4 || RVR != 0x1234 || (ICSR & 1u << 26))
		wrong("a timer goes on beside the boot loader");
	if (words.picture != (uint32_t)show || words.loader != (uint32_t)loader || *(uint16_t *)((uint32_t)mask & ~1u) != 0xb672)
		wrong("the boot program is not as it was");
	if (on(y->play, now()))
		wrong("the boot loader comes before Play is let go");
	if (y->kind == '2' && ++s.ordinary < 200) { /* once more, at another time */
		s.log_n = 0;
		s.failed += failed;
		failed = 0;
		s.clock += any() % 100000;
		restart();
	}
	happens('L');
	if (y->kind == 'G')
		__asm__ volatile("udf #0");
	over();
}

/* where the net leads to when it is done with the first part: the main part of the boot program */
__attribute__((naked)) static void entry(void) { __asm__ volatile("push {r0-r12, lr}\n mov r0, sp\n bl boot\n .ltorg"); }

__attribute__((used)) void boot(const uint32_t *r)
{
	void (*recovery)(void) = (void (*)(void))r[0];
	uint32_t masked, net = VTOR != 0, word = WISH_WORD == WISH && cable(now());
	__asm__ volatile("mrs %0, primask" : "=r"(masked));
	int ok = (uint32_t)(r + 14) == 0x1017e0 && r[1] == in[1] && r[2] == (uint32_t)entry && r[13] == in[13] && !masked;
	for (int i = 4; i < 12; i++)
		ok &= r[i] == in[i];
	if (!ok)
		wrong("the boot program finds other registers");
	if (net != (net_is_there() && !word) || (net && (VTOR != TABLE || !(CSR & 1))) || (!net && (r[0] != 0x114d || CSR != 4)))
		wrong("the net is there when it must not be, or the other way round");
	WISH_WORD = 0;
	if (word)
		recovery();
	if (y->kind == 'H')
		for (;;)
			WD_CTL |= 1;
	((picture_program)words.picture)(recovery, area, 0);
	switch (y->kind) {
	case 'm':
		mask();
		/* fall through */
	case 'h':
		for (;;)
			WD_CTL |= 1;
	case 'd':
		for (;;)
			;
	case 'x':
		__asm__ volatile("udf #0");
		break;
	case 'e':
		REG(0x60000000) = 1;
		break;
	case 'j':
		((void (*)(void))0x70000001)();
		break;
	case 'g':
		recovery();
		break;
	case 's':
		for (;;) {
			REQUEST = ++page;
			WD_CTL |= 1;
			__asm__ volatile("wfi");
		}
	}
	work(y->kind == '2' ? 60 : 1000);
	call_loader();
}

/* ---- a start: the first boot record brings the second one into memory, and goes there ---- */
static void begin(void)
{
	s.began = now();
	const uint8_t *from = y->quiet ? quiet_from : net_from;
	uint32_t size = (uint32_t)(y->quiet ? quiet_to - quiet_from : net_to - net_from), first = 0;
	for (uint32_t i = 0; i < ROOM; i++)
		((uint8_t *)PLACE)[i] = i < size ? from[i] : 0;
	/* what tools/bootlogo.py fills in */
	const uint32_t places[6] = {
		(uint32_t)entry, (uint32_t)&words.picture, (uint32_t)show, (uint32_t)&words.loader, (uint32_t)loader, (uint32_t)mask & ~1u
	};
	for (int i = 0; i < 6; i++)
		REG(PLACE + 20 + 4 * i) = places[i];
	words.picture = (uint32_t)show;
	words.loader = (uint32_t)loader;
	first = REG(PLACE + 16);
	if (y->kind == 'B') /* the first instructions end with a long jump to the rest: that is where the fault is */
		for (uint32_t p = first & ~1u;; p += 2) {
			uint32_t a = *(uint16_t *)p, b = *(uint16_t *)(p + 2);
			if ((a & 0xfc00) == 0xf000 && (b & 0xf800) == 0xb800) {
				*(uint16_t *)(p + 4 + ((a & 0x3ff) << 12 | (b & 0x7ff) << 1)) = 0xde00;
				break;
			}
		}
	lead(0);
	lead(TABLE);
	CSR = 4;
	RVR = 0x1234;
	REG(0xe000ed88) |= 0xf00000;                    /* the boot program calculates with fractions, too */
	REG(0xe000ed20) = 0x80000000;                   /* see another() */
	FAKE(0xc0000000) = 3;
	FAKE(0xc0001000) = 0x3000001;
	FAKE(0xc0001008) = 3;
	FAKE(0xc001003c) = y->empty ? 500 : 900;
	FAKE(0xc0010020) = 3;
	FAKE(0xc01c0304) = 0x10000;
	watchdog(y->kind == 'T' ? 0 : 0x1d);            /* the net does not take it for granted */
	FAKE(0xc0190418) = 0;
	FAKE(0xc0140104) = 0;
	for (int i = 0; i < 14; i++)
		in[i] = any();
	in[0] = 0x114d;
	in[12] = first;
	__asm__ volatile("dsb\n isb\n ldr r12, =in\n ldr r0, =0x1017e0\n mov sp, r0\n cpsie i\n ldr lr, [r12, #52]\n ldmia r12, {r0-r12}\n bx r12\n .ltorg");
}

void main(void)
{
	REG(0x40000008) = 0xffffffff;
	REG(0x40000004) = 0xffffffff;
	REG(0x40000000) = 1;
	last = CLOCK;
	if (s.magic != 0x57c0de57) { /* switched on for the first time */
		s.magic = 0x57c0de57;
		s.rng = 1;
		startup.magic = STARTUP_MAGIC;
		for (uint32_t i = 0; i < STARTUP_WORDS; i++)
			((uint32_t *)startup.colour)[i] = any() >> 16 | any() << 16;
		startup.sum = fnv(FNV_START, (const uint32_t *)startup.colour, STARTUP_WORDS);
		for (uint32_t i = 0; i < sizeof(pixels); i++)
			pixels[i] = 0;
		s.black = fnv(FNV_START, (const uint32_t *)pixels, sizeof(pixels) / 4);
		area(pixels, 0, 80);
		s.bytes = fnv(FNV_START, (const uint32_t *)pixels, sizeof(pixels) / 4);
		const uint8_t *px = (const uint8_t *)&startup + offsetof(struct startup, px);
		for (uint32_t i = 0; i < sizeof(pixels) / 2; i++) {
			uint32_t c = startup.colour[0][px[i]];
			pixels[2 * i] = (uint8_t)(c >> 8);
			pixels[2 * i + 1] = (uint8_t)c;
		}
		s.picture = fnv(FNV_START, (const uint32_t *)pixels, sizeof(pixels) / 4);
		for (uint32_t i = 0; i < 4; i++)
			s.words[i] = 0;
		static char line[80];
		struct { char *at; uint32_t size; } arg = { line, sizeof(line) };
		host(0x15, &arg);
		s.minutes = 0;
		for (const char *p = line; *p; p++)
			s.minutes |= p[0] == ' ' && p[1] == 'l';
		s.all_failed = 0;
		tell(0);
	}
	y = &stories[s.story];
	begin();
}
