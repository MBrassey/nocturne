/* FatFs must be left alone while it is at work. It keeps one sector of each file system in memory, its window, and for all of them
 * together one name and one entry. Whatever runs while it waits for a storage, and uses a file, takes these away; what FatFs writes
 * next is then in the wrong place. Only just before a single sector is read may a song read on (disk_watch in diskio.c).
 * fs.c is built with sim_read() and sim_write() in the place of disk_read() and disk_write() (Makefile): what others do past FatFs
 * is not seen here. And with two more, for the part of itself that it only brings when it needs it (diskio.c). */
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include "ff.h"
#include "diskio.h"
#include "library.h"

void sim_must(int ok, const char *what);
void rare_stays(void); /* or the test has failed */
static FATFS *volume[FF_VOLUMES];
static int reads[FF_VOLUMES], writes[FF_VOLUMES];

FRESULT __real_f_mount(FATFS *fs, const TCHAR *path, BYTE now);
FRESULT __wrap_f_mount(FATFS *fs, const TCHAR *path, BYTE now)
{
	volume[*path == '1'] = fs;
	return __real_f_mount(fs, path, now);
}

/* FILES=1 tells each file and folder that is opened, when that was, how many ms it took, and how many entries were read since the one before. */
uint32_t clock_ms(void);
static int entries;
static FRESULT told(const char *what, const TCHAR *path, uint32_t t, FRESULT r)
{
	static int on = -1;
	if (on < 0)
		on = getenv("FILES") != 0;
	if (on)
		printf("%u ms: %s %s: %d, %u ms, %d entries before\n", t, what, path, r, clock_ms() - t, entries);
	entries = 0;
	return r;
}
FRESULT __real_f_open(FIL *f, const TCHAR *path, BYTE how);
FRESULT __wrap_f_open(FIL *f, const TCHAR *path, BYTE how) { uint32_t t = clock_ms(); return told("file", path, t, __real_f_open(f, path, how)); }
FRESULT __real_f_opendir(DIR *d, const TCHAR *path);
FRESULT __wrap_f_opendir(DIR *d, const TCHAR *path) { uint32_t t = clock_ms(); return told("folder", path, t, __real_f_opendir(d, path)); }
FRESULT __real_f_readdir(DIR *d, FILINFO *is);
FRESULT __wrap_f_readdir(DIR *d, FILINFO *is) { entries++; return __real_f_readdir(d, is); }

static uint32_t sum(const uint8_t *p, size_t n)
{
	uint32_t h = 1;
	while (p && n--)
		h = h * 31 + *p++;
	return h;
}

/* Everybody's reads. In the middle of a write not even the watch may be asked, whether a song wants to read on just then or not. */
DRESULT __real_disk_read(BYTE d, BYTE *to, LBA_t at, UINT n);
DRESULT __wrap_disk_read(BYTE d, BYTE *to, LBA_t at, UINT n)
{
	sim_must(!disk_watch || !(writes[CARD] | writes[OWN]), "a song may read on while FatFs writes");
	return __real_disk_read(d, to, at, n);
}

static int rare; /* so many need that part */
int sim_code(void)
{
	int is = rare_code();
	rare += is;
	return is;
}
int sim_over(int result)
{
	rare_stays();
	rare--;
	return rare_over(result);
}

/* the name and the entry it is about */
static uint32_t about(const FATFS *fs) { return sum((const uint8_t *)fs->lfnbuf, 2 * (FF_MAX_LFN + 1)) ^ sum(fs->dirbuf, (FF_MAX_LFN + 44) / 15 * 32); }

DRESULT sim_read(BYTE d, BYTE *to, LBA_t at, UINT n)
{
	const FATFS *fs = volume[d];
	uint32_t was = about(fs);
	LBA_t window = fs->winsect;
	int waits = fs->wflag; /* it is still to be written */
	sim_must(!writes[d], "FatFs is entered again while it writes");
	reads[d]++;
	DRESULT r = disk_read(d, to, at, n);
	reads[d]--;
	if (rare)
		rare_stays();
	sim_must(about(fs) == was, "a file is looked for while FatFs reads");
	sim_must(!fs->wflag || (waits && fs->winsect == window), "a file is changed while FatFs reads");
	return r;
}

DRESULT sim_write(BYTE d, const BYTE *from, LBA_t at, UINT n)
{
	const FATFS *fs = volume[d];
	uint32_t was = about(fs);
	sim_must(!writes[d], "FatFs is entered again while it writes");
	sim_must(!reads[d] || from == fs->win, "a file is written while FatFs reads");
	writes[d]++;
	DRESULT r = disk_write(d, from, at, n);
	writes[d]--;
	if (rare)
		rare_stays();
	sim_must(about(fs) == was, "a file is looked for while FatFs writes");
	return r;
}
