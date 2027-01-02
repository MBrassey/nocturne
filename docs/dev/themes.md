# Nine colors, and the pictures in them

- [The colors of a theme](#the-colors-of-a-theme) · [Dark colors](#dark-colors) · [The pictures](#the-pictures) ·
  [Where the choice is kept](#where-the-choice-is-kept) · [The page Style](#the-page-style) · [Another theme](#another-theme)
- [Tests](#tests) · [Memory](#memory)
- What it looks like, and colors of one's own: [the manual](../MANUAL.md#make-it-yours)

## The colors of a theme

A theme is a row in `themes[]` (`ui.c`), and `T` is the one that everything is drawn in.

| | |
|---|---|
| `accent`, `sel` | signs and lines; the light on what is chosen, which begins with 5/16 of white and ends with 1/16 of black (`g_lit()`) |
| `sel_text` | words and signs in that light |
| `text`, `dim` | words, and less important ones |
| `bg`, `bg2` | the gradient behind programs, from the top to the bottom; under their lists lie [waves](design.md) in `accent` |
| `surface`, `line` | [bars where they are empty](design.md#measures), a few panels in the programs; thin lines |
| `rec` | warnings. A recording has the color `ui_rec()`. That is the same, but in Red, where warnings are amber, it is the accent: so it is red in all themes, and a sign on it is white |
| `glow` | a lighter tone of the accent, for what moves with the sound |

All nine follow from Purple, the color the artwork was painted in, by one rule. It works in OKLCH, where equal steps of lightness, chroma
and hue look equal: the hue is that of the new accent, the chroma grows or shrinks as much as the accent's does, and what is dark stays as
dark as it was. Then each was corrected by eye. `sim/design_test.py` (`readable`) computes the contrasts:

| | at least | the lowest of all nine |
|---|---|---|
| `text` on `bg`, `bg2`; on the brightest point of the picture behind lists | 10 | 17.0 (Purple); 10.4 (Yellow) |
| `dim` on the same | 4.5 | 6.7 (Purple); 4.6 (Grey) |
| `sel_text` at the lower, darker end of the light | 4.5 | 4.7 (Purple) |
| `rec` on `bg`, `bg2`; signs in it on the brightest point behind lists | 4.5; 3 | 6.1 (Orange); 3.8 (Yellow) |
| `ui_rec()` on `bg`, `bg2`; white on it | 4.5; 3 | 6.0 (Red); 3.0 (Blue) |

**The listener's own colors** (`theme.txt`) need no name for everything. Two of them follow from the others, as far apart as they are in
the nine: `line` is `surface` with 3/16 of `accent`, and `glow`, if `accent2` is left out, is `accent` with 7/16 of `text`. So on paper the
second color is darker than the accent, and not lighter: whoever goes from one to the other has to calculate with a sign.
On paper `rec`, a light red, would be the palest thing of a page: there it gets 5/16 of `text`.

## Dark colors

The display has 5, 6 and 5 bits for red, green and blue, and `RGB()` cuts the others off. Next to black one step is a lot: `000808` is
seen as green, not as teal, and `080800` as olive, not as a dark yellow.

- So `bg`, `bg2` and `surface` are given in the display's own steps, red and blue in eights, green in fours, and chosen by eye.
- Nothing that is dark already is mixed with black on the player: `g_mix()` cuts off as well, so a dark teal and a dark gray become green,
  and a dark yellow olive. Whoever needs a darker picture gives it darker colors that were chosen on the computer, as `calm[]` does below.

## The pictures

`tools/mkart.py` makes them from `assets/boot.png`, `assets/wallpaper.png` and the accents in `ui.c`. `-s SHEET.png` puts all of them side
by side, as the display shows them. Run it when the artwork or an accent has changed.

| `os/art/` | |
|---|---|
| `wallpaper.art` | `struct wall` in `style.c`: nine times 16 colors, one map of numbers with 4 bits a pixel, `mix[]` and `calm[]` |
| `startup.pic` | the startup picture for the boot area, numbers of a byte and nine times 256 colors: `struct startup` in `startup.h` |
| `boot.art`, `boot.pal` | the same for the system, with the 215 colors that the picture has: those of three themes behind the numbers, the other six with the code of the start |

**One map for all themes.** The pixels of all nine pictures are sorted into groups together, a pixel being a point with 27 numbers. So
another theme is another row of colors, and nothing has to be read or unpacked. What a pixel loses goes to its neighbors, also for all
nine together (Floyd and Steinberg's way).

**The hues.** `tinted()` gives the artwork another accent: white stays white, and what was as light as the old accent becomes as light as
the new one. Two hues need help. A dark yellow is an olive, so the depths of Yellow turn to gold. A pale teal is mint, and a dark one is
sea green, so in Teal the brightest parts turn to ice and the depths to blue.

**The wallpaper** has 0.62 of the artwork's light, as signs and words float on it. Its star would stand between "Music" and "Bluetooth" on
Home and read like a letter: it keeps a third of its light.

- `calm[]`: the colors behind lists, where words lie on the picture. They are 9/16 as bright, only the brightest 8/16, and as near to the
  hue as the display can come. The five darkest numbers have none of their own: each takes the color of the one before it.
- `mix[]`: for the listener's own colors, how many 16ths of `accent` lie on `bg2` for each number; behind lists it is half as many. So
  with a light `bg2` the picture is light everywhere.
- If the sum of the file is wrong, there is the gradient from `bg` to `bg2` in all themes.

**A picture of the listener's own** is `Style/wallpaper.bmp`, on the card or else in the player (`style_picture()`). `bmp_strip()` reads it while
Home, More and Settings are drawn; it is never in memory as a whole. `mkstyle.py` makes one on a computer, and Photos on the player
([how](photos.md#a-photo-as-the-wallpaper)). Both leave it only so much light that words can be read on it, and make it lighter if the words of
the theme are dark.

**The startup picture** is shown twice ([who shows which](start.md#the-startup-picture)), pixel by pixel the same: by the program in the
boot area, and by the system as soon as it runs. Before its first picture the system reads the theme from the clock's registers
(`kept_theme()`). Its colors are gone from memory with the first song. In `startup.pic` the numbers 0 and 252 to 255 mean the same in
every theme: black, panel, pale words, accent, words. Whoever writes over the picture writes these numbers.

- The maker's program in the boot area can only show a plain picture. `bootlogo.picture(theme)` takes one theme out of `startup.pic`, and
  `flash.py` writes the one that the player has at that moment.
- `startup.pic` as it is, is for a program of our own there: that one can read the registers and follows a new choice without a computer.
- The pictures of an installation come out of it as well: `screen.load(theme)` takes the upper part, and below it lie the words of
  `install.art` in the colors with fixed numbers.

## Where the choice is kept

`kept.h` is for whoever needs it before a storage can be read: the system, and a program in the boot area. `tools/kept.py` does the same
on the computer.

- `look` = theme × 11 + brightness, 7 bits, right behind the sum in the first register. Theme 9 is the listener's.
- What lies in the boot area stays there while the system changes. So the sum and `look` keep their places in every later order, and
  `kept_theme()` accepts all orders up to 15.
- `kept_theme()` gives 0, Teal, if the sum is wrong, and for a listener's own theme: the file cannot be read yet, and the registers have
  no bit left to say which of the nine comes nearest.
- `tools/kept.py` puts the registers of versions 5 to 7 into the new order, `understood()` in `keep.c` reads older files. Both have
  the same list of the nearest colors.

## The page Style

`ui_show(n)` changes what is drawn, `ui_set_theme(n)` also what is chosen. `draw_screen()` shows the theme of the row on this page and the
chosen one everywhere else. So nothing has to be undone, whatever leads away from the page: Back, an alarm, the power menu, a call of
`app_begin()`. The page has the built-in wallpaper even if the card has one of its own, which would look the same in all colors.

## Another theme

1. A row in `themes[]`. `line`, `surface`, `bg` and `bg2` in steps of the display.
2. `NTHEMES` in `kept.h` and `tools/kept.py`. The registers have room for one more. The listener's theme moves to the next number: so
   there is a new `KEPT_VER`, and `kept.py` has to know what becomes of the old one.
3. `startup.pic` gets longer: a program of our own in the boot area has to be built and installed anew together with it.
4. The wallpaper's file is full. With ten themes eight numbers can have a color of their own in `calm[]`, not eleven: `LOW` is 8 then, in
   `style.c` and in `tools/mkart.py`.
5. `tools/mkart.py`, and look at the sheet; the arrays `art_wall` and `boot_colour` in `sim/sim.c`, and `calm()` in the two tests.
6. `sim/design_test.py readable`, `sim/themes_test.py`, `sim/kept_test.py`.

## Tests

| `sim/themes_test.py` | |
|---|---|
| `first`, `same_files` | the display shows the startup picture of the chosen theme from the first moment, pixel by pixel the one for the boot area; also with registers that hold nothing, nonsense, or the order of an older version |
| `each` | from another theme to this one: 25 ms after the button the whole page has its picture; Back, Play, a new start; Home, Style and a list, pixel by pixel |
| `music` | through the list again and again while a FLAC or MP3 file plays that takes most of the time: no gap |
| `between` | the power menu, switching off, locked buttons, a dark screen, an alarm, headphones that are lost, a card pulled out, all while Style shows another color than the chosen one |
| `own` | a dark and a light `theme.txt`: the picture is mixed from it, without the card there is Teal, and with it the colors are back |
| `follows` | the rings in Files have the color that follows from `panel` and `accent`, and nothing of Teal; on paper the sign of Delete is darker |
| `behind_words` | `mkstyle.py` makes a dark, a white and a half white picture ready for light and for dark words: they stand out from it at least as 4.5 to 1 |
| `damaged_picture`, `at_random` | the gradient in its place; any buttons |

`sim/design_test.py` compares every screen in every theme with a full redraw, `sim/kept_test.py` has the updates from versions 5 to 7 and
from old files, and `tools/test_flash.py` checks that an installation writes the right picture, and writes nothing if the color is still
the same.

## Memory

| | bytes |
|---|---|
| Resident, more than with the seven themes before | 232 |
| `wallpaper.art` | 10,750 of 10,752; each theme takes 54 |
| `startup.pic` | 25,600 of the 40,960 in the boot area |
