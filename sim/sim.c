/* PC simulator: the real UI, player, FatFs and key code on a fake panel, card image and clock.
 *   sim IMAGE "key,key,wait:MS,shot:FILE.ppm,..."     sim IMAGE put HOSTFILE /card/path ...     sim IMAGE ls     sim IMAGE get /card/path
 *   sim IMAGE lists|lyrics FOLDER ...     only the readers (texts.c)
 *   sim IMAGE mend     only what the start of the storages does when Files was cut short there (filejob.c)
 * film:NAME:MS:N = N pictures of the display from now on, one every MS, NAME000.ppm and so on, while the steps go on.
 * Stress: rand:N = N random keys and card events (SEED=n; CARD=0: keys only; KEYS=1,2: only these;
 * EVENTS=1: also Bluetooth, battery, USB power and held buttons, 2: and the radio's chip; switching off starts it again), cardout, cardin,
 * cardstuck = one that answers but never gets ready,
 * card:IMAGE = quickly exchanged for another,
 * card:IMAGE#x = the same one again, but changed on a computer (what follows a # is not part of its serial number),
 * swap:N=IMAGE = exchanged for another at the Nth write from now on, pull:N = pulled out at the Nth write,
 * fake:N = after so many sectors the card begins anew, whatever size it says it has, lost:N = what is written from that sector on is lost
 * without a word, readonly:1 = the card refuses every write (2: and says so when it is started),
 * err:N = every Nth card transfer fails (0 = none), once:N = only the Nth from now on (it says so at the end if there were not so many), badwrite:N = the Nth that writes, decode:N = from now on a piece of the song takes so many us (DECODE), cmd:HEX = command over USB (50a1 = endurance test),
 * ladder:N = reading of the button wire (837 none, 40 Next held, 560 Back held), tap:MS = Back pressed for 0.12 s, so long from now, whatever
 * the player is doing then, playflag:MS = Play down for so long (hold, long = what keys.c makes of that), playflag:MS@LATER = so long from now. UPTIME=MS starts the clock there. until:WHAT waits for what expect: checks.
 * texts = lists what was written on the screen since the last key, or since "forget". where = the number of the screen (main.c), and whether something is recorded.
 * WATCH=1 tells before each button, at the step "here" and at the end what its user has before them: the screen, what lies in the light, what else can be read, and how everything is set.
 * expect:hush<N, expect:lit<N = it is silent now, there is light now, and the last sound was heard, the light went on, less than N ms after the last key was pressed.
 * expect:slowest<N = after each key, or after each since "forget", something was written in less than N ms.
 * The clock runs through drawing, decoding and card work at about the player's speed: DRAW, DECODE, SECTOR and WRITE
 * (microseconds for a strip, a piece of sound, a card command, a sector written) make it slower, WORK=N = the work of a program
 * takes N percent of its time; STALL=MS = a write
 * takes so much longer now and then, when that was three seconds ago. MIC=1 = the microphone hears a number that rises with every sample, MIC=2 = somebody
 * who speaks. gaps:N = stop if the
 * sound ran out more than N times, gaps:new = that counts from now on, looks:N = if nobody asked for what the microphone has for longer than N ms, deaf = that stops to deliver anything, nomic:1 = it cannot be opened (0: again), copies:N = if the built-in storage copied more than N blocks during recordings; shut = from now on
 * that takes nothing more. fm:gone / fm:back = the radio's chip stops answering, fm:dip = it forgets everything, fm:text = the
 * stations send another text, fm:fading = they come and go, fm:34 = the one that plays is so strong, and there is no other, fm:city, america, japan, far, home = other stations; RAMP=1 = its sound is a number
 * that rises and falls slowly; BTSTEPS=N = the headphones' own volume knows so few steps, 0: they do as they like; sent:Y = says how often row Y
 * was sent to the screen; NOVOL=1 = a player without volume buttons; ladder:700 = headphones in, which are its antenna. PCM=FILE takes down all that is played, SONGS=1 lists the titles, WLOG=FILE takes
 * down every sector written (number, contents), BOTHLOG=FILE those of both storages (0x80000000 + number: of the built-in one),
 * BLITLOG=FILE every piece of picture that a film sends to the display, and the sound at that moment (blitlog()). SYSTEM=image = the
 * system's own part of the storage, with the font file for the
 * letters that are not ours (glyphs.c); each read of it takes SYSREAD microseconds, as those of a program or a decoder do. sys:N = every
 * Nth of them fails (1 all, 0 none), reads:N = stop if there were more than N since the last such step. still:N = stop if a storage was
 * used within the last N ms. NOPROGRAM=1 = no program can be
 * read, 10 + a number (app.h): only that one. NOPART=1 = nothing that goes to the decoder's place; RADIO, MP3 ... = only what has this name
 * (tools/image.py). set:NOPART=RADIO = from now on; set:NOPART= = no longer. BTNAMES=a|b|c = what the Bluetooth devices are called. GAPLOG=1 tells what the time before each gap went to, and where the program was. KEPT=FILE holds the clock's four free registers while it is switched off.
 * away:N = stop if the player had to wait more than N ms for its turn since the last such step (what is queued lasts for 100): a gap comes from
 * this when a song ends at that moment. With AWAY=N, GAPLOG tells of these, too.
 * until:done = waits until the program that is open has nothing more to do (Library), or has ended. LIBDUMP=FILE takes down what it has found, when it closes, LISTS=1 prints its lists as they
 * are shown. until:seen = waits until it is to be seen where the last button has led (Library). LIBSPOIL=N: one time in N what its file says is not what was written, although the sums are right.
 * until:covers = waits until all tiles in sight have the cover they will have, and says how long that took, and what for.
 * CLOCK="2026-12-31 23:59:50" sets the clock, with " 07:00 5" behind it also the alarm and its CLOCK_BITS (alarm.h); clock:... does the
 * same later on. off:S = the player has just switched itself off: it starts again after S seconds by Play, or before that by its
 * alarm, and the script goes on; off:empty = by Play, and the battery was so empty meanwhile that the clock forgot everything.
 * reset = it restarts at once, as after a fault or with Back held for long, and the script goes on.
 * NOWAKE=1 = the alarm cannot switch it on, as with a battery that is nearly empty. WOKEN=N = what switched it on (power.c).
 * usb:1 = the cable is in, usb:0 = out, bus=1: the USB controller is on; pc:in = with a computer at the other end (PC=1: whenever it is in), which reads the player's state
 * ASK times a second; pc:next, pc:play and so on = the computer presses that button, pc:go = it wants the player in USB recovery, pc:now = at once.
 * pc:show = it wants its drives, pc:done = they may go again; expect:wish=N: what has become of that (USB_* in usbdev.h).
 * When the player shows its storages as drives, the computer uses them: pcdisk.c says what it can be told. until:pc=0 waits until it is done with that,
 * expect:drives=N: so many of them have something in them.
 * SIGNLESS=1 = the clock gives no sign that the alarm has come, YEAR4=1 = its year has four digits.
 * WILD=1 = a file has numbers that cannot be: what is on show of them may leave the display, which is a fault otherwise.
 * WALK=1 = there is a motion sensor, lying still; WALK=FILE = it feels this, 62.5 times a second three numbers of 16 bits, 4096 = 1 g, and
 * lies still then. walk:N = from now on somebody walks with it, N steps a minute (0: stands still). walk:gone = it stops answering, also
 * after a restart, until walk:back; walk:held = its data wire stays down, walk:dip = it forgets what it was told. steps = says what has
 * been counted, and how often the sensor was asked since then, steps>N and steps<N are things to expect. A restart keeps the counter's
 * memory, being switched off spoils it. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <signal.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <unistd.h>
#include "app.h"
#include "recorder.h"
#include "tapes.h"
#include "lcd.h"
#include "keys.h"
#include "sd.h"
#include "ff.h"
#include "diskio.h"
#include "library.h"
#include "audio.h"
#include "crash.h"
#include "player.h"
#include "codec.h"
#include "radio.h"
#include "trial.h"
#include "style.h"
#include <math.h>
#include "../os/host/rda5807.h"
#include "../os/host/rtc.h"
#include "alarm.h"
#include "chime.h"
#include "power.h"
#include "coverart.h"
#include "usbdev.h"
#include "usbhw.h"
#include "pc.h"
#include "files.h"
#include "limit.h"
#include "load.h"
const struct app *sim_program(int which, int keep);
const struct cover_part *sim_cover(int which);
#include "steps.h"
#include "kept.h"
#include "wires.h"
#include "settings.h"
#include "guard.h"
static uint16_t fb[LCD_H][LCD_W];
static unsigned sent[LCD_H]; /* how often each row was */
static uint64_t now_us;
static char *script;
static FILE *img;
static char *img_name;
static uint32_t wait_until;
int sim_waits; /* 1, until:done: for a program that has work to do; 2, until:seen: until it has drawn its page */
int sim_covers; /* until:covers, as long as there is something to look for (covers.c) */
static uint32_t covers_t;
uint32_t sim_opened; /* when a program was opened */
struct record sim_record = { .magic = REC_MAGIC }, sim_last;
struct trial sim_trial;
static uint32_t fake_at, lost_from = ~0u; /* cards that lie */
static int pull_at, card_in = 1, read_only, err_every, err_once, bad_write, rand_n, started; /* started: the card, since it was put in */
static unsigned card_writes;
static void fail(const char *what);
static void pass(const char *what, unsigned us);
static int deaf, no_mic; /* the microphone delivers nothing any more; cannot be opened */
static uint64_t looked; /* when the recorder asked for what the microphone has.. */
static unsigned alone;  /* ..and the longest time between two of these, in microseconds */
static unsigned cost(const char *name, unsigned us);
static const char *all_name[3];
static int swap_at;
static char *swap_to;
uint8_t sd_locked;
uint32_t sd_sectors, sd_id, sd_retries, sd_errors, audio_underruns, audio_timeouts, audio_idle = 1000000;
/* BUILTIN=image: the built-in storage; its real driver is covered by tools/test_nand.py. NAND: microseconds for each reading (0);
 * NANDPAGE: and for each page that it touches (0). The driver loads those anew each time, for whatever part of them is wanted */
uint32_t nand_sectors;
static FILE *nand_img;
static uint64_t used_at; /* a storage, the last time */
int nand_init(void)
{
	if (!nand_img && getenv("BUILTIN") && (nand_img = fopen(getenv("BUILTIN"), getenv("BUILTIN_WRITE") ? "r+b" : "rb")))
		fseeko(nand_img, 0, SEEK_END), nand_sectors = (uint32_t)(ftello(nand_img) / 512);
	return getenv("CHANGED") ? atoi(getenv("CHANGED")) : !nand_img;
}
/* BUILTIN_WRITE=N: it can be written; the Nth time (0: never) it closes, as when nothing can be saved any more.
 * FLASHWRITE=N: that takes so many microseconds more, and meanwhile the stack has no room for a song's decoder.
 * DUE=MS: the first write takes so much longer, unless nand_tidy() has come before it; nothing is decoded meanwhile.
 * NANDDUE=N, or later due:N: N parts of it have to be put in order, two seconds each, in advance or at the next writes. NANDLOG=FILE as WLOG */
static int nand_shut, nand_times, nand_neat, nand_dues = -1, no_room;
static int storing; /* its clock must not change now, and with it not the processor's speed */
static void spend(const char *what, unsigned us);
static void take_down(const char *file, FILE **o, uint32_t at, uint32_t n, const void *b);
static FILE *both;
int nand_writable(void) { return nand_img && getenv("BUILTIN_WRITE") && !nand_shut; }
uint8_t nand_writes;
void nand_try(int how) { nand_writes = (uint8_t)how; }
void nand_tried(void) { }
void nand_look(void) { }
struct nand_job;
void nand_spare(const struct nand_job *jobs) { (void)jobs; }
int nand_closed(void) { return nand_shut; }
void nand_aside(void) { }
int (*nand_hurry)(void);
int nand_due(void)
{
	if (nand_dues < 0) nand_dues = (int)cost("NANDDUE", 0);
	return nand_dues > 0 || (nand_writable() && !nand_neat && cost("DUE", 0));
}
static uint64_t back_at, longest; /* the player went on to other things; the longest time until it was back, since the last away:N */
static int pumping; /* it is only waiting, and makes sound meanwhile */
static int sys_every, stuck; /* stuck: the card */
uint8_t lcd_sends;
static unsigned sys_reads;
static unsigned long blits, queued;
static int bl = -1;
static unsigned gaps;
static unsigned cost(const char *name, unsigned us) { const char *e = getenv(name); return e ? (unsigned)atoi(e) : us; }
/* what the last tenths of a second went to */
static struct { const char *what; uint64_t t; unsigned us; } went[256];
static unsigned nwent;
static struct { const char *what; uint64_t us; unsigned n; } spent[20]; /* since the last until:covers */
static void count(const char *what, unsigned us)
{
	for (unsigned i = 0; i < 20; i++)
		if (!spent[i].what || !strcmp(spent[i].what, what)) { spent[i].what = what; spent[i].us += us; spent[i].n++; return; }
}
static void pass(const char *what, unsigned us)
{
	went[nwent % 256].what = what; went[nwent % 256].t = now_us; went[nwent++ % 256].us = us;
	count(what, us);
	now_us += us;
}
void __sanitizer_print_stack_trace(void);
void __asan_poison_memory_region(void const volatile *p, size_t n);
static void went_to(const char *what, unsigned ms)
{
	extern volatile uint32_t tele[];
	if (!getenv("GAPLOG")) return;
	fprintf(stderr, "%s at %u ms, screen %u, phase %u at %u MHz, %u bytes read ahead:", what, clock_ms(), tele[6], sim_record.phase, sim_record.speed * 48, song.fill);
	for (unsigned i = nwent > 256 ? nwent - 256 : 0; i < nwent; i++)
		if (went[i % 256].t + ms * 1000 > now_us) fprintf(stderr, " %s %.1f", went[i % 256].what, went[i % 256].us / 1000.);
	fprintf(stderr, "\n");
	__sanitizer_print_stack_trace();
}
static void gap(const char *what, unsigned ms) { gaps++; went_to(what, ms); }
static const char *spent_on; /* the wait that is going on */
/* A wait, for the card or a delay: decoding from wdt_feed() goes on meanwhile and does not add to it. */
static void spend(const char *what, unsigned us)
{
	uint64_t end = now_us + us;
	if (spent_on) {
		char s[80];
		snprintf(s, sizeof(s), "waits for \"%s\" while \"%s\" is under way", what, spent_on);
		fail(s);
	}
	spent_on = what;
	went[nwent % 256].what = what; went[nwent % 256].t = now_us; went[nwent++ % 256].us = us;
	count(what, us);
	while (now_us < end) { now_us += end - now_us > 200 ? 200 : end - now_us; wdt_feed(); }
	spent_on = 0;
}

/* As in nand.c, whose own code tools/test_store.py tests: what follows the last piece waits in lent memory until a page of
 * the flash is complete. What is written goes to the log of its block, of which there are 14: one written from its beginning on in
 * order is the block when it is complete. Any other takes two pages each time, and ends with a copy of the block: when it is nearly
 * full, or as the oldest when there is none for another block. These copies are counted, for the tests of recordings. */
#define PAGE 32u
#define BLOCK (512 * PAGE)
static uint8_t *lent;
static uint32_t lent_next, lent_held;
static struct { uint32_t block, pages, wild, used; } log_of[14]; /* block: 0 = none; wild: not in order */
static int nand_log, nand_copies, tidying; /* copies: of whole blocks, while something was recorded */
extern void (*feed_also)(void);
static void log_ends(int i)
{
	log_of[i].block = 0;
	nand_copies += feed_also && !tidying; /* that is done in advance, and asks for the buttons meanwhile */
	spend("built-in copy", cost("NANDCOPY", 1500000));
}
static void log_page(uint32_t page)
{
	int i = 0, oldest = 0, none = -1;
	for (; i < 14 && log_of[i].block != page / 512 + 1; i++) {
		if (!log_of[i].block) none = i;
		if (log_of[i].used < log_of[oldest].used) oldest = i;
	}
	if (i == 14) {
		if (none < 0) log_ends(none = oldest);
		i = none, log_of[i].block = page / 512 + 1, log_of[i].pages = log_of[i].wild = 0;
	}
	log_of[i].used = (uint32_t)++nand_log;
	if (!log_of[i].wild && log_of[i].pages == page % 512) {
		if (++log_of[i].pages == 512) log_of[i].block = 0;
	} else {
		log_of[i].wild = 1;
		if ((log_of[i].pages += 2) > 502) log_ends(i);
	}
}
static int neaten(void) /* 1 = there may be more */
{
	if (nand_due() && nand_dues > 0) { nand_dues--; spend("storage", 2000000); return 1; }
	if (nand_due()) pass("storage", cost("DUE", 0) * 1000);
	nand_neat = 1;
	return 0;
}
/* The image of a storage is a file that grows. If the computer has no room for that, the player's storage has not failed: this says so. */
static void into_image(FILE *o, uint32_t at, uint32_t n, const void *b)
{
	if (fseeko(o, (off_t)at * 512, SEEK_SET) || fwrite(b, 512, n, o) != n || fflush(o)) fail("the computer has no room for the image of a storage");
}
static int nand_store(uint32_t lba, uint32_t count, const void *buf)
{
	if (lcd_sends) fail("the storage is written while a picture is sent");
	storing = 1;
	neaten();
	if (nand_writable() && ++nand_times == atoi(getenv("BUILTIN_WRITE")))
		nand_shut = 1;
	no_room = 1;
	spend("flash", cost("FLASHWRITE", 0));
	no_room = 0;
	static FILE *o;
	if (nand_writable()) take_down("NANDLOG", &o, lba, count, buf), take_down("BOTHLOG", &both, lba | 1u << 31, count, buf);
	if (!nand_writable()) return storing = 0, -1;
	into_image(nand_img, lba, count, buf);
	for (uint32_t page = lba / PAGE; page <= (lba + count - 1) / PAGE; page++) {
		log_page(page);
		for (int part = 0; part < 4; part++) pass("built-in write", cost("NANDWRITE", 3000)), wdt_feed();
	}
	return storing = 0;
}
static int tidy(int for_long)
{
	if (neaten()) return 1;
	int none = 0, oldest = 0, ripe = -1;
	for (int i = 0; i < 14; i++) {
		if (!log_of[i].block) none++;
		else if (log_of[i].wild && log_of[i].pages >= (for_long ? 112u : 336u)) ripe = i;
		if (log_of[i].block && (!log_of[oldest].block || log_of[i].used < log_of[oldest].used)) oldest = i;
	}
	if (ripe < 0 && none < 6) ripe = oldest;
	if (ripe < 0) return 0;
	tidying = 1;
	log_ends(ripe);
	tidying = 0;
	return 1;
}
int nand_tidy(int for_long) { storing = 1; int more = tidy(for_long); storing = 0; return more; }
int nand_flush(void) { uint32_t n = lent_held; lent_held = 0; return n && nand_store(lent_next - n, n, lent + (lent_next - n) % PAGE * 512); }
int nand_lend(void *page) { int r = nand_flush(); lent = page; lent_next = 0; return r; }
uint32_t nand_room(void) { return lent_held ? (PAGE - lent_next % PAGE) * 512 : lent_next % BLOCK == BLOCK - PAGE ? PAGE * 512 : 0; } /* the last two of a block belong together */
uint32_t nand_block(uint32_t lba) { return (lba + BLOCK - 1) / BLOCK * BLOCK; }
int nand_write(uint32_t lba, uint32_t count, const void *buf)
{
	const uint8_t *p = buf;
	if (!lent || (lba != lent_next && count <= 2))
		return (lent_held && lba < lent_next && lba + count > lent_next - lent_held && nand_flush()) || nand_store(lba, count, p) ? -1 : 0;
	if (lba != lent_next && nand_flush()) return -1;
	for (uint32_t n; count; p += n * 512, count -= n) {
		n = PAGE - lba % PAGE < count ? PAGE - lba % PAGE : count;
		memcpy(lent + lba % PAGE * 512, p, n * 512);
		lent_held += n;
		lent_next = lba += n;
		if (lba % PAGE == 0 && nand_flush()) return -1;
	}
	return 0;
}
int nand_read(uint32_t lba, uint32_t count, void *buf)
{
	if (lcd_sends) fail("the storage is read while a picture is sent");
	storing = 1;
	used_at = now_us;
	spend("built-in read", cost("NAND", 0) + ((lba + count - 1) / PAGE - lba / PAGE + 1) * cost("NANDPAGE", 0));
	storing = 0;
	if (nand_shut || fseeko(nand_img, (off_t)lba * 512, SEEK_SET) || fread(buf, 512, count, nand_img) != count) return -1;
	for (uint32_t s = lent_next - lent_held; s != lent_next; s++)
		if (s - lba < count) memcpy((uint8_t *)buf + (s - lba) * 512, lent + s % PAGE * 512, 512);
	return 0;
}

/* A page of the system. A song reads on before it. What takes long is read again with other levels, up to 12 ms each time, and before that
 * the sound has its turn (nand.c). */
static void a_page(void)
{
	player_fill();
	for (unsigned left = cost("SYSREAD", 1000), us; left; left -= us) {
		pass("system", us = left < 12000 ? left : 12000);
		audio_pump();
	}
}

uint32_t load_wall = 1u << 24; /* the wallpaper is always there */
static void wall_read(uint32_t sector, uint32_t count, void *buf);
int nand_system(uint32_t sector, uint32_t count, void *buf)
{
	static FILE *f;
	static int n;
	if (lcd_sends) fail("the storage is read while a picture is sent");
	if (sector >= load_wall) { wall_read(sector - load_wall, count, buf); return 0; }
	if (!f && (!getenv("SYSTEM") || !(f = fopen(getenv("SYSTEM"), "rb")))) return -1;
	sys_reads++;
	a_page();
	if (sys_every && ++n % sys_every == 0) return -1;
	wdt_feed();
	fseeko(f, (off_t)sector * 512, SEEK_SET);
	return fread(buf, 512, count, f) != count;
}

/* A part of the system is read: the image's list of files, and then its pages of 16 KB, one or two */
static void read_part(void)
{
	if (lcd_sends) fail("the storage is read while a picture is sent");
	for (int i = 0; i < 3; i++) a_page(), wdt_feed();
}
/* What lies in the decoder's place (player.c). The radio's functions may only be used while they are there, and nobody may write over
 * them: radio.c and tapes.c come here with each call (Makefile). */
static int radio_there;
static uint8_t radio_code[RADIO_PLACE];
uint32_t load(const char *name, void *to, uint32_t room)
{
	const char *no = getenv("NOPART");
	if (to != codec_place || room != CODEC_PLACE) abort();
	read_part();
	memset(radio_code, 0x5a, sizeof(radio_code));
	memset(to, 0x5a, room);
	int bad = no && (*no == '1' || !strncmp(name + 3, no, strlen(no)));
	radio_there = !bad && !strcmp(name, "NOCRADIOCOD");
	return bad ? 0 : room;
}
void __cyg_profile_func_enter(void *f, void *from)
{
	static unsigned n;
	(void)f, (void)from;
	if (!radio_there) fail("the radio is used, but not in memory");
	if (memcmp(codec_place, radio_code, n++ % 64 ? 16 : RADIO_PLACE)) fail("something was written over the radio");
}
void __cyg_profile_func_exit(void *f, void *from) { (void)f, (void)from; }

#define WOKEN 0xc0010028 /* what has switched the player on, and what would have since: here the alarm. Bit 30: USB power */
static uint64_t play_at, play_down; /* playflag:MS@LATER = the Play button itself is down for so long */
static uint64_t tap_at;    /* tap:MS */
static uint32_t let_go, at_rest = 837; /* when a button held by event() is released; the wire without one */
static void fail(const char *what);
volatile uint32_t *sim_reg(uint32_t a)
{
	static struct { uint32_t a, v; } r[512];
	unsigned i = 0;
	if (a >= RTC_BASE && a < RTC_BASE + 4 * RTC_WORDS) {
		volatile uint32_t *p = rtc_look((int)(a - RTC_BASE) / 4, now_us);
		if (rtc.wrong) fail(rtc.wrong);
		return p;
	}
	if (a == 0xc001002c && now_us >= play_at && now_us < play_down) { static uint32_t down; down = 2; return &down; }
	if (a == 0xc0010064 && tap_at && now_us >= tap_at) { static uint32_t back; back = 560; if (now_us < tap_at + 120000) return &back; }
	for (; i < 512 && r[i].a && r[i].a != a; i++) ;
	if (i == 512) abort();
	if (a == WOKEN) { rtc_step(now_us); r[i].v |= (uint32_t)rtc.came << 4; }
	if (!r[i].a) {
		r[i].a = a;
		r[i].v = a == 0xc0010064 ? 837 : a == 0xc01c0234 ? getenv("NOVOL") ? 0 : 0xffffffff : a == 0xc001003c ? 790 :
			a == 0xc0000000 ? 0x18000 : 0; /* USB on, as a computer leaves it that has started the system */
	}
	if (a == 0xc0000000) pc_power(r[i].v, *sim_reg(0xc0001008));
	if (a == 0xc0010064 && let_go && (int32_t)(clock_ms() - let_go) >= 0) {
		let_go = 0;
		r[i].v = at_rest;
	}
	return &r[i].v;
}
static void kept(int save)
{
	FILE *f = getenv("KEPT") ? fopen(getenv("KEPT"), save ? "wb" : "rb") : 0;
	if (!f) return;
	if (save) fwrite(rtc.held + RTC_FREE, 4, 4, f);
	else if (fread(rtc.held + RTC_FREE, 4, 4, f) == 4) for (int i = RTC_FREE; i < RTC_WORDS; i++) rtc.shown[i] = rtc.given[i] = rtc.held[i];
	fclose(f);
}
static void keep(void) { kept(1); }
/* TRIAL=STARTS,STEP,STEP...: a list of buttons left in memory (trial.h), and how often the player has started since */
static void left_trial(char *e)
{
	sim_trial = (struct trial){ .magic = TRIAL_MAGIC, .check = ~TRIAL_MAGIC, .starts = (uint8_t)strtol(e, &e, 0) };
	for (int i = 0; *e == ','; i++) sim_trial.step[i] = (uint16_t)strtol(e + 1, &e, 0);
}
int sim_bt(char *t);
static void bt_remember(void);
void sim_bt_key(int c);
void texts_queue(char *t); /* texts.c */
int texts_all(int c, char **v);
/* where the music is heard: the speaker needs its amplifier pin, the headphones a live connection */
extern int bt_state, bt_away, bt_retry, bt_ndev;
static int heard_by(const char *name); /* are the headphones connected whose name begins like this? */
extern volatile uint32_t tele[];
static uint32_t heard_spk, heard_bt, heard;
static int spk_ok, linked, tests, stress_n, own_vol = 64; /* the last: that of the headphones themselves */
static uint32_t stress_end;
static int speaker(void) { return *sim_reg(0xc01c0200) >> 23 & 1; }
static void fail(const char *what)
{
	printf("FAILED at %u ms: %s (screen %u, bt state %d away %d retry %d, linked %d, speaker %d, sound %u ms ago)\n", clock_ms(), what,
		tele[6], bt_state, bt_away, bt_retry, linked, speaker(), clock_ms() - heard);
	exit(3);
}
static int recent(uint32_t t) { return t && clock_ms() - t < 150; }
static uint32_t pressed, lit, slowest; /* slowest: the longest time from a key to the first text after it */
static int unanswered;
static int soon(uint32_t t, const char *ms) { return (int32_t)(t - pressed) < atoi(ms); } /* less than this after the last key */
/* all that was written on the screen since the last key: text=BEGINNING, notext=BEGINNING, a $ marks the end. on=BEGINNING: the row that
 * is highlighted in a list (ui_row()) */
#include "gfx.h"
#include "viz.h"
#include "ui.h"
static char texts[8192], row_on[300];
static int still; /* drawing for sim_settled(): takes no time */
void sim_note(const char *s)
{
	size_t n = strlen(texts);
	char t[300];
	if (unanswered && clock_ms() - pressed > slowest) slowest = clock_ms() - pressed;
	unanswered = 0;
	if (still && clock_ms() - pressed < 30) return; /* the key has not done anything yet: that is the screen of before */
	snprintf(t, sizeof t, "\n%s\n", s);
	if (!strstr(texts, t) && n + strlen(t) < sizeof texts) strcpy(texts + n, t);
}
/* WATCH=1: what is on the display. A text comes with the piece of the picture that has its middle line, and goes with the next one there. */
static struct word { char s[80]; int x, y, lit; } on_show[200], drawn[200];
static int nshow, ndrawn;
static void note_word(const struct font *f, int x, int y, const char *s, uint16_t c)
{
	static int watch = -1;
	if (watch < 0) watch = getenv("WATCH") != 0;
	int mid = y + f->height / 2, i = 0;
	if (x < g_left && x + g_width(f, s) > g_left) x = g_left; /* it moves along, or begins outside of this piece */
	if (!watch || !*s || x < g_left || x >= g_right || mid < g_y0 || mid >= g_y1) return;
	while (i < ndrawn && (drawn[i].x != x || drawn[i].y != mid)) i++; /* the light goes over a row that is there already */
	if (i == 200) return;
	if (i == ndrawn) ndrawn++;
	snprintf(drawn[i].s, sizeof drawn[i].s, "%s", s);
	drawn[i].x = x; drawn[i].y = mid; drawn[i].lit = c == T->sel_text;
}
static void words_sent(int x, int y, int w, int h)
{
	int n = 0;
	for (int i = 0; i < nshow; i++)
		if (on_show[i].x < x || on_show[i].x >= x + w || on_show[i].y < y || on_show[i].y >= y + h) on_show[n++] = on_show[i];
	for (int i = 0; i < ndrawn && n < 200; i++) {
		int k = 0;
		while (k < n && (on_show[k].y != drawn[i].y || strcmp(on_show[k].s, drawn[i].s))) k++;
		if (k == n) on_show[n++] = drawn[i]; /* one that moves along is drawn twice */
	}
	nshow = n; ndrawn = 0;
}
void __real_ui_row(int y, const struct icon *icon, const char *label, const char *meta, int s);
void __wrap_ui_row(int y, const struct icon *icon, const char *label, const char *meta, int s)
{
	if (s) snprintf(row_on, sizeof row_on, "\n%s\n", label);
	__real_ui_row(y, icon, label, meta, s);
}
/* Is there a window, or do the edges fade out? Then a text may be cut. Any other one has to be on the display as a whole. */
static int cut;
void __real_g_clipx(int x0, int x1);
void __wrap_g_clipx(int x0, int x1) { cut = x0 > 0 || x1 < LCD_W; __real_g_clipx(x0, x1); }
void __real_g_fade(int left, int right, int n);
void __wrap_g_fade(int left, int right, int n) { cut = 1; __real_g_fade(left, right, n); }
int __real_g_text(const struct font *f, int x, int y, const char *s, uint16_t c);
/* The page over a film that lies on its side is LCD_H wide, and drawn in two pieces */
static int on_film(int x, int end)
{
	extern const struct app app_videos;
	return app == &app_videos && (x < 0 ? x >= -LCD_W && end <= LCD_H - LCD_W : end <= LCD_H);
}
int __wrap_g_text(const struct font *f, int x, int y, const char *s, uint16_t c)
{
	if (!s) { printf("at %d, %d: ", x, y); fail("a text that is not there"); }
	int end = x + g_width(f, s);
	if (*s && !cut && (x < 0 || end > LCD_W) && !on_film(x, end) && !getenv("WILD")) { printf("\"%s\" is at %d to %d: ", s, x, end); fail("a text leaves the display"); }
	sim_note(s);
	note_word(f, x, y, s, c);
	return __real_g_text(f, x, y, s, c);
}
void __real_clock_str(char *b, int minute); /* the big figures are no letters */
void __wrap_clock_str(char *b, int minute) { __real_clock_str(b, minute); sim_note(b); }
/* The interface's own words have to fit, unless they move along; names of songs and folders fade out at the edge. */
extern const char __executable_start, __data_start;
static void fits(const struct font *f, const char *s, int w)
{
	if (s > &__executable_start && s < &__data_start && g_width(f, s) > w) { printf("\"%s\" has %d pixels, not %d: ", s, w, g_width(f, s)); fail("a text is too wide"); }
}
void __real_ui_center(int y, const struct font *f, const char *s, uint16_t c);
void __wrap_ui_center(int y, const struct font *f, const char *s, uint16_t c)
{
	fits(f, s, LCD_W - 8);
	__real_ui_center(y, f, s, c);
}
static int within(const char *all, const char *s) { char t[300]; snprintf(t, sizeof t, strchr(s, '$') ? "\n%.*s\n" : "\n%.*s", (int)strcspn(s, "$"), s); return strstr(all, t) != 0; }
static int written(const char *s) { return within(texts, s); }
int __real_ui_text(const struct font *f, int x, int y, int w, const char *s, uint16_t c, int moving);
int __wrap_ui_text(const struct font *f, int x, int y, int w, const char *s, uint16_t c, int moving)
{
	if (!moving) fits(f, s, w);
	return __real_ui_text(f, x, y, w, s, c, moving);
}
static const char *hms(uint32_t t) { static char s[40]; snprintf(s, sizeof s, "%02u:%02u:%02u", t >> 16, t >> 8 & 63, t & 63); return s; }
static const char *ymd(uint32_t d) { static char s[40]; snprintf(s, sizeof s, "%u-%02u-%02u", 2000 + (d >> 16) % 100, d >> 8 & 15, d & 31); return s; }
static int dac; /* the volume the sound output has been given */
/* so many folders, songs and other tiles are on show; the bar beneath them does not count */
static int listed(void)
{
	int n = nent;
	while (n && ent_kind(n - 1) > K_REC)
		n--;
	return n;
}
/* Is it so now? */
static int holds(const char *w)
{
	int n = atoi(strchr(w, '=') ? strchr(w, '=') + 1 : "0"), ok = !strcmp(w, "quiet") ? !recent(heard) : !strncmp(w, "hush<", 5) ? !recent(heard) && soon(heard, w + 5) : !strncmp(w, "lit<", 4) ? bl > 0 && soon(lit, w + 4) : !strncmp(w, "slowest<", 8) ? slowest < (uint32_t)atoi(w + 8) : !strcmp(w, "speaker") ? recent(heard_spk)
		: !strcmp(w, "headphones") ? recent(heard_bt) : !strcmp(w, "wired") ? recent(heard) && !recent(heard_spk) && !recent(heard_bt) : !strcmp(w, "dark") ? bl == 0 : !strcmp(w, "light") ? bl > 0
		: !strncmp(w, "bt=", 3) ? bt_state == n : !strncmp(w, "away=", 5) ? bt_away == n : !strncmp(w, "retry=", 6) ? bt_retry == n
		: !strncmp(w, "screen=", 7) ? (int)tele[6] == n : !strncmp(w, "sel=", 4) ? (int)tele[7] == n : !strncmp(w, "nent=", 5) ? listed() == n
		: !strncmp(w, "stores=", 7) ? (int)(tele[11] & 255) == n : !strncmp(w, "amp=", 4) ? speaker() == n : !strncmp(w, "khz=", 4) ? (int)radio_khz == n : !strncmp(w, "air=", 4) ? radio_state == n && (n || !(fm_reg[2] & 1))
		: !strncmp(w, "playing=", 8) ? playing == n : !strncmp(w, "rings=", 6) ? !!ringing == n : !strncmp(w, "armed=", 6) ? (int)(rtc.held[RTC_CTL] >> 1 & 1) == n : !strncmp(w, "bits=", 5) ? (int)rtc.held[RTC_BITS] == n
		: !strncmp(w, "alarm=", 6) ? !strcmp(w + 6, hms(rtc.held[RTC_ALARM])) : !strncmp(w, "clock=", 6) ? !strncmp(w + 6, hms(rtc_time(rtc_count(now_us))), strlen(w + 6))
		: !strncmp(w, "date=", 5) ? !strcmp(w + 5, ymd(rtc_date(rtc_count(now_us)))) : !strncmp(w, "loud>", 5) ? dac > atoi(w + 5) : !strncmp(w, "loud<", 5) ? dac < atoi(w + 5)
		: !strncmp(w, "steps>", 6) ? (int)(steps.today.steps >> 8) > atoi(w + 6) : !strncmp(w, "steps<", 6) ? (int)(steps.today.steps >> 8) < atoi(w + 6)
		: !strncmp(w, "glow>", 5) ? bl > atoi(w + 5) : !strncmp(w, "glow<", 5) ? bl < atoi(w + 5) : !strncmp(w, "with=", 5) ? heard_by(w + 5) : !strncmp(w, "devices=", 8) ? bt_ndev == n : !strncmp(w, "own=", 4) ? own_vol == n : !strncmp(w, "wish=", 5) ? usb_wish == n : !strncmp(w, "pc=", 3) ? pcdisk_jobs() == n : !strncmp(w, "drives=", 7) ? pcdisk_seen() == n : !strncmp(w, "bus=", 4) ? !!(RMU_CTL & 0x18000) == n : !strncmp(w, "answers>", 8) ? (int)pc_done > atoi(w + 8) : !strncmp(w, "on=", 3) ? within(row_on, w + 3) : !strncmp(w, "text=", 5) ? written(w + 5) : !strncmp(w, "notext=", 7) ? !written(w + 7) : -1;
	if (ok < 0) { fprintf(stderr, "bad check %s\n", w); exit(2); }
	return ok;
}
/* expect:WHAT stops with an error unless it is so now, until:WHAT waits for it, ten minutes at most (in the dark nothing is written:
 * then it presses a key, which only turns the light on) */
static void expect(const char *w)
{
	if (!holds(w)) {
		if (rtc.held[RTC_CTL] & 16) { printf("%s %s, ", ymd(rtc_date(rtc_count(now_us))), hms(rtc_time(rtc_count(now_us)))); printf("alarm %s%s; ", hms(rtc.held[RTC_ALARM]), rtc.held[RTC_CTL] & 2 ? "" : " off"); }
		if (!strncmp(w, "on=", 3)) printf("on is %s, ", strtok(row_on, "\n"));
		if (strstr(w, "text=")) for (char *t = texts; *t; t++) putchar(*t != '\n' ? *t : t[1] == '\n' ? ' ' : '|');
		fail(w);
	}
	tests++;
}
static int paired(void);
static int as_read(const void *a, const void *b) { const struct word *v = a, *w = b; return v->y != w->y ? v->y - w->y : v->x - w->x; }
static void tell(const char *key) /* a line for WATCH=1, its parts between tabs. The texts from the top to the bottom: the title comes first */
{
	const struct wish *w = &steps.wish;
	if (!getenv("WATCH")) return;
	qsort(on_show, (size_t)nshow, sizeof *on_show, as_read);
	printf("watch\t%s\t%u\t%u\t%u\t%s\t", key, clock_ms(), tele[6], tele[7], bl > 0 ? "light" : "dark");
	for (int lit = 2; lit--; putchar('\t'))
		for (int i = 0, n = 0; i < nshow; i++)
			if (on_show[i].lit == lit) printf("%s%s", n++ ? "|" : "", on_show[i].s);
	printf("vol=%d backlight=%d screen_off=%d idle_off=%d shuffle=%d repeat=%d bt_auto=%d chime_off=%d tone=%d bands=%d.%d.%d.%d.%d limit=%d speed=%d region=%d photos=%d clock=%d radio=%d ",
		set.vol, set.backlight, set.screen_off, set.idle_off, set.shuffle, set.repeat, set.bt_auto, set.chime_off, set.tone, set.bands[0], set.bands[1], set.bands[2], set.bands[3], set.bands[4],
		set.limit, set.speed, set.region, set.photos, set.clock, set.radio);
	printf("theme=%d guard=%d alarm=%06x on=%u bits=%x goal=%u height=%d weight=%d units=%d paired=%d lock=%d records=%d\n", theme_idx, jack_guard, rtc.held[RTC_ALARM], rtc.held[RTC_CTL] >> 1 & 1,
		rtc.held[RTC_BITS], w->goal, w->height, w->weight, w->bits, paired(), keys_lock, tape_on || rec_active());
}
static const char *const kn[] = { "", "next", "prev", "m", "down", "back", "play", "power", "volup", "voldn", "fwd", "rwd", "hold", "long" }; /* the last two: Play held */
#define KEYS (sizeof kn / sizeof *kn)
/* A Play or Next pressed by the user may start the speaker, except while headphones are awaited, where only the choice screen (7) may. */
static void press(unsigned k)
{
	tell(kn[k]);
	if (k == KEY_POWER && ringing) return; /* there is none then: keys.c */
	if ((k == KEY_PLAY || k == KEY_NOW || k == KEY_NEXT || (k == KEY_PREV && tele[6] == 10)) && (!bt_away || tele[6] == 7 || tele[6] == 4)) spk_ok = 1;
	far_key = (int)k;
	pressed = clock_ms();
	unanswered = 1;
	texts[0] = 0;
}
static void play_for(unsigned ms, unsigned later) /* the button itself, as keys.c sees it */
{
	press(KEY_PLAY);
	far_key = KEY_NONE;
	play_at = now_us + (uint64_t)later * 1000;
	play_down = play_at + (uint64_t)ms * 1000;
}
static void plug(uint32_t v) /* headphones pulled out: only another Play may start the speaker */
{
	if (at_rest < 784 && v >= 784) spk_ok = 0;
	if (v >= 640) at_rest = v;
	*sim_reg(0xc0010064) = v;
}
static void sounded(void)
{
	static uint32_t since; /* when this one began */
	int goal = chime_n >= 0 && chime_which == SND_GOAL; /* the step counter's */
	if (chime_n < 0) since = 0;
	else if (!since) since = clock_ms();
	if (chime_n >= 0 && !goal && (since < 4000 || chime_which == 1)) return; /* the startup sound, only then, and the one before USB recovery */
	heard = clock_ms();
	if (speaker()) {
		heard_spk = heard;
		if (ringing) return; /* may be heard whatever is connected */
		if (!spk_ok && !sim_trial.at && !goal) fail("music from the speaker without being asked");
		if (bt_state == 5) fail("speaker on while connected");
	} else if (linked) heard_bt = heard;
}
static void stress(void);
static void shot(const char *f)
{
	FILE *o = fopen(f, "wb");
	fprintf(o, "P6\n%d %d\n255\n", LCD_W, LCD_H);
	for (int y = 0; y < LCD_H; y++)
		for (int x = 0; x < LCD_W; x++) {
			uint16_t c = fb[y][x];
			fputc((c >> 11) * 255 / 31, o); fputc((c >> 5 & 63) * 255 / 63, o); fputc((c & 31) * 255 / 31, o);
		}
	fclose(o);
}
static void blitlog(int x, int y, int w, int h, const uint16_t *p);
/* EVENTS=1: things that happen beside the keys during rand:N; 2: to the radio's chip and stations, too */
static void event(void)
{
	static const char *const fm[] = { "gone", "back", "back", "dip", "fading", "home", "city", "text" };
	static const char *const bt[] = { "drop", "call", "reset", "away:1", "away:0", "away:0" };
	static const uint16_t bat[] = { 650, 720, 755, 770, 790, 850 }, held[] = { 290, 400 };
	char s[8];
	wait_until = clock_ms() + (uint32_t)rand() % 3000;
	if (atoi(getenv("EVENTS")) > 1 && rand() % 2) { fm_do(fm[rand() % 8]); return; }
	int what = rand() % 7;
	if (what == 2 || what == 3) wait_until += 1100; /* looked at once a second */
	switch (what) {
	case 0: case 1: sim_bt(strcpy(s, bt[rand() % 6])); break;
	case 2: *sim_reg(0xc001003c) = bat[rand() % 6]; break;
	case 3: *sim_reg(WOKEN) ^= 1u << 30; break; /* USB power */
	case 4: plug(rand() % 2 ? 700 : 837); break;
	case 5: play_for((unsigned)rand() % 3000, 0); break;
	default: /* M or VOL held; let go by the clock, as a slow list may leave no other moment */
		*sim_reg(0xc0010064) = held[rand() % 2];
		let_go = wait_until;
	}
}
/* The display changes with each blit: whatever was due before one shows what it held until then. */
static char film_name[200];
static unsigned film_i, film_n;
static uint64_t film_next, film_every;
static void film(void)
{
	char n[220];
	for (; film_i < film_n && now_us >= film_next; film_next += film_every) {
		snprintf(n, sizeof(n), "%s%03u.ppm", film_name, film_i++);
		shot(n);
	}
}
static uint64_t stepped;
static void sensor_do(const char *w);
static void sensor_says(void);
static void again(char *a, int64_t off, int anew);
static char *asked; /* queue: */
static void step(void)
{
	film();
	if (sim_waits && !app && !(app_under && app_works > 1)) sim_waits = 0; /* it has ended by itself, or has nothing to do that others wait for */
	if (key_inject || far_key || asked) /* that was no turn: a held button that repeats faster than the picture is drawn would never be let go */
		return;
	stepped = now_us;
	if ((int32_t)(clock_ms() - wait_until) < 0)
		return;
	if (sim_waits) { if (clock_ms() - sim_opened > 300000) fail("it is never done"); return; }
	if (sim_covers) { if (clock_ms() - covers_t > 600000) fail("the covers never come"); return; }
	if (covers_t) {
		printf("covers: %u ms", clock_ms() - covers_t);
		for (int i = 0; i < 20 && spent[i].what; i++) printf(", %s %llu (%u)", spent[i].what, (unsigned long long)spent[i].us / 1000, spent[i].n);
		puts("");
		covers_t = 0;
	}
	if (rand_n) {
		static uint32_t beat;
		if (rand_n > 1 && getenv("EVENTS") && rand() % 25 == 0) { event(); return; }
		int r = rand() % 1000, card = !getenv("CARD");
		if (!--rand_n)
			card_in = 1, err_every = 0;
		else if (card && r < 4)
			card_in = started = 0;
		else if (r < 12)
			card_in = 1;
		else if (card && r < 16)
			err_every = rand() % 3 ? 0 : 2 + rand() % 60;
		else if (r < 20)
			sim_bt("drop");
		else {
			const char *ks = getenv("KEYS");
			int k = 1 + rand() % (int)(KEYS - 1), n = 1 + rand() % 16;
			for (; ks && n--; ks = strchr(ks, ',') ? strchr(ks, ',') + 1 : getenv("KEYS")) k = atoi(ks);
			press((unsigned)k);
		}
		if (clock_ms() - beat > 600000) { beat = clock_ms(); fprintf(stderr, "."); }
		wait_until = clock_ms() + (rand() % 8 ? (uint32_t)rand() % 80 : (uint32_t)rand() % 6000);
		return;
	}
	if (stress_end) { stress(); return; }
	static char *waits;
	static uint32_t waits_t;
	char *t = waits ? waits : strsep(&script, ",");
	if (!t) {
		tell("end");
		if (err_once > 0) puts("a transfer is still to fail");
		printf("done: %u ms simulated, %lu blits, %lu audio buffers, %u gaps, backlight %d, %d checks, %u card writes\n", clock_ms(), blits, queued, gaps, bl, tests, card_writes);
		exit(0);
	}
	wait_until = clock_ms() + 60;
	if (!strncmp(t, "wait:", 5)) { wait_until = clock_ms() + (uint32_t)atoi(t + 5); return; }
	if (!strncmp(t, "shot:", 5)) { shot(t + 5); return; }
	if (!strcmp(t, "until:done") || !strcmp(t, "until:seen")) { sim_waits = t[6] == 'd' ? 1 : 2; return; }
	if (!strcmp(t, "until:covers")) { sim_covers = 1, covers_t = clock_ms(); memset(spent, 0, sizeof(spent)); return; }
	if (!strncmp(t, "film:", 5)) {
		char *ms = strchr(t + 5, ':');
		*ms++ = 0;
		snprintf(film_name, sizeof(film_name), "%s", t + 5);
		film_i = 0, film_n = (unsigned)atoi(strchr(ms, ':') + 1), film_every = (uint64_t)atoi(ms) * 1000, film_next = now_us;
		wait_until = clock_ms();
		return;
	}
	if (!strncmp(t, "rand:", 5)) { rand_n = atoi(t + 5) + 1; return; }
	if (!strncmp(t, "err:", 4)) { err_every = atoi(t + 4); return; }
	if (!strncmp(t, "sys:", 4)) { sys_every = atoi(t + 4); return; }
	if (!strncmp(t, "set:", 4)) { char *to = strchr(t, '='); *to++ = 0; if (*to) setenv(t + 4, to, 1); else unsetenv(t + 4); return; }
	if (!strncmp(t, "reads:", 6)) { wait_until = clock_ms(); if (sys_reads > (unsigned)atoi(t + 6)) { printf("%u reads; ", sys_reads); fail(t); } sys_reads = 0; tests++; return; }
	if (!strncmp(t, "still:", 6)) { wait_until = clock_ms(); if (now_us - used_at < (uint64_t)atoi(t + 6) * 1000) fail(t); tests++; return; }
	if (!strncmp(t, "once:", 5)) { err_once = atoi(t + 5); return; }
	if (!strncmp(t, "badwrite:", 9)) { bad_write = atoi(t + 9); return; }
	if (!strncmp(t, "decode:", 7)) { setenv("DECODE", t + 7, 1); return; }
	if (!strncmp(t, "swap:", 5)) { swap_at = atoi(t + 5); swap_to = strdup(strchr(t, '=') + 1); return; }
	if (!strncmp(t, "fake:", 5)) { fake_at = (uint32_t)strtoul(t + 5, 0, 10); return; }
	if (!strncmp(t, "lost:", 5)) { lost_from = (uint32_t)strtoul(t + 5, 0, 10); return; }
	if (!strncmp(t, "pull:", 5)) { pull_at = atoi(t + 5); return; }
	if (!strncmp(t, "cmd:", 4)) { extern volatile uint32_t tele[]; tele[2] = (uint32_t)strtoul(t + 4, 0, 16); return; }
	if (!strcmp(t, "gaps:new")) { gaps = 0; return; }
	if (!strncmp(t, "gaps:", 5)) { wait_until = clock_ms(); if (gaps > (unsigned)atoi(t + 5)) fail("the sound ran out"); tests++; return; }
	if (!strncmp(t, "away:", 5)) { wait_until = clock_ms(); if (longest / 1000 > (unsigned)atoi(t + 5)) { printf("%u ms; ", (unsigned)(longest / 1000)); fail("the player had to wait too long"); } longest = 0; tests++; return; }
	if (!strcmp(t, "shut")) { nand_shut = 1; return; }
	if (!strncmp(t, "due:", 4)) { nand_dues = atoi(t + 4); return; }
	if (!strcmp(t, "deaf")) { deaf = 1; return; }
	if (!strncmp(t, "nomic:", 6)) { no_mic = atoi(t + 6); return; }
	if (!strncmp(t, "looks:", 6)) { wait_until = clock_ms(); if (alone > (unsigned)atoi(t + 6) * 1000) { printf("%u us; ", alone); fail("the microphone was left alone for too long"); } tests++; return; }
	if (!strncmp(t, "copies:", 7)) { wait_until = clock_ms(); if (nand_copies > atoi(t + 7)) { printf("%d blocks copied; ", nand_copies); fail("the built-in storage had to copy while it was written in one go"); } tests++; return; }
	if (!strncmp(t, "ladder:", 7)) { if (atoi(t + 7) < 640) tell(t); plug((uint32_t)atoi(t + 7)); return; }
	if (!strncmp(t, "fm:", 3) && fm_do(t + 3)) return;
	static struct fm_station one[2]; /* fm:34 */
	if (!strncmp(t, "fm:", 3) && atoi(t + 3) && fm_now()) { one[0] = *fm_now(); one[0].strength = atoi(t + 3); fm_place = one; return; }
	if (!strncmp(t, "tap:", 4)) { tap_at = now_us + (uint64_t)atoi(t + 4) * 1000; wait_until = clock_ms(); return; }
	if (!strncmp(t, "walk:", 5)) { wait_until = clock_ms(); sensor_do(t + 5); return; }
	if (!strcmp(t, "steps")) { wait_until = clock_ms(); sensor_says(); return; }
	if (!strncmp(t, "playflag:", 9)) { tell(t); play_for((unsigned)atoi(t + 9), strchr(t, '@') ? (unsigned)atoi(strchr(t, '@') + 1) : 0); return; }
	if (!strncmp(t, "battery:", 8)) { *sim_reg(0xc001003c) = (uint32_t)atoi(t + 8); return; }
	if (!strcmp(t, "last")) { printf("last: how %u up %u battery %u card %u\n", sim_last.how, sim_last.up_ms / 1000, sim_last.battery, sim_last.from_card); return; }
	if (!strncmp(t, "clock:", 6)) { rtc_set(t + 6, now_us); wait_until = clock_ms(); return; }
	if (!strncmp(t, "off:", 4)) fail("still switched on");
	if (!strncmp(t, "pc:", 3)) { /* a computer at the cable: pc:in; it presses a button; pc:go, pc:now: it wants the player in USB recovery */
		if (!strcmp(t + 3, "in")) { *sim_reg(WOKEN) |= 1u << 30; pc_there = 1; return; }
		if (!strcmp(t + 3, "go") || !strcmp(t + 3, "now")) { pc_wants(USB_GO, USB_GO_INDEX | !strcmp(t + 3, "now")); return; }
		if (!strcmp(t + 3, "show") || !strcmp(t + 3, "done")) { pc_wants(USB_SHOW | (uint32_t)!strcmp(t + 3, "show") << 16, 0); return; }
		if (pcdisk_does(t + 3)) return;
		for (uint32_t i = 1; i < KEYS; i++) if (!strcmp(t + 3, kn[i])) { pc_wants(USB_KEY | i << 16, 0); spk_ok |= i == KEY_PLAY; texts[0] = 0; return; }
	}
	if (!strncmp(t, "usb:", 4)) { *sim_reg(WOKEN) = (*sim_reg(WOKEN) & 16) | (uint32_t)atoi(t + 4) << 30; return; }
	if (!strcmp(t, "reset")) { printf("RESET at %u ms, %d checks\n", clock_ms(), tests); again(script ? script : "", 5, 1); }
	if (!strcmp(t, "forget")) { texts[0] = 0; slowest = 0; return; }
	if (!strcmp(t, "here")) { wait_until = clock_ms(); tell(t); return; }
	if (!strcmp(t, "where")) { printf("screen %u%s\n", tele[6], tape_on || (tele[6] == 4 && rec_active()) ? ", recording" : ""); return; }
	if (!strcmp(t, "cardout")) { card_in = started = stuck = 0; pcdisk_lost(); return; }
	if (!strcmp(t, "cardstuck")) { card_in = stuck = 1; started = 0; return; }
	if (!strncmp(t, "card:", 5)) { if (img) fclose(img); img = fopen(img_name = strdup(t + 5), "r+b"); if (!img) abort(); card_in = 1; started = 0; wait_until = clock_ms(); return; }
	if (!strcmp(t, "cardin")) { card_in = 1; stuck = 0; return; }
	if (!strncmp(t, "readonly:", 9)) { read_only = atoi(t + 9); return; }
	if (!strncmp(t, "sent:", 5)) { printf("%u ms: row %d was sent %u times\n", clock_ms(), atoi(t + 5), sent[atoi(t + 5) % LCD_H]); return; }
	if (!strcmp(t, "state")) { printf("%u ms: %s %u of %u s, %s, %s\n", clock_ms(), player_title, player_secs, player_total_secs, card_in ? "card in" : "card out", sim_record.phase == PH_UI ? "stopped" : "playing"); return; }
	if (!strncmp(t, "until:", 6)) {
		if (!waits) waits_t = clock_ms();
		waits = holds(t + 6) ? 0 : t;
		if (waits && clock_ms() - waits_t > 600000) expect(t + 6);
		if (waits) texts[0] = 0;
		else tests++;
		if (waits && !bl && strcmp(t, "until:light")) press(KEY_DOWN); /* in the dark it does nothing else */
		return;
	}
	if (!strncmp(t, "expect:", 7)) { wait_until = clock_ms(); expect(t + 7); return; }
	if (!strcmp(t, "texts")) { wait_until = clock_ms(); printf("texts "); for (const char *c = texts; *c; c++) putchar(*c == '\n' ? '|' : *c); printf("\n"); return; }
	if (!strncmp(t, "stress:", 7)) { stress_end = clock_ms() + (uint32_t)atoi(t + 7) * 1000; srand(strchr(t + 7, ':') ? (unsigned)atoi(strchr(t + 7, ':') + 1) : 1); return; }
	if (!strncmp(t, "queue:", 6)) { asked = t + 6; return; }
	if (!strncmp(t, "btkey:", 6)) { sim_bt_key((int)strtol(t + 6, 0, 16)); return; }
	if (!strncmp(t, "bt", 2) && sim_bt(t + 2)) return;
	for (unsigned i = 1; i < 12; i++)
		if (!strcmp(t, kn[i])) { press(i); return; }
	fprintf(stderr, "bad step %s\n", t);
	exit(2);
}
/* The steps have their turn where the system waits. This is for long work without any wait, like the search for the first sound of a song. */
void sim_turn(void)
{
	if (asked) texts_queue(asked), asked = 0; /* as a program does it */
	if (now_us - stepped > 100000) step();
}
uint32_t cycles(void) { return (uint32_t)(now_us * 96); }
double sim_us(void) { return (double)now_us; }
const char *sim_image(int card) { return card ? (img ? img_name : 0) : nand_img ? getenv("BUILTIN") : 0; } /* what is in a storage: pcdisk.c */
uint32_t clock_ms(void) { sim_record.up_ms = (uint32_t)(now_us / 1000); sim_record.battery = *sim_reg(0xc001003c); return (uint32_t)(now_us / 1000); }
void clock_start(void) { *sim_reg(0xc0000000) &= ~0x18000u; } /* USB off */
struct effort effort;
static int decoding;
void stopwatch(int which)
{
	effort.time[which] = cycles() - effort.time[which];
	decoding ^= which == DECODING;
}
int cpu_speed(int steps) /* SPEEDS=1 shows each change */
{
	if (storing) fail("the storage's clock changes during an access");
	if (USB_IS_ON) return sim_record.speed;
	sim_record.speed = (uint8_t)steps;
	if (getenv("SPEEDS")) fprintf(stderr, "%d MHz at %u ms\n", steps * 48, (unsigned)(now_us / 1000));
	CMU_CTL |= 3;
	now_us += 1100;
	return steps;
}
static unsigned at_speed(unsigned us) /* work of the processor: what is given is for 96 MHz. What is less than 1 us counts the next time */
{
	static unsigned rest;
	unsigned speed = sim_record.speed ? sim_record.speed : MHZ_96, all = us * MHZ_96 + rest;
	rest = all % speed;
	return all / speed;
}
void delay(uint32_t u)
{
	if (decoding) fail("a wait within the decoding would count as such"); /* and speed_look() begins to count anew */
	while (u--) { now_us += 1170; effort.time[RESTING] += 1000 * 96; wdt_feed(); speed_look(); }
	step();
}
void lcd_init(void) {}
static uint32_t since;
static void steady(void) { while (clock_ms() - since < 125) { delay(1); player_fill(); } }
void lcd_sleep(int asleep) /* as in lcd.c */
{
	static int sleeps;
	if (asleep == sleeps) return;
	if (bl > 0) fail("the panel falls asleep or wakes up in the light");
	steady();
	sleeps = asleep;
	since = clock_ms();
	delay(5);
}
void backlight_on(uint8_t l)
{
	if (l) {
		lcd_sleep(0);
		steady();
	}
	if (l && !bl) lit = clock_ms();
	bl = l;
}
static uint8_t owed[HDR_H][LCD_W], drew; /* sim_settled() */
void lcd_blit(int x, int y, int w, int h, const uint16_t *p)
{
	if (x < 0 || y < 0 || x + w > LCD_W || y + h > LCD_H) { fprintf(stderr, "blit out of range %d %d %d %d\n", x, y, w, h); abort(); }
	if (!still) film();
	for (int j = 0; j < h; j++) memcpy(&fb[y + j][x], p + j * w, (size_t)w * 2);
	if (still) { ndrawn = 0; return; }
	words_sent(x, y, w, h);
	blitlog(x, y, w, h, p);
	blits++;
	for (int j = 0; j < h; j++) sent[y + j]++;
	for (int j = y; j < y + h && j < HDR_H; j++) memset(&owed[j][x], 0, (size_t)w);
	drew = 1;
	lcd_sends = 1; wdt_feed(); lcd_sends = 0;
	pass("draw", (unsigned)(w * h) * 17 / 100 + (p == strip && !app_full ? at_speed(cost("DRAW", 9000) * (unsigned)h / 20) : 0)); /* sending; a scene working it out */
}
/* REDRAW=1: parts are drawn one by one; what stays on the screen for a second and a half must be what a full redraw gives. A minute or a
 * message may be over at any time, also while something moves, and then the title line is drawn by itself: so what a scene has in there for
 * a moment only has to be drawn over by the program, whether it has been on the screen or not (owed). Photos does that when a photo is complete */
int sim_photo_waits(void);
extern const struct app app_photos;
void sim_settled(void (*redraw)(void), int moves) /* 1: the picture of the player is left out; 2: all but the title line; 3: the small bars on Home */
{
	static uint16_t was[LCD_H][LCD_W];
	static uint8_t wrong[LCD_H][LCD_W];
	static uint32_t t, every = 120;
	int bad = 0, x1 = 0, y1 = 0, early = clock_ms() - t < every;
	if (!getenv("REDRAW") || (early && (!drew || moves == 1))) return;
	memcpy(was, fb, sizeof(fb));
	still = 1; redraw(); still = 0;
	drew = 0;
	if (moves == 1 || moves == 2) memcpy(fb[VIZ_TOP], was[VIZ_TOP], (size_t)((moves > 1 ? LCD_H : VIZ_END) - VIZ_TOP) * sizeof(fb[0]));
	for (int y = 98; moves == 3 && y < 122; y++) memcpy(&fb[y][9], &was[y][9], 19 * sizeof(fb[0][0]));
	for (int y = 0; y < HDR_H; y++) for (int x = 0; x < LCD_W; x++) owed[y][x] |= fb[y][x] != was[y][x];
	if (early) { memcpy(fb, was, sizeof(fb)); return; }
	every = 90 + every * 7 % 61; /* not in step with anything that moves */
	if (clock_ms() - t > 400 || (moves == 2 && app == &app_photos && sim_photo_waits())) memset(wrong, 0, sizeof(wrong));
	t = clock_ms();
	for (int y = 0; y < LCD_H; y++) for (int x = 0; x < LCD_W; x++) {
		wrong[y][x] = fb[y][x] == was[y][x] && !(y < HDR_H && owed[y][x]) ? 0 : (uint8_t)(wrong[y][x] + 1);
		if (wrong[y][x] > 14 && !bad++) x1 = x, y1 = y;
	}
	if (bad && getenv("BAD")) { char n[300]; snprintf(n, sizeof(n), "%s.want.ppm", getenv("BAD")); shot(n); }
	memcpy(fb, was, sizeof(fb));
	tests++;
	if (!bad) return;
	for (int y = 0; y < HDR_H; y++) for (int x = 0; x < LCD_W; x++) if (owed[y][x]) fb[y][x] = 0xf800; /* red: what may stay there */
	if (getenv("BAD")) shot(getenv("BAD"));
	printf("%d pixels from %d,%d on; ", bad, x1, y1);
	fail("the screen is out of date");
}
void sim_must(int ok, const char *what) { if (!ok) fail(what); }
int sim_part(void) /* files.c, libapp.c, usbdisk.c: NOPART=n or n-m: the nth part of the program cannot be read, or what begins the drives, the nth to the mth time */
{
	static int nth;
	read_part();
	const char *no = getenv("NOPART"), *to = no ? strchr(no, '-') : 0;
	return !no || ++nth < atoi(no) || nth > atoi(to ? to + 1 : no);
}
/* Ten seconds of work without a look at the clock: on the player the watchdog would have ended that long ago */
static void hangs(int sig)
{
	static uint64_t then;
	(void)sig;
	if (then == now_us) { __sanitizer_print_stack_trace(); fail("it hangs"); }
	then = now_us;
}
void sim_work(unsigned us) { if (!still) pass("work", at_speed(us * cost("WORK", 100) / 100)); } /* a program works something out: see SPENT() in photos.c */
int sd_here(void) { return started; }
static int starting;
static void stuck_card(void) /* it answers but never gets ready, as worn ones do: sd.c waits 1.28 s, and nobody looks at the buttons */
{
	static uint32_t over;
	if (over && clock_ms() - over < 6000) fail("a card that never gets ready is asked again at once");
	for (int i = 0; i < 50; i++) { now_us += 25600; wdt_feed(); player_fill(); }
	over = clock_ms();
}
int sd_init(void)
{
	if (starting) fail("a card is started while it is being started");
	if (stuck) { stuck_card(); return 6; }
	if (!disk_status(CARD)) fail("a card is started while its files can still be used"); /* by a song, for example: see player_fill() below */
	starting = started = img && card_in;
	spend("start", 8000);
	if (!started) return 6;
	for (int i = 0; i < 2; i++) { /* as sd.c, until the card is ready */
		for (int k = 0; k < 20; k++) { now_us += 1170; wdt_feed(); }
		player_fill();
	}
	starting = 0;
	sd_id = 0;
	for (const char *s = img_name; *s && *s != '#'; s++) sd_id = sd_id * 31 + (uint8_t)*s;
	fseeko(img, 0, SEEK_END);
	uint64_t s = (uint64_t)ftello(img) / 512;
	sd_sectors = s > 0xffffffff ? 0xffffffff : (uint32_t)s;
	sd_locked = read_only > 1;
	return 0;
}
static int card_ok(uint32_t n)
{
	static int c;
	if (starting) fail("a card is used while it is being started");
	used_at = now_us;
	spend("card", cost("SECTOR", 1000) + n * 60);
	if (started && !(err_once && !--err_once) && !(err_every && ++c % err_every == 0)) return 1;
	spend("failed", 200000);
	sd_errors++;
	return 0;
}
/* Zeros where there are zeros already: left out, so that the image of a huge file stays small. */
static int hole(uint32_t l, uint32_t n, const char *b)
{
	static char there[65536];
	if (n > 128 || b[0] || memcmp(b, b + 1, n * 512 - 1)) return 0;
	fseeko(img, (off_t)l * 512, SEEK_SET);
	return fread(there, 512, n, img) == n && !memcmp(there, b, n * 512);
}
int sd_read(uint32_t l, uint32_t n, void *b) { if (!card_ok(n)) return 1; if (fake_at) l %= fake_at; fseeko(img, (off_t)l * 512, SEEK_SET); return fread(b, 512, n, img) != n; }
static void take_down(const char *file, FILE **o, uint32_t at, uint32_t n, const void *b)
{
	if (!getenv(file) || (!*o && !(*o = fopen(getenv(file), "wb")))) return;
	for (uint32_t i = 0; i < n; i++) { uint32_t l = at + i; fwrite(&l, 4, 1, *o); fwrite((const char *)b + i * 512, 512, 1, *o); }
	if (fflush(*o)) fail("the computer has no room for the list of what was written");
}
int sd_write(uint32_t l, uint32_t n, const void *b)
{
	static FILE *o;
	card_writes++;
	if (pull_at && !--pull_at) card_in = started = 0, pcdisk_lost();
	if (swap_at && !--swap_at) { fclose(img); img = fopen(img_name = swap_to, "r+b"); if (!img) abort(); started = 0; }
	if (bad_write && !--bad_write) err_once = 1;
	if (!card_ok(n) || read_only) return 1;
	spend("write", n * cost("WRITE", 4000));
	static uint64_t stalled;
	if (cost("STALL", 0) && now_us - stalled > 3000000) { spend("stall", cost("STALL", 0) * 1000); stalled = now_us; }
	if (!started) return 1; /* exchanged meanwhile */
	if (l >= lost_from) return 0;
	if (fake_at) l %= fake_at;
	take_down("WLOG", &o, l, n, b);
	take_down("BOTHLOG", &both, l, n, b);
	if (hole(l, n, b)) return 0;
	into_image(img, l, n, b);
	return 0;
}
static uint32_t rate = 44100;
static int (*hook)(void);
void audio_init(void) {}
/* The queue of audio.c, played by the clock. */
static struct { const uint8_t *p; uint32_t n; } q[AUDIO_BUFS];
static int qn, running, draining;
static uint64_t ends; /* when q[0] is over */
static uint64_t len(uint32_t n) { return (uint64_t)n / 4 * 1000000 / rate; }
/* The channel holds one piece in reserve: come later than that and it plays it again. */
static void late(void)
{
	if (running && qn > 1 && now_us >= ends + len(q[1].n)) {
		gap("a piece twice", 60);
		ends = now_us - len(q[1].n);
	}
}
static void move_up(void)
{
	late();
	while (running && qn && now_us >= ends) {
		memmove(q, q + 1, sizeof q - sizeof *q);
		if (--qn) ends += len(q[0].n);
		else if (!draining && (song.fill || song.pos < song.end)) gap("a gap", 300); /* else the song is over, and a key still has work to do */
	}
}
void audio_pump(void)
{
	pumping++;
	do move_up(); while (running && qn < AUDIO_BUFS - 2 && ((!no_room && player_pump()) || chime_pump()));
	pumping--;
}
static void begin(void) { running = 1; ends = now_us + len(q[0].n); back_at = now_us; }
void audio_halt(void) /* it goes on there afterwards, but not with a piece that is nearly over */
{
	late();
	uint32_t left = running && qn && ends > now_us ? (uint32_t)((ends - now_us) * rate / 1000000) * 4 : 0;
	if (running && left < q[0].n) q[0].p += q[0].n - left, q[0].n = left;
	while (running && qn && q[0].n < 512) memmove(q, q + 1, sizeof q - sizeof *q), qn--;
	running = 0;
}
void audio_drop(void) { audio_halt(); qn = draining = 0; }
void audio_last(void) { draining = 1; }
void audio_start(uint32_t hz, int middle)
{
	(void)middle;
	if (!audio_divider(hz)) abort();
	rate = hz; audio_drop();
	if (getenv("SONGS") && chime_n < 0) printf("song %s\n", player_title);
}
void audio_resume(uint32_t hz) { (void)hz; if (qn) begin(); }
void audio_volume(uint32_t v) { dac = (int)v; }
int audio_queue(const void *p, uint32_t n)
{
	if (n > AUDIO_BYTES || !n || n & 3) abort();
	if (running && !pumping) {
		uint64_t was = now_us - back_at;
		if (was > longest) longest = was;
		if (was > cost("AWAY", 1000000) * 1000ull) { char s[60]; sprintf(s, "%u ms away", (unsigned)(was / 1000)); went_to(s, (unsigned)(was / 1000)); }
	}
	extern const struct app app_videos;
	unsigned us = at_speed(app == &app_videos ? cost("DECODE", 6000) / 10 : /* the sound of films is simple */
		cost("DECODE", 6000) << (song.hz > 64000 && song.codec != &codec_wav)); /* twice as much for a piece, unless there is nothing to decode */
	unsigned most = cost("DECODE", 6000) > 26000 ? at_speed(8000) : ~0u; /* only Monkey's Audio takes so long, and sees to the queue every 8 ms (ape.c) */
	for (unsigned part; us; us -= part) {
		part = us > most ? most : us;
		pass("decode", part);
		effort.time[DECODING] += part * 96;
		move_up();
	}
	effort.sound += (uint32_t)len(n) * 96;
	uint64_t t0 = now_us;
	for (wdt_feed(); running && qn > AUDIO_BUFS - 3; now_us += 200, wdt_feed())
		if (hook && hook()) { audio_halt(); return -1; }
	audio_idle = (uint32_t)(now_us - t0) * 96;
	effort.time[RESTING] += audio_idle;
	if (hook && hook()) { audio_halt(); return -1; }
	for (int i = 0; i < qn; i++) if (q[i].p < (const uint8_t *)p + n && q[i].p + q[i].n > (const uint8_t *)p) fail("a buffer was filled while it was queued");
	int fresh = running && !qn;
	q[qn].p = p; q[qn++].n = n; queued++; sounded();
	if (getenv("PCM")) { static FILE *o; if (!o) o = fopen(getenv("PCM"), "wb"); fwrite(p, 1, n, o); fflush(o); }
	if (fresh || (!running && qn >= 2)) begin();
	if (!pumping) back_at = now_us;
	step();
	return 0;
}
/* BLITLOG=FILE: the time in microseconds (8 bytes), x, y, w and h (2 each), is there sound? (4), left and right as heard now (2 each), the pixels */
static void blitlog(int x, int y, int w, int h, const uint16_t *p)
{
	static FILE *o;
	if (!app_full || !getenv("BLITLOG") || (!o && !(o = fopen(getenv("BLITLOG"), "wb")))) return;
	struct { uint64_t t; int16_t at[4]; int32_t on; int16_t lr[2]; } r = { now_us, { (int16_t)x, (int16_t)y, (int16_t)w, (int16_t)h }, running && qn, { 0, 0 } };
	if (r.on) {
		int64_t left = (int64_t)(ends - now_us) * (int64_t)rate / 1000000, i = (int64_t)q[0].n / 4 - 1 - left;
		memcpy(r.lr, (const int16_t *)(const void *)q[0].p + 2 * (i < 0 ? 0 : i >= (int64_t)q[0].n / 4 ? (int64_t)q[0].n / 4 - 1 : i), 4);
	}
	fwrite(&r, sizeof r, 1, o);
	fwrite(p, 2, (size_t)(w * h), o);
	fflush(o);
}
const void *audio_playing(uint32_t *n) { static const uint8_t none[AUDIO_BYTES]; *n = qn ? q[0].n : 0; return qn ? q[0].p : none; }
void audio_stop(void) { draining = 1; if (qn && !running) begin(); while (running && qn) { now_us += 200; wdt_feed(); } draining = 0; audio_drop(); }
void audio_set_wait_hook(int (*h)(void)) { hook = h; }
/* The microphone goes by the clock: when both buffers are full the second one is filled again, and that much is lost. It hears
 * noise, with MIC=1 a number that rises with every sample, or with MIC=2 somebody who speaks, with pauses and once too loud. */
static struct { uint32_t *p, n; } mic[2];
static uint32_t heard_n;
static uint64_t mic_full; /* when mic[0] is */
static uint64_t mic_len(uint32_t n) { return n / 4 * 1000000ull / 24000; }
static int nmic; /* buffers waiting for the microphone */
static int voice(uint32_t n)
{
	double t = n / 1536.0, swell = sin(t / 5.1) * .5 + sin(t / 2.3 + 1) * .3 + .35, loud = (int)(t / 13) % 4 == 3 || swell < 0 ? .002 : swell * swell * .45;
	return (int)(32767 * ((int)t % 97 == 36 ? 1 : loud) * sin(n * .11) * (.7 + .3 * sin(t * 77)));
}
int adc_open(uint32_t a, uint32_t b, uint32_t c) { (void)a; (void)b; (void)c; nmic = 0; looked = now_us; return -no_mic; }
int adc_done(void)
{
	if (now_us - looked > alone) alone = (unsigned)(now_us - looked);
	looked = now_us;
	return !deaf && nmic == 2 && now_us >= mic_full;
}
int adc_queue(void *b, uint32_t n)
{
	if (nmic == 2) {
		while (!adc_done()) now_us += 100;
		mic[0] = mic[1], nmic = 1;
		for (mic_full += mic_len(mic[0].n); now_us >= mic_full; mic_full += mic_len(mic[0].n)) {
			heard_n += mic[0].n / 4;
			printf("the microphone was not heard at %u ms\n", clock_ms());
		}
	}
	mic[nmic].p = b, mic[nmic++].n = n;
	if (nmic == 1) mic_full = now_us + mic_len(n);
	for (uint32_t i = 0; i < n / 4; i++) ((uint32_t *)b)[i] = (uint32_t)(!getenv("MIC") ? rand() % 9000 - 4500 : atoi(getenv("MIC")) > 1 ? voice(heard_n++) : (int)heard_n++) << 16;
	step();
	return 0;
}
void adc_close(void) { nmic = 0; }
/* ---- the radio: a model of its chip, and a sound for what comes in ---- */
static uint64_t air_from; /* its ring began; 0 = closed */
static int air_plays;
static uint32_t air_made; /* samples in its ring */
static void antenna(int n) { uint32_t v = *sim_reg(0xc0010064); fm_antenna = v >= 640 && v < 784; now_us += (unsigned)(n + 1) * 45; }
int chip_write(const uint8_t *p, int n) { antenna(n); return fm_write(p, n); }
int chip_read(uint8_t *p, int n) { antenna(n); return fm_read(p, n); }
void chip_off(void) { chip_write((const uint8_t[]){ 0, 0 }, 2); }
void chip_off_start(void) { chip_off(); }
/* ---- the motion sensor: its registers, as they are when it gets its power, and what it feels ---- */
static uint8_t sensor[256] = { [1] = 0x13, [0x0f] = 0x40, [0x10] = 0x0f, [0x11] = 0x9e };
static int sensor_gone, sensor_held, cadence;
static uint64_t felt_from; /* WALK=FILE began before the last start */
static double foot;        /* steps made with walk:N */
static unsigned looks;     /* so often somebody asked what it feels */
static void sensor_says(void)
{
	printf("%u ms: %u steps in %u s on %s, walk %u in %u s, sure %d, there %d, mode %02x, %u looks\n", clock_ms(), steps.today.steps >> 8, steps.today.time * STEPS_TIME / 1000,
		ymd(steps.today.date), steps.today.walk_steps >> 8, steps.today.walk_time * STEPS_TIME / 1000, pace.sure, pace.there, sensor[0x11], looks);
	looks = 0;
}
static void sensor_do(const char *w)
{
	if (!strcmp(w, "gone")) sensor_gone = 1;
	else if (!strcmp(w, "back")) sensor_gone = sensor_held = 0;
	else if (!strcmp(w, "held")) sensor_held = 1;
	else if (!strcmp(w, "dip")) sensor[0x0f] = 0x40, sensor[0x10] = 0x0f, sensor[0x11] = 0x9e;
	else cadence = atoi(w);
}
static void feel(void)
{
	static int16_t *all;
	static size_t n;
	static uint64_t last;
	static const int rate[] = { [6] = 16000 }; /* microseconds from one sample to the next */
	const char *name = getenv("WALK");
	double g[3] = { 0.12, -0.35, 0.93 }; /* how it hangs */
	if (sensor[0x11] & 0x80) return; /* asleep: the last ones stay */
	if ((sensor[0x10] & 15) != 6 || (sensor[0x0f] & 3) != 2) fail("another rate or range than the counter knows");
	foot += (double)(now_us - last) * cadence / 60e6;
	last = now_us;
	uint64_t i = (now_us + felt_from) / rate[6];
	if (!all && strcmp(name, "1")) {
		FILE *f = fopen(name, "rb");
		if (!f) { perror(name); exit(2); }
		fseek(f, 0, SEEK_END);
		n = (size_t)ftell(f) / 6;
		rewind(f);
		if (fread(all = malloc(n * 6 + 1), 6, n, f) != n) abort();
		fclose(f);
	}
	double up = cadence * cadence * 0.000022 * (cos(foot * 6.2832) + 0.35 * cos(foot * 12.5664 + 1) + 0.12 * cos(foot * 3.1416));
	for (int k = 0; k < 3; k++) {
		double v = all && n ? all[(i < n ? i : n - 1) * 3 + (size_t)k] : 4096 * (g[k] * (1 + up) + (rand() % 13 - 6) * 0.001);
		int s = (int)(v > 32767 ? 32767 : v < -32768 ? -32768 : v) & ~3;
		sensor[2 + 2 * k] = (uint8_t)s;
		sensor[3 + 2 * k] = (uint8_t)(s >> 8);
	}
}
void wires_free(void) { }
int wires(int chip, const uint8_t *out, int n, uint8_t *in, int m)
{
	if (chip != SENSOR) fail("an unknown chip");
	now_us += 45;
	if (sensor_held) { memset(in, 0, (size_t)m); now_us += (unsigned)(n + m) * 45; return 1; }
	if (!getenv("WALK") || sensor_gone) return 0;
	now_us += (unsigned)(n + m) * 45;
	uint8_t at = out[0];
	for (int i = 1; i < n; i++, at++) {
		if (at < 0x0f || at > 0x11) fail("a register of the sensor that is not to be written");
		sensor[at] = out[i];
	}
	if (m) feel();
	looks += m == 6;
	while (m--) *in++ = sensor[at++];
	return 1;
}
void sound_open(void) { audio_drop(); memset(shared_buf, 0, SHARED_BUF); air_from = now_us; air_made = 0; air_plays = 0; }
void sound_play(void) { if (!air_from) fail("the radio plays without an input"); air_plays = 1; }
void sound_close(void) { audio_drop(); air_from = 0; air_plays = 0; }
/* what has come in; what is heard comes half a turn behind it */
static uint32_t air_in(void)
{
	uint32_t n = (uint32_t)((now_us - air_from) * 48 / 1000);
	const struct fm_station *s = fm_now();
	int hears = fm_sounds(), ramp = getenv("RAMP") != 0;
	if (n - air_made > SHARED_BUF / 4) air_made = n - SHARED_BUF / 4;
	for (; air_made != n; air_made++) {
		int16_t *p = (int16_t *)(void *)shared_buf + air_made % (SHARED_BUF / 4) * 2;
		if (ramp) {
			p[1] = (int16_t)-(p[0] = (int16_t)abs((int)(air_made / 4 % 60000) - 30000)); /* one step in four samples */
			continue;
		}
		double t = air_made / 48000., beat = fmod(t * 2.2, 1), v = 0, noise = rand() % 2000 / 1000. - 1;
		static const int tune[] = { 220, 262, 330, 392, 440, 330, 294, 247 };
		if (s && s->strength > 20)
			v = 9000 * exp(-3 * beat) * sin(6.2832 * tune[(int)(t * 2.2) & 7] * t) + 7000 * exp(-9 * fmod(t * 1.1, 1)) * sin(6.2832 * 62 * t) + 2500 * exp(-25 * fmod(t * 4.4, 1)) * noise;
		else
			v = 9000 * noise;
		p[0] = p[1] = (int16_t)(hears ? v : 0);
	}
	return n;
}
int sound_in(void) { return air_from ? (int)(air_in() % (SHARED_BUF / 4) * 4) : SHARED_BUF + 1; }
int sound_at(void)
{
	if (!air_from) return -1;
	uint32_t n = air_in() + SHARED_BUF / 8;
	if (air_plays && fm_sounds()) sounded();
	return (int)(n % (SHARED_BUF / 4) * 4);
}
static void ended(const char *how);
void power_init(void) {}
int last_start(void) { return 0; }
void rtc_keep(void) { lasting(RTC_BASE + 4, 0xa596); if (REG(RTC_BASE + 4) != 0x5a69) fail("the clock does not answer"); }
void lasting(uint32_t a, uint32_t v)
{
	if (a >= RTC_BASE && a < RTC_BASE + 4 * RTC_WORDS) rtc_write((int)(a - RTC_BASE) / 4, v, now_us);
	else if (a == WOKEN) *sim_reg(a) &= ~v | 1u << 30;
	else *sim_reg(a) = v;
	now_us += 1000;
}
void power_restart(void) { ended("RESTART"); exit(0); }
static int rung; /* the alarm came on the way out */
/* Off for so long, or until the alarm: then the same program, with what is left of the script, is the next start. On USB power the
 * player only looks switched off, and restarts. off < 0: the clock has forgotten everything, too. anew: it was not off at all. */
static void again(char *a, int64_t off, int anew)
{
	int64_t now = rtc_count(now_us), next;
	if (off < 0) {
		now = 0;
		memset(rtc.held, 0, sizeof rtc.held);
		rtc.held[RTC_CTL] = RTC_RUNS;
	}
	next = rung ? 0 : rtc_next(now);
	int came = next >= 0 && next <= off, by_alarm = came && !getenv("NOWAKE"), usb = *sim_reg(WOKEN) >> 30 & 1, restarts = usb || rung;
	char s[200], how[12];
	rtc_save(s, sizeof s, now + (by_alarm && !anew ? next + 1 : off > 0 ? off : 0), (came || (anew && rtc.came)) && !rtc_signless); /* it takes a second to start */
	setenv("RTC", s, 1);
	setenv("WOKEN", anew ? (*sim_reg(WOKEN) & 16 ? "0x10" : "0") : restarts ? "0" : by_alarm ? "0x10" : "1", 1);
	snprintf(how, sizeof how, "%d", anew ? (int)sim_record.how : restarts && by_alarm ? RUNG : OFF);
	setenv("LASTHOW", how, 1);
	if (usb) setenv("USB", "1", 1); else unsetenv("USB");
	bt_remember();
	if (fm_reg[2] & 1) setenv("CHIP", "1", 1); else unsetenv("CHIP"); /* the radio's goes on through a restart */
	char memory[2 * sizeof(steps) + 1] = "";
	for (size_t i = 0; anew && i < sizeof(steps); i++) sprintf(memory + 2 * i, "%02x", ((uint8_t *)&steps)[i]);
	setenv("STEPS", memory, 1);
	snprintf(s, sizeof s, "%llu%s", (unsigned long long)(felt_from + now_us + (uint64_t)(off > 0 && !anew ? off : 0) * 1000000), sensor_gone ? " gone" : "");
	setenv("WALKED", s, 1);
	if (img) fclose(img);
	keep();
	execl("/proc/self/exe", "sim", img_name, a, (char *)0);
}
static void ended(const char *how)
{
	tell("end");
	if (rand_n > 1) { /* go on as a new start */
		fprintf(stderr, "[%s at %u ms, %lu buffers]\n", how, clock_ms(), queued);
		static char a[199], seed[20];
		snprintf(a, sizeof a, "wait:3500,rand:%d,%s", rand_n - 1, script ? script : "state");
		int64_t off = getenv("CLOCK") ? rand() % 3 ? rand() % 90 : rand() % 90000 : 3;
		snprintf(seed, sizeof seed, "%d", rand());
		setenv("SEED", seed, 1);
		again(a, off, 0);
	}
	if (script && !strncmp(script, "off:", 4)) {
		printf("%s at %u ms, %d checks\n", how, clock_ms(), tests);
		const char *off = strsep(&script, ",") + 4;
		again(script ? script : "", strcmp(off, "empty") ? atoll(off) : -1, 0);
	}
	printf("%s\n", how);
	exit(stress_end ? 4 : 0);
}
void power_off(void) /* the clock's part of it is as in power.c */
{
	if (speaker()) fail("switched off with the speaker on");
	rung = alarm_look() & RING_ALARM;
	ended(rung ? "RESTART" : "POWER OFF");
	exit(0);
}
void power_recovery(void) { if (sim_trial.end) printf("trial %d after %d buttons: ", sim_trial.end, sim_trial.at); ended(*sim_reg(WOKEN) >> 30 & 1 ? "USB RECOVERY" : "USB RECOVERY WITHOUT USB"); exit(0); }
void power_reboot_stock(void) { ended("REBOOT STOCK"); exit(0); }
/* sim IMAGE get /card/path: the file to standard output.
 * sim IMAGE ls: every folder and file on the card, with size and checksum; ends with 1 if one cannot be read.
 * With "none" for IMAGE they are about the built-in storage: paths beginning with 1:/ */
static int list(char *path)
{
	DIR d; FILINFO i; FIL f; UINT n; static uint8_t b[65536];
	int bad = 0; size_t l = strlen(path);
	FRESULT e = f_opendir(&d, path);
	if (e) { printf("%s: error %d\n", path, e); return 1; }
	while (!(e = f_readdir(&d, &i)) && i.fname[0]) {
		snprintf(path + l, 4000 - l, "/%s", i.fname);
		if (i.fattrib & AM_DIR) { printf("%s/\n", path); bad |= list(path); continue; }
		uint32_t h = 2166136261u; FRESULT r = f_open(&f, path, FA_READ); uint64_t size = 0;
		while (!r && !(r = f_read(&f, b, sizeof b, &n)) && n) { size += n; for (UINT k = 0; k < n; k++) h = (h ^ b[k]) * 16777619u; }
		if (r || size != i.fsize) { printf("%s: error %d at %llu of %llu\n", path, r, (unsigned long long)size, (unsigned long long)i.fsize); bad = 1; }
		else printf("%s %llu %08x\n", path, (unsigned long long)size, h);
	}
	path[l] = 0;
	if (e) { printf("%s: error %d while listing\n", path, e); bad = 1; }
	return bad;
}
static void no_end(int s) { (void)s; fail("no end"); }
void *os_main(void);
int main(int c, char **v)
{
	limit(getenv("LIMIT") ? atoi(getenv("LIMIT")) : 600, no_end);
	img_name = v[1];
	img = strcmp(v[1], "none") ? fopen(v[1], "r+b") : 0;
	const char *drive = img ? "" : "1:";
	if (c > 3 || !strcmp(v[2], "ls")) nand_init(); /* start() is not there to do it */
	if (c > 3 && !strcmp(v[2], "put")) {
		static FIL f; static char b[65536]; UINT w; size_t n;
		FATFS *fs = &store_fs[img ? CARD : OWN];
		int e = store_mount(img ? CARD : OWN);
		if (e) { printf("mount error %d\n", e); return 1; }
		if (getenv("AT")) fs->last_clst = (DWORD)(fs->n_fatent * atof(getenv("AT")));
		printf("type %d (1=FAT12 2=FAT16 3=FAT32 4=exFAT) cluster %u KB\n", fs->fs_type, fs->csize / 2);
		for (int i = 3; i + 1 < c; i += 2) {
			char *q = v[i + 1];
			for (char *s = strchr(strchr(q, '/') + 1, '/'); s; s = strchr(s + 1, '/')) { *s = 0; f_mkdir(q); *s = '/'; }
			FILE *h = fopen(v[i], "rb");
			if ((e = f_open(&f, q, FA_WRITE | FA_CREATE_ALWAYS))) { printf("open %s: %d\n", q, e); return 1; }
			while ((n = fread(b, 1, sizeof b, h)) > 0) if (f_write(&f, b, (UINT)n, &w) || w != n) { printf("write failed\n"); return 1; }
			fclose(h); f_close(&f);
		}
		f_mount(0, drive, 0);
		return 0;
	}
	if (!strcmp(v[2], "ls") || (c > 3 && !strcmp(v[2], "get"))) {
		static FATFS fs; static FIL f; static char path[4096], b[65536]; UINT n;
		int e = f_mount(&fs, strcpy(path, drive), 1);
		if (e) printf("mount error %d\n", e);
		if (e || c < 4) return e || list(path);
		if (f_open(&f, v[3], FA_READ)) return 1;
		while (!(e = f_read(&f, b, sizeof b, &n)) && n) if (fwrite(b, 1, n, stdout) != n) return 9;
		return e || fflush(stdout) ? 9 : 0;
	}
	if (!strcmp(v[2], "mend")) { /* only what the start of a storage does about something cut short */
		nand_init();
		store_mount(CARD);
		store_mount(OWN);
		app_page = JOB_MEND;
		sim_program(APP_FILEJOB, 0)->open();
		return 0;
	}
	if (c > 3) return texts_all(c, v);
	script = strdup(v[2]);
	pc_there = getenv("PC") != 0;
	if (getenv("CHIP")) fm_reg[2] = 0xd201;
	if (getenv("UPTIME")) { now_us = strtoull(getenv("UPTIME"), 0, 10) * 1000; wait_until = clock_ms(); }
	setvbuf(stdout, 0, _IOLBF, 0); /* in step with what goes to stderr */
	srand(getenv("SEED") ? (unsigned)atoi(getenv("SEED")) : 1);
	rtc_signless = getenv("SIGNLESS") != 0;
	rtc_long = getenv("YEAR4") != 0;
	rtc.held[RTC_CTL] = RTC_RUNS;
	rtc_restore(getenv("RTC") ? getenv("RTC") : "0 0 20014 0 0 0 0 0 0 0", now_us);
	if (getenv("CLOCK") && !getenv("RTC")) rtc_set(getenv("CLOCK"), now_us);
	if (getenv("WOKEN")) sim_record.woken = (uint32_t)strtoul(getenv("WOKEN"), 0, 0);
	if (getenv("LASTHOW")) sscanf(getenv("LASTHOW"), "%u:%u:%hhu", &sim_last.how, &sim_last.fault[1], &sim_last.speed); /* 0:0:3 = it stopped at 144 MHz: 96 at most now */
	if (getenv("USB")) *sim_reg(WOKEN) = 1u << 30;
	const char *memory = getenv("STEPS") ? getenv("STEPS") : "";
	for (size_t i = 0; i < sizeof(steps); i++) { unsigned b = 0xa5 + (unsigned)i * 7; if (*memory) sscanf(memory + 2 * i, "%2x", &b); ((uint8_t *)&steps)[i] = (uint8_t)b; }
	if (getenv("WALKED")) felt_from = strtoull(getenv("WALKED"), 0, 10), sensor_gone = strchr(getenv("WALKED"), 'g') != 0;
	kept(0);
	if (getenv("TRIAL")) left_trial(getenv("TRIAL"));
	char *names = getenv("BTNAMES") ? strdup(getenv("BTNAMES")) : 0;
	for (int i = 0; names && i < 3; i++) all_name[i] = strsep(&names, "|");
	atexit(keep);
	signal(SIGVTALRM, hangs);
	setitimer(ITIMER_VIRTUAL, &(struct itimerval){ { 10, 0 }, { 10, 0 } }, 0);
	os_main();
}
/* ---- stand-in Bluetooth module: answers the real driver byte for byte ---- */
static uint8_t rq[4096];
static unsigned rh, rt_;
static struct { uint64_t at; uint8_t op, n, d[48]; } ev[64];
static const uint8_t A1[6] = { 0x11, 0x22, 0x33, 0x44, 0x55, 0x66 }, A2[6] = { 0xaa, 0xaa, 1, 2, 3, 4 }, A3[6] = { 9, 8, 7, 6, 5, 4 };
static const uint8_t *const all[3] = { A1, A2, A3 };
static const char *all_name[3] = { "WH-1000XM5", "JBL Flip 6 Kitchen Speaker", "Someone's phone" };
static int bt_on, searching, joining, known[3];
static int away, mute, loss, noise, cur; /* headphones out of reach; module silent; messages lost / damaged in percent */
static void later(int ms, int op, const void *d, int n)
{
	for (int i = 0; i < 64; i++)
		if (!ev[i].at) { ev[i].at = now_us + (uint64_t)ms * 1000 + 1; ev[i].op = (uint8_t)op; ev[i].n = (uint8_t)n; memcpy(ev[i].d, d, (size_t)n); return; }
	if (!stress_end && !getenv("EVENTS")) abort();
}
/* The player asks for a volume. BTSTEPS=N: they only know that many, take the next one above, and say so; 0: they do as they like */
static void louder(int v)
{
	int steps = getenv("BTSTEPS") ? atoi(getenv("BTSTEPS")) : -1;
	if (steps > 0) v = ((v * steps + 126) / 127) * 127 / steps;
	if (steps) own_vol = v;
	if (steps >= 0) { uint8_t d = (uint8_t)own_vol; later(40, 0x26, &d, 1); }
}
static void forget_op(int op) { for (int i = 0; i < 64; i++) if (ev[i].at && ev[i].op == op) ev[i].at = 0; }
static void found(int ms, const uint8_t *a, int major, const char *name)
{
	uint8_t d[48] = { 0 };
	int n = (int)strnlen(name, sizeof d - 10);
	memcpy(d, a, 6); d[6] = 0xc0; d[7] = 0x24; d[8] = (uint8_t)major; d[9] = 4;
	memcpy(d + 10, name, (size_t)n);
	later(ms, 3, d, 10 + n);
}
static void lnk(int ms, int s, const uint8_t *a) { uint8_t d[8] = { (uint8_t)s, 0 }; memcpy(d + 2, a, 6); later(ms, 2, d, 8); }
static void ready(void) { linked = searching = joining = 0; memset(ev, 0, sizeof ev); if (!mute) later(300, 0x23, "", 0); }
void bt_hw_on(void) { bt_on = 1; if (getenv("BTDEAD")) mute = 1; ready(); }
void bt_hw_off(void) /* as in bt_hw.c: for a moment it can still say something */
{
	static int within;
	if (within++) fail("Bluetooth is switched off while that is going on");
	for (int i = 0; i < 40; i++) spend("off", 1000);
	within--;
	bt_on = 0; linked = 0; memset(ev, 0, sizeof ev); rh = rt_;
}
static int paired(void) { return known[0] + known[1] + known[2]; }
static int which(const uint8_t *a) { for (int i = 0; i < 3; i++) if (!memcmp(a, all[i], 6)) return i; return 0; }
static void up(int ms, int i) { cur = i; joining = 1; lnk(ms, 0, all[i]); lnk(ms + 200, 2, all[i]); }
static void down(int asked)
{
	if (!linked) return;
	if (bt_state == 5) spk_ok = 0; /* the player knew of the connection */
	linked = 0;
	forget_op(2);
	lnk(asked ? 100 : 1, 1, all[cur]); lnk(asked ? 113 : 14, 3, all[cur]);
}
void bt_hw_tx(const uint8_t *p, int n)
{
	uint8_t s = 0, op = p[3];
	for (int i = 1; i < n; i++) s = (uint8_t)(s + p[i]);
	if (p[0] != 0xaa || (p[1] << 8 | p[2]) + 4 != n || s) { fprintf(stderr, "bad bt frame\n"); abort(); }
	if (getenv("BTLOG")) { fprintf(stderr, "%u bt cmd %02x:", clock_ms(), op); for (int i = 4; i < n - 1; i++) fprintf(stderr, " %02x", p[i]); fprintf(stderr, "\n"); }
	if (!bt_on || mute || rand() % 100 < loss) return;
	later(5, 0, &op, 1);
	switch (op) {
	case 0x00:
		if (linked || joining) { if (!stress_end && !getenv("EVENTS")) fail("search while the module is busy"); break; }
		searching = 1;
		found(400, A3, 2, all_name[2]);
		if (!away) { found(700, A1, 4, all_name[0]); found(1100, A2, 4, all_name[1]); }
		later(9000, 4, "", 0); break;
	case 0x01: if (searching) { searching = 0; forget_op(3); forget_op(4); later(30, 4, "", 0); later(31, 4, "", 0); } break;
	case 0x03:
		if (linked || joining || searching) { if (!stress_end && !getenv("EVENTS")) fail("connect while the module is busy"); break; }
		lnk(100, 5, p + 4);
		if (away || getenv("BTFAIL")) { joining = 1; lnk(5000, 4, p + 4); }
		else up(1500, which(p + 4));
		break;
	case 0x04: down(1); break;
	case 0x24: down(0); break; /* it switches itself off, and says that the link is down */
	case 0x25: { uint8_t v = getenv("BTNOABS") || !linked ? 0x81 : (uint8_t)own_vol; later(5, 0x25, &v, 1); break; }
	case 0x26: if (linked && !getenv("BTNOABS")) louder(p[4]); break;
	case 0x29: if (joining) { joining = 0; forget_op(2); later(50, 0x29, "\0", 1); } break;
	case 0x2b: known[which(p + 4)] = 0; break;
	case 0x2a:
		for (int i = 0; i < 2; i++) if (known[i]) { uint8_t d[48] = { 1, 0 }; memcpy(d + 2, all[i], 6); int l = (int)strnlen(all_name[i], sizeof d - 8); memcpy(d + 8, all_name[i], (size_t)l); later(20 + i, 0x2a, d, 8 + l); }
		break;
	}
}
int bt_hw_rx(void)
{
	for (;;) {
		int b = -1;
		for (int i = 0; i < 64; i++) if (ev[i].at && ev[i].at <= now_us && (b < 0 || ev[i].at < ev[b].at)) b = i;
		if (b < 0) break;
		uint8_t s = 0, f[64] = { 0xaa, 0, (uint8_t)(ev[b].n + 1), ev[b].op };
		int n = 4 + ev[b].n;
		memcpy(f + 4, ev[b].d, ev[b].n);
		ev[b].at = 0;
		if (f[3] == 2 && f[4] == 0) { linked = 1; joining = 0; known[cur] = 1; }
		if (f[3] == 2 && f[4] == 4) joining = 0;
		if (f[3] == 4) searching = 0;
		if (mute || rand() % 100 < loss) continue;
		if (getenv("BTLOG")) fprintf(stderr, "%u bt says %02x %02x\n", clock_ms(), f[3], f[4]);
		for (int i = 1; i < n; i++) s = (uint8_t)(s + f[i]);
		f[n++] = (uint8_t)-s;
		if (rand() % 100 < noise) f[rand() % n] ^= (uint8_t)(1 << rand() % 8);
		if (rand() % 3 == 0) rq[rh++ % sizeof rq] = 0xaa; /* line noise */
		if (rand() % 100 < noise) { static const uint8_t junk[3] = { 0xaa, 0, 0x40 }; for (int i = 0; i < 3; i++) rq[rh++ % sizeof rq] = junk[i]; } /* looks like a long message */
		for (int i = 0; i < n; i++) rq[rh++ % sizeof rq] = f[i];
	}
	return rt_ == rh ? -1 : rq[rt_++ % sizeof rq];
}
/* whom the module knows, and whether the headphones are there: that lasts while the player is off (BTKNOWN), and begins with BTPAIRED=1 or 2 */
__attribute__((constructor)) static void bt_memory(void)
{
	int n = getenv("BTPAIRED") ? atoi(getenv("BTPAIRED")) : 0;
	const char *k = getenv("BTKNOWN");
	for (int i = 0; i < 3; i++) known[i] = k ? k[i] == '1' : i < n && i < 2;
	away = k && k[3] == '1';
}
static void bt_remember(void)
{
	char s[8];
	snprintf(s, sizeof s, "%d%d%d%d", !!known[0], !!known[1], !!known[2], !!away);
	setenv("BTKNOWN", s, 1);
}
void sim_bt_key(int c) { uint8_t b = (uint8_t)c; if (linked) later(1, 1, &b, 1); }
/* btdrop, btkeydrop, btaway:0/1 (out of reach), btblank (the module has forgotten everybody), btcall (headphones connect by themselves), btreset, btlink:STATE (one link message), btmute:0/1, btloss:PERCENT, btnoise:PERCENT, btvol:N */
int sim_bt(char *t)
{
	int n = strchr(t, ':') ? atoi(strchr(t, ':') + 1) : 0;
	if (!strcmp(t, "drop")) down(0);
	else if (!strcmp(t, "keydrop")) { uint8_t b = 0x46; down(0); later(0, 1, &b, 1); } /* pause key and loss in the same moment */
	else if (!strncmp(t, "away:", 5)) { away = n; if (n) down(0); }
	else if (!strcmp(t, "blank")) memset(known, 0, sizeof known);
	else if (!strcmp(t, "call")) { if (bt_on && !linked && !joining && !searching) { lnk(1, 5, A1); up(400, 0); } }
	else if (!strcmp(t, "reset")) { if (bt_state == 5) spk_ok = 0; if (bt_on) ready(); }
	else if (!strncmp(t, "link:", 5)) lnk(1, n, A1);
	else if (!strncmp(t, "mute:", 5)) mute = n;
	else if (!strncmp(t, "loss:", 5)) loss = n;
	else if (!strncmp(t, "noise:", 6)) noise = n;
	else if (!strncmp(t, "vol:", 4)) { uint8_t v = (uint8_t)(own_vol = n); later(1, 0x26, &v, 1); }
	else return 0;
	return 1;
}
/* Random keys and faults. Afterwards everything works again, and so must the player. */
#include "bt.h"
static int heard_by(const char *name) { return bt_state == BT_CONNECTED && !strncmp(bt_devs[bt_cur].name, name, strlen(name)); }
static void stress(void)
{
	static char s[24];
	static const uint8_t codes[] = { 0x44, 0x45, 0x46, 0x4b, 0x4c, 0x99 };
	static uint32_t healed;
	int k = rand() % 100;
	wait_until = clock_ms() + 60 + (uint32_t)(rand() % 8 ? rand() % 400 : rand() % 9000);
	stress_n++;
	if (healed) {
		if (bt_state == BT_CONNECTED && linked) { printf("stress: %d actions survived, connected again after %u ms\n", stress_n, clock_ms() - healed); stress_end = 0; wait_until = clock_ms() + 60; }
		else if (clock_ms() - healed > 15000) fail("no connection after the faults ended");
		return;
	}
	if ((int32_t)(clock_ms() - stress_end) >= 0 && !spent_on) { /* the player does not switch Bluetooth on or off in a transfer */
		away = mute = loss = noise = 0;
		bt_mark = bt_sum(A1); known[0] = 1;
		if (bt_state != BT_OFF && bt_state != BT_ERROR) bt_power(0);
		bt_power(1);
		healed = clock_ms();
		return;
	}
	if (k < 62) { /* nothing that would switch off and end the run */
		static const uint8_t keys[] = { 1, 2, 3, 4, 5, 6, 6, 6, 8, 9, 5 };
		unsigned key = keys[rand() % sizeof keys];
		if (getenv("BTLOG")) fprintf(stderr, "%u key %u on screen %u, bt %d away %d linked %d\n", clock_ms(), key, tele[6], bt_state, bt_away, linked);
		if ((key == 6 || key == 1) && ((tele[6] == 0 && tele[7] == 6) || ((tele[6] == 6 || tele[6] == 8) && tele[7] == 2) || (tele[6] == 9 && tele[7] == 1))) return; /* power off, sleep timer, leaving */
		press(key);
		return;
	}
	if (k < 72) { sim_bt_key(codes[rand() % sizeof codes]); return; }
	if (k < 80) strcpy(s, "drop");
	else if (k < 84) sprintf(s, "away:%d", rand() % 2);
	else if (k < 88) strcpy(s, "call");
	else if (k < 90) strcpy(s, "reset");
	else if (k < 92) sprintf(s, "mute:%d", rand() % 3 == 0);
	else if (k < 95) sprintf(s, "loss:%d", rand() % 2 * (rand() % 60));
	else if (k < 98) sprintf(s, "noise:%d", rand() % 2 * (rand() % 60));
	else sprintf(s, "vol:%d", rand() % 256);
	if (getenv("BTLOG")) fprintf(stderr, "%u bt%s\n", clock_ms(), s);
	sim_bt(s);
}

struct { uint8_t b[8 + 128 * 160 + BOOT_NEAR * BOOT_COLOURS * 2]; } art_boot __attribute__((aligned(4)));
uint16_t boot_colour[9 - BOOT_NEAR][BOOT_COLOURS];
struct { uint8_t b[8 + 9 * 32 + 16 + 64 * 160 + 9 * 22 + 2]; } art_wall __attribute__((aligned(4)));
/* SIGNS=1: signs have a colour that the light never has, for tests that look for the light */
__attribute__((constructor)) static void odd_signs(void) { for (int i = 0; i < NTHEMES && getenv("SIGNS"); i++) themes[i].accent = 0xf81f; }
__attribute__((constructor)) static void load_art(void)
{
	if (getenv("NOART")) return;
	FILE *a = fopen(ARTDIR "/boot.art", "rb"), *b = fopen(ARTDIR "/wallpaper.art", "rb"), *c = fopen(ARTDIR "/boot.pal", "rb");
	if (a) { if (fread(&art_boot, 1, sizeof art_boot, a) != sizeof art_boot) abort(); fclose(a); }
	if (b) { if (fread(&art_wall, 1, sizeof art_wall, b) != sizeof art_wall) abort(); fclose(b); }
	if (!c || fread(boot_colour, 1, sizeof boot_colour, c) != sizeof boot_colour) abort();
	fclose(c);
}

/* A program is read anew each time it is opened (app.c): its variables are as they were linked. The wallpaper and Music's
 * memory are gone meanwhile; whoever looks at them, or at a program that is not there, is stopped here. The same goes for the parts
 * that make covers. */
extern const struct app app_photos, app_videos, app_books, app_recorder, app_clock, app_tone, app_library, app_files, app_steps, app_radio, app_fileask, app_filejob, app_card, app_mic, app_usb;
#define VARS(n) extern char __start_vars##n[] __attribute__((weak)), __stop_vars##n[] __attribute__((weak));
VARS(0) VARS(1) VARS(2) VARS(3) VARS(4) VARS(5) VARS(6) VARS(7) VARS(8) VARS(9) VARS(10) VARS(11) VARS(12) VARS(13) VARS(14)
VARS(_covers) VARS(_find) VARS(_jpeg) VARS(_more) VARS(_keep) VARS(_png) VARS(_book) VARS(_film)
extern char __start_lists[], __stop_lists[], __start_lists_end[], __stop_lists_end[], __start_brief[], __stop_brief[];
#define SHADOW(p) ((char *)(((uintptr_t)(p) >> 3) + 0x7fff8000)) /* the sanitizer's notes: what may be touched */
enum { COVERS_SHARE = PROGRAMS, A_COVER, ON_SHOW = A_COVER + COVER_PARTS, COVERS, BRIEFLY, AREAS };
#define AREA(of) { __start_##of, __stop_##of, 0, 0 }
static struct { char *from, *to, *content, *shadow; } area[] = {
	AREA(vars0), AREA(vars1), AREA(vars2), AREA(vars3), AREA(vars4), AREA(vars5), AREA(vars6), AREA(vars7),
	AREA(vars8), AREA(vars9), AREA(vars10), AREA(vars11), AREA(vars12), AREA(vars13), AREA(vars14), AREA(vars_covers),
	AREA(vars_find), AREA(vars_jpeg), AREA(vars_more), AREA(vars_keep), AREA(vars_png), AREA(vars_book), AREA(vars_film), AREA(lists), AREA(lists_end), AREA(brief) };
_Static_assert(sizeof(area) / sizeof(*area) == AREAS, "a program or a part for covers is missing here");
static char wall[sizeof(art_wall)];

__attribute__((no_sanitize("address", "undefined"))) static void raw(volatile char *to, const volatile char *from, size_t n)
{
	while (n--) *to++ = *from++;
}
__attribute__((no_sanitize("address", "undefined"))) static void rubbish(volatile char *to, size_t n)
{
	while (n--) *to++ = (char)(0xa5 + n);
}
static size_t area_size(int i) { return (size_t)(area[i].to - area[i].from + 7) & ~7u; }

static void area_is(int i, int there)
{
	if (there) raw(SHADOW(area[i].from), area[i].shadow, area_size(i) / 8);
	else __asan_poison_memory_region(area[i].from, area_size(i));
}

static void areas(void)
{
	if (area[0].content) return;
	memcpy(wall, &art_wall, sizeof(wall));
	for (int i = 0; i < AREAS; i++) {
		size_t n = area_size(i);
		if ((uintptr_t)area[i].from & 7) abort();
		raw(area[i].content = malloc(n + 1), area[i].from, n);
		raw(area[i].shadow = malloc(n / 8 + 1), SHADOW(area[i].from), n / 8);
	}
	for (int i = 0; i < ON_SHOW; i++) area_is(i, 0);
}

static int cover_in; /* this part for covers is where the wallpaper was */

static void wall_read(uint32_t sector, uint32_t count, void *buf)
{
	sim_must((cover_in || (app && app_under)) && sector + count <= (sizeof(wall) + 511) / 512, "the wallpaper is read where it is not");
	a_page();
	for (uint32_t i = 0; i < count * 512; i++) ((char *)buf)[i] = sector * 512 + i < sizeof(wall) ? wall[sector * 512 + i] : 0;
}

/* A program under Now playing (app.h): its code is gone, nobody may touch its variables, and those that are BRIEF will not be what they
 * were. Of the covers only that of a song has room there: the last of the four. */
static void goes_under(int i, int hides)
{
	struct block *own = &cover_blocks[(CSLOTS - 1) * SMALL_BLOCKS];
	area_is(i, !hides);
	area_is(BRIEFLY, !hides);
	area_is(COVERS, hides);
	rubbish(hides ? (char *)own : area[BRIEFLY].from, hides ? SMALL_BYTES : area_size(BRIEFLY));
	if (hides) __asan_poison_memory_region(cover_blocks, (size_t)((char *)own - (char *)cover_blocks));
}

const struct app *sim_program(int which, int keep)
{
	static const struct app *const apps[PROGRAMS + 1] = { [APP_LIBRARY] = &app_library, [APP_PHOTOS] = &app_photos, [APP_VIDEOS] = &app_videos, [APP_BOOKS] = &app_books,
		[APP_RECORDER] = &app_recorder, [APP_CLOCK] = &app_clock, [APP_TONE] = &app_tone, [APP_FILES] = &app_files, [APP_STEPS] = &app_steps, [APP_RADIO] = &app_radio,
		[APP_FILEASK] = &app_fileask, [APP_FILEJOB] = &app_filejob, [APP_CARD] = &app_card, [APP_MIC] = &app_mic, [APP_USB] = &app_usb };
	static int in, hidden;
	areas();
	if (which < 0 && keep) { /* only the wallpaper */
		sim_cover(0);
		if (app_under && !hidden) goes_under(in, hidden = 1);
		return 0;
	}
	read_part();
	if (which >= 0 && getenv("NOPROGRAM") && (atoi(getenv("NOPROGRAM")) < 10 || atoi(getenv("NOPROGRAM")) == which + 10)) which = PROGRAMS;
	cover_in = hidden = 0;
	if (which < 0) memcpy(&art_wall, wall, sizeof(wall));
	else memset(&art_wall, 0x5a, sizeof(art_wall));
	if (keep) {
		sim_must(which == in || which == PROGRAMS, "another program comes back than the one that was there");
		goes_under(in, 0);
		return apps[which];
	}
	if (which >= 0) sim_opened = clock_ms(), in = which;
	for (int i = 0; i < AREAS; i++) {
		int own = i == which || (i == BRIEFLY && (which == APP_LIBRARY || which == APP_FILES));
		area_is(i, own || (which < 0 && (i == ON_SHOW || i == COVERS)));
		if (own) raw(area[i].from, area[i].content, area_size(i));
	}
	return which < 0 ? 0 : apps[which];
}

/* A part for covers finds in its own variables whatever was there before; those that they share stay from one to the next. 0 = the
 * wallpaper is back. */
const struct cover_part *sim_cover(int which)
{
	static const struct cover_part *const parts[COVER_PARTS + 1] = { 0, &cover_find, &cover_jpeg, &cover_more, &cover_keep, &cover_png, &cover_book, &cover_film };
	areas();
	sim_must(!app, "a part for covers over a program");
	read_part();
	if (which && getenv("NOPROGRAM")) return 0;
	for (int i = COVERS_SHARE; i < ON_SHOW; i++) {
		int there = which && (i == COVERS_SHARE || i == A_COVER + which - 1);
		if (there && (i > COVERS_SHARE || !cover_in)) rubbish(area[i].from, area_size(i));
		area_is(i, there);
	}
	cover_in = which;
	if (!which) memcpy(&art_wall, wall, sizeof(wall));
	else memset(&art_wall, 0x5a, sizeof(art_wall));
	return parts[which];
}
