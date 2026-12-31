/* Memory that none of the maker's programs uses: its USB loader has 0x118000-0x11dfff, its storage driver
 * 0x108000-0x117fff and 0x11e000-0x133fff. Behind it, from 0x137e00 on, are the notes that Nocturne leaves.
 *   0x134000  panel.bin, 0x134c00 its job
 *   0x134d00  page.bin, 0x135000 its job (page.ld)
 *   0x135400  pixels, a page of the boot area or a report, one at a time; up to 0x137bff.
 *             In the last 24 bytes of that may be a mark of tools/flash.py (HELD): the player must not restart */
ENTRY(panel)
SECTIONS {
	. = 0x134000;
	.text : { *(.entry) *(.text .text.*) *(.rodata .rodata.*) *(.data .data.*) *(.bss .bss.*) }
	job = 0x134c00;
	pixels = 0x135400;
	report = 0x135400;
	ASSERT(. <= job, "panel overlaps its job")
	/DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) *(.note*) }
}
