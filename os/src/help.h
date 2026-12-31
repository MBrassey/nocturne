/* The sentences for the free part of a page: what the chosen row of a short list does, why a list is empty, what a question of the system
 * itself means. They are a part of their own (link.ld), read when they are needed (load.h) to where Music has its list otherwise. So
 * they are only for screens without a program and without such a list: say() is "" there. Part of main.c. */
#ifndef A02_HELP_H
#define A02_HELP_H
#include <string.h>
#include "app.h"
#include "hw.h"
#include "library.h"
#include "load.h"

/* the rows of Settings but those of Sound, and: */
enum { SAY_CONNECT = NSETTINGS, SAY_LEAVE, SAY_FORGET,
	/* the Bluetooth page, from off to the music; for a device it does not know, and (+ 1) for one it knows */
	SAY_BT_OFF, SAY_BT_ERROR, SAY_BT_WAIT, SAY_BT_SEARCH, SAY_BT_NOTHING, SAY_BT_NEW, SAY_BT_KNOWN, SAY_BT_TRIES, SAY_BT_FAILED, SAY_BT_AWAY, SAY_BT_LOST, SAY_BT_THERE, SAY_BT_PLAYS, SAY_BT_RADIO,
	SAY_BT_MORE, SAY_BT_SWITCH,
	SAY_CHARGES, SAY_CHARGED, /* the battery, with the cable in */
	SAY_ASK, /* the questions, from ASK_ORIGINAL to ASK_FORGET */
	SAY_NONE = SAY_ASK + 4, /* for each kind, and for a card that cannot be read: a headline and a sentence */
	SAY_INSIDE = SAY_NONE + 2 * (KINDS + 1), /* the same about a folder */
	NHELP = SAY_INSIDE + 2 * KINDS };

struct help { char mark[8], say[NHELP][64]; }; /* 64: three lines */
_Static_assert(sizeof(struct help) <= LISTS_ROOM && sizeof(struct help) <= DISK_LENT, "too many sentences");
#define HELP_MARK "NOCHELP" /* no list of Music begins like that (library.c) */
static const struct help help_file __attribute__((section(".help"), used)) =
{ HELP_MARK, {
	/* one line for a list with four rows */
	[SET_VERSION] = "What is installed",
	[SET_RESET] = "Your songs stay",
	[SET_ORIGINAL] = "As it was when new",
	[SET_USB] = "For a new version",
	/* three for the others */
	[SET_STYLE] = "Your color for every screen of the player",
	[SET_LIGHT] = "Darker makes the battery last longer",
	[SET_OFF] = "Choose when the screen goes dark. The music goes on",
	[SET_SLEEP] = "Choose when the player switches off, even during a song",
	[SET_IDLE] = "Switches off by itself when nothing plays and nobody uses it",
	[SET_BATTERY] = "Plug the cable into any phone charger to charge it",
	[SET_OWN] = "The memory inside the player",
	[SET_CARD] = "A small card for more music",
	[SET_COPY] = "From your computer onto this player",
	/* headphones, or a speaker */
	[SAY_CONNECT] = "Your music plays on this device",
	[SAY_LEAVE] = "Music plays from the player again",
	[SAY_FORGET] = "The player will not look for it again",
	[SAY_BT_OFF] = "No cable needed",
	[SAY_BT_ERROR] = "No answer",
	[SAY_BT_WAIT] = "One moment",
	[SAY_BT_SEARCH] = "Hold the button on your headphones until a light blinks",
	[SAY_BT_NOTHING] = "Nothing found. Hold the button until a light blinks",
	[SAY_BT_NEW] = "Is this yours?",
	[SAY_BT_KNOWN] = "Is it switched on?",
	[SAY_BT_TRIES] = "This takes a few seconds",
	[SAY_BT_FAILED] = "No answer. Hold the button until a light blinks",
	[SAY_BT_AWAY] = "No answer. Is it switched on?",
	[SAY_BT_LOST] = "Switch it on or bring it nearer",
	[SAY_BT_THERE] = "Connected. Now choose a song",
	[SAY_BT_PLAYS] = "Connected. Music plays here",
	[SAY_BT_RADIO] = "Connected. The radio plays here",
	[SAY_BT_MORE] = "Not in the list? Hold its button until a light blinks",
	[SAY_BT_SWITCH] = "Headphones or a speaker without a cable",
	[SAY_CHARGES] = "You can use the player while it charges",
	[SAY_CHARGED] = "You can unplug the cable now",
	[SAY_ASK] = "To come back here, switch off and on",
	[SAY_ASK + 1] = "To install a new version by computer",
	[SAY_ASK + 2] = "Your songs and other files stay",
	[SAY_ASK + 3] = "To use it later, connect it again",
	[SAY_NONE + 2 * MUSIC] = "No music yet", "Copy some from your computer",
	[SAY_NONE + 2 * PHOTOS] = "No photos yet", "Copy some from your computer",
	[SAY_NONE + 2 * VIDEOS] = "No videos yet", "Copy some from your computer",
	[SAY_NONE + 2 * BOOKS] = "No books yet", "Copy some from your computer",
	[SAY_NONE + 2 * KINDS] = "Can't read card", "You can check it or empty it",
	[SAY_INSIDE + 2 * MUSIC] = "No songs here", "It plays MP3, FLAC, M4A, OGG, WMA, APE and WAV",
	[SAY_INSIDE + 2 * PHOTOS] = "No photos here", "It shows JPEG, BMP and GIF",
	[SAY_INSIDE + 2 * VIDEOS] = "No videos here", "It shows AMV and AVI",
	[SAY_INSIDE + 2 * BOOKS] = "No books here", "It opens TXT files",
} };

static const char *say(int n)
{
	static struct help *help;
	if (app || app_under) /* its variables are there */
		return "";
	if (!help || strcmp(help->mark, HELP_MARK)) { /* a folder has been read since, or a program was there */
		help = lists_drop();
#ifdef SIM
		*help = help_file;
#else
		void *part = disk_lend(); /* the storages do not reach the memory of the list */
		if (load("NOCHELP TXT", part, DISK_LENT))
			memcpy(help, part, sizeof(*help));
		else
			memset(help, 0, sizeof(*help));
		strcpy(help->mark, HELP_MARK); /* also if there is none: not to be looked for with each piece of the picture */
#endif
	}
	return help->say[n];
}
#endif
