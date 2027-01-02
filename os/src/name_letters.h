/* Letters that change the one before them, as they do on the keyboards of their languages: the tones of Vietnamese, the marks and the small
 * letters of Japanese, the letters that make a syllable of Korean. Part of nameapp.c. */

#define FORMS 0x309b /* the sign of a voiced Japanese letter: here for all that can become of one */
static int tone(uint32_t c) { return c - 1 < 5; } /* of Vietnamese: these numbers stand for them */
static int thai(uint32_t c) { return c - 0xe31 < 30 && 0x3fc003fd >> (c - 0xe31) & 1; } /* vowels and signs that need a letter before them */

/* The next form of a Japanese letter, with its marks or small, round and round; 0 = it has only one */
static uint32_t turned(uint32_t c)
{
	uint32_t other = c - 0x30a1 < 86 ? 0x60 : 0, i = c - other - 0x3041; /* they are in the order of their sounds, and small ones stand before large ones */
	if (i == 0x04 || i == 0x53) /* u, small u, vu */
		return other + (i == 0x04 ? 0x3094 : 0x3046);
	if (i - 0x22 < 3) /* tsu, small tsu, zu */
		return i > 0x22 ? c - 1 : c + 2;
	if (i - 0x2e < 15) /* ha, ba, pa */
		return (i - 0x2e) % 3 < 2 ? c + 1 : c - 2;
	if (i < 0x22 || i - 0x42 < 6)
		return i & 1 ? c - 1 : c + 1;
	if (i - 0x25 < 4 || i - 0x4d < 2)
		return i & 1 ? c + 1 : c - 1;
	return 0;
}

/* Letters with marks are in the table of glyphs.c, capitals only: which letter each is made of, from 1 = A on, and which one or two marks it has */
static uint32_t its_marks(uint32_t made) { return 1u << (made >> 6 & 31) | 1u << (made >> 11) | 1; } /* a bit for each; bit 0 is always there */

static uint32_t made_of(uint32_t c) /* 0 = it is not in there */
{
	const uint16_t *list = accented;
	for (int i = 0; i < RANGES; list += capitals[i++][1]) {
		uint32_t n = (c - capitals[i][0]) >> (i >= CLOSE);
		if (n < capitals[i][1])
			return list[n];
	}
	return 0;
}

static uint32_t with_marks(uint32_t letter, uint32_t marks) /* the other way round */
{
	const uint16_t *list = accented;
	uint32_t c = 0;
	if (marks == 1 && letter < 27)
		return letter + 64;
	for (int i = 0; i < RANGES; list += capitals[i++][1])
		for (uint32_t n = 0; n < capitals[i][1]; n++)
			if ((list[n] & 63) == letter && its_marks(list[n]) == marks) {
				c = capitals[i][0] + (n << (i >= CLOSE));
				c += ff_wtoupper(c) != c; /* in one of these ranges it is the second of a pair here and there */
			}
	return c;
}

/* The vowel c with this tone, in place of any other; with the same once more without. 0 = there is no such letter */
static uint32_t toned(uint32_t c, uint32_t tone)
{
	static const uint8_t mark[] = { 1, 2, 9, 4, 14 };
	enum { TONES = 1 << 1 | 1 << 2 | 1 << 9 | 1 << 4 | 1 << 14 };
	uint32_t big = ff_wtoupper(c), made = made_of(big), marks = made ? its_marks(made) : 1, this = 1u << mark[tone - 1];
	marks = marks & this ? marks & ~this : (marks & ~TONES) | this;
	uint32_t to = with_marks(made ? made & 63 : big - 64, marks);
	return !to || c == big ? to : to < 0x100 ? to + 32 : to + 1;
}

/* Korean: its letters from 0x3131 on, first the consonants, with those that only end a syllable, then the vowels. Two that make a third: */
static const uint8_t pairs[][3] = { { 0, 20, 2 }, { 3, 23, 4 }, { 3, 29, 5 }, { 8, 0, 9 }, { 8, 16, 10 }, { 8, 17, 11 }, { 8, 20, 12 }, { 8, 27, 13 },
	{ 8, 28, 14 }, { 8, 29, 15 }, { 17, 20, 19 }, { 38, 30, 39 }, { 38, 31, 40 }, { 38, 50, 41 }, { 43, 34, 44 }, { 43, 35, 45 }, { 43, 50, 46 },
	{ 48, 50, 49 } };
enum { VOWELS = 30, BEGINS = 0x3ff701cb, ENDS_IT = 0x3efbff7f }; /* the consonants that a syllable can begin and end with */

static const uint8_t *pair(uint32_t a, uint32_t b, uint32_t both)
{
	for (const uint8_t *p = pairs[0]; p < pairs[18]; p += 3)
		if (p[2] == both || (p[0] == a && p[1] == b))
			return p;
	return 0;
}

static uint32_t rank(uint32_t set, uint32_t i) /* the number of a consonant among those */
{
	uint32_t n = 0;
	while (i--)
		n += set >> i & 1;
	return n;
}

/* Letter c behind p: so many characters in to take the place of p; 0 = it begins a new syllable. */
static int syllable(uint32_t p, uint32_t c, uint32_t *to)
{
	const uint8_t *both;
	uint32_t a = p - 0x3131, s = p - 0xac00, end = s % 28, v = VOWELS + s / 28 % 21;
	c -= 0x3131;
	if (a < 51) { /* there is one letter alone */
		both = pair(a, c, 0);
		to[0] = a < VOWELS ? 0xac00 + (rank(BEGINS, a) * 21 + c - VOWELS) * 28 : both ? 0x3131u + both[2] : 0;
		return a < VOWELS ? c >= VOWELS && BEGINS >> a & 1 : both != 0;
	}
	if (s >= 11172)
		return 0;
	if (!end && c >= VOWELS) {
		both = pair(v, c, 0);
		to[0] = both ? p + (both[2] - v) * 28 : 0;
		return both != 0;
	}
	if (!end) {
		to[0] = p + rank(ENDS_IT, c) + 1;
		return ENDS_IT >> c & 1;
	}
	for (a = 0; rank(ENDS_IT, a + 1) < end; a++) {} /* the consonant at its end */
	if (c < VOWELS) {
		both = pair(a, c, 0);
		to[0] = both ? p - end + rank(ENDS_IT, both[2]) + 1 : 0;
		return both != 0;
	}
	both = pair(99, 0, a); /* a vowel takes that along, or the second half of it */
	to[0] = p - end + (both ? rank(ENDS_IT, both[0]) + 1 : 0);
	to[1] = 0xac00 + (rank(BEGINS, both ? both[1] : a) * 21 + c - VOWELS) * 28;
	return 2;
}
