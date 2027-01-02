/* Host test of the radio (radio.c, radio_hw.c) on a model of the chip that listens to the two wires themselves, and of the sound input
 * with its DMA channel: finding stations near and far, in every region, what they send along, and all that can go wrong with the chip. */
#include <stdio.h>
#include <stdlib.h>
#include "radio.h"
#include "hw.h"
#include "lcd.h"
#include "player.h"
#include "audio.h"
#include "guard.h"
#include "settings.h"
#include "tapes.h"
#include "rda5807.h"

struct settings set;
int guard_jack(void) { return fm_antenna ? JACK_PHONES : JACK_EMPTY; }
static int tapes; /* recordings that had to end */
void tape_end(void) { tapes++; }

static int fails;
#define CHECK(c, m) do { if (!(c)) { printf("FAIL %s:%d %s (state %d, %u kHz, '%s', '%s')\n", __FILE__, __LINE__, m, radio_state, radio_khz, radio_name, radio_text); fails++; } } while (0)

static uint64_t t = 1000000 * 96ull; /* turns of the processor */
uint32_t cycles(void);
uint32_t clock_ms(void) { return (uint32_t)(t / 96000); }
void delay(uint32_t u) { t += u * 48000; }
uint8_t shared_buf[SHARED_BUF];

/* ---------- the wires: a line is up unless somebody pulls it down ---------- */
static uint32_t out, in, pad[64], other;
static int scl = 1, sda = 1, pull, bits, phase, byte, count, both, unheard; /* unheard: so many commands that begin now get no answer */
static uint8_t box[64];
enum { IDLE, ADDRESSED, TAKING, GIVING };

static void wires(void)
{
	int c = pad[24] & 0x40 ? out >> 24 & 1 : 1, drives = (pad[25] & 0x40) != 0, d = drives ? out >> 25 & 1 : !pull;
	if (drives && pull && (out >> 25 & 1) && c)
		both++; /* one up, one down */
	if (c && scl && d != sda) { /* start and stop: the data wire moves while the clock is up */
		if (!d) {
			phase = ADDRESSED;
			bits = count = pull = 0;
		} else {
			if (phase == TAKING)
				fm_write(box, count);
			phase = IDLE;
		}
	} else if (c && !scl && phase != IDLE) { /* a bit counts when the clock goes up */
		if (bits < 8 && phase != GIVING)
			byte = (byte << 1 | d) & 0xff;
		if (bits == 8 && phase == GIVING && d) /* that was enough */
			phase = IDLE;
		bits++;
	} else if (!c && scl && phase != IDLE) { /* and the other side changes it when it has come down */
		if (bits == 8) {
			pull = 0;
			if (phase == ADDRESSED) {
				pull = (byte & 0xfe) == 0x20 && !fm_gone && !unheard;
				if (pull && byte & 1)
					fm_read(box, sizeof(box) > 12 ? 12 : 0);
			} else if (phase == TAKING) {
				box[count++] = (uint8_t)byte;
				pull = 1;
			}
		} else if (bits == 9) {
			bits = pull = 0;
			if (phase == ADDRESSED)
				phase = (byte & 0xfe) == 0x20 && !fm_gone && !unheard ? byte & 1 ? GIVING : TAKING : IDLE;
			unheard -= unheard && phase == IDLE;
		}
		if (phase == GIVING && bits < 8)
			pull = !(box[count % 12] >> (7 - bits) & 1);
		if (phase == GIVING && bits == 7)
			count++;
	}
	scl = c;
	sda = drives ? d : !pull;
}

/* ---------- the sound: only its places ---------- */
static uint64_t in_t, out_t;
static uint32_t out_from, dma[8], adc[32]; /* the input's channel: 1 = it runs, 4 = where to, 6 = how many bytes, 7 = how many are left */
static int opened, plays, slow;
static uint32_t place(uint64_t since) { return (uint32_t)((t - since) / 2000 * 4); }

static void input(void)
{
	static uint32_t was;
	uint32_t runs = dma[1] & 1;
	if (runs && !was) {
		CHECK(dma[4] == (uint32_t)(uintptr_t)shared_buf && dma[6] == SHARED_BUF, "ring");
		CHECK((adc[0] & 3) == 3, "both channels");
		in_t = t;
		opened++;
	}
	opened -= !runs && was;
	was = runs;
	if (runs)
		dma[7] = SHARED_BUF - place(in_t) % SHARED_BUF;
}

uint32_t cycles(void) { wires(); input(); t += 30; return (uint32_t)t; }

volatile uint32_t *sim_reg(uint32_t a)
{
	wires();
	input();
	t += 10;
	if (a >= 0xc0070600 && a < 0xc0070620) return &dma[(a - 0xc0070600) / 4];
	if (a >= 0xc0181000 && a < 0xc0181080) return &adc[(a - 0xc0181000) / 4];
	in = (uint32_t)sda << 25 | (uint32_t)scl << 24;
	if (a == 0xc01c0200) return &out;
	if (a == 0xc01c0230) return &in;
	if (a >= 0xc01c0004 && a < 0xc01c0104) return &pad[(a - 0xc01c0004) / 4];
	return &other;
}

void audio_drop(void) { plays = 0; }
void audio_ring(void *r, uint32_t n, uint32_t from) { CHECK(r == shared_buf && n == SHARED_BUF && from < n && !(from & 511), "ring"); out_t = t; out_from = from; plays = 1; }
uint32_t audio_left(void) { return SHARED_BUF - (out_from + place(out_t) * (slow ? 9u : 10u) / 10) % SHARED_BUF; }

static int picture; /* so many ms go into drawing between two calls */
static void run(int ms)
{
	for (uint32_t end = clock_ms() + (uint32_t)ms; (int32_t)(end - clock_ms()) > 0; t += (1 + (uint32_t)picture) * 96000) {
		static int last;
		int n;
		radio_poll();
		CHECK(!plays || radio_state != RADIO_OFF, "sound without the radio");
		if (radio_piece(&n, &last))
			CHECK(n == 1152, "piece");
	}
}

/* until it plays; the ms that took */
static int settled(void)
{
	uint32_t t1 = clock_ms();
	do
		run(5);
	while (radio_state != RADIO_ON && radio_state != RADIO_FAILED && clock_ms() - t1 < 40000);
	return (int)(clock_ms() - t1);
}

/* the next station: at first it still measures the one it is at */
static int find(int dir)
{
	radio_search(dir);
	run(150);
	return settled();
}

static void on(uint32_t khz)
{
	radio_stop();
	radio_khz = khz;
	radio_start();
	settled();
}

/* goes through all stations once: are these the ones of the place? */
static void round_trip(const char *what, int dir)
{
	int n = 0, wrong = 0;
	uint32_t first = 0;
	for (const struct fm_station *s = fm_place; s->khz; s++)
		n++;
	for (int i = 0; i < n + 1; i++) {
		find(dir);
		const struct fm_station *s = fm_now();
		if (!s) {
			printf("%s: no station at %u kHz\n", what, radio_khz);
			wrong++;
		}
		first = i ? first : radio_khz;
		if (i == n && first != radio_khz) {
			printf("%s: %u and not %u kHz after all %d\n", what, radio_khz, first, n);
			wrong++;
		}
		run(200); /* it is stronger by then */
	}
	CHECK(!wrong, what);
}

static void find_them(void)
{
	fm_write((const uint8_t[]){ 0xd2, 0x01 }, 2); /* as a restart leaves it */
	unheard = 2;
	chip_off_start();
	CHECK(!(fm_reg[2] & 1) && radio_state == RADIO_OFF, "off at the start");
	radio_start(); /* for the first time ever */
	settled();
	CHECK(radio_state == RADIO_ON && radio_khz == 88300 && fm_sounds() && plays, "first station");
	run(200);
	CHECK(radio_bars == 3 && !radio_nothing, "strength");
	run(20000);
	CHECK(!strcmp(radio_name, "WAVE 88") && !strcmp(radio_text, "Jazz at night: Blue Hour Trio - Lantern"), "name and text");
	CHECK(radio_got > 60 && radio_lost && radio_mark == 0x1000 + 883 * 7, "counted");
	fm_text = 1;
	uint32_t rev = radio_rev;
	run(12000);
	CHECK(!strcmp(radio_text, "Another song now") && radio_rev - rev < 6, "another text, without halves of both");
	fm_text = 0;
	find(1);
	CHECK(radio_khz == 91500 && !radio_name[0] && !radio_text[0], "next station");
	radio_search(1);
	run(200);
	CHECK(!fm_sounds(), "silent while it searches");
	settled();
	CHECK(radio_khz == 101900 && fm_sounds(), "past the player's own clock");
	run(12000);
	CHECK(!strcmp(radio_name, "NIGHT FM") && !strcmp(radio_text, "Now: Zo\xc3\xa9 Lune - Nuit claire") && radio_stereo, "accents, stereo");
	find(1);
	run(16000);
	CHECK(radio_khz == 107100 && !strcmp(radio_name, "107.1") && strlen(radio_text) == 64 + 1, "a text of full length, a name in the middle"); /* Å takes two bytes */
	find(1);
	CHECK(radio_khz == 88300, "around the end");
	find(-1);
	CHECK(radio_khz == 107100, "and back");
	radio_tune(107000, 0); /* seen from beside it */
	settled();
	run(200);
	find(1);
	CHECK(radio_khz == 107100, "a little beside it");
	radio_stop(); /* the search has to know what it begins on, not take what is seen beside that for another */
	radio_start();
	radio_search(1);
	run(1500);
	settled();
	CHECK(radio_khz == 88300, "a search while it is being switched on");
	radio_tune(88400, 0);
	radio_tune(88300, 0);
	find(1);
	CHECK(radio_khz == 91500, "a search at once after tuning");
	round_trip("all up", 1);
	round_trip("all down", -1);
	radio_search(1); /* a second press while it still searches: on from there */
	run(700);
	find(1);
	CHECK(fm_now(), "two presses");
}

static void by_hand(void)
{
	radio_tune(107200, 0);
	radio_tune(107300, 0);
	radio_tune(107400, 0);
	settled();
	run(300);
	CHECK(radio_khz == 107400 && !radio_bars && fm_khz() == 107400, "by hand, quickly");
	radio_tune(108100, 0);
	CHECK(radio_khz == 87500, "by hand around the end");
	radio_tune(87400, 0);
	settled();
	CHECK(radio_khz == 108000 && fm_khz() == 108000, "and back");
}

static void trouble(void)
{
	int ms;
	on(101900);
	run(3000);
	tapes = 0;
	fm_gone = 1; /* no answer for a while */
	run(2000);
	fm_gone = 0;
	run(3000);
	CHECK(radio_state == RADIO_ON && radio_khz == 101900 && fm_sounds() && opened == 1, "back after it had gone");
	fm_dip(); /* it answers, and knows nothing any more */
	run(2500);
	CHECK(radio_state == RADIO_ON && radio_khz == 101900 && fm_sounds() && opened == 1, "back after a dip of the voltage");
	radio_search(1);
	run(300);
	fm_dip();
	ms = settled();
	CHECK(radio_khz == 101900 && fm_sounds() && ms < 3000, "a dip during a search");
	slow = 1; /* input and output drift apart */
	run(2000);
	slow = 0;
	run(2000);
	CHECK(radio_state == RADIO_ON && fm_sounds() && plays && opened == 1, "sound in step again");
	CHECK(!tapes, "a recording goes on through all that");
	run(4000);
	radio_stop();
	run(1000);
	radio_start();
	run(900);
	CHECK(radio_state == RADIO_ON && !strcmp(radio_name, "NIGHT FM") && !radio_text[0], "after a pause it is still called that");
	on(101800);
	CHECK(!radio_name[0], "but not what is beside it");
	/* no headphones, no stations */
	fm_antenna = 0;
	radio_tune(101900, 0);
	settled();
	ms = find(1);
	CHECK(radio_nothing && radio_khz == 101900 && ms < 15000 && !fm_sounds(), "nothing found: back to where it was, silently");
	radio_tune(102000, 0);
	settled();
	CHECK(!radio_nothing && fm_sounds(), "but by hand one may listen anywhere");
	radio_tune(101900, 1);
	settled();
	CHECK(radio_nothing && !fm_sounds(), "only a look");
	radio_tune(101900, 0);
	settled();
	unheard = 2;
	radio_stop();
	CHECK(!opened && !plays && !fm_sounds() && !(fm_reg[2] & 1) && radio_khz == 101900 && tapes, "off again, even if it does not hear that at once");
	on(0);
	CHECK(radio_nothing && radio_khz == 87500, "nothing at all");
	radio_stop();
	CHECK(!radio_khz, "a search that found nothing is repeated the next time");
	fm_antenna = 1;
	radio_start();
	settled();
	CHECK(radio_khz == 88300, "found now");
	radio_stop();
	radio_start(); /* off in the middle of starting, and the player busy at the worst moment */
	run(20);
	radio_stop();
	radio_start();
	t += 3000 * 96000ull;
	settled();
	CHECK(radio_state == RADIO_ON && radio_khz == 88300 && fm_sounds() && fm_reg[5] == 0x88af, "started in a hurry");
	radio_stop();
	fm_gone = 1;
	radio_start();
	settled();
	CHECK(radio_state == RADIO_FAILED && !fm_sounds(), "no such chip");
	fm_gone = 0;
	radio_stop();
}

static void places(void)
{
	char name[17];
	fm_place = fm_city;
	on(0);
	CHECK(radio_khz == 87600, "the first of many");
	round_trip("a city up", 1);
	round_trip("a city down", -1);
	on(96000);
	run(3000);
	CHECK(!strcmp(radio_name, "GOLD"), "a real station where the player's own clock is");
	on(90100); /* its name changes all the time: never a mixture of two */
	for (int i = 0; i < 6000; i++) {
		run(10);
		CHECK(!radio_name[0] || !strcmp(radio_name, "NOW PLAY") || !strcmp(radio_name, "JAZZ FM"), "a mixture of names");
	}
	CHECK(radio_name[0], "one of its names");
	on(99400);
	run(5000);
	CHECK(!strcmp(radio_name, "S\xc3\x9c""D"), "an accent in a name");

	set.region = AMERICA;
	fm_place = fm_america;
	on(0);
	CHECK(radio_khz == 87900 && !(fm_reg[4] & 0x800), "America: the first, with its own treble");
	round_trip("America up", 1);
	round_trip("America down", -1);
	radio_tune(100300 + 200, 0);
	CHECK(radio_khz == 100500, "the next channel there");
	radio_tune(100200, 0);
	CHECK(radio_khz == 100100, "from an even tenth to an odd one");
	radio_tune(108100, 0);
	CHECK(radio_khz == 87500, "around the end there");
	radio_tune(87300, 0);
	CHECK(radio_khz == 107900, "and back there");

	set.region = JAPAN;
	fm_place = fm_japan;
	on(0);
	CHECK(radio_khz == 76100 && fm_khz() == 76100 && fm_reg[4] & 0x800, "Japan: the first");
	round_trip("Japan up", 1);
	round_trip("Japan down", -1);
	radio_tune(103200, 0);
	settled();
	CHECK(radio_khz == 76000 && fm_khz() == 76000, "there is nothing up there");

	set.region = EUROPE; /* far away from everything */
	fm_place = fm_far;
	on(0);
	run(100);
	CHECK(fm_now() && !radio_nothing, "a weak one");
	run(40000);
	CHECK(!strcmp(radio_name, radio_khz == 89700 ? "FAR AWAY" : "ISLAND"), "its name, however long it takes");
	find(1);
	CHECK(radio_khz == 89700 || radio_khz == 103200, "and what is weaker");
	int weak = 0, weaker = 0;
	for (picture = 0; picture < 45; picture += 4) /* however long a picture takes meanwhile */
		for (int i = 0; i < 40; i++) { /* the chip sees them only most of the time */
			radio_tune(108000, 1);
			run(150 + i * 7);
			radio_keen = 2;
			find(1);
			weaker += radio_khz == 89700;
			if (radio_khz == 89700)
				find(1);
			weak += radio_khz == 103200;
		}
	CHECK(weak >= 456 && weaker >= 456, "95 in 100 of the weak ones are not passed over");
	radio_keen = 0;
	fm_place = fm_home; /* between 91.5 and the next there are 103 empty channels */
	for (picture = 0; picture < 45; picture++) {
		on(88300);
		find(1);
		int ms = find(1), most = picture > 40 ? picture : 40; /* for a channel: the 40 ms that the chip needs, or one picture */
		CHECK(radio_khz == 101900 && ms < 104 * (most + 6) + 300, "no channel takes much longer than the chip needs");
	}
	picture = 0;

	/* names from the list, and into it */
	fm_place = fm_home;
	set.region = ANYWHERE;
	nstations = 2;
	stations[0] = (struct station){ .at = 883 };
	stations[1] = (struct station){ .at = 1019 | FAVOURITE };
	memcpy(stations[1].name, "MY NAME ", 8);
	on(101900);
	CHECK(!strcmp(radio_name, "MY NAME"), "its name before it says that");
	run(4000);
	CHECK(!strcmp(radio_name, "NIGHT FM") && !memcmp(stations[1].name, "MY NAME ", 8), "and then what it says");
	on(88300);
	run(4000);
	radio_letters(name, stations[0].name, 8);
	CHECK(stations_new && !strcmp(name, "WAVE 88") && STATION_KHZ(&stations[1]) == 101900 && !station_at(88400), "the list learns it");
	nstations = 0;

	/* in a pocket: it fades so much that half is lost */
	fm_fading = 1;
	on(101900);
	int gone = 0;
	for (int i = 0; i < 600; i++) {
		run(100);
		gone += strcmp(radio_name, "NIGHT FM") && i > 200;
	}
	CHECK(!gone && radio_state == RADIO_ON, "fading: name and station stay");
	fm_fading = 0;
	radio_stop();
}

int main(void)
{
	find_them();
	by_hand();
	trouble();
	places();
	CHECK(!both, "both ends pulled at a wire");
	printf(fails ? "radio_test: %d FAILED\n" : "radio_test: all passed\n", fails);
	return fails != 0;
}
