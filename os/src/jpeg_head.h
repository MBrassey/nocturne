/* What a JPEG file says before its data, and where that is. Shared by those who show pictures (photos.c, coverfind.c). They
 * define before, besides what is needed for jpeg.h: get(), which reads the file; failed: that did not work; ORIGIN, where the
 * picture begins in its file; exif_o: how the camera was held (4 = rows become columns, then 1 = right to left, 2 = upside down);
 * RARE and PRINTING: kinds that cannot be shown (j.odd); remembers(): which colours are read with their corrections (jpeg_data.h); and where the code
 * goes: ALSO(HEADS). If it matters when a photo was taken: DATED, date(), which understands "2026:07:12", and day, for what it says. */

ALSO(HEADS) static uint32_t exif_num(const uint8_t *p, int n, int big_end)
{
	uint32_t v = 0;
	for (int i = 0; i < n; i++)
		v = v << 8 | p[big_end ? i : n - 1 - i];
	return v;
}

ALSO(HEADS) static void exif(uint32_t at, uint8_t *b)
{
	int m = b[0] == 'M';
	uint32_t dir = exif_num(b + 4, 4, m);
#ifdef DATED
	uint32_t next = 0, camera = 0;
	for (int d = 0; d < 3; d++, dir = d < 2 ? next : camera) { /* the photo, its small picture, and what the camera noted down */
		if (!dir)
			continue;
#else
	for (int d = 0; d < 2 && dir; d++) {
#endif
		dir += at + 2;
		get(dir - 2, b, 2);
		for (int i = b[m]; i-- && get(dir, b, 12); dir += 12) { /* the lower half of their number: only a damaged file says that there are more */
			int tag = (int)exif_num(b, 2, m), v = (int)exif_num(b + 8, 2, m) - 1;
			if (!d && tag == 0x112 && v < 8)
				exif_o = (uint8_t)(v ^ (v >> 1 & 1));
			if (d == 1 && tag == 0x201)
				thumb = at + exif_num(b + 8, 4, m);
#ifdef DATED
			if (!d && tag == 0x8769)
				camera = exif_num(b + 8, 4, m);
			if (tag == (d ? 0x9003 : 0x132)) {
				uint32_t from = at + exif_num(b + 8, 4, m);
				get(from, b, 10);
				v = date((char *)b);
				day = v ? (uint16_t)v : day;
			}
		}
		if (d)
			continue;
		get(dir, b, 4);
		next = exif_num(b, 4, m);
#else
		}
		get(dir, b, 4);
		dir = exif_num(b, 4, m);
#endif
	}
}

ALSO(HEADS) static int start_of_frame(const uint8_t *b, int how)
{
	j.hmax = j.vmax = 1;
	j.h = (uint16_t)(b[1] << 8 | b[2]);
	j.w = (uint16_t)(b[3] << 8 | b[4]);
	j.progressive = how == 2;
	j.odd = how > 2 || b[0] != 8 ? RARE : b[5] == 4 ? PRINTING : 0;
	if (j.odd || (b[5] != 3 && b[5] != 1) || !j.w || !j.h)
		return -1;
	for (int i = 0; i < b[5]; i++) {
		struct comp *c = &j.comp[i];
		c->id = b[6 + i * 3];
		c->h = b[7 + i * 3] >> 4;
		c->v = b[7 + i * 3] & 15;
		c->tq = (b[8 + i * 3] & 3) % 3;
		if (b[5] == 1)
			c->h = c->v = 1;
		if (!c->h || c->h > 4 || !c->v || c->v > 4)
			return -1;
		j.hmax = c->h > j.hmax ? c->h : j.hmax;
		j.vmax = c->v > j.vmax ? c->v : j.vmax;
	}
	j.ncomp = b[5];
	return 0;
}

ALSO(HEADS) static int start_of_scan(const uint8_t *b)
{
	struct scan *s = &j.scan[j.nscan];
	if (!*b || *b > j.ncomp || j.nscan >= SCANS)
		return -1;
	s->n = *b++;
	for (int i = 0; i < s->n; i++, b += 2) {
		int k = 0;
		while (j.comp[k].id != b[0])
			if (++k >= j.ncomp)
				return -1;
		s->which[i] = (uint8_t)(k | (b[1] >> 4 & 3) << 2 | (b[1] & 3) << 4);
	}
	s->ss = j.progressive ? b[0] : 0;
	s->se = !j.progressive ? 63 : !s->ss ? 0 : b[1] < 64 ? b[1] : 63; /* the averages have scans of their own */
	s->ah = j.progressive ? b[2] >> 4 : 0;
	s->al = j.progressive ? b[2] & 15 : 0;
	s->dri = j.dri;
	s->tables = j.ntable;
	s->data = j.pos;
	j.nscan += (uint8_t)(!s->ss || s->n == 1);
	return 1;
}

/* Looks at the next piece of the file: 1 = it was a scan, 0 = something else, -1 = there is no more. */
ALSO(HEADS) static int segment(void)
{
	uint8_t b[32] = { 0 }; /* the file may end in the midst of it */
	uint32_t at = j.pos + 4;
	if (get(j.pos, b, 32) < 4 || (b[0] == 0xff && b[1] == 0xd9) || j.junk > 999)
		return -1;
	if (b[0] != 0xff || b[1] == 0xff || b[1] < 0xc0 || (b[1] & 0xf8) == 0xd0 || b[1] == 0xd8) {
		j.pos++;
		j.junk++;
		return 0;
	}
	j.pos += 2 + (uint32_t)(b[2] << 8 | b[3]);
	switch (b[1]) {
	case 0xdb:
		while (at < j.pos && get(at, b, 1)) {
			uint16_t *q = j.q[(b[0] & 3) % 3];
			uint8_t *p = (uint8_t *)q;
			int two = b[0] >> 4 != 0;
			get(at + 1, p, 64u << two);
			for (int i = 64; i--;)
				q[i] = (uint16_t)(two ? p[i * 2] << 8 | p[i * 2 + 1] : p[i]);
			at += 1 + (64u << two);
		}
		break;
	case 0xc4:
		while (at < j.pos && get(at, b, 17) == 17 && j.ntable < TABLES) {
			j.table[j.ntable++] = (at + 1) | (uint32_t)((b[0] & 3) | (b[0] >> 2 & 4)) << 29;
			at += 17;
			for (int i = 1; i < 17; i++)
				at += b[i];
		}
		break;
	case 0xdd:
		j.dri = (uint16_t)(b[4] << 8 | b[5]);
		break;
	case 0xe0:
		j.jfif = 1;
		break;
	case 0xe1:
		if (!thumb && le32(b + 4) == TEXT4('E', 'x', 'i', 'f'))
			exif(at + 6, b + 10);
		break;
	case 0xee:
		if (le32(b + 4) == TEXT4('A', 'd', 'o', 'b'))
			j.adobe = (uint8_t)(1 + b[15]);
		break;
	case 0xda:
		return start_of_scan(b + 4);
	default:
		if (!j.nscan && b[1] < 0xd0 && b[1] != 0xc8)
			return start_of_frame(b + 4, b[1] & 15);
	}
	return 0;
}

/* How large its blocks become when it is made so much wider and higher, and from how many pixels of each that is made: as few as there have to be. Up
 * to `one` a single one is enough, as a part of 65536 of a pixel of the new picture; and for colour, which the eye sees less sharply, up to `colour` */
ALSO(HEADS) static void new_size(float by_x, float by_y, uint32_t one, uint32_t colour)
{
	j.single = j.scan[0].n == j.ncomp && !j.progressive;
	j.rgb = j.ncomp == 3 && !j.jfif && (j.adobe ? j.adobe == 1 : j.comp[0].id == 'R');
	j.rows = (uint16_t)((j.h + 8 * j.vmax - 1) / (8 * j.vmax));
	j.high = (uint32_t)(by_y * 524288 * j.vmax) + 1;
	for (struct comp *c = j.comp; c < j.comp + j.ncomp; c++, one = colour) {
		c->wide = (uint16_t)((j.w * c->h + 8 * j.hmax - 1) / (8 * j.hmax));
		c->high = (uint16_t)((j.h * c->v + 8 * j.vmax - 1) / (8 * j.vmax));
		c->sx = (uint32_t)(by_x * 524288 * j.hmax / c->h) + 1;
		c->sy = (uint32_t)(by_y * 524288 * j.vmax / c->v) + 1;
		c->n = c->sx <= one ? 1 : c->sx <= one * 2 ? 2 : c->sx <= one * 4 ? 4 : 8;
	}
}

/* Is all known that matters at this size? Later scans of a progressive file only make it finer. */
__attribute__((unused)) ALSO(HEADS) static int enough(void)
{
	for (int c = 0; c < j.ncomp; c++) {
		int have = -1;
		for (int i = 0; i < j.nscan; i++)
			for (int k = 0; k < j.scan[i].n; k++)
				if ((j.scan[i].which[k] & 3) == c && !j.scan[i].ah && j.scan[i].ss <= have + 1 && j.scan[i].se > have)
					have = j.scan[i].se;
		if (have < highest(j.comp[c].n))
			return 0;
	}
	return 1;
}

/* Every scan begins at its beginning. One with numbers that do not matter at this size is left out, and so is one with corrections of numbers that
 * nobody remembers */
ALSO(HEADS) static void scans_begin(void)
{
	for (struct scan *s = j.scan; s < j.scan + j.nscan; s++) {
		int c = s->which[0] & 3;
		s->group = (uint8_t)(s->n > 1 ? 0 : s->ss > highest(j.comp[c].n) || (s->ss && s->ah && !remembers(&j.comp[c])) ? 255 : c + 1);
		memset(s->at, 0, sizeof(s->at));
		s->at[0].at = s->data << 3;
	}
}

/* Passes over the data of the last scan: 1 = here is what follows it. */
ALSO(HEADS) static int skip(void)
{
	int n = (int)get(j.pos, in, CHUNK - ((ORIGIN + j.pos) & (CHUNK - 1)));
	memset(in + n, 0, 4);
	for (int i = 0; i < n;) {
		uint32_t w = le32(in + i);
		if (!was_ff && !(((w & 0x7f7f7f7f) + 0x01010101) & w & 0x80808080)) { /* no 0xff among them */
			i += 4;
			continue;
		}
		int c = in[i++];
		if (was_ff && c != 0xff && c && (c & 0xf8) != 0xd0) {
			j.pos += (uint32_t)i - 2;
			return 1;
		}
		was_ff = c == 0xff;
	}
	j.pos += (uint32_t)n;
	return !n && !failed;
}
