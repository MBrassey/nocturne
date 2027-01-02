/* The names of months and days, and dates as each language writes them: for the programs that show some. */
#ifndef A02_NAMES_H
#define A02_NAMES_H
#include <string.h>
#include "alarm.h"
#include "lang.h"
#include "ui.h"

static const char names[] = "January\0February\0March\0April\0May\0June\0July\0August\0September\0October\0November\0December\0"
	"Monday\0Tuesday\0Wednesday\0Thursday\0Friday\0Saturday\0Sunday";
enum { JANUARY, MONDAY = 12 };

/* of words that follow each other */
static const char *word_at(const char *s, int n)
{
	while (n--)
		s += strlen(s) + 1;
	return s;
}

/* The translation of a name may have three parts, "мар|Март|марта": short, alone, and in a date. What is not there is as the one before it;
 * and where there is only one, as in English, short is its beginning. */
enum { SHORT, ALONE, DATED };
static void put_word(char *to, int n, int form)
{
	const char *s = tr(word_at(names, n));
	char *end = to;
	for (int more = form; *s && (*s != '|' || more--); s++)
		if (*s == '|')
			end = to;
		else
			*end++ = *s;
	if (form == SHORT && !*s)
		end = to + 3;
	*end = 0;
}

/* A title has 12 pixels less while the radio is recorded, for the sign of that (ui_status()), and "In 18 h 59 min" no room in most languages: its last
 * word goes then, back to the number in front of it. s ends at `end`, as tr_num() says */
static inline void no_last_word(char *s, char *end)
{
	while (*--end < '0' || *end > '9')
		*end = 0;
	MADE(s);
	(void)s;
}

/* A date the way the language writes it. In `how` stand: W for the day of the week, short, L for all of its name, D for the day, M for the
 * month in a date, S for it short, N for it alone, Y for the year. */
static char *put_date(char *to, const char *how, uint32_t day)
{
	static const char kinds[] = "WSLN|MDY"; /* a day of the week and a month by turns, as the parts in put_word() */
	char order[40], *start = to;
	strcpy(order, tr(how));
	for (const char *p = order, *k; (to[0] = *p); p++, to += strlen(to)) {
		to[1] = 0;
		int i = (k = strchr(kinds, *p)) ? (int)(k - kinds) : 8;
		if (i < 6)
			put_word(to, i & 1 ? JANUARY - 1 + (int)DATE_MONTH(day) : MONDAY + (int)(clock_days(day) % 7), i >> 1);
		else if (i < 8)
			num_str(to, i > 6 ? 2000 + (day >> 16) : DATE_DAY(day));
	}
	MADE(start);
	return start;
}

/* the day of a file, as FAT writes it; "" = it has none */
static inline char *date_text(char *s, uint32_t d)
{
	uint32_t m = d >> 5 & 15;
	*s = 0;
	return m && m <= 12 ? put_date(s, "S D, Y", DATE((d >> 9) - 20, m, d & 31)) : s;
}

/* one letter or two for a column of a calendar; day 0 is Monday */
static inline char *put_initial(char *to, int day)
{
	const char *s = tr("M T W T F S S");
	char *start = to;
	while (day)
		day -= *s++ == ' ';
	while (*s && *s != ' ')
		*to++ = *s++;
	*to = 0;
	MADE(start);
	return start;
}

#endif
