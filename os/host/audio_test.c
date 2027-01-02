/* Host test of the sound queue (audio.c): every piece is played once, in order and unchanged, with nothing but silence
 * between late ones; and what is cut off, or begins in the middle, does not click. */
#include <string.h>
#include <math.h>
#include <unistd.h>
#include <sys/wait.h>
#include "dma.h"
#include "../../sim/limit.h"

static int bufs; /* that take turns: the player can use the last one for something else */

static void run(int pieces, uint32_t decode_max, int late_every, int halts, uint32_t st)
{
	step = st;
	int b = 0;
	uint32_t id = want;
	uint32_t u0 = audio_underruns, s0 = late_silence;
	uint32_t r0 = repeats;
	audio_start(48000, 0);
	for (int i = 0; i < pieces && fails < 5; i++) {
		uint32_t len = AUDIO_BYTES;
		if (i == pieces - 1)
			len = 400;
		if (bufs < AUDIO_BUFS) /* then there has to be room before the next one is filled */
			CHECK(!audio_queue(0, 0), "waiting refused");
		/* What has just finished is left alone for one more turn, which is used up when the list is one step ahead. */
		CHECK(i < bufs || transfers - latest[b] >= (st > 100 ? 1 : 2), "filled again too early");
		serial[b] = id++;
		t += (uint32_t)rand() % decode_max;
		for (int k = rand() % 8; k; k--) /* wait loops elsewhere */
			wdt_feed();
		if (late_every && rand() % late_every == 0)
			for (int k = rand() % 60; k; k--) { /* a slow card: up to 0.6 s, but its wait loop runs */
				t += (uint32_t)rand() % 1000000;
				wdt_feed();
			}
		if (halts && rand() % 50 == 0) {
			audio_halt();
			t += (uint32_t)rand() % 9000000;
			hw();
			audio_resume(48000);
			hw();
		}
		int e = audio_queue(buf[b], len);
		CHECK(!e, "queue refused");
		b = (b + 1) % bufs;
	}
	audio_stop();
	hw();
	CHECK(want == id, "pieces were lost at the end");
	if (!halts)
		CHECK(repeats - r0 <= (st > 100 ? 40 : 0), "a piece came twice");
	if (!late_every)
		CHECK(audio_underruns == u0 && late_silence - s0 <= 2, "gap although the decoder kept up");
}

/* Nobody looks after the queue until the piece that plays is over, and the one behind it as well, to the cycle: one comes twice, but none is lost. */
static void whole_piece_late(int rounds)
{
	step = 900;
	for (int round = 0; round < rounds && fails < 5; round++) {
		uint32_t id = want;
		audio_start(48000, 0);
		for (int i = 0, b = 0; i < 40; i++, b = (b + 1) % AUDIO_BUFS) {
			if (i > 4)
				t = ends + AUDIO_BYTES / 4 * sample - (uint32_t)rand() % 8000;
			serial[b] = id++;
			CHECK(!audio_queue(buf[b], AUDIO_BYTES), "queue refused");
		}
		audio_stop();
		hw();
		CHECK(want == id, "pieces were lost at the end");
	}
}

/* Drawing, one strip after the other, with nothing but wdt_feed() in between: that alone has to keep the queue full, though a
 * strip takes nearly as long as a piece lasts, and a piece needs to be decoded too. */
static int ahead, next_buf;
static uint32_t next_id, last_id, decode_time;
int player_pump(void)
{
	if (!ahead || next_id == last_id)
		return 0;
	ahead = 0;
	t += decode_time / 2 + (uint32_t)rand() % (decode_time / 2);
	serial[next_buf] = next_id++;
	CHECK(!audio_queue(buf[next_buf], AUDIO_BYTES), "queue refused");
	next_buf = (next_buf + 1) % AUDIO_BUFS;
	return ahead = 1;
}

static void drawing(int strips, uint32_t strip, uint32_t decode)
{
	uint32_t u0 = audio_underruns, s0 = late_silence, r0 = repeats;
	next_id = want;
	last_id = want + 1000000;
	decode_time = decode;
	next_buf = 0;
	audio_start(48000, 0);
	for (int i = 0; i < 2; i++) {
		serial[i] = next_id++;
		CHECK(!audio_queue(buf[i], AUDIO_BYTES), "queue refused");
	}
	next_buf = 2;
	ahead = 1;
	for (int i = 0; i < strips && fails < 5; i++) {
		wdt_feed();
		CHECK(next_id - want >= AUDIO_BUFS - 4, "not filled up"); /* one plays, the next has begun or is about to */
		t += strip;
		hw();
	}
	last_id = next_id;
	audio_stop();
	ahead = 0;
	hw();
	CHECK(want == next_id && audio_underruns == u0 && late_silence - s0 <= 2 && repeats == r0, "drawing stops the sound");
}

/* A deep, loud note, for ever. The other side counts: that tells where in it a sample is from. */
static uint32_t note(uint32_t i) { return (uint32_t)(uint16_t)(int16_t)lrint(28000 * sin(i * .05)) | (i % 30000 + 1) << 16; }
static uint32_t noted;

static void add(uint32_t n)
{
	static int b;
	for (uint32_t i = 0; i < n; i++)
		buf[b][i] = note(noted++);
	serial[b]++;
	CHECK(!audio_queue(buf[b], n * 4), "queue refused");
	b = (b + 1) % AUDIO_BUFS;
}

static void play(uint32_t samples)
{
	for (uint64_t end = t + (uint64_t)samples * sample; t < end; t += 100 * CYCLES_PER_MS / 1000)
		wdt_feed();
	hw();
}

static int left(uint32_t i) { return (int16_t)out[i]; }

/* The converter gets nothing any more after `end` samples: is it silent already? */
static int soft_end(uint32_t end)
{
	int most = 0;
	for (uint32_t i = end < 16 ? 0 : end - 16; i < end; i++)
		most = abs(left(i)) > most ? abs(left(i)) : most;
	return !most;
}

/* the sharpest one: this note has 4, a click up to 30000 */
static int corner(void)
{
	int most = 0;
	for (uint32_t i = 3; i < nout; i++) {
		int v = abs(left(i) - 3 * left(i - 1) + 3 * left(i - 2) - left(i - 3));
		most = v > most ? v : most;
	}
	return most;
}

/* Begins in the middle, stops at any moment, goes on, is cut off: with a short piece among the others, or with a slow decoder. */
static void cuts(uint32_t hz, int rounds)
{
	static const uint32_t none[64];
	sample = 96000000 / hz;
	for (int round = 0; round < rounds && fails < 5; round++) {
		uint32_t from = noted = (uint32_t)rand() % 100000, cut, n = rand() % 3 ? 1152 : 1024;
		nout = 0;
		audio_start(hz, 1);
		for (int i = 0; i < 4; i++)
			add(i == 1 && round % 2 ? 32 + (uint32_t)rand() % (n - 32) : n);
		play((uint32_t)rand() % (2 * n) + 300);
		audio_halt();
		hw();
		cut = nout;
		CHECK(soft_end(cut), "stopped with a click");
		CHECK(cut < 700 || out[300] == note(from + 300), "not the note");
		memcpy(out + nout, none, sizeof(none));
		nout += 64;
		uint32_t u0 = audio_underruns;
		audio_resume(hz);
		hw();
		t += round % 2 ? 0 : 18 * CYCLES_PER_MS;
		for (int i = 0; i < 3; i++)
			add(n);
		CHECK(audio_underruns == u0, "too late with the second piece");
		play(1500);
		/* on from where it was: nothing twice, and little left out */
		uint32_t at = cut + 300, lost = ((out[at + 64] >> 16) - 1 + 30000 - (from + at) % 30000) % 30000;
		CHECK(out[at + 64] == note(from + at + lost) && lost < 500, "goes on at another place");
		audio_drop();
		hw();
		CHECK(soft_end(nout), "cut off with a click");
		memcpy(out + nout, none, sizeof(none));
		nout += 64;
		CHECK(corner() < 60, "a click");
	}
	sample = 2000;
}

/* One song after the other, as if they were parts of this note: each joins the one before, and not a sample is different. When the last one
 * has run out this is no gap. */
static void songs(uint32_t hz, int rounds)
{
	sample = 96000000 / hz;
	for (int round = 0; round < rounds && fails < 5; round++) {
		uint32_t from = noted = (uint32_t)rand() % 100000, u0 = audio_underruns;
		nout = 0;
		audio_start(hz, 0);
		for (int song = 0; song < 6; song++) {
			for (int i = 1 + rand() % 5; i; i--) {
				add(i == 1 ? 900 + (uint32_t)rand() % 252 : 1152);
				audio_ending = 0;
			}
			audio_ending = 1;
			play((uint32_t)rand() % 800);
		}
		play(20000);
		hw();
		CHECK(audio_underruns == u0, "a song that is over counts as a gap");
		for (uint32_t i = 0; i < nout && fails < 5; i++)
			CHECK(out[i] == (i < noted - from ? note(from + i) : 0), "a song does not join the one before as it is");
		CHECK(nout >= noted - from, "something of the songs is missing");
		audio_stop();
	}
	sample = 2000;
}

/* Should the channel ever not say how far it is: a click then, but it stops, soon, and goes on. */
static void no_count(void)
{
	for (odd = 1; odd < 3; odd++)
		for (int round = 0; round < 50; round++) {
			nout = 0;
			audio_start(48000, 0);
			for (int i = 0; i < 4; i++)
				add(1152);
			play((uint32_t)rand() % 3000);
			uint64_t t0 = t;
			audio_halt();
			CHECK(t - t0 < 25 * CYCLES_PER_MS, "stopping takes long");
			hw();
			CHECK(!on, "it does not stop");
			audio_resume(48000);
			for (int i = 0; i < 9; i++)
				add(1152);
			CHECK(on, "it does not go on");
			audio_drop();
			hw();
		}
	odd = 0;
}

static void ring_cut(void)
{
	ringing = 1;
	for (int round = 0; round < 100 && fails < 5; round++) {
		for (int i = 0; i < 4608; i++)
			ring[i] = (uint32_t)(uint16_t)(int16_t)lrint(28000 * sin(2 * M_PI * 36 * i / 4608));
		nout = turns = 0;
		audio_ring(ring, sizeof(ring), ring_from = (uint32_t)rand() % 36 * 512);
		play((uint32_t)rand() % 12000);
		audio_drop();
		hw();
		CHECK(soft_end(nout), "the radio stops with a click");
		CHECK(corner() < 60, "a click in the radio");
	}
	ringing = 0;
}

static void given_up(int s) { (void)s; _exit(audio_timeouts == 10 ? 42 : 1); }

/* A channel that stays dead (once already, in main) although it is set up again must end in a loop that feeds no watchdog. */
static int dead_for_good(void)
{
	int st = 0;
	pid_t p = fork();
	if (!p) {
		audio_timeouts = 0;
		limit(5, given_up); /* it gets there within a fifth of one second */
		audio_start(44100, 0);
		for (int i = 0; i < 1000; i++)
			if (audio_queue(buf[i % AUDIO_BUFS], AUDIO_BYTES))
				audio_resume(44100);
		_exit(2);
	}
	waitpid(p, &st, 0);
	return WIFEXITED(st) && WEXITSTATUS(st) == 42;
}

int main(void)
{
	int other = getenv("SEED") ? atoi(getenv("SEED")) * 4 : 0;
	for (int seed = other; seed < other + 4; seed++) {
		srand((unsigned)seed);
		repeats = 0;
		bufs = AUDIO_BUFS - seed % 2;
		run(600, 1500000, 0, 0, 40);  /* decoding takes 0-16 ms of the 24 ms */
		run(600, 1500000, 20, 0, 40); /* and is late now and then */
		run(600, 1500000, 0, 1, 40);  /* pauses */
		run(6000, 1500000, 20, 0, 900); /* far more chances to meet a completion mid-way */
		run(1, 1000, 0, 0, 40);
		run(2, 1000, 0, 0, 40);
	}
	/* pieces that go right into the registers, just as the one before ends */
	for (int seed = 40 + 4 * other; seed < 56 + 4 * other && !fails; seed++) {
		srand((unsigned)seed);
		repeats = 0;
		run(6000, 1500000, 20, 0, 900);
	}
	whole_piece_late(100);
	step = 40;
	drawing(3000, 500000, 800000);   /* strips of 5 ms, up to 8 ms for a piece of 24 */
	drawing(3000, 1900000, 800000);  /* 20 ms */
	drawing(3000, 1000000, 1500000); /* 10 ms, and up to 16 ms for a piece */
	for (ring_from = 0; ring_from < sizeof(ring); ring_from += 512) {
		turns = 0;
		ringing = 1;
		audio_ring(ring, sizeof(ring), ring_from);
		for (int k = 0; k < 400; k++) {
			t += 100000;
			uint32_t left = audio_left();
			CHECK(left <= sizeof(ring) && !(left & 3), "place in the ring");
			wdt_feed();
		}
		CHECK(turns > 3, "the ring stopped");
		audio_halt();
		hw();
		ringing = 0;
	}
	out = malloc(1 << 20);
	cuts(48000, 400);
	cuts(8000, 60);
	songs(48000, 120);
	songs(8000, 30);
	no_count();
	ring_cut();
	free(out);
	out = 0;
	hung = 1; /* a dead channel must come back as an error, not hang */
	audio_start(44100, 0);
	int e = 0;
	for (int i = 0; i < 9 && !e; i++)
		e = audio_queue(buf[i % AUDIO_BUFS], AUDIO_BYTES);
	CHECK(e == -2, "dead channel not noticed");
	CHECK(dead_for_good(), "no restart with a dead channel");
	for (uint32_t hz = 0; hz < 400000; hz++) {
		uint32_t d = audio_divider(hz);
		CHECK(!d || d * hz == 192000 || d * hz == 176400, "wrong divider");
	}
	static const uint32_t ok[] = { 8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000, 88200, 96000 };
	for (unsigned i = 0; i < sizeof(ok) / sizeof(ok[0]); i++)
		CHECK(audio_divider(ok[i]), "rate missing");
	printf(fails ? "audio_test: %d FAILED\n" : "audio_test: all passed\n", fails);
	return fails != 0;
}
