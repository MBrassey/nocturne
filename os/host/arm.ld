ENTRY(start)
SECTIONS {
	.vectors 0x0 : { KEEP(*(.vectors)) }
	.rom 0x1100 : { KEEP(*(.rom)) }
	.text 0x110000 : { *(.text .text.*) *(.rodata .rodata.*) *(.data .data.*) *(.bss .bss.*) *(COMMON) }
	.panel 0x134000 : { KEEP(*(.panel)) }
	report = 0x135400; /* as in boot/panel.ld */
	.xtra 0x158000 (NOLOAD) : { *(.xtra .xtra.*) }
	/DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) *(.note*) }
}
