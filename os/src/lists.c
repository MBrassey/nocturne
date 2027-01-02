/* See lists.h. Nothing of a list is kept in memory: it is read again from its start whenever something of it is needed. */
#include <string.h>
#include "lists.h"
#include "keys.h"
#include "library.h"
#include "app.h"
#include "player.h"
#include "fs.h"
#include "codec.h"
#include "nand.h"
#include "hw.h"

/* ---------- a text ---------- */

#define SECTOR 512 /* read one by one: diskio.c brings the next ones with it, and the music gets its turn after each */
#define LINE (int)sizeof(WORK->line)
#define MOST (4u << 20) /* of any text: with a hostile one it comes to an end, too */
_Static_assert(sizeof(struct work) <= sizeof(strip) && sizeof(WORK->in) == SECTOR + 4, "drawing buffer");

EXTRA struct reader reader;

/* After an error the card is started again by the next try, and files that were open are not any more. */
static int opened(FIL *f, const char *path)
{
	if (!path || !HAS(store_of(path)))
		return 0;
	player_fill();
	FRESULT r = f_open(f, path, FA_READ);
	if (store_again(r, path))
		r = f_open(f, path, FA_READ);
	return r == FR_OK;
}

void text_begin(FIL *f, const char *path)
{
	f_tell(f) = 0; /* reading begins there without f_lseek(), too */
	reader.file = f;
	reader.path = path;
	reader.at = reader.end = 0;
	reader.wide = 0;
}

/* The next character, -1 at the end. What is not UTF-8 is taken for Windows-1252, which differs from Latin-1 only here: */
static int character(void)
{
	static const uint16_t win[32] = { 0x20ac, 0x81, 0x201a, 0x192, 0x201e, 0x2026, 0x2020, 0x2021, 0x2c6, 0x2030, 0x160, 0x2039, 0x152, 0x8d, 0x17d, 0x8f,
		0x90, 0x2018, 0x2019, 0x201c, 0x201d, 0x2022, 0x2013, 0x2014, 0x2dc, 0x2122, 0x161, 0x203a, 0x153, 0x9d, 0x17e, 0x178 };
	uint8_t *in = WORK->in;
	uint32_t left = reader.end - reader.at;
	if (left < 4) { /* no character is longer */
		UINT n = 0;
		uint32_t at = (uint32_t)f_tell(reader.file);
		wdt_feed();
		player_fill();
		wait_sign();
		memmove(in, in + reader.at, left);
		if (at < MOST && f_read(reader.file, in + left, SECTOR, &n) != FR_OK && opened(reader.file, reader.path)) {
			f_lseek(reader.file, at);
			f_read(reader.file, in + left, SECTOR, &n);
		}
		reader.at = 0;
		reader.end = left += n;
		in[left] = '\n';
	}
	if (left < (reader.wide ? 2 : 1))
		return -1;
	const char *p = (char *)in + reader.at;
	int c = in[reader.at], d = in[reader.at + 1];
	reader.at += 2;
	if (reader.wide)
		return reader.wide == 0xff ? d << 8 | c : c << 8 | d;
	if (c + d == 0xff + 0xfe) {
		reader.wide = c;
		return '\n';
	}
	reader.at--;
	if (c < 0x80)
		return c;
	d = (int)g_next(&p);
	if (d == 0xfffd && (c != 0xef || p != (char *)in + reader.at + 2)) /* that is no letter. But it may stand there itself, in names that some program has broken */
		return c < 0xa0 ? win[c - 0x80] : c;
	reader.at = (uint32_t)(p - (char *)in);
	return d;
}
int text_line(void)
{
	char *line = WORK->line;
	int n = 0, c;
	do {
		if (!n)
			reader.line = (uint32_t)f_tell(reader.file) - reader.end + reader.at;
		c = character();
		if (c == '\t')
			c = ' ';
		if (c > '\r' && c != 0xfeff) {
			if (n > LINE - 5) {
				n -= LINE / 2;
				memmove(line, line + LINE / 2, (size_t)n);
			}
			n = put_utf8(line, n, LINE, c == '\\' ? '/' : (uint32_t)c);
		}
	} while (c > '\r' || (c >= 0 && !n));
	line[n] = 0;
	return n;
}

/* ---------- lists ---------- */

EXTRA char play_list[256];
static EXTRA struct {
	FIL file;
	const char *path;
	int memory;   /* it is `waiting` */
	int n;        /* entries read */
	uint32_t cut, sum; /* the last song was found without so many bytes of its path, and what they were */
} list;

uint32_t list_open(const char *path)
{
	list.path = path;
	list.n = 0;
	list.memory = path && *path == *IN_MEMORY;
	if (list.memory)
		return waiting.n;
	f_size(&list.file) = 0;
	int ok = opened(&list.file, path);
	text_begin(&list.file, path);
	return ok ? (uint32_t)f_size(&list.file) + 1 : 0;
}

char *list_name(void) { return path_name(WORK->line); }

int list_letters(char *to)
{
	const char *p = to;
	for (; (*to = *p); to++, p++)
		if (*p == '%' && hex_digit(p[1]) > 1 && hex_digit(p[2]) >= 0) {
			*to = (char)(hex_digit(p[1]) << 4 | hex_digit(p[2]));
			p += 2;
		}
	return p != to;
}

/* In a folder, too, a name of more than 255 bytes is none that the player has. */
int list_next(void)
{
	char *line = WORK->line, *p;
	if (list.memory)
		return (uint32_t)list.n < waiting.n ? ++list.n : 0;
	while (text_line()) {
		if (list_is_pls(list.path) && !memcmp(line, "File", 4) && (p = strchr(line, '='))) /* File1=path */
			memmove(line, p + 1, strlen(p));
		strcpy(WORK->written, line);
		list_letters(line);
		if (*WORK->written != '#' && player_supported(line) && strlen(list_name()) < sizeof(play_name))
			return ++list.n;
	}
	return 0;
}
int list_take(int n)
{
	if (n < list.n)
		list_open(list.path);
	while (list.n <= n)
		if (!list_next())
			return 0;
	return list_find();
}

int list_plays(void)
{
	if (list.memory) /* nobody changes that one */
		return list.n == np_idx + 1;
	return same_name(list_name(), play_name) || same_name(path_name(WORK->written), play_name);
}

/* Is it there, if its path without the first bytes is a whole one, or seen from the folder of the list, or from one of the places
 * for music? */
static int seen(const char *p)
{
	char *path = WORK->path;
	FIL f;
	for (int s = -1; s < SOURCES; s++) {
		strcpy(path, s < 0 ? list.path : source(MUSIC, s ^ 1 ^ 2 * store_of(list.path)));
		if (s < 0)
			path_up(path);
		if (s < 0 && (*p == '/' || !memcmp(p, "1:/", 3)))
			*path = 0;
		for (; !memcmp(p, "../", 3); p += 3)
			path_up(path);
		path_join(path, path, p);
		if (opened(&f, path)) {
			path_up(path);
			return strlen(path) < sizeof(play_dir) && strlen(list_name()) < sizeof(play_name);
		}
	}
	return 0;
}
static uint32_t sum_before(char *p)
{
	char c = *p;
	*p = 0;
	uint32_t sum = name_sum(WORK->written, 32);
	*p = c;
	return sum;
}

/* Does this end of the entry lead to a song: as it is written, since "%20" may be part of a name, or else with the letters that stand there for? */
static int leads(const char *p)
{
	return seen(strcpy(WORK->line, p)) || (list_letters(WORK->line) && seen(WORK->line));
}

/* The path may come from another computer. The longest end of it that is there counts, of the last MOST_ENDS and the whole. If it
 * begins as the last one did, that is the first guess. */
int list_find(void)
{
	char *p = WORK->written;
	int ends = 0;
	if (list.memory)
		return song_find(waiting.song[(uint8_t)(list.n - 1)], ~0u, 10000);
	if (strlen(p) > list.cut && sum_before(p + list.cut) == list.sum && leads(p + list.cut))
		return 1;
	for (char *q = p; *q; q++)
		ends += *q == '/';
	while (!leads(p))
		do {
			if (!ends--)
				return 0;
			p = strchr(p, '/') + 1;
		} while (ends >= MOST_ENDS);
	list.cut = (uint32_t)(p - WORK->written);
	list.sum = sum_before(p);
	return 1;
}

/* ---------- favourites ---------- */

static const char favourites[] = "/Music/Favorites.m3u8";
EXTRA int favourite, fav_due;

/* Reads on to the next entry that is the song which plays. A list that is no help is given up after a while. */
static int fav_next(void)
{
	uint32_t t0 = clock_ms();
	while (clock_ms() - t0 < 3000 && list_next())
		if (list_plays() && list_find() && same_name(list_name(), play_name) && same_name(WORK->path, play_dir))
			return 1;
	return 0;
}

/* If there is none where it belongs, the list in the other storage counts: that of a card, or that of a player whose place a card has taken. If
 * there is none at all, list.path is where it belongs. */
void fav_look(void)
{
	const char *here = own_file(favourites);
	favourite = ((list_open(here) || list_open(other_file(here)) || list_open(here)) && fav_next()) != fav_due;
}

/* Whenever the power goes away, the list is as before or as it should be, for nothing in it is written anew: a song goes behind its
 * end, and one that is no longer wanted becomes a comment, wherever it is in there (a hundred at a time). After an error FatFs
 * refuses all the rest. */
void fav_save(void)
{
	FIL f;
	UINT n;
	char *line = WORK->line;
	if (!fav_due)
		return;
	f_mkdir(own_file("/Music"));
	fav_look();
	int bad = f_open(&f, list.path, FA_WRITE | FA_OPEN_APPEND), most = 100;
	if (favourite) {
		if (bad) /* where a card has taken the place of the player, its list counts from now on */
			bad = own_open(&f, favourites, FA_WRITE | FA_OPEN_APPEND);
		*line = '\n';
		path_join(line + 1, play_dir, play_name);
		write_well(&f, line, strlen(line), &n);
		bad |= line[n];
	} else {
		do {
			bad |= f_lseek(&f, reader.line);
			bad |= f_write(&f, "#", 1, &n);
		} while (--most && fav_next());
	}
	player_fill();
	if (bad || f_close(&f) != FR_OK) {
		favourite = !favourite;
		app_say(no_save(list.path));
	}
	fav_due = 0;
	if (*play_list) /* it may be this one */
		pick(PICK_NONE, 0);
}
