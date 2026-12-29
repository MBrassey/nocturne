# A02-OS build. Output: a02os.bin (load at 0x120000, enter at 0x120001).
export PATH := $(abspath ../toolchain/root/usr/bin):$(PATH)
CC = arm-none-eabi-gcc
OBJCOPY = arm-none-eabi-objcopy
SIZE = arm-none-eabi-size

ARCH = -mthumb -mcpu=cortex-m4 -mfpu=fpv4-sp-d16 -mfloat-abi=hard
VERSION := $(shell cat ../VERSION)
CFLAGS = -DVERSION=\"$(VERSION)\" $(ARCH) -Os -fno-ipa-vrp -g -Wall -Wextra -std=gnu99 -ffreestanding -fno-builtin-printf \
	-ffunction-sections -fdata-sections -Isrc -Ilib/fatfs -Ilib/minimp3
LDFLAGS = $(ARCH) -nostartfiles -nostdlib -Wl,-T,link.ld -Wl,--gc-sections \
	-Wl,--no-warn-rwx-segments -Wl,-Map,a02os.map

SRCS = src/start.s src/main.c src/lcd.c src/font.c src/sd.c src/nand.c src/diskio.c lib/fatfs/ff.c lib/fatfs/ffunicode.c \
	src/libc.c src/audio.c src/keys.c src/player.c src/ui.c src/adc.c src/recorder.c src/recapp.c \
	src/route.c src/guard.c src/power.c src/powermenu.c src/bt.c src/bt_hw.c src/crash.c \
	src/clock.c src/gfx.c src/assets.c src/viz.c

build/src/viz.o: CFLAGS += -O2
# smaller, where speed does not matter
build/src/main.o build/lib/fatfs/ff.o build/src/bt.o build/src/ui.o: CFLAGS += -fno-move-loop-invariants
build/src/bt.o build/src/recapp.o build/src/recorder.o build/src/powermenu.o build/lib/fatfs/ff.o: CFLAGS += -fno-tree-dominator-opts -fno-move-loop-invariants
# variables of one file side by side: shorter code to reach them
build/%.o: CFLAGS += -fno-data-sections

all: a02os.bin boot/stub.bin boot/panel.bin boot/page.bin

OBJS = $(addprefix build/,$(addsuffix .o,$(basename $(SRCS))))
build/%.o: %.c src/*.h lib/fatfs/*.h Makefile ../VERSION
	@mkdir -p $(@D)
	@$(CC) $(CFLAGS) -c $< -o $@
build/%.o: %.s Makefile
	@mkdir -p $(@D)
	@$(CC) $(ARCH) -c $< -o $@
a02os.elf: $(OBJS) link.ld
	@$(CC) $(CFLAGS) $(LDFLAGS) $(OBJS) -lgcc -o $@

a02os.bin: a02os.elf
	$(OBJCOPY) -O binary -R .bss -R .noinit $< $@
	@$(SIZE) $<

# Path to a built checkout of https://github.com/ilyakurdyukov/actions_flash (with payload_arm/adfus.bin built)
ACTIONS_FLASH ?= ../tools/actions_flash

run: a02os.bin
	cd $(ACTIONS_FLASH) && ./actions_dump --wait 20 chip 2157 timeout $${TIMEOUT:-3600000} \
		simple_switch 0x118000 payload_arm/adfus.bin \
		simple_exec 0x120001 $(CURDIR)/a02os.bin -1

# Reboot the player back into USB recovery mode without a power cycle (after A02-OS exited or a
# payload returned). Inside Nocturne use Settings -> USB recovery instead.
reboot.bin: src/start.s src/reboot.c src/power.c src/clock.c src/crash.c src/*.h link.ld
	$(CC) $(CFLAGS) $(LDFLAGS) src/start.s src/reboot.c src/power.c src/clock.c src/crash.c -lgcc -o reboot.elf
	$(OBJCOPY) -O binary -R .bss reboot.elf $@

wdtest.bin: src/start.s src/wdtest.c src/hw.h link.ld
	$(CC) $(CFLAGS) $(LDFLAGS) src/start.s src/wdtest.c -lgcc -o wdtest.elf
	$(OBJCOPY) -O binary -R .bss wdtest.elf $@

reload: reboot.bin
	@ACTIONS_FLASH="$(abspath $(ACTIONS_FLASH))" BIN="$(CURDIR)/reboot.bin" sh host/reload.sh

# Host tests: speaker/headphone route state machine (scenarios + fuzzed privacy invariants); button
# holds and shuffle order; the sound queue on a model of its DMA channel; the card layer on a card
# that is pulled, exchanged and damaged; packed fonts and icons
route-test:
	cc -O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined -Isrc -o host/route_test host/route_test.c src/route.c
	host/route_test
	cc -O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined -Isrc -o host/logic_test host/logic_test.c
	host/logic_test
	cc -O1 -g -Wall -Wextra -Werror -Wno-pointer-to-int-cast -DSIM -fsanitize=address,undefined -Isrc -o host/audio_test host/audio_test.c src/audio.c
	host/audio_test
	cc -O1 -g -Wall -Wextra -Werror -DSIM -fsanitize=address,undefined -Isrc -Ilib/fatfs -o host/disk_test host/disk_test.c src/diskio.c
	host/disk_test
	cc -O1 -g -Wall -Wextra -Werror -DSIM -fsanitize=address,undefined -Isrc -Ihost -o host/gfx_test host/gfx_test.c src/gfx.c src/assets.c -lm
	host/gfx_test

clean:
	rm -f a02os.elf a02os.bin a02os.map reboot.elf reboot.bin wdtest.elf wdtest.bin host/route_test host/logic_test host/audio_test host/gfx_test host/disk_test
	rm -rf host/route_test.dSYM build

.PHONY: all run reload route-test clean

# ---- boot loader (replaces KER_INIT.BIN in the firmware image; see boot/stub.c). The original
# KER_INIT is not part of it: tools/image.py takes that from the player's own firmware.
STUB_CFLAGS = -mthumb -mcpu=cortex-m4 -Os -Wall -Wextra -std=gnu99 -ffreestanding -nostdlib -nostartfiles \
	-fno-builtin -Wl,-T,boot/stub.ld -Wl,--no-warn-rwx-segments
boot/stub.elf: boot/stub.c boot/stub_entry.s boot/stub.ld Makefile
	$(CC) $(STUB_CFLAGS) boot/stub_entry.s boot/stub.c -o $@
	arm-none-eabi-objdump -d $@ | grep -qE 'b(l|\.w|\.n)?\s.*<enter_a02os>' || { rm -f $@; echo 'the loader would never start the system'; exit 1; }
boot/stub.bin: boot/stub.elf
	$(OBJCOPY) -O binary $< $@

# ---- pictures on the player while the computer installs (boot/panel.c)
boot/panel.elf: boot/panel.c src/lcd.c src/*.h boot/panel.ld Makefile
	$(CC) $(ARCH) -Os -g -Wall -Wextra -std=gnu99 -ffreestanding -ffunction-sections -fdata-sections -fno-builtin -Isrc -nostartfiles -nostdlib \
		-Wl,-T,boot/panel.ld -Wl,--gc-sections -Wl,--no-warn-rwx-segments boot/panel.c src/lcd.c -o $@
boot/panel.bin: boot/panel.elf
	$(OBJCOPY) -O binary $< $@

# ---- reading the boot area while the computer installs (boot/page.c)
boot/page.elf: boot/page.c boot/page.ld Makefile
	$(CC) $(ARCH) -Os -g -Wall -Wextra -std=gnu99 -ffreestanding -ffunction-sections -fdata-sections -fno-builtin -Isrc -nostartfiles -nostdlib \
		-Wl,-T,boot/page.ld -Wl,--gc-sections -Wl,--no-warn-rwx-segments boot/page.c -o $@
boot/page.bin: boot/page.elf
	$(OBJCOPY) -O binary $< $@

# Diagnostic variant: writes a report at 0x130100 and goes to USB recovery instead of stock.
boot/stub-debug.elf: boot/stub.c boot/stub_entry.s boot/stub.ld Makefile
	$(CC) $(STUB_CFLAGS) -DSTUB_DEBUG boot/stub_entry.s boot/stub.c -o $@
boot/stub-debug.bin: boot/stub-debug.elf
	$(OBJCOPY) -O binary $< $@

# RAM test of the stub's decision logic (reports, never acts). Result: stubtest_result.bin
boot/stubtest.bin: boot/stub.c boot/stubtest.c boot/stubtest.h src/start.s link.ld
	$(CC) $(CFLAGS) -DSTUB_TEST -Iboot $(LDFLAGS) src/start.s boot/stubtest.c boot/stub.c -lgcc -o boot/stubtest.elf
	$(OBJCOPY) -O binary -R .bss boot/stubtest.elf $@
run-stubtest: boot/stubtest.bin
	cd $(ACTIONS_FLASH) && ./actions_dump --wait 20 chip 2157 timeout $${TIMEOUT:-60000} \
		simple_switch 0x118000 payload_arm/adfus.bin \
		simple_exec 0x120001 $(CURDIR)/boot/stubtest.bin -1 \
		read_mem 0x102000 0x58 $(CURDIR)/stubtest_result.bin

.PHONY: run-stubtest
