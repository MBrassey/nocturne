/* The boot loader's second half as an update brings it along (NOCLOAD.BIN): loader.h says how it is called. */
OUTPUT_FORMAT("elf32-littlearm")
ENTRY(start_parts)
SECTIONS {
	.text 0x102000 : { *(.text.start_parts) *(.text .text.*) *(.rodata .rodata.*) }
	ASSERT(start_parts == 0x102000, "it is called at its first byte")
	ASSERT(. <= 0x104000, "the second half is too big")
	.data : { *(.data .data.*) }
	.bss : { *(.bss .bss.* COMMON) }
	ASSERT(SIZEOF(.data) == 0 && SIZEOF(.bss) == 0, "it must not use .data/.bss")
	/DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) *(.note*) }
}
