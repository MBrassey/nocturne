/* Reads the files of a large collection (bigtabs.h): entries of the tables, notes, and the names and the path of a song. Part of bigapp.c: my.lists and
 * my.notes are the windows into these files, `ix` is the beginning of the first. */

/* Entry i of table t, until the next one is read. If it cannot be read, it says nothing. */
static const uint8_t *at(int t, uint32_t i)
{
	static uint8_t nothing[128];
	const uint8_t *p = i < ix.t[t].n ? excerpt_at(&my.lists, ix.t[t].at * 8 + (i << bits_of[t]), 1u << bits_of[t]) : 0;
	return p ? p : nothing;
}

/* The first entry of t from lo to hi - 1 whose n bytes from `from` on are not less than the key; with behind = 1 the first one where they are more */
static uint32_t edge(int t, uint32_t lo, uint32_t hi, int from, const void *key, uint32_t n, int behind)
{
	while (lo < hi) {
		uint32_t mid = lo + (hi - lo) / 2;
		if (memcmp(at(t, mid) + from, key, n) < behind)
			lo = mid + 1;
		else
			hi = mid;
	}
	return lo;
}

/* The same for a number */
static uint32_t edge4(int t, uint32_t lo, uint32_t hi, int from, uint32_t n, int behind)
{
	n = __builtin_bswap32(n);
	return edge(t, lo, hi, from, &n, 4, behind);
}

/* ---------- notes ---------- */

static const struct note *note_of(uint32_t ref)
{
	const struct note *p = (const void *)excerpt_at(&my.notes, ref * 4, NOTE);
	uint32_t n = p ? p->bytes & ~3u : 0;
	if (n <= NOTE || n > 1024 || !(p = (const void *)excerpt_at(&my.notes, ref * 4, n)) || p->check != check(&p->mark, n - 4) || ((const char *)p)[n - 1])
		return 0;
	return p;
}

/* The names of this song go to `tag`, and what else its note says to my.note. Returns the name of its file, until something else is read; or 0 */
static const char *names_of(uint32_t ref)
{
	const struct note *p = note_of(ref);
	memset(&tag, 0, sizeof(tag) - sizeof(tag.text) + 1);
	if (!p || p->bytes & PLACE) {
		my.hurt |= ref > 0 && sound(&my.note_file);
		return 0;
	}
	my.note = *p;
	tag.number[0] = p->number & 4095;
	tag.number[1] = p->number >> 12;
	tag.number[VARIOUS] = p->bytes & VARIED;
	const char *s = p->text, *end = (const char *)p + (p->bytes & ~3);
	char *to = tag.text + 1;
	for (int f = ARTIST; f < NAMES; f++) {
		uint32_t n = (uint32_t)strlen(s) + 1;
		if (n > NAME || s + n >= end)
			return 0;
		if (n > 1)
			tag.at[f] = (uint16_t)(to - tag.text);
		memcpy(to, s, n);
		to += n;
		s += n;
	}
	return s;
}

/* Its path goes to `to`, which needs room for 512 bytes. 0 = it is not known */
static int path_of(uint32_t ref, char *to)
{
	char file[256];
	const char *s = names_of(ref);
	if (!s || strlen(s) >= sizeof(file))
		return 0;
	strcpy(file, s);
	const struct note *p = note_of(my.note.folder);
	if (!p || !(p->bytes & PLACE) || strlen(p->text) >= sizeof(file))
		return 0;
	path_join(to, p->text, file);
	return 1;
}

/* ---------- songs in the tables ---------- */

static int is_by(int t) { return t == BY_ARTIST || t == BY_ALBUM || t == BY_GENRE; }

/* By which names a table of songs is sorted; then comes TITLE */
static const uint8_t *names_in(int by)
{
	static const uint8_t names[] = { GENRE, ARTIST, ALBUM, TITLE };
	return names + (by == BY_ARTIST ? 1 : by == BY_ALBUM ? 2 : by == BY_GENRE ? 0 : 3);
}

/* What a name is sorted by, as in the first tables */
#define NAME_ENTRY (NAME_KEY + 8)
static void name_entry(uint8_t *to, int f) /* room for one byte more */
{
	*to = (uint8_t)f;
	name_key(to + 1, name(f));
	memset(to + NAME_KEY, 0, 8 + 1);
	if (f == ALBUM)
		memcpy(to + NAME_KEY, my.note.owner, 8);
}

/* The first n bytes of the entry that the song `ref` has in this table of songs. 0 = it has none */
static int song_entry(uint8_t *to, int by, uint32_t ref, uint32_t n)
{
	uint8_t key[NAME_ENTRY + 1], *end = to + n;
	if (!names_of(ref))
		return 0;
	for (const uint8_t *f = names_in(by); *f != TITLE && to < end; f++) {
		int t = ARTISTS + *f;
		name_entry(key, *f);
		uint32_t i = edge(t, 0, ix.t[t].n, 0, key, NAME_ENTRY, 0);
		if (memcmp(at(t, i), key, NAME_ENTRY))
			return 0;
		to = put3(to, i);
	}
	if (to >= end)
		return 1;
	*to++ = (uint8_t)(my.note.number >> 8);
	*to++ = (uint8_t)my.note.number;
	name_key(key, name(TITLE));
	ref = __builtin_bswap32(ref);
	memcpy(key + TITLE_KEY, &ref, 4);
	uint32_t i = edge(TITLES, 0, ix.songs, 0, key, TITLE_KEY + 4, 0);
	put3(to, i);
	return !memcmp(at(TITLES, i), key, TITLE_KEY + 4);
}

/* The first song of entry i of this table: its note. How many songs there are: my.many */
static uint32_t song_at(int t, uint32_t i)
{
	int by = t;
	my.many = 1;
	if (t > BY_ARTIST && !is_by(t)) {
		by = t < BY_ALBUM ? BY_ARTIST : t < BY_GENRE ? BY_ALBUM : BY_GENRE;
		uint32_t next = big4(at(t, i + 1) + 4);
		i = big4(at(t, i) + 4);
		my.many = (int)(next - i);
	}
	if (by != TITLES) {
		const uint8_t *f = names_in(by);
		int n = 2;
		for (; *f != TITLE; f++)
			n += 3;
		i = big3(at(by, i) + n);
	}
	return big4(at(TITLES, i) + TITLE_KEY);
}
