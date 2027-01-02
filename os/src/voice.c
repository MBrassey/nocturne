/* Another voice. Whoever speaks makes a buzz with the folds in the throat, and the mouth gives it a shape: that shape is the word, and how fast the buzz
 * is the pitch. A tape that runs slowly changes both at once, and sounds like a tape. Here they are taken apart (linear prediction: the mouth as a row
 * of tubes, measured 100 times a second), changed each by itself, and put together again. So a deep voice is that of a larger person, a robot has a buzz
 * that never changes, and a whisper has none, only air.
 */
#include <string.h>
#include "voice.h"

#define PI 3.14159265f
#define LESS(a, b) ((a) < (b) ? (a) : (b))
#define MORE(a, b) ((a) > (b) ? (a) : (b))

/* What is done to the pitch, and to the mouth: 1.2 = as if it were smaller by that much, so all its tones are higher */
static const struct kind { float pitch, mouth; } kinds[VOICES] = { [VOICE_DEEP] = { .72f, .88f }, [VOICE_HIGH] = { 1.5f, 1.2f },
	[VOICE_GIANT] = { .55f, .75f }, [VOICE_ROBOT] = { 1, 1 }, [VOICE_WHISPER] = { 1, 1.05f }, [VOICE_PHONE] = { 1, 1 } };

static inline int of_throat(int which) { return which >= VOICE_DEEP && which <= VOICE_WHISPER; }
static inline int of_room(int which) { return which == VOICE_ECHO || which == VOICE_HALL; }

/* ---------- numbers ---------- */

static inline float root(float x)
{
#ifdef __arm__
	__asm__("vsqrt.f32 %0, %0" : "+t"(x));
	return x;
#else
	return __builtin_sqrtf(x);
#endif
}

/* e to the power of -x */
static float bell(float x)
{
	x = 1 - x * (1 / 256.f);
	for (int i = 0; i < 8; i++)
		x *= x;
	return x;
}

static float sinc(float x)
{
	float y = x * PI;
	return y > -.01f && y < .01f ? 1 : voice_sine(x / 2) / y;
}

static inline int16_t rounded(float x) { return (int16_t)(x + (x < 0 ? -.5f : .5f)); }

/* By how much it has to be less loud, as a sample holds no more: a song is as loud as can be before anything is done to it. Nothing is cut off or bent, which
 * would be rough. All of it gives way at once, and comes back over half a second. For both ears alike, or the sound would move from one to the other */
static float held(struct voice *v, float x, float y)
{
	float most = MORE(x < 0 ? -x : x, y < 0 ? -y : y);
	v->less -= v->less * (1 / 12000.f);
	if (most * (1 - v->less) > 32000)
		v->less = 1 - 32000 / most;
	return 1 - v->less;
}

/* Air: noise, as loud as 1 */
static inline float air(struct voice *v)
{
	v->noise = v->noise * 1664525u + 1013904223u;
	return (float)(int32_t)v->noise * (1.7320508f / 2147483648.f);
}

/* a[0] * b[0] + a[1] * b[1] and so on */
static int64_t both(const int16_t *a, const int16_t *b, int n)
{
	int64_t sum = 0;
#ifdef __arm__
	for (; n > 7; n -= 8) {
		uint32_t x, y;
		__asm__("ldr %1, [%3], #4\n ldr %2, [%4], #4\n smlald %Q0, %R0, %1, %2\n ldr %1, [%3], #4\n ldr %2, [%4], #4\n smlald %Q0, %R0, %1, %2\n"
			"ldr %1, [%3], #4\n ldr %2, [%4], #4\n smlald %Q0, %R0, %1, %2\n ldr %1, [%3], #4\n ldr %2, [%4], #4\n smlald %Q0, %R0, %1, %2"
			: "+r"(sum), "=&r"(x), "=&r"(y), "+r"(a), "+r"(b) :: "memory");
	}
#endif
	for (; n; n--)
		sum += *a++ * *b++;
	return sum;
}

/* the same for eight of them, which are not that large */
static inline int eight(const int16_t *a, const int16_t *b)
{
#ifdef __arm__
	int sum = 0;
	uint32_t x, y;
	__asm__("ldr %1, [%3]\n ldr %2, [%4]\n smuad %0, %1, %2\n ldr %1, [%3, #4]\n ldr %2, [%4, #4]\n smlad %0, %1, %2, %0\n"
		"ldr %1, [%3, #8]\n ldr %2, [%4, #8]\n smlad %0, %1, %2, %0\n ldr %1, [%3, #12]\n ldr %2, [%4, #12]\n smlad %0, %1, %2, %0"
		: "=&r"(sum), "=&r"(x), "=&r"(y) : "r"(a), "r"(b) : "memory");
	return sum;
#else
	return (int)both(a, b, 8);
#endif
}

static inline float real(int64_t x) { return (float)(int32_t)(x >> 32) * 4294967296.f + (float)(uint32_t)x; }

/* a[0] * x[0] + a[1] * x[-1] and so on, a multiple of 4 */
static inline float back(const float *a, const float *x, int n)
{
	float sum = 0;
	for (; n; n -= 4, a += 4, x -= 4)
		sum = sum + a[0] * x[0] + a[1] * x[-1] + a[2] * x[-2] + a[3] * x[-3];
	return sum;
}

/* ---------- filters ---------- */

/* One of the second order, with its edge at f turns a sample: what is above it stays, or what is below */
static void edge(struct filter *c, float f, float q, int high)
{
	float s = voice_sine(f) / (2 * q), t = voice_sine(f + .25f), b = high ? 1 + t : 1 - t;
	*c = (struct filter){ b / 2 / (1 + s), high ? -2 : 2, -2 * t / (1 + s), (1 - s) / (1 + s), 0, 0 };
}

static float through(struct filter *c, int many, float x)
{
	for (; many; many--, c++) {
		float in = c->in * x, y = in + c->z0;
		c->z0 = c->twice * in - c->a * y + c->z1;
		c->z1 = in - c->b * y;
		x = y;
	}
	return x;
}

/* ---------- the mouth ---------- */

#define PRE .9f       /* high tones are fainter in every voice: so much of that is made up for before the mouth is measured */
#define NARROW 80     /* Hz: no tone of the mouth is narrower */
#define FAINT 1.001f  /* and none fainter than -30 dB against the whole */
#define REACH (VOICE_TUBES * 5 / 4 + 5) /* how far it looks for what is alike, at the most */

/* 30 ms with the moment speech[VOICE_PAST] in the middle, faded in and out, as loud as 16 bits can hold it. Returns how much louder that is */
static float window(const struct voice *v, int16_t *to, int n)
{
	const int16_t *s = v->t.speech + VOICE_PAST - n / 2 + 1;
	float x[3 * VOICE_STEP], most = 1, c = 1, d = 0, turn = voice_sine(.5f / (float)n), rest = voice_sine(.25f - .5f / (float)n);
	for (int i = 0; i < n; i++) { /* d: half a turn of a sine, from one end to the other */
		float t = d * rest + c * turn;
		c = c * rest - d * turn;
		d = t;
		x[i] = ((float)s[i] - PRE * (float)s[i - 1]) * d * d;
		most = MORE(most, x[i] < 0 ? -x[i] : x[i]);
	}
	float g = 32000 / most;
	for (int i = 0; i < n; i++)
		to[i] = (int16_t)(x[i] * g);
	return g;
}

/* The tubes that make such a sound (Levinson, Durbin). r: how alike it is to itself so many samples later */
static void tubes(struct mouth *m, const float *r, int order)
{
	float a[VOICE_TUBES + 1], rest = r[0];
	memset(m, 0, sizeof(*m));
	for (int i = 1; i <= order; i++) {
		float sum = r[i];
		for (int j = 1; j < i; j++)
			sum += a[j] * r[i - j];
		float k = -sum / rest;
		if (!(k > -.9999f && k < .9999f)) /* there is no such mouth: as far as there is one */
			break;
		m->k[i - 1] = a[i] = k;
		for (int j = 1; j <= i / 2; j++) {
			float x = a[j], y = a[i - j];
			a[j] = x + k * y;
			a[i - j] = y + k * x;
		}
		rest *= 1 - k * k;
	}
	m->loud = root(rest);
}

/* Measures the mouth, and works out the one that is wanted: larger or smaller by the same amount everywhere. All its tones are lower or higher then, and that
 * is the same as to ask how alike the sound is to itself after a shorter or longer time. So no tone has to be looked for, and none can be missed. */
static void measure(struct voice *v)
{
	struct throat *t = &v->t;
	int16_t x[3 * VOICE_STEP];
	float r[REACH + 1], q[VOICE_TUBES + 1];
	float mouth = kinds[v->which].mouth, g;
	int n = 3 * v->n, reach = MORE((int)((float)v->tubes * mouth + .5f) + 4, v->tubes);
	g = window(v, x, n);
	g = 1 / (g * g * .375f * (float)n);
	for (int l = 0; l <= reach; l++)
		r[l] = real(both(x, x + l, n - l)) * g;
	for (int l = 0; l <= v->tubes; l++) {
		float sum = 0, goal = (float)l * mouth;
		for (int j = 0, i = (int)(goal + .5f) - 4; j < 9; j++, i++)
			sum += t->lag[l][j] * r[i < 0 ? -i : i];
		q[l] = sum * t->narrow[l];
	}
	for (int l = 1; l <= v->tubes; l++)
		r[l] *= t->narrow[l];
	q[0] = r[0] * FAINT + 1e-4f; /* not 0 in silence */
	r[0] = r[0] * 1.0003f + 1e-4f;
	memmove(t->says + 1, t->says, sizeof(t->says) - sizeof(t->says[0]));
	t->heard = t->hears;
	tubes(&t->says[0], q, v->tubes);
	tubes(&t->hears, r, v->tubes);
}

/* The mouth part of the way from one to the other, as a filter: what comes out of it is what goes in less a[0] times the last one, a[1] times that before
 * and so on. Between two mouths there is always another one, which cannot be said of two such filters. Returns how loud it is */
static float between(float *a, const struct mouth *from, const struct mouth *to, float part, int order)
{
	for (int i = 0; i < order; i++) {
		float k = from->k[i] + (to->k[i] - from->k[i]) * part;
		a[i] = k;
		for (float *x = a, *y = a + i - 1; x <= y; x++, y--) {
			float p = *x, q = *y;
			*x = p + k * q;
			*y = q + k * p;
		}
	}
	return from->loud + (to->loud - from->loud) * part;
}

#define BUZZ 2500 /* as loud is what is left without the mouth, whoever speaks */

/* Takes the mouth out of n samples */
static void without(const int16_t *s, int16_t *to, const float *a, float loud, int order, int n)
{
	float all[VOICE_TUBES + VOICE_STEP / 4], *x = all + order, g = BUZZ / loud;
	for (int i = -order; i < n; i++)
		x[i] = (float)s[i] - PRE * (float)s[i - 1];
	for (int i = 0; i < n; i++, x++)
		to[i] = voice_whole((*x + back(a, x - 1, order)) * g);
}

/* ..and gives a buzz its mouth */
static void with(struct throat *t, float *x, const float *a, float loud, int order, int n)
{
	float all[VOICE_TUBES + VOICE_STEP / 4], *y = all + order, emph = t->emph;
	memcpy(all, t->speaks, (size_t)order * 4);
	for (int i = 0; i < n; i++, y++) {
		*y = x[i] * loud - back(a, y - 1, order);
		x[i] = emph = *y + PRE * emph;
	}
	memcpy(t->speaks, y - order, (size_t)order * 4);
	t->emph = emph;
}

/* ---------- the buzz at another pitch ---------- */

#define THIN 3 /* looked at roughly, every third sample is enough */

/* of so many places one sample apart, the one where n samples are most like those at a. how: 1 = they are the same */
static int most_like(const int16_t *a, const int16_t *b, int places, int n, float *how)
{
	int64_t bb = both(b, b, n) + 1;
	float aa = real(both(a, a, n) + 1), most = -1;
	int best = 0;
	for (int j = 0; j < places; j++, b++) {
		float q = real(both(a, b, n)) / root(aa * real(bb));
		if (q > most) {
			most = q;
			best = j;
		}
		bb += b[n] * b[n] - b[0] * b[0];
	}
	*how = most;
	return best;
}

/* So many samples behind `at` (way 1) or before it (-1), 2.5 to 14 ms, the speech sounds most like there: in a voice that is one turn of the folds, or a few */
static int a_turn(struct voice *v, int at, int way, float *how)
{
	int16_t *thin = v->t.thin;
	int n = v->n, least = n / 4, most = n * 7 / 5, here = way < 0 ? most / THIN : 0, many = (n + most) / THIN;
	const int16_t *s = v->t.speech + at - n / 4, *x = s - here * THIN;
	for (int i = 0; i <= many; i++, x += THIN)
		thin[i] = (int16_t)((x[0] + x[1] + x[2]) / THIN);
	int places = (most - least) / THIN, j = most_like(thin + here, way < 0 ? thin : thin + least / THIN, places, n / THIN, how);
	j = way < 0 ? -(here - j) * THIN : (least / THIN + j) * THIN;
	j += most_like(s, s + j - THIN, 2 * THIN + 1, n, how) - THIN;
	*how = MORE(*how, 0);
	return j;
}

static float look(const struct throat *t, float at)
{
	int i = (int)at, q = (int)((at - (float)i) * 16);
	const int16_t *x = t->rest + i - 3;
	float a = (float)eight(x, t->read[q]), b = (float)eight(x, t->read[q + 1]);
	return (a + (b - a) * ((at - (float)i) * 16 - (float)q)) * (1 / 16384.f);
}

/* Whoever reads the buzz more slowly falls behind, and who reads it faster is at its end soon. So, where that is near, it goes on a turn of the folds
 * further on or further back, where it sounds the same, and fades over to that in 5 ms. left: so many samples are still to be read this time */
static void keep_up(struct voice *v, float pitch, int left)
{
	struct throat *t = &v->t;
	int fade = v->n / 2, way;
	if (pitch < 1)
		way = t->at + pitch * (float)left + 5 + (float)(v->n * 7 / 5) <= VOICE_PAST;
	else
		way = -(t->at + pitch * (float)(2 * fade) + 5 > VOICE_PAST);
	if (t->fading || !way)
		return;
	t->was_at = t->at;
	t->at += (float)a_turn(v, (int)t->at, way, &t->same);
	t->fading = (int16_t)fade;
}

/* one sample of the buzz. On the way over both are heard, as loud together as one of them, whether they are the same wave or only two kinds of air */
static float next_of(struct voice *v, float pitch)
{
	struct throat *t = &v->t;
	float y = look(t, t->at);
	t->at += pitch;
	if (t->fading) {
		float w = (float)t->fading-- / (float)(v->n / 2), u = 1 - w;
		y = (y * u + look(t, t->was_at) * w) / root(u * u + w * w + 2 * u * w * t->same);
		t->was_at += pitch;
	}
	return y;
}

/* The buzz of 10 ms, higher or lower. Read more slowly it has no high tones any more: those come from the buzz as it is, as nobody can tell their pitch */
static void other_pitch(struct voice *v, float *to)
{
	struct throat *t = &v->t;
	float pitch = kinds[v->which].pitch, loud = root(pitch) / BUZZ;
	int m = v->n / 4, fade = v->n / 2;
	const int16_t *high = t->rest + VOICE_PAST - v->n - 3 * m / 2;
	t->at -= (float)v->n;
	t->was_at -= (float)v->n;
	for (int b = 0; b < 4; b++) {
		keep_up(v, pitch, v->n - b * m);
		float part = t->fading ? (float)(t->fading - m / 2) / (float)fade : 0;
		t->when[b] = (VOICE_PAST - t->at - (t->was_at - t->at) * part - pitch * (float)(m / 2)) / (float)v->n;
		for (int i = 0; i < m; i++) {
			float y = next_of(v, pitch);
			if (pitch < 1)
				y += through(t->edges, 2, (float)*high++);
			*to++ = y * loud;
		}
	}
}

/* ---------- a buzz of its own ---------- */

/* 0 = this is air, as in s, t and f; 1 = a voice */
static float voiced(struct voice *v)
{
	float how;
	a_turn(v, VOICE_PAST - v->n / 2, -1, &how);
	return how < .45f ? 0 : how > .7f ? 1 : (how - .45f) * 4;
}

/* 110 beats a second, always the same, and half as much the other way in the middle between two: that sounds hollow, like a machine. Each of them is
 * drawn out a little, so that it hums and does not click. What was air stays air */
static void robot(struct voice *v, float *to)
{
	struct throat *t = &v->t;
	int turn = (int)v->hz / (v->half ? 220 : 110);
	float voice = voiced(v), rest = root(1 - voice) * .8f;
	voice = root(voice * (float)turn * .8f);
	for (int i = 0; i < v->n; i++) {
		float x = t->beat == 0 ? voice : t->beat == turn / 2 ? -.5f * voice : 0;
		t->beat = (int16_t)(t->beat + 1 < turn ? t->beat + 1 : 0);
		for (int j = 0; j < 6; j++) { /* lets every tone through, but one after the other */
			float y = t->pass[j] - .6f * x;
			t->pass[j] = x + .6f * y;
			x = y;
		}
		*to++ = x + rest * air(v);
	}
}

/* Only air, and where there was a voice, with less bass: nobody can whisper that */
static void whisper(struct voice *v, float *to)
{
	float voice = v->t.same = voiced(v), *was = &v->t.pass[0];
	for (int i = 0; i < v->n; i++) {
		float x = air(v);
		*to++ = x - .5f * voice * *was;
		*was = x;
	}
}

/* ---------- 10 ms of another voice ---------- */

static void speaks(struct voice *v, const int16_t *in, float *to)
{
	struct throat *t = &v->t;
	int n = v->n, m = n / 4, all = VOICE_PAST + 3 * n / 2 + 1, own = v->which == VOICE_ROBOT || v->which == VOICE_WHISPER;
	float a[VOICE_TUBES];
	memmove(t->speech, t->speech + n, (size_t)(all - n) * 2);
	memcpy(t->speech + all - n, in, (size_t)n * 2);
	measure(v);
	memmove(t->rest, t->rest + n, (size_t)(VOICE_PAST - n) * 2);
	for (int b = 0; b < 4 && !own; b++) {
		float loud = between(a, &t->heard, &t->hears, ((float)b + .5f) / 4, v->tubes);
		without(t->speech + 1 + VOICE_PAST - n + b * m, t->rest + VOICE_PAST - n + b * m, a, loud, v->tubes, m);
	}
	(v->which == VOICE_ROBOT ? robot : v->which == VOICE_WHISPER ? whisper : other_pitch)(v, to);
	for (int b = 0; b < 4; b++) { /* each with the mouth of the very moment that was read */
		float ago = own ? 1 - ((float)b + .5f) / 4 : t->when[b];
		ago = ago < 0 ? 0 : ago > 4.9f ? 4.9f : ago;
		float loud = between(a, t->says + (int)ago, t->says + (int)ago + 1, ago - (float)(int)ago, v->tubes);
		with(t, to + b * m, a, loud, v->tubes, m);
	}
}

/* 300 to 3,400 Hz */
static void telephone(struct voice *v, const int16_t *in, float *to)
{
	for (int i = 0; i < v->n; i++)
		*to++ = through(v->t.edges, 5, (float)*in++);
}

/* Each tone becomes two, one a little higher and one a little lower, by an amount that wavers */
static void alien(struct voice *v, const int16_t *in, float *to)
{
	struct throat *t = &v->t;
	float one = (v->half ? 2 : 1) / (float)v->hz;
	t->was_at += .3f * one * (float)v->n;
	t->was_at -= t->was_at > 1;
	float by = (52 + 14 * voice_sine(t->was_at)) * one;
	for (int i = 0; i < v->n; i++) {
		t->at += by;
		t->at -= t->at > 1;
		*to++ = (float)*in++ * voice_sine(t->at);
	}
}

/* As loud as before, over a fifth of a second as the ear has it. In a whisper that is for what was a voice: an s is air already, and would only get sharp */
static void as_loud(struct voice *v, const int16_t *s, float *x)
{
	struct throat *t = &v->t;
	float was = real(both(s, s, v->n)), is = 0, from = t->gain, voice = v->which == VOICE_WHISPER ? t->same : 1, part = .05f * voice;
	for (int i = 0; i < v->n; i++)
		is += x[i] * x[i];
	t->was += (was - t->was) * part;
	t->is += (is - t->is) * part;
	float gain = t->is > 1 ? root(t->was / t->is) : 1;
	t->gain = 1 + ((gain > 4 ? 4 : gain < .25f ? .25f : gain) - 1) * voice;
	for (int i = 0; i < v->n; i++)
		x[i] *= from + (t->gain - from) * (float)i / (float)v->n;
}

/* ---------- a step ---------- */

static void voices(struct voice *v, const int16_t *in)
{
	struct throat *t = &v->t;
	int16_t *to = v->half ? t->slow : t->out;
	(v->which == VOICE_PHONE ? telephone : v->which == VOICE_ALIEN ? alien : speaks)(v, in, t->made);
	as_loud(v, of_throat(v->which) ? t->speech + VOICE_PAST - v->n : in, t->made);
	for (int i = 0; i < v->n; i++)
		to[i] = rounded(t->made[i] * held(v, t->made[i], 0));
	if (v->half)
		voice_doubled(t->old, t->slow, t->out, v->n);
}

static void step(struct voice *v)
{
	int16_t x[VOICE_STEP];
	const int16_t *in = v->in + VOICE_OLDER;
	if (v->half) {
		voice_halved(in, x, v->n);
		in = x;
	}
	if (of_room(v->which))
		room_step(v, in);
	else
		voices(v, in);
	memmove(v->in, v->in + v->step, VOICE_OLDER * 2);
}

/* ---------- a voice begins ---------- */

/* What is between two samples. Whoever reads faster must not read the highest tones */
static void begin_reading(struct throat *t, float pitch)
{
	float cut = pitch > 1 ? .97f / pitch : .97f;
	for (int p = 0; p <= 16; p++) {
		float sum = 0, x[8];
		for (int i = 0; i < 8; i++) {
			float d = (float)(i - 3) - (float)p / 16;
			sum += x[i] = sinc(cut * d) * (.5f + .5f * voice_sine(.25f + d / 9));
		}
		for (int i = 0; i < 8; i++)
			t->read[p][i] = (int16_t)(x[i] / sum * 16384 + (x[i] < 0 ? -.5f : .5f));
	}
}

/* What is between two of the times after which measure() knows how alike the sound is to itself: with a bell over it, so that nothing in its spectrum
 * gets below 0, or there would be no such mouth */
static void begin_mouth(struct voice *v, float mouth, float hz)
{
	for (int l = 0; l <= v->tubes; l++) {
		float goal = (float)l * mouth, w = 2 * PI * NARROW * (float)l / hz;
		for (int j = 0; j < 9; j++) {
			float d = (float)((int)(goal + .5f) - 4 + j) - goal;
			v->t.lag[l][j] = sinc(d) * bell(d * d / (2 * 1.2f * 1.2f));
		}
		v->t.narrow[l] = bell(w * w / 2);
	}
}

static void begin_edges(struct voice *v, float pitch, float hz)
{
	static const float q[3] = { .5176f, .7071f, 1.9319f };
	struct filter *c = v->t.edges;
	if (v->which != VOICE_PHONE) { /* from here on up the buzz is read as it is */
		edge(&c[0], pitch * .465f, .7071f, 1);
		c[1] = c[0];
		return;
	}
	for (int i = 0; i < 3; i++)
		edge(&c[i], 3400 / hz, q[i], 0);
	edge(&c[3], 300 / hz, .5412f, 1);
	edge(&c[4], 300 / hz, 1.3066f, 1);
}

static void begins(struct voice *v, int which)
{
	const struct kind *kind = &kinds[which];
	int room = of_room(which), hz = (int)v->hz / (v->half ? 2 : 1);
	memset(v->in, 0, sizeof(*v) - ((size_t)((char *)v->in - (char *)v)));
	v->which = (uint8_t)which;
	v->n = (int16_t)(room ? VOICE_ROOM / (v->half ? 2 : 1) : hz / 400 * 4);
	v->step = (int16_t)(v->half ? 2 * v->n : v->n);
	v->tubes = (uint8_t)LESS((hz / 960 + 8) & ~3, VOICE_TUBES);
	v->fill = 0;
	if (room) {
		room_begin(v);
	} else if (which != VOICE_SAME && which != VOICE_ALIEN) {
		begin_reading(&v->t, kind->pitch);
		begin_mouth(v, kind->mouth, (float)hz);
		begin_edges(v, kind->pitch, (float)hz);
		v->t.at = VOICE_PAST / 2;
		v->t.gain = 1;
	}
	v->gate = (int16_t)-voice_late(v);
}

/* ---------- from outside ---------- */

void voice_open(struct voice *v, uint32_t hz)
{
	memset(v, 0, sizeof(*v));
	v->hz = hz;
	v->half = hz > 100 * VOICE_STEP;
	v->noise = 1;
}

void voice_choose(struct voice *v, int which) { v->next = (uint8_t)which; }

int voice_late(const struct voice *v)
{
	int half = v->half ? 4 * VOICE_HALVES : 0;
	if (v->which == VOICE_SAME || of_room(v->which))
		return 0;
	if (!of_throat(v->which))
		return v->step + half;
	return v->step * (v->which <= VOICE_GIANT ? 10 : 7) / 3 + half;
}

int voice_rings(const struct voice *v)
{
	return of_room(v->which) ? (int)v->hz * 2 : 0;
}

static void says(struct voice *v, int16_t *pcm, int n)
{
	if (v->which == VOICE_SAME)
		return;
	for (; n; n--, pcm += 2) {
		v->in[VOICE_OLDER + v->fill] = (int16_t)((pcm[0] + pcm[1]) >> 1);
		if (of_room(v->which)) {
			float x = (float)pcm[0] * .85f + (float)v->r.out[0][v->fill], y = (float)pcm[1] * .85f + (float)v->r.out[1][v->fill], loud = held(v, x, y);
			pcm[0] = rounded(x * loud);
			pcm[1] = rounded(y * loud);
		} else {
			pcm[0] = pcm[1] = v->t.out[v->fill];
		}
		if (++v->fill == v->step) {
			v->fill = 0;
			step(v);
		}
	}
}

/* Opens (way 1) or closes over 5 ms, so that nothing clicks */
static void gate(struct voice *v, int16_t *pcm, int n, int way)
{
	int open = (int)v->hz / 200;
	for (; n && (way < 0 || v->gate < open); n--, pcm += 2) {
		int k = MORE(v->gate, 0);
		pcm[0] = (int16_t)(pcm[0] * k / open);
		pcm[1] = (int16_t)(pcm[1] * k / open);
		v->gate = (int16_t)(v->gate + way);
	}
}

void voice_piece(struct voice *v, int16_t *pcm, int n)
{
	if (v->next != v->which) {
		int some = LESS(n, MORE(v->gate, 0)); /* until it is closed */
		says(v, pcm, some);
		gate(v, pcm, some, -1);
		if (v->gate > 0)
			return;
		pcm += 2 * some;
		n -= some;
		begins(v, v->next);
	}
	says(v, pcm, n);
	gate(v, pcm, n, 1);
}
