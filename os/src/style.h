/* The player's pictures, and what a folder Style changes, on the card or on the player's own storage: wallpaper, colours, name. */
#ifndef A02_STYLE_H
#define A02_STYLE_H
#include <stdint.h>
#include "ff.h"

extern char os_name[16];
/* The listener's own wallpaper. Photos makes one under another name (photo_light.h), and one from a computer is kept meanwhile */
#define WALL_FILE "1:/Style/wallpaper.bmp"
#define WALL_NEW "1:/Style/wallpaper.new"
#define WALL_BEFORE "1:/Style/wallpaper before.bmp"
extern const char os_version[]; /* shell/main.c. It has to be in a02os.bin: there tools/pack.sh and tools/image.py, of any version, look for it */
void style_init(void);          /* the colours to begin with, and the built-in pictures: before anything plays, for the startup one */
void style_art(void);           /* checks the wallpaper once more: its memory is used for programs, too (app.c) */
void style_load(void);          /* whenever a storage comes or goes */
int  style_own_wall(void);      /* looks for the listener's own wallpaper again: it is another one now, or gone. 1 = there is one */
/* What Photos has made as WALL_NEW becomes the wallpaper, if all of it is there: 1 = it is. Each start does that, too, as the power may have gone before.
 * Or that photo is not to be it any more, and the one from before is back. Only after settings_code() (settings.h), as style_load() */
int  style_take_wall(int store);
void style_drop_wall(int store);
enum { PLAIN, WALL, CALM };     /* a gradient, the built-in picture, or that with less light: words lie on it */
void style_backdrop(int home, int ground); /* what lies behind a screen; home: the listener's own picture, if there is one */
void style_waves(void);       /* over a plain ground, for the lists of programs: these have the memory of the artwork */
#define WAVES_Y 84            /* above that there is nothing of them */
/* A whole picture in memory, for light that moves in it while it stands still. It lies where songs are taken apart, so only while nothing plays
 * or is recorded. All three are there only right after player_light() */
#define HELD_MORE 4352 /* bytes of codec_more that it takes */
void hold_picture(void (*scene)(void));
uint16_t *held_row(int y); /* a row of it */
uint16_t brighter(uint32_t c, uint32_t light); /* that color with so much more light on it, 0 to 64: bright ones get more of it than dark ones, black stays
                                                * black, and only what is bright becomes white */
int style_wall(void);           /* 1 = Home shows a picture */
#define BOOT_COLOURS 215        /* so many the startup picture has in each theme (tools/mkart.py) */
#define BOOT_NEAR 3             /* those of the first themes lie with it, the others with the light */
extern int have_boot_art, have_wall; /* the startup picture is there; the listener's own wallpaper is in use */
void boot_strip(void);          /* the startup picture */
extern const uint16_t (*boot_more)[BOOT_COLOURS]; /* AT_START: the colours of the other themes, once the light has brought them. 0 = those of the first one instead */

/* 24-bit BMP files without compression, stored bottom row first */
extern uint32_t bmp_off;        /* where the picture begins in the file opened last */
int bmp_open(FIL *f, const char *path, int w, int h);
int bmp_strip(FIL *f);          /* the lines being drawn; 0 = it could not be read */
int style_picture(FIL *f, const char *path);

#endif
