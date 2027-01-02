/* The boot loader. It takes the place of KER_INIT.BIN in the firmware image (LFI).
 *
 * Boot chain (docs/dev/start.md): boot ROM -> MBREC (0x101000) -> BREC
 * (0x10E900..0x119E08) loads KER_TEXT/KER_DATA/KER_INIT and calls KER_INIT at 0x108001 with
 * r0 = *(u32 *)0. We are that KER_INIT. The original KER_INIT rides along at 0x108800
 * (stub.ld, filled in by tools/image.py) and is put back in place by the trampoline for the original system.
 *
 * Play is the power button, so it is normally held when we start: we wait for its release.
 *   normal power-on            -> the newest version: an update (os/src/update.h), or the installed one, whose parts are in the LFI
 *   M held                     -> original system (its own KER_INIT, as if this had never run)
 *   another button held        -> the installed version, whatever updates there are
 *   Play held ~6 s             -> USB recovery (ADFU), independent of all systems
 *   "Original system" chosen   -> original system, once
 *   three starts in a row that did not last a minute, or parts that cannot be read
 *                              -> the next older version, and after the installed one the original system
 *   anything unexpected        -> original system
 *
 * The button check runs before anything else, so the way out never depends on Nocturne. And whatever an update is like, or whatever
 * has become of it, the installed version is always there to be tried next: no update changes the LFI.
 */
#include "newest.h"

#define PMU(o)        REG(0xc0010000 + (o))
#define LADDER        (PMU(0x64) & 0x3ff)   /* < 630: a ladder button is down (keys.c) */
#define PLAY_DOWN     (PMU(0x2c) & 2)       /* Play/Pause (keys.c, power.c) */
#define CMU_CTL       REG(0xc0001000)
#define CMU_DEVCLKEN  REG(0xc0001008)
#define PAD_CFG17     REG(0xc01c0048)
#define COREPLL       REG(0xc0000110)
#define DEVPLL        REG(0xc0000114)
#define VTOR          REG(0xe000ed08)
#define ADFU_MAGIC    REG(0x130000)

/* BREC internals (brecf651, base 0x10E900) — checked before use */
#define BREC_READ     0x11485fu               /* read(sector, buf, count): NAND via BREC's FTL */
#define LFI_BASE      REG(0x20361c)           /* LFI byte offset, used by BREC's kernel loader. 0 = primary copy (measured on the device) */
#define LAST_BLOCK    (*(volatile uint16_t *)0x20369a) /* the last one of the image that had to be read from its second copy */
static const uint8_t brec_read_sig[8] = {0x2d, 0xe9, 0xfc, 0x47, 0x15, 0x46, 0x89, 0x46};

/* A note that asks for something once: "Original system" in the power menu (os/src/power.c), or the installed version */
#define NOTE          ((volatile uint32_t *)0x137ff8)
#define NOTE_STOCK    0x57c0b007u
#define NOTE_OWN      0x57c0b008u

extern void stock_boot(void) __attribute__((noreturn));      /* stub_entry.s: trampoline.. */
extern const uint32_t on_crash[];                            /* ..and the interrupt table while updates are concerned */

/* What the original system finds again as BREC has left it */
struct found { uint32_t watchdog, vectors; uint16_t last_block; };

static uint32_t cpu_hz(void)
{
	uint32_t c = CMU_CTL, src = c & 3, div = 1u << ((c >> 4) & 3), mhz = 24;
	if (src == 2) mhz = (DEVPLL & 0x7f) * 6;
	else if (src == 3) mhz = (COREPLL & 0x7f) * 6;
	if (!mhz) mhz = 24;
	return mhz * 1000000u / div;
}

static int ladder_down(void) { return LADDER < 630; }
static int play_down(void) { return PLAY_DOWN != 0; }

/* Time base: SysTick, which counts processor cycles down in 24 bits (0.35 s at 48 MHz; the loops look far more
 * often). One turn costs well over 4 cycles, so the limit on turns is only reached if the counter is dead: no
 * wait can hang. per_ms: cycles in a millisecond; there are no globals, the stub has no .data or .bss. */
#define SYST_CSR  REG(0xe000e010)
#define SYST_RVR  REG(0xe000e014)
#define SYST_CVR  REG(0xe000e018)

/* 1 if `down` stays true for `ms`, looking all the time */
static int held_for(uint32_t per_ms, int (*down)(void), uint32_t ms)
{
	uint32_t last = SYST_CVR, gone = 0;
	for (uint32_t i = 0; i < ms * (per_ms / 4) && gone < ms * per_ms; i++) {
		uint32_t now = SYST_CVR;
		gone += (last - now) & 0xffffff;
		last = now;
		wd_feed();
		if (!down())
			return 0;
	}
	return 1;
}

static int always(void) { return 1; }

static void __attribute__((noreturn)) adfu_reboot(void)
{
	__asm__ volatile("cpsid i");
	ADFU_MAGIC = 0xadf0adf0u;
	WD_CTL = 0x5f;
	for (;;)
		;
}

/* Is this the BREC we know, and is its LFI where it should be? */
static int known(void)
{
	const uint8_t *sig = (const uint8_t *)(BREC_READ & ~1u);
	for (int i = 0; i < 8; i++)
		if (sig[i] != brec_read_sig[i])
			return 0;
	return !(LFI_BASE & 0x1ff);
}

/* What has been counted until now */
static uint32_t past(void)
{
	uint32_t v = STARTS[0], mark = STARTS[1] ^ ~v ^ STARTS_MARK, one = v & START_LAST ? START_UPDATE : START_INSTALLED;
	if (mark == STARTS_PLANNED && (v & STARTS_MOST * one))
		return v - one;
	return mark > STARTS_PLANNED ? 0 : v;
}

static void keep(uint32_t v)
{
	STARTS[0] = v;
	STARTS[1] = v ? ~v ^ STARTS_MARK : 0;
	__asm__ volatile("dsb");
}

/* Where a crash goes from now on */
static void crashes_to(uint32_t table)
{
	VTOR = table;
	__asm__ volatile("dsb");
}

static void __attribute__((noreturn)) original(const struct found *f)
{
	keep(0);
	WD_CTL = f->watchdog | 1;
	crashes_to(f->vectors);
	LAST_BLOCK = f->last_block;
	stock_boot();
}

/* Returns if this version cannot be started. */
static void start(const struct loader *l)
{
	uint32_t second = SECOND | 1;
	if (!l->told.from) {
		start_parts(l);
	} else if (!load_file(l, "NOCLOAD BIN", SECOND, SECOND_MAX)) {
		__asm__ volatile("dsb\n isb" : "+r"(second));
		((void (*)(const struct loader *))second)(l);
	}
}

void __attribute__((noreturn)) stub_main(void)
{
	const struct found f = { WD_CTL, VTOR, LAST_BLOCK };
	uint32_t v = past(), per_ms = cpu_hz() / 1000, note = NOTE[1] == ~NOTE[0] ? NOTE[0] : 0;
	if (note)
		NOTE[0] = NOTE[1] = 0;
	if (note == NOTE_STOCK)
		original(&f);
	PAD_CFG17 = 0x303b;                             /* the button ladder on, as in keys.c */
	CMU_DEVCLKEN |= 0x8000000;
	REG(0xc0001000 + 0x7c) = 0;
	PMU(0x38) |= 0x200 | 1;
	SYST_CSR = 0;                                   /* free-running, processor clock, no interrupt */
	SYST_RVR = 0xffffff;
	SYST_CVR = 0;
	SYST_CSR = 5;

	held_for(per_ms, always, 50);                   /* the ladder settles */
	/* Play is usually still down from switching on; the logo is showing. A misread ladder can only choose the installed or the
	 * original system, never USB recovery. */
	if (held_for(per_ms, play_down, 6000))
		adfu_reboot();
	held_for(per_ms, always, 30);
	int button = held_for(per_ms, ladder_down, 80), m = button && LADDER - 256 < 336 - 256; /* as in keys.c */
	if (m || !known())
		original(&f);
	int own = button || note == NOTE_OWN;

	WD_CTL = (f.watchdog & ~0x2eu) | 0x1b;          /* on, about 5 s, as wdt_arm() in hw.h: what hangs from here on is a failed start */
	LAST_BLOCK = 0;                                 /* for the first one, 0xffff, BREC calls a part of the original system, and that is not there yet */
	for (;;) {
		struct loader l = { 1, LFI_BASE >> 9, theirs(BREC_READ), { 0, ~0u, VERSION_NUMBER, v >> STARTS_BELOW, note == NOTE_OWN, LOOK_NONE } };
		uint32_t update = 0;                    /* its version */
		if (!own && (v & STARTS_MOST * START_LOOK) < STARTS_MOST * START_LOOK) {
			keep(v + START_LOOK);           /* before, so that it counts if the look hangs.. */
			crashes_to((uint32_t)on_crash); /* ..or crashes */
			update = newest(&l, v);
			v &= ~(STARTS_MOST * START_LOOK);
		} else if (!own) {
			l.told.looked = LOOK_HANGS;
		}
		if (!update)
			crashes_to(f.vectors);
		uint32_t kind = update ? START_UPDATE : START_INSTALLED;
		if ((v & STARTS_MOST * kind) < STARTS_MOST * kind) {
			keep(v = ((v + kind) & ~START_LAST) | (update ? START_LAST : 0));
			for (int i = 0; i < 3; i++)     /* a single read may go wrong */
				start(&l);
			if (update && !(v & START_WHOLE)) { /* one of its parts is damaged: that is no start. A closer look finds it, or the same version elsewhere */
				v = (v - START_UPDATE) | START_WHOLE;
				continue;
			}
		}
		if (!update)
			original(&f);
		v = update << STARTS_BELOW | START_WHOLE; /* given up */
	}
}
