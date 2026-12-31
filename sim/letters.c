/* Which letters the text code (../os/src/glyphs.c) draws, and where: for text_test.py. For each line "FONT LEFT RIGHT HEX" (0 body,
 * 1 bold; what is to be seen; the bytes of the text) it writes "WIDTH X:W:PICTURE:UP ... END": each letter in the order it is drawn, and
 * behind it its marks, with 0 for W; UP is how much higher than usual; a box is FFFD. SYSTEM=image: with the font file, FAIL=N: every Nth time it cannot be read. With
 * FONT = 2 it writes the characters it reads instead. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../os/src/gfx.h"
#include "../os/src/ui.h"
int g_left;
static int right, letter_next;
/* asked for once before each letter; what is drawn after its picture are marks */
static int right_edge(void) { letter_next = 1; return right; }
#define g_right right_edge()
/* called by picture(), which knows the letter as c, its place as x, and how much higher it stands as up */
static void note(int x, int w, uint32_t c, int up)
{
	printf(" %d:%d:%x:%d", x, letter_next ? w : 0, c, up);
	letter_next = 0;
}
static int drawn(const uint8_t *rows, int two, int x, int w, uint32_t c, int up)
{
	static const uint8_t box[] = { 0, 0x7e, 0x42, 0x42, 0x42, 0x42, 0x42, 0x42, 0x42, 0x7e, 0 };
	int n = 0;
	note(x, w, two || memcmp(rows + 3, box, sizeof(box)) ? c : 0xfffd, up);
	while (n < 16 - 2 * two && !(rows[n << two] | rows[(n << two) + two]))
		n++;
	return n;
}
#define g_shape(rows, two, px, py, bold_, color_) drawn(rows, two, x - (is_square(c) ? (SQUARE - s->w) / 2 : 0), wide(c), c, up)
#define g_icon(i, px, py, color_) note(x, wide(c), c, up)
#define ui_button(px, py, sign, word) (note(x, wide(c), c, up), 0)
#include "../os/src/glyphs.c"
#undef g_shape
#undef g_icon
#undef ui_button

int g_hit(int y, int h) { return y < 160 && y + h > 0; }
void player_fill(void) { }
int nand_system(uint32_t sector, uint32_t count, void *buf)
{
	static FILE *in;
	static int n, every;
	if (!in && (!getenv("SYSTEM") || !(in = fopen(getenv("SYSTEM"), "rb"))))
		return -1;
	if (!every)
		every = getenv("FAIL") ? atoi(getenv("FAIL")) : 1 << 30;
	return ++n % every == 0 || fseek(in, sector * 512L, SEEK_SET) || fread(buf, 512, count, in) != count;
}

int main(void)
{
	static char line[1 << 20];
	int bold, at;
	while (fgets(line, sizeof(line), stdin) && sscanf(line, "%d %d %d %n", &bold, &g_left, &right, &at) == 3) {
		const struct font *in = bold ? &f_bold : &f_body;
		size_t n = 0;
		while (sscanf(line + at + 2 * n, "%2hhx", (unsigned char *)&line[n]) == 1)
			n++;
		char *s = malloc(n + 1); /* its end is watched */
		memcpy(s, line, n);
		s[n] = 0;
		if (bold == 2) {
			const char *t = s;
			for (uint32_t c; (c = g_next(&t)); )
				printf(" %x", c);
		} else {
			printf("%d", g_width(in, s));
			printf(" %d", g_text(in, 0, 50, s, 0));
		}
		putchar('\n');
		free(s);
	}
	return 0;
}
