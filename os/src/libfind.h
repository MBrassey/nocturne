/* Where the songs are. The folders of both storages are gone through level by level, and songs and folders are numbered in the order
 * in which they are met. For each folder only two counts are kept, of its songs and of the folders in it, in one byte for most: that is
 * enough to find song n again. Of every 32nd song and folder the place in its folder is kept as well, so that nobody has to read a long
 * one from its start.
 *
 * A file is opened from the entry that has just been read (fs.h). Part of libapp.c. */

enum { SONG, FOLDER, OTHER };
#define DEEP 12 /* levels of folders: a damaged storage may have endless ones */

struct spot {
	DIR in;          /* a folder.. */
	int here;        /* ..its number + 1; 0 = none is open */
	int next, end;   /* the song that is met next, and the first one that is not in it. In the walk `next` is the place of the entry that is read */
	uint32_t note;   /* where in the library's file the next note is looked for (libfile.h).. */
	int credit;      /* ..as long as that pays */
	int kind;        /* the songs that count in it: music_in() */
	uint32_t sum;    /* of its path.. */
	char name[NAME]; /* ..and the last part of it */
};
static struct spot walk, show; /* one goes through everything, the other looks things up */
#define NEVER 16
static BRIEF uint32_t never[NEVER]; /* the last songs that nobody could read, by their marks. If a cover has been here (app_under) they are tried once more */

/* Reads the next entry: is it one of those that count, as for Music (library.c)? -1 = there are no more; FAILED = it cannot be read */
#define FAILED -3
static int entry(struct spot *s)
{
	player_fill();
	if (f_readdir(&s->in, &fno) != FR_OK)
		return FAILED;
	if (!*fno.fname)
		return -1;
	if (!belongs(&s->in, s->kind))
		return OTHER;
	if (fno.fattrib & AM_DIR)
		return s->in.obj.sclust || !same_name(fno.fname, REC_DIR + 1) ? FOLDER : OTHER; /* memos are no songs */
	return player_supported(fno.fname) ? SONG : OTHER; /* a playlist is none */
}

/* Reads on until song or folder n has been met. `next` is the one that comes next. */
static int reach(struct spot *s, int kind, int *next, int n)
{
	int k = (int)least((uint32_t)n / 32, (uint32_t)entries(PLACES + kind));
	uint32_t o = k * 32 > *next ? (uint32_t)number_at(PLACES + kind, k - 1) * 32 : 0;
	if (o && f_goto(&s->in, o) == FR_OK)
		*next = k * 32;
	while (*next <= n) {
		k = entry(s);
		if (k < 0)
			return 0;
		*next += k == kind;
	}
	return 1;
}

/* What a folder holds, in the order of its entries: bytes with the kind (bit 7) and number of some of them; bit 6: there is more. */
#define MORE 64
#define SOME 63

/* The folder that song or folder n is in; -1 = there is no such. my.first are the numbers of the first song and folder in it, my.behind
 * that of the song after it. */
static int holder(int kind, int n)
{
	int f = 0, at[2] = { 0, STORES };
	const uint8_t *p = place(FOLDERS, 0);
	my.first[SONG] = 0;
	my.first[FOLDER] = STORES;
	for (; p < place(TABLES, 0); p++) {
		at[*p >> 7] += *p & SOME;
		if (*p & MORE)
			continue;
		my.behind = at[SONG];
		if (n < at[kind])
			return f;
		my.first[SONG] = at[SONG];
		my.first[FOLDER] = at[FOLDER];
		f++;
	}
	return -1;
}

/* Opens folder f, and leaves its path in scratch */
static int enter(struct spot *s, int f, int deep)
{
	s->here = 0;
	if (f < STORES) {
		strcpy(scratch, f ? "/" : "1:/"); /* the player's own comes first: its songs are always there */
		if (f < 0 || !(stores & 2 >> f) || f_opendir(&s->in, scratch) != FR_OK)
			return 0;
	} else {
		int up = holder(FOLDER, f), next = my.first[FOLDER];
		if (deep == DEEP || !enter(s, up, deep + 1) || !reach(s, FOLDER, &next, f) || strlen(scratch) + strlen(fno.fname) > 253 || !f_found(&s->in, &file))
			return 0;
		s->in.obj = file.obj;
		f_readdir(&s->in, 0);
		path_join(scratch, scratch, fno.fname);
	}
	strncpy(s->name, strrchr(scratch, '/') + 1, NAME - 1);
	s->sum = name_sum(scratch, 32);
	s->kind = music_in(scratch);
	s->here = f + 1;
	return 1;
}

/* Finds song n: fno is its entry. 0 = it is gone. Twice, as no folder is open any more after something could not be read */
static int locate(struct spot *s, int n)
{
	for (int times = 2; times--; s->here = 0) {
		if (!s->here || n < s->next || n >= s->end) {
			int f = holder(SONG, n), from = my.first[SONG], end = my.behind;
			if (!enter(s, f, 0))
				continue;
			s->next = from;
			s->end = end;
		}
		if (reach(s, SONG, &s->next, n))
			return 1;
	}
	return 0;
}

/* a sum of what tells the entry just read from others: its name, folder, size and date */
static uint32_t mark_of(const struct spot *s)
{
	uint32_t is[4] = { name_sum(fno.fname, 32), s->sum, (uint32_t)fno.fsize, (uint32_t)fno.fdate << 16 | fno.ftime };
	return check(is, sizeof(is));
}

#include "libname.h"

/* What the song is called whose entry s has just read. `look`: there may be a note, or there should be one (libfile.h). 0 = it is only called like this because
 * it could not be read; or the song that plays could not, and the card was started anew: then no file is open any more, and file.err says nothing */
static int names(struct spot *s, int look)
{
	uint32_t mark = mark_of(s);
	f_found(&s->in, &file);
	if (look && noted(s, mark))
		return 1;
	my.notes.have = 0; /* its place in memory is needed */
	COUNT(look);
	no_names();
	int asked = 1, read = part(TAGS);
	for (int i = 0; i < NEVER; i++)
		if (never[i] == mark) {
			asked = 0;
			file.obj.fs = 0; /* nobody tries to read it, and it goes by the name of its file */
		}
	if (read)
		look_into(s->name);
	fold(name(BAND));
	whose(le32(folded));
	tag.mark = mark;
	if (!read || (asked && f_lseek(&file, 0) != FR_OK))
		return 0;
	if (look)
		note();
	return 1;
}

/* The entry that was read last is read again, the walk's or the one of song n, as reading has failed after that: what it is. gives_up: the song in tag is not
 * to be had, and nobody tries it again. If this fails, too, the walk goes on behind that entry */
PART(PAGE) static int once_more(struct spot *s, int n, int gives_up)
{
	HERE(PAGE);
	if (gives_up) {
		memmove(never + 1, never, sizeof(never) - sizeof(*never));
		*never = tag.mark;
	}
	index_at(0); /* for the notes that are there */
	if (s == &show)
		return locate(s, n) ? SONG : FAILED;
	uint32_t behind = s->in.dptr;
	int k = enter(s, my.now.reading, 0) && f_goto(&s->in, (DWORD)s->next) == FR_OK ? entry(s) : FAILED;
	s->here = my.now.reading + 1; /* or it would begin with this folder anew */
	if (k == FAILED) {
		s->in.obj.fs = 0;
		s->in.dptr = behind;
	}
	return k;
}

/* What the song is called that was met, song n for `show`. If it cannot be read twice, nobody asks it again. If this comes to nothing, for now it is called
 * what its file is, and the sum is another one: so next time all is looked at again */
static void learn(struct spot *s, int n, int look)
{
	for (int tries = 3, own = 0, there = 1; there && !names(s, look); tries--) {
		own += file.err != 0;
		there = tries && part(PAGE) && once_more(s, n, own == 2) == SONG;
		my.now.sum += !there;
	}
}

/* Reads the names of song n; 0 = it is gone, and has none. What is above bit 16 does not count. */
static __attribute__((noinline)) int song_names(int n, int look)
{
	n = (uint16_t)n;
	int there = locate(&show, n);
	if (there) {
		learn(&show, n, look);
	} else { /* or the card is out for a moment, and others come into a wrong place by this */
		memset(&tag, 0, sizeof(tag));
		my.now.sum++;
	}
	return there;
}

/* Puts song n, whose names have just been read, into the tables */
static void add(int n)
{
	uint32_t r = 0, sum[3], *before = run(ix.runs - 1);
	for (int t = ARTIST; t < TITLE; t++) {
		sum[t] = fold(name(t));
		if (t == ALBUM) { /* another artist's album of this name is another one, but not beside it in the same folder */
			int same = walk.here == my.last_folder && sum[ALBUM] == my.last_album;
			my.last_folder = walk.here;
			my.last_album = sum[ALBUM];
			if (same) {
				r |= *before & bits(ALBUM);
				continue;
			}
			if (!tag.number[VARIOUS])
				sum[ALBUM] = (sum[ALBUM] + sum[ARTIST] * 31) << 9 >> 9;
		}
		int i = put_in(t, (int)sum[t]);
		r |= (uint32_t)(i < 0 ? 0 : i) << shift(t);
	}
	if (ix.runs && (*before ^ r) < 16 && (*before & 15) < 15)
		++*before;
	else
		*run(ix.runs++) = r;
	fold(name(TITLE));
	put_in(TITLE, n);
}

/* One step of the way to all songs: the number of the one that was met; LATER = it was something else; -1 = that was all, or no more fit.
 * my.now tells how far this is. When the tables were there from the start (my.known), this only finds out whether they are still right. */
#define LATER -2
static int step(void)
{
	int k, n;
	if (my.now.reading >= my.now.seen[FOLDER] || my.now.seen[SONG] >= my.most)
		return -1;
	if (!my.known && (my.now.seen[FOLDER] > my.most / 2 || !room(ALWAYS * (2 + KEY) + 64) || (entries(ARTIST) + 1) >> 10 || (entries(ALBUM) + 1) >> 10 || (entries(GENRE) + 1) >> 8)) {
		ix.full = 1;
		return -1;
	}
	if (walk.here != my.now.reading + 1) {
		if (!my.known)
			*append(FOLDERS, 1) = 0;
		if (!enter(&walk, my.now.reading, 0))
			walk.in.dptr = 0;
	}
	walk.next = (int)walk.in.dptr;
	k = walk.here ? entry(&walk) : FAILED;
	if (k == FAILED && part(PAGE)) /* perhaps only because a song could not be read. If this fails, too, the rest of the folder is not to be had */
		k = once_more(&walk, 0, 0);
	my.now.reading += k < 0;
	if (k < 0 || k == OTHER)
		return LATER;
	n = my.now.seen[k]++;
	my.now.sum = my.now.sum * 31 + mark_of(&walk);
	if (!my.known) {
		uint8_t *p = place(TABLES, -1);
		if (!(*p & SOME))
			*p = (uint8_t)(k << 7);
		if (*p >> 7 != k || (*p & SOME) == SOME) {
			*p |= MORE;
			p = append(FOLDERS, 1);
			*p = (uint8_t)(k << 7);
		}
		++*p;
		ix.songs = my.now.seen[SONG];
		uint32_t o = (uint32_t)walk.next / 32;
		if (n && !(n % 32))
			*(uint16_t *)(void *)append(PLACES + k, 2) = (uint16_t)(o < DONE ? o : 0);
	}
	return k == SONG ? n : LATER;
}
