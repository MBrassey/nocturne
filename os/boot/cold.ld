/* The memory of a trial (tools/try_net.py). No boot program writes to any of it before the boot loader reads the system.
 *   0x120000  the end of the boot record, which belongs where the maker's USB loader still is
 *   0x124000  the startup picture, 25 KB
 *   0x134000  cold.bin, 0x134400 its job
 *   0x137c00  its stack, downwards */
ENTRY(cold)
SECTIONS {
	. = 0x134000;
	.text : { *(.head) *(.text .text.*) *(.rodata .rodata.*) *(.data .data.*) *(.bss .bss.*) }
	job = 0x134400;
	ASSERT(. <= job, "cold overlaps its job")
	/DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) *(.note*) }
}
