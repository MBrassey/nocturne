/* Covers: the picture is a PNG. Makes the cover of it. See coverart.h.
 *
 * What is unpacked may repeat anything of the last 32 KB, so these have to be there. That much is only free while nothing sounds. Half of it
 * lies where the decoder of a song has its memory (codec_mem), the other half where the sound goes out from (shared_buf), the row of the
 * picture behind that (more_buf), and what is added up from the rows in codec_more. Whoever starts a song or the radio takes it all without
 * asking. That is seen here before the next step, and all begins anew once it is quiet. */
#define ADDING ((struct adding *)(void *)codec_more)
#define SMALL_ROWS (codec_more + 576) /* behind that */
#include "coverrows.h"
#include "codec.h"

#define HALF 16384
#define MOST_CALLS 20000 /* 80 MB unpacked */
#define MARK 0x3141592653589793u /* no file is that long */
struct code { uint16_t count[16], *symbol, *fast; int bits; };
static struct { uint8_t window[HALF]; uint16_t fast[1024], fast_far[256]; } *const m = (void *)codec_mem;
static struct { uint32_t mark; uint8_t colour[256][3], length[320]; uint16_t symbol[288], far[32]; uint8_t window[HALF]; } *const s = (void *)shared_buf;
static uint8_t *const row = more_buf; /* the one before, and as far as `x` the new one */
_Static_assert(sizeof(*m) <= CODEC_MEM && sizeof(*s) <= SHARED_BUF && sizeof(struct adding) == 576 * 4 && (576 + ROWS * SMALL) * 4 <= CODEC_MORE, "it all has room");

static struct code near, far;     /* what comes next: bytes and lengths; distances */
static uint32_t pos, left;        /* the file goes on here; so many bytes of this piece of it are packed data */
static const uint8_t *p, *end;    /* what is in in[] */
static uint32_t hold;             /* the next bits, */
static int have;                  /* so many */
static uint32_t at;               /* so many bytes have been unpacked */
static uint32_t copy, back;       /* so many more are the same as those that far before */
static enum { HEAD_OF_IT, BLOCK, AS_IS, CODES, END } state; /* what comes before; between two blocks; in one; behind the last */
static uint8_t last, past;        /* this block is the last; so many bytes were missing at the end of the file */
static int calls;
static uint32_t depth, colours;   /* bits of a number; what a pixel has: 2 = colours, 1 = a number for them, 4 = how much it covers */
static uint32_t step, bytes;      /* from pixel to pixel (at least 1), and of a row */
static uint32_t skip;             /* the last pass of an interlaced picture has every other row, complete, and is enough. So many bytes come before it */
static uint32_t rest_of_it, each; /* rows that are still to come; one stands for so many of the picture; */
static uint32_t some, unseen;     /* of a big one every few are enough: one of so many; and so many until the next */
static uint32_t x;                /* where in the row; */
static uint8_t filter, corner[8]; /* how it is packed (NEW: it begins); what is above, one pixel to the left */
static uint8_t in_colours[64 * 3];
#define NEW 255

/* ---------- unpacking ---------- */

/* The next packed bytes: 0 = there are no more. They come in pieces with a head of 8 bytes, and 4 behind them. */
static int more(void)
{
	uint8_t h[8];
	if (!left) {
		if (get(pos, h, 8) < 8 || le32(h + 4) != TEXT4('I', 'D', 'A', 'T') || !(left = be32(h)))
			return 0;
		pos += 8;
	}
	UINT n = get(pos, in, left < sizeof(in) ? left : sizeof(in));
	p = in;
	end = in + n;
	pos += n;
	left -= n;
	pos += left ? 0 : 4;
	return n > 0;
}

/* 25 bits or more in `hold`. Behind the end of the file there are zeros, but not for long. */
static void fill(void)
{
	for (; have < 25; have += 8)
		if (p < end || more())
			hold |= (uint32_t)*p++ << have;
		else
			past++;
}

static uint32_t bits(int n)
{
	if (have < n)
		fill();
	uint32_t v = hold & ((1u << n) - 1);
	hold >>= n;
	have -= n;
	return v;
}

static uint32_t mirrored(uint32_t code, int l)
{
	uint32_t r = 0;
	for (; l--; code >>= 1)
		r = r * 2 | (code & 1);
	return r;
}

/* From the lengths of the codes of n symbols: how they are to be read. The short ones are looked up at once. 0 = that cannot be */
static int build(struct code *c, const uint8_t *length, int n)
{
	uint16_t to[17];
	int room = 1, i = 0;
	memset(c->count, 0, sizeof(c->count));
	for (int k = 0; k < n; k++)
		c->count[length[k]]++;
	c->count[0] = to[1] = 0;
	for (int l = 1; l < 16; l++) {
		to[l + 1] = to[l] + c->count[l];
		if ((room = room * 2 - c->count[l]) < 0)
			return 0;
	}
	for (int k = 0; k < n; k++)
		if (length[k])
			c->symbol[to[length[k]]++] = (uint16_t)k;
	memset(c->fast, 0, 2u << c->bits);
	uint32_t code = 0;
	for (int l = 1; l <= c->bits; l++, code <<= 1)
		for (int k = 0; k < c->count[l]; k++, code++, i++)
			for (uint32_t r = mirrored(code, l); r < 1u << c->bits; r += 1u << l)
				c->fast[r] = (uint16_t)(c->symbol[i] << 4 | l);
	return 1;
}

/* A longer one, or none at all (-1) */
static int seldom(const struct code *c)
{
	int code = 0, first = 0, i = 0;
	for (int l = 1; l < 16; l++) {
		code |= (int)(hold >> (l - 1) & 1);
		if (code - first < c->count[l]) {
			hold >>= l;
			have -= l;
			return c->symbol[i + code - first];
		}
		i += c->count[l];
		first = (first + c->count[l]) * 2;
		code *= 2;
	}
	return -1;
}

static ALWAYS int symbol(const struct code *c, int fast)
{
	uint32_t v = c->fast[hold & ((1u << fast) - 1)];
	if (!v)
		return seldom(c);
	hold >>= v & 15;
	have -= v & 15;
	return (int)(v >> 4);
}

/* A block begins: 0 = the file is damaged */
static int block(void)
{
	static const uint8_t order[19] = { 16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15 };
	uint8_t *l = s->length;
	int kind, n = 288, d = 30, i;
	if (last)
		return state = END, 1;
	last = (uint8_t)bits(1);
	kind = (int)bits(2);
	state = CODES;
	if (!kind) {
		bits(have & 7);
		copy = bits(16);
		state = AS_IS;
		return (copy ^ bits(16)) == 0xffff;
	}
	if (kind == 1) {
		for (i = 0; i < n; i++)
			l[i] = i < 144 ? 8 : i < 256 ? 9 : i < 280 ? 7 : 8;
		memset(l + n, 5, 30);
	} else {
		n = 257 + (int)bits(5);
		d = 1 + (int)bits(5);
		memset(l, 0, 19);
		int k = 4 + (int)bits(4);
		for (i = 0; i < k; i++)
			l[order[i]] = (uint8_t)bits(3);
		if (kind > 2 || !build(&far, l, 19))
			return 0;
		for (i = 0; i < n + d;) {
			fill();
			int v = symbol(&far, 8), same = 0, times = 1;
			if (v < 0 || (v == 16 && !i))
				return 0;
			if (v == 16)
				same = l[i - 1];
			times = v < 16 ? 1 : v == 18 ? 11 + (int)bits(7) : 3 + (int)bits(v == 16 ? 2 : 3);
			if (i + times > n + d)
				return 0;
			while (times--)
				l[i++] = (uint8_t)(v < 16 ? v : same);
		}
	}
	SPENT(20000);
	return build(&near, l, n) && build(&far, l + n, d);
}

/* Something is repeated: how much, and from where. 0 = the file is damaged */
static ALWAYS int length_of(int v)
{
	int more = v < 8 || v == 28 ? 0 : (v >> 2) - 1;
	copy = v == 28 ? 258 : v < 8 ? (uint32_t)v + 3 : ((4u | (v & 3)) << more) + 3 + bits(more);
	fill();
	v = symbol(&far, 8);
	if (v < 0 || v > 29)
		return 0;
	more = v < 4 ? 0 : (v >> 1) - 1;
	back = v < 4 ? (uint32_t)v + 1 : ((2u | (v & 1)) << more) + 1 + bits(more);
	return 1;
}

/* Single bytes, as long as there is enough of everything */
__attribute__((optimize("O2"))) static uint8_t *singles(uint8_t *to, const uint8_t *stop)
{
	const uint16_t *const fast = m->fast;
	const uint8_t *in = p, *const most = end - 4;
	uint32_t h = hold, k = (uint32_t)have, v, w;
	while (to < stop) {
		if (k < 10) {
			if (in > most)
				break;
			__builtin_memcpy(&w, in, 4); /* one instruction, not a call */
			h |= w << k;
			in += (31 - k) >> 3;
			k |= 24;
		}
		v = fast[h & 1023];
		if (v - 1 >= (256 << 4) - 1u)
			break;
		h >>= v & 15;
		k -= v & 15;
		*to++ = (uint8_t)(v >> 4);
	}
	p = in;
	hold = h;
	have = (int)k;
	return to;
}

/* Unpacks n bytes or fewer to where the window goes on, all in the same half: how many, or -1 = the file is damaged */
__attribute__((optimize("O2"))) static int unpack(uint8_t *to, int n)
{
	uint8_t *const from = to, *const stop = to + n;
	int blocks = 8; /* for now: there may be thousands in which there is nothing */
	while (to < stop && state != END && past < 5) {
		if (copy && state != AS_IS) {
			uint32_t src = at + (uint32_t)(to - from) - back, k = HALF - src % HALF;
			const uint8_t *f = (src & HALF ? s->window : m->window) + src % HALF;
			k = k < copy ? k : copy;
			k = k < (uint32_t)(stop - to) ? k : (uint32_t)(stop - to);
			copy -= k;
			while (k--)
				*to++ = *f++;
		} else if (state == CODES) {
			if (end - p >= 4 && (to = singles(to, stop)) == stop)
				break;
			fill();
			int v = symbol(&near, 10);
			if ((unsigned)v < 256)
				*to++ = (uint8_t)v;
			else if (v == 256)
				state = BLOCK;
			else if (v < 0 || v > 285 || !length_of(v - 257) || back > at + (uint32_t)(to - from))
				return -1;
		} else if (state == BLOCK) {
			if (!block())
				return -1;
			if (!--blocks)
				break;
		} else if (copy) {
			*to++ = (uint8_t)bits(8);
			copy--;
		} else {
			state = BLOCK;
		}
	}
	return (int)(to - from);
}

/* ---------- the rows ---------- */

/* What of the row is seen */
static void show(void)
{
	uint32_t i = ((uint32_t)org_x << 16) / scale, to = ((uint32_t)(org_x + now.w) << 16) / scale + 1, wider = depth >> 4;
	to = to < wide ? to : wide;
	if (depth >= 8 && !(colours & 5)) {
		dots(i, to - i, row + i * step, (int)step, 0, (int)(colours / 2 << wider));
		return;
	}
	while (i < to) {
		uint32_t n = 0, first = i;
		for (uint8_t *rgb = in_colours; n < 64 && i < to; n++, i++, rgb += 3) {
			const uint8_t *c = row + (depth < 8 ? i * depth >> 3 : i * step), *from = rgb;
			uint32_t v = *c;
			if (depth < 8)
				v = v >> (8 - depth - (i * depth & 7)) & ((1u << depth) - 1);
			if (colours == 3)
				from = s->colour[v];
			else if (depth < 8)
				v = v * 255 / ((1u << depth) - 1);
			uint32_t a = colours & 4 ? c[step * (colours & 2 ? 3 : 2) / 4] + 1u : 256; /* what is behind it is black */
			for (int k = 0; k < 3; k++)
				rgb[k] = (uint8_t)(colours == 3 ? from[k] : colours & 2 ? c[(uint32_t)k << wider] * a >> 8 : v * a >> 8);
		}
		dots(first, n, in_colours, 3, 0, 1);
	}
}

/* The row is there: 1 = the picture is, too */
static int row_ends(void)
{
	filter = NEW;
	rest_of_it--;
	if (unseen--)
		return 0;
	unseen = some - 1;
	uint32_t n = rest_of_it < some ? high - y : some * each;
	if ((int)((y + n) * scale >> 16) >= org_y)
		show();
	return row_done(n);
}

/* n unpacked bytes of it: each is only the difference to what those around it let expect. */
__attribute__((optimize("O2"))) static void unfilter(const uint8_t *f, uint32_t n)
{
	uint8_t *c = row + x;
	uint32_t i = 0;
	if (filter == 0)
		memcpy(c, f, n);
	if (filter == 2)
		for (; i < n; i++)
			c[i] = (uint8_t)(c[i] + f[i]);
	if (filter & 1 || filter == 4)
		for (uint32_t k = 0; k < step; k++) { /* each colour for itself: a is to the left, b above, and l to the left above */
			uint32_t which = (x + k) % step;
			int a = x + k < step ? 0 : c[(int)(k - step)], l = x + k < step ? 0 : corner[which];
			if (filter == 1)
				for (i = k; i < n; i += step)
					c[i] = (uint8_t)(a = (a + f[i]) & 255);
			else if (filter == 3)
				for (i = k; i < n; i += step)
					c[i] = (uint8_t)(a = (((a + c[i]) >> 1) + f[i]) & 255);
			else
				for (i = k; i < n; i += step) {
					int b = c[i], pa = b - l, pb = a - l, pc = pa + pb;
					pa = pa < 0 ? -pa : pa;
					pb = pb < 0 ? -pb : pb;
					pc = pc < 0 ? -pc : pc;
					a = pa <= pb && pa <= pc ? a : pb <= pc ? b : l;
					c[i] = (uint8_t)(a = (a + f[i]) & 255);
					l = b;
				}
			corner[which] = (uint8_t)l;
		}
	x += n;
}

/* n bytes have been unpacked: 1 = the picture is complete, -1 = it is damaged */
static int take_in(const uint8_t *f, uint32_t n)
{
	for (uint32_t k; n; f += k, n -= k) {
		k = 1;
		if (skip) {
			k = skip < n ? skip : n;
			skip -= k;
		} else if (filter == NEW) {
			if ((filter = *f) > 4)
				return -1;
			x = 0;
		} else {
			k = bytes - x < n ? bytes - x : n;
			unfilter(f, k);
			if (x == bytes && row_ends())
				return 1;
		}
	}
	return 0;
}

/* ---------- the file ---------- */

/* What kind of picture it is: 0 = none that can be shown */
static int first(const uint8_t *h)
{
	static const uint8_t numbers[7] = { 1, 0, 3, 1, 2, 0, 4 }, from[6][4] = { { 0, 0, 3, 3 }, { 4, 0, 3, 3 }, { 0, 4, 2, 3 }, { 2, 0, 2, 2 }, { 0, 2, 1, 2 }, { 1, 0, 1, 1 } };
	wide = be32(h);
	high = be32(h + 4);
	depth = h[8];
	colours = h[9];
	if (wide > 65535 || colours > 6 || !depth || depth > 16 || (depth & (depth - 1)) || (colours == 3 ? depth > 8 : colours && depth < 8) || h[12] > 1 || !lay_out())
		return 0;
	uint32_t pixel = depth * numbers[colours];
	step = (pixel + 7) / 8;
	bytes = (wide * pixel + 7) / 8;
	if (!pixel || bytes > MORE_BUF)
		return 0;
	memset(row, 0, bytes);
	each = 1u + h[12];
	rest_of_it = high / each;
	some = 65536 / 8 / scale / each;
	some += !some;
	skip = unseen = 0;
	for (int i = 0; h[12] && i < 6; i++) {
		uint32_t across = (wide - from[i][0] + (1u << from[i][2]) - 1) >> from[i][2], down = (high - from[i][1] + (1u << from[i][3]) - 1) >> from[i][3];
		if (wide > from[i][0] && high > from[i][1])
			skip += down * (1 + (across * pixel + 7) / 8);
	}
	filter = NEW;
	return rest_of_it > 0;
}

/* The next piece of the file, until the packed data begin. 0 = this cannot be shown */
static int head(void)
{
	uint8_t h[21];
	memset(h, 0, sizeof(h));
	get(pos, h, sizeof(h));
	uint32_t n = be32(h), kind = le32(h + 4);
	if (n > 1u << 28 || (pos == 8) != (kind == TEXT4('I', 'H', 'D', 'R')))
		return 0;
	if (pos == 8 && !first(h + 8))
		return 0;
	if (kind == TEXT4('P', 'L', 'T', 'E'))
		get(pos + 8, s->colour, n < sizeof(s->colour) ? n : sizeof(s->colour));
	if (kind == TEXT4('t', 'R', 'N', 'S') && colours == 3) {
		n = get(pos + 8, s->length, n < 256 ? n : 256);
		for (uint32_t i = 0; i < n * 3; i++)
			s->colour[i / 3][i % 3] = (uint8_t)(s->colour[i / 3][i % 3] * (s->length[i / 3] + 1) >> 8);
		n = be32(h);
	}
	if (kind == TEXT4('I', 'D', 'A', 'T')) {
		state = BLOCK;
		n = bits(16);
		return (n & 0x200f) == 8;
	}
	pos += n + 12;
	return 1;
}

static int work(int top)
{
	int r = begun();
	(void)top;
	if (r < 0)
		return FIND;
	if (!nothing_sounds()) {
		art.stage = WAITS;
		return FIND;
	}
	if (r || s->mark != (uint32_t)MARK || song_file.fptr != MARK) { /* or somebody else has been here */
		art.begin = 1;
		begun();
		memset(s, 0, sizeof(*s));
		s->mark = (uint32_t)MARK;
		song_file.fptr = MARK;
		near = (struct code){ .symbol = s->symbol, .fast = m->fast, .bits = 10 };
		far = (struct code){ .symbol = s->far, .fast = m->fast_far, .bits = 8 };
		state = HEAD_OF_IT;
		pos = 8;
		p = end = in;
		left = hold = at = copy = calls = 0;
		have = last = past = 0;
		turned = 0;
		return GO;
	}
	if (state == HEAD_OF_IT) {
		r = head() - 1;
	} else {
		uint32_t from = at % HALF;
		uint8_t *out = (at & HALF ? s->window : m->window) + from;
		uint32_t some_rows = bytes < 1000 ? bytes * 4 + 4 : 4096;
		int n = unpack(out, (int)(HALF - from < some_rows ? HALF - from : some_rows));
		if (n >= 0) {
			SPENT(n * 120);
			at += (uint32_t)n;
			n = take_in(out, (uint32_t)n);
		}
		r = n;
		if (!r && (state == END || past > 4)) /* too early: what is missing stays black, unless it is much */
			r = unit * 32 < now.w * 7 ? -1 : row_done(high - y) ? 1 : -1;
	}
	return failed || r < 0 || ++calls > MOST_CALLS ? over(-1) : r ? over(1) : GO;
}

COVER_HEAD(cover_png) = { COVER_MAGIC, work };
