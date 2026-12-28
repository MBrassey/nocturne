#ifndef A02_UI_H
#define A02_UI_H
#include "gfx.h"

#define HDR_H   18
#define HINT_H  14
#define ROW_H   20
#define ROW_Y0  (HDR_H + 2)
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
int ui_nthemes(void);
const struct theme *ui_theme(int i);
void ui_set_theme(int idx);
void ui_header(const char *title, int playing);
void ui_rec_header(const char *title, int rec_dot_on);
void ui_hints(const char *left, const char *right);
void ui_line(int y, const struct font *f, const char *s, uint16_t c); /* centered */
void ui_body_clear(void);
void ui_row(int slot, const struct icon *icon, const char *label, const char *meta, int selected);
void ui_text_fit(int x, int y, const char *s, int maxch, uint16_t fg, uint16_t bg);
void num_str(char *s, uint32_t v);
uint32_t battery_raw(void);   /* averaged PMU+0x3c battery ADC */
int battery_level(void);      /* 0 (empty) .. 5 (full) */
void ui_battery_refresh(void); /* redraw just the header battery icon */
void ui_status(const char *title);    /* scene part: title left, battery right */
int usb_powered(void);        /* 1 = on USB power (charging) */
void time_str(char *s, uint32_t secs);

#endif
