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
#include "powermenu.h"
#include "settings.h"

int trial_on;
static uint32_t since;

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
	if (!(what & (TRIAL_WRITE | TRIAL_DRY)))
		return NAND_READS;
	TRIAL->starts = 1;
	trial_on = 1;
	stay_there();
	return what & TRIAL_WRITE ? NAND_NOTED : NAND_TRIES;
}

AT_START int trial_begin(void)
{
	if (!left())
		return 0;
	if (!trial_on)
		TRIAL->starts++;
	trial_on = 1;
	since = clock_ms();
	return TRIAL->what & TRIAL_SOAK;
}

/* A small file: written, read back, deleted. Then the settings as after a pause. Of a trial only the first part: the file system would not
 * find what was only tried. */
#define FILE_NAME "1:/A02TRY.TXT"
#define FILE_WORDS "Written by a test, and to be deleted by it.\r\n"
#define WROTE ((struct trial_wrote *)(NAND_LOOK + 1))
AT_START static void small_file(int only)
{
	struct trial_wrote *all = WROTE;
	FIL *f = (FIL *)(all + 1);
	char back[sizeof(FILE_WORDS)];
	UINT n = 0;
	_Static_assert(sizeof(struct nand_look) + sizeof(*all) + sizeof(*f) + sizeof(struct nand_wrong) <= CODEC_MEM, "more than the decoders' memory");
	memset(all, 0xff, sizeof(*all));
	all->magic = TRIAL_WROTE;
	nand_try(only ? NAND_TRIES : NAND_NOTED);
	for (int i = 0; i < (only ? 3 : 8); i++) {
		uint32_t t0 = clock_ms();
		int r = 0;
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
AT_START static void sums_of(uint32_t end, uint8_t *data, uint32_t size)
{
	struct summing *w = SUMMING;
	DIR dir;
	if (f_opendir(&dir, w->path))
		SUMS->bad++;
	else while (!f_readdir(&dir, &w->info) && w->info.fname[0]) {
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
			while (!r && !(r = f_read(&w->f, data, size, &got)) && got)
				for (uint32_t i = 0; i < got; i++)
					sum = w->table[(sum ^ data[i]) & 255] ^ sum >> 8;
			SUMS->bad += r != 0;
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

AT_START static void sums(void)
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
	SUMS->ms = clock_ms() - t0;
	SUMS->magic = TRIAL_SUMMED;
}

AT_START void trial_storage(void)
{
	int what = TRIAL->what;
	if (what & (TRIAL_DRY | TRIAL_WRITE))
		small_file(!(what & TRIAL_WRITE));
	if (what & TRIAL_SUMS)
		sums();
	else if (what & (TRIAL_LOOK | TRIAL_DRY | TRIAL_WRITE))
		nand_look();
	if (what & TRIAL_WRITE)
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
