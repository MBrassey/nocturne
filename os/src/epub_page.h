/* The pages of an EPUB: from HTML to paragraphs, headings and empty space in the draft. For epubapp.c. The same as Html and Text in tools/book.py. */

/* What an element is: a letter before its name, the most frequent ones first. B: a paragraph or something larger; S: nobody is to read it; V: it never
 * ends; K and R: a new line, and a rule; G: a picture; L: a link; U and D: raised and lowered; Q and Y: in quotes, and in brackets above an Asian word;
 * M, O and I: lists with points and with numbers, and what is in them; E: its lines are as they are; T and C: a row of a table, and what is beside each
 * other in it; -: nothing of all that */
static const char elements[] CONST(PAGES) =
	"Bp\0-span\0Bdiv\0La\0-i\0-em\0-b\0Kbr\0Ili\0Gimg\0Usup\0Rhr\0Bblockquote\0Bbody\0Shead\0Bhtml\0Bsection\0Baside\0Ttr\0Ctd\0Cth\0Btable\0"
	"Btbody\0Bthead\0Btfoot\0Mul\0Ool\0Mmenu\0Mdir\0Dsub\0Qq\0Yrt\0Epre\0Baddress\0Barticle\0Bcaption\0Bcenter\0Bdd\0Bdetails\0Bdialog\0Bdl\0Bdt\0"
	"Bfieldset\0Bfigcaption\0Bfigure\0Bfooter\0Bform\0Bheader\0Bhgroup\0Blegend\0Bmain\0Bsummary\0Sscript\0Sstyle\0Ssvg\0Saudio\0Svideo\0Scanvas\0"
	"Siframe\0Snoscript\0Stemplate\0Sbutton\0Sselect\0Stextarea\0Sdatalist\0Smap\0Snav\0Srp\0Sdel\0Varea\0Vbase\0Vcol\0Vembed\0Vinput\0Vlink\0"
	"Vmeta\0Vparam\0Vsource\0Vtrack\0Vwbr\0";

#define WITHIN 6                /* lists within each other */
static struct {
	/* the element that begins, as its attributes tell it */
	char what;
	uint8_t hidden, bare, sure, back, link, count; /* link: 1 = to another page, 2 = to a place in one; count: of its attributes some was a number */
	char type;
	uint32_t id, target;
	int number;
	/* the paragraph that is read */
	uint8_t level;          /* of the heading, or 0 */
	uint8_t quiet, pre, raised; /* so many elements around are not to be read; have lines as they are; are raised */
	uint8_t row, cells;     /* in a row of a table: 1 = each cell was one line until now, 2 = no; so many of them have something in them */
	uint8_t filled;         /* and this one has */
	uint8_t space;          /* 1 = empty space comes before the next paragraph, 2 = a rule */
	uint8_t on;             /* the beginning of this paragraph is in the draft already */
	uint8_t left, single;   /* so far from the left are its lines; and each is a paragraph */
	uint8_t depth;          /* elements in m.open */
	uint8_t lists;
	char point[14];         /* stands before the next paragraph */
	uint16_t held;          /* so many bytes are those of the cells before */
	uint16_t n;             /* bytes in m.now */
	uint16_t nth;           /* paragraphs: a link that began in another one is none */
	uint32_t linked;        /* letters in links, in this paragraph */
	uint32_t of_page, links; /* letters of the page, and those of them in links, */
	uint32_t tells;         /* and those of paragraphs that say something, from the first link on */
	uint32_t list_at;       /* what stands above the first link ends here */
	uint32_t sum;           /* of the page: what its places begin with */
	uint32_t last;          /* the last name within this paragraph, */
	uint16_t last_at;       /* and how much was there before it. 0: there is none */
	struct { char kind, type; uint8_t bare; int number; } list[WITHIN];
} page;

/* Blanks that a line neither begins nor ends with: how many bytes the one here has, or 0 */
SHARED static int empty_at(const char *s)
{
	SHARED_HERE();
	uint32_t c = g_next(&s);
	return c == ' ' ? 1 : c == 0xa0 ? 2 : c - 0x2002 < 2 || c == 0x200b || c == 0x3000 ? 3 : 0;
}
/* and the one that ends here */
static int empty_before(const char *s) { return s[-1] == ' ' ? 1 : empty_at(s - 2) == 2 ? 2 : empty_at(s - 3) == 3 ? 3 : 0; }

/* What is in the draft now stays, whatever comes: so far no link was in the page */
static void above_links(void) { page.list_at = page.links ? page.list_at : job.draft_at; }

ALSO(PAGES) static void piece_over(int kind, const char *s, const char *end, int more)
{
	uint32_t letters = letters_in(s, end);
	if (page.space)
		put_piece(page.space == 2 ? 'r' : 'g', 0, 0, "", s, s);
	page.space = 0;
	page.of_page += letters;
	page.links += page.linked;
	page.tells += page.links && kind == 'p' && letters > MOTTO && page.linked * 5 < letters ? letters : 0;
	int level = (kind == 'h' ? page.level : 0) | (next_of(s, MARK, end) ? MARKED_ : 0) | (page.linked * 5 > letters * 4 ? ALL_LINKS : 0) | (more ? GOES_ON : 0);
	put_piece(kind, level, letters, page.point, s, end);
	page.point[0] = 0;
	page.linked = 0;
	above_links();
}

/* The cells of a row that were held back: in one line, or each for itself. If a list begins now, its sign is not theirs */
ALSO(PAGES) static void cells_over(int together)
{
	char *s = m.now, *end = s + page.held, *e, point = page.point[0];
	page.held = page.n = 0;
	page.point[0] = 0;
	while (s < end) {
		for (e = together ? end - 1 : s; e < end - 1 && *e != CELL; e++)
			;
		piece_over('p', s, e, 0);
		s = e + 1;
	}
	page.point[0] = point;
}

/* The same lines stand before and behind every book of Project Gutenberg, and what is on the other side of them belongs to all of them */
ALSO(PAGES) static int is_licence(const char *s, const char *end)
{
	static const char what[] CONST(PAGES) = "PROJECT GUTENBERG";
	const char *p = s + 3 + (s[3] == ' ');
	int start = !memcmp(p, "START OF ", 9);
	if (!start && memcmp(p, "END OF ", 7))
		return 0;
	while (memcmp(p, what, sizeof(what) - 1))
		if (++p + sizeof(what) > end)
			return 0;
	if (!start) {
		job.over = job.begun && !job.over ? job.draft_at : job.over;
	} else if (!job.begun && job.draft_at < job.pieces_at + 32768) {
		job.begun = 1;
		page.of_page = page.links = page.tells = 0;
		draft_back(page.list_at = job.pieces_at);
		put_name('i', NEW_PAGE, page.sum);
	}
	return 1;
}

/* Only what leads back from a note is in it */
ALSO(PAGES) static int is_silent(const char *s, const char *end)
{
	while (s < end)
		if (*s == MARK && s[1] == '0')
			s = next_of(s, MARK_END, end) + 1;
		else if (empty_at(s))
			s += empty_at(s);
		else
			return 0;
	return 1;
}

/* A paragraph, or a heading */
ALSO(PAGES) static void block(int kind, char *s, char *end, int more)
{
	uint32_t n = (uint32_t)(end - s);
	page.nth++;
	if (!page.on && !more && is_silent(s, end))
		return;
	if (n > 40 && !memcmp(s, "***", 3) && is_licence(s, end))
		return;
	if (job.over)
		return;
	if (page.row == 1) {
		if (kind == 'p' && !page.filled && !more && !page.point[0] && page.held + n < PARA / 2) {
			memmove(m.now + page.held, s, n);
			page.held = (uint16_t)(page.held + n + 1);
			m.now[page.held - 1] = CELL;
			page.filled = 1;
			page.cells++;
			return;
		}
		page.row = 2;
		cells_over(0);
	}
	piece_over(kind, s, end, more);
}

ALSO(PAGES) static void space(int what)
{
	if (page.row == 1) {
		page.row = 2;
		cells_over(0);
	}
	page.space = page.space > what ? page.space : (uint8_t)what;
}

/* Only stars, points and lines: that is a rule */
ALSO(PAGES) static int is_rule(const char *s, const char *end)
{
	static const char lines[] CONST(PAGES) = "*-–—_=~#.·•⁂ \u00a0\n";
	int n = 0;
	for (uint32_t c, d; s < end; n++) {
		const char *l = lines;
		c = g_next(&s);
		while ((d = g_next(&l)) && d != c)
			;
		if (!d)
			return 0;
	}
	return n > 1 || !memcmp(end - 3, "⁂", 3);
}

ALSO(PAGES) static void paragraph(char *s, char *end, int more)
{
	int hard = 0, soft = 0, before = '\n';
	for (char *p = s; p < end; p++) {
		if ((uint8_t)*p == 0xc2 && (uint8_t)p[1] == 0xa0) {
			hard += before != '\n'; /* in front of a line they only say how far it stands in */
			p++;
		} else {
			before = *p;
			soft += before == ' ';
		}
	}
	if (hard > 4 + soft / 4) { /* some programs have the habit of making every blank like that */
		char *to = s;
		for (char *p = s; p < end; p++) {
			int is = (uint8_t)*p == 0xc2 && (uint8_t)p[1] == 0xa0;
			p += is;
			if (!is && *p != ' ')
				*to++ = *p;
			else if (to == s || to[-1] != ' ') /* the first line may stand in, too */
				*to++ = ' ';
		}
		end = to;
	}
	if (!page.on && is_rule(s, end))
		space(2);
	else
		block('p', s, end, more);
	page.on = (uint8_t)more;
}

/* The lines of a piece: so many, from the first to the last one with something in it; so many have more than 100 letters; and no line has less blanks
 * before it than `least` */
struct lines { int all, wide, least; };

ALSO(PAGES) static struct lines lines_in(const char *a, const char *end)
{
	struct lines is = { .least = 99 };
	int empties = 0, in;
	for (const char *b; a <= end; a = b + 1) {
		for (b = a; b < end && *b != '\n'; b++)
			;
		is.wide += b - a > 100 && letters_in(a, b) > 100;
		for (in = 0; a < b && empty_at(a); in++)
			a += empty_at(a);
		if (a >= b) {
			empties++;
			continue;
		}
		is.all += is.all ? empties + 1 : 1;
		empties = 0;
		is.least = in < is.least ? in : is.least;
	}
	return is;
}

/* The lines go close to each other, without the blanks around them, but those of a poem stand in as they did; and each paragraph among them goes. A
 * heading stays: that is from s up to what is returned. lines: so many there are */
ALSO(PAGES) static char *join(char *s, char *end, int more, int lines)
{
	char *to = s, *group = s, *b, *stop;
	int nth = 0, in;
	for (char *a = s; a <= end; a = b + 1, nth++) {
		int on = page.on && to == s; /* its beginning is in the piece before, and of the rest is nothing yet */
		for (b = a; b < end && *b != '\n'; b++)
			;
		for (stop = b; stop > a && !(more && b == end && *b != '\n') && empty_before(stop); )
			stop -= empty_before(stop);
		for (in = 0; a < stop && empty_at(a) && (!on || nth); in++)
			a += empty_at(a);
		if (a < stop) {
			if (to > group || (on && nth))
				*to++ = '\n';
			in = (lines > 1 || page.on) && !page.level ? (in - page.left) / 2 * 2 : 0;
			for (in = in < 8 ? in : 8; in-- > 0 && to + 2 <= a; to += 2)
				memcpy(to, "\u00a0", 2);
			memmove(to, a, (size_t)(stop - a));
			to += stop - a;
		}
		if (!page.level && (a < stop ? page.single || b == end : to > group || (on && (nth || page.single)))) {
			paragraph(group, to, more && b == end && a < stop);
			to += to < m.now + page.held; /* if that was a cell, there is a sign behind it now */
			group = to;
		}
	}
	return to;
}

/* A heading. Without any letters it is a rule, and a whole paragraph in large letters is none */
ALSO(PAGES) static void title(char *s, char *end, int more)
{
	int letters = 0;
	for (const char *p = s; p < end && !letters;)
		if (*p == MARK)
			p += MARK_BYTES;
		else
			letters = is_letter(g_letter(&p));
	if (!letters)
		space(2);
	else
		block(more || letters_in(s, end) > 2 * HEADING ? 'p' : 'h', s, end, more);
	page.on = (uint8_t)(more && letters);
}

/* What was read up to `end` is over. more: only the place for it is; the paragraph is not */
ALSO(PAGES) static void end_at(char *end, int more)
{
	char *s = m.now + page.held;
	if (end == s && !page.on)
		return;
	struct lines is = lines_in(s, end);
	if (!is.all) {
		if (page.on)
			paragraph(s, s, more); /* that was all of it */
		else
			space(1);
		return;
	}
	if (!page.on) {
		page.left = (uint8_t)is.least;
		page.single = is.all > 3 && is.wide * 2 > is.all; /* these are paragraphs after all */
	}
	end = join(s, end, more, is.all);
	if (page.level)
		title(s, end, more);
}

ALSO(PAGES) static void end(void)
{
	char *all = m.now + page.n;
	int is_last = page.last_at > page.held && !page.level && !lines_in(m.now + page.last_at, all).all;
	page.last_at = 0;
	end_at(all, 0);
	if (is_last) /* in some books the name of a note stands at the end of the one before */
		put_name('i', BEHIND, page.last);
	page.n = page.held;
}

/* It has no more room: what is complete goes, and the rest stays */
ALSO(PAGES) static void make_place(void)
{
	char *s = m.now + page.held, *all = m.now + page.n, *cut = all;
	uint16_t nth = page.nth;
	*all = 0; /* no line ends there */
	if (page.held) { /* a row like that is no line */
		uint16_t n = (uint16_t)(page.n - page.held);
		page.row = 2;
		cells_over(0);
		memmove(m.now, s, n);
		page.n = n;
		return;
	}
	for (int i = page.depth; i--;) /* a link stays whole */
		if (m.open[i].what == 'L' && m.open[i].nth == nth && m.open[i].from > PARA / 2)
			cut = m.now + m.open[i].from;
	char *most = cut;
	for (int c = '\n'; cut == most && c; c = c == '\n' ? ' ' : 0) {
		while (cut > s && cut[-1] != c)
			cut--;
		if (cut <= s + PARA / 4 || next_of(cut, MARK, most))
			cut = most;
		else
			cut--; /* what is between the pieces belongs to the later one */
	}
	size_t rest = (size_t)(all - cut);
	char keep = *cut;
	end_at(cut, 1);
	*cut = keep;
	memmove(m.now, cut, rest);
	page.n = (uint16_t)rest;
	page.level = 0; /* no heading is that long */
	page.last_at = 0;
	for (int i = page.depth; i--;)
		if (m.open[i].nth == nth && m.now + m.open[i].from >= cut) {
			m.open[i].from = (uint16_t)(m.now + m.open[i].from - cut);
			m.open[i].nth = page.nth;
		}
}

PART(PAGES) static void say(uint32_t c);

ALSO(PAGES) static void tell(const char *s)
{
	while (*s)
		say(g_next(&s));
}

/* One blank between two words, however many there are. Where the lines are as they are, those at the beginning of a line stay */
ALSO(PAGES) static void say_blank(uint32_t c)
{
	const char *first = m.now + page.held, *last = m.now + page.n;
	char before = last > first ? last[-1] : page.on ? 'x' : '\n';
	if (page.pre) {
		while (last - 1 > first && !memcmp(last - 2, "\u00a0", 2)) /* the line has not begun yet */
			last -= 2;
		if (c == '\n' || last == first || last[-1] == '\n') {
			if (c == '\n')
				m.now[page.n++] = '\n';
			else
				for (int n = c == '\t' ? 4 : 1; n--;)
					say(0xa0);
			return;
		}
	}
	if (before != ' ' && before != '\n')
		m.now[page.n++] = ' ';
}

PART(PAGES) static void say(uint32_t c)
{
	static const char apart[7][4] CONST(PAGES) = { "ff", "fi", "fl", "ffi", "ffl", "st", "st" };
	static const char symbols[] CONST(PAGES) = "\xb7•\xa7▪\xd8➢\xfc✓\xe0→\x2d−";
	HERE(PAGES);
	if (page.quiet)
		return;
	if (page.n > PARA - 8)
		make_place();
	if (c - '!' < 94) { /* most are like this, and for those it has to be quick */
		m.now[page.n++] = (char)c;
		return;
	}
	if (is_blank(c)) {
		say_blank(c);
		return;
	}
	if (c < ' ' || c - 0x7f < 33 || c - 0xd800 < 0x2100 || c == 0xfeff || c - 0xfff9 < 7)  {
		const char *s = symbols;
		for (; *s && (uint32_t)(uint8_t)*s + 0xf000 != c; g_next(&s))
			s++;
		if (!*s)
			return;
		s++;
		c = g_next(&s);
	}
	if (c - 0xfb00 < 7)
		tell(apart[c - 0xfb00]);
	else
		page.n = (uint16_t)put_utf8(m.now, page.n, PARA, c);
}

/* ---------- elements ---------- */

/* Is one of these in there, not as a part of another word? "this\0" "that\0" */
SHARED static int has_word(const char *s, const char *words)
{
	SHARED_HERE();
	for (; *words; words += strlen(words) + 1)
		for (const char *p = s; (p = find_in(p, words)); p++)
			if ((p == s || !is_plain(p[-1])) && !is_plain(p[strlen(words)]))
				return 1;
	return 0;
}

/* "number", "-nums" or so is there */
ALSO(PAGES) static int says_number(const char *s)
{
	static const char number[] CONST(PAGES) = "number\0num\0no\0";
	s += *s == '-';
	for (const char *n = number; *n; n += strlen(n) + 1)
		if (find_in(s, n) == s && !is_plain(s[strlen(n) + (s[strlen(n)] == 's')]))
			return 1;
	return 0;
}

/* Some books have the numbers of the pages and lines of the printed one in their text */
ALSO(PAGES) static int of_print(const char *s)
{
	static const char what[] CONST(PAGES) = "page\0line\0verse\0l\0";
	if (has_word(s, "pagebreak\0pg-boilerplate\0noprint\0"))
		return 1;
	for (const char *w = what; *w; w += strlen(w) + 1)
		for (const char *p = s; (p = find_in(p, w)); p++)
			if ((p == s || !is_plain(p[-1])) && says_number(p + strlen(w)))
				return 1;
	return 0;
}

ALSO(PAGES) static void squeezed(char *s) /* small letters, and no blanks */
{
	char *to = s;
	for (; *s; s++)
		if (*s != ' ')
			*to++ = (char)((unsigned)*s - 'A' < 26 ? *s + 32 : *s);
	*to = 0;
}

PART(PAGES) static void on_key(void)
{
	HERE(PAGES);
	const char *k = mark.key;
	char *v = m.value;
	if (!*k) { /* another element */
		memset(&page, 0, offsetof(__typeof__(page), level));
		const char *e = elements;
		while (*e && !is(e + 1, mark.name))
			e += strlen(e) + 1;
		page.what = *e == '-' ? 0 : *e;
		if (mark.name[0] == 'h' && (unsigned)mark.name[1] - '1' < 6 && !mark.name[2])
			page.what = 'H';
		if (page.what == 'S')
			page.hidden = 1;
	} else if (is(k, "id") || (page.what == 'L' && is(k, "name"))) {
		if (*v)
			page.id = sum_on(page.sum, v, 0);
	} else if (is(k, "hidden")) {
		page.hidden = 1;
	} else if (is(k, "aria-hidden")) {
		page.hidden |= is(v, "true") && page.what != 'L';
	} else if (is(k, "style")) {
		squeezed(v);
		page.hidden |= find_in(v, "display:none") != 0;
		page.bare |= find_in(v, "list-style:none") || find_in(v, "list-style-type:none");
	} else if (is(k, "class") || is(k, "role") || is(k, "epub:type") || is(k, "type") || is(k, "rel")) {
		page.type = is(k, "type") && !v[1] ? *v : page.type;
		for (char *s = v; *s; s++)
			*s = (char)((unsigned)*s - 'A' < 26 ? *s + 32 : *s);
		if (*k != 'c') {
			page.sure |= find_in(v, "noteref") || has_word(v, "note\0");
			page.back |= find_in(v, "backlink") != 0;
		}
		page.hidden |= (*k != 't' || k[1] != 'y') && is(k, "rel") == 0 && of_print(v);
	} else if (is(k, "start") || is(k, "value")) {
		int less = *v == '-', n = 0;
		for (v += less; is_digit(*v) && n < 100000; v++)
			n = n * 10 + *v - '0';
		if (!*v) {
			page.number = less ? -n : n;
			page.count = 1;
		}
	} else if (page.what == 'G' && is(k, "alt")) { /* the first letter of a chapter, or its title */
		const char *s = v;
		uint32_t c = g_letter(&s);
		int n = (int)strlen(v);
		if ((c && !*s && is_letter(c)) || (page.level && letters_in(v, v + n) <= HEADING && (n < 5 || (v[n - 4] != '.' && v[n - 5] != '.'))))
			tell(v);
	} else if (page.what == 'L' && (is(k, "href") || is(k, "xlink:href") || is(k, "l:href"))) {
		char *part = strchr(v, '#'), *colon = strchr(v, ':');
		if (colon && (!part || colon < part)) /* out into the world */
			return;
		page.link = part ? 2 : *v != 0;
		if (part) {
			*part++ = 0;
			plain_path(part);
			page.target = sum_on(*v ? sum_on(sum_on(SUM, inside(m.base, v), 1), "#", 0) : page.sum, part, 0);
		}
	}
}

/* A number as letters: i, ii, iii; or a, b... z, aa. Returns where they end */
ALSO(PAGES) static char *as_roman(char *to, const char *end, int n)
{
	static const struct { short v; char s[3]; } roman[] CONST(PAGES) = {
		{ 1000, "m" }, { 900, "cm" }, { 500, "d" }, { 400, "cd" }, { 100, "c" }, { 90, "xc" }, { 50, "l" }, { 40, "xl" },
		{ 10, "x" }, { 9, "ix" }, { 5, "v" }, { 4, "iv" }, { 1, "i" }
	};
	for (int i = 0; i < 13; i++)
		for (; n >= roman[i].v && to < end; n -= roman[i].v)
			for (const char *s = roman[i].s; *s; s++)
				*to++ = *s;
	return to;
}

ALSO(PAGES) static char *as_letters(char *to, int n)
{
	char back[8];
	int k = 0;
	for (; n; n = (n - 1) / 26)
		back[k++] = (char)('a' + (n - 1) % 26);
	while (k)
		*to++ = back[--k];
	return to;
}

/* What stands before an entry of a list */
ALSO(PAGES) static void point_of(void)
{
	static const char points[3][4] CONST(PAGES) = { "•", "–", "·" };
	int at = page.lists < WITHIN ? page.lists - 1 : WITHIN - 1, round = 0;
	char *to = page.point;
	*to = 0;
	if (at >= 0 && page.list[at].kind != 'M') {
		int n = page.count ? page.number : page.list[at].number, type = page.list[at].type;
		page.list[at].number = n + 1;
		if (page.list[at].bare)
			return;
		if ((type | 32) == 'i' && n > 0 && n < 4000) {
			to = as_roman(to, page.point + sizeof(page.point) - 4, n);
		} else if ((type | 32) == 'a' && n > 0) {
			to = as_letters(to, n);
		} else {
			tr_num(to, "_", (uint32_t)(n < 0 ? -n : n));
			to += strlen(to);
			type = 'a';
		}
		for (char *s = page.point; !(type & 32) && s < to; s++)
			*s &= ~32;
		strcpy(to, ". ");
		return;
	}
	if (at >= 0 && page.list[at].bare)
		return;
	for (int i = at; i >= 0 && i > at - 3; i--)
		round += page.list[i].kind == 'M';
	strcpy(to, points[round > 0 ? round - 1 : 0]);
	strcpy(to + strlen(to), " ");
}

ALSO(PAGES) static void pop(void);

/* What an element is for the letters in it. e: what its end has to know */
ALSO(PAGES) static void comes_in(int what, struct element *e)
{
	switch (what) {
	case 'K':
		m.now[page.n++] = '\n';
		break;
	case 'R':
		end();
		space(2);
		break;
	case 'H':
		page.level = (uint8_t)(mark.name[1] - '0');
		page.point[0] = 0;
		break;
	case 'M':
	case 'O':
		if (page.lists++ < WITHIN) {
			page.list[page.lists - 1].kind = (char)what;
			page.list[page.lists - 1].type = page.type;
			page.list[page.lists - 1].bare = page.bare;
			page.list[page.lists - 1].number = page.count ? page.number : 1;
		}
		break;
	case 'I':
		point_of();
		break;
	case 'E':
		page.pre++;
		break;
	case 'U':
		page.raised++;
		break;
	case 'Q':
		say(0x201c);
		break;
	case 'Y':
		say('(');
		break;
	case 'L':
		e->state = page.link | (page.sure ? SURE : 0) | (page.back ? BACK : 0);
		e->sum = page.target;
		break;
	case 'T':
		e->state |= page.row ? WITHIN_ROW : 0;
		cells_over(0);
		page.row = 1;
		page.cells = 0;
		break;
	case 'C':
		page.filled = 0;
	}
}

/* Nothing in these is for a reader, whatever it looks like */
ALSO(PAGES) static int is_raw(void) { return is(mark.name, "script") || is(mark.name, "style"); }

PART(PAGES) static void on_begin(void)
{
	HERE(PAGES);
	int what = page.what, is_block = what && !strchr("KGLVUDQYRS", what);
	struct element e = { .name = (uint16_t)sum_on(SUM, mark.name, 0), .what = (char)what };
	mark.raw = !mark.alone && is_raw();
	if (page.quiet || page.hidden) {
		e.state = QUIET;
		page.quiet++;
	} else {
		if (page.depth && m.open[page.depth - 1].name == e.name && (is(mark.name, "p") || (what && strchr("ITC", what))))
			pop(); /* it was not said that the one before ends */
		if (is_block)
			end();
		if (page.id) {
			put_name('i', is_block ? HAS_END : 0, page.id);
			e.state |= is_block ? SPAN : 0;
			e.sum = page.id;
			page.last = page.id;
			page.last_at = page.n;
		}
		if (page.n > PARA - 8) /* a new line, or a link without words, takes some, too */
			make_place();
		e.from = page.n;
		e.nth = page.nth;
		comes_in(what, &e);
	}
	if (what && strchr("KRGV", what)) { /* nothing is in these */
		page.quiet -= e.state == QUIET;
		return;
	}
	if (page.depth == DEPTH) { /* the outermost one is forgotten: nothing that counts is that far out */
		page.quiet -= m.open[0].state == QUIET;
		memmove(m.open, m.open + 1, --page.depth * sizeof(e));
	}
	m.open[page.depth++] = e;
}

/* What is to be read in a link, without marks, and raised figures as usual ones. label: LABEL bytes. 1 = there were some of these */
#define LABEL 24
ALSO(PAGES) static int label_of(const char *s, const char *end, char *label)
{
	char *to = label;
	int raised = 0;
	while (s < end) {
		const char *p = s;
		int empty = empty_at(s);
		if (*s == MARK || *s == MARK_END || empty) {
			s += *s == MARK ? MARK_BYTES : empty ? empty : 1;
			if (empty && to > label && s < end)
				to += put_utf8(to, 0, (int)(label + LABEL - to), ' ');
			continue;
		}
		uint32_t c = g_next(&p), is = c == 0xb9 ? '1' : c - 0xb2 < 2 ? c - 0xb0 + '0' : c - 0x2070 < 10 ? c - 0x2070 + '0' : c;
		raised |= is != c;
		to += put_utf8(to, 0, (int)(label + LABEL - to), is);
		s = p;
	}
	*to = 0;
	return raised;
}

/* Is that the sign of a note: a number, up to four signs, a Roman number, or a letter, perhaps in brackets? It begins at *from; returns where it ends, or 0 */
ALSO(PAGES) static const char *sign_in(const char *label, const char **from)
{
	const char *s = label + (*label && strchr("[({", *label)), *stop, *colon = 0;
	*from = s += *s == ' ';
	for (stop = s; is_digit(*stop) || (*stop == ':' && stop > s && !colon && is_digit(stop[1]) && (colon = stop)); stop++) /* 3:1, the first one of page 3 */
		;
	int is = stop > s && (colon ? colon : stop) < s + 5 && (!colon || stop < colon + 5);
	if (!is) {
		for (stop = s; *stop && stop < s + 12;) {
			const char *p = stop;
			uint32_t c = g_next(&p);
			if (c != '*' && c - 0x2020 > 1 && c != 0xa7 && c != 0xb6)
				break;
			stop = p;
		}
		is = stop > s;
	}
	if (!is) {
		for (stop = s; *stop && strchr("ivxl", *stop); stop++)
			;
		is = stop > s && stop < s + 7 && ((unsigned)*stop | 32) - 'a' >= 26;
	}
	if (!is) {
		stop = s + 1;
		is = ((unsigned)*s | 32) - 'a' < 26;
	}
	s = stop + (is && *stop == ' ');
	if (is) {
		s += *s && strchr("])}", *s);
		s += *s == '.' || *s == ':';
		is = !*s;
	}
	return is ? stop : 0;
}

/* Does it say that it leads back: nothing but arrows, or "Back", or nothing at all? */
ALSO(PAGES) static int says_back(const char *label)
{
	static const char ways[] CONST(PAGES) = "↩↑←⤴⏎⬆^\ufe0e\ufe0f[](){}. ", words[][12] CONST(PAGES) = { "BACK", "RETURN", "ZURUCK", "RETOUR", "НАЗАД" };
	const char *p = label;
	uint32_t d = 1;
	while (*p && d) {
		const char *w = ways;
		uint32_t c = g_next(&p);
		while ((d = g_next(&w)) && d != c)
			;
	}
	int is = d != 0;
	for (int i = 0; i < 5; i++) {
		const char *a = label, *b = words[i];
		while (*b && g_letter(&a) == g_next(&b))
			;
		is |= !*b && !*a;
	}
	return is;
}

/* A link to a place in the book, if there is little to be read in it, may lead to a note, or back from one. That is seen when all has been read: until then
 * a mark stands there. */
ALSO(PAGES) static void link_over(const struct element *e)
{
	char label[LABEL], *to = m.now + e->from, *end = m.now + page.n;
	const char *s = label, *stop;
	uint32_t n = letters_in(to, end);
	if (e->nth != page.nth || e->from > page.n || e->from < page.held)
		return;
	if ((e->state & 3) != 2 || n > 20) {
		page.linked += e->state & 3 ? n : 0;
		return;
	}
	int raised = label_of(to, end, label) | (page.raised > 0), back = e->state & BACK, full = strlen(label) == LABEL - 1;
	stop = full ? 0 : sign_in(label, &s);
	if (!stop) {
		back |= says_back(label);
		for (stop = label + strlen(label); stop > s && strchr("[](){}.: ", stop[-1]); stop--)
			;
		if (full || (!back && !((raised || e->state & SURE) && n < 12))) {
			page.linked += n;
			return;
		}
	}
	page.n = e->from;
	*to++ = MARK;
	*to++ = back ? '0' : e->state & SURE ? '3' : (char)('1' + raised);
	for (int i = 0; i < 6; i++)
		*to++ = (char)('0' + (e->sum >> i * 6 & 63));
	if (!back)
		while (s < stop)
			*to++ = *s++;
	*to++ = MARK_END;
	page.n = (uint16_t)(to - m.now);
}

/* Raised and lowered numbers have letters of their own */
ALSO(PAGES) static void raised_over(const struct element *e)
{
	char *s = m.now + e->from, *end = m.now + page.n, text[40];
	int up = e->what == 'U', n = 0, other = 0;
	page.raised = (uint8_t)(page.raised - up);
	if (e->nth != page.nth || e->from < page.held || end <= s || end > s + 24 || letters_in(s, end) >= 12)
		return;
	while (end > s && end[-1] == ' ')
		end--;
	for (; s < end; s++) {
		static const char signs[] CONST(PAGES) = "+-=()ni";
		const char *k = strchr(signs, *s);
		uint32_t c = 0;
		if (*s == MARK || (((unsigned)*s | 32) - 'a' < 26 && !(up && k)))
			return;
		if (is_digit(*s))
			c = up && (unsigned)*s - '1' < 3 ? *s == '1' ? 0xb9 : (uint32_t)*s + 0x80 : (up ? 0x2070 : 0x2080) + (uint32_t)(*s - '0');
		else if (k && k < signs + (up ? 7 : 5))
			c = *k == 'i' ? 0x2071 : (up ? 0x207a : 0x208a) + (uint32_t)(k - signs);
		other |= c != 0;
		if (c)
			n = put_utf8(text, n, sizeof(text), c);
		else
			text[n++] = *s;
	}
	if (!other)
		return;
	memcpy(m.now + e->from, text, (size_t)n);
	page.n = (uint16_t)(e->from + n);
}

ALSO(PAGES) static void pop(void)
{
	struct element e = m.open[--page.depth];
	if (e.state == QUIET) {
		page.quiet--;
		return;
	}
	int is_block = e.what && !strchr("LUDQY", e.what);
	if (e.what == 'E')
		page.pre--;
	if (is_block)
		end();
	switch (e.what) {
	case 'H':
		page.level = 0;
		break;
	case 'M':
	case 'O':
		page.lists--;
		/* fall through */
	case 'I':
		page.point[0] = 0;
		break;
	case 'U':
	case 'D':
		raised_over(&e);
		break;
	case 'Q':
		say(0x201d);
		break;
	case 'Y':
		say(')');
		break;
	case 'L':
		link_over(&e);
		break;
	case 'T':
		cells_over(page.row == 1 && page.cells > 1 && letters_in(m.now, m.now + page.held) < 400);
		page.row = e.state & WITHIN_ROW ? 2 : 0;
	}
	if ((e.state & SPAN) && page.nth - e.nth - 1u < 40) {
		put_name('e', 0, e.sum);
		above_links();
	}
}

PART(PAGES) static void on_end(void)
{
	HERE(PAGES);
	uint16_t name = (uint16_t)sum_on(SUM, mark.name, 0);
	int i = page.depth;
	if (mark.raw && !is_raw())
		return;
	mark.raw = 0;
	while (i && m.open[i - 1].name != name)
		i--;
	while (i && page.depth >= i)
		pop();
}

static const struct listener of_pages CONST(PAGES) = { on_key, on_begin, on_end, say };

/* A page begins: m.base is its path */
PART(PAGES) static void page_begins(void)
{
	HERE(PAGES);
	int nth = page.nth, space = page.space;
	memset(&page, 0, sizeof(page));
	page.nth = (uint16_t)(nth + 1);
	page.space = (uint8_t)space;
	page.sum = sum_on(sum_on(SUM, m.base, 1), "#", 0);
	page.list_at = job.draft_at;
	put_name('i', NEW_PAGE, page.sum);
}

/* It is over. Most of it is links: that is a list of contents, and goes, but for what stands above it. All stays if there is a text in between */
PART(PAGES) static void page_ends(void)
{
	HERE(PAGES);
	while (page.depth)
		pop();
	end();
	if (page.links * 10 > page.of_page * 7 && page.tells < 300) {
		draft_back(page.list_at);
		put_name('i', LINKS, page.sum);
	}
}
