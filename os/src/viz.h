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
#endif
