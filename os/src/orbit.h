#ifndef A02_ORBIT_H
#define A02_ORBIT_H

/* What turns in short lists. Only behind figures() in shell/choices.c */

/* A star round the sign of the headphones, one round in 2.7 s. y: the middle of the sign */
void orbit_draw(int y);

/* Instead of the sign of a row of System. y: its middle; spin: how far it has turned, a turn is 65536 */
enum { ART_GLOBE, ART_PLAYER, ART_OTHERS };
void row_art(int which, int y, int size, int spin);

/* Does a new version wait? Then it has a point of light at (x, y); y = 0: nowhere */
int new_there(int x, int y);

#endif
