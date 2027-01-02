/* Boot stub layout: loaded by BREC at 0x108000 as KER_INIT.BIN, entered at 0x108001. The original KER_INIT waits in the middle. */
OUTPUT_FORMAT("elf32-littlearm")
ENTRY(_start)
SECTIONS {
	.text 0x108000 : { *(.text.entry) *stub.o(.text .text.* .rodata .rodata.*) }
	ASSERT(. <= 0x108800, "stub code overlaps the original KER_INIT copy")
	.orig 0x108800 : { *(.orig) }
	ASSERT(SIZEOF(.orig) == 0xa00, "the original KER_INIT is 0xa00 bytes")
	.tramp 0x109200 : { *(.tramp) . = ALIGN(16); }
	.rest : { *(.text .text.*) *(.rodata .rodata.*) }
	ASSERT(. <= 0x10a000, "the stub overlaps the memory it works with")
	ASSERT((on_crash & 127) == 0, "the processor takes no interrupt table from there")
	.data : { *(.data .data.*) }
	.bss : { *(.bss .bss.* COMMON) }
	ASSERT(SIZEOF(.data) == 0 && SIZEOF(.bss) == 0, "stub must not use .data/.bss")
	/DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) *(.note*) }
}
