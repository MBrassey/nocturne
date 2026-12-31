/* In the middle of the system's place: in USB recovery nobody needs that, and a restart loads it again. */
ENTRY(shot)
SECTIONS {
	. = 0x12f000;
	.text : { *(.entry) *(.text .text.*) *(.rodata .rodata.*) *(.data .data.*) *(.bss .bss.*) }
	job = 0x12f400;
	ASSERT(. <= job, "shot overlaps its job")
	/DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) *(.note*) }
}
