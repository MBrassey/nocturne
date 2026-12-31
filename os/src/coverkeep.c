/* Covers: keeps what was made in the file of covers. See coverart.h. */
#include "covertask.h"
#include "crash.h"

static uint8_t left; /* so many pieces of it are still to be written */

/* Is there a place for a new file, with 32 MB free? FAT32 knows that, and where to go on looking for room, or it would have to go through
 * its whole table, which can take many seconds: then there is none. The others are quick. */
static int has_room(void)
{
	const char *path = own_file("/");
	DIR d;
	DWORD n;
	if (!path || f_opendir(&d, path) != FR_OK)
		return 0;
	FATFS *fs = d.obj.fs;
	if (fs->fs_type == FS_FAT32 && (fs->free_clst > fs->n_fatent || fs->last_clst > fs->n_fatent))
		return 0;
	return f_getfree(path, &n, &fs) == FR_OK && (uint64_t)n * fs->csize * fs->ssize >= 32u << 20;
}

/* Makes a new file, a piece at a time. Its folder always says how much of it there is: if the card is pulled out, nothing is lost but
 * this file, which is then made anew because of its size. */
static int make_file(void)
{
	const uint32_t piece = 524288;
	if (!covers.open) {
		if (!has_room() || f_open(&covers.file, own_file(COVER_FILE), FA_READ | FA_WRITE | FA_CREATE_ALWAYS) != FR_OK)
			return 0;
		covers.open = 2;
	}
	FSIZE_t to = f_size(&covers.file) + piece;
	to = to < COVER_FILE_SIZE ? to : COVER_FILE_SIZE;
	if (f_lseek(&covers.file, to) == FR_OK && f_tell(&covers.file) == to && f_sync(&covers.file) == FR_OK) {
		covers.open = to == COVER_FILE_SIZE ? 1 : 2;
		return 1;
	}
	covers.open = 0;
	f_close(&covers.file); /* there is no room, or it cannot be written */
	if (own_file(COVER_FILE))
		f_unlink(own_file(COVER_FILE));
	return 0;
}

/* Writes a picture, or that there is none: the picture first, then the notes of its group, so that they are always right. */
static int save(void)
{
	const struct slot *s = task();
	struct note *old = (struct note *)(void *)strip, *notes = old + WAYS, *n = notes;
	struct picture *p = (struct picture *)(void *)(notes + WAYS);
	_Static_assert(sizeof(strip) >= 2 * WAYS * sizeof(struct note) + sizeof(struct picture), "drawing buffer");
	uint32_t used = 0, key = QUARTER(s->key, left - 1);
	UINT br = 0;
	FIL *f = &covers.file;
	if (f_lseek(f, NOTES_AT(key)) != FR_OK || f_read(f, old, 512, &br) != FR_OK || br != 512)
		return 0;
	memset(notes, 0, 512);
	for (int i = 0; i < WAYS && n < notes + WAYS - 1; i++)
		if (old[i].key != key && old[i].check == cover_check(&old[i], 12, 0) && old[i].way < WAYS) {
			*++n = old[i];
			used |= 1u << n->way;
		}
	*notes = (struct note){ key, s->sum, s->nth, (uint8_t)__builtin_ctz(~used), s->is == COVER_THERE, 0 };
	notes->check = cover_check(notes, 12, 0);
	player_fill();
	if (notes->there) {
		memset(p, 0, sizeof(*p));
		p->note = *notes;
		memcpy(p->block, place() + (left - 1) * SMALL_BLOCKS, sizeof(p->block));
		p->note.check = cover_check(p->block, sizeof(p->block), notes->check);
		if (f_lseek(f, PICTURE_AT(key, notes->way)) != FR_OK)
			return 0;
		for (unsigned i = 0; i < sizeof(*p); i += 512) { /* a slow card takes long over each sector: the song reads on in between */
			if (f_write(f, (const char *)p + i, 512, &br) != FR_OK)
				return 0;
			player_fill();
		}
	}
	if (f_lseek(f, NOTES_AT(key)) != FR_OK || f_write(f, notes, 512, &br) != FR_OK)
		return 0;
	player_fill();
	left--;
	return 1;
}

static int work(int top)
{
	(void)top;
	if (!covers.job || !place())
		return FIND;
	if (art.begin)
		left = covers.size == SMALL ? 1 : 4;
	art.begin = 0;
	const char *path = own_file("/"); /* the player may have started anew because its own storage could not be written: then it is left alone */
	int fine = path && can_write(store_of(path)) && (LAST->how != REPAIRED || store_of(path) == CARD) && (covers.open == 1 ? save() : make_file());
	if (fine && left)
		return GO;
	covers.locked = !fine;
	covers.looked = (uint8_t)fine; /* after an error files have to be opened anew */
	task()->save = 0;
	covers.job = 0;
	return FIND;
}

COVER_HEAD(cover_keep) = { COVER_MAGIC, work };
