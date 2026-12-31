# A02-OS build. Output: a02os.bin (load at 0x120000, enter at 0x120001), more.bin and side.bin, its other parts (0x300000, 0x200000), and in parts/
# what is read when it is needed: programs (src/app.h), decoders and the radio.
export PATH := $(abspath ../toolchain/root/usr/bin):$(PATH)
CC = arm-none-eabi-gcc
OBJCOPY = arm-none-eabi-objcopy
SIZE = arm-none-eabi-size
# A file gets its name when it is complete: one that a build leaves half done, because it was broken off, would count as finished the next time.
DONE = mv $@.new $@
BINARY = $(OBJCOPY) -O binary $(1) $< $@.new && $(DONE)

ARCH = -mthumb -mcpu=cortex-m4 -mfpu=fpv4-sp-d16 -mfloat-abi=hard
VERSION := $(shell cat ../VERSION)
CFLAGS = -DVERSION=\"$(VERSION)\" $(ARCH) -Os -fno-ipa-vrp -g -Wall -Wextra -std=gnu99 -ffreestanding -fno-builtin-printf \
	-ffunction-sections -fdata-sections -Isrc -Ilib/fatfs -Ilib/minimp3
LDFLAGS = $(ARCH) -nostartfiles -nostdlib -Wl,-T,link.ld -Wl,--gc-sections -Wl,--enable-non-contiguous-regions \
	-Wl,--no-warn-rwx-segments -Wl,-Map,a02os.map

SRCS = src/start.s src/main.c src/lcd.c src/sd.c src/nand.c src/diskio.c src/fs.c src/capital.c \
	src/libc.c src/feed.c src/library.c src/lists.c src/lyrics.c src/settings.c src/style.c src/covers.c src/audio.c src/keys.c src/player.c src/tags.c src/mp3.c src/mp2.c src/wav.c src/flac.c src/aac.c src/m4a.c src/vorbis.c src/wma.c src/ape.c src/mjpeg.c src/eq.c src/ui.c src/adc.c src/radio.c src/radio_hw.c src/tapes.c src/recorder.c src/recapp.c src/memos.c \
	src/route.c src/guard.c src/power.c src/recovery.c src/powermenu.c src/chime.c src/bt.c src/bt_hw.c src/crash.c \
	src/alarm.c src/app.c src/load.c src/coverfind.c src/coverjpeg.c src/covermore.c src/coverkeep.c src/coverpng.c src/coverbook.c src/coverfilm.c src/photos.c src/videos.c src/books.c src/clockapp.c src/toneapp.c src/libapp.c src/stepsapp.c src/radioapp.c src/files.c src/fileask.c src/filejob.c src/card.c src/usbapp.c src/usbdisk.c src/usbalarm.c src/steps.c src/wires.c src/clock.c src/speed.c src/gfx.c src/glyphs.c src/assets.c \
	src/viz.c src/trial.c src/usbdev.c

OBJS = $(addprefix build/,$(addsuffix .o,$(basename $(SRCS))))
build/src/viz.o build/src/aac.o build/src/eq.o: CFLAGS += -O2
build/src/libc.o: CFLAGS += -O2 -fno-tree-loop-distribute-patterns
build/src/mp3.o: CFLAGS += -fno-reorder-blocks -fno-inline-functions-called-once # quicker, as well as smaller
# smaller, where speed does not matter
build/src/main.o build/src/fs.o build/src/bt.o build/src/ui.o build/src/library.o build/src/style.o: CFLAGS += -fno-move-loop-invariants
build/src/bt.o build/src/recapp.o build/src/recorder.o build/src/powermenu.o build/src/glyphs.o build/src/fs.o: CFLAGS += -fno-tree-dominator-opts -fno-move-loop-invariants
build/src/glyphs.o: CFLAGS += -fno-schedule-insns2 -fno-tree-forwprop
build/src/books.o: CFLAGS += -fno-tree-sra -fno-schedule-insns2 -fno-ssa-phiopt -fno-if-conversion -fno-move-loop-invariants -fno-section-anchors -fno-tree-loop-im -fno-partial-inlining -fno-caller-saves
build/src/main.o build/src/alarm.o build/src/clockapp.o build/src/usbalarm.o: CFLAGS += -fno-schedule-insns2
build/src/clockapp.o build/src/usbalarm.o: CFLAGS += -fno-tree-dominator-opts -fno-move-loop-invariants -fno-if-conversion -fno-tree-loop-im -fno-ssa-phiopt -fno-optimize-sibling-calls -fno-guess-branch-probability
build/src/clockapp.o: CFLAGS += -fno-caller-saves -fno-ipa-bit-cp -fno-auto-inc-dec -fno-cse-follow-jumps -fno-tree-forwprop -fno-reorder-blocks
build/src/steps.o: CFLAGS += -fno-tree-loop-optimize -fno-schedule-insns2 -fno-tree-fre -fno-tree-sink
build/src/player.o: CFLAGS += -fno-tree-forwprop -fno-inline-small-functions -fno-optimize-sibling-calls -fno-schedule-insns2 -fno-tree-dominator-opts -fno-tree-ter -fno-tree-fre
build/src/wires.o: CFLAGS += -fno-inline-functions-called-once -fno-tree-ch -fno-move-loop-invariants -fno-optimize-sibling-calls -fno-schedule-insns2 -fno-reorder-blocks
build/src/radioapp.o: CFLAGS += -fno-tree-dominator-opts -fno-move-loop-invariants -fno-if-conversion -fno-tree-loop-im -fno-schedule-insns2 -fno-tree-forwprop \
	-fno-inline-small-functions -fno-optimize-sibling-calls -fno-caller-saves
build/src/photos.o: CFLAGS += -fno-tree-switch-conversion # such tables would lie outside its parts
build/src/coverfind.o: CFLAGS += -fno-tree-loop-im -fno-tree-dominator-opts -fira-algorithm=priority
build/src/coverjpeg.o: CFLAGS += -fno-tree-loop-im -fno-guess-branch-probability -fno-tree-forwprop -fno-schedule-insns2 -fno-optimize-sibling-calls \
	-fno-tree-slsr -fno-tree-tail-merge -fno-reorder-blocks -fno-tree-sink -fno-tree-fre -fno-move-loop-invariants -fira-algorithm=priority -fno-tree-ter \
	-fno-if-conversion -fno-caller-saves -fno-tree-scev-cprop -fipa-cp-clone
build/src/usbapp.o build/src/usbdisk.o: CFLAGS += -fno-reorder-blocks -fno-schedule-insns2 -fno-if-conversion -fno-tree-dominator-opts \
	-fno-optimize-sibling-calls -fno-move-loop-invariants
build/src/usbapp.o: CFLAGS += -fno-thread-jumps -fno-ssa-phiopt -fno-caller-saves -fno-tree-tail-merge -fno-tree-loop-im -fno-tree-pre -fno-tree-ter
build/src/usbdisk.o: CFLAGS += -fno-section-anchors -fno-tree-forwprop -fno-tree-dce
build/src/usbalarm.o: CFLAGS += -fno-ivopts -fno-tree-forwprop -fno-caller-saves
# The linker puts equal texts of all files together, in the part that is always in memory. Those of programs and decoders are to stay with
# them.
$(patsubst %,build/src/%.o,coverfind coverjpeg covermore coverkeep coverpng coverbook coverfilm photos videos books recapp recorder adc memos clockapp toneapp libapp stepsapp files fileask filejob card usbapp usbdisk usbalarm mp3 mp2 wav aac m4a flac vorbis wma ape radio radio_hw tapes): CFLAGS += -fno-merge-constants
# (optimize("O2") for one function of a file switches that on again for all of it.)
build/src/usbalarm.o: THEN = $(OBJCOPY) --prefix-alloc-sections=.usbalarm $@.new # its place is not known before that of the variables: link.ld
build/src/toneapp.o: THEN = $(OBJCOPY) --set-section-flags '.rodata.str*=alloc,readonly,data,contents' $@.new
build/src/main.o: CFLAGS += -fno-reorder-blocks -fno-inline-small-functions -fno-if-conversion -fno-optimize-sibling-calls -fno-tree-tail-merge \
	-fno-tree-dominator-opts -fno-ssa-phiopt -fno-tree-sink -fno-caller-saves -fno-tree-coalesce-vars -fno-tree-sra -fschedule-insns -fno-tree-pta
build/src/gfx.o: CFLAGS += -fno-schedule-insns2 -fno-if-conversion # others that save bytes cost each picture up to 2 ms, in rows()
build/src/library.o: CFLAGS += -fno-if-conversion -fno-caller-saves -fno-inline-functions-called-once -fno-optimize-sibling-calls \
	-fno-schedule-insns2 -fno-cse-follow-jumps -fno-tree-loop-im -fno-ipa-cp -fno-tree-tail-merge -fno-tree-ch -fno-auto-inc-dec -fno-tree-slsr -fipa-vrp
build/src/lists.o: CFLAGS += -fno-tree-dce -fno-tree-dominator-opts -fno-guess-branch-probability
build/src/lyrics.o: CFLAGS += -fno-move-loop-invariants
build/src/settings.o: CFLAGS += -fno-reorder-blocks -fno-forward-propagate -fno-inline-small-functions -fno-schedule-insns2 -fno-split-wide-types \
	-fno-tree-loop-im -fno-tree-dominator-opts -fno-tree-loop-optimize -fno-move-loop-invariants
build/src/style.o: CFLAGS += -fno-toplevel-reorder -fno-gcse -fno-tree-tail-merge -fno-schedule-insns2 -fno-tree-reassoc
build/src/bt.o: CFLAGS += -fno-ipa-cp -fno-optimize-sibling-calls -fno-inline-functions-called-once -fno-if-conversion -fno-tree-sink \
	-fno-reorder-blocks -fno-tree-fre -fno-schedule-insns2 -fno-ssa-phiopt -fno-tree-loop-optimize -fno-forward-propagate -fno-auto-inc-dec
build/src/chime.o: CFLAGS += -fno-reorder-blocks -fno-tree-loop-im -fno-tree-dominator-opts -fno-tree-scev-cprop -fno-schedule-insns2 -fno-tree-sink -fno-tree-vrp
build/src/keys.o: CFLAGS += -fno-tree-coalesce-vars
build/src/capital.o: CFLAGS += -fno-inline-functions-called-once -fno-ivopts -fno-schedule-insns2 -fno-move-loop-invariants
build/src/diskio.o: CFLAGS += -fno-tree-dominator-opts -fno-tree-tail-merge -fno-tree-coalesce-vars
build/src/route.o: CFLAGS += -fno-expensive-optimizations
build/src/covers.o: CFLAGS += -fno-move-loop-invariants -fno-tree-forwprop -fno-schedule-insns2 -fno-tree-loop-optimize -fno-code-hoisting -fno-tree-dce \
	-fno-guess-branch-probability -fno-tree-ch -fno-forward-propagate
build/src/powermenu.o: CFLAGS += -fno-optimize-sibling-calls -fno-if-conversion -fno-schedule-insns2
build/src/usbdev.o: CFLAGS += -fno-tree-tail-merge -fno-schedule-insns2 -fno-if-conversion -fno-optimize-sibling-calls -fno-tree-forwprop \
	-fno-tree-loop-optimize -fno-ssa-phiopt
build/src/fs.o: CFLAGS += -fno-if-conversion -fno-ssa-phiopt -fno-schedule-insns2 -fno-tree-sink -fira-algorithm=priority
build/src/tags.o: CFLAGS += -fno-if-conversion -fno-tree-loop-optimize -fno-move-loop-invariants -fno-schedule-insns2 -fno-tree-ch -fno-tree-coalesce-vars \
	-fno-tree-dominator-opts -fno-optimize-sibling-calls
# variables of one file side by side: shorter code to reach them. But not half a library's tables that nobody needs
$(filter-out build/src/mp2.o,$(OBJS)): CFLAGS += -fno-data-sections
build/src/filejob.o: CFLAGS += -fno-guess-branch-probability -fno-tree-dominator-opts -fno-if-conversion -fno-schedule-insns2 -fno-optimize-sibling-calls \
	-fno-hoist-adjacent-loads -fno-tree-loop-im -fno-reorder-blocks -fno-move-loop-invariants -fno-caller-saves
# the largest program, and it has little to do at a time
build/src/libapp.o: CFLAGS += -fno-section-anchors -fno-tree-forwprop -fno-schedule-insns2 -fno-move-loop-invariants -fno-forward-propagate \
	-fira-algorithm=priority -fno-tree-dominator-opts -fno-reorder-blocks -fno-tree-loop-im -fno-tree-vrp -fno-if-conversion -fno-thread-jumps \
	-fno-optimize-sibling-calls -fno-tree-tail-merge -fno-ipa-modref -finline-stringops -fschedule-fusion -fno-split-wide-types -fno-tree-sink
# six parts of it take turns behind the seventh
PHOTOS = -fno-tree-loop-im -fno-inline-small-functions -fira-loop-pressure -fno-schedule-insns2 -fno-tree-dominator-opts -fno-optimize-sibling-calls \
	-fno-forward-propagate -fno-guess-branch-probability -fno-reorder-blocks -fno-tree-tail-merge
build/src/photos.o: CFLAGS += $(PHOTOS)

PARTS = start coverfind coverjpeg covermore coverkeep coverpng coverbook coverfilm photos photos0 photos1 photos2 photos3 photos4 photos5 videos books books_open recorder memos clockapp toneapp libapp libapp0 libapp1 libapp2 libapp_words stepsapp radioapp files files0 files1 fileask filejob card usbapp usb_once usbalarm help mp3 mp2 aac flac vorbis wma ape film radio
all: a02os.bin more.bin side.bin $(PARTS:%=parts/%.bin) boot/stub.bin boot/panel.bin boot/page.bin boot/shot.bin boot/usbtest.bin

# Everything that tools/nocturne.py puts on a player or runs there, with its sum. The list comes last, and is the last line's own sum: after a build that
# was broken off, or that made only some of the files, they do not fit, and nothing gets onto a player (damaged() there)
SENT = a02os.bin more.bin side.bin $(PARTS:%=parts/%.bin) $(sort $(wildcard art/*.art)) art/startup.pic \
	$(addprefix boot/,stub.bin panel.bin page.bin mend.bin net.bin net_quiet.bin)
all: files.sum
files.sum: $(SENT) always
	@sha256sum $(SENT) >$@.new && s=$$(sha256sum <$@.new) && echo "$$s" >>$@.new && $(DONE)
.PHONY: always

build/%.o: %.c src/*.h lib/fatfs/*.h Makefile ../VERSION
	@mkdir -p $(@D)
	@$(CC) $(CFLAGS) -c $< -o $@.new
	@$(THEN)
	@$(DONE)
build/src/fs.o: lib/fatfs/ff.c
build/src/style.o: art/boot.pal
build/%.o: %.s Makefile
	@mkdir -p $(@D)
	@$(CC) $(ARCH) -c $< -o $@.new && $(DONE)
a02os.elf: $(OBJS) link.ld
	@$(CC) $(CFLAGS) $(LDFLAGS) $(OBJS) -lgcc -o $@.new && $(DONE)

a02os.bin: a02os.elf
	$(call BINARY,-j .text -j .start -j .hitext -j .rest)
	@$(SIZE) $<
more.bin: a02os.elf
	$(call BINARY,-j .more)
side.bin: a02os.elf
	$(call BINARY,-j .side)
parts/%.bin: a02os.elf
	@mkdir -p parts
	$(call BINARY,-j .$*)

# Host tests: speaker/headphone route state machine (scenarios + fuzzed privacy invariants); button
# holds and shuffle order; buttons and headphone jack on their common wire; the sound queue and the
# player's own sounds on a model of the DMA channel; the card layer on a card that is pulled,
# exchanged and damaged; the drivers of the card and of the display on models of their controllers, of good
# and bad cards and of the panel; recordings into file systems of all kinds in the own storage;
# the radio on a model of its chip, and damaged lists of stations; Bluetooth on a model of the module and
# headphones that come and go; packed fonts and icons; capital letters; the clock at every speed of the processor;
# what the equalizer does to each pitch and to loud music
HOST = cc -O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined -fno-sanitize-recover=undefined -Isrc -Ihost -Ilib/fatfs -o $@ $(filter %.c,$^)
host/route_test: host/route_test.c src/route.c
	$(HOST)
host/logic_test: host/logic_test.c
	$(HOST)
host/audio_test: host/audio_test.c src/audio.c src/feed.c
	$(HOST) -Wno-pointer-to-int-cast -DSIM -lm
host/radio_test: host/radio_test.c src/radio.c src/radio_hw.c src/wires.c src/feed.c
	$(HOST) -Wno-pointer-to-int-cast -Wno-unused-function -DSIM
host/motion_test: host/motion_test.c src/radio_hw.c src/wires.c src/steps.c src/stepsapp.c # the last is part of it
	$(subst src/stepsapp.c,,$(HOST)) -DSIM --param asan-globals=0 -ffunction-sections -fdata-sections -Wl,--gc-sections -Wno-unused-function -Wno-pointer-to-int-cast -Wno-clobbered -lm
host/stations_test: host/stations_test.c src/radio.c src/radioapp.c # which is part of it
	$(subst src/radioapp.c,,$(HOST)) -DSIM --param asan-globals=0 -ffunction-sections -fdata-sections -Wl,--gc-sections -Wno-unused-function
host/chime_test: host/chime_test.c src/audio.c src/chime.c src/feed.c
	$(HOST) -Wno-pointer-to-int-cast -DSIM -lm
host/wire_test: host/wire_test.c src/keys.c src/route.c src/guard.c
	$(HOST) -DSIM
host/bt_test: host/bt_test.c src/bt.c # which is part of it
	$(subst src/bt.c,,$(HOST)) -DSIM
host/disk_test: host/disk_test.c src/diskio.c
	$(HOST) -DSIM
host/sd_test: host/sd_test.c src/sd.c
	$(HOST) -DSIM -Wno-pointer-to-int-cast
host/chain_test: host/chain_test.c src/diskio.c src/fs.c src/capital.c lib/fatfs/ff.c
	$(subst lib/fatfs/ff.c,,$(HOST)) -DSIM
host/lcd_test: host/lcd_test.c src/lcd.c
	$(HOST) -DSIM -Wno-pointer-to-int-cast
host/gfx_test: host/gfx_test.c src/gfx.c src/glyphs.c src/assets.c src/capital.c
	$(HOST) -DSIM -lm
host/capital_test: host/capital_test.c src/capital.c lib/fatfs/ffunicode.c # which is part of it
	$(subst lib/fatfs/ffunicode.c,,$(HOST))
host/clock_test: host/clock_test.c src/clock.c src/speed.c
	$(HOST) -DSIM
# -Dnoreturn=: in these two, power_recovery() does come back
host/usbdev_test: host/usbdev_test.c host/usbhw.c src/usbdev.c src/clock.c src/speed.c
	$(HOST) -DSIM -Dnoreturn= -DVERSION='"3.10.12"' -Wno-pointer-to-int-cast
host/usbdisk_test: host/usbdisk_test.c host/usbhw.c src/usbdisk.c src/usbdev.c src/clock.c src/speed.c
	$(HOST) -DSIM -Dnoreturn= -DVERSION='"3.10.12"' -Wno-pointer-to-int-cast
host/tone_test: host/tone_test.c src/eq.c
	$(HOST) -DSIM -lm
TESTS = $(addprefix host/,route_test logic_test wire_test audio_test chime_test radio_test motion_test stations_test bt_test disk_test sd_test lcd_test chain_test gfx_test capital_test clock_test tone_test usbdev_test usbdisk_test)
$(TESTS): $(wildcard src/*.h host/*.h) Makefile
route-test: $(TESTS:%=%.run)
%.run: %
	$<

# On an emulated processor with its interrupts and timer (needs qemu-system-arm)
QEMU = qemu-system-arm
# Its time is the number of instructions, not that of this computer, which may be busy
ARMRUN = ulimit -t 300; $(QEMU) -icount shift=5,sleep=off -M mps2-an386 -nographic -monitor none -serial none -semihosting-config enable=on,target=native
ARMTEST = $(CC) $(filter-out -flto%,$(CFLAGS)) -Iboot -Ihost -nostartfiles -nostdlib -Wl,-T,host/arm.ld -Wl,--no-warn-rwx-segments -o $@
host/watch_test.elf: host/watch_test.c host/arm.h host/arm.ld boot/watch.h boot/panel.bin Makefile
	$(ARMTEST) $<
host/recovery_test.elf: TICK = 9600u
host/recovery_fast.elf: TICK = 100u
host/recovery_test.elf host/recovery_fast.elf: host/recovery_test.c host/arm.h host/arm.ld src/recovery.c src/*.h Makefile
	$(ARMTEST) -DTICK=$(TICK) $< src/recovery.c
host/ape_test.elf: host/ape_test.c host/arm.h host/arm.ld src/ape.c src/libc.c src/*.h Makefile
	$(ARMTEST) $< src/libc.c -lgcc
arm-test: arm-net arm-net-long
host/net_test.elf: host/net_test.c host/arm.h host/net_test.ld boot/net.h src/startup.h src/kept.h boot/net.bin boot/net_quiet.bin Makefile
	$(subst host/arm.ld,host/net_test.ld,$(ARMTEST)) $< -lgcc
arm-net: host/net_test.elf
	$(ARMRUN) -icount shift=8,sleep=off -kernel $<
arm-net-long: host/net_test.elf
	$(ARMRUN),arg=test,arg=long -icount shift=10,sleep=off -kernel $<
arm-test: $(addprefix arm-,watch nobody computer pulled asked late hurry ape)
arm-watch arm-ape: arm-%: host/%_test.elf
	$(ARMRUN) -kernel $<
arm-nobody arm-computer arm-pulled arm-asked arm-late: arm-%: host/recovery_test.elf
	$(ARMRUN),arg=test,arg=$* -kernel $<
arm-hurry: host/recovery_fast.elf
	$(ARMRUN),arg=test,arg=hurry -kernel $<
# What a photo costs the player's processor, counted: make photo-speed FILE=photo.jpg
host/photo_speed.elf: host/photo_speed.c src/gfx.c src/glyphs.c src/assets.c src/ui.c src/libc.c src/capital.c src/photos.c src/*.h host/arm.h host/photo_speed.ld Makefile
	$(CC) $(filter-out -flto%,$(CFLAGS)) $(PHOTOS) -fno-data-sections -fno-tree-switch-conversion -Ihost -nostartfiles -nostdlib -Wl,-T,host/photo_speed.ld -Wl,--gc-sections \
		-Wl,--no-warn-rwx-segments -o $@ $(filter-out %photos.c,$(filter %.c,$^)) -lgcc
photo-speed: host/photo_speed.elf
	$(ARMRUN),arg=photo,arg=$(FILE) -kernel $<

clean:
	rm -f a02os.elf a02os.bin more.bin side.bin a02os.map $(TESTS) host/*.elf
	rm -rf build parts

.PHONY: all route-test arm-test clean

# ---- boot loader (replaces KER_INIT.BIN in the firmware image; see boot/stub.c). The original
# KER_INIT is not part of it: tools/image.py takes that from the player's own firmware.
STUB_CFLAGS = -mthumb -mcpu=cortex-m4 -Os -Wall -Wextra -std=gnu99 -ffreestanding -nostdlib -nostartfiles \
	-fno-builtin -Wl,-T,boot/stub.ld -Wl,--no-warn-rwx-segments
boot/stub.elf: boot/stub.c boot/stub_entry.s boot/stub.ld Makefile
	$(CC) $(STUB_CFLAGS) boot/stub_entry.s boot/stub.c -o $@.new
	arm-none-eabi-objdump -d $@.new | grep -qE 'b(l|\.w|\.n)?\s.*<enter_a02os>' || { echo 'the loader would never start the system'; exit 1; }
	$(DONE)
boot/stub.bin: boot/stub.elf
	$(call BINARY)

# ---- the safety net, which lies in the player's own boot program (boot/net.c). Its words are pictures: tools/mknet.py makes them
NET = boot/net_entry.S boot/net.c
boot/net_quiet.elf: QUIET = -DQUIET
boot/net.elf boot/net_quiet.elf: $(NET) boot/net.h boot/net_words.h boot/net.ld src/startup.h src/kept.h Makefile
	$(CC) -mthumb -mcpu=cortex-m4 -Os -g -Wall -Wextra -std=gnu99 -ffreestanding -fno-builtin -fno-tree-loop-distribute-patterns -Isrc -Iboot \
		-nostartfiles -nostdlib -Wl,-T,boot/net.ld -Wl,--no-warn-rwx-segments $(QUIET) $(NET) -o $@.new && $(DONE)
all: boot/net.bin boot/net_quiet.bin
boot/net.bin boot/net_quiet.bin: %.bin: %.elf
	$(call BINARY)

# ---- the installer's part on the player (boot/panel.c)
boot/panel.elf: boot/panel.c boot/watch.c boot/watch.h src/lcd.c src/feed.c src/*.h boot/panel.ld Makefile
	$(CC) $(ARCH) -Os -g -Wall -Wextra -std=gnu99 -ffreestanding -ffunction-sections -fdata-sections -fno-builtin -DALWAYS_LIT -Isrc -nostartfiles -nostdlib \
		-Wl,-T,boot/panel.ld -Wl,--gc-sections -Wl,--no-warn-rwx-segments boot/panel.c boot/watch.c src/lcd.c src/feed.c -o $@.new && $(DONE)
boot/panel.bin: boot/panel.elf
	$(call BINARY)

# ---- reading the boot area while the computer installs (boot/page.c)
boot/page.elf: boot/page.c boot/page.ld Makefile
	$(CC) $(ARCH) -Os -g -Wall -Wextra -std=gnu99 -ffreestanding -ffunction-sections -fdata-sections -fno-builtin -Isrc -nostartfiles -nostdlib \
		-Wl,-T,boot/page.ld -Wl,--gc-sections -Wl,--no-warn-rwx-segments boot/page.c -o $@.new && $(DONE)
boot/page.bin: boot/page.elf
	$(call BINARY)

# ---- reading the tables of the built-in storage without the maker's driver (boot/mend.c)
all: boot/mend.bin
boot/mend.elf: boot/mend.c boot/mend.ld src/hw.h Makefile
	$(CC) $(ARCH) -Os -g -Wall -Wextra -std=gnu99 -ffreestanding -fno-builtin -Isrc -nostartfiles -nostdlib \
		-Wl,-T,boot/mend.ld -Wl,--no-warn-rwx-segments boot/mend.c -o $@
boot/mend.bin: boot/mend.elf
	$(OBJCOPY) -O binary $< $@

# ---- a test of the USB controller on a real player, for developers (boot/usbtest.c)
boot/usbtest.elf: boot/usbtest.c src/recovery.c src/clock.c src/*.h boot/usbtest.ld Makefile
	$(CC) $(ARCH) -Os -g -Wall -Wextra -std=gnu99 -ffreestanding -ffunction-sections -fdata-sections -fno-builtin -Isrc -nostartfiles -nostdlib \
		-Wl,-T,boot/usbtest.ld -Wl,--gc-sections -Wl,--no-warn-rwx-segments boot/usbtest.c src/recovery.c src/clock.c -o $@.new && $(DONE)
boot/usbtest.bin: boot/usbtest.elf
	$(call BINARY)

# ---- starting a boot record from memory, for trials (boot/cold.c, tools/try_net.py)
all: boot/cold.bin
boot/cold.elf: boot/cold.c boot/cold.ld Makefile
	$(CC) $(ARCH) -Os -g -Wall -Wextra -std=gnu99 -ffreestanding -fno-builtin -nostartfiles -nostdlib \
		-Wl,-T,boot/cold.ld -Wl,--no-warn-rwx-segments boot/cold.c -o $@.new && $(DONE)
boot/cold.bin: boot/cold.elf
	$(call BINARY)

# ---- reading the picture that is on the display (boot/shot.c, tools/shot.py)
boot/shot.elf: boot/shot.c boot/shot.ld src/hw.h src/lcd.h Makefile
	$(CC) $(ARCH) -Os -g -Wall -Wextra -std=gnu99 -ffreestanding -fno-builtin -Isrc -nostartfiles -nostdlib \
		-Wl,-T,boot/shot.ld -Wl,--no-warn-rwx-segments boot/shot.c -o $@.new && $(DONE)
boot/shot.bin: boot/shot.elf
	$(call BINARY)
