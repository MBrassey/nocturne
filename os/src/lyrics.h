/* Lyrics: the file `Song name.lrc` beside a song. */
#ifndef A02_LYRICS_H
#define A02_LYRICS_H

extern int lyrics;                  /* the song has some */
extern int lyrics_off;              /* nobody wants to see them */
void lyrics_open(const char *song); /* for the song at this path, which is about to begin or plays already */
extern char (*const lyrics_lent)[260]; /* room for two names, between the end of a song and that */
int lyrics_tick(void);              /* often, while it plays: 1 = lyrics_now() may have changed */
const char *lyrics_now(void);       /* what is sung; 0 = nothing */
int lyrics_moved(int most);         /* a line that is so many pixels too long has moved so far */

#endif
