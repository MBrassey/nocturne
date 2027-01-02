/* Photos: GIF, also moving.
 *
 * It is drawn on the display while it is read, row by row, each the exact average of those in the file. There is no copy of
 * it: the codes need all the memory. So when the system has drawn something over it, it starts again. To make that rare it
 * leaves the title line and the last rows free. */

struct moving {
	uint32_t at, stop;         /* in the file: the next byte; how much of this piece of it is left */
	uint32_t bits;             /* read, but not used yet, */
	int nbits;                 /* so many */
	uint32_t due;              /* when the next image may come */
	uint16_t x, y, w, h;       /* of this image, as the file has them */
	uint16_t col, row, images;
	uint16_t clear, next, prev;/* codes: the first special one, the first free one, the last one */
	uint8_t size, first_size;  /* bits of a code: now, and to begin with */
	uint8_t open;              /* in the middle of an image */
	uint8_t laced, pass;       /* its rows come in four passes */
	uint16_t wait;             /* hundredths of a second it stays */
	uint8_t clear_to;          /* what happens then: 2 = it goes */
	uint8_t flat;              /* there is nothing behind it but black */
	int16_t glass;             /* this colour is transparent */
	uint16_t pre[4096];        /* see before() */
	uint8_t suf[2048];
	uint8_t rgb[768];
};
#define gif (*(struct moving *)(void *)mem.whole)
_Static_assert(sizeof(struct moving) <= sizeof(mem), "no room for GIF");
/* In the strip while a row is made: the row of the file, scaled; the row of the display; and as it is sent. Red, green, blue,
 * and how much of the pixel is known. The pixels that a code stands for. And what the edges look like, for the light around it (photo_view.h) */
struct sums { uint16_t from[ACROSS][4]; uint32_t to[ACROSS][4]; uint16_t line[ACROSS]; uint8_t run[256]; uint16_t rim[64][4]; };
#define SUMS ((struct sums *)(void *)strip)
_Static_assert(sizeof(struct sums) <= sizeof(strip), "no room for a row of a GIF");

ALSO(MORE) static int byte(void) { return (int)(four(gif.at++) & 255); }

ALSO(MORE) static void rim(int field, const int *c)
{
	uint16_t *to = SUMS->rim[field];
	for (int k = 0; k < 3; k++)
		to[k] = (uint16_t)(to[k] + (c[k] >> 3));
	to[3]++;
}

/* Sends a row of the view: the parts of it that are known. */
ALSO(MORE) static void send(int row)
{
	int back = spot[1] < 0;
	for (int a = 0, b; a < view.w; a = b + 1) {
		for (b = a; b < view.w; b++) {
			uint32_t *s = SUMS->to[b], all = gif.flat ? 65536 : s[3];
			int c[3];
			if (all < 32768)
				break;
			for (int k = 0; k < 3; k++)
				c[k] = (int)(s[k] * 8 / all);
			SUMS->line[back ? ACROSS - 1 - b : b] = color(c[0], c[1], c[2], place(b, row));
			if (row < 4 || row >= view.h - 4)
				rim(row < 4 ? b * 16 / view.w : 47 - b * 16 / view.w, c);
			if (b < 4 || b >= view.w - 4)
				rim(b < 4 ? 63 - row * 16 / view.h : 16 + row * 16 / view.h, c);
		}
		if (a == b)
			continue;
		set_area(a, row, b, row + 1);
		lcd_blit(area.x0, area.y0, area.x1 - area.x0, area.y1 - area.y0, SUMS->line + (back ? ACROSS - b : a));
	}
	memset(SUMS->to, 0, sizeof(SUMS->to));
}

/* A row of the file is complete. */
ALSO(MORE) static void gif_row(void)
{
	uint32_t sy = ((uint32_t)view.th << 16) / full_h + 1, y = gif.y + gif.row;
	int a = (int)(y * sy >> 8) - view.y * 256, end = (int)((y + 1) * sy >> 8) - view.y * 256, last = gif.row + 1 == gif.h;
	for (int b; a < end; a = b) {
		b = (a | 255) + 1;
		b = b < end ? b : end;
		int r = a >> 8, high = b - a, middle = r * 256 + 128;
		if (r < 0 || r >= view.h || (gif.laced && (middle < a || middle >= b)))
			continue;
		const uint16_t *from = SUMS->from[0];
		for (uint32_t *to = SUMS->to[0], *stop = to + view.w * 4; to < stop;)
			*to++ += *from++ * (uint32_t)(gif.laced ? 256 : high);
		if (gif.laced || last || !(b & 255))
			send(r);
	}
	memset(SUMS->from, 0, sizeof(SUMS->from));
	gif.col = 0;
	gif.row = (uint16_t)(gif.row + (!gif.laced ? 1 : gif.pass ? 16 >> gif.pass : 8));
	while (gif.laced && gif.row >= gif.h && gif.pass < 3)
		gif.row = (uint16_t)(8 >> ++gif.pass);
}

ALSO(MORE) static void gif_pixels(const uint8_t *p, int n)
{
	uint32_t sx = ((uint32_t)view.tw << 16) / full_w + 1;
	SPENT(70 * n);
	while (n-- && gif.row < gif.h) {
		uint32_t x = gif.x + gif.col;
		const uint8_t *c = &gif.rgb[*p * 3];
		if (*p++ != gif.glass)
			for (int a = (int)(x * sx >> 8) - view.x * 256, b, end = (int)((x + 1) * sx >> 8) - view.x * 256; a < end; a = b) {
				b = (a | 255) + 1;
				b = b < end ? b : end;
				if (a < 0 || a >= view.w * 256)
					continue;
				uint16_t *s = SUMS->from[a >> 8], wide = (uint16_t)(b - a);
				s[0] = (uint16_t)(s[0] + c[0] * wide);
				s[1] = (uint16_t)(s[1] + c[1] * wide);
				s[2] = (uint16_t)(s[2] + c[2] * wide);
				s[3] = (uint16_t)(s[3] + wide);
			}
		if (++gif.col == gif.w)
			gif_row();
	}
}

/* Each code stands for a row of pixels: that of an earlier code (pre) and one more (suf). They come out last one first. */
ALSO(MORE) static int before(int c) { return gif.pre[c] & 4095; }

ALSO(MORE) static int gif_code(void)
{
	while (gif.nbits < gif.size) {
		if (!gif.stop && !(gif.stop = (uint32_t)byte()))
			return 0;
		gif.stop--;
		gif.bits |= (uint32_t)byte() << gif.nbits;
		gif.nbits += 8;
	}
	int code = (int)(gif.bits & ((1u << gif.size) - 1)), c, n = 1, clear = gif.clear;
	gif.bits >>= gif.size;
	gif.nbits -= gif.size;
	if (code == clear) {
		gif.size = gif.first_size;
		gif.next = (uint16_t)(clear + 2);
		gif.prev = 4096;
		return 1;
	}
	if (code > gif.next || code == clear + 1 || (gif.prev == 4096 && code > clear))
		return 0;
	for (c = code < gif.next ? code : gif.prev; c >= clear; c = before(c))
		n++;
	n += code == gif.next;
	if (gif.prev < 4096 && gif.next < 4096) {
		uint8_t *s = &gif.suf[gif.next >> 1];
		gif.pre[gif.next] = (uint16_t)(gif.prev | (c & 15) << 12);
		*s = (uint8_t)(gif.next & 1 ? (*s & 15) | (c & 240) : (*s & 240) | c >> 4);
		if (++gif.next == 1 << gif.size && gif.size < 12)
			gif.size++;
	}
	gif.prev = (uint16_t)code;
	while (n) {
		int part = n < 256 ? n : 256;
		n -= part;
		c = code;
		for (int i = n; i--;)
			c = before(c);
		for (int i = part; i--; c = before(c))
			SUMS->run[i] = (uint8_t)(c < clear ? c : gif.pre[c] >> 12 | (gif.suf[c >> 1] >> (c & 1 ? 4 : 0) & 15) << 4);
		gif_pixels(SUMS->run, part);
	}
	return 1;
}

ALSO(MORE) static uint16_t two(void)
{
	int low = byte();
	return (uint16_t)(low | byte() << 8);
}

/* What comes between the images, up to the next one: 0 = there is nothing more */
ALSO(MORE) static int gif_block(void)
{
	int c = byte();
	if (c == 0x21) {
		if (byte() == 0xf9) {
			byte();
			c = byte();
			int wait = two(), glass = byte();
			gif.clear_to = (uint8_t)(c >> 2 & 7);
			gif.glass = (int16_t)(c & 1 ? glass : -1);
			gif.wait = (uint16_t)(wait < 2 ? 10 : wait); /* as browsers have it */
		}
		gif.open = 2;
		return 1;
	}
	if (c != 0x2c)
		return 0;
	get(gif.at, &gif.x, 8);
	gif.at += 8;
	c = byte();
	int own = c & 128 ? 2 << (c & 7) : 0;
	get(own ? gif.at : other.table, gif.rgb, (UINT)(own ? own : other.colors) * 3);
	gif.at += (uint32_t)own * 3;
	gif.laced = c & 64;
	c = byte();
	if (!gif.w || too_many(gif.w, gif.h) || c < 1 || c > 8)
		return 0;
	gif.first_size = gif.size = (uint8_t)(c + 1);
	gif.clear = (uint16_t)(1 << c);
	gif.next = (uint16_t)(gif.clear + 2);
	gif.prev = 4096;
	gif.stop = gif.bits = 0;
	gif.nbits = gif.pass = gif.col = gif.row = 0;
	gif.open = 1;
	gif.images += gif.images < 2;
	gif.due = clock_ms() + gif.wait * 10u;
	return 1;
}

/* Its first image is complete: the light around it. 1 = it is a new one */
ALSO(MORE) static int gif_light(void)
{
	if (lit)
		return 0;
	for (int i = 0; i < 128; i++) { /* a field without a pixel is like the one before it */
		const uint16_t *f = SUMS->rim[i & 63];
		for (int k = 0; k < 3; k++)
			glow[i & 63][k] = f[3] ? (uint8_t)(f[k] / f[3]) : glow[(i - 1) & 63][k];
	}
	return lit = 1;
}

/* As jpeg_work(), but it needs nobody to draw what it makes: 3 = not now; 4 = its light is known */
ALSO(MORE) static int gif_work(uint32_t t0)
{
	if (!shown)
		return 3;
	if (fresh || again) {
		memset(&gif, 0, offsetof(struct moving, pre));
		gif.at = other.data;
		gif.glass = -1;
		gif.flat = lost = 1;
		in_from = NOWHERE;
		fresh = again = 0;
	}
	if (lost) /* what is left of the row is enough to know its colours */
		memset(SUMS, 0, sizeof(*SUMS));
	lost = 0;
	do {
		if (gif.open == 1) {
			if (gif.row >= gif.h || !gif_code()) {
				gif.at += gif.stop;
				gif.open = 2;
				gif.flat = gif.clear_to == 2;
				if (!failed && gif_light())
					return 4;
			}
		} else if (gif.open) { /* pieces that are of no use, up to an empty one */
			int n = byte();
			gif.at += (uint32_t)n;
			gif.open = n ? 2 : 0;
			if (gif.at >= f_size(&file))
				gif.open = 0;
		} else if ((int32_t)(clock_ms() - gif.due) < 0) {
			return 3;
		} else if (!gif_block()) {
			again = gif.images > 1;
			tries = 0;
			if (gif.images == 1) /* it does not move */
				stage = DONE;
			return gif.images ? 0 : -1;
		}
	} while (cycles() - t0 < SLICE);
	return 0;
}

PART(MORE) static int more_work(uint32_t t0)
{
	HERE(MORE);
	if (!cut.by)
		return other.is_gif ? gif_work(t0) : bmp_work(t0);
	trim();
	return 0;
}
