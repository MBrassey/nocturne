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
new test needs one line there and is then run on GitHub, too:** what is in no group belongs to `@others`. When a group takes longer than
ten minutes, move something out of it.

A test has to say the same on every computer, slow, busy or with many processors. So:

- **Nothing waits for real time.** Limits count what the program has done, or the processor's time that it took (`sim/limit.h`). The
  emulated player counts instructions (`-icount` in `os/Makefile`).
- **Random things have a seed.** `SEED=2` gives other ones, and a failure comes back with the same number. Noise as well:
  `anoisesrc=seed=1`. Tests with damaged files count these (`3000x`) and not seconds.
- **Cards are filled in a fixed order.** `mcopy -s` takes files as the folder on this computer happens to have them; `copy()` in
  `sim/fat.py` sorts them.
- **Wait for what has to happen**, `until:screen=8`, not for a time in which it usually has: a slow card takes longer.
- **What a sanitizer finds ends the program**, and the test fails, whatever else it looks at.

`JOBS` is how many simulators one test starts, `TESTS` how many tests run at a time.

## On GitHub

`.github/workflows/test.yml` runs for every push and every pull request:

| Job | What it does | Processor time on a fast computer |
|---|---|---|
| `tools` | makes the container, or takes the one that was kept, and asks `tools/test.sh --groups` which jobs there are | |
| `checks` | `tools/check.sh`, below | 280 s |
| `package` | `tools/test_pack.sh`; installs the package with each shell (`tools/test_install.py`) | 100 s |
| `sound` | songs of every kind, whole and damaged, the gaps between them, lists, lyrics | 980 s |
| `screens` | what every screen looks like and does, random keys, Bluetooth, radio | 860 s |
| `programs` | Books, Photos, Videos, Library, and what the computer converts for them | 1,040 s |
| `more-programs` | Recorder, Clock, Steps, the radio's stations and what is recorded from it | 920 s |
| `storage` | songs that are copied, cut and deleted, cards of every size and kind, what is kept when the power goes | 970 s |
| `installer` | installing on players of every kind, and the parts that start the player | 780 s |
| `interrupted-1` to `-4` | an installation that is interrupted at each of its steps; each job has a quarter of them | 860 to 1,080 s each |
| `others` | all other tests, among them the finished system on an emulated processor, covers, and all that goes over USB. Also every new one | 570 s |
| `all` | is good if all others are. **Require this one before a merge** | |

Each has the output of its tests and pictures of the screens for download, `package` the package itself. What failed stands at the top of
the page. The jobs may only read, there are no secrets, and foreign actions are named by their commit. Tests that need files of the
player's maker skip themselves; such files are not on GitHub and must not get there.

## Static checks

`tools/container.sh tools/check.sh` looks for mistakes without running anything, all of it or by name:

| | |
|---|---|
| `files` | goes through every version of every file in every commit: nothing of the maker's (by kind, by size, by long tables of numbers, by known checksums), no key, no password, no private folder. `tools/test_files.py` tries whether it would notice |
| `compile` | firmware, tests and simulators with `-Wall -Wextra -Werror` |
| `c` | cppcheck with all its patience. What it takes for a mistake and is none is listed in `tools/check.sh`, with the reason; an entry that is not needed any more is reported |
| `python`, `shell`, `actions` | ruff, shellcheck, actionlint: mistakes, not matters of taste |

## A release

1. Write the number into `VERSION`, name the top section of `CHANGELOG.md` after it (`## 1.0.0`), and commit.
2. `tools/release.sh --dry-run` packs that commit in the container, runs all tests on the same files, and leaves the package in `dist/`.
   With the player's own firmware on this computer (`ORIGINAL`, `BOOTRECORD`, see `tools/test.sh`) it also tests what needs that, outside
   of the container. Try the package on a real player: `python3 dist/nocturne-1.0.0/tools/nocturne.py install --offline`
3. `tools/release.sh` pushes `main` and a tag that says the checksum of the package. If this very commit has not passed step 2, it does
   that first.
4. GitHub builds the tag (`.github/workflows/release.yml`), and stops if the checksum is another one. Otherwise it signs the package and
   prepares a release that only the owner can see.
5. `tools/release.sh --publish` compares GitHub's files with those in `dist/` and makes the release public. From then on everybody gets it
   with the next `nocturne install`.

So what is published was tested, and comes from the public files: two computers have built it, and got the same bytes.
