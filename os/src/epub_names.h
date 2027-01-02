/* Letters, names and paths in the papers of an EPUB. Shared by the program that reads all of it (epubapp.c) and by what makes its cover (bookcover.c).
 * They define before: m.to, with room for a path; SHARED and ALSO(PAPERS), which say where the functions go. */

/* ---------- letters ---------- */

static ALWAYS int is(const char *a, const char *b) { return !strcmp(a, b); }
static ALWAYS int is_digit(int c) { return (unsigned)c - '0' < 10; }
static int is_plain(int c) { return is_digit(c) || ((unsigned)c | 32) - 'a' < 26 || c == '_'; }
static ALWAYS int is_blank(uint32_t c) { return c == ' ' || c - '\t' < 5; }

/* What bytes from 0x80 on mean in old Windows, up to 0x9f */
static const uint16_t west[32] SHARED_CONST = {
	0x20ac, 0x81, 0x201a, 0x192, 0x201e, 0x2026, 0x2020, 0x2021, 0x2c6, 0x2030, 0x160, 0x2039, 0x152, 0x8d, 0x17d, 0x8f,
	0x90, 0x2018, 0x2019, 0x201c, 0x201d, 0x2022, 0x2013, 0x2014, 0x2dc, 0x2122, 0x161, 0x203a, 0x153, 0x9d, 0x17e, 0x178
};

/* Where these letters are next in a text, or 0 */
SHARED static const char *find_in(const char *s, const char *what)
{
	SHARED_HERE();
	for (; *s; s++) {
		uint32_t n = 0;
		while (what[n] && s[n] == what[n])
			n++;
		if (!what[n])
			return s;
	}
	return 0;
}

/* ---------- paths ---------- */

/* %20 in a path is a blank */
SHARED static void plain_path(char *s)
{
	SHARED_HERE();
	for (char *to = s;; s++) {
		if (*s == '%' && hex_digit(s[1]) >= 0 && hex_digit(s[2]) >= 0) {
			*to++ = (char)(hex_digit(s[1]) << 4 | hex_digit(s[2]));
			s += 2;
		} else if (!(*to++ = *s)) {
			return;
		}
	}
}

/* Where a path leads from the file `base` on: to m.to */
SHARED static char *inside(const char *base, const char *path)
{
	SHARED_HERE();
	uint32_t n = 0, k;
	if (*path != '/')
		for (k = 0; base[k]; k++)
			if (base[k] == '/')
				n = k;
	memmove(m.to, base, n);
	for (; *path; path += k + (path[k] == '/')) {
		for (k = 0; path[k] && path[k] != '/'; k++)
			;
		if (!k || (k == 1 && *path == '.'))
			continue;
		if (k == 2 && path[0] == '.' && path[1] == '.') {
			while (n && m.to[--n] != '/')
				;
			continue;
		}
		if (n + k + 2 > sizeof(m.to))
			break;
		if (n)
			m.to[n++] = '/';
		memcpy(m.to + n, path, k);
		n += k;
	}
	m.to[n] = 0;
	return m.to;
}

/* ---------- who, and what ---------- */

/* One letter more behind the n bytes of a title or a name, but not one that is not to be seen. Returns how many bytes they are then */
ALSO(PAPERS) static uint16_t and_this(char *s, int n, int most, uint32_t c)
{
	if (is_blank(c) || c == 0xa0) {
		if (!n || s[n - 1] == ' ')
			return (uint16_t)n;
		c = ' ';
	}
	if (c >= ' ' && c - 0x7f >= 33 && c - 0xd800 >= 0x800 && c != 0xfeff && c != 0xad) /* the third: half a letter */
		n = put_utf8(s, n, most, c);
	return (uint16_t)n;
}

/* "Carroll, Lewis, 1832-1898" is Lewis Carroll: n bytes, and there is room for as many behind them. Returns how many they are then */
ALSO(PAPERS) static uint16_t person(char *s, uint32_t n)
{
	char *end = s + n, *p = end, *comma = 0;
	int many = 0, years = 0;
	while (p > s && (is_digit(p[-1]) || strchr(" ()?-\xe2\x80\x93\x94", p[-1]))) /* the last three are a long dash */
		years += is_digit(*--p);
	if (years >= 3 && p > s)
		end = p[-1] == ',' ? p - 1 : p;
	*end = 0;
	for (p = s; (p = (char *)find_in(p, ", ")); p += 2, many++)
		comma = p;
	if (many == 1) {
		int blank = 0;
		for (p = s; p < comma; p++)
			blank |= *p == ' ';
		if (!blank || (unsigned)*s - 'a' < 26) { /* von Goethe, Johann Wolfgang */
			*comma = 0;
			p = strcpy(end + 1, s);
			memmove(s, comma + 2, strlen(comma + 2) + 1);
			strcpy(s + strlen(s), " ");
			strcpy(s + strlen(s), p);
			end = s + strlen(s);
		}
	}
	return (uint16_t)(end - s);
}
