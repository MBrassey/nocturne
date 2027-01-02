/* Pages of tiles, two in a row: folders with their covers, the programs in More, and what Settings opens with. */
#include "shell.h"

int grid_on(void) { return screen == S_MUSIC && grid == AS_TILES; }
int alone(void) { return grid_on() && ntiles == 1; } /* the only folder: it has the whole display, or leaves a little for the bar */
int menu_on(void) { return screen == S_MORE || (screen == S_SETTINGS && !group); }
int tiled(void) { return grid_on() || menu_on(); }
int in_twos(void) { return menu_on() || (grid_on() && ntiles > 2); } /* two in a row */

/* nothing is there: beside the bar in Music, and beside the first tile in More, which are as wide as the display */
int gap(int i) { return grid_on() ? ent_kind(i) == K_GAP : screen == S_MORE && i == 1; }

int in_sight(void) { return grid_on() ? CSLOTS : screen == S_HOME ? NHOME : ROWS - (screen == S_SONG); } /* so many entries at a time */
int disc(void) { return alone() && !cover_there(0); } /* so is the only folder, until it has a cover */

/* where entry i of the screen is: rows, or two tiles in each row; but two folders are one below the other */
struct box entry(int i)
{
	static const struct box first[] = { { 14, 19, 100, 100 }, { 3, 20, 122, 67 }, { 3, 20, 60, 68 }, { 3, 20, 60, 44 }, { 3, SONG_Y, 122, 20 },
		{ 3, ROW_Y0, 122, 21 } };
	int at = i - top + (screen == S_ASK) * (ROWS - 2), menu = menu_on(), two = in_twos(), tile = grid_on(); /* the answers are the last rows */
	if (tile && i >= ntiles) { /* the bar is a row of a list: the last one, or behind so many tiles the one that is nearest */
		at = two ? at / 2 * 3 : ROWS - 1;
		tile = two = 0;
	}
	struct box b = first[tile ? ntiles < 3 ? ntiles - 1 : 2 : menu ? 3 : screen == S_SONG ? 4 : 5];
	if (screen == S_HOME)
		return tiles[i].at;
	if (tile && ntiles == 2 && nent > 2)
		b.h = 56;
	b.x = (uint8_t)(b.x + (at & two) * 62);
	b.y = (uint8_t)(b.y + (at >> two) * (b.h + 2));
	int last = screen == S_MORE ? APPS : (menu ? GROUPS : ntiles) - 1;
	if (two && !(i & 1) && (i == last || (screen == S_MORE && !i))) /* the last of an odd number has its row for itself, and the first one of More */
		b.w = 122;
	return b;
}

/* What entry i looks like: its picture, or, until there is one, a large sign: that of a folder has a small one in it. card: with the
 * sign of the card, which stands on the edge of the folder */
MORE void picture(int i, int x, int y, int size, const struct icon *icon, const struct icon *in_it, int s, int card)
{
	int n = size == COVER ? 60 : 46, there = cover_there(i);
	uint16_t c = s ? ui_ink : T->accent;
	if (!g_hit(y, size))
		return;
	if (there) {
		cover_draw(i, x, y);
		x += size - 15;
		y += 4;
	} else {
		x += (size - n) / 2;
		y += (size - n) / 2;
		g_floor = s ? 5 : 0; /* its glow would look like dirt in the light */
		g_large(icon, x, y, n, c);
		if (in_it)
			g_large(in_it, x + n / 4, y + n * 5 / 16, n / 2, c);
		g_floor = 0;
		x += n - 15;
		y += n / 4 - 10;
	}
	if (card) {
		if (there)
			g_rrect(x - 2, y - 2, 15, 15, 5, s && GLASS > 99 ? T->sel : T->bg);
		g_icon(&s_card, x, y, c);
	}
}

/* More and Settings. An entry with a value (the clock) shows it instead of its name, or, if it is wide, as well. */
static MORE void menu_tile(int i, struct box b, int s)
{
	char buf[NAME];
	struct item it;
	list_item(i, &it, buf);
	int both = *it.meta && b.w > 60, mid = b.x + (both ? 91 : b.w / 2);
	const char *name = *it.meta && !both ? it.meta : it.label;
	uint16_t c = s ? ui_ink : T->text;
	sign_at(it.icon, (both ? b.x + 30 : mid) - it.icon->w / 2, b.y + (both ? 22 : 16) - it.icon->h / 2, s);
	if (both)
		g_text(&f_bold, mid - g_width(&f_bold, it.meta) / 2, b.y + 7, it.meta, c);
	FIT(&f_body, name, both ? 58 : b.w - 2);
	g_text(&f_body, mid - g_width(&f_body, name) / 2, b.y + 28, name, both && !s ? T->dim : c);
}

MORE void scene_tiles(void)
{
	int n = list_count();
	ui_status(screen == S_MORE ? "More" : "Settings", T->dim);
	entries(menu_tile, T->sel);
	scroll_bar(top / 2, in_sight() / 2, (n + 1) / 2);
}

/* As much of a name as one line beside a picture has room for: up to a space or a hyphen, or, if a word is longer than that, until it is full.
 * Returns how many bytes that is; `line` gets them without the space at the end */
static int one_line(char *line, const char *name)
{
	int n = 0, cut = 0, full = 0;
	while (n < 64 && name[n]) {
		const char *next = name + n;
		g_next(&next);
		n = (int)(next - name);
		memcpy(line, name, (size_t)n);
		line[n] = 0;
		if (line[n - 1] != ' ' && g_width(&f_body, line) > BESIDE_W)
			break;
		full = n;
		if (strchr(" -_", line[n - 1]))
			cut = n;
	}
	n = cut ? cut : full;
	line[n - (line[n - 1] == ' ')] = 0;
	return n;
}

/* A name beside its picture, in as many lines as there is room for in its tile, up to four. If one is left, it tells how much is in the
 * folder. Returns where the last line of the name is if even that is too long, and then it can run; or 0 */
static MORE int name_beside(int e, struct box b, int s)
{
	char line[3][72];
	const char *name = tr(ent_name(e)), *row[4];
	int n = 0, most = b.h / 16 - 1, all, runs = 0, y;
	for (; n < most && g_width(&f_body, name) > BESIDE_W; n++) {
		name += one_line(line[n], name);
		row[n] = line[n];
	}
	row[n] = name;
	all = n + 1;
	if (n < most && has_cover(e))
		row[all++] = covers_line[e % CSLOTS];
	y = b.y + b.h / 2 - 8 * all;
	for (int i = 0; i < all; i++, y += 16)
		if (ui_text(&f_body, b.x + BESIDE, y, BESIDE_W, row[i], s ? ui_ink : i > n ? T->dim : T->text, i == n && e == sel) && i == n)
			runs = y;
	return runs;
}

static MORE void grid_tile(int i, struct box b, int s)
{
	int one = alone(), wide = !one && b.w > 60, kind = ent_kind(i), runs;
	uint16_t c = s ? ui_ink : T->text;
	const char *name = ent_name(i);
	if (i >= ntiles) { /* the bar */
		list_row(i, b, s);
		return;
	}
	picture(i, b.x + (one ? 2 : 6), b.y + (one ? 2 : wide ? (b.h - COVER / 2) / 2 : 4), one ? COVER : COVER / 2, kind == K_LOOSE ? sign[browse] : &i_folder,
		kind == K_LOOSE ? 0 : small_sign(i), s,
		stores == (1 << STORES) - 1 && kind < K_LOOSE && store_of(ent_dir(i)) == CARD); /* which of the two it is on */
	if (wide) {
		runs = name_beside(i, b, s);
	} else {
		const struct font *f = one ? &f_bold : &f_body;
		int w = g_width(f, name), room = one ? 118 : 60 - 6 * s, y = b.y + (one ? 100 : 52); /* the light has round corners */
		if (kind >= K_LOOSE) {
			FIT(f, name, room);
		}
		w = w < room ? w : room;
		runs = ui_text(f, b.x + b.w / 2 - w / 2, y, room, name, one ? T->text : c, i == sel) ? y : 0;
		if (one && nent == 1)
			ui_center(139, &f_body, covers_line[0], T->dim);
	}
	if (i == sel)
		ui_runs = runs;
}

void scene_grid(void)
{
	ui_names(folder_name(), T->dim);
	if (ntiles > 2 && nent > ntiles && top + 2 == nent - 1) /* there is room beneath the bar */
		g_sign(&i_find, (LCD_W - i_find.w) / 2, 135 - i_find.h / 2, T->accent);
	entries(grid_tile, T->sel);
	scroll_bar(top / 2, CSLOTS / 2, (nent + 1) / 2);
}
