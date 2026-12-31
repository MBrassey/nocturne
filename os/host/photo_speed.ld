/* All parts of Photos side by side, in the large memories of the emulated board */
ENTRY(start)
photos_part = 0x20300000;
__photos_part_most = 4096;
SECTIONS {
	.vectors 0 : { KEEP(*(.vectors)) }
	.text 0x400 : { *(.text*) *(.app_head) *(.photos_*) *(.rodata*) *(.hi*) *(.more*) *(.data*) . = ALIGN(4); }
	.bss 0x20000000 (NOLOAD) : { bss_start = .; *(.bss*) *(COMMON) *(.lowbss*) *(.extra*) *(.xtra*) *(.xbss*) *(.lists*) . = ALIGN(4); bss_end = .; }
	/DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) *(.note*) }
}
