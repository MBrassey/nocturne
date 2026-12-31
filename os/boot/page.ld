/* Where everything is: panel.ld */
ENTRY(page)
SECTIONS {
	. = 0x134d00;
	.text : { *(.entry) *(.text .text.*) *(.rodata .rodata.*) *(.data .data.*) *(.bss .bss.*) }
	job = 0x135000;
	contents = 0x135400;
	ASSERT(. <= job, "page overlaps its job")
	/DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) *(.note*) }
}
