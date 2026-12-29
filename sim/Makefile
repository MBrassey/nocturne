O = ../os/src
F = ../os/lib
SRC = $(O)/gfx.c $(O)/viz.c $(O)/assets.c $(O)/ui.c $(O)/keys.c $(O)/player.c $(O)/recapp.c $(O)/recorder.c $(O)/route.c \
	$(O)/bt.c $(O)/guard.c $(O)/powermenu.c $(O)/font.c $(O)/diskio.c $(F)/fatfs/ff.c $(F)/fatfs/ffunicode.c
sim: sim.c $(SRC) $(O)/main.c $(O)/*.h
	gcc -DSIM '-DVERSION="$(shell cat ../VERSION)"' -D_GNU_SOURCE -O1 -g -Wall -fsanitize=address,undefined -fno-sanitize=alignment -I$(O) -I$(F)/fatfs -I$(F)/minimp3 \
		-Dmain=os_main -c $(O)/main.c -o main.o
	gcc -DSIM '-DVERSION="$(shell cat ../VERSION)"' -D_GNU_SOURCE -D_FILE_OFFSET_BITS=64 '-DARTDIR="$(abspath ../os/art)"' -O1 -g -Wall -fsanitize=address,undefined -fno-sanitize=alignment -I$(O) -I$(F)/fatfs -I$(F)/minimp3 \
		sim.c $(SRC) main.o -lm -Wl,--wrap=g_text -o $@
fuzz: fuzz.c $(O)/player.c $(O)/*.h
	gcc -DSIM -D_GNU_SOURCE -O2 -g -Wall -Wno-unused-function -fsanitize=address,undefined -fno-sanitize=alignment -I$(O) -I$(F)/fatfs -I$(F)/minimp3 fuzz.c -lm -o $@
