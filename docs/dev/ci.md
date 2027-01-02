# Automatic tests, and builds that anybody can repeat

- [The same tools for everybody](#the-same-tools-for-everybody) · [The same bytes from every build](#the-same-bytes-from-every-build) ·
  [Tests](#tests) · [On GitHub](#on-github) · [Static checks](#static-checks) · [A release](#a-release)
- How to check a package: [SECURITY.md](../../SECURITY.md). How to take part: [CONTRIBUTING.md](../../CONTRIBUTING.md)

**The package that you install is made from the files that everybody can read, and from nothing else.** GitHub builds it from the
version's commit, compares it with the build that was tested before, and signs which commit it comes from.

**You can build it yourself and get the same file, bit by bit.** It takes Linux, `git` and `docker`, 3 GB of room and a few minutes:

```sh
git clone https://github.com/MBrassey/nocturne && cd nocturne
tools/reproduce.sh 1.0.0     # downloads the package of that version, builds it once more, and compares every file
```

## The same tools for everybody

`tools/container.sh COMMAND` runs a command in this folder with fixed tools: `tools/container.sh make -C os all`. They are Arch Linux as
it was on one day. The image is named by its digest and each package by its SHA-256 (`tools/container/packages`), so it does not matter
where they are fetched from. The command sees this folder and nothing else of the computer, has no internet and no special rights, and
runs under your own account. With `CPUS=4` it takes four processors at most.

The compiler matters because memory is nearly full: another version may make the system a few bytes larger, and then it does not fit. To
move on to newer tools, write the image's new tag and digest into the `Dockerfile`, run `tools/container/pin.sh 2027/01/31`, and test
everything.

## The same bytes from every build

`tools/pack.sh` builds a commit: its files alone, unpacked into an empty folder. **What belongs into the package is listed there and
nowhere else.** The time of all files is that of the commit, their order and rights are fixed, and `gzip` writes no name and no time.

| Script | |
|---|---|
| `tools/test_pack.sh` | builds twice and compares. The second build has another folder, user, language, time zone and umask, one processor, and a clock that is years ahead |
| `tools/reproduce.sh` | compares with a release, with a package on this computer, or with what lies in `os/` |

## Tests

`tools/test.sh` runs everything, `tools/test.sh menu gap` some of it, `tools/test.sh @sound` one of the groups that stand at its top. **A
new test needs one line there and is then run on GitHub, too:** what is in no group belongs to `@others`.

A test has to say the same on every computer, slow, busy or with many processors. So:

- **Nothing waits for real time.** Limits count what the program has done, or the processor's time that it took (`sim/limit.h`). The
  emulated player counts instructions (`-icount` in `os/host/tests.mk`).
- **Random things have a seed.** `SEED=2` gives other ones, and a failure comes back with the same number. Noise as well:
  `anoisesrc=seed=1`. ffmpeg gives an Ogg file a random number, unless it gets `-fflags +bitexact`. Tests with damaged files count these
  (`3000x`) and not seconds.
- **Cards are filled in a fixed order.** `mcopy -s` takes files as the folder on this computer happens to have them; `copy()` in
  `sim/fat.py` sorts them.
- **Wait for what has to happen**, `until:screen=8`, not for a time in which it usually has: a slow card takes longer.
- **What a sanitizer finds ends the program**, and the test fails, whatever else it looks at.

**A failure of `sim/life_test.py`** names the one command that repeats it, such as `SEED=2 python3 life_test.py 17`. With `CUT=1` before
it the test looks for the shortest script that still fails in the same way, usually a handful of buttons, and says how to run it. The same
number is the same life only with the same ffmpeg, so what was found on GitHub is repeated in the container:
`tools/container.sh bash -c 'cd sim && SEED=2 CUT=1 python3 life_test.py 17'`.

`JOBS` is how many simulators one test starts, `TESTS` how many tests run at a time.

## On GitHub

`.github/workflows/test.yml` runs for every push and every pull request:

| Job | What it does | Minutes there |
|---|---|---|
| `tools` | makes the container, or takes the one that was kept, and asks `tools/test.sh --groups` which jobs there are | 1 |
| `checks` | `tools/check.sh`, below | 3 |
| `package` | `tools/test_pack.sh`; installs the package with each shell (`tools/test_install.py`) | 3 |
| `sound` | songs of every kind, whole and damaged, the gaps between them, lists, lyrics | 11 |
| `screens` | what every screen looks like and does, random keys, Bluetooth, radio | 19 |
| `languages-1`, `-2` | every screen in one language of each script, and all dates in every language; each job has half of them | 10 to 12 |
| `life-1` to `-4` | everything at once (`sim/life_test.py`): any place by any way, with alarms, cables, computers, cards that come and go, slow and failing storages, in every language, also round midnight, and what is on the storages afterwards; each job has a quarter of the 240 lives, or of 480 with `rounds=24` | 8 to 15 |
| `programs` | Books, Photos, Videos, and what the computer converts for them | 15 |
| `collections` | Find music: collections of any size, the names in the songs, and the lists that a computer makes | 5 |
| `more-programs` | Recorder, Clock, Alarms, Steps, the radio's stations and what is recorded from it | 15 |
| `storage` | songs that are copied, cut and deleted, cards of every size and kind, what is kept when the power goes, places that cannot be read | 14 |
| `cut-off` | what is free and names lead to, after a computer was cut off in the middle of writing (`sim/claim_test.py`), on 1,400 storages of every kind | 12 |
| `speed` | songs that are played faster and slower, the place where each long one goes on, and a card that loses its contact | 9 |
| `seam` | songs that join the one before, with buttons, alarms and failures around the change | 12 |
| `installer` | installing on players of every kind, and the parts that start the player | 9 |
| `starts-1`, `-2` | the boot area of a player, with the power cut at every step: one copy that can start it is always whole; each job has half of the tests | 8 to 18 |
| `interrupted-1` to `-4` | an installation that is interrupted at each of its steps; each job has a quarter of them | 6 to 10 |
| `cable` | the finished system on an emulated processor, with everything that goes over USB: as drives, the tests for a real player, pictures of its screen; the rings of light when something is plugged in | 10 |
| `repair` | the program that puts the tables of the built-in storage in order, chips of other sizes, the safety net of the start | 7 |
| `others` | all other tests, and every new one | 3 |
| `all` | is good if all others are. **Require this one before a merge** | |

A job is ended after thirty minutes. When a group takes longer than twenty, move something out of it, or divide a test, as `lang` is.

Each has the output of its tests and pictures of the screens for download, `package` the package itself. What failed stands at the top of
the page. The jobs may only read, there are no secrets, and foreign actions are named by their commit. Tests that need files of the
player's maker skip themselves; such files are not on GitHub and must not get there.

## Static checks

`tools/container.sh tools/check.sh` looks for mistakes without running anything, all of it or by name:

| | |
|---|---|
| `files` | goes through every version of every file in every commit: nothing of the maker's (by kind, by size, by long tables of numbers, by known checksums), no key, no password, no private folder. `tools/test_files.py` tries whether it would notice |
| `links` | every link in the texts leads to a file that is here and to a heading that is in it, and so does each place in a program that names one of the texts. No picture is left over (`tools/check_links.py`) |
| `texts` | every text on the screen is in all lists of `lang/`, with a translation that has room in its place (`tools/mklang.py --check`, [langs.md](langs.md)) |
| `compile` | firmware, tests and simulators with `-Wall -Wextra -Werror` |
| `c` | cppcheck with all its patience. What it takes for a mistake and is none is listed in `tools/check.sh`, with the reason; an entry that is not needed any more is reported |
| `python`, `shell`, `actions` | ruff, shellcheck, actionlint: mistakes, not matters of taste |

## A release

1. Write the number into `VERSION`, name the top section of `CHANGELOG.md` after it (`## 1.0.0`), and commit. The first line of `os/news.txt`
   is the number, too. Up to three lines follow, of about 20 letters each: what is new, as the player says it before it takes the version.
2. GitHub tests that very commit three times, each with other random numbers and more installations with random trouble. That takes about an
   hour, as twenty computers do it:
   ```sh
   git push origin HEAD:next   # a branch for that alone
   for seed in 2 3 4; do gh workflow run test.yml --ref next -f seed=$seed -f rounds=24; done
   ```
   Without this, or with another commit, the next step runs all of these tests here, which takes many hours. A run whose failed jobs were
   started again does not count: find out why they have failed, then start a new one.
3. `tools/release.sh --dry-run` packs that commit in the container, tests the same files, and leaves the package in `dist/`, and
   beside it `Nocturne-1.0.0.nocturne`, with which [a player updates itself](start.md#how-one-gets-onto-the-player).
   With the player's own firmware on this computer (`ORIGINAL`, `BOOTRECORD`, `RECORD`, see `tools/test.sh`) it also tests what needs that,
   outside of the container: GitHub can't, so this is the only time. It takes an hour or two. At the end it names what it could not test
   for want of these files.
   Then try the package on a real player: `python3 dist/nocturne-1.0.0/tools/nocturne.py install --offline`
4. `tools/release.sh` pushes `main` and a tag that says the checksum of the package. If this very commit has not passed step 3, or only
   without files of the maker's that are there now, it does that first.
5. GitHub builds the tag (`.github/workflows/release.yml`), and stops if the checksum is another one. Otherwise it signs the package and
   prepares a release that only the owner can see.
6. `tools/release.sh --publish` compares GitHub's files with those in `dist/` and makes the release public. From then on everybody gets it
   with the next `nocturne install`.

So what is published was tested, and comes from the public files: two computers have built it, and got the same bytes.
