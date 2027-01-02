/* Reads a file out of the zip of an EPUB, and the marks in it: HTML and XML, however badly it is written. It comes in as bytes, a few at a time, and goes
 * out through struct listener: an attribute, an element that begins, one that ends, a letter. For epubapp.c. */

/* ---------- the letters that have names ---------- */

/* Each stands behind its name. Of the others some are the small letters to these: the names differ in nothing else, and the letters by 32. */
static const char named[] SHARED_CONST = "nbsp\u00a0amp&lt<gt>quot\"apos'mdash—ndash–lsquo‘rsquo’ldquo“rdquo”hellip…shy\u00ad"
	"iexcl¡cent¢pound£curren¤yen¥brvbar¦sect§uml¨copy©ordfªlaquo«not¬reg®macr¯deg°plusmn±sup2²sup3³acute´microµpara¶middot·cedil¸sup1¹ordmºraquo»"
	"frac14¼frac12½frac34¾iquest¿AgraveÀAacuteÁAcircÂAtildeÃAumlÄAringÅAEligÆCcedilÇEgraveÈEacuteÉEcircÊEumlËIgraveÌIacuteÍIcircÎIumlÏETHÐNtildeÑ"
	"OgraveÒOacuteÓOcircÔOtildeÕOumlÖtimes×OslashØUgraveÙUacuteÚUcircÛUumlÜYacuteÝTHORNÞszligßdivide÷yumlÿ"
	"AlphaΑBetaΒGammaΓDeltaΔEpsilonΕZetaΖEtaΗThetaΘIotaΙKappaΚLambdaΛMuΜNuΝXiΞOmicronΟPiΠRhoΡSigmaΣTauΤUpsilonΥPhiΦChiΧPsiΨOmegaΩsigmafς"
	"OEligŒoeligœScaronŠscaronšYumlŸfnofƒcircˆtilde˜ensp\u2002emsp\u2003thinsp\u2009zwnj\u200czwj\u200dlrm\u200erlm\u200fsbquo‚bdquo„dagger†Dagger‡"
	"bull•permil‰prime′Prime″lsaquo‹rsaquo›oline‾frasl⁄euro€trade™larr←uarr↑rarr→darr↓harr↔part∂prod∏sum∑minus−radic√infin∞cap∩int∫asymp≈ne≠equiv≡le≤ge≥"
	"loz◊spades♠clubs♣hearts♥diams♦";

/* What stands between & and ; or 0 */
SHARED static uint32_t letter_named(const char *s)
{
	SHARED_HERE();
	uint32_t c = 0;
	if (*s == '#') {
		int base = (*++s | 32) == 'x' ? 16 : 10, v;
		for (s += base == 16; (v = hex_digit(*s)) >= 0 && v < base && c < 0x110000; s++)
			c = c * (uint32_t)base + (uint32_t)v;
		return *s || c >= 0x110000 ? 0 : c - 0x80 < 32 ? west[c - 0x80] : c;
	}
	for (uint32_t loose = 0; loose <= 32; loose += 32)
		for (const char *p = named, *q; *p;) {
			for (q = s; *q && ((*p ^ *q) & ~loose) == 0; p++, q++)
				;
			int same = !*q && !is_plain(*p);
			while (is_plain(*p))
				p++;
			c = g_next(&p);
			if (same && (!loose || (c >= 0xc0 && c < 0x3aa)))
				return c + loose;
		}
	return 0;
}

/* ---------- marks ---------- */

/* Between marks; behind <; in the name of an element, between its attributes, in the name of one, behind that, before its value, in it; behind <!, in a
 * comment, in what is to be taken as it is, and in what nobody needs */
enum { WORDS, LESS, NAME, BETWEEN, KEY, EQUALS, VALUE, INSIDE, BANG, COMMENT, AS_WRITTEN, SKIPPED };

struct listener {
	void (*key)(void);      /* mark.key is mark.value, for the element mark.name, which begins */
	void (*begins)(void);
	void (*ends)(void);
	void (*says)(uint32_t c);
};

static struct {
	const struct listener *to;
	uint8_t state;
	uint8_t end;            /* this is the end of an element, */
	uint8_t alone;          /* or it begins and ends at once */
	uint8_t raw;            /* 1 = in a script or a style there are no elements */
	uint8_t quote;          /* the value ends with this one; 0 = with the first blank */
	uint8_t many;           /* letters of the name; or of what ends the piece: so many of them were there */
	uint8_t brackets;
	uint8_t wide, half;     /* two bytes are one letter, the first of them the lower part (1) or the upper one (2); this one is there already */
	uint8_t need, had;      /* so many more bytes belong to this letter; so many are in `bytes` */
	uint8_t first;          /* so many bytes of the file have been looked at, up to 2 */
	uint8_t amp;            /* so many letters are in `name_of`, and the & */
	uint8_t bytes[4];
	uint16_t n;             /* bytes in `value` */
	uint32_t high;          /* the first half of a letter from beyond 0xffff */
	char name_of[12], name[18], key[18]; /* cipherreference */
} mark;

SHARED static void mark_begin(const struct listener *to)
{
	SHARED_HERE();
	memset(&mark, 0, sizeof(mark));
	mark.to = to;
}

/* A letter that is none of the marks */
SHARED static void content(uint32_t c)
{
	SHARED_HERE();
	if (mark.state == INSIDE)
		mark.n = (uint16_t)put_utf8(m.value, mark.n, sizeof(m.value) - 1, c);
	else
		mark.to->says(c);
}

SHARED static void key_over(void)
{
	SHARED_HERE();
	m.value[mark.n] = 0;
	mark.state = BETWEEN;
	if (!mark.end)
		mark.to->key();
}

/* The functions below get the next letter, each in a state of its own. Where that is over with this letter, letter() has it once more, for the state that
 * follows. */
SHARED static void letter(uint32_t c);

/* Of what stands between & and ; or behind that. 1 = that was all there is to it, 0 = there is no such name, and this letter is one like any other */
static ALWAYS int of_a_sign(uint32_t c)
{
	if (((c < 0x80 && is_plain((int)c)) || (c == '#' && mark.amp == 1)) && mark.amp < sizeof(mark.name_of)) {
		mark.name_of[mark.amp++ - 1] = (char)c;
		return 1;
	}
	mark.name_of[mark.amp - 1] = 0;
	mark.amp = 0;
	uint32_t is = c == ';' ? letter_named(mark.name_of) : 0;
	if (is) {
		content(is);
		return 1;
	}
	content('&'); /* it stood for itself */
	for (const char *s = mark.name_of; *s; s++)
		content((uint8_t)*s);
	return 0;
}

/* Behind a < is an element, or something else, or nothing of that kind */
static ALWAYS void behind_less(uint32_t c)
{
	if (c == '/' && !mark.end) {
		mark.end = 1;
	} else if ((c | 32) - 'a' < 26 && (!mark.raw || mark.end)) {
		mark.state = NAME;
		mark.many = 0;
		letter(c);
	} else if (c == '!' || c == '?') {
		mark.state = c == '!' ? BANG : SKIPPED;
		mark.many = mark.brackets = 0;
	} else {
		mark.state = WORDS;
		content('<');
		letter(c);
	}
}

/* In the name of an element or an attribute */
static ALWAYS void in_name(uint32_t c)
{
	char *name = mark.state == NAME ? mark.name : mark.key;
	if (is_blank(c) || c == '/' || c == '>' || (c == '=' && mark.state == KEY)) {
		name[mark.many] = 0;
		mark.n = 0;
		m.value[0] = 0;
		mark.state = mark.state == NAME ? BETWEEN : EQUALS;
		if (mark.state == BETWEEN) {
			mark.key[0] = 0;
			if (!mark.end)
				mark.to->key(); /* without a name: the element is new */
		}
		letter(c);
	} else if (c == ':' && mark.state == NAME) {
		mark.many = 0; /* what stands before it only tells which kind of XML it is */
	} else if (mark.many < sizeof(mark.name) - 1) {
		name[mark.many++] = (char)(c - 'A' < 26 ? c + 32 : c < 0x80 ? c : '?');
	}
}

/* Between the attributes of an element, or behind them */
static ALWAYS void between(uint32_t c)
{
	if (c == '>') {
		mark.state = WORDS;
		if (!mark.end)
			mark.to->begins();
		if (mark.end || mark.alone)
			mark.to->ends();
	} else if (c == '/') {
		mark.alone = 1;
	} else if (!is_blank(c)) {
		mark.alone = mark.many = mark.key[0] = 0;
		mark.state = KEY;
		letter(c == '=' ? '_' : c);
	}
}

/* In the value of an attribute */
static ALWAYS void in_value(uint32_t c)
{
	if (mark.quote ? c == mark.quote : is_blank(c) || c == '>') {
		key_over();
		if (c == '>')
			letter(c);
	} else if (c == '&') {
		mark.amp = 1;
	} else {
		content(c);
	}
}

/* Behind <! there is <!-- or <![CDATA[ or <!DOCTYPE, which may have definitions in brackets */
static ALWAYS void behind_bang(uint32_t c)
{
	if (!mark.many)
		mark.brackets = c == '[' ? 2 : c == '-';
	else if (mark.brackets == 1 || c == '[')
		mark.state = mark.brackets == 1 && c == '-' ? COMMENT : mark.brackets == 2 ? AS_WRITTEN : SKIPPED;
	else if (c == '>' && !mark.brackets)
		mark.state = WORDS;
	mark.many = mark.state == BANG;
	if (mark.state == SKIPPED)
		mark.brackets = c == '[';
}

/* Up to --> or ]]> */
static ALWAYS void up_to_its_end(uint32_t c)
{
	if (c == '>' && mark.many > 1) {
		mark.state = WORDS;
	} else if (c == (mark.state == COMMENT ? '-' : ']')) {
		mark.many += mark.many < 200;
		return;
	}
	if (mark.state == AS_WRITTEN) {
		for (; mark.many; mark.many--)
			content(']');
		content(c);
	}
	mark.many = 0;
}

/* The next letter of the file */
SHARED static void letter(uint32_t c)
{
	SHARED_HERE();
	if (mark.amp && of_a_sign(c))
		return;
	switch (mark.state) {
	case WORDS:
		if (c == '<') {
			mark.state = LESS;
			mark.end = mark.alone = 0;
		} else if (c == '&') {
			mark.amp = 1;
		} else {
			mark.to->says(c);
		}
		break;
	case LESS:
		behind_less(c);
		break;
	case NAME:
	case KEY:
		in_name(c);
		break;
	case BETWEEN:
		between(c);
		break;
	case EQUALS:
		if (c == '=') {
			mark.state = VALUE;
		} else if (!is_blank(c)) {
			key_over();
			letter(c);
		}
		break;
	case VALUE:
		if (is_blank(c))
			break;
		mark.state = INSIDE;
		mark.quote = c == '"' || c == '\'' ? (uint8_t)c : 0;
		if (!mark.quote)
			letter(c);
		break;
	case INSIDE:
		in_value(c);
		break;
	case BANG:
		behind_bang(c);
		break;
	case COMMENT:
	case AS_WRITTEN:
		up_to_its_end(c);
		break;
	default:
		if (c == ']')
			mark.brackets = 0;
		if (c == '>' && !mark.brackets)
			mark.state = WORDS;
	}
}

/* The first two bytes of the file: they may say that each letter has two. 1 = this one is no letter */
static ALWAYS int says_how(uint32_t c)
{
	if (mark.first++ && mark.half + c == 0xfe + 0xff) {
		mark.wide = c == 0xfe ? 1 : 2; /* as its first letter says */
		return 1;
	}
	mark.half = (uint8_t)c;
	return c >= 0xfe;
}

/* A byte of a letter that has two, or four in two pairs */
static ALWAYS void half_letter(uint32_t c)
{
	if ((mark.first ^= 1) == 3) {
		mark.half = (uint8_t)c;
		return;
	}
	c = mark.wide == 1 ? mark.half | c << 8 : (uint32_t)mark.half << 8 | c;
	if (c >> 10 == 0x36)
		mark.high = c;
	else
		letter(c >> 10 == 0x37 ? 0x10000 + ((mark.high & 0x3ff) << 10) + (c & 0x3ff) : c);
}

/* UTF-8: a letter begins, and it may have more bytes */
static ALWAYS void first_byte(uint32_t c)
{
	if (c - 0xc2 < 0x33) {
		mark.need = (uint8_t)(1 + (c >= 0xe0) + (c >= 0xf0));
		mark.bytes[0] = (uint8_t)c;
		mark.had = 1;
	} else {
		letter(c - 0x80 < 32 ? west[c - 0x80] : c);
	}
}

static ALWAYS void next_byte(uint32_t c)
{
	mark.bytes[mark.had++] = (uint8_t)c;
	if (--mark.need)
		return;
	c = mark.bytes[0] & 0x7f >> mark.had;
	for (int i = 1; i < mark.had; i++)
		c = c << 6 | (mark.bytes[i] & 63);
	letter(c);
}

/* The bytes that are waiting were letters of their own */
static ALWAYS void no_utf8(void)
{
	mark.need = 0;
	for (int i = 0; i < mark.had; i++)
		letter(mark.bytes[i] - 0x80u < 32 ? west[mark.bytes[i] - 0x80] : mark.bytes[i]);
}

/* Some more bytes of the file. Its letters are written in UTF-8, or as two bytes each; what is neither is taken for the letters of old Windows. */
SHARED static void bytes(const uint8_t *p, const uint8_t *end)
{
	SHARED_HERE();
	while (p < end) {
		uint32_t c = *p++;
		if (c < 0x80 && mark.first == 2 && !(mark.wide | mark.need)) { /* most of them */
			letter(c);
		} else if (mark.first < 2 && says_how(c)) {
			continue;
		} else if (mark.wide) {
			half_letter(c);
		} else if (!mark.need) {
			first_byte(c);
		} else if (c >> 6 == 2) {
			next_byte(c);
		} else {
			no_utf8();
			p--; /* and this one is still to come */
		}
	}
}

/* ---------- a file in the archive ---------- */

/* It begins. 0 = it can't be read */
SHARED static int file_begins(const struct member *f, const struct listener *to)
{
	WITH_PNG
	SHARED_HERE();
	uint16_t h[15]; /* its head: what it is packed with, and how long the name is and what follows that */
	struct way *w = &png.way;
	mark_begin(to);
	if (get(f->at, h, 30) < 30 || h[0] != 0x4b50 || h[1] != 0x0403)
		return fail(DAMAGED);
	if (h[3] & 1)
		return fail(LOCKED);
	memset(w, 0, sizeof(*w));
	w->in = m.in;
	w->length = m.length;
	w->state = h[4] ? BLOCK : AS_IS;
	w->last = !h[4]; /* as if it were a piece that is not packed, and the last one */
	w->copy = h[4] ? 0 : f->packed;
	w->pos = f->at + 30 + h[13] + h[14];
	w->left = f->packed;
	png.built = png.gap = png.whole = png.seen = 0;
	return (h[4] | 8) == 8 || fail(DAMAGED);
}

/* The next bytes of it: how many, and never more than to the end of a sector. 0 = none yet, -1 = that was all */
static ALWAYS int file_more(const uint8_t **p)
{
	WITH_PNG
	struct way *w = &png.way;
	if (w->at == png.seen) {
		if (w->state == END || w->past >= PAST)
			return -1;
		if (png.seen - png.gap == png.store)
			png.whole = png.gap += png.store;
		if (!png_unpack(0, 0))
			return fail(DAMAGED) - 1;
	}
	uint32_t n = w->at - png.seen;
	*p = in_store(png.seen - png.gap);
	png.seen = w->at;
	return (int)n;
}

/* They go to the listener: 0 = that was all */
SHARED static int file_goes_on(void)
{
	SHARED_HERE();
	const uint8_t *p = 0;
	int n = file_more(&p);
	if (n < 0)
		return 0;
	SPENT((uint32_t)n * 120);
	bytes(p, p + n);
	return 1;
}
