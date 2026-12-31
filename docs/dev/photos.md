# Photos

- [Files, and parts that take turns](#files-and-parts-that-take-turns) · [The copy in memory](#the-copy-in-memory) ·
  [From the file to the copy](#from-the-file-to-the-copy) · [The way to the next photo](#the-way-to-the-next-photo) ·
  [What is on the display](#what-is-on-the-display) · [The photos beside each other](#the-photos-beside-each-other) · [GIF](#gif)
- [Trouble](#trouble) · [Time and memory](#time-and-memory) · [Tests](#tests)
- What it does: [the manual](../MANUAL.md#look-at-photos)

## Files, and parts that take turns

The program is larger than the place that a program has in memory (`__app_most`). `photos.c` is one file for the compiler, with seven
headers that only it includes. What is always needed lies in front, and behind it is room for one of six parts (`photos_part`, eight
sectors). `part()` reads the one that is needed from the firmware image. That takes 12 to 18 ms.

| | File | |
|---|---|---|
| always there | `photos.c`, `photo_copy.h` | keys, tick, slideshow; the copy of the picture and its way to the display |
| `HEADS` | `photo_head.h` | what a file has, what is read next |
| `JPEG` | `jpeg_data.h` | the data of JPEG |
| `MORE` | `photo_bmp.h`, `photo_gif.h` | the data of BMP and GIF |
| `MENU` | `photo_menu.h` | options, the page about a photo that cannot be shown, the folder, small pictures made ahead, the slideshow |
| `VIEW` | `photo_view.h` | the light around a photo, the bars; what the buttons do: how the photo lies, and the way to the next one |
| `GRID` | `photo_grid.h` | the photos beside each other: where they lie, which small picture is made next, its buttons |

What is only about JPEG and not about the display (`jpeg.h`, `jpeg_head.h`, `jpeg_data.h`, `jpeg_rows.h`) is shared with the covers of
Music; it says at its top what has to be defined before.

`PART(which)` marks a function that the others call, `ALSO(which)` one that only the part itself uses, `CONST(which)` its tables.

- The linker refuses a call from one part to another (`NOCROSSREFS` in `link.ld`), and parts that are too big.
- In the simulator all of them are there, so `HERE(which)` stops it where the player would run into the wrong one.
- A part returns before another one is loaded. So `menu_key()` gives back what is to be done, and the common part does it.

## The copy in memory

A full screen has 40 KB, and the program has 14 KB for all its variables. But the system may want any row again at any time: after
the volume, a message, the power menu or a dark screen. So `photo_copy.h` keeps the picture as JPEG does, only simpler:

- Brightness and two colors of 8 × 8 pixels go through the cosine transform. All bits of all numbers are written from the highest plane to
  the lowest one, with the places of the numbers that begin there. What comes last matters least, so a block can be cut anywhere.
- `level` says how much is cut off, in eighths of a plane. It begins finer than the display can show (`FINE`). When its memory is full,
  `trim()` shortens all blocks a little, 16 of them at a time, and the picture goes on where it was. Nothing is read again. `cut` says how
  far that is, so that a half shortened copy can be drawn as well.
- The memory has 8,872 bytes (`POOL`). In a folder the photo on show gets 5,800 of them, the small pictures of the next one and the one
  before up to 1,536 each (`kept`). An enlarged one gets all of it. While the photos are beside each other, those in sight share it. Photos
  end with 29 to 38 dB against the exact picture, dither included. A flat drawing takes a tenth of the room.

A pixel goes to the display in two words, red and blue in one, green in the other, so two colors are mixed with one multiplication.
`dotted()` makes 16 bits of them with a fixed 4 × 4 pattern (ordered dither): skies have no bands, and nothing crawls when a part is drawn
again.

There may be two copies: `now` is being made from the top, `was` is one from before, and shows where `now` has nothing yet. As `now`
grows, `was` gives its first rows away. `now` may be an enlarged part, `was` is always the whole picture. `view` says which part of
it at which size is wanted, `spot[]` which way its rows and columns run on the display: turning is only a matter of drawing.

## From the file to the copy

The picture is made in units of eight rows of the copy. Each pixel of the copy is the mean of the whole area it covers, so nothing
flickers and no line gets lost. `add()` sums that up in the strip of `gfx.h`, which is free between two drawings.

- **JPEG:** a block becomes 1, 2, 4 or 8 pixels each way, whatever is just finer than the copy, and only the numbers for that are
  calculated. The mean does the rest.
- **Places:** the program keeps the bit in the file and the last averages for every scan, and for the usual files also for the start of
  each unit. So a unit that was destroyed by a drawing in between is made once more, and an enlarged part begins in the middle of the file.
- **Progressive JPEG:** first the averages alone. If that is not enough for this size, it is a rough picture to begin with. The program
  then looks for all scans that matter and reads them side by side, one unit after the other. Only the corrections of numbers have to know
  what was there before; that takes 16 bytes for a block, of one row and one color (`known`).
- **Phone photos:** above 1.2 million pixels the small picture from the EXIF data comes first. It may have black bars or a slightly
  different shape, and is made to cover the picture.
- **BMP:** of large ones each pixel of the copy is the mean of 4 × 4 or more pixels, evenly spread over its area.

`tick()` goes on with that for 20 ms at a time; the longest steps, when a row goes to the display, take 40 to 60 ms, and up to 0.11 s
while a photo is enlarged. So every key counts at once. After turning, enlarging and moving, the picture is drawn at once from what there
is, and read again a quarter of a second later if no other key follows. When a photo is complete, all of the display is drawn once more,
in four steps (`left`): its light is known then, and rows that were drawn before the copy became coarser look as they will whenever they
are drawn again.

## The way to the next photo

When the photo on show is complete, `ahead()` makes small pictures of the next one, the one before, and at last of itself, each large
enough to cover 48 × 53 pixels: from the picture that the camera put into the file, or from the file, eight pixels at a time. With the
key, `go()` makes the small picture `was` and draws it enlarged, with its own light and its own name; then the file is read as usual and
`now` covers it from the top. The small picture of the photo one comes from stays: it is the one before now.

The photo's own small picture lies in the heap, where the tables of a file are otherwise: nothing is read by then. Whoever needs the heap
calls `clear_heap()` first.

A folder is read once, for the number of its photos and for the places of the 40 entries next to the one on show (`where`). So the next
file is opened by its place, which takes no time in a folder with a thousand photos.

## What is on the display

What has been seen stays in sight until something better covers it.

- `begin()` starts a pass. Before that `now` becomes `was`, if it is of the whole picture. If it is not complete yet, `borrow()` completes
  it from `was`, since that has given its upper rows away already.
- As long as there is no `was`, the pass goes on to its end, whatever is wanted meanwhile, and its rows appear turned or enlarged. Only
  then the one for the new view follows. So there is something to see wherever one goes.
- The light around it is made of 64 colors, 16 for each edge (`take_light()`): each the mean of the outer half of a block. `rays()` goes
  outwards from the edge, one pixel after the other: the colors flow into each other, more so with each step, and get darker, from 0.62 at
  the edge to 0.10 at the end of the display. Behind the corners the distance is that to the corner. The first look has a light of its
  own; when the photo is complete, it is taken once more, if it differs enough to be seen.
- The bars are drawn over the photo by `scene()`, like everything the system asks for. The title line is always drawn as a whole, through
  `app_draw()`, so that the system's own messages stay on top.
- The photo gets darker towards them: 13/16 as far as the text goes, then a sixteenth less with each row. So they can be read on a white
  photo as well, and there is no edge. While a photo is being made its rows go to the display only between the bars; what lies under them
  follows every half second, since they are not in memory at the same time as what reads the file.
- In a slideshow the next photo is made three seconds ahead, while the old one is still on the display. If the system wants to draw
  something then (`redraw`), the new one simply comes early.

## The photos beside each other

`many` says that all of them are on show and one is chosen (`nth`). A folder opens like that; with a single photo in it that one opens at
once. `layout()` gives them all of the display: two lie one above the other, three and four are 2 × 2, five and six 2 × 3, and from seven
on there are 3 × 3 fields of 42 × 46 pixels with a dark one between them. Whatever a photo has too much for its field is cut off on both
sides. The chosen one lies in light over its neighbors, 12 pixels wider and higher than its field. Its light always fits on the display,
also in a corner; of two photos it is as wide as that allows (`field_of()`).

- **Small pictures** are copies like the others, only smaller, and lie in the same memory: `POOL` divided by the number of fields is what
  one may take at most, 985 bytes with nine. `wanted()` picks what is made next: the chosen one, its row, the other rows in sight, and
  then a row further on in the direction in which one goes. What is farthest away has to go for it.
- **Soft pictures:** `note()` keeps a single block of 8 × 8 pixels for each photo in sight, 32 bytes, and there is room for twelve. A
  photo on the whole display needs the memory of the small ones. So on the way back all fields are there at once, soft, and are made once
  more, from the chosen one on.
- **Drawing:** what has changed is drawn 20 rows at a time (`left` has a bit for each of these strips), first the title, then the ones
  around the chosen one. A key that comes in between is seen to at once. A step to the side takes about 0.1 s until all of it is on the
  display. That is why the chosen one does not move there in small steps.
- **Buttons:** Next and Previous repeat while they are held (`keys_seek`), M and VOL go a row up and down, and six rows at a time after a
  second and a half.
- **The title** is the day on which the photo was taken, or its name if the file does not say it; until its file has been read, "4 of 25".
  The same stands over the photo when it is open (`called()`).
- **What cannot be shown** has a sign in its field, and the title says why: "Damaged photo". A GIF has the sign of a film: its codes need
  all the memory (see below), and the other fields would have to be made again after it.
- **At the top** the photos beside the folders are those of all places together (`merged`). When a card goes in or out there, they are
  counted again (`count_again()`). A photo that is on show then stays. If it was the only one, its copy may take all of `POOL`; as long as
  it does, its new neighbors get no small pictures (`begin()`).

How long it takes, in seconds. The first line was measured on a real player on 2026-12-30, with photos of 1 to 3 megapixels that have no
small picture inside, when the built-in storage gave about 6 MB a second. The others are from the simulator, with 200 photos in the folder:
a card with exFAT and clusters of 4 KB, and the built-in storage with those of 32 KB and 6 ms for each page.

| | The first one | All nine | A row further |
|---|---|---|---|
| 1 to 3 megapixels, on a real player | about 1.5 | about 8.6 | about 0.7 for each photo |
| 1600 × 1200 with a small picture inside, on a card | 0.1 | 1.0 | 0.4 |
| the same in the player | 0.2 | 1.1 | 0.5 |
| 1024 × 768 without one, on a card | 0.3 | 2.6 | 0.9 |
| the same in the player | 0.3 | 3.6 | 1.3 |

Back from a photo its field is there at once, the others are soft, and on that player all of them were sharp again after about 5 seconds.

## GIF

The codes need all the memory, so there is no copy: `gif_work()` sends each row to the display when it is complete, as the mean of the
rows in the file. If the system draws over it, the animation starts again. The picture lies between the two bars, so that they do not
disturb it. Its light comes from the sums of its outer rows and columns, once the first image is complete. The small pictures have to go
for it: from a GIF the next photo appears as soon as it is read.

## Trouble

| | |
|---|---|
| A read fails | the file is opened again, and the unit or the look at the head begins once more; what is on the display stays. After four times without a new unit: "Can't read it" |
| Damaged data | what follows it stays empty, up to the next restart marker if the file has them. Without a head that makes sense: "Damaged photo" |
| Numbers that lie | sizes, tables and places are limited where they are used to write |
| Card pulled out | the system closes the program and shows the list |

## Time and memory

Counted in the emulator (instructions, two cycles each, at 96 MHz; see [Tests](#tests)):

| | First view | Complete | Turned or enlarged |
|---|---|---|---|
| 1000 × 800 | row by row | 1.2 s | 1.4 to 2.9 s |
| 1000 × 800, progressive | 0.5 s, rough | 1.9 s | 1.4 to 3.3 s |
| 12 megapixels, 2.3 MB | 0.5 s, the small picture inside | 6.5 s | 4.5 to 7 s |
| 12 megapixels, progressive | row by row | 3.0 s | 3 to 6 s |
| 640 × 480 | row by row | 0.8 s | 1 to 2 s |

The next photo is on the display after 0.08 to 0.09 s, all of it, light and bars included; it appears from the top, and its first rows are
there after 0.02 s. A turned or enlarged one takes 0.09 to 0.15 s, made from what there was.

The variables have 13,960 of 14,000 bytes, the common part 6,643 of 6,656, the parts 4,008, 3,890, 3,834, 4,088, 4,083 and 3,969 of 4,096.
From the main loop to the decoder of a song the program needs up to 3,064 bytes of stack; `show()` has 2,248 of them. The compiler has
options of its own for this file (`PHOTOS` in the `Makefile`): they save 280 bytes in the common part and 80 in each of the others, and cost
4% of the time until a photo is complete; `show()`, which all pictures go through on their way to the display, is left out of it.

**PNG** is left out: it needs the last 32 KB of what was unpacked at any time, more than twice of what a program has. Only pictures saved
with a small window would work, and hardly any program does that.

## Tests

`sim/photos_test.py` has six parts; `ONLY=text` runs just the scenarios of `program` with that in their name.

| | |
|---|---|
| `pictures` | 196 files of all kinds, sizes, colors and orientations against the exact mean of their pixels. 29.5 dB pixel by pixel, 36 dB for the means of 4 × 4, where the dither does not count; one pixel beside would give 25. The light around each against a model of it. And the first look, right after the key: soft, but its colors are right. `REAL=dir` adds the photos of a folder |
| `ways` | turned, enlarged and moved at any moment while a photo is being made: the display is drawn again now and then and has to look as before, from the first row on. Then the same with one of 400 reads failing: the same picture in the end. And at each moment of a picture with very much detail it is drawn, left or turned: the copy has the same numbers in the end |
| `grid` | 2 to 12 photos beside each other, and any kind of file, with a look at every moment: each display drawn in pieces is the same as one drawn at once, all fields get there, and the chosen one stays the same on the way to a photo and back |
| `damaged` | files with wrong bytes, pieces missing, cut off, and reads that fail, with random keys; `ROUNDS=N` for more |
| `speed` | three photos on an emulated processor: when they are complete, when turned; the next one within 0.1 s, no key and no step longer than 0.16 s. Needs `qemu-system-arm` and the compiler for the player |
| `program` | the program in the simulator, with a card and without one: names and numbers, options, slideshow, deleting, music, Bluetooth, radio, an alarm, the card pulled out or exchanged, themes, what lies over a white photo and over a GIF, random keys, 3,000 photos |

On a real player a JPEG of 12 megapixels and the bars of a slideshow were the same as in the simulator, to the pixel.

`sim/photo` is the program alone, with its parts checked by the compiler's sanitizers:

```sh
make -C sim photo
sim/photo show photo.jpg out.ppm dm100y     # keys: n p m d b, y = Play, N P = held; 100: wait so many ms; 0 first: before it is complete
HOLES=1 sim/photo show photo.jpg out.ppm d  # draws all of it again now and then, and stops if something is gone
ERR=400 sim/photo show photo.jpg out.ppm    # one read in 400 fails
GRID=1 FOLDER=dir sim/photo show dir/photo.jpg out.ppm nnd  # all photos of a folder beside each other, and this one is chosen first
PLACES=1 sim/photo show photo.jpg out.ppm 900ex  # in all places; e: the storage fails from now on, or no more; x: a card goes out or in
sim/photo moments photo.jpg                 # disturbed at each moment; ALL=1: in each of three ways every time
```

And what a photo costs the player's processor, in instructions: 48 million of them are a second at 96 MHz (`os/host/photo_speed.c`).

```sh
make -C os photo-speed FILE=$PWD/photo.jpg
```
