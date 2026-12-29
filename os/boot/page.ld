ENTRY(page)
SECTIONS {
	. = 0x131000;
	.text : { *(.entry) *(.text .text.*) *(.rodata .rodata.*) *(.data .data.*) *(.bss .bss.*) }
	ASSERT(. <= 0x131800, "page overlaps its job")
	/DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) *(.note*) }
}
