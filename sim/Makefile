O = ../os/src
F = ../os/lib
SHELL_PARTS = $(filter-out shell.c,$(notdir $(wildcard $(O)/shell/*.c))) # each by itself here (shell.h)
SRCS = sim.c window.c texts.c $(SHELL_PARTS) gfx.c glyphs.c viz.c assets.c ui.c keys.c player.c tempo.c tags.c mp3.c mp2.c wav.c flac.c aac.c m4a.c vorbis.c wma.c ape.c mjpeg.c eq.c recapp.c recorder.c mp3enc.c quiet.c voice.c room.c clipapp.c memos.c radio.c tapes.c steps.c turned.c route.c bt.c guard.c powermenu.c chime.c \
	library.c orbit.c lists.c lyrics.c settings.c keep.c places.c style.c covers.c diskio.c trial.c alarm.c app.c load.c lang.c coverfind.c coverjpeg.c covermore.c coverkeep.c coverpng.c coverviz.c photos.c videos.c books.c clockapp.c alarmsapp.c ringapp.c toneapp.c libapp.c bigapp.c stepsapp.c pulseapp.c liquidapp.c synth.c shapes.c minute.c radioapp.c dial.c langapp.c chargeapp.c updateapp.c nameapp.c namejob.c epubapp.c recsetapp.c aboutapp.c shelf.c bookshelf.c bookcover.c files.c fileask.c filejob.c card.c usbapp.c usbdisk.c usbalarm.c feed.c speed.c fs.c capital.c usbdev.c usbhw.c pc.c pcdisk.c
ART = '-DARTDIR="$(abspath ../os/art)"'
# What these find ends the program at once, so that no test can overlook it
WATCH = -fsanitize=address,undefined -fno-sanitize-recover=undefined -fno-sanitize=alignment
CFLAGS = -DSIM '-DVERSION="$(shell cat ../VERSION)"' -DVERSION_NUMBER=$(shell awk -F. '{ print $$1 * 65536 + $$2 * 256 + $$3 }' ../VERSION) -D_GNU_SOURCE -D_FILE_OFFSET_BITS=64 $(ART) -O1 -g -Wall \
	$(WATCH) -fsanitize-sections=lists,lists_end,brief,extra,after_picture,vars_covers -I$(O) -I$(F)/fatfs -I$(F)/minimp3 -I../os/host
vpath %.c . $(O) $(O)/shell $(F)/fatfs ../os/host

TURNS = -fsanitize-coverage=trace-pc # turns.h

# The variables of each program get a section of their own, so that the simulator can start it anew and take them away (sim.c). The numbers are
# those in app.h. Their code gets one as well: on the player only one of them is in memory, and nobody can go back into one that was there
APPS = 0:libapp 1:photos 2:videos 3:books 4:memos 5:clockapp 6:alarmsapp 7:toneapp 8:files 9:stepsapp 10:pulseapp 10:synth 10:shapes 10:minute 11:liquidapp 12:radioapp 12:dial 13:fileask 14:filejob 15:card 16:recapp 16:recorder 17:usbapp 17:usbdisk 17:usbalarm 18:langapp 19:chargeapp 20:updateapp 21:nameapp 22:namejob 23:epubapp 24:recsetapp 25:aboutapp 26:shelf 27:ringapp 28:bigapp 29:bookshelf 29:bookcover _find:coverfind _jpeg:coverjpeg _more:covermore _keep:coverkeep _png:coverpng _viz:coverviz 30:clipapp
APART = objcopy --set-section-flags .bss=alloc,load,contents,data $(foreach s,.bss $(if $(filter build/cover%,$@),,.data .data.rel.local .data.rel),--rename-section $(s)=$(VARS))
define app
build/$(2).o: VARS = vars$(1)
build/$(2).o: CODE = at_program
endef
$(foreach a,$(APPS),$(eval $(call app,$(word 1,$(subst :, ,$(a))),$(word 2,$(subst :, ,$(a))))))

sim: $(SRCS:%.c=build/%.o)
	gcc $(WATCH) $^ -lm -Wl,--wrap=keys_poll,--wrap=g_text,--wrap=g_clipx,--wrap=g_fade,--wrap=g_rect,--wrap=g_rrect,--wrap=g_grad,--wrap=g_large,--wrap=g_lit,--wrap=style_backdrop,--wrap=g_strip,--wrap=ui_button,--wrap=ui_row,--wrap=ui_status,--wrap=clock_str,--wrap=f_mount,--wrap=f_open,--wrap=f_opendir,--wrap=f_readdir,--wrap=disk_read,--wrap=tempo_piece,--wrap=enc_open,--wrap=enc_add,--wrap=enc_rest,--wrap=enc_info,--wrap=voice_open,--wrap=voice_piece,--wrap=quiet_open,--wrap=quiet -o $@
build/main.o: CFLAGS += -Dmain=os_main
build/mp3enc.o build/quiet.o build/voice.o build/room.o: CFLAGS := $(filter-out $(WATCH) -O1,$(CFLAGS)) -O2 -ffp-contract=off # an hour is encoded here; encoder_test.py and quiet_test.py look after them
# Is the code of these in memory? sim.c looks at each call
build/radio.o build/tapes.o build/air.o build/choices.o build/help.o build/orbit.o build/chargeapp.o build/ripple.o: CFLAGS += -finstrument-functions
build/radio.o build/tapes.o: CODE = at_radio
build/fs.o: $(F)/fatfs/ff.c
build/sim.o: letterfile.h
build/fs.o: CFLAGS += -Ddisk_read=sim_read -Ddisk_write=sim_write -Drare_code=sim_code -Drare_over=sim_over
# Their work takes time in the simulator, if that is wanted: CPU= in sim.c
$(patsubst %,build/%.o,fs capital library lists glyphs settings tags libapp bigapp files fileask filejob namejob covers coverfind coverkeep): CFLAGS += $(TURNS)
$(SHELL_PARTS:%.c=build/%.o): $(O)/shell/shell.h
build/%.o: %.c $(wildcard $(O)/*.h) $(wildcard $(F)/*/*.h) ../os/host/rda5807.h ../os/host/rtc.h ../os/host/usbhw.h ../os/host/usbpc.h pc.h limit.h ../VERSION Makefile
	@mkdir -p build
	gcc $(CFLAGS) -c $< -o $@.new
	$(if $(VARS),$(APART) $@.new)
	$(if $(CODE),objcopy --rename-section .text=$(CODE) $@.new)
	mv $@.new $@
PLAYER = player.c tempo.c tags.c mp3.c mp2.c wav.c flac.c aac.c m4a.c vorbis.c wma.c ape.c eq.c feed.c
photo: photo.c turns.h limit.h gfx.c glyphs.c load.c assets.c ui.c capital.c turned.c ../os/host/english.c $(O)/photos.c $(wildcard $(O)/*.h) Makefile
	gcc -DSIM -D_GNU_SOURCE -O2 -g -Wall -Wextra $(WATCH) $(TURNS) -I$(O) -I$(F)/fatfs $(filter-out %photos.c,$(filter %.c,$^)) -lm -o $@
epub: epub.c turns.h limit.h gfx.c glyphs.c load.c assets.c ui.c capital.c ../os/host/english.c $(O)/epubapp.c $(wildcard $(O)/*.h) Makefile
	gcc -DSIM -D_GNU_SOURCE -O2 -g -Wall -Wextra $(WATCH) $(TURNS) -I$(O) -I$(F)/fatfs $(filter-out %epubapp.c,$(filter %.c,$^)) -lm -o $@
# the parts that make covers (art_test.py)
art: art.c ../os/host/english.c $(addprefix build/,covers.o coverfind.o coverjpeg.o covermore.o coverkeep.o coverpng.o fs.o capital.o) limit.h Makefile
	gcc $(CFLAGS) -Wextra $(filter %.c %.o,$^) -lm -o $@
fuzz: $(patsubst %.c,build/fuzz/%.o,fuzz.c $(PLAYER))
	gcc $(WATCH) $^ -lm -o $@
build/fuzz/%.o: %.c turns.h limit.h $(wildcard $(O)/*.h) $(wildcard $(F)/*/*.h) Makefile
	@mkdir -p build/fuzz
	gcc -DSIM -D_GNU_SOURCE -O2 -g -Wall $(WATCH) $(TURNS) -I$(O) -I$(F)/fatfs -I$(F)/minimp3 -c $< -o $@
names: names.c turns.h limit.h $(O)/libtags.h $(O)/tags.c $(O)/codec.h Makefile
	gcc -DSIM -D_GNU_SOURCE -O2 -g -Wall $(WATCH) $(TURNS) -I$(O) -I$(F)/fatfs -I$(F)/minimp3 names.c -o $@
# the places of long recordings (places_test.py)
places_fuzz: places_fuzz.c ../os/host/english.c $(O)/places.c $(wildcard $(O)/*.h) limit.h Makefile
	gcc -DSIM -D_GNU_SOURCE -O1 -g -Wall -Wextra $(WATCH) -I$(O) -I$(F)/fatfs $(wordlist 1,2,$^) -o $@
# Books without the rest of the system (books_test.py)
TEXT = $(addprefix $(O)/,gfx.c glyphs.c load.c assets.c capital.c) ../os/host/english.c
pages: pages.c turns.h limit.h letterfile.h $(O)/books.c $(TEXT) $(wildcard $(O)/*.h) Makefile
	gcc -DSIM -D_GNU_SOURCE $(ART) -O2 -g -Wall $(WATCH) $(TURNS) -I$(O) -I$(F)/fatfs pages.c $(TEXT) -lm -o $@
# FatFs at work on real volumes (volume_test.py)
volume: volume.c limit.h $(O)/fs.c $(O)/capital.c $(F)/fatfs/ff.c $(wildcard $(O)/*.h) Makefile
	gcc -DSIM -D_GNU_SOURCE -D_FILE_OFFSET_BITS=64 -O1 -g -Wall -Wextra $(WATCH) -I$(O) -I$(F)/fatfs volume.c $(O)/capital.c -o $@
# what names lead to, after a computer was cut off (claim_test.py)
claim: claim.c limit.h $(O)/fs.c $(O)/claim.h $(O)/capital.c $(F)/fatfs/ff.c $(wildcard $(O)/*.h) Makefile
	gcc -DSIM -D_GNU_SOURCE -D_FILE_OFFSET_BITS=64 -O1 -g -Wall -Wextra $(WATCH) -I$(O) -I$(F)/fatfs claim.c $(O)/capital.c -o $@
# the encoder of recordings (encoder_test.py)
encoder: encoder.c $(O)/mp3enc.c $(O)/mp3enc.h Makefile
	gcc -O2 -g -Wall -Wextra $(WATCH) -ffp-contract=off -I$(O) $(filter %.c,$^) -lm -o $@
# the noise filter (quiet_test.py)
filter: filter.c $(O)/quiet.c $(O)/quiet.h Makefile
	gcc -O2 -g -Wall -Wextra $(WATCH) -ffp-contract=off -I$(O) $(filter %.c,$^) -lm -o $@
# the voices of a recording (voice_test.py)
voices: voices.c $(O)/voice.c $(O)/room.c $(O)/voice.h Makefile
	gcc -O2 -g -Wall -Wextra $(WATCH) -ffp-contract=off -I$(O) $(filter %.c,$^) -lm -o $@
# which letters are drawn where (text_test.py)
letters: letters.c letterfile.h glyphs.c load.c assets.c capital.c ../os/host/english.c $(wildcard $(O)/*.h) Makefile
	gcc -DSIM $(ART) -O1 -g -Wall -Wextra -Wno-unused-variable $(WATCH) -I$(O) -I$(F)/fatfs $(filter-out %glyphs.c,$(filter %.c,$^)) -o $@
