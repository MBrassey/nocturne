/* Host test: for every code capital.c says what the tables that come with FatFs say. "capital_test table" makes the tables of capital.c. */
#include <stdio.h>
#include "ff.h"
#define ff_wtoupper published_upper
#define ff_oem2uni published_uni
#define ff_uni2oem published_oem
#include "ffunicode.c"
#undef ff_wtoupper
#undef ff_oem2uni
#undef ff_uni2oem

static int put;
static void byte(int b) { printf(put++ % 24 ? " %d," : "\n\t%d,", b & 255); }

static int by(DWORD c) { return (int)published_upper(c) - (int)c; }

static void table(void)
{
	DWORD at = 0xe0; /* so far reaches the block before */
	int bytes[128], high[8], highs = 0, runs = 0;

	printf("blocks:");
	for (DWORD c = 0xe0; c < 0x2d26; c++) {
		int more = by(c), pairs = more == -1, step = pairs + 1, n = 1;
		if (!more)
			continue;
		while (by(c + n * step) == more && (!pairs || !by(c + n * step - 1)))
			n++;
		if (c == 0x37b || c == 0x1d7d) /* Greek, and all that is far from it */
			printf(" /* 0x%x, %d */", at, put);
		int gap = (int)(c - pairs - at), kind = pairs ? 0 : more == 8 ? 1 : more >= -128 && more < 128 ? 2 : 3;
		byte((gap < 15 ? gap : 15) << 4 | (n < 4 ? n - 1 : 3) << 2 | kind);
		if (gap >= 15)
			byte(gap), byte(gap >> 8);
		if (n >= 4)
			byte(n - 1);
		if (kind >= 2)
			byte(more);
		if (kind == 3)
			byte(more >> 8);
		at = c - pairs + n * step;
		c = at - 1;
	}
	printf("\nlow:");
	put = 0;
	for (int i = 0; i < 128; i++) {
		int c = published_uni((WCHAR)(i + 0x80), FF_CODE_PAGE), h = 0;
		byte(c);
		while (h < highs && high[h] != c >> 8)
			h++;
		high[h] = c >> 8;
		highs += h == highs;
		if (runs && (bytes[runs - 1] & 7) == h && bytes[runs - 1] >> 3 < 31)
			bytes[runs - 1] += 8;
		else
			bytes[runs++] = h;
	}
	printf("\nruns:");
	put = 0;
	for (int i = 0; i < runs; i++)
		byte(bytes[i]);
	printf("\nhigh:");
	for (int i = 0; i < highs; i++)
		printf(" 0x%x,", high[i]);
	printf("\n");
}

int main(int argc, char **argv)
{
	static const DWORD far[] = { 0x10000, 0x10428, 0xd801dc28, 0xd83dde00, 0xffffffff };
	int wrong = 0;
	(void)argv;
	if (argc > 1) {
		table();
		return 0;
	}
	for (DWORD c = 0; c < 0x20000; c++) {
		wrong += ff_wtoupper(c) != published_upper(c);
		wrong += ff_uni2oem(c, FF_CODE_PAGE) != published_oem(c, FF_CODE_PAGE);
		if (c < 0x10000)
			wrong += ff_oem2uni((WCHAR)c, FF_CODE_PAGE) != published_uni((WCHAR)c, FF_CODE_PAGE);
	}
	for (int i = 0; i < 5; i++)
		wrong += ff_wtoupper(far[i]) != published_upper(far[i]) || ff_uni2oem(far[i], FF_CODE_PAGE) != published_oem(far[i], FF_CODE_PAGE);
	printf(wrong ? "FAIL capital letters: %d codes are not what FatFs says\n" : "capital letters: ok, every code is what FatFs says\n", wrong);
	return !!wrong;
}
