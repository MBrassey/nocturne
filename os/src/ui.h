#ifndef A02_UI_H
#define A02_UI_H
#include "gfx.h"

#define HDR_H   19 /* title, status, messages */
#define ROW_H   23
#define ROW_Y0  21
#define ROWS    6

struct theme {
	const char *name;
	uint16_t bg, surface, text, dim, accent, sel, sel_text, line, rec;
	uint16_t bg2, glow; /* gradient end, second visualizer color */
};

#ifdef SIM
#define THEMES struct theme /* the simulator can give signs another colour than the light: SIGNS=1 */
#else
#define THEMES const struct theme
#endif
extern THEMES themes[]; /* NTHEMES of them (kept.h) */
extern const struct theme *T;
extern int theme_idx, theme_away; /* away: the one of the card, which is not in */

extern struct theme custom_theme; /* theme.txt from the card, listed after the built-in ones */
void ui_custom(int on);
void ui_custom_done(void); /* after reading the card */
int ui_nthemes(void);
const struct theme *ui_theme(int i);
void ui_show(int idx); /* its colours, without choosing it */
void ui_set_theme(int idx);
extern int ui_scroll;         /* runs on while the screen is idle: moves text that does not fit */
#define UI_REST 40            /* ..but that first rests at its beginning for so many steps: two seconds */
extern char ui_note[8];       /* short text beside the battery */

/* parts for scene functions */
int ui_status(const char *title, uint16_t c); /* title left, battery right; returns where the space for the title ends */
extern const char *ui_says;                    /* 0, or what stands there while headphones are away, instead of any title but 0 */
int  ui_told(void);                            /* main.c: is a message or the volume to be told in this line? Then ui_status() returns 0, */
extern int ui_free;                            /* and has left all of it free */
void ui_hush(void);                            /* ..and no longer */
void ui_message(const char *s);                /* in the middle of it */
void ui_message_now(const char *s);            /* outside a scene: until the title is drawn again */
void ui_center(int y, const struct font *f, const char *s, uint16_t c);
int  ui_middle(int y, const struct font *f, const char *s, uint16_t c, int moving); /* the same, and a line that is too long runs: 1 */
int  ui_lines(int y, const char *s, int c); /* a sentence, or two, over as many lines as it takes; c < 0: these are only counted */
int  ui_page(int y, const struct icon *sign, const char *name, const char *text); /* what the page is about; 1 = its name is too long, and runs */
#define KEY_Y 141                              /* the last line, when it has signs of buttons (ui_button) */
#define SAY_Y 106                              /* from here on, below a list.. */
void ui_below(int rows, const struct icon *sign, const char *text, const char *play, const char *next); /* ..tell what the chosen one of so many rows does */
/* What a button does: its sign (k_back, k_play, k_pause, k_next, k_prev, k_menu) in a ring of 17 x 17 pixels at x, y, then the word, or 0.
 * Sign 0: the red disc for recording, which shines GLOW pixels further. x < 0: it ends so far from the right edge; 0: in the middle. Returns its end */
int  ui_button(int x, int y, const struct icon *sign, const char *word);
/* The same within a sentence or a message, where the language wants it: "Hold \ue001 to unlock". No name and no book has these characters. */
#define A_BUTTON 0xe001 /* \ue001 Back, \ue002 Play, \ue003 Next, \ue004 M, \ue005 VOL */
#define BUTTONS 5
int  ui_text(const struct font *f, int x, int y, int w, const char *s, uint16_t c, int moving); /* 1 = did not fit */
void ui_light(int x, int y, int w, int h);     /* what is chosen lies in it; it shines GLOW pixels further */
void ui_mark(int y);                           /* ..in a list */
void ui_row(int y, const struct icon *icon, const char *label, const char *meta, int selected);
/* A recording is red in all themes, and what stands on that red is white. In Red T->rec is amber, so that a warning is not like all other signs */
static inline uint16_t ui_rec(void) { return T->rec & 0x400 ? T->accent : T->rec; }
extern int ui_runs;                            /* the row that was drawn last as selected, if its label is too long and runs; else 0 */

void num_str(char *s, uint32_t v);
void time_str(char *s, uint32_t secs);
uint32_t battery_raw(void);   /* the battery's voltage, 0..1023 */
int battery_weak(void);       /* 1 = so low that the storage chip may refuse things only for that */
int usb_powered(void);        /* 1 = on USB power (charging) */
/* Level 0 (empty) to 5 (full) times two, plus one on USB power. Measured by battery_look() only, once a second, so that
 * what is drawn piece by piece shows one state, and always the last one. It returns 1 when that has changed. */
extern int battery_now;
int battery_look(void);

#endif
