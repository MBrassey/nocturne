/* What a song is called for whom looks for it: what its file says (libtags.h), and for the rest its name and its folder. Its entry has just been
 * read (fno), and `file` is open. Part of the two programs that find music, libapp.c and bigapp.c. */

/* Nothing in the file says what it is called: its name does, "07 Artist - Title.mp3" at best */
ALSO(TAGS) static void guess(void)
{
	char t[NAME], *title = t;
	pretty_name(t, NAME, fno.fname);
	while (*t == '0' && *title && *title < 'A') /* "07 Title", but "99 Luftballons" */
		title++;
	if (!*title)
		title = t;
	for (char *p = title; *p; p++)
		if (!tag.at[ARTIST] && !memcmp(p, " - ", 3)) {
			put(ARTIST, title, (uint32_t)(p - title), UTF8);
			title = p + 3;
		}
	put(TITLE, title, NAME, UTF8);
}

/* What the file says, and for the rest its name and its folder */
PART(TAGS) static void look_into(const char *folder)
{
	HERE(TAGS);
	read_names();
	if (!tag.at[TITLE])
		guess();
	put(TITLE, fno.fname, NAME, UTF8);
	put(TRACK, fno.fname, 3, UTF8); /* "07 Title.mp3" */
	if (!same_name(folder, "Music"))
		put(ALBUM, folder, NAME, UTF8);
	put(ARTIST, name(BAND), NAME, UTF8);
	for (int f = ARTIST; f < TITLE; f++)
		put(f, unknown, 7, UTF8);
}

/* Whoever made the whole album stands for all of its songs, BAND is then the artist of this one. `is`: the first four bytes of the band's key */
static inline __attribute__((always_inline)) void whose(uint32_t is)
{
	tag.number[VARIOUS] = is == KIND('V', 'A', 0, 0) || is == KIND('V', 'A', 'R', 'I');
	if (tag.at[BAND] && !tag.number[VARIOUS]) {
		uint16_t band = tag.at[BAND];
		tag.at[BAND] = tag.at[ARTIST];
		tag.at[ARTIST] = band;
	}
}
