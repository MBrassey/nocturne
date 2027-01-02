/* The computer at the simulated player's cable when that shows its storages as drives (os/src/usbdisk.c): it finds them as a system does,
 * looks at them, and does what a script says:
 *   pc:own=IMAGE, pc:card=IMAGE     makes the drive equal to that image: writes all that is different, in long pieces, the lists of files last
 *                                   PCMAKES=COMMAND makes that image of the present one just before: COMMAND PRESENT IMAGE
 *   pc:read=own, pc:read=card       reads all of it, and compares it with what is in the storage
 *   pc:touch=own, pc:touch=card     reads some of it, and writes the same once more if it can be written
 *   pc:eject, pc:leave              lets go of both drives with and without ejecting them
 *   pc:sleep, pc:wake, pc:reset     goes to sleep; begins afresh in the middle of whatever it does, and then goes on with that
 *   pc:hang, pc:on                  in the middle of the next long transfer it says nothing any more, until pc:on, or until the player is away
 *   pc:kept                         what it was told to be written is in the storages, even if it was cut short. That is looked at whenever the
 *                                   player ends it as well
 * PCAS=linux (the default), windows or mac: whose habits it has. PCSLOW=N: it takes a rest of N ms after each piece.
 * It runs beside the player with a clock of its own, as in os/host/usbdisk_test.c, where the drives are tested much harder: this is for
 * what the player shows, and does before and after. */
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <ucontext.h>
#include <unistd.h>
#include "hw.h"
#include "nand.h"
#include "ui.h"
#include "usbdisk.h"
#include "usbhw.h"
#include "pc.h"

void sim_must(int ok, const char *what);
double sim_us(void);
const char *sim_image(int unit);
uint32_t sim_front(int unit);

static ucontext_t computer, player;
static double wire;
static int address, high_speed, broken, afresh, hangs, unmade;
static char stack[1 << 19] __attribute__((aligned(16)));

/* When the cable is out nothing is as it should be. */
#define CHECK(is, what) sim_must((is) || !uh_plugged() || afresh, what)

static void spend(double n)
{
	for (wire += n; wire > sim_us();)
		swapcontext(&computer, &player);
}

static int cut(void);

#include "../os/host/usbpc.h"

static int cut(void)
{
	while (hangs && so_far > 2000 && uh_plugged())
		spend(1000);
	return broken = afresh || !uh_plugged();
}

enum { LINUX, WINDOWS, MAC };
enum { MAKE, READ, TOUCH, EJECT, LEAVE, SLEEP };
static struct job { int what, unit; char file[300]; } job[16];
static int jobs, as, awake;
static uint32_t size[2];            /* blocks; 0 = there is no medium */
static int locked[2];
static uint8_t *is[2], *mark[2];    /* what it has written, and for each sector 1 = it was told that this is done, 2 = nobody knows */
static const char *of[2];           /* the storage that this is about */
static uint32_t sectors[2];
static uint32_t behind[2];          /* so many others of the drive (FAR in sim.c): all numbers here are those in the image */
static uint8_t data[1 << 20];

int pcdisk_jobs(void) { return jobs; }
int pcdisk_seen(void) { return !!size[0] + !!size[1]; }

/* An image of a storage, and its sectors */
static int opened(const char *name, uint32_t *n)
{
	fflush(0);
	int f = open(name, O_RDONLY);
	if (f < 0) { fprintf(stderr, "no image %s\n", name); exit(2); }
	*n = (uint32_t)(lseek(f, 0, SEEK_END) / 512);
	return f;
}

/* It may have gigabytes, of which hardly anything was ever written. So it is not read, but seen in memory as it lies in the file, and only where something is:
 * the rest would take real memory as soon as it is looked at, if the file itself lies in memory. What is changed here does not get into the file. */
static uint8_t *seen(int f, uint32_t n)
{
	uint8_t *b = mmap(0, n * 512ul, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_NORESERVE, f, 0);
	if (b == MAP_FAILED) abort();
	return b;
}

/* The first of its n sectors from `at` on that was ever written */
static uint32_t something(int f, uint32_t at, uint32_t n)
{
	off_t o = lseek(f, at * 512l, SEEK_DATA);
	return o < 0 ? n : (uint32_t)(o / 512);
}

/* Everything a system asks before it shows a drive */
static int look_at(int u)
{
	static const uint8_t inquiry[6] = { 0x12, 0, 0, 0, 36 }, capacity[10] = { 0x25 }, mode[6] = { 0x1a, 0, 0x3f, 0, 192 };
	int r, tries = 0;
	size[u] = 0;
	CHECK(command(u, inquiry, 6, 1, 36, data) == GOOD && data[1] == 0x80 && !memcmp(data + 8, "Nocturne", 8), "what the drive is");
	while ((r = simple(u, 0, 0)) == BAD && sense >> 8 == 6 && tries++ < 5)
		;
	if (r != GOOD)
		return r;
	if (command(u, capacity, 10, 1, 8, data) == GOOD) {
		block[u] = (int)gib(data + 4);
		size[u] = gib(data) + 1;
		if (command(u, mode, 6, 1, 192, data) == GOOD) {
			locked[u] = data[2] >> 7;
			if (move(u, 0, 0, 1, data) == GOOD)
				return as == WINDOWS ? GOOD : simple(u, 0x1e, 1);
		}
		size[u] = 0;
	}
	CHECK(u && (sense == 0x23a || sense == 0x628 || sense == 0x311), "how large it is, and its first block"); /* a card may just come out */
	return BAD;
}

static void appear(void)
{
	do {
		afresh = 0;
		spend(100000);
		uh_reset(1);
		address = 0;
		high_speed = uh_high();
		spend(12000);
		CHECK(ask(0x80, 6, 0x100, 0, 64, data) == 18 && data[4] == 0, "a drive");
		CHECK(ask(0, 5, 7, 0, 0, 0) == 0, "its number");
		address = 7;
		spend(3000);
		CHECK(ask(0x80, 6, 0x200, 0, 255, data) == 32 && data[14] == 8, "its configuration");
		CHECK(ask(0x80, 6, 0x303, 0x409, 255, data) == 34, "its own name");
		CHECK(ask(0, 9, 1, 0, 0, 0) == 0, "configured");
		toggle_to = toggle_from = 0;
		CHECK(ask(0xa1, 0xfe, 0, 0, 1, data) == 1 && data[0] == 1, "two drives");
		look_at(0);
		look_at(1);
	} while (afresh);
}

/* It presses a button of the player, or wants it in USB recovery: between two pieces of whatever it does */
static void wishes(void)
{
	uint32_t w[2];
	if (pc_wish(w) && ask(w[0] & 255, w[0] >> 8 & 255, w[0] >> 16, w[1] & 0xffff, 0, 0) == 0)
		pc_granted();
}

static int same(const uint8_t *a, const uint8_t *b, uint32_t at, uint32_t n) { return !memcmp(a + at * 512ul, b + at * 512ul, n * 512ul); }

/* These n sectors, until the player has confirmed them */
static int put(int u, const uint8_t *want, uint32_t at, uint32_t n)
{
	uint32_t per = (uint32_t)block[u] / 512;
	for (int tries = 0; tries < 5; tries++) {
		wishes();
		memset(mark[u] + at, 2, n);
		memcpy(data, want, n * 512);
		if (move(u, 1, (behind[u] + at) / per, n / per, data) == GOOD) {
			memcpy(is[u] + at * 512ul, want, n * 512);
			memset(mark[u] + at, 1, n);
			return 1;
		}
		if (!uh_plugged())
			return 0;
		CHECK(sense != 0x727 || (!u && nand_closed()), "it was said that this drive can be written");
		if (sense == 0x30c || sense == 0x727) /* something from before could not be written: it does not say what */
			memset(mark[u], 2, sectors[u]);
		if (sense == 0x30c || sense == 0x727 || sense == 0x23a)
			return 0;
		if (afresh)
			appear();
	}
	return 0;
}

static void make(int u, const char *file)
{
	if (!size[u])
		return;
	const char *makes = getenv("PCMAKES");
	char does[999];
	fflush(0);
	if (makes && snprintf(does, sizeof does, "%s '%s' '%s'", makes, sim_image(u), file) < (int)sizeof does)
		sim_must(!system(does), "the computer cannot make that image");
	uint32_t n, all, per = (uint32_t)block[u] / 512, most = as == MAC ? 2048 : 240;
	int to = opened(file, &n), from = opened(sim_image(u), &all);
	uint8_t *want = seen(to, n), *now = seen(from, all);
	double t = wire;
	const char *slow = getenv("PCSLOW");
	sim_must(n == all && all == sectors[u] && behind[u] + all == size[u] * per, "an image of another size");
	if (as == WINDOWS)
		simple(u, 0x1e, 1);
	int goes = unmade = 1;
	for (int small = 0; small < 2; small++)
		for (uint32_t at = 0, k; at < all && goes; at += k) {
			uint32_t a = something(to, at, all), b = something(from, at, all);
			at = (a < b ? a : b) / per * per;
			for (k = 0; at + k < all && k < most && !same(want, now, at + k, per); k += per)
				;
			if (k && small == (k < 64)) {
				goes = put(u, want + at * 512ul, at, k);
				memcpy(now + at * 512ul, want + at * 512ul, k * 512);
				if (slow)
					spend(atoi(slow) * 1000.);
			}
			if (!k)
				k = per;
		}
	unmade = !goes;
	if (as == WINDOWS) /* it keeps an eye on it for a while, then lets go */
		spend(5e6);
	else if (goes) {
		int said = simple(u, 0x35, 0);
		if (said != GOOD && sense == 0x628) /* a card has come in meanwhile: it asks again */
			said = simple(u, 0x35, 0);
		CHECK(said == GOOD || sense == 0x23a || sense == 0x30c, "all is written");
	}
	if (as == WINDOWS)
		simple(u, 0x1e, 0);
	munmap(want, n * 512ul);
	munmap(now, all * 512ul);
	close(to);
	close(from);
	if (getenv("PCTELL"))
		printf("%s: %.0f ms\n", file, (wire - t) / 1000);
}

static void read_all(int u)
{
	if (!size[u])
		return;
	uint32_t all, per = (uint32_t)block[u] / 512;
	int from = opened(sim_image(u), &all);
	static uint8_t now[240 * 512];
	double t = wire;
	for (uint32_t at = 0, n; at < all && uh_plugged(); at += n) {
		n = all - at < 240 ? all - at : 240;
		wishes();
		if (move(u, 0, (behind[u] + at) / per, n / per, data) == GOOD)
			CHECK(pread(from, now, n * 512, at * 512l) == (ssize_t)n * 512 && !memcmp(data, now, n * 512), "something else is read than is there");
		else if (afresh)
			appear();
	}
	close(from);
	if (getenv("PCTELL"))
		printf("read: %.0f ms\n", (wire - t) / 1000);
}

static void touch(int u)
{
	uint32_t n = 60;
	uint8_t was[120 * 512];
	for (int i = 0; i < 24 && size[u] > n && uh_plugged(); i++) {
		uint32_t per = (uint32_t)block[u] / 512, before = behind[u] / per, at = (uint32_t)rand() % (size[u] - before - n);
		wishes();
		if (move(u, 0, before + at, n, data) != GOOD) {
			if (afresh)
				appear();
			continue;
		}
		memcpy(was, data, n * per * 512);
		if (!locked[u] && !put(u, was, at * per, n * per))
			return;
	}
}

static void let_go(int eject)
{
	for (int u = 0; u < 2; u++) {
		if (!size[u])
			continue;
		if (simple(u, 0x35, 0) != GOOD && sense == 0x628) /* another card, or the same one again */
			look_at(u);
		CHECK((simple(u, 0x35, 0) == GOOD && simple(u, 0x1e, 0) == GOOD) || sense == 0x23a || sense == 0x30c, "it may go");
		if (eject) { /* if something could not be saved it says so once more, and goes all the same */
			int r = simple(u, 0x1b, 2);
			CHECK((r == GOOD || (r == BAD && sense == 0x30c)) && simple(u, 0, 0) == BAD && sense == 0x23a, "it is out");
		}
	}
}

/* Between two jobs it looks every second whether the drives are still there. */
static void lives(void)
{
	for (;;) {
		appear();
		while (!afresh && uh_plugged()) {
			if (!jobs) {
				for (int u = 0; u < 2; u++)
					if (simple(u, 0, 0) == GOOD ? !size[u] : sense == 0x628)
						look_at(u);
					else if (sense == 0x23a)
						size[u] = 0;
				for (int i = 0; i < 50 && !jobs && !afresh && uh_plugged(); i++) {
					wishes();
					spend(20000);
				}
				continue;
			}
			switch (job[0].what) {
			case MAKE: make(job[0].unit, job[0].file); break;
			case READ: read_all(job[0].unit); break;
			case TOUCH: touch(job[0].unit); break;
			case SLEEP:
				uh_sleep(1);
				for (awake = 0; !awake && uh_plugged();)
					spend(1000);
				uh_sleep(0);
				spend(30000);
				break;
			default: let_go(job[0].what == EJECT);
			}
			memmove(job, job + 1, sizeof(job) - sizeof(job[0]));
			jobs--;
		}
		while (!uh_plugged())
			spend(1000);
	}
}

static void forget(int u)
{
	free(is[u]);
	free(mark[u]);
	is[u] = mark[u] = 0;
	of[u] = 0;
}

void pcdisk_begin(void)
{
	const char *habits = getenv("PCAS");
	as = habits && habits[0] == 'w' ? WINDOWS : habits && habits[0] == 'm' ? MAC : LINUX;
	afresh = hangs = 0;
	wire = sim_us();
	getcontext(&computer);
	computer.uc_stack.ss_sp = stack;
	computer.uc_stack.ss_size = sizeof(stack);
	computer.uc_link = 0;
	makecontext(&computer, lives, 0);
	for (int u = 0; u < 2; u++) { /* the cable may have been out for a moment only: what was written before still counts */
		if (of[u] == sim_image(u))
			continue;
		forget(u);
		of[u] = sim_image(u);
		if (of[u]) {
			close(opened(of[u], &sectors[u]));
			behind[u] = sim_front(u);
			is[u] = calloc(sectors[u], 512);
			mark[u] = calloc(sectors[u], 1);
		}
	}
}

/* The player has not looked for a while: the computer has gone on meanwhile. */
void pcdisk_run(void)
{
	if (wire < sim_us())
		swapcontext(&player, &computer);
}

/* The cable is out, or the player shows something else now. */
void pcdisk_end(void)
{
	if (unmade && getenv("LIFE"))
		printf("a copy was cut off at %u ms\n", clock_ms());
	jobs = unmade = 0;
	size[0] = size[1] = 0;
}

void pcdisk_lost(void)
{
	if (mark[1])
		memset(mark[1], 2, sectors[1]);
}

static void kept(void)
{
	uint8_t now[512];
	fflush(0);
	for (int u = 0; u < 2; u++) {
		FILE *f = mark[u] ? fopen(of[u], "rb") : 0;
		for (uint32_t i = 0; f && i < sectors[u]; i++)
			if (mark[u][i] == 1)
				sim_must(!fseeko(f, i * 512l, SEEK_SET) && fread(now, 512, 1, f) == 1 && !memcmp(now, is[u] + i * 512ul, 512), "something is lost that was said to be written");
		if (f)
			fclose(f);
	}
}

/* The player has the storages to itself again. */
void sim_kept(void)
{
	kept();
	forget(0);
	forget(1);
}

/* pc:WHAT of a script; 0 = that is not for here */
int pcdisk_does(const char *t)
{
	struct job *j = &job[jobs];
	const char *file = strchr(t, '=');
	if (!strcmp(t, "kept")) {
		kept();
		return 1;
	}
	if (!strcmp(t, "hang") || !strcmp(t, "on")) {
		hangs = t[0] == 'h';
		return 1;
	}
	if (!strcmp(t, "wake") || !strcmp(t, "reset")) {
		*(t[0] == 'w' ? &awake : &afresh) = 1;
		return 1;
	}
	if (jobs == sizeof(job) / sizeof(job[0]))
		return 1;
	memset(j, 0, sizeof(*j));
	if (!strncmp(t, "own=", 4) || !strncmp(t, "card=", 5)) {
		j->what = MAKE;
		j->unit = t[0] == 'c';
		snprintf(j->file, sizeof(j->file), "%s", file + 1);
	} else if (!strncmp(t, "read=", 5) || !strncmp(t, "touch=", 6)) {
		j->what = t[0] == 'r' ? READ : TOUCH;
		j->unit = file[1] == 'c';
	} else if (!strcmp(t, "eject") || !strcmp(t, "leave") || !strcmp(t, "sleep")) {
		j->what = t[0] == 'e' ? EJECT : t[0] == 'l' ? LEAVE : SLEEP;
	} else {
		return 0;
	}
	jobs++;
	return 1;
}
