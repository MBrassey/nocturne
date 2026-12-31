/* os/boot/usbtest.c: loaded where the system goes later, and entered there.
 *   0x102000  its list, 20 KB, which survives a restart
 *   0x108000  what goes over USB, 64 KB
 *   0x118000  free: the maker's loader, before and after it
 *   0x120000  the program, its variables, and up to 0x12efff its stack; 0x12f000 is used by tools/player.py */
ENTRY(usbtest)
SECTIONS {
	. = 0x120000;
	.text : { *(.entry) *(.text .text.* .start*) *(.rodata .rodata.*) *(.data .data.*) }
	.bss (NOLOAD) : { clear_from = .; *(.bss .bss.* COMMON .xtra) . = ALIGN(4); clear_to = .; }
	stack_top = 0x12f000;
	ASSERT(. <= stack_top - 0x1000, "no room for the stack")
	.data64 0x108000 (NOLOAD) : { *(.data64) }
	ASSERT(SIZEOF(.data64) == 0x10000, "more than there is")
	/DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) *(.note*) }
}
