ENTRY(panel)
SECTIONS {
	. = 0x132000;
	.text : { *(.entry) *(.text .text.*) *(.rodata .rodata.*) *(.data .data.*) *(.bss .bss.*) }
	ASSERT(. <= 0x132c00, "panel overlaps its job")
	/DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) *(.note*) }
}
