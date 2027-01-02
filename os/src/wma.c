/* Windows Media Audio 1 and 2, in ASF files (.wma).
 *
 * The file is made of packets, all of one size. They carry pieces of objects, of several streams maybe, and an object of the sound
 * is made of units, again of one size. Either each unit is a frame. Or as many begin in it as there is room for, one behind the
 * other, and the last goes on in the next unit. gather() takes out what is between the pieces, so that everything after it deals
 * with one row of bits.
 * A frame stands for 512 to 2048 samples: one spectrum, or shorter ones after each other where the sound changes quickly.
 *
 * There is no room for the spectra of two channels besides what has yet to fade out of the block before. So one channel is
 * transformed where the samples were that have just been passed on, the other on the stack, as a step of its own. */
#include <stddef.h>
#include <string.h>
#include "codec.h"
#include "bits.h"
#include "player.h"
#include "audio.h"
#include "wma_tables.h"

#define LINES 2048 /* of a spectrum, and samples of a frame, at most */
#define SIZES 5    /* of blocks: a whole frame, half of one and so on, down to 128 lines */
#define BANDS 25
#define HIGH 16    /* bands that can be noise */
#define MOST 5760  /* bytes that one step may need at a time */
#define HEAD 280   /* bytes in front of a piece of an object, at most */
#define LOOK 1024  /* bytes of the file read to look at them */
#define RUNUP 8    /* frames to decode before the one that is wanted: a block may use the loudness of one before it */
#define UNKNOWN 255
#define PART 64    /* lines whose loudness is found at a time */

struct channel {
	uint8_t coded;           /* in this block. 0 = it is silent */
	uint8_t size;            /* of the block that its loudness was sent for; UNKNOWN after a leap */
	int8_t scale[BANDS];     /* how loud its bands are, in 1/16 of a power of 10, */
	float pair[10];          /* or a curve; */
	float top;               /* the highest of them, or curve() where it is loudest: 0 = not known yet */
	uint32_t noisy;          /* bit n: high band n is only noise, */
	int16_t loud[HIGH];      /* so many dB */
};
enum { HEAD_OF_BLOCK, FIRST, SECOND, FINISHED }; /* what frame() does next */

/* An angle that grows step by step. What it adds up to stays exact enough for some 1000 steps. */
struct turn { float c, s, alpha, beta; };

struct wma {
	/* The way through the file. head: where the next head is; next: the next packet; end: of the payloads in this one;
	 * inner: the end of a payload with several objects in it */
	uint32_t packet, packets, head, next, end, inner;
	uint32_t payloads, several, kinds, lengths; /* still to come in this packet, and how their heads are written */
	uint32_t stream, number, offset, pts, delta, send; /* the stream that is played; its object: how far it is, its time in ms */
	uint32_t bytes, rows, row, chunk, whole, began;    /* bytes of the object; how it is mixed: see mixed() */
	uint32_t left;  /* bytes of it that follow now */
	uint32_t clean; /* bytes of it at the front of song_in with nothing in between */
	uint8_t lost;   /* an object has to begin first */
	uint8_t broken; /* what comes does not go on where `clean` ends, */
	uint8_t over;   /* because nothing comes */
	uint8_t begins; /* an object has begun with this unit */
	uint8_t marked; /* each packet begins as marked() tells */
	uint32_t looked, looks;                  /* which part of the file song_in shows, and how often it may still be read */
	uint32_t pts0, number0;                  /* of the first object */
	uint32_t mask;                           /* the bits its number has. 0 = the numbers tell nothing */
	uint32_t each, all;                      /* frames in every object, if these are as many; in the song */
	int32_t shift;                           /* by which the time is off, in 1/64 frames */
	/* units and frames */
	uint32_t align, unit;     /* bytes of a unit, and what is left of this one */
	uint32_t bit, ends, stop; /* in bits from song.at on: what is used up, where the frame ends, where what is there ends */
	uint32_t slant;           /* bytes of the frame begin at bits like this one */
	uint32_t frames, frame;   /* that have yet to begin in this unit; the number of the present one */
	uint8_t index, wide;      /* the unit's number; how many bits tell the length of what belongs to the frame before */
	uint8_t reservoir, crosses, joined; /* frames go on in the next unit; this one does; it has been joined with its end */
	uint8_t silent, anew, jumped, placing, unsure;
	/* the block */
	uint8_t version, curved, sizes; /* how many sizes there are */
	uint8_t size, before, after, mid, step, skip, ended;
	uint8_t level_bits, len_bits, start; /* start: the first line there is */
	uint32_t len, pos, gain, seed, seeds;
	float noise;
	/* samples */
	uint32_t from, have, made, early;
	uint64_t goal, out, limit;
	int turn; /* line[turn] has yet to fade out: the second channel from the end down. In the other one are samples that
	           * wait, and once they are gone the spectrum of the first channel */
	uint16_t edge[SIZES][BANDS + 1], high[SIZES][HIGH + 1];
	uint8_t highs[SIZES];
	struct channel ch[2];
	float line[2][LINES];
};
static struct wma *const w = (struct wma *)codec_mem;
_Static_assert(sizeof(struct wma) <= CODEC_MEM, "size");

/* The code books, unpacked. The first bits of a code lead to an entry: length << 12 | level << 7 | run, or if there is more of
 * it, the number of the first leaf that begins so: they lie there one after the other. */
#define LINE_BITS 10
#define FEW_BITS 7
static uint16_t *const book = (uint16_t *)song_wide; /* two for the lines, */
#define SCALES (book + (2 << LINE_BITS))             /* one for the loudness, one for that of noise */
#define LOUD (SCALES + (1 << FEW_BITS))
#define LEAVES 2402
struct leaves { uint16_t is[LEAVES]; uint8_t bits[LEAVES / 2]; }; /* level << 9 | run; how many bits there are more, 4 for each */
static struct leaves *const leaf = (struct leaves *)codec_more;
_Static_assert(sizeof(struct leaves) <= CODEC_MORE && ((2 << LINE_BITS) + (2 << FEW_BITS)) * 2 <= sizeof(song_wide), "size");

static uint32_t least(uint32_t a, uint32_t b) { return a < b ? a : b; }

/* ---------- the file ---------- */

/* What the file has at a place, HEAD bytes and more, by way of song_in, which is free then. Behind the end there are zeros. */
static const uint8_t *look(uint32_t at)
{
	UINT n = 0;
	if (at < w->looked || at + HEAD > w->looked + LOOK) {
		w->looked = at & ~511u;
		if (!w->looks || f_lseek(&song_file, w->looked) != FR_OK || f_read(&song_file, song_in, LOOK, &n) != FR_OK)
			w->looks = n = 0;
		else
			w->looks--;
		memset(song_in + n, 0, LOOK - n);
	}
	return song_in + (at - w->looked);
}

/* A number of 0, 1, 2 or 4 bytes */
static uint32_t field(const uint8_t **p, uint32_t kind)
{
	uint32_t n = 1u << (kind & 3) >> 1, v = le32(*p);
	*p += n;
	return n ? v << (32 - 8 * n) >> (32 - 8 * n) : 0;
}

static uint32_t packet_head(const uint8_t *p)
{
	const uint8_t *from = p;
	if (*p & 0x80)
		p += 1 + (*p & 15);
	uint32_t how = *p++, len, pad;
	w->kinds = *p++;
	len = field(&p, how >> 5);
	field(&p, how >> 1);
	pad = field(&p, how >> 3);
	w->send = le32(p);
	p += 6;
	w->several = how & 1;
	w->payloads = 1;
	if (w->several) {
		w->payloads = *p & 63;
		w->lengths = *p++ >> 6;
	}
	if (!len || len > w->packet)
		len = w->packet;
	w->end = least(w->next + len - least(pad, len), song.end);
	w->head = w->next + (uint32_t)(p - from);
	w->next += w->packet;
	return (uint32_t)(p - from);
}

/* n bytes of the object with this number, from `offset` on. If they are not what has to come, everything up to the next object is
 * passed over. */
static void ours(uint32_t number, uint32_t offset, uint32_t n)
{
	int fits = offset ? number == w->number && offset == w->offset :
		!(w->offset % w->align) && !((number - w->number - 1) & w->mask);
	if (!fits && !w->lost)
		w->broken = w->lost = 1;
	if (w->lost && (offset || (w->row && number != w->number)))
		return;
	w->lost = 0;
	w->number = number;
	if (!offset) {
		w->begins = !w->row;
		w->began = w->next - w->packet;
	}
	if (w->rows > 1 && w->bytes == w->whole) {
		w->offset = offset;
		w->inner = w->head;
		w->head -= n;
	} else {
		w->offset = offset + n;
		w->left = n;
	}
}

/* Some files mix the chunks of an object, so that a lost packet leaves only small gaps: with 3 rows, first come 0, 3, 6 and so on,
 * then 1, 4, 7... That is too much to put it in order in memory: the file is read once for each row, and the others passed over. */
static uint32_t mixed(void)
{
	uint32_t n = least(w->chunk - w->offset % w->chunk, w->inner - w->head);
	if (w->offset / w->chunk % w->rows == w->row)
		w->left = n;
	w->offset += n;
	w->head += n;
	return 0;
}

static uint32_t payload_head(const uint8_t *p)
{
	const uint8_t *from = p;
	uint32_t end = w->several ? least(w->next, song.end) : w->end; /* some lengths reach into what only fills the packet up */
	uint32_t room = end - w->head, k = w->kinds, stream, number, offset, more, n;
	stream = field(&p, k >> 6) & 127;
	number = field(&p, k >> 4);
	offset = field(&p, k >> 2);
	more = field(&p, k);
	if ((uint32_t)(p - from) + more <= room && more < 256) {
		const uint8_t *time = more >= 8 ? p + 4 : 0;
		uint32_t delta = *p;
		p += more;
		n = w->several ? field(&p, w->lengths) : 0;
		uint32_t used = (uint32_t)(p - from);
		if (used <= room && n <= room - used) {
			if (!w->several)
				n = room - used;
			w->payloads--;
			w->head += used + n;
			if (stream != w->stream)
				return used;
			w->bytes = time ? le32(time - 4) : n;
			if (more == 1) { /* small objects, each with its length before it */
				w->inner = w->head;
				w->head -= n;
				if (!w->lost && ((number - w->number - 1) & w->mask))
					w->broken = w->lost = 1;
				w->number = number - 1;
				w->pts = offset - delta;
				w->delta = delta;
			} else {
				if (!offset)
					w->pts = time ? le32(time) : w->send;
				ours(number, offset, n);
			}
			return used;
		}
	}
	w->payloads = 0; /* that makes no sense: on with the next packet */
	return 0;
}

static int marked(const uint8_t *p) { return (le32(p) & 0xffffff) == 0x82; } /* as packets of nearly every file are */

/* Reads the head at w->head, p in memory: how long it is. Then come w->left bytes of the sound, and the next w->head is behind them
 * or further on. */
static uint32_t head(const uint8_t *p)
{
	w->left = 0;
	if (w->head < w->inner && w->rows > 1)
		return mixed();
	if (w->head < w->inner) {
		uint32_t n = w->bytes = least(*p, w->inner - w->head - 1);
		w->head += 1 + n;
		w->pts += w->delta;
		ours(w->number + 1, 0, n);
		return 1;
	}
	if (w->payloads && w->head < w->end)
		return payload_head(p);
	if (w->head < w->next) {
		w->head = w->next;
	} else if (!w->marked || marked(p)) {
		return packet_head(p);
	} else { /* something is missing: looks for the next packet */
		do
			w->head = ++w->next;
		while (w->next & 127 && !marked(++p) && w->next < song.end);
	}
	return 0;
}

/* The mixed object is through, but not its last row */
static int again(void) { return w->rows > 1 && w->offset == w->whole && !w->left; }

/* Takes n bytes off the front of song_in. The very last one stays until all is played: without it the song would be over. */
static void drop(uint32_t n)
{
	if (n && n == song.fill && song.pos >= song.end) {
		if (!again())
			w->broken = w->over = 1;
		n--;
	}
	song_used(n);
}

/* Sees to it that song_in begins with `want` bytes of the sound and nothing in between: what is before them moves up over the
 * heads, and over what belongs to other streams. 1 = done, or no more belong to them: w->broken; 0 = needs more of the file;
 * -1 = again, for it takes long */
static int gather(uint32_t want)
{
	for (int moves = 0; w->clean < want && !w->broken;) {
		uint32_t raw = song.fill - w->clean, here = song.pos - raw, n;
		if (w->left && raw) {
			n = least(raw, w->left);
			w->left -= n;
			w->clean += n;
			continue;
		}
		if (again()) {
			w->offset = 0;
			w->row = (w->row + 1) % w->rows;
			if (w->row) {
				song.jump = w->head = w->next = w->began;
				w->payloads = w->inner = 0;
				w->lost = 1;
			}
		}
		if (song.jump)
			return 0;
		if (here >= song.end) {
			w->broken = w->over = 1;
			break;
		}
		if (!raw || (here >= w->head && raw < HEAD && song.pos < song.end))
			return 0;
		n = least(raw, here < w->head ? w->head - here : head(song_in + song.at + w->clean));
		if (!n)
			continue;
		memmove(song_in + song.at + n, song_in + song.at, w->clean);
		drop(n);
		if (++moves == 8)
			return -1;
	}
	return 1;
}

/* ---------- units and frames ---------- */

/* The time from the first object to this one, in 1/64 frames */
static uint32_t since(void)
{
	uint32_t ms = w->pts - w->pts0;
	return ms >> 31 ? 0 : (uint32_t)((uint64_t)ms * song.hz * 64 / (1000 * w->len));
}

/* The number of the first frame that begins in the object. Its time tells, though often only roughly: then the first
 * objects have shown by how much it is off. If all have as many frames, the object's number makes it exact. */
static uint32_t frame_at(void)
{
	uint32_t t = since(), n = 0, more;
	if (w->each) {
		n = (t / 32 + w->each) / (2 * w->each);
		more = (w->number - w->number0 - n) & w->mask;
		n = (n + more - (more > w->mask / 2 ? w->mask + 1 : 0)) * w->each;
	} else if (t) {
		n = (uint32_t)((int32_t)(t + (uint32_t)w->shift + 32) >> 6);
	}
	return n >> 31 ? 0 : n;
}

/* The next frame may be the first one of an object. After a gap that tells where this is; the object after it has to say the
 * same. */
static void count(void)
{
	if (w->begins && (w->jumped || w->unsure)) {
		uint32_t was = w->frame;
		w->frame = frame_at() - 1;
		w->unsure = w->jumped || w->frame != was;
		w->placing |= w->unsure;
		w->unsure &= w->pts != w->pts0;
	}
	w->jumped = w->begins = 0;
}

static void use(void) /* lets go of the bytes that are used up */
{
	uint32_t n = least(w->bit >> 3, w->clean);
	w->clean -= n;
	w->unit -= least(n, w->unit);
	w->bit -= 8 * n;
	w->ends -= least(8 * n, w->ends);
	drop(n);
}

/* Goes to the beginning of the next unit. 1 = there, or w->over; 0, -1 as with gather() */
static int next_unit(void)
{
	for (;;) {
		uint32_t want = w->unit ? least(w->unit, MOST) : w->reservoir ? 4 : 1, n;
		int r = gather(want);
		if (r <= 0)
			return r;
		if (!w->unit && w->clean >= want)
			break;
		n = w->unit ? least(w->unit, w->clean) : w->clean;
		w->clean -= n;
		w->unit -= least(n, w->unit);
		drop(n);
		if (w->broken && !w->clean) {
			w->unit = 0;
			if (w->over)
				return 1;
			w->broken = 0;
			w->jumped = 1;
		}
	}
	const uint8_t *in = song_in + song.at;
	w->unit = w->align;
	w->ends = 8 * w->align;
	w->bit = w->silent = w->joined = w->slant = 0;
	w->frames = 1;
	if (w->reservoir) {
		if (*in >> 4 != ((w->index + 1) & 15) && w->begins)
			w->jumped = 1;
		w->index = *in >> 4;
		w->frames = *in & 15;
		w->bit = 8;
		w->bit += take(in, &w->bit, w->wide); /* the end of a frame whose beginning is missing */
		w->silent = w->bit > w->ends;
		w->anew = 1;
	}
	count();
	return 1;
}

/* The frame goes on in the next unit: moves its bits up over what that begins with. Returns as gather() */
static int join_unit(void)
{
	uint32_t from = w->unit * 8, by = 8 + w->wide, at, n, more;
	int r = gather(w->unit + 4);
	if (r <= 0)
		return r;
	uint8_t *in = song_in + song.at;
	w->crosses = 0;
	if (w->clean < w->unit + 4 || in[w->unit] >> 4 != ((w->index + 1) & 15))
		return 1; /* it is lost. Or this is the end of the song, and nothing is missing */
	n = in[w->unit] & 15;
	at = from + 8;
	more = take(in, &at, w->wide);
	if (by + more > 8 * w->align)
		return 1;
	w->crosses = !n && by + more == 8 * w->align; /* it even goes on behind that */
	uint32_t last = from + by - 1, keep = 0xffu >> (last & 7) >> 1;
	for (uint32_t j = last >> 3; j * 8 + 7 >= w->bit + by; j--, keep = 0) {
		uint32_t to = j * 8, b = to < by ? (uint32_t)in[0] >> (by - to) : peek(in, to - by) >> 24;
		in[j] = (uint8_t)((in[j] & keep) | (b & ~keep));
		if (!j)
			break;
	}
	w->bit += by;
	w->slant += by;
	w->ends = from + by + more;
	w->unit += w->align;
	w->index = (w->index + 1) & 15;
	w->frames = n;
	w->joined = 1;
	count();
	return 1;
}

/* Goes to the next frame. Returns as gather() */
static int next_frame(void)
{
	if (w->joined) { /* the next unit begins with it */
		w->bit = w->ends;
		w->ends = w->unit * 8;
		w->joined = w->silent = w->slant = 0;
		w->anew = 1;
	}
	if (!w->frames) {
		int r = next_unit();
		if (r <= 0)
			return r;
		if (w->over && !w->unit) {
			w->ended = 1;
			if (w->jumped)
				w->step = FINISHED;
			w->silent = 1;
			w->pos = 0;
			return 1;
		}
		if (!w->frames)
			return -1;
	}
	w->frames--;
	w->frame++;
	w->crosses = w->reservoir && !w->frames;
	w->pos = 0;
	return 1;
}

/* What the next step may need is there. Returns as gather() */
static int ready(void)
{
	int r;
	do {
		use();
		if (w->crosses && w->unit < MOST && (r = join_unit()) <= 0)
			return r;
		if ((r = gather(least(w->unit, MOST))) <= 0)
			return r;
	} while (w->bit > 7 && !w->broken);
	w->stop = least(8 * least(w->unit, w->clean), w->ends);
	return 1;
}

/* ---------- mathematics ---------- */

static inline float root(float x)
{
#ifdef SIM
	return __builtin_sqrtf(x);
#else
	__asm__("vsqrt.f32 %0, %0" : "+t"(x));
	return x;
#endif
}

static float ten(float x) /* 10^x */
{
	x *= 3.32192809f;
	int n = (int)(x + (x < 0 ? -.5f : .5f));
	float part = (x - (float)n) * .693147181f, y = 1;
	for (int k = 6; k; k--)
		y = 1 + y * part / (float)k;
	n = n < -126 ? -126 : n > 127 ? 127 : n;
	union { uint32_t u; float f; } v = { (uint32_t)(n + 127) << 23 };
	return y * v.f;
}

static float sine(float x) /* sin(pi * x), -1/2 to 1/2 */
{
	float s = 1;
	x *= 3.14159265f;
	for (int k = 12; k; k -= 2)
		s = 1 - x * x / (float)(k * (k + 1)) * s;
	return x * s;
}

static struct turn turning(float from, float step) /* in pi, 0 to 1 */
{
	float half = sine(step / 2);
	struct turn t = { sine(.5f - from), sine(from > .5f ? 1 - from : from), 2 * half * half, sine(step) };
	return t;
}
static inline void on(struct turn *t)
{
	float c = t->c;
	t->c -= t->alpha * c + t->beta * t->s;
	t->s -= t->alpha * t->s - t->beta * c;
}

/* Each of the n complex numbers at x goes to the place whose number has the same bits in the opposite order */
__attribute__((optimize("O2"))) static void shuffle(float *x, uint32_t n)
{
	for (uint32_t i = 1, j = 0; i < n; i++) {
		uint32_t bit = n >> 1;
		for (; j & bit; bit >>= 1)
			j ^= bit;
		j ^= bit;
		if (i < j) {
			float re = x[2 * i], im = x[2 * i + 1];
			x[2 * i] = x[2 * j];
			x[2 * i + 1] = x[2 * j + 1];
			x[2 * j] = re;
			x[2 * j + 1] = im;
		}
	}
}

/* A step of the Fourier transform: out of every four groups of q complex numbers, one. n floats in all */
__attribute__((optimize("O2"))) static void four(float *x, uint32_t n, uint32_t q)
{
	struct turn t = turning(0, .5f / (float)q);
	for (uint32_t k = 0; k < q; k++) {
		float c = t.c, s = t.s, c2 = c * c - s * s, s2 = 2 * c * s, c3 = c2 * c - s2 * s, s3 = s2 * c + c2 * s;
		for (float *p = x + 2 * k; p < x + n; p += 8 * q) {
			float *p1 = p + 2 * q, *p2 = p1 + 2 * q, *p3 = p2 + 2 * q;
			float r1 = p1[0] * c2 + p1[1] * s2, i1 = p1[1] * c2 - p1[0] * s2;
			float r2 = p2[0] * c + p2[1] * s, i2 = p2[1] * c - p2[0] * s;
			float r3 = p3[0] * c3 + p3[1] * s3, i3 = p3[1] * c3 - p3[0] * s3;
			float r = p[0] + r1, i = p[1] + i1, dr = p[0] - r1, di = p[1] - i1;
			r1 = r2 + r3;
			i1 = i2 + i3;
			r3 = r2 - r3;
			i3 = i2 - i3;
			p[0] = r + r1;
			p[1] = i + i1;
			p1[0] = dr + i3;
			p1[1] = di - r3;
			p2[0] = r - r1;
			p2[1] = i - i1;
			p3[0] = dr - i3;
			p3[1] = di + r3;
		}
		on(&t);
	}
}

/* The transform from n lines to n samples, which stand for 2n, in place: DCT-IV by way of a complex Fourier transform of half the
 * length. */
__attribute__((optimize("O2"))) static void transform(float *x, uint32_t n)
{
	uint32_t half = n / 2, q = 1;
	struct turn t = turning(.25f / (float)n, .5f / (float)n);
	for (uint32_t i = 0; i < half; i += 2) { /* from both ends: pairs of floats become numbers */
		float *a = x + i, *b = x + n - 2 - i, ar = a[0], ai = b[1], br = b[0], bi = a[1];
		a[0] = ar * t.c + ai * t.s;
		a[1] = ai * t.c - ar * t.s;
		on(&t);
		b[0] = br * t.s + bi * t.c;
		b[1] = bi * t.s - br * t.c;
		on(&t);
	}
	shuffle(x, half);
	if (__builtin_ctz(half) & 1) {
		for (float *p = x; p < x + n; p += 4) {
			float re = p[2], im = p[3];
			p[2] = p[0] - re;
			p[3] = p[1] - im;
			p[0] += re;
			p[1] += im;
		}
		q = 2;
	}
	for (; q < half; q *= 4)
		four(x, n, q);
	t = turning(0, 1.f / (float)n);
	for (uint32_t i = 0; i < half; i += 2) {
		float *a = x + i, *b = x + n - 2 - i, ar = a[0], ai = a[1], br = b[0], bi = b[1];
		a[0] = ar * t.c + ai * t.s;
		b[1] = ar * t.s - ai * t.c;
		on(&t); /* its complement to a right angle is that of the other end */
		b[0] = br * t.s + bi * t.c;
		a[1] = br * t.c - bi * t.s;
	}
}

/* ---------- code books ---------- */

static uint32_t number(const uint8_t *in, uint32_t *at) { return take(in, at, 2 * __builtin_clz(peek(in, *at)) + 1) - 1; }

/* Unpacks a code book (wma_tables.h). Codes of up to `bits` bits go to `to`, longer ones behind the `used` leaves there are.
 * Returns how many there are then. */
static uint32_t unpack(int n, uint16_t *to, int bits, uint32_t used)
{
	uint16_t is[1336], begin[24], left[24] = { 0 }; /* what codes mean, by their lengths; how many of a length are left */
	const uint8_t *in = books + book_at[n];
	uint32_t at = 0, now = 0;
	for (int again = 0; again < 2; again++) { /* counts them first */
		int len = 0, first = 0;
		at = 0;
		for (uint32_t level = 0, sum = 0; sum < 1u << 22; level++) {
			len = first;
			for (uint32_t run = 0, runs = number(in, &at) + 1; run < runs; run++) {
				uint32_t v = number(in, &at);
				len += v & 1 ? (int)(v + 1) / 2 : -(int)(v / 2);
				if (!run)
					first = len;
				if (again) /* no run is above 383, and with levels above 127 none is above 31 */
					is[begin[len] + left[len]] = (uint16_t)(level << 9 | run | (level < 128 ? 0 : 384 | (level >> 7) << 5));
				left[len]++;
				sum += 1u << (22 - len);
			}
		}
		for (int i = 0, sum = 0; i < 24 && !again; sum += left[i], left[i++] = 0)
			begin[i] = (uint16_t)sum;
	}
	for (int len = 0; now < 1u << 22; len = 22 - __builtin_ctz(now)) {
		while (!take(in, &at, 1))
			len++;
		uint32_t many = left[len]--, k = many > 1 ? take(in, &at, 32 - __builtin_clz(many - 1)) : 0;
		uint16_t *p = is + begin[len] + k, mean = *p;
		memmove(p, p + 1, (many - 1 - k) * 2);
		if (len <= bits) {
			for (uint32_t i = 0; i < 1u << (bits - len); i++)
				to[(now >> (22 - bits)) + i] = (uint16_t)(len << 12 | (mean >> 2 & 0xf80) | (mean & 0x7f));
		} else {
			if (!(now << (10 + bits)))
				to[now >> (22 - bits)] = (uint16_t)used;
			leaf->is[used] = mean;
			leaf->bits[used / 2] = (uint8_t)(used & 1 ? leaf->bits[used / 2] | (len - bits) << 4 : len - bits);
			if (!(++used & 63))
				wdt_feed();
		}
		now += 1u << (22 - len);
	}
	return used;
}

/* The code that v begins with: how many bits it has. *is = level << 9 | run */
static inline uint32_t code(const uint16_t *of, int bits, uint32_t v, uint32_t *is)
{
	uint32_t e = of[v >> (32 - bits)], n = e >> 12;
	if (n) {
		*is = (e & 0xf80) << 2 | (e & 0x7f);
		return n;
	}
	for (v <<= bits;; e++) { /* each leaf takes its share of what is possible */
		n = leaf->bits[e / 2] >> (e & 1) * 4 & 15;
		if (v < 1u << (32 - n))
			break;
		v -= 1u << (32 - n);
	}
	*is = leaf->is[e];
	return (uint32_t)bits + n;
}

/* ---------- a block ---------- */

/* Behind the end there are only zeros, and w->bit stays there: that shows the damage in the end. */
static uint32_t get(int n) { return w->bit <= w->stop ? take(song_in + song.at, &w->bit, n) : 0; }

static int few(const uint16_t *of) /* the next code of one of the two small books */
{
	uint32_t is = 0;
	if (w->bit <= w->stop)
		w->bit += code(of, FEW_BITS, peek(song_in + song.at, w->bit), &is);
	return (int)is;
}

/* The curve that ten numbers describe, for n lines from line i on, counted as in loudness(), in a block of size b: what comes
 * out grows as the loudness falls, with its fourth power. */
__attribute__((optimize("O2")))
static void curve(const struct channel *c, uint32_t b, uint32_t at, uint32_t i, uint32_t n, float *to)
{
	uint32_t e = c->size, place = at + (i << b >> e);
	struct turn t = turning((float)place / (float)w->len, 1 / (float)w->len);
	float pair[10];
	memcpy(pair, c->pair, sizeof(pair));
	for (float *end = to + n; to < end; i++) {
		for (; place < at + (i << b >> e); place++)
			on(&t);
		float x = 2 * t.c, p = .5f, q = .5f;
#pragma GCC unroll 5
		for (int k = 0; k < 10; k += 2) {
			q *= x - pair[k];
			p *= x - pair[k + 1];
		}
		*to++ = p * p * (2 - x) + q * q * (2 + x) + 1e-30f;
	}
}

__attribute__((noinline)) static void highest(struct channel *c) /* not in frame(), where it would cost stack for all steps */
{
	float v[PART];
	c->top = 1e30f;
	for (uint32_t i = 0; i < w->len >> c->size; i += PART) {
		curve(c, c->size, 0, i, PART, v);
		for (int k = 0; k < PART; k++)
			if (v[k] < c->top)
				c->top = v[k];
	}
}

/* How loud lines are, compared to the loudest: from line i on, n of them at most. They are counted from the one that belongs to
 * place `at` in the block the loudness was sent for, whose size may be another. Returns for how many this is: v is one number for
 * all, or one for each if there is a curve. */
static uint32_t loudness(const struct channel *c, uint32_t at, uint32_t i, uint32_t n, float *v)
{
	uint32_t b = w->size, e = c->size;
	if (w->curved) {
		n = least(n, PART);
		curve(c, b, at, i, n, v);
		for (uint32_t k = 0; k < n; k++)
			v[k] = root(root(c->top / v[k]));
		return n;
	}
	const uint16_t *edge = w->edge[e] + 1;
	int k = 0;
	while (k < BANDS - 1 && edge[k] <= at + (i << b >> e))
		k++;
	*v = ten(((float)c->scale[k] - c->top) / 16);
	return least(n, ((((edge[k] - at) << e) + (1u << b) - 1) >> b) - i);
}

/* Reads the loudness. 0 = damaged */
static int scales(struct channel *c)
{
	uint32_t lines = w->len >> w->size;
	c->size = w->size;
	c->top = w->curved ? 0 : -100;
	for (int k = 0; k < 10 && w->curved; k++)
		c->pair[k] = pairs[(k ? 16 * k - 8 - (k == 9) * 8 : 0) + (int)get(k && k < 8 ? 4 : 3)];
	if (w->curved)
		return 1;
	for (int k = 0, v = 36; w->edge[w->size][k] < lines; k++) {
		if (!k && w->version == 1)
			v = (int)get(5) + 10;
		else
			v += few(SCALES) - 60;
		if (v < -60 || v > 95)
			return 0;
		c->scale[k] = (int8_t)v;
		if (v > c->top)
			c->top = (float)v;
	}
	return 1;
}

/* What stands before the lines of a block. 0 = damaged */
static int block_head(void)
{
	uint32_t any = 0, more;
	if (w->sizes > 1) {
		int bits = 32 - __builtin_clz(w->sizes - 1u);
		if (w->anew) {
			get(bits); /* that of the block before: it is known */
			w->after = (uint8_t)get(bits);
		}
		w->anew = 0;
		w->size = w->after;
		w->after = (uint8_t)get(bits);
	}
	if (w->size >= w->sizes || w->after >= w->sizes || w->pos + (w->len >> w->size) > w->len)
		return 0;
	w->mid = song.channels == 2 && get(1);
	for (uint32_t c = 0; c < song.channels; c++)
		any |= w->ch[c].coded = (uint8_t)get(1);
	if (!any)
		return w->bit <= w->stop;
	w->gain = 1;
	do
		w->gain += more = get(7);
	while (more == 127);
	w->level_bits = w->gain < 15 ? 13 : w->gain < 32 ? 12 : w->gain < 40 ? 11 : w->gain < 45 ? 10 : 9;
	for (int part = 0; part < 2 && w->noise != 0; part++)
		for (struct channel *c = w->ch; c < w->ch + song.channels; c++) {
			int v = 1000;
			if (!c->coded)
				continue;
			if (!part)
				c->noisy = 0;
			for (int k = 0; k < w->highs[w->size]; k++) {
				if (!part)
					c->noisy |= get(1) << k;
				else if (c->noisy >> k & 1)
					c->loud[k] = (int16_t)(v = v == 1000 ? (int)get(7) - 19 : v + few(LOUD) - 18);
			}
		}
	if (!w->size || get(1))
		for (struct channel *c = w->ch; c < w->ch + song.channels; c++)
			if (c->coded && !scales(c))
				return 0;
	return w->bit <= w->stop && w->gain < 400;
}

/* The next n lines, whole numbers. Mostly they are 0: each code stands for some of these and one that is not. 0 = damaged */
__attribute__((optimize("O2"))) static int unpack_lines(float *x, uint32_t n, const uint16_t *of)
{
	const uint8_t *in = song_in + song.at;
	uint32_t at = w->bit, stop = w->stop;
	for (uint32_t i = 0; i < n && at <= stop; i++) {
		uint32_t v = peek(in, at), is, len = code(of, LINE_BITS, v, &is), level = is >> 9, run = is & 511;
		at += len;
		if (is == 1) /* no more */
			break;
		if (!is) { /* one that has no code */
			level = take(in, &at, w->level_bits);
			run = take(in, &at, w->len_bits);
			v = peek(in, at);
			len = 0;
		} else if (run >= 384) {
			level += (run & 0x60) << 2;
			run &= 31;
		}
		at++;
		i += run;
		if (i >= n)
			return 0;
		x[i] = (float)(v << len >> 31 ? (int)level : -(int)level);
	}
	w->bit = at;
	return at <= stop;
}

/* Adds the noise, always the same 8192 numbers, and multiplies by the loudness, v as it comes from there: `step` is 0 for one
 * number */
__attribute__((optimize("O2"))) static void louder(float *x, uint32_t n, float by, const float *v, uint32_t step)
{
	const float *end = x + n;
	if (w->noise == 0) {
		for (; x < end; v += step)
			*x++ *= by * *v;
		return;
	}
	float noise = w->noise;
	uint32_t seed = w->seed, left = w->seeds;
	while (x < end) {
		seed = seed * 314159 + 1;
		*x = (*x + (float)(int32_t)seed * noise) * by * *v;
		x++;
		v += step;
		if (!--left) {
			left = 8192;
			seed = 1;
		}
	}
	w->seed = seed;
	w->seeds = left;
}

/* Which of these numbers comes first depends only on the place in the song, so it sounds the same wherever playing begins. */
static void noise_from(uint32_t place)
{
	w->seed = 1;
	w->seeds = 8192 - (place &= 8191);
	for (uint32_t a = 314159, c = 1; place; place >>= 1) {
		if (place & 1)
			w->seed = w->seed * a + c;
		c *= a + 1;
		a *= a;
	}
}

static void row(const struct channel *c, float *x, uint32_t n, uint32_t at, float by)
{
	float v[PART];
	for (uint32_t i = 0, many; i < n; i += many) {
		many = loudness(c, at, i, n - i, v);
		louder(x + i, many, by, v, w->curved);
	}
}

static float power(const struct channel *c, uint32_t n, uint32_t at) /* the mean of its square */
{
	float sum = 0, v[PART];
	for (uint32_t i = 0, many; i < n; i += many) {
		many = loudness(c, at, i, n - i, v);
		for (uint32_t k = 0; k < many; k++)
			sum += v[k * w->curved] * v[k * w->curved];
	}
	return sum / (float)n;
}

/* Makes the spectrum of a channel in x from what has been sent. 0 = damaged */
static int spectrum(int ch, float *x)
{
	struct channel *c = &w->ch[ch];
	const uint16_t *high = w->high[w->size];
	uint32_t b = w->size, e = c->size, lines = w->len >> b, highs = w->noise != 0 ? w->highs[b] : 0;
	uint32_t end = (w->len - w->len * 9 / 100) >> b, n = end - w->start;
	for (uint32_t k = 0; k < highs; k++)
		if (c->noisy >> k & 1)
			n -= high[k + 1] - high[k];
	memset(x, 0, lines * sizeof(*x));
	if (!unpack_lines(x + w->start, n, book + (ch && w->mid ? 1 << LINE_BITS : 0)))
		return 0;
	if (w->skip)
		return 1;
	if (e == UNKNOWN) {
		memset(x, 0, lines * sizeof(*x));
		return 1;
	}
	float norm = 2 / (float)lines, by, top = 1;
	if (w->version == 1)
		norm = root(norm);
	by = ten((float)w->gain * .05f) * norm;
	if (w->noise == 0) {
		row(c, x + w->start, n, 0, by);
		return 1;
	}
	noise_from((w->frame * w->len + w->pos) * song.channels + (uint32_t)ch * lines);
	/* Lines that are only noise were left out: those behind them go to their places, the last ones first. */
	for (uint32_t k = highs, from = w->start + n; k--;) {
		uint32_t many = high[k + 1] - high[k];
		if (c->noisy >> k & 1) {
			memset(x + high[k], 0, many * sizeof(*x));
		} else {
			from -= many;
			memmove(x + high[k], x + from, many * sizeof(*x));
		}
	}
	uint32_t at = 0;
	row(c, x, w->start, 0, by);
	at = (uint32_t)w->start << b >> e;
	row(c, x + w->start, high[0] - w->start, at, by);
	at += (uint32_t)(high[0] - w->start) << b >> e;
	float loud[HIGH];
	for (uint32_t k = 0, from = at; k < highs; k++) {
		uint32_t many = high[k + 1] - high[k];
		if (c->noisy >> k & 1)
			top = loud[k] = power(c, many, from);
		from += many << b >> e;
	}
	for (uint32_t k = 0; k < highs; k++) {
		uint32_t many = high[k + 1] - high[k];
		if (c->noisy >> k & 1)
			loud[k] = root(loud[k] / top) * ten((float)c->loud[k] * .05f) * norm * (w->curved ? 25.f : 50.f);
		row(c, x + high[k], many, at, c->noisy >> k & 1 ? loud[k] : by);
		at += many << b >> e;
	}
	loudness(c, at - (((1u << b) + (1u << e) - 1) >> e), 0, 1, loud);
	louder(x + end, lines - end, by, loud, 0);
	return 1;
}

/* ---------- samples ---------- */

/* The block with this time begins: the first one after a leap */
static void place(void)
{
	uint32_t before = w->len >> w->before, size = w->len >> w->size;
	uint64_t at = (uint64_t)w->frame * w->len + (w->len + size) / 2 - (before + size) / 2;
	w->placing = 0;
	w->early = w->goal > at ? (uint32_t)(w->goal - at) : 0;
	at += w->early;
	w->out = at > w->len ? at - w->len : 0;
	song.base = (uint32_t)(w->out / song.hz);
	song.played = (uint32_t)(w->out % song.hz) - w->made;
}

typedef int16_t sample __attribute__((may_alias)); /* they take the place of floats that are used up */

/* What was before fades out into the block that has been transformed: the first channel to x, the second to y. */
static void join(float *x, float *y)
{
	uint32_t half = w->len >> w->before >> 1, next = w->len >> w->size >> 1, n = least(half, next), flat = half - n, i;
	uint32_t stereo = song.channels == 2;
	float *old = w->line[w->turn], *end = old + LINES - 1;
	sample *out = (sample *)old + (stereo ? 0 : LINES);
	w->have = half + next;
	w->from = 0;
	for (i = 0; i < flat; i++) {
		float l = old[i], r = end[-(int)i];
		*out++ = rounded(l);
		if (stereo)
			*out++ = rounded(r);
	}
	struct turn t = turning(.125f / (float)n, .25f / (float)n);
	sample *back = out + (2 * n - 1) * (1 + stereo);
	const float *u = x + next + (next - n), *v = y + next + (next - n);
	for (i = 0; i < n; i++) {
		float l = old[flat + i], r = end[-(int)(flat + i)];
		*out++ = rounded(l * t.c - u[i] * t.s);
		*back = rounded(l * t.s + u[i] * t.c);
		if (stereo) {
			*out++ = rounded(r * t.c - v[i] * t.s);
			back[1] = rounded(r * t.s + v[i] * t.c);
		}
		back -= 1 + stereo;
		on(&t);
	}
	out += n * (1 + stereo);
	for (i = next - n; i--;) {
		*out++ = rounded(x[next + i]);
		if (stereo)
			*out++ = rounded(y[next + i]);
	}
	for (i = 0; i < next / 2; i++) {
		float a = x[i];
		x[i] = x[next - 1 - i];
		x[next - 1 - i] = a;
	}
	for (i = 0; i < next && stereo; i++)
		x[LINES - 1 - i] = y[next - 1 - i];
	w->turn = !w->turn;
}

/* The spectrum of a channel, transformed. If it is damaged, nothing more can be found in this unit. */
static void channel(int ch, float *x)
{
	uint32_t lines = w->len >> w->size;
	int coded = !w->silent && w->ch[ch].coded;
	if (coded && !spectrum(ch, x))
		w->silent = 1;
	if (w->version == 1 && song.channels == 2 && (w->ch[0].coded || w->ch[1].coded))
		w->bit += (w->slant - w->bit) & 7;
	if (!coded || w->silent)
		memset(x, 0, lines * sizeof(*x));
	else if (!w->skip)
		transform(x, lines);
}

/* The first step for a block */
static void begin_block(void)
{
	if (!w->silent && !block_head())
		w->silent = 1;
	if (w->silent) /* the longest that is possible */
		for (w->size = 0; w->pos + (w->len >> w->size) > w->len;)
			w->size++;
	if (w->placing)
		place();
	w->skip = w->early >= 2 * w->len; /* not even what fades out of it will be heard */
	w->step = FIRST;
}

/* The second one: the first channel. Before it a step of their own for curves whose highest point is not known */
static void half_block(void)
{
	for (struct channel *c = w->ch; c < w->ch + 2; c++)
		if (w->curved && c->coded && c->top == 0 && c->size != UNKNOWN) {
			highest(c);
			return;
		}
	channel(0, w->line[!w->turn]);
	w->step = SECOND;
}

/* The last one: the second channel, and the samples up to the middle of the block */
static void end_block(void)
{
	float y[LINES], *x = w->line[!w->turn];
	uint32_t lines = w->len >> w->size;
	if (song.channels == 2)
		channel(1, y);
	if (w->silent)
		memset(x, 0, lines * sizeof(*x));
	if (song.channels == 2 && w->mid && !w->silent)
		for (uint32_t i = 0; i < lines; i++) {
			float m = x[i];
			x[i] = m + y[i];
			y[i] = m - y[i];
		}
	if (w->skip)
		w->early -= ((w->len >> w->before) + lines) / 2;
	else
		join(x, y);
	w->before = w->size;
	w->pos += lines;
	w->step = w->ended ? FINISHED : HEAD_OF_BLOCK;
}

/* Adds samples that wait to the piece. 1 = it is full */
static int pass(int16_t *to)
{
	uint32_t ch = song.channels, n = least(w->have, w->early);
	const int16_t *from = (const int16_t *)w->line[!w->turn] + (ch == 2 ? 0 : LINES);
	w->early -= n;
	w->from += n;
	w->have -= n;
	if (w->have > w->limit - w->out)
		w->have = (uint32_t)(w->limit - w->out);
	n = least(w->have, PIECE - w->made);
	if (n)
		w->goal = 0;
	memcpy(to + w->made * ch, from + w->from * ch, n * ch * sizeof(*to));
	w->from += n;
	w->have -= n;
	w->out += n;
	w->made += n;
	if (w->made < PIECE)
		return 0;
	w->made = 0;
	return 1;
}

static int wma_whole(void) { return !song.jump && (w->have || song.pos >= song.end || song.fill >= least(w->unit, MOST)); }

static int wma_frame(int16_t *to)
{
	int r = 1;
	if (pass(to))
		return PIECE;
	if (w->step == FINISHED) {
		r = (int)w->made;
		w->made = 0;
		song_used(song.fill);
		return r;
	}
	if (w->step == HEAD_OF_BLOCK && w->pos == w->len)
		r = next_frame();
	if (r > 0 && w->step != FINISHED && !w->silent)
		r = ready();
	if (r <= 0)
		return r;
	if (w->step == HEAD_OF_BLOCK)
		begin_block();
	else if (w->step == FIRST)
		half_block();
	else if (w->step == SECOND)
		end_block();
	return -1;
}

/* ---------- places in the song ---------- */

/* Goes on with the packet at this place, and lets sample `goal` be the first that is heard, counted from the middle of the first
 * frame's window */
static void begin(uint32_t at, uint64_t goal)
{
	w->head = w->next = at;
	w->payloads = w->inner = w->left = w->clean = w->unit = w->frames = w->have = w->made = w->early = w->bit = w->ends = 0;
	w->broken = w->over = w->begins = w->joined = w->silent = w->placing = w->unsure = w->ended = 0;
	w->offset = w->row = w->size = w->before = w->after = song.jump = 0;
	w->lost = w->jumped = w->anew = 1;
	w->goal = goal;
	w->pos = w->len;
	w->step = HEAD_OF_BLOCK;
	w->looked = 0xffffffff; /* nothing */
	w->ch[0].size = w->ch[1].size = UNKNOWN;
}

/* Goes to the next object, by looking at the file: where it is, 0 = there is none to be found */
static uint32_t object(void)
{
	while (w->head < song.end) {
		const uint8_t *p = look(w->head);
		if (!w->looks)
			break;
		head(p);
		if (w->begins) {
			w->begins = 0;
			return w->head - w->left;
		}
	}
	return 0;
}

/* The frames in the object that has just been found */
static uint32_t frames_in(void)
{
	uint32_t n = 0, unit = 0, at = w->head - w->left, size = w->bytes;
	if (!w->reservoir)
		return size / w->align;
	for (;;) {
		for (; unit < w->offset; unit += w->align)
			n += *look(at + w->left - (w->offset - unit)) & 15;
		if (unit >= size || w->lost || w->head >= song.end || !w->looks)
			return n;
		do
			head(look(w->head));
		while (!w->left && !w->lost && w->head < song.end && w->looks);
		at = w->head - w->left;
	}
}

/* The song goes on at second t: finds an object that begins some frames before, at best only a few. Where one is in the file can
 * only be guessed: looks what time it is there, and guesses again. */
static uint32_t wma_find(uint32_t t)
{
	uint64_t goal = w->len + (uint64_t)t * song.hz;
	uint32_t want = (uint32_t)(goal >> w->len_bits), lo = 0, hi = w->packets, from = 0, to = w->all;
	want = want > RUNUP ? want - RUNUP : 0;
	w->looks = 150;
	for (int i = 1; hi - lo > 1 && want > from + 4; i++) {
		uint32_t part = i % 3 && to > want ? (uint32_t)((uint64_t)(hi - lo) * (want - from) / (to - from)) : (hi - lo) / 2;
		uint32_t guess = lo + (part ? part : 1), at;
		begin(song.start + guess * w->packet, 0);
		at = object();
		if (at && frame_at() <= want) {
			lo = (at - song.start) / w->packet;
			from = frame_at();
		} else {
			hi = guess;
			if (at)
				to = frame_at();
		}
	}
	begin(song.start + lo * w->packet, goal);
	memset(w->line, 0, sizeof(w->line)); /* nothing fades out into what comes */
	song.at = song.fill = 0;
	return w->head;
}

/* ---------- the beginning of the file ---------- */

/* UTF-16 to UTF-8, as much as there is room for */
static void text(char *to, uint32_t room, const uint8_t *p, uint32_t len)
{
	while (len > 1) {
		uint32_t c = le16(p), more;
		p += 2;
		len -= 2;
		if (!c)
			break;
		if (c >> 10 == 0xd800 >> 10 && len > 1) { /* a character in two parts */
			c = 0x10000 + ((c & 0x3ff) << 10 | (le16(p) & 0x3ff));
			p += 2;
			len -= 2;
		}
		more = c < 0x80 ? 0 : c < 0x800 ? 1 : c < 0x10000 ? 2 : 3;
		if (more + 1 >= room)
			break;
		room -= more + 1;
		*to++ = (char)(more ? 0xff00 >> (more + 1) | c >> (6 * more) : c < ' ' ? ' ' : c);
		while (more--)
			*to++ = (char)(0x80 | (c >> (6 * more) & 63));
	}
	*to = 0;
}

/* The artist of the album, if nobody else is named: in a list of names, each with a value */
static void album_artist(uint32_t at, uint32_t end)
{
	for (uint32_t n = le16(look(at + 24)); n && at < end; n--) {
		const uint8_t *p = look(at + 26);
		uint32_t len = le16(p);
		int is = len >= 28 && !memcmp(p + 2, u"WM/AlbumArtist", 28);
		at += 2 + len;
		p = look(at + 26);
		if (is && !le16(p) && !player_artist[0])
			text(player_artist, sizeof(player_artist), p + 4, least(le16(p + 2), 200));
		at += 4 + le16(p + 2);
	}
}

/* The description of a stream may have another one in it, behind two lists: how far */
static uint32_t inside(uint32_t at, uint32_t len)
{
	const uint8_t *p = look(at);
	uint32_t names = le16(p + 84), more = le16(p + 86), to = 88;
	for (; names && to < len; names--)
		to += 4 + le16(look(at + to) + 2);
	for (; more && to < len; more--)
		to += 22 + (le32(look(at + to) + 18) & 0xffffff);
	return least(to, len);
}

/* The lines at which bands begin and end, in blocks of len >> b */
static void set_bands(int b, uint32_t percent)
{
	uint32_t lines = w->len >> b, end = (w->len - w->len * 9 / 100) >> b, from = (lines * percent + 50) / 100, at = 0;
	uint32_t hz = song.hz;
	uint16_t *edge = w->edge[b], *high = w->high[b];
	const uint8_t *p = 0;
	if (w->version == 2 && hz >= 22050 && lines <= 512) {
		p = bands;
		for (int skip = (hz >= 44100 ? 6 : hz >= 32000 ? 3 : 0) + (lines == 512 ? 2 : lines == 256); skip; skip--)
			while (*p++)
				;
	}
	*high = (uint16_t)from;
	for (int i = 0; i < BANDS && at < lines; i++) {
		uint32_t twice = 2 * lines * limits[i], to = w->version == 1 ? (twice + hz / 2) / hz : (twice + 2 * hz) / (4 * hz) * 4;
		to = p ? at + 4u * *p++ : least(to, lines);
		if (to <= at)
			continue;
		*++edge = (uint16_t)(at = to);
		if (at > from && *high < end && w->highs[b] < HIGH) {
			*++high = (uint16_t)least(at, end);
			w->highs[b]++;
		}
	}
}

/* The lower the rate, the more of the highest tones are only noise: from how many percent of the lines on. w->noise: its measure, 0 = there is none.
 * each, both: the bits for a sample of one channel, and about that for both, as they have much in common */
static uint32_t noise_begins(uint32_t hz, float each, float both)
{
	uint32_t like = hz, percent;
	if (w->version == 2)
		like = hz >= 44100 ? 44100 : hz >= 22050 ? 22050 : hz >= 16000 ? 16000 : hz >= 11025 ? 11025 : 8000;
	w->noise = 1;
	if (like == 44100) {
		percent = 40;
		w->noise = both < .61f;
	} else if (like == 22050) {
		percent = both >= .72f ? 70 : 60;
		w->noise = both < 1.16f;
	} else if (like == 16000) {
		percent = each > .5f ? 50 : 30;
	} else if (like == 11025) {
		percent = 70;
	} else if (like == 8000) {
		percent = each <= .625f ? 50 : 65;
		w->noise = each <= .75f;
	} else {
		percent = each >= .8f ? 75 : each >= .6f ? 60 : 50;
	}
	w->noise *= (w->curved ? .04f : .02f) * 1.73205081f / 2147483648.f;
	return percent;
}

/* Everything that follows from the description of the stream at this place: the bytes of a second, 0 = it cannot be played */
static uint32_t set_up(uint32_t at)
{
	const uint8_t *p = look(at) + 78, *mix = p + least(le32(p - 14), 190);
	uint32_t kind = le16(p), hz = le32(p + 4), rate = le32(p + 8), extra = le16(p + 16), flags = 0, bits;
	w->stream = p[-6] & 127;
	w->rows = 1;
	if (le32(p - 38) == 0xbfc3cd50 && *mix > 1 && le16(mix + 3)) {
		w->chunk = le16(mix + 3);
		w->whole = *mix * le16(mix + 1);
		if (le16(mix + 1) % w->chunk == 0 && le16(mix + 1) > w->chunk)
			w->rows = le16(mix + 1) / w->chunk;
	}
	w->version = (uint8_t)(kind - 0x15f);
	w->align = le16(p + 12);
	song.channels = le16(p + 2);
	song.hz = hz;
	if (kind < 0x160 || kind > 0x161 || song.channels - 1 > 1 || !rate || rate > 1 << 17 || !w->align)
		return 0;
	if (hz < 8000 || hz > 48000 || !audio_divider(hz))
		return 0;
	if (extra >= 2 + 2u * w->version)
		flags = le16(p + 18 + 2 * w->version);
	w->reservoir = flags >> 1 & 1;
	w->curved = !(flags & 1);
	bits = hz <= 16000 ? 9 : hz <= (w->version == 1 ? 32000 : 22050) ? 10 : 11;
	w->len = 1u << bits;
	w->len_bits = (uint8_t)bits;
	w->start = w->version == 1 ? 3 : 0;
	w->sizes = 1;
	if (flags & 4 && !(w->version == 2 && extra >= 8 && flags == 13))
		w->sizes = (uint8_t)(least((flags >> 3 & 3) + 1 + (rate * 8 / song.channels >= 32000 ? 2 : 0), bits - 7) + 1);
	float each = (float)(rate * 8) / (float)(song.channels * hz), both = song.channels == 2 ? each * 1.6f : each; /* bits */
	w->wide = (uint8_t)(36 - __builtin_clz((uint32_t)(each * (float)w->len / 8 + .5f) | 1));
	if (w->reservoir && (w->align < 4 || w->wide > 24))
		return 0;
	if (w->rows > 1 && (w->reservoir || w->rows > 16 || *mix * w->chunk % w->align))
		return 0;
	uint32_t percent = noise_begins(hz, each, both);
	memset(w->highs, 0, sizeof(w->highs));
	for (int b = 0; b < w->sizes; b++)
		set_bands(b, percent);
	w->level_bits = hz < 32000 || both >= 1.16f ? 6 : both < .72f ? 2 : 4; /* its first book */
	song.kbps = (rate * 8 + 500) / 1000;
	return rate;
}

struct header {
	uint32_t end;        /* behind it are the packets */
	uint32_t formats[8]; /* where streams of sound are described */
	uint32_t n;          /* so many */
	uint64_t play;       /* how long it plays, in units of 100 ns; 0 = that is not known */
};

/* All objects of the header; some have others inside. 0 = nothing that can be played */
static int read_header(struct header *h)
{
	uint32_t at = 30, len;
	const uint8_t *p = look(0);
	h->end = le32(p + 16);
	if (le32(p) != 0x75b22630 || le32(p + 20) || h->end > song.end)
		return 0;
	for (int i = 0; at + 24 <= h->end && i < 500; i++, at += len) {
		p = look(at);
		len = le32(p + 16);
		uint32_t texts = le16(p + 24), names;
		uint64_t lead;
		if (len < 24 || len > h->end - at)
			break;
		switch (le32(p)) {
		case 0x5fbf03b5:
			len = 46;
			break;
		case 0x14e6a5cb:
			len = inside(at, len);
			break;
		case 0x2211b3fb: case 0x298ae614: case 0x43058533: /* in cipher */
			return 0;
		case 0x8cabdca1:
			w->packet = le32(p + 96);
			h->play = (uint64_t)le32(p + 68) << 32 | le32(p + 64);
			lead = (uint64_t)le32(p + 80) * 10000;
			h->play = p[88] & 1 || h->play < lead ? 0 : h->play - lead;
			break;
		case 0xb7dc0791:
			if (le32(p + 24) == 0xf8699e40 && !(p[73] & 0x80) && h->n < 8)
				h->formats[h->n++] = at;
			break;
		case 0x75b22633:
			names = le16(p + 26);
			text(player_title, sizeof(player_title), look(at + 34), least(texts, 256));
			if (names > 2)
				text(player_artist, sizeof(player_artist), look(at + 34 + texts), least(names, 200));
			break;
		case 0xd2d0a440:
			album_artist(at, at + len);
			break;
		}
	}
	return w->packet >= 64 && w->packet <= 1 << 17;
}

/* The object with the packets, from `at` on; 0 = there is none */
static int find_packets(uint32_t at)
{
	uint32_t size = song.end;
	const uint8_t *p;
	for (;; at += le32(p + 16)) {
		p = look(at);
		if (size - at <= 50)
			return 0;
		if (le32(p) == 0x75b22636)
			break;
		if (le32(p + 16) < 24 || le32(p + 16) > size - at)
			return 0;
	}
	song.start = at + 50;
	w->marked = (uint8_t)marked(look(song.start));
	if (!le32(p + 20) && le32(p + 16) >= 50 + w->packet && le32(p + 16) <= size - at)
		song.end = at + le32(p + 16);
	w->packets = (song.end - song.start + w->packet - 1) / w->packet;
	return 1;
}

/* Takes the best stream of those that are there, as some files describe others that they do not have. Returns its bytes a second, or 0 */
static uint32_t best_stream(const struct header *h)
{
	uint32_t best = 0, rate = 0;
	for (uint32_t i = 0; i < h->n; i++) {
		w->looks = 40;
		uint32_t is = set_up(h->formats[i]);
		begin(song.start, 0);
		if (is > rate && (h->n == 1 || object())) {
			rate = is;
			best = h->formats[i];
		}
	}
	if (best) {
		w->looks = 100;
		set_up(best);
	}
	return rate;
}

/* How times and frames go together, by the first nine pieces. Returns by how much the times are off, in 64ths of a frame, or -1: there are no pieces */
static int32_t timing(void)
{
	int32_t least_shift = 0, most_shift = 0;
	uint32_t before = 0, each = 0, same = !w->reservoir, frames = 0, mask = 0, timed = 0;
	int i = 0;
	begin(song.start, 0);
	for (; i < 9 && object(); i++) {
		uint32_t in = frames_in();
		if (i && ((w->number - before - 1) & mask)) { /* something is missing. Or they do not go on one by one */
			mask = i > 1 ? mask : 0;
			break;
		}
		mask = w->kinds >> 4 & 3 ? 0xffffffffu >> (32 - (8u << ((w->kinds >> 4 & 3) - 1))) : 0;
		if (!i) {
			w->pts0 = w->pts;
			w->number0 = w->number;
			each = in;
		}
		if (since()) { /* some have the same time as the first */
			int32_t off = (int32_t)(frames * 64 - since());
			if (!timed || off < least_shift)
				least_shift = off;
			if (!timed || off > most_shift)
				most_shift = off;
			timed = 1;
		}
		same &= in == each;
		before = w->number;
		frames += in;
	}
	if (!i)
		return -1;
	/* A frame's time is where the window of its first block begins, half a frame later at most if that is a short one. Where
	 * more is between them, the times only say how much of the file has passed. */
	int32_t range = most_shift - least_shift;
	w->shift = most_shift - (range > 32 ? range / 2 : 15);
	w->mask = mask;
	w->each = same && mask && i > 2 ? each : 0;
	return range;
}

/* How many frames there are: the last packets that can be read tell it */
static void count_frames(void)
{
	w->looks = 200;
	for (uint32_t back = 1; back < 1000 && !w->all; back *= 2) {
		begin(song.start + (w->packets > back ? w->packets - back : 0) * w->packet, 0);
		while (object()) {
			uint32_t first = frame_at();
			w->all = first + frames_in();
		}
	}
	if (w->all / 15 > (song.end - song.start) / w->align)
		w->all = 0;
}

static void unpack_books(void)
{
	uint32_t used = unpack(w->level_bits, book, LINE_BITS, 0);
	used = unpack(w->level_bits + 1, book + (1 << LINE_BITS), LINE_BITS, used);
	used = unpack(0, SCALES, FEW_BITS, used);
	unpack(1, LOUD, FEW_BITS, used);
}

static int wma_open(void)
{
	struct header h = { 0 };
	uint32_t rate;
	int32_t off;
	memset(w, 0, offsetof(struct wma, line));
	w->looks = 1000;
	w->looked = 0xffffffff; /* nothing */
	w->align = 1;
	song.end = (uint32_t)f_size(&song_file);
	if (!read_header(&h) || !find_packets(h.end) || !(rate = best_stream(&h)) || (off = timing()) < 0)
		return 0;
	count_frames();
	uint64_t told = (h.play * song.hz + 5000000) / 10000000, samples = (uint64_t)w->all * w->len;
	w->limit = ~0ull;
	if (told && told <= samples && samples - told < 3 * w->len && off <= 64)
		w->limit = samples = told;
	player_total_secs = w->all ? (uint32_t)(samples / song.hz) : (song.end - song.start) / rate;
	song.exact = 1;
	unpack_books();
	wma_find(0);
	return 1;
}

const struct codec codec_wma = { 9600, wma_open, wma_whole, wma_frame, wma_find, 1, 0, 0 };
