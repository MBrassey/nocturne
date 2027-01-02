/* Unpacks what is packed as in PNG and zip files (RFC 1951): for Photos (png_data.h), and for the pages of a book (epubapp.c).
 *
 * What is unpacked may repeat anything of the last 32 KB before it. These lie in the store, which is made of slabs, wherever there is memory. With room
 * for all of them it is filled round and round.
 *
 * Beside a song there is not that much. But the codes of a file can be followed without its pixels: so a second way through the file leads 32 KB
 * ahead of the first (LOOKS), and notes for each GRAIN of 16 bytes how far on it is needed for the last time. When the store is full, tidy() keeps the
 * grains that are still needed and moves them together. In screenshots that is a tenth of those 32 KB, in photos up to a half.
 *
 * Whoever includes it defines before: png, a struct png_file (png.h), and WITH_PNG, with which each function begins that needs it; IN_PART, where these
 * functions go; get(), which reads from the file, and failed; LOOKS, if there may be a second way; PIECES: do the packed data come in pieces, as in a
 * PNG file? */
#ifndef PIECES
#define PIECES 0
#endif

/* ---------- the packed data ---------- */

static ALWAYS uint32_t word_at(const uint8_t *p)
{
	uint32_t w;
	__builtin_memcpy(&w, p, 4); /* one instruction, not a call */
	return w;
}

/* The next bytes: 0 = there are no more. Those of a PNG come in pieces with a head of 8 bytes, and 4 behind them. */
IN_PART static int png_more(void)
{
	WITH_PNG
	struct way *w = &png.way;
	uint32_t h[2];
	for (int empty = 8; PIECES && !w->left; w->pos += 12) {
		if (failed || !empty-- || get(w->pos + 4, h, 8) < 8 || h[1] != TEXT4('I', 'D', 'A', 'T'))
			return 0;
		w->left = __builtin_bswap32(h[0]);
	}
	UINT n = SLAB - w->pos % SLAB;
	n = failed ? 0 : get(w->pos, w->in, n < w->left ? n : w->left);
	w->p = w->in;
	w->end = w->in + n;
	w->pos += n;
	w->left -= n;
	return n > 0;
}

/* 25 bits or more in `hold`. Behind the end of the file there are zeros, but not for long. */
IN_PART static void png_fill(void)
{
	WITH_PNG
	struct way *w = &png.way;
	for (; w->have < 25; w->have += 8)
		if (w->p < w->end || png_more())
			w->hold |= (uint32_t)*w->p++ << w->have;
		else
			w->past += w->past < PAST;
}

IN_PART static uint32_t png_bits(int n)
{
	WITH_PNG
	struct way *w = &png.way;
	if (w->have < n)
		png_fill();
	uint32_t v = w->hold & ((1u << n) - 1);
	w->hold >>= n;
	w->have -= n;
	return v;
}

/* In the file the first bit of a code comes first */
static ALWAYS uint32_t mirrored(uint32_t code, int l)
{
	uint32_t r = 0;
#ifdef __arm__
	__asm__("rbit %0, %1" : "=r"(r) : "r"(code));
	r >>= 32 - l;
#else
	for (; l--; code >>= 1)
		r = r * 2 | (code & 1);
#endif
	return r;
}

/* Each block has two codes. */
enum { OF_BYTES, OF_DISTANCES }; /* the first one has what is repeated, too: how many bytes that are */

/* From the lengths of the codes of n symbols: how they are to be read. The short ones are looked up at once. 0 = that cannot be */
IN_PART static int png_build(int far, const uint8_t *length, int n)
{
	WITH_PNG
	struct code *c = far ? &png.far : &png.near;
	uint16_t to[17], *symbol = far ? png.t->far : png.t->symbol, *fast = far ? png.t->fast_far : png.fast;
	int room = 1, up_to = far ? FAR : NEAR;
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
			symbol[to[length[k]]++] = (uint16_t)k;
	memset(fast, 0, 2u << up_to);
	uint32_t code = 0;
	for (int l = 1; l <= up_to; l++, code <<= 1)
		for (int k = 0; k < c->count[l]; k++, code++, symbol++)
			for (uint32_t r = mirrored(code, l); r < 1u << up_to; r += 1u << l)
				fast[r] = (uint16_t)(*symbol << 4 | l);
	return 1;
}

/* The next symbol, or -1 if there is none with that code. None is longer than 15 bits. */
IN_PART static int png_symbol(int far)
{
	WITH_PNG
	struct way *w = &png.way;
	if (w->have < 15)
		png_fill();
	uint32_t hold = w->hold, v = far ? png.t->fast_far[hold & ((1u << FAR) - 1)] : png.fast[hold & ((1u << NEAR) - 1)];
	int l = (int)(v & 15), s = (int)(v >> 4);
	if (!v) { /* a long one */
		const struct code *c = far ? &png.far : &png.near;
		const uint16_t *symbols = far ? png.t->far : png.t->symbol;
		for (int code = 0, first = 0;; hold >>= 1) {
			if (++l > 15)
				return -1;
			code |= (int)(hold & 1);
			if (code - first < c->count[l]) {
				s = symbols[code - first];
				break;
			}
			symbols += c->count[l];
			first = (first + c->count[l]) * 2;
			code *= 2;
		}
	}
	w->hold >>= l;
	w->have -= l;
	return s;
}

/* What the block of this way is written in: 0 = that cannot be */
IN_PART static int png_codes(void)
{
	WITH_PNG
	SPENT(20000);
	png.built = png.way.nth;
	return png_build(OF_BYTES, png.way.length, 288) && png_build(OF_DISTANCES, png.way.length + 288, 32);
}

/* A block begins: 0 = the file is damaged */
IN_PART static int png_block(void)
{
	WITH_PNG
	static const uint8_t order[19] IN_PART_CONST = { 16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15 };
	struct way *w = &png.way;
	uint8_t l[19];
	int n = 288, all = LENGTHS - 2, before = 0;
	if (w->last) {
		w->state = END;
		return 1;
	}
	if (w->state == FIRST_OF_ALL && (png_bits(16) & 0x200f) != 8) /* that is packed in another way */
		return 0;
	w->last = (uint8_t)png_bits(1);
	w->nth++;
	int kind = (int)png_bits(2);
	if (!kind) {
		w->state = AS_IS;
		png_bits(w->have & 7);
		w->copy = png_bits(16);
		return (w->copy ^ png_bits(16)) == 0xffff;
	}
	w->state = CODES;
	png.built = 0;
	if (kind == 2) {
		n = 257 + (int)png_bits(5);
		all = n + 1 + (int)png_bits(5);
		memset(l, 0, sizeof(l));
		for (int i = 0, k = 4 + (int)png_bits(4); i < k; i++)
			l[order[i]] = (uint8_t)png_bits(3);
		if (!png_build(OF_DISTANCES, l, 19)) /* its place is free until the block has its own */
			return 0;
	}
	if (kind > 2)
		return 0;
	memset(w->length, 0, LENGTHS);
	for (int i = 0; i < all;) {
		int v = i < 144 ? 8 : i < 256 ? 9 : i < 280 ? 7 : i < 288 ? 8 : 5, times = 1;
		if (kind == 2) {
			v = png_symbol(OF_DISTANCES);
			if (v < 0 || (v == 16 && !i))
				return 0;
			if (v > 15) {
				times = v == 18 ? 11 + (int)png_bits(7) : 3 + (int)png_bits(v == 16 ? 2 : 3);
				v = v == 16 ? before : 0;
			}
		}
		if (i + times > all)
			return 0;
		for (before = v; times--; i++)
			w->length[i < n ? i : i - n + 288] = (uint8_t)v;
	}
	return png_codes();
}

/* Something is repeated: how much, and from where. 0 = the file is damaged */
IN_PART static int length_of(int v)
{
	WITH_PNG
	struct way *w = &png.way;
	int more = v < 8 || v == 28 ? 0 : (v >> 2) - 1;
	w->copy = v == 28 ? 258 : v < 8 ? (uint32_t)v + 3 : ((4u | (v & 3)) << more) + 3 + png_bits(more);
	v = png_symbol(OF_DISTANCES);
	if (v < 0 || v > 29)
		return 0;
	more = v < 4 ? 0 : (v >> 1) - 1;
	w->back = v < 4 ? (uint32_t)v + 1 : ((2u | (v & 1)) << more) + 1 + png_bits(more);
	return w->back <= w->at;
}

/* ---------- the store ---------- */

#ifdef LOOKS
#define OF_GROUP(byte) png.base[(byte) / GROUP % GROUPS]
#define MARK(byte) png.mark[(byte) / MARKED % MARKS]

/* So many of these eight grains are in the store */
static ALWAYS uint32_t kept_of(uint32_t marks)
{
	marks |= marks >> 1;
	marks |= marks >> 2;
	return (marks & 0x11111111) * 0x11111111 >> 28;
}

/* A grain that is needed up to this byte has that number for a mark, + 1. For all that are marked at a time they are different. */
static ALWAYS uint32_t stamp(uint32_t byte) { return byte / 5120 % 15; }

/* So many grains lie before that byte, among those that were kept */
IN_PART static uint32_t grains_before(uint32_t byte)
{
	WITH_PNG
	uint32_t n = OF_GROUP(byte), w = byte & ~(GROUP - 1u);
	for (w = w > png.sparse ? w : png.sparse; w < (byte & ~(MARKED - 1u)); w += MARKED)
		n += kept_of(MARK(w));
	return n + kept_of(MARK(byte) & ((1u << byte / GRAIN % 8 * 4) - 1));
}
#endif

/* Where in the store that byte is */
IN_PART static uint32_t png_place(uint32_t byte)
{
	WITH_PNG
	uint32_t o = byte - png.gap;
	if (byte < png.whole)
#ifdef LOOKS
		o = png.thin ? grains_before(byte) * GRAIN + byte % GRAIN : o + png.store;
#else
		o += png.store;
#endif
	return o < png.store ? o : 0;
}

static ALWAYS uint8_t *in_store(uint32_t o) { WITH_PNG return png.slab[o / SLAB] + o % SLAB; }

/* The next n bytes are as they were before: they go to `to`. What is read may just have been written. */
__attribute__((optimize("O2"))) IN_PART static uint8_t *png_repeat(uint8_t *to, uint32_t n)
{
	WITH_PNG
	uint32_t from = png_place(png.way.at - png.way.back);
	while (n) {
		uint32_t k = SLAB - from % SLAB, w;
		const uint8_t *f = in_store(from);
		k = k < n ? k : n;
		n -= k;
		from = from + k < png.store ? from + k : 0;
		uint8_t *const stop = to + k;
		while ((size_t)(to - f) < 4 && to != f && to < stop) /* the same 1 to 3 bytes over and over: twice as many each time */
			for (size_t d = (size_t)(to - f), i = 0; i < d && to < stop; i++)
				*to++ = f[i];
		for (; stop - to >= 4; to += 4, f += 4) {
			w = word_at(f);
			__builtin_memcpy(to, &w, 4);
		}
		while (to < stop)
			*to++ = *f++;
	}
	return to;
}

/* Single bytes, as long as there is enough of everything */
__attribute__((optimize("O2"))) IN_PART static uint8_t *png_singles(uint8_t *to, const uint8_t *stop)
{
	WITH_PNG
	struct way *const s = &png.way;
	const uint16_t *const fast = png.fast;
	const uint8_t *in = s->p, *const most = s->end - 4;
	uint32_t h = s->hold, k = (uint32_t)s->have, v;
	while (to < stop) {
		if (k < NEAR) {
			if (in > most)
				break;
			h |= word_at(in) << k;
			in += (31 - k) >> 3;
			k |= 24;
		}
		v = fast[h & ((1 << NEAR) - 1)];
		if (v - 1 >= (256 << 4) - 1u)
			break;
		h >>= v & 15;
		k -= v & 15;
		*to++ = (uint8_t)(v >> 4);
	}
	s->p = in;
	s->hold = h;
	s->have = (int)k;
	return to;
}

#ifdef LOOKS
/* On the way ahead: the n bytes that come next are those that far before. So these are needed until then. */
IN_PART static void needs_again(uint32_t n)
{
	WITH_PNG
	uint32_t to = png.way.at + n, from = to - n - png.way.back, i = from / GRAIN, end = (from + n - 1) / GRAIN, v = (stamp(to) + 1) * 0x11111111;
	for (;;) {
		uint32_t *m = &png.mark[i / 8 % MARKS], which = ~0u << i % 8 * 4;
		if (i / 8 == end / 8)
			which &= ~0u >> (7 - end % 8) * 4;
		*m ^= (*m ^ v) & which;
		if (i / 8 == end / 8)
			break;
		i += 8 - i % 8;
	}
}
#define ON_THE_WAY_AHEAD (ahead)
#else
#define needs_again(n) (void)0
#define ON_THE_WAY_AHEAD 0
#endif

/* The next symbols of a block: single bytes, n of them at most, and then, if there is room for one more, something that is repeated (w->copy) or the
 * end of the block. The bytes go to `to`. Returns where the next one goes, or 0 = the file is damaged */
IN_PART static uint8_t *png_symbols(uint8_t *to, uint32_t n)
{
	WITH_PNG
	struct way *w = &png.way;
	const uint8_t *const from = to, *const end = to + n;
	if (png.built != w->nth && !png_codes())
		return 0;
	if (w->end - w->p >= 4)
		to = png_singles(to, end);
	w->at += (uint32_t)(to - from);
	if (to < end) {
		int v = png_symbol(OF_BYTES);
		if ((unsigned)v < 256) {
			*to++ = (uint8_t)v;
			w->at++;
		} else if (v == 256) {
			w->state = BLOCK;
		} else if (v < 0 || v > 285 || !length_of(v - 257)) {
			return 0;
		}
	}
	return to;
}

/* Goes on up to byte number `stop`, or less far: to the end of a slab, of the data, or of what can be read. The way ahead writes nothing, and only
 * notes what is needed again. If a read fails, all has to begin again. 0 = the file is damaged */
IN_PART static int png_unpack(uint32_t stop, int ahead)
{
	WITH_PNG
	struct way *w = &png.way;
	uint8_t waste[64], *to = waste;
	int blocks = 8; /* for now: there may be thousands in which there is nothing */
	(void)ahead;
	if (!ON_THE_WAY_AHEAD) {
		uint32_t o = w->at - png.gap;
		to = in_store(o);
		stop = w->at + SLAB - o % SLAB;
	}
	SPENT((stop - w->at) * (ON_THE_WAY_AHEAD ? 3 : 8));
	while (w->at < stop && w->state != END && w->past < PAST) {
		uint32_t n = stop - w->at;
		if (ON_THE_WAY_AHEAD)
			to = waste;
		if (w->state == CODES && !w->copy) {
			to = png_symbols(to, ON_THE_WAY_AHEAD && n > sizeof(waste) ? sizeof(waste) : n);
			if (!to)
				return failed;
			n = stop - w->at;
		}
		n = n < w->copy ? n : w->copy;
		if (n) {
			if (w->state == AS_IS) { /* that is rare */
				n = 1;
				*to++ = (uint8_t)png_bits(8);
			} else if (ON_THE_WAY_AHEAD) {
				needs_again(n);
			} else {
				to = png_repeat(to, n);
			}
			w->copy -= n;
			w->at += n;
		} else if (w->state != CODES) {
			if (!blocks--)
				break;
			if (!png_block())
				return failed;
		}
	}
	return 1;
}

#ifdef LOOKS
IN_PART static void change_ways(void)
{
	WITH_PNG
	uint32_t *a = (uint32_t *)&png.way, *b = (uint32_t *)&png.ahead;
	for (uint32_t i = 0, w; i < sizeof(png.way) / 4; i++, *b++ = w) {
		w = *a;
		*a++ = *b;
	}
}

struct __attribute__((may_alias)) grain { uint32_t w[GRAIN / 4]; };
IN_PART static void move_grain(uint32_t to, uint32_t from)
{
	WITH_PNG
	if (from < png.store)
		*(struct grain *)(void *)in_store(to) = *(struct grain *)(void *)in_store(from);
}

/* From byte number w on (that is `sparse` or `whole`) only what is still needed stays in the store, and moves together. */
IN_PART static void tidy(uint32_t w)
{
	WITH_PNG
	uint32_t now = png.way.at, end = now & ~(MARKED - 1u), needed = 0, from = w < png.whole ? OF_GROUP(w) * GRAIN : w - png.gap, to = w < png.whole ? 0 : from;
	for (uint32_t k = 0, unit = stamp(now); k < 11; k++)
		needed |= 2u << (unit + k) % 15;
	SPENT(20000);
	for (uint32_t i = 0; w < end; w += MARKED) {
		uint32_t *m = &MARK(w), v = *m;
		if (!(w % GROUP) || w == png.sparse)
			OF_GROUP(w) = (uint16_t)(to / GRAIN);
		for (i = 0; i < 32; i += 4) {
			uint32_t which = v >> i & 15;
			if (needed >> which & 1) {
				if (from != to)
					move_grain(to, from);
				to += GRAIN;
				from += GRAIN;
			} else {
				*m &= ~(15u << i);
				from += which || w >= png.whole ? GRAIN : 0;
			}
		}
	}
	png.gap = end - to;
	png.whole = end;
	for (; w < now; w += GRAIN, to += GRAIN, from += GRAIN)
		move_grain(to, from);
}

/* The store is full, and gets some room. 0 = there is as good as none, or the way ahead does not get on: a read has failed. That way may also take
 * longer, over thousands of blocks in which there is nothing: then it goes on the next time. */
IN_PART static int make_room(void)
{
	WITH_PNG
	int times = 8;
	uint32_t end = png.way.at & ~(MARKED - 1u), begin = end > WINDOW ? end - WINDOW : 0;
	if (png.ahead.at < end + WINDOW && png.ahead.state != END) {
		if (begin > png.sparse) {
			if (begin < png.whole)
				OF_GROUP(begin) = (uint16_t)grains_before(begin);
			png.sparse = begin; /* what lies before it is out of reach, and its marks are for others now */
		}
		for (; png.clean < end + WINDOW + AHEAD_OF_IT; png.clean += MARKED)
			MARK(png.clean) = 0;
		change_ways();
		while (png.way.at < png.clean && png.way.state != END && !failed && times--) {
			begin = png.way.at + 4096;
			if (!png_unpack(begin < png.clean ? begin : png.clean, 1) || png.way.past >= PAST)
				png.way.state = END; /* the first way will come to that, too */
			wdt_feed();
		}
		change_ways();
		if (failed || times < 0)
			return !failed;
	}
	tidy(png.whole);
	if (png.way.at - png.gap + 1536 > png.store)
		tidy(png.sparse);
	return png.way.at - png.gap + SLAB <= png.store;
}
#endif
