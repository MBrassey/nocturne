/* The boot loader. It takes the place of KER_INIT.BIN in the firmware image (LFI).
 *
 * Boot chain (docs/dev/start.md): boot ROM -> MBREC (0x101000) -> BREC
 * (0x10E900..0x119E08) loads KER_TEXT/KER_DATA/KER_INIT and calls KER_INIT at 0x108001 with
 * r0 = *(u32 *)0. We are that KER_INIT. The original KER_INIT rides along at 0x108800
 * (stub.ld, filled in by tools/image.py) and is put back in place by the trampoline for the original system.
 *
 * Play is the power button, so it is normally held when we start: we wait for its release.
 *   normal power-on            -> load A02OS.BIN, NOCMORE.BIN, NOCSIDE.BIN (and the startup picture) from the LFI and start them
 *   M/Vol/Next/Prev/Back held  -> original system (its own KER_INIT, as if this had never run)
 *   Play held ~6 s             -> USB recovery (ADFU), independent of both systems
 *   "Original system" chosen   -> original system, once
 *   three starts in a row that did not last a minute -> original system
 *   anything unexpected        -> original system
 *
 * The button check runs before anything else, so the way out never depends on Nocturne.
 */
#include <stdint.h>

#define REG(a)        (*(volatile uint32_t *)(a))
#define PMU(o)        REG(0xc0010000 + (o))
#define LADDER        (PMU(0x64) & 0x3ff)   /* < 630: a ladder button is down (keys.c) */
#define PLAY_DOWN     (PMU(0x2c) & 2)       /* Play/Pause (keys.c, power.c) */
#define CMU_CTL       REG(0xc0001000)
#define CMU_DEVCLKEN  REG(0xc0001008)
#define PAD_CFG17     REG(0xc01c0048)
#define COREPLL       REG(0xc0000110)
#define DEVPLL        REG(0xc0000114)
#define WD_CTL        REG(0xc003001c)
#define ADFU_MAGIC    REG(0x130000)

/* BREC internals (brecf651, base 0x10E900) — checked before use */
#define BREC_READ     0x11485fu               /* read(sector, buf, count): NAND via BREC's FTL */
#define LFI_BASE      REG(0x20361c)           /* LFI byte offset, used by BREC's kernel loader */
#define LAST_BLOCK    (*(volatile uint16_t *)0x20369a) /* the last one of the image that had to be read from its second copy */
static const uint8_t brec_read_sig[8] = {0x2d, 0xe9, 0xfc, 0x47, 0x15, 0x46, 0x89, 0x46};

#define A02OS_ADDR    0x120000u
#define A02OS_MAX     0x17e00u                /* to the end of RAM; the word at 0x130000 is 0 in the image */
#define DIR_BUF       0x132000u               /* free while BREC runs; 0x1e00 bytes; the system is loaded over it */

/* The second part of the system. The storage controller does not reach that memory, so it goes there in pieces.
 * BREC has switched the memory on and filled it with 0xaa; the original system gets it back like that. */
#define MORE_ADDR     0x300000u
#define MORE_MAX      0x8000u
#define MORE_FILL     0xaaaaaaaau
#define VIA           SIDE_WAIT

/* The third part belongs where the original system's data already lies, and the startup picture where BREC runs. So they wait
 * elsewhere until neither is needed any more. BREC's read path and its variables stay clear of both waiting areas
 * (tools/test_boot.py). */
#define SIDE_ADDR     0x200000u
#define SIDE_WAIT     0x104200u               /* past 0x104000: BREC treats that one address specially */
#define SIDE_MAX      0x3000u
#define BOOT_ADDR     0x10a000u
#define BOOT_WAIT     0x11a000u               /* KER_TEXT was here: only used once the system is verified */
#define BOOT_MAX      0x5600u

/* "Original system" in the power menu leaves this note and restarts (os/src/power.c) */
#define NOTE          ((volatile uint32_t *)0x137ff8)
#define NOTE_STOCK    0x57c0b007u

/* Starts that Nocturne has not yet confirmed (os/src/power.c): tag | count, and its complement */
#define TRIES         ((volatile uint32_t *)0x137ff0)
#define TRIES_TAG     0x57c07100u
#define TRIES_MAX     3

typedef int (*brec_read_fn)(uint32_t sector, void *buf, uint32_t count, uint32_t unused);

/* The address is hidden from the compiler: GCC treats a call to a constant address that it has
 * carried into another function as unreachable and removes everything after it. */
static inline brec_read_fn brec_read(void)
{
	uint32_t a = BREC_READ;
	__asm__("" : "+r"(a));
	return (brec_read_fn)a;
}

extern void stock_boot(void) __attribute__((noreturn));      /* stub_entry.s: trampoline */
extern void enter_a02os(void) __attribute__((noreturn));     /* stub_entry.s */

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

/* The boot ROM leaves the watchdog running (seen in USB recovery: an unfed 2 s test reset
 * the player), so every wait loop feeds it. Feeding a stopped watchdog is harmless. */
static inline void wd_feed(void) { WD_CTL |= 1; }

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

static uint32_t sum32(const uint32_t *p, uint32_t bytes)
{
	uint32_t s = 0;
	for (uint32_t i = 0; i < bytes / 4; i++)
		s += p[i];
	return s;
}

static int names_equal(const uint8_t *a, const char *b)
{
	for (int i = 0; i < 11; i++)
		if (a[i] != (uint8_t)b[i])
			return 0;
	return 1;
}

struct file { uint32_t sec, len, chk; };

static int find(const uint8_t *dir, const char *name, struct file *f)
{
	for (uint32_t i = 0; i < 0x1e00 && dir[i]; i += 0x20)
		if (names_equal(dir + i, name)) {
			f->sec = *(const uint32_t *)(dir + i + 0x10);
			f->len = *(const uint32_t *)(dir + i + 0x14);
			f->chk = *(const uint32_t *)(dir + i + 0x1c);
			return 1;
		}
	return 0;
}

static void copy(uint32_t to, uint32_t from, uint32_t bytes)
{
	volatile uint32_t *d = (volatile uint32_t *)to;
	const uint32_t *s = (const uint32_t *)from;
	for (uint32_t i = 0; i < bytes / 4; i++)
		d[i] = s[i];
}

/* 0 = the whole file is at `to` and its checksum is right. most: sectors per call; BREC itself uses 32 */
static int load(brec_read_fn rd, uint32_t base, const struct file *f, uint32_t to, uint32_t max, uint32_t most)
{
	if (!f->len || (f->len & 0x1ff) || f->len > max)
		return 4;
	for (uint32_t done = 0; done < f->len; ) {
		wd_feed();
		uint32_t n = (f->len - done) >> 9, at = to == MORE_ADDR ? VIA : to + done;
		if (n > most) n = most;
		rd(base + f->sec + (done >> 9), (void *)at, n, 0);
		if (at == VIA && to == MORE_ADDR)
			copy(to + done, at, n << 9);
		done += n << 9;
	}
	return sum32((const uint32_t *)to, f->len) != f->chk ? 5 : 0;
}

/* 0 = the system is loaded and verified; its third part still waits, and so do `art` bytes of the startup picture */
static int load_a02os(uint32_t *art)
{
	const uint8_t *sig = (const uint8_t *)(BREC_READ & ~1u);
	for (int i = 0; i < 8; i++)
		if (sig[i] != brec_read_sig[i])
			return 1;                          /* not the BREC we know */
	brec_read_fn rd = brec_read();
	uint32_t base = LFI_BASE >> 9;                /* 0 = primary copy (measured on the device) */
	if (LFI_BASE & 0x1ff)
		return 2;

	uint8_t *dir = (uint8_t *)DIR_BUF;         /* directory: LFI bytes 0x200..0x2000 */
	for (uint32_t s = 0; s < 15; s++)
		rd(base + 1 + s, dir + s * 512, 1, 0);
	struct file sys, more, side, boot;            /* copied out: the system overwrites the directory */
	if (!find(dir, "A02OS   BIN", &sys) || !find(dir, "NOCMORE BIN", &more) || !find(dir, "NOCSIDE BIN", &side))
		return 3;
	int has_boot = find(dir, "NOCBOOT ART", &boot);
	int bad = load(rd, base, &sys, A02OS_ADDR, A02OS_MAX, 32);
	if (bad)
		return bad;
	bad = load(rd, base, &more, MORE_ADDR, MORE_MAX, SIDE_MAX >> 9);
	if (!bad)
		bad = load(rd, base, &side, SIDE_WAIT, SIDE_MAX, SIDE_MAX >> 9);
	if (bad) {
		for (uint32_t a = MORE_ADDR; a < MORE_ADDR + MORE_MAX; a += 4)
			REG(a) = MORE_FILL;
		return bad;
	}
	/* From here on the system starts, with or without its picture (it checks it itself). */
	*art = has_boot && !load(rd, base, &boot, BOOT_WAIT, BOOT_MAX, 32) ? boot.len : 0;
	return 0;
}

static uint32_t tries(void)
{
	uint32_t v = TRIES[0];
	return TRIES[1] == ~v && (v & ~0xffu) == TRIES_TAG ? v & 0xff : 0;
}

static void set_tries(uint32_t n)
{
	TRIES[0] = n ? TRIES_TAG | n : 0;
	TRIES[1] = n ? ~(TRIES_TAG | n) : 0;
	__asm__ volatile("dsb");
}

static void __attribute__((noreturn)) original(void)
{
	set_tries(0);
	stock_boot();
}

void __attribute__((noreturn)) stub_main(void)
{
	uint32_t failed = tries(), per_ms = cpu_hz() / 1000, art;
	if (NOTE[0] == NOTE_STOCK && NOTE[1] == ~NOTE_STOCK) {
		NOTE[0] = NOTE[1] = 0;
		original();
	}
	PAD_CFG17 = 0x303b;                             /* the button ladder on, as in keys.c */
	CMU_DEVCLKEN |= 0x8000000;
	REG(0xc0001000 + 0x7c) = 0;
	PMU(0x38) |= 0x200 | 1;
	SYST_CSR = 0;                                   /* free-running, processor clock, no interrupt */
	SYST_RVR = 0xffffff;
	SYST_CVR = 0;
	SYST_CSR = 5;

	held_for(per_ms, always, 50);                   /* the ladder settles */
	/* Play is usually still down from switching on; the logo is showing. A misread ladder can only choose the
	 * original system, never USB recovery. */
	if (held_for(per_ms, play_down, 6000))
		adfu_reboot();
	held_for(per_ms, always, 30);
	if (held_for(per_ms, ladder_down, 80) || failed >= TRIES_MAX)
		original();
	set_tries(failed + 1);                          /* before loading: a hang there counts too */
	uint16_t last_block = LAST_BLOCK;
	LAST_BLOCK = 0;                                 /* for the first one, 0xffff, BREC calls a part of the original system, and that is not there yet */
	for (int i = 0; load_a02os(&art); i++)          /* a single read may go wrong */
		if (i == 2) {
			LAST_BLOCK = last_block;        /* the original system finds what BREC has left */
			original();
		}
	__asm__ volatile("cpsid i");                    /* BREC and its interrupts end here */
	DEVPLL = 0x88;                                  /* 48 MHz and running, as USB recovery leaves it */
	copy(SIDE_ADDR, SIDE_WAIT, SIDE_MAX);
	copy(BOOT_ADDR, BOOT_WAIT, art);
	if (!art)
		REG(BOOT_ADDR) = 0;
	enter_a02os();
}
