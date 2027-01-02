/* Programs of their own: Photos, Videos, Books, the Recorder, the Clock, the Equalizer, the Library, Files, the step counter, Pulse,
 * Liquid, copying files by USB, the radio's screens and the liquid while the player charges. One at a time is in memory. It is loaded from the player's system when it is opened (app.c), to where the wallpaper is, and its variables
 * lie over the lists and covers of Music; all that is read again afterwards. Music and radio go on beside it, unless it needs the
 * sound itself (alone).
 *
 * They are linked with the system (link.ld) and may call whatever it has. The system calls them only through struct app. */
#ifndef A02_APP_H
#define A02_APP_H
#include <stdint.h>
#include "assets.h"

enum { APP_LIBRARY, APP_PHOTOS, APP_VIDEOS, APP_BOOKS, APP_RECORDER, APP_CLOCK, APP_ALARMS, APP_TONE, APP_FILES, APP_STEPS, APP_PULSE, APP_LIQUID, APPS, APP_RADIO = APPS, /* APPS: those in More */
	APP_FILEASK, APP_FILEJOB, APP_CARD, /* those that Files opens */ APP_MIC, /* and the Recorder */ APP_USB, APP_LANG,
	APP_CHARGE, APP_UPDATE, APP_NAME, APP_NAMEJOB, APP_EPUB, APP_RECSET, /* how the Recorder records */ APP_ABOUT, APP_SHELF, /* what Videos has: opens APP_VIDEOS */
	APP_RING /* an alarm, or the timer, whatever else is open */,
	APP_LARGE /* the Library, when there is more music than it has room for */, APP_BOOKSHELF /* what Books has: opens APP_BOOKS */,
	APP_CLIP /* a recording in another voice, or a part of a song (clip.h) */, PROGRAMS };

struct app {
	uint32_t magic;
	int (*open)(void);   /* shows file_name in file_dir (library.h), if it is one for files; 0 = it cannot; -1 = another program comes first (app_next) */
	void (*scene)(void); /* draws the screen, or the part that is wanted (gfx.h) */
	int (*key)(int k);   /* every key but volume and power; 0 = the program ends. One that is alone gets KEY_POWER, too, before the
	                      * power menu opens: it is silent then, and goes on in tick() if that is left again. KEY_AGAIN: app_again() */
	void (*tick)(void);  /* about every millisecond while the screen is on */
	void (*close)(void); /* no file and no sound stays open. Save what matters at once, not here: the power may go any time. Also
	                      * called when the player is switched off meanwhile, with the sound already stopped */
	uint8_t alone;       /* it needs the sound: music and radio stop first, and the player's memory is free (player.h) */
	uint8_t seek;        /* Next and Prev held give KEY_FWD and KEY_RWD, and a short press comes when it is let go (keys.h). With 0, tick() can
	                      * set keys_seek each time */
	uint8_t own;         /* its picture is not made by scene() alone: the simulator does not compare the two */
};
#define APP_MAGIC 0x31505041u
#ifdef SIM
#define APP_HEAD const struct app
#else
#define APP_HEAD const struct app __attribute__((used, section(".app_head")))
#endif

extern const struct app *app; /* the one in memory, or 0 */
extern uint8_t app_busy;      /* It sets this while it has work to do: tick() is also called in the dark, the player does not switch itself off, and
                               * whether a card is in is the program's business. 2 = an alarm and the sleep timer wait as well. 3 = only an
                               * alarm: the program lets it ring by itself */
#define APP_OVER 4            /* ..or tick() sets this, and the program ends a moment later, as if its key() had returned 0 */
int app_load(int which);      /* 0 = it could not be read */
int app_place(const char *file); /* other code for the same place, when no program is there any more. 0 = it could not be read */
void app_unload(void);
void wall_back(void);         /* the covers' parts have been where the wallpaper belongs (coverart.h) */

/* Now playing and the menu of the song open over some programs (beside() in shell/programs.c), and look the same as everywhere: so the wallpaper and
 * the cover need the room of the program's code. Its variables stay, but for those that are BRIEF (hw.h), and it goes on where it was
 * when its code is back. That gets KEY_AGAIN first: its parts are gone, or KEY_ANEW: what is BRIEF is lost, too. 0 = it cannot go on. */
extern uint8_t app_under;     /* one lies there; 2 = and a cover has been where it is BRIEF */
void app_aside(void);
int app_again(int which, int seen); /* it is on show again, or ends; or, if not seen, it only works a little (app_works), and the wallpaper is read from
                               * the image meanwhile (style.c). 0 = it could not be read, and is gone */
extern uint8_t app_works;     /* The Library has something left to do there: 1 = when nobody looks, 2 = soon, as the player waits for it */

/* What the shell has for them, besides gfx.h, ui.h, keys.h, library.h and lcd.h (clock_ms()). Work that takes longer than 20 ms
 * calls wdt_feed() in between, and player_fill() (player.h) between file operations, or the music stops. A program can have itself called
 * by these, too (feed_also, fill_also, disk_watch), but has to take that back before it ends or others follow it: then something else lies there. */
void app_draw(int y, int h);    /* draws these rows anew, if they are to be seen */
void takes_long(void);          /* what a button has asked for is not there yet: a sign that it was heard */
void app_counted(void), app_counted_large(void); /* np_total is another one: only the song's screen has it, in its title line */
void app_say(const char *text); /* a short message over the title */
extern int card_bad;            /* there is a card, but it cannot be read */
void shelf_message(void);       /* that, or the volume: for a program that sends its picture by itself (app_full) */
void scroll_bar(int at, int sight, int all); /* at the right edge: which rows of all these are in sight */
/* The one question before anything that cannot be undone, the same everywhere: a sign, what it is about, a line of its own,
 * "You can't get it back", and to choose from "Keep it" and the deed. 0 stands for the usual: the name of the file that is open, no
 * line, "Delete it". A line that begins with \n takes the place of "You can't get it back". The texts have to stay where they are.
 * It is the last thing that key() or tick() does: nothing of the program is called or drawn until there is an answer, while music,
 * alarms and all else go on. If it is yes, key() gets KEY_YES and does it; the question stays on the display until something else is
 * drawn, and what key() returns counts as ever. Otherwise tick() goes on, and the program is drawn anew. An alarm or another card
 * ends the question without an answer, and so does a song that the program begins meanwhile: KEY_FWD, Next on the headphones. */
void app_ask(const struct icon *sign, const char *name, const char *line, const char *deed);
void app_awake(void);           /* somebody is watching without pressing anything: the screen stays on */
int store_first(void);          /* a computer is to copy something: 1 = the built-in storage has closed (nand.h), and the player starts anew for that, as soon as this program has ended */
void app_jump(const char *text); /* where one is now, in the title line for a moment; it has to stay there until the program ends */
int sounding(void);             /* is there anything to be heard? */
extern int np_bar[];            /* and then how loud each pitch is: 0 to 255, it falls slowly */
void play_request(const char *dir, const char *name, uint32_t pos, uint32_t secs); /* plays this song next, and shows it */
extern int np_open;            /* its screen is on show. key() of a program that may lie below it can set this: it opens as soon as key() is over, as it takes the place of that program's code */
extern uint8_t play_one;        /* set after play_request(): this song leads to no other, and np_idx and np_total are as they should be */
extern uint32_t hand_t;         /* when a button was pressed last: in open(), long ago if the program is back after an alarm */
int have_vol(void);             /* this player has buttons for the volume: M and Down are free */

/* A picture for the whole screen: the program sends it to the display by itself, and scene() is only told that something has
 * changed, or that all has to be drawn anew. 0 again when another program is opened. What would be over the title is its
 * business then. */
extern int app_full;
extern char toast[];           /* a message, or "" */
extern int vol_on;             /* 1 + the volume, 0 to VOLMAX (settings.h), while it is being changed, otherwise 0 */
int app_volume(void);          /* the same for a program, one less. It is in memory only with the videos */
void own_volume(void);         /* the player's again, after audio_volume() */
extern const uint8_t limits[]; /* how far it goes, by set.limit */

/* The sound of a program that is alone. 1: the user pressed Play. 0 = not now, the choice between the speaker and headphones that
 * are awaited is on show, and leads to another Play. 0: it has stopped, and goes on by itself if it was for lost headphones. */
int app_play(int on);

/* For a picture that moves with the sound: how loud each of the NBANDS pitches is (0 to 255, player.h), or 0 when nothing is
 * heard; and for how many ms tick() may draw this time, so that the sound goes on. */
const int *app_sound(uint32_t *ms);
uint32_t app_time(void);        /* the time alone, and 17 if there is no song. Each of the two lies with the program that calls it (link.ld) */
int app_alone(int which);       /* music and radio stop, then this program is opened instead; 0 = not yet: the radio is recorded, and that is asked first */
int app_quit(void);             /* the one that is open is closed, whatever is on show; for the shell and powermenu.c */
extern int np_paused;           /* the song that is open stands still */
extern int cut_song;            /* a song had to end for a program; 2: it was the radio. "Continue your song?" comes afterwards, at Home */
int card_start(void);           /* the card anew, as if it had just been put in; 0 = it cannot be read */

/* What is opened next when a program ends (its key() returns 0), and what after that; 0 = the screen it was opened from. An alarm
 * may come in between. */
extern uint16_t app_next;
#define NEXT_APPS(first, then) (uint16_t)(((first) + 1) | ((then) + 1) << 8) /* then: -1 = nothing */
#define PAGE_FEW 0x77 /* in app_page, for APP_LIBRARY: most of the songs are gone, and they are not too many any more */
#define PAGE_ALONE 0x78 /* ..or: there is no room for files, so it has to do as well as it can */
#define NOTES_FILE "/A02OS.SNG" /* where this one is, there are files for APP_LARGE (bigtabs.h) */
#ifdef SIM
int sim_large(void); /* sim.c: LARGE=N */
#define LARGE_FROM sim_large()
#else
#define LARGE_FROM 2000 /* songs: more of them are for the Library that has its tables on the card, APP_LARGE */
#endif
#define NEXT_MUSIC 0xff /* its folders; without any song it says there how to copy some */
/* Not 0: a song that is chosen in Music, by whatever way, is not played, but Alarms opens, and with it if somebody has gone back. Above 1 the folder that was
 * on show is there again, and highlights file_name. What Alarms finds in it: */
extern uint8_t song_wanted;
enum { SONG_NOT = 1, SONG_CHOSEN /* it is req_name */ };
extern char req_dir[256], req_name[256];
extern uint8_t app_page; /* what that one is to begin with (files.h) */
extern uint8_t card_news; /* a card has come meanwhile: as soon as this program ends, somebody looks whether there is a new version on it */
/* On which storages lies one that can be had, whether somebody was asked about it or not: a bit for each, as in `stores` (updateapp.c). NEW_WAITS: it is still
 * there, on a card that somebody has looked at since it came, and there is still a place to put it */
extern uint8_t new_waits;
#define NEW_WAITS (new_waits & stores && !card_news && nand_writable())
enum { PAGE_LOOK = 128, PAGE_LONG_LOOK, PAGE_GLANCE, PAGE_MISREAD }; /* for APP_UPDATE: nobody sees it. open() returns what is to open (open_app in shell/programs.c) */
enum { SCREEN_MORE = 11 }; /* the screen with the tiles of the programs: S_MORE of shell/shell.h */
struct position { int screen, sel, top; }; /* a page, the row that is highlighted there, and the first one in sight */
extern struct app_row { int back, row; struct position below; } app_row; /* it was opened from this row on screen `back`, and that lay below. back = 0: it does not go there */

/* Plays a playlist (lists.h) from number n on, in the order that is set; 0 = that song is not there. */
int play_from(const char *list, int n);
/* A row with a value goes on with Play and Next, and back with Prev: from v to another one of n, round and round; and the brightness */
uint8_t next_value(int v, int n);
void light_step(void);

#endif
