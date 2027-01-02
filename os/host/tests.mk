# Tests of single files of the system. On this computer: when the speaker may be heard and when only headphones (scenes, and whatever chance brings); how long
# a button is held, and the order of shuffled songs; buttons and headphone jack on their common wire; the queue of the sound and the player's own sounds on a
# model of the DMA channel; a card that is pulled out, exchanged and damaged; the drivers of the card and of the display on models of their controllers, of
# good and bad cards and of the panel; the drives at a computer, and the card as one of them while it is knocked, pulled out, exchanged and worn out;
# recordings into file systems of all kinds in the built-in storage; the radio on a model of its chip, and damaged lists of stations; Bluetooth on a model of
# the module and headphones that come and go; packed fonts and icons; capital letters; the clock at every speed of the processor; what the equalizer does to
# each pitch and to loud music; the microphone's filter and the voices
HOST = cc -O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined -fno-sanitize-recover=undefined -Isrc -Ihost -Ilib/fatfs -o $@ $(filter %.c,$^)
# of a file that is a part of the test itself: without what the test does not use of it
PART = -DSIM --param asan-globals=0 -ffunction-sections -fdata-sections -Wl,--gc-sections -Wno-unused-function
host/route_test: host/route_test.c src/route.c
	$(HOST)
host/logic_test: host/logic_test.c
	$(HOST)
host/audio_test: host/audio_test.c src/audio.c src/feed.c
	$(HOST) -Wno-pointer-to-int-cast -DSIM -lm
host/radio_test: host/radio_test.c src/radio.c src/radio_hw.c src/wires.c src/feed.c
	$(HOST) -Wno-pointer-to-int-cast -Wno-unused-function -DSIM
host/motion_test: host/motion_test.c src/radio_hw.c src/wires.c src/steps.c src/stepsapp.c # the last is part of it
	$(subst src/stepsapp.c,,$(HOST)) $(PART) -Wno-pointer-to-int-cast -Wno-clobbered -lm
host/stations_test: host/stations_test.c src/radio.c src/radioapp.c # which is part of it
	$(subst src/radioapp.c,,$(HOST)) $(PART)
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
host/gfx_test: host/gfx_test.c host/english.c src/gfx.c src/glyphs.c src/load.c src/assets.c src/capital.c
	$(HOST) -DSIM -lm
host/capital_test: host/capital_test.c src/capital.c lib/fatfs/ffunicode.c # which is part of it
	$(subst lib/fatfs/ffunicode.c,,$(HOST))
host/clock_test: host/clock_test.c src/clock.c src/speed.c
	$(HOST) -DSIM
# -Dnoreturn=: in these three, power_recovery() does come back
host/usbdev_test: host/usbdev_test.c host/usbhw.c src/usbdev.c src/clock.c src/speed.c
	$(HOST) -DSIM -Dnoreturn= -DVERSION='"3.10.12"' -Wno-pointer-to-int-cast
host/usbdisk_test: host/usbdisk_test.c host/usbhw.c src/usbdisk.c src/usbdev.c src/clock.c src/speed.c
	$(HOST) -DSIM -Dnoreturn= -DVERSION='"3.10.12"' -Wno-pointer-to-int-cast
host/usbcard_test: host/usbcard_test.c host/usbhw.c src/usbdisk.c src/usbdev.c src/sd.c src/clock.c src/speed.c
	$(HOST) -DSIM -Dnoreturn= -DVERSION='"3.10.12"' -Wno-pointer-to-int-cast
host/tone_test: host/tone_test.c src/eq.c
	$(HOST) -DSIM -lm
host/encoder_test: host/encoder_test.c src/mp3enc.c
	$(HOST) -O2 -ffp-contract=off -lm
host/quiet_test: host/quiet_test.c src/quiet.c
	$(HOST) -O2 -ffp-contract=off -lm
host/voice_test: host/voice_test.c src/voice.c src/room.c
	$(HOST) -O2 -ffp-contract=off -lm
TESTS = $(addprefix host/,route_test logic_test wire_test audio_test chime_test radio_test motion_test stations_test bt_test disk_test sd_test lcd_test \
	chain_test gfx_test capital_test clock_test tone_test encoder_test quiet_test voice_test usbdev_test usbdisk_test usbcard_test)
$(TESTS): $(wildcard src/*.h host/*.h) $(MAKEFILE_LIST)
route-test: $(patsubst %,%.run,$(filter-out host/usbdisk_test,$(TESTS))) usbdisk-1 usbdisk-2 usbdisk-3 usbdisk-4 # the longest, in four parts at a time
%.run: %
	$<
usbdisk-%: host/usbdisk_test
	$< 1 1 $*/4

# On an emulated processor with its interrupts and timer. Its time is the number of instructions, not that of this computer, which may be busy
QEMU = qemu-system-arm
ARMRUN = ulimit -t 300; $(QEMU) -icount shift=5,sleep=off -M mps2-an386 -nographic -monitor none -serial none -semihosting-config enable=on,target=native
ARMTEST = $(CC) $(CFLAGS) -Iboot -Ihost -nostartfiles -nostdlib -Wl,-T,host/arm.ld -Wl,--no-warn-rwx-segments -o $@
host/watch_test.elf: host/watch_test.c host/arm.h host/arm.ld boot/watch.h boot/panel.bin $(MAKEFILE_LIST)
	$(ARMTEST) $<
host/recovery_test.elf: TICK = 9600u
host/recovery_fast.elf: TICK = 100u
host/recovery_test.elf host/recovery_fast.elf: host/recovery_test.c host/arm.h host/arm.ld src/recovery.c src/*.h $(MAKEFILE_LIST)
	$(ARMTEST) -DTICK=$(TICK) $< src/recovery.c
host/encoder_test.elf: host/encoder_test.c host/arm.h host/arm.ld src/mp3enc.c src/libc.c src/*.h $(MAKEFILE_LIST)
	$(ARMTEST) -fno-math-errno -ffp-contract=off $< src/mp3enc.c src/libc.c -lgcc
host/quiet_test.elf: host/quiet_test.c host/arm.h host/arm.ld src/quiet.c src/libc.c src/*.h $(MAKEFILE_LIST)
	$(ARMTEST) -O2 -fno-math-errno -ffp-contract=off $< src/quiet.c src/libc.c -lgcc
host/voice_test.elf: host/voice_test.c host/arm.h host/arm.ld src/voice.c src/room.c src/libc.c src/*.h $(MAKEFILE_LIST)
	$(ARMTEST) -O2 -fno-math-errno -ffp-contract=off $< src/voice.c src/room.c src/libc.c -lgcc
host/ape_test.elf: host/ape_test.c host/arm.h host/arm.ld src/ape.c src/libc.c src/*.h $(MAKEFILE_LIST)
	$(ARMTEST) $< src/libc.c -lgcc
host/copy_test.elf: host/copy_test.c host/arm.h host/arm.ld src/libc.c $(MAKEFILE_LIST)
	$(ARMTEST) -O2 -fno-tree-loop-distribute-patterns $< src/libc.c -lgcc
arm-test: arm-net arm-net-long
host/net_test.elf: host/net_test.c host/arm.h host/net_test.ld boot/net.h src/startup.h src/kept.h boot/net.bin boot/net_quiet.bin $(MAKEFILE_LIST)
	$(subst host/arm.ld,host/net_test.ld,$(ARMTEST)) $< -lgcc
arm-net: host/net_test.elf
	$(ARMRUN) -icount shift=8,sleep=off -kernel $<
arm-net-long: host/net_test.elf
	$(ARMRUN),arg=test,arg=long -icount shift=10,sleep=off -kernel $<
arm-test: $(addprefix arm-,watch nobody computer pulled asked late hurry ape copy encoder quiet voice)
arm-watch arm-ape arm-copy arm-encoder arm-quiet arm-voice: arm-%: host/%_test.elf
	$(ARMRUN) -kernel $<
arm-nobody arm-computer arm-pulled arm-asked arm-late: arm-%: host/recovery_test.elf
	$(ARMRUN),arg=test,arg=$* -kernel $<
arm-hurry: host/recovery_fast.elf
	$(ARMRUN),arg=test,arg=hurry -kernel $<
# What a photo costs the player's processor, counted: make photo-speed FILE=photo.jpg, with BESIDE=mp3 while such a song plays
host/photo_speed.elf: src/photos.c src/turned.c
host/epub_speed.elf: src/epubapp.c # each of them is a part of its test
host/%_speed.elf: host/%_speed.c $(addprefix src/,gfx.c glyphs.c assets.c ui.c libc.c capital.c) src/*.h host/arm.h host/%_speed.ld $(MAKEFILE_LIST)
	$(CC) $(CFLAGS) $(SMALLER_photos) -fno-data-sections -fno-tree-switch-conversion -Ihost -nostartfiles -nostdlib -Wl,-T,host/$*_speed.ld -Wl,--gc-sections \
		-Wl,--no-warn-rwx-segments -o $@ $(filter-out src/photos.c src/epubapp.c,$(filter %.c,$^)) -lgcc
comma = ,
photo-speed: host/photo_speed.elf
	$(ARMRUN),arg=photo,arg=$(FILE)$(if $(BESIDE),$(comma)arg=$(BESIDE)) -kernel $<
epub-speed: host/epub_speed.elf
	$(ARMRUN),arg=epub,arg=$(FILE)$(if $(TEXT),$(comma)arg=$(TEXT)) -kernel $<
arm-test: arm-epub
arm-epub: host/epub_speed.elf
	$(ARMRUN),arg=epub,arg=views -kernel $<
