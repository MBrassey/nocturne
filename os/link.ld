/* The memory (ATJ2157, 224 KB @ 0x100000, 32 KB each @ 0x158000 and 0x300000):
 *   0x100000-0x101fff  the boot ROM's own (do not touch: its USB recovery is used without a restart, recovery.c)
 *   0x102000-0x109fff  variables; 0x10a000 music buffers (startup picture); 0x10f600 wallpaper, or a program (app.h)
 *   0x112000-0x117fff  stack (24 KB, the MP3 decoder needs 17 KB)
 *   0x118000-0x11fdff  variables, buffers of sound and pictures (the maker's USB loader, until the system runs)
 *   0x120000-0x12ffff  code + rodata + data (64 KB; 0x130000 = ADFU-reboot magic word), at its end the decoder in use (the start of the system)
 *   0x158000-0x15ffff  more variables, among them what Music has on show, or the variables of a program
 *   0x200000-0x202fff  the third part of the system (side.bin); 0x203000 the storage driver's tables, and from 0x205000 its code (nand.c)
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
	STK  (rw)  : ORIGIN = 0x112000, LENGTH = 24K
	LOW  (rw)  : ORIGIN = 0x118000, LENGTH = 0x7e00 /* free once running; the boot loader's last lines are above */
	XTRA (rw)  : ORIGIN = 0x158000, LENGTH = 32K
	SIDE (rwx) : ORIGIN = 0x200000, LENGTH = 12K
	MORE (rwx) : ORIGIN = 0x300000, LENGTH = 32K
	HI   (rwx) : ORIGIN = 0x130010, LENGTH = 0x7db0 /* above the magic word, to what outlives a restart: the steps, the health record (crash.h) and the note for the boot loader (power.c) */
}

/* pictures the host loads with the system */
art_boot = 0x10a000;
art_wall = 0x10f600;
steps = 0x137dc0; /* 64 bytes (steps.h) */
__app_most = 0x2a00;       /* of a program; its variables, at least */
__app_vars_most = 14000;
__codec_most = LENGTH(CODEC); /* CODEC_PLACE in codec.h */
__song_cover = 1440;       /* the last one of the covers in sight, SMALL_BYTES in coverart.h */
__libapp_words_most = 2 * 512; /* the constants of the Library lie behind its variables */
__libapp_part_most = 1944;    /* one of three parts of the Library, at the most; the rest of it is in front of that */
libapp_part = art_wall + __app_most - __libapp_part_most;
__radio_most = 6144;       /* RADIO_PLACE there */
__photos_part_most = 8 * 512; /* one of six parts of Photos; the rest of it is in front of that */
photos_part = art_wall + __app_most - __photos_part_most;

NOCROSSREFS(.photos0 .photos1 .photos2 .photos3 .photos4 .photos5) /* only one of them is there */
NOCROSSREFS(.libapp0 .libapp1 .libapp2)
__files_part_most = 9 * 512; /* the same for the two parts of Files */
files_part = art_wall + __app_most - __files_part_most;
NOCROSSREFS(.files0 .files1)
__usb_alarm_most = 5 * 512; /* what an alarm needs while a computer has the storages: usbalarm.c */
__cover_shared = 1176;     /* what the parts for covers hand to each other, at the end of that place (coverart.h) */
__cover_most = (__app_most - __cover_shared) / 512 * 512;
NOCROSSREFS(.coverfind .coverjpeg .covermore .coverkeep .coverpng .coverbook .coverfilm)

/* The parts that are in memory only while they are needed (load.h) are linked with the rest, one over the other. Each
 * becomes a file in the firmware image (Makefile, tools/image.py). The addresses they are loaded from, as the linker
 * understands it, mean nothing: they only have to differ. What only one of them needs of the files that are always there
 * is linked with it. tools/test_parts.py makes sure that nobody calls what may not be there. */
SECTIONS {
	/* First, because the first match takes a section. */
	.photos0  photos_part : AT(0x41100000) { *photos.o(.photos_HEADS .photos_HEADS_const) . = ALIGN(4); }
	.photos1  photos_part : AT(0x41200000) { *photos.o(.photos_JPEG .photos_JPEG_const) . = ALIGN(4); }
	.photos2  photos_part : AT(0x41300000) { *photos.o(.photos_MORE .photos_MORE_const) . = ALIGN(4); }
	.photos3  photos_part : AT(0x41400000) { *photos.o(.photos_MENU .photos_MENU_const) . = ALIGN(4); }
	.photos4  photos_part : AT(0x41500000) { *photos.o(.photos_VIEW .photos_VIEW_const) . = ALIGN(4); }
	.photos5  photos_part : AT(0x41600000) { *photos.o(.photos_GRID .photos_GRID_const) . = ALIGN(4); }
	.photos   art_wall : AT(0x41000000) { KEEP(*photos.o(.app_head)) *photos.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.videos   art_wall : AT(0x42000000) { KEEP(*videos.o(.app_head)) *videos.o(.text .text.* .rodata .rodata.* .data .data.*)
		*main.o(.text.app_volume) *player.o(.text.player_film) . = ALIGN(4); }
	.books    art_wall : AT(0x43000000) { KEEP(*books.o(.app_head)) *books.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.recorder art_wall : AT(0x44000000) { KEEP(*recapp.o(.app_head)) *recapp.o(.text .text.* .rodata .rodata.* .data .data.*) *recorder.o(.text .text.* .rodata .rodata.* .data .data.*)
		*adc.o(.text .text.* .rodata .rodata.* .data .data.*) *main.o(.text.recapp_message) *fs.o(.text.f_again) . = ALIGN(4); }
	.clockapp art_wall : AT(0x45000000) { KEEP(*clockapp.o(.app_head)) *clockapp.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.toneapp  art_wall : AT(0x46000000) { KEEP(*toneapp.o(.app_head)) *toneapp.o(.text .text.* .rodata .rodata.* .data .data.*) *main.o(.text.app_sound)
		*eq.o(.text.tone_shape .text.tone_band .text.tone_rate) . = ALIGN(4); }
	.libapp0  libapp_part : AT(0x47200000) { *libapp.o(.libapp_TAGS) . = ALIGN(4); }
	.libapp1  libapp_part : AT(0x47300000) { *libapp.o(.libapp_RARE) . = ALIGN(4); }
	.libapp2  libapp_part : AT(0x47400000) { *libapp.o(.libapp_PAGE .libapp_PAGE.words) . = ALIGN(4); }
	.libapp   art_wall : AT(0x47000000) { KEEP(*libapp.o(.app_head)) *libapp.o(.app_name .text .text.* .data .data.*) . = ALIGN(4); }
	.radioapp art_wall : AT(0x48000000) { KEEP(*radioapp.o(.app_head)) *radioapp.o(.text .text.* .rodata .rodata.* .data .data.*) *main.o(.text.air_view) . = ALIGN(4); }
	.files0   files_part : AT(0x49100000) { *files.o(.files_DISKS .files_DISKS_const) . = ALIGN(4); }
	.files1   files_part : AT(0x49200000) { *files.o(.files_FOLDER .files_FOLDER_const) *library.o(.text.is_own) . = ALIGN(4); }
	.files    art_wall : AT(0x49000000) { KEEP(*files.o(.app_head)) *files.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.fileask  art_wall : AT(0x4a000000) { KEEP(*fileask.o(.app_head)) *fileask.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.filejob  art_wall : AT(0x4b000000) { KEEP(*filejob.o(.app_head)) *filejob.o(.text .text.* .rodata .rodata.* .data .data.*)
		/* what only it needs of FatFs */
		*fs.o(.text.entry_at* .text.f_openat .text.f_remove .text.f_moveat .text.f_settle .text.f_where .text.f_name .text.f_stat .text.f_chmod) . = ALIGN(4); }
	.card     art_wall : AT(0x4c000000) { KEEP(*card.o(.app_head)) *card.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.stepsapp art_wall : AT(0x4d000000) { KEEP(*stepsapp.o(.app_head)) *stepsapp.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.memos    art_wall : AT(0x4e000000) { KEEP(*memos.o(.app_head)) *memos.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.usbapp   art_wall : AT(0x4f000000) { KEEP(*usbapp.o(.app_head)) *usbapp.o(.text .text.* .rodata .rodata.* .data .data.*) *usbdisk.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.coverfind art_wall : AT(0x4d100000) { KEEP(*coverfind.o(.app_head)) *coverfind.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.coverjpeg art_wall : AT(0x4d200000) { KEEP(*coverjpeg.o(.app_head)) *coverjpeg.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.covermore art_wall : AT(0x4d300000) { KEEP(*covermore.o(.app_head)) *covermore.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.coverkeep art_wall : AT(0x4d400000) { KEEP(*coverkeep.o(.app_head)) *coverkeep.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.coverpng art_wall : AT(0x4d500000) { KEEP(*coverpng.o(.app_head)) *coverpng.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.coverbook art_wall : AT(0x4d600000) { KEEP(*coverbook.o(.app_head)) *coverbook.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.coverfilm art_wall : AT(0x4d700000) { KEEP(*coverfilm.o(.app_head)) *coverfilm.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.coverfind_vars ADDR(.coverfind) + SIZEOF(.coverfind) (NOLOAD) : AT(0x5d100000) { *coverfind.o(.bss .bss.* COMMON) }
	.coverjpeg_vars ADDR(.coverjpeg) + SIZEOF(.coverjpeg) (NOLOAD) : AT(0x5d200000) { *coverjpeg.o(.bss .bss.* COMMON) }
	.covermore_vars ADDR(.covermore) + SIZEOF(.covermore) (NOLOAD) : AT(0x5d300000) { *covermore.o(.bss .bss.* COMMON) }
	.coverkeep_vars ADDR(.coverkeep) + SIZEOF(.coverkeep) (NOLOAD) : AT(0x5d400000) { *coverkeep.o(.bss .bss.* COMMON) }
	.coverpng_vars ADDR(.coverpng) + SIZEOF(.coverpng) (NOLOAD) : AT(0x5d500000) { *coverpng.o(.bss .bss.* COMMON) }
	.coverbook_vars ADDR(.coverbook) + SIZEOF(.coverbook) (NOLOAD) : AT(0x5d700000) { *coverbook.o(.bss .bss.* COMMON) }
	.coverfilm_vars ADDR(.coverfilm) + SIZEOF(.coverfilm) (NOLOAD) : AT(0x5d800000) { *coverfilm.o(.bss .bss.* COMMON) }
	.cover_vars art_wall + __app_most - __cover_shared (NOLOAD) : AT(0x5d600000) { *(.cover_vars) }
	ASSERT(SIZEOF(.cover_vars) <= __cover_shared, "the parts for covers share too much")
	ASSERT(MAX(MAX(MAX(SIZEOF(.coverbook) + SIZEOF(.coverbook_vars), SIZEOF(.coverfind) + SIZEOF(.coverfind_vars)), SIZEOF(.coverjpeg) + SIZEOF(.coverjpeg_vars)), MAX(MAX(SIZEOF(.coverpng) + SIZEOF(.coverpng_vars), SIZEOF(.coverfilm) + SIZEOF(.coverfilm_vars)),
		MAX(SIZEOF(.covermore) + SIZEOF(.covermore_vars), SIZEOF(.coverkeep) + SIZEOF(.coverkeep_vars)))) <= __app_most - __cover_shared, "a part for covers is too big")
	ASSERT(MAX(MAX(MAX(SIZEOF(.coverbook), SIZEOF(.coverfind)), SIZEOF(.coverjpeg)), MAX(MAX(SIZEOF(.coverpng), SIZEOF(.coverfilm)), MAX(SIZEOF(.covermore), SIZEOF(.coverkeep)))) <= __cover_most,
		"a part for covers is too long to be loaded")
	ASSERT(SIZEOF(.photos) <= __app_most - __photos_part_most, "what is common to the parts of Photos is too big")
	ASSERT(MAX(MAX(SIZEOF(.photos0), SIZEOF(.photos1)), MAX(MAX(SIZEOF(.photos2), SIZEOF(.photos5)), MAX(SIZEOF(.photos3), SIZEOF(.photos4)))) <= __photos_part_most, "a part of Photos is too big")
	ASSERT(SIZEOF(.videos) <= __app_most, "Videos is too big")
	ASSERT(SIZEOF(.books) <= __app_most, "Books is too big")
	ASSERT(SIZEOF(.recorder) <= __app_most, "the Recorder is too big")
	ASSERT(SIZEOF(.memos) <= __app_most, "the list of the Recorder is too big")
	ASSERT(SIZEOF(.clockapp) <= __app_most, "the Clock is too big")
	ASSERT(SIZEOF(.toneapp) <= __app_most, "the Equalizer is too big")
	ASSERT(SIZEOF(.libapp) <= __app_most - __libapp_part_most, "what is common to the parts of the Library is too big")
	ASSERT(MAX(MAX(SIZEOF(.libapp0), SIZEOF(.libapp1)), SIZEOF(.libapp2)) <= __libapp_part_most, "a part of the Library is too big")
	ASSERT(SIZEOF(.stepsapp) <= __app_most, "the step counter is too big")
	ASSERT(SIZEOF(.radioapp) <= __app_most, "the radio's screen is too big")
	ASSERT(SIZEOF(.files) <= __app_most - __files_part_most, "what is common to the parts of Files is too big")
	ASSERT(MAX(SIZEOF(.files0), SIZEOF(.files1)) <= __files_part_most, "a part of Files is too big")
	ASSERT(SIZEOF(.fileask) <= __app_most, "the questions of Files are too big")
	ASSERT(SIZEOF(.filejob) <= __app_most, "the copying of Files is too big")
	ASSERT(SIZEOF(.card) <= __app_most, "the card's program is too big")
	ASSERT(SIZEOF(.usbapp) <= __app_most, "copying by USB is too big")

	/* What Music has on show (library.c, covers.c), and over it the variables of the programs. The covers lie at its end, and the one of a
	 * song at the very end: it has its place while a program is under Now playing, too, but only over what that does not have to keep (app.h). */
	.lists (NOLOAD) : { __lists_start = .; *(.lists) . = __lists_start + __app_vars_most - 4 * __song_cover; *(.lists.end) __lists_end = .; } > XTRA
	ASSERT(__lists_end == __lists_start + __app_vars_most, "the covers are not where they belong")
	.photos_vars   ADDR(.lists) (NOLOAD) : AT(0x51000000) { *photos.o(.bss .bss.* COMMON) }
	.videos_vars   ADDR(.lists) (NOLOAD) : AT(0x52000000) { *videos.o(.bss .bss.* COMMON) }
	.books_vars    ADDR(.lists) (NOLOAD) : AT(0x53000000) { *books.o(.bss .bss.* COMMON) }
	.recorder_vars ADDR(.lists) (NOLOAD) : AT(0x54000000) { *recapp.o(.bss .bss.* COMMON) *recorder.o(.bss .bss.* COMMON) *adc.o(.bss .bss.* COMMON) }
	.clockapp_vars ADDR(.lists) (NOLOAD) : AT(0x55000000) { *clockapp.o(.bss .bss.* COMMON) }
	.toneapp_vars  ADDR(.lists) (NOLOAD) : AT(0x56000000) { *toneapp.o(.bss .bss.* COMMON) }
	.libapp_vars   ADDR(.lists) (NOLOAD) : AT(0x57000000) { *libapp.o(.bss .bss.* COMMON) . = ALIGN(4); __libapp_stays = .; *libapp.o(.brief) }
	libapp_words = ADDR(.lists) + __app_vars_most - __libapp_words_most;
	.libapp_words  libapp_words : AT(0x47100000) { *libapp.o(.rodata .rodata.*) . = ALIGN(4); }
	ASSERT(SIZEOF(.libapp_words) <= __libapp_words_most, "the Library has too many constants")
	ASSERT(ADDR(.lists) + SIZEOF(.libapp_vars) <= libapp_words, "the Library has too many variables")
	.radioapp_vars ADDR(.lists) (NOLOAD) : AT(0x58000000) { *radioapp.o(.bss .bss.* COMMON) }
	.files_vars    ADDR(.lists) (NOLOAD) : AT(0x59000000) { *files.o(.bss .bss.* COMMON) __files_stays = .; *files.o(.brief) }
	.fileask_vars  ADDR(.lists) (NOLOAD) : AT(0x5a000000) { *fileask.o(.bss .bss.* COMMON) }
	.filejob_vars  ADDR(.lists) (NOLOAD) : AT(0x5b000000) { *filejob.o(.bss .bss.* COMMON) }
	.card_vars     ADDR(.lists) (NOLOAD) : AT(0x5c000000) { *card.o(.bss .bss.* COMMON) }
	.stepsapp_vars ADDR(.lists) (NOLOAD) : AT(0x5d000000) { *stepsapp.o(.bss .bss.* COMMON) }
	.memos_vars    ADDR(.lists) (NOLOAD) : AT(0x5e000000) { *memos.o(.bss .bss.* COMMON) }
	ASSERT(MAX(MAX(__libapp_stays, __files_stays), ADDR(.memos_vars) + SIZEOF(.memos_vars)) <= __lists_end - __song_cover, "a program has too many variables that have to stay under Now playing")
	.usbapp_vars   ADDR(.lists) (NOLOAD) : AT(0x5f000000) { *usbapp.o(.bss .bss.* COMMON) *usbdisk.o(.bss .bss.* COMMON) *usbalarm.o(.usbalarm.bss*) }
	ASSERT(SIZEOF(.usbapp_vars) <= SIZEOF(.lists), "copying by USB has too many variables")
	.help ADDR(.lists) : AT(0x5f100000) { KEEP(*(.help)) . = ALIGN(4); } /* the sentences that explain Settings (help.h) */
	ASSERT(MAX(MAX(SIZEOF(.files_vars), SIZEOF(.fileask_vars)), MAX(SIZEOF(.filejob_vars), SIZEOF(.card_vars))) <= SIZEOF(.lists), "Files has too many variables")
	ASSERT(MAX(MAX(MAX(SIZEOF(.photos_vars), SIZEOF(.videos_vars)), MAX(SIZEOF(.books_vars), SIZEOF(.recorder_vars))),
		MAX(MAX(SIZEOF(.clockapp_vars), SIZEOF(.toneapp_vars)), MAX(SIZEOF(.libapp_vars), MAX(SIZEOF(.stepsapp_vars), SIZEOF(.radioapp_vars))))) <= SIZEOF(.lists),
		"a program has too many variables")

	/* The decoders. None is there at the start: then this place holds what nobody needs later (AT_START in hw.h). */
	__codec_start = ORIGIN(CODEC);
	.mp3  __codec_start : AT(0x60000000) { *mp3.o(.text .text.* .rodata .rodata.* .data .data.* .more.once .hirodata*) . = ALIGN(4); }
	.aac  __codec_start : AT(0x61000000) { *aac.o(.text .text.* .rodata .rodata.* .data .data.* .more.once .hirodata*) *m4a.o(.text .text.* .rodata .rodata.* .data .data.* .more.once .hirodata*) . = ALIGN(4); }
	.flac __codec_start : AT(0x62000000) { *flac.o(.text .text.* .rodata .rodata.* .data .data.* .more.once .hirodata*) . = ALIGN(4); }
	.vorbis __codec_start : AT(0x63000000) { *vorbis.o(.text .text.* .rodata .rodata.* .data .data.* .more.once .hirodata*) . = ALIGN(4); }
	.wma  __codec_start : AT(0x64000000) { *wma.o(.text .text.* .rodata .rodata.* .data .data.* .more.once .hirodata*) . = ALIGN(4); }
	.ape  __codec_start : AT(0x65000000) { *ape.o(.text .text.* .rodata .rodata.* .data .data.* .more.once .hirodata*) . = ALIGN(4); }
	.mp2  __codec_start : AT(0x66000000) { *mp2.o(.text .text.* .rodata .rodata.* .data .data.* .more.once .hirodata*) *wav.o(.text .text.* .rodata .rodata.* .data .data.*) . = ALIGN(4); }
	.film __codec_start : AT(0x67000000) { *mjpeg.o(.text .text.* .rodata .rodata.* .data .data.*) *videos.o(.film) . = ALIGN(4); } /* for Videos */
	/* The radio with its recordings, for no song plays meanwhile. Its variables are always there (.xbss, .extra). */
	.radio __codec_start : AT(0x68000000) { *radio.o(.text .text.* .rodata .rodata.* .data .data.*) *radio_hw.o(.text .text.* .rodata .rodata.* .data .data.*)
		*tapes.o(.text .text.* .rodata .rodata.* .data .data.*) *audio.o(.text.audio_ring .text.audio_left) . = ALIGN(4); }
	ASSERT(SIZEOF(.radio) <= __radio_most, "the radio is too big")
	.flac_vars ADDR(.flac) + SIZEOF(.flac) (NOLOAD) : AT(0x72000000) { *flac.o(.bss .bss.* COMMON) }
	.vorbis_vars ADDR(.vorbis) + SIZEOF(.vorbis) (NOLOAD) : AT(0x73000000) { *vorbis.o(.bss .bss.* COMMON) }
	.wma_vars ADDR(.wma) + SIZEOF(.wma) (NOLOAD) : AT(0x74000000) { *wma.o(.bss .bss.* COMMON) }
	.ape_vars ADDR(.ape) + SIZEOF(.ape) (NOLOAD) : AT(0x75000000) { *ape.o(.bss .bss.* COMMON) }
	.mp2_vars ADDR(.mp2) + SIZEOF(.mp2) (NOLOAD) : AT(0x76000000) { *wav.o(.bss .bss.* COMMON) }
	.film_vars ADDR(.film) + SIZEOF(.film) (NOLOAD) : AT(0x77000000) { *mjpeg.o(.bss .bss.* COMMON) }
	ASSERT(SIZEOF(.film) + SIZEOF(.film_vars) <= __codec_most - 16, "the decoder for films is too big")
	ASSERT(MAX(MAX(SIZEOF(.mp3), SIZEOF(.mp2) + SIZEOF(.mp2_vars)), MAX(SIZEOF(.aac), SIZEOF(.flac))) <= __codec_most, "a decoder is too big")
	.start __codec_start : AT(__codec_start) { *(.start*) . = ALIGN(4); }
	ASSERT(SIZEOF(.start) <= __codec_most, "too much for the start")
	ASSERT(MAX(MAX(SIZEOF(.vorbis) + SIZEOF(.vorbis_vars), SIZEOF(.wma) + SIZEOF(.wma_vars)), MAX(SIZEOF(.ape) + SIZEOF(.ape_vars),
		SIZEOF(.flac) + SIZEOF(.flac_vars))) <= __codec_most - 16, "a decoder is too big")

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
		*fs.o(.text.mount_volume .text.dir_register .text.follow_path) *fs.o(.text.dir_read* .text.dir_next .text.load_xdir) /* FatFs: some large ones */
		*fs.o(.text.store_xdir .text.f_readdir .text.dir_remove .text.dir_clear .text.dir_alloc .text.f_mount .text.sync_window .text.init_alloc_info
			.text.get_ldnumber .text.validate .text.move_window .text.fill_* .text.x*_sum .text.sum_sfn .text.f_close* .text.f_drop .text.st_* .text.clst2sect
			.text.ld_* .text.f_goto)
		*fs.o(.text .text.*)
		. = ALIGN(4);
		__more_end = .;
	} > MORE
	/* The variables of these; cleared at startup (start.s) */
	.xbss (NOLOAD) : {
		__xbss_start = .;
		*library.o(.bss .bss.* COMMON) *settings.o(.bss .bss.* COMMON) *style.o(.bss .bss.* COMMON) *covers.o(.bss .bss.* COMMON)
		*radio.o(.bss .bss.* COMMON) *tapes.o(.bss .bss.* COMMON)
		. = ALIGN(4);
		__xbss_end = .;
	} > XTRA
	.xtra (NOLOAD) : { *(.xtra*) . = ALIGN(4); } > XTRA
	.extra (NOLOAD) : { __extra_start = .; *(.extra*) . = ALIGN(4); __extra_end = .; } > LOW /* cleared at startup, too */
	/* The third part: what the second has no room for */
	.side : {
		__side_start = .;
		*library.o(.text .text.* .rodata .rodata.*) *settings.o(.text .text.* .rodata .rodata.*)
		*style.o(.text .text.* .rodata .rodata.*) *covers.o(.text .text.* .rodata .rodata.*)
		*chime.o(.text .text.* .rodata .rodata.*)
		*powermenu.o(.text .text.* .rodata .rodata.*) *bt.o(.text .text.* .rodata .rodata.*)
		*bt_hw.o(.text .text.* .rodata .rodata.*) *recovery.o(.text .text.* .rodata .rodata.*)
		*trial.o(.text .text.* .rodata .rodata.*) *tags.o(.text .text.* .rodata .rodata.*)
		*usbdev.o(.text .text.* .rodata .rodata.*) *speed.o(.text .text.* .rodata .rodata.*)
		*alarm.o(.text .text.* .rodata .rodata.*)
		*glyphs.o(.text .text.* .rodata .rodata.*) *app.o(.text .text.* .rodata .rodata.*) *load.o(.text .text.* .rodata .rodata.*)
		*lists.o(.text .text.* .rodata .rodata.*) *lyrics.o(.text .text.* .rodata .rodata.*)
		*eq.o(.more .more.*) *nand.o(.more .more.*) *main.o(.more) *lcd.o(.more .more.*) *audio.o(.more .more.*) *player.o(.more .more.*)
		*alarm.o(.more .more.*) *ui.o(.more .more.*) *steps.o(.more .more.*)
		*libc.o(.text .text.*) *guard.o(.text .text.*) *wires.o(.text .text.*) *route.o(.text .text.*)
		*main.o(.more.*) /* one large piece */
		. = ALIGN(4);
		__side_end = .;
	} > SIDE
	.hitext : {
		*(.hicode*) *(.hirodata*)
		*viz.o(.text .text.*) *gfx.o(.text .text.*) *ui.o(.text .text.*) *crash.o(.text .text.*) *power.o(.text .text.*) *keys.o(.text .text.*)
		*guard.o(.text .text.*) *route.o(.text .text.*) *sd.o(.text .text.*) *nand.o(.text .text.*) *clock.o(.text .text.*) *diskio.o(.text .text.*)
		. = ALIGN(4);
	} > HI
	.text : {
		*(.text._start)
		*(.rodata .rodata.* .hirodata*) /* the texts of main.c are one piece */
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
	__code_free = LENGTH(CODE) - SIZEOF(.text) + LENGTH(HI) - SIZEOF(.hitext) - SIZEOF(.rest); /* tools/test_parts.py */
	.lowbss (NOLOAD) : { *(.lowbss.more) *(.lowbss.song) *(.lowbss*) . = ALIGN(4); } > LOW
	ASSERT(song_in == more_buf + 9216, "usbdisk.c needs one of these behind the other")
	.books_open strip : AT(0x43100000) { *books.o(.books_open .books_open_const) . = ALIGN(4); } /* what opens a book, in the buffer for drawing */
	.usb_once strip : AT(0x4f100000) { *usbapp.o(.usb_once .usb_once_const) *usbdisk.o(.usb_once .usb_once_const) . = ALIGN(4); } /* the same for the drives at a computer: before it sees them */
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
	usb_alarm_part = codec_mem + 16384; /* behind the page of the drives that is there: usbdisk.c */
	.usbalarm usb_alarm_part : AT(0x4f200000) { *usbalarm.o(.usbalarm.text* .usbalarm.rodata* .usbalarm.data*) . = ALIGN(4); }
	ASSERT(SIZEOF(.usbalarm) <= __usb_alarm_most, "what an alarm needs at a computer is too big")
	/* The startup picture shares the music buffers; not cleared. */
	ASSERT(__bss_end <= 0x10a000, "variables overlap the pictures")
	.noinit 0x10a000 (NOLOAD) : { *(.noinit*) } > BSS
	ASSERT(SIZEOF(.noinit) <= 0x5600 && (SIZEOF(.noinit) == 0 || SIZEOF(.noinit) >= 21820), "startup picture does not match the music buffers")
	__stack_bottom = ORIGIN(STK);
	__stack_top = ORIGIN(STK) + LENGTH(STK);
	/DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) *(.note*) }
}
