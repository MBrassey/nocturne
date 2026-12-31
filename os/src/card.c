/* Files: checks a card, and formats one as the SD Association does it. See files.h. */
#include "files.h"
#include "fileui.h"
#include "player.h"
#include "codec.h"
#include "diskio.h"
#include "sd.h"

enum { QUIET, ASKED, RUN, SHOW }; /* ASKED: app_ask() */
static uint8_t page, formats, bad; /* bad: how it ended (fileui.h) */
static struct card card;
static const char *title, *head;
static char text[120];
static uint32_t work_done, work_all, shown_t, rev;
static uint8_t *const buf = (uint8_t *)codec_mem; /* once the music has stopped */
static uint32_t today; /* the date, as FatFs has it */
enum { STEP = 32 };                              /* sectors, and what it holds of them */

static void show(int p)
{
	page = (uint8_t)p;
	ui_scroll = sel = glide = 0;
	rows = 2;
	shown_t = clock_ms();
	app_draw(0, LCD_H);
}

static void result(int how, const char *h, const char *t)
{
	title = !formats ? "Check card" : how ? "Not finished" : "Formatted";
	bad = (uint8_t)how;
	head = h;
	if (t != text)
		strcpy(text, t);
	show(SHOW);
}

/* Something could not be read or written. */
static void failed(void)
{
	if (!disk_card())
		result(ALARM, "No card", formats ? "You took it out. Put it in and start again." : "You took it out.");
	else if (sd_id != card.id)
		result(ALARM, "Another card", "This is not the same card. Nothing on it was changed.");
	else
		result(ALARM, "Damaged", formats ? "It saves nothing. Use another card." : "Copy your files to another card and use that one.");
}

/* ---------- formatting ---------- */

/* What is written: parts of the card that are empty but for their first sectors. sum: of what should be there */
enum { EMPTY, BOOT, TABLE, BITMAP, LETTERS, ROOT, FOLDER, PARTITIONS };
enum { FOLDERS = 4 }; /* each takes a cluster after that of the root folder */
static struct region { uint32_t at, n, sum; uint8_t what; } region[12];
static int regions, now, pass, reading;
static uint32_t pos;
static uint32_t start, table, table_n, data, per, clusters; /* where all is, in sectors of the card; per: in a cluster */
static uint32_t letters_n, letters_sum;
static uint8_t ex; /* exFAT */

static void add(uint32_t at, uint32_t n, int what)
{
	struct region *r = &region[regions++];
	r->at = at;
	r->n = n;
	r->what = (uint8_t)what;
	work_all += 2 * n;
}

/* The tables end and the files begin at a multiple of the card's own large blocks, and no cluster crosses one: that is what
 * makes a card fast and lets it live long. Up to 32 GB it is FAT32, above that exFAT. 0 = it is too small */
static int layout(void)
{
	uint32_t all = sd_sectors, unit = 8192;
	ex = all > 64u << 20;
	add(0, 34, EMPTY); /* any older list of partitions, and its copy at the end */
	add(all - 33, 33, EMPTY);
	if (ex) {
		unit = all <= 1u << 28 ? 32768 : all <= 1u << 30 ? 65536 : 131072;
		start = unit;
		table = unit + unit / 2;
		data = 2 * unit;
		per = unit / 128;
		clusters = (all - data) / per;
		table_n = (clusters + 2 + 127) / 128;
		add(start, 24, BOOT);
		add(table - 64, 64, EMPTY);
		add(table, table_n, TABLE);
		add(data, per, BITMAP);
		add(data + per, per, LETTERS);
		add(data + 2 * per, per, ROOT);
		add(data + 3 * per, FOLDERS * per, EMPTY);
	} else {
		if (all < 100000)
			return 0;
		start = unit;
		for (per = 64; per; per /= 2) {
			for (data = 2 * unit;; data += unit) {
				clusters = (all - data) / per;
				table_n = (clusters + 2 + 127) / 128;
				if (data >= start + 64 + 2 * table_n) /* what filejob.c notes about a job lies in front of the tables */
					break;
			}
			if (clusters > 65600) /* with fewer it would be FAT16 */
				break;
		}
		table = data - 2 * table_n;
		add(start, table - start, BOOT);
		add(table, table_n, TABLE);
		add(table + table_n, table_n, TABLE);
		add(data, per, ROOT);
		for (uint32_t i = 1; i <= FOLDERS; i++)
			add(data + i * per, per, FOLDER);
	}
	add(0, 1, PARTITIONS); /* the last: until then it is a card without anything */
	return 1;
}

static void put16(uint8_t *p, uint32_t v) { p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); }
static void put32(uint8_t *p, uint32_t v) { put16(p, v); put16(p + 2, v >> 16); }

/* cylinder, head and sector, as nobody has used them for long */
static void old_place(uint8_t *p, uint32_t at)
{
	uint32_t c = at / (255 * 63);
	p[0] = (uint8_t)(c > 1023 ? 254 : at / 63 % 255);
	p[1] = (uint8_t)(c > 1023 ? 255 : (at % 63 + 1) | (c >> 2 & 0xc0));
	p[2] = (uint8_t)(c > 1023 ? 255 : c);
}

static uint32_t turned(const uint8_t *p, uint32_t n, uint32_t h, int boot)
{
	for (uint32_t i = 0; i < n; i++)
		if (!boot || (i != 106 && i != 107 && i != 112))
			h = (h << 31 | h >> 1) + p[i];
	return h;
}

/* What each letter is in capitals, for all 65,536: where 128 or more stay as they are, FFFF and how many. */
static void letters(uint16_t *t)
{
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
	letters_sum = turned((uint8_t *)t, letters_n, 0, 0);
}

/* the entries of the folders in the root folder */
static void folders(uint8_t *b)
{
	static const char name[FOLDERS][8] = { "Music", "Photos", "Videos", "Books" };
	for (uint32_t i = 0; i < FOLDERS; i++) {
		const char *s = name[i];
		uint32_t n = strlen(s), h = 0;
		if (ex) {
			memcpy(b, "\x85\2\0\0\x10", 5);
			for (int k = 8; k < 20; k += 4)
				put32(b + k, today);
			b[32] = 0xc0;
			b[33] = 3; /* in one piece */
			b[35] = (uint8_t)n;
			b[64] = 0xc1;
			for (uint32_t k = 0; k < n; k++) {
				b[66 + 2 * k] = (uint8_t)s[k];
				h = ((h << 15 | h >> 1) + (s[k] & 0xdf)) & 0xffff;
				h = (h << 15 | h >> 1) & 0xffff;
			}
			put16(b + 36, h);
			put32(b + 40, per * 512);
			put32(b + 52, 5 + i);
			put32(b + 56, per * 512);
			h = 0;
			for (int k = 0; k < 96; k++)
				if (k != 2 && k != 3)
					h = ((h << 15 | h >> 1) + b[k]) & 0xffff;
			put16(b + 2, h);
			b += 96;
			continue;
		}
		uint8_t *e = b + 32; /* the short name, and before it the one with small letters */
		memset(e, ' ', 11);
		for (uint32_t k = 0; k < n; k++)
			e[k] = s[k] & 0xdf;
		for (int k = 0; k < 11; k++)
			h = ((h << 7 | h >> 1) + e[k]) & 0xff;
		e[11] = 0x10;
		put32(e + 14, today);
		put32(e + 22, today);
		put16(e + 26, 3 + i);
		b[0] = 0x41;
		b[11] = 0x0f;
		b[13] = (uint8_t)h;
		for (uint32_t k = 0, at = 1; k < 13; k++, at += at == 9 ? 5 : at == 24 ? 4 : 2)
			put16(b + at, k < n ? (uint32_t)s[k] : k == n ? 0 : 0xffff);
		b += 64;
	}
}

/* the first sectors of a part, in buf */
static void build(int what)
{
	uint8_t *b = buf;
	uint32_t *w = (uint32_t *)buf, size = data - start + clusters * per;
	memset(b, 0, STEP * 512);
	switch (what) {
	case BOOT:
		b[510] = 0x55;
		b[511] = 0xaa;
		if (!ex) {
			memcpy(b, "\xeb\x58\x90MSDOS5.0\0\2", 13);
			b[13] = (uint8_t)per;
			put16(b + 14, table - start);
			b[16] = 2;
			b[21] = 0xf8;
			b[24] = 63;
			b[26] = 255;
			w[7] = start;
			w[8] = size;
			w[9] = table_n;
			w[11] = 2;
			b[48] = 1;
			b[50] = 6;
			b[64] = 0x80;
			b[66] = 0x29;
			put32(b + 67, card.id ^ clock_ms());
			memcpy(b + 71, "NO NAME    FAT32   ", 19);
			memcpy(b + 512, "RRaA", 4); /* how much is free */
			memcpy(b + 512 + 484, "rrAa", 4);
			w[128 + 122] = clusters - 1 - FOLDERS;
			w[128 + 123] = 3 + FOLDERS;
			w[128 + 127] = 0xaa550000;
			memcpy(b + 6 * 512, b, 1024);
			break;
		}
		memcpy(b, "\xeb\x76\x90" "EXFAT   ", 11);
		w[16] = start;
		w[18] = size;
		w[20] = table - start;
		w[21] = table_n;
		w[22] = data - start;
		w[23] = clusters;
		w[24] = 4;
		w[25] = card.id ^ clock_ms();
		b[105] = 1;
		b[108] = 9;
		while (1u << b[109] < per)
			b[109]++;
		b[110] = 1;
		b[111] = 0x80;
		for (int i = 2; i < 10; i++)
			w[i * 128 - 1] = 0xaa550000;
		w[11 * 128] = turned(b, 11 * 512, 0, 1);
		for (int i = 1; i < 128; i++)
			w[11 * 128 + i] = w[11 * 128];
		memcpy(b + 12 * 512, b, 12 * 512);
		break;
	case TABLE: /* the clusters in use, each the last of its file: on exFAT first the two below, then the root and the folders */
		w[0] = ex ? 0xfffffff8 : 0x0ffffff8;
		for (int i = 1; i < (ex ? 5 : 3) + FOLDERS; i++)
			w[i] = ex ? 0xffffffff : 0x0fffffff;
		break;
	case BITMAP:
		b[0] = (1 << (3 + FOLDERS)) - 1;
		break;
	case LETTERS:
		letters((uint16_t *)buf);
		break;
	case FOLDER: /* itself and the one above */
		memcpy(b, ".          \x10", 12);
		put32(b + 22, today);
		put16(b + 26, (region[now].at - data) / per + 2);
		memcpy(b + 32, "..         \x10", 12);
		put32(b + 54, today);
		break;
	case ROOT:
		if (!ex) {
			folders(b);
			break;
		}
		b[0] = 0x83; /* no name */
		b[32] = 0x81;
		w[8 + 5] = 2;
		w[8 + 6] = (clusters + 7) / 8;
		b[64] = 0x82;
		w[16 + 1] = letters_sum;
		w[16 + 5] = 3;
		w[16 + 6] = letters_n;
		folders(b + 96);
		break;
	case PARTITIONS:
		put32(b + 440, card.id ^ clock_ms());
		b += 446;
		old_place(b + 1, start);
		b[4] = ex ? 7 : start + size <= 16450560 ? 0x0b : 0x0c;
		old_place(b + 5, start + size - 1);
		put32(b + 8, start);
		put32(b + 12, size);
		put16(b + 64, 0xaa55);
	}
}

/* All is written and was read again: now it has to be a card like any other. */
static void use(void)
{
	if (!card_start()) {
		failed();
		return;
	}
	if (store_of(play_dir) == CARD) /* the song that could go on */
		play_name[0] = 0;
	amount(text, (uint64_t)sd_sectors * 512);
	result(WELL, "Ready", append(append(text, ex ? " exFAT," : " FAT32,"), " with folders for your files."));
}

/* The next 16 KB. First the old list of partitions goes, then all is written but the new one, and that comes last: whenever it
 * is cut short, the card is empty and can be formatted again. What was written is read again after each of the three. */
static void format(void)
{
	int last = !pass ? 1 : pass == 1 ? regions - 1 : regions;
	if (now == last) {
		pos = 0;
		if (!reading) {
			now = !pass ? 0 : pass == 1 ? 1 : regions - 1;
			reading = 1;
			return;
		}
		reading = 0;
		if (!pass && card_start()) /* it was switched off and on, and still has its files */
			result(ALARM, "Broken card", "It saves nothing new. Copy your files to another card.");
		else if (!pass && !disk_card())
			failed();
		else if (pass == 2)
			use();
		pass++;
		return;
	}
	struct region *r = &region[now];
	uint32_t n = r->n - pos < STEP ? r->n - pos : STEP;
	if (!reading) {
		if (pos)
			memset(buf, 0, n * 512);
		else
			build(r->what);
		r->sum = sum(buf, n * 512, pos ? r->sum : 1);
	}
	if (reading ? sd_read(r->at + pos, n, buf) : sd_write(r->at + pos, n, buf)) {
		failed();
		return;
	}
	static uint32_t seen;
	if (reading)
		seen = sum(buf, n * 512, pos ? seen : 1);
	pos += n;
	work_done += n;
	if (pos == r->n) {
		if (reading && seen != r->sum) {
			result(ALARM, "Broken card", "It loses your files. Use another card.");
			return;
		}
		pos = 0;
		now++;
	}
}

/* ---------- checking ---------- */

enum { TWINS = 19, PLACES = 16, READS = PLACES * 8, WRITES = PLACES * 4 }; /* pieces */
static FATFS *fs;
static struct { uint32_t at, n; } spot[PLACES]; /* where it is written: free clusters */
static struct speed { uint32_t sectors, us, worst; } speed[2];
static uint32_t retries;
static uint32_t seed; /* what is written is something else each time: a card that keeps nothing still has the last */
static int step;

/* Reads or writes, and takes the time. */
static int timed(int write, uint32_t at, uint32_t n)
{
	struct speed *s = &speed[write];
	uint32_t t = cycles();
	int ok = write ? disk_write(CARD, buf, at, n) == RES_OK : !sd_read(at, n, buf);
	t = (cycles() - t) / (CYCLES_PER_MS / 1000);
	s->us += t;
	s->sectors += n;
	s->worst = t > s->worst ? t : s->worst;
	return ok;
}

/* The last free clusters in the i-th sixteenth of the storage, 64 KB of them if there are so many in a row: nothing is lost by
 * writing there. 4 KB of its table are read. */
static int find_spot(int i)
{
	int bits = fs->fs_type == FS_EXFAT ? 1 : fs->fs_type == FS_FAT12 ? 12 : fs->fs_type == FS_FAT16 ? 16 : 32;
	uint32_t first = bits == 1 ? 2 : 0, all = fs->n_fatent - first; /* cluster of the first entry, and how many there are */
	uint32_t from = (uint32_t)((uint64_t)all * (uint32_t)i / PLACES), to = (uint32_t)((uint64_t)all * (uint32_t)(i + 1) / PLACES);
	uint32_t in = bits == 12 ? all : 32768u / (uint32_t)bits, part = to ? (to - 1) / in : 0; /* entries in what is read, and which of them */
	uint32_t most = 128 / fs->csize + (fs->csize > 128), run = 0, best = 0, at = 0;
	const uint32_t *w = (uint32_t *)buf;
	spot[i].n = 0;
	if (disk_read(CARD, buf, (bits == 1 ? fs->bitbase : fs->fatbase) + part * 8, bits == 12 ? fs->fsize : 8) != RES_OK)
		return 0;
	from = from > part * in ? from : part * in;
	for (uint32_t c = from + (!from && bits != 1 ? 2 : 0); c < to; c++) {
		uint32_t k = c - part * in, used = bits == 1 ? w[k / 32] >> k % 32 & 1 : bits == 16 ? ((uint16_t *)w)[k] : w[k];
		if (bits == 12)
			used = (buf[k * 3 / 2] | (uint32_t)buf[k * 3 / 2 + 1] << 8) >> (k & 1) * 4 & 0xfff;
		run = used & 0x0fffffff ? 0 : run < most ? run + 1 : most;
		if (run && run >= best) {
			best = run;
			at = first + c + 1 - run;
		}
	}
	if (best) {
		spot[i].at = (uint32_t)fs->database + (at - 2) * fs->csize;
		spot[i].n = best * fs->csize < 128 ? best * fs->csize : 128;
	}
	return 1;
}

static void verdict(void)
{
	const struct speed *r = &speed[0], *w = &speed[1];
	const char *t = sd_locked || (fs && !can_write(CARD)) ? "Fast enough, but it can't be changed." : !fs ? "It can be read. Format it to use it here." :
	                !w->sectors ? "It is full, but fast enough." : "Fast enough for everything.";
	if (sd_retries - retries > 4)
		result(ALARM, "Bad contact", "Take the card out and put it in again.");
	else if (r->worst > 150000 || r->sectors * 500 < r->us) /* less than a megabyte in a second */
		result(SO_SO, "Slow", "Songs may take a moment to start.");
	else if (w->worst > 500000 || w->sectors * 1500 < w->us)
		result(SO_SO, "Slow to write", "It copies slowly, but it is fine.");
	else
		result(WELL, "The card is fine", t);
}

static void check(void)
{
	static uint32_t mbr;
	uint32_t *w = (uint32_t *)buf;
	int i = step++, ok = 1;
	work_done = (uint32_t)step;
	if (i < TWINS) { /* A card that has less room than it says begins anew after that: sector 0 is there again. */
		uint32_t at = i ? 1u << (13 + i) : 0;
		if (at < sd_sectors) {
			ok = !sd_read(at, 1, buf);
			uint32_t h = sum(buf, 512, 1);
			if (!i)
				mbr = buf[510] == 0x55 ? h : 0;
			else if (ok && h == mbr) {
				result(ALARM, "Fake card", "It holds much less than it says and loses your files. Use another card.");
				return;
			}
		}
	} else if ((i -= TWINS) < READS) {
		ok = timed(0, (sd_sectors - 4096) / (PLACES - 1) * (uint32_t)(i / 8) / STEP * STEP + (uint32_t)(i % 8) * STEP, STEP);
	} else if ((i -= READS) < 2 * WRITES && fs && can_write(CARD)) {
		int back = i >= WRITES, s = (i %= WRITES) / 4;
		uint32_t at = (uint32_t)(i % 4) * STEP, n;
		if (!back && !at)
			ok = find_spot(s);
		if (ok && at < spot[s].n) {
			n = spot[s].n - at < STEP ? spot[s].n - at : STEP;
			for (uint32_t k = 0; k < n * 128 && !back; k++)
				w[k] = ((uint32_t)i << 20 ^ seed ^ k) * 2654435761u;
			ok = back ? disk_read(CARD, buf, spot[s].at + at, n) == RES_OK : timed(1, spot[s].at + at, n);
			for (uint32_t k = 0; k < n * 128 && back && ok; k++)
				ok = w[k] == ((uint32_t)i << 20 ^ seed ^ k) * 2654435761u;
		}
	} else {
		verdict();
		return;
	}
	if (!ok)
		failed();
}

/* ---------- */

static void run(void)
{
	if (song_file.obj.fs)
		app_alone(-1);
	title = formats ? "Formatting" : "Checking";
	seed = cycles() ^ clock_ms() << 12;
	today = get_fattime();
	show(RUN);
}

static int work(void)
{
	if (page != RUN)
		return 0;
	if (song_file.obj.fs) /* until it has ended */
		return 1;
	uint32_t t = clock_ms();
	do {
		if (sd_id != card.id)
			failed();
		else if (formats)
			format();
		else
			check();
		wdt_feed();
	} while (page == RUN && clock_ms() - t < 12);
	return page != RUN ? 0 : 1 + formats; /* nobody could read a card that is half formatted: an alarm waits */
}

static void scene(void)
{
	static const char *const answer[] = { "Go on", "Not now" };
	const char *who = card.name[0] ? card.name : "SD card";
	char s[24];
	g_grad(T->bg, T->bg2);
	ui_status(title, T->dim);
	if (page <= ASKED) {
		scene_answers(answer);
		tell(20, row_y(0), &i_card, who, "The music stops.");
		return;
	}
	if (page == RUN) {
		progress((int)((uint64_t)work_done * 4096 / work_all));
		centred(94, who, T->text);
		amount(s, card.all);
		if (formats) {
			centred(113, "Leave the card in", T->dim);
			time_left(s, shown_t, work_done, work_all); /* its size, as long as that is not known */
			centred(133, s, T->dim);
			return;
		}
		centred(110, append(append(s, " "), card.kind), T->dim);
		centred(126, work_done < TWINS + READS ? "Reading" : "Writing", T->dim);
		ui_button(3, KEY_Y, &k_back, "Stop");
		return;
	}
	ui_button(-3, KEY_Y, &k_play, "OK");
	int shown = bad == ALARM || !speed[0].us ? 0 : 1 + (speed[1].us != 0); /* how fast it reads, and writes */
	ended(shown ? 126 - 15 * (shown - 1) : 140, shown_t, bad, head, text);
	for (int i = 0; i < shown; i++) {
		amount(s, (uint64_t)speed[i].sectors * 512 * 1000000 / speed[i].us);
		fact(127 - (shown - 1 - i) * 15, i ? "Writes" : "Reads", append(s, "/s"), T->accent);
	}
}

/* What is on the card cannot be brought back. */
static void begin(void)
{
	if (!formats) {
		run();
		return;
	}
	amount(text, card.used);
	append(text, " of files");
	page = ASKED;
	app_ask(&i_card, card.name[0] ? card.name : "SD card", !fs ? "Can't be read here" : card.used ? text : "Almost empty", "Delete all");
}

static int open(void)
{
	DIR d;
	if (app_page & PAGE_OVER) {
		app_page &= (uint8_t)~PAGE_OVER;
		result(SO_SO, "Stopped", "The alarm rang.");
		return 1;
	}
	formats = app_page == CARD_FORMAT;
	memcpy(&card, scratch, sizeof(card));
	app_page = card.direct ? PAGE_CARD : PAGE_CARD_HERE;
	title = formats ? "Format card" : "Check card";
	fs = f_opendir(&d, "/") == FR_OK ? d.obj.fs : 0;
	retries = sd_retries;
	rev = store_rev;
	work_all = formats ? 0 : TWINS + READS + (fs && can_write(CARD) ? 2 * WRITES : 0);
	if (formats && (sd_locked || !layout()))
		result(ALARM, sd_locked ? "Locked" : "Too small", sd_locked ? "It can't be changed. Old cards do that: copy your files to another card." :
		       "This card is too small to be formatted here.");
	else if (song_file.obj.fs)
		show(QUIET);
	else
		begin();
	return 1;
}

static int key(int k)
{
	if (page == RUN)
		return formats || k != KEY_BACK;
	if (page == SHOW)
		return k != KEY_BACK && k != KEY_PREV && k != KEY_PLAY;
	if (k == KEY_YES) {
		run();
		return 1;
	}
	int row = answer_key(k);
	if (!row)
		begin();
	return row <= 0 && row != -2;
}

static void tick(void)
{
	static uint32_t t;
	app_busy = (uint8_t)work();
	uint32_t now_t = clock_ms();
	if (page <= ASKED) {
		answer_tick();
		if (page == ASKED || rev != store_rev) /* the answer was no; or it was pulled out */
			app_busy = APP_OVER;
	} else if (page == RUN ? now_t - t > 90 : now_t - shown_t < 300) {
		t = now_t;
		app_draw(20, 130);
	}
}

static void close(void) { make_way(page == RUN); }

APP_HEAD app_card = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 0 };
