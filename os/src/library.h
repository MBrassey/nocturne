/* The music on both storages: their folders shown together, the folder being looked at, and the songs around the
 * one that plays. */
#ifndef A02_LIBRARY_H
#define A02_LIBRARY_H
#include <stdint.h>
#include "ff.h"

/* FatFs drives: the microSD card, and the player's own storage. A path without a drive is on the card. */
enum { CARD, OWN, STORES };
extern int stores; /* a bit for each that can be read */
#define HAS(store) (stores >> (store) & 1)
extern uint32_t store_rev, folder_rev, folder_seen; /* counted up when one is started anew; when a folder is read; the first at that time */
void disk_forget(int store);    /* diskio.c: the next mount starts it anew */
void *disk_lend(void);          /* DISK_LENT bytes that the storages can be read into, until a file is read again */
int disk_holds(int what);       /* 0: is what was put there still there? Then it says what that was: the last number that was not 0. Otherwise 0 */
extern uint32_t disk_ahead[];   /* that memory (link.ld) */
int rare_code(void);            /* 1 = what is AT_RARE is there, until as many have said.. */
int rare_over(int result);      /* ..that they are through with it. Hands that number on */
int ripple_code(void);          /* Not 0: what is AT_RIPPLE is there, until somebody else needs the place, or.. */
void ripple_gone(void);         /* ..it is over: the storages read ahead as usual */
#define DISK_LENT 4096
extern int page_waits;          /* diskio.c. 1 = a part of a recording's page waits in memory lent to the own storage, and is to stay there */
extern int (*disk_watch)(const void *from, uint32_t sector); /* 0, or asked before a storage is written to: -1 = go on, else the answer (RES_OK:
                                 * it is done already); and told, with 0 for `from`, before a single sector is read */
extern uint32_t disk_date;      /* of the files that are made, as FatFs has it. 0 = now, if the clock is set (alarm.c) */
int disk_card(void);            /* is there a card, whether or not it can be read? At once if nothing has changed */
int disk_again(void);           /* the same for whoever is writing a file there: that stays open, even if the card has refused something */
int card_now(void);             /* one of these two, whichever is right at the moment */
int card_back(void);            /* ..and as it may only have been moved by a jolt, a card that was there gets a moment to come back */
int store_again(FRESULT r, const char *path); /* that could not be opened. 1 = its storage had failed, and is there (again): it is worth another try */
uint32_t disk_mb(int store);    /* its size */
FRESULT store_mount(int store); /* starts it anew */
extern FATFS store_fs[STORES];
/* What the own storage needs most is there twice. Where a page of it cannot be read, nand.c reads the twins of its sectors instead, and the first save
 * there puts it in order again. This is the number of a sector's twin, as nand_read() counts them, or 0 if it has none. A card has none: some devices
 * keep only the first of its two tables, and the other one is old. */
uint32_t disk_twin(uint32_t sector);
extern uint8_t disk_copy;       /* the first page has one: startup.c sees to it */
/* Files may have been cut short on a storage. Then nobody else writes there until filejob.c has undone that, for it would take
 * along what is new. HOPELESS: it could not, and nothing is written before the storage is started again. UNSEEN: diskio.c looks
 * before it writes. */
enum { UNSEEN, IN_ORDER, CUT_SHORT, HOPELESS };
extern uint8_t store_state[STORES];
void store_look(int store);
int can_write(int store);       /* nor to a locked card */
int store_of(const char *path);
#define PATH_ON(store) ((store) == CARD ? 2 : 0) /* there a path that is written with "1:" begins behind that */
/* What the player has to remember, settings and lists and places, it keeps in itself, so that it is there with any card and
 * without one. own_file("/A02OS.CFG") is the path to use, until the next call; 0 = there is no place. Reading and writing are two
 * questions: what lies on a storage that can't be written is known all the same, and to open it for writing fails.
 * If its own storage has closed for now, as with a weak battery (nand_closed() in nand.h), the path stays: until the next good start nothing
 * is saved, not to the card either, where nobody would look for it then. Only if it has closed for good a card takes its place. */
const char *own_file(const char *name);
/* f_open() there. What is only read, and not on a card that has taken the player's place, comes from the player all the same. */
FRESULT own_open(FIL *f, const char *name, BYTE how);
/* Where it would lie in the other storage. There may be one from an earlier version, or from a time when that was the place for it: programs that
 * remember one thing for each book, film or song look for it there, too, but what is in own_file() counts more. */
static inline const char *other_file(const char *own) { return !own ? 0 : *own == '1' ? own + 2 : own - 2; }
int among(const char *these, const char *name); /* does it begin like one of these? "This\0" "That\0" */
#define OWN_FILES "A02OS.\0" "A02BOOKS.\0" "LIBRARY.IDX\0" ".queue.m3u8\0" /* those that nobody else can make any use of: they are not shown */
/* The folder for what is recorded: on the storage that is chosen (set.record), or on the other one if that takes nothing; 0 = neither can be
 * written. How much room there is it does not know: place_dir() in place.h. Those of both are shown as one, whose path (cwd) is REC_DIR. */
#define REC_DIR "/REC"
const char *rec_dir(void);
int is_rec(const char *dir); /* is this the folder of recordings, on either storage? One of that name inside Music is like any other */
const char *no_place(void); /* what to say when it is 0 */
/* `text`, which says that something is missing because the player's own storage takes nothing: a card, or a computer. But if this version does write
 * there, and only this storage has closed (nand_closed() in nand.h), nobody has to buy a card for that: then where one finds what helps. What
 * is said there: say_closed() in shell/help.c */
const char *or_closed(const char *text);
const char *no_save(const char *path); /* ..and when own_file() could not be written */

/* What is on show. Entries are sorted: folders, songs, playlists, then the two tiles for the songs that lie beside the
 * folders and for the recordings. Last, at the top of Music, comes the bar that leads to the Library. It has a row for itself: after an
 * odd number of tiles, two in a row, there is a gap before it, which is not drawn, and nobody gets there. */
enum { K_DIR = 'd', K_SONG = 'f', K_LIST = 'g', K_LOOSE = 'l', K_REC = 'r', K_GAP, K_FIND };
extern char cwd[256];        /* "": the top, with the folders of both storages */
extern int loose;            /* ..and there the songs beside them. LISTED: cwd is a playlist */
#define LISTED 2
extern int grid;             /* only folders, to be shown as tiles; of more than MOST_TILES a list, where Next and Prev go from letter to letter */
enum { AS_TILES = 1, AS_LIST, MOST_TILES = 20 };
extern int nent;             /* entries read; of a very long folder not all at once: */
extern int ntiles;           /* without the bar and the gap */
extern int win_at, win_all;  /* how many come before these, and how many there are */
int ent_kind(int i);
int ent_number(int i);       /* its place in the playlist cwd, from 0 on */
const char *ent_name(int i);
void row_name(char *out, int cap, const char *name); /* pretty_name() of a song for its row: without what all of them here have in front */
const char *ent_dir(int i);  /* the folder it is in */
int at_top(void);            /* the folders of all places for this kind of files are on show */

/* What is looked for: songs, or files for one of the programs (app.h). Each kind has its folder on both storages, and is found
 * in the folders beside it, too. */
enum { MUSIC, PHOTOS, VIDEOS, BOOKS, KINDS };
extern int browse;
#define ONLY KINDS /* added to a kind: but no folders */
#define SOURCES 4
const char *source(int kind, int s); /* where they are looked for: its folder on the card, all of the card, and the same on the player */
extern char file_dir[256], file_name[256]; /* the file a program has open */
extern uint32_t file_failed; /* the last job of Files failed on this card (sd_id), or on the built-in storage (1) */
/* A film is a song as well if its sound can be played, but only where music lies: in the folder `dir` the kind of songs is music_in(dir). */
int music_in(const char *dir);
int is_kind(int kind, const char *name); /* by its ending */
int belongs(const DIR *d, int kind);     /* is fno, just read from d, a file of this kind, or a folder in which some may be? */
extern uint8_t other_files;              /* the folder on show, or one in it, has some that are not */
int next_entry(DIR *d, int kind);        /* reads on to the next one that counts, 2 = a playlist; 0 = that was all */
void *lists_drop(void); /* its memory is needed: nothing is on show until a folder is read again. Returns LISTS_ROOM bytes of it */
#define LISTS_ROOM 7200
void *lists_spare(uint32_t bytes); /* this much of it is free as long as this folder is on show; 0 = no */

/* These read a folder and return the row to highlight. */
enum { F_READ, F_TOP, F_UP, F_FIND, F_ENTER, F_OF_SONG, F_STEP, F_FIRST };
int folder_go(int what, int i);
#define folder_read() folder_go(F_READ, 0)       /* cwd; the song that plays, if it is there */
#define folder_top() folder_go(F_TOP, 0)         /* the top; the folder with the song that plays */
#define folder_up() folder_go(F_UP, 0)           /* the folder above; the one we came from */
#define folder_find() folder_go(F_FIND, 0)       /* the top; the bar */
#define folder_enter(i) folder_go(F_ENTER, i)    /* what entry i stands for; -1 = the path would be too long; -2 = photos: their program shows them */
#define folder_of_song() folder_go(F_OF_SONG, 0) /* where the song that plays is; that song */
#define folder_step(d) folder_go(F_STEP, d)      /* beyond either end of what was read; -1 = that was all */
/* Entry i is about to be opened by its path: this tells FatFs where it is. */
void folder_soon(int i);

/* The song that plays, or is to go on. */
extern char play_dir[256], play_name[256];
extern char np_name[128];    /* what it is called on the screen */
extern int np_idx, np_total; /* its place among the songs of its folder */
enum { PICK_NONE, PICK_NEXT, PICK_PREV, PICK_SHUFFLE, PICK_UNSHUFFLE };
int pick(int how, int wrap); /* moves play_name; 0 = there is none (or how is PICK_NONE) */
int around_on(uint32_t ms);  /* looks for so long what is around the song that plays; then the next pick() is quick. 1 = that is known now, np_total too; 2 = and it
                              * has lyrics */
void pick_afresh(void);      /* a new shuffled round begins */
int folder_on(int how, char *song); /* from there to the songs of the next folder, or of the one before; 0 = there is none */
/* A song as one number, and the way back: looks for it in the player itself and on the card, for at most so long; mask = the bits of it that
 * are known. 1 = there; then it is the one in WORK, as after list_find() (lists.h). */
uint32_t song_sum(const char *dir, const char *name);
int song_find(uint32_t sum, uint32_t mask, uint32_t ms);
#define SONG_BITS 23 /* so many of the upper ones are kept while the player is off (keep.c) */
void song_take(void); /* makes that one the song that plays */

const char *folder_name(void); /* what is on show, for the title */
int name_cmp(const char *x, const char *y);
#define NAME_KEY 80
void name_key(uint8_t *key, const char *name); /* the same as bytes that memcmp() puts in order, zeros behind them. For lists of names: "The" does not count */
int same_name(const char *a, const char *b);
uint32_t name_sum(const char *s, int bits);
void path_join(char *out, const char *dir, const char *name);
char *path_name(char *path);
void path_up(char *path);
void pretty_name(char *out, int cap, const char *name);
int upper(int c);
int hex_digit(int c); /* what this digit is worth, 0 to 15; -1 = it is none */

extern FILINFO fno;      /* for any quick look at a folder */
extern char scratch[300]; /* a path or name on its way into the next call */
#endif
