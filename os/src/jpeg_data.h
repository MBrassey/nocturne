/* The data of JPEG with Huffman codes, baseline, extended and progressive (jpeg_head.h has found them). Shared by those who
 * show pictures (photos.c, coverjpeg.c). They define before: heap[HEAP] for tables; STAY: so many of them are kept there for when
 * their scan is read again; LONG: 7, and what follows short codes is remembered, or 0; ORIGIN, where the picture begins in its file;
 * PLACES: j.seen is wanted; remembers() and KNOWN; and where the code goes: ALSO(JPEG), CONST(JPEG).
 *
 * Every new row is made from the rows of blocks that touch it, at 1/8, 1/4, 1/2 or full size, whatever is just enough,
 * and then averaged (jpeg_rows.h). A row that touches two units (UNIT_ROWS new rows) is read twice: nothing has to be kept. Unless
 * it reaches no further than AHEAD.
 * The transform is linear, so each scan of a progressive file adds its share by itself. Only corrections of numbers
 * that are not 0 need to know which those are: one row of blocks at a time, all scans of one colour. */

/* ---------- the data ---------- */

/* Bytes come into the upper part of `in` and go, without the zeros that follow each 0xff, to its start, up to a marker. */
static uint32_t raw_at;           /* in the file, what is to be read next */
static uint16_t raw_i, raw_n;     /* of the upper part: looked at, there */
static int in_n;                  /* bytes at the start, */
static uint32_t bit, most;        /* the next bit, and up to where there is enough behind it for a code and its number */
static uint8_t marker, dry;       /* the marker that came (1: end of the file); read beyond the end */
static uint32_t eobrun;           /* so many blocks have nothing more in this scan */

ALSO(JPEG) static void fill(void)
{
	int gone = (int)(bit >> 3);
	if (marker) {
		if (bit > most) {
			dry = 1;
			bit = most;
		}
		return;
	}
	in_n -= gone;
	memmove(in, in + gone, (size_t)in_n);
	bit &= 7;
	do {
		if (raw_i == raw_n) {
			raw_i = 0;
			raw_at += raw_n = (uint16_t)get(raw_at, in + RAW, CHUNK - ((ORIGIN + raw_at) & (CHUNK - 1)));
			marker = !raw_n;
		}
		while (raw_i < raw_n && !marker) {
			uint32_t w;
			__builtin_memcpy(&w, in + RAW + raw_i, 4);
			if (raw_i + 4 <= raw_n && !was_ff && !(((w & 0x7f7f7f7f) + 0x01010101) & w & 0x80808080)) { /* none of them is 0xff */
				__builtin_memcpy(in + in_n, &w, 4);
				raw_i += 4;
				in_n += 4;
				continue;
			}
			uint8_t c = in[RAW + raw_i++];
			if (c == 0xff) { /* so many, one after the other: this was never written, and may go on for megabytes */
				marker = !++was_ff;
			} else if (!was_ff || !c) {
				in[in_n++] = was_ff ? 0xff : c;
				was_ff = 0;
			} else {
				marker = c;
			}
		}
	} while (in_n < 8 && !marker);
	most = (uint32_t)in_n * 8 - 40;
	if (marker) {
		memset(in + in_n, 0, 8);
		most += 40;
	}
}

ALSO(JPEG) static uint32_t look(void)
{
	if (bit > most)
		fill();
	return peek(in, bit);
}

ALSO(JPEG) static int bits(int n)
{
	uint32_t v = look() >> 1 >> (31 - n);
	bit += (uint32_t)n;
	return (int)v;
}

/* the number of n bits just passed: the lower half of its range stands for the negative ones */
ALSO(JPEG) static inline int number(int n)
{
	int v = (int)(peek(in, bit - (uint32_t)n) >> 1 >> (31 - n));
	return v < 1 << n >> 1 ? v - (1 << n) + 1 : v;
}

ALSO(JPEG) static void seek(uint32_t at)
{
	raw_at = at >> 3;
	bit = at & 7;
	raw_i = raw_n = 0;
	in_n = was_ff = marker = dry = 0;
	fill();
}

ALSO(JPEG) static uint32_t tell(void)
{
	uint32_t at = raw_at - raw_n + raw_i - was_ff - (marker > 1);
	for (int i = (int)(bit >> 3); i < in_n; i++)
		at -= 1 + (in[i] == 0xff);
	return at << 3 | (bit & 7);
}

/* ---------- codes ---------- */

static const struct scan *cur;                  /* the scan at hand */
struct huff { uint8_t count[16], sym[256]; };   /* as in the file; sym may be shorter */
static int heap_n;
static const struct huff *loaded[8];  /* those for averages, then the others: */
static const uint16_t *fast[4];       /* by the next 7 bits, ALL(length, symbol); 0 = longer */
#define ALL(l, sym) (((l) + ((sym) & 15)) << 8 | (sym)) /* bits of the code and of the number behind it, and what it says */
static struct { uint32_t at; uint8_t *place; } stays[STAY]; /* where they are in the file, and in the heap */

ALSO(JPEG) static int load_table(const struct scan *s, int which)
{
	uint8_t *p = &heap[heap_n];
	uint16_t *f = (uint16_t *)(void *)p;
	uint32_t at = 0;
	int code = 0, k = 0;
	if (loaded[which])
		return 1;
	for (int i = 0; i < s->tables; i++)
		if ((int)(j.table[i] >> 29) == which)
			at = j.table[i] << 3 >> 3;
	for (int i = 0; i < STAY; i++) {
		if (stays[i].at == at && at) {
			fast[which & 3] = which & 4 ? (const uint16_t *)(void *)stays[i].place : fast[which & 3];
			loaded[which] = (const struct huff *)(void *)(stays[i].place + (which & 4) * (LONG ? 65 : 64));
			return 1;
		}
		if (!stays[i].at) {
			stays[i].at = at;
			stays[i].place = p;
			break;
		}
	}
	if (which & 4) {
		fast[which & 3] = f;
		p += LONG ? 260 : 256;
	}
	int room = (int)(heap + HEAP - p) - 16, n = 0;
	if (!at || room < (STAY ? 0 : 256) || get(at, p, 16) < 16)
		return 0;
	for (int l = 0; l < 16; l++)
		n += p[l];
	/* No more than it has: what follows may lie behind a border up to which the file is read at a time, and the next table before that again */
	if (n > 256 || (STAY && n > room) || (int)get(at + 16, p + 16, (UINT)n) < n)
		return 0;
	const struct huff *h = loaded[which] = (const struct huff *)(void *)p;
	memset(f, 0, which & 4 ? 256 : 0);
	for (int l = 1; l <= 16; l++, code <<= 1) {
		if (LONG && l == 8 && which & 4) { /* the first code of 8 bits, and what it stands for */
			f[128] = (uint16_t)code;
			f[129] = (uint16_t)k;
		}
		for (int i = h->count[l - 1]; i--; code++, k++) {
			if (code >> l)
				return 0;
			for (int i = which & 4 && l < 8 ? 1 << (7 - l) : 0; i--;)
				f[(code << (7 - l)) + i] = (uint16_t)ALL(l, h->sym[k]);
		}
	}
	heap_n = (int)(h->sym - heap) + ((k + 3) & ~3);
	return 1;
}

/* What the scan at hand needs */
ALSO(JPEG) static int load_tables(void)
{
	for (int i = 0; i < cur->n; i++)
		if ((!cur->ss && !cur->ah && !load_table(cur, cur->which[i] >> 2 & 3)) || (cur->se && !load_table(cur, cur->which[i] >> 4 | 4)))
			return 0;
	return 1;
}

static ALWAYS void drop_tables(void)
{
	heap_n = 0;
	memset(loaded, 0, sizeof(loaded));
	memset(stays, 0, sizeof(stays));
}

/* l: its first bits that are known to be the beginning of a longer one: none, or 7 */
ALSO(JPEG) static int long_code(const struct huff *h, uint32_t w, int l)
{
	uint32_t first = 0;
	const uint8_t *sym = h->sym;
	if (LONG && l) {
		first = ((const uint16_t *)(const void *)h)[-2];
		sym += ((const uint16_t *)(const void *)h)[-1];
	}
	for (; l < 16; l++) {
		uint32_t n = h->count[l], code = (w >> (31 - l)) - first;
		if (code < n)
			return ALL(l + 1, sym[code]);
		sym += n;
		first = (first + n) << 1;
	}
	dry = 1; /* damaged: nothing sensible follows */
	return 1 << 8;
}

/* The next code: `bit` moves behind it and its number. */
ALSO(JPEG) static inline int symbol(int which)
{
	uint32_t w = look();
	int e = fast[which][w >> 25];
	if (!e)
		e = long_code(loaded[4 + which], w, 0);
	bit += (uint32_t)e >> 8;
	return e & 255;
}

static uint32_t *known;      /* for each block of a row, which numbers are not 0, and which of them are negative; or none */
static int16_t co[64];       /* a block */
static int co_any;           /* it has more than an average */
static int16_t last_dc[3];

ALSO(JPEG) static void count(const struct comp *c, int k, int v)
{
	int at = nat[k];
	if (at & ~((c->n - 1) * 9))
		return;
	co[at] = (int16_t)((uint32_t)co[at] + ((uint32_t)(v * j.q[c->tq][k]) << cur->al)); /* of a damaged file anything: it runs over */
	co_any |= k;
}

ALSO(JPEG) static void remember(uint32_t *to, int k, int v)
{
	to[k >> 5] |= 1u << (k & 31);
	to[2 + (k >> 5)] |= (uint32_t)(v < 0) << (k & 31);
}

/* Numbers seen for the first time; also those of files that are not progressive */
ALSO(JPEG) __attribute__((optimize("O2"))) static void numbers(const struct comp *c, int which, uint32_t *to)
{
	int k = cur->ss ? cur->ss : 1, end = cur->se, want = to ? 63 : highest(c->n);
	const uint16_t *f = fast[which];
	if (eobrun) {
		eobrun--;
		return;
	}
	for (; k <= end; k++) {
		if (bit > most)
			fill();
		uint32_t w = peek(in, bit);
		int e = f[w >> 25];
		if (!e)
			e = long_code(loaded[4 + which], w, LONG);
		int s = e & 15, r = e >> 4 & 15;
		bit += (uint32_t)e >> 8;
		if (!(e & 255)) /* the rest of the block is 0 */
			return;
		if (!s && r < 15) {
			eobrun = (1u << r) - 1 + (uint32_t)bits(r);
			return;
		}
		k += r;
		if (k <= want && s) {
			int v = number(s);
			count(c, k, v);
			if (to)
				remember(to, k, v);
		}
		if (LONG && k >= want && !j.progressive)
			break;
	}
	if (!LONG || j.progressive)
		return;
	uint32_t at = bit; /* the rest of the block does not matter at this size */
	for (int e = 1; k < end && (e & 255); k += (e >> 4 & 15) + 1) {
		if (at > most) {
			bit = at;
			fill();
			at = bit;
		}
		uint32_t w = peek(in, at);
		e = f[w >> 25];
		if (!e)
			e = long_code(loaded[4 + which], w, LONG);
		at += (uint32_t)e >> 8;
	}
	bit = at;
}

/* One more bit for the numbers that are known, and new ones between them */
ALSO(JPEG) static void corrections(const struct comp *c, int which, uint32_t *to)
{
	for (int k = cur->ss; k <= cur->se && !dry; k++) {
		int r = 64, v = 0;
		if (!eobrun) {
			int s = symbol(which);
			r = s >> 4;
			if (s & 15)
				v = number(1);
			else if (r < 15) {
				eobrun = (1u << r) + (uint32_t)bits(r);
				r = 64;
			}
		}
		for (; k <= cur->se; k++) {
			if (to[k >> 5] >> (k & 31) & 1) {
				if (bits(1))
					count(c, k, to[2 + (k >> 5)] >> (k & 31) & 1 ? -1 : 1);
			} else if (!r--) {
				break;
			}
		}
		if (v && k <= cur->se) {
			remember(to, k, v);
			count(c, k, v);
		}
	}
	if (eobrun)
		eobrun--;
}

/* ---------- from blocks to rows ---------- */

/* The lowest 4x4 numbers become 4x4 pixels, each the mean of four. s: from one of a wave to the next */
ALSO(JPEG) static void to_quarter(int16_t *block)
{
	for (int s = 8; s; s = s == 8)
		for (int i = 0; i < 4; i++) {
			int16_t *a = block + i * (9 - s);
			int e = a[0] + a[2 * s], f = a[0] - a[2 * s], x = a[s], y = a[3 * s];
			int o = (x * 5352 + y * 2217) >> 12, p = (x * 2217 - y * 5352) >> 12;
			a[0] = (int16_t)(e + o);
			a[s] = (int16_t)(f + p);
			a[2 * s] = (int16_t)(f - p);
			a[3 * s] = (int16_t)(e - o);
		}
}

/* The block at (x, y) of colour c goes into the rows, if it is there. */
ALSO(JPEG) static void put_block(int c, int x, int y)
{
	static const int16_t mix[3][3] CONST(JPEG) = { { 77, 150, 29 }, { -43, -85, 128 }, { 128, -107, -21 } };
	const struct comp *p = &j.comp[c];
	int n = co_any ? p->n : 1, sx = (int)p->sx, sy = (int)p->sy, xs[9], ys[9];
	x = (int)((uint32_t)x * p->sx - ((uint32_t)org_x << 16));
	y = (int)((uint32_t)y * p->sy - ((uint32_t)(org_y + unit * UNIT_ROWS) << 16));
	if (x + sx <= 0 || x >= now.w << 16 || y + sy <= 0 || y >= (UNIT_ROWS + AHEAD) << 16)
		return;
	if (n == 2) {
		int a = co[0] + co[8], b = co[0] - co[8], d = co[1] + co[9], e = co[1] - co[9];
		co[0] = (int16_t)(a + d);
		co[1] = (int16_t)(a - d);
		co[8] = (int16_t)(b + e);
		co[9] = (int16_t)(b - e);
	} else if (n == 4) {
		to_quarter(co);
	} else if (n > 4) {
		to_pixels(co, 13);
	}
	for (int i = 0; i <= n; i++) {
		xs[i] = (x + sx * i / n) >> 8;
		ys[i] = (y + sy * i / n) >> 8;
	}
	for (int i = 0; i < n * 8; i += (i & 7) < n - 1 ? 1 : 9 - n)
		co[i] = (int16_t)(j.single ? clamp(co[i] + 1024, 2040) - (c && !j.rgb ? 1024 : 0) : clamp(co[i] + 8192, 16383) - 8192);
	if (!j.rgb) {
		add(c, xs, n, ys, n, co);
		return;
	}
	for (int k = 0; k < 3; k++) {
		int16_t px[64];
		for (int i = 0; i < 64; i++)
			px[i] = (int16_t)(co[i] * mix[k][c] >> 8);
		add(k, xs, n, ys, n, px);
	}
}

ALSO(JPEG) static void one_block(int i, int x, int y)
{
	int c = cur->which[i] & 3, dc = cur->which[i] >> 2 & 3, ac = cur->which[i] >> 4;
	const struct comp *p = &j.comp[c];
	co[0] = 0;
	co_any = 0;
	if (dry)
		return;
	SPENT(600 + (j.single ? 1450 : 700) * p->n);
	if (!cur->ss) {
		if (!cur->ah) {
			int e = long_code(loaded[dc], look(), 0);
			bit += (uint32_t)e >> 8;
			last_dc[i] = (int16_t)(last_dc[i] + number(e & 15));
		}
		co[0] = (int16_t)((uint32_t)((cur->ah ? bits(1) : last_dc[i]) * j.q[p->tq][0]) << cur->al);
	}
	if (cur->se) {
		uint32_t *to = KNOWN && known ? known + x * 4 : 0;
		if (KNOWN && cur->ah)
			corrections(p, ac, to);
		else
			numbers(p, ac, to);
	}
	if (j.single || co_any || co[0])
		put_block(c, x, y);
	if (co_any)
		memset(co, 0, (size_t)p->n * 16);
}

/* ---------- the way through the scans ---------- */

/* For each row of blocks (as the file groups them) that touches the unit: first the scans with several colours, then for each
 * colour those it has for itself, one line of its blocks after the other. */
static int row, group, line, turn, col, cols;
static int here;           /* the scan that has just been read */
static uint32_t unit_end;  /* 16 bits behind the point */

ALSO(JPEG) static void begin_unit(void)
{
	int on = AHEAD && unit >= 0 && j.high <= AHEAD << 16; /* the first of its rows have been begun with the unit before */
	acc_clear(on ? AHEAD : 0, j.single ? 0 : 128, 128);
	for (struct scan *s = j.scan; s < j.scan + j.nscan && !on; s++) {
		if (fresh && unit >= 0) /* the last one is complete */
			s->at[0] = s->at[1];
		s->at[1] = s->at[2] = s->at[0];
	}
	fresh = again = 0;
	unit_end = (uint32_t)(org_y + unit * UNIT_ROWS + UNIT_ROWS) << 16;
	row = (on ? row : unit < 0 ? j.scan[0].at[0].row : (int)((unit_end - (UNIT_ROWS << 16)) / j.high)) - 1;
	group = line = turn = 99;
	here = on ? here : -1;
	col = cols = 0;
}

/* The next line of blocks: of this colour, or the first one of the next colour, or of the next row. 0 = the unit has no more */
ALSO(JPEG) static int next_line(void)
{
	if (group <= j.ncomp && ++line < (group ? j.comp[group - 1].v : 1))
		return 1;
	line = 0;
	if (++group <= j.ncomp)
		return 1;
	group = 0;
	return ++row < j.rows && (uint32_t)row * j.high < unit_end;
}

/* The next scan for this unit, at the place where it goes on: 0 = there is none, -1 = it cannot be read. */
ALSO(JPEG) static int advance(void)
{
	const struct comp *c;
	do {
		if (++turn >= j.nscan) {
			turn = 0;
			if (!next_line())
				return 0;
			if (group && remembers(&j.comp[group - 1])) {
				memset(heap, 0, KNOWN);
				here = -1;
			}
		}
		c = &j.comp[group ? group - 1 : 0];
	} while (j.scan[turn].group != group || (group && row * c->v + line >= c->high));
	cur = &j.scan[turn];
	cols = group ? c->wide : (j.w + 8 * j.hmax - 1) / (8 * j.hmax);
	col = 0;
	if (here == turn)
		return 1;
	here = turn;
	known = cur->ss && remembers(c) ? (uint32_t *)(void *)heap : 0;
	heap_n = STAY ? heap_n : group && j.progressive && remembers(c) ? KNOWN : 0;
	memset(loaded, 0, sizeof(loaded));
	if (!load_tables()) {
		if (STAY)
			drop_tables(); /* the others go, then */
		if (!STAY || !load_tables())
			return -1;
	}
	seek(cur->at[2].at);
	memcpy(last_dc, cur->at[2].dc, sizeof(last_dc));
	eobrun = cur->ss ? (uint16_t)last_dc[0] : 0;
	return 1;
}

ALSO(JPEG) static void row_end(void)
{
	struct place *p = j.scan[turn].at;
	p[2].at = tell();
	memcpy(p[2].dc, last_dc, sizeof(last_dc));
	if (cur->ss)
		p[2].dc[0] = (int16_t)eobrun;
	if ((uint32_t)row + 1 == unit_end / j.high && (!group || line + 1 == j.comp[group - 1].v)) {
		p[2].row = (uint16_t)(row + 1);
		p[1] = p[2];
		if (PLACES)
			j.seen[unit + 1] = p[2];
	}
}

ALSO(JPEG) static void restart(void)
{
	for (int i = 0; !marker && i < 200; i++) { /* the rest of this part is of no use */
		bit = (uint32_t)in_n * 8;
		fill();
	}
	dry = 1;
	if ((marker & 0xf8) != 0xd0)
		return;
	in_n = bit = was_ff = marker = dry = 0;
	eobrun = 0;
	memset(last_dc, 0, sizeof(last_dc));
	fill();
}

/* Reads on for a while: 1 = the unit is complete, 0 = not yet, -1 = it cannot be read. */
PART(JPEG) static int jpeg_work(uint32_t t0)
{
	HERE(JPEG);
	if (lost && (unit >= 0 || fresh || again)) /* what is skipped before the first unit needs nothing that could be lost */
		begin_unit();
	do {
		if (col >= cols) {
			if (cols)
				row_end();
			int r = advance();
			if (r <= 0)
				return r ? r : 1;
			continue;
		}
		int v = group ? j.comp[group - 1].v : 1, n = (row * v + line) * cols + col;
		if (cur->dri && n && !(n % cur->dri))
			restart();
		if (dry && (!cur->dri || (marker && (marker & 0xf8) != 0xd0))) { /* nothing is known up to the end: it stays black */
			col = cols;
			continue;
		}
		for (int i = 0; i < cur->n; i++) {
			const struct comp *c = &j.comp[cur->which[i] & 3];
			if (group)
				one_block(i, col, row * v + line);
			else
				for (int k = 0; k < c->h * c->v; k++)
					one_block(i, col * c->h + k % c->h, row * c->v + k / c->h);
		}
		col++;
	} while (cycles() - t0 < SLICE);
	return 0;
}
