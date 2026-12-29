/* A02-OS RAM layout (ATJ2157, 224 KB @ 0x100000):
 *   0x100000-0x101fff  boot ROM stack/data (do not touch)
 *   0x102000-0x109fff  variables; 0x10a000 music buffers (startup picture); 0x10f600 wallpaper
 *   0x112000-0x117fff  stack (24 KB, minimp3 needs ~16 KB)
 *   0x118000-0x11ffff  adfus loader + its buffers (do not touch while it must return)
 *   0x120000-0x12ffff  code + rodata + data (64 KB; 0x130000 = ADFU-reboot magic word)
 */
OUTPUT_FORMAT("elf32-littlearm")
OUTPUT_ARCH(arm)
ENTRY(_start)

MEMORY {
	CODE (rwx) : ORIGIN = 0x120000, LENGTH = 96K
	BSS  (rw)  : ORIGIN = 0x102000, LENGTH = 64K
	STK  (rw)  : ORIGIN = 0x112000, LENGTH = 24K
	LOW  (rw)  : ORIGIN = 0x119000, LENGTH = 0x6e00 /* free once running; the boot loader's last lines are above */
	HI   (rwx) : ORIGIN = 0x130010, LENGTH = 0x7df0 /* above the magic word, to the health record (crash.h) and the note for the boot loader (power.c) */
}

SECTIONS {
	.text : {
		*(.text._start)
		*(EXCLUDE_FILE(*recapp.o *recorder.o *viz.o *crash.o *power.o *powermenu.o *gfx.o *ui.o *keys.o *guard.o *route.o *sd.o *nand.o *clock.o *diskio.o) .text EXCLUDE_FILE(*recapp.o *recorder.o *viz.o *crash.o *power.o *powermenu.o *gfx.o *ui.o *keys.o *guard.o *route.o *sd.o *nand.o *clock.o *diskio.o) .text.*)
		*(.rodata .rodata.*)
		. = ALIGN(4);
		*(.data .data.*)
		. = ALIGN(4);
	} > CODE
	/* 0x130000 holds the ADFU-reboot magic (power.c, boot ROM): the image must end below it. */
	ASSERT(ADDR(.text) + SIZEOF(.text) <= 0x130000, "image overlaps the ADFU magic word at 0x130000")
	.hitext : { *(.hicode*) *recapp.o(.text .text.*) *recorder.o(.text .text.*) *viz.o(.text .text.*) *gfx.o(.text .text.*) *ui.o(.text .text.*)
		*crash.o(.text .text.*) *power.o(.text .text.*) *powermenu.o(.text .text.*)
		*keys.o(.text .text.*) *guard.o(.text .text.*) *route.o(.text .text.*) *sd.o(.text .text.*) *nand.o(.text .text.*) *clock.o(.text .text.*) *diskio.o(.text .text.*) . = ALIGN(4); } > HI
	.hirodata : { *(.hirodata*) . = ALIGN(4); } > HI
	.lowbss (NOLOAD) : { *(.lowbss*) . = ALIGN(4); } > LOW
	.bss (NOLOAD) : {
		__bss_start = .;
		/* Any payload's USB result block lands at a fixed 0x102000, so the host
		 * can always read_mem2 0x102000 without looking the address up. */
		*(.bss.result)
		*(.bss .bss.* COMMON)
		. = ALIGN(4);
		__bss_end = .;
	} > BSS
	/* Pictures the host loads with the image; not cleared. The startup one shares the music buffers. */
	ASSERT(__bss_end <= 0x10a000, "variables overlap the pictures")
	art_boot = 0x10a000;
	art_wall = 0x10f600;
	.noinit 0x10a000 (NOLOAD) : { *(.noinit*) } > BSS
	ASSERT(SIZEOF(.noinit) <= 0x5600 && (SIZEOF(.noinit) == 0 || SIZEOF(.noinit) >= 21512), "startup picture does not match the music buffers")
	__stack_bottom = ORIGIN(STK);
	__stack_top = ORIGIN(STK) + LENGTH(STK);
	/DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) *(.note*) }
}
