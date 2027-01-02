#include <string.h>
#include "trial.h"
#include "codec.h"
#include "crash.h"
#include "hw.h"
#include "ff.h"
#include "keys.h"
#include "lcd.h" /* clock_ms() */
#include "library.h"
#include "nand.h"
#include "player.h"
#include "powermenu.h"
#include "sd.h"
#include "settings.h"

int trial_on;
static uint32_t since; /* or until when: late() */

static int left(void) { return TRIAL->magic == TRIAL_MAGIC && TRIAL->check == ~TRIAL_MAGIC; }

/* From now on a crash, or a chip that does not answer, ends in USB recovery at once, with all notes: the boot program would first look at
 * the tables of the storage. */
#ifdef SIM
#define stay_there() ((void)0)
#else
#define stay_there() (REG(0x130000) = 0xadf0adf0u) /* as power_recovery() */
#endif

AT_START int trial_writes(void)
{
	int what = left() && !TRIAL->starts ? TRIAL->what : 0;
	if (!(what & (TRIAL_START | TRIAL_WRITE | TRIAL_DRY | TRIAL_FILES)))
		return NAND_READS;
	TRIAL->starts = 1;
	trial_on = 1;
	stay_there();
	return what & (TRIAL_START | TRIAL_WRITE) ? NAND_NOTED : what & TRIAL_DRY ? NAND_TRIES : NAND_WRITES;
}

/* What has been noted while the storage started is still needed at the end: without it nobody could tell what was written by which of the two. Whoever uses the same memory in between
 * need not reach its beginning, so this is a sum of all of it */
static uint32_t noted;
AT_START static uint32_t sum_of_notes(void)
{
	uint32_t sum = 1;
	for (const uint32_t *p = codec_mem; p < (const uint32_t *)(NAND_LOOK + 1); p++)
		sum = (sum ^ *p) * 0x01000193u;
	return sum;
}

AT_START int trial_begin(void)
{
	if (!left())
		return 0;
	if (!trial_on)
		TRIAL->starts++;
	trial_on = 1;
	noted = sum_of_notes();
	since = clock_ms();
	return TRIAL->what & TRIAL_SOAK;
}

/* No part of a trial takes longer than this, in ms: it ends between two blocks or two files, and notes where. The cable is off meanwhile, and nobody gets at the player: with chips that
 * said nothing a look has once taken three quarters of an hour. Each has several times what it needs on a player that is nearly full. */
enum { LOOK_MOST = 180000, SMALL_MOST = 300000, SUMS_LAST = 480000, FILES_LAST = 1500000 };
AT_TRIAL static int late(void) { return (int32_t)(clock_ms() - since) > 0; }

/* A small file: written, read back, deleted. Then the settings as after a pause. Of a trial only the first part: the file system would not
 * find what was only tried. Nothing is written if the notes of the start are gone. */
#define FILE_NAME "1:/A02TRY.TXT"
#define FILE_WORDS "Written by a test, and to be deleted by it.\r\n"
#define WROTE ((struct trial_wrote *)(NAND_LOOK + 1))
AT_TRIAL static void small_file(int only)
{
	struct trial_wrote *all = WROTE;
	FIL *f = (FIL *)(all + 1);
	char back[sizeof(FILE_WORDS)];
	UINT n = 0;
	int gone = !only && sum_of_notes() != noted;
	_Static_assert(sizeof(struct nand_look) + sizeof(*all) + sizeof(*f) + sizeof(struct nand_wrong) <= CODEC_MEM, "more than the decoders' memory");
	memset(all, 0xff, sizeof(*all));
	all->magic = TRIAL_WROTE;
	nand_try(only ? NAND_TRIES : NAND_NOTED);
	for (int i = 0; i < (only ? 3 : 8); i++) {
		uint32_t t0 = clock_ms();
		int r = 0;
		if (gone || late()) {
			all->went[i] = gone ? NO_NOTES : TOO_LONG;
			break;
		}
		switch (i) {
		case 0: r = f_open(f, FILE_NAME, FA_WRITE | FA_CREATE_ALWAYS); break;
		case 1: r = f_write(f, FILE_WORDS, sizeof(back) - 1, &n); break;
		case 2: r = f_close(f); break;
		case 3: r = f_open(f, FILE_NAME, FA_READ); break;
		case 4: r = f_read(f, back, sizeof(back), &n) || n != sizeof(back) - 1 || memcmp(back, FILE_WORDS, n); break;
		case 5: r = f_unlink(FILE_NAME); break;
		case 6: settings_last(RECOVERY); break;
		case 7: r = f_open(f, "1:/A02OS.CFG", FA_READ); break;
		}
		all->went[i] = (uint8_t)r;
		all->ms[i] = (uint16_t)(clock_ms() - t0);
	}
	nand_try(NAND_READS);
}

/* The longer trial, in two runs. The first makes a folder with one file, then a hundred more of all sizes, then a large one, and reads them
 * all. The second, after another start, reads them again, writes every other one of the hundred anew, reads all, and deletes them. Half of
 * them are written as a list is, the others and the large one as a recording. What is in a file follows from its number, and from how often
 * it was written: no other page can pass for one of its own. No step is noted, as in everyday use, only how each stage went. */
#define FILES "1:/A02TRY"
#define MANY  102 /* the last one is the large one.. */
#define LARGE (100u << 20)
#define SMALL 200000u /* ..and the others have so many bytes at most, or less on a small disk */
#define CHUNK 2048u
#define FILED ((struct trial_files *)(NAND_LOOK + 1))
enum { READ_IT, WRITE_IT, DELETE_IT };
struct file_trial {
	FIL f;
	uint32_t want[CHUNK / 4], data[CHUNK / 4];
};
_Static_assert(sizeof(struct file_trial) <= sizeof(struct nand_look), "a file does not fit beside its notes");
_Static_assert(SHARED_BUF >= 16384, "no memory for a page");
AT_TRIAL static void took(struct trial_stage *is, uint32_t *since)
{
	uint32_t t = clock_ms() - *since;
	*since += t;
	if (t > is->longest)
		is->longest = (uint16_t)t;
}

AT_TRIAL static int one_file(uint32_t n, uint32_t age, int what, struct trial_stage *is)
{
	struct file_trial *w = (struct file_trial *)codec_mem;
	char path[] = FILES "/000";
	uint32_t most = FILED->large / 64 < SMALL ? FILED->large / 64 : SMALL, t = clock_ms(), word = (n << 8 | age) * 0x9e3779b1u,
	         size = n == MANY - 1 ? FILED->large : (n * 7919 + age * 104729) % (most + 1);
	int long_one = what == WRITE_IT && (n & 2 || n == MANY - 1);
	for (uint32_t i = sizeof(path) - 2; path[i] != '/'; i--, n /= 10)
		path[i] = (char)('0' + n % 10);
	if (what == DELETE_IT) {
		int r = f_unlink(path);
		took(is, &t);
		return r;
	}
	int r = f_open(&w->f, path, what == WRITE_IT ? FA_WRITE | FA_CREATE_ALWAYS : FA_READ);
	if (r)
		return r;
	if (what == READ_IT && f_size(&w->f) != size)
		r = OTHER_SIZE;
	if (long_one)
		nand_lend(shared_buf);
	for (uint32_t at = 0; !r && at < size; at += CHUNK) {
		UINT got, bytes = size - at < CHUNK ? size - at : CHUNK;
		for (uint32_t i = 0; i < CHUNK / 4; i++)
			w->want[i] = word + (at / 4 + i) * 0x85ebca77u;
		r = what == WRITE_IT ? f_write(&w->f, w->want, bytes, &got) : f_read(&w->f, w->data, bytes, &got);
		if (!r)
			r = got != bytes ? NO_ROOM : what == READ_IT && memcmp(w->data, w->want, bytes) ? OTHER_BYTES : 0;
		took(is, &t);
	}
	int ends = f_close(&w->f) | (long_one && nand_lend(0));
	took(is, &t);
	return r ? r : ends;
}

AT_TRIAL static void many_files(void)
{
	static const uint8_t stages[2][4][4] TRIAL_TABLE = { /* what, the first one, the one behind the last, how many further each time */
		{ { WRITE_IT, 0, 1, 1 }, { WRITE_IT, 1, MANY - 1, 1 }, { WRITE_IT, MANY - 1, MANY, 1 }, { READ_IT, 0, MANY, 1 } },
		{ { READ_IT, 0, MANY, 1 }, { WRITE_IT, 1, MANY - 1, 2 }, { READ_IT, 0, MANY, 1 }, { DELETE_IT, 0, MANY, 1 } } };
	struct trial_files *all = FILED;
	FIL *f = (FIL *)codec_mem;
	FATFS *fs;
	DWORD clusters;
	memset(all, 0, sizeof(*all));
	all->magic = TRIAL_FILED;
	nand_try(NAND_WRITES);
	all->again = f_mkdir(FILES) == FR_EXIST;
	if (all->again) {
		if (!f_open(f, FILES "/101", FA_READ))
			all->large = (uint32_t)f_size(f);
	} else if (!f_getfree("1:", &clusters, &fs)) {
		uint32_t per = (uint32_t)fs->csize * fs->ssize;
		all->large = clusters / 256 < LARGE / per ? clusters / 256 * per : LARGE;
	}
	for (uint32_t i = 0; i < 4 && !all->late; i++) {
		const uint8_t *now = stages[all->again][i];
		struct trial_stage *is = all->stage + i;
		uint32_t t0 = clock_ms(), far = TRIAL->what & TRIAL_FAR && !all->again ? nand_chip(1 + i) : 0;
		if (far) /* FatFs looks for room from there on */
			fs->last_clst = (DWORD)((far / (fs->ssize / 512) - fs->database) / fs->csize) + 2;
		all->stages++;
		for (uint32_t n = now[1]; n < now[2]; n += now[3]) {
			if (late()) {
				all->late = (uint16_t)(n + 1);
				break;
			}
			int r = one_file(n, all->again && i && n & 1 && n < MANY - 1 ? 2 : 1, now[0], is);
			if (r && !is->wrong++) {
				is->first = (uint8_t)n;
				is->why = (uint8_t)r;
			}
			is->files++;
		}
		if (now[0] == DELETE_IT && !all->late)
			f_unlink(FILES);
		is->ms = clock_ms() - t0;
	}
	nand_try(NAND_READS);
}

/* Every file in a folder, and in those inside. path has `end` letters. */
#define SUMS ((struct trial_sums *)codec_mem)
#define SUMS_PATH 512
struct summing {
	FIL f;
	FILINFO info;
	char path[SUMS_PATH];
	uint32_t table[256];
};
#define SUMMING ((struct summing *)((char *)codec_mem + CODEC_MEM - sizeof(struct summing)))
#define SUMS_MOST ((CODEC_MEM - sizeof(struct summing) - sizeof(struct trial_sums)) / 12)
AT_TRIAL static void sums_of(uint32_t end, uint8_t *data, uint32_t size)
{
	struct summing *w = SUMMING;
	DIR dir;
	if (f_opendir(&dir, w->path))
		SUMS->bad++;
	else while (!SUMS->ms && !f_readdir(&dir, &w->info) && w->info.fname[0]) {
		uint32_t next = end + 1 + (uint32_t)strlen(w->info.fname), name = name_sum(w->info.fname, 32), sum = ~0u;
		UINT got;
		if (next >= SUMS_PATH) {
			SUMS->bad++;
			continue;
		}
		w->path[end] = '/';
		strcpy(w->path + end + 1, w->info.fname);
		if (w->info.fattrib & AM_DIR) {
			sums_of(next, data, size);
		} else {
			uint32_t bytes = (uint32_t)w->info.fsize;
			int r = f_open(&w->f, w->path, FA_READ);
			while (!r && !(r = f_read(&w->f, data, size, &got)) && got) {
				for (uint32_t i = 0; i < got; i++)
					sum = w->table[(sum ^ data[i]) & 255] ^ sum >> 8;
				if (late()) {
					SUMS->ms = 1u << 31;
					r = TOO_LONG;
				}
			}
			SUMS->bad += r && r != TOO_LONG;
			if (SUMS->files++ < SUMS_MOST) {
				uint32_t *to = SUMS->file[SUMS->files - 1];
				to[0] = name;
				to[1] = bytes;
				to[2] = r ? 0 : ~sum;
			}
		}
		w->path[end] = 0;
	}
}

AT_TRIAL static void sums(void)
{
	uint32_t data[4096], t0 = clock_ms(); /* a page of the flash */
	memset(SUMS, 0, sizeof(*SUMS));
	for (uint32_t i = 0; i < 256; i++) {
		uint32_t c = i;
		for (int k = 0; k < 8; k++)
			c = c >> 1 ^ (c & 1 ? 0xedb88320u : 0);
		SUMMING->table[i] = c;
	}
	strcpy(SUMMING->path, "1:");
	sums_of(2, (uint8_t *)data, sizeof(data));
	if (!SUMS->ms && SUMS->files + 2u < SUMS_MOST) {
		uint32_t *to = SUMS->file[SUMS->files];
		SUMS->files += 3;
		to[0] = 0;
		nand_strays(data, since, to + 1);
	}
	SUMS->ms |= clock_ms() - t0;
	SUMS->magic = TRIAL_SUMMED;
}

/* What only the real card can tell: how long its first write takes, a new folder, and writes that are short. Its free space is counted before, and once
 * more when all of it is deleted again. */
#define CARD_FILE   "/A02TRY.TMP"
#define CARD_PLACE  "/A02TRY" /* as FILES in the other storage */
#define CARD_INSIDE CARD_PLACE "/A02TRY.TMP"
#define CARD_PIECE 4096u
struct card_trial {
	struct trial_card is;
	FIL f;
	DIR place;
	uint32_t want[CARD_PIECE / 4], data[CARD_PIECE / 4];
};
_Static_assert(sizeof(struct card_trial) <= CODEC_MEM, "more than the decoders' memory");

/* µs since both clocks said that. cycles() come round after 44 seconds */
AT_TRIAL static uint32_t passed(uint32_t ms, uint32_t c)
{
	c = cycles() - c;
	ms = clock_ms() - ms;
	return ms > 40000 ? ms * 1000 : c / (CYCLES_PER_MS / 1000);
}

/* 0 = nothing of it is on the card any more. What was there before the trial is from one that was cut short, as nobody else uses these names. But a
 * folder with anything else in it stays, and so does a file that is called like the folder */
AT_TRIAL static int card_cleared(struct card_trial *w)
{
	f_unlink(CARD_FILE);
	if (f_opendir(&w->place, CARD_PLACE) == FR_OK) {
		f_unlink(CARD_INSIDE);
		f_unlink(CARD_PLACE);
	}
	return f_open(&w->f, CARD_FILE, FA_READ) != FR_NO_FILE || f_open(&w->f, CARD_PLACE, FA_READ) != FR_NO_FILE
		|| f_opendir(&w->place, CARD_PLACE) != FR_NO_PATH; /* f_stat() is only there while Files copies (link.ld) */
}

/* Counted, whatever the card has noted of that. ~0 = it cannot be */
AT_TRIAL static int card_free(uint32_t *free)
{
	FATFS *fs = &store_fs[CARD];
	DWORD n = 0;
	fs->free_clst = ~0u;
	int r = f_getfree("", &n, &fs);
	*free = r ? ~0u : n;
	return r;
}

/* The i-th piece of the file is written, or read and compared. series: each has its own bytes */
AT_TRIAL static int card_piece(struct card_trial *w, uint32_t i, int series, uint32_t *us)
{
	UINT n = 0;
	for (uint32_t k = 0; k < CARD_PIECE / 4; k++)
		w->want[k] = (uint32_t)(series * CARD_PIECES + (int)i + 1) * 0x9e3779b1u + k * 0x85ebca77u;
	uint32_t ms = clock_ms(), c = cycles();
	int r = us ? f_write(&w->f, w->want, CARD_PIECE, &n) : f_read(&w->f, w->data, CARD_PIECE, &n);
	if (!r && us && series)
		r = f_sync(&w->f);
	if (us)
		*us = passed(ms, c);
	return r ? r : n != CARD_PIECE ? (us ? NO_ROOM : OTHER_SIZE) : !us && memcmp(w->want, w->data, CARD_PIECE) ? OTHER_BYTES : 0;
}

AT_TRIAL static int card_pieces(struct card_trial *w, int series, int reads)
{
	int r = f_lseek(&w->f, 0);
	for (uint32_t i = 0; !r && i < CARD_PIECES; i++)
		r = late() ? TOO_LONG : card_piece(w, i, series, reads ? 0 : &w->is.piece[series][i]);
	return r;
}

AT_TRIAL static int card_step(struct card_trial *w, int step)
{
	switch (step) {
	case CARD_STARTS: case CARD_STARTS_AGAIN: return store_mount(CARD);
	case CARD_COUNTS: case CARD_COUNTS_AGAIN: return card_free(&w->is.free[step == CARD_COUNTS_AGAIN]);
	case CARD_OPENS: return f_open(&w->f, CARD_FILE, FA_WRITE | FA_CREATE_NEW);
	case CARD_WRITES: return card_piece(w, 0, 0, &w->is.piece[0][0]);
	case CARD_CLOSES: return f_close(&w->f);
	case CARD_FOLDER: return f_mkdir(CARD_PLACE);
	case CARD_OPENS_THERE: return f_open(&w->f, CARD_INSIDE, FA_READ | FA_WRITE | FA_CREATE_NEW);
	case CARD_PIECE_AFTER_PIECE: return card_pieces(w, 0, 0);
	case CARD_SAVES: return f_sync(&w->f);
	case CARD_EACH_SAVED: return card_pieces(w, 1, 0);
	case CARD_READS: return card_pieces(w, 1, 1);
	case CARD_DELETES:
		f_close(&w->f);
		return card_cleared(w);
	default: /* CARD_LOOKS */
		w->is.left = store_mount(CARD) || card_cleared(w);
		return (int)w->is.left;
	}
}

/* Is it the card that was in when the computer asked, and may it be written? If a computer had it until now, the player has taken it back (safe_stop()) */
AT_TRIAL static int card_refused(struct card_trial *w)
{
	uint32_t asked[2];
	memcpy(asked, (const void *)(TRIAL->step + TRIAL_STEPS - 4), sizeof(asked));
	if (disk_card() != 1 || sd_id != asked[0] || sd_sectors != asked[1])
		return CARD_IS_ANOTHER;
	return sd_locked ? CARD_IS_LOCKED : !can_write(CARD) ? CARD_IS_CLOSED : card_cleared(w) ? CARD_HAS_THAT : 0;
}

/* Once a step has failed, only those follow that take away what is there */
AT_TRIAL static void card_times(void)
{
	struct card_trial *w = (struct card_trial *)codec_mem;
	struct trial_card *is = &w->is;
	const FATFS *fs = &store_fs[CARD];
	memset(w, 0, sizeof(*w));
	is->refused = (uint8_t)card_refused(w);
	for (int i = 0; i < CARD_STEPS && !is->refused; i++) {
		uint32_t ms = clock_ms(), c = cycles();
		if (is->why && i < CARD_DELETES)
			continue;
		int r = i < CARD_DELETES && late() ? TOO_LONG : card_step(w, i);
		is->us[i] = passed(ms, c);
		if (r && !is->why) {
			is->why = (uint8_t)r;
			is->at = (uint8_t)i;
		}
	}
	is->card = sd_id;
	is->sectors = sd_sectors;
	is->kind = fs->fs_type;
	is->cluster = (uint32_t)fs->csize * fs->ssize;
	is->clusters = fs->n_fatent - 2;
	is->magic = TRIAL_CARDED;
}

AT_TRIAL void trial_storage(void)
{
	int what = TRIAL->what;
	since = clock_ms() + (what & TRIAL_SUMS ? SUMS_LAST : what & TRIAL_FILES ? FILES_LAST : what & TRIAL_WRITE ? SMALL_MOST : LOOK_MOST);
	if (what == TRIAL_CARD)
		card_times();
	if (what & (TRIAL_DRY | TRIAL_WRITE))
		small_file(!(what & TRIAL_WRITE));
	else if (what & TRIAL_FILES)
		many_files();
	if (what & TRIAL_SUMS)
		sums();
	else if (what & (TRIAL_LOOK | TRIAL_DRY | TRIAL_START | TRIAL_WRITE | TRIAL_FILES))
		nand_look(LOOK_MOST);
	if (what & (TRIAL_START | TRIAL_WRITE))
		nand_tried();
}

int far_key;
int trial_key(void)
{
	int k = far_key;
	far_key = KEY_NONE;
	if (k)
		return k;
	if (!TRIAL->starts || TRIAL->magic != TRIAL_MAGIC)
		return KEY_NONE;
	uint32_t step = TRIAL->starts == 1 && TRIAL->at < TRIAL_STEPS ? TRIAL->step[TRIAL->at] : 0;
	if (clock_ms() - since < (step >> 4) * 20)
		return KEY_NONE;
	since = clock_ms();
	if (step) {
		TRIAL->at++;
		return step & 15;
	}
	TRIAL->end = TRIAL->starts == 1 ? TRIAL_DONE : TRIAL_BROKEN;
	TRIAL->magic = 0;
	power_leave(1);
	return KEY_BACK; /* the cable was pulled out */
}
