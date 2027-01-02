/* What is said of a storage, in the same words in Settings, Storage and on the page This player: how large it is, how much of it is free, or why it is not
 * there. Whoever includes this has these texts in its own list (tools/mklang.py). FREE_AT: where the function for what is free lies, if not with the rest */
#ifndef A02_STORESAY_H
#define A02_STORESAY_H
#include <string.h>
#include "app.h"
#include "lang.h"
#include "library.h"
#include "nand.h"
#include "ui.h"
#ifndef FREE_AT
#define FREE_AT
#endif

/* its size, or why it is not there */
static void store_word(int store, char *buf)
{
	if (HAS(store)) { /* "0.2 GB", not "0 GB"; and for "1500 GB" there is no room */
		uint32_t mb = disk_mb(store), large = mb >= 999500, tenths = ((large ? mb / 1000 : mb) + 50) / 100;
		char b[] = { (char)('0' + tenths / 10), '.', (char)('0' + tenths % 10), 0 };
		if (large ? tenths % 10 : tenths < 10)
			tr_put(buf, large ? "_ TB" : "_ GB", b);
		else
			tr_num(buf, large ? "_ TB" : "_ GB", large ? tenths / 10 : (mb + 500) / 1000);
	} else if (store == OWN && nand_state) { /* which check refused it (nand.c) */
		tr_num(buf, "Error _", (uint32_t)nand_state);
	} else {
		strcpy(buf, tr(store == CARD && card_bad ? "Error" : "None"));
	}
}

/* "42 of 67 GB free", with so many MB free of a storage that is there; 0 = that says nothing: it is not known, or the storage is small */
FREE_AT static int store_free(int store, int room, char *b)
{
	if (room < 0 || disk_mb(store) < 1000) /* "0.1 of 0.5 GB" would say nothing */
		return 0;
	char left[] = "0.0", all[TR_ROOM];
	if (disk_mb(store) >= 999500) /* in the same unit as its size */
		room /= 1000;
	int tenths = (room + 50) / 100;
	if (tenths < 100 && tenths % 10) {
		left[0] = (char)('0' + tenths / 10);
		left[2] = (char)('0' + tenths % 10);
	} else {
		num_str(left, (uint32_t)(room + 500) / 1000);
	}
	store_word(store, all);
	tr_put(b, "_ of _ free", left);
	tr_put(b, b, all);
	return 1;
}
#endif
