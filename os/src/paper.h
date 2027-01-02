/* A page of a book as a thing of paper: the fold of the open book, and the leaf that is turned. Only books.c includes this. */

/* A shadow of k / 256 of the dark lies on a column of the display */
static void shade(int x, int k)
{
	if (x < g_x0 || x >= g_x1)
		return;
	for (int y = g_y0; y < g_y1; y++) {
		uint16_t *p = g_line(y) + x;
		*p = g_fine(*p, g_mix(*p, 0, 8), k, x, y);
	}
}

/* A page with an odd number lies on the right, and has the fold on its left. It ends before the text begins */
#define FOLD 6
static void scene_fold(void)
{
	for (int i = 0; i < FOLD; i++)
		shade(b.odd ? i : LCD_W - 1 - i, (FOLD - i) * (FOLD - i) * 9 / 4);
}

#define LEAF 14    /* so much is to be seen of the back of a leaf that is being turned, */
#define SHADOW 12  /* so far its shadow falls on the page below it, */
#define TURNS 170u /* and so many ms it takes */

static void scene(void);

/* The page below, as far as the leaf has gone; then the leaf, which is bent; what it has not reached yet is still on the display */
static void scene_leaf(void)
{
	static const uint8_t bent[LEAF] = { 120, 60, 22, 6, 0, 0, 4, 12, 24, 38, 56, 78, 104, 136 };
	g_rect(0, 0, LCD_W, LCD_H, T->bg);
	scene();
	for (int i = 0; i < LEAF + SHADOW; i++) {
		int x = b.leaf > 0 ? b.leaf_x + i : LCD_W - 1 - b.leaf_x - i, far = LEAF + SHADOW - i;
		if (i < LEAF)
			g_rect(x, 0, 1, LCD_H, T->bg);
		shade(x, i < LEAF ? bent[i] : far * far * 200 / (SHADOW * SHADOW));
	}
}

/* One step further. Only what is new since the last one goes to the display, so it is quick, and whoever presses a button meanwhile need not wait.
 * What the system tells for a moment lies over the page, and it alone can draw that: then there is no leaf, and the new page is there at once */
static void leaf_turns(uint32_t now)
{
	if (ui_told()) {
		b.leaf = 0;
		app_draw(0, LCD_H);
		return;
	}
	float way = now - b.leaf_t + 14 < TURNS ? (float)(now - b.leaf_t + 14) / TURNS : 1;
	int all = LCD_W + LEAF + SHADOW, x = LCD_W - (int)((float)all * way * (1 + way - way * way)), w = b.leaf_x - x + LEAF + SHADOW;
	b.leaf_x = x;
	gfx_box(scene_leaf, b.leaf > 0 ? x : LCD_W - x - w, 0, w, LCD_H);
	if (way == 1) {
		b.leaf = 0;
		app_draw(0, HDR_H); /* there may be a sign of the system, too */
	}
}
#ifdef SIM
int sim_leaf(void) { return b.leaf; }
#endif
