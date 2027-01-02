/* What a PNG file says before its packed data: which kind of picture it is, where its colours are, and which of its rows are needed. Shared by those who
 * show pictures (photo_room.h, coverpng.c). They define before: png, a struct png_file (png.h), and WITH_PNG, with which each function begins that needs
 * it; get() and failed; and where the code goes: HEAD_PART, HEAD_CONST. */

/* What one sees of a colour (red, green, blue, and how much it covers) on that ground */
static ALWAYS uint32_t on_ground(uint32_t v, uint32_t ground)
{
	uint32_t c = v >> 24, o = 255 - c, rb = (v & 0xff00ff) * c + (ground & 0xff00ff) * o + 0x800080, g = (v >> 8 & 255) * c + (ground >> 8 & 255) * o + 128;
	return !o ? v : ((rb + (rb >> 8 & 0xff00ff)) >> 8 & 0xff00ff) | ((g + (g >> 8)) & 0xff00) | 0xff000000;
}

/* Its pixels are numbers that stand for colours, or for greys: 1 KB is needed for these (png.colour) */
static ALWAYS int png_numbers(void) { WITH_PNG return png.colours == 3 || !png.colours; }

/* b: what its first piece has. 0 = that cannot be */
HEAD_PART static int png_kind(const uint8_t *b)
{
	WITH_PNG
	static const uint8_t depths[7] HEAD_CONST = { 31, 0, 24, 15, 24, 0, 24 }; /* those that there are of each kind: 1, 2, 4, 8 and 16 bits */
	static const uint8_t values[7] HEAD_CONST = { 1, 0, 3, 1, 2, 0, 4 };
	uint32_t depth = b[8], kind = b[9];
	png.wide = be32(b);
	png.high = be32(b + 4);
	if (!png.wide || !png.high || kind > 6 || !(depths[kind] & depth) || (depth & (depth - 1)) || b[10] || b[11] || b[12] > 1)
		return 0;
	png.half = depth == 16;
	png.depth = (uint8_t)(png.half ? 8 : depth);
	png.colours = (uint8_t)kind;
	png.bits = (uint8_t)(depth * values[kind]);
	png.step = (uint8_t)(((png.bits >> png.half) + 7) / 8);
	png.passes = b[12];
	return 1;
}

/* One piece of the file further, from the first one on; `size` is that of the file. Most are passed over. 1 = this one has packed data, and png.data is where
 * it begins; 0 = there is more to come, or a read has failed; -1 = the file is damaged, -2 = only Apple's own programs can read it */
HEAD_PART static int png_piece(uint32_t size)
{
	WITH_PNG
	uint8_t b[21];
	uint32_t at = png.data ? png.data : 8;
	memset(b, 0, sizeof(b));
	get(at, b, sizeof(b));
	uint32_t n = be32(b), what = le32(b + 4);
	if (failed)
		return 0;
	if (!png.data && what != TEXT4('I', 'H', 'D', 'R'))
		return what == TEXT4('C', 'g', 'B', 'I') ? -2 : -1;
	if (!png.data && !png_kind(b + 8))
		return -1;
	if (what == TEXT4('I', 'D', 'A', 'T'))
		return 1;
	if (what == TEXT4('P', 'L', 'T', 'E')) {
		png.code = at + 8;
		png.colors = (uint16_t)(n / 3 < 256 ? n / 3 : 256);
	} else if (what == TEXT4('t', 'R', 'N', 'S')) {
		png.clear = at + 8;
		png.clears = (uint16_t)(n < 256 ? n : 256);
	}
	if (++png.pieces > 250 || size < 32 || n > size - 32 || at > size - 32 - n) /* beyond the end of the file, or it does not end */
		return -1;
	png.data = at + 12 + n;
	return 0;
}

/* A picture that comes in seven passes has every second row in the last one, and these are enough: all before that is only unpacked. (If it is only one
 * pixel high another one is the last that has any.) Returns how many bytes there are to unpack. */
HEAD_PART static uint32_t png_measure(void)
{
	WITH_PNG
	static const uint8_t passes[7][4] HEAD_CONST = { { 7, 3, 7, 3 }, { 3, 3, 7, 3 }, { 3, 2, 3, 3 }, { 1, 2, 3, 2 }, { 1, 1, 1, 2 }, { 0, 1, 1, 1 },
		{ 0, 0, 0, 1 } }; /* the columns of each: those of the picture and so many more, divided by that power of 2; and its rows */
	uint32_t all = 0;
	png.skip = png.y = 0;
	png.across = png.wide;
	png.rows = png.high;
	for (const uint8_t *p = passes[0], *end = p + sizeof(passes); png.passes && p < end; p += 4) {
		uint32_t w = (png.wide + p[0]) >> p[1], h = (png.high + p[2]) >> p[3];
		if (w && h) {
			png.skip += all;
			all = ((w * png.bits + 7) / 8 + 1) * h;
			png.across = w;
			png.rows = h;
		}
	}
	png.raw = (png.across * png.bits + 7) / 8;
	return png.skip + (png.raw + 1) * png.rows;
}

/* The colours that the numbers of its pixels stand for, on that ground; or the one that covers nothing */
HEAD_PART static void png_colours(uint32_t ground)
{
	WITH_PNG
	uint8_t b[256];
	uint32_t *c = png.colour, most = (1u << png.depth) - 1;
	if (c) {
		memset(c, 0, 1024);
		if (png.colours)
			get(png.code, (uint8_t *)c + 256, png.colors * 3u);
	}
	memset(b, 255, sizeof(b));
	if (png.clears)
		get(png.clear, b, png.clears);
	png.key = ~0u;
	if (!c) {
		if (png.clears >= 6)
			png.key = b[!png.half] | (uint32_t)b[2 + !png.half] << 8 | (uint32_t)b[4 + !png.half] << 16;
		return;
	}
	const uint8_t *p = (uint8_t *)c + 256; /* three bytes of the file for each, and four of memory: the first is read before it is written over */
	for (uint32_t i = 0; i < 256; i++, p += 3) {
		uint32_t v = (i * 255 / most & 255) * 0x010101, cover = png.clears < 2 || i != (b[!png.half] & most) ? 255 : 0;
		if (png.colours) {
			v = p[0] | p[1] << 8 | (uint32_t)p[2] << 16;
			cover = b[i];
		}
		c[i] = on_ground(v | cover << 24, ground);
	}
}

/* Its rows begin: the memory for them has been found. */
HEAD_PART static void png_rows(void)
{
	WITH_PNG
	png.down = png.rows;
	png.x = NEW;
	memset(png.row - 4, 0, (png.raw >> png.half) + 8);
	png_begin(&png);
}
