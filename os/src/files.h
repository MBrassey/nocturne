/* Files is six programs (app.h): files.c shows the storages, their folders and files, and a menu. What is chosen there goes to
 * fileask.c, which counts and asks, and then to filejob.c, which copies, moves and deletes; or, for a new name or a new folder, to
 * nameapp.c, where it is typed, and then to namejob.c. card.c checks and formats a card.
 * What one tells the other: */
#ifndef A02_FILES_H
#define A02_FILES_H
#include "app.h"
#include "library.h"
#include "fs.h"
#include "alarm.h"
#include "gfx.h"

/* app_page, what the program that is opened next begins with. files.c: the first page (after filejob.c has put a storage in
 * order), one of the storages (from Settings, or from Files itself), file_name in the folder file_dir. If one of the others cannot
 * be read, files.c is next and finds the number that was meant for it: so all of them mean something here, too. */
enum { PAGE_FIRST, PAGE_MENDED, PAGE_OWN, PAGE_CARD, PAGE_CARD_HERE, PAGE_FILE, PAGE_FOLDER,
	PAGE_OVER = 0x40 }; /* added to it: an alarm has cut the program short, and it is there again to say so */
enum { JOB_COPY, JOB_MOVE, JOB_DELETE, JOB_DETAILS, /* fileask.c: PAGE_FILE + this */ JOB_NAME, JOB_FOLDER, /* nameapp.c: a new name, or a new folder */
	JOB_MOVED }; /* namejob.c: filejob.c has moved all of it. What leads there follows, and then it is said */
enum { JOB_MEND = PAGE_FIRST, JOB_MEND_HERE = PAGE_MENDED, JOB_GO = PAGE_FILE }; /* filejob.c; the first two put in order what was
	* cut short, at the start of a storage or for files.c */
enum { CARD_CHECK = PAGE_CARD, CARD_FORMAT = PAGE_CARD_HERE }; /* card.c */

#define NONE 0xffffffffu
/* What is to be done with file_name in file_dir. It lies in `scratch`, which nobody uses on the way from one program to the
 * next. */
struct job {
	uint32_t place[3]; /* of its entry in the folder: there may be two of that name (fs.h). Then that of the file with its marks, if it is
	                    * a recording that has some (recapp.c), or of the text that was made of an EPUB: they go wherever it goes. NONE ends them. */
	uint32_t card;  /* sd_id at that time: nothing is changed on any other */
	char to[256];   /* the folder it is copied or moved to */
	/* from fileask.c: */
	uint64_t bytes;
	uint32_t files, clusters, pieces; /* pieces: how much work it is. clusters, as namejob.c gets it: the sum of `to`, as somebody else may use
	                                   * `scratch` meanwhile */
	uint8_t what, folder, adding, moving; /* it is one; one that is there gets what it lacks; from one storage to the other */
};
enum { THEY_GO = 2 }; /* moving: all of it is in the other storage, and is deleted here */
_Static_assert(sizeof(struct job) <= sizeof(scratch), "size");

/* The card that is checked or formatted, also in `scratch` */
struct card {
	uint64_t all, used; /* bytes; used: 0 also if nothing can be read */
	uint32_t id;        /* sd_id: any other card is left alone */
	char name[36], kind[8]; /* the name that somebody gave it, or "" */
	uint8_t direct;     /* its page was opened from Settings */
	uint8_t known;      /* 0 = how much is in use could not be read */
};

/* What follows in `path` if it begins with this, capitals or not, as the storages have it; or 0 */
static inline const char *beyond(const char *path, const char *begin)
{
	while (*begin)
		if (ff_wtoupper(g_next(&path)) != ff_wtoupper(g_next(&begin)))
			return 0;
	return path;
}
static inline int same_path(const char *a, const char *b)
{
	const char *rest = beyond(a, b);
	return rest && !*rest;
}

/* In close(). An alarm takes the place of a program, and afterwards it is opened again (shell/programs.c). Without any work that was cut short
 * Files comes instead. */
static inline void make_way(int working)
{
	if (ringing && working) {
		app_page |= PAGE_OVER;
	} else if (ringing) {
		ringing = (uint8_t)((ringing & ~THEN_APP) | (APP_FILES + 1));
		app_next = 0;
	}
}

/* Whether what was written is what is read again */
static inline uint32_t sum(const void *p, uint32_t n, uint32_t h)
{
	const uint32_t *w = p;
	for (n /= 4; n--; w++) {
		h = (h ^ *w) * 16777619;
		h = h << 13 | h >> 19;
	}
	return h;
}

static inline uint32_t to_sum(const struct job *job) { return sum(job->to, sizeof(job->to), 1); }

#endif
