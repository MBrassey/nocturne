/* The player's memory is free here for the safety net and a made-up boot program (net_test.c): the test itself lies behind it. */
ENTRY(start)
SECTIONS {
	.vectors 0x0 : { KEEP(*(.vectors)) }
	.rom 0x1100 : { KEEP(*(.rom)) }
	.text 0x140000 : { *(.text .text.*) *(.rodata .rodata.*) *(.data .data.*) *(.bss .bss.*) *(COMMON) }
	.xtra 0x180000 (NOLOAD) : { *(.xtra .xtra.*) }
	/DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) *(.note*) }
}
