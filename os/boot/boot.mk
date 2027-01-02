# ---- boot loader (replaces KER_INIT.BIN in the firmware image; see boot/stub.c). The original
# KER_INIT is not part of it: tools/image.py takes that from the player's own firmware. Its second half
# is there once more by itself, for updates (boot/loader.h). later.bin is one for the tests.
STUB_CFLAGS = -mthumb -mcpu=cortex-m4 -Os -Wall -Wextra -std=gnu99 -ffreestanding -ffunction-sections -fno-builtin -Isrc \
	-DVERSION_NUMBER=$(NUMBER)
build/boot/%.o: boot/%.c boot/*.h src/update.h $(MAKEFILE_LIST) ../VERSION
	@mkdir -p $(@D)
	$(CC) $(STUB_CFLAGS) -c $< -o $@.new && $(DONE)
build/boot/%.o: boot/%.s $(MAKEFILE_LIST)
	@mkdir -p $(@D)
	$(CC) $(STUB_CFLAGS) -c $< -o $@.new && $(DONE)
boot/stub.elf: $(addprefix build/boot/,stub_entry.o stub.o newest.o parts.o enter.o) boot/stub.ld
boot/second.elf: $(addprefix build/boot/,parts.o enter.o) boot/second.ld
boot/stub.elf boot/second.elf:
	$(CC) $(STUB_CFLAGS) -nostdlib -nostartfiles -Wl,-T,$(filter %.ld,$^) -Wl,--no-warn-rwx-segments $(filter %.o,$^) -o $@.new
	arm-none-eabi-objdump -d $@.new | grep -qE 'b(l|\.w|\.n)?\s.*<enter_a02os>' || { echo 'the loader would never start the system'; exit 1; }
	$(DONE)
boot/later.elf: build/boot/later.o boot/second.ld
	$(CC) $(STUB_CFLAGS) -nostdlib -nostartfiles -Wl,-T,$(filter %.ld,$^) -Wl,--no-warn-rwx-segments $(filter %.o,$^) -o $@.new && $(DONE)
all: boot/second.bin boot/later.bin
boot/stub.bin boot/second.bin boot/later.bin: %.bin: %.elf
	$(call BINARY)

# ---- the safety net, which lies in the player's own boot program (boot/net.c). Its words are pictures: tools/mknet.py makes them
NET = boot/net_entry.S boot/net.c
boot/net_quiet.elf: QUIET = -DQUIET
boot/net.elf boot/net_quiet.elf: $(NET) boot/net.h boot/net_words.h boot/net.ld src/startup.h src/kept.h $(MAKEFILE_LIST)
	$(CC) -mthumb -mcpu=cortex-m4 -Os -g -Wall -Wextra -std=gnu99 -ffreestanding -fno-builtin -fno-tree-loop-distribute-patterns -Isrc -Iboot \
		-nostartfiles -nostdlib -Wl,-T,boot/net.ld -Wl,--no-warn-rwx-segments $(QUIET) $(NET) -o $@.new && $(DONE)
all: boot/net.bin boot/net_quiet.bin
boot/net.bin boot/net_quiet.bin: %.bin: %.elf
	$(call BINARY)

# ---- the installer's part on the player (boot/panel.c)
boot/panel.elf: boot/panel.c boot/watch.c boot/watch.h src/lcd.c src/feed.c src/*.h boot/panel.ld $(MAKEFILE_LIST)
	$(CC) $(ARCH) -Os -g -Wall -Wextra -std=gnu99 -ffreestanding -ffunction-sections -fdata-sections -fno-builtin -DALWAYS_LIT -Isrc -nostartfiles -nostdlib \
		-Wl,-T,boot/panel.ld -Wl,--gc-sections -Wl,--no-warn-rwx-segments boot/panel.c boot/watch.c src/lcd.c src/feed.c -o $@.new && $(DONE)
boot/panel.bin: boot/panel.elf
	$(call BINARY)

# ---- reading the boot area while the computer installs (boot/page.c)
boot/page.elf: boot/page.c boot/page.ld $(MAKEFILE_LIST)
	$(CC) $(ARCH) -Os -g -Wall -Wextra -std=gnu99 -ffreestanding -ffunction-sections -fdata-sections -fno-builtin -Isrc -nostartfiles -nostdlib \
		-Wl,-T,boot/page.ld -Wl,--gc-sections -Wl,--no-warn-rwx-segments boot/page.c -o $@.new && $(DONE)
boot/page.bin: boot/page.elf
	$(call BINARY)

# ---- the tables of the built-in storage without the maker's driver (boot/mend.c). Only mend_write.bin can change them
all: boot/mend.bin boot/mend_write.bin
boot/mend_write.elf: MEND = -DWRITES
boot/mend.elf boot/mend_write.elf: boot/mend.c boot/mend.ld src/hw.h $(MAKEFILE_LIST)
	$(CC) $(ARCH) -Os -g -Wall -Wextra -std=gnu99 -ffreestanding -fno-builtin $(MEND) -Isrc -nostartfiles -nostdlib \
		-Wl,-T,boot/mend.ld -Wl,--no-warn-rwx-segments boot/mend.c -o $@
boot/mend.bin boot/mend_write.bin: boot/%.bin: boot/%.elf
	$(OBJCOPY) -O binary $< $@

# ---- a test of the USB controller on a real player, for developers (boot/usbtest.c)
boot/usbtest.elf: boot/usbtest.c src/recovery.c src/clock.c src/*.h boot/usbtest.ld $(MAKEFILE_LIST)
	$(CC) $(ARCH) -Os -g -Wall -Wextra -std=gnu99 -ffreestanding -ffunction-sections -fdata-sections -fno-builtin -Isrc -nostartfiles -nostdlib \
		-Wl,-T,boot/usbtest.ld -Wl,--gc-sections -Wl,--no-warn-rwx-segments boot/usbtest.c src/recovery.c src/clock.c -o $@.new && $(DONE)
boot/usbtest.bin: boot/usbtest.elf
	$(call BINARY)

# ---- starting a boot record from memory, for trials (boot/cold.c, tools/try_net.py)
all: boot/cold.bin
boot/cold.elf: boot/cold.c boot/cold.ld $(MAKEFILE_LIST)
	$(CC) $(ARCH) -Os -g -Wall -Wextra -std=gnu99 -ffreestanding -fno-builtin -nostartfiles -nostdlib \
		-Wl,-T,boot/cold.ld -Wl,--no-warn-rwx-segments boot/cold.c -o $@.new && $(DONE)
boot/cold.bin: boot/cold.elf
	$(call BINARY)

# ---- reading the picture that is on the display (boot/shot.c, tools/shot.py)
boot/shot.elf: boot/shot.c boot/shot.ld src/hw.h src/lcd.h $(MAKEFILE_LIST)
	$(CC) $(ARCH) -Os -g -Wall -Wextra -std=gnu99 -ffreestanding -fno-builtin -Isrc -nostartfiles -nostdlib \
		-Wl,-T,boot/shot.ld -Wl,--no-warn-rwx-segments boot/shot.c -o $@.new && $(DONE)
boot/shot.bin: boot/shot.elf
	$(call BINARY)
