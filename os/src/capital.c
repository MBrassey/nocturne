/* The capital of every letter of Unicode, and the letters of the old code page 437: what lib/fatfs/ffunicode.c says, in much less
 * memory. host/capital_test.c compares the two for every code, and "capital_test table" makes these tables. */
#include <stdint.h>
#include "ff.h"

/* Blocks of small letters, in order. The first byte of each says how many codes lie between the last block and this one (15: the next
 * two bytes say it), how many letters it has besides the first (3: the next byte says it) and what is to be added: 8 (1), the next
 * byte (2), the next two (3), nothing or -1 (0: large and small ones take turns). */
static const uint8_t blocks[] = {
	14, 22, 224, 30, 6, 224, 2, 121, 12, 23, 40, 28, 7, 28, 22, 24, 19, 195, 0, 20, 16, 32, 64, 34, 97, 32, 3, 163, 0, 51, 130, 0, 24,
	16, 48, 16, 36, 16, 32, 18, 56, 98, 254, 34, 254, 34, 254, 12, 7, 2, 177, 12, 8, 50, 254, 0, 44, 19, 44, 8, 99, 43, 42, 0, 19, 40,
	42, 32, 60, 4, 51, 46, 255, 3, 50, 255, 23, 51, 255, 19, 54, 255, 19, 53, 255, 67, 51, 255, 35, 49, 255, 67, 47, 255, 3, 45, 255,
	19, 247, 41, 51, 45, 255, 35, 43, 255, 35, 42, 255, 115, 231, 41, 35, 38, 255, 35, 38, 255, 67, 38, 255, 2, 187, 7, 39, 255, 2,
	185, 83, 37, 255, 251, 232, 0, 130, 0, 242, 46, 0, 218, 10, 219, 30, 16, 224, 2, 225, 14, 8, 224, 2, 192, 6, 193, 156, 11, 34, 7,
	64, 16, 254, 52, 0, 31, 224, 14, 15, 176, 12, 16, 140, 26, 28, 6, 2, 241, 12, 33, 254, 77, 0, 37, 208, 243, 246, 23, 230, 14, 252,
	130, 0, 74, 172, 44, 109, 7, 141, 5, 173, 7, 141, 7, 141, 5, 177, 17, 17, 17, 141, 7, 134, 74, 14, 3, 86, 6, 100, 7, 128, 0, 6,
	112, 6, 126, 45, 7, 141, 7, 141, 7, 133, 18, 9, 242, 24, 0, 247, 53, 229, 50, 7, 210, 9, 242, 90, 1, 228, 254, 33, 0, 15, 240, 48,
	254, 75, 3, 25, 230, 254, 70, 7, 46, 208, 16, 88, 128, 156, 49, 255, 28, 0, 37, 160, 227,
};
static const uint16_t parts[] = { 0x587, 183, 0x293, 131, 0xe0, 0 }; /* from this code on they begin here */

DWORD ff_wtoupper(DWORD c)
{
	const uint16_t *part = parts;
	const uint8_t *p;
	uint32_t at, n, kind;
	int32_t more;

	if (c < 0xe0)
		return c - ((c - 'a' < 26) << 5);
	if (c - 0xff41 < 26) /* as wide as Chinese ones */
		return c - 32;
	if (c >= 0x2d26)
		return c;
	while (c < *part)
		part += 2;
	at = part[0];
	p = blocks + part[1];
	do {
		kind = *p++;
		n = kind >> 4;
		if (n == 15) {
			n = p[0] | p[1] << 8;
			p += 2;
		}
		at += n;
		n = kind >> 2 & 3;
		if (n == 3)
			n = *p++;
		kind &= 3;
		more = 8;
		if (!kind) {
			more = -((c - at) & 1);
			n = 2 * n + 1;
		} else if (kind == 2) {
			more = (int8_t)*p++;
		} else if (kind == 3) {
			more = (int16_t)(p[0] | p[1] << 8);
			p += 2;
		}
		if (c < at)
			return c;
		at += n + 1;
	} while (c >= at);
	return c + more;
}

/* The upper half of the code page: the low bytes, and which high byte they have, in runs: how many besides the first, and which one. */
static const uint8_t low[128] = {
	199, 252, 233, 226, 228, 224, 229, 231, 234, 235, 232, 239, 238, 236, 196, 197, 201, 230, 198, 244, 246, 242, 251, 249, 255, 214,
	220, 162, 163, 165, 167, 146, 225, 237, 243, 250, 241, 209, 170, 186, 191, 16, 172, 189, 188, 161, 171, 187, 145, 146, 147, 2, 36,
	97, 98, 86, 85, 99, 81, 87, 93, 92, 91, 16, 20, 52, 44, 28, 0, 60, 94, 95, 90, 84, 105, 102, 96, 80, 108, 103, 104, 100, 101, 89,
	88, 82, 83, 107, 106, 24, 12, 136, 132, 140, 144, 128, 177, 223, 147, 192, 163, 195, 181, 196, 166, 152, 169, 180, 30, 198, 181,
	41, 97, 177, 101, 100, 32, 33, 247, 72, 176, 25, 183, 26, 127, 178, 160, 160,
}, runs[] = {
	232, 1, 2, 64, 3, 40, 252, 124, 5, 0, 29, 0, 37, 6, 13, 14, 0, 14, 11, 0, 6, 0, 6, 0, 6, 1, 0, 4, 0,
}, high[] = { 0x0, 0x20, 0x1, 0x23, 0x25, 0x3, 0x22 };

static WCHAR page_437(DWORD c, int back)
{
	const uint8_t *run = runs;
	uint32_t at = 0x80, end, above;
	do {
		end = at + (*run >> 3) + 1;
		above = high[*run++ & 7];
		if (back && above != c >> 8)
			at = end;
		for (; at < end; at++) {
			if (back && low[at - 0x80] == (uint8_t)c)
				return at;
			if (!back && at == c)
				return above << 8 | low[at - 0x80];
		}
	} while (at < 0x100);
	return 0;
}
WCHAR ff_oem2uni(WCHAR c, WORD page) { return (void)page, c < 0x80 ? c : page_437(c, 0); }
WCHAR ff_uni2oem(DWORD c, WORD page) { return (void)page, c < 0x80 ? c : page_437(c, 1); }
