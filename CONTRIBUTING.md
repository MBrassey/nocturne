# Taking part

Nocturne is a system of its own for a small music player: C in `os/`, a simulator and tests in `sim/`, installer and tools in Python in
`tools/`. How it works inside, and what the player's chip demands, is in [docs/DEVELOPING.md](docs/DEVELOPING.md).

**Something does not work?** [Tell us](https://github.com/MBrassey/nocturne/issues/new/choose). **It is about security?** See
[SECURITY.md](SECURITY.md).

## Build and test

You need Linux, `git` and `docker`, and 3 GB of room. No player is needed, and no test touches one that is connected.

```sh
git clone https://github.com/MBrassey/nocturne && cd nocturne
tools/container.sh make -C os all              # the system, in os/. The first time it gets the tools, which takes some minutes
tools/container.sh tools/test.sh menu gap      # two of the tests; without names all of them, for about half an hour
tools/container.sh tools/check.sh              # looks for mistakes without running anything
```

The container has the compiler that memory was measured with, bit by bit the same for everybody. Another one may make the system too
large: then the linker says that a region has overflowed. The names of all tests are in [tools/test.sh](tools/test.sh). What a test said
is in the folder that is named at the end, with pictures of the screens. `SEED=2` tries other random keys and files.

To try your build on a player without changing it, see [docs/DEVELOPING.md](docs/DEVELOPING.md#on-a-real-player).

## Send a change

1. One topic at a time. Say what will be different for somebody who uses the player, and why.
2. A new behavior comes with a check in the test of its part, a repaired mistake with one that fails without the repair.
3. GitHub runs everything for each pull request, in about a quarter of an hour. Under **Checks** are the logs, the screens, and a package
   with your change that can be installed.

## Style

- Write like the code around it: tabs in C and in shell scripts, four spaces in Python, short functions, small solutions.
- Few comments, and they say why. No code that is switched off, nothing that is only half there.
- Texts on the display are plain and short, and say what to do: "Card removed", not "I/O error".
- Memory is nearly full. If your change needs more of what is always there, say how much (`make` prints it).

## What may not come in

- **Nothing of the player's maker:** no firmware or parts of it, no code, tables, fonts, pictures or texts, not even in a test, an issue or
  an attachment. What somebody has learned from it is written down in their own words. A check looks at each commit.
- Nothing that you may not give away under the [license](LICENSE) of this project (MIT). Name your sources in [NOTICE.md](NOTICE.md).
- No keys, passwords or private data.
