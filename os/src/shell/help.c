/* The sentences for the free part of a page: what neither the chosen row nor its picture can tell, why a list is empty, what a question of the system itself means.
 * They are a part of their own (link.ld), read when they are needed (load.h) to where Music has its list otherwise. So they are only for screens without
 * a program and without such a list: say() is "" there. In another language than English their translations are behind them (lang.h). */
#include "shell.h"
#include "lang.h"
#include "load.h"
#include "nand.h"

struct help { char mark[8], say[NHELP][63]; }; /* 63: three lines, and all of it has to fit into DISK_LENT */
struct helps { struct help in; uint8_t words[HELP_ROOM] __attribute__((aligned(4))), language, there; char line[2][TEXT_MOST]; }; /* two at a time */
_Static_assert(sizeof(struct helps) <= LISTS_ROOM && sizeof(struct help) <= DISK_LENT, "too many sentences");
#define HELP_MARK "NOCHELP" /* no list of Music begins like that (library.c) */
#ifdef SIM
#define HELP_PART "help_part" /* where sim.c finds them */
#else
#define HELP_PART ".help"
#endif
static const struct help help_file __attribute__((section(HELP_PART), used)) =
{ HELP_MARK, {
	/* only what neither the row nor its picture can tell: all others have none */
	[SET_ORIGINAL] = "To come back here, switch off and on",
	[SET_USB] = "For repairs with a computer",
	[SET_SLEEP] = "Even during a song",
	[SET_IDLE] = "When nothing plays",
	/* headphones, or a speaker */
	[SAY_BT_ERROR] = "No answer",
	[SAY_BT_WAIT] = "One moment",
	[SAY_BT_SEARCH] = "Hold the button on your headphones until a light blinks",
	[SAY_BT_NOTHING] = "Nothing found. Hold the button until a light blinks",
	[SAY_BT_FAILED] = "No answer. Hold the button until a light blinks",
	[SAY_BT_AWAY] = "No answer. Is it switched on?",
	[SAY_BT_LOST] = "Switch it on or bring it nearer",
	[SAY_BT_THERE] = "Connected",
	[SAY_BT_MORE] = "Not in the list? Hold its button until a light blinks",
	[SAY_ASK] = "Your songs and other files stay",
	[SAY_ASK + 1] = "To use it later, connect it again",
	[SAY_NONE + MUSIC] = "No music yet", "No photos yet", "No videos yet", "No books yet", "Can't read card",
	[SAY_INSIDE + 2 * MUSIC] = "No songs here", "It plays MP3, FLAC, M4A, OGG, WMA, APE and WAV",
	[SAY_INSIDE + 2 * PHOTOS] = "No photos here", "It shows JPEG, PNG, BMP and GIF",
	[SAY_INSIDE + 2 * VIDEOS] = "No videos here", "It shows AMV and AVI",
	[SAY_INSIDE + 2 * BOOKS] = "No books here", "It opens TXT and EPUB",
} };

static struct helps *help;
static const char *translated(const char *sentence, char *line) { return *sentence ? lang_find(help->there ? help->words : 0, sentence, line) : ""; }

const char *say(int n)
{
	if (app || app_under) /* its variables are there */
		return "";
	if (!help || strcmp(help->in.mark, HELP_MARK)) { /* a folder has been read since, or a program was there */
		help = lists_drop();
		void *part = disk_lend(); /* the storages do not reach the memory of the list */
		if (load("NOCHELP TXT", part, DISK_LENT))
			memcpy(&help->in, part, sizeof(help->in));
		else
			memset(&help->in, 0, sizeof(help->in));
		strcpy(help->in.mark, HELP_MARK); /* also if there is none: not to be looked for with each piece of the picture */
		help->language = help->there = 0;
	}
	if (help->language != set.language) {
		help->language = set.language;
		help->there = lang_block(set.language, LANG_HELP, help->words, HELP_ROOM) != 0;
	}
	return translated(help->in.say[n], help->line[n & 1]);
}

/* Two that take the place of another. There is no room for them among the others, so they come with what draws them, setting_says() in choices.c: say()
 * has just brought the translations.
 * Instead of SET_OWN, if nothing can be saved in the player itself although this version does that (or_closed()): what helps, and what still goes */
AT_FIGURE const char *say_closed(void)
{
	enum { NOW, WEAK, WORN, WRONG };
	FIGURE_TABLE static const char says[][76] = {
		[NOW] = "Nothing can be saved until you switch off and on",
		[WEAK] = "Nothing can be saved until the player is charged",
		[WORN] = "Worn out: everything still plays, but nothing more can be saved",
		[WRONG] = "Everything still plays, but nothing is saved until a computer repairs it",
	};
	int shut = nand_closed();
	return translated(says[shut >= 0 ? battery_weak() ? WEAK : NOW : shut == NAND_WORN ? WORN : WRONG], help->line[1]);
}

/* ..and instead of SET_ABOUT, while a new version waits there */
AT_FIGURE const char *say_new(void)
{
	FIGURE_TABLE static const char says[] = "A new version waits";
	return translated(says, help->line[1]);
}
