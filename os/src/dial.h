/* The radio's own picture: dial.c */
#ifndef A02_DIAL_H
#define A02_DIAL_H
#include <stdint.h>
void dial_scene(int quiet);    /* all of it but the words. quiet: some are at the lower edge */
#define DIAL_Y 89
void dial_tick(uint32_t now, int other); /* from that row on: it moves with the sound, and runs to another station. other: all above it is drawn next */
#endif
