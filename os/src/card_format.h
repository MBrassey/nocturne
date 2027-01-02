/* Formats a card as the SD Association's own program does it. Part of card.c. Whatever reads or writes returns 0 when the card did not do that.
 *
 * First the old list of partitions goes (WIPE), then all is written but the new one (BODY), and that comes last (LIST): whenever it is cut
 * short, the card is empty and can be formatted again. What was written is read again after each of the three. */
enum { WIPE, BODY, LIST };

enum { FOLDERS = 4 };
static const char folder[FOLDERS][8] = { "Music", "Photos", "Videos", "Books" }; /* each takes a cluster after that of the root folder */
static uint32_t today; /* the date, as FatFs has it */

/* Where all is, in sectors of the card */
static struct {
	uint32_t start, size;         /* the partition */
	uint32_t table, table_n;      /* the (first) table of the clusters in use, and how long it is */
	uint32_t data, per, clusters; /* where the clusters begin; sectors in one; how many there are */
	uint8_t ex;                   /* exFAT */
} vol;

/* What is written: parts of the card that are empty but for their first sectors, and these are made in buf, which is empty before */
static struct region {
	uint32_t at, n, sum; /* sum: of what should be there */
	void (*make)(void);  /* 0 = they are empty, too */
} region[12];
static int regions, now;  /* so many; the one that is written or read */
static uint32_t pos;      /* and so many sectors of it are done */
static int pass, reading; /* WIPE and so on; what was written in it is read again */

static void add(uint32_t at, uint32_t n, void (*make)(void))
{
	struct region *r = &region[regions++];
	r->at = at;
	r->n = n;
	r->make = make;
	work_all += 2 * n;
}

static void put16(uint8_t *p, uint32_t v) { p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); }
static void put32(uint8_t *p, uint32_t v) { put16(p, v); put16(p + 2, v >> 16); }

/* By which a computer knows this card from others */
static uint32_t number(void) { return card.id ^ clock_ms(); }

/* All sums in both file systems are made like this: h, of 8, 16 or 32 bits, is turned by one of them before each byte is added */
static uint32_t turned(uint32_t h, int bits, const uint8_t *p, uint32_t n)
{
	while (n--)
		h = ((h << (bits - 1) | h >> 1) + *p++) & 0xffffffffu >> (32 - bits);
	return h;
}

/* ---------- what both file systems have ---------- */

/* cylinder, head and sector, as nobody has used them for long */
static void old_place(uint8_t *p, uint32_t at)
{
	uint32_t c = at / (255 * 63);
	p[0] = (uint8_t)(c > 1023 ? 254 : at / 63 % 255);
	p[1] = (uint8_t)(c > 1023 ? 255 : (at % 63 + 1) | (c >> 2 & 0xc0));
	p[2] = (uint8_t)(c > 1023 ? 255 : c);
}

/* the list of partitions, with one */
static void partitions(void)
{
	uint8_t *b = buf + 446;
	put32(buf + 440, number());
	old_place(b + 1, vol.start);
	b[4] = vol.ex ? 7 : vol.start + vol.size <= 16450560 ? 0x0b : 0x0c;
	old_place(b + 5, vol.start + vol.size - 1);
	put32(b + 8, vol.start);
	put32(b + 12, vol.size);
	put16(buf + 510, 0xaa55);
}

/* the clusters in use, each the last of its file: on exFAT first those of bitmap() and letters(), then the root and the folders */
static void table(void)
{
	uint32_t *w = (uint32_t *)buf, last = vol.ex ? 0xffffffff : 0x0fffffff;
	w[0] = last - 7;
	for (int i = 1; i < (vol.ex ? 5 : 3) + FOLDERS; i++)
		w[i] = last;
}

/* ---------- FAT32 ---------- */

static void boot_fat32(void)
{
	uint8_t *b = buf;
	uint32_t *w = (uint32_t *)buf;
	memcpy(b, "\xeb\x58\x90MSDOS5.0\0\2", 13); /* 512 bytes in a sector */
	b[13] = (uint8_t)vol.per;
	put16(b + 14, vol.table - vol.start);
	b[16] = 2; /* tables */
	b[21] = 0xf8;
	b[24] = 63; /* sectors and heads, for old_place() */
	b[26] = 255;
	w[28 / 4] = vol.start;
	w[32 / 4] = vol.size;
	w[36 / 4] = vol.table_n;
	w[44 / 4] = 2; /* the cluster of the root folder */
	b[48] = 1;     /* the sector that says how much is free, */
	b[50] = 6;     /* and the first of the two once more */
	b[64] = 0x80;
	b[66] = 0x29;
	put32(b + 67, number());
	memcpy(b + 71, "NO NAME    FAT32   ", 19);
	w[508 / 4] = 0xaa550000;
	memcpy(b + 512, "RRaA", 4);
	memcpy(b + 512 + 484, "rrAa", 4);
	w[(512 + 488) / 4] = vol.clusters - 1 - FOLDERS; /* free, */
	w[(512 + 492) / 4] = 3 + FOLDERS;                /* and the first of them */
	w[(512 + 508) / 4] = 0xaa550000;
	memcpy(b + 6 * 512, b, 1024);
}

/* the short names, and before each the one with small letters */
static void root_fat32(void)
{
	uint8_t *b = buf;
	for (uint32_t i = 0; i < FOLDERS; i++, b += 64) {
		const char *s = folder[i];
		uint8_t *e = b + 32;
		uint32_t n = strlen(s);
		memset(e, ' ', 11);
		for (uint32_t k = 0; k < n; k++)
			e[k] = s[k] & 0xdf;
		b[0] = 0x41;
		b[11] = 0x0f;
		b[13] = (uint8_t)turned(0, 8, e, 11);
		for (uint32_t k = 0, at = 1; k < 13; k++, at += at == 9 ? 5 : at == 24 ? 4 : 2)
			put16(b + at, k < n ? (uint32_t)s[k] : k == n ? 0 : 0xffff);
		e[11] = 0x10;
		put32(e + 14, today);
		put32(e + 22, today);
		put16(e + 26, 3 + i);
	}
}

/* in each folder: itself and the one above */
static void folder_fat32(void)
{
	memcpy(buf, ".          \x10", 12);
	put32(buf + 22, today);
	put16(buf + 26, (region[now].at - vol.data) / vol.per + 2);
	memcpy(buf + 32, "..         \x10", 12);
	put32(buf + 54, today);
}

/* ---------- exFAT ---------- */

static uint32_t letters_n, letters_sum;

static void boot_exfat(void)
{
	uint8_t *b = buf;
	uint32_t *w = (uint32_t *)buf;
	memcpy(b, "\xeb\x76\x90" "EXFAT   ", 11);
	w[64 / 4] = vol.start;
	w[72 / 4] = vol.size;
	w[80 / 4] = vol.table - vol.start;
	w[84 / 4] = vol.table_n;
	w[88 / 4] = vol.data - vol.start;
	w[92 / 4] = vol.clusters;
	w[96 / 4] = 4; /* the cluster of the root folder */
	w[100 / 4] = number();
	b[105] = 1; /* version 1.0 */
	b[108] = 9; /* 512 bytes in a sector */
	while (1u << b[109] < vol.per)
		b[109]++;
	b[110] = 1; /* table */
	b[111] = 0x80;
	for (int i = 1; i < 10; i++)
		w[i * 128 - 1] = 0xaa550000;
	uint32_t h = turned(turned(0, 32, b, 106), 32, b + 108, 4); /* without what changes: whether it is in order, and how full it is */
	h = turned(h, 32, b + 113, 11 * 512 - 113);
	for (int i = 0; i < 128; i++)
		w[11 * 128 + i] = h;
	memcpy(b + 12 * 512, b, 12 * 512);
}

/* the clusters in use: its own, that of letters(), the root and the folders */
static void bitmap(void) { buf[0] = (1 << (3 + FOLDERS)) - 1; }

/* What each letter is in capitals, for all 65,536: where 128 or more stay as they are, FFFF and how many. */
static void letters(void)
{
	uint16_t *t = (uint16_t *)buf;
	uint32_t n = 0;
	for (uint32_t c = 0, run; c < 0x10000;) {
		for (run = 0; c + run < 0x10000 && ff_wtoupper(c + run) == c + run; run++)
			if (!(run & 511))
				wdt_feed();
		if (run >= 128) {
			t[n++] = 0xffff;
			t[n++] = (uint16_t)run;
			c += run;
		} else {
			for (run += !run; run--; c++)
				t[n++] = (uint16_t)ff_wtoupper(c);
		}
	}
	letters_n = 2 * n;
	letters_sum = turned(0, 32, buf, letters_n);
}

/* It begins with that there is no name for the card, and with where bitmap() and letters() are */
static void root_exfat(void)
{
	uint8_t *b = buf;
	uint32_t *w = (uint32_t *)buf;
	b[0] = 0x83;
	b[32] = 0x81;
	w[(32 + 20) / 4] = 2;
	w[(32 + 24) / 4] = (vol.clusters + 7) / 8;
	b[64] = 0x82;
	w[(64 + 4) / 4] = letters_sum;
	w[(64 + 20) / 4] = 3;
	w[(64 + 24) / 4] = letters_n;
	for (uint32_t i = 0; i < FOLDERS; i++) {
		const char *s = folder[i];
		uint32_t n = strlen(s);
		b += 96;
		w += 96 / 4;
		memcpy(b, "\x85\2\0\0\x10", 5);
		w[8 / 4] = w[12 / 4] = w[16 / 4] = today;
		b[32] = 0xc0;
		b[33] = 3; /* in one piece */
		b[35] = (uint8_t)n;
		w[40 / 4] = w[56 / 4] = vol.per * 512;
		w[52 / 4] = 5 + i;
		b[64] = 0xc1;
		for (uint32_t k = 0; k < n; k++)
			b[66 + 2 * k] = s[k] & 0xdf;
		put16(b + 36, turned(0, 16, b + 66, 2 * n)); /* of the name in capitals */
		for (uint32_t k = 0; k < n; k++)
			b[66 + 2 * k] = (uint8_t)s[k];
		put16(b + 2, turned(turned(0, 16, b, 2), 16, b + 4, 92)); /* of all but itself */
	}
}

/* ---------- where it goes ---------- */

/* So many clusters have room from vol.data on */
static void count(void)
{
	vol.clusters = (sd_sectors - vol.data) / vol.per;
	vol.table_n = (vol.clusters + 2 + 127) / 128;
}

static int plan_fat32(void)
{
	const uint32_t unit = 8192; /* 4 MB */
	if (sd_sectors < 100000)
		return 0;
	vol.start = unit;
	for (vol.per = 64; vol.per; vol.per /= 2) {
		vol.data = unit;
		do {
			vol.data += unit;
			count();
		} while (vol.data < vol.start + 64 + 2 * vol.table_n); /* what filejob.c notes about a job lies in front of the tables */
		if (vol.clusters > 65600) /* with fewer it would be FAT16 */
			break;
	}
	vol.table = vol.data - 2 * vol.table_n;
	add(vol.start, vol.table - vol.start, boot_fat32);
	add(vol.table, vol.table_n, table);
	add(vol.table + vol.table_n, vol.table_n, table);
	add(vol.data, vol.per, root_fat32);
	for (uint32_t i = 1; i <= FOLDERS; i++)
		add(vol.data + i * vol.per, vol.per, folder_fat32);
	return 1;
}

static void plan_exfat(void)
{
	uint32_t unit = sd_sectors <= 1u << 28 ? 32768 : sd_sectors <= 1u << 30 ? 65536 : 131072; /* 16 MB up to 128 GB, 32 MB up to 512 GB, 64 MB */
	vol.start = unit;
	vol.table = unit + unit / 2;
	vol.data = 2 * unit;
	vol.per = unit / 128;
	count();
	add(vol.start, 24, boot_exfat);
	add(vol.table - 64, 64, 0);
	add(vol.table, vol.table_n, table);
	add(vol.data, vol.per, bitmap);
	add(vol.data + vol.per, vol.per, letters);
	add(vol.data + 2 * vol.per, vol.per, root_exfat);
	add(vol.data + 3 * vol.per, FOLDERS * vol.per, 0);
}

/* The tables end and the files begin at a multiple of the card's own large blocks, and no cluster crosses one: that is what
 * makes a card fast and lets it live long. Up to 32 GB it is FAT32, above that exFAT. 0 = it is too small */
static int plan(void)
{
	add(0, 34, 0); /* any older list of partitions, and its copy at the end */
	add(sd_sectors - 33, 33, 0);
	vol.ex = sd_sectors > 64u << 20;
	if (vol.ex)
		plan_exfat();
	else if (!plan_fat32())
		return 0;
	vol.size = vol.data - vol.start + vol.clusters * vol.per;
	add(0, 1, partitions); /* the last: until then it is a card without anything */
	return 1;
}

/* ---------- writing ---------- */

/* All is written and was read again: now it has to be a card like any other. */
static int use(void)
{
	if (!card_start())
		return 0;
	if (store_of(play_dir) == CARD) /* the song that could go on */
		play_name[0] = 0;
	char b[TR_ROOM];
	amount(b, (uint64_t)sd_sectors * 512);
	tr_put(text, "_, with folders for your files", append(append(b, " "), vol.ex ? "exFAT" : "FAT32"));
	result(WELL, "Ready", text);
	return 1;
}

/* A pass has the regions from this one on, up to the first of the next */
static int first_of(int p) { return p == WIPE ? 0 : p == BODY ? 1 : p == LIST ? regions - 1 : regions; }

/* All of it was written, and now it is read; or it was read, and now comes the next */
static int turn(void)
{
	reading = !reading;
	if (reading) {
		now = first_of(pass);
		return 1;
	}
	if (pass == LIST)
		return use();
	if (pass++ == BODY)
		return 1;
	real.before = work_done;
	if (!card_start())
		return disk_card();
	result(ALARM, "Broken card", "It saves nothing new. Copy your files to another card"); /* it was switched off and on, and still has its files */
	return 1;
}

/* The next 16 KB */
static int format(void)
{
	if (pass == BODY && real.step != KNOWN)
		return measure();
	if (now == first_of(pass + 1))
		return turn();
	static uint32_t seen;
	struct region *r = &region[now];
	uint32_t n = r->n - pos < STEP ? r->n - pos : STEP;
	if (reading) {
		if (sd_read(r->at + pos, n, buf))
			return 0;
		seen = sum(buf, n * 512, pos ? seen : 1);
	} else {
		memset(buf, 0, n * 512);
		if (!pos && r->make)
			r->make();
		r->sum = sum(buf, n * 512, pos ? r->sum : 1);
		if (sd_write(r->at + pos, n, buf))
			return 0;
	}
	pos += n;
	work_done += n;
	if (pos < r->n)
		return 1;
	if (reading && seen != r->sum)
		result(ALARM, "Broken card", "It loses your files. Use another card");
	pos = 0;
	now++;
	return 1;
}
