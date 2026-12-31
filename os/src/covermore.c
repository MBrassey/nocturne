/* Covers: the picture is a BMP. Makes the cover of it. See coverart.h. */
#include "coverrows.h"

static uint32_t data, stride, bytes;

static int bmp_begin(const uint8_t *b)
{
	uint32_t how = le32(b + 30), bits = le32(b + 28) & 0xffff;
	int down = (int32_t)le32(b + 22) < 0;
	wide = le32(b + 18);
	high = down ? -le32(b + 22) : le32(b + 22);
	data = le32(b + 10);
	bytes = bits / 8;
	stride = (wide * bytes + 3) & ~3u;
	turned = down ? 0 : 2; /* the last row comes first */
	return le32(b + 14) >= 40 && (bits == 24 || bits == 32) && (!how || (how == 3 && le32(b + 54) == 0xff0000)) && lay_out();
}

/* One row of it: 1 = that was the last that is needed, -1 = there is no more */
static int bmp_row_in(void)
{
	uint32_t x = ((uint32_t)org_x << 16) / scale, end = ((uint32_t)(org_x + now.w) << 16) / scale + 1, n = 65536 / 8 / scale;
	uint32_t at = data + y * stride + x * bytes;
	end = end < wide ? end : wide;
	while (x < end && (int)((y + 1) * scale >> 16) >= org_y) {
		uint32_t k = sizeof(in) / 4 < end - x ? sizeof(in) / 4 : end - x;
		if (get(at, in, k * bytes) < k * bytes)
			return -1;
		dots(x, k, in, (int)bytes, 2, -1);
		at += k * bytes;
		x += k;
	}
	return row_done(n ? n : 1); /* of a big one every few rows are enough */
}

static int work(int top)
{
	int r = begun();
	(void)top;
	if (r < 0)
		return FIND;
	if (r) {
		uint8_t b[64];
		memset(b, 0, sizeof(b));
		get(0, b, sizeof(b));
		r = bmp_begin(b) ? 0 : -1;
	} else if (y < high) {
		r = bmp_row_in();
	} else {
		r = -1;
	}
	return failed || r < 0 ? over(-1) : r ? over(1) : GO;
}

COVER_HEAD(cover_more) = { COVER_MAGIC, work };
