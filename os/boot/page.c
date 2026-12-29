/* Reads single pages of the boot area with the maker's storage driver (tools/bootlogo.py). Loaded next to
 * the driver, which must be running, like panel.c. It has no way to erase or write.
 *
 * The boot area is kept as the driver's boot writing (0x11e418) leaves it: 16 sectors a page and all pages
 * of a block, whatever the rest of the storage uses. */
#include <stdint.h>

#define JOB ((const volatile struct job *)0x131800)
#define PAGE ((uint8_t *)0x133000) /* up to 0x135000; between two pictures of panel.c */
#define CONF ((volatile uint8_t *)0x125620)
#define CONF16(o) (*(volatile uint16_t *)(CONF + (o)))
#define ORDERED (*(const volatile uint8_t *)0x1254bc) /* the pages are written in the order of this list */
#define ORDER ((const volatile uint8_t *)0x11e100)
#define COPIES (*(const volatile uint8_t *)0x12548e)
#define BLOCKS ((const volatile uint16_t *)0x1255b8)

struct job { uint16_t what, block, page, at; }; /* what: 0 = where the copies are, 1 = read a page, 2 = hand over 2048 bytes of it */
struct where { void *to, *extra; uint16_t block, page; uint8_t chip, first, sectors, pad; };
typedef int (*read_fn)(struct where *);

static struct { const void *at; uint32_t size; } result;
static union { uint8_t b[48]; uint16_t h[24]; uint32_t w[12]; } out;

__attribute__((section(".entry"), used)) const void *page(void)
{
	result.at = out.b;
	result.size = sizeof(out);
	for (int i = 0; i < 12; i++)
		out.w[i] = 0;
	if (JOB->what == 0) {
		out.h[0] = COPIES;
		out.h[1] = CONF[11];
		out.h[2] = CONF16(20);
		for (int i = 0; i < 4; i++)
			out.h[8 + i] = BLOCKS[i];
		for (int i = 0; i < 16; i++)
			out.b[32 + i] = ORDERED ? ORDER[i] : (uint8_t)i;
	} else if (JOB->what == 1) {
		static uint32_t extra[16];
		static struct where w;
		w.to = PAGE;
		w.extra = extra;
		w.block = JOB->block;
		w.page = JOB->page;
		w.chip = w.first = 0;
		uint8_t sectors = CONF[12];
		uint16_t pages = CONF16(22);
		CONF[12] = CONF[11] == 32 ? 16 : CONF[11];
		CONF16(22) = CONF16(20);
		w.sectors = CONF[12];
		out.w[1] = w.sectors;
		out.w[0] = (uint32_t)((read_fn)(0x1229f6 | 1))(&w);
		CONF[12] = sectors;
		CONF16(22) = pages;
	} else {
		result.at = PAGE + JOB->at;
		result.size = 2048;
	}
	return &result;
}
