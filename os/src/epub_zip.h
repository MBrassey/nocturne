/* The list of the files in an archive (zip): where it is, and where a file is that it names. For epubapp.c and bookcover.c, whose `job` has `files`, `list` and
 * `before`. The numbers in it have 16 and 32 bits. A few programs write them with 64 bits, also where that is not needed (ZIP64): they stand in other places
 * then, and in the usual ones may be all ones. No archive here is as large as that, so the lower half of them is enough. */

enum {
	ZIP_END = 22,   /* bytes: the mark at the end of an archive, which tells where the list is; */
	ZIP_WIDE = 76,  /* the same with 64 bits, just before the mark, and what leads there; */
	ZIP_ENTRY = 46, /* an entry of the list, and behind it the name of the file and what else is told; */
	ZIP_MORE = 64,  /* so much of that is looked at, */
	ZIP_OVER = 24   /* and may be read behind it, if its own lengths are wrong */
};
#define NO_ROOM_THERE ~0u /* all ones: the number is in the other place */

static ALWAYS uint32_t four(const uint8_t *p) { uint32_t v; __builtin_memcpy(&v, p, 4); return v; } /* le32(), where there is no room for a call */

/* Is this the mark, at that place of the file? Then where the list begins is known now. What stands before it is in memory as well: ZIP_WIDE bytes, or all */
ALSO(PAPERS) static int list_from(const uint8_t *p, uint32_t place)
{
	const uint8_t *wide = p - ZIP_WIDE;
	uint32_t bytes = four(p + 12), at = four(p + 16);
	if (four(p) != TEXT4('P', 'K', 5, 6))
		return 0;
	job.files = le16(p + 10);
	if (place >= ZIP_WIDE && four(wide) == TEXT4('P', 'K', 6, 6)) {
		job.files = four(wide + 32);
		bytes = four(wide + 40);
		at = four(wide + 48);
		place -= ZIP_WIDE;
	}
	job.list = place - bytes;
	job.before = job.list - at; /* something may stand before the archive */
	return bytes <= place;
}

/* The file of this entry. more: what is told behind its name, n bytes. Of the wide numbers only those are there that have no room in the entry */
ALSO(PAPERS) static struct member file_from(const uint8_t *entry, const uint8_t *more, uint32_t n)
{
	struct member f = { four(entry + 42), four(entry + 20) };
	const uint8_t *end = more + (n < ZIP_MORE ? n : ZIP_MORE);
	while (more + 4 < end && le16(more) != 1)
		more += 4 + le16(more + 2);
	if (more + 4 < end) {
		more += four(entry + 24) == NO_ROOM_THERE ? 12 : 4; /* first how long the file is when it is unpacked */
		if (f.packed == NO_ROOM_THERE) {
			f.packed = four(more);
			more += 8;
		}
		if (f.at == NO_ROOM_THERE)
			f.at = four(more);
	}
	f.at += job.before;
	return f;
}
