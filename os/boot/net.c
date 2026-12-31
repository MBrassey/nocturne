/* The safety net: a way to USB recovery that no damage in the built-in storage can take away.
 *
 * The player's own boot program shows the startup picture, prepares the tables of the built-in storage and loads the boot loader (stub.c)
 * from there. With certain damage it waits at these tables for ever, feeds the watchdog while it does so, and never looks at a button.
 * So one word in it is changed, and it is led here first (net_entry.S, tools/bootlogo.py).
 *
 *   Every start is counted, by the first instructions. When it is the boot loader's turn, the count begins anew.
 *   Until then a timer looks on a hundred times a second, whatever the boot program is doing. It restarts the player if
 *     Play has been down for HELD                         the next start then goes to USB recovery and says so on the display,
 *     nothing has been asked of the storage for STILL,
 *     all of it takes longer than LONGEST, or it crashes   the third time as above.
 *   A crash still counts when the boot loader has begun: if the storage cannot be read, the boot program takes anything for it.
 *   After six starts that came to nothing the first instructions go to USB recovery by themselves: then the net is at fault, too.
 *   So nothing but the boot loader's turn sets the count back, not even USB recovery: nobody knows whether that has worked. Whoever
 *   wants a normal start after it leaves a note that says so.
 *
 * On the way it gives the boot program the startup picture in the chosen colours.
 *
 * Who asks for USB recovery by the word in memory (power.c, stub.c, tools/flash.py) gets it as if none of this were there. The boot loader
 * need not know of any of this, and may be of any version. All of it lies in memory between the pieces of the boot program, variables, too.
 *
 * Nothing in here waits for anything but the timer, and in such a wait only the timer feeds the watchdog. So if that one is dead, the
 * player restarts. The boot ROM's USB recovery feeds it, too: so that only begins once the timer beside it has been seen at work.
 * The rules for the player's hardware: no wfi, no change of the clock's speed, no switching off with the cable in. */
#include "net.h"
#include "startup.h"
#include "net_words.h"

#define REG(a)       (*(volatile uint32_t *)(a))
#define RMU_CTL      REG(IO)
#define COREPLL      REG(IO + 0x110)
#define DEVPLL       REG(IO + 0x114)
#define CMU_CTL      REG(IO + 0x1000)
#define CMU_DEVCLKEN REG(IO + 0x1008)
#define PMU_OFF      (IO + 0x10020) /* these as in power.c */
#define PMU_WAKERS   (IO + 0x10024)
#define WAKERS       0x817u
#define PMU_KEY      (IO + 0x1002c)
#define PLAY_DOWN    (REG(PMU_KEY) & 2)
#define USB_VOLTS    (REG(IO + 0x10040) & 0x3ff)
#define CLOCK_CTL    (IO + 0x30000)
#define CLOCK_KEEP   (IO + 0x30004)
#define WD_CTL       REG(IO + 0x3001c)
#define WD_ON        0x1d           /* as the boot ROM sets it: it restarts the player after about 11 s */
#define USB_ADDRESS  (REG(IO + 0x140104) & 0x7f)
#define STORAGE      2u             /* its bit in RMU_CTL and CMU_DEVCLKEN */
#define REQUEST      REG(IO + 0x150018) /* the page of the storage that was asked for last */
#define PWM_DUTY     REG(IO + 0x190418)
#define WIO1         (IO + 0x1c0304)
#define ICSR         REG(0xe000ed04)
#define VTOR         REG(0xe000ed08)
#define SYST_CSR     REG(0xe000e010)
#define SYST_RVR     REG(0xe000e014)
#define SYST_CVR     REG(0xe000e018)

#define WISH_WORD    REG(0x130000)  /* whoever wants USB recovery leaves.. */
#define WISH         0xadf0adf0u    /* ..this here, and restarts */
#define PICTURE_AT   0x107000       /* 25 KB that nobody needs before the tables */

/* the boot ROM's USB recovery, as in recovery.c */
#define ROM_ENTRY    0x114cu
#define ROM_START    0xffeef7ffu
#define ROM_NEXT     0xfcf4f003u
#define ROM_STACK    0x107f00u
#define COMMAND(o)   REG(0x100ae8 + (o))
#define USBC         0x43425355u
#define PROGRAM      0x20cdu
#define CONFIGURED   (REG(0x100adc) >> 8 & 0xff)
#define USB          (16 + 12)

/* Hundredths of a second. The longest work that a start does honestly was found to be 72 seconds: the lists of all four chips made anew.
 * The longest that a good storage lets the boot program wait is a tenth of a second. */
#define SECOND   100u
#define HELD     550u           /* the boot loader has its 6 s from later on */
#define STILL    (2 * SECOND)
#define LONGEST  (300 * SECOND)
#define LONG     (10 * SECOND)  /* far longer than an ordinary start: from then on the light tells that something goes on */
#define PATIENCE (300 * SECOND) /* for a cable, or for a computer */
#define PRESSED  SECOND         /* Play, to leave USB recovery */
#define FAILS    3

/* What a start is for: USB recovery because of Play, because of the starts before; or a normal one, however many have failed */
enum { START, ASKED, FAILED, ONCE_MORE };
enum { BEFORE, PICTURE, TABLES, LOADER, WORDS, RECOVERY }; /* how far it is */
enum { NOTHING, PLUGGED_IN, TOO_LONG };          /* what the timer has to say to show() */
#define HUNG (MARK + 0xff)                       /* in the place of the colour while the clock is asked for it */

/* In COUNT. The first two are there twice, the second time with every bit turned round. */
struct notes {
	uint32_t starts[2];     /* in a row that came to nothing, with this one: net_entry.S */
	uint32_t wish[2];       /* what the next start is for */
	uint32_t colour;        /* the chosen one */
	uint32_t took;          /* the last start that did come to its end: how long, and above it the longest time without a request */
	uint32_t where, when;   /* the last one that did not: the place in the boot program; how long, and above it how far it was */
};
#define NOTES ((volatile struct notes *)COUNT)

typedef void (*reader)(uint8_t *to, uint32_t sector, uint32_t count);
typedef void (*picture_program)(void (*recovery)(void), reader read, void *message);

extern volatile struct {
	uint32_t main;
	uint32_t *picture_at, picture;
	uint32_t *loader_at, loader;
	uint16_t *mask_at;
} record;                       /* net_entry.S */
extern void to_loader(void), on_tick(void), on_fault(void);
extern const uint32_t beside_from[];
extern uint32_t beside_begin[], beside_end[];

static volatile struct {
	uint8_t count, wish, stage, let_go, good, colour, cable, low, light, turn;
	uint32_t ticks, held, up, still, longest, page, plugged, mhz, slower;
	uint32_t csr, rvr;
	void (*recovery)(void);
	reader read;
} g;

/* ---- what is kept from one start to the next ---- */
static uint32_t noted(const volatile uint32_t n[2], uint32_t most)
{
	uint32_t v = n[0];
	return n[1] == ~v && v - MARK <= most ? v - MARK : 0;
}

static void note(volatile uint32_t n[2], uint32_t v)
{
	v = v ? MARK + v : 0;
	n[0] = v;
	n[1] = ~v;
}

static void __attribute__((noreturn)) again(uint32_t wish)
{
	note(NOTES->starts, g.count);
	note(NOTES->wish, wish);
	__asm__ volatile("dsb");
	WD_CTL = 0x5f; /* now */
	for (;;)
		;
}

/* For whoever wants to know later why a start did not come to its end */
static void remember(uint32_t place)
{
	NOTES->where = place;
	NOTES->when = (uint32_t)g.stage << 24 | g.ticks;
}

/* A start that comes to nothing */
static void __attribute__((noreturn)) failed(const uint32_t *frame)
{
	remember(frame[6]);
	again(START);
}

static void recover(void) __attribute__((noreturn));
static void show(void) __attribute__((noreturn));

/* The boot program does not know how to go on: neither copy of the system can be used. The words come with the next start, when nothing
 * is under way with the storage, or at once if this is that start already. */
static void gave_up(void)
{
	if (g.wish)
		show();
	remember((uint32_t)__builtin_return_address(0));
	again(ASKED);
}

/* ---- the timer ---- */
/* It counts the processor's cycles, and the boot program changes their speed all the time: it sends each piece of the picture slowly and
 * makes the next one ready fast. So the highest speed counts that was seen lately. In doubt the timer is too slow, never too fast. */
static uint32_t cycles(void)
{
	uint32_t c = CMU_CTL, mhz = 24;
	if (c & 2)
		mhz = ((c & 1 ? COREPLL : DEVPLL) & 0x7f) * 6 >> (c >> 4 & 3);
	if (mhz >= g.mhz || ++g.slower > 10) {
		g.mhz = mhz > 24 ? mhz : 24;
		g.slower = 0;
	}
	return g.mhz * 10000 - 1;
}

/* There are two signs for a cable. The second one, a voltage, only counts once it has been seen to be low without one. */
static int plugged(void)
{
	if (REG(POWER) & CABLE)
		return 1;
	if (USB_VOLTS <= 512)
		g.low = 1;
	return g.low && USB_VOLTS > 512;
}

/* Out of whatever the boot program is stuck in, to somewhere else: the return from this interrupt leads there, with a stack of its own. */
static void __attribute__((noreturn)) go(void (*to)(void))
{
	uint32_t *f = (uint32_t *)STACK - 8;
	for (int i = 0; i < 6; i++)
		f[i] = 0;
	f[6] = (uint32_t)to & ~1u;
	f[7] = 1u << 24;
	__asm__ volatile("dsb\n msr msp, %0\n bx %1" : : "r"(f), "r"(0xfffffff9u) : "memory"); /* it reads f[] */
	__builtin_unreachable();
}

/* It does not go on. The words need no storage, whatever is wrong with that, and USB recovery needs no words. */
static void __attribute__((noreturn)) stuck(const uint32_t *frame)
{
	if (g.wish && g.stage == BEFORE)
		go(show);
	if (g.wish && g.stage != RECOVERY && g.cable)
		go(recover);
	failed(frame);
}

/* The boot program is at work. */
static void look_on(const uint32_t *frame)
{
	if (g.held >= HELD) {
		remember(frame[6]);
		again(ASKED);
	}
	if (g.stage == LOADER) /* it only waits for Play to be let go */
		return;
	if ((RMU_CTL & STORAGE) && (CMU_DEVCLKEN & STORAGE) && REQUEST != g.page) {
		g.page = REQUEST;
		if (g.still > g.longest)
			g.longest = g.still;
		g.still = 0;
	}
	g.still++;
	if (g.still > STILL || g.ticks > LONGEST)
		failed(frame);
	/* The display's wires are those of the storage as well, so nothing can be drawn. The light has its own. */
	if (g.stage == TABLES && g.ticks > LONG) {
		uint32_t t = g.ticks / 20 % 10, duty = PWM_DUTY;
		if (!g.light)
			g.light = (uint8_t)duty;
		if (g.light)
			PWM_DUTY = (duty & 0xffff0000u) | (2 + (t < 5 ? 5 - t : t - 5));
	}
}

/* The words are there, and no cable is in. */
static void wait_for_cable(void)
{
	WD_CTL |= 1;
	if (g.let_go && g.held >= PRESSED)
		again(ONCE_MORE);
	g.plugged = plugged() ? g.plugged + 1 : 0;
	if (g.plugged > 30)
		g.turn = PLUGGED_IN;
	else if (g.ticks >= PATIENCE)
		g.turn = TOO_LONG;
}

__attribute__((used)) void tick(const uint32_t *frame)
{
	uint32_t period = cycles(), down = PLAY_DOWN;
	if (SYST_RVR != period) {
		SYST_RVR = period;
		SYST_CVR = 0;
	}
	g.ticks++;
	g.up = down ? 0 : g.up + 1; /* let go is what lasts for 50 ms */
	if (g.up >= 5) {
		g.let_go = 1;
		g.held = 0;
	} else {
		g.held++;
	}
	if (!g.wish)
		look_on(frame);
	else if (g.stage == WORDS)
		wait_for_cable();
	else if (g.ticks > (g.stage == BEFORE ? SECOND : 5 * SECOND))
		stuck(frame);
}

__attribute__((used)) void fault(const uint32_t *frame)
{
	stuck(frame);
}

__attribute__((section(".vectors"), aligned(256), used)) static void (*const vectors[64])(void) = {
	[1 ... 14] = on_fault, [15] = on_tick, [16 ... 63] = on_fault
};

/* ---- the display ---- */
/* The chosen colours. After a start that came to nothing the clock is not asked again. If ever a start hangs in that, then never again
 * until the player has been off, and the colours are the ordinary ones. */
static uint8_t colour(void)
{
	uint32_t four[4], c = NOTES->colour;
	if (g.count <= 1 && c != HUNG) {
		NOTES->colour = HUNG;
		__asm__ volatile("dsb");
		for (uint32_t i = 0; i < 4; i++)
			four[i] = REG(KEPT_AT(i) - 0xc0000000u + IO);
		c = MARK + kept_theme(four);
		NOTES->colour = c;
	}
	return c - MARK < NTHEMES ? (uint8_t)(c - MARK) : 0;
}

static void put(uint8_t *to, uint32_t i, uint32_t c)
{
	to[2 * i] = (uint8_t)(c >> 8);
	to[2 * i + 1] = (uint8_t)c;
}

/* The boot program asks for the startup picture in two halves, 40 sectors each. Here is what it gets: finished pixels, or black
 * if there is no good picture. The battery has been looked at then, so from now on this start counts: see show_picture(). */
static void picture(uint8_t *to, uint32_t sector, uint32_t count)
{
	const struct startup *s = (const struct startup *)PICTURE_AT;
	note(NOTES->starts, g.count);
	if (sector + count > 80)
		return;
	if (!sector) {
		g.read((uint8_t *)PICTURE_AT, 0, sizeof(*s) / 512);
		g.good = s->magic == STARTUP_MAGIC && s->sum == fnv(FNV_START, (const uint32_t *)s->colour, STARTUP_WORDS);
		g.colour = g.good ? colour() : 0;
	}
	const uint8_t *px = s->px[0] + sector * 256;
	const uint16_t *c = s->colour[g.colour];
	int good = g.good;
	for (uint32_t i = 0; i < count * 256; i++)
		put(to, i, good ? c[px[i]] : 0);
}

/* The same for the words. They come from here, so the storage is not needed. */
static void words(uint8_t *to, uint32_t sector, uint32_t count)
{
	int top = (int)sector * 2, rows = (int)count * 2, is = 1 << (g.wish - ASKED) | (g.cable ? 4 : 8);
	note(NOTES->starts, g.count);
	for (uint32_t i = 0; i < count * 256; i++)
		put(to, i, 0);
	for (const struct piece *p = pieces; p < pieces + sizeof(pieces) / sizeof(*p); p++) {
		if (((p->when & 3) && !(p->when & 3 & is)) || ((p->when & 12) && !(p->when & 12 & is)))
			continue;
		uint32_t c = colours[g.colour][p->colour];
		const uint8_t *from = ink + p->at;
		for (int y = p->y - top; y < p->y - top + p->h; y++, from += p->w / 4)
			for (uint32_t x = 0; y >= 0 && y < rows && x < p->w; x++) {
				uint32_t shade = from[x / 4] >> 2 * (x % 4) & 3;
				if (shade)
					put(to, (uint32_t)y * 128 + p->x + x, (c >> 11) * shade / 3 << 11 | (c >> 5 & 63) * shade / 3 << 5 | (c & 31) * shade / 3);
			}
	}
}

/* These registers stay powered while the player is off, and lose a write that comes right after another one. So each gets a time of its
 * own, in the middle between two looks of the timer, which writes to the watchdog. */
static void lasting(uint32_t addr, uint32_t v)
{
	for (uint32_t t = g.ticks; g.ticks == t;)
		;
	while (SYST_CVR > SYST_RVR / 2)
		;
	REG(addr) = v;
}

/* As power_off() does it, and only without a cable: with one the player would stay half on. Returns if it does not go off. */
static void switch_off(void)
{
	PWM_DUTY &= 0xffff0000u;
	if (REG(CLOCK_CTL) & 1) { /* an alarm that has come would switch it on again at once */
		lasting(CLOCK_CTL, REG(CLOCK_CTL));
		lasting(CLOCK_KEEP, 0xa596);
	}
	lasting(PMU_KEY, (REG(PMU_KEY) & ~0x1c0u) | 0x82);
	uint32_t pin = REG(WIO1) & ~0xe00000u, on = REG(PMU_OFF);
	lasting(WIO1, pin & 0x10000 ? pin : pin | 0x600000);
	lasting(PMU_WAKERS, WAKERS);
	lasting(POWER, 0x01f00e1f);
	if (REG(PMU_WAKERS) != WAKERS || plugged())
		return;
	lasting(PMU_OFF, on & ~2u);
	lasting(PMU_OFF, on & ~3u); /* here it goes off */
	for (uint32_t t = g.ticks; g.ticks - t < SECOND;)
		;
	lasting(PMU_OFF, on);
}

/* Says what is going on, and leads to USB recovery when there is a cable. */
static void show(void)
{
	for (;;) {
		g.stage = PICTURE;
		g.ticks = 0;
		g.cable = (REG(POWER) & CABLE) || g.turn == PLUGGED_IN;
		g.colour = colour();
		((picture_program)record.picture)(g.recovery, words, 0);
		if (g.cable)
			recover();
		g.ticks = g.plugged = g.turn = 0;
		g.stage = WORDS;
		while (!g.turn)
			;
		/* The first instructions go by the first sign, and have a say in it: perhaps the sixth time. And if only the voltage has told of a
		 * cable all the time, there may be one, so the player is not switched off: the next start asks the first sign once more. */
		if ((REG(POWER) & CABLE) || (g.turn == TOO_LONG && USB_VOLTS > 512))
			again(g.wish);
		if (g.turn == TOO_LONG)
			switch_off();
	}
}

/* ---- USB recovery, with a timer beside it (recovery.c tells more). From here on nothing in the net's own place may be needed. ---- */
#define BESIDE __attribute__((section(".beside"), noinline, used))
static struct {
	uint32_t vectors[64];
	uint32_t wish, low, waited, out, up, let_go, held;
	void (*usb)(void); /* the ROM's own */
	volatile uint32_t ticks;
} b __attribute__((section(".beside_data"), aligned(256)));

BESIDE static void leave_note(uint32_t wish)
{
	NOTES->wish[0] = MARK + wish;
	NOTES->wish[1] = ~(MARK + wish);
}

BESIDE static void __attribute__((noreturn)) leave(uint32_t wish)
{
	RMU_CTL &= ~0x18000u; /* USB off */
	leave_note(wish);
	__asm__ volatile("dsb");
	WD_CTL = 0x5f;
	for (;;)
		;
}

/* Once more. It has been counted as a start that comes to nothing, so after some of these the first instructions go there without us. */
BESIDE static void beside_fault(void) { leave(b.wish); }

/* As if unplugged for half a second, or the computer would not notice. Then into the ROM's routine once more. */
BESIDE static void __attribute__((noreturn)) start_again(void)
{
	uint32_t *f = (uint32_t *)(ROM_STACK - 32);
	RMU_CTL &= ~0x18000u;
	for (int i = 0; i < 50; i++) {
		while (!(SYST_CSR & 1u << 16))
			;
		WD_CTL |= 1;
	}
	for (int i = 0; i < 6; i++)
		f[i] = 0;
	f[6] = ROM_ENTRY;
	f[7] = 1u << 24;
	__asm__ volatile("dsb\n msr msp, %0\n bx %1" : : "r"(f), "r"(0xfffffff9u) : "memory");
	__builtin_unreachable();
}

/* The ROM carries out a command inside its USB interrupt, and a program from the computer starts right after that. It brings an interrupt
 * table of its own and knows nothing of a timer. It may well repair the player, so a normal start comes next. */
BESIDE static void beside_usb(void)
{
	b.usb();
	if (COMMAND(0) == USBC && (COMMAND(12) >> 24 | (COMMAND(16) & 0x7f) << 8) == PROGRAM) {
		leave_note(ONCE_MORE);
		SYST_CSR = 0;
		ICSR = 1u << 25;
		VTOR = 0;
		__asm__ volatile("dsb\n isb");
	}
}

BESIDE static void beside_tick(void)
{
	if (b.ticks < 2) { /* the ROM's routine has not begun: see beside() */
		b.ticks++;
		return;
	}
	uint32_t volts = USB_VOLTS;
	if (volts <= 512)
		b.low = 1;
	b.out = (REG(POWER) & CABLE) || (b.low && volts > 512) ? 0 : b.out + 1;
	if (b.out > SECOND)
		leave(b.wish); /* the words for it come with the next start */
	b.up = PLAY_DOWN ? 0 : b.up + 1;
	if (b.up >= 5) {
		b.let_go = 1;
		b.held = 0;
	} else if (++b.held >= PRESSED && b.let_go) {
		leave(ONCE_MORE);
	}
	b.waited = CONFIGURED == 1 || USB_ADDRESS ? 0 : b.waited + 1;
	if (b.waited >= PATIENCE)
		leave(ONCE_MORE);
	if (b.waited % (7 * SECOND) == 7 * SECOND - 1)
		start_again();
}

BESIDE static void __attribute__((noreturn)) beside(void)
{
	const volatile uint32_t *rom = (const volatile uint32_t *)0;
	__asm__ volatile("" : "+r"(rom)); /* its interrupt table lies at address 0 */
	for (uint32_t i = 0; i < 2; i++) {
		REG(0xe000e180 + 4 * i) = ~0u;
		REG(0xe000e280 + 4 * i) = ~0u;
	}
	for (uint32_t i = 0; i < 64; i++)
		b.vectors[i] = i < 16 ? (uint32_t)beside_fault : rom[i];
	b.usb = (void (*)(void))b.vectors[USB];
	b.vectors[USB] = (uint32_t)beside_usb;
	b.vectors[15] = (uint32_t)beside_tick;
	COMMAND(0) = 0;
	REG(0x100adc) = 0;
	VTOR = (uint32_t)b.vectors;
	SYST_RVR = 480000 - 1; /* the ROM's routine runs at 48 MHz */
	SYST_CVR = 0;
	SYST_CSR = 7;
	/* The ROM's routine feeds the watchdog, so with a dead timer nothing would ever end this. Here, with all as it will be there, the
	 * timer has to come twice before that begins; else the watchdog ends it, and after some of these the first instructions go there. */
	__asm__ volatile("dsb\n isb\n movs r2, #0\n msr basepri, r2\n mov sp, %0\n msr control, r2\n isb\n cpsie i\n"
		"1: ldr r2, [%2]\n cmp r2, #2\n blo 1b\n bx %1"
		: : "r"(ROM_STACK), "r"(ROM_ENTRY | 1), "r"(&b.ticks) : "r2", "cc", "memory");
	__builtin_unreachable();
}

static void recover(void)
{
	__asm__ volatile("cpsid i");
	g.stage = RECOVERY;
	SYST_CSR = 0;
	ICSR = 1u << 25;
	if (REG(ROM_ENTRY) != ROM_START || REG(ROM_ENTRY + 4) != ROM_NEXT) { /* not the ROM that we know: as the boot program would */
		note(NOTES->wish, ONCE_MORE);
		VTOR = 0;
		__asm__ volatile("dsb\n isb\n cpsie i");
		g.recovery();
		again(ONCE_MORE);
	}
	for (uint32_t i = 0; i < (uint32_t)(beside_end - beside_begin); i++)
		beside_begin[i] = beside_from[i];
	b.wish = g.wish;
	b.low = g.low;
	__asm__ volatile("dsb\n isb");
	void (*on)(void) = beside;
	__asm__ volatile("" : "+r"(on)); /* too far away for a plain call */
	on();
	__builtin_unreachable();
}

/* ---- in the boot program's places ---- */
/* Its call to the program for the startup picture. That one first of all switches off if the battery is empty and there is no cable; such
 * a start did not come to nothing. It is the only way to the storage's tables, with words or without: whoever comes back from here has
 * enough power for what may be written there. */
static void show_picture(void (*recovery)(void), reader read, void *message)
{
	if (!(REG(POWER) & CABLE))
		note(NOTES->starts, g.count - 1u);
	if (g.wish)
		show();
	g.read = read;
	g.stage = PICTURE;
	((picture_program)record.picture)(recovery, picture, message);
	g.stage = TABLES;
}

/* Its call to the boot loader. That one waits as well while Play is down, so this takes no longer; but here the timer goes on, and it
 * leads to USB recovery with words on the display. Returns where the boot loader is. The interrupt table stays, for a crash: the boot
 * loader sets it back before it starts a system, and the original system has its own before it lets any interrupt in. */
__attribute__((used)) uint32_t arrived(void)
{
	g.stage = LOADER;
	for (uint32_t i = 0; PLAY_DOWN && i < 40000000; i++) /* 10 s at least, if ever there should be no timer */
		WD_CTL |= 1;
	SYST_CSR = 0;
	ICSR = 1u << 25;
	SYST_RVR = g.rvr;
	SYST_CVR = 0;
	SYST_CSR = g.csr;
	if (g.light)
		PWM_DUTY = (PWM_DUTY & 0xffff0000u) | g.light;
	*record.picture_at = record.picture;
	*record.loader_at = record.loader;
	*record.mask_at = 0xb672;
	NOTES->took = g.longest << 16 | (g.ticks & 0xffff);
	note(NOTES->starts, 0);
	__asm__ volatile("dsb\n isb");
	return record.loader;
}

/* From the first instructions (net_entry.S). r0: what the boot program is told about the way to USB recovery */
__attribute__((used)) void begin(void (**r0)(void))
{
	uint32_t count = noted(NOTES->starts, LAST), wish = noted(NOTES->wish, ONCE_MORE);
	note(NOTES->wish, 0);
	if (count <= 1 || wish == ONCE_MORE) /* a wish comes from a start that has been counted. This one is older, if there is one */
		wish = START;
	else if (!wish && count > FAILS)
		wish = FAILED;
	if ((WISH_WORD == WISH && (REG(POWER) & CABLE)) || *record.picture_at != record.picture || *record.loader_at != record.loader
		|| *record.mask_at != 0xb672) {
		note(NOTES->starts, 0);
		return; /* as if there was no net */
	}
	WD_CTL = WD_ON;
	g.count = (uint8_t)count;
	g.wish = (uint8_t)wish;
	g.recovery = *r0;
	*r0 = gave_up;
	*record.picture_at = (uint32_t)show_picture;
	*record.loader_at = (uint32_t)to_loader;
	*record.mask_at = 0xbf00; /* cpsid i: with interrupts out of the way some of its endless waits could not be ended */
	g.csr = SYST_CSR;
	g.rvr = SYST_RVR;
	SYST_CSR = 0;
	for (uint32_t i = 0; i < 2; i++) { /* the boot program uses no interrupts, so none may be left from before */
		REG(0xe000e180 + 4 * i) = ~0u;
		REG(0xe000e280 + 4 * i) = ~0u;
	}
	VTOR = (uint32_t)vectors;
	SYST_RVR = cycles();
	SYST_CVR = 0;
	SYST_CSR = 7;
	__asm__ volatile("dsb\n isb\n cpsie i");
}
