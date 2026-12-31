/* Host test of the equalizer (eq.c): what each tone does to each pitch, at every rate; clean at full scale; loud music stays
 * loud; no click when it changes, when a song begins or after winding; "Off" leaves every bit as it was. */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "codec.h"
#include "eq.h"
#include "settings.h"

struct settings set;
static int fails;
#define CHECK(c, ...) do { if (!(c)) { printf("FAIL %s:%d ", __FILE__, __LINE__); printf(__VA_ARGS__); puts(""); fails++; } } while (0)

#define N 16384 /* samples that are measured, after as many to settle */
static const int rates[] = { 8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000 };
static const double band[TONE_BANDS] = { 60, 230, 910, 3600, 14000 };
static const int full[TONE_BANDS] = { 7, 7, 7, 7, 7 }, zigzag[TONE_BANDS] = { 7, -7, 7, -7, 7 }, least[TONE_BANDS] = { -8, -8, -8, -8, -8 };
static uint32_t seed = 1;

static uint32_t rnd(uint32_t n) { return (seed = seed * 1664525 + 1013904223) / 65536 % n; }
static double db(double x) { return 20 * log10(x + 1e-9); }

static void choose(int t, const int *own)
{
	set.tone = (uint8_t)t;
	for (int i = 0; own && i < TONE_BANDS; i++)
		set.bands[i] = own[i] & 15;
}

/* Through tone() as the player does it, in pieces of `most` samples, or of any length (0). Each has only the memory that is
 * promised: an even number of samples from a whole word on. */
static void run(int16_t *s, int n, int channels, int hz, int most)
{
	for (int m; n > 0; n -= m, s += m * channels) {
		m = most ? most : 1 + (int)rnd(PIECE);
		m = m > n ? n : m;
		int16_t *p = malloc((size_t)(m * channels + 1) / 2 * 4);
		memcpy(p, s, (size_t)(m * channels) * 2);
		tone(p, m, (uint32_t)channels, (uint32_t)hz);
		memcpy(s, p, (size_t)(m * channels) * 2);
		free(p);
	}
}

/* how much of a pitch there is in N samples, for one with a whole number of waves in them */
static double level(const int16_t *s, int channels, int waves)
{
	double a = 0, b = 0;
	for (int i = 0; i < N; i++) {
		double x = 2 * M_PI * ((long)i * waves % N) / N;
		a += s[i * channels] * sin(x);
		b += s[i * channels] * cos(x);
	}
	return sqrt(a * a + b * b) * 2 / N;
}

static void test_names(void)
{
	int seen = 0, t = 0;
	for (int i = 0; i < NTONES; i++) {
		seen |= 1 << t;
		CHECK(tone_name[t][0] && memchr(tone_name[t], 0, sizeof(tone_name[t])), "tone %d has no name", t);
		CHECK(tone_next(tone_next(t, 1), -1) == t && tone_next(tone_next(t, -1), 1) == t, "there and back from tone %d", t);
		t = tone_next(t, 1);
	}
	CHECK(!t && seen == (1 << NTONES) - 1, "not all of them once around");
	static const char *const kept[] = { "Off", "Bass", "Rock", "Voice", "Clear", "Soft" }; /* the numbers of older versions */
	for (int i = 0; i < 6; i++)
		CHECK(!strcmp(tone_name[i], kept[i]), "%s has another number", kept[i]);
	for (int v = 0; v < 16; v++) {
		choose(TONE_OWN, (int[]){ v, 0, 0, 0, 15 - v });
		CHECK(tone_band(TONE_OWN, 0) == (v < 8 ? v : v == 8 ? -7 : v - 16) && tone_band(TONE_OWN, 4) == (v > 7 ? 15 - v : v == 7 ? -7 : -1 - v), "own band %d", v);
	}
}

static void test_off(void)
{
	static int16_t s[2 * N], was[2 * N];
	for (int i = 0; i < 2 * N; i++)
		s[i] = (int16_t)(rnd(65536) - 32768);
	memcpy(was, s, sizeof(s));
	for (int own = 0; own < 2; own++)
		for (int channels = 1; channels < 3; channels++) {
			choose(own ? TONE_OWN : 0, (int[TONE_BANDS]){ 0 });
			tone_reset();
			run(s, N, channels, 44100, 0);
			CHECK(!memcmp(s, was, sizeof(s)), "%s is not as it was", own ? "a flat one" : "off");
		}
}

/* Forty pitches at once, quiet enough for the limiter to rest: each as loud as tone_power() says, which the screen shows, and
 * those of the bands as the tone asks for. */
static void test_response(int t, const int *own, int hz)
{
	enum { PITCHES = 40 };
	static int16_t s[4 * N];
	static double sum[N];
	struct tone_shape shape;
	int waves[PITCHES + TONE_BANDS], pitches = 0;
	double got[PITCHES + TONE_BANDS], least = 99, most = -99, common = 0;
	choose(t, own);
	for (int i = 0; i < PITCHES + TONE_BANDS; i++) {
		double f = i < TONE_BANDS ? band[i] : 25 * pow(hz * .47 / 25, (i - TONE_BANDS) / (PITCHES - 1.));
		waves[pitches] = (int)(f * N / hz + .5);
		if (f < hz * .48 && waves[pitches] > 6)
			pitches++;
	}
	memset(sum, 0, sizeof(sum));
	for (int k = 0; k < pitches; k++)
		for (int i = 0; i < N; i++)
			sum[i] += 250 * sin(2 * M_PI * ((long)i * waves[k] % N) / N + k * k);
	for (int i = 0; i < 2 * N; i++) {
		s[2 * i] = (int16_t)lrint(sum[i % N]);
		s[2 * i + 1] = (int16_t)-s[2 * i];
	}
	static int16_t was[2 * N];
	memcpy(was, s, sizeof(was));
	tone_reset();
	run(s, 2 * N, 2, hz, PIECE);
	tone_shape(&shape, t, (uint32_t)hz);
	for (int k = 0; k < pitches; k++) {
		got[k] = db(level(s + 2 * N, 2, waves[k]) / level(was, 2, waves[k]));
		double x = got[k] - 10 * log10(tone_power(&shape, (float)tan(M_PI * waves[k] / N)));
		least = fmin(least, x);
		most = fmax(most, x);
	}
	CHECK(most - least < .12, "%s at %d Hz: up to %.2f dB beside the curve that is shown", tone_name[t], hz, most - least);
	int n = 0;
	for (; n < TONE_BANDS && band[n] < hz * .4 && !(n == 3 && hz < 9000); n++)
		common += got[n] - TONE_DB * tone_band(t, n);
	double loud = 0;
	static const double weight[TONE_BANDS] = { .25, .36, .22, .14, .03 };
	for (int i = 0; i < TONE_BANDS; i++)
		loud += weight[i] * pow(10, TONE_DB * tone_band(t, i) / 10);
	double lower = loud > 1 ? 10 * log10(loud) : 0;
	for (int i = 0; i < n; i++)
		CHECK(fabs(got[i] - TONE_DB * tone_band(t, i) - common / n) < (hz > 40000 ? .2 : 1), "%s at %d Hz: %.0f Hz is %.2f dB louder instead of %.1f",
			tone_name[t], hz, band[i], got[i] - common / n, TONE_DB * tone_band(t, i));
	CHECK(fabs(common / n + lower) < .3, "%s at %d Hz: everything is %.2f dB quieter instead of %.2f", tone_name[t], hz, -common / n, lower);
}

/* A note at full scale: what is there besides it, once the limiter has settled. Its level may still creep. */
static double test_clean(int t, const int *own, double f)
{
	enum { SETTLE = 3 * N };
	static int16_t s[2 * (SETTLE + N)];
	static double part[4][N], v[N];
	int waves = (int)(f * N / 44100 + .5), top = 0;
	double sum = 0, rest = 0;
	choose(t, own);
	for (int i = 0; i < SETTLE + N; i++)
		s[2 * i] = s[2 * i + 1] = (int16_t)lrint(32767 * sin(2 * M_PI * ((long)i * waves % N) / N));
	tone_reset();
	run(s, SETTLE + N, 2, 44100, PIECE);
	for (int i = 0; i < N; i++) {
		double x = 2 * M_PI * ((long)i * waves % N) / N, u = (double)i / N - .5;
		v[i] = s[2 * (SETTLE + i)];
		top = abs(s[2 * (SETTLE + i)]) > top ? abs(s[2 * (SETTLE + i)]) : top;
		part[0][i] = sin(x);
		part[1][i] = cos(x);
		part[2][i] = u * sin(x);
		part[3][i] = u * cos(x);
		sum += v[i] * v[i];
	}
	for (int k = 0; k < 4; k++) { /* takes the note out, each part of it without the ones before */
		double e = 0, a = 0;
		for (int j = 0; j < k; j++) {
			double q = 0, r = 0;
			for (int i = 0; i < N; i++) {
				q += part[k][i] * part[j][i];
				r += part[j][i] * part[j][i];
			}
			for (int i = 0; i < N; i++)
				part[k][i] -= q / r * part[j][i];
		}
		for (int i = 0; i < N; i++) {
			e += part[k][i] * part[k][i];
			a += part[k][i] * v[i];
		}
		for (int i = 0; i < N; i++)
			v[i] -= a / e * part[k][i];
	}
	for (int i = 0; i < N; i++)
		rest += v[i] * v[i];
	double noise = db(sqrt(rest / sum)), floor = db(sqrt(N / 12. / sum)); /* that of 16 bits */
	CHECK(noise < fmax(-85, floor + 6), "%s, %.0f Hz at full scale: noise and distortion %.1f dB (top %d)", tone_name[t], f, noise, top);
	return noise;
}

/* the sharpest corner in n samples: a smooth sound has none, a click is one */
static int corner(const int16_t *s, int channels, int n)
{
	int most = 0;
	for (int i = 3; i < n; i++) {
		int v = abs(s[i * channels] - 3 * s[(i - 1) * channels] + 3 * s[(i - 2) * channels] - s[(i - 3) * channels]);
		most = v > most ? v : most;
	}
	return most;
}

static int wave(int16_t *s, int n, double f, double high, double phase)
{
	for (int i = 0; i < n; i++)
		s[2 * i] = s[2 * i + 1] = (int16_t)lrint(high * sin(2 * M_PI * f * i / 44100 + phase));
	return corner(s, 2, n);
}

/* From each tone to each other one while a loud deep note plays. */
static int test_change(void)
{
	enum { BEFORE = 24, AFTER_IT = 8, ALL = (BEFORE + AFTER_IT) * PIECE };
	static int16_t s[2 * ALL];
	static const int own[TONE_BANDS] = { 7, 3, -4, 6, -7 };
	int most = 0;
	for (int a = 0; a < NTONES; a++)
		for (int b = 0; b < NTONES; b++) {
			wave(s, ALL, 55, 32767, a + b);
			choose(a, own);
			tone_reset();
			run(s, BEFORE * PIECE, 2, 44100, PIECE);
			choose(b, own);
			run(s + 2 * BEFORE * PIECE, AFTER_IT * PIECE, 2, 44100, PIECE);
			int c = corner(s + 2 * (BEFORE - 1) * PIECE, 2, (AFTER_IT + 1) * PIECE);
			CHECK(c < 150, "a click of %d from %s to %s", c, tone_name[a], tone_name[b]);
			most = c > most ? c : most;
		}
	return most;
}

/* A song that begins, or goes on after winding, in the middle of a wave. */
static int test_start(void)
{
	static int16_t s[2 * (N + 3)];
	int most = 0;
	for (int t = 1; t < NTONES; t++) {
		choose(t, full);
		memset(s, 0, 12);
		int hard = wave(s + 6, N, 200, 30000, M_PI / 2);
		hard = corner(s, 2, N);
		tone_reset();
		run(s + 6, N, 2, 44100, PIECE);
		int c = corner(s, 2, PIECE);
		CHECK(hard > 29000 && c < 700, "a click of %d when it begins with %s", c, tone_name[t]);
		most = c > most ? c : most;
	}
	return most;
}

/* Something like music: many notes that come and go over beats of a drum, up to full scale. */
static double loud(const int16_t *s, int n)
{
	double e = 0;
	for (int i = 0; i < n; i++)
		e += (double)s[i] * s[i];
	return db(sqrt(e / n) / 32768);
}

static void music(int16_t *s, int n)
{
	double top = 0, *v = malloc((size_t)n * sizeof(*v));
	for (int i = 0; i < n; i++) {
		double t = i / 44100., beat = fmod(t, .5), x = .9 * exp(-beat * 9) * sin(2 * M_PI * 52 * beat + 3 * (1 - exp(-beat * 40)));
		for (int k = 0; k < 24; k++)
			x += .5 / (k + 4) * sin(2 * M_PI * 82.4 * pow(2, k * .25) * t + k * k) * (1 + sin(t * (1 + k % 5) + k));
		x += .06 * exp(-fmod(t + .25, .25) * 30) * ((int)rnd(2000) - 1000) / 1000;
		v[i] = tanh(1.6 * x); /* as loud as records are made */
		top = fmax(top, fabs(v[i]));
	}
	for (int i = 0; i < n; i++)
		s[i] = (int16_t)(v[i] / top * 32767);
	free(v);
}

static void test_loud(void)
{
	enum { LONG = 6 * 44100 };
	int16_t *was = malloc(LONG * 2), *s = malloc(LONG * 2);
	music(was, LONG);
	double before = loud(was, LONG);
	CHECK(before > -14, "that music is not loud: %.1f dB", before);
	for (int t = 1; t <= NTONES; t++) {
		choose(t < NTONES ? t : TONE_OWN, t < NTONES ? full : least);
		memcpy(s, was, LONG * 2);
		tone_reset();
		run(s, LONG, 1, 44100, PIECE);
		double d = loud(s, LONG) - before;
		if (t < TONE_OWN)
			CHECK(d < 1 && d > (t == 3 ? -6 : -3), "%s changes loud music by %.1f dB", tone_name[t], d);
		else
			CHECK(t == NTONES ? d < -9.5 && d > -11 : d > -1 && d < .5, "everything %s changes loud music by %.1f dB", t == NTONES ? "lowered" : "raised", d);
	}
	free(was);
	free(s);
}

/* A steady note under a loud drum: the limiter must not move it up and down with each beat. When the drum is over it comes back.
 * And the drum itself may hardly ever be cut off at the top. */
static double test_beats(void)
{
	enum { BEATS = 40, BEAT = 22050, WINDOW = 1764, DRUMS = 20 };
	int16_t *s = malloc(BEATS * BEAT * 4);
	double moves = 0;
	for (int t = 1; t < NTONES; t++) {
		double least = 1e9, most = 0, at_first, last = 0, cut = 0;
		for (int i = 0; i < BEATS * BEAT; i++) {
			double b = i % BEAT / 44100., drum = i / BEAT < DRUMS ? tanh(3 * exp(-b * 8) * sin(2 * M_PI * 50 * b + 3 * (1 - exp(-b * 40)))) : 0;
			s[2 * i] = s[2 * i + 1] = (int16_t)lrint(28500 * drum + 3000 * sin(2 * M_PI * 1000 * i / 44100.));
		}
		choose(t, full);
		tone_reset();
		run(s, BEATS * BEAT, 2, 44100, PIECE);
		for (int i = 3; i < BEATS * BEAT; i++)
			cut += abs(s[2 * i]) > 32766 && s[2 * i] == s[2 * i - 2] && s[2 * i] == s[2 * i - 4] && s[2 * i] == s[2 * i - 6];
		for (int w = 0; w < BEATS * BEAT / WINDOW; w++) {
			double a = 0, b = 0;
			for (int i = w * WINDOW; i < (w + 1) * WINDOW; i++) {
				double h = 1 - cos(2 * M_PI * (i % WINDOW) / WINDOW), x = 2 * M_PI * 1000 * i / 44100.;
				a += h * s[2 * i] * sin(x);
				b += h * s[2 * i] * cos(x);
			}
			last = db(sqrt(a * a + b * b) * 2 / WINDOW);
			if (w * WINDOW > 8 * BEAT && (w + 1) * WINDOW < DRUMS * BEAT) { /* by then it knows the music */
				least = fmin(least, last);
				most = w * WINDOW < 9 * BEAT ? last : fmax(most, last);
			}
		}
		choose(t, full);
		for (int i = 0; i < 8 * BEAT; i++)
			s[2 * i] = s[2 * i + 1] = (int16_t)lrint(3000 * sin(2 * M_PI * 1000 * i / 44100.));
		tone_reset();
		run(s, 8 * BEAT, 2, 44100, PIECE);
		double a = 0, b = 0;
		for (int i = 7 * BEAT; i < 7 * BEAT + 5 * WINDOW; i++) {
			a += s[2 * i] * sin(2 * M_PI * 1000 * i / 44100.);
			b += s[2 * i] * cos(2 * M_PI * 1000 * i / 44100.);
		}
		at_first = db(sqrt(a * a + b * b) * 2 / (5 * WINDOW));
		CHECK(most - least < .3, "%s: a note goes up and down by %.2f dB with a drum", tone_name[t], most - least);
		CHECK(fabs(last - at_first) < 1, "%s: ten seconds after the drum the note is %.1f dB louder than without one", tone_name[t], last - at_first);
		CHECK(cut < 40, "%s: the drum is cut off at %.0f places", tone_name[t], cut);
		moves = fmax(moves, most - least);
	}
	free(s);
	return moves;
}

/* One channel or two, each for itself, in pieces of any length: always the same sound. */
static void test_same(void)
{
	static int16_t whole[2 * N], s[2 * N], one[N];
	for (int t = 1; t < NTONES; t++) {
		choose(t, zigzag);
		for (int i = 0; i < N; i++) {
			one[i] = whole[2 * i] = (int16_t)((int)rnd(12000) - 6000);
			whole[2 * i + 1] = 0;
		}
		memcpy(s, whole, sizeof(s));
		tone_reset();
		run(whole, N, 2, 44100, PIECE);
		tone_reset();
		run(s, PIECE, 2, 44100, PIECE); /* the first sound comes up in steps of a piece's blocks */
		run(s + 2 * PIECE, N - PIECE, 2, 44100, 0);
		CHECK(!memcmp(s, whole, sizeof(s)), "%s: not the same in other pieces", tone_name[t]);
		tone_reset();
		run(one, N, 1, 44100, PIECE);
		int side = 0, off = 0;
		for (int i = 0; i < N; i++) {
			side |= whole[2 * i + 1];
			off |= i > 200 && one[i] != whole[2 * i];
		}
		CHECK(!side, "%s: one side is heard on the other", tone_name[t]);
		CHECK(!off, "%s: one channel is not the same as two", tone_name[t]);
	}
}

/* Anything, at any moment: noise and squares at full scale, other tones, rates, songs and lengths. Afterwards it still works. */
static void test_wild(void)
{
	int16_t *s = malloc(4 * PIECE), *was = malloc(4 * PIECE);
	int hz = 44100, channels = 2, kind = 0;
	for (int round = 0; round < 6000; round++) {
		int n = rnd(3) ? PIECE : 1 + (int)rnd(PIECE), high = rnd(4) ? 32767 : (int)rnd(32768);
		switch (rnd(12)) {
		case 0: hz = rates[rnd(sizeof(rates) / sizeof(*rates))]; break;
		case 1: channels = 1 + (int)rnd(2); break;
		case 2: tone_reset(); break;
		case 3: kind = (int)rnd(4); break;
		case 4: set.tone = (uint8_t)rnd(NTONES); break;
		case 5: set.tone = TONE_OWN; set.bands[rnd(TONE_BANDS)] = (uint8_t)rnd(16); break;
		}
		int half = 20 + (int)rnd(400);
		for (int i = 0; i < n * channels; i++)
			s[i] = kind == 0 ? (int16_t)(rnd(65536) - 32768) : kind == 1 ? (int16_t)(i / half & 1 ? high : -high - 1) : kind == 2 ? 0 : 32767;
		tone(s, n, (uint32_t)channels, (uint32_t)hz);
	}
	choose(TONE_OWN, full); /* a steady 32767 is raised as far as it goes, and must not turn over */
	tone_reset();
	int least = 32767;
	for (int i = 0; i < 40; i++) {
		for (int k = 0; k < 2 * PIECE; k++)
			s[k] = 32767;
		tone(s, PIECE, 2, 44100);
		for (int k = 0; i > 2 && k < 2 * PIECE; k++)
			least = s[k] < least ? s[k] : least;
	}
	CHECK(least > 25000, "at the limit it falls to %d", least);
	set.tone = 0;
	tone(s, PIECE, 2, 44100);
	for (int i = 0; i < 2 * PIECE; i++)
		was[i] = s[i] = (int16_t)(rnd(65536) - 32768);
	tone(s, PIECE, 2, 44100);
	CHECK(!memcmp(s, was, 4 * PIECE), "off is not off afterwards");
	free(s);
	free(was);
}

int main(void)
{
	static const double notes[] = { 30, 60, 100, 230, 997, 3600, 9000, 15000 };
	double worst = -200;
	test_names();
	test_off();
	for (unsigned r = 0; r < sizeof(rates) / sizeof(*rates); r++) {
		for (int t = 0; t < TONE_OWN; t++)
			test_response(t, 0, rates[r]);
		test_response(TONE_OWN, (const int[]){ 3, -2, 4, -4, 2 }, rates[r]);
	}
	for (unsigned k = 0; k < sizeof(notes) / sizeof(*notes); k++) {
		for (int t = 1; t < TONE_OWN; t++)
			worst = fmax(worst, test_clean(t, 0, notes[k]));
		test_clean(TONE_OWN, full, notes[k]);
		test_clean(TONE_OWN, zigzag, notes[k]);
		test_clean(TONE_OWN, least, notes[k]);
	}
	int change = test_change(), start = test_start();
	test_loud();
	double moves = test_beats();
	test_same();
	test_wild();
	printf("noise and distortion at full scale %.1f dB or less, corners of %d at a change and %d at a start, a note under a drum moves by %.2f dB\n",
		worst, change, start, moves);
	printf(fails ? "tone_test: %d FAILED\n" : "tone_test: all passed\n", fails);
	return fails != 0;
}
