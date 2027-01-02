/* Title and artist */
#include <string.h>
#include "codec.h"
#include "bits.h"
#include "player.h"

#pragma GCC diagnostic ignored "-Wmultichar"

int put_utf8(char *d, int n, int cap, uint32_t c)
{
	int more = c < 0x80 ? 0 : c < 0x800 ? 1 : c < 0x10000 ? 2 : 3; /* bytes after the first */
	if (c < 0x20)
		c = ' ';
	if (n + more + 1 >= cap)
		return n;
	d[n++] = (char)(more ? 0xff00 >> (more + 1) | c >> (6 * more) : c);
	while (more--)
		d[n++] = (char)(0x80 | (c >> (6 * more) & 63));
	return n;
}

/* What cannot be UTF-8 is Latin-1: many programs write that all the same. */
void tag_text(char *dst, int cap, const uint8_t *p, uint32_t len)
{
	int n = 0;
	for (uint32_t i = 0; i < len && p[i];) {
		int k = p[i] >= 0xf0 ? 4 : p[i] >= 0xe0 ? 3 : p[i] >= 0xc0 ? 2 : 1;
		if (p[i] >= 0x80 && (k == 1 || (i + 1 < len && p[i + 1] >> 6 != 2))) {
			n = put_utf8(dst, n, cap, p[i++]);
			continue;
		}
		if (n + k >= cap || i + (uint32_t)k > len)
			break; /* never cut a character in half */
		while (k--)
			dst[n++] = (char)p[i++];
	}
	dst[n] = 0;
}

/* how: as ID3 counts them. Latin-1, UTF-16 (low byte first, unless its first character says otherwise), the same with the high byte
 * first, UTF-8 */
void text_of(char *dst, int cap, int how, const uint8_t *p, uint32_t len)
{
	int n = 0;
	if (how == 1 || how == 2) {
		int be = how == 2;
		if (len >= 2 && ((p[0] == 0xff && p[1] == 0xfe) || (p[0] == 0xfe && p[1] == 0xff))) {
			be = p[0] == 0xfe;
			p += 2;
			len -= 2;
		}
		for (uint32_t i = 0, first = 0; i + 1 < len; i += 2) {
			uint32_t c = be ? (uint32_t)p[i] << 8 | p[i + 1] : (uint32_t)p[i + 1] << 8 | p[i];
			if (!c)
				break;
			if (c >> 10 == 0xd800 >> 10) { /* half a character */
				first = c;
				continue;
			}
			if (c >> 10 == 0xdc00 >> 10)
				c = 0x10000 + ((first & 0x3ff) << 10 | (c & 0x3ff));
			n = put_utf8(dst, n, cap, c);
		}
	} else if (how == 3) {
		tag_text(dst, cap, p, len);
		return;
	} else if (how) { /* packed or in cipher: better no name than that */
		return;
	} else {
		for (uint32_t i = 0; i < len && p[i]; i++)
			n = put_utf8(dst, n, cap, p[i]);
	}
	dst[n] = 0;
}

uint8_t *excerpt_at(struct excerpt *f, uint32_t o, uint32_t n)
{
	UINT br;
	if (o >= f->size || n > f->size - o)
		return 0;
	if (o < f->from || o + n > f->from + f->have) {
		f->from = o & ~1023u; /* whole sectors come in one piece */
		f->have = 0;
		player_fill();
		if (--f->reads < 0 || f_lseek(f->file, f->from) != FR_OK || f_read(f->file, f->in, f->room, &br) != FR_OK)
			return 0;
		f->have = br;
		if (o + n > f->from + br)
			return 0;
	}
	return f->in + (o - f->from);
}

static uint32_t size7(const uint8_t *p) { return (uint32_t)(p[0] & 0x7f) << 21 | (p[1] & 0x7f) << 14 | (p[2] & 0x7f) << 7 | (p[3] & 0x7f); }

/* Some programs put a zero behind each 0xff, so that very old players do not take it for sound. Takes them out again. */
static uint32_t squeeze(uint8_t *p, uint32_t n)
{
	uint32_t k = 0;
	for (uint32_t i = 0; i < n; i++)
		if (!i || p[i] || p[i - 1] != 0xff)
			p[k++] = p[i];
	return k;
}

#define LONGEST 256 /* bytes of a text that are looked at */

uint32_t id3_tag(struct excerpt *f, uint32_t o, void (*text)(const uint8_t *id, uint32_t letters, const uint8_t *p, uint32_t n))
{
	uint8_t *p = excerpt_at(f, o, 10), id[4];
	if (!p || memcmp(p, "ID3", 3))
		return o;
	uint32_t all = f->size, v = p[3], flags = p[5], head = v == 2 ? 6 : 10, at = o + 10, n;
	o = at + size7(p + 6);
	f->size = v < 2 || v > 4 ? 0 : o < all ? o : all;
	if (flags & 0x80 && v < 4 && (p = excerpt_at(f, at, 1))) {
		n = f->from + f->have - at;
		f->have -= n - squeeze(p, n);
		if (f->size > f->from + f->have) /* that is all: where it goes on in the file is not known any more */
			f->size = f->from + f->have;
	}
	if (flags & 0x40 && v > 2 && (p = excerpt_at(f, at, 4))) /* more about the tag itself */
		at += v == 4 ? size7(p) : be32(p) + 4;
	while ((p = excerpt_at(f, at, head)) && *p) {
		uint32_t plain = v == 2 ? be32(p + 2) & 0xffffff : be32(p + 4), len = v == 4 ? size7(p + 4) : plain, bits = v == 4 ? p[9] : 0;
		memcpy(id, p, 4);
		at += head;
		if (plain != len && (plain & 0x80808080 || ((p = excerpt_at(f, at + len, 1)) && *p && (*p < 'A' || *p > 'Z'))))
			len = plain; /* a well-known mistake */
		if (len > f->size - at)
			break;
		n = len < LONGEST ? len : LONGEST;
		if (*id == 'T' && n && (p = excerpt_at(f, at, n))) {
			if (bits & 2)
				n = squeeze(p, n);
			if (bits & 1 && n > 4) { /* begins with its length */
				p += 4;
				n -= 4;
			}
			text(id, v == 2 ? 3 : 4, p, n);
		}
		at += len;
	}
	f->size = all;
	if (flags & 0x80)
		f->have = 0;
	if (flags & 0x10)
		o += 10;
	return o;
}

static void song_text(const uint8_t *id, uint32_t letters, const uint8_t *p, uint32_t n)
{
	uint32_t is = be32(id) >> (letters == 3 ? 8 : 0);
	if (is == 'TT2' || is == 'TIT2')
		text_of(player_title, sizeof(player_title), *p, p + 1, n - 1);
	else if (is == 'TP1' || is == 'TPE1')
		text_of(player_artist, sizeof(player_artist), *p, p + 1, n - 1);
}

void tag_id3(void)
{
	struct excerpt f = { .file = &song_file, .in = song_in, .room = INBUF, .size = (uint32_t)f_size(&song_file), .reads = 100 };
	uint32_t o = 0, end;
	while ((end = id3_tag(&f, o, song_text)) != o)
		o = end;
	f_lseek(&song_file, o);
}
