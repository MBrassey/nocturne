/* All parts of the program for EPUB side by side, in the large memories of the emulated board */
ENTRY(start)
epub_shared = 0x20300000;
epub_pages = epub_shared + 8192; epub_part = epub_pages + 8192; epub_end = epub_part + 4096;
epub_last = 0x20380000; epub_order_end = epub_last - 2032; /* as on the player, see link.ld */
SECTIONS {
	.vectors 0 : { KEEP(*(.vectors)) }
	.text 0x400 : { *(.text*) *(.app_head) *(.epub_*) *(.rodata*) *(.hi*) *(.more*) *(.data*) . = ALIGN(4); }
	.bss 0x20000000 (NOLOAD) : { bss_start = .; *(.bss*) *(COMMON) *(.lowbss*) *(.extra*) *(.xtra*) *(.xbss*) *(.lists*) . = ALIGN(4); bss_end = .; }
	/DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) *(.note*) }
}
