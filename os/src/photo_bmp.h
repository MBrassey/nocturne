/* Photos: what is not JPEG: which kind of file it is, and the rows of BMP, as the file has them: the last one mostly comes first, which
 * exif_o says then. */

/* An image in a GIF: a few kilobytes can stand for more pixels than that, and these would take a minute or longer. */
static ALWAYS uint32_t too_many(uint32_t wide, uint32_t high) { return wide * high >> 26; }

PART(MORE) static void other_kind(void)
{
	HERE(MORE);
	uint8_t b[72];
	uint32_t w = 0, h = 0;
	memset(b, 0, sizeof(b));
	int got = get(0, b, 72) > 9;
	memset(&j, 0, sizeof(j));
	kind = MORE;
	if (le32(b) == TEXT4(0x89, 'P', 'N', 'G') && le32(b + 4) == TEXT4('\r', '\n', 26, '\n')) {
		kind = PNG;
		stage = CHUNKS;
		return;
	} else if (le32(b) == TEXT4('G', 'I', 'F', '8')) {
		w = le32(b + 6) & 0xffff;
		h = le32(b + 8) & 0xffff;
		other.is_gif = 1;
		other.data = 13;
		if (b[10] & 128) {
			other.table = 13;
			other.colors = (uint16_t)(2 << (b[10] & 7));
			other.data += other.colors * 3u;
		}
	} else if (b[0] == 'B' && b[1] == 'M') {
		static const uint32_t usual[2][3] CONST(MORE) = { { 0xff0000, 0xff00, 0xff }, { 0x7c00, 0x3e0, 0x1f } };
		uint32_t size = le32(b + 14), how = size < 40 ? 0 : le32(b + 30);
		other.data = le32(b + 10);
		other.table = (uint16_t)(14 + size);
		other.entry = size < 40 ? 3 : 4;
		w = size < 40 ? le32(b + 18) & 0xffff : le32(b + 18);
		h = size < 40 ? le32(b + 18) >> 16 : le32(b + 22);
		other.bits = size < 40 ? b[24] : b[28];
		if ((int32_t)h < 0)
			h = -h;
		else
			exif_o = 2; /* the last row comes first */
		memcpy(other.mask, how == 3 ? (const void *)(b + 54) : usual[other.bits == 16], 12);
		other.rle = how == 1 || how == 2;
		if ((how > 3 && how != 6) || (other.bits != 24 && (other.bits > 32 || __builtin_popcount(other.bits) != 1)))
			w = 0;
	}
	full_w = (uint16_t)w;
	full_h = (uint16_t)h;
	if (!w || !h || w > 65535 || h > 65535)
		fail(got ? UNKNOWN : DAMAGED);
	else if (other.is_gif && too_many(w, h))
		fail(LARGE);
	else
		stage = READY;
}


#define UNIT j.scan[0].at /* as with JPEG: where this unit begins, the next one, and where reading goes on. dc[0]: the column */

static uint32_t in_from; /* the place in the file of what is in `in`, */
#define NOWHERE (~0u >> 1) /* if there is anything */

/* Four bytes of the file */
ALSO(MORE) static uint32_t four(uint32_t at)
{
	if (at - in_from > 508) {
		memset(in, 0, sizeof(in));
		get(at, in, 512);
		in_from = failed ? NOWHERE : at;
		return le32(in);
	}
	return le32(in + (at - in_from));
}

/* So many pixels of one colour go into the rows. v: as in the file; x, y: in the file, too */
ALSO(MORE) static void dots(uint32_t v, uint32_t x, uint32_t n, uint32_t y, uint32_t high)
{
	static const int16_t mix[3][3] CONST(MORE) = { { 77, 150, 29 }, { -43, -85, 128 }, { 128, -107, -21 } };
	uint32_t sx = ((uint32_t)now.tw << 16) / full_w + 1, sy = ((uint32_t)now.th << 16) / full_h + 1;
	int xs[2] = { (int)(x * sx >> 8) - org_x * 256, (int)((x + n) * sx >> 8) - org_x * 256 };
	int ys[2] = { (int)(y * sy >> 8) - (org_y + unit * 8) * 256, (int)((y + high) * sy >> 8) - (org_y + unit * 8) * 256 };
	int c[3];
	SPENT(400);
	if (other.bits <= 8)
		v = le32(heap + v * other.entry);
	for (int k = 0; k < 3; k++) {
		uint32_t m = other.mask[k], up = m ? (uint32_t)__builtin_clz(m) : 0, low = m ? (uint32_t)__builtin_ctz(m) : 0;
		c[k] = (int)((v & m) << up >> 24);
		c[k] |= c[k] >> ((32 - up - low) & 31); /* 5 bits: 31 becomes 255 */
	}
	for (int k = 0; k < 3; k++) {
		int16_t px = (int16_t)((mix[k][0] * c[0] + mix[k][1] * c[1] + mix[k][2] * c[2]) >> 5);
		add(k, xs, 1, ys, 1, &px);
	}
}

/* A piece of a file with runs of equal pixels: 0 = the picture ends */
ALSO(MORE) static int runs(struct place *p)
{
	uint32_t w = four(p->at), n = w & 255, c = w >> 8 & 255, x = (uint16_t)p->dc[0], y = p->row;
	int half = other.bits == 4;
	p->at += 2;
	if (n) {
		if (!half || c >> 4 == (c & 15))
			dots(half ? c & 15 : c, x, n, y, 1);
		else
			for (uint32_t i = 0; i < n; i++)
				dots(i & 1 ? c & 15 : c >> 4, x + i, 1, y, 1);
		x += n;
	} else if (c == 0) {
		x = 0;
		y++;
	} else if (c == 1) {
		return 0;
	} else if (c == 2) {
		x += w >> 16 & 255;
		y += w >> 24;
		p->at += 2;
	} else {
		for (uint32_t i = 0; i < c; i++) {
			uint32_t v = four(p->at + (i >> half)) & 255;
			dots(half ? i & 1 ? v & 15 : v >> 4 : v, x + i, 1, y, 1);
		}
		x += c;
		p->at += (((c + (uint32_t)half) >> half) + 1) & ~1u;
	}
	p->dc[0] = (int16_t)(x > 65535 ? 65535 : x);
	p->row = (uint16_t)(y > 65535 ? 65535 : y);
	return p->at < f_size(&file);
}

/* As jpeg_work() */
ALSO(MORE) static int bmp_work(uint32_t t0)
{
	struct place *p = &UNIT[2];
	uint32_t sx = ((uint32_t)now.tw << 16) / full_w + 1, sy = ((uint32_t)now.th << 16) / full_h + 1, end = (uint32_t)(org_y + unit * 8 + 8) << 16;
	uint32_t right = sx < 16384 ? 16384 / sx : 1, down = sy < 16384 ? 16384 / sy : 1; /* of a big one some pixels are enough */
	uint32_t line = (full_w * other.bits + 31) >> 5 << 2;
	if (lost) {
		if (unit < 0) {
			get(other.table, heap, other.bits <= 8 ? 1024 : 0);
			memset(UNIT, 0, 3 * sizeof(*p));
			UNIT[0].at = other.data;
			in_from = NOWHERE;
		}
		if (fresh && unit >= 0)
			UNIT[0] = UNIT[1];
		acc_clear(0, 0, 128);
		UNIT[1] = UNIT[2] = UNIT[0];
		if (!other.rle && unit >= 0)
			p->row = (uint16_t)((end - (8 << 16)) / sy / down * down);
		fresh = 0;
	}
	while (p->row < full_h && p->row * sy < end) {
		if (other.rle) {
			if (!runs(p))
				p->row = 65535;
			if (p->row <= end / sy && p->dc[0] == 0)
				UNIT[1] = *p;
		} else {
			uint32_t x = ((uint32_t)org_x << 16) / sx, stop = ((uint32_t)(org_x + now.w) << 16) / sx + 1;
			for (x -= x % right; x < stop && x < full_w && unit >= 0; x += right) {
				uint32_t b = x * other.bits, v = four(other.data + p->row * line + (b >> 3));
				if (other.bits <= 8)
					v = (v & 255) >> (8 - other.bits - (b & 7)) & ((1u << other.bits) - 1);
				dots(v, x, right, p->row, down);
			}
			p->row = (uint16_t)(p->row + down > 65535 ? 65535 : p->row + down);
		}
		if (cycles() - t0 > SLICE)
			return 0;
	}
	return 1;
}
