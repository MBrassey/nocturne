/* Lists follow what has another name or another folder now. Part of namejob.c.
 *
 * All are read, wherever Music looks for lists. An entry is changed if it has led there (led()) and does not any more as it is written. All else in
 * a list stays as it is, byte for byte: the new list is written beside the old one, and then takes its place (rewrite()). */

static char list[PATH], old_list[PATH]; /* the one it is about. It may have gone itself: its entries are those that it had there */
static uint8_t gone_too;
static FIL from, to;
static uint8_t raw[sizeof(WORK->path)] __attribute__((aligned(4))); /* a line as it is in there */
static uint8_t full[4096] __attribute__((aligned(4))); /* on its way into the new one */
static uint32_t filled;
static FRESULT written;

/* The list that is being read goes on there */
static void read_on(uint32_t at)
{
	f_lseek(reader.file, at);
	reader.at = reader.end = 0;
}
static void next_line(void)
{
	uint32_t at = (uint32_t)f_tell(reader.file) - reader.end + reader.at;
	if (tell_so())
		read_on(at);
}

/* How many folders are in this path? For the storages several "/" are the same as one. */
static int slashes(const char *s)
{
	int n = 0;
	for (; *s; s++)
		n += *s == '/' && s[1] != '/';
	return n;
}

static int there(const char *p)
{
	FIL f;
	music();
	return f_open(&f, p, FA_READ) == FR_OK;
}
static int there_too(const char *p) /* also a folder */
{
	DIR d;
	return there(p) || f_opendir(&d, p) == FR_OK;
}

/* What an entry is, seen from the folder of a list, if it is no whole path; or, with s = 0 and more, from one of the places for music */
static void seen_from(char *to, const char *from, int s, const char *entry)
{
	strcpy(to, s < 0 ? from : source(MUSIC, s ^ 1 ^ 2 * store_of(from)));
	if (s < 0)
		path_up(to);
	if (s < 0 && (*entry == '/' || !memcmp(entry, "1:/", 3)))
		*to = 0;
	for (; !memcmp(entry, "../", 3) && (s >= 0 || from != list || *path_name(to)); entry += 3) /* above the top is nothing, for a computer */
		if (s < 0)
			path_up(to);
	path_join(to, to, entry);
	for (char *a = to, *b = to; (*a = *b); b++)
		a += *b != '/' || b[1] != '/';
}

/* Where has the entry just read led, in the order of list_find()? 1 = to `target`, and as it is written it does not any more: that comes in place of what
 * ends behind so many of its folders; -1 = there it leads as it is; 0 = nowhere. Unless it has to be sure, nothing is looked up, and 1 means only that
 * it may be so. */
static int folders;
static const char *target;
static uint8_t webby, nearer; /* "%20" and the like stand in it for letters; seen from the new place there is another song before it */
static int leads(const char *p, int s, int sure)
{
	char *to = WORK->path, *now = (char *)raw;
	seen_from(to, old_list, s, WORK->line);
	strcpy(now, to);
	if (gone_too)
		seen_from(now, list, s, WORK->line);
	const char *rest = behind(to);
	folders = slashes(WORK->written);
	target = to;
	if (rest && !(sure && GOES && !gone_too && there(to))) { /* that one: it was stopped when not all of them had gone */
		if (strlen(is) + strlen(rest) >= PATH)
			return 0;
		if (folders >= slashes(rest) && slashes(WORK->line) == slashes(p)) {
			folders -= slashes(rest);
			target = is;
		} /* else it is not in there, as the list is or was in that folder itself; or a code stands for one "/" */
		strcpy(to, append(strcpy(path, is), rest));
	}
	if (sure && !there(to)) {
		nearer |= gone_too && there(now);
		return 0;
	}
	return strcmp(now, to) || nearer ? 1 : -sure;
}

/* The same, seen from the folder of the list or from any of the places for music; as it is written, or with its codes taken for letters */
static int leads_somewhere(const char *p, int sure)
{
	strcpy(WORK->line, p);
	for (webby = 0; webby < 2 && (!webby || list_letters(WORK->line)); webby++)
		for (int s = -1; s < SOURCES; s++) {
			int so = leads(p, s, sure);
			if (so)
				return so;
		}
	return 0;
}

/* And if it leads nowhere, without its first folders, one after the other */
static int led(int sure)
{
	const char *p = WORK->written;
	int ends = 0, so;
	nearer = 0;
	for (const char *c = p; *c; c++)
		ends += *c == '/';
	while (!(so = leads_somewhere(p, sure)) && ends)
		do
			p = strchr(p, '/') + 1;
		while (--ends >= MOST_ENDS);
	return so;
}

/* Has it the name in it at all? */
static int names_it(const char *entry)
{
	for (const char *p = entry; p; p = strchr(p, '/')) {
		p += *p == '/';
		const char *rest = beyond(p, path_name(was));
		if (rest && (!*rest || *rest == '/'))
			return 1;
	}
	return 0;
}

/* Does the entry just read lead nowhere now, and was it there before? Nearly none has the name in it, and to find out where one leads takes long. Only one
 * from a list that is or was in that folder itself may do without. */
static int concerned(void) { return (behind(old_list) || names_it(WORK->line) || names_it(WORK->written)) && led(0) && led(1) > 0; }

static void add(const void *p, uint32_t n)
{
	for (UINT k, done; n && written == FR_OK; n -= k) {
		k = n < sizeof(full) - filled ? n : sizeof(full) - filled;
		memcpy(full + filled, p, k);
		p = (const uint8_t *)p + k;
		filled += k;
		if (filled < sizeof(full))
			continue;
		filled = 0;
		written = f_write(&to, full, sizeof(full), &done); /* in whole sectors: the note has no room for others */
		if (written == FR_OK && done < sizeof(full))
			written = FR_DENIED;
		music();
	}
}

/* one character, as this list has them */
static void letter(uint32_t c)
{
	char b[5];
	if (!reader.wide) {
		int n = put_utf8(b, 0, sizeof(b), c);
		add(b, (uint32_t)n);
		return;
	}
	if (c > 0xffff) {
		letter(0xd7c0 + (c >> 10));
		c = 0xdc00 | (c & 0x3ff);
	}
	int high = reader.wide == 0xff;
	b[high] = (char)(c >> 8);
	b[!high] = (char)c;
	add(b, 2);
}

static void words(const char *s, int as_address)
{
	static const char digit[] = "0123456789ABCDEF";
	while (*s)
		if (as_address && !((uint8_t)((*s | 32) - 'a') < 26 || (uint8_t)(*s - '-') < 13)) { /* a letter, or one of -./0123456789 */
			letter('%');
			letter((uint8_t)digit[(uint8_t)*s >> 4]);
			letter((uint8_t)digit[*s++ & 15]);
		} else {
			letter(g_next(&s));
		}
}

/* Those from `a` to `b` of the old one */
static void as_before(uint32_t a, uint32_t b)
{
	UINT n = 1;
	for (; a < b && n && written == FR_OK; a += n) {
		written = f_lseek(&from, a);
		n = 1024 - a % 512; /* then whole sectors */
		n = b - a < n ? b - a : n;
		if (written == FR_OK)
			written = f_read(&from, raw, n, &n);
		add(raw, n);
		next_line();
	}
}

/* Character i of the line in raw[], which has n bytes; 0 = that was all */
static uint32_t raw_at(uint32_t i, UINT n)
{
	const uint8_t *p = raw + i;
	if (i + 2 > n)
		return !reader.wide && i < n ? *p : 0;
	return !reader.wide ? *p : reader.wide == 0xff ? *p | (uint32_t)p[1] << 8 : p[1] | (uint32_t)*p << 8;
}

/* In the line that was read last: where the name begins that comes behind so many folders, and where it ends */
static int name_in_line(int before, uint32_t *a, uint32_t *b)
{
	uint32_t step = reader.wide ? 2 : 1, i = 0, c;
	UINT n;
	if (f_lseek(&from, reader.line) != FR_OK || f_read(&from, raw, sizeof(raw), &n) != FR_OK)
		return 0;
	int first = !before && list_is_pls(list), file = 1; /* "File1=", with nothing before it but the mark of such texts */
	i = !memcmp(raw, "\xef\xbb\xbf", 3) ? 3 : 0;
	uint32_t start = *a = i;
	for (; (c = raw_at(i, n)) > '\r' || c == '\t'; i += step) {
		uint32_t k = (i - start) / step, next = raw_at(i + step, n);
		if (k < 4 && c != (0x656c6946u >> 8 * k & 0xff))
			file = 0;
		if (c == '=' && first && file) {
			file = 0;
			*a = i + step;
		} else if ((c == '/' || c == '\\') && next != '/' && next != '\\') {
			if (!before--)
				break;
			*a = i + step;
		}
	}
	*a += reader.line;
	*b = reader.line + i;
	return before <= 0 && i < sizeof(raw) - 2;
}

static const char fresh[] = "A02OS.NEW"; /* the new one is called so until it is whole */
static const char *beside(void)
{
	strcpy(path_name(strcpy(path, list)), fresh);
	return path;
}

/* Does this list have its paths like web addresses: with codes, and never a space? Then a "%" becomes a code as well, also in an entry that had nothing so far
 * that looks like one: other programs would take it for the beginning of a code. The player finds the song either way. */
static int addresses(void)
{
	uint32_t at = reader.line;
	int codes = 0, spaces = 0;
	read_on(0);
	while (list_next()) {
		codes |= strcmp(WORK->line, WORK->written) != 0;
		spaces |= strchr(WORK->written, ' ') != 0;
		next_line();
	}
	read_on(at);
	return codes && !spaces;
}

/* After a move the whole path is another one. A list that has it from the top of the storage, as the player writes its favorites, gets it like that;
 * one of a computer, seen from its own folder. */
static const char *from_list(void)
{
	const char *was_so = WORK->written;
	size_t same = 0;
	if (*was_so == '/' || !memcmp(was_so, "1:/", 3) || store_of(list) != store_of(target))
		return strcpy(path, target);
	for (size_t i = 0; list[i] && list[i] == target[i]; i++)
		if (target[i] == '/')
			same = i + 1;
	*path = 0;
	for (const char *up = strchr(list + same, '/'); up; up = strchr(up + 1, '/'))
		append(path, "../");
	return append(path, target + same);
}

/* The old list goes, and the new one is called as that was. */
static FRESULT take_its_place(void)
{
	DIR d;
	FRESULT r = f_unlink(list);
	path_up(strcpy(path, list));
	if (r == FR_OK)
		r = f_opendir(&d, path);
	while (r == FR_OK && (r = f_readdir(&d, &fno)) == FR_OK && fno.fname[0])
		if (!strcmp(fno.fname, fresh))
			return f_newname(&d, f_place(&d), list);
	return FR_INT_ERR;
}

/* The list anew, beside the old one: the same but for the names and paths that it is about */
static FRESULT rewrite(void)
{
	uint32_t at = 0, a, b;
	UINT n;
	FRESULT r = f_open(&from, list, FA_READ | FA_WRITE); /* one that is locked stays as it is */
	if (r == FR_OK)
		r = f_open(&to, beside(), FA_WRITE | FA_CREATE_ALWAYS);
	if (r == FR_OK)
		r = so_far();
	if (r != FR_OK)
		return r;
	written = FR_OK;
	filled = 0;
	read_on(reader.line); /* with the first one that it is about */
	int codes = (strchr(is, '%') || strchr(was, '%')) && addresses();
	while (written == FR_OK && list_next()) {
		if (!concerned() || !name_in_line(folders, &a, &b)) {
			next_line();
			continue;
		}
		const char *name = path_name(is);
		if (GOES || target != is) { /* also the way there */
			uint32_t first;
			name_in_line(0, &a, &first);
			name = from_list();
			folders = 0;
		}
		webby |= codes && !list_letters(strcpy(WORK->line, WORK->written)); /* now: as_before() may draw, and WORK is where pictures are made */
		as_before(at, a);
		if (!folders && !webby && (*name == '#' || !memcmp(name, "File", 4))) /* a line that begins with that is no entry, or File1=... of a .pls */
			words("./", 0);
		words(name, webby);
		at = b;
	}
	as_before(at, (uint32_t)f_size(&from));
	if (written == FR_OK && filled) {
		written = f_write(&to, full, filled, &n);
		if (written == FR_OK && n < filled)
			written = FR_DENIED;
	}
	r = f_close(&to);
	if (written != FR_OK) /* it is full */
		f_unlink(beside());
	return written != FR_OK ? written : r != FR_OK ? FR_INT_ERR : take_its_place();
}

static void look_through(const char *p)
{
	int found = 0;
	strcpy(list, p);
	gone_too = GOES && before(old_list, list);
	if (!gone_too)
		strcpy(old_list, list);
	if (lost || player_supported(list) || !can_write(store_of(list)) || !list_open(list))
		return;
	while (!found && list_next()) {
		found = concerned();
		if (!found)
			next_line();
	}
	if (found)
		noted(list, rewrite);
}

/* All lists where Music looks for them, on both storages */
static void all_lists(void)
{
	const char *p = own_file(QUEUE);
	if (p)
		look_through(p);
	for (int s = 0; s < STORES; s++)
		if (can_write(s))
			through(s ? "1:/" : "/", "uU8sS" /* .m3u, .m3u8, .pls */, look_through);
}
