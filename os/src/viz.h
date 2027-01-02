/* The visualizer of the playing screen: rays around the eclipse follow the 24 measured pitches, the
 * line through it is the sound wave itself, the orbit shows the position in the song. */
#ifndef VIZ_H
#define VIZ_H
#include <stdint.h>
#define VIZ_TOP 16 /* rows VIZ_TOP..VIZ_END-1 change with the music: where the planet comes on its orbit, into the title line, too */
#define VIZ_END 130
void viz_wave(const int16_t *stereo, int frames);       /* newest sound; 0 = silence */
void viz_frame(const int *bar, int progress, int calm); /* bar[NBANDS] 0..255, progress 0..256; before each picture */
void viz_row(int y, uint16_t *p);                       /* adds its light to one row of the picture */
extern float viz_prog;                                  /* how much of the song has been played: 1 is all */
enum { LOUD_END = 92 };                                 /* the scale of the volume is above this row */

/* Its second look (coverviz.c) is in memory only while cover_part is A_VIZ (covers.h). */
struct viz_part {
	uint32_t magic;
	int (*work)(int top);                                           /* it is there now */
	int (*hear)(uint8_t *lv, const int16_t *s, int n); /* in place of player_levels(): n samples of the song, or the radio */
	void (*row)(int y, uint16_t *p);                                /* in place of viz_row() */
};
#ifdef SIM
extern const struct viz_part cover_viz;
#define VIZ_PART (&cover_viz)
#else
extern uint8_t art_wall[]; /* link.ld */
#define VIZ_PART ((const struct viz_part *)(const void *)art_wall)
#endif
#endif
