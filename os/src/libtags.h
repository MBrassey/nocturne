/* What a song is called and who made it, from its file: tags as ID3v1, ID3v2, APEv2, Vorbis comments, MPEG-4, ASF and RIFF have
 * them. Part of libapp.c, and of the test that damages files (sim/names.c).
 *
 * Everything is read through excerpt_at() (codec.h), which knows how long the file is. in.pos only moves on, except for the few jumps
 * to the end, and the number of reads is limited: so any file comes to an end. */

enum { ARTIST, ALBUM, GENRE, TITLE, BAND, NAMES, TRACK = NAMES, DISC, GENRE_NUMBER };
enum { VARIOUS = GENRE_NUMBER - TRACK }; /* in number[], as nothing else is there: the album has many artists */
#define NAME 80 /* bytes of each, with the 0 at its end */

/* A song's names, all in one piece as they stand in the library's file, too (libfile.h) */
static BRIEF struct tag {
	uint32_t bytes;       /* so many of all this are in use */
	uint32_t check, mark; /* there: the sum of all that follows; which song it is */
	uint16_t at[NAMES];   /* where in text[] they begin; 0 = there is none */
	uint16_t number[3];   /* track, disc, VARIOUS */
	char text[1 + NAMES * NAME + 3];
} tag;
static __attribute__((noinline)) char *name(int f) { return tag.text + tag.at[f]; }

static FIL file; /* the song */
static struct {
	struct excerpt part;
	uint32_t pos, page_end; /* Ogg: there the page ends */
} in;

#define KIND(a, b, c, d) ((a) | (b) << 8 | (c) << 16 | (uint32_t)(d) << 24)
#define LONGEST 256 /* bytes of a name that are looked at */

/* Lists of words with 5 bits for a letter, written in pieces of 8: @ ends a word, _ [ ^ \ ] stand for the signs that genre() has */
#define PACK(s) (uint8_t)((s[0] & 31) << 3 | (s[1] & 31) >> 2), (uint8_t)((s[1] & 31) << 6 | (s[2] & 31) << 1 | (s[3] & 31) >> 4), \
	(uint8_t)((s[3] & 31) << 4 | (s[4] & 31) >> 1), (uint8_t)((s[4] & 31) << 7 | (s[5] & 31) << 2 | (s[6] & 31) >> 3), \
	(uint8_t)((s[6] & 31) << 5 | (s[7] & 31))
ALSO(TAGS) static uint32_t letter(const uint8_t *list, uint32_t i) { return peek(list, 5 * i) >> 27; }

/* 4 and 2 bytes, wherever they are */
static uint32_t four(const void *p)
{
	uint32_t w;
	__builtin_memcpy(&w, p, 4);
	return w;
}

static uint32_t two(const void *p)
{
	uint16_t w;
	__builtin_memcpy(&w, p, 2);
	return w;
}

static uint32_t least(uint32_t a, uint32_t b) { return a < b ? a : b; }
ALSO(TAGS) static uint32_t rest(void) { return in.part.size - in.pos; }
ALSO(TAGS) static const uint8_t *look(uint32_t n) { return excerpt_at(&in.part, in.pos, n); }

/* the next n bytes; if they are not there, nothing else is */
ALSO(TAGS) static const uint8_t *get(uint32_t n)
{
	const uint8_t *p = look(n);
	in.pos = p ? in.pos + n : in.part.size;
	return p;
}

ALSO(TAGS) static uint32_t word(void)
{
	const uint8_t *p = get(4);
	return p ? four(p) : 0;
}

ALSO(TAGS) static uint32_t big(void) { return __builtin_bswap32(word()); }

ALSO(TAGS) static uint32_t half(void)
{
	const uint8_t *p = get(2);
	return p ? two(p) : 0;
}

ALSO(TAGS) static void skip(uint32_t n)
{
	const uint8_t *p;
	while (n > in.page_end - in.pos) { /* the page is over; a new one begins with its own list of lengths */
		n -= in.page_end - in.pos;
		in.pos = in.page_end;
		if (!(p = get(27)))
			return;
		uint32_t parts = p[26], sum = 0;
		for (; parts && (p = get(1)); parts--)
			sum += *p;
		in.page_end = in.pos + least(sum, rest());
	}
	in.pos += least(n, rest());
}

/* What a tag means by this name: n letters, one in `step` bytes; -1 = nothing of interest. The names are compared by 13 bits made of
 * their letters, with 3 for what they mean (names_test.py has the others that are in use). Only 5 bits of a letter count: so (c)ART is
 * IART, and capital and small ones are the same. */
#define MIX 0x9e3779b7u
#define AT(s, i) ((s)[(i) < sizeof(s) ? (i) : sizeof(s) - 1] & 31u)
#define SUM(s) MIX * (AT(s, 0) + MIX * (AT(s, 1) + MIX * (AT(s, 2) + MIX * (AT(s, 3) + MIX * (AT(s, 4) + MIX * (AT(s, 5) + MIX * (AT(s, 6) + \
	MIX * (AT(s, 7) + MIX * (AT(s, 8) + MIX * (AT(s, 9) + MIX * AT(s, 10)))))))))))
#define IS(field, s) (uint16_t)(SUM(s) >> 16 & 0xfff8) | field
ALSO(TAGS) static int field(const uint8_t *p, uint32_t n, uint32_t step)
{
	static const uint16_t list[] = { IS(TITLE, "TIT2"), IS(TITLE, "TT2"), IS(TITLE, "INAM"), IS(TITLE, "TITLE"),
		IS(ARTIST, "TPE1"), IS(ARTIST, "TP1"), IS(ARTIST, "IART"), IS(ARTIST, "ARTIST"),
		IS(ALBUM, "TALB"), IS(ALBUM, "TAL"), IS(ALBUM, "IALB"), IS(ALBUM, "IPRD"), IS(ALBUM, "ALBUM"), IS(ALBUM, "ALBUMTITLE"),
		IS(GENRE, "TCON"), IS(GENRE, "TCO"), IS(GENRE, "IGEN"), IS(GENRE, "IGNR"), IS(GENRE, "GENRE"), IS(GENRE_NUMBER, "GNRE"),
		IS(BAND, "TPE2"), IS(BAND, "TP2"), IS(BAND, "AART"), IS(BAND, "ALBUMARTIST"),
		IS(TRACK, "TRCK"), IS(TRACK, "TRK"), IS(TRACK, "TRKN"), IS(TRACK, "ITRK"), IS(TRACK, "IPRT"), IS(TRACK, "TRACK"), IS(TRACK, "TRACKNUMBER"),
		IS(DISC, "TPOS"), IS(DISC, "TPA"), IS(DISC, "DISK"), IS(DISC, "DISC"), IS(DISC, "DISCNUMBER"), IS(DISC, "PARTOFSET") };
	uint32_t sum = 0, m = 1;
	for (; n; n--, p += step)
		if (*p > ' ') {
			m *= MIX;
			sum += (*p & 31) * m;
		}
	for (uint32_t i = 0; i < sizeof(list) / 2; i++)
		if (list[i] >> 3 == sum >> 19)
			return list[i] & 7;
	return -1;
}

ALSO(TAGS) static void genre(uint32_t n);

/* Field f is this text, written as text_of() counts it. The first one that says something counts. */
enum { LATIN, UTF16, UTF8 = 3 };
static void put(int f, const void *p, uint32_t n, int how)
{
	char t[NAME] = "", *s = t, *e, *digits;
	uint32_t v = 0;
	if (f < 0)
		return;
	text_of(t, NAME, how, p, n);
	for (e = t + strlen(t); e > t && e[-1] == ' ';)
		*--e = 0;
	while (*s == ' ')
		s++;
	digits = s + (*s == '(');
	for (e = digits; *e >= '0' && *e <= '9'; e++)
		v = v * 10 + (uint32_t)*e - '0';
	if (f >= TRACK) { /* "3/12" */
		if (!tag.number[f - TRACK])
			tag.number[f - TRACK] = (uint16_t)v;
		return;
	}
	if (f == GENRE && e > digits) { /* "17", "(17)", "(17)(18)", "(17)Rock" */
		e += *e == ')';
		if (!*e || *e == '(') {
			genre(v);
			return;
		}
		if (e[-1] == ')')
			s = e;
	}
	if (*s && !tag.at[f]) {
		e = (char *)&tag + tag.bytes;
		tag.at[f] = (uint16_t)(e - tag.text);
		strcpy(e, s);
		tag.bytes += strlen(s) + 1;
	}
}

ALSO(TAGS) static void genre(uint32_t n)
{
	HERE(TAGS);
	static const uint8_t list[] = { PACK("Blues@Cl"), PACK("assic_Ro"), PACK("ck@Count"), PACK("ry@Dance"), PACK("@Disco@F"), PACK("unk@Grun"),
		PACK("ge@Hip[H"), PACK("op@Jazz@"), PACK("Metal@Ne"), PACK("w_Age@Ol"), PACK("dies@Oth"), PACK("er@Pop@R"), PACK("^B@Rap@R"),
		PACK("eggae@Ro"), PACK("ck@Techn"), PACK("o@Indust"), PACK("rial@Alt"), PACK("ernative"), PACK("@Ska@Dea"), PACK("th_Metal"),
		PACK("@Pranks@"), PACK("Soundtra"), PACK("ck@Euro["), PACK("Techno@A"), PACK("mbient@T"), PACK("rip[Hop@"), PACK("Vocal@Ja"),
		PACK("zz_^_Fun"), PACK("k@Fusion"), PACK("@Trance@"), PACK("Classica"), PACK("l@Instru"), PACK("mental@A"), PACK("cid@Hous"),
		PACK("e@Game@S"), PACK("ound_Cli"), PACK("p@Gospel"), PACK("@Noise@A"), PACK("lternati"), PACK("ve_Rock@"), PACK("Bass@Sou"),
		PACK("l@Punk@S"), PACK("pace@Med"), PACK("itative@"), PACK("Instrume"), PACK("ntal_Pop"), PACK("@Instrum"), PACK("ental_Ro"),
		PACK("ck@Ethni"), PACK("c@Gothic"), PACK("@Darkwav"), PACK("e@Techno"), PACK("[Industr"), PACK("ial@Elec"), PACK("tronic@P"),
		PACK("op[Folk@"), PACK("Eurodanc"), PACK("e@Dream@"), PACK("Southern"), PACK("_Rock@Co"), PACK("medy@Cul"), PACK("t@Gangst"),
		PACK("a@Top_\\]"), PACK("@Christi"), PACK("an_Rap@P"), PACK("op_^_Fun"), PACK("k@Jungle"), PACK("@Native_"), PACK("American"),
		PACK("@Cabaret"), PACK("@New_Wav"), PACK("e@Psyche"), PACK("delic@Ra"), PACK("ve@Showt"), PACK("unes@Tra"), PACK("iler@Lo["),
		PACK("Fi@Triba"), PACK("l@Acid_P"), PACK("unk@Acid"), PACK("_Jazz@Po"), PACK("lka@Retr"), PACK("o@Musica"), PACK("l@Rock_^"),
		PACK("_Roll@Ha"), PACK("rd_Rock@"), 0, 0, 0 };
	char t[20];
	uint32_t i = 0, k = 0, c, small = 0;
	if (n >= 80)
		return;
	for (; n; i++)
		n -= !letter(list, i);
	for (; (c = letter(list, i++)); small = c <= 26 ? 'a' - 1 : 0)
		t[k++] = c > 26 ? "-40& "[c - 27] : (char)(c + (small ? small : 'A' - 1));
	put(GENRE, t, k, UTF8);
}

/* The same for one that lies at in.pos */
ALSO(TAGS) static void text(int f, uint32_t n, int how)
{
	const uint8_t *p = look(n = least(least(n, LONGEST), in.page_end - in.pos));
	if (p)
		put(f, p, n, how);
}

ALSO(TAGS) static void id3_text(const uint8_t *id, uint32_t letters, const uint8_t *p, uint32_t n)
{
	put(field(id, letters, 1), p + 1, n - 1, *p);
}

/* Vorbis comments: a length and then NAME=text; items of APEv2: the text's length, flags, NAME, 0, text. `mark` ends the name. */
ALSO(TAGS) static void pairs(uint32_t left, uint32_t mark)
{
	while (left-- && in.pos < in.part.size) {
		uint32_t n = word(), k = 0, most = 255;
		if (mark)
			most = least(n, most);
		else
			word();
		const uint8_t *p = look(most = least(most, rest()));
		while (p && k < most)
			if (p[k++] == mark) {
				int f = field(p, k - 1, 1);
				skip(k);
				text(f, n -= mark ? k : 0, UTF8);
				break;
			}
		skip(n);
	}
}

/* at the length of the name of the program that wrote them */
ALSO(TAGS) static void vorbis(void)
{
	skip(word());
	pairs(word(), '=');
}

ALSO(TAGS) static void flac(void)
{
	uint32_t h;
	do {
		h = big();
		if ((h >> 24 & 127) == 4)
			vorbis();
		else
			skip(h & 0xffffff);
	} while (!(h >> 31) && in.pos < in.part.size);
}

ALSO(TAGS) static void mpeg4(void)
{
	const uint8_t *p;
	while (look(8)) {
		uint32_t n = big() - 8, kind = word();
		if (n + 8 == 1) { /* a long one says so behind this */
			word();
			skip(big() - 16);
		} else if (kind == KIND('i', 'l', 's', 't')) { /* nothing else matters */
			in.part.size = in.pos + least(n, rest());
		} else if (kind == KIND('m', 'e', 't', 'a')) {
			if ((p = look(4)) && !four(p))
				in.pos += 4;
		} else if (kind != KIND('m', 'o', 'o', 'v') && kind != KIND('u', 'd', 't', 'a')) {
			int f = field((uint8_t *)&kind, 4, 1);
			uint32_t next = in.pos + least(n, rest());
			if (f >= 0) {
				skip(16);
				if (f < TRACK)
					text(f, n - 16, UTF8);
				else if (f == GENRE_NUMBER)
					genre((half() >> 8) - 1);
				else
					tag.number[f - TRACK] = (uint16_t)big();
			}
			in.pos = next;
		}
	}
}

ALSO(TAGS) static void asf(void)
{
	uint32_t next, n;
	in.pos = 16;
	in.part.size = least(in.part.size, word()); /* of all that describes the sound */
	for (in.pos = 30; look(24); in.pos = next) {
		uint32_t kind = word();
		skip(12);
		n = word() - 24;
		skip(4);
		next = in.pos + least(n, rest());
		if (kind == 0x75b22633) { /* lengths of title, artist and others, then all of them */
			uint32_t t = half(), a = half();
			skip(6);
			text(TITLE, t, UTF16);
			skip(t);
			text(ARTIST, a, UTF16);
		} else if (kind == 0xd2d0a440) {
			for (uint32_t left = half(); left && in.pos < next; left--) {
				uint32_t most = least(n = half(), 40);
				const uint8_t *p = look(most);
				int f = p && most > 6 ? field(p + 6, most / 2 - 3, 2) : -1; /* behind "WM/" */
				skip(n);
				kind = half();
				n = half();
				if (!kind)
					text(f, n, UTF16);
				else if (f >= TRACK && (p = look(2)))
					tag.number[f - TRACK] = (uint16_t)two(p);
				skip(n);
			}
		}
	}
}

ALSO(TAGS) static void riff(void)
{
	for (in.pos = 12; look(8);) {
		uint32_t kind = word(), n = word(), here = in.pos;
		if (kind == KIND('L', 'I', 'S', 'T') && word() == KIND('I', 'N', 'F', 'O'))
			continue;
		in.pos = here;
		if ((kind & ~0x2020u) == KIND('I', 'D', '3', ' '))
			id3_tag(&in.part, in.pos, id3_text);
		text(field((uint8_t *)&kind, 4, 1), n, UTF8);
		skip(n + (n & 1));
	}
}

/* what may stand behind the sound */
ALSO(TAGS) static void tail(void)
{
	uint32_t all = in.part.size, end = all;
	const uint8_t *p = excerpt_at(&in.part, all - 128, 128);
	if (p && !memcmp(p, "TAG", 3))
		end = all - 128;
	in.pos = end - 32;
	if (word() == KIND('A', 'P', 'E', 'T') && word() == KIND('A', 'G', 'E', 'X')) {
		word();
		in.pos = end - word();
		in.part.size = end - 32;
		pairs(1000, 0);
	}
	in.part.size = all;
	if (end < all && (p = excerpt_at(&in.part, end, 128))) {
		put(TITLE, p + 3, 30, UTF8);
		put(ARTIST, p + 33, 30, UTF8);
		put(ALBUM, p + 63, 30, UTF8);
		if (!p[125] && !tag.number[0])
			tag.number[0] = p[126];
		genre(p[127]);
	}
}

static void no_names(void)
{
	memset(&tag, 0, sizeof(tag));
	tag.bytes = (uint32_t)(tag.text + 1 - (char *)&tag);
}

/* Fills in tag from the file, which is open. */
PART(TAGS) static void read_names(void)
{
	uint32_t all = f_size(&file) < 0xffffffff ? (uint32_t)f_size(&file) : 0xffffffff;
	HERE(TAGS);
	in.part = (struct excerpt){ .file = &file, .in = (uint8_t *)strip, .room = 2048, .size = all, .reads = 200 }; /* strip (gfx.h) is free while nothing is drawn */
	in.page_end = all;
	uint32_t start = 0;
	while ((in.pos = id3_tag(&in.part, start, id3_text)) != start && !tag.at[TITLE]) /* one may be behind another, but to look for it takes time */
		start = in.pos;
	if (tag.at[TITLE])
		return;
	uint32_t kind = word(), then = word();
	if (kind == KIND('f', 'L', 'a', 'C')) {
		in.pos = start + 4;
		flac();
	} else if (kind == KIND('O', 'g', 'g', 'S')) {
		in.pos = in.page_end = start;
		skip(1); /* into the first page, which describes the sound.. */
		skip(in.page_end - in.pos + 7); /* ..and behind the "\3vorbis" of the next */
		vorbis();
	} else if (kind == KIND('R', 'I', 'F', 'F')) {
		riff();
	} else if (then == KIND('f', 't', 'y', 'p')) {
		in.pos = start;
		mpeg4();
	} else if (kind == 0x75b22630) {
		asf();
	}
	in.page_end = in.part.size = all;
	if (!tag.at[TITLE])
		tail();
}
