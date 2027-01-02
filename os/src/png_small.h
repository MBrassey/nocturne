/* From the rows of a PNG to those of a smaller picture: for those who make covers, of songs (coverpng.c) and of books (bookcover_png.h). They include before:
 * png_head.h and png_data.h, which knows row_ends() from here; rgb_small.h, and lay_out(). And they define MOST, so many bytes may be unpacked for a picture;
 * ROW_ROOM, so many there are for a row of it; and GROUND, the color behind what can be seen through. */

static uint32_t some, each;       /* of a big one every few rows are enough: one of so many; and one stands for so many of the picture */

/* What of the row is seen */
SMALL_PART static void show(void)
{
	uint32_t x = ((uint32_t)org_x << 16) / scale, to = ((uint32_t)(org_x + ACROSS) << 16) / scale + 1, of[64], n;
	to = to < wide ? to : wide;
	if (png.depth == 8 && !(png.colours & 5) && !png.clears) { /* as it is in the file */
		dots(x, to - x, png.row + x * png.step, png.step, 0, png.colours / 2);
		return;
	}
	for (; x < to; x += n) {
		for (n = 0; n < 64 && x + n < to; n++)
			of[n] = on_ground(pixel(x + n), GROUND);
		dots(x, n, (const uint8_t *)of, 4, 0, 1);
	}
}

/* 1 = the picture is complete */
SMALL_PART static int row_ends(void)
{
	if (png.y % some)
		return 0;
	uint32_t n = png.down > some ? some * each : high - y;
	if ((int)((y + n) * scale >> 16) >= org_y)
		show();
	return row_done(n);
}

/* All is known that comes before the packed data. Which rows are needed? 0 = this cannot be shown */
SMALL_PART static int png_known(void)
{
	wide = png.wide;
	high = png.high;
	if (wide > 32767 || high > 65535 || MOST / high < (wide * png.bits + 7) / 8 + 1 || !lay_out())
		return 0;
	png_measure();
	each = 1u + png.passes;
	some = 65536 / 8 / scale / each;
	some += !some;
	if (png.rows != high / each) /* one pixel high, and in passes: the last one has nothing */
		return 0;
	return (png.raw >> png.half) + 8 <= ROW_ROOM;
}
