/* The Recorder is two programs (app.h). memos.c is its list: what has been recorded, and a row for a new one. That opens recapp.c, which
 * records with recorder.c, and opens the list again. Its entry points are called by the shell, in its loop. */
#ifndef A02_RECAPP_H
#define A02_RECAPP_H
#include "ff.h"
#include "ui.h"

void recapp_open(void);      /* records at once: nothing else is heard any more */
void recapp_pump(void);      /* periodic work, every main-loop iteration */
int  recapp_key(int k);      /* 1 = handled; 0 = it has ended */
void recapp_redraw(void);    /* repaint the current screen (after the POWER menu is canceled) */
int  recapp_busy(void);      /* it records: no time to switch off */
void recapp_title(void);     /* its title line only */

#define PAGE_SAVED 0x53      /* app_page, from recapp.c to memos.c: there is a new one. Files, the only other one that looks at it, has no such page */

/* from the shell */
int  recording(void);        /* the recorder is in memory (app.h), and at work */
void recapp_message(void);   /* a short message over the title, if there is one */
void recapp_light(void);     /* there is something to see */

#endif
