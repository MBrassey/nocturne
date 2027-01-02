/* PC simulator: the real UI, player, FatFs and key code on a fake panel, card image and clock.
 *   sim IMAGE "key,key,wait:MS,shot:FILE.ppm,..."     sim IMAGE put HOSTFILE /card/path ...     sim IMAGE ls     sim IMAGE get /card/path
 *   sim IMAGE lists|lyrics FOLDER ...     only the readers (texts.c)
 *   sim IMAGE mend     only what the start of the storages does when Files was cut short there (filejob.c)
 *   sim IMAGE name /PATH NEW   only what Files does once a new name was typed (namejob.c)
 * film:NAME:MS:N = N pictures of the display from now on, one every MS, NAME000.ppm and so on, while the steps go on.
 * Stress: rand:N = N random keys and card events (SEED=n; CARD=0: keys only; KEYS=1,2: only these;
 * EVENTS=1: also Bluetooth, battery, USB power, held buttons and, if there is one, the computer, 2: and the radio's chip; switching off starts it again), cardout, cardin,
 * cardstuck = one that answers but never gets ready, knock:MS = it loses its contact for so long, whatever the player does meanwhile,
 * jolt:MS = the same just when somebody looks the next time whether it is there,
 * card:IMAGE = quickly exchanged for another,
 * card:IMAGE#x = the same one again, but changed on a computer (what follows a # is not part of its serial number),
 * swap:N=IMAGE = exchanged for another at the Nth write from now on, pull:N = pulled out at the Nth write,
 * fake:N = after so many sectors the card begins anew, whatever size it says it has, lost:N = what is written from that sector on is lost,
 *   but with KEEP=N the last N sectors that were written are still in its memory; HIDE=1: that its sector 0 comes again cannot be seen
 * without a word, readonly:1 = the card refuses every write (2: and says so when it is started),
 * badsector:N = sector N of the card cannot be read any more (0 = it can again),
 * gone:N = page N of the built-in storage (32 sectors) cannot be read any more, until it is written as a whole, or all the rest of it is there twice,
 * err:N = every Nth card transfer fails (0 = none), once:N = only the Nth from now on (it says so at the end if there were not so many), once:N:M = and those right behind it, M in all, badwrite:N = the Nth that writes, decode:N = from now on a piece of the song takes so many us (DECODE), cmd:HEX = command over USB (50a1 = endurance test),
 * ladder:N = reading of the button wire (837 none, 40 Next held, 560 Back held), ladder:N:MS@LATER = that for so long, so long from now, tap:MS = Back pressed for 0.12 s, so long from now, whatever
 * the player is doing then, playflag:MS = Play down for so long (hold, long = what keys.c makes of that), playflag:MS@LATER = so long from now. UPTIME=MS starts the clock there. until:WHAT waits for what expect: checks, unless:WHAT leaves out the next step if it is so.
 * texts = lists what was written on the screen since the last key, or since "forget". where = the number of the screen (shell/ways.c), and whether something is recorded.
 * WATCH=1 tells before each button, at the step "here" and at the end what its user has before them: the screen, what lies in the light, what else can be read, and how everything is set.
 * LIFE=1 (life_test.py): whatever has ended it, switching off, a restart, or another system, it starts again some time later, and the script goes on.
 * rest:N there says how many seconds later. It tells each program that comes, and WATCH=1 then also which one is there, whether a song plays or an
 * alarm rings, and what the settings are as soon as they have been read.
 * until:around = what is around the song that plays is known: its number, those before and behind it, its lyrics.
 * expect:app=N = that program is open, by its number in app.h (expect:screen= says only that there is one).
 * expect:loudest<N = since "forget" no sound was given a higher volume than that (0 to 255), not even for a thousandth of a second. expect:loud<N = nor is it higher now.
 * expect:hush<N, expect:lit<N = it is silent now, there is light now, and the last sound was heard, the light went on, less than N ms after the last key was pressed.
 * expect:slowest<N = after each key, or after each since "forget", something was written in less than N ms.
 * expect:prompt<N = the same for anything that is drawn, and counted from when the button was pressed, whatever the player was doing then. PROMPT=1 tells these times.
 * expect:waves=N = so often have rings of light begun to run over the page since "forget" (shell/ripple.c).
 * expect:stare<N = since "forget" the player never worked for N ms or longer without looking at the buttons and without a change on the display: whoever holds it
 * then takes it for dead. took:NAME = says how long ago the last key was pressed. STARE=1 tells for each key how long it worked in a row at most, and how long of that nothing changed.
 * The clock runs through drawing, decoding and card work at about the player's speed: DRAW, DECODE, SECTOR and WRITE
 * (microseconds for a strip, a piece of sound, a card command, a sector written), STRETCH (for a piece at another speed) and BOOKS (for an Ogg song that is opened) make it slower, SECTORS (60) = each sector of a card command, WORK=N = the work of a program
 * takes N percent of its time; STALL=MS = a write
 * takes so much longer now and then, when that was three seconds ago; EACH=N = each does by N microseconds, however short it is. MIC=1 = the microphone hears a number that rises with every sample, MIC=2 = somebody
 * who speaks, MIC=3 = beside a fan. QUALITY=N = how it is recorded, and where (REC_GOOD and so on in settings.h). HEARD=FILE = what the encoder got and made (enc_add() below), ENCODE=N = the microseconds it takes for 576 samples. gaps:N = stop if the
 * sound ran out more than N times, gaps:new = that counts from now on, looks:N = if nobody asked for what the microphone has for longer than N ms, or it had to wait for a new buffer for more than 45 of the 64 ms that there are, deaf = that stops to deliver anything, nomic:1 = it cannot be opened (0: again), copies:N = if the built-in storage copied more than N blocks during recordings; shut = from now on
 * that takes nothing more, shut:3 = and cannot be read either, shut:-6 = and no new start helps. fm:gone / fm:back = the radio's chip stops answering, fm:dip = it forgets everything, fm:text = the
 * stations send another text, fm:fading = they come and go, fm:34 = the one that plays is so strong, and there is no other, fm:city, america, japan, far, home = other stations; RAMP=1 = its sound is a number
 * that rises and falls slowly; BTSTEPS=N = the headphones' own volume knows so few steps, 0: they do as they like; sent:Y = says how often row Y
 * was sent to the screen; NOVOL=1 = a player without volume buttons; WAYS=1 = the first list tells which buttons lead up and down, as on
 * the player: otherwise it does not, as that hides its title; ladder:700 = headphones in, which are its antenna. PCM=FILE takes down all that is played, EAR=FILE all that is heard, with the silence between, SONGS=1 lists the titles, and with which sample of it each song begins (heard = how many there are by now), SEEN=a|b|c tells when one of these words is written on the display after another one of them, WLOG=FILE takes
 * down every sector written (number, contents), BOTHLOG=FILE those of both storages (0x80000000 + number: of the built-in one). OVER=FILE: what is written to the
 * card goes only into this file, in the same form, and what is in there already is on the card: so many can use one large image at a time,
 * FAR=N: what is in the image lies behind N sectors of the card, as on one of 2 TB with 2400000000. All numbers that a test gives or gets are
 * those in the image,
 * BLITLOG=FILE every piece of picture that a film sends to the display, and the sound at that moment (blitlog()). SYSTEM=image = the
 * system's own part of the storage, with the font file for the
 * letters that are not ours (glyphs.c); each read of it takes SYSREAD microseconds, as those of a program or a decoder do. sys:N = every
 * Nth of them fails (1 all, 0 none), reads:N = stop if there were more than N since the last such step. still:N = stop if a storage was
 * used within the last N ms. NOPROGRAM=1 = no program can be
 * read, 10 + a number (app.h): only that one. NOPART=1 = nothing that goes to the decoder's place; RADIO, MP3 ... = only what has this name
 * (tools/image.py). set:NOPART=RADIO = from now on; set:NOPART= = no longer. BTNAMES=a|b|c = what the Bluetooth devices are called. GAPLOG=1 tells what the time before each gap went to, and where the program was, and how long it was silent before the sound began again; GAPLOG=2 also what the time between two songs went to. KEPT=FILE holds the clock's four free registers while it is switched off.
 * away:N = stop if the player had to wait more than N ms for its turn since the last such step (what is queued lasts for 100): a gap comes from
 * this when a song ends at that moment. With AWAY=N, GAPLOG tells of these, too.
 * until:done = waits until the program that is open has nothing more to do (Library), or has ended. LIBDUMP=FILE takes down what it has found, when it closes, LISTS=1 prints its lists as they
 * are shown. until:seen = waits until it is to be seen where the last button has led (Library). LIBSPOIL=N: one time in N what its file says is not what was written, although the sums are right.
 * until:whole = waits until no picture is half drawn: for shot:FILE of something that moves.
 * pieces = each piece of the page that is there, drawn alone, is what it is in the whole: left and right of every column, above and below every row, and 300 boxes of any size.
 * until:covers = waits until all tiles in sight have the cover they will have, and says how long that took, and what for.
 * CLOCK="2026-12-31 23:59:50" sets the clock, with " 07:00 5" behind it also the alarm and its CLOCK_BITS (alarm.h); clock:... does the
 * same later on. off:S = the player has just switched itself off: it starts again after S seconds by Play, or before that by its
 * alarm, and the script goes on; off:empty = by Play, and the battery was so empty meanwhile that the clock forgot everything.
 * cut:N = in the middle of the Nth write from now on, to the card or to the built-in storage, it restarts as with reset; 0 = not any more.
 * second:N = waits until the clock shows N seconds: alarms ring when a minute begins.
 * reset = it restarts at once, as after a fault or with Back held for long, and the script goes on. anew = the system itself restarts
 * the player while it starts, and the script goes on after that.
 * NOWAKE=1 = the alarm cannot switch it on, as with a battery that is nearly empty. WOKEN=N = what switched it on (power.c).
 * usb:1 = the cable is in, usb:0 = out, bus=1: the USB controller is on; pc:in = with a computer at the other end (PC=1: whenever it is in), which reads the player's state
 * ASK times a second; pc:next, pc:play and so on = the computer presses that button, pc:go = it wants the player in USB recovery, pc:now = at once.
 * pc:show = it wants its drives, pc:done = they may go again; expect:wish=N: what has become of that (USB_* in usbdev.h).
 * When the player shows its storages as drives, the computer uses them: pcdisk.c says what it can be told. until:pc=0 waits until it is done with that,
 * expect:drives=N: so many of them have something in them. expect:secs>N: the song that plays is further than that.
 * SIGNLESS=1 = the clock gives no sign that the alarm has come, YEAR4=1 = its year has four digits.
 * The languages come from SYSTEM=image, too (lang.c). In every language the simulator stops at a text of our own that is too wide for its place,
 * and at texts drawn over each other or over the edge of the screen. TEXTS=FILE takes down all of our own that were looked up: "+" or, without a
 * translation, "-", the narrowest place for each of the two fonts (0 = none known), and the English text; and instead of stopping it goes on
 * after a line "TEXT ..." for each that does not fit.
 * WILD=1 = a file has numbers that cannot be: what is on show of them may leave its place and the display, which is a fault otherwise.
 * WALK=1 = there is a motion sensor, lying still; WALK=FILE = it feels this, 62.5 times a second three numbers of 16 bits, 4096 = 1 g, and
 * lies still then. walk:N = from now on somebody walks with it, N steps a minute (0: stands still). walk:gone = it stops answering, also
 * after a restart, until walk:back; walk:held = its data wire stays down, walk:dip = it forgets what it was told. hold:30 = it stands upright, turned
 * by 30 degrees to the right, hold:flat = it lies on its back; shake:MS = and is shaken for so long. steps = says what has been counted, and
 * how often the sensor was asked since then, steps>N and steps<N are things to expect. A restart keeps the counter's memory, being switched
 * off spoils it. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <signal.h>
#include <unwind.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <unistd.h>
#include "gfx.h"
#include "app.h"
#include "recorder.h"
#include "tapes.h"
#include "mp3enc.h"
#include "quiet.h"
#include "voice.h"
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
#include "settings.h"
#include "radio.h"
#include "trial.h"
#include "nand.h"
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
#include "letterfile.h"
#include "pc.h"
#include "files.h"
#include "update.h"
#include "limit.h"
#include "load.h"
const struct app *sim_program(int which, int keep);
const struct cover_part *sim_cover(int which);
#include "steps.h"
#include "tilt.h"
#include "kept.h"
#include "wires.h"
#include "settings.h"
#include "guard.h"
/* What must never be says where it was: an end without a word is not to be told from a simulator that somebody has stopped */
#define abort() (fprintf(stderr, "%s, line %d: that must not be\n", __func__, __LINE__), (abort)())
static uint16_t fb[LCD_H][LCD_W];
static unsigned sent[LCD_H]; /* how often each row was */
static uint64_t now_us;
static char *script;
static FILE *img;
static uint32_t front; /* FAR */
static char *img_name;
static uint32_t wait_until;
int sim_waits; /* 1, until:done: for a program that has work to do; 2, until:seen: until it has drawn its page */
static uint32_t wants_pieces; /* pieces: asked for then, and done as soon as nothing else is being drawn */
static uint32_t pieces_seen;  /* so many, all of a page's at one moment */
int sim_covers; /* until:covers, as long as there is something to look for (covers.c) */
static uint32_t covers_t;
uint32_t sim_opened; /* when a program was opened */
struct record sim_record = { .magic = REC_MAGIC }, sim_last;
struct booted sim_booted;
uint32_t sim_starts[4];
struct trial sim_trial;
static uint32_t fake_at, lost_from = ~0u; /* cards that lie */
static uint32_t gone[32], gone_n; /* pages of the built-in storage that cannot be read */
static uint64_t knocked, silent_t, well_t; /* until then the card has lost its contact, 0 = no; since then it gives no answer; when it was there last */
static unsigned jolt; /* so many us it does so as soon as it is looked at, 0 = no */
static int pull_at, card_in = 1, read_only, err_every, err_once, err_row, bad_write, rand_n, started; /* started: the card, since it was put in */
static void knock(unsigned us) { card_in = started = jolt = 0; knocked = now_us + us; silent_t = 0; }
static uint32_t bad_sector;
static unsigned card_writes;
static void fail(const char *what);
static void goes(int back);
static void shot(const char *f);
static void pass(const char *what, unsigned us);
static int deaf, no_mic; /* the microphone delivers nothing any more; cannot be opened */
static uint64_t looked; /* when the recorder asked for what the microphone has.. */
static unsigned alone;  /* ..and the longest time between two of these, in microseconds */
static unsigned unready; /* ..and the longest that a buffer which was full was not there for new sound */
static unsigned cost(const char *name, unsigned us);
static unsigned at_speed(unsigned us);
static const char *all_name[6];
static int swap_at;
static char *swap_to;
uint8_t sd_locked;
uint32_t sd_sectors, sd_id, sd_retries, sd_errors, audio_underruns, audio_timeouts, audio_idle = 1000000;
/* BUILTIN=image: the built-in storage; its real driver is covered by tools/test_nand.py. NAND: microseconds for each reading (0);
 * NANDPAGE: and for each page that it touches (0). The driver loads those anew each time, for whatever part of them is wanted */
uint32_t nand_sectors;
static FILE *nand_img;
static uint64_t used_at; /* a storage, the last time */
uint8_t nand_writes;
static int nand_shut; /* what nand_closed() says. shut:N: from now on; SHUT=N, or shuts:N: from the next start on, and after each one */
enum { NOTED = 0x5a }; /* in a trial of the storage: what it has noted during the start. It is there until the trial itself begins */
void (*nand_progress)(uint32_t done, uint32_t all);
int nand_init(void) /* ORDER=N: a cut in the middle of copying has left so many pages to put in order */
{
	if (!nand_img && getenv("BUILTIN") && (nand_img = fopen(getenv("BUILTIN"), getenv("BUILTIN_WRITE") ? "r+b" : "rb")))
		fseeko(nand_img, 0, SEEK_END), nand_sectors = (uint32_t)(ftello(nand_img) / 512);
	if (nand_writes) memset(NAND_LOOK, NOTED, sizeof(*NAND_LOOK));
	if (getenv("SHUT")) nand_shut = atoi(getenv("SHUT"));
	for (uint32_t n = 0, all = getenv("ORDER") ? (uint32_t)atoi(getenv("ORDER")) : 0; n < all;) {
		delay(8);
		if (nand_progress) nand_progress(++n, all);
	}
	return getenv("CHANGED") ? atoi(getenv("CHANGED")) : !nand_img;
}
/* BUILTIN_WRITE=N: it can be written; the Nth time (0: never) it closes, as when nothing can be saved any more.
 * FLASHWRITE=N: that takes so many microseconds more, and meanwhile the stack has no room for a song's decoder.
 * DUE=MS: the first write (DUE_AT=S: after so many seconds) takes so much longer, unless nand_tidy() has come before it; nothing is decoded meanwhile.
 * NANDDUE=N, or later due:N: N parts of it have to be put in order, two seconds each, in advance or at the next writes. NANDLOG=FILE as WLOG */
static int nand_times, nand_neat, nand_dues = -1, no_room;
static int storing; /* its clock must not change now, and with it not the processor's speed */
static void spend(const char *what, unsigned us);
static void take_down(const char *file, FILE **o, uint32_t at, uint32_t n, const void *b);
static FILE *both;
int nand_writable(void) { return nand_img && getenv("BUILTIN_WRITE") && !nand_shut; }
static void notes_there(void)
{
	for (uint32_t i = 0; i < sizeof(*NAND_LOOK); i++)
		if (((uint8_t *)NAND_LOOK)[i] != NOTED) fail("what the trial has noted of the storage's start is gone");
}
void nand_try(int how)
{
	static int begun;
	if (how && begun) notes_there();
	begun |= !!how;
	nand_writes = getenv("BUILTIN_WRITE") ? 1 : (uint8_t)how; /* NAND_WRITES: a version that does */
}
void nand_tried(void) { }
uint32_t nand_chip(uint32_t zone) { (void)zone; return 0; }
void nand_strays(uint32_t *page, uint32_t until, uint32_t *found) { (void)page; (void)until; memset(found, 0, 8 * sizeof(*found)); }
void nand_look(uint32_t most) { (void)most; if (sim_trial.what & TRIAL_START) notes_there(); }
struct nand_job;
void nand_spare(const struct nand_job *jobs) { (void)jobs; }
int nand_closed(void) { return nand_shut > 1 ? 1 : nand_shut; }
int nand_ails(void) { return nand_closed(); }
void nand_aside(void) { }
/* PLACES=FILE: the places for new versions in front of the disk, as nandplace.h has them; PLACEFAILS=N: the Nth page is refused, and the storage closes.
 * UPDATE=SECTOR: that is the one that runs; INSTALLED, GIVENUP=NUMBER: what else the boot loader says; STARTS=NUMBER: and has noted down */
enum { PLACES_AT = 155648 };
int battery_weak(void);
static FILE *places_open(const char *how) { static FILE *f; return !f && getenv("PLACES") ? f = fopen(getenv("PLACES"), how) : f; }
uint32_t nand_places(void) { return places_open("r+b") && nand_writable() ? PLACES_AT : 0; }
int nand_place(uint32_t sector, uint32_t count, const void *buf)
{
	static int n;
	if (!nand_places() || battery_weak() || sector + count > UPDATE_OURS * UPDATE_STEP) return -1;
	if (++n == atoi(getenv("PLACEFAILS") ? getenv("PLACEFAILS") : "0")) nand_shut = 1;
	FILE *f = places_open("r+b");
	spend("flash", 3000);
	return nand_shut || fseeko(f, (off_t)sector * 512, SEEK_SET) || fwrite(buf, 512, count, f) != count || fflush(f) ? -1 : 0;
}
int nand_mapped(uint32_t sector, uint32_t count, void *buf, int part)
{
	FILE *f = places_open("r+b");
	(void)part;
	if (lcd_sends) fail("the storage is read while a picture is sent");
	spend("system", 1000);
	return !f || sector < PLACES_AT || fseeko(f, (off_t)(sector - PLACES_AT) * 512, SEEK_SET) || fread(buf, 512, count, f) != count ? -1 : 0;
}
void nand_leave(void) { }                                           /* what it is for: tools/test_store.py, `leaves` */
int (*nand_hurry)(void);
static int untidy(void)
{
	if (nand_dues < 0) nand_dues = (int)cost("NANDDUE", 0);
	return nand_dues > 0 || (nand_writable() && !nand_neat && cost("DUE", 0) && now_us >= cost("DUE_AT", 0) * 1000000ull);
}
static uint64_t back_at, longest; /* the player went on to other things; the longest time until it was back, since the last away:N */
static int pumping; /* it is only waiting, and makes sound meanwhile: there is room for that, so audio.c does not ask the hook */
static int sys_every, stuck; /* stuck: the card */
uint8_t lcd_sends;
static unsigned sys_reads;
static unsigned long blits, queued;
static int bl = -1;
static unsigned gaps;
static int cut_at; /* cut:N */
static void cuts(void);
static unsigned cost(const char *name, unsigned us) { const char *e = getenv(name); return e ? (unsigned)atoi(e) : us; }
int sim_large(void) { return (int)cost("LARGE", 2000); } /* from more than N songs on Find music has its tables on the card */
int sim_old_notes(void) { return (int)cost("OLD_NOTES", 1 << 20); } /* and so much it keeps there of songs that are gone: bytes / 4 */
/* what the last tenths of a second went to */
static struct { const char *what; uint64_t t; unsigned us; } went[256];
static unsigned nwent;
static struct { const char *what; uint64_t us; unsigned n; } spent[20]; /* since the last until:covers */
/* CPU=N: going through folders and comparing names takes time, too, N ns from one jump of the program to the next (TURNS in the Makefile
 * says in which files). Without it only the storages take time, drawing and decoding. */
static unsigned long jumps;
__attribute__((no_sanitize_coverage, no_sanitize("address", "undefined"))) void __sanitizer_cov_trace_pc(void) { jumps++; }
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
void __sanitizer_symbolize_pc(void *pc, const char *how, char *to, size_t room);
void __asan_poison_memory_region(void const volatile *p, size_t n);
static unsigned at_speed(unsigned us);
static void thought(void)
{
	static int each = -1;
	static unsigned long rest;
	if (each < 0) each = (int)cost("CPU", 0);
	rest += jumps * (unsigned long)each;
	jumps = 0;
	if (rest < 20000) return;
	unsigned us = (unsigned)(rest / 1000);
	rest = 0;
	pass("thinking", at_speed(us));
}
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
static void change_of_songs(void) { if (atoi(getenv("GAPLOG")) > 1) went_to("the next song", 300); }
static const char *spent_on; /* the wait that is going on */
/* A wait, for the card or a delay: decoding from wdt_feed() goes on meanwhile and does not add to it. */
static void spend(const char *what, unsigned us)
{
	thought();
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
static int ripe(uint32_t pages, int free) /* the log to be ended before it is in the way; -1 = none */
{
	int oldest = 0;
	for (int i = 0; i < 14; i++) {
		if (!log_of[i].block) { free--; continue; }
		if (log_of[i].wild && log_of[i].pages >= pages) return i;
		if (!log_of[oldest].block || log_of[i].used < log_of[oldest].used) oldest = i;
	}
	return free > 0 ? oldest : -1;
}
int nand_due(void) { return untidy() || (nand_writable() && ripe(451, 3) >= 0); }
static int neaten(void) /* 1 = there may be more */
{
	if (untidy() && nand_dues > 0) { nand_dues--; spend("storage", 2000000); return 1; }
	if (untidy()) pass("storage", cost("DUE", 0) * 1000), nand_neat = 1;
	return 0;
}
/* The image of a storage is a file that grows. If the computer has no room for that, the player's storage has not failed: this says so. */
static void into_image(FILE *o, uint32_t at, uint32_t n, const void *b)
{
	if (fseeko(o, (off_t)at * 512, SEEK_SET) || fwrite(b, 512, n, o) != n || fflush(o)) fail("the computer has no room for the image of a storage");
}
/* gone:N: nothing of that page is left. What the driver does about it (nand.c): a sector's twin is as good as itself; if something in such a page is saved, the rest of it
 * comes from there, or nothing is saved */
static int is_gone(uint32_t page) { for (uint32_t i = 0; i < gone_n; i++) if (gone[i] == page) return 1; return 0; }
static void own_page_goes(uint32_t page)
{
	uint8_t rubbish[PAGE * 512];
	for (unsigned i = 0; i < sizeof(rubbish); i++) rubbish[i] = (uint8_t)(i * 2654435769u >> 24);
	if (getenv("BUILTIN_WRITE")) into_image(nand_img, page * PAGE, PAGE, rubbish);
	if (gone_n == 32) fail("too many pages are gone");
	gone[gone_n++] = page;
}
static int own_get(uint32_t at, uint32_t n, uint8_t *to)
{
	for (uint32_t end = at + n; at < end; at++, to += 512) {
		uint32_t is = is_gone(at / PAGE) ? disk_twin(at) : at;
		if ((!is && at >= PAGE) || is_gone(is / PAGE) || fseeko(nand_img, (off_t)is * 512, SEEK_SET) || fread(to, 512, 1, nand_img) != 1) return -1;
	}
	return 0;
}
static int own_heals(uint32_t lba, uint32_t count) /* before something is written there */
{
	static uint8_t page[PAGE * 512];
	for (uint32_t i = 0; i < gone_n; i++) {
		uint32_t at = gone[i] * PAGE, from = lba > at ? lba - at : 0, to = lba + count < at + PAGE ? lba + count - at : PAGE;
		if (lba >= at + PAGE || lba + count <= at) continue;
		if (own_get(at, from, page) || own_get(at + to, PAGE - to, page + to * 512)) return 0;
		into_image(nand_img, at, from, page);
		into_image(nand_img, at + to, PAGE - to, page + to * 512);
		gone[i--] = gone[--gone_n];
	}
	return 1;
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
	if (!nand_writable() || !own_heals(lba, count)) return storing = 0, -1;
	if (cut_at && !--cut_at) { /* each page is there or is not: nand.c */
		uint32_t half = (lba + count / 2) / PAGE * PAGE;
		if (half > lba) into_image(nand_img, lba, half - lba, buf);
		cuts();
	}
	no_room = 1;
	into_image(nand_img, lba, count, buf);
	for (uint32_t page = lba / PAGE; page <= (lba + count - 1) / PAGE; page++) {
		log_page(page);
		for (int part = 0; part < 4; part++) pass("built-in write", cost("NANDWRITE", 3000)), wdt_feed();
	}
	no_room = 0;
	return storing = 0;
}
static int tidy(int for_long)
{
	if (neaten()) return 1;
	int log = ripe(for_long ? 112 : 336, 6);
	if (log < 0) return 0;
	tidying = 1;
	log_ends(log);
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
/* HOLE=N+M, NANDHOLE=N+M: nobody can read the M sectors from N on, of the card or of the built-in storage. There may be more, with a space in between */
static int unreadable(const char *which, uint32_t at, uint32_t count)
{
	uint32_t from, many;
	int is;
	for (const char *s = getenv(which); s && sscanf(s, "%u+%u%n", &from, &many, &is) == 2; s += is)
		if (at < from + many && from < at + count) return 1;
	return 0;
}
int nand_read(uint32_t lba, uint32_t count, void *buf)
{
	if (lcd_sends) fail("the storage is read while a picture is sent");
	storing = 1;
	used_at = now_us;
	spend("built-in read", cost("NAND", 0) + ((lba + count - 1) / PAGE - lba / PAGE + 1) * cost("NANDPAGE", 0));
	storing = 0;
	if (lba >= nand_sectors || count > nand_sectors - lba || nand_shut > 1 || unreadable("NANDHOLE", lba, count) || own_get(lba, count, buf)) return -1;
	for (uint32_t s = lent_next - lent_held; s != lent_next; s++)
		if (s - lba < count) memcpy((uint8_t *)buf + (s - lba) * 512, lent + s % PAGE * 512, 512);
	return 0;
}

/* A page of the system. A song reads on before it. What takes long is read again with other levels, up to 12 ms each time, and before that
 * the sound has its turn (nand.c). */
static void page_read(void)
{
	for (unsigned left = cost("SYSREAD", 1000), us; left; left -= us) {
		pass("system", us = left < 12000 ? left : 12000);
		audio_pump();
	}
}

static void a_page(void)
{
	player_fill();
	page_read();
}

uint32_t load_wall;
void load_begins(void) {}
static void wall_read(uint32_t sector, uint32_t count, void *buf);
int load_sectors(uint32_t sector, uint32_t count, void *buf) /* the wallpaper is always there */
{
	if (lcd_sends) fail("the storage is read while a picture is sent");
	wall_read(sector - load_wall, count, buf);
	return 0;
}
int nand_system(uint32_t sector, uint32_t count, void *buf)
{
	static FILE *f;
	static int n;
	if (lcd_sends) fail("the storage is read while a picture is sent");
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
int sim_radio(void) { return radio_there && !memcmp(codec_place, radio_code, 64); } /* main.c asks with each turn of the loop */
static int encoder_there, filter_there, voices_there;
#define VOICES_PLACE 9216 /* clipapp.c */
/* What is read to where the storages read ahead: the code for the pictures between a short list and its sentence, or for the liquid. Each of its functions
 * has to find it there, so they come here with each call. The sentences for the short lists take the same way. */
enum { FIGURE = 0xf1, LIQUID = 0xe3, RARE = 0x57, WAVE = 0x2d };
static uint8_t figure_code(uint32_t i) { return (uint8_t)(FIGURE ^ i ^ i >> 8); }
/* Is it still there, as load() has written it? That is asked thousands of times while a globe turns. So what is right is made once for each, and compared in one go */
static int untouched(const void *at, uint32_t n, int mark)
{
	static uint8_t right[256][DISK_LENT], made[256];
	for (uint32_t i = 0; !made[mark] && i < DISK_LENT; i++) right[mark][i] = figure_code(i) ^ mark;
	made[mark] = 1;
	return !memcmp(at, right[mark], n);
}
static void lent_to(int whose)
{
	if (!untouched(disk_ahead, DISK_LENT, FIGURE ^ whose)) fail("something was read over the code that runs");
}
/* What takes a storage into use, and what makes or deletes files and folders. FatFs is at work, so no song reads on; and as long as it needs that, it has to stay: window.c
 * comes here with each sector, and when it is through with it */
static uint8_t *rare_place;
void rare_stays(void)
{
	if (!untouched(rare_place, RARE_BYTES, RARE)) fail("something came over what FatFs has just brought for itself");
}
int load_rare(void *to)
{
	const char *no = getenv("NOPART");
	if ((uint8_t *)to != (uint8_t *)disk_ahead + DISK_LENT - RARE_BYTES) abort();
	if (lcd_sends) fail("the storage is read while a picture is sent");
	page_read();
	rare_place = to;
	for (uint32_t i = 0; i < RARE_BYTES; i++) rare_place[i] = figure_code(i) ^ RARE;
	return !no || strcmp(no, "RARE");
}
/* The rings of light from a socket, for the same place. Each of their functions has to find it there, and to leave it so: none may call what reads a storage */
static void rings_lie(void)
{
	if (!untouched((uint8_t *)disk_ahead + DISK_LENT - RARE_BYTES, RARE_BYTES, WAVE)) fail("something came over the rings of light");
}
/* What comes to where pictures are made: what reads a folder, what reads and writes the settings, what sets the clock, what puts a storage in order after a
 * computer was cut off. The fourth letter of its name tells one from another */
static void tell(const char *key);
void sim_strip(const char *name)
{
	if (!strcmp(name, "NOCKEEPSCOD") && getenv("LIFE")) tell("read"); /* until then the player has the settings of a new one */
	for (uint32_t i = 0; i < sizeof(strip); i++) if (((uint8_t *)strip)[i] != (figure_code(i) ^ name[3])) fail("something came over what reads a folder, or the settings, or sets the clock, or puts a storage in order");
}
uint32_t load(const char *name, void *to, uint32_t room)
{
	const char *no = getenv("NOPART");
	int bad = no && !strncmp(name + 3, no, strlen(no));
	if (!strcmp(name, "NOCFIGURCOD") || !strcmp(name, "NOCCHARDCOD") || !strcmp(name, "NOCHELP TXT")) { /* see lent_to() */
		extern const uint8_t __start_help_part[], __stop_help_part[];
		if (to != disk_ahead || room != DISK_LENT) abort();
		read_part();
		for (uint32_t i = 0; i < room; i++) ((uint8_t *)to)[i] = figure_code(i) ^ (name[3] == 'C' ? FIGURE ^ LIQUID : 0);
		if (name[3] == 'H') memcpy(to, __start_help_part, (size_t)(__stop_help_part - __start_help_part));
		return bad ? 0 : room;
	}
	if (!strcmp(name, "NOCRIPPLCOD")) { /* see rings_lie() */
		if ((uint8_t *)to != (uint8_t *)disk_ahead + DISK_LENT - RARE_BYTES || room != RARE_BYTES) abort();
		read_part();
		for (uint32_t i = 0; i < room; i++) ((uint8_t *)to)[i] = figure_code(i) ^ WAVE;
		return bad ? 0 : room;
	}
	if (!strcmp(name, "NOCKEEPSCOD") || !strcmp(name, "NOCFOLDECOD") || !strcmp(name, "NOCCLOC0APP") || !strcmp(name, "NOCCOPY2APP")) { /* see sim_strip() */
		if (to != strip || room != sizeof(strip)) abort();
		read_part();
		for (uint32_t i = 0; i < room; i++) ((uint8_t *)to)[i] = figure_code(i) ^ name[3];
		return bad ? 0 : room;
	}
	if (!strcmp(name, "NOCMP3ENCOD")) { /* behind the radio */
		if (to != codec_place + RADIO_PLACE || room != ENCODER_PLACE) abort();
		read_part();
		memset(to, 0xa5, room);
		encoder_there = !bad;
		return bad ? 0 : room;
	}
	if (!strcmp(name, "NOCVOICECOD")) { /* in front of the sound of clipapp.c */
		if (to != shared_buf || room != VOICES_PLACE) abort();
		read_part();
		memset(to, 0xa7, room);
		voices_there = !bad;
		return bad ? 0 : room;
	}
	if (!strcmp(name, "NOCQUIETCOD")) { /* where the radio would be */
		if (to != codec_place || room != QUIET_PLACE) abort();
		read_part();
		memset(to, 0xa6, room);
		filter_there = !bad;
		return bad ? 0 : room;
	}
	if (!strncmp(name, "NOCBFNT", 7) || !strncmp(name, "NOCBCAP", 7)) {
		if (to != strip || room > sizeof(strip)) abort(); /* no storage writes to the variables of a program */
		read_part();
		return bad ? 0 : letter_file(name, to, room);
	}
	if (!strncmp(name, "NOCBCOV", 7) && name[7] != 'R') { /* behind what makes covers of books: a part of that (bookcover.c) */
		read_part();
		return !bad;
	}
	if (to != codec_place || room != (strcmp(name, "NOCLIGHTCOD") ? CODEC_PLACE : LIGHT_PLACE)) abort();
	bad |= no && *no == '1';
	read_part();
	encoder_there = filter_there = 0;
	memset(radio_code, 0x5a, sizeof(radio_code));
	memset(to, 0x5a, room);
	radio_there = !bad && !strcmp(name, "NOCRADIOCOD");
	return bad ? 0 : room;
}
/* The encoder of recordings. HEARD=FILE takes down what it gets and makes, for each time it begins in FILE0, FILE1..: four numbers of 16 bits for each piece, 576 samples of each
 * channel: the first and the last of the left one, the largest step in between, and the largest sum of both channels. With one channel the last two are how many at the end, and how
 * many from the first on, are one more than the one before. Or -1 four times for silence. In FILE0.mp3 are its bytes. */
static FILE *heard_log[3];
static void encoder_used(void)
{
	static unsigned n;
	if (!encoder_there) fail("the encoder is used, but not in memory");
	for (unsigned i = 0, all = n++ % 64 ? 16 : ENCODER_PLACE; i < all; i++) if (codec_place[RADIO_PLACE + i] != 0xa5) fail("something was written over the encoder");
}
static void looked_now(void);
/* The voices of clipapp.c. VOICE=N is the microseconds that they take for 256 samples at 96 MHz */
static void voices_used(void)
{
	if (!voices_there) fail("the voices are used, but not in memory");
	for (unsigned i = 0; i < VOICES_PLACE; i += 16) if (shared_buf[i] != 0xa7) fail("something was written over the voices");
}
void __real_voice_open(struct voice *v, uint32_t hz);
void __wrap_voice_open(struct voice *v, uint32_t hz)
{
	voices_used();
	__real_voice_open(v, hz);
}
void __real_voice_piece(struct voice *v, int16_t *pcm, int n);
void __wrap_voice_piece(struct voice *v, int16_t *pcm, int n)
{
	voices_used();
	now_us += at_speed((uint32_t)(v->which ? cost("VOICE", v->hz > 24000 ? 2500 : 4200) * n / 256 : 0)); /* by the cycles of the compiled code (docs/dev/voice.md) */
	__real_voice_piece(v, pcm, n);
}
/* The noise filter. HEARD=FILE takes down in FILE0.raw what the microphone has given to it, and in FILE0.all what the encoder gets then.
 * FILTER=N is the microseconds it takes for 256 samples at 96 MHz */
static FILE *raw_log;
static void filter_used(void)
{
	if (!filter_there) fail("the noise filter is used, but not in memory");
	for (unsigned i = 0; i < QUIET_PLACE; i += 16) if (codec_place[i] != 0xa6) fail("something was written over the noise filter");
}
void __real_quiet_open(struct quiet *q);
void __wrap_quiet_open(struct quiet *q)
{
	static int files;
	char name[600];
	filter_used();
	if (raw_log) fclose(raw_log);
	raw_log = 0;
	if (getenv("HEARD")) {
		snprintf(name, sizeof name, "%s%d.raw", getenv("HEARD"), files++);
		if (!(raw_log = fopen(name, "wb"))) fail(name);
	}
	__real_quiet_open(q);
}
void __real_quiet(struct quiet *q, int16_t *x);
void __wrap_quiet(struct quiet *q, int16_t *x)
{
	filter_used();
	looked_now();
	if (raw_log) fwrite(x, 2, QUIET_LINES, raw_log), fflush(raw_log);
	now_us += at_speed(cost("FILTER", 1600)); /* by the cycles of the compiled code (docs/dev/quiet.md) */
	__real_quiet(q, x);
}
int __real_enc_open(struct enc *e, int hz, int channels, int kbps);
int __wrap_enc_open(struct enc *e, int hz, int channels, int kbps)
{
	static int files;
	encoder_used();
	for (int i = 0; i < 3 && getenv("HEARD"); i++) {
		char name[600];
		snprintf(name, sizeof name, "%s%d%s", getenv("HEARD"), files, i == 2 ? ".all" : i ? ".mp3" : "");
		if (heard_log[i]) fclose(heard_log[i]);
		heard_log[i] = 0;
		if ((i < 2 || filter_there) && !(heard_log[i] = fopen(name, "wb"))) fail(name);
	}
	files++;
	return __real_enc_open(e, hz, channels, kbps);
}
static int encoded(struct enc *e, int n)
{
	if (heard_log[1]) fwrite(e->out, 1, (size_t)n, heard_log[1]), fflush(heard_log[1]);
	return n;
}
int __real_enc_add(struct enc *e, const int16_t *pcm);
int __wrap_enc_add(struct enc *e, const int16_t *pcm)
{
	int16_t is[4] = { -1, -1, -1, -1 };
	int ch = e->channels, step = 0, sum = 0, row = pcm != 0, tail = 0;
	encoder_used();
	for (int i = 0; i < ENC_LINES && pcm; i++) {
		int v = pcm[i * ch], d = i ? (int16_t)(v - pcm[(i - 1) * ch]) : 0, both = v + pcm[i * ch + ch - 1];
		step = abs(d) > step ? abs(d) : step;
		sum = abs(both) > sum ? abs(both) : sum;
		row += i && row == i && d == 1;
		tail = d == 1 ? tail + 1 : 1;
	}
	if (pcm) is[0] = pcm[0], is[1] = pcm[(ENC_LINES - 1) * ch], is[2] = (int16_t)(ch == 1 ? tail : step > 32767 ? 32767 : step), is[3] = (int16_t)(ch == 1 ? row : sum > 32767 ? 32767 : sum);
	if (heard_log[0]) fwrite(is, 2, 4, heard_log[0]), fflush(heard_log[0]);
	if (heard_log[2]) fwrite(pcm ? pcm : (const int16_t[ENC_LINES]){ 0 }, 2, ENC_LINES, heard_log[2]), fflush(heard_log[2]);
	now_us += at_speed(cost("ENCODE", ch == 2 ? 6700 : 4100)); /* by the cycles of the compiled code (docs/dev/mp3enc.md); also while a card writes */
	return encoded(e, __real_enc_add(e, pcm));
}
int __real_enc_rest(struct enc *e);
int __wrap_enc_rest(struct enc *e) { encoder_used(); return encoded(e, __real_enc_rest(e)); }
int __real_enc_info(const struct enc *e, uint8_t *to, uint32_t frames, uint32_t bytes);
int __wrap_enc_info(const struct enc *e, uint8_t *to, uint32_t frames, uint32_t bytes) { encoder_used(); return __real_enc_info(e, to, frames, bytes); }
/* Code that is not always there has a section of its own in the simulator, and is made so that each of its functions comes here first (Makefile). */
#define IN(part) ({ extern const char __start_##part[], __stop_##part[]; (const char *)f >= __start_##part && (const char *)f < __stop_##part; })
void __cyg_profile_func_enter(void *f, void *from)
{
	static unsigned n;
	(void)from;
	if (IN(at_figure)) lent_to(FIGURE);
	if (IN(at_liquid)) lent_to(LIQUID);
	if (IN(at_ripple)) rings_lie();
	if (!IN(at_radio)) return;
	if (!radio_there) fail("the radio is used, but not in memory");
	if (memcmp(codec_place, radio_code, n++ % 64 ? 16 : RADIO_PLACE)) fail("something was written over the radio");
}
void __cyg_profile_func_exit(void *f, void *from) { (void)from; if (IN(at_ripple)) rings_lie(); }

#define WOKEN 0xc0010028 /* what has switched the player on, and what would have since: here the alarm. Bit 30: USB power */
static uint64_t play_at, play_down; /* playflag:MS@LATER = the Play button itself is down for so long */
static uint64_t tap_at;    /* tap:MS */
static uint64_t wire_at, wire_up; /* ladder:N:MS@LATER */
static uint32_t wire_reads;
/* A button is told to the page on which it went down, or not at all: keys_anew() in keys.c. wire: 1 = that of Play, 0 = that of the others */
uint32_t sim_page(void);
static uint32_t down_on[2];
static volatile uint32_t *noticed(int wire, int k, volatile uint32_t *p)
{
	static int was[2];
	if (k && k != was[wire]) down_on[wire] = sim_page();
	was[wire] = k;
	return p;
}
void sim_told(int k)
{
	if (((k > KEY_NONE && k <= KEY_PLAY) || k == KEY_FWD || k == KEY_RWD) && !sim_trial.at && down_on[k == KEY_PLAY] != sim_page())
		fail("a button is told to another page than the one on which it went down");
}
static int of_wire(uint32_t v) { return v < 50 ? KEY_NEXT : v < 256 ? KEY_PREV : v < 336 ? KEY_MENU : v < 512 ? KEY_DOWN : v < 624 ? KEY_BACK : KEY_NONE; }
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
	if (a == 0xc001002c) {
		static uint32_t down;
		down = 2;
		noticed(1, now_us >= play_at && now_us < play_down, 0);
		if (now_us >= play_at && now_us < play_down) return &down;
	}
	if (a == 0xc0010064 && now_us >= wire_at && now_us < wire_up) return noticed(0, of_wire(wire_reads), &wire_reads);
	if (a == 0xc0010064 && tap_at && now_us >= tap_at) { /* on its way there and back the wire has the voltage of VOL: for one reading, if that comes at once */
		static uint32_t wire;
		static int down;
		uint64_t since = now_us - tap_at;
		int was = down, passes;
		down = since < 120000;
		passes = was != down && (since < 3000 || since - 120000 < 3000);
		wire = passes ? 400 : 560;
		if (down || passes) return noticed(0, of_wire(wire), &wire);
	}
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
	return a == 0xc0010064 ? noticed(0, of_wire(r[i].v), &r[i].v) : &r[i].v;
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
/* TRIAL=STARTS,STEP,STEP...: a list of buttons left in memory (trial.h), and how often the player has started since. STORES=WHAT: with a trial of the storage */
static void left_trial(char *e)
{
	sim_trial = (struct trial){ .magic = TRIAL_MAGIC, .check = ~TRIAL_MAGIC, .starts = (uint8_t)strtol(e, &e, 0), .what = (uint8_t)(getenv("STORES") ? atoi(getenv("STORES")) : 0) };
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
static uint32_t heard_spk, heard_bt, heard, aloud; /* the last one: when a piece was over that was not silent */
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
static uint32_t due, prompt; /* when the last button was due, and the longest time from there to a picture */
static uint64_t asked_us, showed_us; /* when the player last looked at the buttons, and when it drew something */
static unsigned stare, stare_now, busy_now; /* ms: the longest time in which it did neither, and that and the longest one without the first since the last key */
static const char *busy_with = "start";
static void moves(uint64_t *what)
{
	unsigned busy = (unsigned)((now_us - asked_us) / 1000), still = (unsigned)((now_us - (asked_us > showed_us ? asked_us : showed_us)) / 1000);
	if (bl > 0 && still > stare) stare = still;
	if (bl > 0 && still > stare_now) stare_now = still;
	if (busy > busy_now) busy_now = busy;
	*what = now_us;
}
static void tell_busy(const char *next)
{
	if (busy_with && getenv("STARE")) printf("%s: busy for %u ms, nothing to be seen for %u ms\n", busy_with, busy_now, stare_now);
	busy_with = next;
	busy_now = stare_now = 0;
}
int __real_keys_poll(void);
static uint64_t stepped;
static void step(void);
static int button_next(void);
int __wrap_keys_poll(void)
{
	thought(); moves(&asked_us);
	if (now_us - stepped > 20000 && button_next()) step(); /* long work that looks at the buttons meanwhile: one that is due is down then */
	return __real_keys_poll();
}
static const char *undrawn;  /* the button that waits for that */
static int unanswered;
static int soon(uint32_t t, const char *ms) { return (int32_t)(t - pressed) < atoi(ms); } /* less than this after the last key */
/* all that was written on the screen since the last key: text=BEGINNING, notext=BEGINNING, a $ marks the end, and *END$ is only that. on=BEGINNING: the row that
 * is highlighted in a list (ui_row()) */
#include "viz.h"
#include "ui.h"
static char texts[8192], row_on[300];
static int still; /* drawing for sim_settled(): takes no time */
/* SEEN=a|b|c: when one of these words is written for the first time after another one of them */
static void seen(const char *s)
{
	static char now[40];
	char all[300], *to, *w;
	snprintf(all, sizeof all, "%s", getenv("SEEN") ? getenv("SEEN") : "");
	for (w = strtok_r(all, "|", &to); w; w = strtok_r(0, "|", &to))
		if (strstr(s, w) && strcmp(w, now)) printf("seen at %u: %s\n", clock_ms(), w), snprintf(now, sizeof now, "%s", w);
}
void sim_note(const char *s)
{
	size_t n = strlen(texts);
	char t[300];
	seen(s);
	if (unanswered && clock_ms() - pressed > slowest) slowest = clock_ms() - pressed;
	unanswered = 0;
	if (still && clock_ms() - pressed < 30) return; /* the key has not done anything yet: that is the screen of before */
	while (*s == ' ' && s[1]) s++; /* the room for a sign beside it is no part of what it says */
	int m = (int)strlen(s);
	while (m > 1 && s[m - 1] == ' ') m--;
	snprintf(t, sizeof t, "\n%.*s\n", m, s);
	if (!strstr(texts, t) && n + strlen(t) < sizeof texts) strcpy(texts + n, t);
}
/* ---- our own texts: constants (lang.c tells which ones it looks up), and what is put together from them */
#include "lang.h"
extern char ui_note[];
extern const char __executable_start, __data_start;
static struct { const char *s, *now; int room[2]; } own[2000]; /* the English one, and that of the language in use, 0 = there is none */
static struct { int a, b, w; } pairs[1000]; /* two of them side by side, and the room for both together */
static int npairs;
static struct { char s[TEXT_MOST]; int from; } made[64]; /* from: this one of ours with something put in, -1 = made in another way */
static unsigned nmade;
static int is_const(const char *s) { return s > &__executable_start && s < &__data_start; }
static int made_at(const char *s) { for (int i = 0; i < 64; i++) if (*made[i].s && !strcmp(made[i].s, s)) return i; return -1; }
/* one of ours that was copied, such as what is said for a moment */
static int copied(const char *s) { for (int i = 0; *s && i < 2000; i++) if (own[i].s && !strcmp(own[i].now ? own[i].now : own[i].s, s)) return i; return -1; }
static unsigned own_at(const char *s);
static int own_source(const char *s) { return !*s ? -1 : is_const(s) ? (int)own_at(s) : made_at(s) >= 0 ? made[made_at(s)].from : copied(s); } /* in own[], or -1 */
static int is_ours(const char *s) { return is_const(s) || made_at(s) >= 0 || copied(s) >= 0; }
static unsigned own_at(const char *s)
{
	unsigned h = 5381;
	for (const char *p = s; *p; p++) h = h * 33 ^ (uint8_t)*p;
	for (h %= 2000; own[h].s && strcmp(own[h].s, s); ) h = (h + 1) % 2000;
	if (!own[h].s) own[h].s = strdup(s);
	return h;
}
/* what is wrong with a text, each only once */
static void misfit(const char *what)
{
	static char told[200][200];
	int n = 0;
	if (getenv("WILD")) return;
	if (!getenv("TEXTS")) { if (getenv("BAD")) shot(getenv("BAD")); printf("%s ", what); fail("a text does not fit"); }
	while (n < 199 && *told[n] && strcmp(told[n], what)) n++;
	if (!*told[n]) { snprintf(told[n], sizeof told[n], "%s", what); printf("TEXT %s\n", what); }
}
static void own_texts(void), over_stays(void);
void sim_text(const char *s, const char *now)
{
	static int once;
	if (!once++) atexit(own_texts);
	unsigned i = *s ? own_at(s) : 0;
	if (!*s || (now && own[i].now && !strcmp(now, own[i].now))) return;
	own[i].now = now ? strdup(now) : 0; /* the program at work may have its own word */
}
int sim_source(const char *s) { return own_source(s); }
void sim_made(const char *s, int from) /* one of ours with something put in; from: which it was, -1 = none */
{
	int i = made_at(s);
	int whole = from >= 0 && (!strchr(own[from].s, '_') || strlen(own[from].s) > 60); /* a long one has room for a whole text: LONG in mklang.py */
	if (strlen(s) >= (whole ? TEXT_MOST : TR_ROOM)) { printf("\"%s\" ", s); fail("a text is too long"); }
	if (i < 0) i = (int)(nmade++ % 64);
	strcpy(made[i].s, s);
	made[i].from = from;
}
/* What is shown in another language and is no constant, if there is a word in it: a name, something that nobody can translate, or one of ours
 * with something put in. Which of these it is, lang_test.py knows: the English text it was made of stands beside it. */
static char *others[4096];
static const char *made_of[4096];
static const char *piece; /* a line of a longer text: that is looked at as a whole */
static void other(const char *s)
{
	static int n;
	unsigned h = 5381, word = 0;
	if (is_const(s) || s == piece || !set.language) { piece = 0; return; }
	for (const char *p = s; *p && word < 2; p++) word = (uint8_t)((*p | 32) - 'a') < 26 ? word + 1 : 0;
	for (const char *p = s; *p; p++) h = h * 33 ^ (uint8_t)*p;
	for (h %= 4096; others[h] && strcmp(others[h], s); ) h = (h + 1) % 4096;
	if (word < 2 || others[h] || n > 4000) return;
	n++;
	others[h] = strdup(s);
	made_of[h] = own_source(s) >= 0 ? own[own_source(s)].s : "";
}
static void own_texts(void)
{
	FILE *f = getenv("TEXTS") ? fopen(getenv("TEXTS"), "w") : 0;
	over_stays();
	for (int i = 0; f && i < 2000; i++)
		if (own[i].s) fprintf(f, "%c\t%d\t%d\t%s\n", own[i].now ? '+' : '-', own[i].room[0], own[i].room[1], own[i].s);
	for (int i = 0; f && i < 4096; i++) if (others[i]) fprintf(f, "?\t%s\t%s\n", others[i], made_of[i]);
	for (int i = 0; f && i < npairs; i++) fprintf(f, "&\t%d\t%s\t%s\n", pairs[i].w, own[pairs[i].a].s, own[pairs[i].b].s);
	if (f) fclose(f);
}
static const char *checked; /* with the one beside it */
/* The signs beside a title give way to a longer one (ui_status()): its place in the list is what they leave then */
static const char *titled;
int __real_ui_status(const char *title, uint16_t c);
int __wrap_ui_status(const char *title, uint16_t c)
{
	titled = title;
	int x = __real_ui_status(title, c);
	titled = 0;
	return x;
}
void sim_fit(const struct font *f, const char *s, int w, int moving)
{
	if (s != checked) other(s);
	if (!*s || !is_ours(s) || s == checked) { checked = 0; return; }
	int big = f->height > 16, wide = g_width(f, s), at = own_source(s), extra = 0;
	char english[300];
	int whole = is_const(s) || (at >= 0 && !strchr(own[at].s, '_')); /* also a copy of one, as a toast is */
	snprintf(english, sizeof english, "%s", whole ? own[at].s : s);
	/* names in tiles that are cut in English, too: once chosen they move, and stand in the header */
	int name = !strncmp(english, "Other ", 6) || !strcmp(english, "Bluetooth device");
	if (name ? g_width(f, english) > w : moving && !whole) return; /* what has a number in it may run: "Memo 100". A text that is ours alone never loses its end */
	if (!strcmp(english, "Favorites") && w <= 60) return; /* a list among those that somebody named: they are cut in the same way */
	if (at >= 0) { /* of one with something put in: without that */
		extra = is_const(s) ? 0 : wide - g_width(f, own[at].now ? own[at].now : own[at].s);
		int *room = &own[at].room[big], there = (s == titled ? LCD_W - 35 - (tape_on ? 12 : 0) : w) - extra;
		if (!*room || there < *room) *room = there;
	}
	if (wide > w) {
		char t[200];
		snprintf(t, sizeof t, "\"%s\" is %d wide, its place %d: %s", tr(s), wide, w, is_const(s) ? s : "");
		misfit(t);
	}
}
void sim_line(const char *s, int fits)
{
	char t[200];
	checked = piece = s; /* that it is one of ours by itself does not matter */
	if (fits) return;
	snprintf(t, sizeof t, "there is no line left for \"%s\"", s);
	misfit(t);
}
/* a sentence over so many lines of ui_lines(). Where the English one has no room for all of it, its beginning is left out: ui_below() */
void sim_lines(const char *s, int n)
{
	int at = own_source(s);
	other(s);
	if (at < 0 || ui_lines(0, own[at].s, -1) > n) return;
	int *room = &own[at].room[0];
	if (!*room || n * 120 < *room) *room = n * 120;
	if (ui_lines(0, s, -1) <= n) return;
	char t[300];
	snprintf(t, sizeof t, "\"%s\" needs more than %d lines: %s", tr(s), n, own[at].s);
	misfit(t);
}
/* in a row or in the last line: b is at the right edge */
void sim_both(const struct font *f, const char *a, const char *b, int w)
{
	int i = own_source(a), j = own_source(b), n = 0, wide = g_width(f, a) + g_width(f, b), room = w;
	if (i < 0 || j < 0) { /* beside a number or the like, or a name, which gives way */
		sim_fit(f, a, !*b ? w + 8 : g_width(f, b) < w ? w - g_width(f, b) : w / 2, 0);
		sim_fit(f, b, g_width(f, a) < w / 2 ? w - g_width(f, a) : w / 2, 0);
		return;
	}
	if (!is_const(a)) room -= g_width(f, a) - g_width(f, own[i].now ? own[i].now : own[i].s); /* without what is put into them */
	if (!is_const(b)) room -= g_width(f, b) - g_width(f, own[j].now ? own[j].now : own[j].s);
	while (n < npairs && (pairs[n].a != i || pairs[n].b != j)) n++;
	if (n == npairs && n < 999) { pairs[n].a = i; pairs[n].b = j; pairs[npairs++].w = room; }
	pairs[n].w = room < pairs[n].w ? room : pairs[n].w;
	checked = a;
	if (wide <= w) return;
	char t[200], first[100];
	snprintf(first, sizeof first, "%s", tr(a));
	snprintf(t, sizeof t, "\"%s\" and \"%s\" are %d wide, their place %d: %s, %s", first, tr(b), wide, w, own[i].s, own[j].s);
	misfit(t);
}
/* What stands where in the strip that is being drawn, until something is painted over it */
static struct { int x0, x1, y0, y1; char s[60]; } spot[64];
static int nspot;
void __real_g_strip(int x0, int x1, int y, int h);
void __wrap_g_strip(int x0, int x1, int y, int h) { nspot = 0; __real_g_strip(x0, x1, y, h); }
static void paint(int x, int y, int w, int h)
{
	int x1 = x + w < g_right ? x + w : g_right, y1 = y + h < g_y1 ? y + h : g_y1;
	x = x > g_left ? x : g_left; y = y > g_y0 ? y : g_y0;
	for (int i = 0; i < nspot; i++) /* its middle is gone: nobody reads it any more */
		if (x <= (spot[i].x0 + spot[i].x1) / 2 && x1 > (spot[i].x0 + spot[i].x1) / 2 && y < spot[i].y1 && y1 > spot[i].y0) spot[i--] = spot[--nspot];
}
void __real_g_rect(int x, int y, int w, int h, uint16_t c);
void __real_g_rrect(int x, int y, int w, int h, int r, uint16_t c);
void __real_g_grad(uint16_t t, uint16_t b);
void __wrap_g_rect(int x, int y, int w, int h, uint16_t c) { paint(x, y, w, h); __real_g_rect(x, y, w, h, c); }
void __wrap_g_rrect(int x, int y, int w, int h, int r, uint16_t c) { paint(x, y, w, h); __real_g_rrect(x, y, w, h, r, c); }
void __wrap_g_grad(uint16_t t, uint16_t b) { paint(0, 0, LCD_W, LCD_H); __real_g_grad(t, b); }
void __real_g_large(const struct icon *i, int x, int y, int size, uint16_t c);
void __wrap_g_large(const struct icon *i, int x, int y, int size, uint16_t c) /* the figures of the volume in the picture of the music are signs, the last one first */
{
	static int ones;
	for (int d = 0; d < 10; d++)
		if (i->off == f_bold.base + f_bold.gl['0' - ' ' + d].off) {
			char t[3] = { (char)('0' + d), 0 };
			if (x < LCD_W / 2 - size / 2) t[1] = (char)('0' + ones);
			if (x < LCD_W / 2) sim_note(t);
			ones = d;
		}
	__real_g_large(i, x, y, size, c);
}
void __real_g_lit(int x, int y, int w, int h, int r, uint16_t c, int how);
void __wrap_g_lit(int x, int y, int w, int h, int r, uint16_t c, int how) { if (how != 1) paint(x, y, w, h); __real_g_lit(x, y, w, h, r, c, how); }
void __real_style_backdrop(int home, int ground);
void __wrap_style_backdrop(int home, int ground) { paint(0, 0, LCD_W, LCD_H); __real_style_backdrop(home, ground); }
/* Two over each other: while a picture moves that may be so for a moment, so it counts when it stays. */
static struct { char what[200]; int x, y, again; uint64_t since; } clash[16];
static int nover;
static void over_it(const char *what, int x, int y)
{
	int i = 0;
	if (still) return;
	while (i < nover && (strcmp(clash[i].what, what) || abs(clash[i].y - y) > 20)) i++;
	if (i == 16) return;
	if (i == nover) { snprintf(clash[i].what, sizeof clash->what, "%s", what); clash[i].since = now_us; nover++; }
	clash[i].x = x; clash[i].y = y; clash[i].again = 1;
}
static void over_painted(int x, int y, int w, int h) /* this has gone to the display */
{
	for (int i = 0; i < nover; i++) {
		if (!clash[i].again && clash[i].x >= x && clash[i].x < x + w && clash[i].y >= y && clash[i].y < y + h) clash[i--] = clash[--nover];
		else clash[i].again = 0;
	}
}
static void over_stays(void)
{
	for (int i = 0; i < nover; i++)
		if (now_us - clash[i].since > 400000) {
			char t[200];
			strcpy(t, clash[i].what);
			clash[i--] = clash[--nover];
			misfit(t);
		}
}
static void occupy(const char *s, int x, int x1, int y, int y1)
{
	char t[200];
	int x0 = x > g_left ? x : g_left, y0 = y > g_y0 ? y : g_y0;
	x1 = x1 < g_right ? x1 : g_right; y1 = y1 < g_y1 ? y1 : g_y1;
	if (y0 >= y1 || x1 - x0 < 2) return;
	for (int i = 0; i < nspot; i++)
		if (x0 < spot[i].x1 - 1 && x1 - 1 > spot[i].x0 && y0 + 2 < spot[i].y1 && y1 - 2 > spot[i].y0 && strncmp(spot[i].s, s, 59)) {
			snprintf(t, sizeof t, "\"%s\" (%d to %d) and \"%s\" (%d to %d) are drawn over each other", spot[i].s, spot[i].x0, spot[i].x1, s, x0, x1);
			over_it(t, x0 > spot[i].x0 ? x0 : spot[i].x0, y0 > spot[i].y0 ? y0 : spot[i].y0);
		}
	if (nspot < 64) {
		spot[nspot].x0 = x0; spot[nspot].x1 = x1; spot[nspot].y0 = y0; spot[nspot].y1 = y1;
		snprintf(spot[nspot++].s, sizeof spot->s, "%.59s", s);
	}
}
static int in_text; /* one of its letters is the sign of a button */
static void place(const struct font *f, int x, int y, const char *s)
{
	int low = f->height - (tr(s)[strspn(tr(s), "0123456789.: -/%\xe2\x80\xaf")] ? 0 : 3), w = g_width(f, s); /* a number has nothing below the line, also with a narrow space in it */
	int top = 0, small = !strncmp(s, "\xee\x80", 2) && (uint8_t)(s[2] - 0x90) < 11; /* the figures of a page's number, seven rows high (tools/serif.py) */
	if (small) low = f->base, top = low - 7;
	if (*s && y + top < g_y1 && y + low > g_y0) occupy(tr(s), x, x + w, y + top, y + low);
}
/* the ring in front of a word is in the way of other texts, too */
int __real_ui_button(int x, int y, const struct icon *sign, const char *word);
int __wrap_ui_button(int x, int y, const struct icon *sign, const char *word)
{
	int end = __real_ui_button(x, y, sign, word), at = end - 17 - (word ? 3 + g_width(&f_body, word) : 0);
	if (!in_text) occupy("(ring)", at, at + 17, y, y + 17);
	return end;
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
	snprintf(drawn[i].s, sizeof drawn[i].s, "%s", tr(s));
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
	if (s && g_hit(y, 21)) snprintf(row_on, sizeof row_on, "\n%s\n%s\n", tr(label), meta ? tr(meta) : ""); /* the rows beside it are drawn in the light, too, and nothing is to be seen of them */
	__real_ui_row(y, icon, label, meta, s);
}
/* Is there a window, or do the edges fade out? Then a text may be cut. Any other one has to be on the display as a whole. */
static int cut;
void __real_g_clipx(int x0, int x1);
void __wrap_g_clipx(int x0, int x1) { cut = x0 > 0 || x1 < LCD_W; __real_g_clipx(x0, x1); }
void __real_g_fade(int left, int right, int n);
void __wrap_g_fade(int left, int right, int n) { cut = 1; __real_g_fade(left, right, n); }
/* In the tour of all pages (lang_test.py) every name has letters that can be shown, and so has every text of ours: a letter that is in no font, or half
 * of one, is a mistake. */
int sim_ways(void) { return getenv("WAYS") != 0; }
void sim_box(uint32_t c)
{
	char t[100];
	snprintf(t, sizeof t, "a box in place of the letter U+%04X", c);
	if (getenv("TEXTS")) misfit(t);
}
static void whole_letters(const char *s)
{
	for (const uint8_t *p = (const uint8_t *)s; getenv("TEXTS") && *p; ) {
		int more = *p < 0x80 ? 0 : *p >> 5 == 6 ? 1 : *p >> 4 == 14 ? 2 : *p >> 3 == 30 ? 3 : -1, n = more;
		p++;
		while (n > 0 && *p >> 6 == 2) p++, n--;
		if (!n) continue;
		char t[300];
		snprintf(t, sizeof t, "\"%s\" is cut in the middle of a letter", s);
		misfit(t);
		return;
	}
}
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
	if (*s && !cut && (x < 0 || end > LCD_W) && !on_film(x, end)) {
		char t[300];
		snprintf(t, sizeof t, "\"%s\" leaves the display: it is at %d to %d", tr(s), x, end);
		misfit(t);
	}
	other(s);
	whole_letters(s);
	sim_note(tr(s));
	note_word(f, x, y, s, c);
	place(f, x, y, s);
	in_text = 1;
	end = __real_g_text(f, x, y, s, c);
	in_text = 0;
	return end;
}
void __real_clock_str(char *b, int minute); /* the big figures are no letters */
void __wrap_clock_str(char *b, int minute) { __real_clock_str(b, minute); sim_note(b); }
static int within(const char *all, const char *s) /* s: from the beginning of a text, with $ all of it, and with * before it only its end; ; is a comma, which would end the step */
{
	char t[300];
	int end = *s == '*';
	s += end;
	snprintf(t, sizeof t, strchr(s, '$') ? "\n%.*s\n" : "\n%.*s", (int)strcspn(s, "$"), s);
	for (char *c = t; *c; c++) if (*c == ';') *c = ',';
	return strstr(all, t + end) != 0;
}
static int written(const char *s) { return within(texts, s); }
/* is this line that text, with anything where it has a _ ? */
static int alike(const char *line, const char *s)
{
	while (*s && *s != '_')
		if (*line++ != *s++) return 0;
	if (!*s) return *line == '\n';
	while (*line != '\n' && *line)
		if (alike(++line, s + 1)) return 1;
	return 0;
}
/* the same for one of our own texts, by its English name, whatever the language; or by what is in front of a comma in that */
static int says(const char *s)
{
	size_t n = strlen(s);
	for (int i = 0; i < 2000; i++) {
		if (!own[i].s || strncmp(own[i].s, s, n) || (own[i].s[n] && own[i].s[n] != ',')) continue;
		for (const char *line = texts; (line = strchr(line, '\n')); )
			if (alike(++line, own[i].now ? own[i].now : own[i].s)) return 1;
	}
	return 0;
}
static const char *hms(uint32_t t) { static char s[40]; snprintf(s, sizeof s, "%02u:%02u:%02u", t >> 16, t >> 8 & 63, t & 63); return s; }
static const char *ymd(uint32_t d) { static char s[40]; snprintf(s, sizeof s, "%u-%02u-%02u", 2000 + (d >> 16) % 100, d >> 8 & 15, d & 31); return s; }
static int dac, loudest; /* the volume the sound output has been given; and the highest one that a sound had for a thousandth of a second or longer, since "forget" */
static uint64_t dac_from;
static void so_loud(void);
static void so_far(void);
/* so many folders, songs and other tiles are on show; the bar beneath them does not count */
static int listed(void)
{
	int n = nent;
	while (n && ent_kind(n - 1) > K_REC)
		n--;
	return n;
}
static int program_in = -1; /* the program whose code is there: expect:app=N, by its number in app.h */
/* Is it so now? */
int sim_around(void); /* library.c */
static int down_to[2]; /* so far down goes what is drawn from top to bottom just now, and so far the picture before it went */
static uint64_t down_us;
static int waves, over_was; /* how often the rings of light have begun to run over the page, since "forget"; they do now */
static int half_drawn(void) { return down_to[0] < down_to[1] && now_us - down_us <= 100000; }
static int holds(const char *w)
{
	int n = atoi(strchr(w, '=') ? strchr(w, '=') + 1 : "0"), ok = !strcmp(w, "quiet") ? !recent(heard) : !strcmp(w, "around") ? sim_around() : !strncmp(w, "hush<", 5) ? !recent(heard) && soon(heard, w + 5) : !strncmp(w, "lit<", 4) ? bl > 0 && soon(lit, w + 4) : !strncmp(w, "slowest<", 8) ? slowest < (uint32_t)atoi(w + 8) : !strncmp(w, "prompt<", 7) ? prompt < (uint32_t)atoi(w + 7) : !strncmp(w, "stare<", 6) ? stare < (unsigned)atoi(w + 6) : !strcmp(w, "speaker") ? recent(heard_spk) : !strcmp(w, "aloud") ? recent(aloud) && dac > 0x40
		: !strcmp(w, "whole") ? !half_drawn() : !strcmp(w, "headphones") ? recent(heard_bt) : !strcmp(w, "wired") ? recent(heard) && !recent(heard_spk) && !recent(heard_bt) : !strcmp(w, "dark") ? bl == 0 : !strcmp(w, "light") ? bl > 0
		: !strncmp(w, "bt=", 3) ? bt_state == n : !strncmp(w, "away=", 5) ? bt_away == n : !strncmp(w, "retry=", 6) ? bt_retry == n
		: !strncmp(w, "screen=", 7) ? (int)tele[6] == n : !strncmp(w, "sel=", 4) ? (int)tele[7] == n : !strncmp(w, "app=", 4) ? program_in == n : !strncmp(w, "nent=", 5) ? listed() == n
		: !strncmp(w, "stores=", 7) ? (int)(tele[11] & 255) == n : !strncmp(w, "amp=", 4) ? speaker() == n : !strncmp(w, "khz=", 4) ? (int)radio_khz == n : !strncmp(w, "air=", 4) ? radio_state == n && (n || !(fm_reg[2] & 1))
		: !strncmp(w, "waves=", 6) ? waves == n : !strncmp(w, "playing=", 8) ? playing == n : !strncmp(w, "rings=", 6) ? !!ringing == n : !strncmp(w, "bell=", 5) ? !!alarm_near == n : !strncmp(w, "armed=", 6) ? (int)(rtc.held[RTC_CTL] >> 1 & 1) == n : !strncmp(w, "bits=", 5) ? (int)rtc.held[RTC_BITS] == n
		: !strncmp(w, "alarm=", 6) ? !strncmp(w + 6, hms(rtc.held[RTC_ALARM]), strlen(w + 6))
		: !strncmp(w, "clock=", 6) ? !strncmp(w + 6, hms(rtc_time(rtc_count(now_us))), strlen(w + 6))
		: !strncmp(w, "date=", 5) ? !strcmp(w + 5, ymd(rtc_date(rtc_count(now_us)))) : !strncmp(w, "loud>", 5) ? dac > atoi(w + 5) : !strncmp(w, "loud<", 5) ? dac < atoi(w + 5) : !strncmp(w, "loudest<", 8) ? (so_loud(), loudest < atoi(w + 8))
		: !strncmp(w, "steps>", 6) ? (int)(steps.today.steps >> 8) > atoi(w + 6) : !strncmp(w, "steps<", 6) ? (int)(steps.today.steps >> 8) < atoi(w + 6)
		: !strncmp(w, "glow>", 5) ? bl > atoi(w + 5) : !strncmp(w, "glow<", 5) ? bl < atoi(w + 5) : !strncmp(w, "says=", 5) ? says(w + 5) : !strncmp(w, "with=", 5) ? heard_by(w + 5) : !strncmp(w, "secs>", 5) ? (int)player_secs > atoi(w + 5) : !strncmp(w, "devices=", 8) ? bt_ndev == n : !strncmp(w, "own=", 4) ? own_vol == n : !strncmp(w, "wish=", 5) ? usb_wish == n : !strncmp(w, "pc=", 3) ? pcdisk_jobs() == n : !strncmp(w, "drives=", 7) ? pcdisk_seen() == n : !strncmp(w, "bus=", 4) ? !!(RMU_CTL & 0x18000) == n : !strncmp(w, "answers>", 8) ? (int)pc_done > atoi(w + 8) : !strncmp(w, "on=", 3) ? within(row_on, w + 3) : !strncmp(w, "text=", 5) ? written(w + 5) : !strncmp(w, "notext=", 7) ? !written(w + 7) : -1;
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
		if (!strncmp(w, "prompt", 6)) printf("%u ms; ", prompt);
		if (!strncmp(w, "stare", 5)) printf("%u ms; ", stare);
		if (strstr(w, "text=") || strstr(w, "says=")) for (char *t = texts; *t; t++) putchar(*t != '\n' ? *t : t[1] == '\n' ? ' ' : '|');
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
	printf("theme=%d guard=%d alarm=%06x on=%u bits=%x paired=%d lock=%d records=%d record=%d ", theme_idx, jack_guard, rtc.held[RTC_ALARM], rtc.held[RTC_CTL] >> 1 & 1,
		rtc.held[RTC_BITS], paired(), keys_lock, tape_on || rec_active(), set.record & 15 /* what is in the file: that a card has refused one is no setting */);
	if (w->sum == sum_until(w, offsetof(struct wish, sum))) printf("goal=%u height=%d weight=%d units=%d\n", w->goal, w->height, w->weight, w->bits);
	else printf("goal=? height=? weight=? units=?\n"); /* Steps has not begun yet */
	if (getenv("LIFE")) printf("app\t%d\t%d\t%d\n", program_in, playing, !!ringing);
}
static const char *const kn[] = { "", "next", "prev", "m", "down", "back", "play", "power", "volup", "voldn", "fwd", "rwd", "hold", "long" }; /* the last two: Play held */
#define KEYS (sizeof kn / sizeof *kn)
/* May this button start the speaker? Play and Next may, except while headphones are awaited, where only the choice screen (7) does; Previous in the radio,
 * also on its page about the reception, as it looks for a station, and is heard; and each in Alarms, where the tune sounds that the light comes to */
extern const struct app app_radio, app_alarms;
static int asks_for_sound(unsigned k)
{
	if (app == &app_alarms) return 1;
	if (k == KEY_PREV && tele[6] != 10 && app != &app_radio) return 0;
	return (k == KEY_PLAY || k == KEY_NOW || k == KEY_NEXT || k == KEY_PREV) && (!bt_away || tele[6] == 7 || tele[6] == 4);
}
static void press(unsigned k)
{
	tell(kn[k]);
	tell_busy(kn[k]);
	if (k == KEY_POWER && ringing) return; /* there is none then: keys.c */
	spk_ok |= asks_for_sound(k);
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
	sim_reg(0xc001002c);
}
static void plug(uint32_t v) /* headphones pulled out: only another Play may start the speaker */
{
	if (at_rest < 784 && v >= 784) spk_ok = 0;
	if (v >= 640) at_rest = v;
	*sim_reg(0xc0010064) = v;
	sim_reg(0xc0010064); /* now it is down */
}
static uint32_t home_at; /* the first turn of the shell's loop: the start is over */
static void sounded(void)
{
	static uint32_t since; /* when this one began */
	int alone = chime_n >= 0 && (chime_which == SND_GOAL || chime_which == SND_IN || chime_which == SND_OUT); /* those of the step counter and of the sockets: nobody asks for them */
	if (chime_n < 0) since = 0;
	else if (!since) since = clock_ms();
	if (chime_n >= 0 && !alone && (!home_at || since <= home_at || chime_which == 1)) return; /* the startup sound, only then, and the one before USB recovery */
	heard = clock_ms();
	if (speaker()) {
		heard_spk = heard;
		if (ringing) return; /* may be heard whatever is connected */
		if (!spk_ok && !sim_trial.at && !alone) fail("music from the speaker without being asked");
		if (bt_state == 5 && !pumping) fail("speaker on while connected");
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
	if (pc_there && rand() % 2) {
		static const char *const pc[] = { "touch=own", "touch=card", "touch=card", "eject", "leave", "sleep", "wake", "wake", "reset" };
		if (pcdisk_seen() && rand() % 8) pcdisk_does(pc[rand() % 9]);
		else pc_wants(USB_SHOW | (uint32_t)(rand() % 2) << 16, 0); /* a program there asks for the drives, or has done with them */
		return;
	}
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
static void sensor_do(const char *w);
static void hold(const char *w), shake(int ms);
static void sensor_says(void);
static void again(char *a, int64_t off, int anew);
static char *asked; /* queue: */
static void hard_reset(const char *when)
{
	if (getenv("LIFE")) tell("end");
	printf("%sRESET at %u ms, %d checks, %u gaps%s\n", getenv("LIFE") ? "life\t" : "", clock_ms(), tests, gaps, when);
	again(script ? script : "", 5, 1);
}
static void cuts(void) { hard_reset(", in the middle of a write"); }
static char *waits; /* the step until:WHAT, as long as that is not so */
static int button_next(void)
{
	size_t n = script && !waits ? strcspn(script, ",") : 0;
	for (unsigned i = 1; n && i < 12; i++) if (strlen(kn[i]) == n && !strncmp(script, kn[i], n)) return 1;
	return 0;
}
static void step(void)
{
	film();
	if (sim_waits && !app && !(app_under && app_works > 1)) sim_waits = 0; /* it has ended by itself, or has nothing to do that others wait for */
	if (key_inject || far_key || asked) /* that was no turn: a held button that repeats faster than the picture is drawn would never be let go */
		return;
	stepped = now_us;
	static uint32_t turn;
	uint32_t before = turn, waited = wait_until; /* a button is due when the wait before it is over, though the player may have no time then */
	turn = clock_ms();
	if ((int32_t)(clock_ms() - wait_until) < 0)
		return;
	if (wants_pieces) { if (clock_ms() - wants_pieces > 3000) fail("this page is not drawn by the shell: it has no pieces"); return; }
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
	static uint32_t waits_t;
	char *t = waits ? waits : strsep(&script, ",");
	if (!t) {
		over_stays();
		tell("end");
		if (err_once > 0) printf("a transfer is still to fail: %d\n", err_once);
		tell_busy(0);
		printf("done: %u ms simulated, %lu blits, %lu audio buffers, %u gaps, backlight %d, %d checks, %u card writes%s\n", clock_ms(), blits, queued, gaps, bl, tests, card_writes, nand_shut ? ", the built-in storage is closed" : "");
		exit(0);
	}
	wait_until = clock_ms() + 60;
	if (!strncmp(t, "wait:", 5)) { wait_until = clock_ms() + (uint32_t)atoi(t + 5); return; }
	if (!strncmp(t, "shot:", 5)) { shot(t + 5); return; }
	if (!strcmp(t, "until:done") || !strcmp(t, "until:seen")) { sim_waits = t[6] == 'd' ? 1 : 2; return; }
	if (!strcmp(t, "pieces")) { wants_pieces = clock_ms() | 1; return; }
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
	if (!strncmp(t, "badsector:", 10)) { bad_sector = (uint32_t)strtoul(t + 10, 0, 10); return; }
	if (!strncmp(t, "once:", 5)) { err_once = atoi(t + 5); err_row = strchr(t + 5, ':') ? atoi(strchr(t + 5, ':') + 1) : 1; return; }
	if (!strncmp(t, "gone:", 5)) { own_page_goes((uint32_t)strtoul(t + 5, 0, 10)); return; }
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
	if (!strncmp(t, "shut:", 5)) { nand_shut = atoi(t + 5); return; }
	if (!strncmp(t, "shuts:", 6)) { setenv("SHUT", t + 6, 1); return; }
	if (!strncmp(t, "due:", 4)) { nand_dues = atoi(t + 4); return; }
	if (!strcmp(t, "deaf")) { deaf = 1; return; }
	if (!strncmp(t, "nomic:", 6)) { no_mic = atoi(t + 6); return; }
	if (!strncmp(t, "looks:", 6)) { wait_until = clock_ms(); if (alone > (unsigned)atoi(t + 6) * 1000 || unready > 45000) { printf("%u and %u us; ", alone, unready); fail("the microphone was left alone for too long"); } tests++; return; }
	if (!strncmp(t, "copies:", 7)) { wait_until = clock_ms(); if (nand_copies > atoi(t + 7)) { printf("%d blocks copied; ", nand_copies); fail("the built-in storage had to copy while it was written in one go"); } tests++; return; }
	if (!strncmp(t, "ladder:", 7)) {
		int v = atoi(t + 7), ms = 0, later = 0;
		if (v < 640) tell(t);
		if (sscanf(t + 7, "%*d:%d@%d", &ms, &later) > 0) {
			wire_reads = (uint32_t)v;
			wire_at = now_us + (uint64_t)later * 1000;
			wire_up = wire_at + (uint64_t)ms * 1000;
			spk_ok |= asks_for_sound((unsigned)of_wire(wire_reads));
			wait_until = clock_ms(); /* the next step may be about another button */
			return;
		}
		plug((uint32_t)v);
		if (v < 640) spk_ok |= asks_for_sound((unsigned)ladder_key()); /* a button, as well as in press() */
		return;
	}
	if (!strncmp(t, "fm:", 3) && fm_do(t + 3)) return;
	static struct fm_station one[2]; /* fm:34 */
	if (!strncmp(t, "fm:", 3) && atoi(t + 3) && fm_now()) { one[0] = *fm_now(); one[0].strength = atoi(t + 3); fm_place = one; return; }
	if (!strncmp(t, "tap:", 4)) { tap_at = now_us + (uint64_t)atoi(t + 4) * 1000; wait_until = clock_ms(); return; }
	if (!strncmp(t, "walk:", 5)) { wait_until = clock_ms(); sensor_do(t + 5); return; }
	if (!strncmp(t, "hold:", 5)) { wait_until = clock_ms(); hold(t + 5); return; }
	if (!strncmp(t, "shake:", 6)) { wait_until = clock_ms(); shake(atoi(t + 6)); return; }
	if (!strcmp(t, "steps")) { wait_until = clock_ms(); sensor_says(); return; }
	if (!strncmp(t, "playflag:", 9)) { tell(t); play_for((unsigned)atoi(t + 9), strchr(t, '@') ? (unsigned)atoi(strchr(t, '@') + 1) : 0); return; }
	if (!strncmp(t, "battery:", 8)) { *sim_reg(0xc001003c) = (uint32_t)atoi(t + 8); return; }
	if (!strcmp(t, "last")) { printf("last: how %u up %u battery %u card %u\n", sim_last.how, sim_last.up_ms / 1000, sim_last.battery, sim_last.from_card); return; }
	if (!strncmp(t, "clock:", 6)) { rtc_set(t + 6, now_us); wait_until = clock_ms(); return; }
	if (!strncmp(t, "off:", 4)) fail("still switched on");
	if (!strncmp(t, "rest:", 5)) return; /* LIFE=1: so many seconds, if it has been switched off just now */
	if (!strncmp(t, "pc:", 3)) { /* a computer at the cable: pc:in; it presses a button; pc:go, pc:now: it wants the player in USB recovery */
		if (!strcmp(t + 3, "in")) { *sim_reg(WOKEN) |= 1u << 30; pc_there = 1; return; }
		if (!strcmp(t + 3, "go") || !strcmp(t + 3, "now")) { pc_wants(USB_GO, USB_GO_INDEX | !strcmp(t + 3, "now")); return; }
		if (!strcmp(t + 3, "show") || !strcmp(t + 3, "done")) { pc_wants(USB_SHOW | (uint32_t)!strcmp(t + 3, "show") << 16, 0); return; }
		if (pcdisk_does(t + 3)) return;
		for (uint32_t i = 1; i < KEYS; i++) if (!strcmp(t + 3, kn[i])) { pc_wants(USB_KEY | i << 16, 0); spk_ok |= i == KEY_PLAY; texts[0] = 0; return; }
	}
	if (!strncmp(t, "usb:", 4)) { *sim_reg(WOKEN) = (*sim_reg(WOKEN) & 16) | (uint32_t)atoi(t + 4) << 30; return; }
	if (!strncmp(t, "cut:", 4)) { cut_at = atoi(t + 4); return; }
	if (!strcmp(t, "reset")) { hard_reset(""); }
	if (!strncmp(t, "took:", 5)) { wait_until = clock_ms(); printf("%s: %u ms\n", t + 5, clock_ms() - pressed); return; }
	if (!strcmp(t, "forget")) { texts[0] = 0; slowest = prompt = stare = 0; waves = 0; so_loud(); loudest = 0; return; }
	if (!strcmp(t, "here")) { wait_until = clock_ms(); tell(t); return; }
	if (!strcmp(t, "where")) { printf("screen %u%s\n", tele[6], tape_on || (tele[6] == 4 && rec_active()) ? ", recording" : ""); return; }
	if (!strcmp(t, "cardout")) { card_in = started = stuck = 0; pcdisk_lost(); return; }
	if (!strcmp(t, "cardstuck")) { card_in = stuck = 1; started = 0; return; }
	if (!strncmp(t, "card:", 5)) { if (img) fclose(img); img = fopen(img_name = strdup(t + 5), "r+b"); if (!img) abort(); card_in = 1; started = 0; wait_until = clock_ms(); return; }
	if (!strcmp(t, "cardin")) { card_in = 1; stuck = 0; return; }
	if (!strncmp(t, "goes:", 5)) { goes(atoi(t + 5)); return; }
	if (!strncmp(t, "knock:", 6)) { knock((unsigned)atoi(t + 6) * 1000); return; }
	if (!strncmp(t, "jolt:", 5)) { jolt = (unsigned)atoi(t + 5) * 1000; return; }
	if (!strncmp(t, "readonly:", 9)) { read_only = atoi(t + 9); return; }
	if (!strncmp(t, "sent:", 5)) { printf("%u ms: row %d was sent %u times\n", clock_ms(), atoi(t + 5), sent[atoi(t + 5) % LCD_H]); return; }
	if (!strcmp(t, "heard")) { so_far(); return; }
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
	if (!strncmp(t, "second:", 7)) { /* until the clock shows so many */
		int is = atoi(hms(rtc_time(rtc_count(now_us))) + 6);
		wait_until = clock_ms() + (uint32_t)((atoi(t + 7) + 60 - is) % 60) * 1000;
		return;
	}
	if (!strncmp(t, "expect:", 7)) { wait_until = clock_ms(); expect(t + 7); return; }
	if (!strncmp(t, "unless:", 7)) { wait_until = clock_ms(); if (holds(t + 7)) strsep(&script, ","); return; }
	if (!strcmp(t, "texts")) { wait_until = clock_ms(); printf("texts "); for (const char *c = texts; *c; c++) putchar(*c == '\n' ? '|' : *c); printf("\n"); return; }
	if (!strncmp(t, "stress:", 7)) { stress_end = clock_ms() + (uint32_t)atoi(t + 7) * 1000; srand(strchr(t + 7, ':') ? (unsigned)atoi(strchr(t + 7, ':') + 1) : 1); return; }
	if (!strncmp(t, "queue:", 6)) { asked = t + 6; return; }
	if (!strncmp(t, "btkey:", 6)) { sim_bt_key((int)strtol(t + 6, 0, 16)); return; }
	if (!strncmp(t, "bt", 2) && sim_bt(t + 2)) return;
	for (unsigned i = 1; i < 12; i++)
		if (!strcmp(t, kn[i])) { press(i); due = (int32_t)(waited - before) > 0 ? waited : clock_ms(); undrawn = kn[i]; return; }
	fprintf(stderr, "bad step %s\n", t);
	exit(2);
}
/* Decoding takes its time as soon as somebody looks at the clock: the player does, before and after. */
static unsigned at_speed(unsigned us);
static void move_up(void);
uint32_t cycles(void)
{
	thought();
	static uint32_t had;
	static uint64_t at;
	static unsigned looks;
	if (at != now_us) at = now_us, looks = 0;
	else if (++looks > 1000) at = ++now_us; /* somebody waits for the clock, and for nothing else */
	uint32_t n = song.samples - had;
	had = song.samples;
	if (n && n < 9 * PIECE) { /* else it is another song */
		unsigned us = at_speed((cost("DECODE", 6000) << (song.halved && song.codec != &codec_wav)) * n / PIECE); /* twice as much if only half of the samples are left, unless there is nothing to decode */
		unsigned most = cost("DECODE", 6000) > 26000 ? at_speed(8000) : ~0u; /* only Monkey's Audio takes so long, and sees to the queue every 8 ms (ape.c) */
		for (unsigned part; us; us -= part) {
			pass("decode", part = us > most ? most : us);
			move_up();
		}
	}
	return (uint32_t)(now_us * 96);
}
int __real_tempo_piece(int16_t *to, int speed, int over);
int __wrap_tempo_piece(int16_t *to, int speed, int over)
{
	int n = __real_tempo_piece(to, speed, over);
	if (n && speed) pass("stretch", at_speed(cost("STRETCH", 2600)));
	return n;
}
/* The steps have their turn where the system waits. This is for long work without any wait, like the search for the first sound of a song. */
void sim_turn(void)
{
	if (!home_at) home_at = clock_ms();
	if (asked) texts_queue(asked), asked = 0; /* as a program does it */
	if (now_us - stepped > 100000) step();
}
double sim_us(void) { return (double)now_us; }
const char *sim_image(int card) { return card ? (img ? img_name : 0) : nand_img ? getenv("BUILTIN") : 0; } /* what is in a storage: pcdisk.c */
uint32_t sim_front(int card) { return card ? front : 0; }
uint32_t clock_ms(void) { thought(); sim_record.up_ms = (uint32_t)(now_us / 1000); sim_record.battery = *sim_reg(0xc001003c); return (uint32_t)(now_us / 1000); }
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
void sim_books(void) { spend("code books", at_speed(cost("BOOKS", 0))); } /* vorbis.c */
void delay(uint32_t u)
{
	if (decoding) fail("a wait within the decoding would count as such"); /* and speed_look() begins to count anew */
	while (u--) { now_us += 1170; effort.time[RESTING] += 1000 * 96; wdt_feed(); speed_look(); }
	step();
}
/* MAKER=N: the start is as on the player: the maker's boot program has shown the startup picture in the colours of theme N and put the light on, and
 * the sound output needs its time. LIGHTS=1 prints each change of the light */
static int maker(void) { return getenv("MAKER") != 0; }
static void lights(void) { static int was = -1; if (getenv("LIGHTS") && bl != was) printf("light %d at %u ms\n", was = bl, clock_ms()); }
int lcd_lit(void) { return maker() && bl > 0; }
void lcd_take(void) { if (!lcd_lit()) fail("the display is taken over, but nobody has started it"); }
void lcd_init(void) { if (bl > 0) fail("the display is started in the light"); memset(fb, 0xff, sizeof(fb)); }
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
	lights();
}
void backlight_level(uint8_t l) { if (bl <= 0 || !l) fail("only how bright a light is that is on"); bl = l; lights(); }
static uint8_t owed[HDR_H][LCD_W], drew; /* sim_settled() */
static uint64_t star_us, made_us[LCD_H]; /* when the star round the headphones was drawn: the last time, and in each row */
static uint64_t row_us[LCD_H];           /* when each row was sent, whatever it holds */
void sim_star(void) { star_us = now_us; }
void lcd_blit(int x, int y, int w, int h, const uint16_t *p)
{
	if (x < 0 || y < 0 || x + w > LCD_W || y + h > LCD_H) { fprintf(stderr, "blit out of range %d %d %d %d\n", x, y, w, h); abort(); }
	nspot = 0;
	if (!still) { film(); over_painted(x, y, w, h); over_stays(); }
	for (int j = 0; j < h; j++) memcpy(&fb[y + j][x], p + j * w, (size_t)w * 2);
	if (still) { ndrawn = 0; return; }
	for (int j = y; j < y + h; j++) made_us[j] = star_us, row_us[j] = now_us;
	thought();
	moves(&showed_us);
	if (undrawn) {
		if (clock_ms() - due > prompt) prompt = clock_ms() - due;
		if (getenv("PROMPT")) printf("%s: a picture after %u ms%s\n", undrawn, clock_ms() - due, tape_on || rec_active() ? ", recording" : "");
		undrawn = 0;
	}
	if (bt_state == 5 && speaker() && !ringing) fail("something is drawn before the speaker is silent, and headphones are connected");
	waves += g_over && !over_was;
	over_was = g_over != 0;
	static int above = LCD_H;
	if (y <= above) down_to[1] = down_to[0];
	above = y, down_to[0] = y + h, down_us = now_us;
	words_sent(x, y, w, h);
	blitlog(x, y, w, h, p);
	blits++;
	for (int j = 0; j < h; j++) sent[y + j]++;
	for (int j = y; j < y + h && j < HDR_H; j++) memset(&owed[j][x], 0, (size_t)w);
	drew = 1;
	lcd_sends = 1; wdt_feed(); lcd_sends = 0;
	pass("draw", (unsigned)(w * h) * 17 / 100 + (p == strip && !app_full ? at_speed(cost("DRAW", 9000) * (unsigned)h / 20) : 0)); /* sending; a scene working it out */
	jumps = 0; /* the letters are in there */
}
/* A picture is drawn from top to bottom, and beside a song in pieces: below the last of them it is still the one before. That counts neither as right
 * nor as wrong, but only for as long as each row gets its turn, once in 300 ms */
static int to_come(int y) { return y >= down_to[0] && now_us - row_us[y] <= 300000; }
/* REDRAW=1: parts are drawn one by one; what stays on the screen for a second and a half must be what a full redraw gives. What changes meanwhile, as a
 * number that runs, is only late: that may be so for three times as long. A minute or a message may be over at any time, also while something moves, and
 * then the title line is drawn by itself: so what a scene has in there for a moment only has to be drawn over by the program, whether it has been on the
 * screen or not (owed). Photos does that when a photo is complete.
 * A star that runs is nowhere for so long. So the third time in a row that anything is wrong where it runs is one too many: round the headphones, and
 * with REDRAW=2 in the Clock. The first one is where clock_ms() has it: so its rows are made anew for the times at which they were made */
int sim_photo_waits(void);
int sim_leaf(void);
extern const struct app app_photos, app_shelf, app_bookshelf, app_clock, app_clip, app_books;
/* A piece of any size may be drawn anew: the rings of light from a socket have some that end in the middle of letters (plugs_tick()). Drawn alone it has to be
 * what it is in the whole page. Nothing moves meanwhile, but what has to be read for the first time takes some: so a second and a third try count, too.
 * known: the whole is there already. 0 = it is the same, or so many pixels are not */
void draw_box(int x, int y, int w, int h);
static int differs(int x, int y, int w, int h, int known)
{
	static uint16_t whole[LCD_H][LCD_W];
	uint64_t now = now_us;
	int bad = 1, x1 = 0, y1 = 0;
	pieces_seen++;
	for (int i = 0; i < 3 && bad; i++, known = 0) {
		if (!known) {
			draw_box(0, 0, LCD_W, LCD_H);
			memcpy(whole, fb, sizeof(fb));
			now_us = now;
		}
		memcpy(fb, whole, sizeof(fb));
		for (int k = y; k < y + h; k++) memset(&fb[k][x], 0x55, (size_t)w * 2);
		draw_box(x, y, w, h);
		now_us = now;
		bad = 0;
		for (int k = y; k < y + h; k++) for (int l = x; l < x + w; l++) if (fb[k][l] != whole[k][l] && !bad++) x1 = l, y1 = k;
	}
	if (!bad) return 0;
	if (getenv("BAD")) { char n[300]; snprintf(n, sizeof(n), "%s.want.ppm", getenv("BAD")); shot(getenv("BAD")); memcpy(fb, whole, sizeof(fb)); shot(n); }
	printf("%d,%d to %d,%d drawn alone: %d pixels are different, from %d,%d on\n", x, y, x + w, y + h, bad, x1, y1);
	return bad;
}
static int dice(int sides) /* not rand(), which the keys and the card have: theirs stay the same whether pages are looked at or not */
{
	static uint32_t is;
	if (!is) is = (uint32_t)now_us | 1;
	return (int)((is = is * 1664525u + 1013904223u) >> 16) % sides;
}
static void in_pieces(void) /* now and then, parted anywhere */
{
	int cut = 1 + dice(LCD_W - 1);
	if (differs(0, 0, cut, LCD_H, 0) || differs(cut, 0, LCD_W - cut, LCD_H, 1)) fail("a piece of the page is not the same as in the whole");
}
static void every_piece(void) /* the step `pieces`: parted at every column, at every row, and boxes of any size. A line for each that is different */
{
	int bad = differs(0, 0, LCD_W, LCD_H, 0) > 0;
	for (int x = 1; x < LCD_W; x++) bad += (differs(0, 0, x, LCD_H, 1) > 0) + (differs(x, 0, LCD_W - x, LCD_H, 1) > 0);
	for (int y = 1; y < LCD_H; y++) bad += (differs(0, 0, LCD_W, y, 1) > 0) + (differs(0, y, LCD_W, LCD_H - y, 1) > 0);
	for (int i = 0; i < 300; i++) {
		int x = dice(LCD_W), y = dice(LCD_H);
		bad += differs(x, y, 1 + dice(LCD_W - x), 1 + dice(LCD_H - y), 1) > 0;
	}
	wants_pieces = 0;
	if (bad) { printf("%d pieces; ", bad); fail("a piece of the page is not the same as in the whole"); }
}

void sim_settled(void (*redraw)(void), int moves) /* 1: the picture of the player is left out; 2: all but the title line; 3: the small bars on Home. 4: a star runs round the headphones */
{
	static uint16_t was[LCD_H][LCD_W], before[LCD_H][LCD_W];
	static uint8_t wrong[LCD_H][LCD_W]; /* three for each time in a row, or one if it has changed */
	static uint16_t star[40][LCD_W];
	static uint32_t t, every = 120;
	static int astray;
	int making = moves == 2 && app == &app_photos && sim_photo_waits(); /* a redraw begins its rows anew, and those of a large photo take a quarter of a second */
	int bad = 0, x1 = 0, y1 = 0, passed = 0, early = clock_ms() - t < (making ? 2500 : every) + (half_drawn() ? 150 : 0); /* what moves may be half drawn nearly always */
	if (wants_pieces) { memcpy(was, fb, sizeof(fb)); still = 1; every_piece(); still = 0; memcpy(fb, was, sizeof(fb)); }
	if (!getenv("REDRAW") || (early && (!drew || moves == 1 || making)) || (app == &app_books && sim_leaf())) return; /* the last: two pages are in sight */
	memcpy(was, fb, sizeof(fb));
	still = 1;
	uint64_t now = now_us;
	for (int y = 68; moves == 4 && y < 108; y++) {
		for (int i = 0; i < 3 && (i ? now_us != made_us[y] : y == 68 || made_us[y] != made_us[y - 1]); i++) { /* again if a part of the system had to be read: that took time */
			now_us = made_us[y];
			redraw();
		}
		memcpy(star[y - 68], fb[y], sizeof(star[0]));
	}
	now_us = now;
	if (!moves && !early && tele[6] != 4 && tests % 4 == 0) /* the page of a recording is drawn by its own program */
		in_pieces();
	redraw(); still = 0;
	drew = 0;
	if (moves == 1 || moves == 2) memcpy(fb[VIZ_TOP], was[VIZ_TOP], (size_t)((moves > 1 ? LCD_H : VIZ_END) - VIZ_TOP) * sizeof(fb[0]));
	for (int y = 98; moves == 3 && y < 122; y++) memcpy(&fb[y][9], &was[y][9], 19 * sizeof(fb[0][0]));
	if (moves == 4) memcpy(fb[68], star, sizeof(star));
	for (int y = 0; y < HDR_H; y++) for (int x = 0; x < LCD_W; x++) owed[y][x] |= fb[y][x] != was[y][x];
	if (early) { memcpy(fb, was, sizeof(fb)); return; }
	every = 90 + every * 7 % 61; /* not in step with anything that moves */
	if (clock_ms() - t > 400 || (moves == 2 && app == &app_photos && sim_photo_waits())) memset(wrong, 0, sizeof(wrong));
	t = clock_ms();
	for (int y = 0; y < LCD_H; y++) {
		if (to_come(y)) {
			passed |= memcmp(fb[y], was[y], sizeof(fb[y])) != 0;
			memcpy(fb[y], was[y], sizeof(fb[y]));
			continue;
		}
		for (int x = 0; x < LCD_W; x++) {
			int right = fb[y][x] == was[y][x] && !(y < HDR_H && owed[y][x]);
			wrong[y][x] = right ? 0 : (uint8_t)(wrong[y][x] + (was[y][x] == before[y][x] ? 3 : 1));
			if (wrong[y][x] > 42 && !bad++) x1 = x, y1 = y;
		}
	}
	memcpy(before, was, sizeof(before));
	int first = moves == 4 ? 68 : HDR_H, rows = moves == 4 ? 40 : app == &app_clock && atoi(getenv("REDRAW")) > 1 ? 60 : 0; /* there a star runs */
	astray = memcmp(fb[first], was[first], (size_t)rows * sizeof(fb[0])) ? astray + 1 : passed ? astray : 0;
	if (astray > 2 && !bad++) y1 = first;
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
int sim_part(void) /* files.c, libapp.c, usbdisk.c: NOPART=n or n-m: from the first button on the nth part of the program cannot be read, or what begins the drives, the nth to the mth time */
{
	static int nth;
	read_part();
	const char *no = getenv("NOPART"), *to = no ? strchr(no, '-') : 0;
	return !no || !pressed || ++nth < atoi(no) || nth > atoi(to ? to + 1 : no); /* those of the start do not count: Steps begins there */
}
/* Ten seconds of work without a look at the clock, or for a single piece of a page: on the player the watchdog would have ended that long ago */
static void hangs(int sig)
{
	static uint64_t then;
	(void)sig;
	if (then == now_us + pieces_seen) { __sanitizer_print_stack_trace(); fail("it hangs"); }
	then = now_us + pieces_seen;
}
void sim_work(unsigned us) { if (!still) pass("work", at_speed(us * cost("WORK", 100) / 100)); } /* a program works something out: see SPENT() in photos.c */
/* knock:MS: the card has no contact for so long, whatever the player does meanwhile, and has to be started anew then. As sd.c has it: a card that gives
 * no answer is asked again for 150 ms. If it is back by then, and was there less than two seconds ago, nobody notices; if not, it fails, and from then
 * on at once */
static int knock_over(void)
{
	if (!knocked || now_us < knocked) return 0;
	knocked = 0;
	return card_in = 1;
}
static int survives(void)
{
	uint64_t t = now_us;
	if (!knocked) return 0;
	if (!silent_t) silent_t = now_us;
	if (now_us < silent_t + 150000) spend("silent", (unsigned)(silent_t + 150000 - now_us));
	if (t - well_t > 2000000 || !knock_over()) { spend("silent", 10000); return 0; }
	spend("start", 55000);
	return started = 1;
}
int sd_here(void)
{
	if (jolt) knock(jolt);
	if (!started && !survives()) return 0;
	well_t = now_us;
	return 1;
}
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
	knock_over();
	starting = started = img && card_in;
	spend("start", 8000);
	if (!started) return starting = 0, 6; /* none there, or pulled out meanwhile */
	for (int i = 0; i < 2; i++) { /* as sd.c, until the card is ready */
		for (int k = 0; k < 20; k++) { now_us += 1170; wdt_feed(); }
		player_fill();
	}
	starting = 0;
	sd_id = 0;
	for (const char *s = img_name; *s && *s != '#'; s++) sd_id = sd_id * 31 + (uint8_t)*s;
	fseeko(img, 0, SEEK_END);
	front = (uint32_t)strtoul(getenv("FAR") ? getenv("FAR") : "0", 0, 10);
	uint64_t s = (uint64_t)ftello(img) / 512 + front;
	sd_sectors = s > 0xffffffff ? 0xffffffff : (uint32_t)s;
	sd_locked = read_only > 1;
	return 0;
}
static int card_ok(uint32_t n)
{
	static int c;
	if (starting) fail("a card is used while it is being started");
	used_at = now_us;
	spend("card", cost("SECTOR", 1000) + n * cost("SECTORS", 60));
	int away = knocked != 0, fails = err_once && !--err_once;
	if (fails && --err_row > 0) err_once = 1;
	if ((started || survives()) && !fails && !(err_every && ++c % err_every == 0)) return well_t = now_us, 1;
	if (!away) spend("failed", 200000);
	sd_errors++;
	return 0;
}
/* OVER: the sectors that lie over those of the image, found by their number */
static struct over { uint32_t at; uint8_t b[512]; } **over_it_all;
static uint32_t over_room, over_n;
static struct over **over_find(uint32_t l)
{
	uint32_t i = l * 2654435769u & (over_room - 1);
	while (over_it_all[i] && over_it_all[i]->at != l) i = (i + 1) & (over_room - 1);
	return &over_it_all[i];
}
static void over_put(uint32_t l, const void *b)
{
	if (over_n * 2 >= over_room) {
		struct over **old = over_it_all;
		uint32_t n = over_room;
		over_room = n ? 2 * n : 4096;
		over_it_all = calloc(over_room, sizeof *old);
		for (uint32_t i = 0; i < n; i++) if (old[i]) *over_find(old[i]->at) = old[i];
		free(old);
	}
	struct over **o = over_find(l);
	if (!*o) over_n++, *o = malloc(sizeof **o), (*o)->at = l;
	memcpy((*o)->b, b, 512);
}
static FILE *over_file(void) /* 0 = the card is only what is in its image */
{
	static FILE *f;
	const char *name = getenv("OVER");
	struct over o;
	if (f || !name) return f;
	if (!(f = fopen(name, "a+b"))) abort();
	rewind(f);
	while (fread(&o, sizeof o, 1, f) == 1) over_put(o.at, o.b);
	return f;
}
static int card_get(uint32_t l, uint32_t n, void *b)
{
	fseeko(img, (off_t)l * 512, SEEK_SET);
	if (fread(b, 512, n, img) != n) return 1;
	for (uint32_t i = 0; over_file() && over_n && i < n; i++) {
		struct over **o = over_find(l + i);
		if (*o) memcpy((uint8_t *)b + i * 512, (*o)->b, 512);
	}
	return 0;
}
/* Zeros where there are zeros already: left out, so that the image of a huge file stays small. */
static int hole(uint32_t l, uint32_t n, const char *b)
{
	static char there[65536];
	if (!n || n > 128 || b[0] || memcmp(b, b + 1, n * 512 - 1)) return 0;
	return !card_get(l, n, there) && !memcmp(there, b, n * 512);
}
/* What a card that lies has in its memory: the last sectors that were written, wherever they belong */
static struct in_it { uint32_t at; uint8_t is[512]; } *in_it;
static uint32_t in_it_n;
static void keep_it(uint32_t at, const void *b)
{
	uint32_t most = cost("KEEP", 0);
	if (!most) return;
	if (!in_it && !(in_it = calloc(most, sizeof(*in_it)))) abort();
	in_it[in_it_n % most].at = at + 1;
	memcpy(in_it[in_it_n++ % most].is, b, 512);
}
/* FAR: the first sector of all. It has the list of partitions that is in the image, or one that says that all of the image is one */
static void first_of_all(uint8_t *b)
{
	uint32_t at, size = sd_sectors - front;
	if (card_get(0, 1, b)) abort();
	if (b[0] == 0xeb || b[0] == 0xe9) { /* a file system begins like that */
		int exfat = !memcmp(b + 3, "EXFAT", 5);
		memset(b, 0, 510);
		b[450] = exfat ? 7 : 12;
		memcpy(b + 458, &size, 4);
	}
	for (uint8_t *e = b + 446; e < b + 510; e += 16)
		if (e[4]) memcpy(&at, e + 8, 4), at += front, memcpy(e + 8, &at, 4);
}
/* ..and the others in front of the image: zeros, and what has been written there, which is kept only here. They are counted from the other end */
static int in_front(uint32_t l, uint32_t n, uint8_t *b, const uint8_t *from)
{
	uint32_t here = front - l < n ? front - l : n;
	if (!card_ok(here) || (from && read_only)) return 1;
	for (uint32_t i = 0; i < here; i++) {
		if (from) { over_put(~(l + i), from + i * 512); continue; }
		struct over *o = over_n ? *over_find(~(l + i)) : 0;
		memset(b + i * 512, 0, 512);
		if (o) memcpy(b + i * 512, o->b, 512);
		else if (!(l + i)) first_of_all(b);
	}
	if (here == n) return 0;
	return from ? sd_write(front, n - here, from + here * 512) : sd_read(front, n - here, b + here * 512);
}
int sd_read(uint32_t l, uint32_t n, void *b)
{
	if (l < front) return in_front(l, n, b, 0);
	l -= front;
	if (bad_sector && bad_sector - l < n && !err_once) err_once = 1;
	if (!card_ok(n)) return 1;
	if (unreadable("HOLE", l, n)) { spend("failed", 200000); sd_errors++; return 1; }
	int hidden = fake_at && l && !(l % fake_at) && cost("HIDE", 0);
	if (fake_at) l %= fake_at;
	int e = card_get(l, n, b);
	if (hidden) memset(b, 0, 512);
	uint32_t most = cost("KEEP", 0);
	for (uint32_t i = 0; in_it && i < n; i++)
		for (uint32_t k = 0; l + i >= lost_from && k < most && k < in_it_n; k++) {
			const struct in_it *is = &in_it[(in_it_n - 1 - k) % most];
			if (is->at == l + i + 1) { memcpy((uint8_t *)b + i * 512, is->is, 512); break; }
		}
	return e;
}
static void take_down(const char *file, FILE **o, uint32_t at, uint32_t n, const void *b)
{
	if (!getenv(file) || (!*o && !(*o = fopen(getenv(file), "wb")))) return;
	for (uint32_t i = 0; i < n; i++) { uint32_t l = at + i; fwrite(&l, 4, 1, *o); fwrite((const char *)b + i * 512, 512, 1, *o); }
	if (fflush(*o)) fail("the computer has no room for the list of what was written");
}
int sd_write(uint32_t l, uint32_t n, const void *b)
{
	static FILE *o;
	if (l < front) return in_front(l, n, 0, b);
	l -= front;
	card_writes++;
	if (pull_at && !--pull_at) card_in = started = 0, pcdisk_lost();
	if (swap_at && !--swap_at) { fclose(img); img = fopen(img_name = swap_to, "r+b"); if (!img) abort(); started = 0; }
	if (bad_write && !--bad_write) err_once = 1;
	if (!card_ok(n) || read_only) return 1;
	spend("write", n * cost("WRITE", 4000) + cost("EACH", 0));
	static uint64_t stalled;
	if (cost("STALL", 0) && now_us - stalled > 3000000) { spend("stall", cost("STALL", 0) * 1000); stalled = now_us; }
	if (!started) return 1; /* exchanged meanwhile */
	int cut = cut_at && !--cut_at;
	if (cut) n /= 2;
	if (fake_at) l %= fake_at;
	for (uint32_t i = 0; lost_from < ~0u && i < n; i++) keep_it(l + i, (const uint8_t *)b + i * 512);
	if (l >= lost_from) return 0;
	take_down("WLOG", &o, l, n, b);
	take_down("BOTHLOG", &both, l, n, b);
	if (hole(l, n, b)) return 0;
	if (over_file()) {
		for (uint32_t i = 0; i < n; i++) {
			over_put(l + i, (const uint8_t *)b + i * 512);
			fwrite(*over_find(l + i), sizeof(struct over), 1, over_file());
		}
		if (fflush(over_file())) fail("the computer has no room for what was written");
	} else {
		into_image(img, l, n, b);
	}
	if (cut) cuts();
	return 0;
}
int sd_flow(uint32_t l, uint32_t n, void *b, int write) { return write ? sd_write(l, n, b) : sd_read(l, n, b); }
int sd_end(void) { return 0; }
static uint32_t rate = 44100;
static int (*hook)(void);
void audio_init(void) { for (int i = 0; maker() && i < 59; i++) delay(10); }
/* The queue of audio.c, played by the clock. */
static struct { const uint8_t *p; uint32_t n, sum; char song[60]; } q[AUDIO_BUFS], over; /* over: the last one that was played, which the channel may still have; song: the one that begins there */
static int running;
int audio_n, audio_most, audio_ending;
static uint32_t sum_of(const void *p, uint32_t n) { uint32_t h = 1; for (const uint32_t *w = p; n; n -= 4) h = h * 31 + *w++; return h; }
static void intact(const void *p, uint32_t n, uint32_t sum) { if (p && sum_of(p, n) != sum) fail("a buffer was filled while it was queued"); }
static uint64_t ends, silent; /* when q[0] is over, and the one before */
/* EAR=FILE: all that is heard, sample by sample, and the silence between, two seconds of it at most */
static uint64_t ear_t, eared; /* so many samples */
static void ear(const void *p, uint32_t n)
{
	static FILE *o;
	eared += n / 4;
	if (!getenv("EAR") || (!o && !(o = fopen(getenv("EAR"), "wb")))) return;
	if (p) fwrite(p, 1, n, o);
	else while (n--) putc(0, o);
	fflush(o);
}
static uint64_t len(uint32_t n) { return (uint64_t)n / 4 * 1000000 / rate; }
/* With EAR, too: with which of these samples a song begins, and when that is, and where the sound is stopped or runs out; and the step "heard": how many
 * there have been until now */
static void begins(void)
{
	if (audio_n && *q[0].song && getenv("EAR")) printf("begins %llu at %u: %s\n", (unsigned long long)eared, (unsigned)((ends - len(q[0].n)) / 1000), q[0].song);
	*q[0].song = 0;
}
uint32_t audio_left(void) { return running && audio_n && ends > now_us ? (uint32_t)((ends - now_us) * rate / 1000000) * 4 : 0; }
static void so_far(void)
{
	uint64_t left = audio_left() / 4, all = running && audio_n ? q[0].n / 4 : 0;
	printf("heard %llu at %u\n", (unsigned long long)(eared + (left < all ? all - left : 0)), clock_ms());
}
/* The channel holds one piece in reserve: come later than that and it plays it again. */
static void late(void)
{
	if (running && audio_n > 1 && now_us >= ends + len(q[1].n)) {
		gap("a piece twice", 60);
		ends = now_us - len(q[1].n);
	}
}
uint32_t sim_pieces; /* so many have been heard to their end: main.c asks */
static void move_up(void)
{
	extern const struct app app_pulse;
	late();
	while (running && audio_n && now_us >= ends) {
		intact(q[0].p, q[0].n, q[0].sum);
		intact(over.p, over.n, over.sum);
		over = q[0];
		sim_pieces++;
		silent = ear_t = ends;
		ear(over.p, over.n);
		for (uint32_t i = 0; i < over.n / 2; i += 7)
			if (abs(((const int16_t *)(const void *)over.p)[i]) > 300) aloud = clock_ms();
		memmove(q, q + 1, sizeof q - sizeof *q);
		if (--audio_n) ends += len(q[0].n), begins();
		else if (!audio_ending && (song.fill || song.pos < song.end || app == &app_pulse || app == &app_clip || (chime_n >= 0 && chime_which == SND_OWN))) { /* else the song is over, and a key still has work to do */
			if (getenv("EAR")) printf("stopped %llu\n", (unsigned long long)eared);
			gap("a gap", 300);
		}
	}
}
void audio_pump(void)
{
	thought();
	pumping++;
	do move_up(); while (running && audio_n < (audio_ending ? 2 : audio_most) && ((!no_room && player_pump()) || chime_pump()));
	pumping--;
}
static void begin(void)
{
	if (getenv("GAPLOG") && silent) printf("silent for %u ms\n", (unsigned)((now_us - silent) / 1000)), change_of_songs();
	if (ear_t) ear(0, (uint32_t)((now_us - ear_t < 2000000 ? now_us - ear_t : 2000000) * rate / 1000000) * 4);
	running = 1;
	ends = now_us + len(q[0].n);
	back_at = dac_from = now_us;
	begins();
}
void audio_halt(void) /* it goes on there afterwards, but not with a piece that is nearly over */
{
	late();
	so_loud();
	uint32_t left = running && audio_n && ends > now_us ? (uint32_t)((ends - now_us) * rate / 1000000) * 4 : 0;
	if (running && audio_n) ear(q[0].p, left < q[0].n ? q[0].n - left : 0), ear_t = now_us;
	if (running && audio_n && getenv("EAR")) printf("stopped %llu\n", (unsigned long long)eared);
	if (running && left < q[0].n) q[0].p += q[0].n - left, q[0].n = left;
	while (running && audio_n && q[0].n < 512) {
		if (audio_n > 1 && !*q[1].song) strcpy(q[1].song, q[0].song);
		memmove(q, q + 1, sizeof q - sizeof *q), audio_n--;
	}
	if (audio_n) q[0].sum = sum_of(q[0].p, q[0].n);
	over.p = 0; /* the channel has stopped */
	running = 0;
}
void audio_drop(void) { audio_halt(); audio_n = audio_ending = 0; }
static int starts, opened; /* the output; a song, and nothing of that has been queued yet */
static uint32_t last_of; /* the samples of the song that is over: what is left of it, and silence, adds none */
void audio_last(void) { audio_ending = 1; }
void audio_start(uint32_t hz, int middle)
{
	(void)middle;
	if (hz && !audio_divider(hz)) abort(); /* 0: not known yet */
	rate = hz; audio_drop(); audio_most = AUDIO_BUFS - 2; starts = 1;
	if (getenv("SONGS") && chime_n < 0) printf("song %s\n", player_title);
}
void audio_resume(uint32_t hz) { (void)hz; if (audio_n) begin(); }
static void so_loud(void)
{
	if (running && now_us - dac_from >= 1000 && dac > loudest) loudest = dac;
	dac_from = now_us;
}
void audio_volume(uint32_t v) { so_loud(); dac = (int)v; }
int audio_queue(const void *p, uint32_t n)
{
	if (n > AUDIO_BYTES || n & 3) abort();
	if (running && !pumping) {
		uint64_t was = now_us - back_at;
		if (was > longest) longest = was;
		if (was > cost("AWAY", 1000000) * 1000ull) { char s[60]; sprintf(s, "%u ms away", (unsigned)(was / 1000)); went_to(s, (unsigned)(was / 1000)); }
	}
	extern const struct app app_videos, app_pulse;
	int own = app == &app_videos ? cost("DECODE", 6000) / 10 : app == &app_pulse ? cost("PULSE", 6000) : 0; /* a film's is simple, and Pulse makes its own */
	if (own) {
		unsigned us = at_speed(own);
		pass("decode", us);
		effort.time[DECODING] += us * 96;
	}
	uint64_t t0 = now_us;
	for (wdt_feed(); running && audio_n >= audio_most; now_us += 200, wdt_feed())
		if (hook && hook()) { audio_halt(); return -1; }
	audio_idle += (uint32_t)(now_us - t0) * 96;
	effort.time[RESTING] += (uint32_t)(now_us - t0) * 96;
	if (!pumping && hook && hook()) { audio_halt(); return -1; }
	if (!n) { if (!pumping) back_at = now_us; return 0; }
	effort.sound += (uint32_t)len(n) * 96;
	for (int i = 0; i < audio_n; i++) if (q[i].p < (const uint8_t *)p + n && q[i].p + q[i].n > (const uint8_t *)p) fail("a buffer was filled while it was queued");
	int joins = opened && !starts && chime_n < 0 && song.samples && song.samples != last_of && song.samples == song.played; /* right behind the one before; and not the silence behind the last one */
	if (joins && getenv("SONGS")) printf("song %s\n", player_title);
	if (joins && getenv("GAPLOG")) {
		uint64_t left = running && ends > now_us ? ends - now_us : 0;
		for (int i = 1; running && i < audio_n; i++) left += len(q[i].n);
		printf("joined, %u ms before the other one was over\n", (unsigned)(left / 1000));
		change_of_songs();
	}
	snprintf(q[audio_n].song, sizeof q->song, "%s", (joins || starts) && chime_n < 0 && song.path && song.samples == song.played ? strrchr(song.path, '/') + 1 : "");
	if (joins || starts) opened = starts = 0;
	int fresh = running && !audio_n;
	q[audio_n].p = p; q[audio_n].sum = sum_of(p, n); q[audio_n++].n = n; queued++; sounded();
	if (getenv("PCM")) { static FILE *o; if (!o) o = fopen(getenv("PCM"), "wb"); fwrite(p, 1, n, o); fflush(o); }
	if (fresh || (!running && audio_n >= 2)) begin();
	if (!pumping) back_at = now_us;
	step();
	return 0;
}
/* BLITLOG=FILE: the time in microseconds (8 bytes), x, y, w and h (2 each), is there sound? (4), left and right as heard now (2 each), the pixels */
static void blitlog(int x, int y, int w, int h, const uint16_t *p)
{
	static FILE *o;
	if (!app_full || program_in != APP_VIDEOS || !getenv("BLITLOG") || (!o && !(o = fopen(getenv("BLITLOG"), "wb")))) return;
	struct { uint64_t t; int16_t at[4]; int32_t on; int16_t lr[2]; } r = { now_us, { (int16_t)x, (int16_t)y, (int16_t)w, (int16_t)h }, running && audio_n, { 0, 0 } };
	if (r.on) {
		int64_t left = (int64_t)(ends - now_us) * (int64_t)rate / 1000000, i = (int64_t)q[0].n / 4 - 1 - left;
		memcpy(r.lr, (const int16_t *)(const void *)q[0].p + 2 * (i < 0 ? 0 : i >= (int64_t)q[0].n / 4 ? (int64_t)q[0].n / 4 - 1 : i), 4);
	}
	fwrite(&r, sizeof r, 1, o);
	fwrite(p, 2, (size_t)(w * h), o);
	fflush(o);
}
const void *audio_playing(uint32_t *n) { static const uint8_t none[AUDIO_BYTES]; *n = audio_n ? q[0].n : 0; return audio_n ? q[0].p : none; }
void audio_stop(void) { audio_ending = 1; if (audio_n && !running) begin(); while (running && audio_n) { now_us += 200; wdt_feed(); } audio_ending = 0; audio_drop(); }
void audio_set_wait_hook(int (*h)(void)) { hook = h; if (h) opened = 1; else last_of = song.samples; }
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
static void looked_now(void)
{
	if (now_us - looked > alone) alone = (unsigned)(now_us - looked);
	looked = now_us;
}
int adc_done(void)
{
	looked_now();
	return !deaf && nmic == 2 && now_us >= mic_full;
}
int adc_queue(void *b, uint32_t n)
{
	if (nmic == 2) {
		while (!adc_done()) now_us += 100;
		if (now_us - mic_full > unready) unready = (unsigned)(now_us - mic_full);
		mic[0] = mic[1], nmic = 1;
		for (mic_full += mic_len(mic[0].n); now_us >= mic_full; mic_full += mic_len(mic[0].n)) {
			heard_n += mic[0].n / 4;
			printf("the microphone was not heard at %u ms\n", clock_ms());
		}
	}
	mic[nmic].p = b, mic[nmic++].n = n;
	if (nmic == 1) mic_full = now_us + mic_len(n);
	for (uint32_t i = 0; i < n / 4; i++) ((uint32_t *)b)[i] = (uint32_t)(!getenv("MIC") ? rand() % 9000 - 4500 : atoi(getenv("MIC")) > 1 ? voice(heard_n++) + (*getenv("MIC") > '2' ? rand() % 2401 - 1200 : 0) : (int)heard_n++) << 16;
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
static double lies[3] = { 0.12, -0.35, 0.93 }; /* what the earth is to it, in its own order */
static uint64_t shaken; /* until then */
static void shake(int ms) { shaken = now_us + (unsigned)ms * 1000u; }
static void hold(const char *w)
{
	double a = atof(w) * M_PI / 180, to[3] = { sin(a), cos(a), 0 }; /* right, down, back */
	if (!strcmp(w, "flat")) to[0] = to[1] = 0, to[2] = 1;
	for (int k = 0; k < 3; k++) lies[abs(tilt_order[k]) - 1] = tilt_order[k] < 0 ? -to[k] : to[k];
}
static void feel(void)
{
	static int16_t *all;
	static size_t n;
	static uint64_t last;
	static const int rate[] = { [6] = 16000 }; /* microseconds from one sample to the next */
	const char *name = getenv("WALK");
	const double *g = lies;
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
		if (now_us < shaken) v += 4096 * 3 * sin((double)now_us / 1e6 * 6.2832 * (4.5 + k) + k);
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
	if ((int32_t)(n - air_made) < 0) n = air_made; /* sim_settled() has turned back the clock: what has been heard meanwhile stays */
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
void power_restart(void)
{
	if (sim_record.how == REPAIRED) printf("for the storage, %s, %u\n", sim_record.fault[1] & IN_THE_DARK ? "in the dark" : "in the light", sim_record.fault[1] & 255);
	ended(sim_starts[0] == START_WHOLE ? "RESTART INTO A NEW VERSION" : "RESTART");
	exit(0);
}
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
	char s[200], how[24];
	rtc_save(s, sizeof s, now + (by_alarm && !anew ? next + 1 : off > 0 ? off : 0), (came || (anew && rtc.came)) && !rtc_signless); /* it takes a second to start */
	setenv("RTC", s, 1);
	setenv("WOKEN", anew ? (*sim_reg(WOKEN) & 16 ? "0x10" : "0") : restarts ? "0" : by_alarm ? "0x10" : "1", 1);
	snprintf(how, sizeof how, "%d:%u", anew ? (int)sim_record.how : restarts && by_alarm ? RUNG : OFF, anew ? sim_record.fault[1] : 0);
	setenv("LASTHOW", how, 1);
	if (usb) setenv("USB", "1", 1); else unsetenv("USB");
	bt_remember();
	if (fm_reg[2] & 1) setenv("CHIP", "1", 1); else unsetenv("CHIP"); /* the radio's goes on through a restart */
	char memory[2 * sizeof(steps) + 1] = "";
	for (size_t i = 0; anew && i < sizeof(steps); i++) sprintf(memory + 2 * i, "%02x", ((uint8_t *)&steps)[i]);
	setenv("STEPS", memory, 1);
	snprintf(s, sizeof s, "%llu%s", (unsigned long long)(felt_from + now_us + (uint64_t)(off > 0 && !anew ? off : 0) * 1000000), sensor_gone ? " gone" : "");
	setenv("WALKED", s, 1);
	char pages[12 * 32] = "";
	for (uint32_t i = 0; i < gone_n; i++) sprintf(pages + strlen(pages), "%u,", gone[i]);
	setenv("GONE", pages, 1); /* gone:N: no new start helps */
	if (img) fclose(img);
	keep();
	setitimer(ITIMER_VIRTUAL, &(struct itimerval){ 0 }, 0); /* these two go on through a new start, and until main() has come so far nobody hears them */
	setitimer(ITIMER_PROF, &(struct itimerval){ 0 }, 0);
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
	if (script && getenv("LIFE")) {
		int anew = !strncmp(how, "RESTART", 7);
		unsigned t = clock_ms(), off = t % 7 ? 2 + t % 50 : t % 200000; /* mostly for a moment, now and then for a day or two */
		char *left;
		if (!strncmp(script, "rest:", 5)) off = (unsigned)atoi(script + 5);
		printf("life\t%s at %u ms, off for %u s, %u gaps, %s ", how, t, anew ? 0 : off, gaps, ymd(rtc_date(rtc_count(now_us))));
		printf("%s, ", hms(rtc_time(rtc_count(now_us))));
		printf("the chip comes at %s\n", rtc.held[RTC_CTL] & 2 ? hms(rtc.held[RTC_ALARM]) : "no time");
		if (asprintf(&left, "wait:3500,%s", script) < 0) abort();
		again(left, anew ? 5 : off, anew);
	}
	if (script && !strncmp(script, "off:", 4)) {
		printf("%s at %u ms, %d checks\n", how, clock_ms(), tests);
		const char *off = strsep(&script, ",") + 4;
		again(script ? script : "", strcmp(off, "empty") ? atoll(off) : -1, 0);
	}
	if (script && !strncmp(script, "anew", 4) && !strcmp(how, "RESTART")) {
		char left[12];
		printf("%s at %u ms, %d checks\n", how, clock_ms(), tests);
		strsep(&script, ",");
		snprintf(left, sizeof left, "%u", sim_starts[0]);
		setenv("STARTS", left, 1);
		snprintf(left, sizeof left, "%u", sim_starts[STARTS_NOTE]);
		setenv("NOTE", left, 1);
		again(script ? script : "", 5, 1);
	}
	printf("%s\n", how);
	exit(stress_end ? 4 : 0);
}
void power_off(void) /* the clock's part of it is as in power.c */
{
	if (speaker()) fail("switched off with the speaker on");
	rung = (alarm_look() & (RING_ALARM | RING_SOON)) != 0;
	ended(rung ? "RESTART" : "POWER OFF");
	exit(0);
}
/* NOTES=FILE: what a trial has left in the decoders' memory, for the computer */
void power_recovery(void)
{
	FILE *f = getenv("NOTES") ? fopen(getenv("NOTES"), "wb") : 0;
	if (f && (fwrite(codec_mem, CODEC_MEM, 1, f) != 1 || fclose(f))) abort();
	if (sim_trial.end) printf("trial %d after %d buttons: ", sim_trial.end, sim_trial.at);
	ended(*sim_reg(WOKEN) >> 30 & 1 ? "USB RECOVERY" : "USB RECOVERY WITHOUT USB");
	exit(0);
}
void power_into(int how)
{
	char s[40];
	snprintf(s, sizeof s, "REBOOT INSTALLED, LASTHOW=%d:%u", how, sim_record.fault[1]);
	ended(how == ORIGINAL ? "REBOOT STOCK" : s);
	exit(0);
}
/* sim IMAGE get /card/path: the file to standard output.
 * sim IMAGE ls: every folder and file on the card, with size and checksum; ends with 1 if one cannot be read. TIMES=1: not read, but with
 * its date and time as they are in the folder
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
		if (getenv("TIMES")) { printf("%s %llu %04x%04x\n", path, (unsigned long long)i.fsize, i.fdate, i.ftime); continue; }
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
static void maker_shows(int theme);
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
	if (c > 4 && (!strcmp(v[2], "name") || !strcmp(v[2], "move"))) { /* what is there gets this name, as if it had been typed (nameapp.c), or goes into this folder */
		static struct job j = { .what = JOB_NAME }; DIR d;
		int moves = v[2][0] == 'm';
		nand_init();
		store_mount(CARD);
		store_mount(OWN);
		strcpy(file_dir, v[3]);
		strcpy(file_name, path_name(file_dir));
		path_up(file_dir);
		strcpy(j.to, v[4]);
		j.clusters = to_sum(&j);
		j.card = sd_id;
		j.place[0] = NONE;
		if (f_opendir(&d, file_dir)) return 1;
		while (j.place[0] == NONE && !f_readdir(&d, &fno) && *fno.fname)
			if (!strcmp(fno.fname, file_name)) { j.place[0] = f_place(&d); j.folder = (fno.fattrib & AM_DIR) != 0; }
		memcpy(scratch, &j, sizeof(j));
		app_page = moves ? PAGE_FILE + JOB_MOVE : JOB_GO;
		battery_now = 10; /* "One moment" is drawn if it takes long */
		app_next = moves ? 0 : APP_FILES + 1;
		for (int which = moves ? APP_FILEASK : APP_NAMEJOB; which != APP_FILES; which = (app_next & 255) - 1, app_next >>= 8) { /* as the shell does it (shell/programs.c) */
			const struct app *a = sim_program(which, 0);
			a->open();
			do a->tick(); while (app_busy && app_busy != APP_OVER);
			if (which == APP_FILEASK && !app_busy) { printf("it asks\n"); return 2; }
			if (a->close) a->close();
			if (which == APP_NAMEJOB) break;
		}
		printf("%s\n", file_name);
		return app_page == JOB_MEND_HERE;
	}
	if (c > 3) return texts_all(c, v);
	script = strdup(v[2]);
	pc_there = getenv("PC") != 0;
	if (getenv("CHIP")) fm_reg[2] = 0xd201;
	sim_booted = (struct booted){ (uint32_t)cost("UPDATE", 0), ~(uint32_t)cost("UPDATE", 0), cost("INSTALLED", VERSION_NUMBER), cost("GIVENUP", 0), 0, UPDATE_PLACES };
	sim_starts[0] = cost("STARTS", 0);
	sim_starts[STARTS_NOTE] = cost("NOTE", 0);
	if (getenv("UPTIME")) { now_us = strtoull(getenv("UPTIME"), 0, 10) * 1000; wait_until = clock_ms(); }
	setvbuf(stdout, 0, _IOLBF, 0); /* in step with what goes to stderr */
	srand(getenv("SEED") ? (unsigned)atoi(getenv("SEED")) : 1);
	rtc_signless = getenv("SIGNLESS") != 0;
	rtc_long = getenv("YEAR4") != 0;
	rtc.held[RTC_CTL] = RTC_RUNS;
	rtc_restore(getenv("RTC") ? getenv("RTC") : "0 0 20014 0 0 0 0 0 0 0", now_us);
	if (getenv("CLOCK") && !getenv("RTC")) rtc_set(getenv("CLOCK"), now_us);
	if (getenv("QUALITY")) set.record = (uint8_t)atoi(getenv("QUALITY")); /* how and to where: settings.h */
	if (getenv("HOURS")) set.clock = 0; /* 24 of them, as somebody has chosen; a new player says am and pm */
	if (getenv("WOKEN")) sim_record.woken = (uint32_t)strtoul(getenv("WOKEN"), 0, 0);
	if (getenv("LASTHOW")) sscanf(getenv("LASTHOW"), "%u:%u:%hhu", &sim_last.how, &sim_last.fault[1], &sim_last.speed); /* 0:0:3 = it stopped at 144 MHz: 96 at most now */
	if (getenv("USB")) *sim_reg(WOKEN) = 1u << 30;
	const char *memory = getenv("STEPS") ? getenv("STEPS") : "";
	for (size_t i = 0; i < sizeof(steps); i++) { unsigned b = 0xa5 + (unsigned)i * 7; if (*memory) sscanf(memory + 2 * i, "%2x", &b); ((uint8_t *)&steps)[i] = (uint8_t)b; }
	for (char *p = getenv("GONE"); p && *p; p = strchr(p, ',') + 1) gone[gone_n++] = (uint32_t)strtoul(p, 0, 10);
	if (getenv("WALKED")) felt_from = strtoull(getenv("WALKED"), 0, 10), sensor_gone = strchr(getenv("WALKED"), 'g') != 0;
	kept(0);
	if (getenv("TRIAL")) left_trial(getenv("TRIAL"));
	char *names = getenv("BTNAMES") ? strdup(getenv("BTNAMES")) : 0;
	for (int i = 0; names && i < 3; i++) all_name[i] = strsep(&names, "|");
	atexit(keep);
	signal(SIGVTALRM, hangs);
	setitimer(ITIMER_VIRTUAL, &(struct itimerval){ { 10, 0 }, { 10, 0 } }, 0);
	if (maker()) maker_shows(atoi(getenv("MAKER")));
	os_main();
}
/* ---- stand-in Bluetooth module: answers the real driver byte for byte ---- */
static uint8_t rq[4096];
static unsigned rh, rt_;
static struct { uint64_t at; uint8_t op, n, d[48]; } ev[64];
static const uint8_t A1[6] = { 0x11, 0x22, 0x33, 0x44, 0x55, 0x66 }, A2[6] = { 0xaa, 0xaa, 1, 2, 3, 4 }, A3[6] = { 9, 8, 7, 6, 5, 4 };
static const uint8_t A4[6] = { 4, 4, 4, 4, 4, 4 }, A5[6] = { 5, 5, 5, 5, 5, 5 }, A6[6] = { 6, 6, 6, 6, 6, 6 }; /* with BTPAIRED=3 to 5 only */
static const uint8_t *const all[6] = { A1, A2, A3, A4, A5, A6 };
static const char *all_name[6] = { "WH-1000XM5", "JBL Flip 6 Kitchen Speaker", "Someone's phone", "Bath", "Soundcore 3", "The old car" };
static int bt_on, searching, joining, known[6];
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
static int calls; /* headphones have begun to connect by themselves, and the player does not know yet */
static uint32_t up_at; /* the module has started by then, and says so. What it is told before is lost */
static void ready(void) { linked = searching = joining = calls = 0; memset(ev, 0, sizeof ev); up_at = clock_ms() + 300; if (!mute) later(300, 0x23, "", 0); }
void bt_hw_on(void) { bt_on = 1; if (getenv("BTDEAD")) mute = 1; ready(); }
void bt_hw_off(void) /* as in bt_hw.c: for a moment it can still say something */
{
	static int within;
	if (within++) fail("Bluetooth is switched off while that is going on");
	for (uint32_t t = clock_ms(); clock_ms() - t <= 40;) spend("off", 1000), player_fill();
	within--;
	bt_on = 0; linked = 0; memset(ev, 0, sizeof ev); rh = rt_;
}
static int paired(void) { int n = 0; for (int i = 0; i < 6; i++) n += !!known[i]; return n; }
static int which(const uint8_t *a) { for (int i = 0; i < 6; i++) if (!memcmp(a, all[i], 6)) return i; return 0; }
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
	if (!bt_on || mute || (int32_t)(clock_ms() - up_at) < 0 || rand() % 100 < loss) return;
	later(5, 0, &op, 1);
	switch (op) {
	case 0x00:
		if (linked || joining) { if (!stress_end && !getenv("EVENTS") && !calls) fail("search while the module is busy"); break; }
		searching = 1;
		found(400, A3, 2, all_name[2]);
		if (!away) { found(700, A1, 4, all_name[0]); found(1100, A2, 4, all_name[1]); }
		later(9000, 4, "", 0); break;
	case 0x01: if (searching) { searching = 0; forget_op(3); forget_op(4); later(30, 4, "", 0); later(31, 4, "", 0); } break;
	case 0x03:
		if (linked || joining || searching) { if (!stress_end && !getenv("EVENTS") && !calls) fail("connect while the module is busy"); break; }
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
		for (int i = 0; i < 6; i++) if (known[i] && all[i] != A3) { uint8_t d[48] = { 1, 0 }; memcpy(d + 2, all[i], 6); int l = (int)strnlen(all_name[i], sizeof d - 8); memcpy(d + 8, all_name[i], (size_t)l); later(20 + i, 0x2a, d, 8 + l); }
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
		if (f[3] == 2 && (f[4] != 5 || known[cur])) calls = 0; /* of strangers that try it the player takes no notice */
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
/* whom the module knows, and whether the headphones are there: that lasts while the player is off (BTKNOWN), and begins with BTPAIRED=1 to 5 */
__attribute__((constructor)) static void bt_memory(void)
{
	int n = getenv("BTPAIRED") ? atoi(getenv("BTPAIRED")) : 0;
	const char *k = getenv("BTKNOWN");
	for (int i = 0; i < 6; i++) known[i] = k ? k[i + (i > 2)] == '1' : i < 2 ? i < n : i > 2 && i <= n;
	away = k && k[3] == '1';
}
static void bt_remember(void)
{
	char s[8];
	snprintf(s, sizeof s, "%d%d%d%d%d%d%d", !!known[0], !!known[1], !!known[2], !!away, !!known[3], !!known[4], !!known[5]);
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
	else if (!strcmp(t, "call")) { if (bt_on && !linked && !joining && !searching) { calls = 1; lnk(1, 5, A1); up(400, 0); } }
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

struct { uint8_t b[(8 + 128 * 160 + BOOT_NEAR * BOOT_COLOURS * 2 + 3) & ~3]; } art_boot __attribute__((aligned(4)));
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

static void maker_shows(int theme)
{
	const uint8_t *px = art_boot.b + 8;
	const uint16_t *colour = theme < BOOT_NEAR ? (const uint16_t *)(const void *)(px + sizeof(fb) / 2) + theme * BOOT_COLOURS : boot_colour[theme - BOOT_NEAR];
	for (int y = 0; y < LCD_H; y++) for (int x = 0; x < LCD_W; x++) fb[y][x] = colour[px[y * LCD_W + x]];
	PWM_DUTY = 7;
	bl = 7;
}

/* A program is read anew each time it is opened (app.c): its variables are as they were linked. The wallpaper and Music's
 * memory are gone meanwhile; whoever looks at them, or at a program that is not there, is stopped here. The same goes for the parts
 * that make covers. */
extern const struct app app_photos, app_videos, app_books, app_recorder, app_clock, app_tone, app_library, app_large, app_files, app_steps, app_pulse, app_liquid, app_radio, app_fileask, app_filejob, app_card, app_mic, app_usb, app_lang, app_charge, app_update, app_name, app_namejob, app_epub, app_recset, app_alarms, app_ring, app_about;
#define VARS(n) extern char __start_vars##n[] __attribute__((weak)), __stop_vars##n[] __attribute__((weak));
VARS(0) VARS(1) VARS(2) VARS(3) VARS(4) VARS(5) VARS(6) VARS(7) VARS(8) VARS(9) VARS(10) VARS(11) VARS(12) VARS(13) VARS(14) VARS(15) VARS(16) VARS(17) VARS(18) VARS(19) VARS(20) VARS(21) VARS(22) VARS(23) VARS(24) VARS(25) VARS(26) VARS(27) VARS(28) VARS(29) VARS(30)
VARS(_covers) VARS(_find) VARS(_jpeg) VARS(_more) VARS(_keep) VARS(_png) VARS(_viz)
extern char __start_lists[], __stop_lists[], __start_lists_end[], __stop_lists_end[], __start_brief[], __stop_brief[], __start_after_picture[], __stop_after_picture[];
#define SHADOW(p) ((char *)(((uintptr_t)(p) >> 3) + 0x7fff8000)) /* the sanitizer's notes: what may be touched */
enum { COVERS_SHARE = PROGRAMS, A_COVER, ON_SHOW = A_COVER + COVER_PARTS, COVERS, BRIEFLY, AREAS, LATER = AREAS };
#define AREA(of) { __start_##of, __stop_##of, 0, 0 }
static struct { char *from, *to, *content, *shadow; } area[] = {
	AREA(vars0), AREA(vars1), AREA(vars2), AREA(vars3), AREA(vars4), AREA(vars5), AREA(vars6), AREA(vars7),
	AREA(vars8), AREA(vars9), AREA(vars10), AREA(vars11), AREA(vars12), AREA(vars13), AREA(vars14), AREA(vars15), AREA(vars16), AREA(vars17), AREA(vars18), AREA(vars19), AREA(vars20), AREA(vars21), AREA(vars22), AREA(vars23), AREA(vars24), AREA(vars25), AREA(vars26), AREA(vars27), AREA(vars28), AREA(vars29), AREA(vars30), AREA(vars_covers),
	AREA(vars_find), AREA(vars_jpeg), AREA(vars_more), AREA(vars_keep), AREA(vars_png), AREA(vars_viz), AREA(lists), AREA(lists_end), AREA(brief), AREA(after_picture) };
_Static_assert(sizeof(area) / sizeof(*area) == AREAS + 1, "a program or a part for covers is missing here");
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
	for (int i = 0; i <= LATER; i++) {
		size_t n = area_size(i);
		if ((uintptr_t)area[i].from & 7) abort();
		raw(area[i].content = malloc(n + 1), area[i].from, n);
		raw(area[i].shadow = malloc(n / 8 + 1), SHADOW(area[i].from), n / 8);
	}
	for (int i = 0; i < ON_SHOW; i++) area_is(i, 0);
}

/* The startup picture lies where the variables marked AFTER_PICTURE are (hw.h): nobody may use these before picture_over(), or draw it after
 * that. The sanitizer does not look at everything: so what is in there must also be as it was. EARLY=1 and EARLY=2 do both, for a test. */
static AFTER_PICTURE volatile uint32_t late_word;
__attribute__((no_sanitize("address", "undefined"))) static int is_rubbish(const volatile char *p, size_t n)
{
	while (n && *p == (char)(0xa5 + n - 1)) p++, n--;
	return !n;
}
__attribute__((constructor)) static void picture_there(void)
{
	areas();
	rubbish(area[LATER].from, area_size(LATER));
	area_is(LATER, 0);
	if (getenv("EARLY") && atoi(getenv("EARLY")) == 1) late_word = 1;
}
void picture_over(void)
{
	sim_must(is_rubbish(area[LATER].from, area_size(LATER)), "something is put where the startup picture still is");
	area_is(LATER, 1);
	__asan_poison_memory_region(&art_boot, sizeof(art_boot));
	if (getenv("EARLY")) late_word = art_boot.b[late_word % sizeof(art_boot.b)];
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

/* On the player something else lies there from now on. So nothing of the program before may still be called: what it has put into these has to be out again.
 * (A recording of the radio goes on: that is no program.) */
static void nothing_left(void)
{
	sim_must(tape_on || (!feed_also && !fill_also), "a program is gone, and is still to be called while the others work");
	sim_must(!disk_watch, "a program is gone, and is still to be called when something is saved");
	sim_must(chime_n < 0 || chime_n >= CHIME_END || chime_which != SND_OWN || ringing, "a program is gone, and its sound is not over");
}

/* On the player the code of a program is written over here, or that of a part for covers (at_program: Makefile). A function of theirs that has led here may not go
 * on: something else lies there now. It may be one that waits for the player to switch itself off, as that never comes back. So only what really happens counts:
 * each of them returns to came_back() from now on, and not to where it was */
#ifndef __x86_64__
#error "where does a function find the address it returns to?"
#endif
extern const char came_back[];
__asm__(".pushsection .text\n nop\ncame_back:\n lea -8(%rsp), %rdi\n call who_came_back\n ud2\n.popsection");
static struct { uintptr_t *place, to; } gone_code[64]; /* the newest of them, by where on the stack that address was */
static unsigned gone_codes;

void __attribute__((used, noreturn)) who_came_back(uintptr_t *place)
{
	for (unsigned i = 0; i < 64; i++) {
		char who[200];
		if (gone_code[i].place != place) continue;
		__sanitizer_symbolize_pc((char *)gone_code[i].to - 1, "%f (%s:%l)", who, sizeof(who));
		fprintf(stderr, "%s\n", who);
	}
	fail("this function goes on after something else was written over its code");
	abort();
}

static __attribute__((no_sanitize("address", "undefined"))) _Unwind_Reason_Code may_not_go_on(struct _Unwind_Context *of, void *none)
{
	extern const char __start_at_program[], __stop_at_program[];
	(void)none;
	uintptr_t to = _Unwind_GetIP(of), *place = (uintptr_t *)_Unwind_GetCFA(of) - 1;
	if (to <= (uintptr_t)__start_at_program || to > (uintptr_t)__stop_at_program) return _URC_NO_REASON;
	sim_must(*place == to, "the address that a function returns to is not where it should be");
	unsigned i = 0;
	while (i < 64 && gone_code[i].place != place) i++; /* one place, one address */
	if (i == 64) i = gone_codes++ % 64;
	gone_code[i].place = place;
	gone_code[i].to = to;
	*(volatile uintptr_t *)place = (uintptr_t)came_back;
	return _URC_NO_REASON;
}
static __attribute__((noinline)) void code_goes(void) { _Unwind_Backtrace(may_not_go_on, 0); }

/* goes:1, goes:0: a function of a program calls what writes over its code, and that comes back or doesn't. Is it noticed? */
static __attribute__((noinline)) void writes_over(int back)
{
	code_goes();
	if (!back) ended("GONE");
}
static __attribute__((noinline, section("at_program"))) void goes(int back)
{
	writes_over(back);
	__asm__ volatile(""); /* so it is a call, and no jump */
}

const struct app *sim_program(int which, int keep)
{
	static const struct app *const apps[PROGRAMS + 1] = { [APP_LIBRARY] = &app_library, [APP_PHOTOS] = &app_photos, [APP_VIDEOS] = &app_videos, [APP_BOOKS] = &app_books,
		[APP_RECORDER] = &app_recorder, [APP_CLOCK] = &app_clock, [APP_TONE] = &app_tone, [APP_FILES] = &app_files, [APP_STEPS] = &app_steps, [APP_PULSE] = &app_pulse, [APP_LIQUID] = &app_liquid, [APP_RADIO] = &app_radio,
		[APP_FILEASK] = &app_fileask, [APP_FILEJOB] = &app_filejob, [APP_CARD] = &app_card, [APP_MIC] = &app_mic, [APP_USB] = &app_usb, [APP_LANG] = &app_lang,
		[APP_CHARGE] = &app_charge, [APP_UPDATE] = &app_update, [APP_NAME] = &app_name, [APP_NAMEJOB] = &app_namejob, [APP_EPUB] = &app_epub, [APP_RECSET] = &app_recset, [APP_ALARMS] = &app_alarms, [APP_RING] = &app_ring, [APP_ABOUT] = &app_about, [APP_SHELF] = &app_shelf, [APP_BOOKSHELF] = &app_bookshelf,
		[APP_LARGE] = &app_large, [APP_CLIP] = &app_clip };
	static int in, hidden;
	code_goes();
	areas();
	if (program_in >= 0) nothing_left();
	program_in = which;
	if (which >= 0 && getenv("LIFE")) printf("in\t%d\n", which);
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
		int own = i == which || (i == BRIEFLY && (which == APP_LIBRARY || which == APP_LARGE || which == APP_FILES || which == APP_SHELF || which == APP_BOOKSHELF));
		area_is(i, own || (which < 0 && (i == ON_SHOW || i == COVERS)));
		if (own) raw(area[i].from, area[i].content, area_size(i));
	}
	return which < 0 ? 0 : apps[which];
}

/* A part for covers finds in its own variables whatever was there before; those that they share stay from one to the next. 0 = the
 * wallpaper is back. */
const struct cover_part *sim_cover(int which)
{
	static const struct cover_part *const parts[COVER_PARTS + 1] = { 0, &cover_find, &cover_jpeg, &cover_more, &cover_keep, &cover_png, (const void *)&cover_viz };
	code_goes();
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
