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

#define NTHEMES 7
extern const struct theme themes[NTHEMES];
extern const struct theme *T;
extern int theme_idx;

extern struct theme custom_theme; /* theme.txt from the card, listed after the built-in ones */
void ui_custom(int on);
void ui_custom_done(void); /* after reading the card */
int ui_nthemes(void);
const struct theme *ui_theme(int i);
void ui_set_theme(int idx);
extern int ui_scroll;         /* runs on while the screen is idle: moves text that does not fit */
extern char ui_note[8];       /* short text beside the battery */

/* parts for scene functions */
int ui_status(const char *title, uint16_t c); /* title left, battery right; returns where the space for the title ends */
void ui_message(const char *s);                /* over the title */
void ui_message_now(const char *s);            /* outside a scene: until the title is drawn again */
void ui_center(int y, const struct font *f, const char *s, uint16_t c);
void ui_hints(const char *left, const char *right); /* what the buttons do, last line */
int  ui_text(const struct font *f, int x, int y, int w, const char *s, uint16_t c, int moving); /* 1 = did not fit */
void ui_mark(int y);                           /* the highlight of a list */
void ui_row(int y, const struct icon *icon, const char *label, const char *meta, int selected);

void num_str(char *s, uint32_t v);
void time_str(char *s, uint32_t secs);
uint32_t battery_raw(void);   /* averaged PMU+0x3c battery ADC */
int battery_level(void);      /* 0 (empty) .. 5 (full) */
int usb_powered(void);        /* 1 = on USB power (charging) */

#endif
