# Menus: tiles, light, the question, movement, themes, icons, pictures

- [Measures](#measures) · [Entries](#entries) · [Light](#light) · [The title line](#the-title-line) ·
  [Which button does what](#which-button-does-what) · [Words](#words) · [The question](#the-question) · [Play held](#play-held) ·
  [Movement](#movement) · [Themes](#themes) · [Settings](#settings) · [Icons](#icons)
- [Tests](#tests) · [Pictures for the documentation](#pictures-for-the-documentation) · [Memory](#memory)

## Measures

All screens share the same edges, so nothing jumps when one follows the other.

| | |
|---|---|
| Tiles, the light on a row | from x = 3 to 124, tiles with gaps of 2 |
| Text in a row | from 8 pixels inside that, with an icon from 27 on; its value ends at 117 |
| Scroll bar | the last two columns |
| Title line | the first 19 rows (`HDR_H`), also for messages |
| Down to | row 156. The display is so small that no strip of it should stay empty: tiles get the room, or a line that says more |
| Corners of the light | 12 for tiles; round ends on a row, a full circle on Home (`lit()`) |
| What a button does | its sign in a ring of 17 × 17, then a word: `ui_button()`. In the last line (`KEY_Y`), or in row 126 where the signs of further pages stand below it; from x = 3, up to 3 pixels from the right edge (`x < 0`), or in the middle (0). Two fit when their words have 76 pixels together |
| A button within a sentence | `\ue001` in the text is the sign of Back in its ring, `\ue002` Play, `\ue003` Next, `\ue004` M, `\ue005` VOL: "Hold \ue001 to unlock". It has 17 pixels, and is measured and wrapped like a letter (`A_BUTTON` in `ui.h`). A translation puts it where its own sentence needs it |
| What the chosen row does | a sentence in the room below a short list, over up to three lines, from y = 106 (`SAY_Y`): `ui_below()`, for Settings, the Bluetooth page and the power menu. The list of Sound has six rows and no room for one |
| What a page is about | a sign, a name in bold and a sentence: `ui_page()`, for a question, an empty folder, a card that cannot be read |

Our own texts have to fit: the simulator stops at one that is wider than its place, and `show_toast()` at a message wider than 120 pixels.
Only names of files, songs and devices may be longer. They scroll while they are highlighted (`ui_text()`): each time they come round they
rest for two seconds at their beginning (`UI_REST`), and where they go on they fade out over an eighth of their place. On Now playing the
title and the artist can both be too long: they take turns then, so that only one of them moves (`np_step()`).

These sentences are in `help.h`, 64 letters each. They are a part of their own that `say()` reads when one is needed, to where Music has
its list otherwise. So a page with a list of Music or a program on it has none, and one more sentence costs 64 bytes in the file of the
system and nothing else. `below()` chooses the sentence, `leads_to()` the word for Play.

Behind them lies (`style_backdrop()`):

| | |
|---|---|
| Home, More, Settings | the wallpaper of the theme, or the listener's own |
| All lists, Music | the one of the theme, with 9/16 of its light: words lie on it (`CALM`) |
| Style, the screen of a song | the one of the theme (`WALL`) |
| Programs | a dark gradient from the theme's `bg` to its `bg2`: they lie in the memory of the wallpaper |

Signs and words stand on that itself, without a box around them, messages in the title line as well. Only what is highlighted lies in
something: in light. The `surface` of a theme is for folders without a cover, for bars where they are empty, and for a few panels in the
programs. No new ones should follow.

## Entries

A screen with something to choose has `list_count()` entries, of which `in_sight()` are shown from `top` on, and `sel` is
highlighted. `entry(i)` says where one is. `entries()` draws all of them with a function for a single one: `home_tile()`,
`menu_tile()` (More, Settings), `grid_tile()` (folders) or `list_row()`. It calls that twice:

1. First comes the shine that the light throws around it, and then every entry as it looks when it is not highlighted. So the shine is
   never on top of the words beside it.
2. Then comes the light itself, wherever that is at this moment, and every entry it touches once more as it looks when highlighted, but
   only inside the light. `g_only()` (`gfx.h`) keeps everything else out.

So text and icons change their color exactly at the edge of the light while it slides over them. Whatever writes into the strip by itself,
like `cover_draw()`, has to respect `g_x0` and `g_x1`.

A new entry in More: a name in `enum { APP_... }` (`app.h`), its icon and word in `list_item()`. An entry with a value, for
instance the time, puts it into `it->meta`: a narrow tile then shows it in place of the name, a wide one (the first in More, and the last
of an odd number in Settings) both. It has to be drawn again when it changes (`draw_status()` does so for the title line and Settings).

## Light

`g_lit()` draws it, a box with corners as round as one likes: a circle, a bar with round ends, a tile. It is brighter above than below, in
64 steps: `g_mix()` makes 16 of them, and between two of these the pixels alternate, so that no stripes show. Its shine reaches 6 pixels
(`GLOW`) beyond its edge. Whoever draws a highlight anew has to draw these, too (`draw_lit()`).

`g_sign()` draws a large icon with the same light from above. On the highlight an icon is a shadow without its glow, which would look like
dirt there (`sign_at()`, `g_floor`). The programs have `ui_light()` for it, and `ui_row()` with `ui_mark()` for rows: the light has to be
drawn before the words in it and beside it, and whoever moves it draws from `GLOW` rows above to `GLOW` below.

## The title line

`ui_status()` draws it: the title on the left, then the sleep timer, the Bluetooth sign and the battery. It returns where the room for the
title ends.

- **What is told for a moment** stands in this line, too: a message, the volume, or where in a long list one is (`overlay()`). As long as
  that is so (`ui_told()`), `ui_status()` draws nothing and returns 0. Whoever adds something of its own to the title has to leave it out
  then.
- Where there is something else in these rows, a book, a photo, or the cover in the menu of a song, the message lies on a veil that ends
  softly (`overlay()`).
- **The red dot** beside the battery is there on every page while the radio is recorded (`tape_on`).
- **While headphones are away,** `ui_says` stands there in place of the title. A title of 0 means that the page puts its own there.

## Which button does what

A new page takes one of the columns of this table. Only what is not in it needs a sign.

| | In a list | Among tiles | A song, the radio, a photo, a film | Clock, Steps, Equalizer | In a book |
|---|---|---|---|---|---|
| **Play** | opens it, or does it | opens it | goes on, or stops; with photos a slide show | begins, stops or sets what the page is for | menu |
| **Next** | opens it, too. Where more can be done with it, shows what | to the right | the next one | the next page | the next page |
| **Previous** | back | to the left; from the first one back | the one before | the page before | the page before |
| **VOL** / **M** | down / up; held, faster and faster | down / up | M: menu. VOL: the list of stations; a photo turns; a film gets darker or brighter | changes what is shown | the next page / the page before |

**Back** goes one step back everywhere, and held for two seconds it opens the power menu. On a player without volume buttons, M and VOL
are the volume while something plays.

- A button is shown by [its sign](#measures), never by its name in words ("Press Play", "M: options"). M and Back stand at the left, Play
  and Next at the right, a single one in the middle. Back alone needs no sign: it always goes back.
- Play shows what happens next: the sign for pausing while something runs.

## Words

One thing has one name, wherever it is written: a row and the page it opens, the button and what is said about it.

| Say | Not |
|---|---|
| headphones | headset, phones, device (but "Find devices": a speaker is one, too) |
| Off | No, for something that can be switched |
| button | key |
| choose | pick, select |
| remove | forget, for what can be connected or found again |
| delete | erase, remove, for what is gone then |
| the card, an SD card | memory card, storage |
| Insert an SD card / Put the card back in | there was none / it was just taken out |
| copy | transfer, load |
| Can't ... | Error, failed, unable to |
| can't be changed | read-only, can only be read, can't be written |
| full, no space left | no room |
| once more, again | anew, afresh |

- American spelling: color, favorite, center. The style "Grey" keeps its name.
- Numbers have a unit, and one decimal where the whole number would be 0: "0.2 GB", not "0 GB".
- An abbreviation only if there is no room for the word, and never one that has to be guessed.
- A question is answered with what happens: "Delete it" and "Keep it", not "Yes" and "No".
- A sentence says what to do, or what one gets; not how it is made. It is for somebody who has learned English at school: short words, no
  word that has to be guessed, and nothing that the row has already said.

## The question

Nothing that cannot be undone happens at once. There is one question for all of it: a sign, what it is about, what it means, and two
answers. The first one is harmless and highlighted. Only Play answers, and only VOL leads to the second answer: so neither one button that
is pressed too often nor two others in turn, as in a pocket, can say yes. Back and Previous mean the first one, and Next does nothing.

A program asks with one line, as the last thing that its `key()` or `tick()` does, and gets the answer in `key()`:

```c
	case DELETE:
		app_ask(&i_photo, 0, 0, 0);
		return 1;
...
	if (k == KEY_YES) {
		/* delete it: then 1 = the program goes on, 0 = it ends */
```

`void app_ask(const struct icon *sign, const char *name, const char *line, const char *deed)` (`app.h`):

| | | 0 stands for |
|---|---|---|
| `sign` | a large icon, of the kind of thing it is about | |
| `name` | what it is about. If it is too long, it moves | the name of the open file (`file_name`), as lists show it |
| `line` | a line of its own, above "You can't get it back": how much it is, or what it is. If it begins with `\n`, it takes the place of that sentence: for what can be had again, like a station of the radio | no such line |
| `deed` | the second answer, with the bin | "Delete it" |

- The texts have to stay where they are until the answer: constants, or variables of the program that are not on the stack.
- Nothing of the program is called or drawn while the question is open, and `app_busy` is 0. It does not have to know that there is a
  question: no page, no highlight, no keys of its own for it.
- `KEY_YES` is no button. The question stays on the display while `key()` does the deed. If that can take longer than a moment,
  `app_say("One moment")` first.
- After the harmless answer `tick()` goes on and the program is drawn anew, as it was. A program that only exists to ask (`fileask.c`,
  `card.c`) sets `app_busy = APP_OVER` in that `tick()`: then it is never seen again.
- An alarm ends the program as ever. Another card ends the question without an answer, and then the program is told as ever.
- Whoever draws over the whole display by itself (`app_full`, Videos) stops its picture first: `menu_open()` does that in Videos.
- The next song ends the question about the one before it (`ask_no_more()`), but no other question.
- It is not for the page of a running recording: that has its own loop (`S_REC` in `main.c`).

The system's own questions are in `main.c`: a name in `enum { ASK_... }`, its texts in `own[]` (`ask_first()`), and what happens in
`ask_over()`. Those before `ASK_RESET` lead out of this system and delete nothing: they have the check mark in place of the bin.

It is about things that are lost. Whether to go on, what to do with a file that is there already, and whether the music may stop are
ordinary questions with "Go on" and "Not now" (`fileui.h`).

## Play held

Play, like Back, can only say what it is when it is let go, or after a while: `KEY_PLAY`, `KEY_NOW` after 0.7 s, `KEY_LONG` after 2 s
(`look_at()` in `keys.c`). It leads to what plays, from everywhere, and Back leads to where it was held again.

- `KEY_NOW` comes only if `keys_hold` was set for this one look at the buttons. Only `ticks()` in `main.c` sets it, and only where that
  has a meaning: something plays or can go on, and there is no question, recording, film or work that goes on. So everything with a loop
  of its own (the recorder, the power menu, the message about USB) gets a press, without knowing about it.
- Where a hold has no meaning it stays a press for up to 2 seconds. Some people press slowly. A program can take it back in its `tick()`:
  the Recorder's list does so while Play would record, so a slow press on its disc records.
- `go_now()` closes a program as Back does (`app_end()`). The Library, Files and the Recorder stay open, because they may lie under Now
  playing anyway (`beside()`). The radio's own lists are left by closing and opening the radio, as after an alarm.
- Play is also what switches the player on. That press, however long, gives nothing: `keys_init()` begins as if all had been told.
- After 2 seconds a line says that Back switches the player off. Play does not: it is the button that is pressed most, also in a pocket.
- The button on headphones is another matter, and stays as it is.

## Movement

`slide()` is called before an entry or a screen changes and keeps where the highlight is. `under_way()` works out from the clock how much
of the way is left, `mark()` where that is: 44 % of the way with the first picture, all of it after 60 ms. `ticks()` draws a step every 10
ms or more. If its old and its new place are close to each other, both are drawn in one piece, or there would be two halves of it for a
moment. Otherwise the new one comes first, so that it is always in sight. Nothing waits for it: a key in the middle of the way starts the
next one from there.

- A screen is drawn at once and complete. Only the highlight still moves on it, and not on one that has none (`under_way()`):
  there it would draw over the picture of a song or a program.
- Play makes it give way first (`slide(4)`: 2 pixels on each side in the first picture), before anything is read, and Back does
  the same in a folder. It stays like that until the new screen is there.
- Settings are written when nothing moves any more (`unsaved`), not before the next screen: a card may take its time. If that
  would interrupt a song, the file waits for the end of the song (`save_later()`). Whatever switches the player off writes them as well.

The screen of a song opens with its first sound (`np_show()`), not when it is chosen: until then the list is on show, and keys are
for the list. Whoever moves on in it meanwhile stays there. The playing sign needs a song that plays, not one that is tried.

A slide of the whole screen was tried with 24, 48 and 128 pixels and left out: it delays the finished picture by 30 to 50 ms,
and as only a strip can be drawn at a time, it tears.

## Themes

A theme is a row of colors in `themes[]` (`ui.c`), and everything is drawn in those of `T`. The first one is the default, and the one of
the listener (`theme.txt`) comes after the last. `ui_show()` changes only what is drawn, `ui_set_theme()` also what is chosen: so the page
**Style** shows the theme of the row that one is at, and whatever leads away from it finds the chosen one again.

[Themes](themes.md) has the rest: the rule behind all nine, the pictures in them, where the choice is kept, and what a new one needs.

## Settings

`group_of[]` gives each setting its tile, `group_tile[]` the tiles their icons and names. A new setting is a name in `enum { SET_... }` at
the place it is to have in its list, a line in `group_of[]`, its icon and words in `list_item()`, what Play does in `activate()`, and
[if it has a value](ways.md#up-and-down-in-a-row-with-a-value) a bit in `VALUED`. What only the menu of a song has comes after `NSETTINGS`
(`SONG_...`); `setting()` leaves out the rows that a song does not need. Tests find a setting by its name: `DOWN * ROW["style"]` or
`$(to style)` is the way there from the first tile.

## Icons

`tools/mkassets.py` draws them, and `--sheet FILE.png` makes an overview with every icon at its real size and enlarged.

| | |
|---|---|
| `i_...` | large, for tiles, with a faint glow: up to 46 × 46 |
| `s_...` | small, for rows and signs: 12 × 12 |
| `k_...` | the signs that are printed on the buttons, for `ui_button()` |

Each picture and letter is packed as one long number (arithmetic coding, `tools/mkassets.py` says how), by what stands to the left of a
pixel and above it: that is little more than one bit for each. Of the 16 shades they have every third, and the faint glow of the large
icons keeps its own: that changes no pixel by more than 1/15, but makes them a fifth smaller. Pictures from 18 pixels of width on are kept
without their empty edges. The sign for what a folder holds is drawn in `i_folder` (`small_sign()` in `main.c`), both larger than they are
here (`g_large()`).

Almost half of the time that Home and More take to draw goes into unpacking (`rows()` in `gfx.c`): seven rows of a list 6.1 ms, the six
pictures of Home 5.3 ms. So whoever changes it should count the time, not only the bytes.

## Tests

`sim/design_test.py` (`design` in `tools/test.sh`) has both storages, folders with and without pictures, and mostly draws at the
speed of the player:

| | |
|---|---|
| `key` | films the display after a key: something shows within 6 ms, the highlight is in sight in every picture, and after 110 ms all is at rest |
| `there_and_back` | after some way and the same way back the screen is the same to the pixel |
| `tiles`, `lists_of_settings`, `out_of_programs`, `quick_keys` | every key on every tile, by a walk at random; Back leads to where one came from; no key is lost while the highlight moves |
| `sound` | WAV, MP3, FLAC, radio and Bluetooth go on without a gap while all menus are used |
| `in_the_middle` | power menu, locked buttons, a dark screen, volume, a card pulled out and put in while it moves |
| `broken_songs`, `hard_to_play` | a list stays whole while 40 broken songs are tried; songs that begin with 1.5 MB of something else, or have no sound at all, and keys pressed meanwhile |
| `saved` | a change is kept if the player is switched off, or loses its power, right after Back |
| `at_rest` | nothing is drawn where nothing changes |
| `readable`, `theme` | contrast in every theme; every screen in every theme, compared with a full redraw, and nothing at the edges |
| `alarm` | the time of the alarm lies in the light when it is chosen, as the rows below it do |
| `keys_at_random` | 260 random keys with events at the player's speed (`monkey_test.sh` draws six times as slowly) |

`sim/looks_test.py` (`looks`) is about the question, the title line and what a page says; a test's name runs only that one:

| | |
|---|---|
| `asks` | from everywhere: it tells its texts, begins with the harmless answer, only Play on the other one does it, and each of the four ways to say no leads back to the same picture as before, to the pixel |
| `alike` | the title, the signs and the answers are the same pixels everywhere |
| `in_the_player` | the same in the player's own storage, once that can be written |
| `for_a_film_that_cannot_be_shown`, `a_card_that_cannot_be_read`, `the_music_stops_first` | the special cases |
| `meanwhile` | the next song, a dark display, the power menu, the volume, an alarm, a card pulled out, an almost empty battery, a player without volume buttons |
| `explained`, `explained_again`, `explained_while_it_plays` | every row of a short list in Settings has its own sentence; it is still there after a program, the power menu and another card, and a song and the radio go on while it is read |
| `no_room_for_words` | a full page has none, and "Auto pause" says what it does |
| `nothing_there` | each empty list says what is missing; Play leads there, and Back to the same picture |
| `leads` | the Bluetooth page in all its states: the right sentence, the right word for Play, and none of the others |
| `copying` | the pages while a computer copies: the headline stays in its place, the computer shines when it is there, its display has what comes next, and the light on the cable runs the way that the files go |
| `on_the_way_out`, `goodbye`, `at_the_cable` | the power menu, the last picture, and the page when a cable is plugged in |
| `told`, `lost`, `elsewhere`, `position` | what is told for a moment stands in the title line, and nothing below it changes: volume, lost headphones, "25 / 34"; the power menu keeps its name |
| `veil` | the cover in the menu of a song ends softly below a message |
| `battery` | the emptier, the more red; a sign of its own while it charges and when it is full, not only another color; and the words for all of it |
| `today` | in the calendar only today lies in light, also when there is a full or a new moon; the moon is a quiet sign, and the title line has the days of the full ones |
| `figures` | the large figures of the clock and the timer have room for their light at both sides |
| `menu_told` | the first time after switching on, Now playing says for two seconds that **M** opens a menu: after the number of the song, and before the artist |
| `who_plays` | Now playing shows for 3 seconds which song it is, then the artist; the signs of shuffle and repeat stay; a title and a name that are too long run one after the other |
| `signal` | the ground below the curve of the reception fades away evenly |
| `planet` | on Now playing and with the radio, all of the planet is there where its orbit is highest and lowest |
| `sizes` | a storage below 1 GB has a size, too, and it is rounded only once |
| `said_once`, `a_long_name_runs` | nothing stands twice on a page, and a name that is too long runs |

`sim/onebutton_test.py` (`onebutton`) presses one button again and again, or two in turn, as in a pocket: from every screen, and from
everything that comes by itself, as a card pulled out, an alarm, the cable or an almost empty battery. Afterwards no file, station,
recording or pairing may be gone, no setting may have changed that was not on show, the player may not have left the system, and Back has
to lead home. **A new screen gets its line in `START`** there: the way to it, and it is tried like all others. What may happen all the
same is told by name in the test. `show` before a place's name tells what lies in the light there.

| | walks | from | |
|---|---|---|---|
| `tools/test.sh onebutton` | 1,752 | 265 places | each button alone, 16 times, about three times a second; Next/Play and M/Play in turn: five minutes of one processor |
| with `FULL=1` | 16,568 | 392 places | also every other two in turn, held, slow and quick ones, and what comes by itself at 24 places instead of 6: an hour of one processor |

`WATCH=1` in the simulator is what it looks through: before each button a line with the screen, the texts in the light, the other texts
from the top to the bottom, and all settings.

`sim/space_test.py` (`space`) opens more than 220 screens in many states, with long and short names, one entry and a thousand, nothing at
all, and measures what they use: more than 16 empty rows in one piece are a failure, unless `ALLOWED` gives a reason. So is a button named
in words ("Play: OK") where its sign belongs. `TO_COME` and `IN_WORDS` hold what is known and not good yet; whoever changes such a page
takes its line out. It can also just take the pictures, for looking at all of them in a theme:
`sim/space_test.py --look 6 -o DIRECTORY [NAME]...`

The step `film:NAME:MS:N` of the simulator takes N pictures, one every MS, while the steps go on. `DRAW=1500` makes drawing
about as fast as on the player; the usual 9000 is there to find gaps in the sound.

## Pictures for the documentation

All pictures in `docs` come from one command:

```sh
make -C sim && tools/screens.py -o /tmp/pictures     # to look at first; without -o into docs/
tools/screens.py music clock                         # only these
```

It makes up songs, covers, photos, a film, a book, stations and headphones, opens every screen in the simulator with the keys that
lead there, and frames what it shows. It needs Pillow, numpy, ffmpeg and mkfs.fat.

| | |
|---|---|
| `SCREENS` | each screen: the steps that lead there |
| `PROGRAMS` | the same for the programs in More, and more screens of each |
| `HERO` | the row at the top of the front page, `hero.png`, and the name below each |
| `STRIPS` | several side by side in one picture, for the manual. `themes` is the one with all colors but the first |
| `SINGLE` | those with a picture of their own |
| `BESIDE` | what the simulator is told besides, for instance how fast a card is |
| `FEW`, `RECORDED` | storages with one or two folders, and what the Recorder has already |

The picture of the installation is drawn by the installer's own code. A program that has nothing to show is left out and named at
the end. So is a picture that could not be made, with what the simulator said.

## Memory

| | bytes |
|---|---|
| Icons and letters, packed | 6.9 KB for 80 icons and two fonts, and 0.5 KB of tables |
| What finds, draws and moves entries: `entry()`, `entries()`, `slide()`, `slide_step()`, `mark()`, `under_way()`, `g_only()` | 0.9 KB |
| A single one: `list_row()`, `home_tile()`, `grid_tile()`, `menu_tile()` | 1.8 KB |
| The light: `g_lit()` | 0.5 KB |
| The wallpaper, in all themes | 10.5 KB |
| Stack for drawing a list, the deepest of all, from `ticks()` on | 2,300 with a letter that has to be read from the storage ([names](text.md)), else 1,330 |
