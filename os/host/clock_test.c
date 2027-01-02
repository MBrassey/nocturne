/* The clock on a model of the chip's own: the time must stay right at every speed of the processor and through every change,
 * nothing may be changed that something still runs from, no speed without its voltage at any moment, whatever interrupts, nothing
 * at all while USB is on, and waiting takes as long as was asked for, on the slow clock. Then songs of every weight, and other
 * work: the speed has to follow, soon enough and without going to and fro. USB makes way for the heaviest songs, and for nothing else. */
#include <stdio.h>
#include <stdlib.h>
#include "lcd.h"
#include "crash.h"
#include "usbdev.h"

struct record sim_record, sim_last;

static int fails;
#define CHECK(c, m) do { if (!(c) && fails++ < 20) printf("FAIL %s:%d %s\n", __FILE__, __LINE__, m); } while (0)

static double us, slow_us, pll_since; /* what a clock on the wall says; how much of that on the crystal; the PLL was changed */
static uint32_t cmu = 0x1c01, pll = 0x90, rmu = 0x18000, devclk, timer[4], cmu_was, pll_was, feeds, feed_us;
static uint32_t volts = 0x32e75118, volts_was; /* as USB recovery leaves it */
static double volts_since = -1000;
static int coarse = 8; /* steps of the time, for whoever waits by looking at it */
static int changed, storing, moving; /* how often the speed was; an access to the built-in storage is under way; the DMA channel of the display or the card is on */
static uint32_t storage_clock, channel; /* what those registers say */
static int weak; /* the power unit does not take the higher voltage */
static int disturbed; /* one of so many accesses to a register is followed by something else that takes up to 2 ms; 0 = none */
#define usb_on (rmu & 0x18000)
#define usb(on) (rmu = (rmu & ~0x18000u) | ((on) ? 0x8000u << rand() % 2 : 0)) /* one of its reset bits is enough */
int (*usb_drive)(const uint32_t *);
void usb_off(void) { usb(0); }

static double most(uint32_t v) { return (v & 0x1f) >= 0x10 ? 192 : (v & 0x1f) >= 0x0c ? 144 : 0; }

#define div_(v) ((v) >> 4 & 3)
static double mhz(void)
{
	int div = 1 << div_(cmu);
	CHECK((cmu & 3) == 1 || (cmu & 3) == 3, "a clock that is not there");
	CHECK((cmu & 3) != 1 || !div_(cmu), "slower than the crystal: that is not proven");
	return ((cmu & 3) == 1 ? 24. : (pll & 0x7f) * 6.) / div;
}

static void pass(double n)
{
	us += n / mhz();
	if ((cmu & 3) == 1)
		slow_us += n / mhz();
}

static void changes(void)
{
	CHECK(!usb_on || (volts == volts_was && pll == pll_was && cmu == cmu_was), "a change while USB is on");
	if (weak && volts & 0x10)
		volts = volts_was;
	if (volts != volts_was) {
		CHECK(!((volts ^ volts_was) & ~0x1fu), "something else in the power unit was changed");
		CHECK(mhz() <= most(volts), "the voltage goes down before the speed does");
		volts_since = us;
		volts_was = volts;
	}
	if (pll != pll_was) {
		CHECK((cmu & 3) == 1 && (cmu_was & 3) == 1, "the processor runs from what is changed");
		CHECK(!storing, "the storage's clock changes during an access");
		CHECK(pll & 0x80, "the PLL is off");
		CHECK((pll & 0x7f) * 6 <= 144 || (most(volts) >= 192 && us - volts_since >= 150), "the PLL goes up before the voltage does");
		CHECK(sim_record.speed * 8u == (pll & 0x7f), "if it stopped here the record would blame another speed");
		pll_since = us;
		pll_was = pll;
		changed++;
	}
	CHECK((pll & 0x7f) * 6 <= most(volts), "the PLL is still faster than this voltage allows");
	if ((cmu & 3) == 3)
		CHECK(mhz() <= most(volts) && us - volts_since >= (mhz() > 144 ? 150 : 0), "too fast for this voltage");
	CHECK(!moving || (pll == pll_was && cmu == cmu_was), "the bus changes its speed in the middle of a transfer");
	if (cmu != cmu_was) {
		CHECK((cmu & 3) == 1 || us - pll_since >= 100, "it does not run evenly yet");
		CHECK(!((cmu ^ cmu_was) & ~0x33u), "something else was changed");
		cmu_was = cmu;
	}
}

volatile uint32_t *sim_reg(uint32_t a)
{
	static uint32_t other[8];
	static int i;
	changes();
	pass((2 + rand() % 9) * (a == 0xc0030168 ? coarse : 1));
	if (disturbed && !(rand() % disturbed))
		pass(rand() % 2000 * mhz());
	if (a == CMU_BASE)
		return &cmu;
	if (a == 0xc0000110)
		return &pll;
	if (a == 0xc0010000)
		return &volts;
	if (a == 0xc0000000)
		return &rmu;
	if (a == CMU_BASE + 8)
		return &devclk;
	if (a == CMU_BASE + 0x10) {
		storage_clock = storing ? 0x211 : 0x10;
		return &storage_clock;
	}
	if (a == 0xc0070204 || a == 0xc0070504) {
		channel = 0x100u | (moving == (int)(a >> 8 & 15) - 1);
		return &channel;
	}
	if (a >= 0xc0030160 && a < 0xc0030170) {
		CHECK(rmu & devclk & 1u << 24, "the timer has no clock");
		if (a == 0xc0030168) {
			CHECK((timer[0] & 0x24) == 0x24 && timer[1] == ~0u, "it does not run");
			timer[2] = (uint32_t)-(int64_t)(us * 24);
		}
		return &timer[(a & 15) / 4];
	}
	return &other[i++ & 7];
}

void wdt_feed(void)
{
	uint32_t was = cmu;
	feeds++;
	double t = us;
	if (feed_us)
		while (us - t < feed_us)
			pass(500);
	CHECK((was & 3) != 1 || mhz() == 24, "work is done at the full speed");
}

/* A song whose decoding takes `need` MHz. The queue holds four pieces, plays as soon as there are two, and may never run dry.
 * draw: every piece brings a picture that takes so many ms at 96 MHz, or a part of it, by the rule in np_levels(). */
#define PIECE_US (1152 / 44100. * 1e6)
static int dry, frames, even; /* frames: as with WMA, 2048 samples are worked out at once, so some pieces are work and some are none; even: all are alike */
static void goes_on(double need, double seconds, double draw, int first)
{
	static double queue, waiting;
	static int plays, budget, piece;
	double t = us, end = us + seconds * 1e6;
	if (first) {
		queue = waiting = plays = 0;
		effort.time[DECODING] = effort.sound = 0; /* as play_file() does */
		budget = 5;
	}
	for (int n = 0; us < end; n++) {
		if (queue < 3 * PIECE_US) {
			int new = ((piece + 1) * 9 + 15) / 16 - (piece * 9 + 15) / 16;
			double left = need * PIECE_US * (frames ? new * 16 / 9. : even ? 1 : 0.92 + rand() % 17 / 100.), part;
			for (piece++; left > 0; left -= part) { /* what takes long is done in parts of 8 ms, and it reads on in between (ape.c) */
				part = left > 8000 * 96 && need > 80 ? 8000 * 96 : left;
				stopwatch(DECODING);
				pass(part);
				stopwatch(DECODING);
				if (left > part)
					speed_look();
			}
			effort.sound += (uint32_t)(PIECE_US * 96);
			queue += PIECE_US;
			if (waiting < 5000)
				budget = budget > 3 ? budget - 2 : 1;
			else if (waiting > 8000 && budget < 16)
				budget++;
			waiting = 0;
			double wants = draw * 96000, most = budget * 1000 * mhz();
			pass(wants > most ? most : wants);
			storing = n % 3 == 0; /* it reads on, and other parts of the system wait and decode meanwhile */
			pass(20000);
			(void)CMU_CTL;
			storing = 0;
			speed_look();
		} else {
			double from = us;
			delay(1);
			waiting += us - from;
		}
		if (plays)
			queue -= us - t;
		plays |= queue >= 2 * PIECE_US;
		t = us;
		if (queue < 0) {
			dry++;
			queue = 0;
		}
	}
}

static void song(double need, double seconds, double draw) { goes_on(need, seconds, draw, 1); }

static void idle(double seconds)
{
	for (double end = us + seconds * 1e6; us < end;) {
		pass(10000);
		delay(1);
	}
}

/* Work of any kind, a share of each 20 ms; returns how many MHz that has been */
static double works(double need, double seconds)
{
	double from = us, done = 0;
	while (us < from + seconds * 1e6) {
		double t = us;
		pass(need * 20000);
		done += need * 20000;
		speed_look();
		while (us - t < 19700)
			delay(1);
	}
	return done / (us - from);
}

/* Where the queue is filled nobody comes to look at the speed. It has to stop when that is too low, soon, and never without a reason. */
static void filling(void)
{
	int light = rand() % 14, too_low = 0;
	double heavy = 130 + rand() % 42, done = 0;
	idle(11);
	effort.time[DECODING] = effort.sound = 0;
	for (int i = 0; i < light + 7 && !(too_low = speed_too_low()); i++) {
		double left = (i < light ? 5 : heavy) * PIECE_US, part;
		for (; left > 0 && !(too_low = speed_too_low()); left -= part) {
			part = left > 8000 * 96 ? 8000 * 96 : left;
			stopwatch(DECODING);
			pass(part);
			stopwatch(DECODING);
			done += i < light ? 0 : part / 96000;
		}
		if (left <= 0)
			effort.sound += (uint32_t)(PIECE_US * 96);
	}
	CHECK(too_low && done > 0 && done < 47 + 66, "it decodes on and on, too slowly");
	speed_look();
	CHECK(mhz() > 96 && !speed_too_low(), "the higher speed at once");
}

static double enough(double need) { return need < 73 ? 96 : need < 112 ? 144 : 192; }

/* The load rises slowly, and sinks again: where does the speed go up, and where down? */
static void limits(int above, int heard, double want_up, double want_down)
{
	double up = 0, down = 0, need = want_up - 15;
	even = 1;
	for (int first = 1; !up && need < want_up + 20; need += .25, first = 0) {
		double is = heard ? goes_on(need, 1, 0, first), need : works(need, 1);
		up = mhz() > above ? is : 0;
	}
	for (; !down && need > want_down - 20; need -= .25) {
		double is = heard ? goes_on(need, 4, 0, 0), need : works(need, 4);
		down = mhz() == above ? is : 0;
	}
	even = 0;
	printf("%s: up from %d MHz at %.1f, down at %.1f\n", heard ? "decoding" : "work of any kind", above, up, down);
	CHECK(up > want_up - 2 && up < want_up + 2 && down > want_down - 3 && down < want_down + 1, "the limits");
}

static int drive(const uint32_t *ask) { return ask != 0; }
static int usb_wants(void) /* as usb_poll() does it, with the cable in */
{
	int may = speed_for_usb(1);
	(void)CMU_CTL; /* so that the last write is seen before that */
	if (may && !usb_on)
		usb(1);
	return may;
}

/* USB waits for 144 MHz, and then the clock stays. Only a song that needs more takes it away, and gives it back after ten seconds. */
static void with_a_cable(void)
{
	idle(11);
	CHECK(!usb_wants() && mhz() == 96, "not at once: the storage may be in use");
	CHECK(effort.speed == MHZ_96 && sim_record.speed == MHZ_96, "what it is until then");
	speed_look();
	(void)CMU_CTL;
	CHECK(usb_wants() && mhz() == 144 && (volts & 0x1f) == 0x0c, "the speed for USB, at the usual voltage");
	double slow = slow_us;
	int n = changed;
	dry = 0;
	song(97, 20, 30);
	works(143, 10);
	song(33, 5, 0);
	idle(11);
	CHECK(!dry && usb_on, "songs like nearly all, and work of any kind, leave USB on");
	cpu_speed(MHZ_96);
	CHECK(mhz() == 144 && slow_us == slow && changed == n && sim_record.speed == MHZ_144, "the clock stays while USB is on");
	for (int i = 0; i < 5; i++) {
		song(120 + 13 * i, 5, 0);
		CHECK(!dry && !usb_on && !usb_wants() && mhz() == 192, "a song that needs more gets it");
		idle(rand() % 90 / 10.);
		CHECK(!usb_wants() && mhz() == 192, "USB comes and goes between two songs");
	}
	idle(11);
	CHECK(usb_wants() && mhz() == 144, "it comes back when the music pauses");
	song(140, 5, 0);
	song(60, 9, 0);
	CHECK(!usb_wants(), "a short piece is no reason");
	song(60, 2, 0);
	CHECK(!dry && usb_wants() && mhz() == 144, "nor does it stay away for another kind of song");
	song(140, 5, 0);
	usb_drive = drive;
	idle(.6);
	CHECK(usb_wants() && mhz() == 144, "a drive does not wait for a song that is over");
	usb_drive = 0;
	song(140, 5, 0);
	for (int i = 0; i < 95; i++) {
		pass(100000 * mhz());
		CHECK(!usb_wants() && mhz() == 192, "nobody has looked for a while: that happens");
	}
	pass(600000 * mhz());
	for (int i = 0; i < 300; i++) { /* not in the middle of something: it comes back to that soon */
		moving = i % 3 == 0 ? 1 : i % 3 == 1 ? 4 : 0;
		storing = i % 3 == 2;
		CHECK(!usb_wants() && mhz() == 192, "a transfer has to end first");
		moving = storing = 0;
	}
	CHECK(usb_wants() && mhz() == 144, "it is caught in something, and a computer has to find it");
	usb(0);
	idle(1);
	speed_for_usb(0);
	idle(4);
	CHECK(mhz() == 96, "the usual speed without the cable");
	for (int i = 0; i < 1200; i++) { /* it copies many files, and is asked at any moment; the time of the last look may come round (44 s) */
		moving = i % 4 == 1 ? 4 : i % 4 == 2 ? 1 : 0;
		storing = i % 4 == 3;
		pass(10000 * mhz());
		usb_wants();
	}
	moving = storing = 0;
	CHECK(usb_on && mhz() == 144, "the cable goes in meanwhile");
	usb(0);
	CHECK(!speed_for_usb(0), "no USB without a cable");
	idle(11);
	CHECK(mhz() == 96 && slow_us > slow + 5e6, "the usual speed again, and the slow clock");
}

static void decisions(void)
{
	/* a crash at a high speed: this run does without */
	sim_last.how = RAN;
	sim_last.speed = MHZ_144;
	cpu_speed(MHZ_96);
	speed_start();
	song(100, 2, 0);
	works(90, 2);
	CHECK(mhz() == 96, "a high speed again after it has failed");
	CHECK(speed_for_usb(1), "USB must not wait for a speed that is not coming");
	speed_for_usb(0);
	sim_last.how = OFF;
	for (int cable = 0; cable < 2; cable++) { /* the start hurries. If USB is on by then, a computer is just greeting the player */
		cpu_speed(MHZ_96);
		speed_start();
		CHECK(!speed_for_usb(cable), "not yet");
		if (cable) {
			speed_look();
			CHECK(usb_wants(), "USB is on");
		}
		speed_hurry();
		CHECK(mhz() == 144 && !usb_on == !cable, "that speed at once, and nobody goes away who has it already");
		usb(0);
		speed_for_usb(0);
	}
	cpu_speed(MHZ_96);
	speed_start();
	CHECK(!speed_for_usb(1), "it has to wait for it");
	sim_record.how = OFF;
	CHECK(speed_for_usb(1), "but not when the player only looks switched off");
	sim_record.how = RAN;
	speed_for_usb(0);
	CHECK(mhz() == 96 && (volts & 0x1f) == 0x0c, "the usual speed at the lowest voltage");
	static const double needs[] = { 5, 20, 33, 50, 56, 58, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 71, 72, 73, 75, 84, 86, 87, 90, 100, 105, 110, 120, 130, 140, 150, 170 };
	for (unsigned k = 0; k < sizeof(needs) / sizeof(needs[0]); k++) {
		double need = needs[k];
		idle(11);
		CHECK(mhz() == 96, "nothing to do, and not at the usual speed");
		int n;
		dry = 0;
		song(need, 1, 0);
		CHECK(!dry, "it could not decode in time");
		CHECK(mhz() >= enough(need), "too slow for this song");
		CHECK(sim_record.speed * 48 == mhz() && effort.speed == sim_record.speed, "the record says another speed");
		goes_on(need, 4, 0, 0);
		CHECK(need > 50 || mhz() == 96, "a light song is no reason"); /* at the beginning it also fills the queue */
		CHECK(need > 95 || mhz() < 192, "nor one that is not that heavy for the higher voltage");
		n = changed;
		goes_on(need, need > 50 && need < 75 ? 40 : 8, 0, 0);
		CHECK(changed - n <= (need > 50 && need < 75), "it goes to and fro"); /* at the limit it may go up at some time, or down once */
	}
	idle(11);
	limits(96, 0, 66, 60);
	idle(11);
	limits(96, 1, 64, 57); /* with a little more to do for each piece, and 9 or 10 of them in a look */
	song(100, 1, 0);
	limits(144, 1, 108, 102);
	idle(11);
	works(140, 5);
	CHECK(mhz() == 144, "the higher voltage without need");
	song(100, 5, 0); /* then a light one: down, and down again */
	song(140, 5, 0);
	CHECK(mhz() == 192, "the highest speed");
	song(85, 12, 0);
	CHECK(mhz() == 144 && (volts & 0x1f) == 0x0c, "one step down, with the voltage");
	song(140, 5, 0);
	CHECK(mhz() == 192, "the highest speed");
	song(33, 12, 0);
	CHECK(mhz() == 96 && (volts & 0x1f) == 0x0c, "back at the usual speed");
	song(33, 7, 5); /* a picture with each piece, for which there is time */
	CHECK(mhz() == 96, "pictures that need no more");
	song(33, 7, 30); /* and more than fits */
	CHECK(mhz() == 144, "pictures that need more, and never the higher voltage");
	int n = changed;
	song(33, 30, 14);
	CHECK(changed - n <= 2, "it goes to and fro with the pictures");
	/* a second of this and a second of that: rather at the higher speed for a while than to and fro */
	song(33, 5, 0);
	n = changed;
	for (int i = 0; i < 20; i++)
		goes_on(i % 2 ? 33 : 100, 1, 0, 0);
	CHECK(changed - n == 1 && mhz() == 144, "it follows every short quiet passage");
	idle(11);
	frames = 1;
	n = changed;
	song(50, 20, 0);
	CHECK(changed == n, "two pieces say nothing about a song");
	dry = 0;
	song(100, 10, 0); /* more than any kind of song with such frames takes */
	CHECK(!dry, "it could not decode in time");
	frames = 0;
	for (int i = 0; i < 30; i++)
		filling();
	/* the heaviest song there is (ape.c), and nearly nothing to do for some time: where the music begins again it may not run dry */
	song(33, 1, 0);
	dry = 0;
	for (int i = 0; i < 25; i++) {
		goes_on(5, 3 + rand() % 200 / 100., 0, 0);
		goes_on(120 + rand() % 53, 0.5 + rand() % 100 / 100., 0, 0);
	}
	CHECK(!dry, "music after silence");
	idle(11);
	/* work without any wait, as with a large photo */
	for (int i = 0; i < 150; i++) {
		pass(500000);
		speed_look();
	}
	CHECK(mhz() == 144, "long work gets on faster, but not with a higher voltage");
	with_a_cable();
	/* a power unit that does not give more: no higher speed, not even once, and nobody waits for it */
	struct effort before = effort;
	weak = 1;
	song(140, 5, 0);
	CHECK(mhz() == 144 && effort.speed == MHZ_144 && sim_record.speed == MHZ_144 && !speed_too_low(), "as fast as it can be without the higher voltage");
	int tried = changed;
	song(140, 5, 0);
	CHECK(changed == tried && mhz() == 144, "it tries again and again");
	CHECK(speed_for_usb(1), "USB must not wait for a speed that is not coming");
	speed_for_usb(0);
	weak = 0;
	idle(11);
	CHECK(mhz() == 96 && effort.most == MHZ_144, "the usual speed again");
	effort.most = before.most;
	/* anything in any order */
	for (int i = 0; i < 150; i++) {
		double need = rand() % 145;
		dry = 0;
		if (rand() % 4)
			song(need, rand() % 60 / 10., rand() % 2 * rand() % 30);
		else if (rand() % 2)
			idle(rand() % 50 / 10.);
		else
			for (int k = rand() % 100; k; k--)
				pass(rand() % 900000), speed_look();
		CHECK(!dry, "it could not decode in time");
	}
	idle(11);
	CHECK(mhz() == 96, "in the end nothing to do, and not at the usual speed");
	/* what a computer reads: a song of 48 MHz is half of the time at 96, and a third at 144, where USB keeps it */
	struct effort p = effort;
	double from = us;
	song(48, 20, 0);
	double all = (us - from) * 96 / 4096, work = effort.work[0] - p.work[0], other = effort.work[1] - p.work[1] + effort.work[2] - p.work[2];
	CHECK(work > all * .49 && work < all * .54 && other < all * .02, "what it has done");
	speed_for_usb(1);
	speed_look();
	(void)CMU_CTL;
	CHECK(usb_wants(), "USB is on");
	idle(1);
	p = effort;
	from = us;
	song(48, 20, 0);
	all = (us - from) * 96 / 4096, work = effort.work[1] - p.work[1], other = effort.work[2] - p.work[2] + effort.work[0] - p.work[0];
	CHECK(work > all * .32 && work < all * .36 && !other, "the same with USB on");
	usb(0);
}

int main(int argc, char **argv)
{
	double worst = 0;
	srand(argc > 1 ? (unsigned)atoi(argv[1]) : 1);
	cmu_was = cmu;
	pll_was = pll;
	volts_was = volts;
	clock_start();
	(void)CMU_CTL;
	CHECK(!usb_on, "USB is still on");
	delay(3);
	CHECK((cmu & 3) == 1 && !changed, "before the start somebody waits, and nothing else happens");
	cpu_speed(MHZ_96);
	for (int cable = 1; cable >= 0; cable--) { /* the display is being set up, which counts on this speed */
		CHECK(!speed_for_usb(cable), "USB waits, too");
		delay(1000);
		pass(3e7);
		delay(1000);
		CHECK(mhz() == 96 && !changed && !effort.from && !effort.speed && !effort.work[0], "nor does it change, or count");
	}
	double from = us - clock_ms() * 1000., c0_us = us;
	uint32_t c0 = cycles();
	for (int i = 0; i < 60000; i++) {
		uint32_t before = cmu;
		if (i % 1000 == 0) {
			static const int steps[] = { MHZ_96, MHZ_144, MHZ_192, MHZ_144, MHZ_192, MHZ_96, 1, MHZ_192 };
			disturbed = 50; /* 2 ms at any moment, and often: the order must hold */
			cpu_speed(steps[i / 1000 % 8]);
			(void)CMU_CTL;
			disturbed = 0;
			CHECK(mhz() == steps[i / 1000 % 8] * 48, "the speed");
			CHECK((volts & 0x1f) == (mhz() > 144 ? 0x10 : 0x0c), "the voltage");
		} else if (i % 3) {
			uint32_t n = (uint32_t)rand() % (rand() % 20 ? 4 : 60), f = feeds, w = effort.time[RESTING];
			feed_us = rand() % 5 ? 0 : (uint32_t)rand() % 9000;
			usb(rand() % 4 == 0);
			double t = us, slow = slow_us;
			int c = changed;
			delay(n);
			CHECK(feeds - f == n, "what goes on meanwhile");
			CHECK(us - t >= n * 583. && us - t < n * (583.4 + feed_us) + 600 + (changed - c) * 2000, "as long as asked for");
			CHECK(feed_us || usb_on || slow_us - slow > (us - t) * 0.98 - 3, "on the slow clock");
			CHECK(!usb_on || slow_us == slow, "not while USB is on");
			CHECK(feed_us || (effort.time[RESTING] - w) / 96. > (us - t) * 0.98 - 3, "it counts as a wait");
			CHECK((effort.time[RESTING] - w) / 96. <= us - t, "for no longer than it lasts");
			CHECK(cmu == before, "and as before after that");
			usb(0);
		} else {
			pass((uint32_t)rand() % (rand() % 50 ? 9000000 : 3000000000u)); /* 31 s: it turns over after 44 s */
		}
		double off = us - from - clock_ms() * 1000.;
		double off2 = (int32_t)(cycles() - c0 - (uint32_t)(uint64_t)((us - c0_us) * 96)) / 96.;
		off = off < 0 ? -off : off;
		off2 = off2 < 0 ? -off2 : off2;
		worst = off > worst ? off : worst;
		worst = off2 > worst ? off2 : worst;
	}
	CHECK(worst < 1100, "the time"); /* a millisecond is what clock_ms() rounds */
	coarse = 40;
	feed_us = 0;
	decisions();
	printf("after %.0f s at most %.2f ms wrong\n%s: clock\n", us / 1e6, worst / 1000, fails ? "FAILED" : "all passed");
	return fails != 0;
}
