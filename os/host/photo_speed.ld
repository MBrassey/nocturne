/* All parts of Photos side by side, in the large memories of the emulated board */
ENTRY(start)
photos_shared = 0x20300000;
photos_part = photos_shared + 1024;
photos_end = photos_part + 4096;
SECTIONS {
	.vectors 0 : { KEEP(*(.vectors)) }
	.text 0x400 : { *(.text*) *(.app_head) *(.photos_*) *(.rodata*) *(.hi*) *(.more*) *(.data*) . = ALIGN(4); }
	.bss 0x20000000 (NOLOAD) : { bss_start = .; *(.bss*) *(COMMON) *(.lowbss*) *(.extra*) *(.xtra*) *(.xbss*) *(.lists*) . = ALIGN(4); bss_end = .; }
	/DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) *(.note*) }
}
