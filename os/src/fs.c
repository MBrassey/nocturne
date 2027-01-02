/* FatFs as it is published (lib/fatfs/ff.c), and what only its inner functions can do. See fs.h. */
#include "ff.h"
#include "hw.h"
#include "library.h" /* rare_code() */
#include "player.h"
#include "keys.h"

/* It goes through a folder of thousands, or looks for room on a card that is nearly full, in one go. So between two sectors of these it lets the
 * song read on: that only takes the window (FATFS.win), which is then loaded anew. A recording would write in the midst of it, and has to wait. */
static void turn(void)
{
	if (!fill_also)
		player_turn();
	wait_sign();
}

/* Where the search for a free cluster goes on, after so many sectors of the table. The card itself says where to begin, but that may be missing, or taken by now:
 * to go through the table of a large one that is half full can take a minute. So after each 128 sectors it looks at 64 places all over the card, too, each time
 * in the middle between those of before, and goes on at the first that is free. At most that takes a quarter of the long way, which is left after it. */
static DWORD get_fat(FFOBJID *obj, DWORD clst);
static DWORD leap(FFOBJID *obj, DWORD at, UINT sectors)
{
	DWORD all = obj->fs->n_fatent, part = all / 64, half = part / 2, round = sectors / 128, to = 0, is = 1;
	turn();
	if (sectors % 128 || round > all >> 18)
		return at;
	for (; round; round >>= 1, half /= 2)
		to += round & 1 ? half : 0;
	for (; to < all && is != 0xffffffff; to += part) { /* if the card fails, the search meets that next */
		if (!(is = get_fat(obj, to)))
			return to;
		turn();
	}
	return at;
}
AT_SETTINGS FRESULT f_rename(const TCHAR *from, const TCHAR *to); /* only for the wallpaper (style.c) */
static BYTE born = AM_ARC; /* what a new file is: see f_draft() */
/* This one is AT_RARE. If that cannot be read from the player's own system, no storage is at fault: FatFs itself never says so */
#define RARELY(call) (rare_code() ? (FRESULT)rare_over((int)(call)) : FR_NOT_ENOUGH_CORE)
#include "../lib/fatfs/ff.c"
#include "fs.h"

FRESULT f_unlink(const TCHAR *path) { return RARELY(unlink_now(path)); }
FRESULT f_mkdir(const TCHAR *path) { return RARELY(mkdir_now(path)); }

FRESULT f_goto(DIR *d, DWORD at) { return dir_sdi(d, at); }

void f_soon(const DIR *d)
{
	const FATFS *fs = d->obj.fs;
	struct place it = { d->obj.sclust, fs->id, fs->fs_type == FS_EXFAT ? ld_16(fs->dirbuf + XDIR_NameHash) : xname_sum(fs->lfnbuf), d->blk_ofs };
	if (it.ofs != 0xFFFFFFFF) /* one with only a short name is quickly found */
		found_first(&it);
}

AT_SETTINGS FRESULT f_forget(const char *path)
{
	FATFS *fs;
	DIR d;
	FRESULT r = mount_volume(&path, &fs, FA_WRITE);
	d.obj.fs = fs;
	r = r ? r : follow_path(&d, path);
	r = r ? r : dir_remove(&d);
	return r ? r : sync_fs(fs);
}

void f_drop(int drive)
{
	FATFS *fs = FatFs[drive];
	if (!fs)
		return;
	fs->wflag = 0;
	fs->winsect = (LBA_t)0 - 1;
}

AT_FIGURE int f_free_mb(int drive)
{
	return free_mb(FatFs[drive]);
}

int f_found(DIR *d, FIL *f)
{
	FATFS *fs = d->obj.fs;
	memset(f, 0, sizeof(*f));
	f->flag = FA_READ;
	f->obj.fs = fs;
	f->obj.id = fs->id;
	if (fs->fs_type == FS_EXFAT) {
		init_alloc_info(&f->obj, 0);
	} else { /* f_readdir() has gone on already; but only behind a cluster it is not known any more where the entry was */
		DWORD at = d->sect ? d->dptr - SZDIRE : d->dptr;
		int gone = !d->sect || !(d->dptr % ((DWORD)fs->csize * SS(fs)));
		if (gone)
			dir_sdi(d, at);
		f->err = (BYTE)move_window(fs, d->sect - (d->dptr > at && !(d->dptr % SS(fs)))); /* somebody may have read since */
		f->obj.sclust = ld_clust(fs, fs->win + at % SS(fs));
		f->obj.objsize = ld_32(fs->win + at % SS(fs) + DIR_FileSize);
		if (gone)
			dir_next(d, 0);
	}
	if (f->obj.sclust < 2) /* 0 would be the root: a folder inside itself */
		f->obj.objsize = 0;
	return f->obj.sclust >= 2;
}

FRESULT f_seen(const char *path) /* linked with updateapp.c, which alone uses it (link.ld) */
{
	FATFS *fs;
	DIR d;
	DEF_NAMEBUFF
	FRESULT r = mount_volume(&path, &fs, FA_WRITE);
	if (r != FR_OK)
		return r;
	d.obj.fs = fs;
	INIT_NAMEBUFF(fs);
	r = follow_path(&d, path);
	if (r != FR_OK)
		return r;
	if (fs->fs_type == FS_EXFAT) {
		fs->dirbuf[XDIR_Attr] &= (BYTE)~AM_ARC;
		r = store_xdir(&d);
	} else {
		d.dir[DIR_Attr] &= (BYTE)~AM_ARC;
		fs->wflag = 1;
	}
	return r == FR_OK ? sync_fs(fs) : r;
}

/* These two are linked with clipapp.c, which alone uses them */
FRESULT f_draft(FIL *f, const char *path)
{
	born = AM_ARC | AM_HID | AM_SYS;
	FRESULT r = f_open(f, path, FA_CREATE_NEW | FA_WRITE);
	born = AM_ARC;
	return r;
}

FRESULT f_show(FIL *f)
{
	FATFS *fs;
	DIR d;
	DEF_NAMEBUFF
	FRESULT r = validate(&f->obj, &fs);
	if (r != FR_OK)
		return r;
	if (fs->fs_type == FS_EXFAT) {
		INIT_NAMEBUFF(fs);
		r = load_obj_xdir(&d, &f->obj);
		if (r == FR_OK) {
			fs->dirbuf[XDIR_Attr] = AM_ARC;
			r = store_xdir(&d);
		}
	} else {
		r = move_window(fs, f->dir_sect);
		if (r == FR_OK) {
			f->dir_ptr[DIR_Attr] = AM_ARC;
			fs->wflag = 1;
		}
	}
	return r == FR_OK ? sync_fs(fs) : r;
}

/* ---------- the changes that Files makes: linked with filejob.c, which alone uses them (link.ld) ---------- */

static inline DWORD place_of(const DIR *d) { return d->blk_ofs != 0xFFFFFFFF ? d->blk_ofs : d->dptr; } /* what d is at */

/* The entry at this place of a folder: d is at the last part of it, and obj is what it stands for. */
static inline __attribute__((always_inline)) FRESULT entry(DIR *d, DWORD place, FFOBJID *obj)
{
	FATFS *fs;
	FRESULT r = validate(&d->obj, &fs);
	if (r == FR_OK)
		r = dir_sdi(d, place);
	if (r == FR_OK)
		r = DIR_READ_FILE(d);
	if (r == FR_OK && place_of(d) != place) /* it has gone, and this is the one behind it */
		r = FR_NO_FILE;
	if (r != FR_OK)
		return r;
	obj->fs = fs;
	obj->id = fs->id;
	obj->attr = d->obj.attr;
	if (fs->fs_type == FS_EXFAT) {
		init_alloc_info(obj, d);
	} else {
		obj->sclust = ld_clust(fs, d->dir);
		obj->objsize = ld_32(d->dir + DIR_FileSize);
		obj->stat = 0;
		obj->n_frag = 0;
	}
	return r;
}

static __attribute__((noinline)) FRESULT entry_at(DIR *d, DWORD place, FFOBJID *obj) { return entry(d, place, obj); }

FRESULT f_openat(DIR *d, DWORD place, FIL *f)
{
	FRESULT r = entry_at(d, place, &f->obj);
	if (r == FR_OK) {
		r = dir_next(d, 0);
		if (r == FR_NO_FILE)
			r = FR_OK;
	}
	f->flag = FA_READ;
	f->err = 0;
	f->sect = 0;
	f->fptr = 0;
	return r;
}

FRESULT f_remove(DIR *d, DWORD place, DWORD (*run)[2], UINT runs)
{
	FFOBJID obj;
	FATFS *fs = d->obj.fs;
	int exfat = fs->fs_type == FS_EXFAT;
	DWORD c, next, last = 0, n = 0;
	UINT i = 0, most = 4; /* sectors of the table that change at a time */
	UINT per = exfat ? SS(fs) * 8 : SS(fs) / (fs->fs_type == FS_FAT32 ? 4 : 2), first = exfat ? 2 : 0; /* clusters in one of them */
	FRESULT r = entry_at(d, place, &obj);
	if (r != FR_OK)
		return r;
	for (c = obj.sclust; c >= 2 && c < fs->n_fatent; c = next) { /* how much can go now? */
		if (exfat && (FSIZE_t)n * fs->csize * SS(fs) >= obj.objsize) { /* a damaged chain may go round in a circle */
			c = 0;
			break;
		}
		if ((!last || (c - first) / per != (last - first) / per) && !most--)
			break;
		if (!last || c != last + 1) {
			if (i == runs)
				break;
			run[i][0] = c;
			run[i++][1] = 0;
		}
		next = get_fat(&obj, c);
		if (next == 0xFFFFFFFF)
			return FR_DISK_ERR;
		if (next < 2) /* a damaged chain ends here */
			next = fs->n_fatent;
		run[i - 1][1]++;
		last = c;
		n++;
	}
	if (c >= 2 && c < fs->n_fatent) { /* a part: the entry begins with the rest, and only then the part is freed */
		FSIZE_t part = (FSIZE_t)n * fs->csize * SS(fs), rest = obj.objsize > part ? obj.objsize - part : 0;
		if (exfat) {
			st_32(fs->dirbuf + XDIR_FstClus, c);
			st_64(fs->dirbuf + XDIR_FileSize, rest);
			st_64(fs->dirbuf + XDIR_ValidFileSize, rest);
			r = store_xdir(d);
		} else {
			r = move_window(fs, d->sect);
			if (r == FR_OK) {
				st_clust(fs, d->dir, c);
				st_32(d->dir + DIR_FileSize, (DWORD)rest);
				fs->wflag = 1;
			}
		}
	} else {
		c = 0;
		r = dir_remove(d);
	}
	for (; i && r == FR_OK; i--, run++) {
		if (exfat)
			r = change_bitmap(fs, run[0][0], run[0][1], 0);
		else
			for (n = 0; n < run[0][1] && r == FR_OK; n++)
				r = put_fat(fs, run[0][0] + n, 0);
		if (r == FR_INT_ERR) /* what was free already does not keep a damaged file alive */
			r = FR_OK;
		if (fs->free_clst < fs->n_fatent - 2) {
			fs->free_clst += run[0][1];
			fs->fsi_flag |= 1;
		}
	}
	if (r == FR_OK)
		r = sync_fs(fs);
	return r == FR_OK && c ? FR_TIMEOUT : r;
}

static inline __attribute__((always_inline)) FRESULT moved(DIR *d, DWORD place, const char *path, int alone)
{
	FFOBJID obj;
	DIR to;
	FATFS *fs = d->obj.fs;
	BYTE old[SZDIRE * 2];
	FRESULT r = alone ? entry(d, place, &obj) : entry_at(d, place, &obj);
	if (r != FR_OK)
		return r;
	int exfat = fs->fs_type == FS_EXFAT;
	memcpy(old, exfat ? fs->dirbuf : d->dir, exfat ? SZDIRE * 2 : SZDIRE);
	get_ldnumber(&path); /* goes on behind the drive's number */
	to.obj.fs = fs;
	r = follow_path(&to, path);
	if (r == FR_OK && !(alone && to.obj.sclust == d->obj.sclust && place_of(&to) == place)) /* else it differs in nothing but its capitals */
		return FR_EXIST;
	if (r == FR_OK || r == FR_NO_FILE)
		r = dir_register(&to);
	if (r != FR_OK)
		return r;
	if (exfat) { /* all but the name is as it was */
		old[XDIR_NumSec] = fs->dirbuf[XDIR_NumSec];
		old[XDIR_NumName] = fs->dirbuf[XDIR_NumName];
		memcpy(old + XDIR_NameHash, fs->dirbuf + XDIR_NameHash, 2);
		memcpy(fs->dirbuf, old, sizeof(old));
		r = store_xdir(&to);
	} else {
		to.dir[DIR_Attr] = old[DIR_Attr];
		memcpy(to.dir + DIR_CrtTime10, old + DIR_CrtTime10, SZDIRE - DIR_CrtTime10);
		fs->wflag = 1;
		if (obj.attr & AM_DIR && to.obj.sclust != d->obj.sclust) { /* it says itself in which folder it is */
			r = move_window(fs, clst2sect(fs, obj.sclust));
			if (r == FR_OK && fs->win[SZDIRE + 1] == '.') {
				st_clust(fs, fs->win + SZDIRE, to.obj.sclust);
				fs->wflag = 1;
			}
		}
	}
	if (r == FR_OK)
		r = dir_remove(d);
	return r == FR_OK ? sync_fs(fs) : r;
}
FRESULT f_moveat(DIR *d, DWORD place, const char *path) { return moved(d, place, path, 0); }
FRESULT f_newname(DIR *d, DWORD place, const char *path) { return moved(d, place, path, 1); }

/* Only the end of a name is looked at, where it lies. Making letters of the whole name of a song takes longer than reading it. */
int f_pass(DIR *d, const char *ends)
{
	FATFS *fs = d->obj.fs;
	DIR begin = *d;       /* of the entry, which has several parts */
	int more = 0, n = 0, last = 1;
	for (unsigned parts = 0; d->sect; parts++) {
		const BYTE *e = d->dir;
		int is = 0;
		if (!more)
			begin = *d;
		if (move_window(fs, d->sect) != FR_OK) /* f_readdir() tries it once more, and says so if it fails again */
			break;
		if (!*e)
			return 0;
		if (parts > 4000 && !more)
			return -1;
		if (fs->fs_type == FS_EXFAT) {
			if (*e == ET_FILEDIR) {
				begin = *d;
				more = e[XDIR_NumSec] + 1;
				last = 0;
				is = e[XDIR_Attr] & AM_DIR;
			} else if (*e == ET_STREAM) {
				n = e[XDIR_NumName - SZDIRE];
			} else if (*e == ET_FILENAME && n) {
				last = e[2 + (n - 1) % 15 * 2];
			}
			is |= more && !--more && strchr(ends, last);
		} else if (*e == DDEM || *e == '.') {
			more = 0;
		} else if ((e[DIR_Attr] & AM_MASK) == AM_LFN) {
			if (*e & LLEF) { /* the end of a long name comes first */
				begin = *d;
				more = 1;
				for (n = 0; n < 13 && ld_16(e + LfnOfs[n]); n++)
					last = e[LfnOfs[n]];
			}
		} else {
			is = e[DIR_Attr] & AM_DIR || strchr(ends, e[DIR_Name + 10]) || (more && strchr(ends, last));
			more = 0;
		}
		if (is)
			break;
		FRESULT r = dir_next(d, 0);
		if (r == FR_NO_FILE)
			return 0;
		if (r != FR_OK)
			break;
	}
	*d = begin;
	return d->sect != 0;
}

FRESULT f_settle(FATFS *fs) { return sync_fs(fs); }
FRESULT f_unload(FATFS *fs) { return sync_window(fs); }

/* What goes wrong here does so in f_write() as well, and that tells of it. */
void f_ahead(FIL *f, void (*between)(FATFS *fs))
{
	FATFS *fs;
	DWORD n = f->clust + 1;
	if (validate(&f->obj, &fs) != FR_OK || fs->fs_type == FS_EXFAT || !f->fptr || (DWORD)f->fptr & (fs->csize * SS(fs) - 1) || get_fat(&f->obj, n - 1) < fs->n_fatent)
		return;
	if (!get_fat(&f->obj, n)) { /* the next one is free */
		if (n & 127) /* and in the same sector */
			return;
		fs->last_clst = n - 1; /* the search begins behind that */
	}
	n = create_chain(&f->obj, 0);
	if (n < 2 || n >= fs->n_fatent)
		return;
	between(fs);
	if (validate(&f->obj, &fs) == FR_OK) { /* it may be another card by now */
		put_fat(fs, f->clust, n);
		between(fs);
	}
}

FRESULT f_done(FIL *f, FSIZE_t was)
{
	FATFS *fs;
	if (f_size(f) != was)
		return f_close(f);
	FRESULT r = validate(&f->obj, &fs);
	return r == FR_OK ? sync_fs(fs) : r;
}

void f_again(FIL *f, const FIL *tried)
{
	FATFS *fs = f->obj.fs;
	DWORD n = tried->clust - f->clust, row = tried->obj.n_frag; /* so many lie in a row, with the one before them; 0 = the file has no gaps */
	if (fs->lost)
		fs->fs_type == FS_EXFAT ? change_bitmap(fs, fs->lost, 1, 0) : put_fat(fs, fs->lost, 0);
	if (f->fptr != f_size(f) || tried->clust <= f->clust)
		return;
	if (fs->fs_type != FS_EXFAT) { /* the table leads from one to the next */
		f->obj.sclust = tried->obj.sclust;
		return;
	}
	if (!f->clust)
		n = tried->clust + 1 - tried->obj.sclust;
	if (row && row - 1 != n) { /* a new gap: only those behind it are known */
		if (row >= n || (!f->obj.n_frag && f->obj.stat != 2)) /* here the table does, too */
			return;
		n = row;
	}
	if (change_bitmap(fs, tried->clust + 1 - n, n, 0) == FR_OK && fs->free_clst < fs->n_fatent)
		fs->free_clst += n;
}

FRESULT f_where(DIR *d, FIL *f, const char *path, DWORD *place)
{
	d->obj = f->obj;
	get_ldnumber(&path);
	FRESULT r = follow_path(d, path);
	if (r == FR_OK) /* what lies in front of it may be left of another one, and not belong to it */
		r = dir_sdi(d, place_of(d));
	if (r == FR_OK)
		r = DIR_READ_FILE(d);
	*place = place_of(d);
	return r;
}

void f_name(DIR *d, char *name)
{
	FATFS *fs = d->obj.fs;
	int exfat = fs->fs_type == FS_EXFAT;
	WCHAR c, high = 0; /* half of a character that takes two */
	if (!exfat && d->blk_ofs == 0xFFFFFFFF)
		return;
	for (UINT i = 0; i < (exfat ? fs->dirbuf[XDIR_NumName] : FF_MAX_LFN); i++) {
		c = exfat ? ld_16(fs->dirbuf + SZDIRE * (2 + i / 15) + 2 + i % 15 * 2) : fs->lfnbuf[i];
		if (!c)
			break;
		if (!high && IsSurrogate(c)) {
			high = c;
			continue;
		}
		name += put_utf((DWORD)high << 16 | c, name, 4);
		high = 0;
	}
	*name = 0;
}

#include "claim.h"
