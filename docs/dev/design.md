# Menus: tiles, light, the question, movement, themes, icons, pictures

- [Measures](#measures) · [Entries](#entries) · [Light](#light) · [The title line](#the-title-line) ·
  [When the buttons have to wait](#when-the-buttons-have-to-wait) · [Which button does what](#which-button-does-what) · [Words](#words) ·
  [The question](#the-question) · [Play held](#play-held) · [A button and its page](#a-button-and-its-page) · [Movement](#movement) · [Rings from a socket](#rings-from-a-socket) · [Themes](#themes) · [Settings](#settings) ·
  [Solids](#solids) · [Icons](#icons)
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
| Which buttons lead up and down | nobody guesses that from "M" and "VOL". So the first list after switching on tells it for two seconds in the title line, with signs alone: **M** with an arrow up, **VOL** with one down. The first value between two arrows does the same once more. Any key ends it, it never covers a message or a question, and whoever has gone down on Home with VOL knows it already. A list says that it is on the display with `ui_mark()`, arrows by themselves (`ui_ways` in `ui.h`), and `told` in `shell/told.c` keeps what has been said. On [the ring of This player](system.md#this-player) both signs stand beside what they turn, for two seconds each time |
| It goes on beyond the edge | a small arrow in the middle of that edge, light with a dark line around it, so that it is seen on every photo: `arrow()` in `photo_view.h`, as long as the title of an enlarged photo is there |
| What the chosen row does | its picture says it, in the room below a short list. Words are there only if nobody could know it otherwise: how to come back from the original system, how headphones are made to be found, why there is no answer. They take up to three lines, from y = 106 (`SAY_Y`): `ui_below()`, for Settings, the Bluetooth page and the power menu. The list of Sound has six rows and no room for one |
| A picture of the chosen row | between a list of three rows and that sentence, 32 pixels high, and in the middle of all the room below four, which have none, 28 pixels high: always at the same height within a list. `ui_below()` returns where its middle is, or 0 if the sentence needs that room itself. So a longer sentence in another language never lies on it. It is the row's own sign, larger (`g_large()`), or what says more than that (`setting_picture()`): lights in all colors for Style, a sun as bright as the number for Brightness, a ring that is as full as the storage for Built-in and SD card. With the ring the sentence tells how much is free, in the words of Files: "42 of 67 GB free" (`setting_says()`). Nobody waits for that: until FatFs knows it, by itself or since Files has counted, there are the sign and the sentence of `shell/help.c`. What draws all this is [read when it is needed](../DEVELOPING.md#parts-read-when-needed) |
| The player waits | a star runs round the sign of the headphones, once in 2.7 s, as round the solid in the Clock: from when Bluetooth starts until it has looked for some, as long as the list is so short that their sign is there, and where a song waits for them (`waits()` in `shell/rows.c`, `orbit.c`). It stands still nowhere: when there is nothing to wait for, there is none. It has thirty pictures a second (`turn_tick()` in `shell/screen.c`) |
| What a page is about | a sign, a name in bold and a sentence: `ui_page()`, for a question, an empty folder, a card that cannot be read |

Our own texts have to fit: the simulator stops at one that is wider than its place, and `show_toast()` at a message wider than 120 pixels.
Only names of files, songs and devices may be longer. They scroll while they are highlighted (`ui_text()`): each time they come round they
rest for two seconds at their beginning (`UI_REST`), and where they go on they fade out over an eighth of their place. On Now playing the
title and the artist can both be too long: they take turns then, so that only one of them moves (`np_step()`).

These sentences are in `shell/help.c`, 62 letters each. They are a part of their own that `say()` reads when one is needed, to where Music has
its list otherwise. So a page with a list of Music or a program on it has none, and one more sentence costs 63 bytes in the file of the
system and nothing else. `below()` chooses the sentence, `leads_to()` the word for Play.

Behind them lies (`style_backdrop()`):

| | |
|---|---|
| Home, More, Settings | the wallpaper of the theme, or the listener's own |
| All lists, Music | the one of the theme, with 9/16 of its light: words lie on it (`CALM`) |
| Style, the screen of a song | the one of the theme (`WALL`) |
| Programs | a dark gradient from the theme's `bg` to its `bg2`: they lie in the memory of the wallpaper |
| Lists of a program | on that gradient three ribbons of thin lines in `accent`, in the lower half: a quiet relative of the artwork, calculated for each strip (`style_waves()`, 1.1 ms). No dot gets more than 7/32 of the color, so words are as clear on it as on the artwork. `style_backdrop()` does the same for questions and the menu of Power over a program. Not where a page has a picture of its own: the clock, steps, the radio's scale, photos, films, the text of a book |

Signs and words stand on that itself, without a box around them, messages in the title line as well. Only what is highlighted lies in
something: in light. The `surface` of a theme is for folders without a cover, for bars where they are empty, and for a few panels in the
programs. No new ones should follow.

## Entries

A screen with something to choose has `list_count()` entries, of which `in_sight()` are shown from `top` on, and `sel` is
highlighted. `entry(i)` says where one is. `entries()` draws all of them with a function for a single one: `home_tile()`,
`menu_tile()` (More, Settings), `grid_tile()` (folders) or `list_row()`. It calls that twice:

1. The first time come the entries as they look when they are not highlighted.
2. The second time come those that the light touches, as they look when highlighted, but only inside the light. `g_only()` (`gfx.h`) keeps
   everything else out.

At rest the light itself is drawn before all of them, so its shine is never on top of the words beside it, and the one entry that lies in it
is left out the first time. While the light slides, it is drawn between the two. So in a list, text and icons change their color exactly at
its edge. Through glass (see below) one sees the entries as they are, and there is no second time: that is why it slides so fast.

Whatever writes into the strip by itself, like `cover_draw()`, has to respect `g_x0` and `g_x1`.

A new entry in More: a name in `enum { APP_... }` (`app.h`), its icon and word in `more_row()` (`shell/programs.c`). An entry with a value, for
instance the time, puts it into `it->meta`: a narrow tile then shows it in place of the name, a wide one (the first in More, and the last
of an odd number in Settings) both. It has to be drawn again when it changes (`draw_status()` does so for the title line and Settings).

## Light

What is highlighted lies in it. There are two kinds, and `ui_lit()` knows which one it is:

- **A row** lies in a bar full of light, and what stands on it is dark.
- **Whatever is higher than a row,** all of Home and every tile, lies in glass: a ring of light that holds 40 percent of it inside, and words
  and signs on it are as bright as ever. In sunlight a surface and the ground come close to each other, but a line that is full of light does
  not. `GLASS` in `ui.h` is that number; with 100 there is no glass, but a bright surface with dark signs on it.

`ui_ink` is the color for what lies in the light that was drawn last, so a page need not know which kind that was. The ring has a point of
light on it, as bright as words. It rests as long as nobody presses a button: a page that is only looked at costs nothing.

`g_lit()` draws both, a box with corners as round as one likes: a circle, a bar with round ends, a tile. There is more light above than below, in
64 steps: a pixel can be mixed in 32 of them, and between two of these the pixels alternate, so that no stripes show. Its shine reaches 6
pixels (`GLOW`) beyond its edge. Whoever draws a highlight anew has to draw these, too (`draw_lit()`).

`g_sign()` draws a large icon: lines of light, and what matters most in it (`ART_HOT`) as bright as words. In the light it has one color and
no glow, which would look like dirt there (`sign_at()`, `g_floor`). The programs have `ui_light()` for the light, and `ui_row()` with
`ui_mark()` for rows: it has to be drawn before the words in it, and whoever moves it draws from `GLOW` rows above to `GLOW` below.

## The title line

`ui_status()` draws it: the title on the left, then the bell, the sleep timer, the Bluetooth sign and the battery. It returns where the room
for the title ends.

- **What is told for a moment** stands in this line, too: a message, the volume, or where in a long list one is (`overlay()`). As long as
  that is so (`ui_told()`), `ui_status()` draws nothing and returns 0. Whoever adds something of its own to the title has to leave it out
  then.
- Where there is something else in these rows, a book, a photo, or the cover in the menu of a song, the message lies on a veil that ends
  softly (`overlay()`).
- **The red dot** beside the battery is there on every page while the radio is recorded (`tape_on`).
- **The bell** is there on every page while an alarm is going to ring within a day (`alarm_near`, which `alarm_look()` keeps): whoever goes to
  bed sees that it is on. Home draws this line anew every minute and when the bell comes or goes, any other page when it is drawn. Where a
  long title leaves no room, it gives way, and so does the sleep timer. The two pages of the Clock that say when it rings do without it
  (`title_alarm()`).
- **While headphones are away,** `ui_says` stands there in place of the title. A title of 0 means that the page puts its own there.

## When the buttons have to wait

Reading a folder of 20,000 songs takes two seconds, and so may a long playlist. Then a light runs to and fro along the upper edge, in three rows where
no page has anything (`wait_sign()` in `shell/told.c`). It comes when nobody has looked at the buttons for 0.3 s, so all that is quick never shows it. FatFs calls it
wherever it goes on for long, and `lists.c` while it reads a text: nothing else has to think of it. It has memory of its own and draws with a single `lcd_blit()`,
as the drawing buffer may be in use. The next `ticks()` puts back what the page has there. Over a program that fills the display it does not come.

## Which button does what

A new page takes one of the columns of this table. Only what is not in it needs a sign.

| | In a list | Among tiles | A song, the radio, a photo, a film | Clock, Steps, Equalizer | In a book |
|---|---|---|---|---|---|
| **Play** | opens it, or does it | opens it | goes on, or stops; with photos a slide show | begins, stops or sets what the page is for | menu |
| **Next** | opens it, too. Where more can be done with it, shows what | to the right | the next one | the next page | the next page |
| **Previous** | back | to the left; from the first one back | the one before | the page before | the page before |
| **VOL** / **M** | down / up; held, faster and faster | down / up | M: menu. VOL: the other picture of a song; the list of stations; a photo turns; a film gets darker or brighter | changes what is shown | the next page / the page before |

**Back** goes one step back everywhere, and held for two seconds it opens the power menu. On a player without volume buttons, M and VOL
are the volume while something plays.

- M and VOL come again, eleven times a second, for as long as they are held. That is for lists and values. What leaves something behind, as
  a mark or a lap does, or leads to another page, may happen only once for each press: not if `keys_again` (`keys.h`).
- Where one thing fills the display, as on the shelves of [Videos](videos.md#the-shelf) and [Books](books.md#the-shelf), **VOL** and **Next** both lead to the next one, **M** and
  **Previous** to the one before. With more than 20 of them, Next and Previous go by letters.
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
- No sentence where a picture or the word at a button says the same. An empty list has its sign, "No music yet", and the button that leads to
  **Copy files**; nothing explains what the next page shows anyway.
- Whoever changes a value sees it in its row, and the title line says nothing of it. It does where the value alone does not tell what it means
  (Auto pause), or where more can be set (Equalizer).
- Where one is needed, it says what to do, or what one gets; not how it is made. It is for somebody who has learned English at school: short
  words, no word that has to be guessed, and nothing that the row has already said.
- A sentence that stands alone has no period: "Your songs and other files stay". Where one follows the other, only the last one has none:
  "Check the card. Copy what you can". Where Files puts sentences together from pieces, `add()` in `filejob.c` brings the period between them.
- No dots for what goes on: "Counting", "One moment". In "Copy to..." they say that a choice follows.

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
| `line` | a line of its own, above "You can't get it back": how much it is, what it is, or its date. It stays one line, whatever is in it. If it begins with `\n`, it takes the place of that sentence: for what can be had again, like a station of the radio | no such line |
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
- It is not for the page of a running recording: that has its own loop (`S_REC`).

The system's own questions are in `shell/question.c`: a name in `enum { ASK_... }`, its texts in `own[]` (`ask_first()`), and what happens in
`ask_over()`. Those before `ASK_RESET` delete nothing: they have the check mark in place of the bin. What leads out of this system asks in
another way: with [a list whose first row changes nothing](system.md#other-systems).

It is about things that are lost. Whether to go on, what to do with a file that is there already, and whether the music may stop are
ordinary questions with "Go on" and "Not now" (`fileui.h`).

## Play held

Play, like Back, can only say what it is when it is let go, or after a while: `KEY_PLAY`, `KEY_NOW` after 0.7 s, `KEY_LONG` after 2 s
(`look_at()` in `keys.c`). It leads to what plays, from everywhere, and Back leads to where it was held again.

- `KEY_NOW` comes only if `keys_hold` was set for this one look at the buttons. Only `ticks()` in `shell/main.c` sets it, and only where that
  has a meaning: something plays or can go on, and there is no question, recording, film or work that goes on. So everything with a loop
  of its own (the recorder, the power menu, the message about USB) gets a press, without knowing about it.
- Where a hold has no meaning it stays a press for up to 2 seconds. Some people press slowly. A program can take it back in its `tick()`:
  the Recorder's list does so while Play would record, so a slow press on its disc records.
- `go_now()` closes a program as Back does (`app_end()`). The Library, Files and the Recorder stay open, because they may lie under Now
  playing anyway (`beside()`). The radio's own lists are left by closing and opening the radio, as after an alarm.
- Play is also what switches the player on. That press, however long, gives nothing: `keys_init()` begins as if all had been told.
- After 2 seconds a line says that Back switches the player off. Play does not: it is the button that is pressed most, also in a pocket.
- The button on headphones is another matter, and stays as it is.

## A button and its page

A button that is down while another page comes has done its work on the one before. Until it is let go nothing more comes of it: no press,
no repetition, no winding, and no `KEY_NOW`. Otherwise letting Play go would record in the list of the Recorder that has just come because
the card is out, M held a little long would walk on in the menu that it has opened, and Next would wind the song below the question that
it has answered. Only what comes after two seconds is the same on every page: the power menu, and the line about it.

- `keys_anew()` in `keys.c` says so. It looks at the buttons itself, as one may be down that nobody has noticed yet.
- The shell calls it in one place, `page_comes()` in `shell/ways.c`: `draw_screen()` asks there whether the page is another one than the last
  time, and `app_begin()` before it reads a program, so what is pressed while that is read is for the program. Now playing is one page
  whatever lies below it, and so are the two programs of Find music. A page that is drawn once more is no other page, nor is a list that
  scrolls. Another folder is one (`show_dir()`).
- The power menu and the questions of the cable have a loop of their own, and say it before and after. So does a program where it opens
  a page inside: the lists of the radio, the menu of a photo and that of a film.
- A button that was told in the same turn of the loop in which its page went by itself is dropped (`keys_past`).
- The simulator ends with a failure if a button is told to another page than the one on which it went down (`sim_told()` in `sim/sim.c`).
  So every test that holds a button down watches for that, whatever it is about.

### Two buttons at once

Two buttons can be down together: one thumb lies on the edge between them, or there is a second thumb. Which buttons lie beside each other on
the ring does not matter here, as the same holds for any two of them.

- The first one counts. Another one that goes down within 150 ms is a slip, and does nothing until it is let go. Otherwise VOL and Play
  together would go down to "Delete it", and say yes to that.
- After these 150 ms it is a second thumb that means it, and both are told, in the order in which they went down. That holds if one of them is
  Play, which has a wire for itself.
- The five others share a wire, and each of them gives it a voltage of its own. Two of them together give it a lower one than either, which may
  be that of a third. So among these five only the first one counts. After Back, which may be held on for the power menu, Play does not count
  either.
- The player has to know that two were down together even if the first one is up again when it asks for a button. So `keys_look()` looks at
  both wires every millisecond, and every 20 ms at least while something is drawn or read. It also counts the 150 ms: they begin when the
  first button goes down, not when the player gets round to it.
- A button that a computer presses over the cable waits while Play is down, as Play tells only when it is let go what it was. What the player
  itself has put aside (`key_inject`) does not wait: with that a film that is over closes, for example.

`os/host/wire_test.c` tries all pairs, with any time between them and with contacts that bounce. Nobody has measured the resistors, so each of
its rounds has others.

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

## Rings from a socket

Something is plugged in: three rings of light run from that socket over the page, 0.63 s long, wider and fainter as they go, and the last one goes out first.
Something is pulled out: they come back from the far side, get brighter, and vanish in the socket after 0.48 s. The first one has a line in it that is as
bright as words, all of them have the color of the theme. Where the light is, the page is bent, as under a wave in water. This is `shell/ripple.c`.

- **Where the sockets are** stands in `tilt.h`: `SOCKET_X` for USB, `JACK_X` for the headphones. The middle of the rings is 10 pixels below the edge.
- **When:** `plugs_tick()` compares what is plugged in with what has been shown. The jack is sure of that after 40 ms (`route.c`), USB after 50. The first ring
  is in the first picture after that. A contact that bounces gives one wave: the next begins a second after the last one at the earliest. What was plugged in
  when the player started, or while the recorder or the power menu had the display, gives none.
- **How:** nothing of the page is kept, as there is no memory for a whole picture. What the rings touch now or have touched in the last picture is drawn anew,
  strip by strip, and `g_over` in `gfx.h` puts the rings into each strip just before it is sent. So they lie over everything that is drawn meanwhile as well: the
  picture of the music, a name that runs, a program. Every 16 ms a picture is due; beside a song there is one for each piece of sound at most.
- **Two boxes instead of the whole page:** to draw all of it takes the processor about 30 ms. Between the rings and the socket nothing has changed. So `touch()` looks
  for the lowest rows where that reaches as far as the near side of the page, and of these only the columns beyond it are drawn. Counted in instructions of the real
  processor that makes 38 pictures a second, and 22 while the rings are largest.
- **The bending:** a pixel shows what is up to 3 pixels nearer to the socket. So each strip is changed in itself, row by row from above and from the outside in:
  what is needed next has not been changed yet. A strip has nothing of the rows below it. So towards its upper and lower edge the page is pushed less, and no
  line can be seen between two strips. Each ring begins and ends to push softly, as letters would split otherwise, and where there is no light nothing is bent.
- **What comes first:** a button ends the rings, and what it does is drawn without them. The question of a computer, and the liquid while the player charges, wait
  until they are over (`plugs_new()`). They do not come while something is recorded, an alarm rings, a computer has the drives, files are written, and over pages
  that a program sends itself (`app_full`): films, large photos, a page of a book, Liquid.
- **In the dark** the display comes on, as for a message. For headphones only if nothing has happened in their socket for ten seconds: a bad contact in a pocket
  does not light it again and again.
- **The sound** (`SND_IN`, `SND_OUT` in `chime.c`): a drop that rises, or falls. It is as loud as a song would be, but no louder than the other sounds of the
  player. It is silent while something plays or is paused, with Bluetooth, and by the bed. Whoever pulls out headphones less than ten seconds after a song or a
  button hears nothing either: it would come from the speaker.
- **Memory:** 1.8 KB that are read for it, [where the storages read ahead](../DEVELOPING.md#parts-read-when-needed), and 0.3 KB that are always there.

`sim/ripple_test.py` makes a film of both sockets, in and out, on every kind of page and in all colors: when the first ring is there, where, when the last one is gone, that
the page is then as it was, and that a song has no gap and every sample. `expect:waves=N` in the simulator says how many there have been.

## Themes

A theme is a row of colors in `themes[]` (`ui.c`), and everything is drawn in those of `T`. The first one is the default, and the one of
the listener (`theme.txt`) comes after the last. `ui_show()` changes only what is drawn, `ui_set_theme()` also what is chosen: so the page
**Style** shows the theme of the row that one is at, and whatever leads away from it finds the chosen one again.

[Themes](themes.md) has the rest: the rule behind all nine, the pictures in them, where the choice is kept, and what a new one needs.

## Settings

`group_of[]` gives each setting its tile, `group_tile[]` the tiles their icons and names. A new setting is a name in `enum { SET_... }` at
the place it is to have in its list, a line in `group_of[]`, its icon and words in `choice()`, and what Play does in `change()`, or in `leads_on()` if that is another
page (`shell/choices.c`). [If it has a value](ways.md#up-and-down-in-a-row-with-a-value) it has a bit in `has_value()`. What only the menu of a song has comes after `NSETTINGS`
(`SONG_...`); `setting()` leaves out the rows that a song does not need. Tests find a setting by its name: `DOWN * ROW["style"]` or
`$(to style)` is the way there from the first tile. The list of [System](system.md) has pictures that turn.

## Solids

Bodies made of lines of light that turn slowly in depth: tetrahedron, octahedron, cube, cuboctahedron, the rhombic dodecahedron (the shape of a garnet), the
dodecahedron, and a tesseract, the cube of four dimensions, whose inner cube comes out and becomes the outer one while it turns. There are seven, as the week
has days. A program includes `solid.h`, behind `neon.h` or `figures.h` if it has one of those, and calls `solid()` in its scene. There is nothing to prepare, and
a new picture is a new pair of angles:

```c
	solid(TESSERACT, 64 * 16, 47 * 16, 24 * 16, spin, tilt, 0, 16); /* the middle and the size in 16ths of a pixel, a turn is 65536 */
```

- What is near is bright, up to the white of the words; what is far keeps a ninth of that. Lines are one pixel wide with a faint shine, and where they cross,
  their light adds up. A corner is a point of light. On a page that is light itself all of it is ink.
- One of them on a page, and never beside a cover or the visualizer.
- `solid_orbit()` draws a ring round it on which a star runs with a tail; three numbers say where the star is, for the point of light that belongs there.
- **Nobody should see a six-pointed star by accident.** The octahedron and the cuboctahedron show one with a `tilt` of 35 degrees (6,400), when two of their
  triangles lie one behind the other. So they lean no farther than `SOLID_LEANS`, 16 degrees; how far a solid is rolled within the picture does not matter. An
  icosahedron shows one however it leans: that is why there is none. `gfx_test.c` turns every solid all the way round, leaning as far as it may, and measures how
  close two such triangles come to each other. The simulator stops a program that lets one of the two lean farther. Two triangles or two tetrahedra in each
  other are no sign of ours either.
- A program that bends or dims them, as below the surface of a liquid, defines `SOLID_DOT(x, y, k)` first, and calls `solid_dot()` with what it makes of that.
  A part of the system that wants the lines alone, as [the start](start.md#light-at-the-start) does, says where they lie: `SOLID_AT` and `solid_ramp`.
- A picture is made in strips, and each of them works out the whole solid again. A program that makes many pictures a second and has 24 bytes of its variables for
  each line says how many there can be: `SOLID_KEPT`. Then the lines are only noted, once for a picture after `solid_n = 0`, and `solid_lines()` draws those
  that cross the strip. The Clock does that.
- It takes 1.3 KB of a program, 132 bytes of its variables and 780 bytes of stack. With 24 pixels from the middle to a corner a picture costs between 1.6 ms (the
  tetrahedron) and 5.3 ms (the rhombic dodecahedron) at 96 MHz. `os/host/gfx_test.c` counts corners and edges in 6,000 positions, and compares parts with the whole.

## Icons

`tools/mkassets.py` draws them, and `--sheet FILE.png` makes an overview with every icon at its real size and enlarged.

| | |
|---|---|
| `i_...` | large, for tiles: thin lines of light with a faint glow, and one point in each that is as bright as words. Up to 46 × 46 |
| `s_...` | small, for rows and signs: 12 × 12 |
| `k_...` | the signs that are printed on the buttons, for `ui_button()` |

Each picture and letter is packed as one long number (arithmetic coding, `tools/mkassets.py` says how), by what stands to the left of a
pixel and above it: that is little more than one bit for each. Of the 16 shades the small ones have every third, [dark on light others](text.md#strokes-on-whole-pixels),
and the large ones five (`SHADES`) and that of the bright point. Pictures from 18 pixels of width on are kept
without their empty edges. The sign for what a folder holds is drawn in `i_folder` (`small_sign()` in `shell/music.c`), both larger than they are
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
| `shelf` | from one book to the next its solid dawns, and does not flash up before that; Videos has the same shelf |
| `keys_at_random` | 260 random keys with events at the player's speed (`monkey_test.sh` draws six times as slowly) |

`sim/looks_test.py` (`looks`) is about the question, the title line and what a page says; a test's name runs only that one:

| | |
|---|---|
| `asks` | from everywhere: it tells its texts, begins with the harmless answer, only Play on the other one does it, and each of the four ways to say no leads back to the same picture as before, to the pixel |
| `alike` | the title, the signs and the answers are the same pixels everywhere |
| `in_the_player` | the same in the player's own storage, once that can be written |
| `for_a_film_that_cannot_be_shown`, `a_card_that_cannot_be_read`, `the_music_stops_first` | the special cases |
| `meanwhile` | the next song, a dark display, the power menu, the volume, an alarm, a card pulled out, an almost empty battery, a player without volume buttons |
| `explained`, `explained_again`, `explained_while_it_plays` | every row of a short list in Settings has its own picture, and a sentence only where it needs one; that is still there after a program, the power menu and another card, and a song and the radio go on while it is read |
| `pictures_below`, `sun`, `colors`, `full` | the picture between a short list and its sentence: in the middle, away from both, at the same height for all rows of a list, and another one for each; the higher the brightness, the more light; all colors, and the chosen one the largest; the ring to 3 parts in 100, and the sign where nobody has counted |
| `star` | it runs round the headphones, behind their sign, while Bluetooth starts, looks for them or a song waits; no other sign is there, nothing else on the page moves but the dots, and it is gone when that is over. `star_goes_on`: it does not go out between the start and the search |
| `star_of_the_clock` | for more than a minute the rows that the Clock draws show what the whole page would show: with figures, with hands, and while a timer runs in the title line |
| `no_room_for_words` | a full page has none, and "Auto pause" says what it does |
| `nothing_there` | each empty list says what is missing; Play leads there, and Back to the same picture |
| `leads` | the Bluetooth page in all its states: the right sentence or none, the right word for Play, and none of the others |
| `copying` | the pages while a computer copies: the headline stays in its place, the computer shines when it is there, its display has what comes next, and the light on the cable runs the way that the files go |
| `on_the_way_out`, `goodbye`, `at_the_cable` | the power menu, the last picture, and the page when a cable is plugged in |
| `told`, `lost`, `elsewhere`, `position` | what is told for a moment stands in the title line, and nothing below it changes: volume, lost headphones, "25 / 34"; the power menu keeps its name |
| `veil` | the cover in the menu of a song ends softly below a message |
| `passed_by` | buttons at random on Home, also while the light is on its way: a name below its tile that is wider than that stays whole |
| `battery` | the light in it goes further from level to level, red only when little is left; a sign of its own while it charges and when it is full, not only another color; and the words for all of it |
| `liquid_...` | [the liquid while it charges](liquid.md#tests) |
| `today` | in the calendar only today lies in light, and in the fifth week, too, that ends above the signs of the buttons |
| `half_of_the_day` | with 12 hours am or pm stands behind the time, with 24 nothing does. On Home it gives way to the minutes of the sleep timer, so that the bell and the sign of Bluetooth keep their room, and a timer says without it until when it runs |
| `figures` | the large figures of the clock and the timer have room for their light at both sides |
| `ways_told` | the first list and the first value between arrows tell for two seconds which buttons lead up and down; any key ends it; not over a message, not on tiles, and not once one has gone down on Home. The simulator does this only with `WAYS=1`, as other tests read the titles |
| `menu_told` | the first time after switching on, Now playing says for two seconds that **M** opens a menu: after the number of the song, and before the artist |
| `who_plays` | Now playing shows for 3 seconds which song it is, then the artist; the signs of shuffle and repeat stay; a title and a name that are too long run one after the other |
| `signal` | the ground below the curve of the reception fades away evenly, and above it stands a word and no number |
| `planet` | on Now playing all of the planet is there where its orbit is highest and lowest |
| `louder` | the volume in the picture of the music: its 30 steps, the limit, the number, and that all is as before a second later |
| `band` | on the radio's screen: the beam in the middle, no line of the floor beyond the end of the band, what moves and what stands still |
| `sizes` | a storage below 1 GB has a size, too, and it is rounded only once |
| `said_once`, `a_long_name_runs`, `a_name_that_fits` | nothing stands twice on a page; a name that is too long runs, and one that has room between the edges stands still |
| `a_part` | the two ends of a part that repeats are whole in the title line, however many signs are beside the battery, and the sign of repeating stands behind them if there is room |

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

`sim/space_test.py` (`space`) opens more than 260 screens in many states, with long and short names, one entry and a thousand, nothing at
all, and measures what they use: more than 16 empty rows in one piece are a failure, unless `ALLOWED` gives a reason. So is a button named
in words ("Play: OK") where its sign belongs. `TO_COME` and `IN_WORDS` hold what is known and not good yet; whoever changes such a page
takes its line out. It can also just take the pictures, for looking at all of them in a theme:
`sim/space_test.py --look 6 -o DIRECTORY [NAME]...`

A page may be drawn anew in pieces of any size: the rings of light have narrow ones that end in the middle of letters. So whatever asks
"is it in this piece?" has to count all it draws there, also its light and a name that is wider than its picture.
`sim/space_test.py --pieces` (`pieces`) goes through the same screens, each in another color than the one before and many in Arabic or Hebrew:
about 870 pieces of each, drawn alone, have to be what they are in the whole (the step `pieces` of the simulator). With `REDRAW=1` every test does
that now and then.

Every text has to stand on the display as a whole, unless a window or a fading edge cuts it on purpose. The simulator looks at each one
that is drawn, in all tests: "a text leaves the display". `expect:text=` does not notice that, it finds a text that is cut off all the
same. `WILD=1` is for files with numbers that cannot be.

The step `film:NAME:MS:N` of the simulator takes N pictures, one every MS, while the steps go on. `DRAW=1500` makes drawing
about as fast as on the player; the usual 9000 is there to find gaps in the sound. `MAKER=N` begins with what the maker's program leaves on
the display, in the colors of theme N, and `LIGHTS=1` says when the light behind the display changes.

## Pictures for the documentation

All pictures in `docs` come from one command:

```sh
tools/screens.py -o /tmp/pictures     # to look at first; without -o into docs/
tools/screens.py music clock          # only these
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
| Icons and letters, packed | 7.2 KB for 83 icons and two fonts, and 0.5 KB of tables |
| What finds, draws and moves entries: `entry()`, `entries()`, `slide()`, `slide_step()`, `mark()`, `under_way()`, `g_only()` | 0.8 KB |
| A single one: `list_row()`, `home_tile()`, `grid_tile()`, `menu_tile()` | 1.5 KB |
| The light, and boxes with round corners: `g_lit()` | 0.8 KB |
| The wallpaper, in all themes | 10.5 KB |
| Stack for drawing a list, the deepest of all, from `ticks()` on | 2,300 with a letter that has to be read from the storage ([names](text.md)), else 1,330 |
