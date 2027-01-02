/* The shell: all that is between the buttons and the programs (app.h). Each file in this folder has one part of it:
 *
 *   main.c        the loop, and what is looked at in each turn of it
 *   startup.c     from the first line to Home; startlight.c: the light on that way
 *   buttons.c     what a button does, wherever one is
 *   ways.c        where somebody is, and how that changes
 *   screen.c      the picture of it, and what moves there
 *   highlight.c   the light in which the chosen entry lies
 *   home.c, tiles.c, rows.c   the three kinds of pages
 *   music.c       the folders and lists of Music
 *   choices.c     the rows of Settings, and those of the menu of a song
 *   question.c    the one before anything that cannot be undone
 *   help.c        the sentences for the free part of a page
 *   told.c        messages and the volume, in the title line
 *   nowplaying.c  the page of the song; playing.c: the songs themselves, one after the other
 *   air.c         the radio, beside everything else
 *   loudness.c    the volume
 *   phones.c      headphones over Bluetooth
 *   programs.c    opens them, and leads back from them
 *   storages.c    what comes and goes with a card, and when the built-in storage is put in order
 *   rest.c        when nobody presses a button: the light, the battery, the sleep timer
 *   cable.c       a charger, or a computer
 *   ripple.c      the rings of light when something is plugged in or out
 *   tele.c        what a computer can read of all this while it goes on
 *
 * This is what they have for each other. What the rest of the system has of them is in app.h, ui.h, air.h, recapp.h and others. */
#ifndef A02_SHELL_H
#define A02_SHELL_H
#include <string.h>
#include "ui.h"
#include "keys.h"
#include "player.h"
#include "guard.h"
#include "power.h"
#include "radio.h"
#include "air.h"
#include "bt.h"
#include "crash.h"
#include "library.h"
#include "settings.h"
#include "covers.h"
#include "style.h"
#include "app.h"
#include "alarm.h"
#include "hw.h"
#include "shuffle.h"

/* On the player they are compiled as one piece (shell.c), and all that follows is static there: that takes 2 KB less. The simulator compiles each
 * by itself: so nothing of another file is used that does not stand here. */
#ifdef ONE_PIECE
#define OURS static
#define SHARED static /* a variable, where it is defined */
#else
#define OURS extern
#define SHARED
#endif

/* The variables that are used most lie in front, where short instructions reach them: 200 bytes less. That is why some of app.h and others stand here
 * again */
#define NEAR __attribute__((no_reorder))
#define HICODE __attribute__((noinline, section(".hicode"))) /* there is no room for more beside the rest (link.ld) */
#define SELDOM __attribute__((noinline, section(".more")))   /* ..and this is in the slowest memory */
#ifdef SIM
#define MORE
#else
#define MORE __attribute__((noinline, section(".more.main")))
#endif

#ifdef SIM
void sim_settled(void (*redraw)(void), int moves); /* sim.c: what is on show must be what a full redraw gives */
void sim_must(int ok, const char *what);
int sim_radio(void); /* its code is in memory */
void sim_turn(void); /* for its steps */
#endif

#define NAME 128 /* bytes of a name on show; a letter takes up to three */

/* What stands in an entry of a page: its sign, its name, and what stands at the right of that: its value, dots while it is busy, or a drop of a color.
 * Each page has its own function for that (..._row), and one for what Play does with the chosen entry (..._play) */
struct item { const struct icon *icon; const char *label, *meta; int busy; const struct theme *swatch; };
struct tile { const struct icon *icon; const char *name; };

/* ---------- ways.c ---------- */

enum { S_HOME, S_MUSIC, S_BT, S_DEV, S_REC, S_STYLE, S_SETTINGS, S_OUT, S_SONG, S_ASK, S_RADIO, S_MORE = SCREEN_MORE, S_APP };
_Static_assert(S_MORE == S_RADIO + 1, "app.h has another number for it");
NEAR OURS int screen, sel, top; /* where somebody is: the chosen entry, and the first one in sight */
OURS struct position under; /* what lies under a choice opened over Now playing, or under a program */
OURS void page_comes(void);
OURS void follow(void);
OURS void go(int s, int row);
OURS void go_home(void);
OURS void go_setting(int what);
OURS int show_now(void);
OURS void over_open(int s);
OURS void over_close(void);

/* ---------- screen.c ---------- */

OURS uint32_t scroll_t, scroll_ms;
OURS int moving(void);
OURS void scene(void);
OURS void draw_box(int x, int y, int w, int h);
OURS void draw(int y, int h);
OURS void draw_screen(void);
OURS void redraw(void);
OURS void draw_status(void);
OURS void turn_tick(uint32_t gone);
OURS void scroll_tick(void);
OURS int cover_top(void);

/* ---------- highlight.c ---------- */

NEAR OURS int left; /* of its way, in 64ths */
OURS void slide(int in);
OURS void under_way(void);
OURS void slide_step(void);
OURS void entries(void (*draw)(int i, struct box b, int s), uint16_t c);
OURS void sign_at(const struct icon *i, int x, int y, int s);
OURS void draw_lit(struct box b);

/* ---------- home.c ---------- */

enum { H_MUSIC, H_BT, H_NOW, H_MORE, H_RADIO, H_SETTINGS, H_POWER, NHOME };
struct home { const struct icon *i; const char *name; struct box at; };
OURS const struct home tiles[NHOME];
NEAR OURS int home_sel;
OURS int now_bar; /* the line in the wide tile, as it was drawn: how far the song is, or where on the band the station; -1 = none */
#define BAR_W 85
#define NOW_X 34
#define NAME_Y 77 /* under the light of the two signs */
#define NAME_W 64
#define END_X 124 /* there the tiles end */
OURS int bar_now(void);
OURS int now_y(void);
OURS const char *now_title(char *khz);
OURS void scene_home(void);
OURS void home_key(int k);
OURS void home_play(void);
OURS void bar_step(void);

/* ---------- tiles.c ---------- */

OURS int grid_on(void);
OURS int alone(void);
OURS int menu_on(void);
OURS int tiled(void);
OURS int in_twos(void);
OURS int gap(int i);
OURS int in_sight(void);
OURS int disc(void);
OURS struct box entry(int i);
OURS void picture(int i, int x, int y, int size, const struct icon *icon, const struct icon *in_it, int s, int card);
OURS void scene_tiles(void);
OURS void scene_grid(void);
#define BESIDE 59 /* where a name begins that stands beside its picture */

/* ---------- rows.c ---------- */

#define SONG_Y 51 /* in "This song" the list begins here, below the song.. */
#define SONG_X 57 /* ..whose name stands beside its cover */
#define SONG_W 68
#define SHORT_LIST (browse ? 0 : 3) /* below so many rows is something about the chosen one */
#define STAR_Y 88 /* the middle of the sign of headphones, below a list, too (ui_below()).. */
#define OUT_Y (STAR_Y + 26) /* ..and whom the sound waits for: the star has more air than in ui_page(), as only one line is below */
NEAR OURS int title_runs; /* that name is too wide, and moves, as others in the middle of a page may: 2 = with the song, as a line of its lyrics */
OURS void dots(int x, int y, uint16_t on, uint16_t off);
OURS int list_count(void);
OURS const char *on_off(int on);
OURS void list_item(int i, struct item *it, char *buf);
OURS int label_w(const struct item *it);
OURS int explained(void);
OURS void list_row(int i, struct box b, int s);
OURS int waits(void);
OURS void scene_list(void);

/* ---------- music.c ---------- */

OURS const struct icon *const sign[KINDS];
OURS int outdated(void);
OURS int folder_again(void);
OURS int folder_anew(int row);
OURS int is_playing(int i);
OURS const struct icon *small_sign(int i);
OURS const struct icon *song_sign(const char *dir);
OURS void show_dir(int row);
OURS void land_song(void);
OURS void enter(int i);
OURS void show_list(int row);
OURS void open_files(int kind);
OURS void music_row(int i, struct item *it, char *buf);
OURS void music_play(void);
OURS void music_back(void);

/* ---------- choices.c ---------- */

enum { SET_SHUFFLE, SET_REPEAT, SET_SLEEP, SET_TONE, SET_LIMIT, SET_STYLE, SET_LIGHT, SET_OFF, SET_CHARGE, SET_IDLE, SET_GUARD, SET_SOUNDS, SET_BATTERY,
	SET_OWN, SET_CARD, SET_COPY, SET_LANGUAGE, SET_ABOUT, SET_RESET, SET_LEAVE, SET_STAY, SET_ORIGINAL, SET_USB, NSETTINGS,
	SONG_FAVOURITE = NSETTINGS, SONG_SPEED, SONG_PART, SONG_CLIP, SONG_FOLDER, SONG_ALARM, SONG_LYRICS, SONG_DELETE /* what cannot be undone is last */, NROWS };
/* Settings opens with five tiles. Each has a few of the rows, in the order above and never more than are in sight. */
enum { G_SOUND = 1, G_SCREEN, G_POWER, G_STORAGE, G_SYSTEM, GROUPS = G_SYSTEM, G_LEAVE /* no tile: a row of System leads there */ };
/* Here the first row changes nothing, and below it lies what does: only VOL leads there, and only Play means yes */
#define ASKS (screen == S_ASK || (screen == S_SETTINGS && group == G_LEAVE))
OURS const uint8_t group_of[NSETTINGS];
OURS const struct tile group_tile[G_LEAVE];
NEAR OURS int group; /* the one on show; 0 = the tiles */
OURS int unsaved; /* changed settings, for when nothing moves: a card may take its time */
OURS const char *const repeat_name[NREPEAT];
OURS const struct icon *const repeat_icon[NREPEAT];
OURS const char *const off_name[NSCROFF];
OURS const uint8_t off_secs[NSCROFF];
OURS const char *const idle_name[NIDLE];
OURS const uint8_t idle_mins[NIDLE];
OURS int turn; /* the button of now: 1 = Next, -1 = Prev */
OURS uint16_t spun; /* how far the picture of a row of System has turned */
OURS int setting(int i);
OURS void choice_row(int i, struct item *it, char *buf);
OURS void choice_play(void);
OURS int has_value(int what);
OURS void settings_back(void);
OURS void style_row(int i, struct item *it);
OURS int group_size(void);
OURS int figures(void);
OURS void setting_picture(int y, int size);
OURS void point_there(void);
OURS const char *setting_says(int what, const char *sentence, char *b);
OURS void start_afresh(void);

/* ---------- help.c ---------- */

/* the rows of Settings but those of Sound, and: */
enum { SAY_NO = NSETTINGS, /* whatever needs no words */
	/* the Bluetooth page, from off to the music; that there is no answer is said of a device it does not know, and (+ 1) of one it knows */
	SAY_BT_OFF, SAY_BT_ERROR, SAY_BT_WAIT, SAY_BT_SEARCH, SAY_BT_NOTHING, SAY_BT_CHOSEN, SAY_BT_FAILED, SAY_BT_AWAY, SAY_BT_LOST, SAY_BT_THERE, SAY_BT_MORE,
	SAY_ASK, /* the questions, ASK_RESET and ASK_FORGET */
	SAY_NONE = SAY_ASK + 2, /* for each kind, and for a card that cannot be read */
	SAY_INSIDE = SAY_NONE + KINDS + 1, /* the same about a folder: a headline and a sentence */
	NHELP = SAY_INSIDE + 2 * KINDS };
OURS const char *say(int n);
OURS const char *say_closed(void);
OURS const char *say_new(void);

/* ---------- question.c ---------- */

/* The system's own questions; that of a program is ASK_APP (app_ask() in app.h) */
enum { ASK_TAPE = -1, ASK_RESET, ASK_FORGET, ASK_SONG, ASK_APP };
struct quest { const struct icon *sign; const char *name, *line, *keep, *deed; };
OURS const struct quest *quest;
OURS int ask;
OURS int quest_y; /* its name: in the middle of the room above the answers, however many lines there are */
OURS void scene_ask(void);
OURS void ask_row(int i, struct item *it);
OURS void ask_first(int what);
OURS void ask_over(int yes);
OURS void ask_no_more(void);

/* ---------- told.c ---------- */

NEAR OURS uint8_t told; /* what is said once after switching on: 1, 2 = as ui_ways, 4 = what M is for while a song plays, 8, 16 = in Liquid */
NEAR extern int vol_on;  /* 1 + the volume, while it is being changed */
NEAR OURS int jump_on; /* the position is shown while scrolling fast */
OURS uint32_t jump_t;
OURS uint8_t waited;
OURS void overlay(void);
OURS void title_line(void);
/* A message of the shell for show_toast(), and for nobody else, as its type says: it lies in a file of the firmware image, and is in memory only while it is shown.
 * So none that is to say that nothing can be read */
struct said;
#ifdef SIM
#define SAID(text) ((const struct said *)(const void *)(text))
#else
#define SAID(text) (__extension__({ static const char said_[] __attribute__((section(".said"))) = text; (const struct said *)(const void *)said_; }))
#endif
OURS void show_toast(const void *s); /* a text, or one of these */
OURS void show_volume(void);
OURS void message_tick(uint32_t now);
OURS void jump_tick(uint32_t now);
OURS void ways_tick(void);
OURS void tape_told(void);

/* ---------- nowplaying.c ---------- */

#define NP_COUNT 36 /* the song's number begins here, after the two signs, and then who plays it.. */
#define NP_WHICH 3  /* ..after so many seconds */
#define TITLE_Y 124 /* with the accents of its capital letters */
/* The title of the song and the name of its artist, if they are too long. Only one of them moves: when it has run through, it is the other's turn */
struct run {
	int at, end; /* so many steps so far, and in all, or 0: it does not run */
};
OURS struct run np_run[2];
extern char np_name[NAME];
extern int np_bar[NBANDS]; /* the measured pitches, falling slowly */
NEAR OURS int np_sec, np_fill;
OURS const char *np_title(void);
OURS void viz_begin(void);
OURS void scene_playing(void);
OURS void song_view(void);
OURS void np_step(void);
OURS void np_start(void);
OURS void np_progress(uint32_t pos, uint32_t total);
OURS void np_levels(const uint8_t *lv, int n);
OURS void np_pause(int paused);
OURS void np_key(int k);

/* ---------- playing.c ---------- */

NEAR extern int playing;  /* a track is loaded (it may be paused) */
NEAR extern int np_open;  /* ..and its screen is showing */
OURS int opening;  /* ..or will, from its first sound on. The list stays in use until then: the file may be one of
                      * many that cannot be played, or begin with a lot of something else */
NEAR OURS int live;     /* the player holds an open song.. */
NEAR extern int np_paused; /* ..which is paused */
NEAR OURS int req, stop_req;
NEAR OURS int can_go, doomed; /* the song that plays can be deleted; and it will be */
/* A part of the song, over and over: from player_resume_secs, which the player finds exactly, to clip.to (clip.h). */
OURS uint8_t part; /* 1 = its beginning is chosen, 2 = its end, too */
OURS uint32_t m_secs, m_pos; /* m_...: where the song was when its options were opened: that moment is meant */
OURS const char speed_name[TEMPOS][6];
OURS uint32_t save_t;  /* a playing song's place was last saved */
OURS uint8_t looking;
OURS int look_around(uint32_t ms);
OURS int song_row(void);
OURS int same_row(int was);
OURS void song_comes(void);
OURS int wanted(int how);
OURS void set_speed(int speed, int up);
OURS void part_step(void);
OURS void run_player(void);
OURS void end_song(void);
OURS void song_again(void);

/* ---------- air.c ---------- */

NEAR extern int on_air;     /* the radio is in use, whatever screen is showing.. */
NEAR extern int air_paused; /* ..and silent for now */
OURS void air_open(void);
OURS void air_close(void);
OURS void air_pause(int paused);
OURS void air_tick(void); /* only while it is on */

/* ---------- loudness.c ---------- */

#define NLIMITS 4
NEAR OURS int vol; /* what is heard: set.vol, or the headphones' own */
OURS int fade; /* 20 = full; lower while the sleep timer runs out */
OURS int coarse; /* headphones with only a few steps of their own stay this much below it */
OURS void apply_volume(void);
OURS void volume_as_set(void);
OURS int heard_volume(void);
OURS void bt_limit(void);

/* ---------- phones.c ---------- */

NEAR OURS int dev; /* the one whose menu is on show (S_DEV) */
OURS int forgot; /* the connection that is ending belongs to a forgotten device */
OURS int bt_auto_scan; /* 1 = look for a first device; 2 = not looked for since the last was forgotten */
OURS int bt_auto_sel;  /* move the highlight to: 1 = a known device, 2 = the first new one */
NEAR OURS int bt_failed; /* the row of the device that has not answered: the Bluetooth screen says what to do. < 0: it is being tried */
#define PARTED 100    /* + that row: whoever listens has just disconnected it */
NEAR OURS int bt_resume;    /* the pause came from losing the headphones: go on when they are back */
OURS int remote;       /* the injected key is meant for the player, whatever the screen shows */
OURS int remote_next;  /* ..and this one is still to be injected */
OURS int bt_ready(void);
OURS int busy_bt(void);
OURS int away_shown(void);
OURS const char *away_word(void);
OURS const char *bt_word(void);
OURS int bt_menu(void);
OURS void bt_list(void);
OURS void open_bt(void);
OURS void bt_tick(void);
OURS void forget_away(void);
OURS int ask_where(int here);
OURS void phones_row(int i, struct item *it); /* the page with all of them */
OURS void phones_play(void);
OURS void phones_back(void);
OURS int phones_say(void);
OURS void phone_row(int i, struct item *it); /* the menu of one: S_DEV */
OURS void phone_play(void);
OURS void out_row(int i, struct item *it); /* S_OUT */
OURS void out_play(void);

/* ---------- programs.c ---------- */

#define FINDS (app_now == APP_LIBRARY || app_now == APP_LARGE) /* Find music, whichever of the two it is */
#define APP_ALONE (app && app->alone && screen != S_REC) /* it has the sound for itself, and may be under a choice (S_OUT) */
#define OF_FILES(which) ((uint32_t)(which) - PHOTOS < KINDS - PHOTOS || (which) == APP_EPUB) /* programs that show files of the kind with the same number */
NEAR OURS int app_now; /* which was opened last */
NEAR OURS int open_app;    /* a program that is to open once the player returns: which, + 1 */
OURS int more_sel; /* the tile in More: the number of the program, but behind the first one is a gap */
NEAR extern uint8_t ringing;
OURS int app_shows(void);
OURS int own_page(void);
OURS int lies_below(uint32_t which);
OURS int beside(void);
OURS int in_place(void);
OURS void app_begin(int which);
OURS void app_end(const void *why); /* as show_toast(), or 0 */
OURS void row_from(int row);
OURS void row_open(int row, int which);
OURS void more_row(int i, struct item *it);
OURS void more_play(void);
OURS void clock_tick(void);

/* ---------- storages.c ---------- */

NEAR extern int card_bad;
OURS uint8_t to_copy; /* a computer is to copy something onto the built-in storage, which has closed: it opens first */
OURS void look_for_update(int page);
OURS int there(int store);
OURS void card_changed(const struct said *what);
OURS void card_tick(uint32_t now);
OURS void store_tick(uint32_t now);

/* ---------- rest.c ---------- */

NEAR extern int dark; /* screen switched off by the timer */
NEAR OURS uint32_t wake_t; /* the screen was last needed. 0: the player still starts */
OURS uint32_t used_t; /* a button was last pressed, or anything else went on that forbids switching off */
OURS int dim_to; /* the backlight is on its way down to off */
OURS int lamp;        /* it is still to go on: a key in the dark does first to the sound what it is for */
OURS int soak;     /* endurance test, started over USB */
NEAR OURS int sleep_i; /* minutes / 15, 3 = 60 */
OURS uint32_t sleep_t;
OURS void light_up(void);
OURS int light_tick(uint32_t now);
OURS int wake(int k);
OURS void sleep_tick(void);
OURS void idle_tick(uint32_t now);
OURS void battery_tick(uint32_t now);
OURS void soak_tick(uint32_t now);
OURS void do_power(void);

/* ---------- cable.c ---------- */

OURS uint8_t offered; /* 1 = the cable has had its question, 2 = and there is no liquid to be read */
OURS uint32_t lit_t;  /* a dark display last came on because something went into a socket, or out of it */
OURS void taken_over(void);
OURS void cable_tick(void);

/* ---------- ripple.c ---------- */

OURS void plugs_tick(void);
OURS int plugs_new(void); /* something has gone into a socket, or come out, and that is still to be shown */

/* ---------- buttons.c ---------- */

OURS void back(void);
OURS void ui_key(int k);

/* ---------- startup.c, startlight.c ---------- */

#define HEART_X 64 /* the middle of the wave in the startup picture */
#define HEART_Y 86
OURS void start(void);
OURS void light_score(int installed, uint32_t until, int level, int ours);

/* ---------- main.c ---------- */

OURS void ticks(void);
OURS void chime_tick(void);

/* ---------- tele.c ---------- */

/* Live state at a fixed address (0x102000): the computer can read it over USB while the player runs,
 * and write .cmd to press keys or reboot. See tools/player.py. All that stands here keeps its place in every version, as the tools have
 * to understand any of them; what is asked for no longer leaves a gap. Everything else can be read by its name in a02os.elf. */
struct tele {
	uint32_t magic, beat, cmd, ladder, gpio1, pmukey, screen, sel, nent, last_key, keys, mount, sectors;
	uint32_t gap1[2], underruns, gap2[2], battery, usb, ms, gap3[2], card, gap4[13], playing, secs, crash[14], step, pictures, gap5[6];
	uint32_t effort; /* where that is: what the processor has had to do (hw.h) */
	uint8_t trail[64][2]; /* screen and entry where the last buttons were pressed: number `keys` at keys % 64 */
};
extern volatile struct tele tele;
OURS void tele_update(void);

#endif
