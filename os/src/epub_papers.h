/* What an EPUB says about itself: the list of the files in the zip, and in some of them which pages it has, in which order, what the book is called and who
 * has written it, and its list of contents. For epubapp.c. The same as Package and epub() in tools/book.py. */

static struct {
	/* the element that begins, as its attributes tell it */
	uint8_t kinds;          /* of a file: PAGE, LIST_NEW, LIST_OLD */
	uint8_t aside;          /* linear="no" */
	uint8_t other;          /* somebody else than the author */
	uint8_t toc, fonts;     /* it is the list of contents; or it has to do with fonts alone */
	uint32_t id, file;      /* it is called that, or leads to that place, which is in this file */
	/* around it */
	uint8_t depth, map, list; /* so many levels of a list; in that of contents of the old form; of the new one */
	uint8_t only_fonts, not_by; /* those of before, for the element this one is in */
	uint8_t authors, titled;
	uint32_t to, to_file;
	uint16_t n;             /* bytes in m.now: the words since then */
} paper;

/* ---------- the list of all files ---------- */

#include "epub_zip.h"

/* The end of the archive has a mark, and behind that at most 64 KB. This looks at 1 KB at a time, from the end: 1 = it is found */
PART(PAPERS) static int find_list(void)
{
	HERE(PAPERS);
	uint32_t end = job.size - job.at, from = end > 1024 ? end - 1024 : 0, n = get(from, m.now, end - from);
	for (uint32_t i = n < ZIP_END ? 0 : n - ZIP_END + 1; i-- > (from ? ZIP_WIDE : 0);)
		if (list_from((const uint8_t *)m.now + i, from + i))
			return 1;
	job.at += 1024 - ZIP_END - ZIP_WIDE + 1;
	return (!from || job.at > 70000) && fail(DAMAGED);
}

ALSO(PAPERS) static void list_again(void)
{
	job.at = job.got_at = job.list; /* what is in memory never begins behind the place that is read: next_file() */
	job.nth = job.got = 0;
}

/* The next file of the list: its name is in m.value. 0 = that was all */
ALSO(PAPERS) static int next_file(struct member *f)
{
	if (job.nth >= job.files)
		return 0;
	if (job.at - job.got_at + ZIP_ENTRY + 256 + ZIP_MORE + ZIP_OVER > job.got) {
		job.got_at = job.at;
		job.got = get(job.at, m.now, PARA);
	}
	const uint8_t *s = (const uint8_t *)m.now + (job.at - job.got_at);
	if (job.got < ZIP_ENTRY || four(s) != TEXT4('P', 'K', 1, 2))
		return fail(DAMAGED);
	uint32_t n = le16(s + 28), more = le16(s + 30);
	job.at += ZIP_ENTRY + n + more + le16(s + 32);
	job.nth++;
	*f = file_from(s, s + ZIP_ENTRY + n, n < 256 ? more : 0);
	n = n < 255 ? n : 255;
	memcpy(m.value, s + ZIP_ENTRY, n);
	m.value[n] = 0;
	return 1;
}

/* First the paper that says where the main one is, and that about locks; then the main one: m.base is its name, or it is any that is called like one.
 * 0 = not all files have been seen yet */
PART(PAPERS) static int find_papers(int second)
{
	HERE(PAPERS);
	struct member f;
	for (int i = 0; i < 16; i++) {
		if (!next_file(&f)) {
			if (second && !job.main.at && job.spare.at) {
				job.main = job.spare;
				strcpy(m.base, m.to);
			}
			return !second || job.main.at || fail(DAMAGED);
		}
		const char *dot = strrchr(m.value, '.');
		if (!second && same_name(m.value, "META-INF/container.xml")) {
			job.spare = f;
		} else if (same_name(m.value, "META-INF/encryption.xml")) {
			job.locks = f;
		} else if (second && same_name(m.value, m.base)) {
			job.main = f;
		} else if (second && !job.spare.at && dot && same_name(dot, ".opf")) {
			job.spare = f;
			strcpy(m.to, m.value);
		}
	}
	return 0;
}

/* ---------- the elements ---------- */

ALSO(PAPERS) static void paper_key(void)
{
	const char *k = mark.key, *name = mark.name, *colon = strrchr(k, ':');
	char *v = m.value;
	if (!*k) {
		memset(&paper, 0, offsetof(__typeof__(paper), depth));
		m.to[0] = 0;
		return;
	}
	k = colon ? colon + 1 : k;
	int item = is(name, "item");
	if (is(k, "full-path")) {
		plain_path(v);
		if (!*m.base)
			strcpy(m.base, inside("", v));
	} else if ((is(k, "id") && item) || is(k, "idref") || (is(k, "toc") && is(name, "spine"))) {
		paper.id = sum_on(SUM, v, 0);
		paper.toc = 1;
	} else if (is(k, "href") || is(k, "src") || is(k, "uri")) {
		char *part = strchr(v, '#');
		if (part)
			*part++ = 0;
		plain_path(v);
		if (*v)
			inside(*k == 'u' ? "" : m.base, v);
		else
			strcpy(m.to, m.base);
		if (item)
			return;
		paper.id = paper.file = sum_on(sum_on(SUM, m.to, 1), "#", 0);
		if (part) {
			plain_path(part);
			paper.id = sum_on(paper.id, part, 0);
		}
	} else if (is(k, "media-type")) {
		paper.kinds |= find_in(v, "html") ? PAGE : find_in(v, "ncx") ? LIST_OLD : 0;
	} else if (is(k, "properties")) {
		paper.kinds |= find_in(v, "nav") ? LIST_NEW : 0;
	} else if (is(k, "linear")) {
		paper.aside = (uint8_t)same_name(v, "no");
	} else if (is(k, "role") || is(k, "type")) {
		paper.other = !is(v, "aut");
		paper.toc |= find_in(v, "toc") != 0;
	} else if (is(k, "algorithm")) {
		paper.fonts = find_in(v, "/2008/embedding") || find_in(v, "/pdf/enc#RC");
	}
}

/* An entry of the list of contents: where it leads, the file that is in, and what it is called */
ALSO(PAPERS) static void entry(uint32_t to, uint32_t file)
{
	char s[SUM_BYTES + 1];
	while (paper.n && m.now[paper.n - 1] == ' ')
		paper.n--;
	*sum_text(s, file) = 0;
	if (paper.n && to)
		put_piece('C', paper.depth, to, s, m.now, m.now + paper.n);
}

ALSO(PAPERS) static void paper_begins(void)
{
	const char *name = mark.name;
	if (is(name, "item")) {
		put_piece('I', paper.kinds, paper.id, "", m.to, m.to + strlen(m.to));
	} else if (is(name, "itemref")) {
		put_piece('R', paper.aside, paper.id, "", "", "");
	} else if (is(name, "spine")) {
		if (paper.toc)
			put_piece('N', 0, paper.id, "", "", "");
	} else if (is(name, "encryptionmethod")) {
		paper.only_fonts = paper.fonts;
	} else if (is(name, "cipherreference")) {
		if (!paper.only_fonts)
			put_piece('L', 0, paper.id, "", "", "");
	} else if (is(name, "title") || is(name, "creator") || is(name, "text") || is(name, "a")) {
		paper.n = 0;
		paper.not_by = paper.other;
		paper.to = paper.id;
		paper.to_file = paper.file;
	} else if (is(name, "nav")) {
		paper.list |= paper.toc;
	} else if (is(name, "content")) {
		if (paper.map)
			entry(paper.id, paper.file);
	} else if (is(name, "navmap") || is(name, "navpoint") || is(name, "ol")) {
		paper.depth++;
		paper.map |= name[3] == 'm';
	}
}

ALSO(PAPERS) static void paper_ends(void)
{
	const char *name = mark.name;
	if (is(name, "title") && !paper.titled && paper.n) {
		paper.titled = 1;
		put_piece('t', 0, 0, "", m.now, m.now + paper.n);
	} else if (is(name, "creator") && paper.n && !paper.not_by && paper.authors < 3) {
		paper.authors++;
		put_piece('a', 0, 0, "", m.now, m.now + person(m.now, paper.n));
		paper.not_by = 1; /* that was all, even if it ends once more */
	} else if (is(name, "a") && paper.list) {
		entry(paper.to, paper.to_file);
		paper.n = 0;
	} else if (is(name, "nav")) {
		paper.list = 0;
	} else if (paper.depth && (is(name, "navmap") || is(name, "navpoint") || is(name, "ol"))) {
		paper.depth--;
		paper.map &= name[3] != 'm';
	}
}

ALSO(PAPERS) static void paper_says(uint32_t c)
{
	paper.n = and_this(m.now, paper.n, paper.depth ? 400 : sizeof(m.o.title) - 2, c); /* a title and an author have to fit there */
}

static const struct listener of_papers CONST(PAPERS) = { paper_key, paper_begins, paper_ends, paper_says };

PART(PAPERS) static int paper_opens(const struct member *f)
{
	HERE(PAPERS);
	int titled = paper.titled;
	memset(&paper, 0, sizeof(paper));
	paper.titled = (uint8_t)titled;
	return file_begins(f, &of_papers);
}

/* ---------- which files are the pages ---------- */

/* In the store, which is not needed for anything else meanwhile: first all files that the main paper names, each with a sum of its name there, and where
 * it is in the draft; behind them the pages */
struct item { uint32_t id, piece; };
static ALWAYS struct item *item(uint32_t i) { WITH_PNG return (struct item *)(void *)in_store(i * sizeof(struct item)); }
static ALWAYS struct page_at *page_at(uint32_t i)
{
	WITH_PNG
	return (struct page_at *)(void *)in_store(((job.items * sizeof(struct item) + 15) & ~15u) + i * sizeof(struct page_at));
}

/* The file that this piece of the draft names */
ALSO(PAPERS) static struct page_at page_of(uint32_t at)
{
	const struct piece *p = piece(&m.near, at);
	return (struct page_at){ sum_on(sum_of(SUM, p->text, p->bytes, 1), "#", 0), at, { 0, 0 } };
}

/* 0 = there is no room for so many */
ALSO(PAPERS) static int add_page(uint32_t at)
{
	WITH_PNG
	struct page_at p = page_of(at);
	for (uint32_t k = 0; k < job.pages; k++)
		if (page_at(k)->sum == p.sum)
			return 1;
	if (((job.items * sizeof(struct item) + 15) & ~15u) + (job.pages + 1) * sizeof(p) > png.store)
		return fail(LARGE);
	*page_at(job.pages++) = p;
	return !failed;
}

ALSO(PAPERS) static uint32_t item_called(uint32_t id)
{
	uint32_t k = 0;
	while (k < job.items && item(k)->id != id)
		k++;
	return k < job.items ? item(k)->piece : NONE;
}

/* Goes through the pieces of the draft, again and again: the files; the pages in their order; those that are aside; if there are none, all that could be
 * pages; and which of them are locked. 1 = all is done */
PART(PAPERS) static int find_pages(void)
{
	WITH_PNG
	HERE(PAPERS);
	for (int i = 0; i < 16 && !failed; i++) {
		if (job.at >= job.draft_at) {
			job.at = 0;
			job.round += job.round == 2 && job.pages ? 2 : 1;
			if (job.round == 5) {
				list_again();
				return job.pages || fail(DAMAGED);
			}
		}
		const struct piece *p = piece(&m.near, job.at);
		uint32_t at = job.at, sum = p->sum;
		int what = p->kind, level = p->level;
		job.at = after(at, p);
		if (!job.round && what == 'I') {
			if ((job.items + 1) * sizeof(struct item) > png.store)
				return fail(LARGE);
			*item(job.items++) = (struct item){ sum, at };
			if (level & (LIST_NEW | LIST_OLD))
				job.contents[level & LIST_OLD ? 1 : 0] = page_of(at);
		} else if (job.round == 1 && what == 'N' && item_called(sum) != NONE) {
			job.contents[1] = page_of(item_called(sum));
		} else if ((what == 'R' && level + 1 == job.round && (at = item_called(sum)) != NONE) || (what == 'I' && job.round == 3 && level & PAGE)) {
			if (!add_page(at))
				return 0;
		} else if (what == 'L' && job.round == 4) {
			for (uint32_t k = 0; k < job.pages; k++)
				if (page_at(k)->sum == sum)
					return fail(LOCKED);
		}
	}
	return 0;
}

/* Where all these are in the archive: goes through its list once more. Then the pages that are there go to the draft. 1 = all is done */
PART(PAPERS) static int find_files(void)
{
	WITH_PNG
	HERE(PAPERS);
	struct member f;
	uint32_t n = 0;
	for (int i = 0; i < 16; i++) {
		if (!next_file(&f)) {
			job.pages_at = job.draft_at;
			for (uint32_t k = 0; k < job.pages; k++)
				if (page_at(k)->file.at) {
					put(page_at(k), sizeof(struct page_at));
					job.packed += page_at(k)->file.packed;
					n++;
				}
			job.pages = n;
			return !failed && (n || fail(DAMAGED));
		}
		uint32_t sum = sum_on(sum_on(SUM, m.value, 1), "#", 0);
		for (uint32_t k = 0; k < job.pages; k++)
			if (page_at(k)->sum == sum)
				page_at(k)->file = f;
		for (int k = 0; k < 2; k++)
			if (job.contents[k].sum == sum)
				job.contents[k].file = f;
	}
	return 0;
}
