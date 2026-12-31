/* The player's pictures, and what a folder Style changes, on the card or on the player's own storage: wallpaper, colours, name. */
#ifndef A02_STYLE_H
#define A02_STYLE_H
#include <stdint.h>
#include "ff.h"

extern char os_name[16];
void style_init(void);          /* the colours to begin with, and the built-in pictures: before anything plays, for the startup one */
void style_art(void);           /* checks the wallpaper once more: its memory is used for programs, too (app.c) */
void style_load(void);          /* whenever a storage comes or goes */
enum { PLAIN, WALL, CALM };     /* a gradient, the built-in picture, or that with less light: words lie on it */
void style_backdrop(int home, int ground); /* what lies behind a screen; home: the listener's own picture, if there is one */
int style_wall(void);           /* 1 = Home shows a picture */
#define BOOT_COLOURS 222        /* so many the startup picture has in each theme (tools/mkart.py) */
#define BOOT_NEAR 3             /* those of the first themes lie with it, the others with the code of the start */
extern int have_boot_art, have_wall; /* the startup picture is there; the listener's own wallpaper is in use */
void boot_strip(void);          /* the startup picture */

/* 24-bit BMP files without compression, stored bottom row first */
extern uint32_t bmp_off;        /* where the picture begins in the file opened last */
extern uint8_t bmp_row[];       /* room for a row as wide as the screen */
int bmp_open(FIL *f, const char *path, int w, int h);
int bmp_strip(FIL *f);          /* the lines being drawn; 0 = it could not be read */
int style_picture(FIL *f, const char *path);

#endif
