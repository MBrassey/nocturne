/* The safety net lies inside the player's own boot program (0x10e900), in a place that is empty there and in front of the code that
 * reads the storage. That program is in memory as a whole, so this is a place for variables, too. */
ENTRY(first)
MEMORY {
	place : ORIGIN = 0x110700, LENGTH = 0x3200
	/* What goes on beside the boot ROM's USB recovery. A computer sends a new system over all the rest meanwhile, but nothing that
	 * comes over USB reaches this memory. So it is copied there. */
	beside : ORIGIN = 0x300000, LENGTH = 0x1000
}
SECTIONS {
	.net : {
		*(.head)
		*(.first)
		*(.vectors)
		*(.text .text.*)
		*(.rodata .rodata.*)
		*(.data .data.*)
		. = ALIGN(4);
	} > place
	.beside : {
		beside_begin = .;
		*(.beside_data)
		*(.beside)
		. = ALIGN(4);
		beside_end = .;
	} > beside AT > place
	beside_from = LOADADDR(.beside);
	.bss (NOLOAD) : { *(.bss .bss.*) *(COMMON) } > place
	/DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) *(.note*) }
}
