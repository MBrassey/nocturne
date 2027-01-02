/* Puts the book in order, once all of it is in the draft: what its chapters are, as the list of contents has them; which headings are only names below
 * another one, or stand there twice; and what nobody needs, such as a second list of contents and the title on the first pages. For epubapp.c. The same as
 * by_contents(), names(), without_contents(), followed() and assembled() in tools/book.py. */

/* ---------- the tables ---------- */

static ALWAYS struct key *key(uint32_t i) { return (struct key *)(void *)m.o.room[i / 64] + i % 64; }
static ALWAYS struct found *found(uint32_t i) { return (struct found *)(void *)m.o.room[m.o.keys / 64 + i / 42] + i % 42; }
static ALWAYS struct head *head(uint32_t i) { return (struct head *)(void *)m.o.room[m.o.keys / 64 + m.o.founds / 42 + i / 25] + i % 25; }

/* How many headings have this sum: not more than that. Without it each of them, and each line of the text, would have to be compared with all. names() counts
 * them where the draft was written from: nobody needs that until the text is written */
#define LIKE(sum) out[(sum) % sizeof(out)]

/* The key with this sum, or an empty one for it; 0 = there is none, or no more room */
static struct key *key_of(uint32_t sum, int make)
{
	uint32_t i = sum % m.o.keys;
	for (; key(i)->sum; i = i + 1 < m.o.keys ? i + 1 : 0)
		if (key(i)->sum == sum)
			return key(i);
	if (!make || m.o.nkeys * 8 > m.o.keys * 7)
		return 0;
	m.o.nkeys++;
	key(i)->sum = sum;
	return key(i);
}

static uint32_t sum_in(const char *s) /* the other way of sum_text() */
{
	uint32_t sum = 0;
	for (int i = SUM_BYTES; i--;)
		sum = sum << 6 | (uint32_t)(s[i] - '0');
	return sum;
}

static int is_text(int kind) { return kind == 'p' || kind == 'h'; }

/* A note stands behind the paragraph that leads to it, and not here: where the draft goes on then. at: the piece with its name; next: the one after it */
static uint32_t past_note(uint32_t at, const struct piece *p, uint32_t next)
{
	const struct key *k = p->kind == 'i' ? key_of(p->sum, 0) : 0;
	if (!k || (k->at & ~(3u | PRINTED)) != at || !(k->at & 2))
		return next;
	uint32_t sum = p->sum, all = k->at & 1;
	for (int i = 0; i < 40 && next < job.draft_at && !failed; i++) {
		p = piece(&m.near, next);
		next = after(next, p);
		if (all ? p->kind == 'e' && p->sum == sum : is_text(p->kind) && !(p->level & GOES_ON))
			break;
	}
	return next;
}

/* ---------- letters ---------- */

/* What counts when two titles are compared: capitals without accents, and no signs. Returns how many. What is longer than LONG is cut off, and what is
 * behind a zero: g_letter() does not go past that */
ALSO(ORDER) static uint32_t letters_of(uint16_t *to, const char *s, const char *end)
{
	uint32_t n = 0;
	while (s < end && *s && n < LONG) {
		if (*s == MARK) {
			s += MARK_BYTES;
			continue;
		}
		uint32_t c = g_letter(&s);
		if (is_letter(c))
			to[n++] = (uint16_t)c;
	}
	return n;
}

ALSO(ORDER) static uint32_t sum_letters(uint32_t h, const uint16_t *s, uint32_t n)
{
	while (n--)
		h = (h ^ *s++) * 16777619;
	return h;
}

ALSO(ORDER) static uint32_t sum_words(const char *s, const char *end) { return sum_letters(SUM, m.o.b, letters_of(m.o.b, s, end)); }

/* Words in many languages, each as g_letter() has it. Which of the list does the text begin with? How many bytes long it is there; 0 = with none.
 * Nearly always the first letter is another one, and g_letter() takes long for some, as for a quotation mark: so that is looked at once */
ALSO(ORDER) static int begins_with(const char *s, const char *end, const char *list)
{
	const char *behind = s;
	uint32_t first = s < end ? g_letter(&behind) : 0;
	for (; *list; list += strlen(list) + 1) {
		const char *p = behind, *w = list, *q, *v;
		if (g_letter(&w) != first)
			continue;
		for (q = p, v = w; *w && p < end && g_letter(&q) == g_letter(&v); p = q, w = v)
			;
		q = p;
		if (!*w && (p >= end || !is_letter(g_letter(&q))))
			return (int)(p - s);
	}
	return 0;
}

static const char chapter_words[] CONST(ORDER) =
	"CHAPTER\0CHAPITRE\0KAPITEL\0CAPITULO\0CAPITOLO\0PART\0BOOK\0TEIL\0PARTIE\0PARTE\0BUCH\0LIVRE\0LIBRO\0LIVRO\0VOLUME\0BAND\0HOOFDSTUK\0ROZDZIAŁ\0ГЛАВА\0"
	"ЧАСТЬ\0SCENE\0ACT\0CANTO\0LETTER\0STORY\0LESSON\0SECTION\0KAPITLET\0KAPITTEL\0KAPITULLI\0CAPITOL\0CAPITOLUL\0KAPITOLA\0KAPITULA\0POGLAVLJE\0РОЗДІЛ\0"
	"РАЗДЕЛ\0ΚΕΦΑΛΑΙΟ\0BOLUM\0LUKU\0FEJEZET\0PEATUKK\0NODALA\0SKYRIUS\0BAB\0CHUONG\0KABANATA\0AKT\0ACTE\0ACTO\0ATTO\0CHANT\0GESANG\0THEIL\0DEEL\0DEL\0"
	"CZESC\0CAST\0ЧАСТИНА\0ΜΕΡΟΣ\0KISIM\0OSA\0RESZ\0PHAN\0LIBER\0BOEK\0BOK\0KSIEGA\0KNIHA\0КНИГА\0TOME\0TOMO\0TOM\0ТОМ\0SZENE\0ESCENA\0SCENA\0ABSCHNITT\0"
	"ARTICLE\0ARTIKEL\0";

/* "5.", "XIV" or "iv)": the end of it, or 0 */
ALSO(ORDER) static const char *numeral(const char *s, const char *end)
{
	const char *p = s;
	while (p < end && is_digit(*p))
		p++;
	if (p == s)
		while (p < end && strchr(WORD(ORDER, "IVXLCDMivxlc"), *p) && ((*p ^ *s) & 32) == 0)
			p++;
	return p == s || p > s + 8 || (is_digit(*s) && p > s + 4) || (p < end && (is_plain(*p) || (*p & 0x80))) ? 0 : p;
}

ALSO(ORDER) static int no_letters(const char *s, const char *end) { return !letters_of(m.o.b, s, end); }

/* What comes behind blanks and the beginning of a link */
ALSO(ORDER) static const char *without_marks(const char *s, const char *end)
{
	while (s < end && (*s == ' ' || *s == MARK))
		s += *s == MARK ? MARK_BYTES : 1;
	return s;
}

/* A heading that wants a name: "Chapter 5", "5.", "The First Part", or the same in Chinese */
ALSO(ORDER) static int wants_name(const char *s, const char *end)
{
	const char *p;
	int n;
	s = without_marks(s, end);
	if ((n = begins_with(s, end, chapter_words)) && letters_in(s + n, end) <= 20)
		return 1;
	if ((p = numeral(s, end)) && no_letters(p, end))
		return 1;
	if (end - s > 6 && !memcmp(s, "第", 3)) {
		static const char what[] CONST(ORDER) = "章回节節卷部話话";
		for (p = s + 3; p + 3 <= end && p < s + 27; p += 3)
			for (const char *w = what; *w; w += 3)
				if (!memcmp(p, w, 3))
					return p > s + 3 && no_letters(p + 3, end);
		return 0;
	}
	p = s + begins_with(s, end, "THE\0");
	p += p > s && p < end && *p == ' ';
	while (p < end && (is_plain(*p) || *p == '-' || *p & 0x80)) /* one word */
		p++;
	return p > s && p < end && *p == ' ' && (n = begins_with(p + 1, end, chapter_words)) && no_letters(p + 1 + n, end);
}

/* ---------- the title ---------- */

/* The small letter to a capital, of Latin, Greek and Cyrillic. It takes as many bytes. */
ALSO(ORDER) static uint32_t lower(uint32_t c)
{
	if (c - 'A' < 26 || (c - 0xc0 < 31 && c != 0xd7) || c - 0x391 < 25 || c - 0x410 < 32)
		return c + 32;
	if (c - 0x400 < 16)
		return c + 80;
	return c - 0x100 < 0x80 ? c + ((c ^ (c - 0x139 < 16 || c >= 0x179)) & 1 ? 0 : c != 0x178) : c;
}

/* At least six letters, and no small one among them */
static ALWAYS int all_capitals(const char *s)
{
	uint32_t many = 0;
	while (*s) {
		const char *same = s;
		uint32_t c = g_next(&s), up = g_letter(&same);
		if (!is_letter(up) || is_digit((int)up))
			continue;
		if (ff_wtoupper(c) != c)
			return 0;
		many++;
	}
	return many >= 6;
}

/* One word gets small letters, but for its first one. all: that one, too */
static ALWAYS void calm_word(char *p, const char *end, int all)
{
	int inner = 0;
	while (p < end) {
		const char *next = p, *same = p;
		uint32_t c = g_next(&next);
		if (is_letter(g_letter(&same))) {
			if (inner || all)
				put_utf8(p, 0, 8, lower(c));
			inner = 1;
		} else { /* Alice's, O'Brien */
			inner = (c == '\'' || c == 0x2019) && letters_of(m.o.b, next, end) < 3;
		}
		p += next - p;
	}
}

/* THE SEA ROAD is The Sea Road on a small display. */
ALSO(ORDER) static void in_calm(char *s)
{
	static const char minor[] CONST(ORDER) =
		"VON\0VAN\0DER\0DEN\0DE\0LA\0LE\0DU\0DI\0DA\0DEL\0DOS\0Y\0E\0AF\0AV\0OF\0A\0AN\0AND\0THE\0IN\0ON\0AT\0TO\0FOR\0FROM\0WITH\0BY\0OR\0UND\0IM\0AM\0"
		"ZUM\0ZUR\0DEM\0DES\0DAS\0DIE\0ET\0LES\0EN\0UN\0UNE\0EL\0LOS\0LAS\0IL\0LO\0I\0O\0OCH\0OG\0";
	if (!all_capitals(s))
		return;
	for (char *w = s, *e; *w; w = e + (*e == ' ')) {
		for (e = w; *e && *e != ' '; e++)
			;
		const char *roman = numeral(w, e);
		if (!roman || !no_letters(roman, e))
			calm_word(w, e, w > s && begins_with(w, e, minor) == e - w);
	}
}

/* The names in it add up to the same in any order, and with any signs between them: "Fallow, Edda" is "Edda Fallow" */
ALSO(ORDER) static uint32_t names_in(const char *s, const char *end)
{
	uint32_t sum = 0;
	for (const char *e; s < end; s = e + 1) {
		for (e = s; e < end && *e != ' '; e++)
			;
		sum += sum_letters(0, m.o.b, letters_of(m.o.b, s, e));
	}
	return sum;
}

/* The name of a file often tells the author as well, and so do some titles: "Title - Author" or "Author - Title". He stands below the title already */
ALSO(ORDER) static void only_title(char *t, const char *author)
{
	uint32_t who = names_in(author, author + strlen(author));
	char *end = t + strlen(t);
	for (char *s = t; who && (s = strchr(s, ' ')); s++) {
		if (s[1] != '-' || s[2] != ' ')
			continue;
		if (names_in(s + 3, end) == who) {
			*s = 0;
			return;
		}
		if (names_in(t, s) == who) {
			memmove(t, s + 3, (size_t)(end - s) - 2);
			return;
		}
	}
}

/* Title and author, as they are to be shown, and what tells them again on the first pages */
PART(ORDER) static void titles(void)
{
	HERE(ORDER);
	struct order *o = &m.o;
	const struct piece *p;
	char *t = o->title, *w = o->author;
	*t = *w = 0;
	for (uint32_t at = 0; at < job.pages_at; at = after(at, p)) {
		p = piece(&m.near, at);
		if (failed)
			return;
		if (p->kind != 't' && p->kind != 'a')
			continue;
		char *to = p->kind == 't' ? t : w;
		uint32_t n = strlen(to), k = p->bytes;
		if (n + k + 3 > sizeof(o->title))
			continue;
		if (n) {
			strcpy(to + n, ", ");
			n += 2;
		}
		memcpy(to + n, p->text, k);
		to[n + k] = 0;
	}
	uint32_t n = strlen(t);
	while (n && strchr(WORD(ORDER, " :*-,;"), t[n - 1]))
		n--;
	t[n] = 0;
	if (!n)
		book_name(t, sizeof(o->title), file_name);
	only_title(t, w);
	in_calm(t);
	o->own[0] = sum_words(t, t + strlen(t));
	const char *colon = strchr(t, ':');
	o->own[1] = colon ? sum_words(t, colon) : o->own[0];
	char *first = strchr(w, ' '), *last = strrchr(w, ' ');
	o->own[2] = no_letters(w, w + strlen(w)) ? 0 : sum_words(w, w + strlen(w));
	o->own[3] = first ? sum_letters(sum_words(w, first), o->b, letters_of(o->b, last, last + strlen(last))) : 0;
}

ALSO(ORDER) static int of_book(uint32_t sum, uint32_t n)
{
	const struct order *o = &m.o;
	return n && (sum == o->own[0] || sum == o->own[1] || sum == o->own[2] || sum == o->own[3]);
}

/* A line on the first pages that says nothing about the story: the title, who has written it, the edition, who has typed the text */
ALSO(ORDER) static int is_idle(const char *s, const char *end)
{
	static const char by[] CONST(ORDER) = "BY\0VON\0PAR\0DE\0DI\0DOOR\0AV\0AF\0PRZEZ\0AUTOR\0AUTHOR\0POR\0WRITTEN\0АВТОР\0";
	static const char editions[] CONST(ORDER) =
		"EDITION\0AUSGABE\0AUFLAGE\0EDICION\0EDIZIONE\0EDICAO\0UITGAVE\0WYDANIE\0UPPLAGA\0UDGAVE\0ИЗДАНИЕ\0";
	static const char typed[] CONST(ORDER) = "PRODUCED\0PREPARED\0TRANSCRIBED\0SCANNED\0TYPED\0DIGITIZED\0DIGITISED\0E-TEXT\0ETEXT\0";
	struct order *o = &m.o;
	uint32_t n = letters_of(o->b, s, end), words = 0;
	if (of_book(sum_letters(SUM, o->b, n), n))
		return 1;
	const char *p = s;
	for (int k; (k = begins_with(p, end, by)); words++) /* written by */
		for (p += k; p < end && *p == ' '; p++)
			;
	if (words) {
		n = letters_of(o->b, p, end);
		if (!n)
			return 2;
		words = letters_of(o->a, o->author, o->author + strlen(o->author));
		if (words && n - words < 14 && !memcmp(o->b, o->a, words * 2))
			return 1;
	}
	int typist = begins_with(s, end, typed) && letters_in(s, end) < 300;
	for (p = s, words = 0; p < end && words < 7; p++) /* a sentence may have these words, too, but later */
		if (p == s || p[-1] == ' ') {
			if (typist ? words && begins_with(p, end, WORD(ORDER, "BY\0FROM\0")) : words < 4 && begins_with(p, end, editions) && letters_in(p, end) < 30)
				return 1;
			words++;
		}
	return 0;
}

/* ---------- places, and the list of contents ---------- */

/* A table is full. Beside a song there is less room: then that has to wait, and all this begins again */
PART(ORDER) static void order_begins(uint32_t rooms)
{
	HERE(ORDER);
	struct order *o = &m.o;
	uint32_t for_founds = job.entries / 42 + 1, for_heads = (job.entries + job.titles) / 25 + 1, for_keys;
	if (for_founds > rooms / 3)
		for_founds = rooms / 3;
	if (for_heads > rooms / 2 || job.titles < 2)
		for_heads = rooms / 2;
	for_keys = rooms - for_founds - for_heads; /* the notes get what is left */
	o->keys = for_keys * 64;
	o->founds = for_founds * 42;
	o->heads = for_heads * 25;
	for (uint32_t i = 0; i < for_keys; i++)
		memset(o->room[i], 0, SLAB);
	titles();
	o->unknown = NONE;
	o->at = job.lists_at;
}

/* Which places something leads to, and where they are: goes through all pieces. 1 = all is done */
PART(ORDER) static int gather(void)
{
	HERE(ORDER);
	struct order *o = &m.o;
	for (int i = 0; i < 24 && !failed; i++) {
		if (o->at >= job.draft_at) {
			o->at = job.lists_at;
			return 1;
		}
		const struct piece *p = piece(&m.near, o->at);
		const char *s = p->text, *end = s + p->bytes;
		struct key *k;
		if (p->kind == 'C' && key_of(p->sum, 1))
			key_of(sum_in(s), 1);
		if (p->kind == 'i' && (k = key_of(p->sum, 0))) {
			if (p->level & LINKS)
				k->at |= k->at != 0; /* what else leads to this page led into the list */
			else if (!k->at)
				k->at = o->at | (p->level & HAS_END);
		}
		if (is_text(p->kind) && p->level & MARKED_)
			for (; (s = next_of(s, MARK, end)); s += MARK_BYTES)
				if (s[1] != '0')
					key_of(sum_in(s + 2), 1);
		o->at = after(o->at, p);
	}
	return 0;
}

/* Do these letters begin with those, or end with them? */
ALSO(ORDER) static int begins(const uint16_t *a, uint32_t n, const uint16_t *b, uint32_t k) { return n >= k && !memcmp(a, b, k * 2); }
ALSO(ORDER) static int ends(const uint16_t *a, uint32_t n, const uint16_t *b, uint32_t k) { return n >= k && !memcmp(a + n - k, b, k * 2); }

ALSO(ORDER) static int is_found(uint32_t at)
{
	for (uint32_t i = m.o.nfound; i--;)
		if (found(i)->at == at && found(i)->how != COMES_BEFORE)
			return 1;
	return 0;
}

ALSO(ORDER) static void add_found(uint32_t at, uint32_t entry, int listed, int how)
{
	if (m.o.nfound < m.o.founds)
		*found(m.o.nfound++) = (struct found){ at, entry, (uint8_t)(listed < 15 ? listed : 15), (uint8_t)how, 0 };
}

/* Titles that programs make up */
ALSO(ORDER) static int says_nothing(const uint16_t *a, uint32_t n, const char *s, const char *end)
{
	static const char what[] CONST(ORDER) = "START\0STARTREADING\0BEGINREADING\0COMMENCERLALECTURE\0TEXT\0UNTITLED\0UNKNOWN\0COVER\0TITLEPAGE\0SECTION\0PART\0";
	uint32_t digits = 0, i;
	while (digits < n && is_digit(a[n - 1 - digits]))
		digits++;
	if (end - s > 4 && (!memcmp(end - 4, "html", 4) || !memcmp(end - 4, ".htm", 4) || !memcmp(end - 4, ".xml", 4)))
		return 1;
	for (const char *w = what; *w; w += strlen(w) + 1) {
		for (i = 0; w[i] && i < n - digits && w[i] == a[i]; i++)
			;
		if (!w[i] && i == n - digits)
			return *w == 'S' && w[1] == 'E' ? 1 : *w == 'P' ? digits > 2 : !digits;
	}
	return 0;
}

/* What the text of a piece has to do with the title in o->a, of n letters */
struct like {
	int is, same, number; /* a part of it, or the other way round; all of it; a number: "5", where the list says "Chapter 5: ..." */
	uint32_t to;          /* of a part: that ends before this letter */
};
static ALWAYS struct like likeness(const struct piece *p, uint32_t n)
{
	struct order *o = &m.o;
	const char *s = p->text, *end = s + p->bytes, *bare = without_marks(s, end), *rest = numeral(bare, end);
	int head = p->kind == 'h', number = head && rest && end - rest < 3;
	uint32_t k = letters_of(o->b, s, end), i = 0;
	if (number)
		for (; i + k <= n && !begins(o->a + i, n - i, o->b, k); i++)
			;
	int same = k == n && begins(o->a, n, o->b, k), is = same || (number && i + k <= n);
	if (!is && k > 2)
		is = begins(o->a, n, o->b, k) || (head && (ends(o->a, n, o->b, k) || begins(o->b, k, o->a, n) || ends(o->b, k, o->a, n)));
	return (struct like){ is, same, number, i + k };
}

/* The text behind this piece is the rest of the title, from that letter on: where it is, or 0 */
static ALWAYS uint32_t rest_at(uint32_t at, const struct piece *p, uint32_t from, uint32_t n)
{
	struct order *o = &m.o;
	while ((at = after(at, p)) < job.draft_at) {
		p = piece(&m.far, at);
		if (p->kind == 'i' || p->kind == 'e')
			continue;
		if (!is_text(p->kind) || p->sum > 2 * HEADING)
			return 0;
		uint32_t more = letters_of(o->b, p->text, p->text + p->bytes);
		return from + more == n && begins(o->a + from, more, o->b, more) ? at : 0;
	}
	return 0;
}

/* The title in o->a, of n letters, is looked for at the place it leads to, and in the three pieces behind that */
ALSO(ORDER) static void look_for(uint32_t entry, int listed, uint32_t at, uint32_t n)
{
	const struct piece *p;
	uint32_t first = 0, from = at;
	for (int j = 0; j < 4 && at < job.draft_at; at = after(at, p)) {
		p = piece(&m.far, at);
		if (failed)
			return;
		if (p->kind == 'i' && p->level & NEW_PAGE && at != from && !first)
			return; /* there is nothing to be read on this page */
		if (p->kind == 'i' || p->kind == 'e')
			continue;
		j++;
		first = first ? first : at;
		if (!is_text(p->kind) || p->sum > 2 * HEADING || is_found(at))
			continue;
		struct like it = likeness(p, n);
		if (!it.is)
			continue;
		uint32_t name = it.same || it.to >= n ? 0 : rest_at(at, p, it.to, n);
		add_found(at, entry, listed, it.number && !it.same && !name ? HAS_TITLE : IS_HEADING);
		if (name)
			add_found(name, entry, 0, IS_NAME);
		return;
	}
	p = piece(&m.near, entry);
	if (first && !says_nothing(m.o.a, n, p->text + SUM_BYTES, p->text + p->bytes))
		add_found(first, entry, listed, COMES_BEFORE);
}

/* The list of contents knows best what a chapter is. Goes through its entries; 1 = all is done */
PART(ORDER) static int contents(void)
{
	HERE(ORDER);
	struct order *o = &m.o;
	if (o->at < job.pieces_at) {
		uint32_t entry = o->at, n, at = 0;
		const struct piece *p = piece(&m.near, entry);
		struct key *k = key_of(p->sum, 0), *file = key_of(sum_in(p->text), 0);
		at = k && k->at ? k->at : file && !(file->at & 1) ? file->at : 0;
		n = letters_of(o->a, p->text + SUM_BYTES, p->text + p->bytes);
		int listed = p->level;
		o->at = after(entry, p);
		if (at && n && (!job.over || at < job.over))
			look_for(entry, listed, at & ~3u, n);
		return 0;
	}
	/* In the order of the text. What comes before a piece is first there */
	for (uint32_t i = 1; i < o->nfound; i++) {
		struct found f = *found(i);
		uint32_t k = i;
		for (; k && (found(k - 1)->at > f.at || (found(k - 1)->at == f.at && f.how == COMES_BEFORE && found(k - 1)->how != COMES_BEFORE)); k--)
			*found(k) = *found(k - 1);
		*found(k) = f;
	}
	o->at = job.pieces_at;
	return 1;
}

/* ---------- notes ---------- */

/* Does the text begin with this sign, whatever is around it? */
ALSO(ORDER) static int starts_with(const char *s, const char *end, const char *label, uint32_t n)
{
	while (s < end) {
		if (*s == MARK) {
			s += MARK_BYTES;
			continue;
		}
		if ((uint32_t)(end - s) >= n && !memcmp(s, label, n))
			return s + n == end || !(is_plain(s[n]) || (s[n] & 0x80 && (uint8_t)s[n] > 0xc2));
		if (is_plain(*s) || (uint8_t)*s > 0xc2)
			return 0;
		s++;
	}
	return 0;
}

/* Does something in this paragraph lead back to the piece that is looked at? How sure that leads to a note, or -1. front stays if more than signs is before it */
ALSO(ORDER) static int leads_back(const struct piece *p, int *front)
{
	int sure = -1;
	const char *s = p->text, *end = s + p->bytes;
	for (; (s = next_of(s, MARK, end)); s += MARK_BYTES)
		for (uint32_t i = 0; i < m.o.nhere; i++)
			if (sum_in(s + 2) == m.o.here[i]) {
				sure = s[1] - '0';
				*front &= !no_letters(p->text, s);
			}
	return sure;
}

/* A link with this label leads there. Is that a note: does the book say so (sure), or does it lead back, or begin with the same sign? A long one stays
 * where it is. In some books the notes stand before their text. Of two places that lead to each other the note is the one that begins with its link (front) */
ALSO(ORDER) static int is_note(const struct key *k, int sure, const char *label, uint32_t bytes, int front)
{
	int back = -1, starts = 0, first = 0, n = 0;
	uint32_t letters = 0;
	for (uint32_t at = k->at & ~3u; at < job.draft_at && !failed && n < 40 && letters <= NOTE;) {
		const struct piece *p = piece(&m.far, at);
		at = after(at, p);
		if (p->kind == 'e' && p->sum == k->sum)
			break;
		if (!is_text(p->kind))
			continue;
		const char *s = p->text, *end = s + p->bytes;
		if (!n++) {
			first = p->kind;
			starts = bytes && starts_with(s, end, label, bytes);
			back = leads_back(p, &front);
		}
		letters += p->kind == 'h' && p->sum > 12 ? NOTE + 1 : p->sum;
		if (!(k->at & 1) && !(p->level & GOES_ON))
			break;
	}
	if (back >= 0 && ((sure < 3 && back == 3) || (sure <= back && front)))
		return 0; /* this is the note, and that its text */
	return letters && letters <= NOTE && n < 40 && (sure == 3 || back >= 0 || (sure == 2 && first != 'h') || (starts && first == 'p'));
}

/* If a paragraph ends with this name, and what comes after it begins with the sign of the note, that is the note */
ALSO(ORDER) static void look_behind(struct key *k, const char *label, uint32_t bytes)
{
	uint32_t behind = 0;
	int texts = 0;
	for (uint32_t at = k->at & ~3u; at < job.draft_at && texts < 2 && !failed;) {
		const struct piece *p = piece(&m.far, at);
		if (p->kind == 'i' && p->level & BEHIND && p->sum == k->sum)
			behind = at;
		if (is_text(p->kind)) {
			if (behind && bytes && starts_with(p->text, p->text + p->bytes, label, bytes))
				k->at = behind;
			texts += !(p->level & GOES_ON);
		}
		at = after(at, p);
	}
}

/* The notes that the links in a paragraph lead to go behind it, if they stand further on */
ALSO(ORDER) static void notes_of(uint32_t at, const struct piece *p)
{
	const char *s = p->text, *end = s + p->bytes;
	for (; (s = next_of(s, MARK, end)); s += MARK_BYTES) {
		int sure = s[1] - '0';
		struct key *k = sure ? key_of(sum_in(s + 2), 0) : 0;
		if (!k || !k->at || k->at & 2 || (k->at & ~3u) < at)
			continue;
		const char *label = s + MARK_BYTES, *stop = next_of(label, MARK_END, end);
		if (!stop)
			return;
		look_behind(k, label, (uint32_t)(stop - label));
		if (is_note(k, sure, label, (uint32_t)(stop - label), no_letters(p->text, s)))
			k->at |= 2;
	}
}

/* ---------- the headings ---------- */

/* One goes: what is known of it is now true of the one before */
ALSO(ORDER) static void drop(uint32_t i)
{
	struct order *o = &m.o;
	int state = head(i)->state;
	if (i)
		head(i - 1)->state |= state & FOLLOWED;
	if (i + 1 < o->nheads && !(state & NEXT_TO))
		head(i + 1)->state &= (uint8_t)~NEXT_TO;
	for (o->nheads--; i < o->nheads; i++)
		*head(i) = *head(i + 1);
}

/* This is a list of the chapters: with it go the headings there, and what followed them */
ALSO(ORDER) static void cut_out(uint32_t from, uint32_t to)
{
	struct order *o = &m.o;
	if (o->cuts == CUTS)
		return;
	o->cut[o->cuts].from = from;
	o->cut[o->cuts++].to = to;
	for (uint32_t i = o->nheads; i--;)
		if (head(i)->at >= from && head(i)->at < to) {
			head(i)->state = 0;
			drop(i);
		}
}

/* Is a heading on the first pages, of n letters, the name of the book? A part of that goes, too, if the next piece is a heading */
static ALWAYS int names_book(struct head *h, const char *s, const char *end, uint32_t n)
{
	struct order *o = &m.o;
	uint32_t left = 0;
	if (of_book(h->sum, n))
		return 1;
	for (const char *line = s, *e; line < end; line = e + 1) {
		for (e = line; e < end && *e != '\n'; e++)
			;
		if (!is_idle(line, e))
			left += letters_of(o->b + (left < LONG ? left : LONG), line, e);
	}
	left = left < LONG ? left : LONG;
	if (!left || of_book(sum_letters(SUM, o->b, left), left))
		return 1;
	n = letters_of(o->a, o->title, o->title + strlen(o->title));
	letters_of(o->b, s, end);
	for (uint32_t i = 0; n > 5 && left > 5 && i + left <= n; i++)
		if (begins(o->a + i, n - i, o->b, left)) {
			h->state |= IF_NEXT;
			return o->texts < 2;
		}
	return 0;
}

ALSO(ORDER) static void add_head(uint32_t at, const char *s, const char *end, int level, int listed, int state, uint32_t entry)
{
	struct order *o = &m.o;
	const char *line = end;
	uint32_t n = letters_of(o->b, s, end), sum = sum_letters(SUM, o->b, n);
	struct head h = { at, sum, sum_letters(o->both, o->b, n), entry, (uint8_t)level, (uint8_t)listed, (uint8_t)state, 0 };
	h.state |= (o->direct ? NEXT_TO : 0) | (wants_name(s, end) ? WANTS : 0);
	while (line > s && line[-1] != '\n')
		line--;
	if (line > s) {
		const char *first = next_of(s, '\n', end);
		h.level |= wants_name(s, first) ? TWO_LINES : 0;
		h.both = sum_words(line, end);
	}
	o->both = sum;
	if (o->nheads && o->direct && head(o->nheads - 1)->sum == sum) { /* it stands there twice */
		struct head *before = head(o->nheads - 1);
		before->listed = before->listed ? before->listed : h.listed;
		return;
	}
	if (++o->texts < FRONT && letters_in(s, end) < 200 && names_book(&h, s, end, n))
		return;
	o->direct = 1;
	if (o->nheads < o->heads)
		*head(o->nheads++) = h;
	else if (o->unknown > at)
		o->unknown = at;
}

/* Which of its lines go; 1 = all */
ALSO(ORDER) static int front(uint32_t at, const char *s, const char *end)
{
	struct order *o = &m.o;
	uint32_t lines = 0, all = 1;
	int i = 0, idle = 0;
	for (const char *l = s, *e; l < end; l = e + 1, i++) {
		for (e = l; e < end && *e != '\n'; e++)
			;
		idle = is_idle(l, e); /* "by" alone goes only if all goes */
		all &= idle > 0;
		lines |= idle == 1 && i < 15 ? 1u << i : 0;
	}
	if (all || of_book(sum_words(s, end), 1))
		lines = 0xffff;
	o->says_by = all && idle == 2;
	if (lines) {
		o->front[o->fronts].at = at;
		o->front[o->fronts++].lines = (uint16_t)lines;
	}
	return lines == 0xffff;
}

/* A paragraph that says it is one: "Chapter 5: The Lamp", "Erstes Kapitel". Books knows less of them (what a text says without marks: booktext.h) */
ALSO(ORDER) static int says_chapter(const char *s, const char *end)
{
	int n = begins_with(s, end, chapter_words);
	if (!n)
		return !numeral(s, end) && wants_name(s, end);
	const char *p = s + n + 1, *q = numeral(p, end);
	if (p >= end || strchr(WORD(ORDER, ",;"), end[-1]))
		return 0;
	if (q) /* no sentence, as "Book 3 was lost." */
		return q + 1 >= end || *q != ' ' || !((unsigned)q[1] - 'a' < 26);
	for (q = p; q < end && (is_plain(*q) || *q & 0x80); q++)
		;
	return q > p && (q == end || *q == '\n' || ((*q == '.' || *q == ':') && (q + 1 == end || q[1] == ' ' || q[1] == '\n')));
}

/* What a list of the chapters is called */
ALSO(ORDER) static int is_contents(const char *s, const char *end)
{
	static const char what[] CONST(ORDER) =
		"CONTENTS\0TABLE OF CONTENTS\0INHALT\0INHALTSVERZEICHNIS\0TABLE DES MATIERES\0SOMMAIRE\0INDICE\0SOMMARIO\0INHOUD\0INNEHALL\0INDHOLD\0INNHOLD\0"
		"SPIS TRESCI\0OBSAH\0TARTALOM\0СОДЕРЖАНИЕ\0ОГЛАВЛЕНИЕ\0ЗМІСТ\0ΠΕΡΙΕΧΟΜΕΝΑ\0目录\0目錄\0目次\0차례\0목차\0";
	int n = begins_with(s, end, what);
	return n && no_letters(s + n, end);
}

/* The draft is over: a last heading that only says "The End" is none. */
ALSO(ORDER) static void last_heading(void)
{
	struct order *o = &m.o;
	if (!o->the_end || !o->nheads || head(o->nheads - 1)->at != o->the_end)
		return;
	o->nheads--;
	if (o->nheads)
		head(o->nheads - 1)->state |= FOLLOWED;
}

/* Something that a link leads to begins there, or a list of links does, or one of them ends */
ALSO(ORDER) static void place(uint32_t at, const struct piece *p)
{
	struct order *o = &m.o;
	if (p->kind == 'i' && p->level & LINKS) {
		if (o->top) /* what the list was called goes, too, and short lines below that */
			cut_out(o->top, at);
		o->direct = 0;
		o->top = 0;
	}
	if (p->kind == 'i' && o->nhere < HERE_MOST)
		o->here[o->nhere++] = p->sum;
	o->at = past_note(at, p, o->at);
}

/* What the lists of contents say of this piece. Entries for what comes before it are headings of their own */
ALSO(ORDER) static struct found listed_as(uint32_t at)
{
	struct order *o = &m.o;
	struct found is = { .how = NOTHING };
	for (; o->k < o->nfound && found(o->k)->at <= at; o->k++) {
		struct found f = *found(o->k);
		if (f.how == COMES_BEFORE) {
			const struct piece *e = piece(&m.far, f.entry);
			add_head(at, e->text + SUM_BYTES, e->text + e->bytes, 1, f.listed, BY_ENTRY | BEFORE, f.entry);
		} else {
			is = f;
		}
	}
	return is;
}

/* In a book without any headings the words of a paragraph have to do */
ALSO(ORDER) static int sounds_like(const char *s, const char *end)
{
	struct order *o = &m.o;
	if (job.titles > 1 || o->nfound > 1 || end <= s || end - s >= 120)
		return NOTHING;
	if (says_chapter(s, end))
		return IS_HEADING;
	return o->direct && head(o->nheads - 1)->state & WANTS && end - s < 64 && !strchr(WORD(ORDER, ".,;:!?\"\xa6\x9d\xbb"), end[-1]) ? IS_NAME : NOTHING;
}

/* A heading, or a paragraph */
ALSO(ORDER) static void text_at(uint32_t at, const struct piece *p)
{
	static const char over[] CONST(ORDER) = "THE END\0END\0ENDE\0FIN\0FINIS\0FINE\0EINDE\0KONIEC\0KONEC\0КОНЕЦ\0FIM\0SLUT\0完\0終\0终\0끝\0";
	struct order *o = &m.o;
	struct found f = listed_as(at);
	const char *s = p->text, *end = s + p->bytes, *line = next_of(s, '\n', end);
	int level = p->level & 15;
	if (o->says_by && is_idle(s, line ? line : end) != 1) /* "by" goes only with the name below it */
		o->fronts--;
	o->says_by = 0;
	if (o->nheads && head(o->nheads - 1)->state & IF_NEXT) {
		if (p->kind == 'h') {
			o->direct = (head(o->nheads - 1)->state & NEXT_TO) != 0; /* the one before it is the last one now, if there is any */
			drop(o->nheads - 1);
		} else {
			head(o->nheads - 1)->state &= (uint8_t)~IF_NEXT;
		}
	}
	if (p->kind == 'p' && f.how == NOTHING) {
		f.how = (uint8_t)sounds_like(s, end);
		level = f.how == NOTHING ? level : 1;
	}
	int is_head = p->kind == 'h' || f.how != NOTHING;
	if (is_head || p->sum >= HEADING)
		o->top = 0;
	if (p->sum < SENTENCE && is_contents(s, end))
		o->top = at;
	o->the_end = p->sum < 20 && begins_with(s, end, over) && letters_of(o->b, s, end) <= 6 ? at : 0;
	if (f.how == HAS_TITLE) {
		p = piece(&m.far, f.entry);
		add_head(at, p->text + SUM_BYTES, p->text + p->bytes, level, f.listed, BY_ENTRY, f.entry);
	} else if (is_head) {
		add_head(at, s, end, level, f.listed, f.how == IS_NAME ? NAMES : 0, 0);
	} else if (++o->texts >= FRONT || p->sum >= 200 || !front(at, s, end)) {
		if (o->nheads)
			head(o->nheads - 1)->state |= FOLLOWED;
		o->direct = 0;
		o->paragraphs++;
		o->letters += p->sum;
	}
}

/* All headings in their order, and what follows them. 1 = all is done */
PART(ORDER) static int headings(void)
{
	HERE(ORDER);
	struct order *o = &m.o;
	for (int i = 0; i < 12 && !failed; i++) {
		if (o->at >= job.draft_at) {
			last_heading();
			return 1;
		}
		uint32_t at = o->at;
		const struct piece *p = piece(&m.near, at);
		o->at = after(at, p);
		if (p->kind == 'i' || p->kind == 'e') {
			place(at, p);
			continue;
		}
		if (is_text(p->kind) && p->level & MARKED_) {
			notes_of(at, p);
			p = piece(&m.near, at);
		}
		o->nhere = 0;
		if (is_text(p->kind)) {
			text_at(at, p);
		} else {
			listed_as(at);
			o->gaps += p->kind == 'g';
			o->direct = 0;
		}
	}
	return 0;
}

/* A heading right below "CHAPTER I." is its name, unless there are more like it before the next chapter */
PART(ORDER) static void names(void)
{
	HERE(ORDER);
	struct order *o = &m.o;
	uint32_t again = 0;
	for (uint32_t i = 0; i < o->nheads; i++) /* the title again above each chapter. But who is called like a play speaks in it, too */
		again += of_book(head(i)->sum, 1) && !(head(i)->state & FOLLOWED);
	for (uint32_t i = o->nheads; i-- && again > 2;)
		if (of_book(head(i)->sum, 1) && !(head(i)->state & FOLLOWED))
			drop(i);
	for (uint32_t i = 1, k; i < o->nheads; i++) {
		struct head *b = head(i), *a = head(i - 1), *c = 0;
		if ((b->state & (NAMES | NEXT_TO | WANTS)) != NEXT_TO || (a->state & (NAMES | WANTS)) != WANTS || !(a->level <= b->level || (a->listed && !b->listed)))
			continue;
		for (k = i + 1; k < o->nheads && !c; k++)
			c = !(head(k)->state & NAMES) && head(k)->level <= b->level ? head(k) : 0;
		if (!c || c->level < b->level || (b->level == a->level && c->state & WANTS))
			b->state |= NAMES;
	}
	/* on with the lists of the chapters */
	memset(out, 0, sizeof(out));
	for (uint32_t i = 0; i < 2 * o->nheads; i++) {
		uint8_t *n = &LIKE(i & 1 ? head(i / 2)->both : head(i / 2)->sum);
		*n = (uint8_t)(*n + (*n < 255));
	}
	o->at = job.pieces_at;
	o->k = o->top = 0;
}

/* ---------- lists of the chapters in the text ---------- */

/* Is it one of the titles? A number may be before it, and that of a page behind it */
ALSO(ORDER) static int is_title(const char *s, const char *end)
{
	const char *cut = end, *from = numeral(s, end), *p;
	while (cut > s && cut[-1] == MARK_END)
		cut--;
	for (p = cut; cut > s && (is_digit(cut[-1]) || strchr(WORD(ORDER, "ivxlc"), cut[-1])) && cut > p - 7; cut--)
		if (cut - s >= MARK_BYTES && cut[-MARK_BYTES] == MARK) {
			cut -= MARK_BYTES;
			break;
		}
	for (p = cut; p > s && strchr(" .|_\t\x85\xa0\3", p[-1]); p--)
		;
	cut = cut < end && p < cut ? p : end;
	for (int i = 0; i < 4; i++) {
		const char *a = i & 2 ? from : s, *e = i & 1 ? cut : end;
		if (!a || (i & 1 && cut == end))
			continue;
		uint32_t n = letters_of(m.o.b, a, e), sum = sum_letters(SUM, m.o.b, n);
		for (uint32_t k = 0; k < m.o.nheads && n && LIKE(sum); k++)
			if (head(k)->sum == sum || head(k)->both == sum)
				return 1;
	}
	return 0;
}

/* The list, if it was one, has come to its end */
ALSO(ORDER) static void list_ends(void)
{
	struct order *o = &m.o;
	if (o->run && o->lines_to > 2 && o->right_to * 4 >= o->lines_to * 3 && !(o->told && o->other && !o->away)) {
		cut_out(o->run, o->run_to);
		o->away = 1;
	}
	o->run = 0;
}

/* How many lines has a paragraph, and how many of them are titles? 1 = it is a piece of a list: most are, or there are only links in it */
ALSO(ORDER) static int has_titles(const struct piece *p, uint32_t *lines, uint32_t *right)
{
	uint32_t breaks = 0;
	for (const char *s = p->text, *end = s + p->bytes, *e; s < end; s = e + 1) {
		for (e = s; e < end && *e != '\n'; e++)
			;
		*lines += e > s;
		breaks += e < end;
		*right += e - s < 400 && is_title(s, e);
	}
	return *right * 2 > breaks || p->level & ALL_LINKS;
}

/* Does this piece belong to a list? Otherwise one may have ended here, or the next piece may be its first */
ALSO(ORDER) static void list_goes_on(uint32_t at, const struct piece *p)
{
	struct order *o = &m.o;
	uint32_t lines = 0, right = 0;
	while (o->k < o->nheads && head(o->k)->at < at)
		o->k++;
	int is_head = o->k < o->nheads && head(o->k)->at == at, is_words = p->kind == 'p' && !is_head;
	int matches = is_words && p->sum < 5000 && has_titles(p, &lines, &right);
	if (matches || (o->run && (p->kind == 'g' || (is_words && p->sum < 80)))) {
		if (!o->run) {
			o->run = at;
			o->lines = o->right = o->other = 0;
		}
		o->lines += lines;
		o->right += right;
		if (matches) {
			o->other |= !(p->level & ALL_LINKS);
			o->run_to = o->at;
			o->lines_to = o->lines;
			o->right_to = o->right;
		}
		return;
	}
	list_ends();
	if (is_head && o->top && o->since < 8 && !o->longs && (!o->shorts || o->away)) {
		cut_out(o->top, at); /* what stood above the list, and a few lines that are left of it */
		o->k = o->top = 0;
	}
	if (is_head)
		o->away = 0;
	if (p->bytes)
		o->told = is_words && p->sum > TOLD; /* a list right below belongs to it: "These are the kinds of indexes:" */
	if (is_text(p->kind) && is_contents(p->text, p->text + p->bytes)) {
		o->top = at;
		o->since = o->shorts = o->longs = 0;
	} else {
		o->since++;
		o->shorts += is_words && p->sum < HEADING;
		o->longs += p->kind == 'h' || is_head || (p->kind == 'p' && p->sum >= HEADING);
	}
}

/* The player has a list of its own, so one in the text is of no use where nothing leads to its places. It stands at the beginning or at the end. 1 = all
 * is done */
#define NEAR_THE_ENDS 98304
PART(ORDER) static int own_lists(void)
{
	HERE(ORDER);
	struct order *o = &m.o;
	for (int i = 0; i < 4 && !failed; i++) {
		uint32_t at = o->at;
		if (at >= job.draft_at) {
			list_ends();
			return 1;
		}
		const struct piece *p = piece(&m.near, at);
		o->at = after(at, p);
		if (p->kind == 'i' || p->kind == 'e') {
			o->at = past_note(at, p, o->at);
		} else if (at > job.pieces_at + NEAR_THE_ENDS && at + NEAR_THE_ENDS < job.draft_at) { /* on to the first heading in the last part */
			list_ends();
			while (o->k < o->nheads && head(o->k)->at + NEAR_THE_ENDS < job.draft_at)
				o->k++;
			if (o->k == o->nheads)
				return 1;
			o->at = head(o->k)->at;
			o->top = 0;
		} else {
			list_goes_on(at, p);
		}
	}
	return 0;
}

/* How high a heading stands among the others: what the lists of contents say, or behind them all, and those that come again and again ("Note") at last */
ALSO(ORDER) static void first_rank(struct head *h)
{
	uint32_t same = 0;
	for (uint32_t k = 0; k < m.o.nheads && same < 4 && !h->listed && LIKE(h->sum) > 3; k++)
		same += head(k)->sum == h->sum;
	h->rank = h->listed ? h->listed : (uint8_t)((same > 3 && !(h->state & WANTS) ? 32 : 16) + (h->level & 15));
}

/* Many headings in a row, those from i up to j, are a list of the chapters: from the first that comes again, and not only as a smaller one in this row,
 * to the last of these */
struct span { uint32_t from, to; };
ALSO(ORDER) static struct span list_among(uint32_t i, uint32_t j)
{
	struct span is = { NONE, 0 };
	uint32_t n = 0, end = j;
	for (uint32_t k = i; k < j; k++)
		n += !(head(k)->state & NAMES);
	if (n < 4)
		return is;
	while (end > i && head(end - 1)->state & NAMES)
		end--;
	for (uint32_t k = i; k + 1 < end; k++) {
		const struct head *h = head(k);
		int again = 0;
		for (uint32_t l = k + 1; l < m.o.nheads && !again && LIKE(h->sum) > 1; l++)
			again = !(head(l)->state & NAMES) && head(l)->sum == h->sum && (l >= j || head(l)->rank <= h->rank);
		if (again && !(h->state & NAMES)) {
			is.from = is.from == NONE ? k : is.from;
			is.to = k + 1;
		}
	}
	return n > 6 && is.from == NONE ? (struct span){ i, end - 1 } : is;
}

/* There is no text between the headings from i up to j. Those go that nothing follows: at the end of the book, in a list, and above a greater one. But a
 * long one within the book is a sentence, as "This is the end of the first stage of Pip's expectations" */
ALSO(ORDER) static void empty_heads(uint32_t i, uint32_t j)
{
	struct span list = list_among(i, j);
	int last = !(head(j - 1)->state & FOLLOWED), good = 1; /* there is no more text */
	for (uint32_t k = i; k < j; k++) {
		struct head *h = head(k), *next = 0;
		if (last || (k >= list.from && k < list.to)) {
			h->state |= GONE;
			good = 0;
			continue;
		}
		if (!(h->state & NAMES)) {
			for (uint32_t l = k + 1; l < j && !next; l++)
				next = head(l)->state & NAMES || (l >= list.from && l < list.to) ? 0 : head(l);
			/* a title that comes again and again may have others below it */
			good = !next || next->rank - (next->rank & 32) / 2 >= h->rank - (h->rank & 32) / 2;
		}
		h->state |= good ? 0 : i ? GONE | SAYS : GONE;
	}
}

/* Which of the ranks are chapters, and which only stand between two paragraphs */
ALSO(ORDER) static void signs(void)
{
	struct order *o = &m.o;
	uint16_t many[sizeof(o->sign)] = { 0 };
	uint32_t count = 0;
	for (uint32_t i = 0; i < o->nheads; i++)
		many[head(i)->rank] = (uint16_t)(many[head(i)->rank] + !(head(i)->state & (NAMES | GONE)));
	for (uint32_t k = 0; k < sizeof(o->sign); k++) {
		if (!many[k])
			continue;
		int others = count > 0;
		count += many[k];
		o->sign[k] = others && (k >= 32 || (o->letters < count * 2000 && count - many[k] > 2) || k % 16 > 5 || count > 500) ? 4 : count - many[k] < 2 ? 1 : 2;
	}
}

/* What is left of the headings gets its rank, and each rank its sign. 0 = not all of them have been looked at */
PART(ORDER) static int ranks(void)
{
	HERE(ORDER);
	struct order *o = &m.o;
	for (int i = 0; i < 24 && o->ranked < o->nheads; i++)
		first_rank(head(o->ranked++));
	if (o->ranked < o->nheads)
		return 0;
	for (uint32_t i = 0, j; i < o->nheads; i = j) { /* one row of them after the other */
		for (j = i; j < o->nheads && !(head(j++)->state & FOLLOWED);)
			;
		empty_heads(i, j);
	}
	signs();
	o->at = job.pieces_at;
	o->k = o->nhere = 0;
	return 1;
}
