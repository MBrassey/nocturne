/* For what draws texts without the rest of the system: they stay in English (lang.h), and nobody looks after their width. */
#include <stdio.h>
#include <string.h>
#include "../src/ui.h"

const char *tr(const char *s) { return s; }
char *tr_put(char *to, const char *text, const char *with)
{
	char b[200];
	snprintf(b, sizeof(b), "%.*s%s%s", (int)strcspn(text, "_"), text, with, strchr(text, '_') + 1);
	return strcpy(to, b) + strlen(b);
}
char *tr_num(char *to, const char *text, uint32_t n)
{
	char b[12];
	snprintf(b, sizeof(b), "%u", n);
	return tr_put(to, text, b);
}
void sim_box(uint32_t c) { (void)c; }
void sim_made(const char *s, int from) { (void)s, (void)from; }
void sim_fit(const struct font *f, const char *s, int w, int moving) { (void)f, (void)s, (void)w, (void)moving; }
void sim_here(const struct font *f, const char *s, int w) { (void)f, (void)s, (void)w; }
void sim_both(const struct font *f, const char *a, const char *b, int w) { (void)f, (void)a, (void)b, (void)w; }
void sim_line(const char *s, int fits) { (void)s, (void)fits; }
void sim_lines(const char *s, int n) { (void)s, (void)n; }
