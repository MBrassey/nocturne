/* The memory (ATJ2157, 224 KB @ 0x100000, 32 KB each @ 0x158000 and 0x300000):
 *   0x100000-0x101fff  the boot ROM's own (do not touch: its USB recovery is used without a restart, recovery.c)
 *   0x102000-0x10857f  variables, and behind them the fourth part of the system; 0x10a000 music buffers (startup picture); 0x10f600 wallpaper,
 *                      or a program (app.h)
 *   0x112000-0x117fff  stack (24 KB, the MP3 decoder needs 17 KB)
 *   0x118000-0x11ffff  the fifth part of the system, variables, buffers of sound and pictures (the maker's USB loader, until the system runs)
 *   0x120000-0x12ffff  code + rodata + data (64 KB; 0x130000 = ADFU-reboot magic word), at its end the decoder in use (the start of the system)
 *   0x130010-0x137bff  more of that; then a few variables, and what outlives a restart
 *   0x158000-0x15ffff  more variables, among them what Music has on show, or the variables of a program
 *   0x200000-0x202fff  the third part of the system (side.bin); 0x203000 the storage driver's tables, and from 0x205000 its code (nand.c).
 *                      Its last table ends at 0x204800: between them there is room for variables, and once more behind the code
 *   0x300000-0x307fff  the second part of the system (more.bin). The card, storage and USB controllers cannot reach these
 *                      two: no buffers for them there
 */
OUTPUT_FORMAT("elf32-littlearm")
OUTPUT_ARCH(arm)
ENTRY(_start)

MEMORY {
	CODE (rwx) : ORIGIN = 0x120000, LENGTH = 0xb000
	CODEC (rwx) : ORIGIN = 0x12b000, LENGTH = 0x5000 /* the decoder in use; 0x130000 holds the ADFU-reboot magic (power.c, boot ROM) */
	BSS  (rw)  : ORIGIN = 0x102000, LENGTH = 64K
	FOUR (rwx) : ORIGIN = 0x108580, LENGTH = 0x1a80 /* part of that, up to the music buffers. How much of it fits into the file together with the start: tools/mkstart.py */
	STK  (rw)  : ORIGIN = 0x112000, LENGTH = 24K
	LOW  (rw)  : ORIGIN = 0x118000, LENGTH = 32K /* free once running: at the end the boot loader has left its last lines, for a system that comes back. This one does not (start.s) */
	XTRA (rw)  : ORIGIN = 0x158000, LENGTH = 32K
	SIDE (rwx) : ORIGIN = 0x200000, LENGTH = 12K
	GAP  (rw)  : ORIGIN = 0x204800, LENGTH = 0x800 /* start() in shell/startup.c makes sure that none of the driver's tables is there */
	TAIL (rw)  : ORIGIN = 0x207f00, LENGTH = 0x80 /* behind the driver's code and the 1 KB that nand.c has there (SCRATCH). What follows belongs to the
	                                               * boot program, and the driver goes on reading it: at 0x207fc0 are the pins of the chips after the first */
	EDGE (rw)  : ORIGIN = 0x137c00, LENGTH = 0x180 /* behind the first part, which has to end there, up to what the boot loader has told us (update.h) */
	MORE (rwx) : ORIGIN = 0x300000, LENGTH = 32K
	HI   (rwx) : ORIGIN = 0x130010, LENGTH = 0x7bf0 /* above the magic word. The boot loader reads whole sectors of 512 bytes (A02OS_MAX in boot/stub.c), and what outlives a
	                                                  * restart begins within the next one: 0x137da0 the net's notes (boot/net.h), the steps, the health record (crash.h), the notes for the boot loader (power.c) */
}

/* pictures the host loads with the system */
art_boot = 0x10a000;
art_wall = 0x10f600;
steps = 0x137dc0; /* 64 bytes (steps.h) */
__app_most = 0x2a00;       /* of a program; its variables, at least */
__app_vars_most = 14000;
__codec_most = LENGTH(CODEC); /* CODEC_PLACE in codec.h */
__unpack_most = 284;       /* what unpacks the start, at the end of that place */
__song_cover = 1440;       /* the last one of the covers in sight, SMALL_BYTES in coverart.h */
__libapp_words_most = 896; /* the constants of the Library lie behind its variables */
__app_words_most = 3 * 512; /* and those of the Clock and of Alarms, all their texts among them */
__libapp_part_most = 1944;    /* one of three parts of the Library, at the most; the rest of it is in front of that */
libapp_part = art_wall + __app_most - __libapp_part_most;
__bigapp_words_most = 1440; /* the same for the Library of large collections: its constants.. */
__bigapp_part_most = 10 * 512; /* ..and one of its four parts */
bigapp_part = art_wall + __app_most - __bigapp_part_most;
__radio_most = 7168;       /* RADIO_PLACE there */
__encoder_most = 13312;    /* ENCODER_PLACE there */
__quiet_most = 2560;       /* QUIET_PLACE */
__photos_part_most = 8 * 512; /* one of the parts of Photos; what is always there is in front of that, and between them what several parts share */
photos_part = art_wall + __app_most - __photos_part_most;
__photos_shared_most = 2 * 512;
photos_shared = photos_part - __photos_shared_most;
photos_end = art_wall + __app_most;
__photos_png_most = __photos_part_most + __photos_shared_most; /* the part for the data of PNG lies over that, too */
/* The program for EPUB is larger than any other, and lets no song play: so the decoders' place has parts of it, behind what the radio needs there. What two
 * of them share is in front of one of these; the largest one lies over both. Two smaller ones take turns behind what is always there */
__epub_part_most = 7 * 512;
epub_part = art_wall + __app_most - __epub_part_most;
epub_end = art_wall + __app_most;
__epub_shared_most = 11 * 512;
epub_shared = ORIGIN(CODEC) + __radio_most;
epub_pages = epub_shared + __epub_shared_most;
epub_last = ORIGIN(CODEC) + LENGTH(CODEC) - 16; /* of its memory. Its code goes up to the end, as that of the decoders */
__epub_pages_most = ORIGIN(CODEC) + LENGTH(CODEC) - epub_pages & ~511; /* what is loaded is whole sectors */
__epub_order_most = ORIGIN(CODEC) + LENGTH(CODEC) - 3 * 512 - epub_shared; /* three pieces of its tables begin right behind it: slabs_to() */

NOCROSSREFS(.photos0 .photos1 .photos2 .photos3 .photos4 .photos5 .photos6 .photos7 .photos8) /* only one of them is there */
NOCROSSREFS_TO(.photos_shared .photos .photos7) /* and this is not, while the last one is */
NOCROSSREFS(.epub0 .epub1 .epub2 .epub3)
NOCROSSREFS_TO(.epub_shared .epub2 .epub3) /* what is common to all calls it only in the first two of them */
NOCROSSREFS(.libapp0 .libapp1 .libapp2)
NOCROSSREFS(.bigapp0 .bigapp1 .bigapp2 .bigapp3)
__files_part_most = 9 * 512; /* the same for the two parts of Files */
files_part = art_wall + __app_most - __files_part_most;
NOCROSSREFS(.files0 .files1)
__stepsapp_part_most = 9 * 512; /* and for the five parts of the step counter */
stepsapp_part = art_wall + __app_most - __stepsapp_part_most;
NOCROSSREFS(.stepsapp0 .stepsapp1 .stepsapp2 .stepsapp3 .stepsapp4)
__radioapp_part_most = 9 * 512; /* and for the three of the radio */
radioapp_part = art_wall + __app_most - __radioapp_part_most;
NOCROSSREFS(.radioapp0 .radioapp1 .radioapp2)
__shelf_part_most = 13 * 512; /* and to the two of the shelf of Videos */
shelf_part = art_wall + __app_most - __shelf_part_most;
NOCROSSREFS(.shelf0 .shelf1)
__bookshelf_part_most = 10 * 512; /* and to those of the shelf of Books */
bookshelf_part = art_wall + __app_most - __bookshelf_part_most;
NOCROSSREFS(.bookshelf0 .bookshelf1)
NOCROSSREFS(.bookcover0 .bookcover1)
/* What stays as long as a computer has the storages has the rest of song_in: what answers its questions (ASKS in usbdisk.h), and what rings (usbalarm.c) */
__usb_stays_most = 11 * 512;
__cover_shared = 1176;     /* what the parts for covers hand to each other, at the end of that place (coverart.h) */
__cover_room = __app_most - __cover_shared; /* for one of them, and its own variables behind it */
__cover_most = __cover_room / 512 * 512;
NOCROSSREFS(.coverfind .coverjpeg .covermore .coverkeep .coverpng .coverviz)

/* The parts that are in memory only while they are needed (load.h) are linked with the rest, one over the other. Each
 * becomes a file in the firmware image (Makefile, tools/image.py). The addresses they are loaded from, as the linker
 * understands it, mean nothing: they only have to differ. What only one of them needs of the files that are always there
 * is linked with it. tools/test_parts.py makes sure that nobody calls what may not be there. */
SECTIONS {
	/* First, because the first match takes a section. */
	.epub0    epub_part : AT(0x51100000) { *epubapp.o(.epub_PAPERS .epub_PAPERS_const) . = ALIGN(4); }
	.epub1    epub_pages : AT(0x51200000) { *epubapp.o(.epub_PAGES .epub_PAGES_const) . = ALIGN(4); }
	.epub2    epub_shared : AT(0x51300000) { *epubapp.o(.epub_ORDER .epub_ORDER_const) . = ALIGN(4); }
	.epub3    epub_part : AT(0x51400000) { *epubapp.o(.epub_WRITING .epub_WRITING_const) . = ALIGN(4); }
	.epub_shared epub_shared : AT(0x51500000) { *epubapp.o(.epub_shared .epub_shared_const) . = ALIGN(4); }
	.epub     art_wall : AT(0x51600000) { KEEP(*epubapp.o(.app_head)) *epubapp.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.photos0  photos_part : AT(0x41100000) { *photos.o(.photos_HEADS .photos_HEADS_const) . = ALIGN(4); }
	.photos1  photos_part : AT(0x41200000) { *photos.o(.photos_JPEG .photos_JPEG_const) . = ALIGN(4); }
	.photos2  photos_part : AT(0x41300000) { *photos.o(.photos_MORE .photos_MORE_const) . = ALIGN(4); }
	.photos3  photos_part : AT(0x41400000) { *photos.o(.photos_MENU .photos_MENU_const) . = ALIGN(4); }
	.photos4  photos_part : AT(0x41500000) { *photos.o(.photos_VIEW .photos_VIEW_const) . = ALIGN(4); }
	.photos5  photos_part : AT(0x41600000) { *photos.o(.photos_GRID .photos_GRID_const) . = ALIGN(4); }
	.photos6  photos_part : AT(0x41700000) { *photos.o(.photos_ROOM .photos_ROOM_const) . = ALIGN(4); }
	.photos7  photos_shared : AT(0x41800000) { *photos.o(.photos_PNG .photos_PNG_const) . = ALIGN(4); }
	.photos8  photos_part : AT(0x41900000) { *photos.o(.photos_LIGHT .photos_LIGHT_const .photos_LIGHT_data) . = ALIGN(4); }
	.photos_shared photos_shared : AT(0x41000000 + photos_shared - art_wall) { *photos.o(.photos_shared) . = ALIGN(4); } /* comes with the next one */
	.photos   art_wall : AT(0x41000000) { KEEP(*photos.o(.app_head)) *photos.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.videos   art_wall : AT(0x42000000) { KEEP(*videos.o(.app_head)) *videos.o(.text .text.* .rodata .rodata.* .data .data.*)
		*shell.o(.text.app_volume) *player.o(.text.player_film) . = ALIGN(4); }
	.books    art_wall : AT(0x43000000) { KEEP(*books.o(.app_head)) *books.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.recorder art_wall : AT(0x44000000) { KEEP(*recapp.o(.app_head)) *recapp.o(.text .text.* .rodata .rodata.* .data .data.*) *recorder.o(.text .text.* .rodata .rodata.* .data .data.*)
		*adc.o(.text .text.* .rodata .rodata.* .data .data.*) *shell.o(.text.recapp_message .text.rec_turn) *fs.o(.text.f_again) . = ALIGN(4); }
	/* The constants of these two: .clockapp_words, .alarmsapp_words */
	.clockapp art_wall : AT(0x45000000) { KEEP(*clockapp.o(.app_head)) *clockapp.o(.text .text.* .stays .data .data.*) *shell.o(.text.app_time) . = ALIGN(4); }
	.alarmsapp art_wall : AT(0x45200000) { KEEP(*alarmsapp.o(.app_head)) *alarmsapp.o(.text .text.* .stays .data .data.*) . = ALIGN(4); }
	.ringapp  art_wall : AT(0x45400000) { KEEP(*ringapp.o(.app_head)) *ringapp.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.toneapp  art_wall : AT(0x46000000) { KEEP(*toneapp.o(.app_head)) *toneapp.o(.text .text.* .rodata .rodata.* .data .data.*) *shell.o(.text.app_sound)
		*eq.o(.text.tone_shape .text.tone_band .text.tone_rate) . = ALIGN(4); }
	.libapp0  libapp_part : AT(0x47200000) { *libapp.o(.libapp_TAGS) . = ALIGN(4); }
	.libapp1  libapp_part : AT(0x47300000) { *libapp.o(.libapp_RARE) *shell.o(.text.app_counted) . = ALIGN(4); }
	.libapp2  libapp_part : AT(0x47400000) { *libapp.o(.libapp_PAGE .libapp_PAGE.words) . = ALIGN(4); }
	.libapp   art_wall : AT(0x47000000) { KEEP(*libapp.o(.app_head)) *libapp.o(.app_name .text .text.* .data .data.*) . = ALIGN(4); }
	.radioapp0 radioapp_part : AT(0x48010000) { *radioapp.o(.radioapp_SCREEN .radioapp_SCREEN_const) *dial.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.radioapp1 radioapp_part : AT(0x48020000) { *radioapp.o(.radioapp_MENUS .radioapp_MENUS_const) . = ALIGN(4); }
	.radioapp2 radioapp_part : AT(0x48030000) { *radioapp.o(.radioapp_BAND .radioapp_BAND_const) . = ALIGN(4); }
	.bigapp0  bigapp_part : AT(0x47600000) { *bigapp.o(.bigapp_PAGE .bigapp_PAGE.words) *shell.o(.text.app_counted_large) . = ALIGN(4); }
	.bigapp1  bigapp_part : AT(0x47700000) { *bigapp.o(.bigapp_TAGS .bigapp_TAGS.words) . = ALIGN(4); }
	.bigapp2  bigapp_part : AT(0x47800000) { *bigapp.o(.bigapp_MAKE .bigapp_MAKE.words) . = ALIGN(4); }
	.bigapp3  bigapp_part : AT(0x47a00000) { *bigapp.o(.bigapp_JOIN .bigapp_JOIN.words) . = ALIGN(4); }
	.bigapp   art_wall : AT(0x47500000) { KEEP(*bigapp.o(.app_head)) *bigapp.o(.app_name .text .text.* .data .data.*) . = ALIGN(4); }
	.radioapp art_wall : AT(0x48000000) { KEEP(*radioapp.o(.app_head)) *radioapp.o(.text .text.* .rodata .rodata.* .data .data.*) *shell.o(.text.air_view) . = ALIGN(4); }
	.files0   files_part : AT(0x49100000) { *files.o(.files_DISKS .files_DISKS_const) . = ALIGN(4); }
	.files1   files_part : AT(0x49200000) { *files.o(.files_FOLDER .files_FOLDER_const) . = ALIGN(4); }
	.files    art_wall : AT(0x49000000) { KEEP(*files.o(.app_head)) *files.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.fileask  art_wall : AT(0x4a000000) { KEEP(*fileask.o(.app_head)) *fileask.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.filejob  art_wall : AT(0x4b000000) { KEEP(*filejob.o(.app_head)) *filejob.o(.text .text.* .rodata .rodata.* .data .data.*)
		/* what only it needs of FatFs */
		*fs.o(.text.entry_at* .text.f_openat .text.f_remove .text.f_moveat .text.f_where .text.f_name .text.f_stat .text.f_chmod) . = ALIGN(4); }
	.card     art_wall : AT(0x4c000000) { KEEP(*card.o(.app_head)) *card.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.stepsapp0 stepsapp_part : AT(0x4d010000) { *stepsapp.o(.stepsapp_DAY .stepsapp_DAY_const) . = ALIGN(4); }
	.stepsapp1 stepsapp_part : AT(0x4d020000) { *stepsapp.o(.stepsapp_MONTH .stepsapp_MONTH_const) . = ALIGN(4); }
	.stepsapp2 stepsapp_part : AT(0x4d030000) { *stepsapp.o(.stepsapp_WALK .stepsapp_WALK_const) . = ALIGN(4); }
	.stepsapp3 stepsapp_part : AT(0x4d040000) { *stepsapp.o(.stepsapp_GOAL .stepsapp_GOAL_const) . = ALIGN(4); }
	.stepsapp4 stepsapp_part : AT(0x4d050000) { *stepsapp.o(.stepsapp_FILE .stepsapp_FILE_const) . = ALIGN(4); }
	.stepsapp art_wall : AT(0x4d000000) { KEEP(*stepsapp.o(.app_head)) *stepsapp.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.pulseapp art_wall : AT(0x4fc00000) { KEEP(*pulseapp.o(.app_head)) *pulseapp.o(.text .text.* .rodata .rodata.* .data .data.*) *shapes.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.liquidapp art_wall : AT(0x4f700000) { KEEP(*liquidapp.o(.app_head)) *liquidapp.o(.text .text.* .rodata .rodata.* .data .data.*) *shell.o(.text.liquid_*) . = ALIGN(4); }
	.memos    art_wall : AT(0x4e000000) { KEEP(*memos.o(.app_head)) *memos.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.usbapp   art_wall : AT(0x4f000000) { KEEP(*usbapp.o(.app_head)) *usbapp.o(.text .text.* .rodata .rodata.* .data .data.*) *usbdisk.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.updateapp art_wall : AT(0x50000000) { KEEP(*updateapp.o(.app_head)) *updateapp.o(.text .text.* .rodata .rodata.* .data .data.*)
		*nand.o(.text.nand_place*) *fs.o(.text.f_seen) . = ALIGN(4); } /* what only it needs of the storage and of FatFs */
	.shelf0   shelf_part : AT(0x50200000) { */shelf.o(.shelf_FIND .shelf_FIND_const) . = ALIGN(4); }
	.shelf1   shelf_part : AT(0x50300000) { */shelf.o(.shelf_JPEG .shelf_JPEG_const) . = ALIGN(4); }
	.shelf    art_wall : AT(0x50100000) { KEEP(*/shelf.o(.app_head)) */shelf.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	ASSERT(SIZEOF(.shelf) <= __app_most - __shelf_part_most, "what is common to the parts of the shelf is too big")
	ASSERT(MAX(SIZEOF(.shelf0), SIZEOF(.shelf1)) <= __shelf_part_most, "a part of the shelf is too big")
	.bookshelf0 bookshelf_part : AT(0x4d600000) { *bookshelf.o(.bookshelf_FIND .bookshelf_FIND_const) . = ALIGN(4); }
	.bookshelf1 bookshelf_part : AT(0x4d700000) { *bookshelf.o(.bookshelf_READ .bookshelf_READ_const) . = ALIGN(4); }
	.bookshelf art_wall : AT(0x50400000) { KEEP(*bookshelf.o(.app_head)) *bookshelf.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	ASSERT(SIZEOF(.bookshelf) <= __app_most - __bookshelf_part_most, "what is common to the parts of the shelf of Books is too big")
	ASSERT(MAX(SIZEOF(.bookshelf0), SIZEOF(.bookshelf1)) <= __bookshelf_part_most, "a part of the shelf of Books is too big")
	.coverfind art_wall : AT(0x4d100000) { KEEP(*coverfind.o(.app_head)) *coverfind.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.coverjpeg art_wall : AT(0x4d200000) { KEEP(*coverjpeg.o(.app_head)) *coverjpeg.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.covermore art_wall : AT(0x4d300000) { KEEP(*covermore.o(.app_head)) *covermore.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.coverkeep art_wall : AT(0x4d400000) { KEEP(*coverkeep.o(.app_head)) *coverkeep.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.coverpng art_wall : AT(0x4d500000) { KEEP(*coverpng.o(.app_head)) *coverpng.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.coverviz art_wall : AT(0x4d800000) { KEEP(*coverviz.o(.app_head)) *coverviz.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.coverfind_vars ADDR(.coverfind) + SIZEOF(.coverfind) (NOLOAD) : AT(0x5d100000) { *coverfind.o(.bss .bss.* COMMON) }
	.coverjpeg_vars ADDR(.coverjpeg) + SIZEOF(.coverjpeg) (NOLOAD) : AT(0x5d200000) { *coverjpeg.o(.bss .bss.* COMMON) }
	.covermore_vars ADDR(.covermore) + SIZEOF(.covermore) (NOLOAD) : AT(0x5d300000) { *covermore.o(.bss .bss.* COMMON) }
	.coverkeep_vars ADDR(.coverkeep) + SIZEOF(.coverkeep) (NOLOAD) : AT(0x5d400000) { *coverkeep.o(.bss .bss.* COMMON) }
	.coverpng_vars ADDR(.coverpng) + SIZEOF(.coverpng) (NOLOAD) : AT(0x5d500000) { *coverpng.o(.bss .bss.* COMMON) }
	.coverviz_vars ADDR(.coverviz) + SIZEOF(.coverviz) (NOLOAD) : AT(0x5d900000) { *coverviz.o(.bss .bss.* COMMON) }
	ASSERT(SIZEOF(.coverviz) <= __cover_most && SIZEOF(.coverviz) + SIZEOF(.coverviz_vars) <= __app_most, "the second look of the visualizer is too big")
	.cover_vars art_wall + __app_most - __cover_shared (NOLOAD) : AT(0x5d600000) { *(.cover_vars) }
	ASSERT(SIZEOF(.cover_vars) <= __cover_shared, "the parts for covers share too much")
	ASSERT(MAX(MAX(SIZEOF(.coverfind) + SIZEOF(.coverfind_vars), SIZEOF(.coverjpeg) + SIZEOF(.coverjpeg_vars)), MAX(SIZEOF(.coverpng) + SIZEOF(.coverpng_vars),
		MAX(SIZEOF(.covermore) + SIZEOF(.covermore_vars), SIZEOF(.coverkeep) + SIZEOF(.coverkeep_vars)))) <= __cover_room, "a part for covers is too big")
	ASSERT(MAX(MAX(SIZEOF(.coverfind), SIZEOF(.coverjpeg)), MAX(SIZEOF(.coverpng), MAX(SIZEOF(.covermore), SIZEOF(.coverkeep)))) <= __cover_most,
		"a part for covers is too long to be loaded")
	ASSERT(SIZEOF(.photos) <= __app_most - __photos_png_most && SIZEOF(.photos_shared) <= __photos_shared_most, "what is common to the parts of Photos is too big")
	ASSERT(MAX(MAX(MAX(SIZEOF(.photos0), SIZEOF(.photos1)), MAX(SIZEOF(.photos6), SIZEOF(.photos8))), MAX(MAX(SIZEOF(.photos2), SIZEOF(.photos5)), MAX(SIZEOF(.photos3), SIZEOF(.photos4)))) <= __photos_part_most, "a part of Photos is too big")
	ASSERT(SIZEOF(.photos7) <= __photos_png_most, "the part of Photos for the data of PNG is too big")
	ASSERT(SIZEOF(.epub) <= __app_most - __epub_part_most, "what is common to the parts of the program for EPUB is too big")
	ASSERT(MAX(SIZEOF(.epub0), SIZEOF(.epub3)) <= __epub_part_most, "one of the small parts of the program for EPUB is too big")
	epub_order_end = ADDR(.epub2) + SIZEOF(.epub2); /* it is loaded before there is anything in its tables, and not once more */
	ASSERT(SIZEOF(.epub_shared) <= __epub_shared_most, "what two parts of the program for EPUB share is too big")
	ASSERT(SIZEOF(.epub1) <= __epub_pages_most && epub_order_end <= epub_last - 3 * 512, "one of the large parts of the program for EPUB is too big")
	ASSERT(SIZEOF(.videos) <= __app_most, "Videos is too big")
	ASSERT(SIZEOF(.books) <= __app_most, "Books is too big")
	ASSERT(SIZEOF(.recorder) <= __app_most, "the Recorder is too big")
	ASSERT(SIZEOF(.memos) <= __app_most, "the list of the Recorder is too big")
	ASSERT(SIZEOF(.clockapp) <= __app_most, "the Clock is too big")
	ASSERT(SIZEOF(.alarmsapp) <= __app_most, "Alarms is too big")
	ASSERT(SIZEOF(.ringapp) <= __app_most, "what rings is too big")
	ASSERT(SIZEOF(.toneapp) <= __app_most, "the Equalizer is too big")
	ASSERT(SIZEOF(.libapp) <= __app_most - __libapp_part_most, "what is common to the parts of the Library is too big")
	ASSERT(SIZEOF(.bigapp) <= __app_most - __bigapp_part_most, "what is common to the parts of the Library of large collections is too big")
	ASSERT(MAX(MAX(SIZEOF(.bigapp0), SIZEOF(.bigapp1)), MAX(SIZEOF(.bigapp2), SIZEOF(.bigapp3))) <= __bigapp_part_most, "a part of the Library of large collections is too big")
	ASSERT(MAX(MAX(SIZEOF(.libapp0), SIZEOF(.libapp1)), SIZEOF(.libapp2)) <= __libapp_part_most, "a part of the Library is too big")
	ASSERT(SIZEOF(.stepsapp) <= __app_most - __stepsapp_part_most, "what is common to the parts of the step counter is too big")
	ASSERT(MAX(MAX(MAX(SIZEOF(.stepsapp0), SIZEOF(.stepsapp1)), MAX(SIZEOF(.stepsapp2), SIZEOF(.stepsapp3))), SIZEOF(.stepsapp4)) <= __stepsapp_part_most, "a part of the step counter is too big")
	ASSERT(SIZEOF(.pulseapp) <= __app_most, "Pulse is too big")
	ASSERT(SIZEOF(.liquidapp) <= __app_most, "Liquid is too big")
	ASSERT(SIZEOF(.radioapp) <= __app_most - __radioapp_part_most, "what is common to the parts of the radio is too big")
	ASSERT(MAX(MAX(SIZEOF(.radioapp0), SIZEOF(.radioapp1)), SIZEOF(.radioapp2)) <= __radioapp_part_most, "a part of the radio is too big")
	ASSERT(SIZEOF(.files) <= __app_most - __files_part_most, "what is common to the parts of Files is too big")
	ASSERT(MAX(SIZEOF(.files0), SIZEOF(.files1)) <= __files_part_most, "a part of Files is too big")
	ASSERT(SIZEOF(.fileask) <= __app_most, "the questions of Files are too big")
	ASSERT(SIZEOF(.filejob) <= __app_most, "the copying of Files is too big")
	ASSERT(SIZEOF(.card) <= __app_most, "the card's program is too big")
	ASSERT(SIZEOF(.usbapp) <= __app_most, "copying by USB is too big")
	.langapp  art_wall : AT(0x4f300000) { KEEP(*langapp.o(.app_head)) *langapp.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.chargeapp art_wall : AT(0x4f400000) { KEEP(*chargeapp.o(.app_head)) *chargeapp.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.clipapp  art_wall : AT(0x51800000) { KEEP(*clipapp.o(.app_head)) *clipapp.o(.text .text.* .rodata .rodata.* .data .data.*) *room.o(.text .text.* .rodata .rodata.* .data .data.*)
		*fs.o(.text.f_draft .text.f_show) *player.o(.text.song_begins .text.song_reads .text.song_decodes) . = ALIGN(4); }
	ASSERT(SIZEOF(.clipapp) <= __app_most, "voices and clips are too big")
	.recsetapp art_wall : AT(0x50800000) { KEEP(*recsetapp.o(.app_head)) *recsetapp.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	ASSERT(SIZEOF(.recsetapp) <= __app_most, "how the Recorder records is too big")
	ASSERT(SIZEOF(.updateapp) <= __app_most, "the program for new versions is too big")
	.nameapp  art_wall : AT(0x4fa00000) { KEEP(*nameapp.o(.app_head)) *nameapp.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.namejob  art_wall : AT(0x4fb00000) { KEEP(*namejob.o(.app_head)) *namejob.o(.text .text.* .rodata .rodata.* .data .data.*) *fs.o(.text.f_newname .text.f_pass) . = ALIGN(4); }
	ASSERT(MAX(SIZEOF(.nameapp), SIZEOF(.namejob)) <= __app_most, "giving names is too big")
	ASSERT(SIZEOF(.chargeapp) <= __app_most, "the page for charging is too big")
	.aboutapp art_wall : AT(0x51700000) { KEEP(*aboutapp.o(.app_head)) *aboutapp.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	ASSERT(SIZEOF(.aboutapp) <= __app_most, "what tells about this player is too big")

	/* What Music has on show (library.c, covers.c), and over it the variables of the programs. The covers lie at its end, and the one of a
	 * song at the very end: it has its place while a program is under Now playing, too, but only over what that does not have to keep (app.h). */
	.lists (NOLOAD) : { __lists_start = .; *(.lists) . = __lists_start + __app_vars_most - 4 * __song_cover; *(.lists.end) __lists_end = .; } > XTRA
	ASSERT(__lists_end == __lists_start + __app_vars_most, "the covers are not where they belong")
	.photos_vars   ADDR(.lists) (NOLOAD) : AT(0x51000000) { *photos.o(.bss .bss.* COMMON) }
	.videos_vars   ADDR(.lists) (NOLOAD) : AT(0x52000000) { *videos.o(.bss .bss.* COMMON) }
	.books_vars    ADDR(.lists) (NOLOAD) : AT(0x53000000) { *books.o(.bss .bss.* COMMON) }
	.recorder_vars ADDR(.lists) (NOLOAD) : AT(0x54000000) { *recapp.o(.bss .bss.* COMMON) *recorder.o(.bss .bss.* COMMON) *adc.o(.bss .bss.* COMMON) }
	.clockapp_vars ADDR(.lists) (NOLOAD) : AT(0x55000000) { *clockapp.o(.bss .bss.* COMMON) . = ALIGN(4); }
	.alarmsapp_vars ADDR(.lists) (NOLOAD) : AT(0x55100000) { *alarmsapp.o(.bss .bss.* COMMON) . = ALIGN(4); }
	/* The constants of these two have one place, behind the variables of both: own() in lang.c knows it */
	app_words = MAX(ADDR(.clockapp_vars) + SIZEOF(.clockapp_vars), ADDR(.alarmsapp_vars) + SIZEOF(.alarmsapp_vars));
	.clockapp_words app_words : AT(0x45100000) { *clockapp.o(.rodata .rodata.*) . = ALIGN(4); }
	.alarmsapp_words app_words : AT(0x45300000) { *alarmsapp.o(.rodata .rodata.*) . = ALIGN(4); }
	ASSERT(MAX(SIZEOF(.clockapp_words), SIZEOF(.alarmsapp_words)) <= __app_words_most && app_words + __app_words_most <= __lists_start + __app_vars_most, "the Clock or Alarms has too many constants")
	.ringapp_vars  ADDR(.lists) (NOLOAD) : AT(0x55200000) { *ringapp.o(.bss .bss.* COMMON) }
	ASSERT(MAX(SIZEOF(.alarmsapp_vars), SIZEOF(.ringapp_vars)) <= SIZEOF(.lists), "an alarm has too many variables")
	.toneapp_vars  ADDR(.lists) (NOLOAD) : AT(0x56000000) { *toneapp.o(.bss .bss.* COMMON) }
	.libapp_vars   ADDR(.lists) (NOLOAD) : AT(0x57000000) { *libapp.o(.bss .bss.* COMMON) . = ALIGN(4); __libapp_stays = .; *libapp.o(.brief) }
	libapp_words = ADDR(.lists) + __app_vars_most - __libapp_words_most;
	.libapp_words  libapp_words : AT(0x47100000) { *libapp.o(.rodata .rodata.*) . = ALIGN(4); }
	ASSERT(SIZEOF(.libapp_words) <= __libapp_words_most, "the Library has too many constants")
	ASSERT(ADDR(.lists) + SIZEOF(.libapp_vars) <= libapp_words, "the Library has too many variables")
	.bigapp_vars   ADDR(.lists) (NOLOAD) : AT(0x57100000) { *bigapp.o(.bss .bss.* COMMON) . = ALIGN(4); __bigapp_stays = .; *bigapp.o(.brief) }
	bigapp_words = ADDR(.lists) + __app_vars_most - __bigapp_words_most;
	.bigapp_words  bigapp_words : AT(0x47900000) { *bigapp.o(.rodata .rodata.*) . = ALIGN(4); }
	ASSERT(SIZEOF(.bigapp_words) <= __bigapp_words_most, "the Library of large collections has too many constants")
	ASSERT(MAX(MAX(__app_words_most, __bigapp_words_most), MAX(__libapp_words_most, __libapp_part_most)) <= 2048, "load_by_strip() brings 2 KB at the most")
	ASSERT(ADDR(.lists) + SIZEOF(.bigapp_vars) <= bigapp_words, "the Library of large collections has too many variables")
	.radioapp_vars ADDR(.lists) (NOLOAD) : AT(0x58000000) { *radioapp.o(.bss .bss.* COMMON) *dial.o(.bss .bss.* COMMON) }
	.files_vars    ADDR(.lists) (NOLOAD) : AT(0x59000000) { *files.o(.bss .bss.* COMMON) __files_stays = .; *files.o(.brief) }
	.fileask_vars  ADDR(.lists) (NOLOAD) : AT(0x5a000000) { *fileask.o(.bss .bss.* COMMON) }
	.filejob_vars  ADDR(.lists) (NOLOAD) : AT(0x5b000000) { *filejob.o(.bss .bss.* COMMON) }
	.card_vars     ADDR(.lists) (NOLOAD) : AT(0x5c000000) { *card.o(.bss .bss.* COMMON) }
	.stepsapp_vars ADDR(.lists) (NOLOAD) : AT(0x5d000000) { *stepsapp.o(.bss .bss.* COMMON) }
	.pulseapp_vars ADDR(.lists) (NOLOAD) : AT(0x5fc00000) { *pulseapp.o(.bss .bss.* COMMON) *shapes.o(.bss .bss.* COMMON) }
	.liquidapp_vars ADDR(.lists) (NOLOAD) : AT(0x5f700000) { *liquidapp.o(.bss .bss.* COMMON) }
	ASSERT(SIZEOF(.liquidapp_vars) <= SIZEOF(.lists), "Liquid has too many variables")
	.memos_vars    ADDR(.lists) (NOLOAD) : AT(0x5e000000) { *memos.o(.bss .bss.* COMMON) }
	ASSERT(MAX(MAX(MAX(__libapp_stays, __bigapp_stays), MAX(__files_stays, MAX(__shelf_stays, __bookshelf_stays))), ADDR(.lists) + MAX(SIZEOF(.memos_vars), SIZEOF(.liquidapp_vars))) <= __lists_end - __song_cover, "a program has too many variables that have to stay under Now playing")
	.usbapp_vars   ADDR(.lists) (NOLOAD) : AT(0x5f000000) { *usbapp.o(.bss .bss.* COMMON) *usbdisk.o(.bss .bss.* COMMON) *usbalarm.o(.usbalarm.bss*) }
	ASSERT(SIZEOF(.usbapp_vars) <= SIZEOF(.lists), "copying by USB has too many variables")
	.langapp_vars  ADDR(.lists) (NOLOAD) : AT(0x5f200000) { *langapp.o(.bss .bss.* COMMON) }
	.chargeapp_vars ADDR(.lists) (NOLOAD) : AT(0x5f300000) { *chargeapp.o(.bss .bss.* COMMON) }
	ASSERT(SIZEOF(.chargeapp_vars) <= SIZEOF(.lists), "the page for charging has too many variables")
	.shelf_vars ADDR(.lists) (NOLOAD) : AT(0x5fb00000) { */shelf.o(.bss .bss.* COMMON) . = ALIGN(4); __shelf_stays = .; */shelf.o(.brief) }
	ASSERT(SIZEOF(.shelf_vars) <= SIZEOF(.lists), "the shelf of Videos has too many variables")
	.bookshelf_vars ADDR(.lists) (NOLOAD) : AT(0x5d700000) { *bookshelf.o(.bss .bss.* COMMON) . = ALIGN(4); __bookshelf_stays = .; *bookshelf.o(.brief) }
	ASSERT(SIZEOF(.bookshelf_vars) <= SIZEOF(.lists), "the shelf of Books has too many variables")
	.updateapp_vars ADDR(.lists) (NOLOAD) : AT(0x5f400000) { *updateapp.o(.bss .bss.* COMMON) }
	.epub_vars ADDR(.lists) (NOLOAD) : AT(0x5f900000) { *epubapp.o(.bss .bss.* COMMON) }
	ASSERT(SIZEOF(.epub_vars) <= SIZEOF(.lists), "the program for EPUB has too many variables")
	.clipapp_vars ADDR(.lists) (NOLOAD) : AT(0x5fd00000) { *clipapp.o(.bss .bss.* COMMON) }
	ASSERT(SIZEOF(.clipapp_vars) <= SIZEOF(.lists), "voices and clips have too many variables")
	.recsetapp_vars ADDR(.lists) (NOLOAD) : AT(0x5f800000) { *recsetapp.o(.bss .bss.* COMMON) }
	ASSERT(SIZEOF(.updateapp_vars) <= SIZEOF(.lists), "the program for new versions has too many variables")
	.nameapp_vars  ADDR(.lists) (NOLOAD) : AT(0x5f500000) { *nameapp.o(.bss .bss.* COMMON) }
	.namejob_vars  ADDR(.lists) (NOLOAD) : AT(0x5f600000) { *namejob.o(.bss .bss.* COMMON) }
	ASSERT(MAX(SIZEOF(.nameapp_vars), SIZEOF(.namejob_vars)) <= SIZEOF(.lists), "giving names has too many variables")
	.aboutapp_vars ADDR(.lists) (NOLOAD) : AT(0x5fa00000) { *aboutapp.o(.bss .bss.* COMMON) }
	.recovery_vars ADDR(.lists) (NOLOAD) : AT(0x5e800000) { *recovery.o(.xtra) } /* there is no way back from USB recovery: nobody needs what was here any more */
	.help ADDR(.lists) : AT(0x5f100000) { KEEP(*(.help)) . = ALIGN(4); } /* the sentences that explain Settings (shell/help.c) */
	ASSERT(MAX(MAX(SIZEOF(.files_vars), SIZEOF(.fileask_vars)), MAX(SIZEOF(.filejob_vars), SIZEOF(.card_vars))) <= SIZEOF(.lists), "Files has too many variables")
	ASSERT(MAX(MAX(MAX(SIZEOF(.photos_vars), SIZEOF(.videos_vars)), MAX(SIZEOF(.books_vars), SIZEOF(.recorder_vars))),
		MAX(MAX(SIZEOF(.clockapp_vars), SIZEOF(.toneapp_vars)), MAX(SIZEOF(.libapp_vars), MAX(MAX(SIZEOF(.stepsapp_vars), SIZEOF(.pulseapp_vars)), SIZEOF(.radioapp_vars))))) <= SIZEOF(.lists),
		"a program has too many variables")

	/* The decoders. None is there at the start: then this place holds what nobody needs later (AT_START in hw.h). */
	__codec_start = ORIGIN(CODEC);
	.mp3  __codec_start : AT(0x60000000) { *mp3.o(.text .text.* .rodata .rodata.* .data .data.* .more.once .hirodata*) . = ALIGN(4); }
	.aac  __codec_start : AT(0x61000000) { *aac.o(.text .text.* .rodata .rodata.* .data .data.* .more.once .hirodata*)
		*m4a.o(.text .text.* .rodata .rodata.* .data .data.* .more.once .hirodata*) . = ALIGN(4); }
	.flac __codec_start : AT(0x62000000) { *flac.o(.text .text.* .rodata .rodata.* .data .data.* .more.once .hirodata*) . = ALIGN(4); }
	.vorbis __codec_start : AT(0x63000000) { *vorbis.o(.text .text.* .rodata .rodata.* .data .data.* .more.once .hirodata*) . = ALIGN(4); }
	.wma  __codec_start : AT(0x64000000) { *wma.o(.text .text.* .rodata .rodata.* .data .data.* .more.once .hirodata*) . = ALIGN(4); }
	.ape  __codec_start : AT(0x65000000) { *ape.o(.text .text.* .rodata .rodata.* .data .data.* .more.once .hirodata*) . = ALIGN(4); }
	.mp2  __codec_start : AT(0x66000000) { *mp2.o(.text .text.* .rodata .rodata.* .data .data.* .more.once .hirodata*) *wav.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.film __codec_start : AT(0x67000000) { *mjpeg.o(.text .text.* .rodata .rodata.* .data .data.*) *videos.o(.film) . = ALIGN(4); } /* for Videos */
	.synth __codec_start : AT(0x6b000000) { *synth.o(.text .text.* .rodata .rodata.* .data .data.*) *minute.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); } /* the instrument of Pulse, and what takes it down */
	.bookcover __codec_start : AT(0x6c000000) { KEEP(*bookcover.o(.app_head)) *bookcover.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); } /* covers of EPUBs */
	/* The radio with its recordings, for no song plays meanwhile. Its variables are always there (.xbss, .extra). */
	.radio __codec_start : AT(0x68000000) { *radio.o(.text .text.* .rodata .rodata.* .data .data.*) *radio_hw.o(.text .text.* .rodata .rodata.* .data .data.*)
		*tapes.o(.text .text.* .rodata .rodata.* .data .data.*) *audio.o(.text.audio_ring) *shell.o(.text.air_tick .text.air_ends) . = ALIGN(4); } /* air_ends may also lie where it is always there, if the radio needs more room */
	ASSERT(SIZEOF(.radio) <= __radio_most, "the radio is too big")
	/* What makes MP3 of a recording: behind the radio, or behind what the microphone's sound goes through first */
	.mp3enc __codec_start + __radio_most : AT(0x69400000) { *mp3enc.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	ASSERT(SIZEOF(.mp3enc) <= __encoder_most && __radio_most + __encoder_most <= __codec_most, "the encoder is too big")
	/* The noise filter, for the microphone: there is no radio then */
	.quiet __codec_start : AT(0x69600000) { *quiet.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	ASSERT(SIZEOF(.quiet) <= __quiet_most, "the noise filter is too big")
	.mp3_vars ADDR(.mp3) + SIZEOF(.mp3) (NOLOAD) : AT(0x70000000) { *mp3.o(.bss .bss.* COMMON) . = ALIGN(4); mp3_end = .; }
	.aac_vars ADDR(.aac) + SIZEOF(.aac) (NOLOAD) : AT(0x71000000) { *aac.o(.bss .bss.* COMMON) *m4a.o(.bss .bss.* COMMON) . = ALIGN(4); aac_end = .; }
	.flac_vars ADDR(.flac) + SIZEOF(.flac) (NOLOAD) : AT(0x72000000) { *flac.o(.bss .bss.* COMMON) . = ALIGN(4); flac_end = .; }
	.vorbis_vars ADDR(.vorbis) + SIZEOF(.vorbis) (NOLOAD) : AT(0x73000000) { *vorbis.o(.bss .bss.* COMMON) }
	.wma_vars ADDR(.wma) + SIZEOF(.wma) (NOLOAD) : AT(0x74000000) { *wma.o(.bss .bss.* COMMON) }
	.ape_vars ADDR(.ape) + SIZEOF(.ape) (NOLOAD) : AT(0x75000000) { *ape.o(.bss .bss.* COMMON) . = ALIGN(4); ape_end = .; }
	.mp2_vars ADDR(.mp2) + SIZEOF(.mp2) (NOLOAD) : AT(0x76000000) { *wav.o(.bss .bss.* COMMON) . = ALIGN(4); mp2_end = .; }
	.film_vars ADDR(.film) + SIZEOF(.film) (NOLOAD) : AT(0x77000000) { *mjpeg.o(.bss .bss.* COMMON) }
	.synth_vars ADDR(.synth) + SIZEOF(.synth) (NOLOAD) : AT(0x7b000000) { *synth.o(.bss .bss.* COMMON) *minute.o(.bss .bss.* COMMON) }
	ASSERT(SIZEOF(.synth) + SIZEOF(.synth_vars) <= __codec_most - 16, "the instrument of Pulse is too big")
	.bookcover_vars ADDR(.bookcover) + SIZEOF(.bookcover) (NOLOAD) : AT(0x7c000000) { *bookcover.o(.bss .bss.* COMMON) . = ALIGN(4); bookcover_part = .; }
	__bookcover_most = 12K;
	ASSERT(SIZEOF(.bookcover) <= __bookcover_most, "what both parts of the covers of EPUBs need is too big")
	__bookcover_part_most = __codec_start + __codec_most - 16 - bookcover_part & ~511; /* whole sectors */
	.bookcover0 bookcover_part : AT(0x6c100000) { *bookcover.o(.bookcover_JPEG .bookcover_JPEG_const) . = ALIGN(4); }
	.bookcover1 bookcover_part : AT(0x6c200000) { *bookcover.o(.bookcover_PNG .bookcover_PNG_const) . = ALIGN(4); }
	.bookcover1_vars ADDR(.bookcover1) + SIZEOF(.bookcover1) (NOLOAD) : AT(0x7c200000) { *bookcover.o(.bookcover_PNG_vars) }
	ASSERT(SIZEOF(.bookcover0) <= __bookcover_part_most, "what makes the cover of a book from a JPEG is too big")
	ASSERT(SIZEOF(.bookcover1) + SIZEOF(.bookcover1_vars) <= __bookcover_part_most, "what makes the cover of a book from a PNG is too big")
	ASSERT(SIZEOF(.film) + SIZEOF(.film_vars) <= __codec_most - 16, "the decoder for films is too big")
	ASSERT(MAX(MAX(SIZEOF(.mp3) + SIZEOF(.mp3_vars), SIZEOF(.mp2) + SIZEOF(.mp2_vars)),
		SIZEOF(.aac) + SIZEOF(.aac_vars)) <= __codec_most - 16, "a decoder is too big")
	.light __codec_start : AT(0x69000000) { *(.light*) . = ALIGN(4); } /* at the start and at the end (AT_LIGHT in hw.h) */
	.start __codec_start : AT(0x69200000) { *start.o(.start*) *nand.o(.start*) __start_late = .; *(.start*) . = ALIGN(4); __start_end = .; }
	/* While the player starts, .light is loaded over the first of that, and before it the list of what the image has, 15 sectors (load.c) */
	__light_most = 12 * 512;
	__light_place = 15 * 512; /* LIGHT_PLACE in codec.h */
	ASSERT(SIZEOF(.light) <= __light_most && __start_late - __codec_start >= __light_place, "the light would lie over what the start still needs")
	/* parts/start.bin has both, the system's file only the first: this is there for whoever has called player_start_code() (AT_AGAIN in hw.h) */
	.again __start_end : AT(LOADADDR(.start) + SIZEOF(.start)) { *(.again*) . = ALIGN(4); }
	ASSERT(SIZEOF(.start) + SIZEOF(.again) <= __codec_most, "too much for player_start_code()")
	.trial art_wall : AT(0x69300000) { *(.trial*) *trial.o(.rodata .rodata.*) . = ALIGN(4); } /* the end of a trial (AT_TRIAL in hw.h): it uses what player_start_code() brings */
	ASSERT(SIZEOF(.trial) <= __app_most, "the end of a trial is too big")
	/* In the system's file that is packed, with the fourth part in front of it, and this at the end, which puts both into their places (start.s) */
	.unpack __codec_start + __codec_most - __unpack_most : AT(ADDR(.unpack)) { *(.unpack) . = ALIGN(4); }
	ASSERT(SIZEOF(.start) <= __codec_most - __unpack_most && SIZEOF(.unpack) <= __unpack_most, "too much for the start")
	ASSERT(MAX(MAX(SIZEOF(.vorbis) + SIZEOF(.vorbis_vars), SIZEOF(.wma) + SIZEOF(.wma_vars)), MAX(SIZEOF(.ape) + SIZEOF(.ape_vars),
		SIZEOF(.flac) + SIZEOF(.flac_vars))) <= __codec_most - 16, "a decoder is too big")

	/* The short messages that show_toast() reads while it shows one (SAID() in shell/shell.h). Their addresses only say where in this file they are. Nobody is at 0,
	 * as that is none */
	.said 0 : AT(0x5e900000) { LONG(0) *(.said) . = ALIGN(4); }
	ASSERT(SIZEOF(.said) <= 1024, "show_toast() takes what lies higher for a text in memory")
	/* The fifth part of the system, in front of the variables. It is a file in the image like what is loaded later, and the start reads it before any of that
	 * (load_begins() in load.c). So it has only functions that nobody else calls: tools/test_parts.py */
	.fifth : AT(0x69100000) {
		__fifth_start = .;
		*tags.o(.text.tag_id3 .text.id3_tag .text.text_of .text.excerpt_at .text.song_text .text.squeeze .text.size7 .text.be32)
		*fs.o(.text.f_truncate .text.f_done .text.dir_remove .text.f_getfree) *library.o(.text.rec_dir .text.lists_spare) *shell.o(.text.app_play)
		. = ALIGN(4);
		__fifth_end = .;
	} > LOW
	ASSERT(SIZEOF(.fifth) <= 2048, "load_by_strip() brings 2 KB at the most")

	/* The system itself, in all four memories: they are equally fast (docs/HARDWARE.md).
	 * What does not fit into one goes to the next that would take it (--enable-non-contiguous-regions in the Makefile), and so
	 * does all that comes after it, even if there is still room. So what is large and in one piece comes early, and at the end of the first
	 * two come many small functions: at most the next one of them stays empty. All else that is free lies in .text and .rest, which take
	 * the code of any file. */
	.more : {
		__more_start = .;
		KEEP(*(.more_head))
		/* USB recovery (recovery.c) still needs these while a computer sends another system over the rest of this one */
		*ui.o(.text.usb_powered) *power.o(.text.quiesce* .text.reset* .text.power_restart) *usbdev.o(.text.usb_off) *clock.o(.text.cpu_speed)
		*library.o(.text .text.* .rodata .rodata.* .data .data.*) *settings.o(.text .text.* .rodata .rodata.* .data .data.*)
		*style.o(.text .text.* .rodata .rodata.* .data .data.*) *covers.o(.text .text.* .rodata .rodata.* .data .data.*)
		*chime.o(.text .text.* .rodata .rodata.* .data .data.*)
		*powermenu.o(.text .text.* .rodata .rodata.* .data .data.*) *bt.o(.text .text.* .rodata .rodata.* .data .data.*)
		*bt_hw.o(.text .text.* .rodata .rodata.* .data .data.*) *recovery.o(.text .text.* .rodata .rodata.* .data .data.*)
		*trial.o(.text .text.* .rodata .rodata.* .data .data.*) *tags.o(.text .text.* .rodata .rodata.* .data .data.*)
		*glyphs.o(.text .text.* .rodata .rodata.* .data .data.*)
		*lists.o(.text .text.* .rodata .rodata.* .data .data.*) *lyrics.o(.text .text.* .rodata .rodata.* .data .data.*)
		*fs.o(.text.mount_volume .text.dir_register .text.follow_path .text.dir_next .text.create_chain .text.get_fileinfo .text.get_fat .text.put_fat
			.text.remove_chain .text.find_bitmap .text.put_utf .text.dir_sdi .text.check_fs .text.change_bitmap) /* FatFs: the large ones */
		*fs.o(.text.store_xdir .text.dir_clear .text.dir_alloc .text.f_mount .text.sync_window .text.init_alloc_info
			.text.get_ldnumber .text.validate .text.move_window .text.fill_* .text.x*_sum .text.sum_sfn .text.f_close* .text.f_drop .text.st_* .text.clst2sect
			.text.ld_*)
		*fs.o(.text.f_goto .text.f_settle .text.f_unload) /* the smallest ones, before one that has no room any more */
		*fs.o(.text.found_which .text.turn .text.f_drop .text.sync_fs .text.load_*xdir .text.dir_read* .text.dir_find* .text.f_open)
		*fs.o(.text.f_found .text.f_soon) *libapp.o(.more.flush) *fs.o(.text.f_readdir .text.f_opendir .text.f_sync) *ui.o(.text.ui_mark .text.ui_message .text.ui_center) /* and these fill what is left */
		*fs.o(.text .text.*)
		. = ALIGN(4);
		__more_end = .;
	} > MORE
	/* The variables of these; cleared at startup (start.s) */
	.xbss (NOLOAD) : {
		__xbss_start = .;
		*library.o(.bss .bss.* COMMON) *settings.o(.bss .bss.* COMMON) *keep.o(.settings.bss .settings.bss.*) *style.o(.bss .bss.* COMMON) *covers.o(.bss .bss.* COMMON)
		*radio.o(.bss .bss.* COMMON) *tapes.o(.bss .bss.* COMMON)
		*lyrics.o(.extra) *videos.o(.extra) *steps.o(.extra) *player.o(.extra) *eq.o(.extra) /* no controller needs these: so there is room for the fifth part */
		. = ALIGN(4);
		__xbss_end = .;
	} > XTRA
	.xtra (NOLOAD) : { *(EXCLUDE_FILE(*recovery.o) .xtra*) . = ALIGN(4); } > XTRA /* that one's alignment would leave a hole here */
	/* Variables of files that hand nothing of them to a controller; cleared at startup, too */
	.gap (NOLOAD) : {
		__gap_start = .;
		*fs.o(.bss .bss.* COMMON) *bt.o(.bss .bss.* COMMON) *viz.o(.bss .bss.* COMMON) *alarm.o(.extra) *ui.o(.bss .bss.* COMMON) *gfx.o(.bss .bss.* COMMON)
		*keys.o(.bss .bss.* COMMON) *chime.o(.bss .bss.* COMMON) *powermenu.o(.bss .bss.* COMMON)
		. = ALIGN(4);
		__gap_end = .;
	} > GAP
	/* The same in a place that lay idle */
	.tail (NOLOAD) : { __tail_start = .; *audio.o(.bss COMMON) *tempo.o(.bss COMMON) . = ALIGN(4); __tail_end = .; } > TAIL
	/* And one in the main memory, which every controller reaches */
	.edge (NOLOAD) : { __edge_start = .; *nand.o(.bss COMMON) *keys.o(.bss COMMON) *places.o(.bss COMMON) . = ALIGN(4); __edge_end = .; } > EDGE
	.extra (NOLOAD) : { __extra_start = .; *(.extra*) *bt_hw.o(.bss .bss.* COMMON) *powermenu.o(.bss .bss.* COMMON) . = ALIGN(4); __extra_end = .; } > LOW /* all these are cleared at startup, too */
	/* The third part: what the second has no room for. The first piece that does not fit closes a place for all that come after it, also for those that
	 * would. So the large ones come first and the many small ones last: not more than one of those is left empty */
	.side : {
		__side_start = .;
		*nand.o(.more .more.*) *eq.o(.more .more.*) *shell.o(.more) *ui.o(.more .more.*) *alarm.o(.more .more.*) *steps.o(.more .more.* .text.steps_poll) *player.o(.text.player_go) *shell.o(.text.card_changed .text.bt_menu) *libapp.o(.more.draw)
		*audio.o(.text.audio_last) *libapp.o(.more.index_at) /* they fill what is left */
		*audio.o(.more .more.*) *lcd.o(.more .more.*) *player.o(.more .more.*)
		*library.o(.text .text.* .rodata .rodata.*) *settings.o(.text .text.* .rodata .rodata.*)
		*style.o(.text .text.* .rodata .rodata.*) *covers.o(.text .text.* .rodata .rodata.*)
		*chime.o(.text .text.* .rodata .rodata.*)
		*powermenu.o(.text .text.* .rodata .rodata.*) *bt.o(.text .text.* .rodata .rodata.*)
		*bt_hw.o(.text .text.* .rodata .rodata.*) *recovery.o(.text .text.* .rodata .rodata.*)
		*trial.o(.text .text.* .rodata .rodata.*) *tags.o(.text .text.* .rodata .rodata.*)
		*usbdev.o(.text .text.*) *usbdev.o(.rodata .rodata.*) *speed.o(.text .text.* .rodata .rodata.*)
		*alarm.o(.text .text.* .rodata .rodata.*)
		*glyphs.o(.text .text.* .rodata .rodata.*) *app.o(.text .text.* .rodata .rodata.*) *load.o(.text .text.* .rodata .rodata.*)
		*lang.o(.text .text.* .rodata .rodata.*)
		*lists.o(.text .text.* .rodata .rodata.*) *lyrics.o(.text .text.* .rodata .rodata.*)
		*shell.o(.text .text.*)
		. = ALIGN(4);
		__side_end = .;
	} > SIDE
	/* The fourth part: where the variables leave room. It has no file of its own (tools/mkstart.py). Only functions belong here: constants that are
	 * always there lie above 0x120000, so that a text of the system can be told from one out of a file by its place. Large ones first, too */
	.fourth : AT(0x7f000000) {
		__fourth_start = .;
		*tempo.o(.text .text.*) *places.o(.text .text.*)
		*shell.o(.text.tele_update .text.np_text* .text.entry .text.entries .text.np_levels .text.light_tick .text.apply_volume .text.say .text.list_count
			.text.is_playing .text.viz_begin .text.small_sign .text.overlay .text.light_up .text.show_dir .text.over_close .text.play_request .text.redraw .text.ui_hush .text.sounding)
		*shell.o(.text .text.*)
		. = ALIGN(4);
		__fourth_end = .;
	} > FOUR
	.hitext : {
		*(.hicode*) *(.hirodata*)
		*viz.o(.text .text.*) *gfx.o(.text .text.*) *ui.o(.text .text.*) *crash.o(.text .text.*) *power.o(.text .text.*) *keys.o(.text .text.*)
		*guard.o(.text .text.*) *route.o(.text .text.*) *sd.o(.text .text.*) *nand.o(.text .text.*) *clock.o(.text .text.*) *diskio.o(.text .text.*)
		. = ALIGN(4);
	} > HI
	.text : {
		*(.text._start)
		*(.rodata .rodata.* .hirodata*) /* the texts of the shell are one piece */
		*(.text .text.* .hicode* .more .more.*)
		*(.data .data.*)
		. = ALIGN(4);
	} > CODE
	.rest : {
		*(.text .text.* .hicode* .more .more.*)
		*(.rodata .rodata.* .hirodata*)
		*(.data .data.*)
		. = ALIGN(4);
	} > HI
	__file_most = ORIGIN(HI) + LENGTH(HI) - ORIGIN(CODE);
	__code_free = LENGTH(CODE) - SIZEOF(.text) + LENGTH(HI) - SIZEOF(.hitext) - SIZEOF(.rest); /* tools/test_parts.py */
	__more_free = LENGTH(MORE) - SIZEOF(.more); /* and what is left at the end of these, as the next piece was too long */
	__side_free = LENGTH(SIDE) - SIZEOF(.side);
	__fourth_free = LENGTH(FOUR) - SIZEOF(.fourth);
	.lowbss (NOLOAD) : { *(.lowbss.more) *(.lowbss.song) *(.lowbss*) . = ALIGN(4); } > LOW
	ASSERT(song_in == more_buf + 9216 + 4608, "usbdisk.c needs one of these behind the other")
	usb_stays_part = more_buf + 16384;
	.usb_stays usb_stays_part : AT(0x4f180000) { *usbdisk.o(.usb_asks .usb_asks_const) *usbalarm.o(.usbalarm.text* .usbalarm.rodata* .usbalarm.data*) . = ALIGN(4); }
	ASSERT(SIZEOF(.usb_stays) <= __usb_stays_most && usb_stays_part + __usb_stays_most == song_in + 8192, "what stays beside the drives is too big")
	.voice shared_buf : AT(0x69700000) { *voice.o(.voice.text* .voice.rodata* .voice.data*) . = ALIGN(4); } /* the voices of clipapp.c, where else sound would lie */
	ASSERT(SIZEOF(.voice) <= 9216, "the voices are too big")
	.books_open strip : AT(0x43100000) { *books.o(.books_open .books_open_const) . = ALIGN(4); } /* what opens a book, in the buffer for drawing */
	.books_lists strip : AT(0x43200000) { *books.o(.books_lists .books_lists_const) . = ALIGN(4); } /* and its menu and lists, whenever a button is pressed there */
	.rec_once strip : AT(0x44100000) { *recapp.o(.rec_once) *recorder.o(.rec_once) . = ALIGN(4); } /* and for a recording, before it hears anything */
	/* the same for the drives at a computer: before it sees them, and when it has written and is gone */
	.usb_once strip : AT(0x4f100000) { *usbapp.o(.usb_once .usb_once_const) *usbdisk.o(.usb_once .usb_once_const) . = ALIGN(4); }
	.usb_claim strip : AT(0x4f140000) { *fs.o(.usb_claim .usb_claim_data) . = ALIGN(4); } /* and if it was cut off in the middle of something (claim.h) */
	.settings strip : AT(0x4f500000) { *keep.o(.settings.text* .settings.rodata*) *(.settings .settings.table) . = ALIGN(4); } /* and what reads and writes the settings, and reads the listener's own theme */
	.folder   strip : AT(0x4f600000) { *library.o(.folder .folder.*) . = ALIGN(4); } /* and what reads a folder for the list on show */
	.clock_set strip : AT(0x4f800000) { *clockapp.o(.clock_set .clock_set_const) . = ALIGN(4); } /* and what sets the clock, with the next times of all alarms */
	.bss (NOLOAD) : {
		__bss_start = .;
		/* Any payload's USB result block lands at a fixed 0x102000, so the host
		 * can always read_mem2 0x102000 without looking the address up. */
		*(.bss.result)
		*(.bss.notes)
		*(.bss.codec_mem) /* here nand_look() leaves its notes */
		/* The table of the processor's exceptions (crash.c) lies at a multiple of 256: these small ones fill the gap before it. */
		*sd.o(.bss .bss.*) *clock.o(.bss .bss.*) *guard.o(.bss .bss.*) *power.o(.bss .bss.*)
		*(.bss.table)
		*(.bss .bss.* COMMON)
		. = ALIGN(4);
		__bss_end = .;
	} > BSS
	ASSERT(codec_mem + 0x4b00 <= 0x107000, "notes that would not survive the way into USB recovery")
	.charge_draws disk_ahead : AT(0x6a800000) { *(.charge_draws*) . = ALIGN(4); } /* what draws the liquid while the player charges (chargeapp.c): in the same place */
	ASSERT(SIZEOF(.charge_draws) <= __figure_most, "what draws the liquid is too big")
	.figure disk_ahead : AT(0x6a000000) { *(.figure*) . = ALIGN(4); } /* the pictures in short lists (AT_FIGURE in hw.h): where the storages read ahead */
	__figure_most = 8 * 512; /* DISK_LENT in library.h */
	ASSERT(SIZEOF(.figure) <= __figure_most, "the pictures in short lists take more than the storages lend")
	.rare disk_ahead + 2 * 512 : AT(0x6ac00000) { *(.rare*) . = ALIGN(4); } /* and what is AT_RARE, behind what the read-ahead keeps meanwhile (diskio.c) */
	__rare_most = 6 * 512; /* RARE_BYTES in load.h */
	ASSERT(SIZEOF(.rare) <= __rare_most, "what is rare takes more than there is of the read-ahead")
	.ripple disk_ahead + 2 * 512 : AT(0x6ae00000) { *(.ripple*) . = ALIGN(4); } /* and the rings of light from a socket (AT_RIPPLE), in the same place */
	ASSERT(SIZEOF(.ripple) <= __rare_most, "the rings of light take more than there is of the read-ahead")
	/* The startup picture shares the music buffers, and what is AFTER_PICTURE (hw.h) behind them; not cleared. The wallpaper follows. */
	ASSERT(__bss_end <= ORIGIN(FOUR), "too many variables")
	.noinit 0x10a000 (NOLOAD) : { *(.noinit*) } > BSS
	.after_picture (NOLOAD) : { *(.after_picture*) . = ALIGN(4); __after_picture_end = .; } > BSS
	ASSERT(__after_picture_end <= art_wall, "too much in the place of the startup picture")
	/* What is left for more variables: tools/test_parts.py */
	__bss_free = ORIGIN(FOUR) - __bss_end;
	__low_free = ORIGIN(LOW) + LENGTH(LOW) - ADDR(.lowbss) - SIZEOF(.lowbss);
	__xtra_free = ORIGIN(XTRA) + LENGTH(XTRA) - ADDR(.xtra) - SIZEOF(.xtra);
	__gap_free = ORIGIN(GAP) + LENGTH(GAP) - __gap_end;
	__tail_free = ORIGIN(TAIL) + LENGTH(TAIL) - __tail_end;
	__edge_free = ORIGIN(EDGE) + LENGTH(EDGE) - __edge_end;
	__after_picture_free = art_wall - __after_picture_end;
	__stack_bottom = ORIGIN(STK);
	__stack_top = ORIGIN(STK) + LENGTH(STK);
	/DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) *(.note*) }
}
