O = ../os/src
F = ../os/lib
SRCS = sim.c window.c texts.c main.c gfx.c glyphs.c viz.c assets.c ui.c keys.c player.c tags.c mp3.c mp2.c wav.c flac.c aac.c m4a.c vorbis.c wma.c ape.c mjpeg.c eq.c recapp.c recorder.c memos.c radio.c tapes.c steps.c route.c bt.c guard.c powermenu.c chime.c \
	library.c lists.c lyrics.c settings.c style.c covers.c diskio.c trial.c alarm.c app.c coverfind.c coverjpeg.c covermore.c coverkeep.c coverpng.c coverbook.c coverfilm.c photos.c videos.c books.c clockapp.c toneapp.c libapp.c stepsapp.c radioapp.c files.c fileask.c filejob.c card.c usbapp.c usbdisk.c usbalarm.c feed.c speed.c fs.c capital.c usbdev.c usbhw.c pc.c pcdisk.c
# What these find ends the program at once, so that no test can overlook it
WATCH = -fsanitize=address,undefined -fno-sanitize-recover=undefined -fno-sanitize=alignment
CFLAGS = -DSIM '-DVERSION="$(shell cat ../VERSION)"' -D_GNU_SOURCE -D_FILE_OFFSET_BITS=64 '-DARTDIR="$(abspath ../os/art)"' -O1 -g -Wall \
	$(WATCH) -fsanitize-sections=lists,lists_end,brief,extra,vars_covers -I$(O) -I$(F)/fatfs -I$(F)/minimp3 -I../os/host
vpath %.c . $(O) $(F)/fatfs ../os/host

# The variables of each program get a section of their own, so that the simulator can start it anew and take them away (sim.c). The numbers are
# those in app.h
APPS = 0:libapp 1:photos 2:videos 3:books 4:memos 5:clockapp 6:toneapp 7:files 8:stepsapp 9:radioapp 10:fileask 11:filejob 12:card 13:recapp 13:recorder 14:usbapp 14:usbdisk 14:usbalarm _find:coverfind _jpeg:coverjpeg _more:covermore _keep:coverkeep _png:coverpng _book:coverbook _film:coverfilm
APART = objcopy --set-section-flags .bss=alloc,load,contents,data $(foreach s,.bss $(if $(filter build/cover%,$@),,.data .data.rel.local .data.rel),--rename-section $(s)=$(VARS))
define app
build/$(2).o: VARS = vars$(1)
endef
$(foreach a,$(APPS),$(eval $(call app,$(word 1,$(subst :, ,$(a))),$(word 2,$(subst :, ,$(a))))))

sim: $(SRCS:%.c=build/%.o)
	gcc $(WATCH) $^ -lm -Wl,--wrap=g_text,--wrap=g_clipx,--wrap=g_fade,--wrap=ui_text,--wrap=ui_center,--wrap=ui_row,--wrap=clock_str,--wrap=f_mount,--wrap=disk_read -o $@
build/main.o: CFLAGS += -Dmain=os_main
build/radio.o build/tapes.o: CFLAGS += -finstrument-functions # are they in memory? sim.c looks at each call
build/fs.o: $(F)/fatfs/ff.c
build/fs.o: CFLAGS += -Ddisk_read=sim_read -Ddisk_write=sim_write
build/%.o: %.c $(wildcard $(O)/*.h) $(wildcard $(F)/*/*.h) ../os/host/rda5807.h ../os/host/rtc.h ../os/host/usbhw.h ../os/host/usbpc.h pc.h limit.h ../VERSION Makefile
	@mkdir -p build
	gcc $(CFLAGS) -c $< -o $@.new
	$(if $(VARS),$(APART) $@.new)
	mv $@.new $@
PLAYER = player.c tags.c mp3.c mp2.c wav.c flac.c aac.c m4a.c vorbis.c wma.c ape.c eq.c feed.c
TURNS = -fsanitize-coverage=trace-pc # turns.h
photo: photo.c turns.h limit.h gfx.c glyphs.c assets.c ui.c capital.c $(O)/photos.c $(wildcard $(O)/*.h) Makefile
	gcc -DSIM -D_GNU_SOURCE -O2 -g -Wall -Wextra $(WATCH) $(TURNS) -I$(O) -I$(F)/fatfs $(filter-out %photos.c,$(filter %.c,$^)) -lm -o $@
# the parts that make covers (art_test.py)
art: art.c $(addprefix build/,covers.o coverfind.o coverjpeg.o covermore.o coverkeep.o coverpng.o fs.o capital.o) limit.h Makefile
	gcc $(CFLAGS) -Wextra $(filter %.c %.o,$^) -lm -o $@
fuzz: $(patsubst %.c,build/fuzz/%.o,fuzz.c $(PLAYER))
	gcc $(WATCH) $^ -lm -o $@
build/fuzz/%.o: %.c turns.h limit.h $(wildcard $(O)/*.h) $(wildcard $(F)/*/*.h) Makefile
	@mkdir -p build/fuzz
	gcc -DSIM -D_GNU_SOURCE -O2 -g -Wall $(WATCH) $(TURNS) -I$(O) -I$(F)/fatfs -I$(F)/minimp3 -c $< -o $@
names: names.c turns.h limit.h $(O)/libtags.h $(O)/tags.c $(O)/codec.h Makefile
	gcc -DSIM -D_GNU_SOURCE -O2 -g -Wall $(WATCH) $(TURNS) -I$(O) -I$(F)/fatfs -I$(F)/minimp3 names.c -o $@
# Books without the rest of the system (books_test.py)
TEXT = $(addprefix $(O)/,gfx.c glyphs.c assets.c capital.c)
pages: pages.c turns.h limit.h $(O)/books.c $(TEXT) $(wildcard $(O)/*.h) Makefile
	gcc -DSIM -D_GNU_SOURCE -O2 -g -Wall $(WATCH) $(TURNS) -I$(O) -I$(F)/fatfs pages.c $(TEXT) -lm -o $@
# which letters are drawn where (text_test.py)
letters: letters.c glyphs.c assets.c capital.c $(wildcard $(O)/*.h) Makefile
	gcc -DSIM -O1 -g -Wall -Wextra -Wno-unused-variable $(WATCH) -I$(O) -I$(F)/fatfs $(filter-out %glyphs.c,$(filter %.c,$^)) -o $@
