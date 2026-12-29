/* Recorder app, driven by recorder.c. Entry points are called from main.c's key loop. */
#ifndef A02_RECAPP_H
#define A02_RECAPP_H
#include "ff.h"

#define REC_DIR "/REC"

void recapp_open(int song);  /* enter the recorder; song = 1: it interrupted a song */
void recapp_pump(void);      /* periodic work, every main-loop iteration */
int  recapp_key(int k);      /* 1 = handled, stay in the app; 0 = leave to Home */
void recapp_redraw(void);    /* repaint the current screen (after the POWER menu is canceled) */

/* from main.c */
extern FATFS card_fs;
void recapp_background(void);  /* work that goes on while a recording plays */
int  recapp_volume(int step);  /* returns the new volume */

#endif
