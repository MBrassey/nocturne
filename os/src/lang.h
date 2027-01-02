/* The texts in other languages. In the code they are English. What is drawn or measured (g_text(), g_width(), ui_text()) appears in
 * the language in use if it is a constant of the system or of the open program: it is known by its address, so a song called "Music"
 * stays what it is. Only what is put together in memory needs the functions here. The translations are in lang/, and
 * tools/mklang.py collects the texts and makes the file of the firmware image. Without it all stays English. */
#ifndef A02_LANG_H
#define A02_LANG_H
#include <stdint.h>
#include "app.h"

#define TEXTS_ROOM 2304 /* bytes for the texts of the system that may be on the screen at any time, with the codes they are written in, and for those of the
                         * menus, of one program or of the power menu, */
#define HELP_ROOM 2816  /* for the sentences of help.c, while they are shown, */
#define NAMES_ROOM 640  /* and for the names of the languages, while one is chosen */
#define TEXT_MOST 160   /* of a translation, with its end */
#define TR_ROOM 80      /* of one with something put in: what tr_put() may need */

const char *tr(const char *s); /* in the language in use; good until the next call. What is no constant stays as it is */
const char *tr_copy(const char *s); /* the same for a copy of one of the constants */
/* The translation of `text`, with another one in place of its first _: the words around it stand where each language wants them.
 * Returns where it ends. For a text with two of them: again, with what came out as the text. */
char *tr_put(char *to, const char *text, const char *with);
char *tr_num(char *to, const char *text, uint32_t n);
#ifdef SIM
void sim_made(const char *s, int from);
#define MADE(s) sim_made(s, -1) /* put together in another way: the simulator looks after its width as well */
#else
#define MADE(s)
#endif

/* A language has a number that never changes (LANGUAGES in tools/image.py), as the settings keep it. English is 0: that is what every
 * player speaks until somebody chooses another one. */
enum { ENGLISH, SPANISH = 4, INDONESIAN = 7, HUNGARIAN = 9, PORTUGUESE = 13, BRAZILIAN = 14, VIETNAMESE = 19, TURKISH = 20, GREEK = 21, HEBREW = 24, ARABIC = 25, THAI = 26, JAPANESE = 27, TAIWANESE = 29, KOREAN = 30 };
/* What people are used to in the largest country that speaks a language: the time with am and pm, and weeks that begin with Sunday. */
#define AM_PM_IN   (1u << ENGLISH | 1u << SPANISH | 1u << GREEK | 1u << ARABIC | 1u << TAIWANESE | 1u << KOREAN)
#define SUNDAYS_IN (1u << ENGLISH | 1u << SPANISH | 1u << INDONESIAN | 1u << PORTUGUESE | 1u << BRAZILIAN | 1u << HEBREW | 1u << ARABIC | 1u << THAI | 1u << JAPANESE | 1u << TAIWANESE | 1u << KOREAN)
void lang_file(void);     /* finds the file, once */
void lang_start(void);    /* once Home is to come, and at least after picture_over() (hw.h): reads the texts, in English nothing, and says anew what is in
                           * memory. Until then their place is left alone, and all is English. A second call does nothing */
void lang_load(void);     /* the one that is set: at once, or English if it cannot be read */
void lang_app(int which); /* and the texts of this program (app.h) with it; -1 = of the menus, as no program is open any more */
void lang_power(int on);  /* 1 = instead of all these those of the power menu, until 0 */
void speak(void);         /* shell/storages.c: lang_load(), and what is in memory already is said anew as well */
/* A block of the file (lang.c) to `to`: how many bytes it has; 0 = there is none, or it can't be read. The first one of English, which has no
 * texts, has the names of the languages: how many there are, and then each of them in its own letters, behind its number. */
uint32_t lang_block(uint32_t language, int which, uint8_t *to, uint32_t room);
/* The sentences of help.c are not there all the time, and neither are their translations: these are a block of their own. This looks a text
 * up in such a block, and then in what is always there; 0 = it stays English. The translation is written to `line`, TEXT_MOST bytes. */
enum { LANG_HELP = PROGRAMS + 3 };
const char *lang_find(const uint8_t *in, const char *s, char *line);

#endif
