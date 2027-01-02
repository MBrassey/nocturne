/* The folders and lists of Music, as they are on show. What is in them: library.c and lists.c. */
#include "shell.h"
#include "codec.h"
#include "files.h"
#include "lists.h"
#include "tapes.h"

SHARED const struct icon *const sign[KINDS] = { &i_music, &i_photo, &i_video, &i_book };

/* A card went in or out since the list was read, and it may show something of it. */
int outdated(void) { return folder_seen != store_rev && (at_top() || loose || store_of(cwd) == CARD); }

/* the list that has made room for a program; its card may have gone meanwhile */
int folder_again(void) { return outdated() ? folder_top() : folder_read(); }

SELDOM int folder_anew(int row) { return outdated() ? folder_top() : (folder_read(), row < nent ? row : 0); } /* ..with this row highlighted */

/* entry i of the folder or playlist on show is the song that plays */
int is_playing(int i)
{
	int listed = loose == LISTED;
	return playing && !browse && ent_kind(i) == K_SONG && same_name(ent_name(i), play_name)
		&& same_name(ent_dir(i), listed ? play_list : play_dir) && (!listed || ent_number(i) == np_idx);
}

/* what entry i is: its small sign, in front of a row or in its tile */
const struct icon *small_sign(int i)
{
	static const struct icon *const of_kind[KINDS] = { &s_note, &s_photo, &s_video, &s_book };
	int kind = ent_kind(i);
	if (kind == K_LIST)
		return strcmp(ent_name(i), "Favorites") ? &s_list : &s_heart;
	return kind == K_REC ? &s_mic : kind == K_FIND ? &s_find : of_kind[browse];
}

/* What stands where the cover of a song would be. In the menu of a recording that plays it is the sign from the Recorder, as in that one's list (memos.c): the
 * radio makes an MP3 in stereo, whatever the rate of the frame that plays just now, and Pulse a WAV as fine as a CD, which a part of a song is, too. In a list
 * all of them have the microphone */
MORE const struct icon *song_sign(const char *dir)
{
	uint32_t rate = screen == S_SONG ? song.kbps : 0;
	return !is_rec(dir) || rate > 1410 ? &i_music : song.channels > 1 && rate - 1 < 320 ? &i_radio : &i_mic;
}

/* a folder has just been read: shows it, this row highlighted */
void show_dir(int row)
{
	sel = row;
	top = 0;
	follow();
	slide(0);
	keys_anew();
	draw_screen();
}

/* highlights the song that plays if it is in the folder on show */
void land_song(void)
{
	int i = 0;
	while (i < nent && !is_playing(i))
		i++;
	if (i < nent)
		sel = i;
	else if (!*play_list)
		sel = folder_of_song();
	else if (loose == LISTED && !strcmp(cwd, play_list)) /* else this is not where it was chosen: everything stays as it is */
		sel = folder_read();
	follow();
}

/* What entry i stands for. A folder of photos with only one thing in it leads on to that. */
void enter(int i)
{
	int row;
	while ((row = folder_enter(i)) >= 0 && browse == PHOTOS && nent == 1)
		i = 0;
	if (row < -1) {
		app_begin(APP_PHOTOS);
		return;
	}
	show_dir(row < 0 ? i : row);
	if (row < 0)
		show_toast(SAID("Name too long"));
}

/* The folder has been read. Videos and Books have shelves of their own, as soon as there is something for them */
void show_list(int row)
{
	if (browse >= VIDEOS && nent) {
		*file_name = 0;
		app_begin(browse == VIDEOS ? APP_SHELF : APP_BOOKSHELF);
	} else {
		show_dir(row);
	}
}

void open_files(int kind)
{
	screen = S_MUSIC;
	ui_scroll = 0;
	browse = kind;
	int row = song_wanted > 1 ? folder_again() : folder_top();
	if (!nent && !playing && !tape_on) { /* another look, for what has changed since the last; not under an open file */
		store_mount(OWN);
		card_start();
		row = folder_top();
	}
	if (kind == PHOTOS && nent == 1) /* nothing to choose from */
		enter(0);
	else
		show_list(row);
}

void music_row(int i, struct item *it, char *buf)
{
	it->label = ent_name(i);
	if (ent_kind(i) != K_SONG) {
		it->icon = ent_kind(i) == K_DIR ? &s_folder : small_sign(i);
		return;
	}
	row_name(buf, NAME, it->label);
	it->label = buf;
	if (live && is_playing(i))
		it->icon = np_paused ? &s_pause : &s_play;
}

void music_play(void)
{
	if (!nent && at_top() && card_bad) {
		app_page = PAGE_CARD;
		row_open(0, APP_FILES);
	} else if (!nent) {
		if (at_top())
			app_alone(APP_USB);
	} else if (is_playing(sel)) {
		song_view();
	} else if (ent_kind(sel) == K_SONG && browse) {
		strcpy(file_dir, ent_dir(sel));
		strcpy(file_name, ent_name(sel));
		app_begin(browse);
	} else if (ent_kind(sel) == K_SONG && loose == LISTED) {
		if (!play_from(cwd, ent_number(sel)))
			show_toast(SAID("Can't play file"));
	} else if (ent_kind(sel) == K_SONG) {
		folder_soon(sel);
		play_request(ent_dir(sel), ent_name(sel), 0, 0);
	} else if (ent_kind(sel) == K_FIND) {
		row_open(1, APP_LIBRARY);
	} else {
		enter(sel);
	}
}

/* To the folder that this one is in; from the top one of Photos, Videos and Books to More */
void music_back(void)
{
	if (at_top()) {
		go(S_MORE, more_sel);
		return;
	}
	if (browse != PHOTOS || nent > 1) { /* else it is only passed over, and not on show */
		slide(4); /* reading a big folder takes a moment */
		slide_step();
	}
	int row = folder_up();
	if (browse && nent <= 1 && (browse == PHOTOS || at_top())) /* it was entered without being chosen */
		back();
	else
		show_dir(row);
}
