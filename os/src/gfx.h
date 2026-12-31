/* Strip renderer: a scene function draws the whole screen, clipped to a small off-screen strip that
 * is then sent to the panel. No flicker, alpha blending everywhere, ~5 KB RAM instead of 40 KB. */
#ifndef GFX_H
#define GFX_H
#include "lcd.h"
#include "assets.h"
#define STRIP_H 20
#define RGB(r, g, b) (uint16_t)((((r) & 0xf8) << 8) | (((g) & 0xfc) << 3) | ((b) >> 3))
void gfx_box(void (*scene)(void), int x, int y, int w, int h); /* redraw one rectangle */
void gfx_paint(void (*scene)(void), int y, int h);             /* redraw rows y..y+h-1 */
void g_strip(int x0, int x1, int y, int h); /* these columns of rows y..y+h-1 are drawn next, for one who does not send them */
extern uint16_t strip[STRIP_H * LCD_W];
extern int g_alpha;              /* 16 = solid; applies to g_rect and g_rrect */
extern int g_floor;              /* icons and text: skip pixels fainter than this */
extern int g_x0, g_x1, g_y0, g_y1; /* the part being drawn, for scenes that fill g_line() themselves */
uint16_t *g_line(int y);         /* row y of the strip being drawn, or 0 */
int g_hit(int y, int h);         /* do rows y..y+h-1 touch the strip being drawn? */
void g_only(int x, int y, int w, int h); /* nothing is drawn outside this box, until the next one or the end of the scene */
void g_clipx(int x0, int x1);    /* reset with g_clipx(0, LCD_W) */
extern int g_left, g_right;      /* what it is now, within g_x0 and g_x1 */
void g_fade(int left, int right, int n); /* icons and text fade out over n pixels at these edges; g_clipx resets it */
void g_grad(uint16_t top, uint16_t bottom); /* full-screen vertical gradient */
void g_rect(int x, int y, int w, int h, uint16_t c);
void g_rrect(int x, int y, int w, int h, int r, uint16_t c);
int g_corner(int r, int dx, int dy); /* how much there is of a pixel at a round corner, 0 to 16: so far from the two sides */
void g_icon(const struct icon *i, int x, int y, uint16_t c);
void g_sign(const struct icon *i, int x, int y, uint16_t c); /* a large one, with light from above */
void g_large(const struct icon *i, int x, int y, int size, uint16_t c); /* the same, so many pixels wide and high. With g_floor, that is in the light, all of one colour */
#define GLOW 6
/* What is chosen lies in light: a box with round corners, brighter above. shine: only what falls on its surroundings, GLOW pixels wide */
void g_lit(int x, int y, int w, int h, int r, uint16_t c, int shine);
int  g_shape(const uint8_t *rows, int wide, int x, int y, int bold, uint16_t c); /* 16 rows of 8 pixels, or (wide) 14 of 16; softened */

/* glyphs.c: text in every script */
int  g_text(const struct font *f, int x, int y, const char *utf8, uint16_t c); /* returns end x */
int  g_width(const struct font *f, const char *utf8);
int  g_part(const struct font *f, const char *s, const char *end); /* the width of a part */
int  g_leftward(const char *utf8);    /* Hebrew, Arabic: is it written from right to left? */
uint32_t g_next(const char **utf8);   /* the next character, 0 at the end */
uint32_t g_plain(uint32_t c);         /* for the order of names: its capital without accents */
uint16_t g_mix(uint16_t a, uint16_t b, int k); /* k/16 of b over a */
static inline float g_root(float x)
{
#ifdef SIM
	return __builtin_sqrtf(x);
#else
	__asm__("vsqrt.f32 %0, %0" : "+t"(x));
	return x;
#endif
}
#endif
