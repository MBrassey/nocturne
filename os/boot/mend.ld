/* In the place of the maker's storage driver, which is not needed any more then (panel.ld says where everything else is).
 *   0x108000  the answer, up to 0x10ffff
 *   0x110000  a page of the storage, 16 KB, 0x114000 another one
 *   0x11e000  mend.bin, 0x120000 its order */
ENTRY(mend)
SECTIONS {
	. = 0x11e000;
	.text : { *(.entry) *(.text .text.*) *(.rodata .rodata.*) *(.data .data.*) *(.bss .bss.*) }
	answer = 0x108000;
	page = 0x110000;
	kept = 0x114000;
	order = 0x120000;
	ASSERT(. <= order, "mend overlaps its order")
	/DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) *(.note*) }
}
