/* What there is in a large collection: files of three kinds on the card, for which any number of songs is the same. Part of bigapp.c;
 * tools/findmusic.py makes them too, byte for byte.
 *
 * The notes   What each song says about itself, one note behind the other in the order in which they were read. Nothing in this file ever
 *             changes, what is new comes to its end. A note is known by its place: its first byte / 4.
 * The walk    All songs that are there, folder by folder, as one meets them: a sum of a song's name, size and date, and its note. So going
 *             through all folders again finds out what is new and what is gone without opening one song (bigwalk.h).
 * The tables  Made of these two, and sorted (bigmake.h). The first one says which songs are in them. Then come the names of artists, albums and
 *             genres, and the beginnings of titles; a name's place there is its number. The songs are there three times, by artist, by album
 *             and by genre, as a few such numbers, and behind each of these the places where another artist or album begins. The last ones
 *             have every word of every name, for Search. So a page is a part of one table, found by halving, and only the rows that are in
 *             sight are read.
 *
 * When there are other songs, a new walk is written beside the old one, and new tables beside those that are in use. So there are places for two
 * walks and for three files with tables, as one is needed for the work. They take turns, and none ever gets another name: were the power to go
 * at that moment, there could be two names for the same clusters. In the head of each stands whose turn it is, one more than in the one before,
 * and of those that are complete the newest is in use. The others stay where they are, and the next ones are written over them: to free their
 * clusters and look for others would take many writes at once, too many beside a song.
 *
 * Numbers in the tables have their first byte first: then memcmp() puts them in order. No entry lies in two sectors. */

/* Their names are short and in capitals, like that of the notes in app.h: so a file is one entry of its folder, which is written in one go,
 * there or not there */
static int sync_well(FIL *f) /* f_sync() beside a song: before it and behind it the song reads as much as there is room for */
{
	song_first(f->obj.fs);
	FRESULT is = f_sync(f);
	song_first(f->obj.fs);
	return is == FR_OK;
}
/* 0 = the card has refused something since it was opened, maybe to somebody else: it was started anew then, and all files have to be opened again */
static int sound(FIL *f) { return f_lseek(f, f_tell(f)) == FR_OK; }
static const char *walk_file(int i) { static char name[] = "/A02OS.WK1"; name[sizeof(name) - 2] = (char)('1' + i % 2); return name; }
static const char *lists_file(int i) { static char name[] = "/A02OS.LS1"; name[sizeof(name) - 2] = (char)('1' + i % 3); return name; }
#define FORMAT 1 /* another number for each change of what is in them, of name_key() or of what tags mean: then files from before are not used */
#define SIGN KIND('N', 'O', 'C', FORMAT)
#define TITLE_KEY 28 /* so much of a title's key stands there */
#define WORD 11      /* so many letters of a word, and of what follows it */
#define NOTE 24      /* what comes before the texts of a note */
#ifdef SIM
int sim_old_notes(void); /* sim.c: OLD_NOTES=N */
#define OLD_NOTES (uint32_t)sim_old_notes()
#else
#define OLD_NOTES (1 << 20) /* the file of the notes may have four times as many as there are songs, and this times 4 bytes more */
#endif

enum {
	LIVE,                     /* a song: its note */
	PATHS,                    /* a folder: the sum of its path, its place in the walk */
	ARTISTS, ALBUMS, GENRES,  /* a name: which of the three it is, its key, and for an album whose it is (struct note) */
	TITLES,                   /* the beginning of its key, and the song's note */
	BY_ARTIST, /* + 1 + n: where another one of these names begins: its number, and the first song */
	BY_ALBUM = BY_ARTIST + 3,
	BY_GENRE = BY_ALBUM + 2,  /* a song: numbers of its artist and album; of its album; of its genre, artist and album; 3 bytes each. Then
	                           * the disc and the track, and the number of its title */
	IN_ARTISTS = BY_GENRE + 4, IN_ALBUMS, IN_GENRES, IN_TITLES, /* a word: in which of the four it is, its letters and those that follow, and the
	                           * number of the name, or a title's note: * 16, + so many letters are those of an earlier word in it, too */
	TABLES
};
static const uint8_t bits_of[TABLES] = { 2, 3, 7, 7, 7, 5, 4, 3, 3, 3, 3, 4, 3, 3, 3, 4, 4, 4, 4 }; /* an entry has 1 << this bytes */

static struct head {
	uint32_t check, sign;    /* the sum of all that follows */
	uint32_t turn;           /* of several such files that are complete the highest one counts */
	uint32_t songs, folders;
	uint32_t whole;          /* the walk was over when they were made */
	uint32_t sum;            /* of the songs that are in them */
	uint32_t notes, spent;   /* how long that file was then; so much of it is about them */
	uint8_t can[32];         /* letters with which a word begins */
	struct { uint32_t at, n; } t[TABLES]; /* where a table begins, in units of 8 bytes; its entries */
} ix;

struct note {
	uint32_t check, mark;    /* the sum of all that follows; which song it is, or folder */
	uint16_t bytes;          /* of all this, a multiple of 4; + VARIED, + PLACE */
	uint16_t number;         /* disc << 12 | track */
	uint32_t folder;         /* the note of its folder */
	uint8_t owner[8];        /* to tell albums of one name: something of the artist, or 0 if it has many */
	char text[];             /* artist, album, genre, title, the band or artist beside that, and the name of the file. Or the path of a folder */
};
enum { VARIED = 1, PLACE = 2 };
_Static_assert(sizeof(struct note) == NOTE, "note");

static uint32_t check(const void *p, uint32_t n)
{
	uint32_t h = FORMAT;
	for (const uint8_t *b = p; n--;)
		h = (h ^ *b++) * 16777619u;
	return h;
}

static uint32_t big4(const uint8_t *p) { return __builtin_bswap32(four(p)); }
static uint32_t big3(const uint8_t *p) { return (uint32_t)(p[0] << 16 | p[1] << 8 | p[2]); }
static uint8_t *put3(uint8_t *p, uint32_t n)
{
	*p++ = (uint8_t)(n >> 16);
	*p++ = (uint8_t)(n >> 8);
	*p++ = (uint8_t)n;
	return p;
}
