# Security

## Report a weakness

Please do not open an issue for it. Use [Report a vulnerability](https://github.com/MBrassey/nocturne/security/advisories/new): only the
maintainer can read that. Say what somebody could do with it, and how you found it. Only the newest version gets repairs.

It counts, for example, if a song, a picture, a book, a playlist, a radio station or a Bluetooth device can make the player run foreign
code or lose data, if the installer writes something other than what is described here, or if somebody could slip another file into a
release.

## What the installer does with your computer

| Command | What happens |
|---|---|
| `install.sh` | Gets the newest package and its checksum from this project's releases, and compares them. Unpacks it into `~/.local/share/nocturne`, and writes the command `~/.local/bin/nocturne`. It runs under your own account, and refuses to run with `sudo` |
| the question for your password, once | Copies one file to `/etc/udev/rules.d/70-mp3-recovery.rules`: whoever sits at this computer may use USB devices of this player's kind. Nothing else is done with more rights than you have |
| the first `nocturne install` or `nocturne check` | Gets the maker's official update (64 MB) from the maker's site or from the Internet Archive, and the source code of a small program that unpacks it from [Rockbox](https://www.rockbox.org). Both have to match the checksums in `tools/parts.py`. That program is compiled and run on your computer |
| `nocturne install`, `nocturne update` | Ask GitHub for a newer version first. `nocturne install --offline` does not |
| `nocturne check`, `nocturne install` with a player that Nocturne does not know | Write a text about it into the folder **Nocturne** in your documents: numbers about the inside of the player, nothing about you. You decide whether to send it to us |
| `nocturne add` | Converts films, songs, photos and books on your computer, with its `ffmpeg` and `pdftotext`, copies them, and compares the copy. If it is broken off, what is converted waits in `~/.cache/nocturne/add` for the next time; what has been there for a week is deleted then. It mounts the drives of the player as your file window does, and unmounts them afterwards. It changes none of your files, and overwrites and deletes nothing of yours on the player |

Nothing is sent anywhere: no statistics, no reports. Your player's original system is kept in `~/.local/share/nocturne/player`, as
`nocturne restore` needs it. To remove everything, run that first, then delete the two folders, the command and the rule named above.

**On the player** it only writes if it knows the chip, the storage and the program that starts the player, or if Nocturne was put on it
before. First it saves a copy of the player's original system and checks it. If another computer has installed Nocturne there, that copy may
only be on that one, and the installer says so. Everything it writes is read again and compared. `nocturne check` writes nothing at all.

## Check a release

The package on the releases page is built by GitHub from the files in this repository, and is the one that was tested before.

```sh
sha256sum -c SHA256SUMS                                                  # was it damaged on its way?
gh attestation verify nocturne-1.0.0.tar.gz --repo MBrassey/nocturne     # did GitHub build it here, and from which commit?
tools/reproduce.sh 1.0.0                                                 # is it the same if you build it yourself? See CONTRIBUTING.md
```

The first one only finds a damaged download. The other two show that the package was made from the files that everybody can read here, and
from nothing else.

## What the player itself does not protect

Whoever holds it can read and change everything on it: it has no password, and it answers a computer at its cable. It is never on the
internet.
