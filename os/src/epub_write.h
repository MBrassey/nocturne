/* Writes the text of the book, now that all is decided: docs/dev/books.md says what it looks like. For epubapp.c. The same as footnotes() and assembled() in
 * tools/book.py. */

#define NOTES 24
static struct {
	uint32_t at;            /* bytes of the text */
	uint8_t space;          /* empty space comes before the next paragraph (1), or a rule (2) */
	uint8_t after;          /* the last piece was a paragraph */
	uint8_t on;             /* ..and the next one belongs to it */
	uint8_t notes;
	uint8_t plain;          /* its chapters are not known. Then it has no marks at all, and Books looks for them as in any other text */
	char last;              /* the last byte that was written */
	struct { uint32_t sum; char label[12]; } note[NOTES]; /* these come behind it */
} w;

static const char new_line[] CONST(WRITING) = "\u2028";

ALSO(WRITING) static void add(const char *s, uint32_t n)
{
	if (n) {
		put_to(&text, s, n);
		w.at += n;
		w.last = s[n - 1];
	}
}

/* The words of a piece, without marks. What was a new line in it is `line`. one: only as far as the next line. Returns where it ended */
ALSO(WRITING) static const char *words(const char *s, const char *end, const char *line, int with_notes)
{
	for (const char *from = s;; s++) {
		if (s < end && *s != '\n' && *s != CELL && *s != MARK && *s != MARK_END)
			continue;
		if (s > from)
			add(from, (uint32_t)(s - from));
		if (s >= end)
			return s;
		from = s + 1;
		if (*s == '\n') {
			add(line, strlen(line));
		} else if (*s == CELL) {
			add(WORD(WRITING, " | "), 3);
		} else if (*s == MARK) {
			int sure = s[1] - '0';
			uint32_t sum = sum_in(s + 2), n;
			const char *label = s + MARK_BYTES, *stop = next_of(label, MARK_END, end);
			struct key *k = sure ? key_of(sum, 0) : 0;
			if (!stop)
				return end;
			n = (uint32_t)(stop - label);
			int note = k && k->at & 2;
			if (n && with_notes && (note || sure > 1)) {
				add("[", 1);
				add(label, n);
				add("]", 1);
			} else if (n && sure) {
				add(label, n);
			}
			if (note && with_notes && !(k->at & PRINTED)) {
				if (w.notes < NOTES && n < sizeof(w.note[0].label)) {
					k->at |= PRINTED;
					w.note[w.notes].sum = sum;
					memcpy(w.note[w.notes].label, label, n);
					w.note[w.notes++].label[n] = 0;
				} else {
					k->at &= ~2u; /* there is no room for it: it stays where it stands in the book */
				}
			}
			s = stop;
			from = s + 1;
			if (!(n && sure) && w.last == ' ')
				from += from < end && *from == ' ';
		}
	}
}

/* A heading has at most HEADING letters. A longer one is cut off behind a word, and stands below it as a paragraph, too */
ALSO(WRITING) static void heading(const char *s, const char *end, int sign)
{
	uint32_t n = letters_in(s, end);
	if (!w.plain) {
		add(WORD(WRITING, "######"), (uint32_t)sign);
		add(" ", 1);
	}
	if (n > HEADING && !w.plain) {
		const char *cut = s, *p = s;
		for (uint32_t i = 0; i < HEADING - 1 && p < end; i++) {
			p += *p == MARK ? MARK_BYTES : 0;
			g_next(&p);
			if (p < end && (*p == ' ' || *p == '\n'))
				cut = p;
		}
		cut = cut > s ? cut : p;
		while (cut > s + 1 && strchr(WORD(WRITING, " ,;:.-"), cut[-1]))
			cut--;
		words(s, cut, " ", 0);
		add("…", 3);
		add("\n", 1);
	}
	words(s, end, " ", 1);
	add("\n", 1);
}

/* So many bytes has the blank or new line there */
ALSO(WRITING) static int blank(const char *s) { return *s == ' ' || *s == '\n' ? 1 : *s == '\xc2' && s[1] == '\xa0' ? 2 : 0; }

/* Past blanks, these signs, and what leads back from a note, perhaps in brackets */
ALSO(WRITING) static const char *past(const char *s, const char *end, const char *signs)
{
	while (s < end) {
		const char *p = s + (strchr("[({", *s) != 0);
		if (p < end && *p == MARK && p[1] == '0' && (p = next_of(p, MARK_END, end)))
			s = p + 1 + (p + 1 < end && strchr("])}", p[1]));
		else if (blank(s))
			s += blank(s);
		else if (*s == MARK_END || strchr(signs, *s))
			s++;
		else
			break;
	}
	return s;
}

/* The end of a note without blanks and the sign that leads back from it */
ALSO(WRITING) static const char *to_its_end(const char *s, const char *end)
{
	for (const char *p = end;;) {
		if (p > s && blank(p - 1) == 1)
			p--;
		else if (p > s + 1 && blank(p - 2) == 2)
			p -= 2;
		else if (p > s && p[-1] == MARK_END)
			for (end = p; p > s && *p != MARK; )
				p--;
		else
			return p;
		if (*p == MARK && p[1] != '0')
			return end;
	}
}

/* Where the words of a note begin: behind the sign it has, too */
ALSO(WRITING) static const char *without_sign(const char *s, const char *end, const char *label)
{
	uint32_t n = strlen(label);
	const char *t = s = past(s, end, ""), *page;
	while (t < end && (*t == MARK || blank(t) || strchr("[({", *t)))
		t += *t == MARK ? MARK_BYTES : blank(t) ? blank(t) : 1;
	for (page = t; page < end && is_digit(*page); page++) /* 3:1 */
		;
	if (page > t && page < end && *page == ':')
		t = page + 1;
	return t + n <= end && !memcmp(t, label, n) && !(t + n < end && is_plain(t[n])) ? past(t + n, end, "])}.:") : s;
}

/* A note, in one line */
ALSO(WRITING) static void write_note(const char *label, uint32_t sum)
{
	uint32_t at = key_of(sum, 0)->at, all = at & 1;
	int begun = 0;
	for (at &= ~(3u | PRINTED); at < job.draft_at && !failed;) {
		const struct piece *p = piece(&m.far, at);
		at = after(at, p);
		if (p->kind == 'e' && p->sum == sum)
			break;
		if (!is_text(p->kind))
			continue;
		if (p->kind == 'p') {
			const char *s = begun ? p->text : without_sign(p->text, p->text + p->bytes, label), *end = to_its_end(s, p->text + p->bytes);
			if (s < end) {
				add(begun ? " " : "[", 1);
				if (!begun) {
					add(label, strlen(label));
					add("] ", 2);
				}
				begun = 1;
				words(s, end, new_line, 0);
			}
		}
		if (!all && !(p->level & GOES_ON))
			break;
	}
	if (begun)
		add("\n", 1);
}

/* Those behind a paragraph */
ALSO(WRITING) static void write_notes(void)
{
	for (int i = 0; i < w.notes; i++)
		write_note(w.note[i].label, w.note[i].sum);
	w.notes = 0;
}

/* The headings that stand at this piece. What are its own words then: 0 = one of them, 'p' = a paragraph, 'h' = a heading that is not in the list */
ALSO(WRITING) static int write_heads(uint32_t at, const struct piece *p)
{
	struct order *o = &m.o;
	int kind = p->kind, is_head = kind == 'h' && at < o->unknown && at != o->the_end;
	for (; o->k < o->nheads && head(o->k)->at <= at; o->k++) {
		const struct head *h = head(o->k);
		is_head |= !(h->state & BEFORE);
		if (h->state & GONE) {
			if (h->state & SAYS && !(h->state & BY_ENTRY) && p->sum > SENTENCE) {
				is_head = 0;
				kind = 'p';
			}
			continue;
		}
		const struct piece *q = h->state & BY_ENTRY ? piece(&m.far, h->entry) : p;
		const char *s = q->text + (q == p ? 0 : SUM_BYTES), *end = q->text + q->bytes, *more = h->level & TWO_LINES ? next_of(s, '\n', end) : 0;
		heading(s, more ? more : end, h->state & NAMES ? 3 : o->sign[h->rank]);
		if (more)
			heading(more + 1, end, 3);
		w.after = w.space = 0;
	}
	return is_head ? 0 : kind;
}

/* What stands before the first letter of a paragraph. Returns where its words go on */
ALSO(WRITING) static const char *write_front(const char *s, const char *end, int is_head)
{
	uint32_t n = 0;
	if (w.after && w.space)
		add(w.space == 2 ? WORD(WRITING, "* * *\n") : "\n", w.space == 2 ? 6 : 1);
	w.space = 0;
	if (is_head && !w.plain)
		add(WORD(WRITING, "#### "), 5);
	while (n < 6 && s + n < end && s[n] == '#')
		n++;
	if (!n || s[n] != ' ')
		return s;
	add(s, n); /* with a usual blank that would be a heading */
	add("\u00a0", 2);
	return s + n + 1;
}

/* A piece of the text. gone: a bit for each of its lines that says the title or the author, which are there already */
ALSO(WRITING) static void write_lines(const char *s, const char *end, uint32_t gone)
{
	if (!gone) {
		words(s, end, new_line, 1);
		return;
	}
	for (const char *e; s < end; s = e + 1, gone >>= 1) {
		e = next_of(s, '\n', end);
		e = e ? e : end;
		if (gone & 1)
			continue;
		words(s, e, "", 1);
		if (e < end)
			add(new_line, 3);
	}
}

ALSO(WRITING) static void write_text(uint32_t at, const struct piece *p)
{
	const char *s = p->text, *end = s + p->bytes;
	uint32_t gone = 0;
	int kind = write_heads(at, p);
	if (kind) {
		for (uint32_t k = 0; k < m.o.fronts; k++)
			gone = m.o.front[k].at == at ? m.o.front[k].lines : gone;
		if (gone == 0xffff)
			return;
		if (!w.on)
			s = write_front(s, end, kind == 'h' || at == m.o.the_end);
		write_lines(s, end, gone);
		w.on = (p->level & GOES_ON) != 0;
		w.after = 1;
		if (w.on)
			return;
		add("\n", 1);
	}
	write_notes();
}

PART(WRITING) static void write_begins(void)
{
	HERE(WRITING);
	memset(&w, 0, sizeof(w));
	job.out_at = job.out = 0;
	m.o.writes = 1;
	uint32_t n = 0;
	for (uint32_t i = 0; i < m.o.nheads; i++)
		n += !(head(i)->state & (NAMES | GONE));
	w.plain = n < 2 && m.o.letters > 50000;
	heading(m.o.title, m.o.title + strlen(m.o.title), 1);
	if (*m.o.author)
		heading(m.o.author, m.o.author + strlen(m.o.author), 4);
}

/* The next pieces of the book: 1 = that was all */
PART(WRITING) static int write_on(void)
{
	HERE(WRITING);
	struct order *o = &m.o;
	for (int i = 0; i < 12 && !failed && !job.why; i++) {
		uint32_t at = o->at;
		if (at >= job.draft_at)
			return 1;
		for (uint32_t k = 0; k < o->cuts; k++)
			if (at >= o->cut[k].from && at < o->cut[k].to)
				at = o->cut[k].to;
		if (at != o->at) {
			o->at = at;
			continue;
		}
		const struct piece *p = piece(&m.near, at);
		o->at = after(at, p);
		if (p->kind == 'i' || p->kind == 'e') {
			o->at = past_note(at, p, o->at);
		} else if (is_text(p->kind)) {
			write_text(at, p);
		} else {
			uint8_t space = p->kind == 'r' ? 2 : o->gaps * 3 <= o->paragraphs;
			w.space = w.space > space ? w.space : space;
		}
	}
	return 0;
}

/* The file that will have the text may have the cover of the book already (bookcover.c). It waits at the beginning of the draft: v */
PART(WRITING) static void keep_cover(const char *path)
{
	HERE(WRITING);
	struct made_from is;
	if (f_open(&text, path, FA_READ) != FR_OK)
		return;
	uint32_t end = (uint32_t)f_size(&text) - sizeof(is), n;
	if (f_size(&text) > sizeof(is) && move(&text, end, &is, sizeof(is), 0) == sizeof(is) && !memcmp(is.mark, MADE_MARK, 4) && is.size == job.size &&
		is.sum == job.sum)
		for (uint32_t at = is.length; at < end && !failed; at += n) {
			n = end - at < COVER_PIECE ? end - at : COVER_PIECE;
			move(&text, at, m.now, n, 0);
			put_piece('v', 0, 0, "", m.now, m.now + n);
		}
	f_close(&text);
}

/* The last bytes, once the draft has gone: now it counts */
PART(WRITING) static int write_ends(void)
{
	HERE(WRITING);
	struct made_from end = { MADE_MARK, job.size, job.sum, w.at };
	const struct piece *p;
	for (uint32_t at = 0; (p = piece(&m.near, at))->kind == 'v'; at = after(at, p))
		put_to(&text, p->text, p->bytes);
	put_out(&text);
	failed |= f_sync(&text) != FR_OK;
	draft_goes();
	put_to(&text, &end, sizeof(end));
	put_out(&text);
	failed |= f_sync(&text) != FR_OK;
	return !failed && !job.why;
}
