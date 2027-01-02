# The system: a02os.bin (loaded to 0x120000, entered at 0x120001), more.bin and side.bin, its other parts (0x300000 and 0x200000), and in parts/ what is read
# when it is needed: programs (src/app.h), decoders and the radio. The small programs beside it, for the start, the installation and for trials, are in
# boot/boot.mk, and the tests of single files in host/tests.mk.
export PATH := $(abspath ../toolchain/root/usr/bin):$(PATH)
CC = arm-none-eabi-gcc
OBJCOPY = arm-none-eabi-objcopy
SIZE = arm-none-eabi-size
# A file gets its name when it is complete: one that a build leaves half done, because it was broken off, would count as finished the next time.
DONE = mv $@.new $@
BINARY = $(OBJCOPY) -O binary $(1) $< $@.new && $(DONE)

ARCH = -mthumb -mcpu=cortex-m4 -mfpu=fpv4-sp-d16 -mfloat-abi=hard
VERSION := $(shell cat ../VERSION)
NUMBER := $(shell awk -F. '{ print $$1 * 65536 + $$2 * 256 + $$3 }' ../VERSION)
CFLAGS = -DVERSION=\"$(VERSION)\" $(ARCH) -Os -fno-ipa-vrp -g -Wall -Wextra -std=gnu99 -ffreestanding -fno-builtin-printf \
	-ffunction-sections -fdata-sections -Isrc -Ilib/fatfs -Ilib/minimp3
LDFLAGS = $(ARCH) -nostartfiles -nostdlib -Wl,-T,link.ld -Wl,--gc-sections -Wl,--enable-non-contiguous-regions \
	-Wl,--no-warn-rwx-segments -Wl,-Map,a02os.map

SRCS = src/start.s src/shell/shell.c src/orbit.c src/lcd.c src/sd.c src/nand.c src/diskio.c src/fs.c src/capital.c src/libc.c src/feed.c src/library.c \
	src/lists.c src/lyrics.c src/settings.c src/keep.c src/places.c src/style.c src/covers.c src/audio.c src/keys.c src/player.c src/tempo.c src/tags.c src/mp3.c \
	src/mp3enc.c src/quiet.c src/voice.c src/room.c src/mp2.c src/wav.c src/flac.c src/aac.c src/m4a.c src/vorbis.c src/wma.c src/ape.c src/mjpeg.c src/eq.c \
	src/ui.c src/adc.c src/radio.c src/radio_hw.c src/tapes.c src/recorder.c src/recapp.c src/memos.c src/route.c src/guard.c src/power.c src/recovery.c \
	src/powermenu.c src/chime.c src/bt.c src/bt_hw.c src/crash.c src/alarm.c src/app.c src/load.c src/coverfind.c src/coverjpeg.c src/covermore.c src/coverkeep.c \
	src/coverpng.c src/coverviz.c src/photos.c src/videos.c src/books.c src/clockapp.c src/alarmsapp.c src/ringapp.c src/toneapp.c src/clipapp.c src/libapp.c \
	src/bigapp.c src/stepsapp.c src/pulseapp.c src/liquidapp.c src/synth.c src/shapes.c src/minute.c src/radioapp.c src/dial.c src/files.c src/fileask.c \
	src/filejob.c src/card.c src/usbapp.c src/langapp.c src/updateapp.c src/nameapp.c src/namejob.c src/epubapp.c src/recsetapp.c src/aboutapp.c src/shelf.c \
	src/bookshelf.c src/bookcover.c src/chargeapp.c src/usbdisk.c src/usbalarm.c src/steps.c src/turned.c src/wires.c src/clock.c src/speed.c src/gfx.c src/glyphs.c src/lang.c \
	src/assets.c src/viz.c src/trial.c src/usbdev.c

OBJS = $(addprefix build/,$(addsuffix .o,$(basename $(SRCS))))
OF = $(patsubst %,build/src/%.o,$(1))

# These have to be fast
$(call OF,aac eq synth): CFLAGS += -O2
$(call OF,viz): CFLAGS += -fno-reorder-blocks -fno-tree-forwprop # as quick as with -O2, and 390 bytes smaller
$(call OF,gfx): CFLAGS += -fno-schedule-insns2 -fno-if-conversion # others that save bytes cost each picture up to 2 ms, in rows()
$(call OF,tempo): CFLAGS += -fno-schedule-insns2 -fno-if-conversion -fno-cse-follow-jumps -fno-tree-dominator-opts # as fast as without
$(call OF,libc): CFLAGS += -O2 -fno-tree-loop-distribute-patterns
$(call OF,mp3 mp3enc): CFLAGS += -fno-reorder-blocks -fno-inline-functions-called-once # quicker, as well as smaller
$(call OF,quiet voice): CFLAGS += -O2
$(call OF,mp3enc quiet voice room): CFLAGS += -fno-math-errno -ffp-contract=off # the last one: so the bytes are the same as on a computer
# The others are to be small: tools/smaller.py has found out what helps
include smaller.mk
$(OBJS): CFLAGS += $(SMALLER_$(basename $(@F)))

# Variables of one file side by side: shorter code to reach them. But not half a library's tables that nobody needs
$(filter-out $(call OF,mp2),$(OBJS)): CFLAGS += -fno-data-sections
# The linker puts equal texts of all files together, in the part that is always in memory. Those of programs and decoders are to stay with them. (optimize("O2")
# for one function of a file switches that on again for all of it: then objcopy has to say so.)
LOADED = keep mp3 mp3enc quiet voice room mp2 wav flac aac m4a vorbis wma ape adc radio radio_hw tapes recorder recapp memos app coverfind coverjpeg covermore \
	coverkeep coverpng coverviz photos videos books clockapp alarmsapp ringapp toneapp clipapp libapp bigapp stepsapp pulseapp liquidapp synth shapes minute \
	radioapp dial files fileask filejob card usbapp langapp updateapp nameapp namejob epubapp recsetapp aboutapp shelf bookshelf bookcover chargeapp usbdisk usbalarm \
	trial
$(call OF,$(LOADED)): CFLAGS += -fno-merge-constants
$(call OF,toneapp epubapp photos videos shelf bookcover ape flac wav): THEN = $(OBJCOPY) --set-section-flags '.rodata.str*=alloc,readonly,data,contents' $@.new
# The tables of a switch would lie outside the parts that take turns
$(call OF,photos stepsapp epubapp): CFLAGS += -fno-tree-switch-conversion
# All of these files is a part
$(call OF,usbalarm): THEN = $(OBJCOPY) --prefix-alloc-sections=.usbalarm $@.new # its place is not known before that of the variables: link.ld
$(call OF,orbit): THEN = $(OBJCOPY) --prefix-alloc-sections=.figure $@.new
$(call OF,keep): THEN = $(OBJCOPY) --prefix-alloc-sections=.settings $@.new
$(call OF,voice): THEN = $(OBJCOPY) --prefix-alloc-sections=.voice $@.new
$(call OF,updateapp): CFLAGS += -DVERSION_NUMBER=$(NUMBER)

PARTS = fifth said start trial light figure charge_draws rare ripple settings folder coverfind coverjpeg covermore coverkeep coverpng coverviz photos photos0 photos1 photos2 \
	photos3 photos4 photos5 photos6 photos7 photos8 photos_shared videos books books_open books_lists recorder rec_once memos clockapp clockapp_words clock_set \
	alarmsapp alarmsapp_words ringapp toneapp libapp libapp0 libapp1 libapp2 libapp_words bigapp bigapp0 bigapp1 bigapp2 bigapp3 bigapp_words stepsapp \
	stepsapp0 stepsapp1 stepsapp2 stepsapp3 stepsapp4 pulseapp liquidapp synth radioapp radioapp0 radioapp1 radioapp2 files files0 files1 fileask filejob \
	card usbapp usb_once usb_claim usb_stays langapp updateapp nameapp namejob epub epub0 epub1 epub2 epub3 epub_shared aboutapp recsetapp clipapp voice shelf \
	shelf0 shelf1 bookshelf bookshelf0 bookshelf1 bookcover bookcover0 bookcover1 chargeapp help mp3 mp3enc quiet mp2 aac flac vorbis wma ape film radio \
	lang
all: a02os.bin more.bin side.bin $(PARTS:%=parts/%.bin) boot/stub.bin boot/panel.bin boot/page.bin boot/shot.bin boot/usbtest.bin

# Everything that tools/nocturne.py puts on a player or runs there, with its sum. The list comes last, and is the last line's own sum: after a build that
# was broken off, or that made only some of the files, they do not fit, and nothing gets onto a player (damaged() there)
SENT = a02os.bin more.bin side.bin $(PARTS:%=parts/%.bin) $(sort $(wildcard art/*.art)) art/startup.pic \
	$(addprefix boot/,stub.bin panel.bin page.bin mend.bin mend_write.bin net.bin net_quiet.bin)
all: files.sum
files.sum: $(SENT) always
	@sha256sum $(SENT) >$@.new && s=$$(sha256sum <$@.new) && echo "$$s" >>$@.new && $(DONE)
.PHONY: always

build/%.o: %.c src/*.h lib/fatfs/*.h $(MAKEFILE_LIST) ../VERSION
	@mkdir -p $(@D)
	@$(CC) $(CFLAGS) -c $< -o $@.new
	@$(THEN)
	@$(DONE)
build/src/shell/shell.o: $(wildcard src/shell/*.[ch]) # compiled as one piece
build/src/fs.o: lib/fatfs/ff.c
build/src/style.o: art/boot.pal
build/%.o: %.s $(MAKEFILE_LIST)
	@mkdir -p $(@D)
	@$(CC) $(ARCH) -c $< -o $@.new && $(DONE)
a02os.elf: $(OBJS) link.ld
	@$(CC) $(CFLAGS) $(LDFLAGS) $(OBJS) -lgcc -o $@.new && $(DONE)

a02os.bin: a02os.elf ../tools/mkstart.py
	@$(OBJCOPY) -O binary -j .text -j .unpack -j .hitext -j .rest $< $@.new
	@python3 ../tools/mkstart.py $< $@.new && $(DONE)
	@$(SIZE) $<
more.bin: a02os.elf
	$(call BINARY,-j .more)
side.bin: a02os.elf
	$(call BINARY,-j .side)
parts/%.bin: a02os.elf
	@mkdir -p parts
	$(call BINARY,-j .$*$(if $(filter start,$*), -j .again)$(if $(filter photos,$*), -j .photos_shared))
parts/lang.bin: ../tools/mklang.py src/*.c src/shell/*.c $(wildcard ../lang/*.txt)
	@mkdir -p parts
	python3 ../tools/mklang.py --make $@.new && $(DONE)

include host/tests.mk boot/boot.mk

clean:
	rm -f a02os.elf a02os.bin more.bin side.bin a02os.map $(TESTS) host/*.elf
	rm -rf build parts

.PHONY: all route-test arm-test clean
